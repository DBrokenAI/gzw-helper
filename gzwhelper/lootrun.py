"""Loot runs: the places with the most of the game's best containers, strung together. High reward usually means high
stakes, so each run says what is known about the danger. The numbers count containers, never what is in them now."""
import re
from itertools import permutations
from math import hypot

from .pvp import REPORTED

WORTH = {"weapons": 3, "gear": 3, "valuables": 2, "medical": 1, "ammo": 1}
MOST, EXTRA = 4, 6.0            # places on one run, and how far another one may lie off the way (cells)


def dist(a, b):
    return hypot(a["x"] - b["x"], a["y"] - b["y"])


def is_loot(tid):
    return tid.startswith("loot-")


def places(guide):
    """{id: place}, shaped like a quest, so a run is a trip like any other. Every container counts for one place only."""
    spots, out = guide.get("hotspots") or [], {}
    groups = [[] for _ in spots]
    for b in guide.get("top_loot") or ():
        if spots:
            d, i = min((dist(b, h), i) for i, h in enumerate(spots))
            if d <= 1.05:
                groups[i].append(b)
    for h, boxes in zip(spots, groups):
        if not boxes:
            continue
        tid, kinds, by = "loot-" + re.sub(r"[^a-z0-9]+", "-", f"{h['region']} {h['name']}".lower()).strip("-"), {}, {}
        for b in boxes:
            kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1
            by[b["box"]] = by.get(b["box"], 0) + 1
        what = ", ".join(f"{n} {k}" for k, n in sorted(by.items(), key=lambda c: -c[1])[:3])
        text = f"Loot {len(boxes)} of the best containers: {what}" + (" and more" if len(by) > 3 else "")
        keys = list(dict.fromkeys(k for b in boxes if b.get("lock") is not None for k in guide["doors"][b["lock"]]["keys"]))
        out[tid] = {"name": h["name"], "vendor": "", "region": h["region"], "type": "Loot run", "level": 0, "prereq": [], "summary": text, "goals": [text], "rewards": [], "hand": [], "items": [], "url": "",
                    "spots": [{"x": h["x"], "y": h["y"], "exact": True, "text": text}],
                    "loot": {"kinds": kinds, "n": len(boxes), "worth": sum(WORTH[b["kind"]] for b in boxes), "locked": sum(b.get("lock") is not None for b in boxes), "keys": keys}}
    return out


def stakes(stops, outposts, fights):
    """How dangerous, and why: what players report, enemy outposts on your map, and fights you were in just now."""
    points, why = 0, []
    for level, score, word in (("high", 3, "Players often meet others at "), ("medium", 1.5, "Some players report fights at ")):
        named = [r["region"] for r in REPORTED if r["level"] == level and r["region"] in {p["region"] for p in stops}]
        if named:
            points += score
            why.append({"text": word, "regions": named})
    foes = sorted(n for n, o in outposts.items() if o["owner"] == "enemy" and min(dist(o, p) for p in stops) < 8)
    if foes:
        points += min(len(foes), 2)
        why.append({"text": "Enemy outpost close: " + ", ".join(foes[:3]), "regions": []})
    if any(min(dist(f, p) for p in stops) < 8 for f in fights):
        points += 3
        why.append({"text": "There was a fight here a moment ago", "regions": []})
    return "high" if points >= 3 else "medium" if points >= 1.5 else "low", why


def runs(known, zones, pos=None, outposts={}, fights=(), limit=10):
    """The runs, the highest reward first: [{stops, lz, out, worth, n, kinds, locked, keys, stakes, why}]."""
    if not known or not zones:
        return []
    spot = {t: dict(v["spots"][0], id=t, region=v["region"], worth=v["loot"]["worth"]) for t, v in known.items()}
    foes = [o for o in outposts.values() if o["owner"] == "enemy"]
    safe = [z for z in zones if all(dist(z, o) > 2.5 for o in foes)] or zones
    enter = {t: min((dist(z, p), z["name"]) for z in safe) for t, p in spot.items()}

    def walk(ids):
        near = pos and min(dist(pos, spot[t]) for t in ids) <= 8           # you are there already: no flight
        return min(((dist(pos, spot[o[0]]) if near else enter[o[0]][0]) + sum(dist(spot[a], spot[b]) for a, b in zip(o, o[1:])) + enter[o[-1]][0], o) for o in permutations(ids))
    out, had = [], []
    for first in sorted(spot, key=lambda t: -spot[t]["worth"]):
        ids = (first,)
        far, order = walk(ids)
        while len(ids) < MOST:
            more = [(walk((*ids, t)), t) for t in spot if t not in ids and dist(spot[t], spot[first]) < 12]
            more = [(spot[t]["worth"] / max(w[0] - far, .5), w, t) for w, t in more if w[0] - far <= EXTRA and spot[t]["worth"] >= 3 * (w[0] - far)]
            if not more:
                break
            _, (far, order), t = max(more)
            ids = (*ids, t)
        if any(len(set(ids) & h) * 2 >= len(ids) for h in had):       # half of it is on a better run already
            continue
        had.append(set(ids))
        here, kinds = [known[t]["loot"] for t in order], {}
        for p in here:
            for k, n in p["kinds"].items():
                kinds[k] = kinds.get(k, 0) + n
        level, why = stakes([spot[t] for t in order], outposts, fights)
        out.append({"region": spot[max(order, key=lambda t: spot[t]["worth"])]["region"], "lz": enter[order[0]][1], "out": enter[order[-1]][1], "back": None,
                    "stops": [{"x": spot[t]["x"], "y": spot[t]["y"], "rough": False, "tasks": [t]} for t in order],
                    "run": {"worth": sum(p["worth"] for p in here), "n": sum(p["n"] for p in here), "kinds": kinds, "locked": sum(p["locked"] for p in here),
                            "keys": list(dict.fromkeys(k for p in here for k in p["keys"])), "stakes": level, "why": why}})
    return sorted(out, key=lambda r: -r["run"]["worth"])[:limit]
