from __future__ import annotations

import asyncio
import json
import threading
import time
from importlib import metadata
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from google import genai
from google.genai import types

from glide import briefs as brief_store
from glide import config
from glide import profile as profile_store
from glide import websearch
from glide.connectors import tools as connector_tools
from glide.config import Settings
from glide.security.consent import ConsentGate
from glide.models import AgentCallbacks, AgentError, ScreenViewDenied, StopRequested
from glide.desktop.screen import Frame, ScreenController, frames_similar
from glide.agent.declarations import build_tool, media_resolution_value
from glide.agent.executor import ToolExecutor
from glide.agent.prompt import build_system_prompt


class _Reconnect(Exception):
    pass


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
                frame = await loop.run_in_executor(self._pool, controller.capture)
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
                frame = await loop.run_in_executor(self._pool, controller.capture_stable, self._stop, before)
            else:
                frame = await loop.run_in_executor(self._pool, controller.capture)
            await self._send(frame)
        finally:
            self._busy = False
        return before is None or not frames_similar(before, frame.thumb, 1.2)

    async def nudge(self) -> None:
        """Send the screen right now, so the model is up to date when you start talking."""
        if not self.active or self._busy or not self._agent.gate.granted:
            return
        try:
            frame = await asyncio.get_running_loop().run_in_executor(self._pool, self._agent.controller.capture)
            await self._send(frame)
        except Exception:
            pass  # only a head start: the regular stream reports real problems

    async def _send(self, frame: Frame) -> None:
        async with self._lock:
            await self._session.send_realtime_input(video=types.Blob(data=frame.jpeg, mime_type="image/jpeg"))
            self._last_thumb = frame.thumb


REMOTE_PROMPT = [
    "",
    "This instruction was typed by the user on their phone and arrives as text, not speech. They cannot see or hear this "
    "computer, so nothing you say aloud or draw reaches them. Carry it out, then call done with the complete result in its "
    "message, including anything you would otherwise speak or show in a panel.",
]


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
        self.remote = False  # the instruction is typed on a phone
        self._working_for: str | None = None
        self._working: tuple[str, str | None] | None = self._load_working() if client_factory is None else None

    def _load_working(self) -> tuple[str, str | None] | None:
        try:
            data = json.loads((config.USER_DIR / "live_endpoint.json").read_text(encoding="utf-8"))
            self._working_for = data.get("for")
            return str(data["model"]), (str(data["version"]) if data.get("version") else None)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_working(self) -> None:
        if self._client_factory is not None or self._working is None:
            return
        try:
            config.USER_DIR.mkdir(parents=True, exist_ok=True)
            (config.USER_DIR / "live_endpoint.json").write_text(
                json.dumps({"model": self._working[0], "version": self._working[1], "for": self._working_for}), encoding="utf-8"
            )
        except OSError:
            pass

    def remember_endpoint(self, model: str, version: str | None) -> None:
        """Try this model and API version first next time, instead of probing again."""
        if (self._working, self._working_for) == ((model, version), self.settings.live_model):
            return
        self._working, self._working_for = (model, version), self.settings.live_model
        self._save_working()

    def _get_client(self, version: str | None = None):
        if self._client_factory is not None:
            return self._client_factory(version)
        key = self.settings.api_key
        if not key:
            raise AgentError("The Gemini API key is missing. Add it in Settings.")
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
        if self._working in pairs and self._working_for in (None, self.settings.live_model):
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

    def _live_config(self, handle: str | None, model_name: str | None = None):
        settings = self.settings
        model_name = model_name or settings.live_model
        required = {
            "response_modalities": ["AUDIO"],
            "system_instruction": "\n".join([
                build_system_prompt(settings, self.executor.commands_enabled, self.executor.screen_task),
                *connector_tools.prompt_lines(self.executor.connectors),
                *brief_store.prompt_lines(self.executor.briefs),
                *profile_store.prompt_lines(self.executor.profile),
                *(REMOTE_PROMPT if self.remote else []),
            ]),
            "tools": [build_tool(settings.allow_control, self.executor.commands_enabled, self._behavior(model_name), settings.ui_automation, settings.annotations, connector_tools.specs(self.executor.connectors) + (websearch.SPECS if settings.web_search else []))],
        }
        detection: dict = {"silence_duration_ms": settings.open_mic_silence_ms, "prefix_padding_ms": 120}
        sensitivity = getattr(types, "EndSensitivity", None)
        if sensitivity is not None:
            detection["end_of_speech_sensitivity"] = sensitivity.END_SENSITIVITY_HIGH
        optional: dict = {
            "output_audio_transcription": types.AudioTranscriptionConfig(),
            "input_audio_transcription": types.AudioTranscriptionConfig(),
            "realtime_input_config": types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(**detection)
            ),
        }
        resolution = media_resolution_value(settings.media_resolution)
        if resolution is not None:
            optional["media_resolution"] = resolution
        if "extended" in model_name.lower():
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

    @staticmethod
    async def _watch(stop: threading.Event) -> None:
        while not stop.is_set():
            await asyncio.sleep(0.05)
        raise StopRequested()

