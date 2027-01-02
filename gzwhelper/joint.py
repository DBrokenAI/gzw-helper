"""One estimate for the whole squad. Each helper tells how its player walked, what their map showed and whom their compass
showed. Every helper puts all of that in one sum, so a sure place of one of you makes the others surer too, and knowledge
that went round is never counted twice. Per player: metres east and north, and how far off their steps are (pace, turn)."""
from collections import deque
from math import cos, hypot, radians, sin

import numpy as np

from .friends import WIDE, who

CELL = 97.5
PACE, TURN = .12, .06           # how far off somebody's steps are at first
PATCHY, DRIFT = .6, .08 ** 2 / 100              # what a metre of walking adds: m², and to pace and turn
JUMP = 30.0             # a sure place this far from what is possible: they died, or were flown somewhere
HONEST = 1.5            # what everybody knows together looks surer than it is: tried on walks with the truth known
LEAST = .5              # seconds between two looks at the compass that count


class Squad:
    def __init__(self):
        self.clear()

    def clear(self):
        self.ids, self.z, self.C, self.odo, self.had, self.looked, self.unseen = [], np.zeros(0), np.zeros((0, 0)), {}, deque(maxlen=200), {}, {}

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

    def looks(self, i, seen, now, free=()):
        """Their compass shows the others: [(metres, which way, how sure in degrees)]. Looks right after each other are no news."""
        if i not in self.ids or now - self.looked.get(i, 0) < LEAST:
            return {}
        self.looked[i] = now
        at, R = [], []
        for metres, way, sure in seen[:5]:
            u = np.array([sin(radians(way)), cos(radians(way))])
            side = np.array([u[1], -u[0]])
            at.append(metres * u)
            R.append(9 * np.outer(u, u) + (2 * metres * radians(sure) + 2) ** 2 * np.outer(side, side))
        return self._match(at, R, [j for j in self.ids if j != i], list(free), i)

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

    def part(self, i):
        k = 4 * self.ids.index(i)
        return self.z[k:k + 4].copy(), self.C[k:k + 4, k:k + 4] * HONEST
