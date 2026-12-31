"""What the helper remembers between looks. Saved to data/state.json."""
import json
import threading
import time
from pathlib import Path


class State:
    def __init__(self, path):
        self.path, self.lock = Path(path), threading.RLock()
        self.d = {"tasks": {}, "locker": {}, "position": None, "faction": None, "fixes": {}, "fights": [], "goals": {}, "stations": {}, "counts": {}, "outposts": {}, "maybe": {}, "places": {"lz": {}, "region": {}, "absent": {}}}
        if self.path.exists():
            try:
                self.d.update(json.loads(self.path.read_text("utf8")))
            except (ValueError, OSError):
                self.path.replace(self.path.with_suffix(".broken"))

        for name in [n for n in self.d["outposts"] if n.startswith("Base") or n == "Camp"]:       # your own base camp was once taken for an outpost
            self.d["outposts"].pop(name, None)

    def save(self):
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), "utf8")
            tmp.replace(self.path)

    def see_tasks(self, found, now=None):
        now = now or time.time()
        with self.lock:
            for tid, status in found.items():
                old = self.d["tasks"].get(tid, {})
                if status == "seen":      # name visible but no status word: keep what we knew
                    status = old.get("status", "seen")
                if old.get("status") != status:
                    self.d["fixes"].pop(tid, None)   # the game moved on, so an old correction lapses
                self.d["tasks"][tid] = {"status": status, "at": now}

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

    def see_outposts(self, found, now=None):
        now = now or time.time()
        with self.lock:
            for name, (x, y, owner, left) in found.items():
                old = self.d["outposts"].get(name) or self.d["maybe"].get(name)
                if not old or abs(old["x"] - x) > 1 or abs(old["y"] - y) > 1:       # new names count once read twice in the same place
                    self.d["maybe"][name] = {"x": x, "y": y, "at": now}
                    continue
                self.d["maybe"].pop(name, None)
                self.d["outposts"][name] = {"v": 2, "x": x, "y": y, "owner": owner, "at": now, "until": now + left if left else None}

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

    def see_position(self, pos, now=None):
        with self.lock:
            self.d["position"] = {"x": pos[0], "y": pos[1], "at": now or time.time()}
