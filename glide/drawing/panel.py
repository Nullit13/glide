"""Where everything in a panel goes, in design units. Both renderers draw this."""

from __future__ import annotations

from glide.drawing.model import COLORS

WIDTH = 360
INK = (240, 242, 248)
DIM = (150, 157, 175)


def layout(item: dict) -> tuple[float, list[tuple]]:
    """Returns the height and a list of ("box", x, y, w, h, radius, rgb, alpha) / ("text", x, y, text, size, rgb, bold)."""
    accent = COLORS.get(item["color"], COLORS["cyan"])
    ops: list[tuple] = [("box", 20, 20, 34, 5, 2.5, accent, 255)]
    y = 34.0
    if item["title"]:
        ops.append(("text", 20, y, item["title"], 21, INK, True))
        y += 40
    rows, style = item["rows"], item["style"]
    if not rows:
        ops.append(("text", 20, y, "Nothing here", 15, DIM, False))
        y += 30
    elif style == "stats":
        for index, row in enumerate(rows):
            x, top = 16 + (index % 2) * 168, y + (index // 2) * 84
            color = COLORS.get(row["color"], accent)
            ops.append(("box", x, top, 160, 76, 14, color, 38))
            ops.append(("text", x + 14, top + 10, (row["time"] or row["detail"])[:9], 27, color, True))
            ops.append(("text", x + 14, top + 50, row["title"][:19], 13, DIM, False))
        y += ((len(rows) + 1) // 2) * 84
    else:
        agenda = style == "agenda"
        left = 46 if agenda else 34
        for index, row in enumerate(rows):
            color = COLORS.get(row["color"], accent)
            height = (20 if agenda and row["time"] else 0) + 22 + (19 if row["detail"] else 0) + 14
            if row["highlight"]:
                ops.append(("box", 10, y - 7, WIDTH - 20, height - 2, 12, color, 46))
            if agenda and index + 1 < len(rows):
                ops.append(("box", 26, y + 12, 2, height - 4, 1, DIM, 80))
            ops.append(("box", 21 if agenda else 20, y + 4, 12 if agenda else 6, 12 if agenda else height - 22, 6 if agenda else 3, color, 255))
            line = y
            if agenda and row["time"]:
                ops.append(("text", left, line, row["time"], 13, color, True))
                line += 20
            limit = 34
            if not agenda and row["time"]:
                ops.append(("text", WIDTH - 62, line + 2, row["time"][:5], 13, DIM, False))
                limit = 28
            title = row["title"] if len(row["title"]) <= limit else row["title"][: limit - 1] + "\u2026"
            ops.append(("text", left, line, title, 16, INK, True))
            if row["detail"]:
                detail = row["detail"] if len(row["detail"]) <= 42 else row["detail"][:41] + "\u2026"
                ops.append(("text", left, line + 22, detail, 13, DIM, False))
            y += height
    if item.get("more"):
        ops.append(("text", 20, y, f"+ {item['more']} more", 13, DIM, False))
        y += 24
    return y + 12, ops


def place(item: dict, height_units: float, width: int, height: int) -> tuple[float, float, float]:
    """Left, top and scale on a screen of this size; shrinks a panel that would not fit."""
    scale = min(width / 1440.0, (height - 24) / height_units)
    w, h = WIDTH * scale, height_units * scale
    left = min(max(item["cx"] * width - w / 2, 12), max(12, width - w - 12))
    top = min(max(item["cy"] * height - h / 2, 12), max(12, height - h - 12))
    return left, top, scale
