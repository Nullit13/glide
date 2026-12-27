from __future__ import annotations

import threading
from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class AgentState(str, Enum):
    IDLE = "idle"
    PAUSED = "paused"
    WATCHING = "watching"
    THINKING = "thinking"
    ACTING = "acting"
    AWAITING = "awaiting"
    ERROR = "error"


class StopRequested(Exception):
    pass


class FailSafeTriggered(StopRequested):
    pass


class ScreenViewDenied(PermissionError):
    pass


class ActionRefused(Exception):
    pass


class AgentError(Exception):
    pass


@dataclass(frozen=True)
class Risk:
    risky: bool
    reason: str = ""


@dataclass
class AgentResult:
    success: bool
    message: str
    steps: int = 0
    stopped: bool = False


class AgentCallbacks(Protocol):
    def on_state(self, state: AgentState) -> None: ...

    def on_log(self, message: str, kind: str = "info") -> None: ...

    def on_pointer(self, nx: float, ny: float) -> None: ...

    def confirm(self, summary: str, reason: str, cancel: threading.Event) -> bool: ...

    def on_finished(self, result: AgentResult) -> None: ...
