"""Where the program is and where it keeps things. From source both are the
project folder; the .exe unpacks itself to a temporary place on every start, so
its data lives in your user folder and survives a new version."""
import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
CODE = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("GZW_HELPER_HOME") or (Path(os.environ["LOCALAPPDATA"]) / "GrayZoneHelper" if FROZEN else CODE))
