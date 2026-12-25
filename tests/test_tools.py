from __future__ import annotations

import threading
import time

from PIL import Image

from screenpilot import steplog
from screenpilot.agent import executor as tool_executor
from screenpilot.agent.declarations import build_tool
from screenpilot.config import Settings
from screenpilot.desktop import uia
from screenpilot.desktop.screen import ScreenController
from screenpilot.security.consent import ConsentGate
from helpers import FakeController, Recorder


def windows_executor(monkeypatch, windows, focus=True):
    monkeypatch.setattr(tool_executor.sys, "platform", "win32")
    monkeypatch.setattr(tool_executor, "list_windows", lambda: list(windows))
    monkeypatch.setattr(
        tool_executor,
        "find_window",
        lambda part: next(((h, t) for h, t in windows if part.lower() in t.lower()), None),
    )
    monkeypatch.setattr(tool_executor, "focus_window", lambda handle, maximize=False: focus)
    gate = ConsentGate()
    return tool_executor.ToolExecutor(Settings(), FakeController(), gate), gate


def test_wait_for_window_returns_once_the_window_exists(monkeypatch):
    executor, gate = windows_executor(monkeypatch, [(1, "Telegram (2)")])
    outcome = executor.execute("wait_for_window", {"title": "telegram"}, Recorder(gate=gate), threading.Event())
    assert outcome.result["status"] == "ok" and "Telegram" in outcome.result["detail"]


def test_wait_for_window_times_out_and_lists_what_is_open(monkeypatch):
    executor, gate = windows_executor(monkeypatch, [(1, "Notepad")])
    started = time.monotonic()
    outcome = executor.execute("wait_for_window", {"title": "Telegram", "timeout_seconds": 1}, Recorder(gate=gate), threading.Event())
    assert outcome.result["status"] == "timeout" and outcome.result["windows"] == ["Notepad"]
    assert time.monotonic() - started < 4


def test_focus_window_reports_success_and_failure(monkeypatch):
    executor, gate = windows_executor(monkeypatch, [(7, "Telegram")])
    assert executor.execute("focus_window", {"title": "Telegram"}, Recorder(gate=gate), threading.Event()).result["status"] == "ok"
    missing = executor.execute("focus_window", {"title": "Zoom"}, Recorder(gate=gate), threading.Event())
    assert missing.result["status"] == "error" and missing.result["windows"] == ["Telegram"]
    executor, gate = windows_executor(monkeypatch, [(7, "Telegram")], focus=False)
    refused = executor.execute("focus_window", {"title": "Telegram"}, Recorder(gate=gate), threading.Event())
    assert refused.result["status"] == "error"


def test_window_tools_need_no_screen_access(monkeypatch):
    executor, gate = windows_executor(monkeypatch, [(1, "Telegram")])
    cb = Recorder(gate=gate)
    executor.execute("list_windows", {}, cb, threading.Event())
    assert cb.access_requests == 0


def test_window_tools_follow_the_control_flag():
    assert "focus_window" in {d.name for d in build_tool(True, True).function_declarations}
    assert "focus_window" not in {d.name for d in build_tool(False, True).function_declarations}
    assert [d for d in build_tool(True, True).function_declarations if d.name == "list_windows"][0].parameters is None


def test_tool_declarations_respect_flags():
    def names(allow_control, allow_commands):
        return {d.name for d in build_tool(allow_control, allow_commands).function_declarations}

    full = names(True, True)
    assert {"run_command", "take_screenshot", "click_at", "type_text", "hotkey", "scroll", "wait", "done", "move_to", "drag"} <= full
    assert names(False, True) == {"wait", "done", "take_screenshot", "run_command", "read_ui"} | {"draw_shape", "highlight_element", "show_text", "clear_drawings", "tictactoe"}
    assert names(False, False) == {"wait", "done", "take_screenshot", "read_ui"} | {"draw_shape", "highlight_element", "show_text", "clear_drawings", "tictactoe"}
    shot = [d for d in build_tool(True, True).function_declarations if d.name == "take_screenshot"][0]
    assert shot.parameters is None


