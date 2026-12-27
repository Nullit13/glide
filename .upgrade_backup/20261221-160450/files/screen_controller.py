from __future__ import annotations

import math
import random
import re
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from typing import Callable

import mss
from PIL import Image, ImageDraw, ImageFont

from actions import COORD_MAX, TOOL_NAMES, normalize_keys
from config import Settings
from consent import ConsentGate
from models import ActionRefused, FailSafeTriggered, StopRequested
from platform_utils import TASKBAR_CLASSES, window_at

THUMB_SIZE = (32, 32)

TASKBAR_WORDS = re.compile(
    r"task ?bar|start|tray|clock|notification|system|quick settings|action center|widgets|search|show desktop|volume|wi-?fi|network|battery|language|dock|menu bar",
    re.IGNORECASE,
)

if sys.platform == "win32":
    SCROLL_UNIT = 120
elif sys.platform == "darwin":
    SCROLL_UNIT = 3
else:
    SCROLL_UNIT = 1


@dataclass(frozen=True)
class Frame:
    jpeg: bytes
    width: int
    height: int
    thumb: bytes
    mime: str = "image/jpeg"


def map_point(nx: float, ny: float, monitor: dict) -> tuple[int, int]:
    fx = min(max(float(nx), 0.0), COORD_MAX) / COORD_MAX
    fy = min(max(float(ny), 0.0), COORD_MAX) / COORD_MAX
    px = monitor["left"] + round(fx * (monitor["width"] - 1))
    py = monitor["top"] + round(fy * (monitor["height"] - 1))
    return px, py


def frames_similar(a: bytes, b: bytes, tolerance: float = 2.0) -> bool:
    if not a or len(a) != len(b):
        return False
    total = sum(abs(x - y) for x, y in zip(a, b))
    return total / len(a) < tolerance


def pick_monitor(monitors: list[dict], index: int) -> dict:
    physical = monitors[1:] or monitors[:1]
    if 1 <= index <= len(physical):
        return dict(physical[index - 1])
    return dict(physical[0])


def _ok(detail: str) -> dict:
    return {"status": "ok", "detail": detail}


def _error(detail: str) -> dict:
    return {"status": "error", "detail": detail}


