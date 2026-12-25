from __future__ import annotations

import pytest
from contextlib import asynccontextmanager
import time

from screenpilot.agent import executor as executor_module
from screenpilot.agent.live import LiveAgent
from screenpilot.config import Settings
from screenpilot.desktop.screen import Frame
from screenpilot.security.consent import ConsentGate
from screenpilot.agent.session import OpenMicSession
from helpers import FakeController, FakeMic, GatedTurn, LOUD, LiveClient, LiveSession, QUIET, SessionRecorder, finish, heard, make_session, run_calls, server_message, shell_sleep, tool_message, wait_until


def audio_sends(live):
    return [kwargs["audio"] for kwargs in live.video if "audio" in kwargs]


def test_open_mic_streams_audio_and_reports_levels():
    session, live, cb, _, mic, _ = make_session([], mic=FakeMic([LOUD] * 6))
    assert session.start()
    assert wait_until(lambda: len(audio_sends(live)) >= 6)
    sent = audio_sends(live)[0]
    assert sent.mime_type == "audio/pcm;rate=16000" and sent.data == LOUD
    assert cb.levels and max(cb.levels) > 0.5
    assert session.active and cb.sessions[0] == (True, "")
    finish(session)
    assert cb.sessions[-1] == (False, "Voice session ended.") and mic.stopped


def test_open_mic_can_be_started_again_after_stopping():
    session, live, cb, _, _, _ = make_session([])
    assert session.start() and not session.start()
    finish(session)
    assert session.start()
    finish(session)
    assert [active for active, _ in cb.sessions] == [True, False, True, False]


def test_tool_calls_run_and_done_keeps_the_session_open():
    session, live, cb, _, _, _ = make_session(
        [[tool_message(("run_command", {"command": "echo hi"}))], GatedTurn([tool_message(("done", {"message": "Printed hi"}))], after=1)]
    )
    session.start()
    assert wait_until(lambda: len(live.tool_responses) >= 2)
    assert live.tool_responses[0][0].response["status"] == "ok"
    assert ("answer", "Printed hi") in cb.logs
    assert session.active
    finish(session)


def test_heard_speech_is_logged_and_sets_the_task_intent():
    session, live, cb, _, _, agent = make_session([[heard("use the mouse to open aura")]])
    session.start()
    assert wait_until(lambda: ("heard", "use the mouse to open aura") in cb.logs)
    assert agent.executor.screen_task and not agent.executor.commands_enabled
    finish(session)


def test_barge_in_cancels_the_running_action_without_a_response():
    slow = shell_sleep(20)
    session, live, cb, _, _, _ = make_session(
        [
            [tool_message(("run_command", {"command": slow})), server_message(interrupted=True)],
            [tool_message(("done", {"message": "new instruction"}))],
        ]
    )
    started = time.monotonic()
    session.start()
    assert wait_until(lambda: len(live.tool_responses) >= 1)
    assert time.monotonic() - started < 10
    assert [response.name for response in live.tool_responses[0]] == ["done"]
    finish(session)


def test_esc_cancels_actions_and_tells_the_model():
    session, live, cb, _, _, _ = make_session([[tool_message(("run_command", {"command": shell_sleep(20)}))]])
    session.start()
    assert wait_until(lambda: session.busy)
    session.cancel_actions()
    assert wait_until(lambda: not session.busy)
    assert wait_until(lambda: any("pressed Esc" in str(turns) for turns in live.content))
    assert live.tool_responses == []
    finish(session)


def test_idle_sessions_close_themselves():
    session, live, cb, _, _, _ = make_session([], open_mic_idle_minutes=0.01)
    session.start()
    assert wait_until(lambda: not session.active, timeout=5)
    assert "closed after" in cb.sessions[-1][1]


def test_hybrid_mode_only_sends_speech_and_marks_the_end():
    chunks = [QUIET] * 6 + [LOUD] * 12 + [QUIET] * 30
    session, live, cb, _, _, _ = make_session([], mic=FakeMic(chunks), open_mic_vad="hybrid", vad_end_ms=150)
    session.start()
    assert wait_until(lambda: any("audio_stream_end" in kwargs for kwargs in live.video))
    assert 12 <= len(audio_sends(live)) < len(chunks)
    finish(session)


