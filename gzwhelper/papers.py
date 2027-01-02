"""The papers with door codes: point at one and read it, and the helper keeps the code and the door it is for.

The game's prompt says "Read" on everything that can be read. What the screen shows right after that is read as text, wherever
it stands, and the picture is kept too, so nothing is lost when a handwritten number cannot be made out. Which door it opens
follows from where you stand, from the words on the paper and from the quests you are on. In doubt you are asked."""
import re
from math import hypot

import cv2

from . import codes, readers

PART = (190, 1330, 300, 2260)           # the picture without the bars at the edges
WAIT, EVERY, LOOKS = 12.0, .8, 14       # seconds after the prompt is gone, seconds between two looks, and how many
# A lone number is found at one size and missed at the next, so every look is another one: (the part of the picture, its scale)
NEAR = (420, 1020, 830, 1730)
VIEWS = ((PART, .5), (NEAR, .8), (PART, .4), (NEAR, .5), (PART, .7), (NEAR, 1.2))
KEEP = 20
WORD = re.compile(r"\b(code|combination|keypad|pin|password|passcode|lock)\b", re.I)
NUMBER = re.compile(r"(?<![\w.,:/-])(\d(?:[ -]?\d){2,5})(?![\w:/%-]|[.,]\d)")
SHORT = re.compile(r"(?<![\w.,:/-])(\d(?:[ -]?\d){0,5})(?![\w:/%-]|[.,]\d)")
MENUS = {"EQUIPMENT", "CARRIERS", "CONTAINER", "VENDORS", "HIDEOUT"}
OWN = {"read", "take", "select", "scroll", "f", "r", "close", "back", "esc"}
DULL = {"the", "and", "for", "its", "door", "locked", "room", "code", "with", "from", "that", "this", "where", "you", "near", "note", "sticky", "folder", "table", "desk", "building", "office", "inside", "front", "first", "second", "half"}
words = lambda t: {w for w in re.findall(r"[a-z]{3,}", t.lower())} - DULL


def code_in(rows, name="", short=False):
    """The code among the lines of text on the screen, or None. short: a part of a code can be one or two digits."""
    texts = [r["t"] for r in rows]
    if MENUS & {t.upper() for t in texts}:
        return None
    clean = lambda m: re.sub(r"\D", "", m[1])
    for i, t in enumerate(texts):                       # "code: 4821", also when the number stands on the next line
        w = WORD.search(t)
        if w:
            for part in (t[w.end():], *(texts[i + 1:i + 2])):
                if m := NUMBER.search(part):
                    return clean(m)
    said = [t for t in texts if t.lower() not in OWN and t.lower() != name.lower()]
    if sum(len(t.split()) for t in said) > 14:
        return None                                     # a long letter: a number in it may be a date or anything
    alone = [(r, m) for r in rows if (m := (SHORT if short else NUMBER).fullmatch(r["t"].strip(" .#*\"'")))]
    if not alone:
        return None
    return clean(min(alone, key=lambda a: hypot((a[0]["x"] + a[0]["x2"]) / 2 - 1280, (a[0]["y"] + a[0]["y2"]) / 2 - 720))[1])


def doors(spot, text="", active=(), titles=None):
    """Whose code this can be, the likeliest first: [(quest, which of its papers, how likely)]."""
    out, said = [], words(text)
    for t, (opens, _, at) in codes.CODES.items():
        for i, (x, y, r, what) in enumerate(at):
            far = max(0, hypot(x - spot["x"], y - spot["y"]) - r)
            if far > .5 + min(spot["off"] / 97.5, 1.5):
                continue
            own = words(opens + " " + what + " " + (titles or {}).get(t, ""))
            out.append((t, i, round((3 if t in active else 0) + 2 * len(said & own) - 2 * far, 2)))
    return sorted(out, key=lambda o: -o[2])


