from __future__ import annotations

import json

from glide.agent.tools import clip
from glide.drawing.shapes import OUTLINES

COLORS = {
    "red": (255, 77, 109),
    "orange": (255, 150, 60),
    "yellow": (255, 214, 10),
    "green": (61, 220, 120),
    "cyan": (61, 214, 255),
    "blue": (90, 140, 255),
    "purple": (181, 140, 255),
    "pink": (255, 120, 200),
    "white": (240, 244, 250),
}
SHAPES = ("circle", "ellipse", "rectangle", "arrow", "line", *OUTLINES)
PANEL_STYLES = ("agenda", "list", "stats")
MAX_ITEMS = 40


def _number(value, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:
        return default
    return min(max(number, low), high)


def _color(value, default: str) -> str:
    name = str(value or "").strip().lower()
    return name if name in COLORS else default


def _seconds(value, default: float) -> float:
    if value is None:
        return default
    return _number(value, default, 0.0, 300.0)


def _base(kind: str, color: str, now: float, seconds: float, label: str, thickness) -> dict:
    return {
        "kind": kind,
        "color": color,
        "created": now,
        "duration": seconds,
        "label": clip(label or "", 40),
        "thickness": int(_number(thickness, 4, 2, 12)),
    }


def build_shape(args: dict, aspect: float, now: float, default_seconds: float) -> dict:
    shape = str(args.get("shape") or "").strip().lower()
    if shape not in SHAPES:
        return {"error": "'shape' must be one of " + ", ".join(SHAPES) + "."}
    if args.get("x") is None or args.get("y") is None:
        return {"error": "'x' and 'y' are required."}
    x = _number(args.get("x"), 500, 0, 1000) / 1000.0
    y = _number(args.get("y"), 500, 0, 1000) / 1000.0
    color = _color(args.get("color"), "red")
    seconds = _seconds(args.get("duration_seconds"), default_seconds)
    if shape in ("arrow", "line"):
        if args.get("x2") is None or args.get("y2") is None:
            return {"error": "'x2' and 'y2' are required for arrows and lines."}
        item = _base(shape, color, now, seconds, args.get("label"), args.get("thickness"))
        item.update({"cx": x, "cy": y, "x2": _number(args.get("x2"), x * 1000, 0, 1000) / 1000.0, "y2": _number(args.get("y2"), y * 1000, 0, 1000) / 1000.0, "w": 0.0, "h": 0.0})
        return item
    if shape == "circle":
        width = _number(args.get("width"), 120, 10, 1000) / 1000.0
        item = _base("ellipse", color, now, seconds, args.get("label"), args.get("thickness"))
        item.update({"cx": x, "cy": y, "w": width, "h": min(1.0, width * aspect)})
        return item
    if shape in OUTLINES:
        width = _number(args.get("width"), 90, 10, 1000) / 1000.0
        height = _number(args.get("height"), width * aspect * 1000, 10, 1000) / 1000.0
        item = _base(shape, color, now, seconds, args.get("label"), args.get("thickness"))
        item.update({"cx": x, "cy": y, "w": width, "h": height})
        return item
    width = _number(args.get("width"), 200, 10, 1000) / 1000.0
    height = _number(args.get("height"), 100, 10, 1000) / 1000.0
    item = _base("ellipse" if shape == "ellipse" else "rect", color, now, seconds, args.get("label"), args.get("thickness"))
    item.update({"cx": x, "cy": y, "w": width, "h": height})
    return item


def build_text(args: dict, now: float, default_seconds: float) -> dict:
    text = " ".join(str(args.get("text") or "").split())
    if not text:
        return {"error": "'text' is required."}
    item = _base("text", _color(args.get("color"), "cyan"), now, _seconds(args.get("duration_seconds"), default_seconds), "", 3)
    item.update(
        {
            "text": text[:600],
            "title": clip(args.get("title") or "", 60),
            "cx": _number(args.get("x"), 500, 0, 1000) / 1000.0,
            "cy": _number(args.get("y"), 150, 0, 1000) / 1000.0,
            "w": _number(args.get("width"), 340, 160, 900) / 1000.0,
            "h": 0.0,
        }
    )
    return item


def build_panel(args: dict, now: float, default_seconds: float, shown: int = 0) -> dict:
    items = args.get("items")
    if isinstance(items, str):
        try:
            items = json.loads(items)
        except ValueError:
            return {"error": "'items' must be a JSON array of objects."}
    if not isinstance(items, list):
        return {"error": "'items' must be a JSON array of objects."}
    rows = []
    for entry in items[:8]:
        entry = entry if isinstance(entry, dict) else {"title": entry}
        rows.append({
            "time": clip(entry.get("time") or "", 13),
            "title": clip(entry.get("title") or "", 46),
            "detail": clip(entry.get("detail") or "", 54),
            "color": _color(entry.get("color"), ""),
            "highlight": entry.get("highlight") is True,
        })
    style = str(args.get("style") or "list").lower()
    style = style if style in PANEL_STYLES else "list"
    item = _base("panel", _color(args.get("color"), "cyan"), now, _seconds(args.get("duration_seconds"), default_seconds), "", 3)
    column = (0.83, 0.17, 0.5)[shown % 3]  # so several panels sit side by side
    item.update({
        "style": style, "rows": rows, "more": max(0, len(items) - len(rows)),
        "title": clip(args.get("title") or "", 40),
        "cx": _number(args.get("x"), column * 1000, 0, 1000) / 1000.0,
        "cy": _number(args.get("y"), 500, 0, 1000) / 1000.0,
        "w": 0.0, "h": 0.0,
    })
    return item


def build_highlight(rect: tuple[float, float, float, float], args: dict, aspect: float, now: float, default_seconds: float) -> dict:
    x0, y0, x1, y1 = rect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    rw, rh = max(0.0, x1 - x0), max(0.0, y1 - y0)
    style = str(args.get("style") or "circle").strip().lower()
    color = _color(args.get("color"), "yellow")
    seconds = _seconds(args.get("duration_seconds"), default_seconds)
    if style == "box":
        item = _base("rect", color, now, seconds, args.get("label"), args.get("thickness"))
        item.update({"cx": cx, "cy": cy, "w": rw + 0.012, "h": rh + 0.016})
        return item
    item = _base("ellipse", color, now, seconds, args.get("label"), args.get("thickness"))
    item.update({"cx": cx, "cy": cy, "w": max(rw * 1.45 + 0.02, 0.04), "h": max(rh * 1.45 + 0.03, 0.05)})
    return item


def is_alive(item: dict, now: float) -> bool:
    duration = item.get("duration", 0.0)
    return duration <= 0 or now - item["created"] < duration


def fade_factor(item: dict, now: float) -> float:
    duration = item.get("duration", 0.0)
    if duration <= 0:
        return 1.0
    return max(0.0, min(1.0, (item["created"] + duration - now) / 0.4))
