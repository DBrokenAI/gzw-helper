"""Friendly players the game itself shows you: squares above your compass with the metres to them, and the same
squares on your open map. Blue is your faction, green your squad. Only what is on your screen, and only friends."""
from math import atan2, degrees, hypot

CELL = 97.5                 # metres in one grid cell
RUN = 7.0                   # metres a second a friend may move between two looks
KEEP = 75                   # seconds a friend stays on the map without being seen
VIEW = 33                   # degrees to each side that the compass shows with a distance


def angle(a, b):
    return (a - b + 180) % 360 - 180


class Friends:
    def __init__(self):
        self.all, self.n = [], 0

    def _new(self, x, y, now, off, kind, sure):
        self.n += 1
        self.all.append({"id": self.n, "x": x, "y": y, "at": now, "off": off, "kind": kind, "seen": 2 if sure else 1, "gone": 0})

    def _match(self, spots, now, slack):
        """Pairs what is seen now with who was there before, the closest first: [(spot, friend or None)]."""
        pairs = sorted((hypot(s[0] - f["x"], s[1] - f["y"]) * CELL, i, j) for i, s in enumerate(spots) for j, f in enumerate(self.all) if s[3] == f["kind"])
        got, used = {}, set()
        for d, i, j in pairs:
            if i not in got and j not in used and d <= RUN * max(now - self.all[j]["at"], 0) + slack + .05 * spots[i][4]:
                got[i] = j
                used.add(j)
        return [(s, self.all[got[i]] if i in got else None) for i, s in enumerate(spots)]

    def see(self, me, heading, spots, now):
        """One look at the compass. me: where you are (x, y). spots: [(x, y, how sure in metres, kind, metres away)]."""
        was = list(self.all)
        hit = set()
        for (x, y, off, kind, _), f in self._match(spots, now, 15):
            if f:
                hit.add(f["id"])
                f.update(x=x, y=y, at=now, off=off, seen=f["seen"] + 1, gone=0)
            else:
                self._new(x, y, now, off, kind, False)
        for f in was:                       # you look right at where somebody was, and nobody is there
            if f["id"] not in hit and heading is not None:
                dx, dy = f["x"] - me[0], f["y"] - me[1]
                if hypot(dx, dy) * CELL > 25 and abs(angle(degrees(atan2(dx, dy)), heading)) < VIEW - 8:
                    f["gone"] += 1
        self._tidy(now)

    def on_map(self, spots, kind, now, view=None):
        """Your open map shows them exactly. view: the part of the map you see (x0, x1, y0, y1): who is not there has left."""
        hit = set()
        for (x, y, off, *_), f in self._match([(x, y, 5, kind, 0) for x, y in spots], now, 60):
            if f:
                hit.add(f["id"])
                f.update(x=x, y=y, at=now, off=off, seen=max(2, f["seen"]), gone=0)
            else:
                self._new(x, y, now, off, kind, True)
                hit.add(self.n)
        if view:
            x0, x1, y0, y1 = view
            self.all = [f for f in self.all if f["id"] in hit or f["kind"] != kind or not (x0 < f["x"] < x1 and y0 < f["y"] < y1)]
        self._tidy(now)

    def _tidy(self, now):
        # One look may be a misread number: it has to come back within a few seconds.
        self.all = sorted((f for f in self.all if f["gone"] < 3 and now - f["at"] < (KEEP if f["seen"] > 1 else 5)), key=lambda f: -f["at"])[:40]

    def clear(self):
        self.all = []

    def view(self, now):
        return [{"id": f["id"], "x": round(f["x"], 3), "y": round(f["y"], 3), "kind": f["kind"], "ago": round(now - f["at"], 1),
                 "off": round(f["off"] + 2.5 * max(now - f["at"] - 1, 0))} for f in self.all if f["seen"] > 1 and now - f["at"] < KEEP]
