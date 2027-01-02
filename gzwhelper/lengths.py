"""Short, medium and long routes. A route starts with one quest (or loot place) and takes along whatever brings the most
for the extra walking, until the length you asked for is full. Lengths are walked from landing zone to landing zone."""
from math import hypot

SIZES = {"short": (0, 26), "medium": (26, 52), "long": (52, 103)}         # cells of 97.5 m: up to 2.5, 5 and 10 km
MOST = {"short": 12, "medium": 18, "long": 26}          # stops: more than this nobody finishes in one go
SEEDS = 14          # starts to try: the ones that bring the most for their walking


def size(cells):
    return next((n for n, (_, hi) in SIZES.items() if cells <= hi), None)


def put(order, far, door, points):
    """The points slipped in where each costs least: (order, length with the walk in and out). () is a walk of nothing."""
    order, long = list(order), (door[order[0]] + sum(far[a][b] for a, b in zip(order, order[1:])) + door[order[-1]]) if order else 0
    for p in points:
        if p in order:
            continue
        if not order:
            order, long = [p], 2 * door[p]
            continue
        row = far[p]
        add, i = min([(door[p] + row[order[0]] - door[order[0]], 0), (row[order[-1]] + door[p] - door[order[-1]], len(order))]
                     + [(far[a][p] + row[b] - far[a][b], k + 1) for k, (a, b) in enumerate(zip(order, order[1:]))])
        order.insert(i, p)
        long += add
    return order, long


def build(units, zones, name, good=lambda ids: True, limit=5):
    """units: {id: (worth, [(x, y), ...])}. Returns [(ids, order of places)] of the length `name`, the best first."""
    (lo, hi), most = SIZES[name], MOST[name]
    spots = list(dict.fromkeys(p for _, l in units.values() for p in l))
    if not spots or not zones:
        return []
    at = {p: i for i, p in enumerate(spots)}
    far = [[hypot(a[0] - b[0], a[1] - b[1]) for b in spots] for a in spots]
    door = [min(hypot(z["x"] - p[0], z["y"] - p[1]) for z in zones) for p in spots]
    own = {t: [at[p] for p in l] for t, (_, l) in units.items()}
    alone = {t: put((), far, door, l) for t, l in own.items()}
    own = {t: l for t, l in own.items() if alone[t][1] <= hi and len(l) <= most}
    out = []
    rate = lambda t: units[t][0] / (3 + alone[t][1] / 10)
    for seed in sorted(own, key=lambda t: (-rate(t), t))[:SEEDS]:
        ids, (order, long) = [seed], alone[seed]
        while True:
            best = None
            for t in own:
                if t in ids or min(far[a][b] for a in own[t] for b in order) > max(hi - long, 0) / 2 + 1:
                    continue
                new, l = put(order, far, door, own[t])
                if l <= hi and len(new) <= most:
                    r = units[t][0] / (1 + max(l - long, 0))
                    if not best or r > best[0]:
                        best = r, t, new, l
            if not best:
                break
            ids.append(best[1])
            order, long = best[2:]
        if long > lo and good(ids):
            out.append((sum(units[t][0] for t in ids) / (3 + long / 10), ids, order))
    out.sort(key=lambda o: -o[0])
    keep = []
    for o in out:
        if not any(len(set(o[1]) & set(k[1])) > .6 * min(len(o[1]), len(k[1])) for k in keep):         # nearly the same one
            keep.append(o)
    return [(ids, [spots[i] for i in order]) for _, ids, order in keep[:limit]]
