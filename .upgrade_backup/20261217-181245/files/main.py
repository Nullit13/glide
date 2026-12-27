from __future__ import annotations

import logging
import signal
import sys

if sys.version_info < (3, 11):
    sys.stderr.write("ScreenPilot needs Python 3.11 or newer.\n")
    raise SystemExit(1)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from config import APP_NAME, LOG_FILE, USER_DIR, load_settings
from consent import ConsentGate
from gemini_agent import ScreenAgent
from hotkeys import KillSwitch
from input_sources import TextPromptSource
from overlay_ui import OverlayBar
from screen_controller import ScreenController
from task_runner import TaskRunner
from theme import stylesheet


def configure_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        USER_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(LOG_FILE, encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def main() -> int:
    configure_logging()
    settings = load_settings()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(stylesheet())

    gate = ConsentGate()
    controller = ScreenController(settings, gate)
    agent = ScreenAgent(settings, controller, gate)
    overlay = OverlayBar(settings, gate)
    runner = TaskRunner(agent, overlay.callbacks)
    source = TextPromptSource()

    overlay.attach_prompt_source(source)
    controller.protected_regions = overlay.protected_regions
    controller.focus_blocked = overlay.has_focus

    def handle_prompt(text: str) -> None:
        if runner.running:
            return
        if not settings.has_key:
            overlay.report_error("GEMINI_API_KEY is missing. Copy .env.example to .env, add your key and restart.")
            return
        if not overlay.ensure_permission():
            overlay.append_log("Screen view was not allowed, so the task was not started.", "warn")
            return
        overlay.begin_task(text)
        if not runner.start(text):
            overlay.set_running(False)

    def handle_viewing_changed(granted: bool) -> None:
        if not granted and runner.running:
            runner.stop()

    def trigger_kill() -> None:
        runner.stop()
        overlay.bridge.killed.emit()

    def shutdown() -> None:
        runner.stop()
        kill_switch.stop()
        runner.join(1.5)
        app.quit()

    kill_switch = KillSwitch(settings.kill_key, lambda: runner.running, controller.is_injecting, trigger_kill)

    source.submitted.connect(handle_prompt)
    overlay.stop_requested.connect(runner.stop)
    overlay.viewing_changed.connect(handle_viewing_changed)
    overlay.quit_requested.connect(shutdown)
    app.aboutToQuit.connect(runner.stop)

    signal.signal(signal.SIGINT, lambda *_: shutdown())
    heartbeat = QTimer()
    heartbeat.start(250)
    heartbeat.timeout.connect(lambda: None)

    overlay.present()

    problem = controller.warm_up()
    if problem:
        overlay.report_error(f"Screen control is unavailable: {problem}")
    problem = kill_switch.start()
    if problem:
        overlay.append_log(
            f"Global {settings.kill_key.upper()} kill switch is unavailable ({problem}). The Stop button and the mouse-to-corner failsafe still work.",
            "warn",
        )
    if not settings.has_key:
        overlay.report_error("GEMINI_API_KEY is missing. Copy .env.example to .env, add your key and restart.")
    else:
        overlay.append_log(f"Ready. Model: {settings.model}.", "info")
        overlay.append_log("Click the eye button to allow screen view, then describe a task.", "info")

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
