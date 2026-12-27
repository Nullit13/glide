"""What the user chose to say about themselves."""

from __future__ import annotations

import json
import os

from glide import config

FIELDS = ("name", "age", "about")


def path():
    return config.USER_DIR / "profile.json"


def load() -> dict:
    try:
        data = json.loads(path().read_text(encoding="utf-8-sig"))
        return {key: str(data.get(key, "")).strip() for key in FIELDS}
    except (OSError, ValueError, AttributeError):
        return dict.fromkeys(FIELDS, "")


def save(values: dict) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({k: values.get(k, "") for k in FIELDS}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, target)


def prompt_lines(values: dict) -> list[str]:
    known = [f"- {key.title()}: {values[key][:2000]}" for key in FIELDS if values.get(key)]
    if not known:
        return []
    return ["", "About the user, written by them. Use it when it helps, and do not recite it unprompted.", *known]