def _number(args: dict, key: str) -> float:
    value = args.get(key)
    if value is None:
        raise ValueError(f"Missing required value '{key}'.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"'{key}' must be a number.") from exc
    if number != number:
        raise ValueError(f"'{key}' must be a number.")
    return min(max(number, 0.0), COORD_MAX)


class ScreenController:
    def __init__(self, settings: Settings, gate: ConsentGate) -> None:
        self._settings = settings
        self._gate = gate
        self._pg = None
        self._pg_lock = threading.Lock()
        self._local = threading.local()
        self._injecting = threading.Event()
        self._last_injection = 0.0
        self.marks: list[dict] = []
        self.protected_regions: Callable[[], list[tuple[float, float, float, float]]] = lambda: []
        self.focus_blocked: Callable[[], bool] = lambda: False
        self.pointer_hook: Callable[[float, float], None] = lambda nx, ny: None

    @property
    def _fast(self) -> bool:
        return self._settings.action_speed == "fast"

    def warm_up(self) -> str | None:
        try:
            self._pyautogui()
            if len(self._sct().monitors) < 2:
                return "No display was found."
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        return None

    def _sct(self):
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = mss.mss()
            self._local.sct = sct
        return sct

    def is_injecting(self, grace: float = 0.35) -> bool:
        return self._injecting.is_set() or (time.monotonic() - self._last_injection) < grace

    def monitor(self) -> dict:
        return pick_monitor(self._sct().monitors, self._settings.screen_index)

    def _grab_image(self) -> tuple[Image.Image, dict]:
        self._gate.require()
        sct = self._sct()
        monitor = pick_monitor(sct.monitors, self._settings.screen_index)
        raw = sct.grab(monitor)
        self._gate.require()
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX"), monitor

    @staticmethod
    def _thumbnail(image: Image.Image) -> bytes:
        return image.convert("L").resize(THUMB_SIZE, Image.BILINEAR, reducing_gap=2.0).tobytes()

    def _wants_grid(self, live: bool) -> bool:
        mode = self._settings.grid_overlay
        return mode == "on" or (mode == "auto" and live)

    @staticmethod
    def _draw_grid(image: Image.Image) -> None:
        width, height = image.size
        size = max(11, width // 100)
        try:
            font = ImageFont.load_default(size=size)
        except TypeError:
            font = ImageFont.load_default()
        draw = ImageDraw.Draw(image, "RGBA")
        line = (0, 190, 255, 85)
        for i in range(1, 10):
            x = round(width * i / 10)
            y = round(height * i / 10)
            draw.line((x, 0, x, height), fill=line, width=1)
            draw.line((0, y, width, y), fill=line, width=1)
            label = str(i * 100)
            box = draw.textbbox((0, 0), label, font=font)
            tw, th = box[2] - box[0], box[3] - box[1]
            spots = ((x + 3, 2), (x + 3, height - th - 6), (2, y + 2), (width - tw - 6, y + 2))
            for px, py in spots:
                draw.rectangle((px - 2, py - 1, px + tw + 2, py + th + 3), fill=(8, 20, 30, 170))
                draw.text((px, py), label, fill=(120, 225, 255, 255), font=font)

    def pixel_to_norm(self, px: int, py: int) -> tuple[float, float]:
        monitor = self.monitor()
        nx = (px - monitor["left"]) / max(1, monitor["width"] - 1) * COORD_MAX
        ny = (py - monitor["top"]) / max(1, monitor["height"] - 1) * COORD_MAX
        return min(max(nx, 0.0), COORD_MAX), min(max(ny, 0.0), COORD_MAX)

    def pixel_to_fraction(self, px: int, py: int) -> tuple[float, float]:
        monitor = self.monitor()
        return (px - monitor["left"]) / max(1, monitor["width"]), (py - monitor["top"]) / max(1, monitor["height"])

    def _draw_marks(self, image: Image.Image) -> None:
        if not self.marks:
            return
        width, height = image.size
        size = max(11, width // 100)
        try:
            font = ImageFont.load_default(size=size)
        except TypeError:
            font = ImageFont.load_default()
        draw = ImageDraw.Draw(image, "RGBA")
        for mark in self.marks:
            x0, y0, x1, y1 = mark["box"]
            box = (x0 * width, y0 * height, x1 * width, y1 * height)
            draw.rectangle(box, outline=(255, 196, 0, 235), width=2)
            label = str(mark["id"])
            extent = draw.textbbox((0, 0), label, font=font)
            tw, th = extent[2] - extent[0], extent[3] - extent[1]
            left, top = box[0], max(0, box[1] - th - 5)
            draw.rectangle((left, top, left + tw + 6, top + th + 5), fill=(255, 196, 0, 235))
            draw.text((left + 3, top + 1), label, fill=(20, 20, 20, 255), font=font)

    def _make_frame(self, image: Image.Image, monitor: dict, live: bool = False) -> Frame:
        thumb = self._thumbnail(image)
        image = self._downscale(image)
        if self._wants_grid(live):
            self._draw_grid(image)
        self._draw_marks(image)
        self._mark_pointer(image, monitor)
        buffer = BytesIO()
        use_webp = (not live) and self._settings.image_format == "webp"
        if use_webp:
            image.save(buffer, format="WEBP", quality=self._settings.jpeg_quality, method=2)
            mime = "image/webp"
        else:
            image.save(buffer, format="JPEG", quality=self._settings.jpeg_quality, subsampling=2, optimize=False)
            mime = "image/jpeg"
        return Frame(buffer.getvalue(), image.width, image.height, thumb, mime)

    def capture(self, live: bool = False) -> Frame:
        image, monitor = self._grab_image()
        return self._make_frame(image, monitor, live)

    def capture_thumb(self) -> bytes:
        image, _ = self._grab_image()
        return self._thumbnail(image)

    def capture_stable(self, stop: threading.Event, live: bool = False) -> Frame:
        settings = self._settings
        fast = self._fast
        poll = 0.08 if fast else 0.12
        minimum = min(settings.settle_min_seconds, 0.1) if fast else settings.settle_min_seconds
        maximum = min(settings.settle_max_seconds, 0.8) if fast else settings.settle_max_seconds
        started = time.monotonic()
        previous = None
        latest = None
        stable = 0
        while True:
            image, monitor = self._grab_image()
            thumb = self._thumbnail(image)
            latest = (image, monitor)
            if previous is not None and frames_similar(previous, thumb, 1.2):
                stable += 1
            else:
                stable = 0
            previous = thumb
            elapsed = time.monotonic() - started
            if elapsed >= maximum:
                break
            if stable >= 2 and elapsed >= minimum:
                break
            if stop.wait(poll):
                raise StopRequested()
        return self._make_frame(latest[0], latest[1], live)

    def perform(self, name: str, args: dict, stop: threading.Event) -> dict:
        if name not in TOOL_NAMES or name == "done":
            return _error(f"Unknown action '{name}'.")
        handler = getattr(self, f"_do_{name}")
        pg = self._pyautogui()
        try:
            self._gate.require()
            with self._injection():
                return handler(pg, args, stop)
        except pg.FailSafeException as exc:
            raise FailSafeTriggered("The mouse reached a screen corner (pyautogui failsafe).") from exc
        except (ValueError, TypeError, ActionRefused) as exc:
            return _error(str(exc))

    def _pyautogui(self):
        if self._pg is None:
            with self._pg_lock:
                if self._pg is None:
                    import pyautogui

                    pyautogui.FAILSAFE = True
                    pyautogui.PAUSE = 0.0
                    self._pg = pyautogui
        return self._pg

    @contextmanager
    def _injection(self):
        self._injecting.set()
        try:
            yield
        finally:
            self._last_injection = time.monotonic()
            self._injecting.clear()

    def _downscale(self, image: Image.Image) -> Image.Image:
        longest = max(image.size)
        limit = self._settings.capture_max_dimension
        if longest <= limit:
            return image
        scale = limit / longest
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        return image.resize(size, Image.LANCZOS)

    def _mark_pointer(self, image: Image.Image, monitor: dict) -> None:
        try:
            position = self._pyautogui().position()
        except Exception:
            return
        fx = (position.x - monitor["left"]) / max(1, monitor["width"])
        fy = (position.y - monitor["top"]) / max(1, monitor["height"])
        if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
            return
        cx, cy = fx * image.width, fy * image.height
        radius = max(9, image.width // 110)
        draw = ImageDraw.Draw(image)
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=(255, 255, 255), width=4)
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=(255, 40, 70), width=2)
        draw.ellipse((cx - 2, cy - 2, cx + 2, cy + 2), fill=(255, 40, 70))

    def _guard_overlay(self, nx: float, ny: float) -> None:
        for x0, y0, x1, y1 in self.protected_regions():
            if x0 <= nx <= x1 and y0 <= ny <= y1:
                raise ActionRefused("That point is covered by the ScreenPilot control bar. Choose a point elsewhere on the screen.")

    def _point(self, args: dict, kx: str = "x", ky: str = "y") -> tuple[float, float, tuple[int, int]]:
        nx = _number(args, kx)
        ny = _number(args, ky)
        self._guard_overlay(nx, ny)
        return nx, ny, map_point(nx, ny, self.monitor())

    def _pause(self, stop: threading.Event, seconds: float) -> None:
        if stop.wait(seconds):
            raise StopRequested()

    def _glide(self, pg, px: int, py: int, stop: threading.Event) -> None:
        if stop.is_set():
            raise StopRequested()
        current = pg.position()
        distance = math.hypot(px - current.x, py - current.y)
        if self._fast:
            pg.moveTo(px, py, duration=min(0.09, 0.02 + distance / 12000.0), tween=pg.easeInOutQuad)
            self._pause(stop, 0.02)
            return
        duration = min(0.75, 0.16 + distance / 2600.0) + random.uniform(0.0, 0.12)
        pg.moveTo(px, py, duration=duration, tween=pg.easeInOutQuad)
        self._pause(stop, random.uniform(0.04, 0.12))

    def _guard_taskbar(self, args: dict, px: int, py: int) -> None:
        title, name = window_at(px, py)
        if name in TASKBAR_CLASSES and not TASKBAR_WORDS.search(str(args.get("target") or "")):
            raise ActionRefused(
                f"That point is on the Windows taskbar, not on '{args.get('target') or 'the target'}'. "
                "Nothing was clicked. Look at the frame again, read the grid labels, and correct the coordinates."
            )

    @staticmethod
    def _landed_on(px: int, py: int) -> str:
        title, name = window_at(px, py)
        if name in TASKBAR_CLASSES:
            return " The pointer is on the Windows taskbar."
        return f" The window under the pointer is '{title}'." if title else ""

    def _do_click_at(self, pg, args: dict, stop: threading.Event) -> dict:
        nx, ny, (px, py) = self._point(args)
        self._guard_taskbar(args, px, py)
        button = str(args.get("button") or "left").lower()
        if button not in {"left", "right", "middle"}:
            button = "left"
        try:
            clicks = int(args.get("clicks") or 1)
        except (TypeError, ValueError):
            clicks = 1
        clicks = max(1, min(3, clicks))
        self._glide(pg, px, py, stop)
        if clicks >= 2:
            self._pause(stop, 0.03 if self._fast else 0.12)
        pg.click(x=px, y=py, button=button, clicks=clicks, interval=0.05 if self._fast else 0.09)
        self.pointer_hook(nx / COORD_MAX, ny / COORD_MAX)
        return _ok(f"Clicked at ({nx:.0f}, {ny:.0f})." + self._landed_on(px, py))

    def _do_move_to(self, pg, args: dict, stop: threading.Event) -> dict:
        nx, ny, (px, py) = self._point(args)
        self._glide(pg, px, py, stop)
        self.pointer_hook(nx / COORD_MAX, ny / COORD_MAX)
        return _ok(f"Pointer moved to ({nx:.0f}, {ny:.0f}).")

    def _do_drag(self, pg, args: dict, stop: threading.Event) -> dict:
        sx, sy, (spx, spy) = self._point(args, "start_x", "start_y")
        ex, ey, (epx, epy) = self._point(args, "end_x", "end_y")
        self._guard_taskbar(args, spx, spy)
        self._glide(pg, spx, spy, stop)
        pg.mouseDown(button="left")
        try:
            self._pause(stop, 0.03 if self._fast else 0.08)
            pg.moveTo(epx, epy, duration=0.2 if self._fast else random.uniform(0.35, 0.7), tween=pg.easeInOutQuad)
            self._pause(stop, 0.03 if self._fast else 0.08)
        finally:
            pg.mouseUp(button="left")
        self.pointer_hook(ex / COORD_MAX, ey / COORD_MAX)
        return _ok(f"Dragged from ({sx:.0f}, {sy:.0f}) to ({ex:.0f}, {ey:.0f}).")

    def _do_type_text(self, pg, args: dict, stop: threading.Event) -> dict:
        if self.focus_blocked():
            return _error("The ScreenPilot bar currently has keyboard focus. Click the target window or field first, then type.")
        text = args.get("text")
        if not isinstance(text, str) or text == "":
            raise ValueError("'text' must be a non-empty string.")
        if len(text) > 4000:
            raise ValueError("'text' is too long. Split it into smaller parts.")
        if self._fast and text.isascii() and len(text) <= 40:
            if stop.is_set():
                raise StopRequested()
            pg.write(text, interval=0.002)
        elif not self._fast and text.isascii() and len(text) <= 400:
            self._type_slowly(pg, text, stop)
        else:
            self._paste(pg, text, stop)
        if args.get("submit"):
            self._pause(stop, 0.04 if self._fast else 0.12)
            pg.press("enter")
        return _ok(f"Typed {len(text)} characters.")

    def _type_slowly(self, pg, text: str, stop: threading.Event) -> None:
        for char in text:
            if stop.is_set():
                raise StopRequested()
            pg.write(char)
            time.sleep(random.uniform(0.008, 0.032))

    def _paste(self, pg, text: str, stop: threading.Event) -> None:
        import pyperclip

        previous = None
        try:
            previous = pyperclip.paste()
        except Exception:
            previous = None
        pyperclip.copy(text)
        modifier = "command" if sys.platform == "darwin" else "ctrl"
        pg.hotkey(modifier, "v", interval=0.02 if self._fast else 0.05)
        self._pause(stop, 0.12 if self._fast else 0.3)
        if previous is not None:
            try:
                pyperclip.copy(previous)
            except Exception:
                pass

    def _resolve_key(self, key: str) -> str:
        if key == "cmd":
            return "command" if sys.platform == "darwin" else "win"
        if key == "win" and sys.platform == "darwin":
            return "command"
        return key

    def _do_hotkey(self, pg, args: dict, stop: threading.Event) -> dict:
        keys = [self._resolve_key(key) for key in normalize_keys(args.get("keys"))]
        if not keys:
            raise ValueError("'keys' must list at least one key.")
        if len(keys) > 5:
            raise ValueError("Too many keys in one shortcut.")
        for key in keys:
            if key not in pg.KEYBOARD_KEYS:
                raise ValueError(f"Unknown key '{key}'.")
        if stop.is_set():
            raise StopRequested()
        if len(keys) == 1:
            pg.press(keys[0])
        else:
            pg.hotkey(*keys, interval=0.02 if self._fast else 0.06)
        return _ok("Pressed " + "+".join(keys) + ".")

    def _do_scroll(self, pg, args: dict, stop: threading.Event) -> dict:
        direction = str(args.get("direction") or "down").lower()
        if direction not in {"up", "down", "left", "right"}:
            raise ValueError("'direction' must be up, down, left or right.")
        try:
            amount = int(args.get("amount") or 5)
        except (TypeError, ValueError):
            amount = 5
        amount = max(1, min(30, amount))
        if args.get("x") is not None and args.get("y") is not None:
            nx, ny, (px, py) = self._point(args)
            self._glide(pg, px, py, stop)
            self.pointer_hook(nx / COORD_MAX, ny / COORD_MAX)
        vertical = direction in {"up", "down"}
        sign = 1 if direction in {"up", "right"} else -1
        for _ in range(amount):
            if stop.is_set():
                raise StopRequested()
            try:
                if vertical:
                    pg.scroll(sign * SCROLL_UNIT)
                else:
                    pg.hscroll(sign * SCROLL_UNIT)
            except NotImplementedError as exc:
                raise ValueError("Horizontal scrolling is not supported on this platform.") from exc
            time.sleep(0.006 if self._fast else random.uniform(0.025, 0.05))
        return _ok(f"Scrolled {direction} by {amount}.")

    def _do_wait(self, pg, args: dict, stop: threading.Event) -> dict:
        try:
            seconds = float(args.get("seconds") or 1.0)
        except (TypeError, ValueError):
            seconds = 1.0
        seconds = max(0.2, min(10.0, seconds))
        self._pause(stop, seconds)
        return _ok(f"Waited {seconds:g}s.")
