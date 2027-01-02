"""The markers above your compass: your own pin from the in-game map and the landing zone of your helicopter.

The game writes the distance above each one, to the metre. Together with the place of the marker that says
where you are, without opening the map."""
import re

import cv2
import numpy as np

MID = 1280                          # the middle of the compass, where you look
TOP, LOW, SIDE = 118, 16, 290       # the part above the scale that is looked at, from the row of its numbers
STRETCH = 1.67                      # markers are drawn this much further from the middle than the scale says
EDGE = 203                          # a marker behind you waits at the end of the scale: only its distance counts
# "LZ" in its white box, dark where a bit is set
LZ = np.array([[255 - 235 * int(c) for c in f"{r:028b}"] for r in [0, 0, 0, 0, 15360, 3177984, 3153408, 3148800, 3152896, 3151872, 3684352, 3946496, 4095488, 2048, 0, 0, 0]], np.float32)
SAID = re.compile(r"(\d{1,2}[,. ]?\d{3}|\d{1,3}) ?m")


def strip(frame, row):
    """The piece of the game view the markers are in."""
    return frame[max(row - TOP, 0):row - LOW, MID - SIDE:MID + SIDE]


def point(white, x, y, w):
    """How far below its top the point of your pin is, or None when this is no pin: a white square, a thin dark
    line, and a triangle standing on its tip. x, y, w: the square."""
    wide = white[y:y + 44, max(x - 3, 0):x + w + 3].sum(axis=1).astype(int)
    if len(wide) < 24 or wide[2:11].min() < .8 * w:
        return None
    start = next((k for k in range(12, len(wide)) if wide[k] < .5 * w), None)           # the line, or the triangle itself
    top = start and next((k for k in range(start, min(start + 6, len(wide))) if wide[k] >= .6 * w), None)
    if not top:
        return None
    end = next((k for k in range(top, len(wide)) if wide[k] == 0), None)
    if not end or not 7 <= end - top <= 17:
        return None
    part = wide[top:end]
    return end if part.max() <= w + 3 and (np.diff(part) <= 1).all() and part[-2] < .5 * w else None


def boxes(img):
    """White shapes the size of a marker: [(kind, x, top, height)]."""
    white = (img.min(axis=2) > 205).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(white, connectivity=4)
    out = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in st[i])
        if 14 <= w <= 23 and 11 <= h <= 34 and area > .55 * w * h and y > 22:
            if point(white, x, y, w):
                out.append(("pin", x + (w - 1) / 2, y, h))
        elif 27 <= w <= 42 and 15 <= h <= 27 and .45 * w * h < area < .95 * w * h and y > 18:
            out.append(("box", x + (w - 1) / 2, y, h))
    return out


def read(ocr, img):
    """[(kind, pixels right of the middle or None at the end of the scale, metres)], kind "pin" or "lz"."""
    found = []
    for kind, x, y, h in boxes(img):
        a, b = int(max(x - 50, 0)), int(min(x + 50, img.shape[1]))
        text = img[max(y - 29, 0):y - 3, a:b]
        if text.shape[0] < 16:
            continue
        if kind == "box":               # the only other one is base camp's
            x0 = int(x - 13.5)
            box = cv2.resize(img[y:y + h, max(x0, 0):x0 + 28].min(axis=2), (28, 17)).astype(np.float32)
            if np.corrcoef(box.ravel(), LZ.ravel())[0, 1] < .5:
                continue
            kind = "lz"
        got = ocr.lines([cv2.resize(text, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)])
        said = SAID.fullmatch(got.txts[0].strip().strip(".,'-"))
        if not said or got.scores[0] < .8:
            continue
        off = x - img.shape[1] / 2 + .5
        found.append((kind, None if abs(off) > EDGE else off, int(re.sub(r"\D", "", said[1]))))
    return found


