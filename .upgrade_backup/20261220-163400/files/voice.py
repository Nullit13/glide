from __future__ import annotations

import array
import io
import math
import threading
import time
import wave
from typing import Callable

from google import genai
from google.genai import errors, types
from PySide6.QtCore import QObject, Signal

from config import Settings
from gemini_agent import build_thinking_config, friendly_error

SAMPLE_RATE = 16000

PROMPT = (
    "Transcribe this audio exactly as spoken. The speaker may use English, Arabic or a mix of both: keep every word in the language "
    "it was spoken in and do not translate. Return only the transcript text, with no quotes and no commentary. "
    "If there is no intelligible speech, return exactly NO_SPEECH."
)


def make_wav(raw: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(raw)
    return buffer.getvalue()


def rms_level(raw: bytes) -> float:
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    if not samples:
        return 0.0
    mean_square = sum(sample * sample for sample in samples) / len(samples)
    return min(1.0, math.sqrt(mean_square) / 32768.0 * 6.0)


class AudioRecorder:
    def __init__(self, rate: int = SAMPLE_RATE) -> None:
        self._rate = rate
        self._chunks: list[bytes] = []
        self._lock = threading.Lock()
        self._stream = None
        self.level = 0.0

    def start(self) -> str | None:
        try:
            import sounddevice
        except Exception:
            return "Voice input needs the sounddevice package. Run: pip install sounddevice"
        with self._lock:
            self._chunks = []
        self.level = 0.0
        try:
            self._stream = sounddevice.RawInputStream(
                samplerate=self._rate, channels=1, dtype="int16", blocksize=1024, callback=self._on_audio
            )
            self._stream.start()
        except Exception as exc:
            self._stream = None
            return f"Could not open the microphone: {exc}"
        return None

    def _on_audio(self, indata, frames, time_info, status) -> None:
        data = bytes(indata)
        with self._lock:
            self._chunks.append(data)
        self.level = rms_level(data)

    def stop(self) -> tuple[bytes, float]:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        with self._lock:
            raw = b"".join(self._chunks)
            self._chunks = []
        self.level = 0.0
        return raw, len(raw) / 2 / self._rate


class Transcriber:
    def __init__(self, settings: Settings, client_factory: Callable[[], object] | None = None) -> None:
        self._settings = settings
        self._client_factory = client_factory
        self._client = None
        self._key = ""

    def _get_client(self):
        if self._client_factory is not None:
            return self._client_factory()
        key = self._settings.api_key
        if self._client is None or key != self._key:
            self._client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=30_000))
            self._key = key
        return self._client

    def transcribe(self, wav: bytes) -> str:
        model = self._settings.stt_model
        options = {"temperature": 0.0, "max_output_tokens": 512}
        thinking = build_thinking_config(model, "", "off")
        if thinking is not None:
            options["thinking_config"] = thinking
        try:
            response = self._get_client().models.generate_content(
                model=model,
                contents=[types.Part.from_bytes(data=wav, mime_type="audio/wav"), PROMPT],
                config=types.GenerateContentConfig(**options),
            )
        except errors.APIError as exc:
            raise RuntimeError(friendly_error(exc, model)) from exc
        text = (response.text or "").strip().strip('"').strip()
        if not text or text.upper().startswith("NO_SPEECH"):
            return ""
        return text


class VoiceInput(QObject):
    listening = Signal(bool)
    level = Signal(float)
    transcribing = Signal()
    transcript = Signal(str)
    failed = Signal(str)
    discarded = Signal()

    def __init__(
        self,
        settings: Settings,
        blocked: Callable[[], bool],
        recorder: AudioRecorder | None = None,
        transcriber: Transcriber | None = None,
    ) -> None:
        super().__init__()
        self._settings = settings
        self._blocked = blocked
        self._recorder = recorder or AudioRecorder()
        self._transcriber = transcriber or Transcriber(settings)
        self._lock = threading.Lock()
        self._recording = False
        self._busy = False
        self._started = 0.0
        self._token = 0

    @property
    def recording(self) -> bool:
        return self._recording

    def press(self) -> None:
        if self._settings.input_mode != "audio":
            return
        with self._lock:
            if self._recording or self._busy:
                return
        if self._blocked():
            self.failed.emit("A task is running. Press Esc to stop it first.")
            return
        if not self._settings.has_key:
            self.failed.emit("GEMINI_API_KEY is missing, so speech cannot be transcribed.")
            return
        problem = self._recorder.start()
        if problem:
            self.failed.emit(problem)
            return
        with self._lock:
            self._recording = True
            self._started = time.monotonic()
            self._token += 1
            token = self._token
        self.listening.emit(True)
        threading.Thread(target=self._pump, args=(token,), name="voice-level", daemon=True).start()

    def _pump(self, token: int) -> None:
        while True:
            with self._lock:
                if not self._recording or token != self._token:
                    return
                elapsed = time.monotonic() - self._started
            if elapsed > self._settings.voice_max_seconds:
                self.release()
                return
            self.level.emit(self._recorder.level)
            time.sleep(0.05)

    def release(self) -> None:
        with self._lock:
            if not self._recording:
                return
            self._recording = False
            elapsed = time.monotonic() - self._started
        raw, seconds = self._recorder.stop()
        self.listening.emit(False)
        minimum = self._settings.voice_min_seconds
        if elapsed < minimum or seconds < minimum or not raw:
            self.discarded.emit()
            return
        with self._lock:
            self._busy = True
        self.transcribing.emit()
        threading.Thread(target=self._transcribe, args=(make_wav(raw),), name="voice-stt", daemon=True).start()

    def toggle(self) -> None:
        if self._recording:
            self.release()
        else:
            self.press()

    def _transcribe(self, wav: bytes) -> None:
        text: str | None = None
        try:
            text = self._transcriber.transcribe(wav)
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)
        finally:
            with self._lock:
                self._busy = False
        if text is None:
            return
        if not text:
            self.failed.emit("No speech detected.")
            return
        self.transcript.emit(text)
