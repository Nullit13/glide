import time

import pytest
from google.genai import types

from glide.config import Settings
from glide.models import AgentState
from glide.security.consent import ConsentGate
from glide.security.speech import reply_kind
from glide.ui.pill import Pill
from tests.test_session import finish, make_session
from tests.test_ui import qapp  # noqa: F401
from tests.test_voice import Recording, reply


@pytest.mark.parametrize("text", [
    "open youtube in chrome", "Can you open Chrome, please?", "hey glide close this tab",
    "please search how to tie a tie", "show me my calendar", "turn off the light", "افتح كروم",
])
def test_commands_are_silent(text):
    assert reply_kind(text) == "command"


@pytest.mark.parametrize("text", [
    "do I have python installed in my computer", "what's on my calendar today", "can you tell me the time",
    "open the file and read it to me", "run the morning brief", "is chrome open?", "شو عندي اليوم",
])
def test_questions_are_spoken(text):
    assert reply_kind(text) == "ask"


def heard(text):
    content = types.LiveServerContent(input_transcription=types.Transcription(text=text))
    return types.LiveServerMessage(server_content=content)


def done():
    return types.LiveServerMessage(server_content=types.LiveServerContent(turn_complete=True))


@pytest.mark.parametrize("messages, played", [
    ([heard("open chrome"), reply(), done()], 0),
    ([reply(), heard("open chrome"), done()], 0),
    ([heard("do I have python?"), reply(), done()], 1),
    ([reply(), heard("do I have python?"), done()], 1),
    ([heard("open chrome"), done(), reply(), done()], 0),
    ([heard("open chrome"), done(), reply(), heard("what time is it?"), done()], 1),
])
def test_audio_follows_the_request_whichever_arrives_first(messages, played):
    Recording.played = []
    session = make_session([messages])[0]
    session._speaker_factory = Recording
    session.start()
    time.sleep(0.4)
    finish(session)
    assert len(Recording.played) == played


def test_the_loading_bar_runs_only_while_working(qapp):
    pill = Pill(Settings(), ConsentGate())
    pill.present()
    pill.set_session(True)
    for state, running in ((AgentState.THINKING, True), (AgentState.RUNNING, True), (AgentState.LISTENING, False)):
        pill._on_state(state)
        assert pill._progress.isActive() is running
    pill.close()
