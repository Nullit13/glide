from __future__ import annotations

import sys
import time

from screenpilot import config
from screenpilot.desktop import uia
from screenpilot.security.consent import ConsentGate
from screenpilot.desktop.windows import foreground_window, list_windows
from screenpilot.desktop.screen import ScreenController, map_point
from screenpilot.desktop.mic import EndOfSpeechDetector, MicStream, rms_level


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
    verdict = "mapping is exact" if worst <= 2 else "mapping is off: check display scaling and screen_index"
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
    levels: list[float] = []
    stream = MicStream(device=settings.mic_device)
    problem = stream.start(lambda chunk: levels.append(rms_level(chunk)))
    if problem:
        print(problem)
        return 1
    print("Listening for 4 seconds. Stay quiet for 1 second, then speak normally...")
    time.sleep(4.0)
    stream.stop()
    if not levels:
        print("No audio arrived. Check the Windows input device and the microphone privacy permission.")
        return 2
    detector = EndOfSpeechDetector(settings.vad_threshold, settings.vad_end_ms)
    events = []
    for index, level in enumerate(levels):
        event = detector.update(level, index * 64.0)
        if event:
            events.append((event, round(index * 0.064, 2)))
    quiet = sorted(levels)[: max(1, len(levels) // 4)]
    print(f"{len(levels)} chunks, peak level {max(levels):.2f}, background level {sum(quiet) / len(quiet):.3f}")
    print(f"Speech detector (vad_threshold={settings.vad_threshold}, vad_end_ms={settings.vad_end_ms}) events: {events or 'none'}")
    if max(levels) < 0.02:
        print("The microphone looks silent. Check the Windows input device, or set mic_device in Settings.")
        return 3
    if not events:
        print("Speech was not detected. Lower vad_threshold in Settings (only matters when open_mic_vad is hybrid).")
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
    print("Usage: python -m screenpilot.diagnostics.doctor calibrate | windows | mic | ui [window title]")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
