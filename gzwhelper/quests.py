"""Fetches the details of the quests you are on, once each, and keeps them.

Only ids of public game data go out, a second apart, and never again once saved.
"""
import json
import re
import threading
import time
from pathlib import Path

from .build_data import UA, ZONE, cell

SAFE = re.compile(r"[a-z0-9-]+")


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
                if "caps" not in d:         # saved before hideout goals were kept
                    return None
                self.memory[tid] = d
            except ValueError:
                return None
        return self.memory[tid]

    def fetch(self, tid):
        t = self.tasks[tid]
        q = self.get(f"quests/{t['zi']}")
        d = {"spots": markers(q), "items": [], "caps": capabilities(q), "build": self.build}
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


def markers(q):
    """The spots the quest itself marks, with the goal they belong to."""
    goals, loose = [], []

    def walk(objs):
        for o in objs or []:
            for p in o.get("positions") or []:
                if p.get("map_px"):
                    (goals if o.get("visible") and o.get("description") else loose).append(
                        dict(cell(*p["map_px"]), text=o.get("description") or "", exact=p.get("property") != "AreaCenter"))
            walk(o.get("sub_objectives"))

    walk(q.get("objectives"))
    if goals:
        return goals
    text = next((o["description"] for o in q.get("objectives") or [] if o.get("visible") and o.get("description")), q.get("name") or "")
    return [dict(p, text=f"{text} (one of {len(loose)} possible spots)" if len(loose) > 1 else text) for p in loose]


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
