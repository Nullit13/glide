from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from dotenv import load_dotenv

APP_NAME = "ScreenPilot"
APP_VERSION = "2.3.0"
APP_DIR = Path(__file__).resolve().parent
USER_DIR = Path.home() / ".screenpilot"
OVERRIDES_FILE = USER_DIR / "settings.json"
LOG_FILE = USER_DIR / "screenpilot.log"

DEFAULT_MODEL = "gemini-3.5-flash"
DEFAULT_FALLBACK_MODEL = "gemini-2.5-flash"
DEFAULT_LIVE_MODEL = "gemini-3.8-live"
DEFAULT_LIVE_FALLBACK_MODEL = "gemini-3.1-flash-live-preview"
CONFIRM_MODES = ("risky", "always", "never")
AGENT_MODES = ("screenshot", "live")
MEDIA_RESOLUTIONS = ("low", "medium", "high")
IMAGE_FORMATS = ("auto", "jpeg", "webp")
LIVE_RESPONSES = ("audio", "text")
LIVE_STREAMS = ("auto", "always", "lazy")
LIVE_BEHAVIORS = ("auto", "blocking", "non_blocking", "omit")
THINKING_MODES = ("default", "low", "off")
GRID_MODES = ("auto", "on", "off")
SPEED_MODES = ("fast", "human")
INPUT_MODES = ("text", "audio")
VAD_MODES = ("server", "hybrid")
SHELLS = ("auto", "powershell", "cmd", "bash", "zsh", "sh")


