"""Decides where to go next and what matters there. No screen reading in here."""
import json
from collections import OrderedDict, defaultdict
from itertools import pairwise, permutations
from math import hypot
from statistics import median

import numpy as np

from . import lengths, lootrun
from .hideout import cheapest
from .pvp import REPORTED

MOST = 30                       # stops of two routes in one
NEAR = 5.0          # cells: goals this close together count as one stop
LOOT_NEAR = 4.0
BACK = 5.0          # an outpost this close is a good place to come back to
WHOLE = 20.0         # cells: this far apart, the steps of one quest still belong on one trip
BESIDE = 2.5         # cells: a stop this close to you comes first, even if the whole round gets a bit longer
DETOUR = 8.0        # how much further you may walk to take one, half that when already on foot
HOP = 5.0           # cells of walking a helicopter between two stops has to save, or it is not worth waiting for
BIG = 8.0           # cells of walking that make a trip worth securing one first
WAYS = ["east", "north-east", "north", "north-west", "west", "south-west", "south", "south-east"]


def dist(a, b):
    return hypot(a["x"] - b["x"], a["y"] - b["y"])


def way(a, b):
    from math import atan2, pi
    return WAYS[round(atan2(b["y"] - a["y"], b["x"] - a["x"]) / (pi / 4)) % 8]


def shortest(start, points, exits=()):
    """Points in the order that makes the shortest walk from `start`, counting
    the walk out to the nearest of `exits` if there are any."""
    out = {id(p): min((dist(p, z) for z in exits), default=0) for p in points}

    def length(order):
        return dist(start, order[0]) + sum(dist(a, b) for a, b in zip(order, order[1:])) + out[id(order[-1])]
    if len(points) <= 6:
        best = list(min(permutations(points), key=length))
        return best, length(best)
    left, best = list(points), []
    while left:
        best.append(min(left, key=lambda p: dist(best[-1] if best else start, p)))
        left.remove(best[-1])
    better = True
    while better:           # undo crossings
        better = False
        for i in range(len(best) - 1):
            for j in range(i + 2, len(best) + 1):
                new = best[:i] + best[i:j][::-1] + best[j:]
                if length(new) < length(best) - 1e-9:
                    best, better = new, True
    return best, length(best)


# Walks worked out before: most of the time only something else in the plan has changed.
_HAND, _REST = OrderedDict(), OrderedDict()


def _same(points, exits):
    return tuple((p["x"], p["y"], tuple((t, tuple(v)) for t, v in p["steps"].items()), tuple((t, tuple(v)) for t, v in p["after"].items())) for p in points), tuple((z["x"], z["y"]) for z in exits)


def by_hand(start, points, exits):
    """in_order(shortest(...)) for more points than can all be tried, on tables of the distances instead of working
    each one out again, and remembered. The same order and length to the last digit."""
    n, key = len(points), ((start["x"], start["y"]), _same(points, exits))
    if key not in _HAND:
        far, first = [[dist(a, b) for b in points] for a in points], [dist(start, p) for p in points]
        out = [min((dist(p, z) for z in exits), default=0) for p in points]
        clash = [[early([p, q]) is not None for q in points] for p in points]

        def length(o):
            return first[o[0]] + sum([far[a][b] for a, b in pairwise(o)]) + out[o[-1]]

        def wrong(o):
            for i, p in enumerate(o):
                row = clash[p]
                for j in range(i + 1, n):
                    if row[o[j]]:
                        return i, j
            return None
        left, best = list(range(n)), []
        while left:
            row = far[best[-1]] if best else first
            best.append(min(left, key=row.__getitem__))
            left.remove(best[-1])
        better, now = True, length(best)
        while better:
            better = False
            for i in range(n - 1):
                for j in range(i + 2, n + 1):
                    new = best[:i] + best[i:j][::-1] + best[j:]
                    if (l := length(new)) < now - 1e-9:
                        best, now, better = new, l, True
        for _ in range(n ** 2):
            if not (late := wrong(best)):
                break
            best.insert(late[1], best.pop(late[0]))
        better = True
        while better:
            better, now = False, length(best)
            tries = [best[:i] + best[i:j][::-1] + best[j:] for i in range(n) for j in range(i + 2, n + 1)]
            for i in range(n):
                rest = best[:i] + best[i + 1:]
                tries += [rest[:j] + [best[i]] + rest[j:] for j in range(n) if j != i]
            for l, _, new in sorted((l, k, o) for k, o in enumerate(tries) if (l := length(o)) <= now - 1e-9):
                if not wrong(new):
                    best, better = new, True
                    break
        _HAND[key] = best, length(best)
        while len(_HAND) > 600:
            _HAND.popitem(last=False)
    _HAND.move_to_end(key)
    order, l = _HAND[key]
    return [points[i] for i in order], l


def ways(points, exits):
    """The shortest walk past all points and out that keeps the steps of each quest in their order, from any
    start: a function start -> (order, length). None when there are too many points to try them all."""
    n = len(points)
    if n > 10:
        return None
    key = _same(points, exits)
    need, rest = _REST.get(key) or _table(points, exits)
    _REST[key] = need, rest
    _REST.move_to_end(key)
    while len(_REST) > 80:
        _REST.popitem(last=False)

    def way(start):
        length, k = min((dist(start, points[i]) + rest[1 << i, i][0], i) for i in range(n) if not need[i]) if not all(need) else (float("inf"), 0)
        if length == float("inf"):              # steps that wait for each other: no order is right, so just the shortest
            return shortest(start, points, exits)
        order, done = [], 0
        while k is not None:
            order.append(points[k])
            done |= 1 << k
            k = rest[done, k][1]
        return order, length
    return way


def _table(points, exits):
    """For ways(): which stops each one has to wait for, and the best way on from every state."""
    n = len(points)
    need = [sum(1 << i for i, p in enumerate(points) if p is not q and early([q, p])) for q in points]
    far = [[dist(a, b) for b in points] for a in points]
    full, rest = (1 << n) - 1, {}
    for done in range(full, 0, -1):             # from the end back: what is left to walk once these are done
        for last in range(n):
            if done >> last & 1:
                if done == full:
                    rest[done, last] = min((dist(points[last], z) for z in exits), default=0), None
                else:
                    rest[done, last] = min(((far[last][k] + rest[done | 1 << k, k][0], k) for k in range(n) if not done >> k & 1 and need[k] & ~done == 0), default=(float("inf"), None))
    return need, rest


def steady(start, order, old, exits=(), fixed=False):
    """Your stops in the order you had them, new ones slipped in where they cost least. It never swaps
    them for a shorter order: that is only offered. fixed: you chose the order yourself."""
    def length(o):
        return dist(start, o[0]) + sum(dist(a, b) for a, b in zip(o, o[1:])) + min((dist(o[-1], z) for z in exits), default=0)
    if not old:
        return order
    rank = {id(p): min((i for i, (x, y) in enumerate(old) if hypot(p["x"] - x, p["y"] - y) < .8), key=lambda i: round(hypot(p["x"] - old[i][0], p["y"] - old[i][1]), 3), default=None) for p in order}
    kept = sorted((p for p in order if rank[id(p)] is not None), key=lambda p: rank[id(p)])
    for p in (p for p in order if rank[id(p)] is None):
        kept = min((kept[:i] + [p] + kept[i:] for i in range(len(kept) + 1)), key=length)
    return kept if fixed else in_order(kept)


def lasting(old, order, past):
    """The order to remember: every stop where it was, the visited ones too, so one that turns out
    not to be finished comes back in its own place."""
    at = lambda p: (p["x"], p["y"])
    seq, rest = [at(p) for p in order], [at(p) for p in past]
    now, free = {}, [k for k in seq + rest]
    for k in map(tuple, old):           # a pin for two quests moves a little when one of them is finished
        near = min((f for f in free if hypot(f[0] - k[0], f[1] - k[1]) < .8), key=lambda f: hypot(f[0] - k[0], f[1] - k[1]), default=None)
        if near:
            now[k] = near
            free.remove(near)
    full, before = list(now.values()), None
    for k in seq:
        if k not in full:
            full.insert(full.index(before) + 1 if before else 0, k)
        before = k
    ahead = iter(seq)
    return [list(next(ahead) if k in seq else k) for k in full] + [list(k) for k in rest if k not in full]


