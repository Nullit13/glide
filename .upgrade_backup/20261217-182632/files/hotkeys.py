from __future__ import annotations

from typing import Callable


class KillSwitch:
    def __init__(
        self,
        key_name: str,
        is_armed: Callable[[], bool],
        is_self_input: Callable[[], bool],
        on_trigger: Callable[[], None],
    ) -> None:
        self._key_name = key_name
        self._is_armed = is_armed
        self._is_self_input = is_self_input
        self._on_trigger = on_trigger
        self._listener = None
        self._target = None

    def start(self) -> str | None:
        try:
            from pynput import keyboard

            self._target = self._resolve(keyboard, self._key_name)
            if self._target is None:
                return f"Unsupported KILL_KEY '{self._key_name}'."
            self._listener = keyboard.Listener(on_press=self._on_press)
            self._listener.daemon = True
            self._listener.start()
        except Exception as exc:
            self._listener = None
            return f"{type(exc).__name__}: {exc}"
        return None

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

    @staticmethod
    def _resolve(keyboard, name: str):
        special = getattr(keyboard.Key, name, None)
        if special is not None:
            return special
        if len(name) == 1:
            return keyboard.KeyCode.from_char(name)
        return None

    def _on_press(self, key) -> None:
        if key != self._target:
            return
        if not self._is_armed():
            return
        if self._is_self_input():
            return
        self._on_trigger()
