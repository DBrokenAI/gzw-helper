"""Turns traced roofs into simple building blocks with an estimated height.

  python tools/shape_buildings.py <roofs.json> [debug folder]
Heights come from the length of each shadow on the overhead picture, so they
are estimates; the outline is good to about two metres.
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MPP = 97.5 / 49.95          # metres per map-picture pixel
Z = 4                       # work at four times the picture


def mask_of(shape, x0, y0, w, h):
    m = np.zeros((h * Z, w * Z), np.uint8)
    cv2.fillPoly(m, [np.round((np.array(shape) - [x0, y0]) * Z).astype(np.int32)], 1)
    return m


def tidy(m):
    """Square the outline up along the building's own direction."""
    c = max(cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0], key=cv2.contourArea)
    (cx, cy), (w, h), ang = cv2.minAreaRect(c)
    area = cv2.contourArea(c)
    if area / max(w * h, 1) > .8:
        k = (area / (w * h)) ** .5
        return cv2.boxPoints(((cx, cy), (w * k, h * k), ang))
    size = int(max(w, h) * 1.6) + 8
    R = cv2.getRotationMatrix2D((cx, cy), ang, 1)
    R[:, 2] += [size / 2 - cx, size / 2 - cy]
    flat = cv2.warpAffine(m, R, (size, size))
    g = 3 * Z // 2                                  # squares of about three metres
    H = size // g
    small = cv2.resize(flat[:H * g, :H * g].astype(np.float32), (H, H), interpolation=cv2.INTER_AREA) > .5
    n, lab, st, _ = cv2.connectedComponentsWithStats(small.astype(np.uint8), connectivity=4)
    if n < 2:
        return cv2.boxPoints(((cx, cy), (w * .9, h * .9), ang))
    big = cv2.resize((lab == 1 + np.argmax(st[1:, 4])).astype(np.uint8), (H * g, H * g), interpolation=cv2.INTER_NEAREST)
    o = max(cv2.findContours(big, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0], key=cv2.contourArea)[:, 0].astype(np.float64)
    o = cv2.approxPolyDP(o.astype(np.float32)[:, None], g * .8, True)[:, 0]
    return (np.hstack([o, np.ones((len(o), 1))]) @ cv2.invertAffineTransform(R).T)


