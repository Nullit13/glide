from __future__ import annotations

import math
import time
from typing import Callable

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QWidget

from theme import TEXT, mix, with_alpha


class IconButton(QAbstractButton):
    def __init__(self, kind: str, tooltip: str = "", parent=None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._hover = 0.0
        self._rotation = 0.0
        self._accent = QColor(138, 180, 255)
        self._accent_fn: Callable[[], QColor] | None = None
        self._filled = False
        self._tint = False
        self._glow = False
        self._badge: QColor | None = None
        self.setFixedSize(34, 34)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setFocusPolicy(Qt.NoFocus)
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(170)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self._animation.valueChanged.connect(self._on_hover)

    def setKind(self, kind: str) -> None:
        if kind != self._kind:
            self._kind = kind
            self.update()

    def setAccent(self, color: QColor) -> None:
        self._accent = QColor(color)
        self.update()

    def setAccentSource(self, source: Callable[[], QColor]) -> None:
        self._accent_fn = source

    def setFilled(self, filled: bool) -> None:
        self._filled = filled
        self.update()

    def setTint(self, tint: bool) -> None:
        self._tint = tint
        self.update()

    def setGlow(self, glow: bool) -> None:
        self._glow = glow
        self.update()

    def setBadge(self, color: QColor | None) -> None:
        self._badge = QColor(color) if color is not None else None
        self.update()

    def badge(self) -> QColor | None:
        return self._badge

    def setRotation(self, value: float) -> None:
        self._rotation = value
        self.update()

    def _on_hover(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _fade(self, target: float) -> None:
        self._animation.stop()
        self._animation.setStartValue(self._hover)
        self._animation.setEndValue(target)
        self._animation.start()

    def enterEvent(self, event) -> None:
        self._fade(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._fade(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        enabled = self.isEnabled()
        accent = self._accent_fn() if self._accent_fn else self._accent
        center = QPointF(self.width() / 2, self.height() / 2)
        radius = 16.5
        p.setPen(Qt.NoPen)
        if self._filled:
            fill = QColor(accent) if enabled else QColor(255, 255, 255, 24)
            if enabled and self.isDown():
                fill = fill.darker(118)
            elif enabled:
                fill = mix(fill, QColor(255, 255, 255), 0.18 * self._hover)
            p.setBrush(fill)
            p.drawEllipse(center, radius, radius)
            icon = QColor(12, 14, 20) if enabled else QColor(255, 255, 255, 70)
        else:
            alpha = self._hover * 34 + (26 if self.isDown() else 0)
            if self._glow and enabled:
                pulse = 0.5 + 0.5 * math.sin(time.perf_counter() * 5.0)
                p.setBrush(with_alpha(accent, 36 + 34 * pulse))
                p.setPen(QPen(with_alpha(accent, 100 + 120 * pulse), 1.6))
                p.drawEllipse(center, radius - 1, radius - 1)
                p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, int(alpha)))
            p.drawEllipse(center, radius, radius)
            if not enabled:
                icon = QColor(255, 255, 255, 64)
            elif self._tint:
                icon = QColor(accent)
            else:
                icon = QColor(TEXT)
                icon.setAlpha(225)
        p.save()
        p.translate(center)
        self._draw_icon(p, icon)
        p.restore()
        if self._badge is not None:
            p.setPen(QPen(QColor(20, 22, 29), 2.0))
            p.setBrush(self._badge)
            p.drawEllipse(QPointF(self.width() - 7.5, 7.5), 4.2, 4.2)

    def _draw_icon(self, p: QPainter, color: QColor) -> None:
        pen = QPen(color, 1.8)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        kind = self._kind
        if kind == "send":
            p.drawLine(QPointF(0, 6), QPointF(0, -6))
            p.drawPolyline([QPointF(-5, -1), QPointF(0, -6), QPointF(5, -1)])
        elif kind in ("eye", "eye_off"):
            path = QPainterPath()
            path.moveTo(-8, 0)
            path.quadTo(0, -9, 8, 0)
            path.quadTo(0, 9, -8, 0)
            p.drawPath(path)
            p.drawEllipse(QPointF(0, 0), 2.6, 2.6)
            if kind == "eye_off":
                p.drawLine(QPointF(-7, 7), QPointF(7, -7))
        elif kind == "stop":
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(-5, -5, 10, 10), 2.2, 2.2)
        elif kind == "chevron":
            p.rotate(180.0 * self._rotation)
            p.drawPolyline([QPointF(-5, -2.5), QPointF(0, 2.5), QPointF(5, -2.5)])
        elif kind == "close":
            p.drawLine(QPointF(-4.5, -4.5), QPointF(4.5, 4.5))
            p.drawLine(QPointF(4.5, -4.5), QPointF(-4.5, 4.5))


class StatusPill(QWidget):
    def __init__(self, width: int, accent_source: Callable[[], QColor], parent=None) -> None:
        super().__init__(parent)
        self._accent_fn = accent_source
        self._text = ""
        self._previous = ""
        self._progress = 1.0
        self.setFixedSize(width, 34)
        font = QFont(self.font())
        font.setPixelSize(12)
        font.setWeight(QFont.Medium)
        self.setFont(font)
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(280)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.valueChanged.connect(self._on_progress)

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:
        if text == self._text:
            return
        self._previous = self._text
        self._text = text
        self.setToolTip(text)
        self._animation.stop()
        self._animation.start()

    def _on_progress(self, value) -> None:
        self._progress = float(value)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        accent = self._accent_fn()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(with_alpha(accent, 46), 1.0))
        p.setBrush(QColor(255, 255, 255, 14))
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(accent, 255))
        p.drawEllipse(QPointF(15, rect.center().y()), 3.2, 3.2)
        area = QRectF(28, 0, self.width() - 40, self.height())
        metrics = self.fontMetrics()

        def draw(text: str, offset: float, opacity: float) -> None:
            if not text or opacity <= 0.01:
                return
            p.setOpacity(opacity)
            p.setPen(TEXT)
            shown = metrics.elidedText(text, Qt.ElideRight, int(area.width()))
            p.drawText(area.translated(0, offset), Qt.AlignVCenter | Qt.AlignLeft, shown)

        draw(self._previous, -8.0 * self._progress, 1.0 - self._progress)
        draw(self._text, 8.0 * (1.0 - self._progress), self._progress)


