"""Hand-painted pieces of the pill: round buttons and the status glyph."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QWidget

from screenpilot.ui.theme import ACCENT, AMBER, DANGER, LINE, SURFACE_RAISED, TEXT


def round_pen(color: QColor, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


class RoundButton(QAbstractButton):
    """kind: "mic" (start a session), "settings" or "stop"."""

    def __init__(self, kind: str, side: int, tooltip: str, parent=None) -> None:
        super().__init__(parent)
        self._kind = kind
        self.setFixedSize(side, side)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = float(self.width())
        circle = QRectF(0.75, 0.75, side - 1.5, side - 1.5)
        if self._kind == "mic":
            fill, edge = QColor(ACCENT), QColor(ACCENT)
        elif self._kind == "settings":
            fill, edge = QColor(SURFACE_RAISED), QColor(LINE)
        else:
            fill, edge = QColor(DANGER), QColor(DANGER)
            fill.setAlpha(36)
        if self.underMouse():
            fill = fill.lighter(116)
        if self.isDown():
            fill = fill.darker(120)
        p.setBrush(fill)
        p.setPen(QPen(edge, 1.2))
        p.drawEllipse(circle)
        p.translate(side / 2, side / 2)
        if self._kind == "stop":
            p.setPen(Qt.NoPen)
            p.setBrush(DANGER)
            p.drawRoundedRect(QRectF(-4, -4, 8, 8), 1.5, 1.5)
            return
        p.scale(side / 44.0, side / 44.0)
        p.setPen(round_pen(QColor("#ffffff"), 2.0))
        p.setBrush(Qt.NoBrush)
        if self._kind == "mic":
            p.drawRoundedRect(QRectF(-4, -11, 8, 15), 4, 4)
            p.drawArc(QRectF(-8, -7, 16, 15), 180 * 16, 180 * 16)
            p.drawLine(QPointF(0, 8), QPointF(0, 12))
            p.drawLine(QPointF(-4.5, 12), QPointF(4.5, 12))
            return
        for y, knob in ((-8, -3), (0, 5), (8, -3)):
            p.drawLine(QPointF(-10, y), QPointF(knob - 3.2, y))
            p.drawLine(QPointF(knob + 3.2, y), QPointF(10, y))
            p.drawEllipse(QPointF(knob, y), 2.6, 2.6)


class Glyph(QWidget):
    """What the session is doing: "listening", "speaking", "thinking", "acting" or "approval"."""

    clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(26, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click to end the session")
        self._kind = "listening"
        self._level = 0.0
        self._target = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def kind(self) -> str:
        return self._kind

    def set_kind(self, kind: str) -> None:
        self._kind = kind
        self.update()

    def set_level(self, level: float) -> None:
        self._target = max(0.0, min(1.0, float(level)))

    def showEvent(self, event) -> None:
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def _tick(self) -> None:
        self._level += (self._target - self._level) * 0.45
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = time.perf_counter()
        cx, cy = self.width() / 2, self.height() / 2
        if self._kind in ("listening", "speaking"):
            level = 0.55 if self._kind == "speaking" else self._level
            p.setPen(Qt.NoPen)
            p.setBrush(ACCENT)
            for i, shape in enumerate((0.75, 1.0, 0.6, 0.8, 1.0)):
                wobble = 0.75 + 0.25 * math.sin(t * 9.0 + i * 1.7)
                height = 4.0 + 16.0 * min(1.0, level * 1.8) * shape * wobble
                p.drawRoundedRect(QRectF(cx - 12 + i * 5.2, cy - height / 2, 3.0, height), 1.5, 1.5)
        elif self._kind == "thinking":
            p.setPen(Qt.NoPen)
            p.setBrush(AMBER)
            for i in range(3):
                lift = max(0.0, math.sin(t * 6.0 - i * 0.9)) * 3.5
                p.drawEllipse(QPointF(cx - 7.5 + i * 7.5, cy + 1 - lift), 2.6, 2.6)
        elif self._kind == "acting":
            p.setBrush(SURFACE_RAISED)
            p.setPen(QPen(LINE, 1.2))
            p.drawEllipse(QPointF(cx, cy), 10.5, 10.5)
            arrow = QPainterPath(QPointF(cx - 3, cy - 5.5))
            for x, y in ((-3, 4.5), (-0.5, 2), (1.2, 5.8), (3, 5), (1.3, 1.4), (4.8, 1.3)):
                arrow.lineTo(cx + x, cy + y)
            arrow.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(TEXT)
            p.drawPath(arrow)
        else:
            p.setBrush(Qt.NoBrush)
            p.setPen(round_pen(AMBER, 1.8))
            p.drawEllipse(QPointF(cx, cy), 10, 10)
            p.drawLine(QPointF(cx, cy - 4.5), QPointF(cx, cy + 0.5))
            p.drawPoint(QPointF(cx, cy + 4.5))
