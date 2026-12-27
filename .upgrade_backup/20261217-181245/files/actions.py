from __future__ import annotations

COORD_MAX = 1000.0


def _coord(label: str) -> dict:
    return {
        "type": "number",
        "description": f"{label} on the 0-1000 grid (0 = left or top edge, 1000 = right or bottom edge of the screenshot).",
    }


TOOL_SPECS: list[dict] = [
    {
        "name": "click_at",
        "description": "Move the mouse to a point and click. Use clicks=2 for a double-click.",
        "params": {
            "x": _coord("Horizontal position"),
            "y": _coord("Vertical position"),
            "target": {"type": "string", "description": "Short human description of the element being clicked, for example 'Save button'."},
            "button": {"type": "string", "description": "Mouse button.", "enum": ["left", "right", "middle"]},
            "clicks": {"type": "integer", "description": "Number of clicks, 1 to 3."},
        },
        "required": ["x", "y", "target"],
    },
    {
        "name": "move_to",
        "description": "Move the mouse pointer without clicking, for example to open a hover menu.",
        "params": {
            "x": _coord("Horizontal position"),
            "y": _coord("Vertical position"),
            "target": {"type": "string", "description": "Short description of what is being hovered."},
        },
        "required": ["x", "y"],
    },
    {
        "name": "drag",
        "description": "Press the left button at the start point, drag to the end point and release.",
        "params": {
            "start_x": _coord("Start horizontal position"),
            "start_y": _coord("Start vertical position"),
            "end_x": _coord("End horizontal position"),
            "end_y": _coord("End vertical position"),
            "target": {"type": "string", "description": "Short description of what is being dragged."},
        },
        "required": ["start_x", "start_y", "end_x", "end_y", "target"],
    },
    {
        "name": "type_text",
        "description": "Type text into the element that currently has keyboard focus. Click the field first.",
        "params": {
            "text": {"type": "string", "description": "The exact text to type."},
            "target": {"type": "string", "description": "Short description of the field being typed into."},
            "submit": {"type": "boolean", "description": "Press Enter after typing."},
        },
        "required": ["text", "target"],
    },
    {
        "name": "hotkey",
        "description": "Press one key or a key combination, for example ['ctrl','l'], ['enter'], ['alt','tab']. Use 'cmd' for the Command key on macOS.",
        "params": {
            "keys": {"type": "array", "description": "Keys in order, modifiers first."},
        },
        "required": ["keys"],
    },
    {
        "name": "scroll",
        "description": "Scroll the content under the pointer. Optionally move to x,y first.",
        "params": {
            "direction": {"type": "string", "description": "Scroll direction.", "enum": ["up", "down", "left", "right"]},
            "amount": {"type": "integer", "description": "Mouse wheel notches, 1 to 30. Default 5."},
            "x": _coord("Horizontal position to scroll at"),
            "y": _coord("Vertical position to scroll at"),
        },
        "required": ["direction"],
    },
    {
        "name": "wait",
        "description": "Pause so that something on screen can finish loading.",
        "params": {"seconds": {"type": "number", "description": "Seconds to wait, 0.2 to 10."}},
        "required": ["seconds"],
    },
    {
        "name": "done",
        "description": "Finish the task. Also use this to answer a question about the screen or to report that you are blocked.",
        "params": {
            "message": {"type": "string", "description": "Short plain-text result or answer for the user."},
            "success": {"type": "boolean", "description": "True when the task was accomplished."},
        },
        "required": ["message"],
    },
]

TOOL_NAMES = frozenset(spec["name"] for spec in TOOL_SPECS)
OBSERVE_ONLY = frozenset({"wait", "done"})

KEY_ALIASES = {
    "control": "ctrl",
    "ctl": "ctrl",
    "return": "enter",
    "escape": "esc",
    "del": "delete",
    "windows": "win",
    "super": "win",
    "meta": "win",
    "command": "cmd",
    "option": "alt",
    "opt": "alt",
    "pgup": "pageup",
    "page_up": "pageup",
    "pgdn": "pagedown",
    "page_down": "pagedown",
    "arrowup": "up",
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
    "spacebar": "space",
    "bksp": "backspace",
}


def normalize_key(key: object) -> str:
    text = str(key).strip().lower()
    if text == "":
        return "space" if str(key) == " " else ""
    return KEY_ALIASES.get(text, text)


def normalize_keys(keys: object) -> list[str]:
    if keys is None:
        return []
    if isinstance(keys, str):
        keys = [keys]
    result: list[str] = []
    for item in keys:
        raw = str(item).strip()
        if raw == "+":
            result.append("+")
            continue
        for part in raw.split("+"):
            key = normalize_key(part)
            if key:
                result.append(key)
    return result


def _clip(text: object, limit: int = 40) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _to_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def describe_action(name: str, args: dict) -> str:
    target = _clip(args.get("target") or "the screen")
    if name == "click_at":
        clicks = int(_to_float(args.get("clicks"), 1))
        button = str(args.get("button") or "left").lower()
        if clicks >= 2:
            verb = "Double-click"
        elif button == "right":
            verb = "Right-click"
        elif button == "middle":
            verb = "Middle-click"
        else:
            verb = "Click"
        return f"{verb} {target}"
    if name == "move_to":
        return f"Move to {target}"
    if name == "drag":
        return f"Drag {target}"
    if name == "type_text":
        suffix = " and press Enter" if args.get("submit") else ""
        return f"Type “{_clip(args.get('text', ''), 28)}”{suffix}"
    if name == "hotkey":
        return "Press " + "+".join(normalize_keys(args.get("keys")))
    if name == "scroll":
        return f"Scroll {str(args.get('direction') or 'down').lower()}"
    if name == "wait":
        return f"Wait {_to_float(args.get('seconds'), 1.0):g}s"
    if name == "done":
        return "Finish"
    return name
