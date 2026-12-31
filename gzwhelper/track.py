"""Guesses where you are between two looks at your map.

The compass says where you look, the moving scene says which way and how fast
you go, and every time you open the map the true position replaces the guess
and corrects the helper's idea of your speed."""
from collections import Counter
from math import cos, hypot, log, radians, sin
from statistics import median
from threading import RLock
from time import time

CELL = 97.5                         # metres in one grid cell
WALK, RUN, PACE = 3.15, 4.95, 4.4   # metres a second, measured on a rebuilt walk; PACE until it is clear which
LINE = log(7)                       # the ground goes by faster than this when you run
MOVING = 6                          # pixels a second the scene shifts when you walk
TRUST = 150.0 ** 2                  # how many metres it takes to outweigh those speeds


class Tracker:
    def __init__(self, saved=None):
        saved = dict(saved or {})
        here = saved.pop("here", None)
        if saved.get("v") != 2:                         # learned by the older way of measuring: start over
            saved = {}
        self.d = {"v": 2, "num": 0.0, "den": 0.0, "checks": []} | saved
        self.fixed, self.lock, self.extra = None, RLock(), 0
        self.clear()
        if here and 0 <= time() - here[2] < 180:        # restarted a moment ago: carry on from there
            self.fixed, self.extra = tuple(here[:3]), here[3] + 20

    def clear(self):
        self.e = self.n = 0.0           # metres walked east and north
        self.walked = self.blind = 0.0
        self.heading = self.last = None
        self.looks, self.ground, self.way, self.go = [], [], 0, 0

    @property
    def factor(self):
        """Your own speed against the measured ones."""
        return min(max((TRUST + self.d["num"]) / (TRUST + self.d["den"]), .75), 1.3)

    def step(self, now, heading, move):
        """One look at the game view: the compass and hud.motion, None if unreadable."""
        with self.lock:
            self._step(now, heading, move)

    def _step(self, now, heading, move):
        dt = 0 if self.last is None else now - self.last
        self.last = now
        if heading is not None:
            self.heading, self.seen = heading, now
        if move is not None:
            self.looks = (self.looks + [(now, *move)])[-7:]
            if move[1] > MOVING and move[3]:
                self.ground = (self.ground + [(now, log(move[3]))])[-30:]
        if self.fixed is None or not 0 < dt < 30:
            return
        self.looks = [k for k in self.looks if now - k[0] < 1.6]
        if dt > 3 or self.heading is None or now - self.seen > 6 or not self.looks:
            self.blind, self.go = self.blind + dt, 0        # nothing to go by: don't make up a direction
            return
        self.go = int(median(k[2] for k in self.looks) > MOVING)       # one odd look changes nothing
        if not self.go:
            return
        # The keys only move you eight ways, so the looks vote for one of those.
        votes = Counter(round(k[1] / 45) * 45 % 360 for k in self.looks if k[2] > MOVING and k[3] > .35)
        if votes:
            self.way = votes.most_common(1)[0][0]
        went, a = dt * self.speed(now), radians(self.heading + self.way)
        self.e += went * sin(a)
        self.n += went * cos(a)
        self.walked += went

    def speed(self, now):
        g = [v for t, v in self.ground if now - t < 6]
        return PACE if len(g) < 3 else RUN if median(g) > LINE else WALK

    def fix(self, x, y, now):
        """Your map just showed where you really are."""
        with self.lock:
            self._fix(x, y, now)

    def _fix(self, x, y, now):
        if self.fixed and not self.extra:
            x0, y0, t0 = self.fixed
            dx, dy = (x - x0) * CELL, (y - y0) * CELL
            real, size = hypot(dx, dy), hypot(self.e, self.n)
            # Flights, respawns and mostly unseen walks teach nothing.
            if self.walked > 40 and real < 8 * (now - t0) and self.blind < .3 * (now - t0):
                g = self.guess()
                off = hypot(g["x"] - x, g["y"] - y) * CELL
                self.d["checks"] = (self.d["checks"] + [[round(off), g["walked"], round(now)]])[-20:]
                if real > 60 and size > 40:
                    pull = (dx * self.e + dy * self.n) / size ** 2
                    if .6 < pull < 1.7 and (dx * self.e + dy * self.n) / (real * size) > .85:
                        self.d["num"] = .8 * self.d["num"] + pull * size ** 2
                        self.d["den"] = .8 * self.d["den"] + size ** 2
        self.clear()
        self.fixed, self.extra = (x, y, now), 0

    def hint(self, x, y, now, loose=6):
        """You are standing at something whose place is known. Good enough to
        stop drifting, too loose to learn your speed from."""
        with self.lock:
            looks, ground, heading, last = self.looks, self.ground, self.heading, self.last
            self.clear()
            self.looks, self.ground, self.heading, self.last, self.seen = looks, ground, heading, last, now
            self.fixed, self.extra = (x, y, now), loose

    def saved(self):
        """What to remember through a restart."""
        g = self.live()
        return dict(self.d, here=[g["x"], g["y"], time(), g["off"]]) if g else dict(self.d)

    def live(self):
        """Just what the moving dot needs, many times a second."""
        with self.lock:
            g = self.guess()
            return g and dict(g, moving=self.go)

    def guess(self):
        if not self.fixed:
            return None
        x, y, t = self.fixed
        f = self.factor
        m = self.walked * f
        share = .2
        past = sorted(c[0] / max(c[1], 50) for c in self.d["checks"])
        if len(past) >= 4:                  # how far off it really was for you, nearly always
            share = min(max(past[int(.8 * (len(past) - 1))], .08), .6)
        return {"x": round(x + self.e * f / CELL, 4), "y": round(y + self.n * f / CELL, 4),
                "off": round(self.extra + 8 + share * m + 2 * min(self.blind, 120)), "walked": round(m), "since": t,
                "heading": None if self.heading is None else round(self.heading, 1), "lost": self.blind > 60}
