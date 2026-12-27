from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from google.genai import errors, types

from glide.agent.declarations import friendly_error
from glide.config import Settings
from glide.agent.live import LiveAgent, _FrameStreamer, _Reconnect
from glide.models import (
    AgentError,
    AgentState,
    FailSafeTriggered,
    LiveUnavailable,
    ScreenViewDenied,
    StopRequested,
)
from glide.desktop.speaker import DEFAULT_RATE, Speaker
from glide.security.speech import reply_kind
from glide.desktop.mic import SAMPLE_RATE, EndOfSpeechDetector, MicStream, rms_level

log = logging.getLogger("glide")

CANCEL_NOTICE = "The user pressed Esc. Stop what you are doing and wait for the next instruction."


class LinkedEvent:
    def __init__(self, parent: threading.Event) -> None:
        self._own = threading.Event()
        self._parent = parent

    def set(self) -> None:
        self._own.set()

    def is_set(self) -> bool:
        return self._own.is_set() or self._parent.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if self.is_set():
                return True
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                return False
            self._own.wait(0.02 if remaining is None else min(0.02, remaining))


# Tools that only find something out or show it. Any other tool means a task is being done.
QUIET_TOOLS = frozenset({
    "web_search", "stock_price", "gmail_search", "gmail_read", "calendar_events", "read_ui", "take_screenshot",
    "list_windows", "wait", "show_text", "show_panel",
})


class _SessionState:
    def __init__(self) -> None:
        self.handle: str | None = None
        self.connected = False
        self.heard: list[str] = []
        self.said: list[str] = []
        self.last_activity = time.monotonic()
        self.sent_at = time.monotonic()
        self.voice_at = 0.0
        self.request = ""  # the latest thing the user said
        self.request_done = True
        self.held: list = []  # reply audio waiting until we know what was asked
        self.acted = False  # something was done on the computer for this request
        self.spoke = False  # audio arrived since the last tool ran
        self.echo = False  # the answer was already given; drop a repeat of it
        self.done = False  # the model has called done
        self.turn_ended_at = 0.0
        self.turns = 0
        self.still = 0
        self.actions_since_speech = 0
        self.busy = False
        self.tool_task: asyncio.Task | None = None
        self.turn_stop: LinkedEvent | None = None
        self.session = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.end_reason = ""


