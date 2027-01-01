"""Which steps of your quests are finished, and how sure that is.

XP is never looked at: the game also gives it for finding a new place. What counts:
  map     your in-game map puts a tick on it, with a dotted line to the next step
  tasks   the box in front of the step on the Tasks screen is ticked (or its count is full)
  notice  the message at the bottom right says "Objective completed" with the quest and the step
  reach   you got to the place of a step that only asks you to go there
  left    you spent a while at the place and went on: the page asks you, the route stays as it is
  you     you said so
  after   a door code you no longer need: the step behind that door is finished
An empty box on the Tasks screen beats everything else."""
import re
from functools import lru_cache
from math import hypot
from time import time

import cv2
import numpy as np

CELL = 97.5
JUMP = 300              # metres nobody walks between two looks: you died, or flew
STAY, THERE, AWAY = 20, 4, 80           # seconds at a stop, seconds to have reached it, metres that mean you went on
SURE = ("map", "tasks", "notice", "you")
WHOLE = "*"              # stands among the steps of a quest when all of it is finished
PLACE = re.compile(r"discover|explor|new (?:location|place|area)|location (?:found|identified)|landing zone|\bunlocked", re.I)
WORDS = re.compile(r"objective|complet|fail|task|quest", re.I)          # anything else with a green edge is gear in your bag
plain = lru_cache(20000)(lambda t: re.sub(r"[^a-z0-9]", "", t.lower()))
spot = lambda g: f"{plain(g['text'])}@{g['x']:.2f},{g['y']:.2f}"


def twins(steps):
    """Some quests have several steps with the very same words, each at a place of its own: four caches to
    locate, two houses to recon. Those are marked, because there the words do not say which one is done."""
    seen = {}
    for s in steps:
        seen.setdefault(plain(s["text"]), set()).add(s.get("n"))
    return [dict(s, twin=True) if "x" in s and len(seen[plain(s["text"])]) > 1 else s for s in steps]


def reach(g):
    """How far from its marker, in metres, a step can still be done."""
    return max(60, g.get("r", 0) * CELL + 30) if not g.get("exact", True) else 60


