"""Reads your position from the open in-game map.

The map prints grid numbers along the bottom and left edges: every ten cells
(13, 14) zoomed out, every cell (133, 134) zoomed in. Those give the scale; the green arrow is you. No arrow or no clear scale = no answer.
"""
import re

import cv2
import numpy as np

from .marks import crossed, point

W, H = 2560, 1440
BOTTOM = (1378, 1404, 40, 2520)   # y0, y1, x0, x1
LEFT = (160, 1376, 38, 76)
MAP_BOX = (156, 1404, 36, 2524)
# Panels drawn over the map, where green or blue bits are not the player.
PANELS = [(180, 660, 80, 415), (865, 1360, 80, 415)]


def brightest(img):
    """img.max(axis=2), many times faster."""
    b, g, r = cv2.split(img[..., :3])
    return cv2.max(cv2.max(b, g), r)


def darkest(img):
    b, g, r = cv2.split(img[..., :3])
    return cv2.min(cv2.min(b, g), r)


def normalise(frame):
    return frame if frame.shape[:2] == (H, W) else cv2.resize(frame, (W, H), interpolation=cv2.INTER_AREA)


def _fit(points, falling):
    """Line through (pixel, grid number) pairs, ignoring misread numbers."""
    best = None
    for i in range(len(points)):
        for j in range(i + 1, len(points)):
            (p1, v1), (p2, v2) = points[i], points[j]
            if p1 == p2 or v1 == v2:
                continue
            a = (v2 - v1) / (p2 - p1)
            if (a < 0) != falling or not 5 < abs(1 / a) < 400:
                continue
            b = v1 - a * p1
            ok = [(p, v) for p, v in points if abs(a * p + b - v) < 0.6]
            if best is None or len(ok) > len(best):
                best = ok
    if not best or len(best) < 3:
        return None
    a, b = np.polyfit([p for p, _ in best], [v for _, v in best], 1)
    return float(a), float(b), len(best)


