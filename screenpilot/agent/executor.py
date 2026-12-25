from __future__ import annotations

import re
import sys
import threading
import time
from dataclasses import dataclass

from screenpilot import steplog
from screenpilot.desktop import uia
from screenpilot.agent.tools import DRAW_ACTIONS, INPUT_ACTIONS, SCREEN_ACTIONS, UI_ACTIONS, WINDOW_ACTIONS, clip, describe_action
from screenpilot.drawing.model import build_highlight, build_shape, build_text
from screenpilot.desktop.commands import default_directory, run_command
from screenpilot.config import Settings
from screenpilot.security.consent import ConsentGate
from screenpilot.security.intent import wants_screen_control
from screenpilot.models import AgentCallbacks, AgentState, StopRequested
from screenpilot.desktop.windows import find_window, focus_window, foreground_window, list_windows
from screenpilot.security.safety import assess, needs_confirmation
from screenpilot.desktop.screen import ScreenController

LAUNCH_PATTERN = re.compile(
    r"^\s*(start|start-process|explorer|open|xdg-open|invoke-item|ii)\b|\b[a-z][a-z0-9+.-]*://|ms-settings:",
    re.IGNORECASE,
)


@dataclass
class ToolOutcome:
    result: dict
    screen_changed: bool = False
    wants_frame: bool = False