class Progress:
    def __init__(self, state):
        self.d = state.d.setdefault("steps", {})
        self.lock, self.visit, self.last = state.lock, {}, None

    def how(self, g):
        """Why this step counts as done, or None."""
        mine = self.d.get(g["task"], {})
        hit = mine.get(plain(g["text"])) or mine.get(spot(g)) or mine.get(WHOLE)
        return hit and hit["how"]

    def done(self, g):
        """Finished for real. Having been there is only a reason to ask."""
        return self.how(g) not in (None, "left")

    def whole(self, task):
        """The game said "Task completed": nothing of it is left to do out there."""
        return WHOLE in self.d.get(task, {})

    def complete(self, task, now=None):
        with self.lock:
            self.d.setdefault(task, {})[WHOLE] = {"how": "notice", "at": now or time()}

    def mark(self, g, how, now=None):
        with self.lock:
            key = plain(g["text"]) if how in SURE and not g.get("twin") else spot(g)
            mine = self.d.setdefault(g["task"], {})
            if how in SURE and not g.get("twin"):       # no guess needed any more
                for k in [k for k in mine if k.startswith(key + "@")]:
                    del mine[k]
            mine[key] = {"how": how, "at": now or time()}

    def clear(self, g):
        """Not done after all."""
        with self.lock:
            mine = self.d.get(g["task"], {})
            for k in [k for k in mine if k == WHOLE or (k in (plain(g["text"]), spot(g)) if g.get("twin") else k.split("@")[0] == plain(g["text"]))]:
                del mine[k]
        for k in [k for k in self.visit if k[0] == g["task"]]:
            del self.visit[k]

    def codes(self, task, spots):
        """Behind the door already? Then its code is of no use any more."""
        for g in spots:
            if g.get("code") and not self.done(dict(g, task=task)) and any(not s.get("code") and s.get("n", 0) >= g["code"] and self.done(dict(s, task=task)) for s in spots):
                self.mark(dict(g, task=task), "after")

    def forget_codes(self):
        """You left the raid. The next server can have another code."""
        from .codes import GET
        with self.lock:
            for mine in self.d.values():
                for k in [k for k, v in mine.items() if k.startswith(plain(GET)) and v["how"] != "after"]:
                    del mine[k]

    def keep(self, active):
        """A quest that is over, or failed, starts from nothing next time."""
        with self.lock:
            for t in [t for t in self.d if t not in active]:
                del self.d[t]

    def panel(self, task, boxes, now=None, steps=()):
        """The Tasks screen: [text, ticked]. That is the game's own word."""
        for text, ticked in boxes:
            same = sorted((s for s in steps if s.get("twin") and s["text"] == text), key=lambda s: s["n"] or 0)
            if same:                            # one box for each of them, in the game's order
                own = [b for t, b in boxes if t == text]
                if len(own) == len(same) or all(own):
                    for s, b in zip(same, own if len(own) == len(same) else [True] * len(same)):
                        (self.mark(dict(s, task=task), "tasks", now) if b else self.clear(dict(s, task=task)))
                continue
            g = {"task": task, "text": text}
            if ticked:
                self.mark(g, "tasks", now)
            else:
                self.clear(g)

    def map(self, steps, done, todo, near=.15, now=None):
        """The in-game map: where it has ticks and where it still has marks. steps: all of
        the quests you are on, each with the places where the game draws it."""
        spots = lambda g: g.get("marks") or [[g["x"], g["y"]]]
        at = lambda g, l: any(hypot(x - a, y - b) <= near for x, y in spots(g) for a, b in l)
        new = []
        for one in done:
            here = sorted((g for g in steps if at(g, [one])), key=lambda g: g.get("n", 0))
            if len({g["task"] for g in here}) != 1 or any(self.how(g) in SURE for g in here):
                continue                        # of two quests, or known already
            # Several steps can share one circle, and one tick says that the first of them is done.
            for g in here[:1] if here[0].get("twin") else [g for g in here if g["text"] == here[0]["text"]]:
                self.mark(g, "map", now)
                new.append(g)
        for one in todo:
            here = [g for g in steps if at(g, [one])]
            if len({(g["task"], g["text"]) for g in here}) == 1 and self.how(here[0]) in ("left", "reach"):
                self.clear(here[0])             # still marked, so not done after all
        return new

    def which(self, g, steps, at):
        """The message names a step that is there more than once: the open one you stand at. None when that is not clear."""
        if not g.get("twin"):
            return g
        far = lambda s: hypot(s["x"] - at["x"], s["y"] - at["y"]) * CELL
        left = [dict(s, task=g["task"]) for s in steps if s.get("twin") and s["text"] == g["text"] and not self.done(dict(s, task=g["task"]))] if at and not at.get("lost") else []
        s = min(left, key=lambda s: (round(far(s)), s["n"] or 0), default=None)
        s = s if s and far(s) <= reach(s) + at["off"] + 40 else None
        row = sorted((dict(s, task=g["task"]) for s in steps if s.get("twin") and s["text"] == g["text"]), key=lambda s: s["n"] or 0)
        if len(row) > 1 and all(a["n"] in b.get("after", ()) for a, b in zip(row, row[1:])):      # one opens after another: it is the next one
            return s if s and at["off"] <= 40 else next((s for s in row if not self.done(s)), None)
        return s

    def walk(self, goals, at, now=None):
        """at: where you are. Returns the steps you are at that are still open."""
        now, near = now or time(), []
        if self.last and hypot(self.last[0] - at["x"], self.last[1] - at["y"]) * CELL > JUMP:
            self.visit.clear()                  # that is not walking away from a finished step
        self.last = at["x"], at["y"]
        for g in goals:
            k = (g["task"], spot(g))
            if self.how(g):
                self.visit.pop(k, None)
                continue
            far = hypot(g["x"] - at["x"], g["y"] - at["y"]) * CELL
            if far <= reach(g) + at["off"]:
                near.append(g)
            v = self.visit.get(k)
            if far <= (reach(g) if not g.get("exact", True) else max(20, at["off"])):
                v = self.visit.setdefault(k, {"since": now, "last": now, "stay": 0})
                v["stay"], v["last"] = v["stay"] + min(now - v["last"], 5), now
                if g.get("by") == "reach" and v["stay"] >= THERE:
                    self.mark(g, "reach", now)
            elif v:
                v["last"] = now
                if far > reach(g) + AWAY:
                    del self.visit[k]
                    if v["stay"] >= STAY:
                        self.mark(g, "left", now)
        return near


