"""The floating control: two buttons when idle, a status pill during a session."""

from __future__ import annotations

import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton, QVBoxLayout, QWidget

from glide.agent.tools import clip
from glide.config import Settings
from glide.desktop.windows import exclude_from_capture
from glide.models import AgentState
from glide.security.consent import ConsentGate
from glide.ui.controls import Glyph, RoundButton
from glide.ui.ripple import ActionRipple
from glide.ui.theme import LINE, SURFACE

SHADOW = 12
CARD_WIDTH = 520
TEXT_LIMIT = 340

CONSENT_TEXT = (
    "Glide asks for this only when it needs to see the screen.\n\n"
    "During a voice session your microphone audio is sent to Google's Gemini API. If you allow this, "
    "a live feed of your selected display is sent too.\n\n"
    "If control is enabled in Settings, Gemini can also move the mouse and type for you. "
    "Risky actions ask for your approval first, unless you turned on auto-approve.\n\n"
    "Press Esc to stop an action. Right-click the pill to pause or revoke screen viewing. "
    "Permission lasts until you quit Glide."
)

STATE_TEXT = {
    None: "Connecting",
    AgentState.LISTENING: "Listening",
    AgentState.THINKING: "Thinking",
    AgentState.WATCHING: "Looking at the screen",
    AgentState.ACTING: "Acting",
    AgentState.RUNNING: "Running command",
    AgentState.AWAITING: "Needs approval",
}

BUSY_STATES = (AgentState.WATCHING, AgentState.ACTING, AgentState.RUNNING, AgentState.AWAITING)


class Bridge(QObject):
    state = Signal(object)
    log = Signal(str, str)
    pointer = Signal(float, float)
    confirm_requested = Signal(str, str, object)
    confirm_dismissed = Signal()
    access_requested = Signal(object)
    access_dismissed = Signal()
    killed = Signal()
    level = Signal(float)
    session = Signal(bool, str)


