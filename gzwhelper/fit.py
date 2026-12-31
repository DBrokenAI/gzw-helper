"""Makes any screen look like the one the readers were built on (2560x1440).

The readers know where things sit on that size. On another size, shape or in a
window, the seven tab names at the top of the game's menus show how large the
game draws its menus and where they start. That is found once and remembered."""
import cv2
import numpy as np

W, H = 2560, 1440
NAMES = {"BACK": 117, "MAP": 358, "CHARACTER": 549, "VENDORS": 812, "HIDEOUT": 1054, "TASKS": 1305, "STATISTICS": 1519}
MIDDLE = 48                     # height of the middle of the names


def cut(raw, s, ox, oy):
    """The 2560x1440 view that starts at (ox, oy) and is drawn at size s."""
    h, w = raw.shape[:2]
    if (w, h) == (W, H) and abs(s - 1) < .002 and abs(ox) < 2 and abs(oy) < 2:
        return raw
    x0, y0, x1, y1 = round(ox), round(oy), round(ox + W * s), round(oy + H * s)
    part = raw[max(y0, 0):min(y1, h), max(x0, 0):min(x1, w)]
    if part.shape[:2] != (y1 - y0, x1 - x0):
        part = cv2.copyMakeBorder(part, max(-y0, 0), max(y1 - h, 0), max(-x0, 0), max(x1 - w, 0), cv2.BORDER_CONSTANT)
    return cv2.resize(part, (W, H), interpolation=cv2.INTER_AREA if s > 1 else cv2.INTER_CUBIC)


def find(ocr, raw):
    """(size, x, y) of the menus, or None when no menu is open."""
    h, w = raw.shape[:2]
    top, seen = raw[:int(h * .3)], []
    k = min(1.0, 1440 / h) if h >= 1000 else 1000 / h
    img = cv2.resize(top, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC) if k != 1 else top
    for x0 in range(0, max(img.shape[1] - 500, 1), 1100):       # wide strips lose small text, so in pieces
        for text, box, score in ocr(img[:, x0:x0 + 1500]):
            t = text.strip().upper()
            if t in NAMES and score > .6:
                b = np.asarray(box)
                seen.append((t, (b[:, 0].min() + x0) / k, b[:, 1].mean() / k))
    best = None
    for a in seen:                          # every name must agree on one size and place
        for b in seen:
            if NAMES[b[0]] - NAMES[a[0]] < 400:
                continue
            s = (b[1] - a[1]) / (NAMES[b[0]] - NAMES[a[0]])
            if not .2 < s < 4:
                continue
            ox = a[1] - s * NAMES[a[0]]
            ok = [q for q in seen if abs(ox + s * NAMES[q[0]] - q[1]) < 9 * s and abs(q[2] - a[2]) < 12 * s]
            if len({q[0] for q in ok}) >= 5 and (best is None or len(ok) > len(best)):
                best = ok
    if not best:
        return None
    s, ox = np.polyfit([NAMES[q[0]] for q in best], [q[1] for q in best], 1)
    oy = float(np.median([q[2] for q in best])) - MIDDLE * s
    # The two shapes seen most are known exactly; reading is a few pixels off.
    for t in ((h / H, 0, 0), (h / H, (w - W * h / H) / 2, 0), (w / W, 0, 0), (w / W, 0, (h - H * w / W) / 2)):
        if abs(t[0] - s) < .012 * s and abs(t[1] - ox) < 10 * s and abs(t[2] - oy) < 10 * s:
            return tuple(float(v) for v in t)
    return float(s), float(ox), oy


class Fit:
    def __init__(self, known=None):
        self.known = {k: tuple(v) for k, v in (known or {}).items() if len(v) == 3}
        self.low = False

    @staticmethod
    def key(raw):
        return f"{raw.shape[1]}x{raw.shape[0]}"

    def usual(self, raw):
        h, w = raw.shape[:2]
        s = min(w / W, h / H)
        return s, (w - W * s) / 2, (h - H * s) / 2

    def sure(self, raw):
        return self.key(raw) in self.known

    def learn(self, raw, place):
        self.known[self.key(raw)] = place

    def menu(self, raw):
        return cut(raw, *self.known.get(self.key(raw)) or self.usual(raw))

    def game(self, raw):
        """The walking view: its compass sits in the middle of the screen, at the menus' size."""
        s, _, oy = self.known.get(self.key(raw)) or self.usual(raw)
        if self.low:                        # some shapes keep it at the very top, others below a bar
            oy = 0 if abs(oy) > 2 else (raw.shape[0] - H * s) / 2
        return cut(raw, s, (raw.shape[1] - W * s) / 2, oy)
