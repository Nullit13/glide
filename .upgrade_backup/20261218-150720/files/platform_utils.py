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