class FakeControl:
    def __init__(self, kind, name, rect, offscreen=False, focused=False, enabled=True, children=()):
        self.ControlTypeName = kind
        self.Name = name
        self.BoundingRectangle = type("Rect", (), dict(left=rect[0], top=rect[1], right=rect[2], bottom=rect[3]))()
        self.IsOffscreen = offscreen
        self.HasKeyboardFocus = focused
        self.IsEnabled = enabled
        self.children = list(children)

    def GetValuePattern(self):
        return type("Pattern", (), {"Value": getattr(self, "value", "")})()


class FakeAuto:
    class UIAutomationInitializerInThisThread:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def __init__(self, root, focused=None, at=None):
        self.root = root
        self.focused = focused
        self.at = at

    def GetForegroundControl(self):
        return self.root

    def ControlFromHandle(self, handle):
        return self.root

    def GetFocusedControl(self):
        return self.focused

    def ControlFromPoint(self, x, y):
        return self.at

    def WalkControl(self, root, includeTop=False, maxDepth=0):
        stack = [(child, 1) for child in reversed(root.children)]
        while stack:
            control, depth = stack.pop()
            yield control, depth
            stack.extend((child, depth + 1) for child in reversed(control.children))


def whatsapp_tree():
    return FakeControl(
        "WindowControl",
        "WhatsApp - Google Chrome",
        (0, 0, 1000, 1000),
        children=[
            FakeControl("EditControl", "Address and search bar", (100, 40, 700, 70)),
            FakeControl("TabItemControl", "WhatsApp", (100, 5, 300, 35)),
            FakeControl("TextControl", "Chats", (10, 100, 90, 120)),
            FakeControl("EditControl", "Search or start a new chat", (80, 140, 400, 180), focused=True),
            FakeControl("ButtonControl", "", (500, 500, 540, 540)),
            FakeControl("ButtonControl", "Hidden button", (600, 600, 650, 650), offscreen=True),
            FakeControl("ListItemControl", "Mom", (80, 200, 400, 260)),
        ],
    )


def use_fake_ui(monkeypatch, root=None, focused=None, at=None):
    fake = FakeAuto(root or whatsapp_tree(), focused, at)
    monkeypatch.setattr(uia, "_module", lambda: fake)
    monkeypatch.setattr(uia, "find_window", lambda part: (1, part))
    return fake


def test_read_elements_filters_and_numbers_controls(monkeypatch):
    use_fake_ui(monkeypatch)
    elements, title, error = uia.read_elements()
    assert not error and title == "WhatsApp - Google Chrome"
    assert [e.name for e in elements] == ["WhatsApp", "Address and search bar", "Search or start a new chat", "Mom"]
    assert [e.id for e in elements] == [1, 2, 3, 4]
    assert elements[2].focused and elements[2].kind == "Edit"


def test_read_elements_query_and_cap(monkeypatch):
    use_fake_ui(monkeypatch)
    elements, _, _ = uia.read_elements(query="search")
    assert [e.name for e in elements] == ["Address and search bar", "Search or start a new chat"]
    capped, _, _ = uia.read_elements(max_items=2)
    assert len(capped) == 2 and all(e.kind in ("Edit", "TabItem") for e in capped)


def test_read_elements_reports_missing_module(monkeypatch):
    monkeypatch.setattr(uia, "_module", lambda: None)
    elements, _, error = uia.read_elements()
    assert elements == [] and "pip install uiautomation" in error


def test_focus_helpers(monkeypatch):
    focused = FakeControl("ButtonControl", "Search", (0, 0, 10, 10))
    use_fake_ui(monkeypatch, focused=focused)
    assert uia.focused_info() == ("Button", "Search")
    assert "Button" in uia.non_text_focus()
    box = FakeControl("EditControl", "Message", (0, 0, 10, 10))
    box.value = "hello"
    use_fake_ui(monkeypatch, focused=box)
    assert uia.non_text_focus() is None and uia.focused_value() == "hello"