def early(order):
    """A stop that comes before another one it needs: (its place, the place of that one), or None."""
    return next(((i, j) for i, p in enumerate(order) for j in range(i + 1, len(order))
                 if any(n in p["after"].get(t, ()) for t, ns in order[j]["steps"].items() for n in ns)
                 and not any(n in order[j]["after"].get(t, ()) for t, ns in p["steps"].items() for n in ns)), None)


def in_order(order, length=None):
    """Picks a thing up before bringing it. length: also makes the walk as short as that allows."""
    order = list(order)
    for _ in range(len(order) ** 2):
        late = early(order)
        if not late:
            break
        order.insert(late[1], order.pop(late[0]))
    better = bool(length)
    while better:
        better, now = False, length(order)
        tries = [order[:i] + order[i:j][::-1] + order[j:] for i in range(len(order)) for j in range(i + 2, len(order) + 1)]
        for i in range(len(order)):
            rest = order[:i] + order[i + 1:]
            tries += [rest[:j] + [order[i]] + rest[j:] for j in range(len(order)) if j != i]
        for new in sorted(tries, key=length):
            if length(new) > now - 1e-9:
                break
            if not early(new):
                order, better = new, True
                break
    return order


class Planner:
    def __init__(self, guide):
        self.loots = lootrun.places(guide)
        self.g = dict(guide, tasks={**guide["tasks"], **self.loots})         # a loot place is a stop like any other, but no quest
        pts = defaultdict(list)
        for t in guide["tasks"].values():
            for s in t["spots"]:
                pts[t["region"]].append(s)
        self.centre = {r: {"x": median(p["x"] for p in v), "y": median(p["y"] for p in v)} for r, v in pts.items()}
        self.centre.update(guide.get("regions", {}))
        self._found, self._builds, self._sized = {}, {}, {}
        self._spots = np.array([[p["x"], p["y"]] for p in guide["loot"]]) if guide["loot"] else np.zeros((0, 2))
        self.lz = [dict(z, state="unknown") for z in guide["lz"]]
        # How many different quests come after each one, all the way down its chain.
        after = defaultdict(set)
        for tid, t in guide["tasks"].items():
            for p in t["prereq"]:
                after[p].add(tid)

        def chain(tid, seen):
            for n in after.get(tid, ()):
                if n not in seen:
                    seen.add(n)
                    chain(n, seen)
            return seen
        self.opens = {tid: len({guide["tasks"][t]["name"] for t in chain(tid, set())} - {guide["tasks"][tid]["name"]}) for tid in after if tid in guide["tasks"]}
        # Keys the source links to a quest. Each faction has its own copy of some quests, with the key of its own town.
        self.hops = {}          # flights you were told to take, by where they bring you
        self.task_keys, named = {}, defaultdict(list)
        for tid, t in guide["tasks"].items():
            named[t["name"]].append(tid)
        for kid, k in guide.get("key_guide", {}).items():
            for q in k["quests"]:
                ids = named[q]
                own = [t for t in ids if guide["tasks"][t]["region"] == k["region"]]
                for t in own or (ids if len({guide["tasks"][t]["region"] for t in ids}) == 1 else []):
                    self.task_keys.setdefault(t, []).append(kid)
        self.key_names = sorted(((k["name"].lower(), kid) for kid, k in guide["keys"].items()), key=lambda x: -len(x[0]))

    def keys_of(self, tid):
        """The keys of a quest, or of the locked rooms at a loot place."""
        return self.loots[tid]["loot"]["keys"] if tid in self.loots else self.task_keys.get(tid, [])

    def learn(self, places, team=()):
        """Landing zones you have unlocked show on your map. One that should have
        been in view twice but wasn't, and was never seen, is still locked.
        team: names your teammates have. One of you is enough to fly there together."""
        for r, (x, y) in places["region"].items():
            self.centre[r] = {"x": x, "y": y}      # where the game itself puts the name
        for z in self.lz:
            z["state"] = "open" if z["name"] in places["lz"] else "mate" if z["name"] in team else \
                "locked" if places["absent"].get(z["name"], 0) >= 2 else "unknown"

    def containers(self, tables, start, n=3):
        """The best few spots to search: many containers that can hold the item,
        close together and close to `start`. The shares only rank them; the game
        does not publish real chances."""
        b = self.g["boxes"]
        share = {i: tables[s] for i, s in enumerate(b["tables"]) if s in tables}
        key = (tuple(sorted(tables)), round(start["x"]), round(start["y"]), n)
        if key not in self._found:
            left, out = [r for r in b["rows"] if r[3] in share], []
            while left and len(out) < n:
                xy, w = np.array([r[:2] for r in left]), np.array([share[r[3]] + .01 for r in left])
                near = ((xy[:, None] - xy[None]) ** 2).sum(-1) <= 1
                i = int(((near @ w) / (1 + np.hypot(xy[:, 0] - start["x"], xy[:, 1] - start["y"]) / 8)).argmax())
                group = [r for r, k in zip(left, near[i]) if k]
                names = {}
                for r in group:
                    names[r[2]] = names.get(r[2], 0) + 1
                mx, my = np.mean([r[0] for r in group]), np.mean([r[1] for r in group])
                mid = min(group, key=lambda r: hypot(r[0] - mx, r[1] - my))     # stand the marker on a real container
                out.append({"x": mid[0], "y": mid[1],
                            "boxes": sorted(names.items(), key=lambda k: -k[1]), "pts": [r[:3] for r in group]})
                left = [r for r, k in zip(left, near[i]) if not k]
            self._found[key] = out
        return self._found[key]

    def hunts(self, tid, extra):
        """Where to look for what a quest wants handed in."""
        t = self.g["tasks"][tid]
        start = self.centre.get(t["region"])
        out = []
        for h, i in zip(t.get("hand") or [], extra["items"]):
            if start and i["tables"]:
                for c in self.containers(i["tables"], start):
                    out.append(dict(c, item=h["name"], pic=h["pic"], text=f"Search for {h['name']}: " + ", ".join(
                        f"{k} \u00d7{v}" if v > 1 else k for k, v in c["boxes"][:4])))
            elif start and any("drugs" in w for w in i["loose"]):
                labs = [a for a in self.g["areas"] if a["name"] == "Drug Lab"]
                out += [{"x": a["x"], "y": a["y"], "item": h["name"], "pic": h["pic"], "boxes": [],
                         "text": f"Search the drug lab for {h['name']}. It lies loose on tables and shelves"}
                        for a in sorted(labs, key=lambda a: dist(a, start))[:3]]
        return out

    def where(self, iid):
        """Every place an item is reported or can spawn, for showing on the map."""
        seen, out = set(), []
        for p in self.g["item_spots"]:
            if p["item"] == iid:
                out.append({"x": p["x"] + .5, "y": p["y"] + .5, "what": p["area"] or "Reported here", "sure": True})
        for p in self.g["loot"]:
            k = (round(p["x"], 1), round(p["y"], 1), p["box"])
            if iid in p["items"] and k not in seen:
                seen.add(k)
                out.append({"x": p["x"], "y": p["y"], "what": p["box"], "sure": False})
        return out

    def find_item(self, iid, near=None, limit=3):
        """Places an item is reported or can drop, likeliest kind first."""
        out = [{"x": p["x"], "y": p["y"], "what": "reported here", "rank": 0} for p in self.g["item_spots"] if p["item"] == iid]
        out += [{"x": p["x"], "y": p["y"], "what": p["box"], "rank": 1} for p in self.g["loot"] if iid in p["items"]]
        if near:
            out.sort(key=lambda p: (p["rank"], dist(near, p)))
        picked = []
        for p in out:
            if all(dist(p, q) > 2 for q in picked):
                picked.append(p)
            if len(picked) == limit:
                break
        return picked

    def shopping(self, active, have, details={}, goals={}, built={}):
        """What to build for the hideout quests you are on, cheapest way first,
        with your parts shared out so none is counted twice."""
        out, stock, h = [], dict(have), self.g.get("hideout") or {"stations": [], "capabilities": {}}
        code = {v: k for k, v in h["capabilities"].items()}
        built = dict(built)
        for tid in active:
            t = self.g["tasks"][tid]
            caps = (details.get(tid) or {}).get("caps") or []
            text = " ".join(t["goals"] + [t["summary"]]).lower()
            room = next((s["room"] for s in h["stations"] if s["room"].lower().split()[-1] in text), None)
            if t["region"] != "Hideout" or not room or not caps:
                continue
            read = goals.get(tid) or []
            need = {code[c]: 1 for c in caps if c in code}
            for i, (name, _, n) in enumerate(read):       # a goal cut off at the bottom is known by its place in the list
                name = name if name in code else caps[i] if i < len(caps) else None
                if name in code:
                    need[code[name]] = n
            key = (tid, tuple(sorted(need.items())), tuple(sorted(stock.items())), tuple(sorted(built.items())))
            if key not in self._builds:
                self._builds[key] = cheapest(h["stations"], room, need, built, stock)
            for s, l in self._builds[key] or []:
                parts = []
                for i, n in l["cost"]:
                    got = min(stock.get(i, 0), n)
                    stock[i] = stock.get(i, 0) - got
                    parts.append({"id": i, "name": self.g["items"][i]["name"], "need": n, "have": got})
                built[s["id"]] = l["level"]
                gives = ", ".join(f"{h['capabilities'].get(k, k)} +{n}" for k, n in l["gives"].items())
                out.append({"station": l["name"], "slot": s["slot"], "room": s["room"], "level": l["level"], "gives": gives, "task": tid,
                            "read": len(read) >= len(caps), "parts": parts, "missing": sum(p["need"] - p["have"] for p in parts)})
        return out

    def _goals(self, tid, extra, pos):
        t = self.g["tasks"][tid]
        spots = (extra or {}).get("spots") or t["spots"]        # the quest's own details know every step
        if spots:
            return [dict(s, task=tid, kind="goal") for s in spots]
        hunts = [dict(h, task=tid, kind="hunt", exact=False) for h in self.hunts(tid, extra)] if extra else []
        if not hunts:
            for iid in t["items"]:
                if self.g["items"][iid]["cat"] != "keys":
                    start = self.centre.get(t["region"]) or pos
                    hunts += [dict(p, text=f"Look for {self.g['items'][iid]['name']} ({p['what']})", task=tid, kind="hunt", exact=False)
                              for p in self.find_item(iid, start, 2)]
        c = self.centre.get(t["region"])
        if hunts or not c or t["region"] == "Hideout":
            return hunts
        return [{"x": c["x"], "y": c["y"], "text": (t["goals"] or [t["summary"]])[0], "task": tid, "kind": "area", "exact": False}]

    def plan(self, tasks, position, have, details={}, goals={}, built={}, fights=(), outposts={}, been=(), now=0, both=(), keep=None, guests=()):
        """tasks: {id: status}. Returns trips, best first. A trip covers quests you
        are on and ones you could accept, and goes on to others close by.
        keep: what hold() gave for the trip you are on. It stays first, in the same
        order, and only takes in new goals right beside its stops.
        guests: quests you asked to take along that are not yours (yet). They only
        count for that trip, never for others."""
        known = [t for t in tasks if t in self.g["tasks"]]
        active = [t for t in known if tasks[t] == "active"]
        waiting = [t for t in known if tasks[t] == "available"]
        pos = position or None
        shop = self.shopping(active, have, details, goals, built)
        short = {p["id"] for u in shop for p in u["parts"] if p["have"] < p["need"]}
        everything, placeless = [], []
        for tid in active + waiting:
            found = self._goals(tid, details.get(tid), pos)
            everything += found
            if not found and tid in active:
                placeless.append(tid)

        # Loot that lies anywhere is only a guess: it never pulls a trip its way while there are real places to go.
        sure = any(g["kind"] != "hunt" and g["task"] in active for g in everything)
        if sure:
            placeless += sorted({g["task"] for g in everything if g["kind"] == "hunt" and g["task"] in active} - {g["task"] for g in everything if g["kind"] != "hunt"})
        # Group goals that sit close together, so one trip covers several.
        left, stops = [g for g in everything if g["task"] not in guests and not (sure and g["kind"] == "hunt")], []
        while left:
            seed = max(left, key=lambda g: sum(3 if o in active else 1 for o in {o["task"] for o in left if dist(g, o) <= NEAR}))
            group = [g for g in left if dist(seed, g) <= NEAR]
            left = [g for g in left if g not in group]
            stops.append(self._stop(group, set(active), pos, short, fights, outposts))

        # An item can be found in any one of its places; marked goals each need a visit.
        cover = lambda s: {g["task"] if g["kind"] != "goal" else (g["task"], g["x"], g["y"]) for g in s["goals"]}
        done, trips = set(), []

        def worth(s):
            new = {c if isinstance(c, str) else c[0] for c in cover(s) - done}
            mine = len(new & set(active))
            return (25 if mine else 0) + 10 * mine + 1.5 * min(sum(self.opens.get(t, 0) for t in new), 4) + 10 * len(new & set(both)) + 4 * min(len(new) - mine, 5) + (3 if s["kind"] == "goal" else 0) \
                + min(len(s["parts"]), 4) + min(sum(l["n"] for l in s["loot"]), 6) * .5 \
                - s["risk"] - (dist(pos, s) * .25 if pos else 0)

        held = keep and self._held(keep, everything, set(active), set(waiting), lambda group: self._stop(group, set(active), pos, short, fights, outposts))
        if held:
            best, *rest = held
            best["score"], best["then"] = worth(best), []
            here = best
            for s in rest:
                best["then"].append(dict(s, cells=round(dist(here, s), 1), way=way(here, s)))
                here = s
            self._route(best, pos, been, outposts, now, keep)
            best["held"], best["region"] = True, keep.get("region") or best["region"]
            self._finished(best, keep, tasks)
            for s in held:
                done |= cover(s)
            trips.append(best)
        elif keep and (best := self._ended(keep, tasks, pos, details, outposts, fights)):
            trips.append(best)

        # Every quest you accepted gets a trip, however many that takes; the rest stop at eight.
        while stops and (len(trips) < 8 or any(set(s["tasks"]) - {c if isinstance(c, str) else c[0] for c in done} for s in stops)):
            stops = [s for s in stops if cover(s) - done]
            if not stops:
                break
            # Trips are made of quests you accepted. Ones you could still accept count where
            # you pass anyway, or as trips of their own after yours.
            pool = lambda: stops if both else [s for s in stops if s["tasks"]]
            own = bool(pool())
            best = max(pool() if own else stops, key=worth)
            best["score"], best["then"] = worth(best), []
            stops.remove(best)
            done |= cover(best)
            here = best
            while len(best["then"]) < 2:        # carry on to the nearest stop within about 1.2 km
                near = [s for s in (pool() if own else stops) if cover(s) - done and dist(here, s) <= 12]
                if not near:
                    break
                nxt = min(near, key=lambda s: dist(here, s))
                stops.remove(nxt)
                done |= cover(nxt)
                best["then"].append(dict(nxt, cells=round(dist(here, nxt), 1), way=way(here, nxt)))
                here = nxt
            best["then"] = self._rest([best, *best["then"]], everything, lambda group: self._stop(group, set(active), pos, short, fights, outposts))[1:]
            for s in best["then"]:
                done |= cover(s)
            done |= cover(best)
            self._route(best, pos, been, outposts, now, only=not both)
            trips.append(best)
        trips.sort(key=lambda t: t["over"] and not t.get("held"))       # yours stays yours, also when all of it is done
        # Still standing where the last trip ended: every flight starts with walking to a landing zone.
        done = [t for t in trips if t["over"] and pos and min(dist(pos, p) for p in t["route"]) <= 10]
        for t in trips:
            t["leave"] = done[0]["out"] if done and not t["over"] and not t["walk"] else None
        return {"stops": trips, "placeless": placeless, "shopping": shop}

    def hold(self, trip):
        """What to remember of a trip, so new quests don't turn it into another one."""
        gone = trip.get("gone")         # of finished quests: should one turn out to be open after all, it is still here
        return {"stops": [{"x": s["x"], "y": s["y"], "goals": s["goals"]} for s in [trip, *trip["then"], *([gone] if gone else [])]],
                "order": trip.get("order") or [[p["x"], p["y"]] for p in trip["route"]], "lz": trip["lz"]["name"], "exit": trip["out"]["name"],
                "region": trip["region"], "over": trip["over"], "route": [{k: p[k] for k in ("x", "y", "rough", "tasks")} for p in trip["route"]]}

    @staticmethod
    def _over(keep, tasks):
        """Stops of the kept trip whose quests are all finished, failed or gone from your list."""
        skipped = lambda p: any(dist(p, s) < .8 for s in keep.get("skip", ()))
        kept = [dict(p, tasks=[t for t in p["tasks"] if t not in keep.get("no", ())]) for p in keep.get("route", ())]          # one you took off yourself is off
        return [dict(p, been=True) for p in kept if p["tasks"] and not skipped(p) and not any(tasks.get(t) in ("active", "available") for t in p["tasks"])]

    def _finished(self, trip, keep, tasks):
        """A finished quest stays on your route as done: only you take stops off it."""
        over = [p for p in self._over(keep, tasks) if not any(dist(p, q) < .8 for q in trip["route"])]
        trip["route"] += over
        trip["order"] = lasting(keep["order"], [p for p in trip["route"] if not p["been"]], [p for p in trip["route"] if p["been"]])
        seq = {tuple(k): i for i, k in enumerate(trip["order"])}            # done stops keep their number on the page
        trip["route"].sort(key=lambda p: (p["been"], seq.get((p["x"], p["y"]), 99) if p["been"] else 0))
        gone = [g for s in keep["stops"] for g in s["goals"] if any(g["task"] in p["tasks"] and dist(g, p) < .8 for p in over)]
        if gone:
            trip["gone"] = {"x": gone[0]["x"], "y": gone[0]["y"], "goals": gone}

    def _ended(self, keep, tasks, pos, details, outposts, fights):
        """Every quest of the kept trip is finished: it stays, with only the way out left, until you pick another."""
        route, names = self._over(keep, tasks), {z["name"] for z in self.lz}
        if not route or len(route) < len([p for p in keep["route"] if not any(dist(p, s) < .8 for s in keep.get("skip", ()))]) or not {keep["lz"], keep["exit"]} <= names:
            return None
        r = {"region": keep["region"], "stops": route, "lz": keep["lz"], "out": keep.get("out") or keep["exit"], "back": None}
        trip = self.shared(r, {t: "active" for p in route for t in p["tasks"]}, pos, details, outposts, {f"{p['x']:.2f},{p['y']:.2f}" for p in route}, fights)
        return trip | {"shared": False, "held": True, "order": keep["order"], "goals": [g for s in keep["stops"] for g in s["goals"]]}

    def usable(self):
        """Landing zones you can fly to: yours, and those a teammate has."""
        return [z for z in self.lz if z["state"] in ("open", "mate")] or self.lz

    def nearby(self, trip, options, pos=None, details={}, been=(), no=()):
        """Quests worth asking about: {task: 'own', 'mate' or 'free'} that are not on this
        trip but have a place close to the way still ahead, the smallest detour first."""
        route = [p for p in trip["route"] if not p["been"]]
        if trip["over"] or not route:
            return []
        on = {t for p in trip["route"] for t in p["tasks"]}
        path = [pos if trip["walk"] and pos else trip["lz"], *route, trip["out"]]

        def off(g):
            far = [dist(pos, g)] if trip["walk"] and pos else []
            for a, b in zip(path, path[1:]):
                dx, dy = b["x"] - a["x"], b["y"] - a["y"]
                k = min(max(((g["x"] - a["x"]) * dx + (g["y"] - a["y"]) * dy) / (dx * dx + dy * dy or 1), 0), 1)
                far.append(hypot(a["x"] + k * dx - g["x"], a["y"] + k * dy - g["y"]))
            return min(far)
        out = []
        for tid, kind in options.items():
            if tid in on or tid in no or tid not in self.g["tasks"]:
                continue
            goals = [g for g in self._goals(tid, details.get(tid), pos) if g["kind"] == "goal" and f"{g['x']:.2f},{g['y']:.2f}" not in been]
            near = [g for g in goals if off(g) <= (3 if kind == "free" else 5)]
            if not near:
                continue
            way, extra = list(path), 0.0
            for g in near:
                cost, i = min((dist(way[i - 1], g) + dist(g, way[i]) - dist(way[i - 1], way[i]), i) for i in range(1, len(way)))
                way.insert(i, g)
                extra += cost
            if extra <= 12:
                first = min(near, key=off)
                out.append({"task": tid, "kind": kind, "n": len(near), "of": len(goals), "off": round(off(first), 1), "extra": round(extra, 1), "x": first["x"], "y": first["y"], "goals": near})
        return sorted(out, key=lambda q: (q["kind"] == "free", q["extra"]))

    def places(self, tid, route, details={}, pos=None):
        """Where to go for a quest you add to a trip yourself: its places around the route, or else its nearest ones."""
        goals = self._goals(tid, details.get(tid), pos)
        far = lambda g: min(dist(g, p) for p in route)
        reach = max(10, min(map(far, goals), default=0) + 5)
        return [g for g in goals if far(g) <= reach]

    def _rest(self, legs, everything, stop):
        """The other steps of the quests on a trip go along, if they are within WHOLE of its stops."""
        mine, have = {t for s in legs for t in s["tasks"]}, [g for s in legs for g in s["goals"]]
        more = [[] for _ in legs]
        for g in everything:
            if g["task"] in mine and g["kind"] == "goal" and not any(g is h for h in have):
                d, i = min((min(dist(g, h) for h in s["goals"]), i) for i, s in enumerate(legs))
                if d <= WHOLE:
                    more[i].append(g)
        for s, new in zip(legs, more):
            if new:
                s.update(stop(s["goals"] + new))
        return legs

    def _held(self, keep, everything, active, waiting, stop):
        """The kept trip's stops with what is still to do there, plus goals beside its route."""
        have = {}
        for g in everything:
            have.setdefault(g["task"], []).append(g)
        on = {g["task"] for s in keep["stops"] for g in s["goals"]}         # a next step of a quest you are on is no new quest
        close = lambda g, far: any(hypot(g["x"] - x, g["y"] - y) <= far for x, y in keep["order"])
        # Another quest only joins by itself when all of it lies beside the way. Otherwise you are asked (nearby).
        # Once you started the trip, you are always asked.
        whole = set() if keep.get("started") else {t for t, l in have.items() if all(close(g, 1.5) for g in l)}
        beside = lambda g: g["task"] not in keep.get("no", ()) and (close(g, WHOLE) if g["task"] in on else g["task"] in whole)
        skipped = lambda g: any(hypot(g["x"] - s["x"], g["y"] - s["y"]) < .8 for s in keep.get("skip", ()))
        groups, used = [[] for _ in keep["stops"]], []
        for group, old in zip(groups, keep["stops"]):
            for g in (g for g in old["goals"] if not skipped(g)):
                same = min((h for h in have.get(g["task"], ()) if dist(g, h) < .1 and h["text"] == g["text"]), key=lambda h: dist(g, h), default=None)
                if same and any(same is u for u in used):
                    continue
                # Search spots are picked near you, so they change as you walk: keep the ones you set out for.
                if same or g["kind"] == "hunt" and any(h["kind"] == "hunt" for h in have.get(g["task"], ())):
                    group.append(same or g)
                    used.append(same or g)
        if not used:
            return None
        for g in everything:
            if not any(g is u for u in used) and beside(g) and not skipped(g) and g["kind"] != "hunt":
                min(zip(groups, keep["stops"]), key=lambda c: dist(c[1], g))[0].append(g)
        own = any(g["task"] not in waiting for s in keep["stops"] for g in s["goals"])       # never turns into one of quests you did not accept
        return [s for s in map(stop, filter(None, groups)) if s["tasks"] or not active and not own]

    def team(self, mine, theirs, *rest):
        """The one trip that helps you and your teammates most, or None. Both lists
        are {id: status}. Quests only they have are kept apart, so you know whose is whose."""
        on = ("active", "available")
        mine, theirs = ({t: s for t, s in x.items() if s in on and t in self.g["tasks"]} for x in (mine, theirs))
        union = {t: "active" if "active" in (mine.get(t), theirs.get(t)) else "available" for t in {**mine, **theirs}}
        best = None
        for trip in self.plan(union, *rest, both=set(mine) & set(theirs))["stops"]:
            here = {t for p in trip["route"] for t in p["tasks"]}
            a, b = (sum(3 if x[t] == "active" else 1 for t in here & set(x)) for x in (mine, theirs))
            shared = sum(mine[t] == theirs[t] == "active" for t in here & set(mine) & set(theirs))      # one visit finishes it for everyone
            rank = min(a, b) + 3 * shared, trip["score"]
            if a and b and not trip["over"] and (not best or rank > best[0]):
                best = rank, trip
        if not best:
            return None
        for s in [best[1], *best[1]["then"]]:
            ids = s["tasks"] + s["pick_up"]
            s["tasks"], s["pick_up"] = ([t for t in ids if mine.get(t) == k] for k in on)
            s["theirs"], s["both"] = [t for t in ids if t not in mine], [t for t in ids if t in mine and t in theirs]
        return dict(best[1], team=True)

    def posts(self, here, outposts, now=0):
        """Outposts to unload and restock at, the best first: [{name, x, y, owner, take, cells, way}]. One you hold is ready
        to use; another has to be taken first, which is worth a bit of extra walking to avoid."""
        out = [dict(o, name=n, take=o["owner"] != "yours", cells=round(dist(here, o), 1), way=way(here, o)) for n, o in outposts.items()
               if o["owner"] == "yours" or (o.get("until") or 0) <= now]          # just captured by others: nobody can take it yet
        return sorted(out, key=lambda o: o["cells"] + {"yours": 0, "neutral": 3}.get(o["owner"], 6))

    def regear(self, trip, post, pos, there=False):
        """Your trip goes by an outpost first. The stops and their order stay as they are."""
        nxt = next((p for p in trip["route"] if not p["been"]), None)
        here = pos or trip["lz"]
        trip["walk"], trip["leave"] = bool(pos), None
        trip.pop("shorter", None)
        trip["back"] = back = dict(post, take=True, regear=True, hold=post["owner"] == "yours", there=there, instead=None, cells=round(dist(here, post), 1), way=way(here, post))
        if pos and not there and (hop := self._hop(pos, back, self.usable(), True)):
            back["hop"] = hop
        if nxt:
            nxt["cells"], nxt["way"] = round(dist(post, nxt), 1), way(post, nxt)

    def _hop(self, a, b, zones, sticky=False):
        """A helicopter from the landing zone closest to a to the one closest to b, if that saves a long walk.
        sticky: a is you. The flight you are walking to stays, however the distances change on the way."""
        near = lambda p: min(zones, key=lambda z: dist(p, z))
        one, two, straight = near(a), near(b), dist(a, b)
        walk = lambda p, q: dist(a, p) + dist(q, b)
        need, key = HOP, (round(b["x"], 2), round(b["y"], 2))
        if sticky and (old := self.hops.get(key)):
            had = [z for n in old for z in zones if z["name"] == n]
            if len(had) == 2 and walk(*had) <= walk(one, two) + 2 and straight - walk(*had) >= HOP - 2:
                (one, two), need = had, HOP - 2
        good = one["name"] != two["name"] and straight - walk(one, two) >= need
        if sticky:
            self.hops.pop(key, None)
            if good:
                self.hops[key] = one["name"], two["name"]
        return {"from": dict(one, cells=round(dist(a, one), 1), way=way(a, one)), "to": two, "cells": round(walk(one, two), 1), "last": round(dist(two, b), 1),
                "way": way(two, b), "straight": round(straight, 1)} if good else None

    def fly(self, trip, pos=None, outposts={}, base=None):
        """How to get about once you are out there. Stops and their order stay as they are. To the landing zone
        of a trip you go from the one closest to you ("leave"), and a long walk to a stop becomes a flight ("hop")."""
        foes = [o for o in outposts.values() if o["owner"] == "enemy"]
        zones = [z for z in self.usable() if all(dist(z, o) > 2.5 for o in foes)] or self.usable()
        for p in trip["route"]:
            p.pop("hop", None)
        camp = pos and base and hypot(pos["x"] - base[0], pos["y"] - base[1]) <= 2.5          # there you just order one
        if trip["over"]:
            return trip
        nxt = next((p for p in trip["route"] if not p["been"]), None)
        if nxt and pos and base and not camp and not trip["walk"] and not (trip["back"] and trip["back"]["take"]):
            # The trip's landing zone is the way in. Once you did a stop you are out there, and before that it has
            # to save a real walk: never back to a landing zone when the next stop is closer on foot.
            saves = dist(pos, nxt) - min(dist(pos, z) for z in zones) - dist(trip["lz"], nxt)
            if any(p["been"] for p in trip["route"]) or saves < HOP:
                trip["walk"], trip["leave"] = True, None
                trip.pop("shorter", None)           # was reckoned from the landing zone
                nxt["cells"], nxt["way"] = round(dist(pos, nxt), 1), way(pos, nxt)
        if pos and base and not camp and not trip["walk"] and not trip["leave"] and dist(pos, trip["lz"]) > 4:
            one = min(zones, key=lambda z: dist(pos, z))
            if one["name"] != trip["lz"]["name"]:
                trip["leave"] = dict(one, cells=round(dist(pos, one), 1), way=way(pos, one), near=True)
        here, you = (pos, True) if trip["walk"] and pos else (None, False)          # just landed: nobody flies on at once
        if trip["back"] and trip["back"]["take"]:
            here, you = trip["back"], False
        for p in (p for p in trip["route"] if not p["been"]):
            if hop := here and self._hop(here, p, zones, you):
                p["hop"] = hop
            here, you = p, False
        if s := trip.get("shorter"):        # the shorter order has flights of its own: compare what you really walk
            less, a = 0, pos if trip["walk"] else None
            for b in (s := dict(s)).pop("via", ()):
                if hop := a and self._hop(a, b, zones):
                    less += hop["straight"] - hop["cells"]
                a = b
            now = s["now"] - sum(p["hop"]["straight"] - p["hop"]["cells"] for p in trip["route"] if "hop" in p)
            best = s["now"] - s["save"] - less
            trip["shorter"] = s | {"now": round(now, 1), "save": round(now - best, 1)}
            if now - best <= max(4, .1 * now):
                del trip["shorter"]
        return trip

    def unshared(self, t):
        """Why the game does not let a squad share this quest (patch 0.4.5.0), "maybe" if that is not sure, or None."""
        v = self.g["tasks"][t]
        if v["type"] == "Long Term Contract":
            return "long-term contract"
        if t.startswith("chameleon-"):
            return "Chameleon quest"
        if t == "hazardous-treasures":
            return "the game leaves this one out"
        if v["region"] in ("Pha Lang", "Nam Thaven", "Kiu Vongsa"):
            return "starter town quest"
        return "maybe" if t.startswith("like-a-boss-") else None        # boss kills are left out, but these may not count as that

    def together(self, mine, mates, *rest):
        """Routes that help all of you. mine: {id: status}, mates: the same for each teammate. First the ones made
        only of quests you are all on ("both"): one walk, and everyone is finished. At another level your teammate has
        other quests, so then come the ones with some of yours and some of theirs close together ("mixed"), and last
        quests that one of you started and another still has to accept ("accept"). whose: {quest: "both", "you" or "mate"}.
        Quests none of you has started are the only ones a squad can share in the game ("share"). fresh: {quest: None,
        or why the game does not share it}, also the ones without a place on the map."""
        on, accept, common = ("active", "available"), {}, {}
        for t, s in mine.items() if mates else ():
            all_ = [s, *(m.get(t) for m in mates)]
            if t in self.g["tasks"] and all(x in on for x in all_) and "active" in all_:
                common[t] = "active" if all(x == "active" for x in all_) else "available"
                if common[t] == "available":
                    accept[t] = "you" if s == "available" else "mate"
        fresh = {t: self.unshared(t) for t, s in mine.items() if mates and s == "available" and t in self.g["tasks"] and all(m.get(t) == "available" for m in mates)}
        yours = {t for t, s in mine.items() if s == "active" and t in self.g["tasks"]}
        other = {t for m in mates for t, s in m.items() if s == "active" and t in self.g["tasks"]}
        whose = lambda t: "both" if t in common or t in fresh else "you" if t in yours else "mate"
        out, placeless, seen = [], [], []
        start = [t for t, why in fresh.items() if why is None]          # to accept together, then done on the same walk
        # Each kind on its own, or a quest you still have to accept hides behind one beside it.
        for kind, part in (("both", {t: s for t, s in common.items() if s == "active"}), ("share", {t: "available" for t, why in fresh.items() if why in (None, "maybe")}), ("mixed", dict.fromkeys(yours | other, "active") if yours and other else {}), ("mixed+", dict.fromkeys(start, "available") | dict.fromkeys(yours | other, "active") if start and yours and other else {}),
                           ("accept", {t: s for t, s in common.items() if s == "available"})):
            plus, kind = kind == "mixed+", kind.rstrip("+")
            plan, new = self.plan(part, *rest, both=start if plus else ()) if part else {"stops": [], "placeless": []}, []
            if kind == "both":
                placeless = plan["placeless"]
            for trip in (t for t in plan["stops"] if not t["over"]):
                here = {t for p in trip["route"] for t in p["tasks"]}
                if kind == "mixed" and (not here & yours or not all(here & {t for t, s in m.items() if s == "active"} for m in mates) or here in seen or plus and not here & set(start) or all(common.get(t) == "active" for t in here)):
                    continue                # no use to one of you, or nearly the same as one above
                seen.append(here)
                for s in [trip, *trip["then"]]:
                    ids = s["tasks"] + s["pick_up"]
                    s["tasks"], s["pick_up"] = ([t for t in ids if mine.get(t) == k] for k in on)
                    s["theirs"], s["both"] = [t for t in ids if mine.get(t) not in on], [t for t in ids if t in common or t in fresh]
                new.append(dict(trip, team=True, kind=kind, whose={t: whose(t) for t in here}, accept={t: accept[t] for t in here if t in accept}))
            if kind == "mixed":             # a good deal for the one of you who gets the least out of it comes first
                new.sort(key=lambda r: -min(sum(w in ("both", k) for w in r["whose"].values()) for k in ("you", "mate")))
            out += new[:3]
        return {"routes": out, "placeless": placeless, "fresh": fresh}

    def suggest(self, routes, fresh=()):
        """The routes of `together`, the one that gets you all the most for the walking first. A quest you are all on
        counts most, then what the one of you who gets less out of it gets. Left out: one whose quests are all on a
        better one, unless it is a much shorter walk or only has quests you are all on. gain: how many quests for whom, take: still to be accepted."""
        out = []
        for r in routes:
            here = {t for p in r["route"] for t in p["tasks"]}
            take = {t for t in here if t in r["accept"] or t in fresh}
            n = {k: sum(r["whose"][t] == k for t in here - take) for k in ("both", "you", "mate")} | {"take": len(take)}
            cells = sum(p["cells"] for p in r["route"] if not p["been"]) + r["out"]["cells"]
            rank = (3 * n["both"] + 2 * min(n["you"], n["mate"]) + .5 * abs(n["you"] - n["mate"]) + .7 * n["take"]) / (3 + cells / 10)
            out.append((r.get("kind") == "join", rank, here, cells, dict(r, gain=n)))
        out.sort(key=lambda o: o[:2], reverse=True)
        keep = []
        for o in out:
            if not any(o[2] == k[2] or o[2] <= k[2] and o[3] > .6 * k[3] and o[4]["kind"] != "both" for k in keep):
                keep.append(o)
        return [o[4] for o in keep]

    def join(self, trip, mates, mine, each, pos=None, details={}, outposts={}, now=0, fights=()):
        """The trip you are on and the ones your teammates are on, as one walk in the order that makes it shortest.
        mates: their routes as share.unpack gives them, mine: {quest: status}, each: the same for each teammate.
        None when a route of theirs adds nothing, or all of it is more than one evening."""
        left = [p for p in trip["route"] if not p["been"]]
        held = lambda p, l: all(any(t in q["tasks"] and dist(p, q) < .8 for q in l) for t in p["tasks"])
        more = [p for r in mates for p in r["stops"] if not held(p, left)]
        if trip["over"] or not left or not more or all(held(p, [q for r in mates for q in r["stops"]]) for p in left):
            return None
        goals, seen = [], set()
        for p in left + more:
            for t in p["tasks"]:
                near = [g for g in self._goals(t, details.get(t), pos) if dist(g, p) < .8 and ("ns" not in p or t not in p["ns"] or g.get("n") in p["ns"][t])]
                v = self.g["tasks"][t]
                for g in near or [{"x": p["x"], "y": p["y"], "text": (v["goals"] or [v["summary"]])[0], "task": t, "kind": "area" if p["rough"] else "goal", "exact": not p["rough"]}]:
                    key = t, g["text"], round(g["x"], 2), round(g["y"], 2)
                    if key not in seen:
                        seen.add(key)
                        goals.append(g)
        ids = {g["task"] for g in goals}
        s = self._stop(goals, ids, pos, (), fights, outposts) | {"then": [], "score": 0, "leave": None}
        self._route(s, pos, (), outposts, now, only=False)
        if len(s["route"]) > MOST:
            return None
        on = {t for m in each for t, k in m.items() if k == "active"}
        s["tasks"], s["pick_up"] = ([t for t in sorted(ids) if mine.get(t) == k] for k in ("active", "available"))
        s["theirs"], s["both"] = [t for t in sorted(ids) if mine.get(t) not in ("active", "available")], [t for t in sorted(ids) if t in on and mine.get(t) == "active"]
        whole = lambda o: sum(p["cells"] for p in o["route"] if not p["been"]) + o["out"]["cells"]
        return s | {"team": True, "kind": "join", "accept": {}, "extra": round(whole(s) - whole(trip), 1),
                    "whose": {t: "both" if t in s["both"] else "mate" if t in s["theirs"] else "you" for t in ids}}

    @staticmethod
    def _twice(g, steps):
        """You come back to this place for g: an earlier step is here too, and one in between is somewhere else."""
        here = [s for s in steps if dist(s, g) < .8 and s["n"] in g.get("after", ())]
        return any(k["n"] in g.get("after", ()) and dist(k, g) >= .8 and s["n"] in k.get("after", ()) for s in here for k in steps)

    def _route(self, trip, pos=None, been=(), outposts={}, now=0, keep=None, only=True, post=True):
        """The walk itself. Every point is one of the trip's own markers, never a
        spot in between, and the landing zone is the one that makes it shortest."""
        points, legs = [], [trip, *trip["then"]]
        mine = {t for s in legs for t in s["tasks"]}
        own = defaultdict(list)
        for g in (g for s in legs for g in s["goals"] if "n" in g):
            own[g["task"]].append(g)
        for g in sorted((g for s in legs for g in s["goals"] if not only or not mine or g["task"] in mine), key=lambda g: not g.get("exact", True)):
            twice = "n" in g and self._twice(g, own[g["task"]])
            p = next((p for p in points if dist(p, g) < .8 and p.get("again") == (g["task"] if twice else None)), None)
            if not p:
                points.append(p := {"x": g["x"], "y": g["y"], "rough": not g.get("exact", True) and g["kind"] != "hunt", "tasks": [], "steps": {}, "after": {}})
                if twice:                       # 2 m aside, so it counts as a stop of its own
                    p |= {"x": round(g["x"] + .02, 2), "again": g["task"]}
            if "n" in g:
                p["steps"].setdefault(g["task"], []).append(g["n"])
                p["after"].setdefault(g["task"], []).extend(g.get("after", ()))
            if g["task"] not in p["tasks"]:
                p["tasks"].append(g["task"])
        usable = self.usable()
        # A teammate whose line drops for a moment still has their landing zones: your route keeps its own.
        yours = (self.lz if keep.get("mates") else usable) if keep else []
        for p in points:
            p["been"] = f"{p['x']:.2f},{p['y']:.2f}" in been
        past, points = [p for p in points if p["been"]], [p for p in points if not p["been"]]
        trip["over"] = not points
        points = points or past
        close = [z for z in usable if min(dist(z, p) for p in points) <= 12] or [min(usable, key=lambda z: min(dist(z, p) for p in points))]
        starts = [pos] if pos and min(dist(pos, p) for p in points) <= 8 else close
        trip["back"] = back = post and self._back(points, outposts, now, None if past else starts, DETOUR / 2 if starts == [pos] else DETOUR) or None
        first = back if back and back["take"] else None          # secure it, then start the walk from there
        # Out by a landing zone that is not on an enemy outpost's doorstep, if there is one.
        foes = [o for n, o in outposts.items() if o["owner"] == "enemy" and not (first and n == first["name"])]
        exits = [z for z in usable if all(dist(z, o) > 2.5 for o in foes)] or usable
        # Landing zone, order of the stops and way out are weighed together: the nearest zone to some stop is
        # of no use when the quest starts at another one.
        walked = lambda s, o: dist(s, o[0]) + sum(dist(a, b) for a, b in zip(o, o[1:])) + min(dist(o[-1], z) for z in exits)

        way_from = ways(points, exits) or (lambda s: by_hand(s, points, exits))
        if first:
            lz, (order, best) = min(usable, key=lambda z: dist(z, first)), way_from(first)
            best += dist(lz, first)
        else:
            near = usable if len(points) <= 10 else sorted(usable, key=lambda z: min(dist(z, p) for p in points))[:5]
            lz, (order, best) = min(((z, way_from(z)) for z in near), key=lambda c: c[1][1])
        trip["walk"] = bool(pos) and min(dist(pos, p) for p in points + ([first] if first else [])) <= 8        # close enough already: no flight
        if trip["walk"]:
            order, best = way_from(first or pos)
            best += dist(pos, first) if first else 0
        if keep:
            best_lz, via = lz, [{"x": p["x"], "y": p["y"]} for p in order]
            lz = next((z for z in yours if z["name"] == keep["lz"]), lz)
            order = steady(first or (pos if trip["walk"] else lz), order, keep["order"], exits, keep.get("mine"))
            # Your route never changes by itself. Is there a clearly shorter one, you are asked.
            here = pos if trip["walk"] else lz
            kept = (dist(here, first) + walked(first, order)) if first else walked(here, order)
            if not trip["over"] and not (keep.get("mine") or keep.get("lz_mine") or keep.get("out")) and kept - best > max(4, .1 * kept):
                trip["shorter"] = {"save": round(kept - best, 1), "now": round(kept, 1), "lz": None if trip["walk"] else best_lz["name"], "via": via}
        if trip["walk"] and not first and not (keep and keep["order"]) and dist(pos, order[0]) > BESIDE:
            for p in sorted((p for p in order if dist(pos, p) <= BESIDE), key=lambda p: dist(pos, p)):
                rest = [q for q in order if q is not p]
                if not early([p, *rest]):
                    order = [p] + (in_order(rest, lambda o: dist(p, o[0]) + sum(dist(a, b) for a, b in zip(o, o[1:])) + min(dist(o[-1], z) for z in exits)) if rest else [])
                    break
        for p in points + past:
            steps, _ = p.pop("steps", {}), p.pop("after", None)
            for t in {q["again"] for q in points + past if q.get("again") and dist(p, q) < .8} & set(steps):
                p.setdefault("ns", {})[t] = sorted(set(steps[t]))           # which steps belong to this visit
        here = pos if trip["walk"] else lz
        if first:
            first.update(cells=round(dist(here, first), 1), way=way(here, first))
            here = first
        for p in order:
            p["cells"], p["way"] = round(dist(here, p), 1), way(here, p)
            here = p
        # Flying out again is part of the trip: the loot only counts once it is home.
        last = pos if trip["over"] and pos else order[-1]
        leave = next((z for z in usable if keep and z["name"] == keep.get("out")), None) or next((z for z in yours if z["name"] == keep.get("exit") and all(dist(z, o) > 2.5 for o in foes)), None) or min(exits, key=lambda z: dist(last, z))
        trip["out"] = dict(leave, cells=round(dist(last, leave), 1), way=way(last, leave))
        trip["route"], trip["lz"] = order + ([] if trip["over"] else past), dict(lz, cells=order[0]["cells"], way=order[0]["way"])
        if trip["unlock"] and dist(order[0], trip["unlock"]) + 1 >= order[0]["cells"]:
            trip["unlock"] = None

    def shared(self, r, tasks, pos=None, details={}, outposts={}, been=(), fights=()):
        """A teammate's route, in their order, looking like any other trip."""
        goals, tasks = [], {**tasks, **{t: "active" for p in r["stops"] for t in p["tasks"] if t in self.loots}}
        for p in r["stops"]:
            for t in p["tasks"]:
                near = [g for g in self._goals(t, details.get(t), pos) if dist(g, p) < .8]
                v = self.g["tasks"][t]
                goals += near or [{"x": p["x"], "y": p["y"], "text": (v["goals"] or [v["summary"]])[0], "task": t, "kind": "area" if p["rough"] else "goal", "exact": not p["rough"]}]
        trip = self._stop(goals, {t for t in tasks if tasks[t] == "active"}, pos, (), fights, outposts)
        trip["theirs"] = [t for t in trip["pick_up"] if tasks.get(t) != "available"]
        trip["pick_up"] = [t for t in trip["pick_up"] if tasks.get(t) == "available"]
        route = [dict(p, been=f"{p['x']:.2f},{p['y']:.2f}" in been) for p in r["stops"]]
        past, left = [p for p in route if p["been"]], [p for p in route if not p["been"]]
        zone = {z["name"]: z for z in self.lz}
        lz, out, post = zone[r["lz"]], zone[r["out"]], outposts.get(r["back"])
        take = bool(post and post["owner"] != "yours" and not past)
        walk = bool(pos and left) and min(dist(pos, p) for p in left) <= 8
        here = pos if walk else lz
        back = post and dict(post, name=r["back"], take=take, cells=round(dist(here, post) if take else min(dist(post, p) for p in route), 1), way=way(here, post))
        here = post if take else here
        for p in left or past:
            p["cells"], p["way"] = round(dist(here, p), 1), way(here, p)
            here = p
        last = here if left or not pos else pos
        first = (left or past)[0]
        return trip | {"region": r["region"], "then": [], "score": 0, "shared": True, "own": bool(r.get("own")), "over": not left, "walk": walk, "leave": None, "unlock": None, "back": back,
                       "route": left + past, "lz": dict(lz, cells=first["cells"], way=first["way"]), "out": dict(out, cells=round(dist(last, out), 1), way=way(last, out))}

    def loot_runs(self, pos=None, outposts={}, fights=(), have={}):
        """The best loot runs from the landing zones you can use, as trips to look at and take: with your keys, without any, and mixed."""
        mine = {k for k, v in self.g["key_guide"].items() if have.get(v["item"], 0) > 0}
        return [dict(self.shared(r, {}, pos, {}, outposts, (), fights), shared=False, loot_run=r["run"]) for w in (lootrun.WAYS if mine else ("none",)) for n in (None, *lengths.SIZES) for r in lootrun.runs(self.loots, self.usable(), pos, outposts, fights, have=mine, way=w, size=n)]

    def sized(self, mine, mates=(), pos=None, details={}, outposts={}, been=(), now=0, fights=()):
        """Short, medium and long routes, the most quests for the walking first. mine: {quest: status}, mates: the same for
        each teammate. size: which length, for_: "me" with only your quests, or "team" with something for every one of you."""
        on = lambda m: {t for t, s in m.items() if s == "active" and t in self.g["tasks"]}
        yours, theirs, out = on(mine), [on(m) for m in mates], []
        foes = [o for o in outposts.values() if o["owner"] == "enemy"]
        zones = [z for z in self.usable() if all(dist(z, o) > 2.5 for o in foes)] or self.usable()
        goals = {t: [g for g in self._goals(t, details.get(t), None) if g["kind"] != "hunt" and f"{g['x']:.2f},{g['y']:.2f}" not in been] for t in yours.union(*theirs)}
        places = {t: list(dict.fromkeys((g["x"], g["y"]) for g in l)) for t, l in goals.items() if l}
        for who, pool in (("me", yours), ("team", yours.union(*theirs) if theirs else ())):
            worth = lambda t: 1 if who == "me" else 1 + 2 * (sum(t in m for m in (yours, *theirs)) - 1)           # one walk, and it is done for more of you
            units = {t: (worth(t), places[t]) for t in sorted(pool) if t in places}
            good = (lambda ids: True) if who == "me" else lambda ids: all(set(ids) & m for m in (yours, *theirs))
            for name in lengths.SIZES:
                key = json.dumps([who, name, sorted(units.items()), [z["name"] for z in zones], [sorted(m & set(units)) for m in (yours, *theirs)]])
                if key not in self._sized:
                    self._sized[key] = [r for ids, _ in lengths.build(units, zones, name, good) if (r := self._fit(ids, goals, name, good, outposts, now))]
                    while len(self._sized) > 24:
                        self._sized.pop(next(iter(self._sized)))
                for r in self._sized[key]:
                    ids = {t for p in r["stops"] for t in p["tasks"]}
                    trip = self.shared(r, mine, pos, details, outposts, been, fights) | {"shared": False, "size": name, "for_": who}
                    if who == "team":
                        both = {t for t in ids & yours if all(t in m for m in theirs)}
                        whose = {t: "both" if t in both else "you" if t in yours else "mate" for t in ids}
                        trip |= {"team": True, "kind": "both" if both == ids else "mixed", "accept": {}, "both": sorted(both), "whose": whose,
                                 "gain": {k: sum(w == k for w in whose.values()) for k in ("both", "you", "mate")} | {"take": 0}}
                    out.append(trip)
        return out

    def _fit(self, ids, goals, name, good, outposts, now):
        """The real walk past these quests, every step in its order. That can be longer than it looked: then the last one stays home."""
        ids, (lo, hi) = list(ids), lengths.SIZES[name]
        while ids and good(ids):
            s = self._stop([g for t in ids for g in goals[t]], set(ids), None) | {"then": [], "score": 0, "leave": None}
            self._route(s, None, (), outposts, now, post=False)         # an outpost first would be a longer walk than you asked for
            walk = sum(p["cells"] for p in s["route"]) + s["out"]["cells"]
            if lo < walk <= hi:
                return {"region": s["region"], "stops": [{k: p[k] for k in ("x", "y", "rough", "tasks")} for p in s["route"]], "lz": s["lz"]["name"], "out": s["out"]["name"], "back": None}
            if walk <= lo:
                return None
            ids.pop()
        return None

    def _back(self, points, outposts, now, starts, detour):
        """Where you come back to if you die on this trip. An outpost you hold is a
        respawn point with your locker and vendors, so on a big or risky trip a
        closer one is worth taking first, unless it was only just captured
        (nobody can retake it for half an hour). Never halfway through a trip
        (starts is None) and never a long way round."""
        far = lambda o: float(np.mean([dist(o, p) for p in points]))
        posts = sorted((dict(o, name=n, cells=round(min(dist(o, p) for p in points), 1), far=far(o)) for n, o in outposts.items()), key=lambda o: o["far"])
        mine = next((o for o in posts if o["owner"] == "yours"), None)
        long = shortest(points[0], points)[1]
        big = len(points) >= 3 or long >= BIG
        if starts and big and (not mine or mine["cells"] > BACK):
            direct = min(shortest(z, points)[1] for z in starts)
            for o in posts:
                if min(dist(z, o) for z in starts) + shortest(o, points)[1] - direct > min(detour, mine["far"] - o["far"] if mine else detour):       # one respawn has to win it back
                    continue
                if o["owner"] != "yours" and o["cells"] <= BACK and (not mine or o["far"] + 2 < mine["far"]) and (o.get("until") or 0) <= now:
                    return dict(o, take=True, instead=mine and {"name": mine["name"], "cells": mine["cells"]})
        return dict(mine, take=False) if mine else None

    def _stop(self, group, active, pos, short=(), fights=(), outposts={}):
        mid = {"x": median(g["x"] for g in group), "y": median(g["y"] for g in group)}
        mid = min(group, key=lambda g: dist(mid, g))        # a real marker, not the empty middle
        x, y = mid["x"], mid["y"]
        s = {"x": x, "y": y, "tasks": sorted({g["task"] for g in group} & active),
             "pick_up": sorted({g["task"] for g in group} - active), "goals": group}
        both = s["tasks"] + s["pick_up"]
        s["kind"] = "goal" if any(g["kind"] == "goal" for g in group) else group[0]["kind"]
        s["region"] = self.g["tasks"][group[0]["task"]]["region"]
        if s["kind"] != "area" and self.g.get("regions"):       # name the trip after where it really is
            s["region"] = min(self.g["regions"], key=lambda r: dist(self.g["regions"][r], s))
        usable = self.usable()
        lz = min(usable, key=lambda p: dist(s, p))
        closer = min(self.lz, key=lambda p: dist(s, p))
        s["unlock"] = dict(closer, cells=round(dist(s, closer), 1)) \
            if closer["state"] == "locked" and dist(s, closer) + 1 < dist(s, lz) else None
        s["lz"] = dict(lz, cells=round(dist(s, lz), 1), way=way(lz, s))
        s["from_you"] = {"cells": round(dist(pos, s), 1), "way": way(pos, s)} if pos else None
        order = ["weapons", "gear", "valuables", "medical", "ammo"]
        groups = {}
        for p in self.g["top_loot"]:
            if dist(s, p) <= LOOT_NEAR:
                groups.setdefault((p["box"], int(p["x"]), int(p["y"]), p.get("lock")), []).append(p)
        s["loot"] = sorted(({"box": k[0], "x": v[0]["x"], "y": v[0]["y"], "n": len(v), "kind": v[0]["kind"], "lock": k[3],
                             "cells": round(dist(s, v[0]), 1)} for k, v in groups.items()),
                           key=lambda b: (order.index(b["kind"]), b["cells"]))[:6]
        text = " ".join(" ".join([self.g["tasks"][t]["summary"]] + self.g["tasks"][t]["goals"]) for t in both).lower()
        s["keys"] = list(dict.fromkeys([k for n, k in self.key_names if n in text] + [k for t in s["tasks"] + s["pick_up"] for k in self.keys_of(t)]))
        s["bring"] = sorted({i for t in both for i in self.g["tasks"][t]["items"]})
        near, count = np.flatnonzero(np.hypot(self._spots[:, 0] - x, self._spots[:, 1] - y) <= LOOT_NEAR), {}
        for i in near:
            for iid in short & set(self.g["loot"][i]["items"]) if short else ():
                count[iid] = count.get(iid, 0) + 1
        s["parts"] = [{"id": i, "n": n} for i, n in sorted(count.items(), key=lambda c: -c[1])][:5]
        # PvP risk, in the same points as the rest of the score.
        homes = self.g.get("regions") or {}
        s["risk"] = max([3 if r["level"] == "high" else 1.5 for r in REPORTED if r["region"] == s["region"] or r["region"] in homes and dist(homes[r["region"]], s) < 8], default=0)
        s["risk"] += 8 if any(dist(f, s) < 8 for f in fights) else 0
        foes = sorted((round(dist(o, s), 1), n) for n, o in outposts.items() if o["owner"] == "enemy" and dist(o, s) < 8)
        s["risk"] += min(len(foes), 2)
        s["foes"] = [{"name": n, "cells": d} for d, n in foes[:2]]
        return s
