"""Guesses where you are between two looks at your map.

The compass says where you look, the moving scene says which way and how fast
you go. The distance the compass shows to your pin or landing zone pulls the guess
back to where you are (mark), and every time you open the map the true position
replaces it. Both teach the helper how you move (learn.py)."""
from collections import Counter, deque
from math import atan2, degrees, floor, hypot, log, radians
from statistics import median
from threading import RLock
from time import time

import numpy as np

from . import learn
from .learn import PACE, RUN, WALK  # noqa: F401

CELL = 97.5                         # metres in one grid cell
LINE = log(7)                       # the ground goes by faster than this when you run
MOVING = 6                          # pixels a second the scene shifts when you walk
CRUISE, BRAKE = 45.0, 15.0         # a helicopter's metres a second, and the seconds it slows down at the end; from a recorded flight
COAST = 10                          # seconds you may be carried on the way you were going when the picture says nothing
PATCHY = .5                         # m² a metre of walking adds by chance: 7 m after 100 m
PACE_DRIFT, TURN_DRIFT = .05 ** 2 / 100, .05 ** 2 / 100      # how fast the share your steps are off by, and their direction, change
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
        self.fixed, self.lock, self.extra, self.landed, self.taught = None, RLock(), 0, None, 0
        self.odo, self.news = [int(time()) % 10 ** 8, 0.0, 0.0, 0.0], deque(maxlen=12)            # for the squad: this walk, metres east and north, seconds unseen, and what showed where you are
        self.told = 0.0
        self.nudged = 0.0, 0.0                  # how far the compass has moved the guess, in cells: that is no walking
        self.clear()
        if here and 0 <= time() - here[2] < 180:        # restarted a moment ago: carry on from there
            self.fixed, self.extra = tuple(here[:3]), here[3] + 20
            self.blind = 999 if here[4:] == [True] else 0.0

    def clear(self):
        self.bins, self.blind = {}, 0.0         # seconds moved each way, by how fast the ground went by
        self.leg = None                         # the walk since the last sure place, kept apart to learn from
        self.met = 0.0                          # last time a teammate in sight put you right
        self.cov, self.odd, self.marked = None, 0, 0.0      # how sure the start is, readings that do not fit, last one that did
        self._used = None                       # the last distance that moved the guess: what it was to, metres, steps since this walk began
        self.spot = None                        # a pin nobody saw on the map: where it must be, in metres; then cov has two more rows
        self.bias = 0.0, 0.0                    # how far off your steps are right now: pace (share) and direction (radians)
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
                self._add("c", min(dt, COAST), *self.course[1:])
            self.odo[3] += dt
            self.blind, self.go = self.blind + dt, 0        # nothing to go by: don't make up a direction
            if self.leg:
                self.leg["blind"] += dt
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
        self._add(self.rate(now), dt, *self.course[1:])

    def _walk_on(self):
        """Another walk begins, somewhere else: what came before says nothing about it."""
        self.odo = [self.odo[0] + 1, 0.0, 0.0, 0.0]

    def _tell(self, kind, *what):
        self.news.append([kind, self.odo[0], self.odo[1], self.odo[2], *what])

    def adopt(self, z, C, now):
        """What your whole squad knows about where you are, when that is clearly more than your own steps say."""
        with self.lock:
            if not self.fixed or self.flight:
                return False
            p, own = self._ahead()
            if np.trace(C[:2, :2]) > .8 * np.trace(own[:2, :2]) and self.blind <= 60:
                return False
            if np.trace(C[:2, :2]) > 2 * 200 ** 2:          # nobody knows
                return False
            a, b = z[:2] / CELL
            self.cov, self.spot, self.bias = C, None, (float(z[2]), float(z[3]))
            self.bins, self.extra, self.blind, self.met = {}, 0, 0.0, now
            self.fixed = float(a), float(b), self.fixed[2]
            self.nudged = tuple(round(v + float(m) / CELL, 4) for v, m in zip(self.nudged, z[:2] - p))
            return True

    def _add(self, *what):
        one = {}
        learn.add(one, *what)
        d = learn.went(self.how, one)[0]
        self.odo[1], self.odo[2] = self.odo[1] + d.real, self.odo[2] + d.imag
        learn.add(self.bins, *what)
        if self.leg:
            learn.add(self.leg["bins"], *what)

    def _start(self, x, y, now):
        self.leg = {"from": (x, y, now), "bins": {}, "blind": 0.0}

    def _ahead(self):
        """Where you are now and how sure that is: (metres east and north, covariance of [east, north, pace, turn]).
        pace and turn are how far off your steps are right now, as a share and in radians: they last a while, so
        what one reading shows about them also helps the next hundred metres."""
        a, m = learn.went(self.how, self.bins)
        s, turn = self.bias
        e = a * np.exp(-1j * turn)
        d, off = e * (1 + s), self._share() / 1.3
        P = np.diag([((self.extra + 8) / 1.3) ** 2] * 2 + [off ** 2, (.5 * off) ** 2]) if self.cov is None else self.cov
        F = np.eye(len(P))
        F[:2, 2], F[:2, 3] = (e.real, e.imag), (d.imag, -d.real)
        Q = np.diag([.5 + PATCHY * m + 4 * min(self.blind, 120) ** 2] * 2 + [PACE_DRIFT * m, TURN_DRIFT * m] + [0] * (len(P) - 4))
        return np.array([self.fixed[0] * CELL + d.real, self.fixed[1] * CELL + d.imag]), F @ P @ F.T + Q

    def mark(self, x, y, metres, now, way=None, sure=None, loose=5):
        """The compass says how far it is to something at x, y, and, while it is in sight, which way it lies
        (degrees, and how sure those are). Pulls the guess to where both agree, as far as the guess is unsure.
        False when it cannot be true. loose: how exact the place of that thing is, in metres."""
        with self.lock:
            if not self.fixed or self.flight or metres < 15:
                return False
            # Standing still you see the same number again and again. That is one reading, not many that agree.
            u, here = self._used, (x, y, way is None)
            if u and not self.blind and u[0][:2] == here[:2] and (way is None or not u[0][2]) and abs(metres - u[1]) < 6 and hypot(self.odo[1] - u[2], self.odo[2] - u[3]) < 6:
                self.odd, self.marked = 0, now
                return True
            if not self._toward(np.array([x, y]) * CELL, metres, now, way, sure, loose):
                return False
            self._used = here, metres, self.odo[1], self.odo[2]
            self._tell("k", x, y, metres, way, sure, loose)
            x, y, _ = self.fixed
            off = self._off(self.cov)
            new = off < 16 and self._walked(x, y, now)
            if off < 16 and not self.leg:
                self._start(x, y, now)
            legs, had = self.d["legs"], self.d["model"]
        if new:
            self._learn(legs, had)
        return True

    def place(self, x, y, metres, now, way, sure):
        """Readings of a waypoint whose place is certain keep saying that you are somewhere else: then you are there."""
        t = radians(way)
        self.hint(x - np.sin(t) * metres / CELL, y - np.cos(t) * metres / CELL, now, max(8, 1.3 * metres * radians(sure)))

    def _toward(self, goal, metres, now, way, sure, loose):
        """Moves the guess to where a reading agrees with it. goal: the place read, in metres, or None for self.spot,
        whose own place is then pulled along as far as that is the unsure one."""
        p, C = self._ahead()
        n, own = len(C), goal is None
        z0 = np.array([*p, *self.bias, *(self.spot if n > 4 else [])])
        z = z0.copy()
        for _ in range(4):                          # the circle bends: look again from the new place
            v = (z[4:] if own else goal) - z[:2]
            r = max(hypot(*v), 1.0)
            H, miss, R = [np.zeros(n)], [metres - r], [loose ** 2 + 4]
            H[0][:2] = -v / r
            if way is not None:
                H.append(np.zeros(n))
                H[1][:2] = -v[1] / r ** 2, v[0] / r ** 2
                miss.append(radians((way - degrees(atan2(v[0], v[1])) + 180) % 360 - 180))
                R.append(radians(sure) ** 2 + (loose / r) ** 2)
            H, R = np.array(H), np.diag(R)
            if own:
                H[:, 4:] = -H[:, :2]
            K = C @ H.T @ np.linalg.inv(H @ C @ H.T + R)
            z = z0 + K @ (np.array(miss) + H @ (z - z0))
        D = (np.eye(n) - K @ H) @ C
        v = (z0[4:] if own else goal) - p
        far = max(hypot(*v), 1.0)
        h = np.zeros(n)
        h[:2] = v / far
        if own:
            h[4:] = -h[:2]
        if (metres - far) ** 2 > 12 * (h @ C @ h + R[0, 0]) or hypot(*(z - z0)[:2]) ** 2 > 16 * np.trace(C[:2, :2]):
            self.odd += 1
            return False
        self._settle(z, D)
        t0 = self.fixed[2]
        self.odd, self.bins, self.extra, self.marked = 0, {}, 0, now
        self.blind = 0.0                    # what was missed is in cov by now: counted once, not at every reading
        x, y = z[:2] / CELL
        self.fixed = float(x), float(y), t0          # the time stays that of your last map check: nothing jumped
        self.nudged = tuple(round(a + float(b) / CELL, 4) for a, b in zip(self.nudged, z[:2] - p))
        return True

    def beside(self, x, y, metres, way, sure, off, now):
        """A teammate in sight: the compass says how far and which way they are, and their helper says where (x, y, within
        off metres). Whoever knows better helps the other. Both of you do this all the time with the same knowledge, so it is
        never counted as new (covariance intersection): together you end up as sure as the better one, not surer.
        Returns whether the two can be true together."""
        with self.lock:
            if not self.fixed or self.flight:
                return False
            p, C = self._ahead()
            n, t = len(C), radians(way)
            u, side = np.array([np.sin(t), np.cos(t)]), np.array([np.cos(t), -np.sin(t)])
            R = np.eye(2) * ((off + 4) / 1.3) ** 2 + 4 * np.outer(u, u) + (metres * radians(sure)) ** 2 * np.outer(side, side)
            miss = np.array([x, y]) * CELL - metres * u - p
            if miss @ np.linalg.inv(C[:2, :2] + R) @ miss > 14:
                return False
            z, best = np.array([*p, *self.bias, *(self.spot if n > 4 else [])]), None
            for w in (.02, .1, .2, .35, .5, .65, .8, .9):
                P = C / w
                K = P[:, :2] @ np.linalg.inv(P[:2, :2] + R / (1 - w))
                D = P - K @ P[:2, :]
                if best is None or np.trace(D[:2, :2]) < np.trace(best[1][:2, :2]):
                    best = z + K @ miss, D
            if np.trace(best[1][:2, :2]) > .85 * np.trace(C[:2, :2]):       # you know it as well yourself
                return True
            z, D = best
            self._settle(z, D)
            self.bins, self.extra, self.blind, self.met = {}, 0, 0.0, now
            a, b = z[:2] / CELL
            self.fixed = float(a), float(b), self.fixed[2]
            self.nudged = tuple(round(v + float(m) / CELL, 4) for v, m in zip(self.nudged, z[:2] - p))
            return True

    def sight(self, metres, now, way=None, sure=None):
        """A pin is above the compass, but nobody saw where it was put on the map. The first look says where it must be,
        as well as the helper knows where you are; from then on it keeps your steps from adding up mistakes."""
        with self.lock:
            if not self.fixed or self.flight or metres < 15 or self.blind > 60:
                return False
            if self.spot is not None:
                if self._toward(None, metres, now, way, sure, 1):
                    return True
                if self.odd < 6:
                    return False
                self.cov, self.spot, self.odd = self.cov[:4, :4], None, 0       # it was moved: start over with the new one
            if way is None:
                return False
            p, C = self._ahead()
            t = radians(way)
            u, side = np.array([np.sin(t), np.cos(t)]), np.array([np.cos(t), -np.sin(t)])
            J = np.vstack([np.eye(4), np.eye(4)[:2]])
            P = J @ C @ J.T
            P[4:, 4:] += 5 * np.outer(u, u) + (metres * radians(sure)) ** 2 * np.outer(side, side)
            self.cov, self.spot, self.bins, self.extra = (P + P.T) / 2, p + metres * u, {}, 0
            self.fixed = float(p[0] / CELL), float(p[1] / CELL), self.fixed[2]
            self.blind = 0.0
            return True

    def _known(self, x, y):
        """The unseen pin, once your map says where you are: (place, how sure), to keep for the next walk."""
        if self.spot is None or self.flight:
            return None
        p, C = self._ahead()
        K = C[4:, :2] @ np.linalg.inv(C[:2, :2] + np.eye(2) * (8 / 1.3) ** 2)
        D = C[4:, 4:] - K @ C[:2, 4:]
        return self.spot + K @ (np.array([x, y]) * CELL - p), (D + D.T) / 2

    def fits(self, places, metres, loose=10):
        """Which of these places can be that far away: [(x, y)]."""
        with self.lock:
            if not self.fixed or self.flight:
                return []
            p, C = self._ahead()
            out = []
            for x, y in places:
                v = np.array([x, y]) * CELL - p
                r = max(hypot(*v), 1.0)
                if (metres - r) ** 2 < 9 * (v @ C[:2, :2] @ v / r ** 2 + loose ** 2):
                    out.append((x, y))
            return out

    def _settle(self, z, D):
        self.cov = (D + D.T) / 2
        self.bias = float(np.clip(z[2], -.4, .5)), float(np.clip(z[3], -.5, .5))
        if len(z) > 4:
            self.spot = z[4:]

    @staticmethod
    def _off(C):
        return 1.3 * float(np.sqrt(np.linalg.eigvalsh(C[:2, :2])[-1]))

    def _share(self):
        """How far off the steps alone were for you, nearly always, as a share of the way."""
        past = sorted((c[3] if len(c) > 3 else c[0]) / max(c[1], 50) for c in self.d["checks"])
        return min(max(past[int(.8 * (len(past) - 1))], .08), .6) if len(past) >= 4 else .2

    def _walked(self, x, y, now):
        """You are surely here: keep the walk since the last sure place, if it teaches anything."""
        if not self.leg:
            return False
        (x0, y0, t0), bins = self.leg["from"], self.leg["bins"]
        dx, dy, took = (x - x0) * CELL, (y - y0) * CELL, now - t0
        real = hypot(dx, dy)
        if real < 90 or took < 20 or self.leg["blind"] > .3 * took or real > 8 * took or sum(b[4] for b in bins.values()) < 10:
            return False
        self._keep(dx, dy, now)
        self._pull(dx, dy, learn.went(learn.PLAIN, bins)[0])
        self._start(x, y, now)
        new = now - self.taught > 60
        if new:
            self.taught = now
        return new

    def _keep(self, dx, dy, now):
        leg = {"at": round(now), "to": [round(dx, 1), round(dy, 1)], "bins": {k: [round(v, 2) for v in b] for k, b in self.leg["bins"].items()}}
        self.d["legs"] = (self.d["legs"] + [leg])[-learn.KEEP:]

    def _pull(self, dx, dy, at):
        """Your own speed, from one walk whose two ends are sure."""
        real, size = hypot(dx, dy), abs(at)
        if real > 60 and size > 40:
            pull = (dx * at.real + dy * at.imag) / size ** 2
            if .6 < pull < 1.7 and (dx * at.real + dy * at.imag) / (real * size) > .85:
                self.d["num"] = .8 * self.d["num"] + pull * size ** 2
                self.d["den"] = .8 * self.d["den"] + size ** 2

    def _learn(self, legs, had):
        model, plain, mine = learn.learn(legs, had)
        with self.lock:
            self.d["model"], self.d["score"] = model, plain and [plain, mine]

    def rate(self, now):
        """How fast the ground goes by, in steps around the line between walking and running."""
        g = [v for t, v in self.ground if now - t < 6]
        return "?" if len(g) < 3 else min(max(floor((median(g) - LINE) * 8 - 1e-9), -12), 12)

    def fix(self, x, y, now):
        """Your map just showed where you really are."""
        with self.lock:
            if self.flight or not self.fixed:
                self._walk_on()
            new = self._fix(x, y, now)
            self._tell("f", x, y, 6)
            legs, had = self.d["legs"], self.d["model"]
        if new:                             # outside the lock, so the dot keeps moving
            self._learn(legs, had)

    def _fix(self, x, y, now):
        new = False
        if self.fixed and self.leg:
            (x0, y0, t0), bins, blind = self.leg["from"], self.leg["bins"], self.leg["blind"]
            dx, dy, took = (x - x0) * CELL, (y - y0) * CELL, now - t0
            real, (alone, far) = hypot(dx, dy), learn.went(self.how, bins)
            if real > 40 and sum(b[4] for b in bins.values()) > 10 and real < 8 * took and blind < .5 * took:
                self._keep(dx, dy, now)
                new = True
            # Flights, respawns and mostly unseen walks teach nothing.
            if far > 40 and real < 8 * took and blind < .3 * took:
                g = self.guess()
                off = hypot(g["x"] - x, g["y"] - y) * CELL
                self.d["checks"] = (self.d["checks"] + [[round(off), round(far), round(now), round(abs(complex(dx, dy) - alone))]])[-20:]     # the last: by your steps alone
                self._pull(dx, dy, learn.went(learn.PLAIN, bins)[0])
        pin = self._known(x, y) if self.fixed else None
        self.clear()                    # what was off on the last walk says nothing about the next one: tried on 80 walks
        self.fixed, self.extra = (x, y, now), 0
        if pin:
            C = np.zeros((6, 6))
            C[:4, :4], C[4:, 4:] = self._ahead()[1], pin[1]
            self.cov, self.spot = C, pin[0]
        self._start(x, y, now)
        return new

    def glance(self, x, y, now):
        """The small map shows where you are while you walk on: put right without losing your step."""
        with self.lock:
            keep = {k: getattr(self, k, now) for k in ("looks", "ground", "heading", "last", "seen", "way", "go", "course")}
            if self.flight or not self.fixed:
                self._walk_on()
            new = self._fix(x, y, now)
            self.__dict__.update(keep)
            if not self.news or self.news[-1][0] != "f" or now - self.told > 3:       # your squad needs it now and then, not twice a second
                self._tell("f", x, y, 6)
                self.told = now
            legs, had = self.d["legs"], self.d["model"]
        if new:
            self._learn(legs, had)

    def fly(self, x, y, now, left, to, guess=False):
        """You are in a helicopter at x, y that lands in `left` seconds. `to` is
        (name, x, y), or None if that place is not known. guess: worked out, not read off your map."""
        with self.lock:
            heading, last, seen = self.heading, self.last, getattr(self, "seen", now)
            self.clear()
            self.heading, self.last, self.seen = heading, last, seen
            self._walk_on()
            self.fixed, self.extra, self.landed = (x, y, now), 60, None
            self.flight = {"x": x, "y": y, "at": now, "end": now + max(left, 1), "to": to, "guess": guess}

    def _air(self, now):
        """Lands you when the flight's time is up."""
        f = self.flight
        if f and now >= f["end"]:
            heading, last, seen = self.heading, self.last, self.seen
            self.clear()
            self.heading, self.last, self.seen = heading, last, seen
            self._walk_on()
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
                self._walk_on()
                self.fixed, self.blind = (at["x"], at["y"], self.fixed[2]), 999

    def hint(self, x, y, now, loose=6):
        """You are standing at something whose place is known. Good enough to
        stop drifting, too loose to learn your speed from."""
        with self.lock:
            looks, ground, heading, last = self.looks, self.ground, self.heading, self.last
            self.clear()
            self.looks, self.ground, self.heading, self.last, self.seen = looks, ground, heading, last, now
            if not self.fixed:
                self._walk_on()
            self.fixed, self.extra = (x, y, now), loose
            self._tell("f", x, y, loose)

    def saved(self):
        """What to remember through a restart."""
        g = self.live()
        return dict(self.d, here=[g["x"], g["y"], time(), g["off"], g["lost"]]) if g else dict(self.d)

    def where(self):
        """For the recording: [x, y, off, this walk, its metres east and north, seconds unseen], or None."""
        with self.lock:
            g = self.fixed and not self.flight and self._guess()
            return g and [g["x"], g["y"], g["off"], self.odo[0], *(round(v, 1) for v in self.odo[1:])]

    def live(self):
        """Just what the moving dot needs, many times a second."""
        with self.lock:
            g = self.guess()
            return g and dict(g, moving=1 if self.flight else self.go, odo=None if self.flight else [self.odo[0], *(round(v, 1) for v in self.odo[1:])])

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
        (x, y), C = self._ahead()
        return {"x": round(float(x) / CELL, 4), "y": round(float(y) / CELL, 4),
                "off": round(self._off(C) + (0 if self.cov is None else 2)), "walked": round(self.walked), "since": self.fixed[2],
                "heading": None if self.heading is None else round(self.heading, 1), "lost": self.blind > 60, "nudged": self.nudged, "mark": round(time() - max(self.marked, self.met)) if self.marked or self.met else None}
