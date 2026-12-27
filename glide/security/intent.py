from __future__ import annotations

import re

_SCREEN_WORDS = re.compile(r"\b(mous\w*|keyb\w*|cursor|click\w*|double.?click\w*)\b", re.IGNORECASE)


def wants_screen_control(task: str) -> bool:
    return bool(_SCREEN_WORDS.search(task or ""))
