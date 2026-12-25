from __future__ import annotations

from contextlib import asynccontextmanager
import asyncio
import sys
import threading
import time

from google.genai import types

from screenpilot.agent.live import LiveAgent
from screenpilot.config import Settings
from screenpilot.desktop.screen import Frame
from screenpilot.security.consent import ConsentGate


LOUD = b"\xff\x3f" * 512
QUIET = b"\x00\x00" * 512


class FakeController:
    def __init__(self):
        self.calls = []
        self.captures = 0
        self.stable_captures = 0
        self.pointer_hook = lambda nx, ny: None

    def _frame(self):
        return Frame(b"jpeg", 100, 100, bytes([(self.captures * 40) % 250]) * 1024)

    def capture(self):
        self.captures += 1
        return self._frame()

    def capture_stable(self, stop):
        self.captures += 1
        self.stable_captures += 1
        return self._frame()

    def perform(self, name, args, stop):
        self.calls.append((name, args))
        return {"status": "ok", "detail": "fine"}


class Recorder:
    def __init__(self, approve=True, allow_access=True, gate=None):
        self.approve = approve
        self.allow_access = allow_access
        self.gate = gate
        self.states = []
        self.logs = []
        self.confirmations = []
        self.access_requests = 0

    def on_state(self, state):
        self.states.append(state)

    def on_log(self, message, kind="info"):
        self.logs.append((kind, message))

    def on_pointer(self, nx, ny):
        pass

    def confirm(self, summary, reason, cancel):
        self.confirmations.append((summary, reason))
        return self.approve

    def request_screen_access(self, cancel):
        self.access_requests += 1
        if self.allow_access and self.gate is not None:
            self.gate.grant()
        return self.allow_access


class LiveSession:
    def __init__(self, turns):
        self.turns = list(turns)
        self.video = []
        self.tool_responses = []
        self.content = []

    async def send_client_content(self, turns=None, turn_complete=True):
        self.content.append(turns)

    async def send_realtime_input(self, **kwargs):
        self.video.append(kwargs)

    async def send_tool_response(self, function_responses):
        self.tool_responses.append(function_responses)

    async def receive(self):
        if not self.turns:
            await asyncio.sleep(0.05)
            return
        turn = self.turns.pop(0)
        after = getattr(turn, "after", 0)
        deadline = time.monotonic() + 5.0
        while len(self.tool_responses) < after and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        for message in turn:
            yield message


class GatedTurn(list):
    def __init__(self, messages, after=0):
        super().__init__(messages)
        self.after = after


class LiveClient:
    def __init__(self, session=None, error=None):
        self.session = session
        self.error = error
        self.aio = self
        self.live = self
        self.models = []

    @asynccontextmanager
    async def connect(self, model, config):
        self.models.append(model)
        if self.error is not None:
            raise self.error
        yield self.session


def tool_message(*calls):
    function_calls = [types.FunctionCall(id=str(i), name=name, args=args) for i, (name, args) in enumerate(calls)]
    return types.LiveServerMessage(tool_call=types.LiveServerToolCall(function_calls=function_calls))


def shell_sleep(seconds: int) -> str:
    return f"Start-Sleep -Seconds {seconds}" if sys.platform == "win32" else f"sleep {seconds}"


def server_message(**content):
    return types.LiveServerMessage(server_content=types.LiveServerContent(**content))


def heard(text, complete=True):
    return server_message(input_transcription=types.Transcription(text=text), turn_complete=complete)


class FakeMic:
    def __init__(self, chunks=None, error=None):
        self.chunks = list(chunks or [])
        self.error = error
        self.on_chunk = None
        self.started = False
        self.stopped = False
        self.level = 0.0

    def start(self, on_chunk):
        if self.error:
            return self.error
        self.on_chunk = on_chunk
        self.started = True
        threading.Thread(target=self._feed, daemon=True).start()
        return None

    def _feed(self):
        for chunk in self.chunks:
            time.sleep(0.01)
            callback = self.on_chunk
            if callback is None:
                return
            callback(chunk)

    def stop(self):
        self.stopped = True
        self.on_chunk = None


class SessionRecorder(Recorder):
    def __init__(self, gate=None):
        super().__init__(gate=gate)
        self.levels = []
        self.sessions = []

    def on_level(self, level):
        self.levels.append(level)

    def on_session(self, active, message):
        self.sessions.append((active, message))


def make_session(turns, mic=None, granted=False, **overrides):
    from screenpilot.agent.session import OpenMicSession

    settings = Settings(settle_min_seconds=0.0, settle_max_seconds=0.0, **overrides)
    gate = ConsentGate()
    if granted:
        gate.grant()
    controller = FakeController()
    live = LiveSession(turns)
    client = LiveClient(live)
    agent = LiveAgent(settings, controller, gate, client_factory=lambda version=None: client)
    callbacks = SessionRecorder(gate)
    mic = mic or FakeMic()
    session = OpenMicSession(agent, settings, callbacks, mic_factory=lambda: mic)
    return session, live, callbacks, controller, mic, agent


def wait_until(condition, timeout=6.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


def finish(session):
    session.stop()
    session.join(5)
    assert not session.active


def run_calls(*calls, approve=True, allow_access=True, granted=False, heard_text="", **overrides):
    """Deliver one batch of tool calls to a live voice session and return the replies."""
    turns = ([[heard(heard_text)]] if heard_text else []) + [[tool_message(*calls)]]
    session, live, cb, controller, _, _ = make_session(turns, granted=granted, **overrides)
    cb.approve, cb.allow_access = approve, allow_access
    session.start()
    assert wait_until(lambda: live.tool_responses)
    finish(session)
    return [response.response for response in live.tool_responses[0]], cb, controller
