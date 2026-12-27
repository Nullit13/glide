from __future__ import annotations

import threading

import pytest
from google.genai import types

from actions import describe_action, normalize_keys
from config import Settings
from consent import ConsentGate
from gemini_agent import ScreenAgent, build_tool
from models import AgentResult, AgentState, ScreenViewDenied, StopRequested
from safety import assess, needs_confirmation
from screen_controller import Frame, frames_similar, map_point, pick_monitor


def test_map_point_scales_to_monitor():
    monitor = {"left": 100, "top": 50, "width": 1920, "height": 1080}
    assert map_point(0, 0, monitor) == (100, 50)
    assert map_point(1000, 1000, monitor) == (100 + 1919, 50 + 1079)
    assert map_point(500, 500, monitor) == (100 + round(0.5 * 1919), 50 + round(0.5 * 1079))


def test_map_point_clamps_out_of_range():
    monitor = {"left": 0, "top": 0, "width": 1000, "height": 500}
    assert map_point(-40, 2000, monitor) == (0, 499)


def test_pick_monitor_prefers_requested_and_falls_back():
    monitors = [{"left": 0, "top": 0, "width": 3000, "height": 1000}, {"left": 0, "top": 0, "width": 1000, "height": 1000}, {"left": 1000, "top": 0, "width": 2000, "height": 1000}]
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


def test_assess_flags_risky_targets():
    assert assess("click_at", {"target": "Delete account button"}).risky
    assert assess("click_at", {"target": "Place order"}).risky
    assert not assess("click_at", {"target": "Search box"}).risky


def test_assess_flags_sensitive_typing_and_commands():
    assert assess("type_text", {"text": "hunter2", "target": "Password field"}).risky
    assert assess("type_text", {"text": "sudo rm -rf /", "target": "Terminal"}).risky
    assert not assess("type_text", {"text": "hello", "target": "Message box"}).risky


def test_assess_flags_dangerous_hotkeys():
    assert assess("hotkey", {"keys": ["alt", "F4"]}).risky
    assert assess("hotkey", {"keys": ["Control", "W"]}).risky
    assert not assess("hotkey", {"keys": ["ctrl", "c"]}).risky


def test_confirmation_modes():
    safe = assess("click_at", {"target": "Search"})
    risky = assess("click_at", {"target": "Delete"})
    assert not needs_confirmation("risky", "click_at", safe)
    assert needs_confirmation("risky", "click_at", risky)
    assert needs_confirmation("always", "click_at", safe)
    assert not needs_confirmation("never", "click_at", risky)
    assert not needs_confirmation("always", "done", safe)
    assert not needs_confirmation("always", "move_to", safe)


def test_describe_action():
    assert describe_action("click_at", {"target": "Save button"}) == "Click Save button"
    assert describe_action("click_at", {"target": "File", "clicks": 2}) == "Double-click File"
    assert describe_action("hotkey", {"keys": ["Control", "S"]}) == "Press ctrl+s"


def test_settings_normalization():
    settings = Settings(model="  ", confirm_mode="weird", max_steps=500)
    settings.normalize()
    assert settings.model == "gemini-3.5-flash"
    assert settings.confirm_mode == "risky"
    assert settings.max_steps == 100


def test_tool_declarations_respect_control_flag():
    full = {d.name for d in build_tool(True).function_declarations}
    observe = {d.name for d in build_tool(False).function_declarations}
    assert {"click_at", "type_text", "hotkey", "scroll", "wait", "done", "move_to", "drag"} <= full
    assert observe == {"wait", "done"}


class FakeController:
    def __init__(self):
        self.calls = []
        self.captures = 0
        self.pointer_hook = lambda nx, ny: None

    def capture(self):
        self.captures += 1
        return Frame(b"jpeg", 100, 100, bytes([(self.captures * 40) % 250]) * 1024)

    def perform(self, name, args, stop):
        self.calls.append((name, args))
        return {"status": "ok", "detail": "fine"}


class Recorder:
    def __init__(self, approve=True):
        self.approve = approve
        self.states = []
        self.logs = []
        self.confirmations = []

    def on_state(self, state):
        self.states.append(state)

    def on_log(self, message, kind="info"):
        self.logs.append((kind, message))

    def on_pointer(self, nx, ny):
        pass

    def confirm(self, summary, reason, cancel):
        self.confirmations.append((summary, reason))
        return self.approve

    def on_finished(self, result):
        pass


class FakeModels:
    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def generate_content(self, model, contents, config):
        self.requests.append((model, len(contents)))
        return self.script.pop(0)


class FakeClient:
    def __init__(self, script):
        self.models = FakeModels(script)


def call_response(name, **args):
    part = types.Part(function_call=types.FunctionCall(name=name, args=args))
    content = types.Content(role="model", parts=[part])
    return types.GenerateContentResponse(candidates=[types.Candidate(content=content)])


def make_agent(script, **overrides):
    settings = Settings(settle_seconds=0.0, **overrides)
    gate = ConsentGate()
    gate.grant()
    controller = FakeController()
    client = FakeClient(script)
    agent = ScreenAgent(settings, controller, gate, client_factory=lambda: client)
    return agent, controller, gate, client


def test_agent_runs_actions_then_finishes():
    agent, controller, _, client = make_agent(
        [
            call_response("click_at", x=500, y=400, target="Search box"),
            call_response("type_text", text="hello", target="Search box"),
            call_response("done", message="All done", success=True),
        ]
    )
    cb = Recorder()
    result = agent.run("search hello", cb, threading.Event())
    assert result.success and result.message == "All done"
    assert [name for name, _ in controller.calls] == ["click_at", "type_text"]
    assert not cb.confirmations
    assert AgentState.ACTING in cb.states and AgentState.THINKING in cb.states


def test_agent_asks_confirmation_and_respects_denial():
    agent, controller, _, client = make_agent(
        [
            call_response("click_at", x=900, y=900, target="Delete account"),
            call_response("done", message="Could not proceed", success=False),
        ]
    )
    cb = Recorder(approve=False)
    result = agent.run("remove my account", cb, threading.Event())
    assert cb.confirmations and "Delete account" in cb.confirmations[0][0]
    assert controller.calls == []
    assert not result.success


def test_agent_stops_when_event_set():
    agent, controller, _, _ = make_agent([call_response("done", message="x")])
    stop = threading.Event()
    stop.set()
    with pytest.raises(StopRequested):
        agent.run("anything", Recorder(), stop)
    assert controller.calls == []


def test_agent_halts_when_permission_revoked():
    agent, controller, gate, _ = make_agent([call_response("done", message="x")])
    gate.pause()
    with pytest.raises(ScreenViewDenied):
        agent.run("anything", Recorder(), threading.Event())


def test_agent_reports_step_limit():
    script = [call_response("wait", seconds=0.2) for _ in range(3)]
    agent, controller, _, _ = make_agent(script, max_steps=3)
    result = agent.run("loop", Recorder(), threading.Event())
    assert isinstance(result, AgentResult)
    assert not result.success and "limit" in result.message.lower()
