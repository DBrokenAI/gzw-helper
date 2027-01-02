"""One estimate for the whole squad. Each helper tells how its player walked, what their map showed and whom their compass
showed. Every helper puts all of that in one sum, so a sure place of one of you makes the others surer too, and knowledge
that went round is never counted twice. Per player: metres east and north, and how far off their steps are (pace, turn)."""
from collections import deque
from itertools import permutations
from math import atan2, cos, degrees, hypot, radians, sin

import numpy as np

from .friends import WIDE, who

CELL = 97.5
PACE, TURN = .12, .06           # how far off somebody's steps are at first
PATCHY, DRIFT = .6, .08 ** 2 / 100              # what a metre of walking adds: m², and to pace and turn
JUMP = 30.0             # a sure place this far from what is possible: they died, or were flown somewhere
HONEST = 1.5            # what everybody knows together looks surer than it is: tried on walks with the truth known
LEAST = .4              # seconds between two looks at the compass that count


ECHO = 1.5              # seconds between your look at somebody and theirs at you, to count as the same moment
VIEW = 40.0             # degrees to each side that the compass shows; who is further round waits at the end of the scale
TIGHT = 40.0            # metres: so close together it matters little which of them is which, until somebody's compass tells


class Squad:
    def __init__(self):
        self.clear()

    def clear(self):
        self.ids, self.z, self.C, self.odo, self.had, self.looked, self.unseen, self.heard, self.hints = [], np.zeros(0), np.zeros((0, 0)), {}, deque(maxlen=200), {}, {}, {}, {}

    def drop(self, i):
        if i in self.ids:
            k = 4 * self.ids.index(i)
            keep = [j for j in range(len(self.z)) if not k <= j < k + 4]
            self.z, self.C = self.z[keep], self.C[np.ix_(keep, keep)]
            self.ids.remove(i)
            self.odo.pop(i, None)

    def _put(self, i, x, y, off):
        """Somebody starts here: nothing known about anyone else depends on it."""
        self.drop(i)
        n = len(self.z)
        C = np.zeros((n + 4, n + 4))
        C[:n, :n] = self.C
        C[range(n, n + 4), range(n, n + 4)] = (off / 1.3) ** 2, (off / 1.3) ** 2, PACE ** 2, TURN ** 2
        self.z, self.C = np.r_[self.z, x, y, 0, 0], C
        self.ids.append(i)
        self.unseen[i] = 0.0

    def moved(self, i, odo, place):
        """odo: (walk number, metres east and north since it began, seconds unseen), None when they have no place or fly.
        place: their own helper's idea of where they are, only used when a walk begins."""
        if odo is None or not place:
            return self.drop(i)
        old = self.odo.get(i)
        if i not in self.ids or not old or old[0] != odo[0]:
            self._put(i, place["x"] * CELL, place["y"] * CELL, WIDE if place["lost"] else min(place["off"] + 5, WIDE))
        else:
            u, more = self.unseen[i], max(odo[3] - old[3], 0)
            self.unseen[i] = u + more
            self._walk(4 * self.ids.index(i), odo[1] - old[1], odo[2] - old[2], 4 * (min(u + more, 120) ** 2 - min(u, 120) ** 2))         # unseen you may go anywhere
        self.odo[i] = tuple(odo)

    def _walk(self, k, dx, dy, more):
        m, (p, t) = hypot(dx, dy), self.z[k + 2:k + 4]
        ex, ey = dx * cos(t) + dy * sin(t), dy * cos(t) - dx * sin(t)
        self.z[k] += ex * (1 + p)
        self.z[k + 1] += ey * (1 + p)
        F = np.eye(4)
        F[:2, 2], F[:2, 3] = (ex, ey), (ey * (1 + p), -ex * (1 + p))
        self.C[k:k + 4] = F @ self.C[k:k + 4]
        self.C[:, k:k + 4] = self.C[:, k:k + 4] @ F.T
        self.C[range(k, k + 4), range(k, k + 4)] += [PATCHY * m + more, PATCHY * m + more, DRIFT * m, DRIFT * m]

    def _rows(self, l, me=None):
        H = np.zeros((2 * len(l), len(self.z)))
        for r, i in enumerate(l):
            for a in (0, 1):
                H[2 * r + a, 4 * self.ids.index(i) + a] = 1
                if me is not None:
                    H[2 * r + a, 4 * self.ids.index(me) + a] = -1
        return H

    def _pull(self, H, miss, R):
        K = np.linalg.solve(H @ self.C @ H.T + R, H @ self.C).T
        A = np.eye(len(self.z)) - K @ H
        self.z, self.C = self.z + K @ miss, A @ self.C @ A.T + K @ R @ K.T

    def _since(self, i, east, north):
        """What they walked since a message was made: it may come in late."""
        o, k = self.odo[i], 4 * self.ids.index(i)
        return np.array([o[1] - east, o[2] - north]) * (1 + self.z[k + 2])

    def fix(self, i, x, y, off, at):
        """Their own map, or something whose place is known."""
        if i in self.ids:
            H, want = self._rows([i]), np.array([x, y]) * CELL + self._since(i, *at)
            miss, R = want - H @ self.z, np.eye(2) * (off / 1.3 + 1) ** 2
            if miss @ np.linalg.solve(H @ self.C @ H.T + R, miss) > JUMP:
                odo = self.odo[i]
                self._put(i, *want, off)
                self.odo[i] = odo
            else:
                self._pull(H, miss, R)
            self.unseen[i] = 0.0

    def _match(self, marks, R, l, free, me=None):
        """marks: where somebody is (seen from `me`, if given). Who is who, then all of them at once."""
        def score(near):
            H, V = self._rows([l[a] for a, _ in near], me), np.zeros((2 * len(near),) * 2)
            for n, (_, j) in enumerate(near):
                V[2 * n:2 * n + 2, 2 * n:2 * n + 2] = R[j]
            miss, S = np.concatenate([marks[j] for _, j in near]) - H @ self.z, H @ self.C @ H.T + V
            return float(miss @ np.linalg.solve(S, miss)), float(np.linalg.slogdet(S)[1]), (H, miss, V)
        got = who(marks, [*([1] * len(l)), *([None] * len(free))], score=score)
        near = [(a, j) for a, j in got.items() if a < len(l)]
        if near:
            self._pull(*score(near)[2])
            for a, _ in near if me is None else ():
                self.unseen[l[a]] = 0.0
        return {[*l, *free][a]: j for a, j in got.items()}

    def marks(self, i, spots, free=()):
        """Their open map shows the others: {who: which of the spots}. free: teammates whose place nobody knows."""
        return self._match([np.array(s[:2]) * CELL for s in spots[:5]], [np.eye(2) * 16] * 5, [j for j in self.ids if j != i], list(free))

    def _echo(self, i, seen, others, now):
        """Who is who without knowing where anyone is: if you see somebody 18 m to the north while a teammate's compass has
        somebody 18 m to the south, that is the two of you. {who: which mark}, only where nobody else fits."""
        fits = set()
        for j in others:
            at, theirs = self.heard.get(j, (0, []))
            if abs(now - at) > ECHO:
                continue
            for n, (m, w, s) in enumerate(seen):
                for m2, w2, s2 in theirs:
                    if abs(m - m2) <= 4 and abs((w - w2) % 360 - 180) <= 3 * hypot(s, s2) + degrees(atan2(3, max(m, 1))):
                        fits.add((j, n))
        return {j: n for j, n in fits if sum(j == a or n == b for a, b in fits) == 1}

    def _name(self, i, j, mark, R):
        """This mark is surely them."""
        H = self._rows([j], i)
        miss = mark - H @ self.z
        if miss @ np.linalg.solve(H @ self.C @ H.T + R, miss) > JUMP:            # not where anyone thought
            k, odo = 4 * self.ids.index(i), self.odo[j]
            self._put(j, *(self.z[k:k + 2] + mark), 1.3 * float(np.trace(self.C[k:k + 2, k:k + 2] + R) / 2) ** .5)
            self.odo[j] = odo
        else:
            self._pull(H, miss, R)
        self.unseen[j] = 0.0

    def _toward(self, i, j, way, sure, now, every=3.0):
        """Only which way they are is known, not how far. Looks right after each other say the same thing again: counted each
        time they would make the sum far too sure of itself."""
        if now - self.hints.get((i, j), 0) < every:
            return
        H = self._rows([j], i)
        at, u = H @ self.z, np.array([sin(radians(way)), cos(radians(way))])
        side = np.array([u[1], -u[0]])
        if at @ u <= 0:                         # thought to be on the other side of you: a direction alone does not put that right
            return
        H, miss = side[None] @ H, np.array([-side @ at])
        R = np.array([[(max(hypot(*at), 8.0) * radians(sure) + 3) ** 2]])
        if miss @ np.linalg.solve(H @ self.C @ H.T + R, miss) < 6:
            self._pull(H, miss, R)
            self.hints[i, j] = now

    def _beyond(self, i, j, heading, right, now):
        """They wait at the end of the scale: on that side, and not where you look."""
        at = self._rows([j], i) @ self.z
        turn = ((degrees(atan2(at[0], at[1])) - heading + 180) % 360 - 180) * (1 if right else -1)
        if 0 < turn < VIEW - 5:
            self._toward(i, j, heading + VIEW * (1 if right else -1), 20, now, 6.0)

    def _rest(self, i, seen, got, others, free, total, rest, now):
        """Who has no number on the compass is somewhere too: behind somebody in the same line, or out of your view."""
        heading, left, right, ways = rest
        open_ = [j for j in others if j not in got]
        if not open_ or total is None or any(j not in got for j in free):
            return
        if len(open_) == 1:
            if len(ways) == 1:
                self._toward(i, open_[0], *ways[0], now, 1.5)
            elif not ways and left + right == 1:
                self._beyond(i, open_[0], heading, right, now)
            elif not ways and not left + right and len(seen) == 1 and total == len(others) - 1:       # one square for the two of them
                self._toward(i, open_[0], seen[0][1], seen[0][2] + 3, now)
        elif not seen and not ways and bool(left) != bool(right):
            for j in open_:
                self._beyond(i, j, heading, right, now)
        elif len(ways) == 1 and not seen and not left + right and total == 1:
            for j in open_:
                self._toward(i, j, *ways[0], now)

    def looks(self, i, seen, now, free=(), total=None, rest=None):
        """Their compass shows the others: [(metres, which way, how sure in degrees)]. Looks right after each other are no news.
        total: how many of their squad the compass shows in all, also those outside their view."""
        if i not in self.ids or now - self.looked.get(i, 0) < LEAST:
            return {}
        self.looked[i] = now
        at, R = [], []
        for metres, way, sure in seen[:5]:
            u = np.array([sin(radians(way)), cos(radians(way))])
            side = np.array([u[1], -u[0]])
            at.append(metres * u)
            R.append(9 * np.outer(u, u) + (2 * metres * radians(sure) + 2) ** 2 * np.outer(side, side))
        others = [j for j in self.ids if j != i]
        got = self._echo(i, seen[:5], [*others, *free], now)
        self.heard[i] = now, seen[:5]
        for j, n in got.items():
            if j in self.ids:
                self._name(i, j, at[n], R[n])
        marks = [n for n in range(len(at)) if n not in got.values()]
        left, lost = [j for j in others if j not in got], [j for j in free if j not in got]
        if marks and (left or lost):
            got |= {j: marks[n] for j, n in self._match([at[n] for n in marks], [R[n] for n in marks], left, lost, i).items()}
        marks, left = [n for n in range(len(at)) if n not in got.values()], [j for j in others if j not in got]
        if marks and total == len(others) and not free and len(marks) == len(left):         # it is them, only not who is who
            if len(marks) == 1 or max(hypot(*(at[a] - at[b])) for a in marks for b in marks) < TIGHT:
                here = {j: self.z[4 * self.ids.index(j):][:2] - self.z[4 * self.ids.index(i):][:2] for j in left}
                best = min(permutations(marks), key=lambda p: sum(hypot(*(at[n] - here[j])) ** 2 for j, n in zip(left, p)))
                for j, n in zip(left, best):
                    self._name(i, j, at[n], R[n])
                    got[j] = n
        if rest:
            self._rest(i, seen, got, others, free, total, rest, now)
        return got

    def pin(self, i, x, y, metres, way, sure, loose, at):
        """Something whose place is known, and how far it is from them."""
        if i in self.ids and way is not None:
            u = np.array([sin(radians(way)), cos(radians(way))])
            side, H = np.array([u[1], -u[0]]), self._rows([i])
            miss = np.array([x, y]) * CELL - metres * u + self._since(i, *at) - H @ self.z
            R = (loose ** 2 + 4) * np.outer(u, u) + ((metres * radians(sure)) ** 2 + loose ** 2) * np.outer(side, side)
            if miss @ np.linalg.solve(H @ self.C @ H.T + R, miss) < 14:
                self._pull(H, miss, R)

    def at(self, i):
        """{x, y, off} in cells and metres, or None."""
        if i not in self.ids:
            return None
        k = 4 * self.ids.index(i)
        return {"x": round(float(self.z[k]) / CELL, 4), "y": round(float(self.z[k + 1]) / CELL, 4), "off": round(1.3 * float(HONEST * np.linalg.eigvalsh(self.C[k:k + 2, k:k + 2])[-1]) ** .5 + 2)}

    def apart(self, i, j):
        """(metres east, metres north, how sure in metres) from i to j, or None."""
        if i not in self.ids or j not in self.ids:
            return None
        H = self._rows([j], i)
        east, north = H @ self.z
        return float(east), float(north), 1.3 * float(HONEST * np.linalg.eigvalsh(H @ self.C @ H.T)[-1]) ** .5 + 2

    def part(self, i):
        k = 4 * self.ids.index(i)
        return self.z[k:k + 4].copy(), self.C[k:k + 4, k:k + 4] * HONEST
