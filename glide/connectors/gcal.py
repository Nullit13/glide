"""Google Calendar: read through the secret iCal address, add through a prefilled page."""

from __future__ import annotations

import json
import logging
import subprocess
import urllib.parse
import urllib.request
import webbrowser
from datetime import date, datetime, time, timedelta

MAX_BYTES = 8_000_000

from glide import workers

log = logging.getLogger("glide")


def fetch(address: str) -> bytes:
    if not address.startswith("https://"):
        raise ValueError("Paste the calendar's secret iCal address (it starts with https://) in Settings, under Connectors.")
    try:
        with urllib.request.urlopen(address, timeout=20) as response:
            data = response.read(MAX_BYTES + 1)
    except OSError as exc:
        # The address is a password, so it must not end up in an error message.
        raise OSError(f"Could not download the calendar ({getattr(exc, 'code', type(exc).__name__)}).") from None
    if len(data) > MAX_BYTES:
        raise ValueError("The calendar file is too large.")
    return data


def parse(data: bytes, first: date, days: int) -> list[dict]:
    try:
        import icalendar
        import recurring_ical_events
    except ImportError:
        raise ValueError("Calendar needs two packages. Run: pip install -r requirements.txt") from None
    calendar = icalendar.Calendar.from_ical(data)
    begin = datetime.combine(first, time.min).astimezone()
    end = datetime.combine(first + timedelta(days=max(1, min(31, days))), time.min).astimezone()
    found = []
    for event in recurring_ical_events.of(calendar).between(begin, end):
        if str(event.get("STATUS", "")).upper() == "CANCELLED":
            continue
        start = event.decoded("DTSTART")
        stop = event.decoded("DTEND") if "DTEND" in event else None
        all_day = not isinstance(start, datetime)
        if not all_day:
            start = start.astimezone()
            stop = stop.astimezone() if stop else None
        found.append({
            "title": str(event.get("SUMMARY", "(no title)"))[:120],
            "date": start.strftime("%Y-%m-%d %a"),
            "start": "all day" if all_day else start.strftime("%H:%M"),
            "end": "" if all_day or not stop else stop.strftime("%H:%M"),
            "location": str(event.get("LOCATION", ""))[:120],
        })
    found.sort(key=lambda e: (e["date"], "" if e["start"] == "all day" else e["start"]))
    return found[:50]


def events(address: str, start_day: int = 0, days: int = 1, today: date | None = None) -> list[dict]:
    data = fetch(address)
    first = (today or date.today()) + timedelta(days=max(-31, min(365, start_day)))
    done = subprocess.run(
        workers.command("ics", first.isoformat(), str(max(1, min(31, days)))),
        input=data, capture_output=True, timeout=30, cwd=workers.folder(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode:
        trace = done.stderr.decode("utf-8", "replace").strip()
        log.error("Reading the calendar failed:\n%s", trace[-3000:])
        raise ValueError(trace.splitlines()[-1] if trace else "The calendar could not be read.")
    return json.loads(done.stdout)


def add_link(title: str, start: str, end: str = "", details: str = "", location: str = "") -> str:
    """A Google Calendar page with the event filled in. The user presses Save."""
    if not title.strip():
        raise ValueError("'title' is required.")
    try:
        begin = datetime.fromisoformat(start.strip())
        finish = datetime.fromisoformat(end.strip()) if end.strip() else begin + timedelta(hours=1)
    except ValueError:
        raise ValueError("'start' and 'end' must look like 2026-12-27T15:00.") from None
    stamp = "%Y%m%dT%H%M%S"
    query = {"action": "TEMPLATE", "text": title, "dates": f"{begin:{stamp}}/{finish:{stamp}}", "details": details, "location": location}
    return "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode(query)


def open_link(url: str) -> bool:
    return webbrowser.open(url)