class UiController(FakeController):
    def monitor(self):
        return {"left": 0, "top": 0, "width": 1000, "height": 1000}

    def pixel_to_norm(self, px, py):
        return px / 999 * 1000, py / 999 * 1000

    def pixel_to_fraction(self, px, py):
        return px / 1000, py / 1000


def ui_executor(monkeypatch, focused=None, at=None, **overrides):
    use_fake_ui(monkeypatch, focused=focused, at=at)
    gate = ConsentGate()
    gate.grant()
    controller = UiController()
    executor = tool_executor.ToolExecutor(Settings(**overrides), controller, gate)
    executor.begin_run("open whatsapp")
    return executor, controller, gate


def test_read_ui_lists_controls_and_draws_marks(monkeypatch):
    executor, controller, gate = ui_executor(monkeypatch)
    outcome = executor.execute("read_ui", {}, Recorder(gate=gate), threading.Event())
    assert outcome.result["status"] == "ok" and outcome.wants_frame
    assert outcome.result["count"] == 4
    assert any("Search or start a new chat" in line and "focused" in line for line in outcome.result["controls"])
    assert len(controller.marks) == 4 and controller.marks[0]["id"] == 1


def test_click_element_lands_on_the_control_center(monkeypatch):
    executor, controller, gate = ui_executor(monkeypatch)
    cb = Recorder(gate=gate)
    executor.execute("read_ui", {}, cb, threading.Event())
    outcome = executor.execute("click_element", {"id": 3}, cb, threading.Event())
    assert outcome.result["status"] == "ok" and outcome.screen_changed
    name, args = controller.calls[-1]
    assert name == "click_at" and args["target"] == "Search or start a new chat"
    assert round(args["x"]) == round(240 / 999 * 1000) and round(args["y"]) == round(160 / 999 * 1000)
    assert controller.marks == []


def test_click_element_rejects_unknown_and_stale_ids(monkeypatch):
    stale_target = FakeControl("ButtonControl", "Something else", (0, 0, 5, 5))
    executor, controller, gate = ui_executor(monkeypatch, at=stale_target)
    cb = Recorder(gate=gate)
    assert executor.execute("click_element", {"id": 1}, cb, threading.Event()).result["status"] == "error"
    executor.execute("read_ui", {}, cb, threading.Event())
    stale = executor.execute("click_element", {"id": 3}, cb, threading.Event())
    assert stale.result["status"] == "error" and "read_ui again" in stale.result["detail"]
    assert controller.calls == []


def test_type_into_clicks_then_types_and_verifies(monkeypatch):
    box = FakeControl("EditControl", "Search or start a new chat", (80, 140, 400, 180))
    box.value = "Mom"
    executor, controller, gate = ui_executor(monkeypatch, focused=box)
    cb = Recorder(gate=gate)
    executor.execute("read_ui", {}, cb, threading.Event())
    outcome = executor.execute("type_into", {"id": 3, "text": "Mom"}, cb, threading.Event())
    assert [name for name, _ in controller.calls] == ["click_at", "type_text"]
    assert outcome.result["field_value"] == "Mom" and "note" not in outcome.result


def test_type_into_refuses_when_focus_is_not_a_text_field(monkeypatch):
    focused = FakeControl("ButtonControl", "Search", (0, 0, 10, 10))
    executor, controller, gate = ui_executor(monkeypatch, focused=focused)
    cb = Recorder(gate=gate)
    executor.execute("read_ui", {}, cb, threading.Event())
    outcome = executor.execute("type_into", {"id": 3, "text": "Mom"}, cb, threading.Event())
    assert outcome.result["status"] == "error" and "not a text field" in outcome.result["detail"]
    assert [name for name, _ in controller.calls] == ["click_at"]


def test_type_text_is_refused_when_nothing_editable_has_focus(monkeypatch):
    focused = FakeControl("ListItemControl", "Chat", (0, 0, 10, 10))
    executor, controller, gate = ui_executor(monkeypatch, focused=focused)
    outcome = executor.execute("type_text", {"text": "hi", "target": "Message box"}, Recorder(gate=gate), threading.Event())
    assert outcome.result["status"] == "error" and controller.calls == []


