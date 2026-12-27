from __future__ import annotations

import sys
import time

import config
import uia
from consent import ConsentGate
from platform_utils import foreground_window, list_windows
from screen_controller import ScreenController, map_point
from voice import AudioRecorder, Transcriber, make_wav


def calibrate() -> int:
    settings = config.load_settings()
    controller = ScreenController(settings, ConsentGate())
    problem = controller.warm_up()
    if problem:
        print(f"Screen control is unavailable: {problem}")
        return 1
    pg = controller._pyautogui()
    monitor = controller.monitor()
    print(f"Monitor {monitor['width']}x{monitor['height']} at ({monitor['left']},{monitor['top']}); pyautogui reports {pg.size()}")
    worst = 0
    failsafe = pg.FAILSAFE
    pg.FAILSAFE = False
    try:
        for ny in (0, 500, 1000):
            for nx in (0, 500, 1000):
                px, py = map_point(nx, ny, monitor)
                pg.moveTo(px, py, duration=0.1)
                time.sleep(0.05)
                actual = pg.position()
                error = max(abs(actual.x - px), abs(actual.y - py))
                worst = max(worst, error)
                print(f"grid ({nx:4d},{ny:4d}) -> expected ({px:5d},{py:5d}) pointer ({actual.x:5d},{actual.y:5d}) error {error}px")
        centre = map_point(500, 500, monitor)
        pg.moveTo(centre[0], centre[1], duration=0.1)
    finally:
        pg.FAILSAFE = failsafe
    verdict = "mapping is exact" if worst <= 2 else "mapping is off: check display scaling and SCREEN_INDEX"
    print(f"Worst error {worst}px: {verdict}")
    return 0 if worst <= 2 else 2


def windows() -> int:
    print(f"Foreground: {foreground_window()!r}")
    for handle, title in list_windows():
        print(f"  {handle:>10}  {title}")
    return 0


def ui(title: str | None) -> int:
    if not uia.available():
        print("UI Automation is not available. On Windows run: pip install uiautomation")
        return 1
    if not title:
        print("Switch to the app you want to inspect. Reading in 4 seconds...")
        time.sleep(4)
    elements, window, error = uia.read_elements(title, None, 120, 4.0)
    if error:
        print(error)
        return 1
    print(f"Window: {window!r}, {len(elements)} controls")
    for element in elements:
        flag = " [focused]" if element.focused else ""
        print(f"  {element.id:3d} {element.kind:12s} {element.name[:48]!r} at ({element.cx},{element.cy}){flag}")
    return 0


def mic() -> int:
    settings = config.load_settings()
    recorder = AudioRecorder()
    problem = recorder.start()
    if problem:
        print(problem)
        return 1
    print("Recording for 3 seconds. Say something now...")
    peak = 0.0
    end = time.monotonic() + 3.0
    while time.monotonic() < end:
        peak = max(peak, recorder.level)
        time.sleep(0.05)
    raw, seconds = recorder.stop()
    print(f"Captured {seconds:.1f}s of audio, peak level {peak:.2f} (0 = silence, 1 = very loud)")
    if peak < 0.02:
        print("The microphone looks silent. Check the Windows input device and the app microphone permission.")
        return 2
    if not settings.has_key:
        print("GEMINI_API_KEY is missing, so the transcription step was skipped.")
        return 0
    started = time.monotonic()
    try:
        text = Transcriber(settings).transcribe(make_wav(raw))
    except Exception as exc:
        print(f"Transcription failed: {exc}")
        return 3
    print(f"Heard ({time.monotonic() - started:.1f}s with {settings.stt_model}): {text or '(no speech)'}")
    return 0


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "calibrate":
        return calibrate()
    if command == "windows":
        return windows()
    if command == "mic":
        return mic()
    if command == "ui":
        return ui(sys.argv[2] if len(sys.argv) > 2 else None)
    print("Usage: python doctor.py calibrate | windows | mic | ui [window title]")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
