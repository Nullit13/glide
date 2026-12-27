from __future__ import annotations

import copy
import json
import os
import re
import sys
from pathlib import Path

from glide import config
from glide.connectors.templates import TEMPLATES

PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")


def folder() -> Path:
    return config.USER_DIR / "connectors"


def slug(name: str) -> str:
    return re.sub(r"[^\w]+", "-", name.strip().lower()).strip("-_")[:40] or "connector"


def normalize(data: dict) -> dict:
    """Repair anything a hand-edited file could get wrong."""
    def table(value) -> dict:
        return value if isinstance(value, dict) else {}

    return {
        "name": str(data.get("name") or "Connector").strip(),
        "type": data.get("type") if data.get("type") in ("gmail", "calendar") else "custom",
        "enabled": data.get("enabled") is True,
        "instructions": str(data.get("instructions") or "").strip(),
        "settings": {str(k): str(v).strip() for k, v in table(data.get("settings")).items()},
        "actions": {str(k): v for k, v in table(data.get("actions")).items() if isinstance(v, dict)},
    }


def load_all() -> tuple[dict[str, dict], list[str]]:
    """Every connector by id, plus a message for each file that could not be read."""
    found: dict[str, dict] = {}
    problems: list[str] = []
    for path in sorted(folder().glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("the top level must be an object")
        except (OSError, ValueError) as exc:
            problems.append(f"Connector file {path.name} could not be read: {exc}")
            continue
        found[path.stem] = normalize(data)
    return found, problems


def save(key: str, data: dict) -> Path:
    path = folder() / f"{key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(normalize(data), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if sys.platform != "win32":
        temporary.chmod(0o600)  # may hold tokens or an app password
    os.replace(temporary, path)
    return path


def create(template: str) -> str:
    data = copy.deepcopy(TEMPLATES[template])
    base = key = slug(data["name"])
    number = 2
    while (folder() / f"{key}.json").exists():
        key = f"{base}-{number}"
        number += 1
    save(key, data)
    return key


def delete(key: str) -> None:
    (folder() / f"{key}.json").unlink(missing_ok=True)


def action_params(connector: dict, action: dict) -> list[str]:
    """Placeholders the model has to fill: every one that is not a saved setting."""
    text = json.dumps([action.get("command"), action.get("http")])
    return sorted(set(PLACEHOLDER.findall(text)) - set(connector["settings"]))
