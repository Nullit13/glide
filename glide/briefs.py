"""Briefs: named routines the user describes in plain words, run by saying their name."""

from __future__ import annotations

import json
import os

from glide import config

DEFAULT = [{
    "name": "Morning brief",
    "description": (
        "Show today's calendar as a timeline. Check my last 5 emails and show the important ones in a list. "
        "Then tell me out loud, in a few sentences, what matters today."
    ),
}]


def path():
    return config.USER_DIR / "briefs.json"


def load() -> tuple[list[dict], str]:
    """The briefs, and a problem description when the file cannot be read."""
    try:
        data = json.loads(path().read_text(encoding="utf-8-sig"))
        if not isinstance(data, list):
            raise ValueError("the top level must be a list")
    except FileNotFoundError:
        return [dict(item) for item in DEFAULT], ""
    except (OSError, ValueError) as exc:
        return [], f"Briefs file could not be read: {exc}"
    return [
        {"name": str(item.get("name", "")).strip(), "description": str(item.get("description", "")).strip()}
        for item in data if isinstance(item, dict) and str(item.get("name", "")).strip()
    ], ""


def save(items: list[dict]) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, target)


def prompt_lines(items: list[dict]) -> list[str]:
    if not items:
        return []
    lines = [
        "", "Briefs the user wrote. When they ask for one, in any wording or language, do every step with your tools, "
        "show the results with show_panel (one panel per topic), and speak a short summary if your voice is on. "
        "A brief is a request to be told, so speaking is expected. If a step needs a connector that is not available, "
        "say which one and do the rest.",
    ]
    lines += [f"- {item['name']}: {item['description']}" for item in items]
    return lines