class ElidedLabel(QWidget):
    def __init__(self, mono: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._text = ""
        self.setFixedHeight(24)
        font = QFont(self.font())
        font.setPixelSize(12)
        if mono:
            font.setFamilies(["Cascadia Mono", "SF Mono", "Consolas", "Menlo", "monospace"])
        else:
            font.setWeight(QFont.Medium)
        self.setFont(font)

    def setText(self, text: str) -> None:
        self._text = " ".join(str(text).split())
        self.setToolTip(str(text))
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setPen(TEXT)
        shown = self.fontMetrics().elidedText(self._text, Qt.ElideRight, self.width())
        p.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, shown)


class TextChip(QWidget):
    clicked = Signal()

    TONES = {
        "task": (QColor(255, 255, 255), 14, 0, QColor(176, 183, 199)),
        "result": (QColor(61, 219, 192), 34, 90, QColor(226, 250, 244)),
        "warn": (QColor(255, 200, 87), 30, 90, QColor(255, 236, 200)),
        "error": (QColor(255, 77, 109), 34, 100, QColor(255, 214, 222)),
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._text = ""
        self._previous = ""
        self._tone = "task"
        self._previous_tone = "task"
        self._progress = 1.0
        self.setFixedHeight(34)
        font = QFont(self.font())
        font.setPixelSize(13)
        self.setFont(font)
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(300)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.valueChanged.connect(self._on_progress)

    def tone(self) -> str:
        return self._tone

    def setContent(self, text: str, tone: str, tooltip: str | None = None) -> None:
        flat = " ".join(str(text).split())
        self.setToolTip(tooltip if tooltip is not None else str(text))
        self.setCursor(Qt.PointingHandCursor if tone != "task" else Qt.ArrowCursor)
        if flat == self._text and tone == self._tone:
            return
        self._previous, self._previous_tone = self._text, self._tone
        self._text, self._tone = flat, tone
        self._animation.stop()
        self._animation.start()

    def _on_progress(self, value) -> None:
        self._progress = float(value)
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._tone != "task":
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        base, fill, border, _ = self.TONES[self._tone]
        old_base, old_fill, old_border, _ = self.TONES[self._previous_tone]
        mixed_fill = old_fill + (fill - old_fill) * self._progress
        mixed_border = old_border + (border - old_border) * self._progress
        tint = mix(old_base, base, self._progress)
        p.setBrush(with_alpha(tint, mixed_fill))
        p.setPen(QPen(with_alpha(tint, mixed_border), 1.0) if mixed_border > 1 else QPen(QColor(255, 255, 255, 20), 1.0))
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        area = QRectF(16, 0, self.width() - 30, self.height())
        metrics = self.fontMetrics()

        def draw(text: str, tone: str, offset: float, opacity: float) -> None:
            if not text or opacity <= 0.01:
                return
            p.setOpacity(opacity)
            p.setPen(self.TONES[tone][3])
            shown = metrics.elidedText(text, Qt.ElideRight, int(area.width()))
            p.drawText(area.translated(0, offset), Qt.AlignVCenter | Qt.AlignLeft, shown)

        draw(self._previous, self._previous_tone, -8.0 * self._progress, 1.0 - self._progress)
        draw(self._text, self._tone, 8.0 * (1.0 - self._progress), self._progress)
