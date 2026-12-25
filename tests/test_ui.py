from __future__ import annotations

from concurrent.futures import Future
from dataclasses import asdict

import pytest
from PySide6.QtWidgets import QApplication

from screenpilot import config
from screenpilot.app import Application
from screenpilot.config import Settings
from screenpilot.models import AgentState


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def app(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "USER_DIR", tmp_path)
    application = Application(Settings())
    application.pill.present()
    yield application
    application.canvas.close()
    application.window.hide()
    application.pill.hide()


def shown(*widgets):
    return [not widget.isHidden() for widget in widgets]


def test_idle_pill_shows_only_the_two_buttons(app):
    pill = app.pill
    assert shown(pill.mic, pill.gear, pill.glyph, pill.label, pill.stop, pill.card) == [True, True, False, False, False, False]


def test_session_states(app):
    pill = app.pill
    pill.set_session(True, "")
    pill._on_state(AgentState.LISTENING)
    assert pill.label.text() == "Listening" and pill.stop.isHidden() and pill.mic.isHidden()
    pill._on_state(AgentState.THINKING)
    assert pill.glyph.kind() == "thinking"
    pill._on_state(AgentState.ACTING)
    pill._on_log("Double-click folder 'aura'", "action")
    assert pill.label.text() == "Double-click folder 'aura'" and not pill.stop.isHidden()
    pill._on_state(AgentState.LISTENING)
    pill._on_log("Opened the aura folder.", "answer")
    assert pill.label.text() == "Opened the aura folder." and pill.stop.isHidden()


def test_approval_card_resolves_the_request(app):
    pill = app.pill
    pill.set_session(True, "")
    future: Future = Future()
    pill._on_confirm("$ Remove-Item .\\old -Recurse", "It deletes files.", future)
    assert not pill.card.isHidden() and pill.label.text() == "Needs approval"
    pill.approve.click()
    assert future.result(timeout=0) is True and pill.card.isHidden()


def test_errors_appear_next_to_the_idle_buttons(app):
    app.pill.set_session(False, "Live voice is unavailable: HTTP 404")
    assert not app.pill.mic.isHidden() and "HTTP 404" in app.pill.label.text()


def test_starting_without_a_key_opens_settings(app):
    app.toggle_session()
    assert app.window.isVisible() and not app.session.active
    assert "API key" in app.window.status.text()


def test_settings_window_saves_to_config_json(app):
    app.window.open()
    app.window.editors["api_key"].setText("abc")
    app.window.editors["max_steps"].setValue(12)
    app.window.save()
    loaded = config.load_settings()
    assert loaded.api_key == "abc" and loaded.max_steps == 12


def test_every_setting_is_editable_in_the_window(app):
    assert set(app.window.editors) == set(asdict(Settings()))


def test_saving_over_a_broken_file_keeps_a_copy(app, tmp_path):
    config.config_path().write_text("{ oops", encoding="utf-8")
    app.window.save()
    assert (tmp_path / "config.broken.json").read_text() == "{ oops"
