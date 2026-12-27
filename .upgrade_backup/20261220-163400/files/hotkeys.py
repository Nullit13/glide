from __future__ import annotations

import re
import sys
import threading
from typing import Callable

_NAMED_KEYS = {
    "esc": 0x1B,
    "escape": 0x1B,
    "pause": 0x13,
    "scroll_lock": 0x91,
    "print_screen": 0x2C,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "rctrl": 0xA3,
    "lctrl": 0xA2,
    "ctrl": 0x11,
    "ralt": 0xA5,
    "lalt": 0xA4,
    "alt": 0x12,
    "rshift": 0xA1,
    "lshift": 0xA0,
    "capslock": 0x14,
    "space": 0x20,
    "tab": 0x09,
}


def virtual_key(name: str) -> int | None:
    key = name.strip().lower()
    if key in _NAMED_KEYS:
        return _NAMED_KEYS[key]
    match = re.fullmatch(r"f(\d{1,2})", key)
    if match and 1 <= int(match.group(1)) <= 24:
        return 0x6F + int(match.group(1))
    if len(key) == 1 and key.isalnum():
        return ord(key.upper())
    return None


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
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> str | None:
        if sys.platform == "win32":
            return self._start_polling()
        return self._start_listener()

    def stop(self) -> None:
        self._halt.set()
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

    def _fire(self) -> None:
        if not self._is_armed():
            return
        if self._is_self_input():
            return
        self._on_trigger()

    def _start_polling(self) -> str | None:
        code = virtual_key(self._key_name)
        if code is None:
            return f"Unsupported KILL_KEY '{self._key_name}'."
        try:
            import ctypes

            user32 = ctypes.windll.user32
            user32.GetAsyncKeyState(code)
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        self._thread = threading.Thread(target=self._poll, args=(user32, code), name="kill-switch", daemon=True)
        self._thread.start()
        return None

    def _poll(self, user32, code: int) -> None:
        down = False
        while not self._halt.is_set():
            pressed = bool(user32.GetAsyncKeyState(code) & 0x8000)
            if pressed and not down:
                self._fire()
            down = pressed
            self._halt.wait(0.025)

    def _start_listener(self) -> str | None:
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
            return f"{type(exc).__name__}: {exc}. Try: pip install -U six pynput"
        return None

    @staticmethod
    def _resolve(keyboard, name: str):
        special = getattr(keyboard.Key, name, None)
        if special is not None:
            return special
        if len(name) == 1:
            return keyboard.KeyCode.from_char(name)
        return None

    def _on_press(self, key) -> None:
        if key == self._target:
            self._fire()


_PYNPUT_NAMES = {
    "rctrl": "ctrl_r",
    "lctrl": "ctrl_l",
    "ralt": "alt_r",
    "lalt": "alt_l",
    "rshift": "shift_r",
    "lshift": "shift_l",
    "capslock": "caps_lock",
}


class HoldKey:
    def __init__(self, key_name: str, on_down: Callable[[], None], on_up: Callable[[], None]) -> None:
        self._key_name = key_name
        self._on_down = on_down
        self._on_up = on_up
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None
        self._listener = None

    def start(self) -> str | None:
        if sys.platform == "win32":
            code = virtual_key(self._key_name)
            if code is None:
                return f"Unsupported VOICE_KEY '{self._key_name}'."
            try:
                import ctypes

                user32 = ctypes.windll.user32
                user32.GetAsyncKeyState(code)
            except Exception as exc:
                return f"{type(exc).__name__}: {exc}"
            self._thread = threading.Thread(target=self._poll, args=(user32, code), name="voice-key", daemon=True)
            self._thread.start()
            return None
        return self._start_listener()

    def stop(self) -> None:
        self._halt.set()
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

    def _poll(self, user32, code: int) -> None:
        down = False
        while not self._halt.is_set():
            pressed = bool(user32.GetAsyncKeyState(code) & 0x8000)
            if pressed and not down:
                self._on_down()
            elif down and not pressed:
                self._on_up()
            down = pressed
            self._halt.wait(0.015)

    def _start_listener(self) -> str | None:
        try:
            from pynput import keyboard

            name = _PYNPUT_NAMES.get(self._key_name, self._key_name)
            target = getattr(keyboard.Key, name, None)
            if target is None and len(name) == 1:
                target = keyboard.KeyCode.from_char(name)
            if target is None:
                return f"Unsupported VOICE_KEY '{self._key_name}'."
            self._listener = keyboard.Listener(
                on_press=lambda key: self._on_down() if key == target else None,
                on_release=lambda key: self._on_up() if key == target else None,
            )
            self._listener.daemon = True
            self._listener.start()
        except Exception as exc:
            self._listener = None
            return f"{type(exc).__name__}: {exc}"
        return None