class OverlayCallbacks:
    """Thread-safe entry points for the session thread."""

    def __init__(self, bridge: Bridge) -> None:
        self.bridge = bridge

    def on_state(self, state: AgentState) -> None:
        self.bridge.state.emit(state)

    def on_log(self, message: str, kind: str = "info") -> None:
        self.bridge.log.emit(message, kind)

    def on_pointer(self, nx: float, ny: float) -> None:
        self.bridge.pointer.emit(nx, ny)

    def on_level(self, level: float) -> None:
        self.bridge.level.emit(level)

    def on_session(self, active: bool, message: str) -> None:
        self.bridge.session.emit(active, message)

    def _wait(self, future: Future, cancel, dismissed, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while True:
            try:
                return bool(future.result(timeout=0.1))
            except FutureTimeout:
                if cancel.is_set() or time.monotonic() > deadline:
                    future.cancel()
                    dismissed.emit()
                    return False

    def confirm(self, summary: str, reason: str, cancel) -> bool:
        future: Future = Future()
        self.bridge.confirm_requested.emit(summary, reason, future)
        return self._wait(future, cancel, self.bridge.confirm_dismissed, 180.0)

    def request_screen_access(self, cancel) -> bool:
        future: Future = Future()
        self.bridge.access_requested.emit(future)
        return self._wait(future, cancel, self.bridge.access_dismissed, 180.0)


class Pill(QWidget):
    mic_clicked = Signal()
    settings_clicked = Signal()
    stop_requested = Signal()
    quit_requested = Signal()
    clear_drawings = Signal()

    def __init__(self, settings: Settings, gate: ConsentGate) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self._settings = settings
        self._gate = gate
        self.bridge = Bridge()
        self.callbacks = OverlayCallbacks(self.bridge)
        self._active = False
        self._state: AgentState | None = None
        self._action = ""
        self._caption = ""
        self._notice = ""
        self._caption_token = 0
        self._pending: Future | None = None
        self._access_box: QMessageBox | None = None
        self._focused = False
        self._center_x = 0  # where the bar belongs; only dragging it changes this
        self._top = 0
        self._dragging = False
        self._placing = False

        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle("Glide")

        self.mic = RoundButton("mic", 44, "Start a voice session")
        self.mic.clicked.connect(self.mic_clicked.emit)
        self.gear = RoundButton("settings", 44, "Settings")
        self.gear.clicked.connect(self.settings_clicked.emit)
        self.glyph = Glyph()
        self.glyph.clicked.connect(self.mic_clicked.emit)
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)
        self.label.setStyleSheet("font-weight: 600; font-size: 13px; background: transparent;")
        self.stop = RoundButton("stop", 26, "Stop this action (Esc)")
        self.stop.clicked.connect(self._on_stop)

        self._row = QHBoxLayout()
        self._row.setSpacing(10)
        for widget in (self.mic, self.gear, self.glyph, self.label):
            self._row.addWidget(widget)
        self._row.addStretch(1)
        self._row.addWidget(self.stop)

        self.card = QFrame()
        self.card.setObjectName("approval")
        self.card.setStyleSheet(
            "QFrame#approval { background: #1f2022; border: 1px solid #3b3c3f; "
            "border-left: 3px solid #e9b53f; border-radius: 8px; }"
        )
        inner = QHBoxLayout(self.card)
        inner.setContentsMargins(12, 6, 6, 6)
        inner.setSpacing(8)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setStyleSheet("font-weight: 600; background: transparent;")
        inner.addWidget(self.detail, 1)
        self.deny = QPushButton("Deny")
        self.approve = QPushButton("Approve")
        self.approve.setProperty("role", "primary")
        for button, answer in ((self.deny, False), (self.approve, True)):
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda _=False, value=answer: self._resolve(value))
            inner.addWidget(button)

        self._root = QVBoxLayout(self)
        self._root.setSpacing(8)
        self._root.addLayout(self._row)
        self._root.addWidget(self.card)

        self._ripple = ActionRipple()
        self._progress = QTimer(self)  # animates the loading bar
        self._progress.setInterval(30)
        self._progress.timeout.connect(self.update)

        self.bridge.state.connect(self._on_state)
        self.bridge.log.connect(self._on_log)
        self.bridge.pointer.connect(self._on_pointer)
        self.bridge.confirm_requested.connect(self._on_confirm)
        self.bridge.confirm_dismissed.connect(self._hide_confirm)
        self.bridge.access_requested.connect(self._on_access)
        self.bridge.access_dismissed.connect(self._on_access_dismissed)
        self.bridge.killed.connect(lambda: self.show_caption("Stopping", 1500))
        self.bridge.level.connect(self.glyph.set_level)
        self.bridge.session.connect(self.set_session)
        self._render()

    # ----- state -----

    def set_session(self, active: bool, message: str = "") -> None:
        self._active = active
        self._state = None
        self._action = self._caption = ""
        self._notice = "" if active else message
        if not active:
            self.glyph.set_level(0.0)
            self._pending = None
            if message == "Voice session ended.":
                self._notice = ""
        self._render()
        if self._notice:
            self._expire_notice(self._notice, 8000)

    def show_notice(self, message: str) -> None:
        """A short message next to the idle buttons."""
        self._notice = message
        self._render()
        self._expire_notice(message, 8000)

    def show_caption(self, text: str, milliseconds: int) -> None:
        self._caption_token += 1
        token = self._caption_token
        self._caption = text

        def clear() -> None:
            if token == self._caption_token:
                self._caption = ""
                self._render()

        QTimer.singleShot(milliseconds, clear)
        self._render()

    def _expire_notice(self, message: str, milliseconds: int) -> None:
        def clear() -> None:
            if self._notice == message:
                self._notice = ""
                self._render()

        QTimer.singleShot(milliseconds, clear)

    def _on_state(self, state: AgentState) -> None:
        self._state = state
        if state in BUSY_STATES or state is AgentState.THINKING:
            self._caption = ""
        if state not in BUSY_STATES:
            self._action = ""
        self._render()

    def _on_log(self, message: str, kind: str) -> None:
        if kind == "action":
            self._action = message
            self._render()
        elif kind == "command":
            self._action = "$ " + message
            self._render()
        elif kind == "heard":
            self.show_caption(message, 2600)
        elif kind == "answer":
            self.show_caption(message, 8000)
        elif kind == "notice":
            self.show_notice(message)

    def _render(self) -> None:
        approval = self._pending is not None
        active = self._active
        busy = active and (approval or self._state in BUSY_STATES)
        if not active:
            text = self._notice
        elif approval:
            self.glyph.set_kind("approval")
            text = STATE_TEXT[AgentState.AWAITING]
        elif busy:
            self.glyph.set_kind("acting")
            text = self._action or STATE_TEXT[self._state]
        elif self._caption:
            self.glyph.set_kind("speaking")
            text = self._caption
        else:
            self.glyph.set_kind("thinking" if self._state in (None, AgentState.THINKING) else "listening")
            text = STATE_TEXT.get(self._state, "Listening")

        working = active and not approval and (self._state is AgentState.THINKING or self._state in BUSY_STATES)
        if working and not self._progress.isActive():
            self._progress.start()
        elif not working:
            self._progress.stop()
        self.mic.setVisible(not active)
        self.gear.setVisible(not active)
        self.glyph.setVisible(active)
        self.stop.setVisible(busy)
        self.card.setVisible(approval)
        flat = " ".join(text.split())
        metrics = QFontMetrics(self.label.font())
        self.label.setText(metrics.elidedText(flat, Qt.ElideRight, TEXT_LIMIT))
        self.label.setToolTip(flat)
        self.label.setVisible(bool(flat))

        if approval:
            margins = (14, 8, 10, 10)
        elif active:
            margins = (14, 9, 10 if busy else 22, 9)
        else:
            margins = (8, 8, 18 if flat else 8, 8)
        self._root.setContentsMargins(*(SHADOW + value for value in margins))
        self._resize()

    def _resize(self) -> None:
        self._placing = True
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        self._row.invalidate()
        self._root.invalidate()
        self._root.activate()
        hint = self._root.sizeHint()
        width = CARD_WIDTH + SHADOW * 2 if self._pending is not None else hint.width()
        self.setFixedSize(width, hint.height())
        if self.isVisible():
            self._place()
        self._placing = False
        self.update()

    def _place(self) -> None:
        # Always computed from the stored anchor. Reading the current position back
        # lets rounding on scaled displays add up and walk the bar across the screen.
        self.move(self._center_x - self.width() // 2, self._top)
        if QGuiApplication.mouseButtons() == Qt.NoButton:
            self._dragging = False

    def moveEvent(self, event) -> None:
        if self._dragging and not self._placing:
            self._center_x = self.x() + self.width() // 2
            self._top = self.y()
        super().moveEvent(event)

    # ----- approvals and permission -----

    def _on_confirm(self, summary: str, reason: str, future: Future) -> None:
        self._pending = future
        full = f"{summary}  ·  {reason}"
        metrics = QFontMetrics(self.detail.font())
        self.detail.setText(metrics.elidedText(" ".join(full.split()), Qt.ElideRight, CARD_WIDTH - 214))
        self.detail.setToolTip(f"{summary}\n{reason}")
        self._render()
        self.raise_()

    def _resolve(self, approved: bool) -> None:
        future = self._pending
        self._hide_confirm()
        if future is not None and not future.done():
            future.set_result(approved)

    def _hide_confirm(self) -> None:
        self._pending = None
        self._render()

    def _on_stop(self) -> None:
        self.show_caption("Stopping", 1500)
        self.stop_requested.emit()

    def ensure_permission(self) -> bool:
        if self._gate.granted:
            return True
        first = not self._gate.consented
        box = QMessageBox(self)
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        box.setIcon(QMessageBox.Question)
        if first:
            box.setWindowTitle("Allow Glide to view your screen?")
            box.setText("Allow Glide to view your screen?")
            box.setInformativeText(CONSENT_TEXT)
            allow = box.addButton("Allow", QMessageBox.AcceptRole)
        else:
            box.setWindowTitle("Screen view is paused")
            box.setText("Screen view is paused. Resume it?")
            allow = box.addButton("Resume", QMessageBox.AcceptRole)
        box.addButton("Not now", QMessageBox.RejectRole)
        self._access_box = box
        box.exec()
        self._access_box = None
        if box.clickedButton() is not allow:
            return False
        if first:
            self._gate.grant()
        else:
            self._gate.resume()
        return True

    def _on_access(self, future: Future) -> None:
        allowed = self.ensure_permission()
        if not future.done():
            future.set_result(allowed)

    def _on_access_dismissed(self) -> None:
        if self._access_box is not None:
            self._access_box.reject()

    # ----- window -----

    def present(self) -> None:
        area = QGuiApplication.primaryScreen().availableGeometry()
        self._center_x = area.center().x()
        self._top = area.top() + self._settings.overlay_top_margin
        self._place()
        self.show()
        exclude_from_capture(self)

    def protected_regions(self) -> list[tuple[float, float, float, float]]:
        """The pill's own rectangle on the 0-1000 grid, so the model cannot click it."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None or not self.isVisible():
            return []
        area = screen.geometry()
        bar = self.geometry()
        sx, sy = 1000.0 / max(1, area.width()), 1000.0 / max(1, area.height())
        return [(
            max(0.0, (bar.left() - area.left()) * sx),
            max(0.0, (bar.top() - area.top()) * sy),
            min(1000.0, (bar.right() - area.left()) * sx),
            min(1000.0, (bar.bottom() - area.top()) * sy),
        )]

    def has_focus(self) -> bool:
        return self._focused

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.ActivationChange:
            self._focused = self.isActiveWindow()
        super().changeEvent(event)

    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("End session" if self._active else "Start session", self.mic_clicked.emit)
        menu.addAction("Settings…", self.settings_clicked.emit)
        menu.addAction("Clear drawings", self.clear_drawings.emit)
        if self._gate.granted:
            menu.addAction("Pause screen view", self._gate.pause)
        else:
            menu.addAction("Allow screen view…", self.ensure_permission)
        menu.addAction("Revoke screen consent", self._gate.revoke).setEnabled(self._gate.consented)
        menu.addSeparator()
        menu.addAction("Quit Glide", self.quit_requested.emit)
        return menu

    def contextMenuEvent(self, event) -> None:
        self.build_menu().exec(event.globalPos())

    def mousePressEvent(self, event) -> None:
        handle = self.windowHandle()
        if event.button() == Qt.LeftButton and handle is not None:
            self._dragging = True
            handle.startSystemMove()
        super().mousePressEvent(event)

    def closeEvent(self, event) -> None:
        self.quit_requested.emit()
        event.accept()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        radius = 16.0 if self._pending is not None else rect.height() / 2
        p.setPen(Qt.NoPen)
        for spread in range(8, 0, -2):
            p.setBrush(QColor(0, 0, 0, 14))
            p.drawRoundedRect(rect.adjusted(-spread, -spread + 3, spread, spread + 3), radius + spread, radius + spread)
        p.setBrush(SURFACE)
        p.setPen(QPen(LINE, 1.0))
        p.drawRoundedRect(rect, radius, radius)
        if self._progress.isActive():
            self._paint_progress(p, rect)

    def _paint_progress(self, p: QPainter, rect: QRectF) -> None:
        track = QRectF(rect.left() + rect.height() / 2, rect.bottom() - 6, rect.width() - rect.height(), 3)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 30))
        p.drawRoundedRect(track, 1.5, 1.5)
        length = track.width() * 0.35
        start = track.left() - length + (time.monotonic() % 1.2) / 1.2 * (track.width() + length)
        p.setBrush(QColor("#f4542f"))
        p.drawRoundedRect(QRectF(start, track.top(), length, 3).intersected(track), 1.5, 1.5)

    def _on_pointer(self, nx: float, ny: float) -> None:
        self._ripple.pulse(nx, ny, self.screen())
