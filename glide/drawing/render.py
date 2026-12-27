from __future__ import annotations

import math
import textwrap

from PIL import Image, ImageDraw, ImageFont

from glide.drawing import panel
from glide.drawing.model import COLORS, fade_factor, is_alive
from glide.drawing.shapes import OUTLINES


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _label(draw: ImageDraw.ImageDraw, text: str, x: float, y: float, color: tuple, size: int) -> None:
    font = _font(size)
    box = draw.textbbox((0, 0), text, font=font)
    width, height = box[2] - box[0], box[3] - box[1]
    left = x - width / 2 - 6
    top = y - height - 12
    draw.rounded_rectangle((left, top, left + width + 12, top + height + 8), 6, fill=color + (235,))
    draw.text((left + 6, top + 2), text, fill=(20, 20, 24, 255), font=font)


def draw_items(image: Image.Image, items: list[dict], now: float) -> None:
    if not items:
        return
    draw = ImageDraw.Draw(image, "RGBA")
    width, height = image.size
    size = max(12, width // 90)
    for item in items:
        if not is_alive(item, now):
            continue
        color = COLORS.get(item.get("color", "red"), COLORS["red"])
        alpha = int(255 * fade_factor(item, now))
        stroke = color + (alpha,)
        thickness = max(2, int(item.get("thickness", 4) * width / 1280))
        cx, cy = item["cx"] * width, item["cy"] * height
        kind = item["kind"]
        top_anchor = cy
        if kind == "ellipse":
            half_w, half_h = item["w"] * width / 2, item["h"] * height / 2
            draw.ellipse((cx - half_w, cy - half_h, cx + half_w, cy + half_h), outline=stroke, width=thickness)
            top_anchor = cy - half_h
        elif kind == "rect":
            half_w, half_h = item["w"] * width / 2, item["h"] * height / 2
            draw.rounded_rectangle((cx - half_w, cy - half_h, cx + half_w, cy + half_h), 10, outline=stroke, width=thickness)
            top_anchor = cy - half_h
        elif kind in ("arrow", "line"):
            x2, y2 = item["x2"] * width, item["y2"] * height
            draw.line((cx, cy, x2, y2), fill=stroke, width=thickness)
            if kind == "arrow":
                angle = math.atan2(y2 - cy, x2 - cx)
                head = thickness * 4 + 8
                points = [
                    (x2, y2),
                    (x2 - head * math.cos(angle - 0.45), y2 - head * math.sin(angle - 0.45)),
                    (x2 - head * math.cos(angle + 0.45), y2 - head * math.sin(angle + 0.45)),
                ]
                draw.polygon(points, fill=stroke)
        elif kind in OUTLINES:
            for line in OUTLINES[kind]:
                draw.line([(cx + x * item["w"] * width, cy + y * item["h"] * height) for x, y in line], fill=stroke, width=thickness, joint="curve")
            top_anchor = cy - item["h"] * height / 2
        elif kind == "panel":
            _panel(draw, item, width, height, alpha)
            continue
        elif kind == "text":
            _card(draw, item, width, height, color, alpha, size)
            continue
        if item.get("label"):
            _label(draw, item["label"], cx, top_anchor, color, size)


def _panel(draw: ImageDraw.ImageDraw, item: dict, width: int, height: int, alpha: int) -> None:
    units, ops = panel.layout(item)
    left, top, scale = panel.place(item, units, width, height)
    draw.rounded_rectangle((left, top, left + panel.WIDTH * scale, top + units * scale), 20 * scale, fill=(20, 22, 30, min(alpha, 238)))
    for op in ops:
        if op[0] == "box":
            _, x, y, w, h, radius, color, shade = op
            draw.rounded_rectangle((left + x * scale, top + y * scale, left + (x + w) * scale, top + (y + h) * scale), radius * scale, fill=color + (shade * alpha // 255,))
        else:
            _, x, y, text, size, color, _bold = op
            draw.text((left + x * scale, top + y * scale), text, fill=color + (alpha,), font=_font(max(9, int(size * scale))))


def _card(draw: ImageDraw.ImageDraw, item: dict, width: int, height: int, color: tuple, alpha: int, size: int) -> None:
    font = _font(size)
    title_font = _font(size + 2)
    card_w = max(160, item["w"] * width)
    per_line = max(12, int(card_w / (size * 0.56)))
    lines = textwrap.wrap(item["text"], per_line) or [""]
    line_h = size + 6
    title = item.get("title", "")
    card_h = 20 + (line_h + 6 if title else 0) + line_h * len(lines) + 12
    left = min(max(item["cx"] * width - card_w / 2, 12), width - card_w - 12)
    top = min(max(item["cy"] * height - card_h / 2, 12), height - card_h - 12)
    draw.rounded_rectangle((left, top, left + card_w, top + card_h), 16, fill=(22, 24, 32, min(alpha, 240)), outline=color + (alpha,), width=3)
    y = top + 14
    if title:
        draw.text((left + 18, y), title, fill=color + (alpha,), font=title_font)
        y += line_h + 6
    for line in lines:
        draw.text((left + 18, y), line, fill=(238, 241, 248, alpha), font=font)
        y += line_h
