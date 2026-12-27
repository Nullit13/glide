"""A form over config.json, plus the activity log."""

from __future__ import annotations

import html
from datetime import datetime

from PySide6.QtCore import QEvent, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QAbstractSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from glide import APP_VERSION, config
from glide.config import CHOICES, RANGES, Settings
from glide.desktop.windows import exclude_from_capture
from glide.ui.briefs_tab import BriefsTab
from glide.ui.connectors_tab import ConnectorsTab
from glide.ui.profile_tab import ProfileTab
from glide.ui.telegram_tab import TelegramTab
from glide.ui.theme import LOG_COLORS

SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("Gemini", (("api_key", "API key"), ("live_model", "Live model"), ("live_fallback_model", "Fallback model"))),
    ("Safety", (
        ("confirm_mode", "Ask before screen actions"), ("command_mode", "Ask before commands"),
        ("auto_approve", "Never ask (auto-approve)"), ("allow_control", "Allow mouse and keyboard"),
        ("allow_commands", "Allow shell commands"), ("max_steps", "Steps per instruction"),
        ("max_batch", "Actions per turn"), ("kill_key", "Stop key"),
    )),
    ("Voice", (
        ("voice_mode", "When to speak"), ("voice_interrupt", "Let me talk over it (headphones)"),
        ("speaker_device", "Speaker (empty = default)"),
    )),
    ("Web search", (
        ("web_search", "Web search and stock prices"),
    )),
    ("Microphone", (
        ("mic_device", "Device (empty = default)"), ("open_mic_vad", "End-of-speech detection"),
        ("open_mic_silence_ms", "Silence before reply (ms)"), ("open_mic_idle_minutes", "Close when idle (minutes)"),
        ("vad_end_ms", "Hybrid: silence (ms)"), ("vad_threshold", "Hybrid: loudness"),
    )),
    ("Screen", (
        ("screen_index", "Monitor"), ("capture_max_dimension", "Frame size (px)"), ("jpeg_quality", "JPEG quality"),
        ("media_resolution", "Model resolution"), ("grid_overlay", "Coordinate grid on frames"),
        ("live_fps", "Frames per second"), ("live_stream", "Start streaming"),
        ("live_tool_behavior", "Tool behaviour"), ("settle_min_seconds", "Minimum settle (s)"),
        ("settle_max_seconds", "Maximum settle (s)"),
    )),
    ("Commands", (
        ("command_shell", "Shell"), ("command_cwd", "Working folder"),
        ("command_timeout", "Timeout (s)"), ("command_output_limit", "Output limit (characters)"),
    )),
    ("Extras", (
        ("ui_automation", "UI Automation (Windows)"), ("ui_max_items", "Controls listed"),
        ("annotations", "Drawing and tic-tac-toe"), ("annotation_seconds", "Drawings last (s)"),
        ("game_level", "Game difficulty"), ("game_auto_reply", "Game replies instantly"),
        ("overlay_top_margin", "Pill distance from top (px)"),
    )),
)


