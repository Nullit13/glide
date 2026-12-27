from __future__ import annotations

import array
import math
import threading
from typing import Callable

SAMPLE_RATE = 16000
BLOCKSIZE = 1024


def rms_level(raw: bytes) -> float:
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    if not samples:
        return 0.0
    mean_square = sum(sample * sample for sample in samples) / len(samples)
    return min(1.0, math.sqrt(mean_square) / 32768.0 * 6.0)


class EndOfSpeechDetector:
    def __init__(self, threshold: float = 0.05, end_ms: float = 450.0, start_ms: float = 60.0) -> None:
        self._threshold = threshold
        self._end_ms = end_ms
        self._start_ms = start_ms
        self._floor: float | None = None
        self._speaking = False
        self._above_since: float | None = None
        self._below_since: float | None = None

    @property
    def speaking(self) -> bool:
        return self._speaking

    @property
    def gate(self) -> float:
        return max(self._threshold, (self._floor or 0.0) * 2.5)

    def update(self, level: float, now_ms: float) -> str:
        loud = level > self.gate
        if not self._speaking:
            if self._floor is None:
                self._floor = min(level, self._threshold * 4.0)
            elif not loud:
                self._floor += (level - self._floor) * (0.05 if level > self._floor else 0.3)
            else:
                self._floor += (level - self._floor) * 0.002
            if loud:
                if self._above_since is None:
                    self._above_since = now_ms
                if now_ms - self._above_since >= self._start_ms:
                    self._speaking = True
                    self._below_since = None
                    return "start"
            else:
                self._above_since = None
            return ""
        if loud:
            self._below_since = None
            return ""
        if self._below_since is None:
            self._below_since = now_ms
        if now_ms - self._below_since >= self._end_ms:
            self._speaking = False
            self._above_since = None
            return "end"
        return ""


class MicStream:
    def __init__(self, rate: int = SAMPLE_RATE, blocksize: int = BLOCKSIZE, device: str = "") -> None:
        self._rate = rate
        self._blocksize = blocksize
        self._device = device
        self._stream = None
        self._on_chunk: Callable[[bytes], None] | None = None
        self._lock = threading.Lock()
        self.level = 0.0

    def start(self, on_chunk: Callable[[bytes], None]) -> str | None:
        try:
            import sounddevice
        except Exception:
            return "Open mic needs the sounddevice package. Run: pip install sounddevice"
        self._on_chunk = on_chunk
        device = None
        if self._device:
            device = int(self._device) if self._device.isdigit() else self._device
        try:
            self._stream = sounddevice.RawInputStream(
                samplerate=self._rate,
                channels=1,
                dtype="int16",
                blocksize=self._blocksize,
                device=device,
                callback=self._on_audio,
            )
            self._stream.start()
        except Exception as exc:
            self._stream = None
            return f"Could not open the microphone: {exc}"
        return None

    def _on_audio(self, indata, frames, time_info, status) -> None:
        data = bytes(indata)
        self.level = rms_level(data)
        callback = self._on_chunk
        if callback is not None:
            callback(data)

    def stop(self) -> None:
        self._on_chunk = None
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        self.level = 0.0
