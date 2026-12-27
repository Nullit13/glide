from __future__ import annotations

import os
import re
from pathlib import Path

from glide.agent.tools import normalize_keys
from glide.models import Risk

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

_UNCONFIRMED = frozenset({"wait", "done", "move_to", "take_screenshot", "wait_for_window", "focus_window", "list_windows", "read_ui", "draw_shape", "highlight_element", "show_text", "show_panel", "clear_drawings", "tictactoe"})

_OWN_CONFIG = re.compile(r"(?:glide|screenpilot)[\\/'\"]+config\.json", re.IGNORECASE)

# Connector files hold tokens, and writing one would plant actions that run later.
_OWN_CONNECTORS = re.compile(r"(appdata|application support|\.config)[^\n]*(?:glide|screenpilot)[\\/'\"]+(connectors|briefs\.json|profile\.json|telegram\.json)", re.IGNORECASE)

_RM_RECURSIVE = re.compile(r"\brm\b[^\n;|&]*\s-[a-zA-Z]*[rR]")
_WIPE_TARGET = re.compile(
    r"(?:^|\s)[\"']?(?:/|/\*|~/?\*?|\$HOME/?\*?|\$\{HOME\}/?\*?|/home/?\*?|/Users/?\*?|/etc|/usr|/bin|/var|/boot|/System|/Library)[\"']?(?:\s|$)"
)

_HARD_DENY = [
    (re.compile(r"--no-preserve-root", re.I), "recursive deletion of the filesystem root"),
    (re.compile(r"\bmkfs(\.\w+)?\b", re.I), "formatting a disk"),
    (re.compile(r"\bdd\b[^\n]*\bof=/dev/(sd|nvme|hd|disk|mmcblk|rdisk)", re.I), "writing directly to a disk device"),
    (re.compile(r">\s*/dev/(sd|nvme|hd|disk|mmcblk|rdisk)", re.I), "writing directly to a disk device"),
    (re.compile(r"\bformat(\.com)?\s+[a-z]:", re.I), "formatting a drive"),
    (re.compile(r"\bformat-volume\b|\bclear-disk\b|\bremove-partition\b|\binitialize-disk\b", re.I), "wiping a disk or partition"),
    (re.compile(r"\bdiskpart\b", re.I), "partitioning tools"),
    (re.compile(r"\b(del|erase)\b[^\n]*\s/[sq]\b[^\n]*\s[a-z]:\\?(\*(\.\*)?)?\s*(?:$|[;&|])", re.I), "wiping a drive"),
    (re.compile(r"\b(rd|rmdir)\b[^\n]*\s/[sq]\b[^\n]*\s[a-z]:\\?\s*(?:$|[;&|])", re.I), "wiping a drive"),
    (re.compile(r"remove-item\b[^\n]*-recurse[^\n]*\s[\"']?[a-z]:\\?[\"']?\s*(?:$|[;&|]|-)", re.I), "wiping a drive"),
    (re.compile(r"(rd|rmdir|del|erase|remove-item|rm)\b[^\n]*\\windows\\system32", re.I), "deleting Windows system files"),
    (re.compile(r":\(\)\s*\{", re.I), "a fork bomb"),
    (re.compile(r"\b(shutdown|poweroff|halt|reboot)\b|\b(stop|restart)-computer\b", re.I), "shutting down or restarting the machine"),
    (re.compile(r"reg\s+delete\s+[\"']?hk[a-z_]*[\"']?\s*(/|$)", re.I), "deleting a registry hive"),
    (re.compile(r"bcdedit\s+/(delete|deletevalue)", re.I), "editing boot configuration"),
    (re.compile(r"\bcipher\s+/w", re.I), "wiping free disk space"),
]

