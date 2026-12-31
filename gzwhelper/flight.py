"""Flights without a look at the map in the air: you order on your map anyway, so where
it picks you up and where it goes is known by then. Only the moment you leave is not,
and the picture shows that: on board everything goes by towards the destination,
wherever you look, for longer than anyone walks that way, and never stands still."""
import json
from math import atan2, degrees, hypot
from statistics import median

import cv2

CELL = 97.5
PACE, SLOW = 38.0, 7.5              # metres a second over the ground, and seconds lost at the end; from recorded flights
WINDOW, NEED = 18.0, 7.0            # seconds looked back on, and how many of them must go the right way
WRONG, STILL = .35, .15             # how much of that may go another way, or stand still; from the first recorded takeoff
TOLERANT = 55                       # degrees: they leave in a curve, and looking out sideways is measured less well
EARLY, LATE = 3, 75                 # seconds around the pickup in which you may leave: it does not wait long
LIMIT = 80 * 1024 * 1024


def bearing(a, b):
    """Compass direction from a to b, both (x, y) in cells. North is up, where y grows."""
    return degrees(atan2(b[0] - a[0], b[1] - a[1])) % 360


def metres(a, b):
    return hypot(a[0] - b[0], a[1] - b[1]) * CELL


def seconds(a, b, seen=()):
    """How long the flight takes. seen: speeds measured on your own flights."""
    pace = min(max(median(seen), 28), 50) if len(seen) >= 3 else PACE
    return metres(a, b) / pace + SLOW


def pace(at, to, left):
    """The speed a look at the map in the air tells, or None if too close to say."""
    return round(metres(at, to) / (left - SLOW), 1) if left > 20 else None


class Takeoff:
    def __init__(self, way):
        self.way, self.seen = way, []

    def feed(self, now, course):
        """course: compass direction you move in, None while you stand.
        Returns when you left, once that is clear."""
        dt = min(now - self.seen[-1][0], .5) if self.seen else 0
        ok = None if course is None else abs((course - self.way + 180) % 360 - 180) <= TOLERANT
        self.seen = [s for s in self.seen if now - s[0] < WINDOW] + [(now, dt, ok)]
        good = bad = still = 0
        for t, d, o in reversed(self.seen):         # back to when you left; what you did before says nothing
            good, bad, still = good + d * (o is True), bad + d * (o is False), still + d * (o is None)
            if o and good >= NEED and bad <= WRONG * good and still <= STILL * good:
                return t
        return None


class Notes:
    """Small grey pictures of the minutes around a flight, on this PC only, to tune this."""
    def __init__(self, folder):
        self.dir, self.last = folder, 0.0
        self.size = sum(f.stat().st_size for f in folder.iterdir()) if folder.is_dir() else 0

    def keep(self, now, view, **row):
        if now - self.last < .15 or self.size > LIMIT:
            return
        self.last = now
        data = cv2.imencode(".jpg", view, [1, 80])[1].tobytes()
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{int(now * 100)}.jpg").write_bytes(data)
        self.size += len(data)
        self.note(t=round(now, 2), **row)

    def note(self, **row):
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.dir / "log.jsonl", "a", encoding="utf8") as f:
            f.write(json.dumps(row) + "\n")
