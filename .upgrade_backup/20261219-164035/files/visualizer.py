from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from models import AgentState
from theme import STATE_COLORS, with_alpha

SIZE = 44
CENTER = SIZE / 2
ORIGIN = QPointF(CENTER, CENTER)


def _round_pen(color: QColor, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


class StateVisualizer(QWidget):
    frame = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(SIZE, SIZE)
        self._target = AgentState.PAUSED
        self._weights = {state: 0.0 for state in AgentState}
        self._weights[self._target] = 1.0
        self._epoch = time.perf_counter()
        self._last = self._epoch
        self._changed_at = 0.0
        self._painters = {
            AgentState.IDLE: self._paint_idle,
            AgentState.PAUSED: self._paint_paused,
            AgentState.WATCHING: self._paint_watching,
            AgentState.THINKING: self._paint_thinking,
            AgentState.ACTING: self._paint_acting,
            AgentState.RUNNING: self._paint_running,
            AgentState.AWAITING: self._paint_awaiting,
            AgentState.ERROR: self._paint_error,
        }
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def time(self) -> float:
        return time.perf_counter() - self._epoch

    def state(self) -> AgentState:
        return self._target

    def setState(self, state: AgentState) -> None:
        if state is self._target:
            return
        self._target = state
        self._changed_at = self.time()

    def accent(self) -> QColor:
        total = sum(self._weights.values()) or 1.0
        red = green = blue = 0.0
        for state, weight in self._weights.items():
            color = STATE_COLORS[state]
            red += color.red() * weight
            green += color.green() * weight
            blue += color.blue() * weight
        return QColor(round(red / total), round(green / total), round(blue / total))

    def energy(self) -> float:
        total = sum(self._weights.values()) or 1.0
        calm = self._weights[AgentState.IDLE] + self._weights[AgentState.PAUSED]
        return max(0.0, min(1.0, 1.0 - calm / total))

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = min(now - self._last, 0.1)
        self._last = now
        blend = 1.0 - math.exp(-dt * 8.5)
        settled = True
        for state in AgentState:
            goal = 1.0 if state is self._target else 0.0
            weight = self._weights[state]
            weight += (goal - weight) * blend
            if abs(goal - weight) < 0.003:
                weight = goal
            else:
                settled = False
            self._weights[state] = weight
        calm = settled and self._target in (AgentState.IDLE, AgentState.PAUSED)
        interval = 33 if calm else 16
        if self._timer.interval() != interval:
            self._timer.setInterval(interval)
        self.frame.emit()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        t = self.time()
        for state, weight in self._weights.items():
            if weight < 0.004:
                continue
            painter.save()
            painter.setOpacity(weight)
            self._painters[state](painter, t, STATE_COLORS[state])
            painter.restore()

    def _paint_idle(self, p: QPainter, t: float, color: QColor) -> None:
        breath = 0.5 + 0.5 * math.sin(t * 1.6)
        glow = QRadialGradient(ORIGIN, 19)
        glow.setColorAt(0.0, with_alpha(color, 90 + 50 * breath))
        glow.setColorAt(1.0, with_alpha(color, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(ORIGIN, 19, 19)
        p.setBrush(with_alpha(color, 235))
        radius = 5.0 + 1.8 * breath
        p.drawEllipse(ORIGIN, radius, radius)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(with_alpha(color, 70 + 60 * breath), 1.2))
        ring = 11 + 3.5 * breath
        p.drawEllipse(ORIGIN, ring, ring)

    def _paint_paused(self, p: QPainter, t: float, color: QColor) -> None:
        alpha = 150 + 25 * math.sin(t * 1.1)
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(color, alpha))
        p.drawRoundedRect(QRectF(CENTER - 6.5, CENTER - 7, 4.2, 14), 2, 2)
        p.drawRoundedRect(QRectF(CENTER + 2.3, CENTER - 7, 4.2, 14), 2, 2)

    def _paint_watching(self, p: QPainter, t: float, color: QColor) -> None:
        width, height = 28.0, 20.0
        left, top = CENTER - width / 2, CENTER - height / 2
        corner = 6.0
        p.setPen(_round_pen(with_alpha(color, 235), 1.8))
        for sx, sy in ((0, 0), (1, 0), (0, 1), (1, 1)):
            x = left + sx * width
            y = top + sy * height
            dx = corner if sx == 0 else -corner
            dy = corner if sy == 0 else -corner
            p.drawLine(QPointF(x, y), QPointF(x + dx, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy))
        phase = 0.5 + 0.5 * math.sin(t * 2.8)
        y = top + 3 + phase * (height - 6)
        band = QLinearGradient(0, y - 5, 0, y + 5)
        band.setColorAt(0.0, with_alpha(color, 0))
        band.setColorAt(0.5, with_alpha(color, 150))
        band.setColorAt(1.0, with_alpha(color, 0))
        p.fillRect(QRectF(left + 2, y - 5, width - 4, 10), band)
        p.setPen(_round_pen(with_alpha(color, 255), 1.5))
        p.drawLine(QPointF(left + 3, y), QPointF(left + width - 3, y))

    def _paint_thinking(self, p: QPainter, t: float, color: QColor) -> None:
        count = 5
        p.setPen(Qt.NoPen)
        for i in range(count):
            angle = t * 3.4 - i * 0.42
            x = CENTER + 11.5 * math.cos(angle)
            y = CENTER + 11.5 * math.sin(angle)
            fade = 1.0 - i / count
            radius = 1.6 + 2.0 * fade
            p.setBrush(with_alpha(color, 70 + 185 * fade))
            p.drawEllipse(QPointF(x, y), radius, radius)
        core = 0.5 + 0.5 * math.sin(t * 4.0)
        p.setBrush(with_alpha(color, 120 + 100 * core))
        radius = 2.2 + 1.0 * core
        p.drawEllipse(ORIGIN, radius, radius)

    def _paint_acting(self, p: QPainter, t: float, color: QColor) -> None:
        p.setBrush(Qt.NoBrush)
        for offset in (0.0, 0.5):
            phase = (t * 1.5 + offset) % 1.0
            radius = 3 + 16 * phase
            p.setPen(QPen(with_alpha(color, 210 * (1 - phase)), 1.6))
            p.drawEllipse(ORIGIN, radius, radius)
        bob = 1.2 * math.sin(t * 6.0)
        ox, oy = CENTER - 4.5, CENTER - 7.5 + bob
        arrow = QPainterPath()
        arrow.moveTo(ox, oy)
        arrow.lineTo(ox, oy + 13.5)
        arrow.lineTo(ox + 3.3, oy + 10.4)
        arrow.lineTo(ox + 5.6, oy + 15.4)
        arrow.lineTo(ox + 8.0, oy + 14.3)
        arrow.lineTo(ox + 5.8, oy + 9.4)
        arrow.lineTo(ox + 10.2, oy + 9.2)
        arrow.closeSubpath()
        p.setPen(_round_pen(QColor(14, 15, 20, 220), 1.4))
        p.setBrush(color.lighter(135))
        p.drawPath(arrow)

    def _paint_running(self, p: QPainter, t: float, color: QColor) -> None:
        rect = QRectF(CENTER - 14, CENTER - 11, 28, 22)
        p.setPen(QPen(with_alpha(color, 225), 1.6))
        p.setBrush(with_alpha(color, 24))
        p.drawRoundedRect(rect, 4.5, 4.5)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 4.5, 4.5)
        p.save()
        p.setClipPath(clip)
        travel = (t * 0.9) % 1.5 - 0.25
        x = rect.left() + travel * rect.width()
        shimmer = QLinearGradient(x - 7, 0, x + 7, 0)
        shimmer.setColorAt(0.0, with_alpha(color, 0))
        shimmer.setColorAt(0.5, with_alpha(color, 95))
        shimmer.setColorAt(1.0, with_alpha(color, 0))
        p.fillRect(QRectF(x - 7, rect.top(), 14, rect.height()), shimmer)
        p.restore()
        p.setPen(QPen(with_alpha(color, 90), 1.0))
        p.drawLine(QPointF(rect.left() + 1, rect.top() + 5), QPointF(rect.right() - 1, rect.top() + 5))
        p.setPen(_round_pen(with_alpha(color, 255), 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(
            [
                QPointF(rect.left() + 6, rect.top() + 9),
                QPointF(rect.left() + 11, rect.top() + 13),
                QPointF(rect.left() + 6, rect.top() + 17),
            ]
        )
        if int(t * 2.4) % 2 == 0:
            p.drawLine(QPointF(rect.left() + 14, rect.top() + 17.5), QPointF(rect.left() + 21, rect.top() + 17.5))

    def _paint_awaiting(self, p: QPainter, t: float, color: QColor) -> None:
        pulse = 0.5 + 0.5 * math.sin(t * 5.0)
        p.setPen(QPen(with_alpha(color, 150 + 100 * pulse), 1.8))
        p.setBrush(with_alpha(color, 30 + 40 * pulse))
        radius = 12 + 1.5 * pulse
        p.drawEllipse(ORIGIN, radius, radius)
        p.setPen(_round_pen(with_alpha(color, 255), 2.2))
        p.drawLine(QPointF(CENTER, CENTER - 6), QPointF(CENTER, CENTER + 1.5))
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(CENTER, CENTER + 6), 1.4, 1.4)

    def _paint_error(self, p: QPainter, t: float, color: QColor) -> None:
        since = max(0.0, t - self._changed_at)
        shake = math.exp(-since * 3.5) * 2.4 * math.sin(since * 48.0)
        p.translate(shake, 0)
        p.setPen(QPen(with_alpha(color, 230), 1.8))
        p.setBrush(with_alpha(color, 34))
        p.drawEllipse(ORIGIN, 13, 13)
        p.setPen(_round_pen(with_alpha(color, 255), 2.2))
        p.drawLine(QPointF(CENTER - 5, CENTER - 5), QPointF(CENTER + 5, CENTER + 5))
        p.drawLine(QPointF(CENTER + 5, CENTER - 5), QPointF(CENTER - 5, CENTER + 5))
