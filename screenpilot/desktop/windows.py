from __future__ import annotations

import sys

TASKBAR_CLASSES = frozenset(
    {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow",
        "TopLevelWindowForOverflowXamlIsland",
    }
)


def exclude_from_capture(widget) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        handle = ctypes.c_void_p(int(widget.winId()))
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(handle, 0x11))
    except Exception:
        return False


def window_at(x: int, y: int) -> tuple[str, str]:
    if sys.platform != "win32":
        return "", ""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        handle = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        if not handle:
            return "", ""
        root = user32.GetAncestor(handle, 2) or handle
        name = ctypes.create_unicode_buffer(256)
        title = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(root, name, 256)
        user32.GetWindowTextW(root, title, 256)
        return title.value, name.value
    except Exception:
        return "", ""


_USER32 = None


def _user32():
    global _USER32
    if _USER32 is None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.GetForegroundWindow.restype = wintypes.HWND
        _USER32 = user32
    return _USER32


def make_click_through(widget) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = _user32()
        handle = wintypes.HWND(int(widget.winId()))
        style = user32.GetWindowLongW(handle, -20)
        user32.SetWindowLongW(handle, -20, style | 0x00080000 | 0x00000020 | 0x08000000 | 0x00000080)
        return True
    except Exception:
        return False


def list_windows() -> list[tuple[int, str]]:
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = _user32()
        found: list[tuple[int, str]] = []
        proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def visit(handle, _lparam):
            if not user32.IsWindowVisible(handle):
                return True
            length = user32.GetWindowTextLengthW(handle)
            if length == 0:
                return True
            if user32.GetWindowLongW(handle, -20) & 0x80:
                return True
            cloaked = wintypes.DWORD(0)
            try:
                ctypes.windll.dwmapi.DwmGetWindowAttribute(handle, 14, ctypes.byref(cloaked), 4)
            except Exception:
                pass
            if cloaked.value:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(handle, buffer, length + 1)
            title = buffer.value
            if title in ("Program Manager", "ScreenPilot"):
                return True
            found.append((int(handle or 0), title))
            return True

        user32.EnumWindows(proc_type(visit), 0)
        return found
    except Exception:
        return []


def foreground_window() -> str:
    if sys.platform != "win32":
        return ""
    try:
        import ctypes

        user32 = _user32()
        handle = user32.GetForegroundWindow()
        if not handle:
            return ""
        length = user32.GetWindowTextLengthW(handle)
        if length == 0:
            return ""
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        return buffer.value
    except Exception:
        return ""


def find_window(part: str) -> tuple[int, str] | None:
    needle = part.strip().lower()
    if not needle:
        return None
    for handle, title in list_windows():
        if needle in title.lower():
            return handle, title
    return None


def focus_window(handle: int, maximize: bool = False) -> bool:
    if sys.platform != "win32":
        return False
    try:
        from ctypes import wintypes

        user32 = _user32()
        target = wintypes.HWND(handle)
        if user32.IsIconic(target):
            user32.ShowWindow(target, 9)
        if maximize:
            user32.ShowWindow(target, 3)
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.BringWindowToTop(target)
        user32.SetForegroundWindow(target)
        current = user32.GetForegroundWindow()
        return int(current or 0) == int(handle)
    except Exception:
        return False
