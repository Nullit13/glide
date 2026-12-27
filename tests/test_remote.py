import json
import shutil
import threading
import time

import pytest

from glide import config, workers
from glide.remote import store
from glide.remote.bridge import TelegramBridge
from glide.remote.task import Collector, RemoteTask
from glide.security.safety import assess_command
from glide.ui.telegram_tab import TelegramTab
from tests.helpers import GatedTurn, make_session, server_message, tool_message, wait_until
from tests.test_ui import qapp  # noqa: F401

OWNER = 42


class FakeApi:
    def __init__(self):
        self.sent, self.photos, self.calls = [], [], []

    def call(self, method, wait=20.0, **params):
        self.calls.append((method, params))
        if method == "sendMessage":
            self.sent.append(params)
        return {}

    def send_photo(self, chat, jpeg):
        self.photos.append((chat, jpeg))

    def texts(self):
        return [item["text"] for item in self.sent]


def message(text, sender=OWNER, age=0, chat="private"):
    return {"message": {"from": {"id": sender, "username": "sam"}, "chat": {"type": chat}, "text": text, "date": time.time() - age}}


def bridge_with(turns=(), paired=True, **overrides):
    store.save({"enabled": True, "token": "t", "owner_id": OWNER if paired else 0, "owner_name": "sam" if paired else ""})
    session, live, screen, controller, _, agent = make_session(list(turns), api_key="key", **overrides)
    sent_text = []

    async def send_realtime_input(**kwargs):
        if "text" in kwargs:
            sent_text.append(kwargs["text"])

    live.send_realtime_input = send_realtime_input
    bridge = TelegramBridge(agent, agent.settings, session, screen, screenshot=lambda monitor: b"jpeg")
    bridge._api = FakeApi()
    return bridge, bridge._api, live, agent, sent_text


def done(text):
    return tool_message(("done", {"message": text}))


def test_pairing_needs_the_code_and_then_only_the_owner_is_heard():
    bridge, api, _, _, _ = bridge_with(paired=False)
    bridge.handle(message("create a folder"))
    bridge.handle(message("/pair WRONG", sender=7))
    assert not store.load()["owner_id"] and all("Not paired" in text for text in api.texts())
    bridge.handle(message(f"/pair {bridge.code.lower()}"))
    assert store.load()["owner_id"] == OWNER
    api.sent.clear()
    bridge.handle(message("/status", sender=7))
    bridge.handle(message("/status", chat="group"))
    assert not api.sent
    bridge.handle(message("/status"))
    assert api.texts() == ["Idle."]


def test_the_code_changes_after_repeated_wrong_guesses():
    bridge, _, _, _, _ = bridge_with(paired=False)
    first = bridge.code
    for _ in range(5):
        bridge.handle(message("/pair NOPE", sender=7))
    assert bridge.code != first


def test_a_message_becomes_a_task_and_the_result_comes_back():
    bridge, api, live, agent, sent_text = bridge_with([[done("Created the folder Trip.")]])
    bridge.handle(message("create a folder called Trip on the desktop"))
    assert wait_until(lambda: "Created the folder Trip." in api.texts())
    assert sent_text == ["create a folder called Trip on the desktop"]
    assert live.tool_responses and not agent.remote and not agent.executor.remote_guard


def test_old_messages_are_not_run():
    bridge, api, _, _, sent_text = bridge_with()
    bridge.handle(message("delete everything", age=3600))
    assert "too long ago" in api.texts()[0] and not sent_text and not bridge.busy


def test_the_screen_command_sends_a_picture():
    bridge, api, _, _, _ = bridge_with()
    bridge.handle(message("/screen"))
    assert api.photos == [(OWNER, b"jpeg")]