class OpenMicSession:
    def __init__(
        self,
        agent: LiveAgent,
        settings: Settings,
        callbacks,
        mic_factory: Callable[[], object] | None = None,
        speaker_factory: Callable[..., object] | None = None,
    ) -> None:
        self._agent = agent
        self._settings = settings
        self._cb = callbacks
        self._mic_factory = mic_factory or (lambda: MicStream(device=settings.mic_device))
        self._speaker_factory = speaker_factory or Speaker
        self._speaker = None
        self._hushed = False  # the user stopped this reply; drop the rest of it
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._state: _SessionState | None = None

    @property
    def active(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    @property
    def busy(self) -> bool:
        state = self._state
        return bool(state and state.busy and self.active)

    @property
    def speaking(self) -> bool:
        speaker = self._speaker
        return bool(speaker and speaker.speaking)

    def start(self) -> bool:
        with self._lock:
            if self.active:
                return False
            self._stop = threading.Event()
            self._state = _SessionState()
            self._thread = threading.Thread(target=self._run, args=(self._stop, self._state), name="open-mic", daemon=True)
            self._thread.start()
            return True

    def stop(self) -> None:
        self._stop.set()

    def toggle(self) -> None:
        if self.active:
            self.stop()
        else:
            self.start()

    def join(self, timeout: float = 2.0) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)

    def cancel_actions(self) -> None:
        state = self._state
        if state is None:
            return
        if self.speaking:
            self._hushed = True
            self._speaker.flush()
        if state.turn_stop is not None:
            state.turn_stop.set()
        loop, session = state.loop, state.session
        if loop is not None and session is not None and state.busy:
            try:
                asyncio.run_coroutine_threadsafe(self._tell_cancelled(session), loop)
            except RuntimeError:
                pass

    def send_event(self, text: str) -> None:
        state = self._state
        if not self.active or state is None or state.session is None or state.loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self._send_text(state.session, text), state.loop)
        except RuntimeError:
            pass

    @staticmethod
    async def _send_text(session, text: str) -> None:
        try:
            await session.send_client_content(turns=types.Content(role="user", parts=[types.Part(text=text)]), turn_complete=True)
        except Exception:
            pass

    @staticmethod
    async def _tell_cancelled(session) -> None:
        try:
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=CANCEL_NOTICE)]), turn_complete=True
            )
        except Exception:
            pass

    def _run(self, stop: threading.Event, state: _SessionState) -> None:
        self._cb.on_session(True, "")
        message = ""
        try:
            message = asyncio.run(self._main(stop, state))
        except StopRequested:
            message = "Voice session ended."
        except LiveUnavailable as exc:
            message = f"Live voice is unavailable: {exc}"
        except AgentError as exc:
            message = str(exc)
        except Exception as exc:
            log.exception("Voice session failed")
            message = f"Voice session failed: {type(exc).__name__}: {exc}"
        finally:
            self._cb.on_session(False, message)

    @staticmethod
    def _enqueue(queue: asyncio.Queue, chunk: bytes) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        queue.put_nowait(chunk)

    async def _main(self, stop: threading.Event, state: _SessionState) -> str:
        agent = self._agent
        cb = self._cb
        agent.executor.begin_run("")
        for problem in agent.executor.connector_problems:
            cb.on_log(problem, "warn")
        loop = asyncio.get_running_loop()
        state.loop = loop
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        mic = self._mic_factory()

        def offer(chunk: bytes) -> None:
            try:
                loop.call_soon_threadsafe(self._enqueue, queue, chunk)
            except RuntimeError:
                pass

        problem = mic.start(offer)
        if problem:
            raise AgentError(problem)
        self._hushed = False
        self._speaker = self._speaker_factory(self._settings.speaker_device, lambda message: cb.on_log(message, "warn"))
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-capture")
        tried: list[str] = []
        try:
            for model, version in agent._candidates():
                client = agent._get_client(version)
                label = f"{model} on {version or 'default'} API"
                attempts = 0
                while True:
                    try:
                        await self._connected(client, model, version, stop, state, pool, queue)
                        return state.end_reason or "Voice session ended."
                    except _Reconnect:
                        attempts += 1
                        if attempts > 3 or not state.handle:
                            raise AgentError("The voice session ended unexpectedly. Start a new session.")
                        cb.on_log("Live session renewed.", "info")
                    except (StopRequested, AgentError):
                        raise
                    except Exception as exc:
                        if not state.connected and agent._is_missing(exc):
                            tried.append(label)
                            cb.on_log(f"Live: {label} answered 404. Trying the next option.", "warn")
                            break
                        if isinstance(exc, errors.APIError):
                            message = friendly_error(exc, model)
                            if not state.connected:
                                raise LiveUnavailable(message) from exc
                            raise AgentError(message) from exc
                        if not state.connected:
                            raise LiveUnavailable(f"{type(exc).__name__}: {exc}") from exc
                        attempts += 1
                        if attempts > 3 or not state.handle:
                            raise AgentError(f"The voice session failed: {type(exc).__name__}: {exc}") from exc
                        cb.on_log("Live connection dropped. Resuming…", "warn")
            raise LiveUnavailable(f"HTTP 404 on every Live endpoint tried ({len(tried)} options, {agent._versions()}). Run python -m glide.diagnostics.live_check for details")
        finally:
            mic.stop()
            self._speaker.close()
            self._speaker = None
            pool.shutdown(wait=False)

    async def _connected(self, client, model, version, stop, state: _SessionState, pool, queue) -> None:
        agent = self._agent
        cb = self._cb
        cb.on_state(AgentState.LISTENING)
        config = agent._live_config(state.handle, model)
        async with client.aio.live.connect(model=model, config=config) as session:
            state.session = session
            state.connected = True
            agent.remember_endpoint(model, version)
            streamer = _FrameStreamer(agent, session, cb, stop, pool, strict=False)
            await self._opened(session, state)
            workers = [
                asyncio.create_task(self._receive(session, stop, state, streamer)),
                asyncio.create_task(self._pump_mic(session, queue, state, streamer)),
                asyncio.create_task(streamer.run()),
                asyncio.create_task(self._idle_watch(state)),
                asyncio.create_task(agent._watch(stop)),
            ]
            try:
                done, _ = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
            finally:
                if state.turn_stop is not None:
                    state.turn_stop.set()
                for worker in workers:
                    worker.cancel()
                if state.tool_task is not None:
                    state.tool_task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                state.session = None
            for worker in done:
                if not worker.cancelled() and worker.exception() is not None:
                    raise worker.exception()
            if not state.end_reason:
                raise _Reconnect()

    async def _opened(self, session, state: _SessionState) -> None:
        """Called once the connection is up."""

    async def _idle_watch(self, state: _SessionState) -> None:
        limit = self._settings.open_mic_idle_minutes * 60.0
        while True:
            await asyncio.sleep(0.5)
            if time.monotonic() - state.last_activity > limit:
                state.end_reason = f"Voice session closed after {self._settings.open_mic_idle_minutes:g} minutes without speech."
                return

    def _give_up_thinking(self, state: _SessionState, turns: int) -> None:
        if state.session is not None and not state.busy and state.turns == turns:
            self._cb.on_state(AgentState.LISTENING)  # it was noise, or nothing needed doing

    async def _pump_mic(self, session, queue: asyncio.Queue, state: _SessionState, streamer) -> None:
        settings = self._settings
        detector = EndOfSpeechDetector(settings.vad_threshold, settings.vad_end_ms)
        hybrid = settings.open_mic_vad == "hybrid"
        prebuffer: deque = deque(maxlen=8)
        streaming = not hybrid
        mime = f"audio/pcm;rate={SAMPLE_RATE}"
        nudge: asyncio.Task | None = None

        async def send(chunk: bytes) -> None:
            await session.send_realtime_input(audio=types.Blob(data=chunk, mime_type=mime))

        while True:
            chunk = await queue.get()
            if self.speaking:
                state.last_activity = time.monotonic()
                if not settings.voice_interrupt:
                    chunk = bytes(len(chunk))  # silence, so it never hears itself
            level = rms_level(chunk)
            self._cb.on_level(level)
            event = detector.update(level, time.monotonic() * 1000.0)
            if event == "start" or detector.speaking:
                state.last_activity = time.monotonic()
            if detector.speaking and level > detector.gate:
                state.voice_at = time.monotonic()
            if event == "end" and not state.busy and not self.speaking:
                self._cb.on_state(AgentState.THINKING)
                asyncio.get_running_loop().call_later(8.0, self._give_up_thinking, state, state.turns)
            elif event == "start" and not state.busy:
                self._cb.on_state(AgentState.LISTENING)
            if event == "start" and (nudge is None or nudge.done()):
                nudge = asyncio.create_task(streamer.nudge())
            if not hybrid:
                await send(chunk)
                continue
            if event == "start":
                while prebuffer:
                    await send(prebuffer.popleft())
                streaming = True
            if streaming:
                await send(chunk)
            else:
                prebuffer.append(chunk)
            if event == "end":
                await session.send_realtime_input(audio_stream_end=True)
                streaming = False

    def _flush_heard(self, state: _SessionState) -> None:
        text = "".join(state.heard).strip()
        state.heard = []
        if not text:
            return
        self._cb.on_log(text, "heard")
        self._agent.executor.set_intent(text)
        state.actions_since_speech = 0
        state.last_activity = time.monotonic()

    def _note_request(self, state: _SessionState, text: str) -> None:
        if state.request_done:
            state.request, state.request_done = "", False
            state.acted = state.spoke = state.echo = False
        state.request += text
        if self._settings.voice_mode == "sometimes" and reply_kind(state.request) == "command" and self._speaker is not None:
            self._speaker.flush()
        self._release(state)

    def _release(self, state: _SessionState) -> None:
        """Play the held audio, or drop it if this request should stay silent."""
        held, state.held = state.held, []
        mode = self._settings.voice_mode
        if self._speaker is None or self._hushed or state.echo or mode == "never":
            return
        if mode == "sometimes":
            kind = reply_kind(state.request)
            if kind == "command" or (kind != "ask" and state.acted):
                return
        for data, rate in held:
            self._speaker.play(data, rate)

    def _may_play_now(self, state: _SessionState) -> bool:
        if self._settings.voice_mode == "always":
            return not state.echo
        # Words can arrive after the audio, so hold until this turn's words are in.
        # Unrecognised wording also waits, to see whether it turns out to be a task.
        return not state.request_done and reply_kind(state.request) != ""

    def _play(self, content, state: _SessionState) -> None:
        turn = getattr(content, "model_turn", None)
        if turn is None or self._speaker is None or self._hushed or self._settings.voice_mode == "never":
            return
        for part in getattr(turn, "parts", None) or []:
            blob = getattr(part, "inline_data", None)
            data = getattr(blob, "data", None)
            mime = str(getattr(blob, "mime_type", "") or "")
            if data and mime.startswith("audio/"):
                _, _, rate = mime.partition("rate=")
                state.held.append((data, int(rate) if rate.isdigit() else DEFAULT_RATE))
                state.spoke = True
        if self._may_play_now(state):
            self._release(state)

    def _interrupted(self, state: _SessionState) -> None:
        if self._speaker is not None:
            self._speaker.flush()
        state.held, state.request_done = [], True
        state.said = []
        if state.turn_stop is not None:
            state.turn_stop.set()
        self._flush_heard(state)
        if state.busy:
            self._cb.on_log("Interrupted.", "metric")

    def _turn_complete(self, state: _SessionState) -> None:
        self._release(state)
        self._hushed = False
        state.request_done = True
        state.turn_ended_at = time.monotonic()
        self._flush_heard(state)
        said = "".join(state.said).strip()
        state.said = []
        if said:
            self._cb.on_log(said, "said")
            # A muted reply to a command can still be a question back to the user: show it.
            if reply_kind(state.request) == "command" and said.endswith(("?", "؟")):
                self._cb.on_log(said, "answer")
        if not state.busy:
            self._cb.on_state(AgentState.LISTENING)

    async def _receive(self, session, stop, state: _SessionState, streamer) -> None:
        loop = asyncio.get_running_loop()
        empty = 0
        while True:
            received = False
            async for message in session.receive():
                received = True
                empty = 0
                update = getattr(message, "session_resumption_update", None)
                if update is not None and getattr(update, "new_handle", None):
                    state.handle = update.new_handle
                if getattr(message, "go_away", None) is not None:
                    raise _Reconnect()
                content = getattr(message, "server_content", None)
                if content is not None:
                    heard = getattr(content, "input_transcription", None)
                    if heard is not None and getattr(heard, "text", None):
                        state.heard.append(heard.text)
                        self._note_request(state, heard.text)
                        state.last_activity = time.monotonic()
                    said = getattr(content, "output_transcription", None)
                    if said is not None and getattr(said, "text", None):
                        state.said.append(said.text)
                    if getattr(content, "interrupted", False):
                        self._interrupted(state)
                    else:
                        self._play(content, state)
                cancellation = getattr(message, "tool_call_cancellation", None)
                if cancellation is not None and getattr(cancellation, "ids", None):
                    self._interrupted(state)
                call = getattr(message, "tool_call", None)
                if call is not None and call.function_calls:
                    await self._begin_tools(session, call, stop, state, streamer, loop)
                if content is not None and getattr(content, "turn_complete", False):
                    self._turn_complete(state)
            if not received:
                empty += 1
                if empty > 40:
                    raise _Reconnect()
                await asyncio.sleep(0.1)

    async def _begin_tools(self, session, call, stop, state: _SessionState, streamer, loop) -> None:
        self._flush_heard(state)
        state.turn_ended_at = 0.0
        if state.tool_task is not None and not state.tool_task.done():
            if state.turn_stop is not None:
                state.turn_stop.set()
            try:
                await asyncio.wait_for(asyncio.shield(state.tool_task), timeout=3.0)
            except Exception:
                state.tool_task.cancel()
        state.turn_stop = LinkedEvent(stop)
        state.tool_task = asyncio.create_task(
            self._run_tools(session, list(call.function_calls), state.turn_stop, state, streamer, loop)
        )

    async def _run_tools(self, session, calls, turn_stop: LinkedEvent, state: _SessionState, streamer, loop) -> None:
        settings = self._settings
        agent = self._agent
        cb = self._cb
        state.busy = True
        state.turns += 1
        state.actions_since_speech += 1
        model_wait = time.monotonic() - state.sent_at
        acted_at = time.monotonic()
        if state.voice_at:
            cb.on_log(f"reaction: {acted_at - state.voice_at:.1f}s from the end of your words to the first action", "metric")
            state.voice_at = 0.0
        pending: list = []
        screen_responses: list = []
        changed = False
        wants_frame = False
        halted = False
        executed = 0
        over_limit = state.actions_since_speech > settings.max_steps
        only_done = True
        try:
            for call in calls:
                if turn_stop.is_set():
                    return
                name = call.name or ""
                args = dict(call.args or {})
                if name == "done":
                    message = str(args.get("message") or "Done.").strip()
                    state.echo = state.echo or state.spoke
                    cb.on_log(message, "answer")
                    pending.append((call.id, name, {"status": "ok"}))
                    continue
                only_done = False
                state.spoke = False
                if name not in QUIET_TOOLS:
                    state.acted = True
                if over_limit:
                    response = {"status": "blocked", "detail": "Step limit reached. Stop acting and wait for the user's next instruction."}
                elif halted:
                    response = {"status": "skipped", "detail": "An earlier action in this turn did not succeed."}
                elif executed >= settings.max_batch:
                    response = {"status": "skipped", "detail": f"Too many actions at once. The limit is {settings.max_batch}."}
                else:
                    outcome = await loop.run_in_executor(None, agent.executor.execute, name, args, cb, turn_stop)
                    executed += 1
                    changed = changed or outcome.screen_changed
                    wants_frame = wants_frame or outcome.wants_frame
                    response = dict(outcome.result)
                    if outcome.screen_changed:
                        screen_responses.append(response)
                    if response.get("status") != "ok":
                        halted = True
                    if agent.executor.screen_used:
                        streamer.activate()
                pending.append((call.id, name, response))
            if turn_stop.is_set():
                return
            action_time = time.monotonic() - acted_at
            frame_time = 0.0
            if changed or wants_frame:
                cb.on_state(AgentState.WATCHING)
                frame_started = time.monotonic()
                try:
                    moved = await streamer.push_fresh(settle=changed)
                except ScreenViewDenied:
                    moved = True
                    for response in screen_responses:
                        response["note"] = "Screen view is paused, so there is no fresh frame."
                frame_time = time.monotonic() - frame_started
                if changed and not moved:
                    state.still += 1
                    advice = (
                        f"The screen has not changed after {state.still} attempts in a row. Do not repeat the same action. "
                        "Aim at the control itself, use read_ui and click_element, press a keyboard shortcut, or tell the user what is blocking you."
                        if state.still >= 2
                        else "The screen did not visibly change. The click may have missed. Re-read the frame and the grid labels, then correct the coordinates."
                    )
                    for response in screen_responses:
                        response["screen_changed"] = False
                        response["note"] = advice
                elif changed:
                    state.still = 0
            if turn_stop.is_set():
                return
            responses = [types.FunctionResponse(id=call_id, name=name, response=body) for call_id, name, body in pending]
            await session.send_tool_response(function_responses=responses)
            state.sent_at = time.monotonic()
            state.done = state.done or any(name == "done" for _, name, _ in pending)
            if not only_done:
                cb.on_log(f"step {state.turns}: model {model_wait:.1f}s, action {action_time:.1f}s, frame {frame_time:.1f}s", "metric")
            cb.on_state(AgentState.LISTENING if only_done else AgentState.THINKING)
        except StopRequested:
            return
        except FailSafeTriggered:
            cb.on_log("Failsafe triggered: the mouse reached a screen corner.", "warn")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("Tool handling failed")
            cb.on_log(f"Tool error: {type(exc).__name__}: {exc}", "warn")
        finally:
            state.busy = False
