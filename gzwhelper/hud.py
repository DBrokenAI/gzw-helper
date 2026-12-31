"""Reads the compass and the movement of the scene from the normal game view."""
import re

import cv2
import numpy as np

W, H = 2560, 1440
X0, X1 = 900, 1660
ROWS = (102, 165)           # the compass moves down when the quick bar is above it
POINTS = {"N": 0, "NE": 45, "E": 90, "SE": 135, "S": 180, "SW": 225, "W": 270, "NW": 315}


class Compass:
    """Finds the compass once, then reads only that thin strip."""

    def __init__(self, ocr):
        self.ocr, self.row, self.missed = ocr, None, 0

    def read(self, frame):
        """(heading in degrees, degrees per pixel), or None when it can't be trusted."""
        for mid in [self.row] if self.row else ROWS:
            img = cv2.resize(frame[mid - 24:mid + 24, X0:X1], None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
            got = _line(self.ocr, img)
            if not got:             # pale sky or busy leaves: keep only what stands out
                g = img.min(axis=2).astype(np.float32)
                g = np.clip((g - cv2.GaussianBlur(g, (0, 0), 12)) * 3, 0, 255).astype(np.uint8)
                got = _line(self.ocr, cv2.cvtColor(g, cv2.COLOR_GRAY2BGR))
            if got:
                break
        if not got:
            self.missed += 1
            if self.missed > 4:
                self.row = None
            return None
        self.missed, self.row = 0, int(round(mid - 24 + got[2] / 1.5))
        return got[:2]


def _line(ocr, img):
    """A label is printed every 15 degrees, evenly spaced, so all of them must
    agree on one straight line. A misread number simply fails to fit."""
    seen = []
    for text, box, score in ocr(img):
        t = text.strip().upper()
        deg = POINTS.get(t, int(t) if re.fullmatch(r"\d{2,3}", t) else None)
        if deg is not None and deg < 360 and deg % 15 == 0 and score > .6:
            b = np.asarray(box)
            seen.append((float(b[:, 0].mean()) / 1.5 + X0, deg, float(b[:, 1].mean())))
    best = None
    for i, (xa, a, ya) in enumerate(seen):
        for xb, b, _ in seen[i + 1:]:
            if abs(xb - xa) < 30:
                continue
            slope = ((b - a + 180) % 360 - 180) / (xb - xa)
            if not .2 < slope < .45:
                continue
            fits = [(x, a + slope * (x - xa) + (d - a - slope * (x - xa) + 180) % 360 - 180, y) for x, d, y in seen
                    if abs((d - a - slope * (x - xa) + 180) % 360 - 180) < 3 and abs(y - ya) < 12]
            if best is None or len(fits) > len(best):
                best = fits
    if not best or len(best) < 3:
        return None
    x, d, y = zip(*best)
    slope, at0 = np.polyfit(x, d, 1)
    return float((slope * W / 2 + at0) % 360), float(slope), float(np.mean(y))


def pins(frame, row, heading, slope):
    """Bearings of the numbered pins on the compass: small white boxes with a
    dark number inside. The plain white pointer in the middle has no number."""
    y0, y1, x0, x1 = row - 64, row - 22, X0, X1        # they sit just above the scale
    white = (frame[y0:y1, x0:x1].min(axis=2) > 225).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(white)
    out = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if 11 <= w <= 26 and 11 <= h <= 34 and area > .4 * w * h:
            box = lab[y:y + min(h, w), x:x + w] == i
            edge = np.concatenate([box[1], box[:, 1], box[:, -2]]).mean()
            inside = 1 - box[3:-3, 3:-3].mean()
            if edge > .75 and .08 < inside < .7:
                out.append(round(float(heading + (x0 + x + w / 2 - W / 2) * slope) % 360, 1))
    return out


def small(frame):
    return cv2.cvtColor(cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)


def _mask():
    m = np.full((360, 640), 255, np.uint8)
    m[:52] = 0                      # compass and stance
    m[330:] = 0
    cv2.fillPoly(m, [np.array([[150, 360], [270, 190], [330, 120], [420, 120], [640, 260], [640, 360]])], 0)    # arms and weapon
    return m


MASK = _mask()


STILL = .5                 # pixels a turn may leave unexplained
F = .4425 * 640             # the game's lens on the small picture
LENS = np.array([[F, 0, 320], [0, F, 180], [0, 0, 1]])


def _turn(p, q):
    """How far off, in pixels, a turn on the spot leaves the scene."""
    u, v = (np.c_[(k - LENS[:2, 2]) / F, np.ones(len(k))] for k in (p, q))
    u, v, w = u / np.linalg.norm(u, axis=1)[:, None], v / np.linalg.norm(v, axis=1)[:, None], np.ones(len(p))
    for _ in range(4):
        U, _, Vt = np.linalg.svd((v * w[:, None]).T @ u)
        R = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
        r = u @ R.T
        miss = np.linalg.norm(r[:, :2] / r[:, 2:] * F + LENS[:2, 2] - q, axis=1)
        w = 1 / (1 + (miss / max(np.median(miss), .1)) ** 2)
    return float(np.median(miss))


def motion(a, b, dt):
    """How you moved between two small pictures, with turning taken out:
    (degrees to the right of where you look, scene speed in pixels a second,
    how much of the scene agrees, steps' speed over the ground if you were
    standing 1.7 m tall). None when the picture says nothing.

    Checked against a walk rebuilt from its own pictures: the way was right
    within 2 degrees for the usual step, where "always straight ahead" was 29
    off, because running on the diagonal is normal."""
    p = cv2.goodFeaturesToTrack(a, 300, .01, 8, mask=MASK)
    if p is None or len(p) < 30 or dt <= 0:
        return None
    q, ok, _ = cv2.calcOpticalFlowPyrLK(a, b, p, None, winSize=(21, 21), maxLevel=4)
    back, ok2, _ = cv2.calcOpticalFlowPyrLK(b, a, q, None, winSize=(21, 21), maxLevel=4)
    good = (ok[:, 0] == 1) & (ok2[:, 0] == 1) & (np.abs(back - p).max(axis=(1, 2)) < .8)
    p, q = p[good, 0], q[good, 0]
    if len(p) < 25:
        return None
    if np.median(np.abs(q - p)) < .15:
        return 0., 0., 1., None
    if (left := _turn(p, q)) < STILL:            # only looking around
        return 0., left / dt / 4, 1., None
    E, keep = cv2.findEssentialMat(p, q, LENS, cv2.USAC_MAGSAC, .999, .6)
    if E is None or E.shape != (3, 3):
        return None
    n, R, t, seen, X = cv2.recoverPose(E, p, q, LENS, distanceThresh=500, mask=keep.copy())
    t = (-R.T @ t)[:, 0]
    r = LENS @ R @ np.linalg.inv(LENS) @ np.c_[p, np.ones(len(p))].T       # where a turn alone would have put everything
    flow = float(np.median(np.linalg.norm(q - (r[:2] / r[2]).T, axis=1)))
    X = (X[:3] / X[3]).T
    X = X[(seen[:, 0] > 0) & (X[:, 2] > 0) & (X[:, 2] < 40)]
    drop = float(np.percentile(X[:, 1], 92)) if len(X) > 12 else 0          # your eye height, counted in steps
    return float(np.degrees(np.arctan2(t[0], t[2]))), flow / dt, n / len(p), 1.7 / drop / dt if drop > .03 else None


STEP, LEFT, RIGHT = .2733, 1050, 1512       # degrees per pixel, and the part of the scale always shown


def _detail(img):
    g = img.max(axis=2).astype(np.float32)
    return np.clip(g - cv2.GaussianBlur(g, (0, 0), 6), 0, 60)


class FastCompass:
    """Finds the visible piece of the compass on a picture of the whole ring.
    Takes about a millisecond, so it can follow every turn."""

    def __init__(self, path):
        ring = np.load(path).astype(np.float32) if path.exists() else None
        self.size = None if ring is None else ring.shape[1]
        self.ring = None if ring is None else np.hstack([ring, ring[:, :RIGHT - LEFT]])
        self.row = 165

    def read(self, frame):
        if self.ring is None:
            return None
        for row in (self.row, 109 if self.row > 140 else 165):      # with and without the quick bar
            s = _detail(frame[row - 26:row + 26, LEFT:RIGHT])[12:40]
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(self.ring, s, cv2.TM_CCOEFF_NORMED))
            if score > .32:                 # anything else on screen stays below .25
                self.row = int(np.clip(row + 6 - y, 95, 180)) if abs(y - 6) > 1 else row
                return float((x - (LEFT - W / 2)) * STEP % 360)
        return None
