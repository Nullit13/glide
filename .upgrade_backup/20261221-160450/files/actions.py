from __future__ import annotations

COORD_MAX = 1000.0


def _coord(label: str) -> dict:
    return {
        "type": "number",
        "description": f"{label} on the 0-1000 grid (0 = left or top edge, 1000 = right or bottom edge of the screenshot).",
    }


TOOL_SPECS: list[dict] = [
    {
        "name": "run_command",
        "description": (
            "Run a shell command on the user's computer and get its output. Prefer this over the mouse and keyboard for "
            "anything a command can do: create, move, copy, rename or search files and folders, read system info, run git, "
            "pip or npm, open a URL or an app. Each call starts a fresh shell, so chain steps in one command."
        ),
        "params": {
            "command": {"type": "string", "description": "The exact command line to run."},
            "working_directory": {"type": "string", "description": "Folder to run in. Defaults to the user's home folder."},
            "timeout_seconds": {"type": "integer", "description": "Maximum run time in seconds, 1 to 600."},
            "reason": {"type": "string", "description": "One short sentence on why this command is needed."},
        },
        "required": ["command"],
    },
    {
        "name": "wait_for_window",
        "description": "Wait until a window whose title contains the given text exists and has had a moment to draw. Always call this after launching or switching to an app, before clicking or typing in it. Windows only.",
        "params": {
            "title": {"type": "string", "description": "Part of the window title, for example 'Telegram'."},
            "timeout_seconds": {"type": "integer", "description": "How long to wait, 1 to 60. Default 15."},
        },
        "required": ["title"],
    },
    {
        "name": "focus_window",
        "description": "Bring the window whose title contains the given text to the front, restoring it if it is minimized. Use it before typing into an app that is open but not in front. Windows only.",
        "params": {
            "title": {"type": "string", "description": "Part of the window title."},
            "maximize": {"type": "boolean", "description": "Maximize the window as well."},
        },
        "required": ["title"],
    },
    {
        "name": "list_windows",
        "description": "List the titles of the open windows, so you can see what is running and the exact titles to use with wait_for_window and focus_window. Windows only.",
        "params": {},
        "required": [],
    },
    {
        "name": "read_ui",
        "description": (
            "List the clickable controls (buttons, text fields, tabs, links, list items) of the front window, or of a window you name, "
            "each with a number, and draw those numbers on the screen. Then act with click_element or type_into using the number. "
            "This is far more accurate than click_at, so use it before clicking inside any app. Call it again after the screen changes. Windows only."
        ),
        "params": {
            "window_title": {"type": "string", "description": "Part of a window title. Omit for the front window."},
            "query": {"type": "string", "description": "Only list controls whose name or type contains this text, for example 'search'."},
            "max_items": {"type": "integer", "description": "Maximum controls to list, 10 to 200."},
        },
        "required": [],
    },
    {
        "name": "click_element",
        "description": "Click the control with this number from the latest read_ui. The click lands exactly on the control.",
        "params": {
            "id": {"type": "integer", "description": "Control number from read_ui."},
            "button": {"type": "string", "description": "Mouse button.", "enum": ["left", "right", "middle"]},
            "clicks": {"type": "integer", "description": "Number of clicks, 1 to 3."},
        },
        "required": ["id"],
    },
    {
        "name": "type_into",
        "description": "Click the text field with this number from the latest read_ui, then type text into it.",
        "params": {
            "id": {"type": "integer", "description": "Control number from read_ui."},
            "text": {"type": "string", "description": "The exact text to type."},
            "submit": {"type": "boolean", "description": "Press Enter after typing."},
        },
        "required": ["id", "text"],
    },
    {
        "name": "take_screenshot",
        "description": "Look at the screen. Use it only when you need to see what is displayed or before operating the mouse and keyboard. A fresh screenshot is also attached automatically after screen actions.",
        "params": {},
        "required": [],
    },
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
        "description": "Finish the task. Also use this to answer a question or to report that you are blocked.",
        "params": {
            "message": {"type": "string", "description": "Short plain-text result or answer for the user."},
            "success": {"type": "boolean", "description": "True when the task was accomplished."},
        },
        "required": ["message"],
    },
]

TOOL_NAMES = frozenset(spec["name"] for spec in TOOL_SPECS)
INPUT_ACTIONS = frozenset({"click_at", "move_to", "drag", "type_text", "hotkey", "scroll"})
SCREEN_ACTIONS = INPUT_ACTIONS | {"take_screenshot"}
COMMAND_ACTIONS = frozenset({"run_command"})
WINDOW_ACTIONS = frozenset({"wait_for_window", "focus_window", "list_windows"})
UI_READ = frozenset({"read_ui"})
UI_INPUT = frozenset({"click_element", "type_into"})
UI_ACTIONS = UI_READ | UI_INPUT
ALWAYS_AVAILABLE = frozenset({"wait", "done"})


def available_tools(allow_control: bool, allow_commands: bool, allow_ui: bool = True) -> list[str]:
    names = []
    for spec in TOOL_SPECS:
        name = spec["name"]
        if (name in INPUT_ACTIONS or name in WINDOW_ACTIONS) and not allow_control:
            continue
        if name in COMMAND_ACTIONS and not allow_commands:
            continue
        if name in UI_ACTIONS and not allow_ui:
            continue
        if name in UI_INPUT and not allow_control:
            continue
        names.append(name)
    return names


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


def clip(text: object, limit: int = 40) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _to_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def describe_action(name: str, args: dict) -> str:
    target = clip(args.get("target") or "the screen")
    if name == "run_command":
        return "$ " + clip(args.get("command", ""), 70)
    if name == "take_screenshot":
        return "Look at the screen"
    if name == "read_ui":
        return "Read the UI"
    if name == "click_element":
        return f"Click control {args.get('id')}"
    if name == "type_into":
        return f"Type into control {args.get('id')}"
    if name == "wait_for_window":
        return f"Wait for window '{clip(args.get('title', ''), 28)}'"
    if name == "focus_window":
        return f"Focus window '{clip(args.get('title', ''), 28)}'"
    if name == "list_windows":
        return "List open windows"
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
        return f"Type “{clip(args.get('text', ''), 28)}”{suffix}"
    if name == "hotkey":
        return "Press " + "+".join(normalize_keys(args.get("keys")))
    if name == "scroll":
        return f"Scroll {str(args.get('direction') or 'down').lower()}"
    if name == "wait":
        return f"Wait {_to_float(args.get('seconds'), 1.0):g}s"
    if name == "done":
        return "Finish"
    return name
