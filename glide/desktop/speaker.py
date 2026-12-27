"""Plays the model's spoken replies."""

from __future__ import annotations

import queue
import threading
import time
from typing import Callable

DEFAULT_RATE = 24000
ECHO_TAIL = 0.35  # the sound card and the room are still ringing after the last write


def open_stream(rate: int, device: str):
    import sounddevice

    target = (int(device) if device.isdigit() else device) if device else None
    stream = sounddevice.RawOutputStream(samplerate=rate, channels=1, dtype="int16", device=target)
    stream.start()
    return stream


class Speaker:
    def __init__(
        self,
        device: str = "",
        on_problem: Callable[[str], None] = lambda message: None,
        stream_factory: Callable[[int, str], object] = open_stream,
    ) -> None:
        self._device = device
        self._on_problem = on_problem
        self._factory = stream_factory
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._pending = 0
        self._quiet_at = 0.0
        self._generation = 0
        self._closed = False
        self._broken = False

    @property
    def speaking(self) -> bool:
        with self._lock:
            return self._pending > 0 or time.monotonic() < self._quiet_at

    def play(self, pcm: bytes, rate: int = DEFAULT_RATE) -> None:
        if not pcm or self._closed or self._broken:
            return
        step = rate // 20 * 2  # 50 ms pieces, so stopping is immediate
        with self._lock:
            for start in range(0, len(pcm), step):
                self._pending += 1
                self._queue.put((self._generation, rate, pcm[start:start + step]))
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="speaker", daemon=True)
                self._thread.start()

    def flush(self) -> None:
        """Stop talking now."""
        with self._lock:
            self._generation += 1

    def close(self) -> None:
        self._closed = True
        self.flush()
        self._queue.put(None)

    def _run(self) -> None:
        stream, opened_rate = None, 0
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    return
                generation, rate, chunk = item
                try:
                    if generation == self._generation and not self._broken:
                        if rate != opened_rate:
                            if stream is not None:
                                stream.close()
                            stream, opened_rate = self._factory(rate, self._device), rate
                        stream.write(chunk)
                        with self._lock:
                            self._quiet_at = time.monotonic() + ECHO_TAIL
                except Exception as exc:
                    self._broken = True
                    self._on_problem(f"Cannot play sound: {exc}")
                finally:
                    with self._lock:
                        self._pending -= 1
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
