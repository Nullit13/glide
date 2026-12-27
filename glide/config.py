"""Settings live in one config.json inside the user's application data folder.

The file is created with defaults the first time Glide starts.
Set GLIDE_HOME to keep it somewhere else (portable installs, tests).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from glide import APP_NAME


def app_data_dir() -> Path:
    override = os.environ.get("GLIDE_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Roaming") / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / APP_NAME.lower()


USER_DIR = app_data_dir()

OLD_NAME = "ScreenPilot"  # what the app was called before
_CARRIED = ("config.json", "briefs.json", "profile.json", "live_endpoint.json", "connectors")


def old_data_dir() -> Path:
    return USER_DIR.with_name(OLD_NAME.lower() if USER_DIR.name.islower() else OLD_NAME)


def adopt_old_data() -> bool:
    """On the first start under the new name, copy the settings over. The old folder is left alone."""
    old = old_data_dir()
    if os.environ.get("GLIDE_HOME") or config_path().exists() or not (old / "config.json").is_file():
        return False
    USER_DIR.mkdir(parents=True, exist_ok=True)
    # config.json goes last: if copying stops halfway, the next start tries again
    for name in reversed(_CARRIED):
        source, target = old / name, USER_DIR / name
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True)
        elif source.is_file():
            shutil.copy2(source, target)
    return True


def config_path() -> Path:
    return USER_DIR / "config.json"


def log_path() -> Path:
    return USER_DIR / "glide.log"


CHOICES: dict[str, tuple[str, ...]] = {
    "confirm_mode": ("risky", "always", "never"),
    "command_mode": ("risky", "always", "never"),
    "command_shell": ("auto", "powershell", "cmd", "bash", "zsh", "sh"),
    "media_resolution": ("low", "medium", "high"),
    "live_stream": ("auto", "always", "lazy"),
    "live_tool_behavior": ("auto", "blocking", "non_blocking", "omit"),
    "open_mic_vad": ("server", "hybrid"),
    "game_level": ("easy", "medium", "hard"),
    "voice_mode": ("always", "sometimes", "never"),
}

RANGES: dict[str, tuple[float, float]] = {
    "max_steps": (1, 100),
    "max_batch": (1, 8),
    "vad_end_ms": (150, 2000),
    "vad_threshold": (0.005, 0.5),
    "open_mic_silence_ms": (100, 2000),
    "open_mic_idle_minutes": (0.01, 120.0),
    "annotation_seconds": (1.0, 120.0),
    "ui_max_items": (10, 200),
    "command_timeout": (1, 600),
    "command_output_limit": (500, 50000),
    "settle_min_seconds": (0.0, 3.0),
    "settle_max_seconds": (0.0, 8.0),
    "screen_index": (1, 16),
    "capture_max_dimension": (640, 3840),
    "jpeg_quality": (30, 95),
    "live_fps": (0.2, 1.0),
    "overlay_top_margin": (0, 200),
}


@dataclass
class Settings:
    api_key: str = ""
    live_model: str = "gemini-3.8-live"
    live_fallback_model: str = "gemini-3.1-flash-live-preview"

    confirm_mode: str = "risky"
    command_mode: str = "risky"
    auto_approve: bool = False
    allow_control: bool = True
    allow_commands: bool = True
    max_steps: int = 30
    max_batch: int = 4

    mic_device: str = ""
    open_mic_vad: str = "server"
    open_mic_silence_ms: int = 300
    open_mic_idle_minutes: float = 5.0
    vad_end_ms: int = 450
    vad_threshold: float = 0.05

    voice_mode: str = "sometimes"
    voice_interrupt: bool = False
    speaker_device: str = ""

    screen_index: int = 1
    capture_max_dimension: int = 1280
    jpeg_quality: int = 70
    media_resolution: str = "medium"
    grid_overlay: bool = True
    live_fps: float = 1.0
    live_stream: str = "auto"
    live_tool_behavior: str = "auto"
    settle_min_seconds: float = 0.25
    settle_max_seconds: float = 1.5

    command_shell: str = "auto"
    command_cwd: str = ""
    command_timeout: int = 60
    command_output_limit: int = 6000

    ui_automation: bool = True
    ui_max_items: int = 80
    annotations: bool = True
    annotation_seconds: float = 10.0
    game_level: str = "medium"
    game_auto_reply: bool = True

    web_search: bool = True

    kill_key: str = "esc"
    overlay_top_margin: int = 10

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    @property
    def screen_confirmation(self) -> str:
        return "never" if self.auto_approve else self.confirm_mode

    @property
    def command_confirmation(self) -> str:
        return "never" if self.auto_approve else self.command_mode

    def apply(self, values: dict) -> None:
        for item in fields(self):
            if item.name in values:
                setattr(self, item.name, values[item.name])
        self.normalize()

    def normalize(self) -> None:
        """Repair anything a hand-edited file could get wrong."""
        for item in fields(self):
            name, default = item.name, item.default
            value = getattr(self, name)
            if isinstance(default, bool):
                if isinstance(value, str):
                    value = value.strip().lower() in {"1", "true", "yes", "on"}
                value = bool(value)
            elif isinstance(default, (int, float)):
                try:
                    value = type(default)(value)
                except (TypeError, ValueError, OverflowError):
                    value = default
                if value != value:
                    value = default
                if name in RANGES:
                    low, high = RANGES[name]
                    value = type(default)(max(low, min(high, value)))
            else:
                value = "" if value is None else str(value).strip()
                if name in CHOICES:
                    value = value.lower() if value.lower() in CHOICES[name] else default
                elif not value:
                    value = default
            setattr(self, name, value)
        self.kill_key = self.kill_key.lower()
        self.settle_max_seconds = max(self.settle_max_seconds, self.settle_min_seconds)


def save_settings(settings: Settings) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")
    if sys.platform != "win32":
        temporary.chmod(0o600)
    os.replace(temporary, path)
    return path


def reload_settings(settings: Settings) -> str:
    """Refresh `settings` in place from disk. Returns a problem description, or ""."""
    path = config_path()
    try:
        if not path.exists():
            save_settings(settings)
            return ""
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("the top level must be an object")
    except (OSError, ValueError) as exc:
        return f"Could not read {path}: {exc}"
    if "voice_mode" not in data and data.get("voice_replies") is False:
        data["voice_mode"] = "never"  # the old on/off switch
    settings.apply({**asdict(Settings()), **data})
    return ""


def load_settings() -> Settings:
    settings = Settings()
    reload_settings(settings)
    return settings


def reset_settings(settings: Settings) -> None:
    settings.apply({**asdict(Settings()), "api_key": settings.api_key})
    save_settings(settings)
