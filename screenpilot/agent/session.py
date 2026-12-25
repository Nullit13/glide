from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from google.genai import errors, types

from screenpilot.agent.declarations import friendly_error
from screenpilot.config import Settings
from screenpilot.agent.live import LiveAgent, _FrameStreamer, _Reconnect
from screenpilot.models import (
    AgentError,
    AgentState,
    FailSafeTriggered,
    LiveUnavailable,
    ScreenViewDenied,
    StopRequested,
)
from screenpilot.desktop.mic import SAMPLE_RATE, EndOfSpeechDetector, MicStream, rms_level

log = logging.getLogger("screenpilot")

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


class _SessionState:
    def __init__(self) -> None:
        self.handle: str | None = None
        self.connected = False
        self.heard: list[str] = []
        self.said: list[str] = []
        self.last_activity = time.monotonic()
        self.sent_at = time.monotonic()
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
    ) -> None:
        self._agent = agent
        self._settings = settings
        self._cb = callbacks
        self._mic_factory = mic_factory or (lambda: MicStream(device=settings.mic_device))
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
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-capture")
        tried: list[str] = []
        try:
            for model, version in agent._candidates():
                client = agent._get_client(version)
                label = f"{model} on {version or 'default'} API"
                attempts = 0
                while True:
                    try:
                        await self._connected(client, model, stop, state, pool, queue)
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
            raise LiveUnavailable(f"HTTP 404 on every Live endpoint tried ({len(tried)} options, {agent._versions()}). Run python -m screenpilot.diagnostics.live_check for details")
        finally:
            mic.stop()
            pool.shutdown(wait=False)

    async def _connected(self, client, model, stop, state: _SessionState, pool, queue) -> None:
        agent = self._agent
        cb = self._cb
        cb.on_state(AgentState.LISTENING)
        config = agent._live_config(state.handle, model)
        async with client.aio.live.connect(model=model, config=config) as session:
            state.session = session
            state.connected = True
            streamer = _FrameStreamer(agent, session, cb, stop, pool, strict=False)
            workers = [
                asyncio.create_task(self._receive(session, stop, state, streamer)),
                asyncio.create_task(self._pump_mic(session, queue, state)),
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

    async def _idle_watch(self, state: _SessionState) -> None:
        limit = self._settings.open_mic_idle_minutes * 60.0
        while True:
            await asyncio.sleep(0.5)
            if time.monotonic() - state.last_activity > limit:
                state.end_reason = f"Voice session closed after {self._settings.open_mic_idle_minutes:g} minutes without speech."
                return

    async def _pump_mic(self, session, queue: asyncio.Queue, state: _SessionState) -> None:
        settings = self._settings
        detector = EndOfSpeechDetector(settings.vad_threshold, settings.vad_end_ms)
        hybrid = settings.open_mic_vad == "hybrid"
        prebuffer: deque = deque(maxlen=8)
        streaming = not hybrid
        mime = f"audio/pcm;rate={SAMPLE_RATE}"

        async def send(chunk: bytes) -> None:
            await session.send_realtime_input(audio=types.Blob(data=chunk, mime_type=mime))

        while True:
            chunk = await queue.get()
            level = rms_level(chunk)
            self._cb.on_level(level)
            event = detector.update(level, time.monotonic() * 1000.0)
            if event == "start" or detector.speaking:
                state.last_activity = time.monotonic()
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

    def _interrupted(self, state: _SessionState) -> None:
        state.said = []
        if state.turn_stop is not None:
            state.turn_stop.set()
        self._flush_heard(state)
        if state.busy:
            self._cb.on_log("Interrupted.", "metric")

    def _turn_complete(self, state: _SessionState) -> None:
        self._flush_heard(state)
        said = "".join(state.said).strip()
        state.said = []
        if said:
            self._cb.on_log(said, "said")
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
                        state.last_activity = time.monotonic()
                    said = getattr(content, "output_transcription", None)
                    if said is not None and getattr(said, "text", None):
                        state.said.append(said.text)
                    if getattr(content, "interrupted", False):
                        self._interrupted(state)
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
                    cb.on_log(message, "answer")
                    pending.append((call.id, name, {"status": "ok"}))
                    continue
                only_done = False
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