def test_server_mode_streams_everything():
    chunks = [QUIET] * 4 + [LOUD] * 4
    session, live, cb, _, _, _ = make_session([], mic=FakeMic(chunks))
    session.start()
    assert wait_until(lambda: len(audio_sends(live)) >= len(chunks))
    assert not any("audio_stream_end" in kwargs for kwargs in live.video)
    finish(session)


def test_microphone_errors_end_the_session_with_a_message():
    session, live, cb, _, _, _ = make_session([], mic=FakeMic(error="Could not open the microphone: busy"))
    session.start()
    assert wait_until(lambda: not session.active)
    assert cb.sessions[-1][0] is False and "microphone" in cb.sessions[-1][1]


def test_step_limit_blocks_runaway_actions_until_the_user_speaks():
    session, live, cb, _, _, _ = make_session(
        [[tool_message(("wait", {"seconds": 0.2}))], GatedTurn([tool_message(("wait", {"seconds": 0.2}))], after=1)], max_steps=1
    )
    session.start()
    assert wait_until(lambda: len(live.tool_responses) >= 2)
    assert live.tool_responses[0][0].response["status"] == "ok"
    assert live.tool_responses[1][0].response["status"] == "blocked"
    finish(session)


def test_voice_prompt_and_config_enable_audio_and_transcription():
    from screenpilot.agent.prompt import build_system_prompt

    gate = ConsentGate()
    agent = LiveAgent(Settings(), FakeController(), gate, client_factory=lambda version=None: None)
    config = agent._live_config(None, "gemini-3.8-live")
    assert config.input_audio_transcription is not None and config.output_audio_transcription is not None
    assert config.realtime_input_config.automatic_activity_detection.silence_duration_ms == 500
    assert "Voice session" in build_system_prompt(Settings())
    assert "Grid:" in build_system_prompt(Settings()) and "Grid:" not in build_system_prompt(Settings(grid_overlay=False))
    assert "taskbar" in build_system_prompt(Settings()) and "clicked_window" in build_system_prompt(Settings())
    assert config.response_modalities == ["AUDIO"]


def test_open_session_can_send_events_to_the_model():
    session, live, cb, _, _, _ = make_session([])
    assert session.send_event("ignored while closed") is None
    session.start()
    assert wait_until(lambda: session._state is not None and session._state.session is not None)
    session.send_event("Tic-tac-toe: the user played X in cell 5.")
    assert wait_until(lambda: any("cell 5" in str(turns) for turns in live.content))
    finish(session)


def test_commands_run_without_touching_the_screen():
    replies, cb, controller = run_calls(("run_command", {"command": "echo made"}))
    assert replies[0]["status"] == "ok"
    assert controller.captures == 0 and cb.access_requests == 0


def test_a_screen_action_sends_a_fresh_frame():
    session, live, _, controller, _, _ = make_session([[tool_message(("click_at", {"x": 500, "y": 500, "target": "Chat"}))]], granted=True)
    session.start()
    assert wait_until(lambda: live.tool_responses)
    finish(session)
    assert [name for name, _ in controller.calls] == ["click_at"]
    assert any("video" in sent and sent["video"].mime_type == "image/jpeg" for sent in live.video)


def test_denied_screen_access_is_reported_to_the_model():
    replies, cb, controller = run_calls(("click_at", {"x": 1, "y": 1, "target": "Thing"}), allow_access=False)
    assert replies[0]["status"] == "denied" and cb.access_requests == 1
    assert controller.calls == [] and controller.captures == 0


def test_risky_click_asks_and_respects_denial():
    replies, cb, controller = run_calls(("click_at", {"x": 900, "y": 900, "target": "Delete account"}), approve=False, granted=True)
    assert "Delete account" in cb.confirmations[0][0]
    assert replies[0]["status"] == "denied" and controller.calls == []


