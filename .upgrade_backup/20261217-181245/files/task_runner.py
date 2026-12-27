from __future__ import annotations

import logging
import threading

from gemini_agent import ScreenAgent
from models import (
    AgentCallbacks,
    AgentError,
    AgentResult,
    FailSafeTriggered,
    ScreenViewDenied,
    StopRequested,
)

log = logging.getLogger("screenpilot")


class TaskRunner:
    def __init__(self, agent: ScreenAgent, callbacks: AgentCallbacks) -> None:
        self._agent = agent
        self._callbacks = callbacks
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self, task: str) -> bool:
        with self._lock:
            if self.running:
                return False
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(task, self._stop), name="agent", daemon=True)
            self._thread.start()
            return True

    def stop(self) -> None:
        self._stop.set()

    def join(self, timeout: float = 2.0) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)

    def _run(self, task: str, stop: threading.Event) -> None:
        try:
            result = self._agent.run(task, self._callbacks, stop)
        except FailSafeTriggered:
            result = AgentResult(False, "Failsafe triggered: the mouse reached a screen corner.", 0, stopped=True)
        except ScreenViewDenied:
            result = AgentResult(False, "Screen viewing was turned off, so the task was halted.", 0, stopped=True)
        except StopRequested:
            result = AgentResult(False, "Stopped.", 0, stopped=True)
        except AgentError as exc:
            result = AgentResult(False, str(exc), 0)
        except Exception as exc:
            log.exception("Unexpected agent failure")
            result = AgentResult(False, f"Unexpected error: {type(exc).__name__}: {exc}", 0)
        try:
            self._callbacks.on_finished(result)
        except Exception:
            log.exception("on_finished callback failed")