def _pack(frame):
    """Cut both number strips into short pieces and lay them out on one sheet.

    Pieces overlap so a number on a cut is whole in at least one of them.
    Returns the sheet and, for each piece, where it came from.
    """
    sheet = np.zeros((560, 1400), np.uint8)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    spots = []

    def put(piece, x, y, axis, start):
        big = cv2.resize(piece, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        lo, hi = np.percentile(big, (5, 99.7))
        big = np.clip((big.astype(np.float32) - lo) * 255 / max(hi - lo, 25), 0, 255).astype(np.uint8)
        h, w = big.shape
        sheet[y:y + h, x:x + w] = big
        spots.append((x, y, w, h, axis, start))

    y0, y1, x0, x1 = BOTTOM
    for i, a in enumerate(range(x0, x1, 620)):
        put(gray[y0:y1, a:min(a + 680, x1)], 10, 8 + i * 62, "x", a)
    y0, y1, x0, x1 = LEFT
    for i, a in enumerate(range(y0, y1, 110)):
        put(gray[a:min(a + 140, y1), x0:x1], 10 + i * 100, 268, "y", a)
    return sheet, spots


def _split(text):
    """Grid numbers inside one piece of read text, with how far along each sits.

    Close-packed labels are often read as one line: "133 134 135".
    """
    t = text.replace("O", "0").replace("o", "0")
    out, n = [], max(len(t), 1)
    for m in re.finditer(r"\d+", t):
        run, at = m.group(), m.start()
        size = 3 if len(run) % 3 == 0 else 2 if len(run) == 2 else 0
        for i in range(0, len(run) if size else 0, size or 1):
            v = int(run[i:i + size]) * (10 if size == 2 else 1)
            if 60 <= v <= 290:
                out.append((v, (at + i + size / 2) / n))
    return out


def _numbers(ocr, frame):
    sheet, spots = _pack(frame)
    found = {"x": [], "y": []}
    for text, box, score in ocr(cv2.cvtColor(sheet, cv2.COLOR_GRAY2BGR)):
        if score < 0.55:
            continue
        box = np.asarray(box)
        left, right = float(box[:, 0].min()), float(box[:, 0].max())
        cy = float(box[:, 1].mean())
        for value, frac in _split(text):
            cx = left + (right - left) * frac
            for x, y, w, h, axis, start in spots:
                if x <= cx <= x + w and y <= cy <= y + h:
                    off = (cx - x) if axis == "x" else (cy - y)
                    found[axis].append((float(start + off / 2), value))
    return found["x"], found["y"]


def read_scale(ocr, frame):
    xs, ys = _numbers(ocr, frame)
    fx, fy = _fit(xs, False), _fit(ys, True)
    # One cell is square on screen, so a poor side can borrow the other's scale.
    if fx and not fy and ys:
        a = -fx[0]
        fy = (a, float(np.median([v - a * p for p, v in ys])), len(ys))
    if fy and not fx and xs:
        a = -fy[0]
        fx = (a, float(np.median([v - a * p for p, v in xs])), len(xs))
    if not fx or not fy or abs(abs(fx[0] / fy[0]) - 1) > 0.03:
        return None
    return {"ax": fx[0], "bx": fx[1], "ay": fy[0], "by": fy[1], "marks": fx[2] + fy[2]}


def greens(frame):
    """(your arrow, how many arrows, [squad mates]) in pixels. Both are the same green: a mate
    is a small full square with a cross, the arrow is bigger and mostly empty around it."""
    y0, y1, x0, x1 = MAP_BOX
    hsv = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (55, 190, 140), (72, 255, 255))      # the world shines through the map: at a dark spot the arrow is darker too (164 on 2027-01-01)
    for a, b, c, _ in PANELS:           # only their row of icons can be green; between two lists the map shows, and your arrow with it
        mask[max(0, a - y0):b - y0, max(0, c - x0):150 - x0] = 0
    n, _, st, cen = cv2.connectedComponentsWithStats(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)))
    arrows, mates = [], []
    for i in range(1, n):
        _, _, w, h, area = st[i]
        if 90 <= area <= 900 and 12 <= w <= 42 and 12 <= h <= 42:
            square = w <= 18 and h <= 18 and abs(w - h) <= 2 and area > .72 * w * h
            (mates if square else arrows).append((float(cen[i][0] + x0), float(cen[i][1] + y0)))
    # Two arrows: something else looks the same, so don't guess.
    return arrows[0] if len(arrows) == 1 else None, len(arrows), mates


def blues(frame):
    """Players of your own faction on your open map, in pixels: small blue squares with a cross."""
    y0, y1, x0, x1 = MAP_BOX
    img = frame[y0:y1, x0:x1]
    mask = cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), (98, 190, 130), (112, 255, 255))
    for a, b, c, d in PANELS:
        mask[max(0, a - y0):b - y0, max(0, c - x0):d - x0] = 0
    n, _, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)), connectivity=8)
    return [(float(x + (w - 1) / 2 + x0), float(y + (h - 1) / 2 + y0)) for x, y, w, h, area in st[1:]
            if 12 <= w <= 19 and 12 <= h <= 19 and abs(w - h) <= 2 and area > .6 * w * h and crossed(img[y:y + h, x:x + w])]


def find_arrow(frame):
    return greens(frame)[:2]


# The box with a tick the map puts on a step you finished: # white, + its grey edge, . black.
TICK = """################
#++++++++++++++#
#+...........+##
#+..........+###
#+.........+####
#+........+###+#
#+#......+###.+#
####....+###..+#
#+###..+###...+#
#+.#######....+#
#+..#####.....+#
#+...###......+#
#+....#.......+#
#+............+#
#++++++++++++++#
################"""
VENDORS = (((70, 150, 120), (82, 255, 255)), ((100, 200, 170), (108, 255, 255)), ((24, 150, 150), (29, 255, 255)), ((172, 120, 150), (179, 255, 255)),
           ((10, 170, 170), (18, 255, 255)), ((120, 80, 120), (160, 255, 255)))


