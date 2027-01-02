"""Loot runs: the places with the most of the game's best containers, strung together. High reward usually means high
stakes, so each run says what is known about the danger. The numbers count containers, never what is in them now."""
import re
from itertools import permutations
from math import hypot

from . import lengths
from .pvp import REPORTED

WORTH = {"weapons": 3, "gear": 3, "valuables": 2, "medical": 1, "ammo": 1}
WAYS = ("mine", "none", "mixed")          # only places your keys open something at, no key needed at all, or both
MOST, EXTRA = 4, 6.0            # places on one run, and how far another one may lie off the way (cells)


def dist(a, b):
    return hypot(a["x"] - b["x"], a["y"] - b["y"])


def is_loot(tid):
    return tid.startswith("loot-")


def places(guide):
    """{id: place}, shaped like a quest, so a run is a trip like any other. Every container counts for one place only."""
    spots, out = guide.get("hotspots") or [], {}
    groups, rooms = [[] for _ in spots], {}
    for b in guide.get("top_loot") or ():
        if spots:
            d, i = min((dist(b, h), i) for i, h in enumerate(spots))
            if d <= 1.05:
                groups[i].append(b)
            elif b.get("lock") is not None:             # a locked room away from the big places is worth a stop once you have its key
                rooms.setdefault(b["lock"], []).append(b)
    alone = []
    for i in sorted(rooms):
        door = guide["doors"][i]
        alone.append(({"x": door["x"], "y": door["y"], "region": door["region"], "name": re.sub(r" Key( Card)?$", "", guide["keys"][door["keys"][0]]["name"])}, rooms[i]))
    for h, boxes in [*zip(spots, groups), *alone]:
        if not boxes:
            continue
        free, doors = {}, {}
        for b in boxes:
            into = free if b.get("lock") is None else doors.setdefault(b["lock"], {"keys": guide["doors"][b["lock"]]["keys"], "kinds": {}})["kinds"]
            into[b["kind"]] = into.get(b["kind"], 0) + 1
        tid, kinds, by = "loot-" + re.sub(r"[^a-z0-9]+", "-", f"{h['region']} {h['name']}".lower()).strip("-"), {}, {}
        for b in boxes:
            kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1
            by[b["box"]] = by.get(b["box"], 0) + 1
        what = ", ".join(f"{n} {k}" for k, n in sorted(by.items(), key=lambda c: -c[1])[:3])
        text = f"Loot {len(boxes)} of the best containers: {what}" + (" and more" if len(by) > 3 else "")
        keys = list(dict.fromkeys(k for b in boxes if b.get("lock") is not None for k in guide["doors"][b["lock"]]["keys"]))
        out[tid] = {"name": h["name"], "vendor": "", "region": h["region"], "type": "Loot run", "level": 0, "prereq": [], "summary": text, "goals": [text], "rewards": [], "hand": [], "items": [], "url": "",
                    "spots": [{"x": h["x"], "y": h["y"], "exact": True, "text": text}],
                    "loot": {"kinds": kinds, "n": len(boxes), "worth": sum(WORTH[b["kind"]] for b in boxes), "locked": sum(b.get("lock") is not None for b in boxes), "keys": keys, "free": free, "doors": list(doors.values())}}
    return out


def worth(kinds):
    return sum(WORTH[k] * n for k, n in kinds.items())


def reach(loot, have, way="mixed"):
    """What you can really get at on this place: {kinds, n, worth, use: your keys that open something, shut: containers
    behind doors you cannot open, miss: the keys for those}."""
    kinds, use, miss, shut = dict(loot["free"]), [], [], 0
    for d in loot["doors"]:
        yours = [k for k in d["keys"] if k in have] if way != "none" else []
        if yours:
            use.append(yours[0])
            for k, n in d["kinds"].items():
                kinds[k] = kinds.get(k, 0) + n
        else:
            shut += sum(d["kinds"].values())
            miss += [k for k in d["keys"] if k not in have]
    return {"kinds": kinds, "n": sum(kinds.values()), "worth": worth(kinds), "use": list(dict.fromkeys(use)), "shut": shut, "miss": list(dict.fromkeys(miss))}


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


