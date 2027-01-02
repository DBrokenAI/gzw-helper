"""What the game says you are looking at or looting: read off the screen,
priced, and remembered with the place it was found."""
import json
import re
from math import hypot
from time import time

import cv2
import numpy as np

from .match import _abbreviates

CELL = 97.5
GOOD = 3000                             # dollars a slot: about the best quarter of all loot
ROWS = (741, 784, 827)                  # where the highlighted line of the prompt can be
PROMPT = (682, 850, 1466, 1812)
HEAD = (172, 208, 1740, 2010)
INSIDE, CARRIED = (225, 1385, 1735, 2535), (225, 1385, 905, 1665)


class Prices:
    def __init__(self, path):
        d = json.loads(path.read_text("utf8")) if path.is_file() else {"items": {}, "updated": None}
        self.items, self.updated = d["items"], d["updated"]
        self.low = {_plain(n): n for n in self.items}
        self.cache = {}

    def name(self, text):
        """The full name printed when you look at something."""
        from rapidfuzz import fuzz, process
        t = _plain(text)
        if t in self.low:
            return self.low[t]
        hit = process.extractOne(t, list(self.low), scorer=fuzz.ratio, score_cutoff=90) if len(t) > 5 else None
        return hit and self.low[hit[0]]

    def label(self, text, items=None):
        """The short name on a tile. None rather than a guess when two fit."""
        text = text.strip(" .\u2026")
        if text not in self.cache:
            got = self.low.get(_plain(text))
            if not got and items and (i := items.find(text)):
                got = self.low.get(_plain(items.names_by_id.get(i, "")))
            if not got:
                top = sorted(((_abbreviates(text, n), n) for n, v in self.items.items() if v["type"] not in ("keys", "ammunition")), reverse=True)[:2]
                if len(top) == 2 and top[0][0] >= .85 and top[0][0] - top[1][0] >= .03:
                    got = top[0][1]
            self.cache[text] = got
        return self.cache[text]

    def each(self, name):
        v = self.items.get(name)
        return v["price"] / v["slots"] if v and v["sell"] else 0


def _plain(t):
    return re.sub(r"[^a-z0-9]", "", t.lower())


def prompt_open(frame):
    """The amber line of the "Take / Loot" prompt, a plain colour check."""
    for y in ROWS:
        c = frame[y - 10:y + 12, 1630:1760].reshape(-1, 3).astype(np.float32)
        b, g, r = c.mean(0)
        if 80 < r < 190 and .5 < g / r < .8 and b / r < .3 and c.std(0).max() < 16:
            return True
    return False


def read_prompt(ocr, frame):
    """(name, what you can do with it) or None."""
    y0, y1, x0, x1 = PROMPT
    img = cv2.resize(frame[y0:y1, x0:x1], None, fx=1.4, fy=1.4, interpolation=cv2.INTER_CUBIC)
    name, acts = None, []
    for text, box, score in ocr(img):
        y = float(np.asarray(box)[:, 1].mean()) / 1.4 + y0
        t = text.strip()
        if score < .8 or len(t) < 3:
            continue
        if y < 718:
            name = f"{name} {t}" if name else t
        elif t in ("Take", "Loot", "Open", "Close", "Unlock", "Read"):
            acts.append(t)
    if name and re.search(r"\bDEAD\b", name):
        name = "Body"                       # someone's name is nobody's business
    return (name, acts) if name and acts else None


def looting(ocr, frame):
    """True on the screen that shows a container beside what you carry."""
    y0, y1, x0, x1 = HEAD
    return any("CONTAINER" in t.upper() for t, _, s in ocr(cv2.resize(frame[y0:y1, x0:x1], None, fx=1.5, fy=1.5)) if s > .7)


def labels(ocr, frame, area):
    y0, y1, x0, x1 = area
    out = []
    for text, box, score in ocr(frame[y0:y1, x0:x1]):
        t = text.strip()
        if score > .7 and re.search(r"[A-Za-z]{2}", t) and not t.lower().startswith("searching") and t.upper() not in ("CONTAINER", "CRIMSON", "SHIELD", "CARRIERS"):
            out.append(t)
    return out


