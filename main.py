import sys

if sys.version_info < (3, 11):
    sys.stderr.write("ScreenPilot needs Python 3.11 or newer.\n")
    raise SystemExit(1)

from screenpilot.app import main

if __name__ == "__main__":
    raise SystemExit(main())
