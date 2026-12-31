"""The Live testing page: what is being built or tested right now.

Tools write into data/live; the page only shows it. `python -m gzwhelper.live
step <n> <waiting|running|passed|failed> [note]` or `... say <text>`.
"""
import json
import sys
import time
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent / "data" / "live"


def read():
    try:
        return json.loads((HOME / "status.json").read_text("utf8"))
    except (OSError, ValueError):
        return {"title": "Nothing running", "steps": [], "log": []}


def write(d):
    HOME.mkdir(parents=True, exist_ok=True)
    d["at"] = time.time()
    tmp = HOME / "status.tmp"
    tmp.write_text(json.dumps(d), "utf8")
    tmp.replace(HOME / "status.json")


def start(title, steps):
    write({"title": title, "steps": [{"name": s, "state": "waiting", "note": ""} for s in steps], "log": []})


def step(n, state, note=None):
    d = read()
    d["steps"][n]["state"] = state
    if note is not None:
        d["steps"][n]["note"] = note
    write(d)


def say(text):
    d = read()
    d["log"] = (d["log"] + [[time.strftime("%H:%M:%S"), text]])[-12:]
    write(d)


def picture(img, caption):
    """Show a picture (as OpenCV holds it) on the page."""
    import cv2
    HOME.mkdir(parents=True, exist_ok=True)
    h, w = img.shape[:2]
    k = min(1, 1600 / max(h, w))
    data = cv2.imencode(".jpg", cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img, [1, 88])[1].tobytes()
    tmp = HOME / "now.tmp"
    tmp.write_bytes(data)
    tmp.replace(HOME / "now.jpg")
    d = read()
    d["picture"], d["caption"] = time.time(), caption
    write(d)


if __name__ == "__main__":
    what, *rest = sys.argv[1:]
    if what == "step":
        step(int(rest[0]), rest[1], rest[2] if len(rest) > 2 else None)
    elif what == "say":
        say(rest[0])
    elif what == "picture":
        import cv2
        picture(cv2.imread(rest[0]), rest[1])
    elif what == "start":
        start(rest[0], rest[1:])
