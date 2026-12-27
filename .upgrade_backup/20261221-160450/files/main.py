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
from live_agent import LiveAgent
from hotkeys import KillSwitch
from input_sources import TextPromptSource
from overlay_ui import OverlayBar
from screen_controller import ScreenController
from task_runner import TaskRunner
from theme import stylesheet
from open_session import OpenMicSession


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
    agents = {
        "screenshot": ScreenAgent(settings, controller, gate),
        "live": LiveAgent(settings, controller, gate),
    }
    overlay = OverlayBar(settings, gate)
    runner = TaskRunner(agents, settings, overlay.callbacks)
    source = TextPromptSource()
    session = OpenMicSession(agents["live"], settings, overlay.callbacks)

    overlay.attach_prompt_source(source)
    overlay.set_input_mode(settings.input_mode)
    controller.protected_regions = overlay.protected_regions
    controller.focus_blocked = overlay.has_focus

    def handle_prompt(text: str) -> None:
        if runner.running:
            return
        if not settings.has_key:
            overlay.report_error("GEMINI_API_KEY is missing. Copy .env.example to .env, add your key and restart.")
            return
        overlay.begin_task(text)
        if not runner.start(text):
            overlay.set_running(False)

    def toggle_session() -> None:
        if session.active:
            session.stop()
            return
        if runner.running:
            overlay.voice_message("A text task is running. Press Esc to stop it first.")
            return
        if not settings.has_key:
            overlay.voice_message("GEMINI_API_KEY is missing. Add it to .env and restart.")
            return
        session.start()

    def handle_mode_change(mode: str) -> None:
        if mode != "audio" and session.active:
            session.stop()

    def handle_stop() -> None:
        if session.active:
            session.cancel_actions()
        else:
            runner.stop()

    def trigger_kill() -> None:
        runner.stop()
        session.cancel_actions()
        overlay.bridge.killed.emit()

    def shutdown() -> None:
        runner.stop()
        kill_switch.stop()
        session.stop()
        session.join(2.0)
        runner.join(1.5)
        app.quit()

    kill_switch = KillSwitch(settings.kill_key, lambda: runner.running or session.busy, controller.is_injecting, trigger_kill)

    source.submitted.connect(handle_prompt)
    overlay.mic_clicked.connect(toggle_session)
    overlay.mode_changed.connect(handle_mode_change)
    overlay.stop_requested.connect(handle_stop)
    overlay.quit_requested.connect(shutdown)
    app.aboutToQuit.connect(runner.stop)
    app.aboutToQuit.connect(session.stop)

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
        model = settings.live_model if settings.agent_mode == "live" else settings.model
        overlay.append_log(f"Ready. Mode: {settings.agent_mode}. Model: {model}.", "info")
        if settings.auto_approve:
            overlay.append_log("Auto-approve is ON: actions run without asking. Catastrophic commands stay blocked.", "warn")
        overlay.append_log("Commands run without the screen. Screen access is requested only when it is needed.", "info")
        if settings.input_mode == "audio":
            overlay.append_log(f"Voice mode: click the orb to open the mic, then just talk. Speed: {settings.action_speed}.", "info")

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
