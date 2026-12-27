"""Starts the helper processes, from source or from a packaged executable."""

from __future__ import annotations

import importlib
import io
import sys
from pathlib import Path

MODULES = {"web": "glide.web_worker", "ics": "glide.connectors.ics_worker"}
FLAG = "--glide-worker"


def command(name: str, *args: str) -> list[str]:
    if getattr(sys, "frozen", False):  # a packaged executable has no "-m"
        return [sys.executable, FLAG, name, *args]
    return [sys.executable, "-m", MODULES[name], *args]


def folder() -> Path | None:
    return None if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]


def run(argv: list[str]) -> int:
    """Act as the helper named in `argv`: [name, arguments...]."""
    for fd, stream, mode in ((0, "stdin", "rb"), (1, "stdout", "wb"), (2, "stderr", "wb")):
        if getattr(sys, stream) is None:  # windowed executables start without these
            setattr(sys, stream, io.TextIOWrapper(open(fd, mode, closefd=False), encoding="utf-8", write_through=True))
    name, *args = argv
    sys.argv = [name, *args]
    return importlib.import_module(MODULES[name]).main()
