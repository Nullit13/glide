from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from google import genai
from google.genai import errors, types

from config import Settings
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
        self.speech: list[str] = []
        self.result: AgentResult | None = None


class _FrameStreamer:
    def __init__(self, agent: "LiveAgent", session, cb: AgentCallbacks, stop: threading.Event, pool: ThreadPoolExecutor) -> None:
        settings = agent.settings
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
                if self._agent.executor.screen_used:
                    raise ScreenViewDenied("Screen viewing was turned off.")
                continue
            try:
                frame = await loop.run_in_executor(self._pool, controller.capture, True)
            except ScreenViewDenied:
                if self._agent.executor.screen_used:
                    raise
                continue
            if self._last_thumb is not None and frames_similar(self._last_thumb, frame.thumb, 1.0):
                continue
            await self._send(frame)

    async def push_fresh(self, settle: bool) -> None:
        loop = asyncio.get_running_loop()
        controller = self._agent.controller
        self._busy = True
        try:
            if settle:
                frame = await loop.run_in_executor(self._pool, controller.capture_stable, self._stop, True)
            else:
                frame = await loop.run_in_executor(self._pool, controller.capture, True)
            await self._send(frame)
        finally:
            self._busy = False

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
        self._client = None
        self._client_key = ""

    def _get_client(self):
        if self._client_factory is not None:
            return self._client_factory()
        key = self.settings.api_key
        if not key:
            raise AgentError("GEMINI_API_KEY is missing. Add it to your .env file and restart ScreenPilot.")
        if self._client is None or key != self._client_key:
            self._client = genai.Client(api_key=key)
            self._client_key = key
        return self._client

    def _behavior(self):
        behavior = getattr(types, "Behavior", None)
        if behavior is None:
            return None
        choice = self.settings.live_tool_behavior
        model = self.settings.live_model.lower()
        if choice == "omit":
            return None
        if choice == "non_blocking":
            return behavior.NON_BLOCKING
        if choice == "blocking":
            return behavior.BLOCKING
        if "extended" in model or "3.1" in model or "2.5" in model:
            return None
        return behavior.BLOCKING

    def _live_config(self, handle: str | None):
        settings = self.settings
        audio = settings.live_response == "audio"
        required = {
            "response_modalities": ["AUDIO" if audio else "TEXT"],
            "system_instruction": build_system_prompt(settings, live=True),
            "tools": [build_tool(settings.allow_control, settings.allow_commands, self._behavior())],
        }
        optional: dict = {}
        if audio:
            optional["output_audio_transcription"] = types.AudioTranscriptionConfig()
        resolution = media_resolution_value(settings.media_resolution)
        if resolution is not None:
            optional["media_resolution"] = resolution
        if "extended" in settings.live_model.lower():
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
        client = self._get_client()
        self.executor.begin_run()
        return asyncio.run(self._main(client, task, cb, stop))

    async def _main(self, client, task: str, cb: AgentCallbacks, stop: threading.Event) -> AgentResult:
        state = _LiveState()
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="live-capture")
        attempts = 0
        try:
            while True:
                try:
                    return await self._connected(client, task, cb, stop, state, pool)
                except _Reconnect:
                    attempts += 1
                    if attempts > 3 or not state.handle:
                        raise AgentError("The live session ended unexpectedly. Try the task again.")
                    cb.on_log("Live session renewed.", "info")
                except (StopRequested, ScreenViewDenied, AgentError):
                    raise
                except errors.APIError as exc:
                    message = friendly_error(exc, self.settings.live_model)
                    if state.executed == 0:
                        raise LiveUnavailable(message) from exc
                    raise AgentError(message) from exc
                except Exception as exc:
                    if state.executed == 0 and state.handle is None:
                        raise LiveUnavailable(f"Could not use the live API: {type(exc).__name__}: {exc}") from exc
                    attempts += 1
                    if attempts > 3 or not state.handle:
                        raise AgentError(f"The live session failed: {type(exc).__name__}: {exc}") from exc
                    cb.on_log("Live connection dropped. Resuming…", "warn")
        finally:
            pool.shutdown(wait=False)

    async def _connected(self, client, task, cb, stop, state: _LiveState, pool) -> AgentResult:
        cb.on_state(AgentState.THINKING)
        config = self._live_config(state.handle)
        async with client.aio.live.connect(model=self.settings.live_model, config=config) as session:
            streamer = _FrameStreamer(self, session, cb, stop, pool)
            if not state.task_sent:
                screen = (
                    "The screen is shared with you as live video."
                    if streamer.active
                    else "The screen is not shared yet. Call take_screenshot only if you need to see it."
                )
                text = (
                    f"User task: {task}\n\n{screen} Use run_command for anything the shell can do. "
                    "When the task is finished, or if it was only a question, call done with the result."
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
        if state.turns > settings.max_steps:
            state.result = AgentResult(
                False, f"I reached the limit of {settings.max_steps} steps without finishing. You can raise it in Settings.", state.turns
            )
            return True
        responses = []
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
                response = outcome.result
                if response.get("status") != "ok":
                    halted = True
                if self.executor.screen_used:
                    streamer.activate()
            responses.append(types.FunctionResponse(id=call.id, name=name, response=response))
        if changed or wants_frame:
            cb.on_state(AgentState.WATCHING)
            await streamer.push_fresh(settle=changed)
        await session.send_tool_response(function_responses=responses)
        cb.on_state(AgentState.THINKING)
        return False