_RISKY_COMMAND = [
    (re.compile(r"\b(rm|rmdir|del|erase|rd|remove-item|ri|unlink|shred|truncate)\b", re.I), "It deletes files or folders."),
    (re.compile(r"\b(mv|move|move-item|mi|robocopy|rename-item|ren)\b", re.I), "It moves or renames files."),
    (re.compile(r"\bsudo\b|\brunas\b|-verb\s+runas|\bsu\s+-", re.I), "It asks for elevated privileges."),
    (
        re.compile(
            r"\b(pip3?|npm|yarn|pnpm|apt(-get)?|brew|choco|winget|scoop|dnf|yum|pacman|snap|cargo|gem|conda)\b\s+"
            r"(install|uninstall|remove|add|upgrade|update|purge)\b|\b(install|uninstall)-(module|package|windowsfeature)\b",
            re.I,
        ),
        "It installs or removes software.",
    ),
    (re.compile(r"(curl|wget|iwr|invoke-webrequest|irm|invoke-restmethod)\b[^\n]*\|\s*(sh|bash|zsh|iex|invoke-expression|powershell|pwsh)", re.I), "It pipes a download into a shell."),
    (re.compile(r"\b(iex|invoke-expression)\b", re.I), "It evaluates dynamic code."),
    (re.compile(r"\b(curl|wget|iwr|invoke-webrequest|irm|invoke-restmethod|bitsadmin)\b[^\n]*(\s-o\b|\s-outfile\b|\s--output\b|>)", re.I), "It downloads a file."),
    (re.compile(r"\bgit\s+(push\s+[^\n]*(--force|-f\b)|reset\s+--hard|clean\s+-[a-z]*f|checkout\s+--\s|branch\s+-D|stash\s+(drop|clear))", re.I), "It rewrites or discards git history or changes."),
    (re.compile(r"\b(kill|killall|pkill|taskkill|stop-process)\b", re.I), "It terminates processes."),
    (
        re.compile(
            r"\b(reg\s+(add|delete|import)|regedit|sc(\.exe)?\s+(config|delete|stop|create)|schtasks|setx|netsh|bcdedit|systemctl|launchctl|"
            r"defaults\s+write|chmod\s+-R|chown|icacls|takeown|crontab|set-itemproperty|set-executionpolicy|new-itemproperty|"
            r"remove-itemproperty|disable-\w+|set-mppreference|add-mppreference|new-service|set-service)\b",
            re.I,
        ),
        "It changes system, registry or startup settings.",
    ),
    (re.compile(r"-enc(odedcommand)?\b", re.I), "It runs an encoded command."),
    (
        re.compile(
            r"\b(python3?|py|node|ruby|perl|bash|sh|zsh|powershell|pwsh|cmd)(\.exe)?\s+(-c\b|-e\b|-command\b|/c\b|[^\s-][^\s]*\.(py|js|rb|pl|sh|ps1|bat|cmd))",
            re.I,
        ),
        "It runs a script.",
    ),
    (re.compile(r"(?:^|[\s&|;(\"'])[^\s\"']*\.(exe|msi|bat|cmd|ps1|scr|vbs)\b", re.I), "It launches an executable or script."),
    (
        re.compile(
            r"(>|>>|\bout-file\b|\bset-content\b|\badd-content\b|\bcopy(-item)?\b|\bcp\b|\bmkdir\b|\bnew-item\b|\btee\b)[^\n]*?"
            r"(\s|[\"'])(/etc|/usr|/bin|/sbin|/var|/opt|/boot|/sys|/System|/Library|[a-z]:\\windows|[a-z]:\\program files)",
            re.I,
        ),
        "It writes to a system location.",
    ),
    (re.compile(r"(password|passwd|secret|api[_-]?key|token|private[_ -]?key)\s*[=:]", re.I), "It contains something that looks like a credential."),
]

_REDIRECT = re.compile(r"(?<![>0-9&<])>(?![>&])\s*([^\s|;&]+)")
_NULL_TARGETS = {"nul", "$null", "/dev/null", "null"}


def _overwrites_existing_file(command: str, cwd: str) -> bool:
    for match in _REDIRECT.finditer(command):
        target = match.group(1).strip("\"'")
        if target.lower() in _NULL_TARGETS or not target:
            continue
        path = Path(os.path.expanduser(target))
        if not path.is_absolute():
            path = Path(cwd or os.path.expanduser("~")) / path
        try:
            if path.exists():
                return True
        except OSError:
            continue
    return False


_DELETES = re.compile(r"\b(rm|del|erase|remove-item|ri|rd|rmdir|unlink)\b", re.I)


def is_wildcard_delete(command: str) -> bool:
    """A pattern can match far more than was meant, so these ask even when approvals are off."""
    return bool(_DELETES.search(command)) and ("*" in command or "?" in command)


def assess_command(command: str, cwd: str = "") -> Risk:
    text = str(command or "").strip()
    if not text:
        return Risk(False)
    if _OWN_CONFIG.search(text):
        return Risk(True, "It touches Glide's own config file, which holds the API key and approval settings.", blocked=True)
    if _OWN_CONNECTORS.search(text):
        return Risk(True, "It touches Glide's connector files, which hold tokens and saved actions.", blocked=True)
    if _RM_RECURSIVE.search(text) and _WIPE_TARGET.search(text):
        return Risk(True, "It would wipe a protected location.", blocked=True)
    for pattern, reason in _HARD_DENY:
        if pattern.search(text):
            return Risk(True, f"Blocked for safety: {reason}.", blocked=True)
    for pattern, reason in _RISKY_COMMAND:
        if pattern.search(text):
            return Risk(True, reason)
    if _overwrites_existing_file(text, cwd):
        return Risk(True, "It overwrites an existing file.")
    return Risk(False)


def assess(name: str, args: dict, cwd: str = "") -> Risk:
    if name == "run_command":
        return assess_command(str(args.get("command") or ""), cwd)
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
