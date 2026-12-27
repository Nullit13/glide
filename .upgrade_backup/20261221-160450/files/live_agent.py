from __future__ import annotations

import asyncio
import json
import threading
import time
from importlib import metadata
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from google import genai
from google.genai import errors, types

from config import USER_DIR, Settings
from consent import ConsentGate
from gemini_agent import build_system_prompt, build_tool, friendly_error, media_resolution_value
from models import (
    AgentCallbacks,
    AgentError,
    AgentResult,
    AgentState,
    LiveUnavailable,
    ScreenViewDenied,
    StopRequested,
)
from screen_controller import Frame, ScreenController, frames_similar
from tool_executor import ToolExecutor


class _Reconnect(Exception):
    pass


class _LiveState:
    def __init__(self) -> None:
        self.handle: str | None = None
        self.task_sent = False
        self.executed = 0
        self.turns = 0
        self.nudges = 0
        self.empty = 0
        self.still = 0
        self.sent_at = time.monotonic()
        self.speech: list[str] = []
        self.result: AgentResult | None = None


class _FrameStreamer:
    def __init__(self, agent: "LiveAgent", session, cb: AgentCallbacks, stop: threading.Event, pool: ThreadPoolExecutor, strict: bool = True) -> None:
        settings = agent.settings
        self._strict = strict
        self._agent = agent
        self._session = session
        self._cb = cb
        self._stop = stop
        self._pool = pool
        self._last_thumb: bytes | None = None
        self._busy = False
        self._lock = asyncio.Lock()
        self.active = settings.live_stream == "always" or (settings.live_stream == "auto" and agent.gate.granted)

    def activate(self) -> None:
        self.active = True

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        interval = 1.0 / self._agent.settings.live_fps
        controller = self._agent.controller
        while True:
            await asyncio.sleep(interval)
            if self._stop.is_set():
                raise StopRequested()
            if not self.active or self._busy:
                continue
            if not self._agent.gate.granted:
                if self._strict and self._agent.executor.screen_used:
                    raise ScreenViewDenied("Screen viewing was turned off.")
                continue
            try:
                frame = await loop.run_in_executor(self._pool, controller.capture, True)
            except ScreenViewDenied:
                if self._strict and self._agent.executor.screen_used:
                    raise
                continue
            if self._last_thumb is not None and frames_similar(self._last_thumb, frame.thumb, 1.0):
                continue
            await self._send(frame)

    async def push_fresh(self, settle: bool) -> bool:
        loop = asyncio.get_running_loop()
        controller = self._agent.controller
        before = self._last_thumb
        self._busy = True
        try:
            if settle:
                frame = await loop.run_in_executor(self._pool, controller.capture_stable, self._stop, True)
            else:
                frame = await loop.run_in_executor(self._pool, controller.capture, True)
            await self._send(frame)
        finally:
            self._busy = False
        return before is None or not frames_similar(before, frame.thumb, 1.2)

    async def _send(self, frame: Frame) -> None:
        async with self._lock:
            await self._session.send_realtime_input(video=types.Blob(data=frame.jpeg, mime_type="image/jpeg"))
            self._last_thumb = frame.thumb


