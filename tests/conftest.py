import os
import sys
import tempfile
from pathlib import Path

os.environ["GLIDE_NO_STEPLOG"] = "1"
os.environ["GLIDE_HOME"] = tempfile.mkdtemp(prefix="glide-tests-")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
