from __future__ import annotations

import json
import os
import time

from screenpilot import config

LIMIT = 2_000_000


def record(entry: dict) -> None:
    if os.environ.get("SCREENPILOT_NO_STEPLOG"):
        return
    try:
        config.USER_DIR.mkdir(parents=True, exist_ok=True)
        path = config.USER_DIR / "steps.jsonl"
        if path.exists() and path.stat().st_size > LIMIT:
            lines = path.read_text(encoding="utf-8").splitlines()
            path.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
        entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass
