from __future__ import annotations

import threading
import time

from PIL import Image
import pytest

from screenpilot.agent.tools import describe_action
from screenpilot.agent.tools import normalize_keys
from screenpilot.config import Settings
from screenpilot.desktop.commands import run_command
from screenpilot.desktop.commands import truncate_middle
from screenpilot.desktop.commands import unwrap_powershell
from screenpilot.desktop.hotkeys import virtual_key
from screenpilot.desktop.screen import Frame
from screenpilot.desktop.screen import ScreenController
from screenpilot.desktop.screen import frames_similar
from screenpilot.desktop.screen import map_point
from screenpilot.desktop.screen import pick_monitor
from screenpilot.models import StopRequested
from screenpilot.security.consent import ConsentGate
from helpers import shell_sleep


def test_map_point_scales_to_monitor():
    monitor = {"left": 100, "top": 50, "width": 1920, "height": 1080}
    assert map_point(0, 0, monitor) == (100, 50)
    assert map_point(1000, 1000, monitor) == (100 + 1919, 50 + 1079)
    assert map_point(500, 500, monitor) == (100 + round(0.5 * 1919), 50 + round(0.5 * 1079))


def test_map_point_clamps_out_of_range():
    monitor = {"left": 0, "top": 0, "width": 1000, "height": 500}
    assert map_point(-40, 2000, monitor) == (0, 499)


def test_pick_monitor_prefers_requested_and_falls_back():
    monitors = [
        {"left": 0, "top": 0, "width": 3000, "height": 1000},
        {"left": 0, "top": 0, "width": 1000, "height": 1000},
        {"left": 1000, "top": 0, "width": 2000, "height": 1000},
    ]
    assert pick_monitor(monitors, 2)["left"] == 1000
    assert pick_monitor(monitors, 9)["width"] == 1000


def test_frames_similar():
    base = bytes([10] * 1024)
    assert frames_similar(base, bytes([11] * 1024))
    assert not frames_similar(base, bytes([90] * 1024))
    assert not frames_similar(b"", b"")


def test_normalize_keys_handles_aliases_and_plus():
    assert normalize_keys(["Control", "L"]) == ["ctrl", "l"]
    assert normalize_keys("ctrl+shift+Esc") == ["ctrl", "shift", "esc"]
    assert normalize_keys(["command", "q"]) == ["cmd", "q"]
    assert normalize_keys(None) == []


def test_describe_action():
    assert describe_action("click_at", {"target": "Save button"}) == "Click Save button"
    assert describe_action("click_at", {"target": "File", "clicks": 2}) == "Double-click File"
    assert describe_action("hotkey", {"keys": ["Control", "S"]}) == "Press ctrl+s"
    assert describe_action("run_command", {"command": "mkdir demo"}) == "$ mkdir demo"
    assert describe_action("take_screenshot", {}) == "Look at the screen"


def test_truncate_middle_keeps_head_and_tail():
    text = "a" * 500 + "b" * 500
    cut = truncate_middle(text, 200)
    assert cut.startswith("a") and cut.endswith("b") and "omitted" in cut and len(cut) < 300


def test_command_runner_runs_and_captures_output():
    result = run_command("echo hello", Settings(), threading.Event())
    assert result["status"] == "ok" and result["exit_code"] == 0 and "hello" in result["stdout"]


def test_command_runner_reports_failure():
    command = "exit 3"
    result = run_command(command, Settings(), threading.Event())
    assert result["status"] == "failed" and result["exit_code"] == 3


def test_command_runner_times_out():
    started = time.monotonic()
    result = run_command(shell_sleep(20), Settings(), threading.Event(), timeout_seconds=1)
    assert result["status"] == "timeout"
    assert time.monotonic() - started < 8


def test_command_runner_stops_on_event():
    stop = threading.Event()
    threading.Timer(0.4, stop.set).start()
    started = time.monotonic()
    with pytest.raises(StopRequested):
        run_command(shell_sleep(20), Settings(), stop)
    assert time.monotonic() - started < 6


def test_command_runner_rejects_missing_directory():
    result = run_command("echo x", Settings(), threading.Event(), working_directory="/definitely/not/here")
    assert result["status"] == "error"


def test_wrapped_powershell_commands_are_unwrapped():
    assert unwrap_powershell('powershell -Command "$x = 1; $x + 1"') == "$x = 1; $x + 1"
    assert unwrap_powershell('powershell -NoProfile -Command "Get-Process | Select -First 1"') == "Get-Process | Select -First 1"
    assert unwrap_powershell('powershell.exe -c "Write-Output \\"hi\\""') == 'Write-Output "hi"'
    assert unwrap_powershell("Get-ChildItem -Force") == "Get-ChildItem -Force"
    assert unwrap_powershell("Set-Content -Path a.ps1 -Value 'x'; powershell -File a.ps1") == "Set-Content -Path a.ps1 -Value 'x'; powershell -File a.ps1"


class SettleController(ScreenController):
    def __init__(self, settings, gate, frames):
        super().__init__(settings, gate)
        self.frames = list(frames)
        self.grabs = 0

    def _grab_image(self):
        self.grabs += 1
        shade = self.frames[min(self.grabs - 1, len(self.frames) - 1)]
        return Image.new("RGB", (64, 64), (shade, shade, shade)), {"left": 0, "top": 0, "width": 64, "height": 64}

    def _make_frame(self, image, monitor):
        return Frame(b"x", 64, 64, self._thumbnail(image))


def test_capture_stable_returns_early_once_screen_settles():
    gate = ConsentGate()
    gate.grant()
    settings = Settings(settle_min_seconds=0.05, settle_max_seconds=3.0)
    controller = SettleController(settings, gate, [10, 60, 120, 200, 200, 200, 200, 200])
    started = time.monotonic()
    frame = controller.capture_stable(threading.Event())
    assert time.monotonic() - started < 1.5
    assert controller.grabs >= 5
    assert frame.thumb[0] == 200


def test_capture_stable_obeys_the_hard_cap():
    gate = ConsentGate()
    gate.grant()
    settings = Settings(settle_min_seconds=0.05, settle_max_seconds=0.4)
    controller = SettleController(settings, gate, list(range(0, 250, 5)))
    started = time.monotonic()
    controller.capture_stable(threading.Event())
    assert time.monotonic() - started < 1.2


def test_capture_stable_is_interruptible():
    gate = ConsentGate()
    gate.grant()
    controller = SettleController(Settings(settle_max_seconds=5.0), gate, list(range(0, 250, 2)))
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    with pytest.raises(StopRequested):
        controller.capture_stable(stop)


def test_virtual_key_mapping_for_the_kill_switch():
    assert virtual_key("esc") == 0x1B
    assert virtual_key("F12") == 0x7B
    assert virtual_key("q") == ord("Q")
    assert virtual_key("nonsense-key") is None


def test_voice_key_names_still_map_for_the_kill_switch():
    assert virtual_key("esc") == 0x1B and virtual_key("rctrl") == 0xA3


def sample_image():
    return Image.new("RGB", (1000, 600), (20, 20, 20))


class FakePG:
    class FailSafeException(Exception):
        pass

    def __init__(self):
        self.clicks = []
        self.position_value = type("P", (), {"x": 0, "y": 0})()

    easeInOutQuad = staticmethod(lambda t: t)

    def position(self):
        return self.position_value

    def moveTo(self, x, y, duration=0, tween=None):
        pass

    def click(self, x=None, y=None, button="left", clicks=1, interval=0):
        self.clicks.append((x, y, button, clicks))


class ClickController(ScreenController):
    def __init__(self, settings, gate):
        super().__init__(settings, gate)
        self._pg = FakePG()

    def monitor(self):
        return {"left": 0, "top": 0, "width": 1000, "height": 1000}


def make_clicker(monkeypatch, windows):
    from screenpilot.desktop import screen as module

    gate = ConsentGate()
    gate.grant()
    monkeypatch.setattr(module, "window_at", lambda x, y: windows(x, y))
    return ClickController(Settings(), gate)


def test_click_on_the_taskbar_is_refused_when_the_target_is_not_the_taskbar(monkeypatch):
    controller = make_clicker(monkeypatch, lambda x, y: ("", "Shell_TrayWnd"))
    result = controller.perform("click_at", {"x": 100, "y": 990, "target": "Unmute microphone button"}, threading.Event())
    assert result["status"] == "error" and "taskbar" in result["detail"].lower()
    assert controller._pg.clicks == []


def test_click_on_the_taskbar_is_allowed_when_the_target_is_a_taskbar_item(monkeypatch):
    controller = make_clicker(monkeypatch, lambda x, y: ("", "Shell_TrayWnd"))
    result = controller.perform("click_at", {"x": 100, "y": 990, "target": "Zoom icon on the taskbar"}, threading.Event())
    assert result["status"] == "ok" and len(controller._pg.clicks) == 1


def test_click_result_reports_the_window_that_was_hit(monkeypatch):
    controller = make_clicker(monkeypatch, lambda x, y: ("Zoom Meeting", "ZPPTMainFrmWndClassEx"))
    result = controller.perform("click_at", {"x": 500, "y": 900, "target": "Unmute button"}, threading.Event())
    assert result["status"] == "ok" and "Zoom Meeting" in result["detail"]