class LiveAgent:
    def __init__(
        self,
        settings: Settings,
        controller: ScreenController,
        gate: ConsentGate,
        client_factory: Callable[[], object] | None = None,
    ) -> None:
        self.settings = settings
        self.controller = controller
        self.gate = gate
        self.executor = ToolExecutor(settings, controller, gate)
        self._client_factory = client_factory
        self._clients: dict = {}
        self._working: tuple[str, str | None] | None = self._load_working() if client_factory is None else None
        self._unavailable_until = 0.0

    @staticmethod
    def _load_working() -> tuple[str, str | None] | None:
        try:
            data = json.loads((USER_DIR / "live_endpoint.json").read_text(encoding="utf-8"))
            return str(data["model"]), (str(data["version"]) if data.get("version") else None)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_working(self) -> None:
        if self._client_factory is not None or self._working is None:
            return
        try:
            USER_DIR.mkdir(parents=True, exist_ok=True)
            (USER_DIR / "live_endpoint.json").write_text(
                json.dumps({"model": self._working[0], "version": self._working[1]}), encoding="utf-8"
            )
        except OSError:
            pass
    def _get_client(self, version: str | None = None):
        if self._client_factory is not None:
            return self._client_factory(version)
        key = self.settings.api_key
        if not key:
            raise AgentError("GEMINI_API_KEY is missing. Add it to your .env file and restart ScreenPilot.")
        cached = self._clients.get((key, version))
        if cached is None:
            options = types.HttpOptions(api_version=version) if version else None
            cached = genai.Client(api_key=key, http_options=options)
            self._clients[(key, version)] = cached
        return cached

    def _candidates(self) -> list[tuple[str, str | None]]:
        models = [self.settings.live_model]
        fallback = self.settings.live_fallback_model
        if fallback and fallback not in models:
            models.append(fallback)
        pairs = [(model, version) for model in models for version in (None, "v1alpha")]
        if self._working in pairs:
            pairs.remove(self._working)
            pairs.insert(0, self._working)
        return pairs

    @staticmethod
    def _is_missing(exc: BaseException) -> bool:
        lowered = str(exc).lower()
        return getattr(exc, "code", None) == 404 or "http 404" in lowered or "404" in lowered and "not found" in lowered

    @staticmethod
    def _versions() -> str:
        parts = []
        for name in ("google-genai", "websockets"):
            try:
                parts.append(f"{name} {metadata.version(name)}")
            except metadata.PackageNotFoundError:
                parts.append(f"{name} missing")
        return ", ".join(parts)

    def _behavior(self, model_name: str | None = None):
        behavior = getattr(types, "Behavior", None)
        if behavior is None:
            return None
        choice = self.settings.live_tool_behavior
        model = (model_name or self.settings.live_model).lower()
        if choice == "omit":
            return None
        if choice == "non_blocking":
            return behavior.NON_BLOCKING
        if choice == "blocking":
            return behavior.BLOCKING
        if "extended" in model or "3.1" in model or "2.5" in model:
            return None
        return behavior.BLOCKING

    def _live_config(self, handle: str | None, model_name: str | None = None, voice: bool = False):
        settings = self.settings
        model_name = model_name or settings.live_model
        audio = voice or settings.live_response == "audio"
        required = {
            "response_modalities": ["AUDIO" if audio else "TEXT"],
            "system_instruction": build_system_prompt(settings, True, self.executor.commands_enabled, self.executor.screen_task, voice),
            "tools": [build_tool(settings.allow_control, self.executor.commands_enabled, self._behavior(model_name), settings.ui_automation)],
        }
        optional: dict = {}
        if audio:
            optional["output_audio_transcription"] = types.AudioTranscriptionConfig()
        if voice:
            optional["input_audio_transcription"] = types.AudioTranscriptionConfig()
            optional["realtime_input_config"] = types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    silence_duration_ms=settings.open_mic_silence_ms, prefix_padding_ms=120
                )
            )
        resolution = media_resolution_value(settings.media_resolution)
        if resolution is not None:
            optional["media_resolution"] = resolution
        if "extended" in model_name.lower() and settings.thinking != "default":
            optional["thinking_config"] = types.ThinkingConfig(thinking_level="low")
        optional["context_window_compression"] = types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow())
        optional["session_resumption"] = types.SessionResumptionConfig(handle=handle)
        keys = list(optional)
        while True:
            try:
                return types.LiveConnectConfig(**required, **{key: optional[key] for key in keys})
            except Exception:
                if not keys:
                    raise
                keys.pop()

    def run(self, task: str, cb: AgentCallbacks, stop: threading.Event) -> AgentResult:
        if time.monotonic() < self._unavailable_until:
            raise LiveUnavailable("Live mode failed a moment ago. Run live_check.py to see why.")
        self._get_client(None)
        self.executor.begin_run(task)
        return asyncio.run(self._main(task, cb, stop))

    async def _main(self, task: str, cb: AgentCallbacks, stop: threading.Event) -> AgentResult:
        state = _LiveState()
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="live-capture")
        tried: list[str] = []
        try:
            for model, version in self._candidates():
                client = self._get_client(version)
                label = f"{model} on {version or 'default'} API"
                attempts = 0
                while True:
                    try:
                        result = await self._connected(client, model, task, cb, stop, state, pool)
                        if self._working != (model, version):
                            self._working = (model, version)
                            self._save_working()
                        return result
                    except _Reconnect:
                        attempts += 1
                        if attempts > 3 or not state.handle:
                            raise AgentError("The live session ended unexpectedly. Try the task again.")
                        cb.on_log("Live session renewed.", "info")
                    except (StopRequested, ScreenViewDenied, AgentError):
                        raise
                    except Exception as exc:
                        if not state.task_sent and self._is_missing(exc):
                            tried.append(label)
                            cb.on_log(f"Live: {label} answered 404. Trying the next option.", "warn")
                            break
                        if isinstance(exc, errors.APIError):
                            message = friendly_error(exc, model)
                            if state.executed == 0:
                                raise LiveUnavailable(message) from exc
                            raise AgentError(message) from exc
                        if state.executed == 0 and state.handle is None:
                            raise LiveUnavailable(f"Could not use the live API: {type(exc).__name__}: {exc}") from exc
                        attempts += 1
                        if attempts > 3 or not state.handle:
                            raise AgentError(f"The live session failed: {type(exc).__name__}: {exc}") from exc
                        cb.on_log("Live connection dropped. Resuming…", "warn")
            self._unavailable_until = time.monotonic() + 120.0
            raise LiveUnavailable(
                f"HTTP 404 on every Live endpoint tried ({len(tried)} options, {self._versions()}). "
                "Run live_check.py for details"
            )
        finally:
            pool.shutdown(wait=False)

    async def _connected(self, client, model, task, cb, stop, state: _LiveState, pool) -> AgentResult:
        cb.on_state(AgentState.THINKING)
        config = self._live_config(state.handle, model)
        async with client.aio.live.connect(model=model, config=config) as session:
            streamer = _FrameStreamer(self, session, cb, stop, pool)
            if not state.task_sent:
                screen = (
                    "The screen is shared with you as live video."
                    if streamer.active
                    else "The screen is not shared yet. Call take_screenshot only if you need to see it."
                )
                text = (
                    f"User task: {task}\n\n{screen} Use run_command for anything the shell can do. "
                    "When the task is finished, or if it was only a question, call done with the result. " + self.executor.world_summary()
                )
                await session.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text=text)]), turn_complete=True
                )
                state.task_sent = True
            workers = [
                asyncio.create_task(self._receive(session, cb, stop, state, streamer)),
                asyncio.create_task(streamer.run()),
                asyncio.create_task(self._watch(stop)),
            ]
            try:
                done, _ = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for worker in workers:
                    worker.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
            for worker in done:
                if not worker.cancelled() and worker.exception() is not None:
                    raise worker.exception()
            if state.result is None:
                raise _Reconnect()
            return state.result

    @staticmethod
    async def _watch(stop: threading.Event) -> None:
        while not stop.is_set():
            await asyncio.sleep(0.05)
        raise StopRequested()

    @staticmethod
    def _collect_speech(content, state: _LiveState) -> None:
        transcription = getattr(content, "output_transcription", None)
        if transcription is not None and getattr(transcription, "text", None):
            state.speech.append(transcription.text)
        turn = getattr(content, "model_turn", None)
        if turn is not None and turn.parts:
            for part in turn.parts:
                if getattr(part, "text", None) and not getattr(part, "thought", False):
                    state.speech.append(part.text)

    async def _receive(self, session, cb, stop, state: _LiveState, streamer: _FrameStreamer) -> AgentResult:
        loop = asyncio.get_running_loop()
        while True:
            received = False
            async for message in session.receive():
                received = True
                state.empty = 0
                update = getattr(message, "session_resumption_update", None)
                if update is not None and getattr(update, "new_handle", None):
                    state.handle = update.new_handle
                if getattr(message, "go_away", None) is not None:
                    raise _Reconnect()
                usage = getattr(message, "usage_metadata", None)
                if usage is not None and getattr(usage, "total_token_count", None):
                    cb.on_log(f"session: {usage.total_token_count:,} tokens", "metric")
                content = getattr(message, "server_content", None)
                if content is not None:
                    self._collect_speech(content, state)
                    if getattr(content, "interrupted", False):
                        state.speech.clear()
                tool_call = getattr(message, "tool_call", None)
                if tool_call is not None and tool_call.function_calls:
                    if await self._handle_tool_call(session, tool_call, cb, stop, state, streamer, loop):
                        return state.result
                if content is not None and getattr(content, "turn_complete", False):
                    result = await self._turn_complete(session, cb, state)
                    if result is not None:
                        state.result = result
                        return result
            if not received:
                state.empty += 1
                if state.empty > 40:
                    raise _Reconnect()
                await asyncio.sleep(0.1)

    async def _turn_complete(self, session, cb, state: _LiveState) -> AgentResult | None:
        spoken = "".join(state.speech).strip()
        state.speech = []
        if spoken:
            cb.on_log(spoken, "info")
        if state.nudges < 2:
            state.nudges += 1
            nudge = "Continue with the tools. If the task is finished, or this was only a question, call done with the result."
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=nudge)]), turn_complete=True
            )
            return None
        return AgentResult(True, spoken or "Finished.", state.turns)

    async def _handle_tool_call(self, session, tool_call, cb, stop, state: _LiveState, streamer, loop) -> bool:
        settings = self.settings
        state.nudges = 0
        state.turns += 1
        model_wait = time.monotonic() - state.sent_at
        acted_at = time.monotonic()
        if state.turns > settings.max_steps:
            state.result = AgentResult(
                False, f"I reached the limit of {settings.max_steps} steps without finishing. You can raise it in Settings.", state.turns
            )
            return True
        pending = []
        screen_responses = []
        changed = False
        wants_frame = False
        halted = False
        executed = 0
        for call in tool_call.function_calls:
            name = call.name or ""
            args = dict(call.args or {})
            if name == "done":
                state.result = AgentResult(bool(args.get("success", True)), str(args.get("message") or "Done.").strip(), state.turns)
                return True
            if halted:
                response = {"status": "skipped", "detail": "An earlier action in this turn did not succeed."}
            elif executed >= settings.max_batch:
                response = {"status": "skipped", "detail": f"Too many actions at once. The limit is {settings.max_batch}."}
            else:
                outcome = await loop.run_in_executor(None, self.executor.execute, name, args, cb, stop)
                executed += 1
                state.executed += 1
                changed = changed or outcome.screen_changed
                wants_frame = wants_frame or outcome.wants_frame
                response = dict(outcome.result)
                if outcome.screen_changed:
                    screen_responses.append(response)
                if response.get("status") != "ok":
                    halted = True
                if self.executor.screen_used:
                    streamer.activate()
            pending.append((call.id, name, response))
        action_time = time.monotonic() - acted_at
        frame_time = 0.0
        if changed or wants_frame:
            frame_started = time.monotonic()
            cb.on_state(AgentState.WATCHING)
            moved = await streamer.push_fresh(settle=changed)
            if changed and not moved:
                state.still += 1
                if state.still >= 2:
                    advice = (
                        f"The screen has not changed after {state.still} attempts in a row. Do not repeat the same action. "
                        "Aim at the icon or control itself instead of its label, select it and press Enter, use a keyboard shortcut, "
                        "or call focus_window first. If nothing works, call done and explain what is blocking you."
                    )
                else:
                    advice = "The screen did not visibly change. The click may have missed. Re-read the frame and the grid labels, then correct the coordinates."
                for response in screen_responses:
                    response["screen_changed"] = False
                    response["note"] = advice
            elif changed:
                state.still = 0
            frame_time = time.monotonic() - frame_started
        responses = [types.FunctionResponse(id=call_id, name=name, response=body) for call_id, name, body in pending]
        await session.send_tool_response(function_responses=responses)
        state.sent_at = time.monotonic()
        cb.on_log(f"step {state.turns}: model {model_wait:.1f}s, action {action_time:.1f}s, frame {frame_time:.1f}s", "metric")
        cb.on_state(AgentState.THINKING)
        return False
