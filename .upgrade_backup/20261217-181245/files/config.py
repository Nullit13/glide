from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from dotenv import load_dotenv

APP_NAME = "ScreenPilot"
APP_DIR = Path(__file__).resolve().parent
USER_DIR = Path.home() / ".screenpilot"
OVERRIDES_FILE = USER_DIR / "settings.json"
LOG_FILE = USER_DIR / "screenpilot.log"

DEFAULT_MODEL = "gemini-3.5-flash"
DEFAULT_FALLBACK_MODEL = "gemini-2.5-flash"
CONFIRM_MODES = ("risky", "always", "never")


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


@dataclass
class Settings:
    api_key: str = ""
    model: str = DEFAULT_MODEL
    fallback_model: str = DEFAULT_FALLBACK_MODEL
    thinking_level: str = ""
    temperature: float | None = None
    max_steps: int = 30
    confirm_mode: str = "risky"
    allow_control: bool = True
    settle_seconds: float = 0.9
    screen_index: int = 1
    capture_max_dimension: int = 1440
    jpeg_quality: int = 80
    screenshot_history: int = 3
    kill_key: str = "esc"
    overlay_width: int = 700
    overlay_top_margin: int = 10

    EDITABLE: ClassVar[tuple[str, ...]] = ("model", "confirm_mode", "max_steps", "allow_control")

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    def editable_values(self) -> dict:
        return {name: getattr(self, name) for name in self.EDITABLE}

    def apply(self, values: dict) -> None:
        for name in self.EDITABLE:
            if name in values:
                setattr(self, name, values[name])
        self.normalize()

    def normalize(self) -> None:
        self.model = str(self.model).strip() or DEFAULT_MODEL
        self.confirm_mode = str(self.confirm_mode).strip().lower()
        if self.confirm_mode not in CONFIRM_MODES:
            self.confirm_mode = "risky"
        try:
            self.max_steps = int(self.max_steps)
        except (TypeError, ValueError):
            self.max_steps = 30
        self.max_steps = max(1, min(100, self.max_steps))
        self.allow_control = bool(self.allow_control)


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
        temperature=temperature,
        max_steps=_number("MAX_STEPS", 30, 1, 100, int),
        confirm_mode=_text("CONFIRM_MODE", "risky").lower(),
        allow_control=_flag("ALLOW_CONTROL", True),
        settle_seconds=_number("ACTION_SETTLE_SECONDS", 0.9, 0.2, 5.0, float),
        screen_index=_number("SCREEN_INDEX", 1, 1, 16, int),
        capture_max_dimension=_number("CAPTURE_MAX_DIMENSION", 1440, 640, 3840, int),
        jpeg_quality=_number("JPEG_QUALITY", 80, 40, 95, int),
        screenshot_history=_number("SCREENSHOT_HISTORY", 3, 1, 8, int),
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
    except FileNotFoundError:
        pass
    except OSError:
        pass
    settings.apply(_from_env().editable_values())


def load_settings() -> Settings:
    load_dotenv(APP_DIR / ".env")
    load_dotenv(Path.cwd() / ".env")
    settings = _from_env()
    settings.apply(read_overrides())
    return settings
