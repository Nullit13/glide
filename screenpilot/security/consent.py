from __future__ import annotations

import threading
from typing import Callable

from screenpilot.models import ScreenViewDenied


class ConsentGate:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._granted = False
        self._consented = False
        self._listeners: list[Callable[[bool], None]] = []

    @property
    def granted(self) -> bool:
        return self._granted

    @property
    def consented(self) -> bool:
        return self._consented

    def subscribe(self, listener: Callable[[bool], None]) -> None:
        self._listeners.append(listener)

    def grant(self) -> None:
        with self._lock:
            self._consented = True
            self._granted = True
        self._notify()

    def pause(self) -> None:
        with self._lock:
            self._granted = False
        self._notify()

    def resume(self) -> None:
        with self._lock:
            self._granted = self._consented
        self._notify()

    def revoke(self) -> None:
        with self._lock:
            self._consented = False
            self._granted = False
        self._notify()

    def require(self) -> None:
        if not self._granted:
            raise ScreenViewDenied("Screen viewing is turned off.")

    def _notify(self) -> None:
        state = self._granted
        for listener in list(self._listeners):
            listener(state)