def task_marks(frame):
    """What the map says about your quests, in pixels: ([steps with a tick], [steps still to do])."""
    y0, y1, x0, x1 = MAP_BOX
    img = frame[y0:y1, x0:x1]
    free = lambda x, y: not any(a < y < b and c < x < d for a, b, c, d in PANELS)
    box = np.array([[{"#": 187, "+": 137, ".": 0}[c] for c in row] for row in TICK.split("\n")], np.uint8)
    hit = cv2.matchTemplate(brightest(img), box, cv2.TM_CCOEFF_NORMED)
    done = []
    for y, x in sorted(zip(*np.where(hit > .85)), key=lambda p: -hit[p]):
        cx, cy = float(x + x0 + 7.5), float(y + y0 + 7.5)
        if free(cx, cy) and all(abs(cx - a) + abs(cy - b) > 12 for a, b in done):
            done.append((cx, cy))
    hsv, todo = cv2.cvtColor(img, cv2.COLOR_BGR2HSV), []
    for lo, hi in VENDORS:
        n, _, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(cv2.inRange(hsv, lo, hi), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)))
        for x, y, w, h, area in st[1:]:
            if 22 <= w <= 32 and 22 <= h <= 32 and abs(w - h) <= 4 and area > .55 * w * h and free(x + w / 2 + x0, y + h / 2 + y0):
                todo.append((float(x + w / 2 + x0), float(y + h / 2 + y0)))
    return done, todo


def places(points, scale):
    """Pixels on the map picture as cells, without what cannot be on the map."""
    out = [(round(scale["ax"] * x + scale["bx"], 2), round(scale["ay"] * y + scale["by"], 2)) for x, y in points] if scale else []
    return [p for p in out if 60 < p[0] < 280 and 80 < p[1] < 200]


def _lime(img):
    """Shapes in the green the map uses for your own helicopter: [(x, y, w, h)] in img."""
    mask = cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), (36, 170, 150), (52, 255, 255))
    n, _, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)))
    return [tuple(int(v) for v in st[i, :4]) for i in range(1, n) if st[i, 4] >= 350 and 26 <= st[i, 2] <= 40 and 26 <= st[i, 3] <= 42]


def find_heli(frame, scale):
    """Where the helicopter you ordered is, or None. On board the game shows it instead of your arrow."""
    y0, y1, x0, x1 = MAP_BOX
    hits = [(x + x0 + w / 2, y + y0 + h / 2) for x, y, w, h in _lime(frame[y0:y1, x0:x1])]
    hits = [(x, y) for x, y in hits if not any(a < y < b and c < x < d for a, b, c, d in PANELS)]
    if len(hits) != 1 or not scale:
        return None
    x, y = scale["ax"] * hits[0][0] + scale["bx"], scale["ay"] * hits[0][1] + scale["by"]
    return (round(x, 2), round(y, 2)) if 60 < x < 280 and 80 < y < 200 else None


def find_pin(frame, scale):
    """The place of your own waypoint: a white square with a point below it, and the point stands on the place.
    None unless exactly one is in sight."""
    if not scale:
        return None
    y0, y1, x0, x1 = MAP_BOX
    white = (darkest(frame[y0:y1, x0:x1]) > 205).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(white, connectivity=4)
    hits = []
    for x, y, w, h, area in st[1:n]:
        tip = 14 <= w <= 23 and 11 <= h <= 34 and area > .55 * w * h and point(white, x, y, w)
        if tip:
            px, py = x0 + x + (w - 1) / 2, y0 + y + tip
            if not any(a < py < b and c < px < d for a, b, c, d in PANELS):
                hits.append((px, py))
    if len(hits) != 1:
        return None
    return (round(scale["ax"] * hits[0][0] + scale["bx"], 3), round(scale["ay"] * hits[0][1] + scale["by"], 3))


AIR = (865, 1360, 84, 410)          # the Faction Air Traffic list


