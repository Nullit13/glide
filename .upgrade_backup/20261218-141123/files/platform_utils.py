from __future__ import annotations

import sys


def exclude_from_capture(widget) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        handle = ctypes.c_void_p(int(widget.winId()))
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(handle, 0x11))
    except Exception:
        return False
