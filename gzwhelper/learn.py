"""How the tracker gets better by itself.

Every walk between two looks at your map is kept as a few numbers: how long you
moved each way, how fast the ground went by, and where you really came out.
After each one the settings are worked out again from all of them. They are only
used if they also do better on walks they were not worked out from; otherwise
the measured ones stay. No pictures are needed for this."""
from cmath import exp
from math import log, radians

import numpy as np

WALK, RUN, PACE = 3.15, 4.95, 4.4   # metres a second, measured on a rebuilt walk; PACE until it is clear which
MIX = (PACE - WALK) / (RUN - WALK)
KEEP, ENOUGH = 80, 8                # walks remembered, and how many it takes before anything may change
PLAIN = {"walk": WALK, "run": RUN, "turn": 0.0, "cut": 0, "ahead": 0.0, "coast": 0.0}


def scaled(f):
    return PLAIN | {"walk": WALK * f, "run": RUN * f}


def add(bins, key, seconds, voted, ahead):
    """Seconds spent moving: `voted` is the way the scene says, `ahead` the way you look (degrees)."""
    b = bins.setdefault(str(key), [0.0] * 5)
    v, a = (exp(1j * radians(90 - d)) * seconds for d in (voted, ahead))
    for i, x in enumerate((v.real, v.imag, a.real, a.imag, seconds)):
        b[i] += x


def pace(p, key):
    """(share walking, share running) for one kind of moment."""
    if key in "?c":
        s = p["coast"] if key == "c" else 1
        return s * (1 - MIX), s * MIX
    return (0, 1) if int(key) >= p["cut"] else (1, 0)


def went(p, bins):
    """(metres east + 1j * metres north, metres walked)"""
    at, far = 0j, 0.0
    for k, b in bins.items():
        w, r = pace(p, k)
        v = w * p["walk"] + r * p["run"]
        at += v * ((1 - p["ahead"]) * complex(b[0], b[1]) + p["ahead"] * complex(b[2], b[3]))
        far += v * b[4]
    return at * exp(-1j * radians(p["turn"])), far


def _real(legs):
    return np.array([complex(*l["to"]) for l in legs])


def _loose(real):
    return 12 + .1 * np.abs(real)       # what a good estimate is off by anyway


def scale(legs, trust=150.0 ** 2):
    """The simple way: only your overall speed."""
    a, r = np.array([went(PLAIN, l["bins"])[0] for l in legs]), _real(legs)
    w = 1 / (1 + (np.abs(a - r) / (3 * _loose(r))) ** 2)
    return scaled(float(np.clip((trust + (w * (a.conj() * r).real).sum()) / (trust + (w * np.abs(a) ** 2).sum()), .75, 1.3)))


def fit(legs):
    """The settings that explain these walks best, staying near your
    overall speed unless the walks insist. A respawn or a lift in a car hardly counts."""
    r = _real(legs)
    loose, age = _loose(r), .98 ** np.arange(len(legs))[::-1]
    best, base = None, scale(legs)
    W, R = base["walk"], base["run"]
    for cut in range(-4, 5):
        for ahead in (0, .5, 1):
            for coast in (0, .5, 1):
                p = {"cut": cut, "ahead": float(ahead), "coast": float(coast)}
                A = np.array([[sum(pace(p, k)[i] * ((1 - ahead) * complex(b[0], b[1]) + ahead * complex(b[2], b[3])) for k, b in l["bins"].items()) for i in (0, 1)] for l in legs])
                x = np.array([W, R, 0.0])
                for _ in range(5):
                    at = (A @ x[:2]) * np.exp(-1j * x[2])
                    miss = r - at
                    w = np.sqrt(age / (1 + (np.abs(miss) / loose) ** 2)) / loose
                    J = np.c_[A * np.exp(-1j * x[2]), -1j * at] * w[:, None]
                    # pulled towards your overall speed and a compass that reads true
                    J = np.vstack([J.real, J.imag, np.diag([1 / .5, 1 / .7, 1 / .07])])
                    y = np.r_[(miss * w).real, (miss * w).imag, (W - x[0]) / .5, (R - x[1]) / .7, -x[2] / .07]
                    x = np.clip(x + np.linalg.lstsq(J, y, rcond=None)[0], [1.8, 3.2, -.25], [4.4, 7.0, .25])
                miss = np.abs(r - (A @ x[:2]) * np.exp(-1j * x[2])) / loose
                cost = (age * np.log1p(miss ** 2)).sum() + ((x[0] - W) / .5) ** 2 + ((x[1] - R) / .7) ** 2 + (x[2] / .07) ** 2 + (cut / 3) ** 2 + ahead + coast * .5
                if best is None or cost < best[0]:
                    best = cost, p | {"walk": round(float(x[0]), 3), "run": round(float(x[1]), 3), "turn": round(float(np.degrees(x[2])), 2)}
    return best[1]


def miss(p, legs):
    """How far off these settings would have been on each walk, as a share of its length."""
    r = _real(legs)
    return np.minimum(np.abs(np.array([went(p, l["bins"])[0] for l in legs]) - r) / np.maximum(np.abs(r), 50), 1)


def learn(legs, had=None):
    """(settings or None, how far off the simple way is, how far off these are).
    Both are judged only on walks they did not see."""
    if len(legs) < ENOUGH:
        return None, None, None
    old, new = np.zeros(len(legs)), np.zeros(len(legs))
    for k in range(4):
        out = np.arange(len(legs)) % 4 == k
        seen, test = [l for l, o in zip(legs, out) if not o], [l for l, o in zip(legs, out) if o]
        old[out], new[out] = miss(scale(seen), test), miss(fit(seen), test)
    a, b = float(old.mean()), float(new.mean())
    good = b < a * (.98 if had else .93)            # a clear gain to start using them, and dropped when it is gone
    return fit(legs) if good else None, round(a, 3), round(b, 3)