class Finds:
    """Everything you came across, newest last. A container is one entry however
    long you search it."""

    def __init__(self, state, prices, items, boxes, now=time):
        self.s, self.p, self.items, self.now = state, prices, items, now
        self.boxes = boxes                  # known containers: x, y, box
        self.s.d.setdefault("finds", [])
        self.look = self.open = None        # what is on screen now; the container being searched
        self.bag = None                     # what you carried at the last looting screen
        self.near = None                    # the last container named by a prompt

    def seen(self, name, acts, spot, now):
        full = self.p.name(name)
        self.look = {"name": full or name, "known": bool(full), "take": "Take" in acts, "at": now}
        if "Loot" in acts:
            self.near = (name, now)
            return self.home(name, spot)
        if "Take" in acts and full:
            self._loose(full, spot, now)
        return None

    def home(self, box, spot):
        """The one known container of this kind you can be standing at, if only one fits."""
        if not spot or spot["lost"]:
            return None
        reach = min(max(30, 1.4 * spot["off"]), 60)         # not every container is on the list, so never a big jump
        near = [b for b in self.boxes if b["box"].lower() == box.lower() and hypot(b["x"] - spot["x"], b["y"] - spot["y"]) * CELL < reach]
        near = [b for i, b in enumerate(near) if all(hypot(b["x"] - c["x"], b["y"] - c["y"]) * CELL > 4 for c in near[:i])]
        return near[0] if len(near) == 1 else None

    def _loose(self, name, spot, now):
        with self.s.lock:
            for f in reversed(self.s.d["finds"][-12:]):
                if f["box"] is None and f["in"] == [name] and now - f["t"] < 180:
                    return
            self._add(None, [name], spot, now)

    def _add(self, box, inside, spot, now):
        f = {"t": round(now), "x": spot and round(spot["x"], 2), "y": spot and round(spot["y"], 2), "off": spot and spot["off"], "box": box, "in": inside, "took": []}
        self.s.d["finds"].append(f)
        del self.s.d["finds"][:-3000]
        return f

    def search(self, inside, carried, spot, now):
        """One look at the looting screen."""
        box = self.near[0] if self.near and now - self.near[1] < 90 else None
        names = [self.p.label(t, self.items) or t for t in inside]
        mine = [self.p.label(t, self.items) or t for t in carried]
        with self.s.lock:
            if not self.open or now - self.open["seen"] > 25 or self.open["box"] != box:
                home = self.home(box, spot) if box else None
                at = dict(home, off=6) if home else spot
                self._grabbed(self.open and self.open["entry"], self.bag, mine, now)
                self.open = {"box": box, "had": mine, "entry": self._add(box, [], at, now)}
            o, f = self.open, self.open["entry"]
            o["seen"] = now
            for n in set(names):
                f["in"] += [n] * max(0, names.count(n) - f["in"].count(n))
            # Taken: gone from the container and one more of it on you.
            for n in set(f["in"]):
                k = min(f["in"].count(n) - names.count(n), mine.count(n) - o["had"].count(n))
                f["took"] += [n] * max(0, k - f["took"].count(n))
            self._grabbed(f, o["had"], mine, now)
            self.bag = mine
        return f

    def _grabbed(self, f, had, mine, now):
        """Things on you that were not there before: taken too quickly to be seen
        in the container, so they belong to it, unless they lay loose."""
        if not f or had is None or now - f["t"] > 600:
            return
        loose = [n for g in self.s.d["finds"][-20:] if g["box"] is None and now - g["t"] < 600 for n in g["in"]]
        for n in set(mine):
            if n in self.p.items and n not in loose:
                k = mine.count(n) - had.count(n) - f["took"].count(n)
                if k > 0:
                    f["took"] += [n] * k
                    f["in"] += [n] * max(0, f["took"].count(n) - f["in"].count(n))

    def spots(self, limit=12):
        """Your own finds put together by place, best paying first."""
        out = []
        with self.s.lock:
            log = [f for f in self.s.d["finds"] if f["x"] is not None and (f["off"] or 0) <= 60]
        for f in log:
            here = next((s for s in out if hypot(s["x"] - f["x"], s["y"] - f["y"]) * CELL < 60), None)
            if not here:
                out.append(here := {"x": f["x"], "y": f["y"], "looks": 0, "worth": 0, "good": {}, "last": 0})
            here["looks"] += 1
            here["last"] = max(here["last"], f["t"])
            for n in f["in"]:
                if self.p.each(n) >= GOOD:
                    here["good"][n] = here["good"].get(n, 0) + 1
                    here["worth"] += self.p.items[n]["price"]
        out = [dict(s, good=sorted(([n, k, self.p.items[n]["price"]] for n, k in s["good"].items()), key=lambda g: -g[1] * g[2])[:4],
                    each=round(s["worth"] / s["looks"])) for s in out if s["good"]]
        return sorted(out, key=lambda s: -s["each"])[:limit]

    def recent(self, n=15):
        with self.s.lock:
            log = [dict(f) for f in self.s.d["finds"] if f["in"]][-n:][::-1]
        return [dict(f, items=[[i, round(self.p.items[i]["price"]) if i in self.p.items and self.p.items[i]["sell"] else None, self.p.each(i) >= GOOD] for i in f["in"]]) for f in log]