# A friend: a square with a cross in it, blue for your faction and green for your squad.
PAINT = {"blue": ((95, 130, 140), (115, 255, 255)), "green": ((36, 140, 130), (54, 255, 255))}
SHELF = 35                          # the middle of those squares, above the lower edge of the strip


def squares(img):
    """[(kind, x, y)] of the friends above your compass."""
    part, out = img[max(img.shape[0] - SHELF - 14, 0):img.shape[0] - SHELF + 18], []
    hsv, top = cv2.cvtColor(part, cv2.COLOR_BGR2HSV), img.shape[0] - SHELF - 14
    for kind, (lo, hi) in PAINT.items():
        n, _, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(cv2.inRange(hsv, lo, hi), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)), connectivity=8)
        for x, y, w, h, area in st[1:]:
            if 15 <= w <= 22 and 15 <= h <= 22 and abs(w - h) <= 4 and area > .6 * w * h and crossed(part[y:y + h, x:x + w]):
                out.append((kind, float(x + (w - 1) / 2), float(y + max(top, 0))))
            elif 22 < w <= 40 and 15 <= h <= 22 and area > .6 * w * h and (crossed(part[y:y + h, x:x + h]) or crossed(part[y:y + h, x + w - h:x + w])):
                out += [(kind, float(x + (h - 1) / 2), float(y + max(top, 0))), (kind, float(x + w - 1 - (h - 1) / 2), float(y + max(top, 0)))]         # two of them, one half behind the other
    return out


def crossed(box):
    """The two dark lines from corner to corner, which leaves, lamps and icons do not have."""
    g = cv2.resize(box, (17, 17), interpolation=cv2.INTER_AREA).max(axis=2).astype(float)
    i = np.array([3, 4, 5, 6, 10, 11, 12, 13])
    lines = np.r_[g[i, i], g[i, 16 - i]].mean()
    between = np.r_[g[8, [3, 4, 12, 13]], g[[3, 4, 12, 13], 8]].mean()
    return between > 1.12 * lines


def friends(ocr, img):
    """[(kind, pixels right of the middle, metres)], both None for someone outside your view: they wait at the end of the scale."""
    found, all_ = [], squares(img)
    for kind, x, y in all_:
        off = x - img.shape[1] / 2 + .5
        if abs(off) > 243:
            found.append((kind, None, None))
            continue
        room = min([50] + [abs(x - o) * .55 for _, o, _ in all_ if o != x and abs(o - img.shape[1] / 2 + .5) <= 243])            # a number of their own each; the ones waiting at the end have none
        for side in (27, 50):               # first without what may stand beside it, then wide enough for thousands
            text = img[max(int(y) - 33, 0):int(y) - 3, int(max(x - min(side, room), 0)):int(x + min(side, room)) + 1]
            if room < 16 or text.shape[0] < 16 or side > 27 >= room:
                break
            got = ocr.lines([cv2.resize(text, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)])
            said = SAID.fullmatch(got.txts[0].strip().strip(".,'-"))
            if said and got.scores[0] >= .8 and not (side == 27 and len(re.sub(r"\D", "", said[1])) > 2):
                found.append((kind, off, int(re.sub(r"\D", "", said[1]))))
                break
    return found


def rest(found, img, heading, step, kind="green"):
    """What the squares say that have no number to read: [heading, how many wait at the left end, at the right end, [(which way, how sure)]]."""
    mid, ends, ways = img.shape[1] / 2 - .5, [0, 0], []
    for k, x, _ in squares(img):
        if k != kind:
            continue
        if abs(x - mid) > 243:
            ends[x > mid] += 1
        elif not any(k == f[0] and f[1] is not None and abs(f[1] - (x - mid)) < 2 for f in found):
            ways.append(bearing(heading, x - mid, step))
    return [round(heading, 1), *ends, [[round(w, 1), round(s, 1)] for w, s in ways]]


def bearing(heading, off, step):
    """(which way the marker lies, how sure, both in degrees)"""
    turn = off * step / STRETCH
    return (heading + turn) % 360, 1.5 + .12 * abs(turn)
