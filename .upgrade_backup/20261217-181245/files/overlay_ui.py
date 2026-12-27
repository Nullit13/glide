from __future__ import annotations

import html
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QConicalGradient, QGuiApplication, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config import Settings, reset_editable, save_overrides
from consent import ConsentGate
from input_sources import TextPromptSource
from models import AgentResult, AgentState
from platform_utils import exclude_from_capture
from ripple import ActionRipple
from theme import (
    BAR_BOTTOM,
    BAR_TOP,
    DANGER,
    LOG_COLORS,
    STATUS_TEXT,
    TEXT_DIM,
    VIEW_OFF,
    VIEW_ON,
    with_alpha,
)
from visualizer import StateVisualizer
from widgets import IconButton, StatusPill

GLOW = 18
ROW_HEIGHT = 44
ROW_PAD = 7
BAR_HEIGHT = ROW_HEIGHT + ROW_PAD * 2
PANEL_HEIGHT = 330
STATUS_WIDTH = 150

MIN_DWELL = {
    AgentState.WATCHING: 0.7,
    AgentState.ACTING: 0.6,
    AgentState.THINKING: 0.25,
}

CONSENT_TEXT = (
    "ScreenPilot will take screenshots of your selected display and send them to Google's Gemini API, "
    "but only while a task is running.\n\n"
    "If control is enabled in Settings, Gemini can also move the mouse and type on your behalf. "
    "Risky actions ask for your approval first.\n\n"
    "You stay in charge:\n"
    "•  Click the eye button to pause screen viewing at any time.\n"
    "•  Press Esc or the red Stop button to halt a running task instantly.\n"
    "•  Right-click the eye button to revoke this permission completely.\n\n"
    "Permission lasts for this session only."
)


class Bridge(QObject):
    state = Signal(object)
    log = Signal(str, str)
    pointer = Signal(float, float)
    finished = Signal(object)
    confirm_requested = Signal(str, str, object)
    confirm_dismissed = Signal()
    permission = Signal(bool)
    killed = Signal()


class OverlayCallbacks:
    def __init__(self, bridge: Bridge) -> None:
        self.bridge = bridge

    def on_state(self, state: AgentState) -> None:
        self.bridge.state.emit(state)

    def on_log(self, message: str, kind: str = "info") -> None:
        self.bridge.log.emit(message, kind)

    def on_pointer(self, nx: float, ny: float) -> None:
        self.bridge.pointer.emit(nx, ny)

    def on_finished(self, result: AgentResult) -> None:
        self.bridge.finished.emit(result)

    def confirm(self, summary: str, reason: str, cancel) -> bool:
        future: Future = Future()
        self.bridge.confirm_requested.emit(summary, reason, future)
        deadline = time.monotonic() + 120.0
        while True:
            try:
                return bool(future.result(timeout=0.1))
            except FutureTimeout:
                if cancel.is_set() or time.monotonic() > deadline:
                    future.cancel()
                    self.bridge.confirm_dismissed.emit()
                    return False


class PanelHost(QWidget):
    def __init__(self, inner_height: int, parent=None) -> None:
        super().__init__(parent)
        self.inner = QWidget(self)
        self.inner.setFixedHeight(inner_height)
        self.inner.move(0, 0)

    def resizeEvent(self, event) -> None:
        self.inner.setFixedWidth(self.width())
        super().resizeEvent(event)