def test_pointer_ripple_fires_after_the_click_not_before(monkeypatch):
    events = []
    controller = make_clicker(monkeypatch, lambda x, y: ("Desktop", "Progman"))
    controller._pg.click = lambda **kwargs: events.append("click")
    controller.pointer_hook = lambda nx, ny: events.append("ripple")
    controller.perform("click_at", {"x": 500, "y": 500, "target": "Folder", "clicks": 2}, threading.Event())
    assert events == ["click", "ripple"]


class FastPG(FakePG):
    def __init__(self):
        super().__init__()
        self.moves = []
        self.writes = []
        self.hotkeys = []

    def moveTo(self, x, y, duration=0, tween=None):
        self.moves.append(duration)

    def write(self, text, interval=0):
        self.writes.append(text)

    def hotkey(self, *keys, interval=0):
        self.hotkeys.append(keys)

    def press(self, key):
        self.hotkeys.append((key,))


def speed_controller(monkeypatch):
    from screenpilot.desktop import screen as module

    gate = ConsentGate()
    gate.grant()
    monkeypatch.setattr(module, "window_at", lambda x, y: ("App", "Class"))
    controller = ClickController(Settings(), gate)
    controller._pg = FastPG()
    return controller


def test_fast_typing_writes_short_text_in_one_call_and_pastes_long_text(monkeypatch):
    import sys as system
    import types as pytypes

    clipboard = []
    fake = pytypes.ModuleType("pyperclip")
    fake.copy = lambda value: clipboard.append(value)
    fake.paste = lambda: "previous"
    monkeypatch.setitem(system.modules, "pyperclip", fake)
    controller = speed_controller(monkeypatch)
    controller.perform("type_text", {"text": "hello", "target": "Box"}, threading.Event())
    assert controller._pg.writes == ["hello"]
    long_text = "word " * 20
    controller.perform("type_text", {"text": long_text, "target": "Box"}, threading.Event())
    assert controller._pg.writes == ["hello"] and long_text in clipboard
    assert any(keys[-1] == "v" for keys in controller._pg.hotkeys)


def test_rms_level_scales_with_loudness():
    from screenpilot.desktop.mic import rms_level

    assert rms_level(b"") == 0.0 and rms_level(b"\x00\x00" * 100) == 0.0
    assert 0.0 < rms_level(b"\x00\x10" * 100) < rms_level(b"\x00\x40" * 100) <= 1.0


def test_end_of_speech_detector_finds_start_and_end():
    from screenpilot.desktop.mic import EndOfSpeechDetector

    detector = EndOfSpeechDetector(threshold=0.05, end_ms=300, start_ms=60)
    events = []
    now = 0.0
    for level in [0.0] * 5 + [0.5] * 6 + [0.0] * 10:
        events.append(detector.update(level, now))
        now += 64.0
    assert [event for event in events if event] == ["start", "end"]
    assert not detector.speaking


def test_end_of_speech_detector_ignores_short_blips_and_adapts_to_noise():
    from screenpilot.desktop.mic import EndOfSpeechDetector

    detector = EndOfSpeechDetector(threshold=0.02, end_ms=300, start_ms=100)
    assert detector.update(0.6, 0.0) == "" and detector.update(0.0, 30.0) == ""
    noisy = EndOfSpeechDetector(threshold=0.02, end_ms=300, start_ms=100)
    events = [noisy.update(0.08, index * 64.0) for index in range(40)]
    assert "start" not in events
    assert noisy.gate > 0.1


def test_the_pointer_moves_almost_instantly(monkeypatch):
    controller = speed_controller(monkeypatch)
    controller.perform("click_at", {"x": 900, "y": 900, "target": "Button"}, threading.Event())
    assert controller._pg.moves[0] <= 0.1


def test_the_settle_wait_is_capped():
    gate = ConsentGate()
    gate.grant()
    settings = Settings(settle_min_seconds=0.05, settle_max_seconds=5.0)
    controller = SettleController(settings, gate, list(range(0, 250, 3)) * 5)
    started = time.monotonic()
    controller.capture_stable(threading.Event())
    assert time.monotonic() - started < 1.6


def test_the_grid_leaves_space_between_its_lines():
    image = sample_image()
    ScreenController._draw_grid(image)
    assert image.getpixel((100, 300)) != (20, 20, 20)
    assert image.getpixel((55, 55)) == (20, 20, 20)


def test_linked_event_follows_its_parent():
    from screenpilot.agent.session import LinkedEvent

    parent = threading.Event()
    child = LinkedEvent(parent)
    assert not child.is_set() and child.wait(0.05) is False
    parent.set()
    assert child.is_set() and child.wait(5) is True