class Papers:
    def __init__(self, state, guide, folder):
        self.state, self.folder = state, folder
        self.titles = {t: v["name"] for t, v in guide["tasks"].items()}
        self.now, self.last = None, 0.0

    @property
    def all(self):
        return self.state.d.setdefault("papers", [])

    def point(self, name, spot, now):
        """The prompt says you can read this."""
        p = self.now
        if not p or p["name"] != name or now - p["at"] > WAIT:
            self.now = {"name": name, "spot": spot, "at": now, "looks": 0, "n": 0, "read": {}, "best": None, "done": False}
        else:
            p["at"] = now

    def still(self, now):
        if self.now and now - self.now["at"] < 5:
            self.now["at"] = now

    def waiting(self, now):
        p = self.now
        return bool(p and not p["done"] and p["looks"] < LOOKS and now - p["at"] < WAIT and now - self.last >= EVERY)

    def due(self, now):
        """The time to read it is over, and nobody has said what came of it."""
        p = self.now
        return bool(p and not p["done"] and (now - p["at"] >= WAIT or p["looks"] >= LOOKS))

    def look(self, ocr, frame, now, active=(), prompt=False):
        """One look at the screen. Twice the same number is the code. prompt: the paper is only pointed at, not opened yet."""
        p, self.last = self.now, now
        part, scale = VIEWS[p["n"] % len(VIEWS)]
        p["n"] += 1
        rows = [r for r in readers.lines(ocr, frame, part, scale) if r["s"] > .6]
        if MENUS & {r["t"].upper() for r in rows}:
            return None
        rows = [r for r in rows if r["t"].lower() not in OWN and r["t"].lower() != p["name"].lower()]
        if not prompt:
            p["looks"] += 1
        text = " ".join(r["t"] for r in rows)[:600]
        can = p["spot"] and doors(p["spot"], p["name"] + " " + text, active, self.titles) or []
        got = code_in(rows, p["name"], bool(can) and len(codes.CODES[can[0][0]][2]) > 1)
        if not prompt and len(text) > len((p["best"] or ("",))[0]):
            p["best"] = text, cv2.resize(frame[PART[0]:PART[1], PART[2]:PART[3]], None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
        if got:
            p["read"][got] = p["read"].get(got, 0) + 1
            if p["read"][got] >= 2:
                shot = cv2.resize(frame[PART[0]:PART[1], PART[2]:PART[3]], None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
                return self.keep(got, text, shot, can, now)
        return None

    def end(self, now, active=()):
        """Read, but no code in it that could be made out: where a code is known to be, the picture is kept for you."""
        p = self.now
        if not p or p["done"] or now - p["at"] < WAIT and p["looks"] < LOOKS:
            return None
        p["done"] = True
        can = p["best"] and p["spot"] and doors(p["spot"], p["name"] + " " + p["best"][0], active, self.titles)
        return self.keep(None, *p["best"], can, now) if can and len(p["best"][0]) > 2 else None

    def keep(self, code, text, shot, can, now):
        p = self.now
        p["done"] = True
        sure = bool(can) and (len(can) == 1 or can[0][2] - can[1][2] >= 1.5)
        row = {"id": str(int(now * 10)), "at": round(now), "name": p["name"], "code": code, "text": text, "x": p["spot"] and p["spot"]["x"], "y": p["spot"] and p["spot"]["y"],
               "quest": can[0][0] if sure else None, "part": can[0][1] if sure else 0, "maybe": [] if sure else [[t, i] for t, i, _ in can[:4]], "left": False}
        self.folder.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(self.folder / f"{row['id']}.jpg"), shot, [1, 85])
        with self.state.lock:
            same = [o for o in self.all if row["quest"] and (o["quest"], o["part"]) == (row["quest"], row["part"]) or o["name"] == row["name"] and row["code"] and o["code"] == row["code"] and abs((o["x"] or 0) - (row["x"] or 0)) < 1]
            if not code and any(o["code"] and not o["left"] for o in same):
                (self.folder / f"{row['id']}.jpg").unlink(missing_ok=True)
                return None                     # read again, only worse
            for o in [*same, *[o for o in self.all if o not in same][KEEP - 1:]]:
                self.drop(o["id"])
            self.all.insert(0, row)
        self.state.save()
        return row

    def drop(self, i):
        with self.state.lock:
            if any(o["id"] == i for o in self.all):
                self.state.d["papers"] = [o for o in self.all if o["id"] != i]
                (self.folder / f"{i}.jpg").unlink(missing_ok=True)

    def change(self, i, code=None, quest=None, part=0):
        """Your word on it: another number, or which door it is for."""
        with self.state.lock:
            row = next(o for o in self.all if o["id"] == i)
            if code is not None:
                if not re.fullmatch(r"\d{1,8}", code):
                    raise ValueError
                row["code"] = code
            if quest is not None:
                if quest not in codes.CODES or not 0 <= part < len(codes.CODES[quest][2]):
                    raise ValueError
                row |= {"quest": quest, "part": part, "maybe": []}
        self.state.save()
        return row

    def leave(self):
        """Out of the raid: the next server can have other codes."""
        with self.state.lock:
            for o in self.all:
                o["left"] = True
        self.now = None
