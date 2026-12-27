import threading
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from glide import briefs, config
from glide.agent.executor import ToolExecutor
from glide.config import Settings
from glide.connectors import gcal, store, tools
from glide.drawing.model import SHAPES, build_panel, build_shape
from glide.drawing.render import draw_items
from glide.security.consent import ConsentGate
from glide.security.safety import assess_command
from tests.helpers import FakeController, Recorder
from tests.test_ui import qapp  # noqa: F401

ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:test
BEGIN:VEVENT
UID:1
DTSTART:20261201T120000
DTEND:20261201T123000
RRULE:FREQ=DAILY
SUMMARY:Standup
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTART;VALUE=DATE:20261227
DTEND;VALUE=DATE:20261228
SUMMARY:Holiday
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "USER_DIR", tmp_path)


def test_events_include_repeats_and_all_day(monkeypatch):
    monkeypatch.setattr(gcal, "fetch", lambda address: ICS)
    found = gcal.events("https://x", today=date(2026, 12, 27))
    assert [(e["title"], e["start"], e["end"]) for e in found] == [("Holiday", "all day", ""), ("Standup", "12:00", "12:30")]


def test_a_failed_download_does_not_reveal_the_address():
    with pytest.raises(OSError) as error:
        gcal.fetch("https://127.0.0.1:1/private-SECRET/basic.ics")
    assert "SECRET" not in str(error.value)


def test_the_add_link_is_prefilled():
    query = parse_qs(urlsplit(gcal.add_link("Dentist", "2026-12-28T15:00")).query)
    assert query["text"] == ["Dentist"] and query["dates"] == ["20261228T150000/20261228T160000"]


def test_the_calendar_tool_keeps_the_address_private(monkeypatch):
    key = store.create("Google Calendar")
    data = store.load_all()[0][key]
    data["enabled"] = True
    data["settings"]["secret_address"] = "https://private-SECRET"
    store.save(key, data)
    monkeypatch.setattr(gcal, "fetch", lambda address: ICS)
    ex = ToolExecutor(Settings(), FakeController(), ConsentGate())
    ex.begin_run("")
    assert "SECRET" not in "".join(tools.prompt_lines(ex.connectors))
    assert [s["name"] for s in tools.specs(ex.connectors)] == ["calendar_events", "calendar_add"]
    result = ex.execute("calendar_events", {"days": 1}, Recorder(), threading.Event()).result
    assert result["status"] == "ok" and ex.untrusted


def test_briefs_default_save_and_prompt():
    assert briefs.load()[0][0]["name"] == "Morning brief"
    briefs.save([{"name": "Night", "description": "Show tomorrow."}])
    assert "- Night: Show tomorrow." in briefs.prompt_lines(briefs.load()[0])
    briefs.save([])
    assert briefs.load() == ([], "")
    assert assess_command("notepad %APPDATA%\\Glide\\briefs.json").blocked


def test_the_briefs_tab_saves(qapp):
    from glide.ui.briefs_tab import BriefsTab

    tab = BriefsTab()
    tab.new()
    tab.name.setText("Night")
    tab.description.setPlainText("Show tomorrow.")
    tab.save()
    assert [b["name"] for b in briefs.load()[0]] == ["Morning brief", "Night"]


def test_every_shape_and_panel_style_draws():
    items = [build_shape({"shape": s, "x": 500, "y": 500, "x2": 700, "y2": 700}, 1.7, 0.0, 10) for s in SHAPES]
    for style in ("agenda", "list", "stats"):
        items.append(build_panel({"title": "T", "style": style, "items": '[{"time":"09:00","title":"A","detail":"b"}]'}, 0.0, 10))
    assert not any("error" in item for item in items)
    image = Image.new("RGB", (1280, 720))
    draw_items(image, items, 1.0)
    assert image.getbbox()
    assert "error" in build_panel({"items": "not json"}, 0.0, 10)