TRADERS = {"labrat": "Lab Rat"} | {n: n.title() for n in ("artisan", "gunny", "turncoat", "banshee", "handshake", "vulture")}      # who pays that price


class Advice:
    """Keep it, sell it or leave it."""

    def __init__(self, guide, prices):
        self.g, self.p = guide, prices
        self.ids = {_plain(v["name"]): k for k, v in guide["items"].items()}

    def about(self, name, tasks, short, have, built={}):
        """tasks: {id: status}; short: {item id: how many the hideout quest still lacks}."""
        k, why, later = _plain(name), [], []
        iid = self.ids.get(k)
        for t, v in self.g["tasks"].items():
            hand = next((h for h in v.get("hand") or [] if _plain(h["name"]) == k), None)
            if not hand and (not iid or iid not in v["items"]) or tasks.get(t) in ("done", "failed"):
                continue
            n = f"{hand['n']} for " if hand and hand["n"] > 1 else "For "
            (why if tasks.get(t) == "active" else later).append((tasks.get(t) == "available", n + v["name"]))
        if iid and short.get(iid):
            why.append((True, f"Your hideout quest needs {short[iid]} more"))
        elif iid:
            # built: {station: the level you have}. What is built asks for nothing any more.
            left = [(s["id"], n) for s in self.g["hideout"]["stations"] for l in s["levels"] if l["level"] > built.get(s["id"], 0) for i, n in l["cost"] if i == iid]
            need = sum(n for _, n in left)
            if need > have.get(iid, 0):
                sure = all(s in built for s, _ in left)
                later.append((False, f"Hideout upgrades {'still use' if sure else 'use up to'} {need}, you have {have.get(iid, 0)}"))
        uses = [(n, r) for r in self.g.get("recipes", ()) for i, n in r["needs"] if i == iid]
        craft = [(n, r["makes"]) for n, r in uses if not r["apart"]]
        if craft and have.get(iid, 0) < max(n for n, _ in craft):
            later.append((False, "Crafts " + (", " if len(craft) > 2 else " and ").join(m for _, m in craft[:2]) + (f" and {len(craft) - 2} more" if len(craft) > 2 else "")))
        apart = next((r for _, r in uses if r["apart"]), None)
        item = self.p.items.get(name)
        if item and item["type"] == "keys":
            why.append((True, "A key"))
        money = item["price"] if item and item["sell"] else 0
        each = self.p.each(name)
        later.sort(key=lambda w: not w[0])
        do = "keep" if why else "later" if later else "sell" if each >= GOOD else "small" if money else "none"
        says = [w[1] for w in (why or later)[:2]]
        if apart and len(says) < 2:
            says.append("Or take it apart in your hideout: " + ", ".join(f"{n} × {self.g['items'][i]['name']}" for i, n in apart["gives"][:3]))
        return {"name": name, "do": do, "why": says, "to": TRADERS.get(item["to"]) if money else None, "price": round(money), "slots": item["slots"] if item else None, "good": each >= GOOD}
