from __future__ import annotations

import re

from actions import normalize_keys
from models import Risk

_RISKY_TARGET = re.compile(
    r"\b(delete|remove|erase|wipe|format|uninstall|empty (the )?(trash|recycle bin)|clear (all|history|data|cache)|"
    r"send|submit|post|publish|pay|purchase|buy|checkout|place order|confirm order|transfer|withdraw|donate|"
    r"subscribe|sign out|log ?out|deactivate|close account|reset|install|grant|authorize|overwrite|discard|"
    r"shut ?down|restart)\b",
    re.IGNORECASE,
)

_SENSITIVE_FIELD = re.compile(
    r"(password|passcode|credit card|card number|cvv|cvc|security code|ssn|social security|\bpin\b|2fa|otp|"
    r"one-time|seed phrase|private key|secret)",
    re.IGNORECASE,
)

_RISKY_TEXT = re.compile(
    r"(rm\s+-[a-z]*r[a-z]*f|rm\s+-[a-z]*f[a-z]*r|\bsudo\b|\bmkfs\b|\bdd\s+if=|\bformat\s+[a-z]:|\bdel\s+/|"
    r"\brmdir\b|\bdrop\s+(table|database)\b|\bshutdown\b|remove-item|reg\s+delete|curl[^|]*\|\s*(sh|bash)|"
    r"iex\s*\(|:\(\)\s*\{)",
    re.IGNORECASE,
)

_RISKY_HOTKEYS = frozenset(
    frozenset(combo)
    for combo in (
        ("alt", "f4"),
        ("ctrl", "w"),
        ("ctrl", "shift", "w"),
        ("ctrl", "q"),
        ("cmd", "q"),
        ("cmd", "w"),
        ("cmd", "delete"),
        ("cmd", "backspace"),
        ("delete",),
        ("shift", "delete"),
        ("ctrl", "shift", "delete"),
        ("ctrl", "alt", "delete"),
        ("ctrl", "shift", "esc"),
        ("win", "r"),
        ("win", "l"),
        ("win", "x"),
    )
)

_UNCONFIRMED = frozenset({"wait", "done", "move_to"})


def assess(name: str, args: dict) -> Risk:
    target = str(args.get("target") or "")
    if name in {"click_at", "drag"} and _RISKY_TARGET.search(target):
        return Risk(True, f"“{target}” looks irreversible or sensitive.")
    if name == "type_text":
        text = str(args.get("text") or "")
        if _RISKY_TEXT.search(text):
            return Risk(True, "The text looks like a destructive or privileged command.")
        if _SENSITIVE_FIELD.search(target):
            return Risk(True, "This field may hold credentials or payment details.")
    if name == "hotkey":
        keys = frozenset(normalize_keys(args.get("keys")))
        if keys in _RISKY_HOTKEYS:
            return Risk(True, "This shortcut can close windows, delete data or lock the session.")
    return Risk(False)


def needs_confirmation(mode: str, name: str, risk: Risk) -> bool:
    if name in _UNCONFIRMED:
        return False
    if mode == "never":
        return False
    if mode == "always":
        return True
    return risk.risky
