"""Which quests you have, read from the marks on your in-game map, so nobody has to scroll through Tasks.

A solid square is a quest you accepted, a black one is a quest you could accept. Their places were
within 5 m of the quest's own location on every picture tried. The colour is the kind of quest."""
from collections import defaultdict
from math import hypot

import cv2
import numpy as np

from .mapread import MAP_BOX, PANELS, brightest, task_marks
from .match import FACTION_REGION

KINDS = (("Side Quest", 70, 84), ("Contract Quest", 98, 108), ("Epic Quest", 22, 33), ("Long Term Contract", 170, 180))
LISTED = ("Long Term Contract",)            # these stand in the list on the left of the map, with their status
CLOSE = 30                                  # pixels in which one mark can hide another


def _kind(img, x, y, half):
    part = cv2.cvtColor(img[max(int(y) - half, 0):int(y) + half, max(int(x) - half, 0):int(x) + half], cv2.COLOR_BGR2HSV).reshape(-1, 3)
    hue = part[(part[:, 1] > 120) & (part[:, 2] > 90)][:, 0]
    if len(hue) < 25:
        return None
    h = int(np.median(hue))
    return next((k for k, lo, hi in KINDS if lo <= h <= hi), None)


def covered(frame):
    """Is the chat open over the right half of your map? A plain panel is flat, the map never is."""
    return float(cv2.cvtColor(frame[270:1370, 2490:2510], cv2.COLOR_BGR2GRAY).std()) < 5


def marks(frame, todo=None):
    """[(accepted or not, kind, x, y in pixels)]. todo: the steps still to do from task_marks, when already looked up."""
    y0, y1, x0, x1 = MAP_BOX
    img = frame[y0:y1, x0:x1]
    out = [(True, k, x, y) for x, y in (task_marks(frame)[1] if todo is None else todo) if (k := _kind(frame, x, y, 11))]
    dark = cv2.morphologyEx((brightest(img) < 26).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(dark)[2][1:]:
        if 23 <= w <= 33 and 23 <= h <= 33 and abs(w - h) <= 5:
            cx, cy = x + w / 2 + x0, y + h / 2 + y0
            if not any(a < cy < b and c < cx < d for a, b, c, d in PANELS) and (k := _kind(frame, cx, cy, 10)):
                out.append((False, k, float(cx), float(cy)))
    return out


def tell(seen, scale, quests, known, covers=()):
    """What the marks say: ({quest: "active" or "available"}, {quests that are in view but have no mark}).

    quests: {quest: {"at": its own location, "spots": places of its steps, "kind"}}, known: {quest: status so far},
    covers: places where something else is drawn on top of the map. Two quests that fit one mark equally well are left alone."""
    if not scale:
        return {}, set()
    px = lambda p: ((p[0] - scale["bx"]) / scale["ax"], (p[1] - scale["by"]) / scale["ay"])
    y0, y1, x0, x1 = MAP_BOX
    near, step = (max(3.5, m / abs(scale["ax"])) for m in (.1, .2))        # a step's mark can stand 12 m from its exact point
    here, steps = {t: px(q["at"]) for t, q in quests.items() if q["at"]}, {}
    said, unsure, fits = {}, set(), 0
    for on, kind, x, y in seen:
        own = [t for t, p in here.items() if quests[t]["kind"] in (kind, None) and hypot(p[0] - x, p[1] - y) <= near]
        if on:
            for t, s in known.items():
                if s == "active" and t in quests and t not in own and quests[t]["kind"] in (kind, None):
                    steps.setdefault(t, [px(p) for p in quests[t]["spots"]])
                    if any(hypot(a - x, b - y) <= step for a, b in steps[t]):
                        own.append(t)               # its open step is marked, not the quest itself
        if on and not own:                          # accepted a moment ago, or never seen in your Tasks: whose step is this?
            own = [t for t, q in quests.items() if q["kind"] in (kind, None) and known.get(t) not in ("done", "failed") and any(hypot(a - x, b - y) <= step for a, b in map(px, q["spots"]))]
        fits += bool(own)
        want = "active" if on else "available"
        if len(own) > 1:
            own = [t for t in own if known.get(t) == want] or [t for t in own if known.get(t) in ("active", "available")] or own
        if len(own) == 1 or own and all(known.get(t) == want for t in own):
            said.update((t, want) for t in own if said.get(t) != "active")
        else:
            unsure.update(own)
    if fits < 3:                                    # marks switched off, or not the map at all
        return said, set()
    hidden = [px(p) for p in covers] + [(x, y) for _, _, x, y in seen]
    clear = lambda p: (x0 + 25 < p[0] < x1 - 25 and y0 + 25 < p[1] < y1 - 25 and not any(a - 20 < p[1] < b + 20 and c - 20 < p[0] < d + 20 for a, b, c, d in PANELS)
                       and all(hypot(p[0] - a, p[1] - b) > CLOSE for a, b in hidden))
    gone = {t for t, s in known.items() if s in ("active", "available") and t in here and t not in said and t not in unsure and quests[t]["kind"] not in LISTED
            and all(clear(p) for p in [here[t], *(map(px, quests[t]["spots"]) if s == "active" else ())])}
    return said, gone


def mine(tasks, faction):
    """The quests your faction can have: one name may stand for a version per faction, each in its own town."""
    names = defaultdict(set)
    for t in tasks.values():
        names[t["name"]].add(t["region"])
    towns = set(FACTION_REGION.values())
    other = lambda t: faction and t["region"] in towns and t["region"] != FACTION_REGION.get(faction) and len(names[t["name"]] & towns) > 1
    return {k: t for k, t in tasks.items() if not other(t)}
