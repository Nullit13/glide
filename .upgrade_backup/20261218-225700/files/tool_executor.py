from __future__ import annotations

import re
import sys
import threading
import time
from dataclasses import dataclass

from actions import INPUT_ACTIONS, SCREEN_ACTIONS, WINDOW_ACTIONS, clip, describe_action
from command_runner import default_directory, run_command
from config import Settings
from consent import ConsentGate
from intent import wants_screen_control
from models import AgentCallbacks, AgentState, StopRequested
from platform_utils import find_window, focus_window, list_windows
from safety import assess, needs_confirmation
from screen_controller import ScreenController


LAUNCH_PATTERN = re.compile(r"^\s*(start|start-process|explorer|open|xdg-open|invoke-item|ii)\b|\b[a-z][a-z0-9+.-]*://|ms-settings:", re.IGNORECASE)


@dataclass
class ToolOutcome:
    result: dict
    screen_changed: bool = False
    wants_frame: bool = False


class ToolExecutor:
    def __init__(self, settings: Settings, controller: ScreenController, gate: ConsentGate) -> None:
        self._settings = settings
        self._controller = controller
        self._gate = gate
        self.screen_used = False
        self.commands_enabled = settings.allow_commands
        self.screen_task = False

    def begin_run(self, task: str = "") -> None:
        self.screen_used = False
        self.screen_task = wants_screen_control(task)
        self.commands_enabled = self._settings.allow_commands and not self.screen_task

    def execute(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        if name == "run_command":
            return self._command(args, cb, stop)
        if name == "wait":
            return self._wait(args, stop)
        if name in WINDOW_ACTIONS:
            return self._window(name, args, cb, stop)
        if name in SCREEN_ACTIONS:
            return self._screen(name, args, cb, stop)
        return ToolOutcome({"status": "error", "detail": f"Unknown action '{name}'."})

    def _wait(self, args: dict, stop: threading.Event) -> ToolOutcome:
        try:
            seconds = float(args.get("seconds") or 1.0)
        except (TypeError, ValueError):
            seconds = 1.0
        seconds = max(0.2, min(10.0, seconds))
        if stop.wait(seconds):
            raise StopRequested()
        return ToolOutcome({"status": "ok", "detail": f"Waited {seconds:g}s."}, screen_changed=self.screen_used)

    def _window(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        if not self._settings.allow_control:
            return ToolOutcome({"status": "error", "detail": "Mouse and keyboard control is disabled in settings."})
        if sys.platform != "win32":
            return ToolOutcome(
                {"status": "error", "detail": "Window tools are available on Windows only. Use wait and take_screenshot instead."}
            )
        cb.on_state(AgentState.RUNNING)
        summary = describe_action(name, args)
        cb.on_log(summary, "action")
        if name == "list_windows":
            titles = [title for _, title in list_windows()][:30]
            cb.on_log(f"{len(titles)} windows", "metric")
            return ToolOutcome({"status": "ok", "windows": titles})
        part = str(args.get("title") or "").strip()
        if not part:
            return ToolOutcome({"status": "error", "detail": "'title' is required."})
        if name == "wait_for_window":
            return self._wait_for_window(part, args, cb, stop)
        match = find_window(part)
        if match is None:
            titles = [title for _, title in list_windows()][:20]
            return ToolOutcome({"status": "error", "detail": f"No open window has '{part}' in its title.", "windows": titles})
        focused = focus_window(match[0], bool(args.get("maximize")))
        status = "ok" if focused else "error"
        detail = f"'{match[1]}' is in front." if focused else f"Windows did not bring '{match[1]}' to the front. Click its taskbar icon, or press alt+tab."
        cb.on_log(detail, "metric" if focused else "warn")
        screen = self._gate.granted and self.screen_used
        return ToolOutcome({"status": status, "detail": detail}, screen_changed=focused and screen)

    def _wait_for_window(self, part: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        try:
            timeout = max(1.0, min(60.0, float(args.get("timeout_seconds") or 15)))
        except (TypeError, ValueError):
            timeout = 15.0
        started = time.monotonic()
        while True:
            match = find_window(part)
            if match is not None:
                if stop.wait(0.9):
                    raise StopRequested()
                waited = round(time.monotonic() - started, 1)
                cb.on_log(f"'{match[1]}' appeared after {waited}s", "metric")
                return ToolOutcome({"status": "ok", "detail": f"'{match[1]}' is open and ready.", "waited_seconds": waited})
            if time.monotonic() - started > timeout:
                titles = [title for _, title in list_windows()][:20]
                cb.on_log(f"No window matching '{part}' appeared", "warn")
                return ToolOutcome(
                    {"status": "timeout", "detail": f"No window with '{part}' in its title appeared within {timeout:g} seconds.", "windows": titles}
                )
            if stop.wait(0.25):
                raise StopRequested()

    def _approved(self, summary: str, reason: str, mode: str, name: str, risk, cb: AgentCallbacks, stop: threading.Event) -> bool:
        if not needs_confirmation(mode, name, risk):
            return True
        cb.on_state(AgentState.AWAITING)
        cb.on_log(f"Approval needed: {summary}", "warn")
        approved = cb.confirm(summary, reason or "Your settings ask for approval before this action.", stop)
        if stop.is_set():
            raise StopRequested()
        if not approved:
            cb.on_log(f"Declined: {summary}", "warn")
        return approved

    def _command(self, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        settings = self._settings
        if not settings.allow_commands:
            return ToolOutcome({"status": "error", "detail": "Command execution is disabled in settings."})
        if not self.commands_enabled:
            return ToolOutcome(
                {
                    "status": "blocked",
                    "detail": "The user asked you to use the mouse and keyboard, so run_command is not available for this task. Do it on screen. focus_window, wait_for_window and list_windows are available.",
                }
            )
        command = str(args.get("command") or "").strip()
        if not command:
            return ToolOutcome({"status": "error", "detail": "The command is empty."})
        directory = str(args.get("working_directory") or "").strip() or default_directory(settings)
        risk = assess("run_command", args, directory)
        summary = describe_action("run_command", args)
        if risk.blocked:
            cb.on_log(f"Blocked: {summary} ({risk.reason})", "error")
            return ToolOutcome(
                {
                    "status": "blocked",
                    "detail": f"{risk.reason} The command was not run. Choose a safer approach or call done.",
                }
            )
        if not self._approved(command, risk.reason, settings.command_confirmation, "run_command", risk, cb, stop):
            return ToolOutcome(
                {
                    "status": "denied",
                    "detail": "The user declined this command. Do not retry it. Choose another approach or call done.",
                }
            )
        cb.on_state(AgentState.RUNNING)
        cb.on_log(command, "command")
        result = run_command(
            command,
            settings,
            stop,
            working_directory=args.get("working_directory") or None,
            timeout_seconds=args.get("timeout_seconds"),
        )
        cb.on_log(self._summarize(result), "info" if result.get("status") == "ok" else "warn")
        if result.get("status") == "ok" and settings.allow_control and LAUNCH_PATTERN.search(command):
            result["note"] = "Launching is asynchronous. Call wait_for_window with part of the window title before you click or type in that app."
        return ToolOutcome(result)

    @staticmethod
    def _summarize(result: dict) -> str:
        status = result.get("status")
        if status in {"ok", "failed", "timeout"}:
            head = f"exit {result.get('exit_code')} in {result.get('duration_seconds')}s"
            if status == "timeout":
                head = f"timed out after {result.get('duration_seconds')}s"
            body = result.get("stdout") or result.get("stderr") or ""
            first = clip(body.splitlines()[0], 140) if body else ""
            return f"{head}  {first}".rstrip()
        return clip(result.get("detail", "Command failed."), 160)

    def _ensure_screen(self, cb: AgentCallbacks, stop: threading.Event) -> dict | None:
        if self._gate.granted:
            return None
        cb.on_state(AgentState.AWAITING)
        allowed = cb.request_screen_access(stop)
        if stop.is_set():
            raise StopRequested()
        if not allowed or not self._gate.granted:
            cb.on_log("Screen view was not allowed.", "warn")
            return {
                "status": "denied",
                "detail": "The user did not allow screen viewing. Continue with run_command only, or call done.",
            }
        return None

    def _screen(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        if name in INPUT_ACTIONS and not self._settings.allow_control:
            return ToolOutcome({"status": "error", "detail": "Mouse and keyboard control is disabled in settings."})
        denied = self._ensure_screen(cb, stop)
        if denied is not None:
            return ToolOutcome(denied)
        if name == "take_screenshot":
            cb.on_state(AgentState.WATCHING)
            self.screen_used = True
            return ToolOutcome({"status": "ok", "detail": "The current screen is attached."}, wants_frame=True)
        risk = assess(name, args)
        summary = describe_action(name, args)
        if not self._approved(summary, risk.reason, self._settings.screen_confirmation, name, risk, cb, stop):
            return ToolOutcome(
                {
                    "status": "denied",
                    "detail": "The user declined this action. Do not retry it. Choose another approach or call done.",
                }
            )
        cb.on_state(AgentState.ACTING)
        cb.on_log(summary, "action")
        self._controller.pointer_hook = cb.on_pointer
        self.screen_used = True
        result = self._controller.perform(name, args, stop)
        detail = str(result.get("detail", ""))
        if result.get("status") == "ok":
            cb.on_log(detail, "metric")
        else:
            cb.on_log(detail, "warn")
        return ToolOutcome(result, screen_changed=result.get("status") == "ok")