def runs(known, zones, pos=None, outposts={}, fights=(), limit=10, have=(), way="mixed", size=None):
    """size: only runs of that length, or None for the ones worth the most at each place. The runs, the highest reward first: [{stops, lz, out, worth, n, kinds, way, use, shut, miss, each, stakes, why}]."""
    get = {t: reach(v["loot"], have, way) for t, v in known.items()}
    get = {t: r for t, r in get.items() if r["n"] and (r["use"] or way != "mine")}
    if not get or not zones:
        return []
    spot = {t: dict(known[t]["spots"][0], id=t, region=known[t]["region"], worth=r["worth"]) for t, r in get.items()}
    foes = [o for o in outposts.values() if o["owner"] == "enemy"]
    safe = [z for z in zones if all(dist(z, o) > 2.5 for o in foes)] or zones
    enter = {t: min((dist(z, p), z["name"]) for z in safe) for t, p in spot.items()}

    def walk(ids):
        near = pos and min(dist(pos, spot[t]) for t in ids) <= 8           # you are there already: no flight
        return min(((dist(pos, spot[o[0]]) if near else enter[o[0]][0]) + sum(dist(spot[a], spot[b]) for a, b in zip(o, o[1:])) + enter[o[-1]][0], o) for o in permutations(ids))
    out, had, sets = [], [], []
    if size:
        at = {(p["x"], p["y"]): t for t, p in spot.items()}
        sets = [tuple(at[p] for p in order) for _, order in lengths.build({t: (p["worth"], [(p["x"], p["y"])]) for t, p in spot.items()}, safe, size)]
    for first in () if size else sorted(spot, key=lambda t: -spot[t]["worth"]):
        ids = (first,)
        far, order = walk(ids)
        while len(ids) < MOST:
            more = [(walk((*ids, t)), t) for t in spot if t not in ids and dist(spot[t], spot[first]) < 12]
            more = [(spot[t]["worth"] / max(w[0] - far, .5), w, t) for w, t in more if w[0] - far <= EXTRA and spot[t]["worth"] >= 3 * (w[0] - far)]
            if not more:
                break
            _, (far, order), t = max(more)
            ids = (*ids, t)
        sets.append(order)
    for order in sets:
        ids = order
        if not size and any(len(set(ids) & h) * 2 >= len(ids) for h in had):       # half of it is on a better run already
            continue
        here, kinds = [get[t] for t in order], {}
        if way != "mine" and sum(p["worth"] for p in here) < 3:
            continue
        if way == "mixed" and have and not any(p["use"] for p in here):    # without one of your doors it is a run without keys
            continue
        had.append(set(ids))
        for p in here:
            for k, n in p["kinds"].items():
                kinds[k] = kinds.get(k, 0) + n
        level, why = stakes([spot[t] for t in order], outposts, fights)
        out.append({"region": spot[max(order, key=lambda t: spot[t]["worth"])]["region"], "lz": enter[order[0]][1], "out": enter[order[-1]][1], "back": None,
                    "stops": [{"x": spot[t]["x"], "y": spot[t]["y"], "rough": False, "tasks": [t]} for t in order],
                    "run": {"size": size, "worth": sum(p["worth"] for p in here), "n": sum(p["n"] for p in here), "kinds": kinds, "way": way, "shut": sum(p["shut"] for p in here),
                            "use": list(dict.fromkeys(k for p in here for k in p["use"])), "miss": list(dict.fromkeys(k for p in here for k in p["miss"])), "each": here, "stakes": level, "why": why}})
    return sorted(out, key=lambda r: -r["run"]["worth"])[:limit]