def test_auto_approve_skips_every_prompt():
    _, cb, controller = run_calls(
        ("click_at", {"x": 900, "y": 900, "target": "Delete account"}), approve=False, granted=True, auto_approve=True
    )
    assert not cb.confirmations and len(controller.calls) == 1


def test_blocked_command_never_runs_even_with_auto_approve(monkeypatch):
    monkeypatch.setattr(executor_module, "run_command", lambda *a, **k: pytest.fail("this command must never reach the shell"))
    replies, cb, _ = run_calls(("run_command", {"command": "rm -rf ~"}), auto_approve=True)
    assert replies[0]["status"] == "blocked" and not cb.confirmations


def test_denied_risky_command_is_not_run(monkeypatch, tmp_path):
    monkeypatch.setattr(executor_module, "run_command", lambda *a, **k: pytest.fail("this command must never reach the shell"))
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    replies, cb, _ = run_calls(("run_command", {"command": f"rm {victim}"}), approve=False)
    assert cb.confirmations and victim.exists() and replies[0]["status"] == "denied"


def test_batch_limit_skips_extra_actions():
    clicks = [("click_at", {"x": i, "y": i, "target": "A"}) for i in (1, 2, 3)]
    replies, _, controller = run_calls(*clicks, granted=True, max_batch=2)
    assert len(controller.calls) == 2 and replies[2]["status"] == "skipped"


def test_commands_are_off_when_the_user_asks_for_the_mouse():
    replies, _, _ = run_calls(("run_command", {"command": "echo sneaky"}), heard_text="use the mouse to open aura")
    assert replies[0]["status"] == "blocked"


def test_launch_commands_tell_the_model_to_wait_for_the_window():
    replies, _, _ = run_calls(("run_command", {"command": "echo https://example.com"}))
    assert "wait_for_window" in replies[0]["note"]


def test_model_is_warned_when_the_screen_does_not_change():
    class Still(FakeController):
        def capture_stable(self, stop):
            self.captures += 1
            return Frame(b"jpeg", 100, 100, bytes([50]) * 1024)

        def capture(self):
            return self.capture_stable(None)

    click = ("click_at", {"x": 5, "y": 5, "target": "Folder"})
    turns = [[tool_message(click)], GatedTurn([tool_message(click)], after=1), GatedTurn([tool_message(click)], after=2)]
    session, live, _, _, _, agent = make_session(turns, granted=True)
    agent.controller = agent.executor._controller = Still()
    session.start()
    assert wait_until(lambda: len(live.tool_responses) >= 3)
    finish(session)
    last = live.tool_responses[2][0].response
    assert last["screen_changed"] is False and "Do not repeat" in last["note"]


def test_session_probes_other_endpoints_after_a_404():
    live = LiveSession([])
    seen = []

    def factory(version=None):
        seen.append(version)
        if version is None:
            return LiveClient(error=RuntimeError("server rejected WebSocket connection: HTTP 404"))
        return LiveClient(live)

    settings = Settings()
    agent = LiveAgent(settings, FakeController(), ConsentGate(), client_factory=factory)
    cb = SessionRecorder()
    session = OpenMicSession(agent, settings, cb, mic_factory=FakeMic)
    session.start()
    assert wait_until(lambda: session._state is not None and session._state.session is not None)
    finish(session)
    assert seen[:2] == [None, "v1alpha"]
    assert any("404" in message for _, message in cb.logs)


def test_session_reports_when_every_endpoint_fails():
    models = []

    class Failing(LiveClient):
        @asynccontextmanager
        async def connect(self, model, config):
            models.append(model)
            raise RuntimeError("server rejected WebSocket connection: HTTP 404")
            yield None

    settings = Settings()
    agent = LiveAgent(settings, FakeController(), ConsentGate(), client_factory=lambda version=None: Failing())
    cb = SessionRecorder()
    session = OpenMicSession(agent, settings, cb, mic_factory=FakeMic)
    session.start()
    assert wait_until(lambda: not session.active)
    assert "gemini-3.8-live" in models and "gemini-3.1-flash-live-preview" in models
    assert cb.sessions[-1][1].startswith("Live voice is unavailable")
