from __future__ import annotations

import logging
import signal
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from screenpilot import APP_NAME, config
from screenpilot.agent.live import LiveAgent
from screenpilot.agent.session import OpenMicSession
from screenpilot.desktop.hotkeys import KillSwitch
from screenpilot.desktop.screen import ScreenController
from screenpilot.drawing.canvas import AnnotationCanvas
from screenpilot.security.consent import ConsentGate
from screenpilot.ui.pill import Pill
from screenpilot.ui.settings_window import SettingsWindow
from screenpilot.ui.theme import stylesheet

log = logging.getLogger("screenpilot")

NO_KEY = "Add your Gemini API key, then press Save."


def configure_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        config.USER_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(config.log_path(), encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)


class Application:
    """Creates the parts and connects them."""

    def __init__(self, settings: config.Settings) -> None:
        self.settings = settings
        self.gate = ConsentGate()
        self.controller = ScreenController(settings, self.gate)
        self.agent = LiveAgent(settings, self.controller, self.gate)
        self.pill = Pill(settings, self.gate)
        self.window = SettingsWindow(settings)
        self.session = OpenMicSession(self.agent, settings, self.pill.callbacks)
        self.canvas = AnnotationCanvas(settings, lambda text: self.session.send_event(text))
        self.agent.executor.canvas = self.canvas
        self.controller.annotation_source = self.canvas.snapshot
        self.controller.protected_regions = lambda: (
            self.pill.protected_regions() + self.window.protected_regions() + self.canvas.protected_regions()
        )
        self.controller.focus_blocked = lambda: self.pill.has_focus() or self.window.has_focus()
        self.kill_switch: KillSwitch | None = None
        self.kill_key = ""

        self.pill.mic_clicked.connect(self.toggle_session)
        self.pill.settings_clicked.connect(lambda: self.window.open())
        self.pill.stop_requested.connect(self.session.cancel_actions)
        self.pill.clear_drawings.connect(self.canvas.clear_async)
        self.pill.quit_requested.connect(self.shutdown)
        self.window.quit_requested.connect(self.shutdown)
        self.window.saved.connect(self.start_kill_switch)
        self.pill.bridge.log.connect(self.record)
        self.pill.bridge.session.connect(self.record_session)

    def record(self, message: str, kind: str = "info") -> None:
        self.window.append_log(message, kind)
        level = {"warn": logging.WARNING, "error": logging.ERROR}.get(kind)
        if level:
            log.log(level, message)

    def record_session(self, active: bool, message: str) -> None:
        if message:
            self.record(message, "warn" if "unavailable" in message or "failed" in message.lower() else "info")

    def toggle_session(self) -> None:
        if self.session.active:
            self.session.stop()
            return
        problem = config.reload_settings(self.settings)
        if problem:
            self.record(problem, "error")
            self.window.open(problem)
            return
        if not self.settings.has_key:
            self.window.open(NO_KEY)
            return
        self.start_kill_switch()
        self.session.start()

    def start_kill_switch(self) -> None:
        if self.kill_switch is not None and self.kill_key == self.settings.kill_key:
            return
        if self.kill_switch is not None:
            self.kill_switch.stop()
        self.kill_key = self.settings.kill_key
        self.kill_switch = KillSwitch(self.kill_key, lambda: self.session.busy, self.controller.is_injecting, self.kill)
        problem = self.kill_switch.start()
        if problem:
            self.record(
                f"The global {self.kill_key.upper()} stop key is unavailable ({problem}). "
                "The stop button and the mouse-to-corner failsafe still work.",
                "warn",
            )

    def kill(self) -> None:
        self.session.cancel_actions()
        self.canvas.clear_async()
        self.pill.bridge.killed.emit()

    def start(self) -> None:
        self.pill.present()
        self.start_kill_switch()
        problem = self.controller.warm_up()
        if problem:
            self.record(f"Screen control is unavailable: {problem}", "error")
            self.pill.show_notice("Screen control is unavailable")
        problem = config.reload_settings(self.settings)
        if problem:
            self.record(problem, "error")
            self.window.open(problem)
        elif not self.settings.has_key:
            self.window.open(NO_KEY)

    def shutdown(self) -> None:
        if self.kill_switch is not None:
            self.kill_switch.stop()
        self.session.stop()
        self.session.join(2.0)
        self.canvas.close()
        QApplication.quit()


def main() -> int:
    configure_logging()
    settings = config.load_settings()

    qt = QApplication(sys.argv)
    qt.setApplicationName(APP_NAME)
    qt.setQuitOnLastWindowClosed(False)
    qt.setStyleSheet(stylesheet())

    application = Application(settings)
    qt.aboutToQuit.connect(application.session.stop)
    signal.signal(signal.SIGINT, lambda *_: application.shutdown())
    heartbeat = QTimer()
    heartbeat.start(250)
    heartbeat.timeout.connect(lambda: None)

    application.start()
    return qt.exec()
