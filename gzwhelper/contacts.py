"""Contact calls: you are shot at, turn to where it came from and press one key. Your map and your team's then show a wedge
that way from where you stood, which fades. Two calls from different places cross, and that is an area.

Only ever a player's own word, like a call over voice chat. The helper does not look or listen for enemies itself."""
import ctypes
import re
import secrets
import threading
import time
from ctypes import wintypes
from math import atan2, cos, degrees, hypot, radians, sin

from .track import CELL

LAST, AGAIN = 120, 4                # seconds a call stays, and within which another press means how far
FAR = (None, 50, 150, 300)          # metres, one press after the other
WIDE, REACH = 8.0, 350.0            # degrees you may be off by to each side, and metres a call without a distance reaches
TOGETHER = 45                       # seconds between two calls that can still be about the same enemy
KEYS = {**{f"F{n}": 0x6F + n for n in range(5, 13) if n != 12}, "Insert": 0x2D, "End": 0x23, "Page Down": 0x22, "Pause": 0x13}      # F12 is the debugger's and Steam's
WAYS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")


def word(way):
    return WAYS[round(way / 45) % 8]


def cross(a, b):
    """{x, y, r} in cells and metres where two calls meet, or None: too much alike, behind one of you, or too far."""
    ax, ay, bx, by = (v * CELL for v in (a["x"], a["y"], b["x"], b["y"]))
    u, v = ((sin(radians(c["way"])), cos(radians(c["way"]))) for c in (a, b))
    d = u[0] * v[1] - u[1] * v[0]                       # the sine of the angle between them
    if hypot(ax - bx, ay - by) < 15 or abs(d) < .25:
        return None
    s = ((bx - ax) * v[1] - (by - ay) * v[0]) / d
    t = ((bx - ax) * u[1] - (by - ay) * u[0]) / d
    if not (5 < s < 600 and 5 < t < 600):
        return None
    r = max(hypot(s * radians(WIDE), a["off"]), hypot(t * radians(WIDE), b["off"])) / abs(d) ** .5
    return None if r > 150 else {"x": (ax + s * u[0]) / CELL, "y": (ay + s * u[1]) / CELL, "r": round(max(r, 15))}


class Contacts:
    def __init__(self):
        self.mine, self.lock = [], threading.Lock()

    def call(self, me, now):
        """You pressed the key. me: where you are and look, as the tracker knows it. The call, or None when nobody knows that."""
        if not me or me.get("flying") or me["lost"] or me.get("heading") is None:
            return None
        with self.lock:
            last = self.mine[-1] if self.mine else None
            if last and now - last["pressed"] < AGAIN:
                last["pressed"], last["far"] = now, FAR[(FAR.index(last["far"]) + 1) % len(FAR)]
                last["v"] += 1
                return dict(last)
            one = {"id": secrets.token_hex(4), "x": round(me["x"], 4), "y": round(me["y"], 4), "off": round(me["off"]), "way": round(me["heading"] % 360, 1), "far": None, "at": now, "pressed": now, "v": 0}
            self.mine = [c for c in self.mine if now - c["at"] < LAST][-3:] + [one]
            return dict(one)

    def clear(self, which=None):
        with self.lock:
            self.mine = [c for c in self.mine if which and c["id"] != which]

    def telling(self, now):
        """What goes to your team."""
        with self.lock:
            return [[c["id"], c["x"], c["y"], c["off"], c["way"], c["far"], round(now - c["at"], 1)] for c in self.mine if now - c["at"] < LAST]

    @staticmethod
    def check(rows, now):
        """A teammate's calls. Raises when they make no sense."""
        out = []
        for i, x, y, off, way, far, age in rows[:4]:
            x, y, off, way, age = (float(v) for v in (x, y, off, way, age))
            if not (isinstance(i, str) and re.fullmatch(r"[0-9a-f]{8}", i) and 80 < x < 270 and 80 < y < 200 and 0 <= off < 1e4 and 0 <= way <= 360 and 0 <= age < 1e4 and far in FAR):
                raise ValueError
            out.append({"id": i, "x": x, "y": y, "off": off, "way": way, "far": far, "at": now - age})
        return out

    def view(self, theirs, me, now):
        """Everything to draw. theirs: {teammate: their calls}."""
        with self.lock:
            rows = [dict(c, who=None) for c in self.mine] + [dict(c, who=w) for w, l in sorted(theirs.items()) for c in l]
        rows = sorted((c for c in rows if now - c["at"] < LAST), key=lambda c: c["at"])
        areas, used = [], set()
        for i, b in reversed(list(enumerate(rows))):            # the newest pairs count, every call once
            for a in reversed(rows[:i]):
                if not used & {a["id"], b["id"]} and b["at"] - a["at"] < TOGETHER and (o := cross(a, b)):
                    used |= {a["id"], b["id"]}
                    areas.append(o | {"at": b["at"], "ids": [a["id"], b["id"]]})
                    break
        for o in areas:
            if me and not me["lost"]:
                dx, dy = o["x"] - me["x"], o["y"] - me["y"]
                o["from"] = {"way": word(degrees(atan2(dx, dy))), "m": round(hypot(dx, dy) * CELL / 10) * 10}
        return {"calls": [{k: c[k] for k in ("id", "x", "y", "off", "way", "far", "who")} | {"ago": round(now - c["at"], 1), "word": word(c["way"])} for c in rows],
                "areas": [{**o, "ago": round(now - o.pop("at"), 1)} for o in areas], "wide": WIDE, "reach": REACH, "last": LAST}


class Key(threading.Thread):
    """Windows tells the helper when that one key is pressed; no other key is looked at, and only while you are in a raid."""

    taken = False                       # another program already has it

    def __init__(self, wanted, pressed):
        super().__init__(daemon=True)
        self.wanted, self.pressed = wanted, pressed

    def run(self):
        user, msg, have, bad = ctypes.windll.user32, wintypes.MSG(), None, None
        while True:
            want = self.wanted()
            if want != have:
                if have:
                    user.UnregisterHotKey(None, 1)
                    have = None
                if want and want != bad or want and time.time() % 10 < .1:
                    if user.RegisterHotKey(None, 1, 0x4000, KEYS[want]):
                        have, bad = want, None
                    else:
                        bad = want              # another program has it
                elif not want:
                    bad = None
            Key.taken = bool(want) and bad == want
            while user.PeekMessageW(ctypes.byref(msg), None, 0x0312, 0x0312, 1):
                try:
                    self.pressed()
                except Exception as e:          # a call that fails must not take the key with it
                    print("contact:", e)
            time.sleep(.05)
