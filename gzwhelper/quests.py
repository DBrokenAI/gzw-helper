"""Fetches the details of the quests you are on, once each, and keeps them.

Only ids of public game data go out, a second apart, and never again once saved.
"""
import json
import re
import threading
import time
from math import hypot
from pathlib import Path

from .bring import requisites
from .build_data import UA, ZONE, cell
from .corrections import ALSO, WRONG
from .places import settle

SAFE = re.compile(r"[a-z0-9-]+")
FORM = 5            # raise when the saved details change, so every PC fetches them again
FITS = 150          # metres an exact point may lie from the middle of its step's area


def apart(a, b):
    return hypot(a["x"] - b["x"], a["y"] - b["y"]) * 97.5


class Details(threading.Thread):
    def __init__(self, guide, folder, get=None):
        super().__init__(daemon=True)
        self.tasks, self.folder, self.build = guide["tasks"], Path(folder), guide.get("loot_build", "")
        self.folder.mkdir(parents=True, exist_ok=True)
        self.get, self.memory, self.failed = get or self._get, {}, {}
        self.wanted, self.wake, self.pause = [], threading.Event(), 3

    def _get(self, path):
        import requests
        time.sleep(1)
        r = requests.get(f"{ZONE}/{path}", headers=UA, timeout=20)
        r.raise_for_status()
        return r.json()

    def want(self, tids):
        self.wanted = [t for t in tids if self.tasks[t].get("zi") and not self.ready(t)]        # new, or from before a patch
        if self.wanted:
            self.wake.set()

    def ready(self, t, places=False):
        """places: enough to know where its steps are, without where to find its items."""
        d = self.load(t) or {}
        return d.get("build") == self.build and (places or not d.get("part"))

    def run(self):
        while True:
            rest = next((t for t in self.tasks if self.tasks[t].get("zi") and not self.ready(t, True) and time.time() - self.failed.get(t, 0) > 3600), None)
            if not self.wake.wait(self.pause if rest else None):    # nothing asked for: slowly get the steps of all other quests
                try:
                    self.fetch(rest, part=True)
                except Exception:
                    self.failed[rest] = time.time()
                    self.wake.wait(60)          # offline, or the source wants a rest
                continue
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
                if tid.startswith("cache-report"):      # saved before their order was known
                    d["spots"] = one_by_one(d["spots"])
                self.memory[tid] = d
            except ValueError:
                return None
        return self.memory[tid]

    def fetch(self, tid, part=False):
        t = self.tasks[tid]
        q = self.get(f"quests/{t['zi']}")
        todo = settle(tid, steps(q, WRONG.get(tid, ())))
        if found_anywhere(t["hand"]) and not (q.get("location") or {}).get("radius") and not markers({"objectives": q.get("objectives")}, WRONG.get(tid, ())):
            todo = [{"text": s["text"], "n": s["n"]} for s in todo]
        todo += [dict(p, n=len(todo) + 1) for p in ALSO.get(tid, ())]
        d = {"v": FORM, "spots": [s for s in todo if "x" in s], "steps": [s for s in todo if "x" not in s], "items": [], "caps": capabilities(q), "at": mark_at(q), "build": self.build, "req": requisites(q), **({"part": True} if part else {})}
        for h in () if part else t["hand"]:
            if not SAFE.fullmatch(h["slug"]):
                continue
            src = self.get(f"items/{h['slug']}/sources")
            src = src if isinstance(src, list) else src.get("items", [])
            zones = self.get(f"items/{h['slug']}/zones")
            d["items"].append({"slug": h["slug"], **where_from(src, zones)})
        (self.folder / f"{tid}.json").write_text(json.dumps(d), "utf8")
        self.memory[tid] = d


def mark_at(q):
    """Where the game puts the quest's own mark on the map, or None."""
    px = (q.get("location") or {}).get("map_px")
    c = px and cell(*px)
    return [c["x"], c["y"]] if c else None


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


# "I've marked the first one on your tactical map. Take care of it, and I'll relay the rest to you as you go."
RELAYED = re.compile(r"relay the rest|additional \w+ locations will be provided", re.I)


def one_by_one(todo):
    """The vendor only tells you the next place when this one is done. Their steps all read the same, so the
    text of a step does not show it: on 2027-01-01 the trip began at the last cache, which was not open yet."""
    return [dict(s, after=list(range(1, s["n"]))) if s.get("n", 0) > 1 else s for s in todo]


