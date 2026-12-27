import os
import sys
from pathlib import Path

os.environ["SCREENPILOT_NO_STEPLOG"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
