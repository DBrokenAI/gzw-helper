"""One list of every step of every quest: its place, how sure it is and what the wiki says. Writes data/steps.csv.
Run it again after a game patch and compare."""
import csv
import json
import sys
from collections import Counter
from math import hypot
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gzwhelper.places import sure  # noqa: E402
from gzwhelper.wiki import Howto, same  # noqa: E402

HEAD = ["quest", "id", "vendor", "step", "text", "x", "y", "radius", "label", "wiki places for this step", "cells apart", "look", "note"]


def rows(data=ROOT / "data"):
    guide, howto = json.loads((data / "guide.json").read_text("utf8")), Howto(data)
    for tid, t in sorted(guide["tasks"].items()):
        d, every, page = json.loads((data / "quests" / f"{tid}.json").read_text("utf8")), howto.cells(tid), howto.d.get("tasks", {}).get(tid)
        for s in d["spots"] + d["steps"]:
            placed, own = "x" in s, []
            if page:
                part = Howto.__new__(Howto)
                part.d = {"tasks": {tid: {"steps": {"": page["steps"].get(same(s["text"]), [])}, "more": []}}}
                own = part.cells(tid)
            apart = min((hypot(s["x"] - x, s["y"] - y) for x, y in own), default=None) if placed else None
            # further off than the game's own circle: somebody has to look at it
            look = "yes" if apart is not None and apart > max(1.5, s.get("r", 0) + .8) else ""
            yield [t.get("name", tid), tid, t.get("vendor", ""), s.get("n", ""), s["text"], s.get("x", ""), s.get("y", ""), s.get("r", ""),
                   sure(s, every) if placed else "no place", " ".join(f"{int(x)},{int(y)}" for x, y in own), "" if apart is None else round(apart, 1), look, s.get("note", "")]


if __name__ == "__main__":
    out = list(rows())
    with open(ROOT / "data" / "steps.csv", "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([HEAD, *out])
    print(len(out), "rows,", len({r[1] for r in out}), "quests", dict(Counter(r[8] for r in out)), "to look at:", sum(r[11] == "yes" for r in out))
