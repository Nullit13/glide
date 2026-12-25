from __future__ import annotations

import sys
import time
from contextlib import nullcontext
from dataclasses import dataclass

from screenpilot.desktop.windows import find_window

INTERACTIVE = frozenset(
    {
        "ButtonControl",
        "EditControl",
        "HyperlinkControl",
        "ListItemControl",
        "MenuItemControl",
        "TabItemControl",
        "CheckBoxControl",
        "RadioButtonControl",
        "ComboBoxControl",
        "TreeItemControl",
        "SplitButtonControl",
        "DataItemControl",
        "SliderControl",
    }
)

PRIORITY = frozenset({"EditControl", "ComboBoxControl", "TabItemControl"})

NON_TEXT_FOCUS = frozenset(
    {"Button", "MenuItem", "TabItem", "ListItem", "Hyperlink", "CheckBox", "RadioButton", "Image", "Text", "TreeItem", "ToolBar", "MenuBar", "Menu", "ScrollBar", "Thumb", "TitleBar"}
)

_state = {"tried": False, "module": None}


def _module():
    if sys.platform != "win32":
        return None
    if not _state["tried"]:
        _state["tried"] = True
        try:
            import uiautomation

            _state["module"] = uiautomation
        except Exception:
            _state["module"] = None
    return _state["module"]


def available() -> bool:
    return _module() is not None


def _com(auto):
    initializer = getattr(auto, "UIAutomationInitializerInThisThread", None)
    return initializer() if initializer is not None else nullcontext()


def label(type_name: str) -> str:
    return type_name[:-7] if type_name.endswith("Control") else type_name


@dataclass
class Element:
    id: int
    kind: str
    name: str
    left: int
    top: int
    right: int
    bottom: int
    focused: bool = False
    enabled: bool = True

    @property
    def cx(self) -> int:
        return (self.left + self.right) // 2

    @property
    def cy(self) -> int:
        return (self.top + self.bottom) // 2


def read_elements(window_title: str | None = None, query: str | None = None, max_items: int = 80, budget: float = 3.0):
    auto = _module()
    if auto is None:
        return [], "", "UI Automation is not available. On Windows run: pip install uiautomation. Use click_at with the grid instead."
    try:
        with _com(auto):
            if window_title:
                match = find_window(window_title)
                if match is None:
                    return [], "", f"No open window has '{window_title}' in its title."
                root = auto.ControlFromHandle(match[0])
            else:
                root = auto.GetForegroundControl()
            if root is None:
                return [], "", "There is no foreground window."
            title = str(getattr(root, "Name", "") or "")
            needle = (query or "").strip().lower()
            started = time.monotonic()
            visited = 0
            found: list[Element] = []
            for control, _depth in auto.WalkControl(root, includeTop=False, maxDepth=30):
                visited += 1
                if visited > 5000 or time.monotonic() - started > budget:
                    break
                kind = str(getattr(control, "ControlTypeName", "") or "")
                if kind not in INTERACTIVE:
                    continue
                try:
                    if control.IsOffscreen:
                        continue
                    rect = control.BoundingRectangle
                    left, top, right, bottom = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
                except Exception:
                    continue
                if right - left <= 2 or bottom - top <= 2:
                    continue
                name = str(getattr(control, "Name", "") or "").strip()
                if not name and kind != "EditControl":
                    continue
                if needle and needle not in name.lower() and needle not in label(kind).lower():
                    continue
                try:
                    focused = bool(control.HasKeyboardFocus)
                except Exception:
                    focused = False
                try:
                    enabled = bool(control.IsEnabled)
                except Exception:
                    enabled = True
                found.append(Element(0, label(kind), name, left, top, right, bottom, focused, enabled))
            ranked = sorted(found, key=lambda e: (0 if (e.kind + "Control") in PRIORITY else 1, e.top, e.left))[:max_items]
            ordered = sorted(ranked, key=lambda e: (e.top, e.left))
            for number, element in enumerate(ordered, start=1):
                element.id = number
            return ordered, title, ""
    except Exception as exc:
        return [], "", f"UI Automation failed: {type(exc).__name__}: {exc}"


def focused_info():
    auto = _module()
    if auto is None:
        return None
    try:
        with _com(auto):
            control = auto.GetFocusedControl()
            if control is None:
                return None
            return label(str(control.ControlTypeName or "")), str(control.Name or "").strip()
    except Exception:
        return None


def non_text_focus() -> str | None:
    info = focused_info()
    if info is None:
        return None
    kind, name = info
    if kind in NON_TEXT_FOCUS:
        return f"a {kind} '{name}'" if name else f"a {kind}"
    return None


def focused_value() -> str | None:
    auto = _module()
    if auto is None:
        return None
    try:
        with _com(auto):
            control = auto.GetFocusedControl()
            pattern = control.GetValuePattern() if control is not None else None
            if pattern is None:
                return None
            return str(pattern.Value)
    except Exception:
        return None


def element_at(x: int, y: int):
    auto = _module()
    if auto is None:
        return None
    try:
        with _com(auto):
            control = auto.ControlFromPoint(int(x), int(y))
            if control is None:
                return None
            return label(str(control.ControlTypeName or "")), str(control.Name or "").strip()
    except Exception:
        return None
