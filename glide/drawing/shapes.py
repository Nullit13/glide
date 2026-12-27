"""Outlines in a unit box (-0.5..0.5), shared by the screen overlay and the model's frames."""

from __future__ import annotations

import math


def _ring(count: int, start: float, radius=lambda i: 0.5) -> list[tuple[float, float]]:
    return [
        (radius(i) * math.cos(start + 2 * math.pi * i / count), radius(i) * math.sin(start + 2 * math.pi * i / count))
        for i in range(count)
    ]


def _closed(points):
    return [[*points, points[0]]]


OUTLINES: dict[str, list[list[tuple[float, float]]]] = {
    "triangle": _closed([(0.0, -0.5), (0.5, 0.5), (-0.5, 0.5)]),
    "diamond": _closed([(0.0, -0.5), (0.5, 0.0), (0.0, 0.5), (-0.5, 0.0)]),
    "hexagon": _closed(_ring(6, 0.0)),
    "star": _closed(_ring(10, -math.pi / 2, lambda i: 0.5 if i % 2 == 0 else 0.21)),
    "check": [[(-0.45, 0.02), (-0.12, 0.34), (0.46, -0.32)]],
    "cross": [[(-0.38, -0.38), (0.38, 0.38)], [(0.38, -0.38), (-0.38, 0.38)]],
}
