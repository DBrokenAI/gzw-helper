"""Finds the high loot places and the map squares that need their roofs traced."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
WORTH = {"weapons": 3, "gear": 3, "valuables": 2, "medical": 1, "ammo": 1}
SIZE = 220


def sites(g):
    pts = [(t["x"], t["y"], WORTH.get(t["kind"], 1)) for t in g["top_loot"]] + [(d["x"], d["y"], 3) for d in g["doors"]]
    X, left, out = np.array(pts), set(range(len(pts))), []
    while left:                                     # everything within 160 m of its neighbour is one place
        group, todo = [], [left.pop()]
        while todo:
            k = todo.pop()
            group.append(k)
            near = [j for j in left if np.hypot(*(X[j, :2] - X[k, :2])) < 1.6]
            left -= set(near)
            todo += near
        P = X[group]
        if P[:, 2].sum() >= 8:
            out.append({"worth": int(P[:, 2].sum()), "box": [*P[:, :2].min(0).tolist(), *P[:, :2].max(0).tolist()]})
    for name in ("Kiu Vongsa", "Nam Thaven", "Pha Lang", "Ban Pa", "Blue Lagoon", "Hunters Paradise", "Sawmill", "YBL1"):
        r = g["regions"][name]                      # the towns themselves, even with little top loot
        near = next((s for s in out if s["box"][0] - 2 < r["x"] < s["box"][2] + 2 and s["box"][1] - 2 < r["y"] < s["box"][3] + 2), None)
        if near:                                    # its good loot already made it a place: widen that one
            b = near["box"]
            near.update(town=name, box=[min(b[0], r["x"] - 1.6), min(b[1], r["y"] - 1.6), max(b[2], r["x"] + 1.6), max(b[3], r["y"] + 1.6)])
            continue
        out.append({"worth": 0, "town": name, "box": [r["x"] - 1.6, r["y"] - 1.6, r["x"] + 1.6, r["y"] + 1.6]})
    out.sort(key=lambda s: -s["worth"])
    for i, s in enumerate(out):
        x, y = (s["box"][0] + s["box"][2]) / 2, (s["box"][1] + s["box"][3]) / 2
        town = min(g["regions"], key=lambda r: np.hypot(g["regions"][r]["x"] - x, g["regions"][r]["y"] - y))
        area = min(g["areas"], key=lambda a: np.hypot(a["x"] - x, a["y"] - y))["name"]
        far = np.hypot(g["regions"][town]["x"] - x, g["regions"][town]["y"] - y)
        s.update(id=i, x=round(x, 2), y=round(y, 2), name=s.get("town") or (town if far < 3.5 and max(np.ptp(np.reshape(s["box"], (2, 2)), axis=0)) > 1.5 else f"{area}, {town}" if far < 16 else area))
    return out


def main(where):
    g = json.loads((ROOT / "data/guide.json").read_text("utf8"))
    A = np.array(json.loads((ROOT / "data/map/align.json").read_text())["affine"])
    px = lambda x, y: A @ [x, y, 1]
    loot = np.array([px(b["x"], b["y"]) for b in g["loot"] + g["top_loot"] + g["doors"]])
    S, squares = sites(g), []
    for s in S:
        a, b = px(s["box"][0], s["box"][3]) - 22, px(s["box"][2], s["box"][1]) + 22
        n = [max(1, int(np.ceil((b[k] - a[k] - 30) / (SIZE - 30)))) for k in (0, 1)]
        for j in range(n[1]):
            for i in range(n[0]):
                mid = [(a[0] + b[0]) / 2 + (i - (n[0] - 1) / 2) * (SIZE - 30), (a[1] + b[1]) / 2 + (j - (n[1] - 1) / 2) * (SIZE - 30)]
                q = [int(np.clip(mid[0] - SIZE / 2, 0, 8192 - SIZE)), int(np.clip(mid[1] - SIZE / 2, 0, 4096 - SIZE)), SIZE]
                inside = ((loot > q[:2]) & (loot < np.add(q[:2], SIZE))).all(1).sum()
                if inside >= 3 and not any(abs(q[0] - o[0]) < 60 and abs(q[1] - o[1]) < 60 for o in squares):
                    squares.append(q)
    Path(where).write_text(json.dumps(squares))
    (ROOT / "data/sites.json").write_text(json.dumps(S))
    print(len(S), "places,", len(squares), "squares")
    for s in S:
        print(s["name"], s["worth"], s["x"], s["y"])


if __name__ == "__main__":
    main(sys.argv[1])