LATER = re.compile(r"(report|return|bring|deliver|place|store|leave|plant|use) ", re.I)


def steps(q, bad=()):
    """What a quest asks, in the order you do it, each step with its own place.

    The circle the game draws for a step ("AreaCenter") is always right: checked on 65 marks,
    and on 2026-12-31 the finished first tanker of A Single Drop was ticked there, not on its
    exact point 400 m away, which is where guides from 2024 still send you. So a point only
    counts when it lies in the area of its step; one outside it is kept as "old".
    Without any of these it is the quest's own location.
    bad: points known to be wrong."""
    here = q.get("location") or {}
    todo, loose, hidden = [], [], []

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
                    if o.get("condition_type") != "MapMarker":      # a step the game does not name, so a real place
                        hidden.append(o)
                walk(o.get("sub_objectives"), up)
                continue
            step = {"text": text, "areas": areas, "points": points, "kind": o.get("condition_type"), "up": up, "parts": 0, "after": []}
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
    reach = max(FITS, (here.get("radius") or 0) / 100)
    fits = lambda s, p: not s["areas"] or min(apart(p, a) for a in s["areas"]) <= reach
    for s in todo:
        s["old"] = [p for p in s["points"] if not fits(s, p)]
        s["points"] = [p for p in s["points"] if fits(s, p)]
    for s in todo:                                          # two steps with their points swapped
        if s["areas"] and not s["points"]:
            s["points"] = [p for o in todo if o is not s for p in o["old"] if min(apart(p, a) for a in s["areas"]) <= FITS]
    bare = [s for s in todo if not s["areas"] and not s["points"]]
    if loose and bare:
        first = next((s for s in bare if s["kind"] != "HandOver" or not s["parts"]), None)
        if first:
            first["areas"], first["mark"] = loose, not hidden
    if not any(s["areas"] or s["points"] for s in todo) and here.get("map_px") and todo:
        first = next((s for s in todo if s["kind"] != "HandOver"), todo[0])
        first["areas"], first["mark"] = [cell(*here["map_px"])], True
    out = []
    for n, s in enumerate(todo, 1):             # what you bring somewhere has to be picked up first
        s["n"] = n
        if s["up"] and s["up"]["kind"] != "EmptyObjective":
            s["up"]["after"].append(n)
        if LATER.match(s["text"]):              # you can only report, bring or use what came before
            s["after"] = sorted({*s["after"], *range(1, n)})
    # The game opens one step after another. Only parts of one heading, or ones that ask the same, are open together.
    alike = lambda a, b: a["up"] is b["up"] and (a["up"] is not None and a["up"]["kind"] == "EmptyObjective" or a["kind"] == b["kind"] and a["text"].split()[0] == b["text"].split()[0])
    group = 0
    for n, s in enumerate(todo, 1):
        if n > 1 and not alike(todo[n - 2], s):
            group = n - 1
        s["after"] = sorted({*s["after"], *range(1, group + 1)})
    for n, s in enumerate(todo, 1):
        many = len(s["areas"]) if s["areas"] is loose else 0
        text = s["text"] + (f" (one of {many} possible spots)" if many > 1 else "")
        # The game's circle is somewhere else: worth knowing, or its map seems to say we are wrong.
        places = [dict(p, exact=True) for p in s["points"]] or [
            dict(p, exact=False, **({"r": round(here["radius"] / 9750, 2)} if here.get("radius") else {})) for p in s["areas"]]
        seen = set()
        for p in places or [{}]:
            if (p.get("x"), p.get("y")) not in seen:
                seen.add((p.get("x"), p.get("y")))
                out.append(dict(p, text=text, n=n, **({"after": s["after"]} if s["after"] else {}), **({"mark": True} if s.get("mark") and "x" in p else {}), **({"by": "reach"} if s["kind"] == "MoveToPosition" else {}),
                                **({"marks": [[a["x"], a["y"]] for a in s["areas"][:3]]} if s["areas"] and "x" in p else {}),
                                **({"old": [s["old"][0]["x"], s["old"][0]["y"]]} if s["old"] and not s["points"] and "x" in p else {})))
    return one_by_one(out) if RELAYED.search(f"{q.get('briefing')} {q.get('accept_message')}") else out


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