class OverlayBar(QWidget):
    stop_requested = Signal()
    quit_requested = Signal()
    viewing_changed = Signal(bool)

    def __init__(self, settings: Settings, gate: ConsentGate) -> None:
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        super().__init__(None, flags)
        self._settings = settings
        self._gate = gate
        self._source: TextPromptSource | None = None
        self.bridge = Bridge()
        self.callbacks = OverlayCallbacks(self.bridge)
        self._running = False
        self._focused = False
        self._expand = 0.0
        self._panel_open = False
        self._state = AgentState.PAUSED
        self._state_since = 0.0
        self._pending = AgentState.PAUSED
        self._flush_scheduled = False
        self._action_text = ""
        self._override = ""
        self._regions: list[tuple[float, float, float, float]] = []
        self._pending_future: Future | None = None
        self._intro: list = []

        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle("ScreenPilot")
        self.setFixedSize(settings.overlay_width + GLOW * 2, GLOW * 2 + BAR_HEIGHT)

        self._viz = StateVisualizer(self)
        self._status = StatusPill(STATUS_WIDTH, self._viz.accent, self)
        self._input = QLineEdit(self)
        self._input.setObjectName("prompt")
        self._input.setFixedHeight(34)
        self._input.setMinimumWidth(170)
        self._input.returnPressed.connect(self._submit)
        self._send = IconButton("send", "Send (Enter)", self)
        self._send.setFilled(True)
        self._send.setAccentSource(self._viz.accent)
        self._send.clicked.connect(self._submit)
        self._eye = IconButton("eye_off", "", self)
        self._eye.setTint(True)
        self._eye.clicked.connect(self._toggle_view)
        self._eye.setContextMenuPolicy(Qt.CustomContextMenu)
        self._eye.customContextMenuRequested.connect(self._eye_menu)
        self._stop = IconButton("stop", "Emergency stop (Esc)", self)
        self._stop.setAccent(DANGER)
        self._stop.setTint(True)
        self._stop.setEnabled(False)
        self._stop.clicked.connect(self._on_stop_clicked)
        self._toggle = IconButton("chevron", "Show activity and settings", self)
        self._toggle.clicked.connect(lambda: self._set_panel(not self._panel_open))
        self._close = IconButton("close", "Quit ScreenPilot", self)
        self._close.clicked.connect(self.quit_requested.emit)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._viz)
        row.addWidget(self._status)
        row.addWidget(self._input, 1)
        row.addWidget(self._send)
        row.addWidget(self._eye)
        row.addWidget(self._stop)
        row.addWidget(self._toggle)
        row.addWidget(self._close)

        self._panel = PanelHost(PANEL_HEIGHT)
        self._panel.setFixedHeight(0)
        self._panel.hide()
        self._build_panel(self._panel.inner)

        root = QVBoxLayout(self)
        root.setSpacing(0)
        root.setContentsMargins(GLOW + 16, GLOW + ROW_PAD, GLOW + 16, GLOW + ROW_PAD)
        root.addLayout(row)
        root.addWidget(self._panel)

        self._expand_animation = QVariantAnimation(self)
        self._expand_animation.setDuration(340)
        self._expand_animation.setEasingCurve(QEasingCurve.OutCubic)
        self._expand_animation.valueChanged.connect(self._apply_expand)

        self._ripple = ActionRipple()

        self.bridge.state.connect(self._request_state)
        self.bridge.log.connect(self._on_log)
        self.bridge.pointer.connect(self._on_pointer)
        self.bridge.finished.connect(self._on_finished)
        self.bridge.confirm_requested.connect(self._on_confirm_requested)
        self.bridge.confirm_dismissed.connect(self._hide_confirm)
        self.bridge.permission.connect(self._on_permission)
        self.bridge.killed.connect(self._on_killed)
        self._gate.subscribe(self.bridge.permission.emit)
        self._viz.frame.connect(self._on_frame)

        self._sync_view_controls(self._gate.granted)
        self._apply_state(AgentState.PAUSED)
        self._refresh_settings_fields()
        self.set_running(False)

    def _build_panel(self, inner: QWidget) -> None:
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(2, 10, 2, 2)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(4)
        self._tab_log = QPushButton("Activity")
        self._tab_settings = QPushButton("Settings")
        group = QButtonGroup(self)
        group.setExclusive(True)
        for button in (self._tab_log, self._tab_settings):
            button.setCheckable(True)
            button.setProperty("tab", True)
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.NoFocus)
            group.addButton(button)
            header.addWidget(button)
        self._tab_log.setChecked(True)
        header.addStretch(1)
        hint = QLabel("Esc stops a running task instantly")
        hint.setProperty("dim", True)
        header.addWidget(hint)
        layout.addLayout(header)

        self._confirm = QFrame()
        self._confirm.setObjectName("confirm")
        confirm_layout = QVBoxLayout(self._confirm)
        confirm_layout.setContentsMargins(14, 10, 14, 12)
        confirm_layout.setSpacing(4)
        self._confirm_title = QLabel("")
        self._confirm_title.setProperty("title", True)
        self._confirm_title.setWordWrap(True)
        self._confirm_reason = QLabel("")
        self._confirm_reason.setProperty("dim", True)
        self._confirm_reason.setWordWrap(True)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        deny = QPushButton("Deny")
        deny.setProperty("role", "danger")
        deny.setCursor(Qt.PointingHandCursor)
        deny.setFocusPolicy(Qt.NoFocus)
        deny.clicked.connect(lambda: self._resolve_confirm(False))
        approve = QPushButton("Approve")
        approve.setProperty("role", "primary")
        approve.setCursor(Qt.PointingHandCursor)
        approve.setFocusPolicy(Qt.NoFocus)
        approve.clicked.connect(lambda: self._resolve_confirm(True))
        buttons.addWidget(deny)
        buttons.addWidget(approve)
        confirm_layout.addWidget(self._confirm_title)
        confirm_layout.addWidget(self._confirm_reason)
        confirm_layout.addLayout(buttons)
        self._confirm.hide()
        layout.addWidget(self._confirm)

        self._pages = QStackedWidget()
        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(600)
        self._log.setMinimumHeight(70)
        self._pages.addWidget(self._log)
        self._pages.addWidget(self._build_settings_page())
        layout.addWidget(self._pages, 1)

        self._tab_log.clicked.connect(lambda: self._pages.setCurrentIndex(0))
        self._tab_settings.clicked.connect(lambda: self._pages.setCurrentIndex(1))

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(6, 4, 6, 0)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        self._model_edit = QLineEdit()
        self._model_edit.setPlaceholderText("gemini-3.5-flash")
        self._mode_combo = QComboBox()
        self._mode_combo.addItem("Risky actions only", "risky")
        self._mode_combo.addItem("Every action", "always")
        self._mode_combo.addItem("Never ask", "never")
        self._steps_spin = QSpinBox()
        self._steps_spin.setRange(1, 100)
        self._control_check = QCheckBox("Let Gemini control the mouse and keyboard")
        self._key_label = QLabel("")
        self._key_label.setProperty("dim", True)

        form.addRow("Model", self._model_edit)
        form.addRow("Confirmations", self._mode_combo)
        form.addRow("Max steps", self._steps_spin)
        form.addRow("", self._control_check)
        form.addRow("API key", self._key_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        save = QPushButton("Save")
        save.setProperty("role", "primary")
        save.setCursor(Qt.PointingHandCursor)
        save.setFocusPolicy(Qt.NoFocus)
        save.clicked.connect(self._save_settings)
        reset = QPushButton("Reset to .env")
        reset.setCursor(Qt.PointingHandCursor)
        reset.setFocusPolicy(Qt.NoFocus)
        reset.clicked.connect(self._reset_settings)
        actions.addWidget(save)
        actions.addWidget(reset)
        actions.addStretch(1)
        form.addRow("", actions)
        return page

    def attach_prompt_source(self, source: TextPromptSource) -> None:
        self._source = source

    def present(self) -> None:
        screen = QGuiApplication.primaryScreen()
        geometry = screen.geometry()
        x = geometry.center().x() - self.width() // 2
        y = geometry.top() + self._settings.overlay_top_margin - GLOW
        self.move(x, y - 26)
        self.setWindowOpacity(0.0)
        self.show()
        exclude_from_capture(self)
        fade = QPropertyAnimation(self, b"windowOpacity", self)
        fade.setDuration(450)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.OutCubic)
        slide = QPropertyAnimation(self, b"pos", self)
        slide.setDuration(520)
        slide.setStartValue(QPoint(x, y - 26))
        slide.setEndValue(QPoint(x, y))
        slide.setEasingCurve(QEasingCurve.OutBack)
        self._intro = [fade, slide]
        fade.start()
        slide.start()
        self._update_regions()

    def protected_regions(self) -> list[tuple[float, float, float, float]]:
        return list(self._regions)

    def has_focus(self) -> bool:
        return self._focused

    def append_log(self, message: str, kind: str = "info") -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        color = LOG_COLORS.get(kind, LOG_COLORS["info"])
        body = html.escape(message).replace("\n", "<br>")
        self._log.appendHtml(
            f'<span style="color:#586074">{stamp}</span>&nbsp;&nbsp;<span style="color:{color}">{body}</span>'
        )
        bar = self._log.verticalScrollBar()
        bar.setValue(bar.maximum())

    def report_error(self, message: str) -> None:
        self.append_log(message, "error")
        self._request_state(AgentState.ERROR)
        self._flash_status("Needs attention", 3200)
        QTimer.singleShot(3200, self._refresh_idle_state)

    def begin_task(self, text: str) -> None:
        self._input.clear()
        self.append_log(text, "user")
        self.set_running(True)
        self._request_state(AgentState.WATCHING)

    def set_running(self, running: bool) -> None:
        self._running = running
        self._input.setEnabled(not running)
        self._send.setEnabled(not running)
        self._stop.setEnabled(running)
        self._stop.setGlow(running)
        if running:
            self._input.setPlaceholderText("Working… press Esc or Stop to halt")
            self._input.clearFocus()
        else:
            self._input.setPlaceholderText("Ask about your screen or describe a task…")
            self._refresh_idle_state()

    def ensure_permission(self) -> bool:
        if self._gate.granted:
            return True
        first = not self._gate.consented
        box = QMessageBox(self)
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        box.setIcon(QMessageBox.Question)
        if first:
            box.setWindowTitle("Allow ScreenPilot to view your screen?")
            box.setText("Allow ScreenPilot to view your screen?")
            box.setInformativeText(CONSENT_TEXT)
            allow = box.addButton("Allow for this session", QMessageBox.AcceptRole)
        else:
            box.setWindowTitle("Screen view is paused")
            box.setText("Screen view is paused.")
            box.setInformativeText("Resume it so that ScreenPilot can look at your screen for this task?")
            allow = box.addButton("Resume", QMessageBox.AcceptRole)
        box.addButton("Not now", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not allow:
            return False
        if first:
            self._gate.grant()
            self.append_log("Screen view allowed for this session.", "info")
        else:
            self._gate.resume()
            self.append_log("Screen view resumed.", "info")
        return True

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.ActivationChange:
            self._focused = self.isActiveWindow()
        super().changeEvent(event)

    def moveEvent(self, event) -> None:
        self._update_regions()
        super().moveEvent(event)

    def mousePressEvent(self, event) -> None:
        handle = self.windowHandle()
        if event.button() == Qt.LeftButton and handle is not None:
            handle.startSystemMove()
        super().mousePressEvent(event)

    def closeEvent(self, event) -> None:
        self.quit_requested.emit()
        event.accept()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(GLOW, GLOW, -GLOW, -GLOW)
        radius = BAR_HEIGHT / 2 - 5 * self._expand
        accent = self._viz.accent()
        energy = self._viz.energy()
        layers = 8
        strength = 24 + 74 * energy
        p.setBrush(Qt.NoBrush)
        for i in range(layers):
            grow = i * 2.1
            alpha = strength * (1.0 - i / layers) ** 2
            p.setPen(QPen(with_alpha(accent, alpha), 2.4))
            p.drawRoundedRect(rect.adjusted(-grow, -grow, grow, grow), radius + grow, radius + grow)
        fill = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        fill.setColorAt(0.0, BAR_TOP)
        fill.setColorAt(1.0, BAR_BOTTOM)
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(rect, radius, radius)
        inner = rect.adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1.0))
        p.drawRoundedRect(inner, radius, radius)
        sweep = QConicalGradient(inner.center(), -self._viz.time() * 110.0)
        head = with_alpha(accent, 70 + 170 * energy)
        sweep.setColorAt(0.0, head)
        sweep.setColorAt(0.32, with_alpha(accent, 0))
        sweep.setColorAt(1.0, with_alpha(accent, 0))
        p.setPen(QPen(sweep, 1.6))
        p.drawRoundedRect(inner, radius, radius)
        if self._expand > 0.02:
            y = GLOW + BAR_HEIGHT - ROW_PAD + 2
            p.setPen(QPen(QColor(255, 255, 255, int(22 * self._expand)), 1.0))
            p.drawLine(int(rect.left() + 24), y, int(rect.right() - 24), y)

    def _on_frame(self) -> None:
        self.update()
        self._status.update()
        self._send.update()
        if self._running:
            self._stop.update()

    def _update_regions(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        geometry = screen.geometry()
        bar = self.geometry().adjusted(GLOW, GLOW, -GLOW, -GLOW)
        pad = 10
        width = max(1, geometry.width())
        height = max(1, geometry.height())
        x0 = (bar.left() - pad - geometry.left()) / width * 1000.0
        y0 = (bar.top() - pad - geometry.top()) / height * 1000.0
        x1 = (bar.right() + pad - geometry.left()) / width * 1000.0
        y1 = (bar.bottom() + pad - geometry.top()) / height * 1000.0
        self._regions = [(max(0.0, x0), max(0.0, y0), min(1000.0, x1), min(1000.0, y1))]

    def _submit(self) -> None:
        if self._running or self._source is None:
            return
        self._source.submit(self._input.text())

    def _on_stop_clicked(self) -> None:
        self.append_log("Stop requested.", "warn")
        self._flash_status("Stopping", 1500)
        self.stop_requested.emit()

    def _on_killed(self) -> None:
        self.append_log("Emergency stop triggered.", "warn")
        self._flash_status("Stopping", 1500)

    def _toggle_view(self) -> None:
        if self._gate.granted:
            self._gate.pause()
            self.append_log("Screen view paused.", "warn")
        else:
            self.ensure_permission()

    def _eye_menu(self, position) -> None:
        menu = QMenu(self)
        if self._gate.granted:
            menu.addAction("Pause screen view", self._toggle_view)
        else:
            menu.addAction("Allow screen view…", self._toggle_view)
        revoke = menu.addAction("Revoke consent for this session", self._revoke)
        revoke.setEnabled(self._gate.consented)
        menu.exec(self._eye.mapToGlobal(position))

    def _revoke(self) -> None:
        self._gate.revoke()
        self.append_log("Consent revoked. You will be asked again before the next task.", "warn")

    def _on_permission(self, granted: bool) -> None:
        self._sync_view_controls(granted)
        self._refresh_idle_state()
        self.viewing_changed.emit(granted)

    def _sync_view_controls(self, granted: bool) -> None:
        self._eye.setKind("eye" if granted else "eye_off")
        self._eye.setAccent(VIEW_ON if granted else VIEW_OFF)
        self._eye.setToolTip(
            "Screen view is ON. Click to pause. Right-click for more." if granted
            else "Screen view is OFF. Click to allow. Right-click for more."
        )

    def _refresh_idle_state(self) -> None:
        if self._running:
            return
        self._request_state(AgentState.IDLE if self._gate.granted else AgentState.PAUSED)

    def _request_state(self, state: AgentState) -> None:
        self._pending = state
        self._flush_state()

    def _flush_state(self) -> None:
        self._flush_scheduled = False
        if self._pending is self._state:
            return
        dwell = MIN_DWELL.get(self._state, 0.0)
        urgent = self._pending in (AgentState.ERROR, AgentState.AWAITING)
        remaining = self._state_since + dwell - time.monotonic()
        if remaining > 0.01 and not urgent:
            self._flush_scheduled = True
            QTimer.singleShot(int(remaining * 1000) + 5, self._flush_state)
            return
        self._apply_state(self._pending)

    def _apply_state(self, state: AgentState) -> None:
        self._state = state
        self._state_since = time.monotonic()
        self._viz.setState(state)
        self._update_status_text()

    def _update_status_text(self) -> None:
        if self._override:
            self._status.setText(self._override)
        elif self._state is AgentState.ACTING and self._action_text:
            self._status.setText(self._action_text)
        else:
            self._status.setText(STATUS_TEXT[self._state])

    def _flash_status(self, text: str, milliseconds: int) -> None:
        self._override = text
        self._update_status_text()
        QTimer.singleShot(milliseconds, lambda: self._clear_override(text))

    def _clear_override(self, text: str) -> None:
        if self._override == text:
            self._override = ""
            self._update_status_text()

    def _on_log(self, message: str, kind: str) -> None:
        self.append_log(message, kind)
        if kind == "action":
            self._action_text = message
            self._update_status_text()

    def _on_pointer(self, nx: float, ny: float) -> None:
        self._ripple.pulse(nx, ny, self.screen())

    def _on_finished(self, result: AgentResult) -> None:
        self._hide_confirm()
        self._action_text = ""
        self.set_running(False)
        if result.stopped:
            self.append_log(result.message if result.message != "Stopped." else "Task stopped.", "warn")
            self._flash_status("Stopped", 1800)
            return
        if result.success:
            self.append_log(result.message, "answer")
            self._flash_status("Task complete", 2600)
            if len(result.message) > 56 or "\n" in result.message:
                self._pages.setCurrentIndex(0)
                self._tab_log.setChecked(True)
                self._set_panel(True)
            return
        self.append_log(result.message, "error")
        self._request_state(AgentState.ERROR)
        self._flash_status("Needs attention", 3200)
        QTimer.singleShot(3200, self._refresh_idle_state)

    def _on_confirm_requested(self, summary: str, reason: str, future: Future) -> None:
        self._pending_future = future
        self._confirm_title.setText(summary)
        self._confirm_reason.setText(reason)
        self._confirm.show()
        self._pages.setCurrentIndex(0)
        self._tab_log.setChecked(True)
        self._set_panel(True)
        self.raise_()

    def _resolve_confirm(self, approved: bool) -> None:
        future = self._pending_future
        self._hide_confirm()
        if future is not None and not future.done():
            try:
                future.set_result(approved)
            except Exception:
                pass

    def _hide_confirm(self) -> None:
        self._pending_future = None
        self._confirm.hide()

    def _set_panel(self, opened: bool) -> None:
        if opened == self._panel_open:
            return
        self._panel_open = opened
        self._toggle.setToolTip("Hide activity and settings" if opened else "Show activity and settings")
        self._expand_animation.stop()
        self._expand_animation.setStartValue(self._expand)
        self._expand_animation.setEndValue(1.0 if opened else 0.0)
        self._expand_animation.start()

    def _apply_expand(self, value) -> None:
        self._expand = float(value)
        height = int(round(PANEL_HEIGHT * self._expand))
        self._panel.setFixedHeight(height)
        self._panel.setVisible(height > 0)
        self.setFixedHeight(GLOW * 2 + BAR_HEIGHT + height)
        self._toggle.setRotation(self._expand)
        self._update_regions()
        self.update()

    def _refresh_settings_fields(self) -> None:
        self._model_edit.setText(self._settings.model)
        index = self._mode_combo.findData(self._settings.confirm_mode)
        self._mode_combo.setCurrentIndex(max(0, index))
        self._steps_spin.setValue(self._settings.max_steps)
        self._control_check.setChecked(self._settings.allow_control)
        if self._settings.has_key:
            self._key_label.setText("Loaded from .env")
        else:
            self._key_label.setText("Missing. Add GEMINI_API_KEY to .env and restart.")

    def _save_settings(self) -> None:
        self._settings.apply(
            {
                "model": self._model_edit.text(),
                "confirm_mode": self._mode_combo.currentData(),
                "max_steps": self._steps_spin.value(),
                "allow_control": self._control_check.isChecked(),
            }
        )
        try:
            save_overrides(self._settings)
        except OSError as exc:
            self.append_log(f"Could not save settings: {exc}", "error")
            return
        self._refresh_settings_fields()
        self.append_log(
            f"Settings saved. Model: {self._settings.model}. Confirmations: {self._settings.confirm_mode}. "
            f"Control: {'on' if self._settings.allow_control else 'off'}.",
            "info",
        )

    def _reset_settings(self) -> None:
        reset_editable(self._settings)
        self._refresh_settings_fields()
        self.append_log("Settings reset to the values from .env.", "info")