def _text(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value is None:
        return default
    value = value.strip()
    return value if value else default


def _number(name: str, default, low, high, cast):
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = cast(raw.strip())
    except ValueError:
        return default
    return max(low, min(high, value))


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _choice(value: str, allowed: tuple[str, ...], default: str) -> str:
    value = str(value).strip().lower()
    return value if value in allowed else default


@dataclass
class Settings:
    api_key: str = ""
    model: str = DEFAULT_MODEL
    fallback_model: str = DEFAULT_FALLBACK_MODEL
    thinking_level: str = ""
    thinking: str = "low"
    grid_overlay: str = "auto"
    temperature: float | None = None
    max_output_tokens: int = 2048
    media_resolution: str = "medium"
    max_steps: int = 30
    agent_mode: str = "screenshot"
    confirm_mode: str = "risky"
    command_mode: str = "risky"
    auto_approve: bool = False
    allow_control: bool = True
    allow_commands: bool = True
    command_shell: str = "auto"
    action_speed: str = "fast"
    input_mode: str = "text"
    open_mic_vad: str = "server"
    vad_end_ms: int = 450
    vad_threshold: float = 0.05
    open_mic_silence_ms: int = 500
    open_mic_idle_minutes: float = 5.0
    mic_device: str = ""
    ui_automation: bool = True
    ui_max_items: int = 80
    command_cwd: str = ""
    command_timeout: int = 60
    command_output_limit: int = 6000
    settle_min_seconds: float = 0.25
    settle_max_seconds: float = 1.5
    max_batch: int = 4
    screen_index: int = 1
    capture_max_dimension: int = 1280
    jpeg_quality: int = 70
    image_format: str = "auto"
    screenshot_history: int = 2
    live_model: str = DEFAULT_LIVE_MODEL
    live_fallback_model: str = DEFAULT_LIVE_FALLBACK_MODEL
    live_response: str = "audio"
    live_fps: float = 1.0
    live_stream: str = "auto"
    live_tool_behavior: str = "auto"
    live_fallback: bool = True
    kill_key: str = "esc"
    overlay_width: int = 700
    overlay_top_margin: int = 10

    EDITABLE: ClassVar[tuple[str, ...]] = (
        "model",
        "thinking",
        "agent_mode",
        "action_speed",
        "input_mode",
        "confirm_mode",
        "command_mode",
        "auto_approve",
        "max_steps",
        "allow_control",
        "allow_commands",
    )

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    @property
    def screen_confirmation(self) -> str:
        return "never" if self.auto_approve else self.confirm_mode

    @property
    def command_confirmation(self) -> str:
        return "never" if self.auto_approve else self.command_mode

    def editable_values(self) -> dict:
        return {name: getattr(self, name) for name in self.EDITABLE}

    def apply(self, values: dict) -> None:
        for name in self.EDITABLE:
            if name in values:
                setattr(self, name, values[name])
        self.normalize()

    def normalize(self) -> None:
        self.model = str(self.model).strip() or DEFAULT_MODEL
        self.live_model = str(self.live_model).strip() or DEFAULT_LIVE_MODEL
        if str(self.confirm_mode).strip().lower() == "auto":
            self.confirm_mode = "never"
            self.auto_approve = True
        if str(self.command_mode).strip().lower() == "auto":
            self.command_mode = "never"
            self.auto_approve = True
        self.confirm_mode = _choice(self.confirm_mode, CONFIRM_MODES, "risky")
        self.command_mode = _choice(self.command_mode, CONFIRM_MODES, "risky")
        self.agent_mode = _choice(self.agent_mode, AGENT_MODES, "screenshot")
        self.thinking = _choice(self.thinking, THINKING_MODES, "low")
        self.grid_overlay = _choice(self.grid_overlay, GRID_MODES, "auto")
        self.action_speed = _choice(self.action_speed, SPEED_MODES, "fast")
        self.input_mode = _choice(self.input_mode, INPUT_MODES, "text")
        self.open_mic_vad = _choice(self.open_mic_vad, VAD_MODES, "server")
        self.mic_device = str(self.mic_device).strip()
        self.media_resolution = _choice(self.media_resolution, MEDIA_RESOLUTIONS, "medium")
        self.image_format = _choice(self.image_format, IMAGE_FORMATS, "auto")
        self.live_response = _choice(self.live_response, LIVE_RESPONSES, "audio")
        self.live_stream = _choice(self.live_stream, LIVE_STREAMS, "auto")
        self.live_tool_behavior = _choice(self.live_tool_behavior, LIVE_BEHAVIORS, "auto")
        self.command_shell = _choice(self.command_shell, SHELLS, "auto")
        try:
            self.max_steps = int(self.max_steps)
        except (TypeError, ValueError):
            self.max_steps = 30
        self.max_steps = max(1, min(100, self.max_steps))
        self.allow_control = bool(self.allow_control)
        self.allow_commands = bool(self.allow_commands)
        self.auto_approve = bool(self.auto_approve)
        self.max_batch = max(1, min(8, int(self.max_batch)))
        self.live_fps = max(0.2, min(1.0, float(self.live_fps)))
        if self.settle_max_seconds < self.settle_min_seconds:
            self.settle_max_seconds = self.settle_min_seconds


def _from_env() -> Settings:
    temperature = None
    raw_temperature = _text("GEMINI_TEMPERATURE")
    if raw_temperature:
        try:
            temperature = max(0.0, min(2.0, float(raw_temperature)))
        except ValueError:
            temperature = None
    settings = Settings(
        api_key=_text("GEMINI_API_KEY"),
        model=_text("GEMINI_MODEL", DEFAULT_MODEL),
        fallback_model=_text("GEMINI_FALLBACK_MODEL", DEFAULT_FALLBACK_MODEL),
        thinking_level=_text("GEMINI_THINKING_LEVEL").lower(),
        thinking=_text("GEMINI_THINKING", "low"),
        grid_overlay=_text("GRID_OVERLAY", "auto"),
        temperature=temperature,
        max_output_tokens=_number("GEMINI_MAX_OUTPUT_TOKENS", 2048, 256, 16384, int),
        media_resolution=_text("GEMINI_MEDIA_RESOLUTION", "medium"),
        max_steps=_number("MAX_STEPS", 30, 1, 100, int),
        agent_mode=_text("AGENT_MODE", "screenshot"),
        confirm_mode=_text("CONFIRM_MODE", "risky"),
        command_mode=_text("COMMAND_MODE", "risky"),
        auto_approve=_flag("AUTO_APPROVE", False),
        allow_control=_flag("ALLOW_CONTROL", True),
        allow_commands=_flag("ALLOW_COMMANDS", True),
        command_shell=_text("COMMAND_SHELL", "auto"),
        action_speed=_text("ACTION_SPEED", "fast"),
        input_mode=_text("INPUT_MODE", "text"),
        open_mic_vad=_text("OPEN_MIC_VAD", "server"),
        vad_end_ms=_number("VAD_END_MS", 450, 150, 2000, int),
        vad_threshold=_number("VAD_THRESHOLD", 0.05, 0.005, 0.5, float),
        open_mic_silence_ms=_number("OPEN_MIC_SILENCE_MS", 500, 100, 2000, int),
        open_mic_idle_minutes=_number("OPEN_MIC_IDLE_MINUTES", 5.0, 0.5, 120.0, float),
        mic_device=_text("MIC_DEVICE"),
        ui_automation=_flag("UI_AUTOMATION", True),
        ui_max_items=_number("UI_MAX_ITEMS", 80, 10, 200, int),
        command_cwd=_text("COMMAND_CWD"),
        command_timeout=_number("COMMAND_TIMEOUT", 60, 1, 600, int),
        command_output_limit=_number("COMMAND_OUTPUT_LIMIT", 6000, 500, 50000, int),
        settle_min_seconds=_number("SETTLE_MIN_SECONDS", 0.25, 0.05, 3.0, float),
        settle_max_seconds=_number("SETTLE_MAX_SECONDS", 1.5, 0.2, 8.0, float),
        max_batch=_number("MAX_BATCH", 4, 1, 8, int),
        screen_index=_number("SCREEN_INDEX", 1, 1, 16, int),
        capture_max_dimension=_number("CAPTURE_MAX_DIMENSION", 1280, 640, 3840, int),
        jpeg_quality=_number("JPEG_QUALITY", 70, 30, 95, int),
        image_format=_text("IMAGE_FORMAT", "auto"),
        screenshot_history=_number("SCREENSHOT_HISTORY", 2, 1, 8, int),
        live_model=_text("GEMINI_LIVE_MODEL", DEFAULT_LIVE_MODEL),
        live_fallback_model=_text("GEMINI_LIVE_FALLBACK_MODEL", DEFAULT_LIVE_FALLBACK_MODEL),
        live_response=_text("LIVE_RESPONSE", "audio"),
        live_fps=_number("LIVE_FPS", 1.0, 0.2, 1.0, float),
        live_stream=_text("LIVE_STREAM", "auto"),
        live_tool_behavior=_text("LIVE_TOOL_BEHAVIOR", "auto"),
        live_fallback=_flag("LIVE_FALLBACK", True),
        kill_key=_text("KILL_KEY", "esc").lower(),
        overlay_width=_number("OVERLAY_WIDTH", 700, 560, 1100, int),
        overlay_top_margin=_number("OVERLAY_TOP_MARGIN", 10, 0, 200, int),
    )
    settings.normalize()
    return settings


def read_overrides() -> dict:
    try:
        data = json.loads(OVERRIDES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {name: data[name] for name in Settings.EDITABLE if name in data}


def save_overrides(settings: Settings) -> None:
    USER_DIR.mkdir(parents=True, exist_ok=True)
    OVERRIDES_FILE.write_text(json.dumps(settings.editable_values(), indent=2), encoding="utf-8")


def reset_editable(settings: Settings) -> None:
    try:
        OVERRIDES_FILE.unlink()
    except OSError:
        pass
    settings.apply(_from_env().editable_values())


def load_settings() -> Settings:
    load_dotenv(APP_DIR / ".env")
    load_dotenv(Path.cwd() / ".env")
    settings = _from_env()
    settings.apply(read_overrides())
    return settings