def ticked(frame, x, y):
    """The box left of a step at (x, y), the left edge and middle of its text: True, False,
    or None when there is no box. Only empty ones look the same inside as beside them."""
    x, y = int(x), int(y)
    part = frame[max(0, y - 24):y + 20, max(0, x - 50):x - 6].astype(np.int16)
    if part.shape[:2] != (44, 44):
        return None
    grey = part.max(axis=2)
    best = None
    for size in (20, 21, 22, 23, 24):           # the grey edge of the box: the place where a square ring stands out most
        for i in range(0, 44 - size):
            for j in range(0, 44 - size):
                b = grey[i:i + size, j:j + size]
                edge = min(b[0].mean(), b[-1].mean(), b[:, 0].mean(), b[:, -1].mean())
                if best is None or edge > best[0]:
                    best = edge, i, j, size
    edge, i, j, size = best
    if edge < 60:
        return None
    inside = part[i + 5:i + size - 5, j + 5:j + size - 5]
    level = inside.max(axis=2)              # a tick is as grey as the edge, and thin: go by contrast
    empty = np.percentile(level, 25)
    share = float((level > empty + .45 * (edge - empty)).mean()) if edge - empty > 25 else 1.0
    return True if share > .12 else False if share < .05 else None


TOAST = (980, 1420, 1998, 2536)         # where message boxes stand, on a 2560 x 1440 picture


def toast_at(frame):
    """The top of the highest box with a green edge at the bottom right, or None. The box
    for a new place has no such edge. Quick enough to ask of every picture."""
    y0, y1, x0, x1 = TOAST
    part = frame[y0:y1, x0:x1].astype(np.int16)
    green = (part[:, :, 1] > 70) & (part[:, :, 1] - part[:, :, 2] > 40) & (part[:, :, 1] - part[:, :, 0] > 15)
    red = (part[:, :, 2] > 90) & (part[:, :, 2] - part[:, :, 1] > 50) & (part[:, :, 2] - part[:, :, 0] > 50)        # its colour for a failed quest
    rows = np.flatnonzero((green.mean(axis=1) > .6) | (red.mean(axis=1) > .6))
    return int(rows[0]) + y0 if len(rows) else None


def toast_failed(rows, quests, names=()):
    """The quests the message says have failed: their name, and "Task failed" under it."""
    from rapidfuzz import fuzz
    rows, out = sorted((r for r in rows if len(plain(r["t"])) > 3), key=lambda r: r["y"]), []
    for up, r in zip(rows, rows[1:]):
        if fuzz.ratio("taskfailed", plain(r["t"])) >= 88:
            name = plain(up["t"])
            best = max(quests, key=lambda t: fuzz.ratio(name, plain(quests[t][0])), default=None)
            sure = best and fuzz.ratio(name, plain(quests[best][0]))
            if sure and sure >= 88 and not any(fuzz.ratio(name, plain(n)) > sure for n in names):
                out.append(best)
    return out


def toast(rows, quests, names=()):
    """What the message says you finished: its steps, or {"task", "whole"} for "Task completed", which is all the
    game says for the last step. rows: its lines of text, quests: {task: (name, its steps)} you are on,
    names: of every quest there is, so that Market Research IX is never taken for X.
    The game writes "Objective completed:" between the quest and the step. For a new place it writes
    "Location Discovered" and the XP, and that says nothing about a quest."""
    from rapidfuzz import fuzz
    rows = sorted((r for r in rows if len(plain(r["t"])) > 3), key=lambda r: r["y"])
    whole = [i for i, r in enumerate(rows) if i and fuzz.ratio("taskcompleted", plain(r["t"])) >= 88]
    heads = sorted({i for i, r in enumerate(rows) if i and fuzz.partial_ratio("objectivecompleted", plain(r["t"])) >= 85} | set(whole))
    found = []
    for i, end in zip(heads, [h - 1 for h in heads[1:]] + [len(rows)]):
        name = plain(rows[i - 1]["t"])
        task = max(quests, key=lambda t: fuzz.ratio(name, plain(quests[t][0])), default=None)
        sure = task is not None and fuzz.ratio(name, plain(quests[task][0]))
        if not sure or sure < 88 or any(fuzz.ratio(name, plain(n)) > sure for n in names):
            continue
        if i in whole:
            found.append({"task": task, "whole": True})
            continue
        for r in rows[i + 1:end]:
            said = plain(r["t"])                # long steps are cut off with three dots
            fits = sorted(((fuzz.ratio(said, plain(g["text"])[:len(said)]), k) for k, g in enumerate(quests[task][1]) if len(said) >= min(8, len(plain(g["text"])))), reverse=True)
            if fits and fits[0][0] >= 86:       # "the first station" and "the third station" are close: clearly the best one, or none
                best = quests[task][1][fits[0][1]]
                if all(s <= fits[0][0] - 3 for s, k in fits if quests[task][1][k]["text"] != best["text"]):
                    found.append(dict(best, task=task))
    return found
