"""Fetches the details of the quests you are on, once each, and keeps them.

Only ids of public game data go out, a second apart, and never again once saved.
"""
import json
import re
import threading
import time
from math import hypot
from pathlib import Path

from .build_data import UA, ZONE, cell
from .corrections import ALSO, WRONG

SAFE = re.compile(r"[a-z0-9-]+")
FORM = 2            # raise when the saved details change, so every PC fetches them again
FITS = 150          # metres an exact point may lie from the middle of its step's area


def apart(a, b):
    return hypot(a["x"] - b["x"], a["y"] - b["y"]) * 97.5


class Details(threading.Thread):
    def __init__(self, guide, folder, get=None):
        super().__init__(daemon=True)
        self.tasks, self.folder, self.build = guide["tasks"], Path(folder), guide.get("loot_build", "")
        self.folder.mkdir(parents=True, exist_ok=True)
        self.get, self.memory, self.failed = get or self._get, {}, {}
        self.wanted, self.wake = [], threading.Event()

    def _get(self, path):
        import requests
        time.sleep(1)
        r = requests.get(f"{ZONE}/{path}", headers=UA, timeout=20)
        r.raise_for_status()
        return r.json()

    def want(self, tids):
        self.wanted = [t for t in tids if self.tasks[t].get("zi") and (self.load(t) or {}).get("build") != self.build]        # new, or from before a patch
        if self.wanted:
            self.wake.set()

    def run(self):
        while True:
            self.wake.wait()
            self.wake.clear()
            for t in list(self.wanted):
                if time.time() - self.failed.get(t, 0) > 600:
                    try:
                        self.fetch(t)
                    except Exception:       # offline or changed: the guide's own data still shows
                        self.failed[t] = time.time()

    def load(self, tid):
        if tid not in self.memory:
            f = self.folder / f"{tid}.json"
            if not f.exists():
                return None
            try:
                d = json.loads(f.read_text("utf8"))
                if d.get("v") != FORM:      # saved by an older version, with wrong places
                    return None
                self.memory[tid] = d
            except ValueError:
                return None
        return self.memory[tid]

    def fetch(self, tid):
        t = self.tasks[tid]
        q = self.get(f"quests/{t['zi']}")
        todo = steps(q, WRONG.get(tid, ()))
        if found_anywhere(t["hand"]) and not (q.get("location") or {}).get("radius") and not markers({"objectives": q.get("objectives")}, WRONG.get(tid, ())):
            todo = [{"text": s["text"], "n": s["n"]} for s in todo]
        todo += [dict(p, n=len(todo) + 1) for p in ALSO.get(tid, ())]
        d = {"v": FORM, "spots": [s for s in todo if "x" in s], "steps": [s for s in todo if "x" not in s], "items": [], "caps": capabilities(q), "build": self.build}
        for h in t["hand"]:
            if not SAFE.fullmatch(h["slug"]):
                continue
            src = self.get(f"items/{h['slug']}/sources")
            src = src if isinstance(src, list) else src.get("items", [])
            zones = self.get(f"items/{h['slug']}/zones")
            d["items"].append({"slug": h["slug"], **where_from(src, zones)})
        (self.folder / f"{tid}.json").write_text(json.dumps(d), "utf8")
        self.memory[tid] = d


def capabilities(q):
    """Hideout abilities a quest asks for, in the order the game lists them."""
    out = []

    def walk(objs):
        for o in objs or []:
            if o.get("condition_type") == "HideoutCapability" and o.get("description"):
                out.append(o["description"])
            walk(o.get("sub_objectives"))

    walk(q.get("objectives"))
    return out


def found_anywhere(hand):
    """Ordinary loot a vendor asks for. The game marks no place for it, so any place would be a guess."""
    return any(not h["slug"].startswith(("is-quest", "is-intel")) for h in hand)


