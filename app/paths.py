"""Where things live. The packaged release keeps user files apart from the program."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("SGT_SPLITTER_HOME") or ROOT)
DATA = HOME / "data"
MODELS = HOME / "models"
COOKIES = HOME / "cookies.txt"
