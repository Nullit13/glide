"""telegram.json in the app data folder: the bot token and the one account allowed to use it."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from glide import config

DEFAULTS = {"enabled": False, "token": "", "owner_id": 0, "owner_name": "", "ask_first": True}


def path() -> Path:
    return config.USER_DIR / "telegram.json"


def load() -> dict:
    data = dict(DEFAULTS)
    try:
        saved = json.loads(path().read_text(encoding="utf-8-sig"))
        data.update({key: saved[key] for key in DEFAULTS if key in saved and isinstance(saved[key], type(DEFAULTS[key]))})
    except (OSError, ValueError, TypeError):
        pass
    return data


def save(data: dict) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({key: data.get(key, value) for key, value in DEFAULTS.items()}, indent=2) + "\n", encoding="utf-8")
    if sys.platform != "win32":
        temporary.chmod(0o600)
    os.replace(temporary, target)