class SettingsWindow(QWidget):
    saved = Signal()
    quit_requested = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self._settings = settings
        self._focused = False
        self.editors: dict[str, QWidget] = {}
        self.setObjectName("window")
        self.setWindowTitle(f"Glide {APP_VERSION} settings")
        self.resize(580, 660)

        tabs = QTabWidget()
        tabs.addTab(self._build_form(), "Settings")
        self.connectors = ConnectorsTab()
        tabs.addTab(self.connectors, "Connectors")
        self.briefs = BriefsTab()
        tabs.addTab(self.briefs, "Briefs")
        self.profile = ProfileTab()
        tabs.addTab(self.profile, "Profile")
        self.telegram = TelegramTab()
        tabs.addTab(self.telegram, "Telegram")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(800)
        tabs.addTab(self.log, "Activity")

        self.status = QLabel()
        self.status.setProperty("dim", True)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.form_buttons: list[QPushButton] = []
        buttons = QHBoxLayout()
        for text, slot, role in (
            ("Save", self.save, "primary"),
            ("Open config.json", self.open_file, ""),
            ("Reload", self.reload, ""),
            ("Defaults", self.reset, ""),
        ):
            button = QPushButton(text)
            button.setProperty("role", role)
            button.clicked.connect(lambda _=False, action=slot: action())
            buttons.addWidget(button)
            self.form_buttons.append(button)
        tabs.currentChanged.connect(lambda index: [b.setVisible(index == 0) for b in self.form_buttons])
        buttons.addStretch(1)
        leave = QPushButton("Quit app")
        leave.clicked.connect(self.quit_requested.emit)
        buttons.addWidget(leave)

        layout = QVBoxLayout(self)
        layout.addWidget(tabs, 1)
        layout.addWidget(self.status)
        layout.addLayout(buttons)

    def _build_form(self) -> QWidget:
        body = QWidget()
        body.setObjectName("form")
        form = QFormLayout(body)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(16)
        defaults = Settings()
        for title, rows in SECTIONS:
            heading = QLabel(title)
            heading.setProperty("heading", True)
            form.addRow(heading)
            for name, label in rows:
                editor = self._editor(name, getattr(defaults, name))
                self.editors[name] = editor
                form.addRow(label, editor)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        return scroll

    def _editor(self, name: str, default) -> QWidget:
        if name in CHOICES:
            editor = QComboBox()
            editor.addItems(CHOICES[name])
        elif isinstance(default, bool):
            editor = QCheckBox()
        elif isinstance(default, int):
            editor = QSpinBox()
            editor.setRange(*(int(v) for v in RANGES[name]))
        elif isinstance(default, float):
            editor = QDoubleSpinBox()
            editor.setDecimals(3)
            editor.setSingleStep(0.05)
            editor.setRange(*RANGES[name])
        else:
            editor = QLineEdit()
            if name == "api_key":
                editor.setEchoMode(QLineEdit.Password)
                editor.setPlaceholderText("Paste your Gemini API key")
        if isinstance(editor, QAbstractSpinBox):
            editor.setButtonSymbols(QAbstractSpinBox.NoButtons)
        return editor

    def refresh(self) -> None:
        for name, editor in self.editors.items():
            value = getattr(self._settings, name)
            if isinstance(editor, QComboBox):
                editor.setCurrentText(value)
            elif isinstance(editor, QCheckBox):
                editor.setChecked(value)
            elif isinstance(editor, (QSpinBox, QDoubleSpinBox)):
                editor.setValue(value)
            else:
                editor.setText(value)

    def values(self) -> dict:
        result = {}
        for name, editor in self.editors.items():
            if isinstance(editor, QComboBox):
                result[name] = editor.currentText()
            elif isinstance(editor, QCheckBox):
                result[name] = editor.isChecked()
            elif isinstance(editor, (QSpinBox, QDoubleSpinBox)):
                result[name] = editor.value()
            else:
                result[name] = editor.text()
        return result

    def open(self, message: str = "") -> None:
        if not self.isVisible():
            self.reload()
            self.connectors.refresh()
            self.briefs.refresh()
            self.profile.refresh()
            self.telegram.refresh()
        if message:
            self.status.setText(message)
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(self.width(), min(self.height(), area.height() - 120))
        self.move(area.center().x() - self.width() // 2, area.center().y() - self.height() // 2)
        self.show()
        exclude_from_capture(self)
        self.raise_()
        self.activateWindow()

    def save(self) -> None:
        self._settings.apply(self.values())
        try:
            path = config.config_path()
            backup = self._broken_backup(path)
            config.save_settings(self._settings)
        except OSError as exc:
            self.status.setText(f"Could not save: {exc}")
            return
        self.refresh()
        self.status.setText(f"Saved to {path}" + (f". The unreadable old file was kept as {backup.name}" if backup else ""))
        self.saved.emit()

    @staticmethod
    def _broken_backup(path):
        if not path.exists() or not config.reload_settings(Settings()):
            return None
        backup = path.with_name("config.broken.json")
        backup.write_bytes(path.read_bytes())
        return backup

    def reload(self) -> None:
        problem = config.reload_settings(self._settings)
        self.refresh()
        self.status.setText(problem or f"File: {config.config_path()}")
        if not problem:
            self.saved.emit()

    def reset(self) -> None:
        try:
            config.reset_settings(self._settings)
        except OSError as exc:
            self.status.setText(f"Could not save: {exc}")
            return
        self.refresh()
        self.status.setText("Defaults restored. Your API key was kept.")
        self.saved.emit()

    def open_file(self) -> None:
        path = config.config_path()
        if not path.exists():
            config.save_settings(self._settings)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.status.setText(f"Open this file in a text editor: {path}")
        else:
            self.status.setText("After editing and saving the file, press Reload.")

    def append_log(self, message: str, kind: str = "info") -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        color = LOG_COLORS.get(kind, LOG_COLORS["info"])
        prefix = {"command": "$ ", "heard": "You: ", "said": "Model: "}.get(kind, "")
        body = html.escape(prefix + message).replace("\n", "<br>")
        self.log.appendHtml(f'<span style="color:#66635f">{stamp}</span>&nbsp;&nbsp;<span style="color:{color}">{body}</span>')

    def protected_regions(self) -> list[tuple[float, float, float, float]]:
        screen = self.screen()
        if screen is None or not self.isVisible() or self.isMinimized():
            return []
        area, frame = screen.geometry(), self.frameGeometry()
        sx, sy = 1000.0 / max(1, area.width()), 1000.0 / max(1, area.height())
        return [((frame.left() - area.left()) * sx, (frame.top() - area.top()) * sy,
                 (frame.right() - area.left()) * sx, (frame.bottom() - area.top()) * sy)]

    def has_focus(self) -> bool:
        return self._focused

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.ActivationChange:
            self._focused = self.isActiveWindow()
        super().changeEvent(event)