def main(src, debug=None):
    big = cv2.vconcat([cv2.hconcat([cv2.imread(str(ROOT / f"data/map/t{i}_{j}.jpg")) for i in range(8)]) for j in range(4)])
    light = cv2.cvtColor(big, cv2.COLOR_BGR2LAB)[..., 0]
    hsv = cv2.cvtColor(big, cv2.COLOR_BGR2HSV)
    A = np.array(json.loads((ROOT / "data/map/align.json").read_text())["affine"])
    guide = json.loads((ROOT / "data/guide.json").read_text("utf8"))
    loot = np.array([A @ [b["x"], b["y"], 1] for b in guide["loot"]])
    inv = np.linalg.inv(A[:, :2])
    roofs = json.loads(Path(src).read_text())
    for r in roofs:
        s = np.array(r["shape"])
        r["b"] = [*s.min(0), *s.max(0)]
        r["q"] = r["score"] * (.4 + .6 * r["box"]) * (1 - r["leafy"]) * (1 if r["area"] < 3500 else .8)
    # Many outlines cover the same roof: keep the best, drop the rest.
    keep = []
    for r in sorted(roofs, key=lambda r: -r["q"]):
        x0, y0, x1, y1 = (int(v) for v in (r["b"][0] - 2, r["b"][1] - 2, r["b"][2] + 3, r["b"][3] + 3))
        m = mask_of(r["shape"], x0, y0, x1 - x0, y1 - y0)
        px = light[y0:y1, x0:x1][cv2.resize(m, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA) > 0]
        hs = hsv[y0:y1, x0:x1][cv2.resize(m, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA) > 0]
        if not len(px) or np.median(px) < 68:       # a patch of shadow, not a roof
            continue
        if ((hs[:, 0] > 95) & (hs[:, 0] < 115) & (hs[:, 1] > 105)).mean() > .5:         # water
            continue
        clash = False
        for k in keep:
            if k["b"][0] > x1 or k["b"][2] < x0 or k["b"][1] > y1 or k["b"][3] < y0:
                continue
            both = (m & mask_of(k["shape"], x0, y0, x1 - x0, y1 - y0)).sum()
            if both > .55 * max(m.sum(), k["n"]):
                clash = True
                break
        if not clash:
            keep.append(dict(r, n=int(m.sum())))
    # A yard drawn round several roofs goes; a skylight inside one roof goes too.
    def shared(a, b):
        x0, y0, x1, y1 = int(a["b"][0]) - 1, int(a["b"][1]) - 1, int(a["b"][2]) + 2, int(a["b"][3]) + 2
        if b["b"][0] > x1 or b["b"][2] < x0 or b["b"][1] > y1 or b["b"][3] < y0:
            return 0
        return (mask_of(a["shape"], x0, y0, x1 - x0, y1 - y0) & mask_of(b["shape"], x0, y0, x1 - x0, y1 - y0)).sum()
    gone = set()
    for i in sorted(range(len(keep)), key=lambda i: -keep[i]["n"]):
        if i in gone:
            continue
        kids = [j for j in range(len(keep)) if j != i and j not in gone and keep[j]["n"] <= keep[i]["n"] and shared(keep[i], keep[j]) > .3 * keep[j]["n"]]
        solid = [j for j in kids if keep[j]["area"] > 60 and keep[j]["box"] > .7]
        if sum(keep[j]["n"] for j in solid) > .33 * keep[i]["n"] and (len(solid) > 1 or keep[i]["box"] < .72):
            gone.add(i)
        else:
            gone |= set(kids)
    keep = [k for i, k in enumerate(keep) if i not in gone]
    # Which way do shadows fall? The same everywhere, so let all roofs vote.
    def dark(shape, dx, dy):
        c = np.array(shape)
        x0, y0 = (np.floor(c.min(0)) - 22).astype(int)
        x1, y1 = (np.ceil(c.max(0)) + 22).astype(int)
        if x0 < 0 or y0 < 0 or x1 >= 8192 or y1 >= 4096:
            return None
        a = mask_of(shape, x0, y0, x1 - x0, y1 - y0)
        b = cv2.warpAffine(a, np.float32([[1, 0, dx * Z], [0, 1, dy * Z]]), (a.shape[1], a.shape[0]))
        ring = cv2.resize(((b > 0) & (a == 0)).astype(np.float32), (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA) > .5
        return float((light[y0:y1, x0:x1][ring] < 62).mean()) if ring.sum() > 3 else None
    big_ones = [k for k in keep if 250 < k["area"] < 4000][:120]
    votes = []
    for a in range(0, 360, 15):
        v = [dark(k["shape"], 3 * np.cos(np.radians(a)), 3 * np.sin(np.radians(a))) for k in big_ones]
        votes.append((np.mean([x for x in v if x is not None]), a))
    sun = np.radians(max(votes)[1])
    print("shadows fall towards", max(votes)[1], "degrees on the picture;", [round(v[0], 2) for v in votes])
    out = []
    for k in keep:
        c = np.array(k["shape"])
        x0, y0 = np.floor(c.min(0)).astype(int) - 3
        x1, y1 = np.ceil(c.max(0)).astype(int) + 3
        m = mask_of(k["shape"], x0, y0, x1 - x0, y1 - y0)
        lit = cv2.resize(light[y0:y1, x0:x1], None, fx=Z, fy=Z, interpolation=cv2.INTER_CUBIC) >= .62 * np.median(light[y0:y1, x0:x1][cv2.resize(m, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA) > 0])
        cut = cv2.morphologyEx((m & lit).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((4 * Z, 4 * Z), np.uint8)) & m      # shadow traced along with the roof
        n, lab, st, _ = cv2.connectedComponentsWithStats(cut)
        if n < 2 or st[1:, 4].max() < .45 * m.sum():
            continue
        shape = tidy((lab == 1 + np.argmax(st[1:, 4])).astype(np.uint8)) / Z + [x0, y0]
        area = cv2.contourArea(shape.astype(np.float32)) * MPP ** 2
        # Follow the ground outward from the shaded walls until it is light
        # again. Trees are dark too but clearly green, so those rays don't count.
        runs, mid = [], shape.mean(0)
        way = np.array([np.cos(sun), np.sin(sun)])
        for p, q in zip(shape, np.roll(shape, -1, 0)):
            out_ = np.array([(q - p)[1], -(q - p)[0]])
            out_ = out_ / max(np.hypot(*out_), .01) * (1 if out_ @ ((p + q) / 2 - mid) > 0 else -1)
            if out_ @ way < .3:
                continue
            for t in np.linspace(.15, .85, max(2, int(np.hypot(*(q - p)) / 1.5))):
                s0, run, miss = p + (q - p) * t, 0, 0
                for d in np.arange(.5, 16, .5):
                    x, y = np.round(s0 + way * d).astype(int)
                    if not (0 <= x < 8192 and 0 <= y < 4096):
                        break
                    hh, ss, _ = hsv[y, x]
                    if light[y, x] >= 66 or (30 < hh < 95 and ss > 95):
                        miss += 1
                        if miss > 2:
                            break
                    else:
                        run, miss = d, 0
                runs.append(run)
        reach = float(np.median(runs)) if runs else 0
        chests = int(sum(cv2.pointPolygonTest(shape.astype(np.float32), (float(x), float(y)), True) > -1.2 for x, y in loot[(np.abs(loot - shape.mean(0)) < 60).all(1)]))
        lab_ = cv2.cvtColor(np.uint8([[np.median(big[y0:y1, x0:x1][cv2.resize(m, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA) > 0], axis=0)]]), cv2.COLOR_BGR2LAB)[0, 0].astype(int)
        paving = reach < 1.5 and lab_[2] - 128 > 7 and area > 350            # sandy concrete with no shadow beside it
        if area < 16 or paving or (area > 5000 and not chests) or (area < 45 and not chests and reach < 1) or k["score"] < .86 and not chests:
            continue
        out.append({"px": shape, "area": round(float(area)), "reach": float(reach * MPP), "chests": chests,
                    "tone": [int(v) for v in np.median(big[y0:y1, x0:x1].reshape(-1, 3), axis=0)[::-1]]})
    med = np.median([b["reach"] for b in out if 60 < b["area"] < 160] or [5])
    print(len(roofs), "outlines,", len(keep), "roofs,", len(out), "buildings; a small house casts", round(float(med), 1), "m;", sum(b["chests"] > 0 for b in out), "hold a known chest")
    per = 3.6 / max(med, 2)                         # small houses here are one storey, about 3.6 m with the roof
    done = []
    for b in out:
        cells = (inv @ (b["px"] - A[:, 2]).T).T
        done.append({"shape": np.round(cells, 4).tolist(), "h": round(float(np.clip(b["reach"] * per, 3.2, min(18, 3.2 + .45 * b["area"] ** .5))), 1), "area": b["area"], "tone": b["tone"]})
    (ROOT / "data/buildings.json").write_text(json.dumps(done))
    if debug:
        for n, (x, y) in {"fort": (143.1, 130.6), "tiger": (198.3, 130.1), "hotel": (171.6, 166.), "kiu": (141.4, 164.2)}.items():
            q = (A @ [x, y, 1]).astype(int)
            W = 110
            o = cv2.resize(big[q[1] - W:q[1] + W, q[0] - W:q[0] + W], None, fx=5, fy=5, interpolation=cv2.INTER_CUBIC)
            for b, d in zip(out, done):
                s = ((b["px"] - q + W) * 5).astype(int)
                if s.min() > -200 and s.max() < 1300:
                    cv2.polylines(o, [s], True, (0, 255, 255), 2, cv2.LINE_AA)
                    cv2.putText(o, str(round(d["h"])), tuple(int(v) for v in s.mean(0)), 0, .5, (80, 80, 255), 2)
            cv2.imwrite(f"{debug}/b_{n}.png", o)


if __name__ == "__main__":
    main(*sys.argv[1:])
