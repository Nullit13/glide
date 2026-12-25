from __future__ import annotations

import time

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from screenpilot.desktop.windows import exclude_from_capture, make_click_through
from screenpilot.ui.theme import ACCENT, with_alpha

DURATION = 0.75


class ActionRipple(QWidget):
    def __init__(self) -> None:
        flags = (
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self._pulses: list[tuple[QPointF, float]] = []
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def pulse(self, nx: float, ny: float, screen=None) -> None:
        screen = screen or QGuiApplication.primaryScreen()
        geometry = screen.geometry()
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        point = QPointF(nx * geometry.width(), ny * geometry.height())
        self._pulses.append((point, time.perf_counter()))
        if not self.isVisible():
            self.show()
            exclude_from_capture(self)
            make_click_through(self)
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self) -> None:
        now = time.perf_counter()
        self._pulses = [(point, started) for point, started in self._pulses if now - started < DURATION]
        if not self._pulses:
            self._timer.stop()
            self.hide()
            return
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        color = ACCENT
        now = time.perf_counter()
        for point, started in self._pulses:
            progress = min(1.0, (now - started) / DURATION)
            eased = 1.0 - (1.0 - progress) ** 3
            for delay in (0.0, 0.18):
                local = max(0.0, min(1.0, (progress - delay) / (1.0 - delay)))
                if local <= 0.0:
                    continue
                grow = 1.0 - (1.0 - local) ** 3
                radius = 8 + 44 * grow
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(with_alpha(color, 230 * (1.0 - local)), 3.0 * (1.0 - local) + 0.8))
                painter.drawEllipse(point, radius, radius)
            painter.setPen(Qt.NoPen)
            painter.setBrush(with_alpha(QColor(255, 255, 255), 240 * (1.0 - eased)))
            dot = 6.0 * (1.0 - eased) + 1.0
            painter.drawEllipse(point, dot, dot)
