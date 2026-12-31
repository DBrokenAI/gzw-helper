"""Guesses where you are between two looks at your map.

The compass says where you look, the moving scene says which way and how fast
you go, and every time you open the map the true position replaces the guess
and teaches the helper how you move (learn.py)."""
from collections import Counter
from math import floor, hypot, log
from statistics import median
from threading import RLock
from time import time

from . import learn
from .learn import PACE, RUN, WALK  # noqa: F401

CELL = 97.5                         # metres in one grid cell
LINE = log(7)                       # the ground goes by faster than this when you run
MOVING = 6                          # pixels a second the scene shifts when you walk
CRUISE, BRAKE = 45.0, 15.0         # a helicopter's metres a second, and the seconds it slows down at the end; from a recorded flight
COAST = 10                          # seconds you may be carried on the way you were going when the picture says nothing
TRUST = 150.0 ** 2                  # how many metres it takes to outweigh those speeds


def to_go(left):
    """Metres a helicopter still has to fly this many seconds before it lands."""
    return CRUISE * (left - BRAKE / 2) if left > BRAKE else CRUISE / 2 / BRAKE * max(left, 0) ** 2


class Tracker:
    def __init__(self, saved=None):
        saved = dict(saved or {})
        here = saved.pop("here", None)
        if saved.get("v") != 2:                         # learned by the older way of measuring: start over
            saved = {}
        self.d = {"v": 2, "num": 0.0, "den": 0.0, "checks": [], "legs": [], "model": None, "score": None} | saved
        self.fixed, self.lock, self.extra, self.landed = None, RLock(), 0, None
        self.clear()
        if here and 0 <= time() - here[2] < 180:        # restarted a moment ago: carry on from there
            self.fixed, self.extra = tuple(here[:3]), here[3] + 20
            self.blind = 999 if here[4:] == [True] else 0.0

    def clear(self):
        self.bins, self.blind = {}, 0.0         # seconds moved each way, by how fast the ground went by
        self.course = None
        self.heading = self.last = self.flight = None
        self.looks, self.ground, self.way, self.go = [], [], 0, 0

    @property
    def factor(self):
        """Your own speed against the measured ones."""
        return min(max((TRUST + self.d["num"]) / (TRUST + self.d["den"]), .75), 1.3)

    @property
    def how(self):
        """The settings in use: learned from your walks, or the measured ones at your speed."""
        return self.d["model"] or learn.scaled(self.factor)

    @property
    def walked(self):
        return learn.went(self.how, self.bins)[1]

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
        self._air(now)
        if self.flight or self.fixed is None or not 0 < dt < 30 or now < self.fixed[2]:
            return
        self.looks = [k for k in self.looks if now - k[0] < 1.6]
        if dt > 3 or self.heading is None or now - self.seen > 6 or not self.looks:
            if self.course and now - self.course[0] < COAST:        # walking on, if your walks show that helps
                learn.add(self.bins, "c", min(dt, COAST), *self.course[1:])
            self.blind, self.go = self.blind + dt, 0        # nothing to go by: don't make up a direction
            return
        self.go = int(median(k[2] for k in self.looks) > MOVING)       # one odd look changes nothing
        if not self.go:
            self.course = None
            return
        # The keys only move you eight ways, so the looks vote for one of those.
        votes = Counter(round(k[1] / 45) * 45 % 360 for k in self.looks if k[2] > MOVING and k[3] > .35)
        if votes:
            self.way = votes.most_common(1)[0][0]
        self.course = now, self.heading + self.way, self.heading
        learn.add(self.bins, self.rate(now), dt, *self.course[1:])

    def rate(self, now):
        """How fast the ground goes by, in steps around the line between walking and running."""
        g = [v for t, v in self.ground if now - t < 6]
        return "?" if len(g) < 3 else min(max(floor((median(g) - LINE) * 8 - 1e-9), -12), 12)

    def fix(self, x, y, now):
        """Your map just showed where you really are."""
        with self.lock:
            new = self._fix(x, y, now)
            legs, had = self.d["legs"], self.d["model"]
        if new:                             # outside the lock, so the dot keeps moving
            model, plain, mine = learn.learn(legs, had)
            with self.lock:
                self.d["model"], self.d["score"] = model, plain and [plain, mine]

    def _fix(self, x, y, now):
        new = False
        if self.fixed and not self.extra:
            x0, y0, t0 = self.fixed
            dx, dy = (x - x0) * CELL, (y - y0) * CELL
            at = learn.went(learn.PLAIN, self.bins)[0]
            real, size, took = hypot(dx, dy), abs(at), now - t0
            if real > 40 and sum(b[4] for b in self.bins.values()) > 10 and real < 8 * took and self.blind < .5 * took:
                leg = {"at": round(now), "to": [round(dx, 1), round(dy, 1)], "bins": {k: [round(v, 2) for v in b] for k, b in self.bins.items()}}
                self.d["legs"], new = (self.d["legs"] + [leg])[-learn.KEEP:], True
            # Flights, respawns and mostly unseen walks teach nothing.
            if self.walked > 40 and real < 8 * (now - t0) and self.blind < .3 * (now - t0):
                g = self.guess()
                off = hypot(g["x"] - x, g["y"] - y) * CELL
                self.d["checks"] = (self.d["checks"] + [[round(off), g["walked"], round(now)]])[-20:]
                if real > 60 and size > 40:
                    pull = (dx * at.real + dy * at.imag) / size ** 2
                    if .6 < pull < 1.7 and (dx * at.real + dy * at.imag) / (real * size) > .85:
                        self.d["num"] = .8 * self.d["num"] + pull * size ** 2
                        self.d["den"] = .8 * self.d["den"] + size ** 2
        self.clear()
        self.fixed, self.extra = (x, y, now), 0
        return new

    def fly(self, x, y, now, left, to, guess=False):
        """You are in a helicopter at x, y that lands in `left` seconds. `to` is
        (name, x, y), or None if that place is not known. guess: worked out, not read off your map."""
        with self.lock:
            heading, last, seen = self.heading, self.last, getattr(self, "seen", now)
            self.clear()
            self.heading, self.last, self.seen = heading, last, seen
            self.fixed, self.extra, self.landed = (x, y, now), 60, None
            self.flight = {"x": x, "y": y, "at": now, "end": now + max(left, 1), "to": to, "guess": guess}

    def _air(self, now):
        """Lands you when the flight's time is up."""
        f = self.flight
        if f and now >= f["end"]:
            heading, last, seen = self.heading, self.last, self.seen
            self.clear()
            self.heading, self.last, self.seen = heading, last, seen
            if f["to"]:
                self.landed = f["to"][1:]
                self.fixed, self.extra = (*self.landed, f["end"] + 2), 60 if f["guess"] else 30       # a moment to get out
            else:
                self.fixed, self.extra, self.blind = (f["x"], f["y"], f["end"]), 60, 999     # somewhere else by now

    def lose(self):
        """The game was closed: you may be anywhere when it is back."""
        with self.lock:
            if self.fixed:
                at = self.guess()
                self.clear()
                self.fixed, self.blind = (at["x"], at["y"], self.fixed[2]), 999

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
        return dict(self.d, here=[g["x"], g["y"], time(), g["off"], g["lost"]]) if g else dict(self.d)

    def live(self):
        """Just what the moving dot needs, many times a second."""
        with self.lock:
            g = self.guess()
            return g and dict(g, moving=1 if self.flight else self.go)

    def guess(self, now=None):
        with self.lock:
            now = now or time()
            self._air(now)
            f = self.flight
            if not f:
                return self._guess()
            x, y, to = f["x"], f["y"], f["to"]
            if to:
                part = 1 - to_go(f["end"] - now) / to_go(f["end"] - f["at"])
                x, y = x + (to[1] - x) * part, y + (to[2] - y) * part
            return {"x": round(x, 4), "y": round(y, 4), "off": 300 if f["guess"] else 80, "walked": 0, "since": f["end"], "heading": self.heading and round(self.heading, 1), "lost": False,
                    "flying": {"to": to and to[0], "x": to and to[1], "y": to and to[2], "guess": f["guess"], "left": max(0, round(f["end"] - now))}}

    def _guess(self):
        if not self.fixed:
            return None
        x, y, t = self.fixed
        at, m = learn.went(self.how, self.bins)
        share = .2
        past = sorted(c[0] / max(c[1], 50) for c in self.d["checks"])
        if len(past) >= 4:                  # how far off it really was for you, nearly always
            share = min(max(past[int(.8 * (len(past) - 1))], .08), .6)
        return {"x": round(x + at.real / CELL, 4), "y": round(y + at.imag / CELL, 4),
                "off": round(self.extra + 8 + share * m + 2 * min(self.blind, 120)), "walked": round(m), "since": t,
                "heading": None if self.heading is None else round(self.heading, 1), "lost": self.blind > 60}