class ToolExecutor:
    def __init__(self, settings: Settings, controller: ScreenController, gate: ConsentGate) -> None:
        self._settings = settings
        self._controller = controller
        self._gate = gate
        self.screen_used = False
        self.commands_enabled = settings.allow_commands
        self.screen_task = False
        self._elements: dict = {}
        self._world_cache = (0.0, "")
        self.canvas = None

    def begin_run(self, task: str = "") -> None:
        self.screen_used = False
        self.screen_task = wants_screen_control(task)
        self.commands_enabled = self._settings.allow_commands and not self.screen_task
        self._elements = {}
        self._controller.marks = []
        self._world_cache = (0.0, "")

    def set_intent(self, text: str) -> None:
        self.screen_task = wants_screen_control(text)
        self.commands_enabled = self._settings.allow_commands and not self.screen_task

    def world_summary(self) -> str:
        stamp, cached = self._world_cache
        if time.monotonic() - stamp < 0.4:
            return cached
        text = ""
        if sys.platform == "win32":
            try:
                front = foreground_window()
                titles = [title for _, title in list_windows()][:12]
                parts = []
                if front:
                    parts.append(f"Foreground window: '{clip(front, 60)}'.")
                if titles:
                    parts.append("Open windows: " + "; ".join(f"'{clip(title, 40)}'" for title in titles) + ".")
                text = " ".join(parts)
            except Exception:
                text = ""
        self._world_cache = (time.monotonic(), text)
        return text

    def execute(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        outcome = self._dispatch(name, args, cb, stop)
        result = outcome.result
        if name != "wait":
            world = self.world_summary()
            if world:
                result["world"] = world
        steplog.record(
            {
                "tool": name,
                "args": {key: clip(value, 80) for key, value in args.items()},
                "status": result.get("status"),
                "detail": clip(result.get("detail", ""), 160),
                "focus": result.get("focus"),
                "world": clip(result.get("world", ""), 200),
            }
        )
        return outcome

    def _dispatch(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        if name == "run_command":
            return self._command(args, cb, stop)
        if name == "wait":
            return self._wait(args, stop)
        if name in WINDOW_ACTIONS:
            return self._window(name, args, cb, stop)
        if name in UI_ACTIONS:
            return self._ui(name, args, cb, stop)
        if name in DRAW_ACTIONS:
            return self._draw(name, args, cb)
        if name in SCREEN_ACTIONS:
            return self._screen(name, args, cb, stop)
        return ToolOutcome({"status": "error", "detail": f"Unknown action '{name}'."})

    def _aspect(self) -> float:
        monitor = getattr(self._controller, "monitor", None)
        try:
            info = monitor() if monitor is not None else None
            return info["width"] / max(1, info["height"])
        except Exception:
            return 16.0 / 9.0

    def _draw(self, name: str, args: dict, cb: AgentCallbacks) -> ToolOutcome:
        canvas = self.canvas
        if canvas is None or not self._settings.annotations:
            return ToolOutcome({"status": "error", "detail": "Drawing on the screen is not available."})
        now = time.monotonic()
        seconds = self._settings.annotation_seconds
        aspect = self._aspect()
        if name == "clear_drawings":
            command = {"op": "clear", "id": args.get("id")}
        elif name == "tictactoe":
            command = {"op": "tictactoe", "args": dict(args)}
        else:
            if name == "draw_shape":
                item = build_shape(args, aspect, now, seconds)
            elif name == "show_text":
                item = build_text(args, now, seconds)
            else:
                try:
                    number = int(args.get("id"))
                except (TypeError, ValueError):
                    return ToolOutcome({"status": "error", "detail": "'id' must be a control number from read_ui."})
                element = self._elements.get(number)
                if element is None:
                    return ToolOutcome({"status": "error", "detail": f"There is no control {number}. Call read_ui first."})
                x0, y0 = self._controller.pixel_to_fraction(element.left, element.top)
                x1, y1 = self._controller.pixel_to_fraction(element.right, element.bottom)
                item = build_highlight((x0, y0, x1, y1), args, aspect, now, seconds)
                if not item.get("label") and element.name:
                    item["label"] = clip(element.name, 40)
            if "error" in item:
                return ToolOutcome({"status": "error", "detail": item["error"]})
            command = {"op": "add", "item": item}
        cb.on_state(AgentState.ACTING)
        cb.on_log(describe_action(name, args), "action")
        result = canvas.run(command)
        if result.get("status") != "ok":
            cb.on_log(str(result.get("detail", "")), "warn")
        return ToolOutcome(result)

    def _wait(self, args: dict, stop: threading.Event) -> ToolOutcome:
        try:
            seconds = float(args.get("seconds") or 1.0)
        except (TypeError, ValueError):
            seconds = 1.0
        seconds = max(0.2, min(10.0, seconds))
        if stop.wait(seconds):
            raise StopRequested()
        return ToolOutcome({"status": "ok", "detail": f"Waited {seconds:g}s."}, screen_changed=self.screen_used)

    def _window(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        if not self._settings.allow_control:
            return ToolOutcome({"status": "error", "detail": "Mouse and keyboard control is disabled in settings."})
        if sys.platform != "win32":
            return ToolOutcome(
                {"status": "error", "detail": "Window tools are available on Windows only. Use wait and take_screenshot instead."}
            )
        cb.on_state(AgentState.RUNNING)
        summary = describe_action(name, args)
        cb.on_log(summary, "action")
        if name == "list_windows":
            titles = [title for _, title in list_windows()][:30]
            cb.on_log(f"{len(titles)} windows", "metric")
            return ToolOutcome({"status": "ok", "windows": titles})
        part = str(args.get("title") or "").strip()
        if not part:
            return ToolOutcome({"status": "error", "detail": "'title' is required."})
        if name == "wait_for_window":
            return self._wait_for_window(part, args, cb, stop)
        match = find_window(part)
        if match is None:
            titles = [title for _, title in list_windows()][:20]
            return ToolOutcome({"status": "error", "detail": f"No open window has '{part}' in its title.", "windows": titles})
        focused = focus_window(match[0], bool(args.get("maximize")))
        status = "ok" if focused else "error"
        detail = f"'{match[1]}' is in front." if focused else f"Windows did not bring '{match[1]}' to the front. Click its taskbar icon, or press alt+tab."
        cb.on_log(detail, "metric" if focused else "warn")
        screen = self._gate.granted and self.screen_used
        return ToolOutcome({"status": status, "detail": detail}, screen_changed=focused and screen)

    def _wait_for_window(self, part: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        try:
            timeout = max(1.0, min(60.0, float(args.get("timeout_seconds") or 15)))
        except (TypeError, ValueError):
            timeout = 15.0
        started = time.monotonic()
        while True:
            match = find_window(part)
            if match is not None:
                if stop.wait(0.5):
                    raise StopRequested()
                waited = round(time.monotonic() - started, 1)
                cb.on_log(f"'{match[1]}' appeared after {waited}s", "metric")
                return ToolOutcome({"status": "ok", "detail": f"'{match[1]}' is open and ready.", "waited_seconds": waited})
            if time.monotonic() - started > timeout:
                titles = [title for _, title in list_windows()][:20]
                cb.on_log(f"No window matching '{part}' appeared", "warn")
                return ToolOutcome(
                    {"status": "timeout", "detail": f"No window with '{part}' in its title appeared within {timeout:g} seconds.", "windows": titles}
                )
            if stop.wait(0.15):
                raise StopRequested()

    def _approved(self, summary: str, reason: str, mode: str, name: str, risk, cb: AgentCallbacks, stop: threading.Event) -> bool:
        if not needs_confirmation(mode, name, risk):
            return True
        cb.on_state(AgentState.AWAITING)
        cb.on_log(f"Approval needed: {summary}", "warn")
        approved = cb.confirm(summary, reason or "Your settings ask for approval before this action.", stop)
        if stop.is_set():
            raise StopRequested()
        if not approved:
            cb.on_log(f"Declined: {summary}", "warn")
        return approved

    def _declined(self) -> ToolOutcome:
        return ToolOutcome(
            {
                "status": "denied",
                "detail": "The user declined this action. Do not retry it. Choose another approach or call done.",
            }
        )

    def _command(self, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        settings = self._settings
        if not settings.allow_commands:
            return ToolOutcome({"status": "error", "detail": "Command execution is disabled in settings."})
        if not self.commands_enabled:
            return ToolOutcome(
                {
                    "status": "blocked",
                    "detail": "The user asked you to use the mouse and keyboard, so run_command is not available for this task. Do it on screen. focus_window, wait_for_window and list_windows are available.",
                }
            )
        command = str(args.get("command") or "").strip()
        if not command:
            return ToolOutcome({"status": "error", "detail": "The command is empty."})
        directory = str(args.get("working_directory") or "").strip() or default_directory(settings)
        risk = assess("run_command", args, directory)
        summary = describe_action("run_command", args)
        if risk.blocked:
            cb.on_log(f"Blocked: {summary} ({risk.reason})", "error")
            return ToolOutcome(
                {
                    "status": "blocked",
                    "detail": f"{risk.reason} The command was not run. Choose a safer approach or call done.",
                }
            )
        if not self._approved(command, risk.reason, settings.command_confirmation, "run_command", risk, cb, stop):
            return self._declined()
        cb.on_state(AgentState.RUNNING)
        cb.on_log(command, "command")
        result = run_command(
            command,
            settings,
            stop,
            working_directory=args.get("working_directory") or None,
            timeout_seconds=args.get("timeout_seconds"),
        )
        cb.on_log(self._summarize(result), "info" if result.get("status") == "ok" else "warn")
        if result.get("status") == "ok" and settings.allow_control and LAUNCH_PATTERN.search(command):
            result["note"] = "Launching is asynchronous. Call wait_for_window with part of the window title before you click or type in that app."
        return ToolOutcome(result)

    @staticmethod
    def _summarize(result: dict) -> str:
        status = result.get("status")
        if status in {"ok", "failed", "timeout"}:
            head = f"exit {result.get('exit_code')} in {result.get('duration_seconds')}s"
            if status == "timeout":
                head = f"timed out after {result.get('duration_seconds')}s"
            body = result.get("stdout") or result.get("stderr") or ""
            first = clip(body.splitlines()[0], 140) if body else ""
            return f"{head}  {first}".rstrip()
        return clip(result.get("detail", "Command failed."), 160)

    def _ensure_screen(self, cb: AgentCallbacks, stop: threading.Event) -> dict | None:
        if self._gate.granted:
            return None
        cb.on_state(AgentState.AWAITING)
        allowed = cb.request_screen_access(stop)
        if stop.is_set():
            raise StopRequested()
        if not allowed or not self._gate.granted:
            cb.on_log("Screen view was not allowed.", "warn")
            return {
                "status": "denied",
                "detail": "The user did not allow screen viewing. Continue with run_command only, or call done.",
            }
        return None

    def _text_focus_problem(self, stop: threading.Event) -> str | None:
        if not uia.available():
            return None
        bad = None
        for _ in range(4):
            bad = uia.non_text_focus()
            if bad is None:
                return None
            if stop.wait(0.1):
                raise StopRequested()
        return f"Keyboard focus is on {bad}, not a text field. Nothing was typed. Click the text field first (read_ui, then click_element), then type."

    def _focus_note(self, result: dict) -> None:
        info = uia.focused_info() if uia.available() else None
        if info is not None:
            kind, name = info
            result["focus"] = f"{kind} '{clip(name, 50)}'" if name else kind

    def _screen(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        if name in INPUT_ACTIONS and not self._settings.allow_control:
            return ToolOutcome({"status": "error", "detail": "Mouse and keyboard control is disabled in settings."})
        denied = self._ensure_screen(cb, stop)
        if denied is not None:
            return ToolOutcome(denied)
        if name == "take_screenshot":
            cb.on_state(AgentState.WATCHING)
            self.screen_used = True
            return ToolOutcome({"status": "ok", "detail": "The current screen is attached."}, wants_frame=True)
        risk = assess(name, args)
        summary = describe_action(name, args)
        if not self._approved(summary, risk.reason, self._settings.screen_confirmation, name, risk, cb, stop):
            return self._declined()
        if name == "type_text":
            problem = self._text_focus_problem(stop)
            if problem:
                cb.on_log(problem, "warn")
                return ToolOutcome({"status": "error", "detail": problem})
        cb.on_state(AgentState.ACTING)
        cb.on_log(summary, "action")
        self._controller.pointer_hook = cb.on_pointer
        self.screen_used = True
        result = self._controller.perform(name, args, stop)
        self._controller.marks = []
        detail = str(result.get("detail", ""))
        if result.get("status") == "ok":
            cb.on_log(detail, "metric")
            if name in ("click_at", "drag"):
                self._focus_note(result)
        else:
            cb.on_log(detail, "warn")
        return ToolOutcome(result, screen_changed=result.get("status") == "ok")

    def _ui(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        if not self._settings.ui_automation:
            return ToolOutcome({"status": "error", "detail": "UI Automation is disabled in settings. Use click_at."})
        if not uia.available():
            return ToolOutcome(
                {"status": "error", "detail": "UI Automation is not available on this computer. Use click_at with the grid instead."}
            )
        if name in ("click_element", "type_into") and not self._settings.allow_control:
            return ToolOutcome({"status": "error", "detail": "Mouse and keyboard control is disabled in settings."})
        denied = self._ensure_screen(cb, stop)
        if denied is not None:
            return ToolOutcome(denied)
        if name == "read_ui":
            return self._read_ui(args, cb)
        return self._act_on_element(name, args, cb, stop)

    def _read_ui(self, args: dict, cb: AgentCallbacks) -> ToolOutcome:
        cb.on_state(AgentState.WATCHING)
        cb.on_log("Reading the UI", "action")
        try:
            limit = int(args.get("max_items") or self._settings.ui_max_items)
        except (TypeError, ValueError):
            limit = self._settings.ui_max_items
        limit = max(10, min(200, limit))
        elements, title, error = uia.read_elements(
            str(args.get("window_title") or "").strip() or None, str(args.get("query") or "").strip() or None, limit
        )
        if error:
            cb.on_log(error, "warn")
            return ToolOutcome({"status": "error", "detail": error})
        self.screen_used = True
        self._elements = {element.id: element for element in elements}
        marks = []
        lines = []
        for element in elements:
            fx0, fy0 = self._controller.pixel_to_fraction(element.left, element.top)
            fx1, fy1 = self._controller.pixel_to_fraction(element.right, element.bottom)
            marks.append({"id": element.id, "box": (fx0, fy0, fx1, fy1)})
            nx, ny = self._controller.pixel_to_norm(element.cx, element.cy)
            extras = (" | focused" if element.focused else "") + ("" if element.enabled else " | disabled")
            lines.append(f"{element.id} | {element.kind} | {clip(element.name, 60) or '(unnamed)'} | x={nx:.0f} y={ny:.0f}{extras}")
        self._controller.marks = marks
        cb.on_log(f"{len(elements)} controls in '{clip(title, 40)}'", "metric")
        result = {
            "status": "ok",
            "window": title,
            "count": len(elements),
            "controls": lines,
            "note": "Numbers are drawn on the screen. Use click_element or type_into with a number. Call read_ui again after the screen changes.",
        }
        if not elements:
            result["note"] = "No controls were exposed by this window. Use click_at with the grid labels instead."
        return ToolOutcome(result, wants_frame=True)

    def _act_on_element(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        try:
            number = int(args.get("id"))
        except (TypeError, ValueError):
            return ToolOutcome({"status": "error", "detail": "'id' must be a control number from read_ui."})
        element = self._elements.get(number)
        if element is None:
            return ToolOutcome({"status": "error", "detail": f"There is no control {number}. Call read_ui first."})
        found = uia.element_at(element.cx, element.cy)
        if found is not None and element.name and found[1] and element.name.lower() not in found[1].lower() and found[1].lower() not in element.name.lower() and found[0] != element.kind:
            self._elements = {}
            self._controller.marks = []
            return ToolOutcome({"status": "error", "detail": "The screen changed since read_ui. Call read_ui again."})
        label = f"{element.kind} '{clip(element.name, 40)}'" if element.name else element.kind
        click = {"target": element.name or element.kind, "button": args.get("button") or "left", "clicks": args.get("clicks") or 1}
        risk = assess("click_at", click)
        summary = f"Click {label}" if name == "click_element" else f"Type into {label}"
        if not self._approved(summary, risk.reason, self._settings.screen_confirmation, name, risk, cb, stop):
            return self._declined()
        nx, ny = self._controller.pixel_to_norm(element.cx, element.cy)
        click.update({"x": nx, "y": ny})
        cb.on_state(AgentState.ACTING)
        cb.on_log(summary, "action")
        self._controller.pointer_hook = cb.on_pointer
        self.screen_used = True
        result = self._controller.perform("click_at", click, stop)
        self._controller.marks = []
        if result.get("status") != "ok":
            cb.on_log(str(result.get("detail", "")), "warn")
            return ToolOutcome(result)
        if name == "click_element":
            cb.on_log(str(result.get("detail", "")), "metric")
            self._focus_note(result)
            return ToolOutcome(result, screen_changed=True)
        if stop.wait(0.05):
            raise StopRequested()
        problem = self._text_focus_problem(stop)
        if problem:
            cb.on_log(problem, "warn")
            return ToolOutcome({"status": "error", "detail": problem}, screen_changed=True)
        typed = self._controller.perform("type_text", {"text": args.get("text"), "target": element.name or element.kind, "submit": bool(args.get("submit"))}, stop)
        detail = str(typed.get("detail", ""))
        cb.on_log(detail, "metric" if typed.get("status") == "ok" else "warn")
        if typed.get("status") == "ok":
            value = uia.focused_value() if uia.available() else None
            if value is not None and not args.get("submit"):
                typed["field_value"] = clip(value, 120)
                if str(args.get("text") or "") not in value:
                    typed["note"] = "The field does not contain the typed text. Check the screen."
            self._focus_note(typed)
        return ToolOutcome(typed, screen_changed=True)