def test_click_results_report_the_focused_control(monkeypatch):
    box = FakeControl("EditControl", "Search or start a new chat", (0, 0, 10, 10))
    executor, controller, gate = ui_executor(monkeypatch, focused=box)
    outcome = executor.execute("click_at", {"x": 10, "y": 10, "target": "Search"}, Recorder(gate=gate), threading.Event())
    assert outcome.result["focus"] == "Edit 'Search or start a new chat'"


def test_world_state_is_attached_to_results(monkeypatch):
    executor, controller, gate = ui_executor(monkeypatch)
    monkeypatch.setattr(executor, "world_summary", lambda: "Foreground window: 'WhatsApp - Google Chrome'.")
    outcome = executor.execute("take_screenshot", {}, Recorder(gate=gate), threading.Event())
    assert outcome.result["world"].startswith("Foreground window")


def test_ui_tools_follow_flags():
    def names(control, ui):
        return {d.name for d in build_tool(control, True, None, ui).function_declarations}

    assert {"read_ui", "click_element", "type_into"} <= names(True, True)
    assert names(False, True) >= {"read_ui"} and "click_element" not in names(False, True)
    assert not ({"read_ui", "click_element", "type_into"} & names(True, False))


def test_ui_tools_report_when_automation_is_unavailable(monkeypatch):
    monkeypatch.setattr(uia, "_module", lambda: None)
    gate = ConsentGate()
    gate.grant()
    executor = tool_executor.ToolExecutor(Settings(), UiController(), gate)
    outcome = executor.execute("read_ui", {}, Recorder(gate=gate), threading.Event())
    assert outcome.result["status"] == "error" and "click_at" in outcome.result["detail"]


def test_marks_are_drawn_on_frames():
    controller = ScreenController(Settings(), ConsentGate())
    controller.marks = [{"id": 7, "box": (0.2, 0.2, 0.5, 0.4)}]
    image = Image.new("RGB", (1000, 600), (20, 20, 20))
    controller._draw_marks(image)
    assert image.getpixel((200, 200)) != (20, 20, 20)
    assert image.getpixel((900, 500)) == (20, 20, 20)


def test_step_log_writes_json_lines(monkeypatch, tmp_path):
    monkeypatch.delenv("SCREENPILOT_NO_STEPLOG", raising=False)
    from screenpilot import config

    monkeypatch.setattr(config, "USER_DIR", tmp_path)
    steplog.record({"tool": "click_at", "status": "ok"})
    line = (tmp_path / "steps.jsonl").read_text(encoding="utf-8").strip()
    assert '"tool": "click_at"' in line and '"time"' in line


class CornerSensitivePG:
    class FailSafeException(Exception):
        pass

    def __init__(self):
        self.FAILSAFE = True
        self.x = 100
        self.y = 100
        self.moves = 0

    def size(self):
        return (1000, 800)

    def position(self):
        return type("P", (), {"x": self.x, "y": self.y})()

    def moveTo(self, x, y, duration=0):
        if self.FAILSAFE and (self.x, self.y) in {(0, 0), (999, 0), (0, 799), (999, 799)}:
            raise self.FailSafeException()
        self.x, self.y = x, y
        self.moves += 1


class CalibrationController:
    def __init__(self, settings, gate):
        self.pg = CornerSensitivePG()
        CalibrationController.last = self

    def warm_up(self):
        return None

    def monitor(self):
        return {"left": 0, "top": 0, "width": 1000, "height": 800}

    def _pyautogui(self):
        return self.pg


def test_doctor_calibration_survives_the_corner_failsafe_and_restores_it(monkeypatch):
    from screenpilot.diagnostics import doctor

    monkeypatch.setattr(doctor, "ScreenController", CalibrationController)
    assert doctor.calibrate() == 0
    pg = CalibrationController.last.pg
    assert pg.FAILSAFE is True
    assert pg.moves == 10
    assert (pg.x, pg.y) == (500, 400) or (pg.x, pg.y) == (round(0.5 * 999), round(0.5 * 799))
