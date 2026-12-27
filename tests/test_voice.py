import time

from google.genai import types

from glide.agent.prompt import build_system_prompt
from glide.config import Settings
from glide.desktop.speaker import Speaker
from tests.test_session import finish, make_session, wait_until


class Stream:
    def __init__(self):
        self.written = b""

    def write(self, data):
        self.written += data

    def close(self):
        pass


def test_the_speaker_plays_and_then_goes_quiet():
    stream = Stream()
    speaker = Speaker(stream_factory=lambda rate, device: stream)
    speaker.play(b"\x01\x00" * 4800)
    assert speaker.speaking
    assert wait_until(lambda: not speaker.speaking)
    assert len(stream.written) == 9600
    speaker.close()


def test_flush_drops_what_has_not_been_played():
    class Slow(Stream):
        def write(self, data):
            time.sleep(0.05)
            super().write(data)

    stream = Slow()
    speaker = Speaker(stream_factory=lambda rate, device: stream)
    speaker.play(b"\x01\x00" * 48000)
    speaker.flush()
    assert wait_until(lambda: not speaker.speaking)
    assert len(stream.written) < 10000
    speaker.close()


def test_a_missing_sound_device_is_reported_once():
    problems = []

    def broken(rate, device):
        raise OSError("no device")

    speaker = Speaker("", problems.append, broken)
    speaker.play(b"\x01\x00" * 9600)
    assert wait_until(lambda: not speaker.speaking)
    assert problems == ["Cannot play sound: no device"]


def reply():
    part = types.Part(inline_data=types.Blob(data=b"\x01\x00" * 100, mime_type="audio/pcm;rate=24000"))
    content = types.LiveServerContent(model_turn=types.Content(parts=[part]))
    return types.LiveServerMessage(server_content=content)


class Recording:
    played = []

    def __init__(self, *args):
        self.speaking = False

    def play(self, data, rate):
        Recording.played.append((len(data), rate))

    def flush(self):
        pass

    def close(self):
        pass


def run_reply(enabled):
    Recording.played = []
    done = types.LiveServerMessage(server_content=types.LiveServerContent(turn_complete=True))
    session, live, *_ = make_session([[reply(), done]])
    session._speaker_factory = Recording
    session._settings.voice_mode = "sometimes" if enabled else "never"
    session.start()
    time.sleep(0.4)
    finish(session)
    return Recording.played


def test_replies_are_played_only_when_voice_is_on():
    assert run_reply(True) == [(200, 24000)]
    assert run_reply(False) == []


def test_the_prompt_follows_the_setting():
    assert "Speak only when the user asked a question" in build_system_prompt(Settings())
    assert "voice off" in build_system_prompt(Settings(voice_mode="never"))
