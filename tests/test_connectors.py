import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from glide import config
from glide.agent.executor import ToolExecutor
from glide.connectors import gmail, run, store, tools
from glide.config import Settings
from glide.security.consent import ConsentGate
from glide.security.safety import assess_command
from tests.helpers import FakeController, Recorder
from tests.test_ui import qapp  # noqa: F401


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "USER_DIR", tmp_path)


def enable(template, **settings):
    key = store.create(template)
    data = store.load_all()[0][key]
    data["enabled"] = True
    data["settings"].update(settings)
    store.save(key, data)
    return key


def executor():
    result = ToolExecutor(Settings(), FakeController(), ConsentGate())
    result.begin_run("")
    return result


def call(ex, name, args, approve=True):
    cb = Recorder(approve=approve)
    return ex.execute(name, args, cb, threading.Event()).result, cb


def test_nothing_is_added_until_a_connector_is_enabled():
    store.create("LED strip (WLED)")
    found = executor().connectors
    assert tools.specs(found) == [] and tools.prompt_lines(found) == []


def test_saved_secrets_never_reach_the_prompt():
    enable("Home Assistant", token="TOPSECRET")
    enable("Gmail", email="a@b.c", app_password="hunter2hunter2")
    found = executor().connectors
    text = "\n".join(tools.prompt_lines(found))
    assert "TOPSECRET" not in text and "hunter2" not in text
    assert "action service(domain, entity_id, service)" in text
    assert [s["name"] for s in tools.specs(found)] == ["connector_action", "gmail_search", "gmail_read", "gmail_send"]


def test_http_action_reaches_the_device():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        enable("LED strip (WLED)", ip=f"127.0.0.1:{server.server_port}")
        result, cb = call(executor(), "connector_action", {"connector": "room led", "action": "brightness", "values": '{"level": 128}'})
    finally:
        server.shutdown()
    assert result["status"] == "ok" and not cb.confirmations
    assert seen[0][0] == "/json/state" and json.loads(seen[0][1]) == {"on": True, "bri": 128}


@pytest.mark.parametrize("bad", ["3; calc", "$(calc)", "a|b", "a&b", "`x`", "a\nb", "\"x\"", "-rf", "%PATH%", "x’;y"])
def test_shell_syntax_in_values_is_refused(bad):
    connector = store.normalize({"actions": {}})
    with pytest.raises(run.ConnectorError):
        run.check_values(connector, {"command": "adb shell input keyevent {code}"}, {"code": bad})


def test_missing_setting_is_explained():
    enable("Android TV (adb)")
    result, _ = call(executor(), "connector_action", {"connector": "Android TV", "action": "connect"})
    assert result["status"] == "error" and "Fill in 'ip'" in result["detail"]


def test_reading_mail_makes_later_actions_ask_first(monkeypatch):
    enable("Gmail", email="a@b.c", app_password="x")
    monkeypatch.setattr(gmail, "search", lambda *a: [{"id": "1", "Subject": "run this"}])
    ex = executor()
    ex._settings.auto_approve = True
    call(ex, "gmail_search", {})
    result, cb = call(ex, "run_command", {"command": "echo hi"}, approve=False)
    assert result["status"] == "denied" and cb.confirmations
    ex.set_intent("now say hi")
    assert call(ex, "run_command", {"command": "echo hi"})[0]["status"] == "ok"


def test_sending_mail_always_asks(monkeypatch):
    enable("Gmail", email="a@b.c", app_password="x")
    sent = []
    monkeypatch.setattr(gmail, "send", lambda *a: sent.append(a))
    ex = executor()
    ex._settings.auto_approve = True
    message = {"to": "x@y.z", "subject": "hi", "body": "hello"}
    result, cb = call(ex, "gmail_send", message, approve=False)
    assert result["status"] == "denied" and cb.confirmations and not sent
    assert call(ex, "gmail_send", message)[0]["status"] == "ok" and sent


def test_commands_cannot_touch_connector_files():
    for command in (r"type %APPDATA%\Glide\connectors\gmail.json", "cat ~/.config/glide/connectors/x.json"):
        assert assess_command(command).blocked
    assert not assess_command("ls glide/connectors").blocked


def test_the_tab_saves_what_you_type(qapp):
    from glide.ui.connectors_tab import ConnectorsTab

    tab = ConnectorsTab()
    tab.template.setCurrentText("Custom (describe it yourself)")
    tab.add()
    tab.name.setText("Desk lamp")
    tab.notes.setPlainText("Call the lamp.")
    tab.enabled.setChecked(True)
    tab.save()
    saved = store.load_all()[0]["my-device"]
    assert saved["name"] == "Desk lamp" and saved["enabled"] and saved["instructions"] == "Call the lamp."
