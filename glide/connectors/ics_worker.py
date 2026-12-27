"""Parses a calendar in its own process.

The date libraries behind it clash with PySide6's import hook on some
installs, so they are never imported inside the app itself.
"""

from __future__ import annotations

import json
import sys
from datetime import date

from glide.connectors import gcal


def main() -> int:
    first, days = date.fromisoformat(sys.argv[1]), int(sys.argv[2])
    sys.stdout.write(json.dumps(gcal.parse(sys.stdin.buffer.read(), first, days)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
