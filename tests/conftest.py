import os
import sys
import tempfile
from pathlib import Path

os.environ["SCREENPILOT_NO_STEPLOG"] = "1"
os.environ["SCREENPILOT_HOME"] = tempfile.mkdtemp(prefix="screenpilot-tests-")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
