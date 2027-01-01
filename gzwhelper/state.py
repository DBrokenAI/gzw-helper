"""What the helper remembers between looks. Saved to data/state.json."""
import json
import threading
import time
from pathlib import Path


class State:
    def __init__(self, path):
        self._lists = {}                # what was read of each region's list while you scroll
        self._map = {}                  # what the last looks at your map said of each quest
        self.path, self.lock, self._written = Path(path), threading.RLock(), None
        self.d = {"tasks": {}, "locker": {}, "position": None, "faction": None, "fixes": {}, "fights": [], "goals": {}, "stations": {}, "counts": {}, "outposts": {}, "maybe": {}, "places": {"lz": {}, "region": {}, "absent": {}}}
        if self.path.exists():
            try:
                self.d.update(json.loads(self.path.read_text("utf8")))
            except (ValueError, OSError):
                self.path.replace(self.path.with_suffix(".broken"))

        for name in [n for n in self.d["outposts"] if n.startswith(("Base", "Pickup")) or n == "Camp"]:       # your own base camp was once taken for an outpost
            self.d["outposts"].pop(name, None)

    def save(self):
        with self.lock:
            text = json.dumps(self.d, ensure_ascii=False)
            if text == self._written:           # nothing new: leave the disk alone
                return
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(text, "utf8")
            tmp.replace(self.path)
            self._written = text

    def see_tasks(self, found, now=None):
        now = now or time.time()
        with self.lock:
            before = {t: v["status"] for t, v in self.d["tasks"].items()}
            for tid, status in found.items():
                old = self.d["tasks"].get(tid, {})
                if status == "seen":      # name visible but no status word: keep what we knew
                    status = old.get("status", "seen")
                if old.get("status") != status:
                    self.d["fixes"].pop(tid, None)   # the game moved on, so an old correction lapses
                self.d["tasks"][tid] = {**({"list": old["list"]} if "list" in old else {}), "status": status, "at": now}
            self._losses(before, found, now)

    def see_map(self, said, gone, now=None):
        """Which quests the marks on your map show. One look can go wrong, so two have to agree, and three
        before a quest is let go. "off": no longer on your map, so finished, failed or ready to hand in."""
        now = now or time.time()
        with self.lock:
            told = said | {t: "off" for t in gone}
            self._map = {t: v for t, v in self._map.items() if t in told}
            sure = {}
            for t, want in told.items():
                v = self._map.get(t)
                if not v or v["want"] != want or now - v["last"] > 900:
                    v = self._map[t] = {"want": want, "n": 0, "last": 0}
                if now - v["last"] >= 1.5:
                    v["n"], v["last"] = v["n"] + 1, now
                if v["n"] >= (3 if want == "off" else 2):
                    sure[t] = want
            changed = {t: s for t, s in sure.items() if self.d["tasks"].get(t, {}).get("status") != s}
            for t in [t for t, s in changed.items() if s == "off" and self.d["tasks"][t]["status"] != "active"]:
                del self.d["tasks"][t], sure[t]         # one you could have taken, and now cannot
            self.see_tasks(sure, now)
            self.d["map_read"] = now if said else self.d.get("map_read")
        return changed

    def see_groups(self, groups, region, now=None):
        """The game says how many quests each region has. Once that many were read
        while you scroll, any other quest remembered there is gone from your list.
        region: {task: its region in the guide}. Returns the ones let go."""
        now, gone = now or time.time(), []
        with self.lock:
            for name, n, ids in groups:
                if name is None:                # heading out of view: they belong where they were last listed
                    for t in ids:
                        g = self._lists.get(self.d["tasks"].get(t, {}).get("list") or region.get(t))
                        if g and now - g["at"] < 60:
                            g["ids"].add(t)
                            g["at"] = now
                    continue
                g = self._lists.get(name)
                if not g or g["n"] != n or now - g["at"] > 60:
                    g = self._lists[name] = {"n": n, "ids": set()}
                g["ids"].update(ids)
                g["at"] = now
                for t in ids:
                    self.d["tasks"].setdefault(t, {"status": "seen", "at": now})["list"] = name
            for name, g in self._lists.items():
                if g["at"] != now or len(g["ids"]) != g["n"]:
                    continue
                for t, v in list(self.d["tasks"].items()):
                    if t not in g["ids"] and now - v["at"] > 60 and v["status"] in ("active", "available", "seen") and v.get("list", region.get(t)) == name:
                        del self.d["tasks"][t]
                        self.d["fixes"].pop(t, None)
                        self.d["goals"].pop(t, None)
                        gone.append(t)
        return gone

    def _losses(self, before, found, now):
        """Which tasks failed while you were on them, and which came through it."""
        lost = [t for t, s in found.items() if s == "failed" and before.get(t) in ("active", "off")]       # your map lets go of it before the list says why
        kept = [t for t, s in found.items() if s == "active" and before.get(t) == "active"]
        log = self.d.setdefault("losses", [])
        last = log[-1] if log and now - log[-1]["at"] < 120 else None       # the list is read in parts while you scroll
        if lost and not last:
            log.append(last := {"at": now, "lost": [], "kept": []})
        if last:
            last["lost"] = sorted({*last["lost"], *lost})
            last["kept"] = sorted({*last["kept"], *kept} - set(last["lost"]))
        del log[:-100]

    def losses(self):
        """{task: [times it failed on you, times it stayed when others failed]}"""
        out = {}
        with self.lock:
            for e in self.d.get("losses", []):
                for i, k in enumerate(("lost", "kept")):
                    for t in e[k]:
                        out.setdefault(t, [0, 0])[i] += 1
        return out

    def fix_task(self, tid, status):
        with self.lock:
            if status is None:
                self.d["fixes"].pop(tid, None)
            else:
                self.d["fixes"][tid] = status

    def status(self, tid):
        return self.d["fixes"].get(tid) or self.d["tasks"].get(tid, {}).get("status")

    def see_locker(self, spot, items, now=None):
        with self.lock:
            self.d["locker"][str(spot)] = {"at": now or time.time(), "items": items}

    def stock(self):
        """Smallest amount we are sure of: the best single view of each item."""
        have = {}
        with self.lock:
            for view in self.d["locker"].values():
                for k, n in view["items"].items():
                    have[k] = max(have.get(k, 0), n)
            # The hideout prints exact totals, so they win until the locker is read again.
            seen = max((v["at"] for v in self.d["locker"].values()), default=0)
            for k, (n, at) in self.d["counts"].items():
                if at >= seen:
                    have[k] = n
        return have

    def locker_seen(self):
        return max((v["at"] for v in self.d["locker"].values()), default=None)

    def see_places(self, p):
        with self.lock:
            mine = self.d["places"]
            mine["lz"].update(p["lz"])
            mine["region"].update(p["region"])
            mine["base"] = p.get("base") or mine.get("base")
            for n in p["lz"]:
                mine["absent"].pop(n, None)
            for n in p["absent"]:
                mine["absent"][n] = mine["absent"].get(n, 0) + 1

    def see_panel(self, p, now=None):
        with self.lock:
            self.d["goals"][p["task"]] = p["goals"]
        if p["status"]:
            self.see_tasks({p["task"]: p["status"]}, now)

    def see_station(self, s, now=None):
        now = now or time.time()
        with self.lock:
            self.d["stations"][s["station"]] = {"next": s["level"], "at": now}
            for i, (n, _) in s["parts"].items():
                self.d["counts"][i] = [n, now]

    def one_name(self):
        """"Aquil" and "Chester" are Aquila and Winchester with a piece cut off: the longest name at a place stays."""
        for d in (self.d["outposts"], self.d["maybe"]):
            for n in [n for n in d if self._cut(n, d[n]["x"], d[n]["y"])]:
                del d[n]

    def _cut(self, name, x, y):
        return any(len(k) > len(name) and name.lower() in k.lower() and abs(o["x"] - x) <= 1 and abs(o["y"] - y) <= 1 for k, o in self.d["outposts"].items())

    def see_outposts(self, found, now=None):
        now = now or time.time()
        with self.lock:
            for name, (x, y, owner, left) in found.items():
                if self._cut(name, x, y):
                    continue
                old = self.d["outposts"].get(name) or self.d["maybe"].get(name)
                if not old or abs(old["x"] - x) > 1 or abs(old["y"] - y) > 1:       # new names count once read twice in the same place
                    self.d["maybe"][name] = {"x": x, "y": y, "at": now}
                    continue
                self.d["maybe"].pop(name, None)
                self.d["outposts"][name] = {"v": 2, "x": x, "y": y, "owner": owner, "at": now, "until": now + left if left else None}
                self.one_name()

    def see_fights(self, zones, now=None, keep=600):
        """Red circles on your map. One fight stays one entry while it lasts."""
        now, new = now or time.time(), 0
        with self.lock:
            log, me = self.d["fights"], self.d["position"]
            for x, y, r in zones:
                same = next((f for f in log if now - f["last"] < 600 and (f["x"] - x) ** 2 + (f["y"] - y) ** 2 < r * r), None)
                if same:
                    same["last"] = now
                    continue
                new += 1
                mine = bool(me and now - me["at"] < 60 and (me["x"] - x) ** 2 + (me["y"] - y) ** 2 < r * r)
                log.append({"x": x, "y": y, "r": r, "first": now, "last": now, "mine": mine})
            del log[:-keep]
        return new

    def see_position(self, pos, now=None, flew=False):
        now = now or time.time()
        with self.lock:
            old = self.d["position"]
            far = 97.5 * ((pos[0] - old["x"]) ** 2 + (pos[1] - old["y"]) ** 2) ** .5 if old else 0
            if not flew and far > 800 and far > 8 * (now - old["at"]):
                self.d["jumped"] = now              # nobody walks that fast: you died, or flew without a look at the map
            self.d["position"] = {"x": pos[0], "y": pos[1], "at": now}
