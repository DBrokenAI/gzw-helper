"""What the helper remembers between looks. Saved to data/state.json."""
import json
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path

from rapidfuzz import fuzz

from .match import BASES


def at_base(x, y, r):
    """The game always draws a red circle around another faction's base camp: that is no fight."""
    return r < 1.8 and any((x - bx) ** 2 + (y - by) ** 2 < 1.2 ** 2 for _, bx, by in BASES.values())


class State:
    def __init__(self, path):
        self._lists = {}                # what was read of each region's list while you scroll
        self._absent = {}               # quests missing from the lists on your map, and how many looks in a row
        self._scroll, self.names = None, {}          # the same of the whole list, and the quests' names
        self._map = {}                  # what the last looks at your map said of each quest
        self.path, self.lock, self._written = Path(path), threading.RLock(), None
        self.d = {"tasks": {}, "locker": {}, "keys": {}, "position": None, "faction": None, "fixes": {}, "fights": [], "goals": {}, "stations": {}, "counts": {}, "outposts": {}, "maybe": {}, "doubt": {}, "places": {"lz": {}, "region": {}, "absent": {}}}
        if self.path.exists():
            try:
                self.d.update(json.loads(self.path.read_text("utf8")))
            except (ValueError, OSError):
                self.path.replace(self.path.with_suffix(".broken"))

        for name in [n for n in self.d["outposts"] if n.startswith(("Base", "Pickup")) or n == "Camp"]:       # your own base camp was once taken for an outpost
            self.d["outposts"].pop(name, None)
        self.d["fights"] = [f for f in self.d["fights"] if not at_base(f["x"], f["y"], f["r"])]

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
                elif now > self.d["doubt"].get(tid, now):
                    self.d["doubt"].pop(tid, None)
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

    def see_lists(self, lists, kind, now=None):
        """The lists on the left of your map: what should be on one and is not, three looks in a row, you no longer have.
        kind: {quest: "hideout" or "contracts"}. Returns the ones let go."""
        now, out = now or time.time(), set()
        with self.lock:
            for k, (found, all_on, all_free) in lists.items():
                out |= {t for t, v in self.d["tasks"].items() if kind.get(t) == k and t not in found and (v["status"] == "active" and all_on or v["status"] == "available" and all_free)}
            if not lists:
                return []
            self._absent = {t: self._absent.get(t, (0, 0)) for t in out}
            gone = []
            for t, (n, last) in self._absent.items():
                if now - last >= 1.5:
                    self._absent[t] = n + 1, now
                if self._absent[t][0] >= 3:
                    gone.append(t)
            for t in gone:
                if self.d["tasks"][t]["status"] == "active":
                    self.see_tasks({t: "off"}, now)
                else:
                    del self.d["tasks"][t]
                self._absent.pop(t)
        return gone

    def see_groups(self, groups, region, now=None):
        """The game says how many quests each region has. Once that many were read while you scroll, any other
        quest remembered there is gone from your list. region: {task: its region in the guide}. Returns the ones let go."""
        return self.see_list({"groups": groups, "top": False, "end": False, "bad": False}, region, now)

    def see_list(self, view, region, now=None):
        """One view of your Tasks while you scroll. A region counts as read when as many quests were seen as its heading
        says. A region you have nothing in any more has no heading at all, so once everything from the top down to the
        finished quests went by, whatever was not in it is gone too."""
        now, gone = now or time.time(), []
        with self.lock:
            s = self._scroll
            if not s or now - s["at"] > 60:                     # you opened your Tasks anew
                s = self._scroll = {"since": now, "at": now, "last": set(), "mine": set(), "top": False, "end": False, "bad": False, "full": False}
                self._lists = {}
            s["at"] = now
            here = {("head", g[0]) for g in view["groups"] if g[0]} | {t for g in view["groups"] for t in g[2]}
            if here:
                if not here & s["last"]:                        # scrolled so fast that something in between was not seen
                    s.update(top=False, end=False, bad=False, seen=set())
                s["last"] = here
                s["seen"] = s.get("seen", set()) | {h[1] for h in here if isinstance(h, tuple)}
                for k in ("top", "end", "bad"):
                    s[k] = s[k] or view[k]
            for name, n, ids, *odd in view["groups"]:
                odd = {o.strip().lower() for o in (odd[0] if odd else ())}
                s["mine"].update(ids)
                if name is None:                # heading out of view: they belong where they were last listed
                    for t in ids:
                        g = self._lists.get(self.d["tasks"].get(t, {}).get("list") or region.get(t))
                        if g:
                            g["ids"].add(t)
                            g["at"] = now
                    above = next((g for g in self._lists.values() if g["ids"] & set(ids)), None)
                    if odd and above:
                        above["odd"] |= odd
                    continue
                g = self._lists.get(name)
                if not g or g["n"] != n:
                    g = self._lists[name] = {"n": n, "ids": set(), "odd": set()}
                g["ids"].update(ids)
                g["odd"] |= odd
                g["at"] = now
                for t in ids:
                    self.d["tasks"].setdefault(t, {"status": "seen", "at": now})["list"] = name
            done = {k for k, g in self._lists.items() if len(g["ids"]) + len(g["odd"]) == g["n"]}
            odd = {o for g in self._lists.values() for o in g["odd"]}
            s["full"] = bool(s["top"] and s["end"] and not s["bad"] and s.get("seen") and s["seen"] <= done)
            for t, v in list(self.d["tasks"].items()):
                at = v.get("list", region.get(t))
                if t in s["mine"] or v["at"] >= s["since"] or v["status"] not in ("active", "available", "seen") or not (s["full"] or at in done and self._lists[at]["at"] == now):
                    continue
                if any(SequenceMatcher(None, o, self.names.get(t, t.replace("-", " ")).lower()).ratio() > .45 for o in odd):
                    continue                                    # it may well be the name that could not be read
                del self.d["tasks"][t]
                for k in ("fixes", "goals", "doubt"):
                    self.d.setdefault(k, {}).pop(t, None)
                gone.append(t)
            if s["full"]:
                self.d["list_full"] = now
                for t in s["mine"]:
                    self.d["doubt"].pop(t, None)
        return gone

    def on_list(self):
        """The quests seen among your own while you scroll through Tasks just now."""
        return self._scroll["mine"] if self._scroll and time.time() - self._scroll["at"] < 60 else set()

    def scrolled(self):
        """How far the reading of your Tasks is: {"regions": [[name, seen, of]], "full"}, or None when you are not at it."""
        with self.lock:
            s = self._scroll
            if not s or time.time() - s["at"] > 25:
                return None
            return {"regions": [[k, min(len(g["ids"]) + len(g["odd"]), g["n"]), g["n"]] for k, g in self._lists.items()], "top": s["top"], "end": s["end"], "full": s["full"]}

    def doubts(self, ids, now=None):
        """You died, and most quests fail with that. The game says it nowhere, so these count as not certain until seen again."""
        now = now or time.time()
        with self.lock:
            self.d["doubt"].update({t: now for t in ids if self.status(t) == "active"})

    def sure(self):
        """You say that you still have them all."""
        with self.lock:
            self.d["doubt"] = {}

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
            for k, v in self.d["keys"].items():         # keys sit in holders and bags the locker never shows
                if v["have"]:
                    have[k] = max(have.get(k, 0), 1)
                elif v["at"] >= seen:                   # you said it is gone, and the locker was not read since
                    have.pop(k, None)
        return have

    def own_key(self, item, have=True, by="you", now=None):
        with self.lock:
            self.d["keys"][item] = {"have": bool(have), "at": now or time.time(), "by": by}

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

    def twins(self, name):
        """"Gladiatof" is Gladiator with a letter misread: of two such names at one place the one read most stays."""
        l, me = self.d["outposts"], self.d["outposts"].get(name)
        for k in [k for k, o in l.items() if me and k != name and abs(o["x"] - me["x"]) < .5 and abs(o["y"] - me["y"]) < .5 and fuzz.ratio(k, name) >= 75]:
            if name in l:
                del l[k if l[k].get("n", 0) <= me["n"] else name]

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
                self.d["outposts"][name] = {"v": 2, "x": x, "y": y, "owner": owner, "at": now, "until": now + left if left else None, "n": old.get("n", 0) + 1}
                self.one_name()
                self.twins(name)

    def see_fights(self, zones, now=None, keep=600):
        """Red circles on your map. One fight stays one entry while it lasts."""
        now, new = now or time.time(), 0
        with self.lock:
            log, me = self.d["fights"], self.d["position"]
            for x, y, r in zones:
                if at_base(x, y, r):
                    continue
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
