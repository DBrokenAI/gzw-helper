"""Knows the game's main menu and the screen after you were killed, so the helper never shows a place you have left."""
import re

import cv2
import numpy as np

SAYS = ("CHANGE OPERATOR", "SERVER SELECTION", "SELECTED OPERATOR", "PLAY")


def play(frame):
    """The big orange PLAY button as (x, y, w, h), or None. Quick, so it can be asked often."""
    k = 360 / frame.shape[0]
    small = cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA).astype(np.int16)
    b, g, r = small[..., 0], small[..., 1], small[..., 2]
    orange = ((r > 200) & (g > 120) & (g < 205) & (b < 70) & (r - g > 45)).astype(np.uint8)
    _, _, boxes, _ = cv2.connectedComponentsWithStats(orange)
    for x, y, w, h, n in boxes[1:]:
        if 90 < w < 160 and 16 < h < 32 and n > .8 * w * h and x + w < small.shape[1] * .6:
            return tuple(round(v / k) for v in (x, y, w, h))
    return None


def main_menu(ocr, frame):
    """Is this the main menu? The button's shape first, then the words around it."""
    at = play(frame)
    if not at:
        return False
    x, y, w, h = at
    part = frame[max(0, y - 6 * h):y + int(2.6 * h), max(0, x - h // 2):x + w + h // 2]
    k = min(1.0, 700 / part.shape[0])
    words = " ".join(t.upper() for t, _, s in ocr(cv2.resize(part, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)) if s > .6)
    return sum(s in words for s in SAYS) >= 2


def killed(frame):
    """The dark red screen after you died? Quick, so it can be asked at every look. respawn() makes sure."""
    h, w = frame.shape[:2]
    mid, y = w // 2, slice(h // 5, h * 3 // 4, 8)
    for x in (slice(max(0, mid - h * 7 // 10), mid - h // 2, 8), slice(mid + h // 2, mid + h * 7 // 10, 8)):
        b, g, r = frame[y, x].reshape(-1, frame.shape[2])[:, :3].mean(axis=0)
        if r < 10 or r < 5 * max(g, b):
            return False
    return True


def respawn(ocr, frame):
    """Where you can come back, the brightest button first: ["BASE CAMP", "AQUILA"]. The bright one is the
    one you point at or the only one you can take, so it is a good guess and no more than that."""
    h, w = frame.shape[:2]
    part = frame[int(.86 * h):int(.98 * h), max(0, int(w / 2 - .42 * h)):int(w / 2 + .42 * h), :3]
    k = 173 / part.shape[0]
    part = cv2.resize(part, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    found = []
    for text, box, score in ocr(part):
        m = re.match(r"RESPAWN\s*IN\s*(.+)", text.strip().upper())
        if m and score > .6:
            (x0, y0), (x1, y1) = (np.asarray(box).min(axis=0).astype(int), np.asarray(box).max(axis=0).astype(int))
            found.append((float(np.percentile(part[max(0, y0):y1, max(0, x0):x1, 2], 80)), m[1].strip()))
    return [name for _, name in sorted(found, reverse=True)]
