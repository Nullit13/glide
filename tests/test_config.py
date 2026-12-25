from __future__ import annotations

import json

import pytest

from screenpilot import config
from screenpilot.config import Settings


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "USER_DIR", tmp_path / "ScreenPilot")


def test_first_start_creates_the_file_with_defaults():
    assert not config.config_path().exists()
    settings = config.load_settings()
    stored = json.loads(config.config_path().read_text(encoding="utf-8"))
    assert stored["live_model"] == settings.live_model and stored["api_key"] == ""


def test_saved_values_are_read_back():
    config.save_settings(Settings(api_key="abc", max_steps=7, auto_approve=True))
    loaded = config.load_settings()
    assert (loaded.api_key, loaded.max_steps, loaded.auto_approve) == ("abc", 7, True)
    assert loaded.screen_confirmation == "never" and loaded.command_confirmation == "never"


def test_hand_edits_are_repaired():
    settings = Settings()
    settings.apply({"max_steps": 500, "confirm_mode": "weird", "live_model": "  ", "jpeg_quality": "oops",
                    "auto_approve": "false", "live_fps": None, "unknown_key": 1})
    assert settings.max_steps == 100 and settings.confirm_mode == "risky"
    assert settings.live_model == "gemini-3.8-live" and settings.jpeg_quality == 70
    assert settings.auto_approve is False and settings.live_fps == 1.0


def test_a_broken_file_is_reported_and_left_alone():
    config.USER_DIR.mkdir(parents=True)
    config.config_path().write_text("{ not json", encoding="utf-8")
    settings = Settings(api_key="keep")
    assert "Could not read" in config.reload_settings(settings)
    assert settings.api_key == "keep" and config.config_path().read_text() == "{ not json"


def test_reset_keeps_the_api_key():
    settings = Settings(api_key="abc", max_steps=3)
    config.reset_settings(settings)
    assert settings.api_key == "abc" and settings.max_steps == 30