def steps(q, bad=()):
    """What a quest asks, in the order you do it, each step with its own place.

    Checked on 2026-12-30 against 65 marks on the in-game map: the game draws the
    area of a step ("AreaCenter"), or the quest's own location when no step has one.
    Exact points are finer, but some were copied from other quests. So a point only
    counts when it lies in the area of its step.
    bad: points known to be wrong."""
    here = q.get("location") or {}
    reach = max(FITS, (here.get("radius") or 0) / 100)
    todo, loose = [], []

    def read(o):
        areas, points = [], []
        for p in o.get("positions") or []:
            if p.get("map_px") and "Scale3D" not in p.get("property", ""):      # that one is a size, not a place
                c = cell(*p["map_px"])
                if not any(apart(c, {"x": x, "y": y}) < 10 for x, y in bad):
                    (areas if p.get("property") == "AreaCenter" else points).append(c)
        return areas, points

    def walk(objs, up):
        for o in objs or []:
            areas, points = read(o)
            text = o.get("description") if o.get("visible") else None
            if not text:
                if up:                                      # a hidden part of the step above it
                    up["areas"] += areas
                    up["points"] += points
                elif o.get("condition_type") == "MapMarker" or areas or points:
                    loose.extend(areas or points)
                walk(o.get("sub_objectives"), up)
                continue
            step = {"text": text, "areas": areas, "points": points, "kind": o.get("condition_type"), "up": up, "parts": 0}
            if up:
                up["parts"] += 1
            walk(o.get("sub_objectives"), step)             # you pick a thing up before you bring it
            todo.append(step)

    walk(q.get("objectives"), None)
    # A heading is not a step of its own: its parts are, and they lie in its area.
    for s in todo:
        if s["up"] and s["up"]["kind"] == "EmptyObjective" and not s["areas"] and not s["points"]:
            s["areas"] = list(s["up"]["areas"])
    todo = [s for s in todo if not (s["parts"] and s["kind"] == "EmptyObjective")]
    strays = []
    for s in todo:
        fits = [p for p in s["points"] if not s["areas"] or min(apart(p, a) for a in s["areas"]) <= reach]
        strays += [p for p in s["points"] if p not in fits]
        s["points"] = fits
    for s in todo:                                          # two steps with their points swapped
        if s["areas"] and not s["points"]:
            s["points"] = [p for p in strays if min(apart(p, a) for a in s["areas"]) <= FITS]
    bare = [s for s in todo if not s["areas"] and not s["points"]]
    if loose and bare:
        first = next((s for s in bare if s["kind"] != "HandOver" or not s["parts"]), None)
        if first:
            first["areas"] = loose
    if not any(s["areas"] or s["points"] for s in todo) and here.get("map_px") and todo:
        first = next((s for s in todo if s["kind"] != "HandOver"), todo[0])
        first["areas"] = [cell(*here["map_px"])]
    out = []
    for n, s in enumerate(todo, 1):
        many = len(s["areas"]) if s["areas"] is loose else 0
        text = s["text"] + (f" (one of {many} possible spots)" if many > 1 else "")
        places = [dict(p, exact=True) for p in s["points"]] or [
            dict(p, exact=False, **({"r": round(here["radius"] / 9750, 2)} if here.get("radius") else {})) for p in s["areas"]]
        seen = set()
        for p in places or [{}]:
            if (p.get("x"), p.get("y")) not in seen:
                seen.add((p.get("x"), p.get("y")))
                out.append(dict(p, text=text, n=n))
    return out


def markers(q, bad=()):
    """Only the steps that have a place."""
    return [s for s in steps(q, bad) if "x" in s]


def where_from(sources, zones):
    """Which container tables can hold it, and in what other ways it turns up."""
    tables, ways = {}, []
    for s in sources:
        slug, share = s["table"]["slug"], s.get("rule_share") or 0
        if s.get("containers"):
            tables[slug] = share
        elif s.get("family") == "loose" and s.get("location_tag"):
            ways.append(" ".join(reversed(s["location_tag"].split(".")[-2:])).lower())     # "drugs laboratory"
    camps = [r["region"] for r in ((zones.get("ai") or {}).get("regions") or []) if r.get("region")]
    return {"tables": tables, "loose": sorted(set(ways)), "enemies": camps[:4]}
