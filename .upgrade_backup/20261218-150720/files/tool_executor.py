from __future__ import annotations

import threading
from dataclasses import dataclass

from actions import INPUT_ACTIONS, SCREEN_ACTIONS, clip, describe_action
from command_runner import default_directory, run_command
from config import Settings
from consent import ConsentGate
from models import AgentCallbacks, AgentState, StopRequested
from safety import assess, needs_confirmation
from screen_controller import ScreenController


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

    def begin_run(self) -> None:
        self.screen_used = False

    def execute(self, name: str, args: dict, cb: AgentCallbacks, stop: threading.Event) -> ToolOutcome:
        if name == "run_command":
            return self._command(args, cb, stop)
        if name == "wait":
            return self._wait(args, stop)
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
        return ToolOutcome(result, screen_changed=result.get("status") == "ok")