@pytest.mark.parametrize("verdict, status", [("n", "denied"), ("y", "ok")])
def test_risky_commands_ask_on_the_phone_even_with_approvals_off(verdict, status, monkeypatch):
    from glide.agent import executor

    ran = []
    monkeypatch.setattr(executor, "run_command", lambda *a, **k: ran.append(a) or {"status": "ok", "exit_code": 0})
    turns = [[tool_message(("run_command", {"command": "pip install nothing-here"}))], GatedTurn([done("Finished")], after=1)]
    bridge, api, live, _, _ = bridge_with(turns, auto_approve=True)
    bridge.handle(message("install the thing"))
    assert wait_until(lambda: any("reply_markup" in item for item in api.sent))
    key = next(item for item in api.sent if "reply_markup" in item)["reply_markup"]["inline_keyboard"][0][0]["callback_data"][2:]
    bridge.handle({"callback_query": {"id": "1", "from": {"id": 7}, "data": f"y:{key}"}})
    assert not live.tool_responses, "a stranger cannot approve"
    bridge.handle({"callback_query": {"id": "2", "from": {"id": OWNER}, "data": f"{verdict}:{key}"}})
    assert wait_until(lambda: not bridge.busy)
    assert live.tool_responses[0][0].response["status"] == status
    assert bool(ran) is (status == "ok")


def test_stop_cancels_a_waiting_task_and_a_second_task_is_refused():
    bridge, api, _, agent, _ = bridge_with([])
    bridge.handle(message("do something slow"))
    assert wait_until(lambda: "Working on it." in api.texts())
    bridge.handle(message("another one"))
    assert any("Still working" in text for text in api.texts())
    bridge.handle(message("/stop"))
    assert wait_until(lambda: not bridge.busy)
    assert api.texts()[-1] == "Stopped." and not agent.remote


def test_a_turn_without_done_still_finishes(monkeypatch):
    from glide.remote import task

    monkeypatch.setattr(task, "QUIET_SECONDS", 0.3)
    turns = [[server_message(output_transcription={"text": "You have three files."}, turn_complete=True)]]
    session, live, screen, _, _, agent = make_session(turns, api_key="key")

    async def send_realtime_input(**kwargs):
        pass

    live.send_realtime_input = send_realtime_input
    result = RemoteTask(agent, agent.settings, Collector(screen, lambda *a: False)).run("how many files?", threading.Event())
    assert result == "You have three files."


def test_the_model_is_told_the_task_came_from_a_phone():
    _, _, _, _, _, agent = make_session([])
    agent.remote = True
    assert "on their phone" in str(agent._live_config(None, "gemini-3.8-live").system_instruction)


def test_the_bot_token_is_out_of_reach_of_commands():
    assert assess_command("type %APPDATA%\\Glide\\telegram.json").blocked
    assert assess_command("type %APPDATA%\\ScreenPilot\\config.json").blocked


def test_the_token_stays_out_of_errors(monkeypatch):
    import urllib.request

    from glide.remote.api import TelegramApi, TelegramError

    def broken(request, timeout):
        raise OSError(f"cannot open {request.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", broken)
    with pytest.raises(TelegramError) as caught:
        TelegramApi("123:secret").call("getMe")
    assert "secret" not in str(caught.value)


def test_the_tab_saves_and_shows_the_pairing_code(qapp):
    store.save({})
    bridge, _, _, _, _ = bridge_with(paired=False)
    bridge.restart = lambda: None
    tab = TelegramTab()
    tab.connect_bridge(bridge)
    tab.token.setText(" 123:abc ")
    tab.enabled.setChecked(True)
    tab.save()
    assert store.load()["token"] == "123:abc" and bridge.code in tab.pairing.text()


def test_old_settings_are_carried_over_once(tmp_path, monkeypatch):
    old, new = tmp_path / "ScreenPilot", tmp_path / "Glide"
    (old / "connectors").mkdir(parents=True)
    (old / "config.json").write_text(json.dumps({"api_key": "old-key"}), encoding="utf-8")
    (old / "connectors" / "gmail.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(config, "USER_DIR", new)
    monkeypatch.delenv("GLIDE_HOME", raising=False)
    assert config.adopt_old_data()
    assert (new / "connectors" / "gmail.json").is_file() and (old / "config.json").is_file()
    assert config.load_settings().api_key == "old-key"
    assert not config.adopt_old_data()


def test_a_packaged_executable_starts_its_helpers_without_dash_m(monkeypatch):
    import sys

    assert workers.command("web")[1:] == ["-m", "glide.web_worker"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert workers.command("ics", "2026-12-27", "1")[1:] == [workers.FLAG, "ics", "2026-12-27", "1"]
    assert workers.folder() is None
