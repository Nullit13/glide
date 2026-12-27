import threading
import time

from glide import config
from glide.agent.live import LiveAgent
from glide.config import Settings
from glide.security.consent import ConsentGate
from tests.test_desktop import SettleController


def settle(frames, before_shade):
    gate = ConsentGate()
    gate.grant()
    controller = SettleController(Settings(), gate, frames)
    before = controller._thumbnail(__import__("PIL.Image").Image.new("RGB", (64, 64), (before_shade,) * 3))
    started = time.monotonic()
    frame = controller.capture_stable(threading.Event(), before)
    return frame, time.monotonic() - started


def test_a_visible_change_ends_the_wait_early():
    frame, seconds = settle([200], 10)
    assert frame.thumb[0] == 200 and seconds < 0.28


def test_an_unchanged_screen_gets_a_grace_period():
    frame, seconds = settle([10, 10, 10, 200], 10)
    assert frame.thumb[0] == 200
    _, idle = settle([10], 10)
    assert 0.28 <= idle < 0.8


def test_the_endpoint_that_connected_is_tried_first_next_time(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "USER_DIR", tmp_path)
    settings = Settings(api_key="k")
    first = LiveAgent(settings, None, ConsentGate())
    first.remember_endpoint(settings.live_fallback_model, "v1alpha")
    second = LiveAgent(settings, None, ConsentGate())
    assert second._candidates()[0] == (settings.live_fallback_model, "v1alpha")
    settings.live_model = "another-model"
    assert second._candidates()[0] == ("another-model", None)


def test_nudge_sends_one_frame_only_when_the_screen_may_be_seen():
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    from glide.agent.live import _FrameStreamer
    from tests.helpers import FakeController

    sent = []

    class Session:
        async def send_realtime_input(self, **kwargs):
            sent.append(kwargs)

    gate = ConsentGate()
    agent = LiveAgent(Settings(live_stream="always"), FakeController(), gate, client_factory=lambda version=None: None)
    with ThreadPoolExecutor(1) as pool:
        streamer = _FrameStreamer(agent, Session(), None, threading.Event(), pool)
        asyncio.run(streamer.nudge())
        assert not sent
        gate.grant()
        asyncio.run(streamer.nudge())
    assert len(sent) == 1 and "video" in sent[0]