def read_air(ocr, part):
    """Your own line in the Faction Air Traffic list, from that part of the map:
    None without one, else {"pickup", "to", "left", "on"}. on: it flies to the
    destination with passengers; else it is still on its way to pick you up."""
    mine = _lime(part[:, :56])
    if len(mine) != 1:
        return None
    top = max(mine[0][1] - 14, 0)
    rows = [t.strip() for t, _, score in ocr(cv2.resize(part[top:mine[0][1] + 50, 52:], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)) if score > .6]
    find = lambda what: next((m for t in rows if (m := re.search(what, t, re.I))), None)
    time = lambda m: int(m[1]) * 60 + int(m[2]) if m and m[1] else None
    to, pick = find(r"^destination:?\s*(.+)"), find(r"^pick-?\s?up:?\s*(.+)")
    there, here = find(r"at destination\D*(\d+):(\d\d)"), find(r"at pick-?\s?up(?:\D*(\d+):(\d\d))?")
    return {"pickup": pick and pick[1].strip(), "to": to and to[1].strip(), "left": time(there) if there else time(here) or 0, "on": bool(there), "waits": bool(here)}


def read_flight(ocr, frame):
    """(destination, seconds left) of your own helicopter, or None unless it is on
    its way there with passengers. An empty one flying home can cover your arrow,
    so the icon alone proves nothing."""
    y0, y1, x0, x1 = AIR
    a = read_air(ocr, frame[y0:y1, x0:x1])
    return (a["to"], a["left"]) if a and a["on"] and a["to"] else None


def read_map(ocr, frame):
    frame = normalise(frame)
    scale = read_scale(ocr, frame)
    arrow, n, mates = greens(frame)
    out = {"mates": places(mates, scale), "scale": scale, "arrow_px": arrow, "arrows": n, "position": None}
    if scale and arrow:
        x, y = scale["ax"] * arrow[0] + scale["bx"], scale["ay"] * arrow[1] + scale["by"]
        if 60 < x < 280 and 80 < y < 200:
            out["position"] = [round(x, 2), round(y, 2)]
    return out


# Ground Zero is always drawn red. Centre and half-size in grid cells, measured
# on the zoomed-out map, with a margin. Fights inside it cannot be told apart.
ALWAYS_RED = (168.1, 142.4, 15.5, 10.0)


def find_zones(frame, scale):
    """Red conflict circles the game itself draws on your map: [(x, y, r)] in cells.

    The veil is see-through, so look for red standing out from the terrain, then
    keep only round shapes of a believable size. Icons are too small, and
    borders and the Ground Zero area are not round or are masked out.
    """
    y0, y1, x0, x1 = MAP_BOX
    k = 2                                        # half size is plenty and quick
    img = cv2.GaussianBlur(cv2.resize(frame[y0:y1, x0:x1], None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA), (0, 0), 3).astype(np.int16)
    red = (img[..., 2] - np.maximum(img[..., 0], img[..., 1]) > 14).astype(np.uint8)
    for a, b, c, d in PANELS:
        red[max(0, (a - y0) // k):max(0, (b - y0) // k), max(0, (c - x0) // k):max(0, (d - x0) // k)] = 0
    cells = abs(1 / scale["ax"]) / k             # pixels per cell in the small picture
    px = lambda x, y: (((x - scale["bx"]) / scale["ax"] - x0) / k, ((y - scale["by"]) / scale["ay"] - y0) / k)
    gx, gy, gw, gh = ALWAYS_RED
    c = px(gx, gy)
    cv2.ellipse(red, (int(c[0]), int(c[1])), (int(gw * cells), int(gh * cells)), 0, 0, 360, 0, -1)
    size = max(3, int(cells * .5) | 1)
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    out = []
    for shape in cv2.findContours(red, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        (cx, cy), r = cv2.minEnclosingCircle(shape)
        if not 1.2 <= r / cells <= 6 or cv2.contourArea(cv2.convexHull(shape)) < .8 * np.pi * r * r:
            continue
        # Its middle has to be veiled or outlined all round, not a stray scrap.
        ring = [red[int(np.clip(cy + r * .88 * np.sin(t), 0, red.shape[0] - 1)), int(np.clip(cx + r * .88 * np.cos(t), 0, red.shape[1] - 1))]
                for t in np.linspace(0, 2 * np.pi, 24, endpoint=False)]
        if np.mean(ring) < .75:
            continue
        X, Y = cx * k + x0, cy * k + y0
        out.append((round(scale["ax"] * X + scale["bx"], 1), round(scale["ay"] * Y + scale["by"], 1), round(r / cells, 1)))
    return out
