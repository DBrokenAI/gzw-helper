"""The 3D places: buildings, chests, locked doors and names around good loot.

Every building and chest has an id made from where it stands, so anything
learned about it later (such as what you found there) stays attached to it
even when the shapes are traced again.
"""
import json
from math import hypot

EDGE = 1.6          # how much ground to show round a place, in grid cells
NEAR = .55          # the same for a single building built from a walk


def inside(shape, x, y):
    hit = False
    for (x1, y1), (x2, y2) in zip(shape, shape[1:] + shape[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def off(shape, x, y):
    """Distance to the nearest wall, in cells."""
    best = 9.0
    for (x1, y1), (x2, y2) in zip(shape, shape[1:] + shape[:1]):
        dx, dy = x2 - x1, y2 - y1
        t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / ((dx * dx + dy * dy) or 1)))
        best = min(best, hypot(x - x1 - t * dx, y - y1 - t * dy))
    return best


class Towns:
    def __init__(self, guide, folder):
        read = lambda n: json.loads((folder / n).read_text("utf8")) if (folder / n).is_file() else []
        self.g, self.sites, self.made = guide, read("sites.json"), {}
        for f in sorted((folder / "places").glob("*.json")):         # buildings rebuilt in 3D from your own walks
            m = json.loads(f.read_text("utf8"))
            r = m["reach"] / 97.5 / 2
            self.sites.append({"id": len(self.sites), "name": m["name"], "worth": 0, "x": m["x"], "y": m["y"], "box": [m["x"] - r, m["y"] - r, m["x"] + r, m["y"] + r],
                               "ready": True, "model": m["id"], "matrix": m["matrix"], "walk": m["walk"]})
        self.buildings = read("buildings.json")
        for b in self.buildings:
            n = len(b["shape"])
            b["x"], b["y"] = (sum(p[i] for p in b["shape"]) / n for i in (0, 1))
            b["id"] = f"b{b['x'] * 10:.0f}-{b['y'] * 10:.0f}"
        tops = [dict(t, top=True) for t in guide["top_loot"]]
        rest = [dict(x=c["x"], y=c["y"], box=c["box"], kind=None, top=False) for c in guide["loot"]
                if not any(t["box"] == c["box"] and abs(t["x"] - c["x"]) + abs(t["y"] - c["y"]) < .03 for t in tops)]
        self.chests = tops + rest
        for c in self.chests:
            c["id"] = f"{c['box']}@{c['x']:.2f},{c['y']:.2f}"

    def list(self):
        return [{k: s[k] for k in ("id", "name", "worth", "x", "y", "box")} | {"ready": bool(s.get("ready")), "model": s.get("model")} for s in self.sites]     # ready: rebuilt from a real walk

    def ground(self, s):
        x0, y0, x1, y1 = s["box"]
        e = NEAR if s.get("model") else EDGE
        return [x0 - e, y0 - e, x1 + e, y1 + e]

    def place(self, n):
        if n not in self.made:
            s = self.sites[n]
            x0, y0, x1, y1 = box = self.ground(s)
            here = lambda p: x0 <= p["x"] <= x1 and y0 <= p["y"] <= y1
            houses = [dict(b, chests=[], doors=[], names=[]) for b in self.buildings if here(b) and not s.get("model")]

            def home(p, reach=.02):             # two metres of slack: outlines are not exact
                for b in houses:
                    if inside(b["shape"], p["x"], p["y"]):
                        return b
                near = min(houses, key=lambda b: off(b["shape"], p["x"], p["y"]), default=None)
                return near if near and off(near["shape"], p["x"], p["y"]) < reach else None
            chests = [dict(c) for c in self.chests if here(c)]
            for i, c in enumerate(chests):
                if b := home(c):
                    b["chests"].append(i)
                    c["in"] = b["id"]
            doors = [dict(d, n=i) for i, d in enumerate(self.g["doors"]) if here(d)]
            for d in doors:
                if b := home(d, .04):
                    b["doors"].append(d["n"])
            names = [dict(a) for a in self.g["areas"] if here(a)]
            for a in names:
                if b := home(a, .06):
                    b["names"].append(a["name"])
            self.made[n] = {"id": n, "name": s["name"], "worth": s["worth"], "ground": box, "buildings": houses,
                            "chests": chests, "doors": [{k: d[k] for k in ("n", "x", "y")} for d in doors], "names": names} | ({k: s[k] for k in ("model", "matrix", "walk")} if s.get("model") else {})
        return self.made[n]

    def picture(self, n, align, tiles):
        """The overhead picture of just this place, stretched to its square."""
        import cv2
        import numpy as np
        x0, y0, x1, y1 = self.ground(self.sites[n])
        A = np.array(align["affine"])
        a, b = A @ [x0, y1, 1], A @ [x1, y0, 1]
        c0, r0, c1, r1 = int(a[0] // 1024), int(a[1] // 1024), int(b[0] // 1024), int(b[1] // 1024)
        big = cv2.vconcat([cv2.hconcat([cv2.imread(str(tiles / f"t{min(max(c, 0), 7)}_{min(max(r, 0), 3)}.jpg")) for c in range(c0, c1 + 1)]) for r in range(r0, r1 + 1)])
        k = 4 if b[0] - a[0] < 500 else 3
        M = np.float32([[k, 0, -(a[0] - c0 * 1024) * k], [0, k, -(a[1] - r0 * 1024) * k]])
        img = cv2.warpAffine(big, M, (int((b[0] - a[0]) * k), int((b[1] - a[1]) * k)), flags=cv2.INTER_CUBIC)
        return cv2.imencode(".jpg", img, [1, 88])[1].tobytes()
