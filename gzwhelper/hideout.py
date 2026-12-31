"""Works out the cheapest set of station upgrades for a hideout quest."""
from itertools import product


def total(levels):
    out = {}
    for lv in levels:
        for k, n in lv["gives"].items():
            out[k] = out.get(k, 0) + n
    return out


def works(chosen, needs):
    """Do these levels meet the quest and each other? Power is shared out,
    everything else only has to be there."""
    got, power = total(chosen), 0
    for lv in chosen:
        for k, n in lv["asks"].items():
            if k == "Power":
                power += n
            elif got.get(k, 0) < n:
                return False
    return got.get("Power", 0) >= power and all(got.get(k, 0) >= n for k, n in needs.items())


def cheapest(stations, room, needs, built, have):
    """[(station, level)] to build, in an order that works, or None."""
    pool = [s for s in stations if s["room"] == room or any("Power" in l["gives"] for l in s["levels"])]
    useful, grew = set(needs), True
    while grew:             # stations that only serve something else are left out
        more = {a for s in pool for l in s["levels"] if useful & set(l["gives"]) for a in l["asks"]} - useful
        useful |= more
        grew = bool(more)
    pool = [s for s in pool if any(useful & set(l["gives"]) for l in s["levels"])]
    options = []
    for s in pool:
        at = built.get(s["id"], 0)
        now = [l for l in s["levels"] if l["level"] <= at]
        ladder = [(now, [])]
        for l in s["levels"]:
            if l["level"] > at:
                ladder.append(([l], ladder[-1][1] + [(s, l)]))
        options.append(ladder)
    best = None
    for pick in product(*options):
        cost = {}
        for _, new in pick:
            for _, l in new:
                for i, n in l["cost"]:
                    cost[i] = cost.get(i, 0) + n
        price = (sum(max(0, n - have.get(i, 0)) for i, n in cost.items()), sum(cost.values()))
        if (best is None or price < best[0]) and works([l for keep, _ in pick for l in keep[-1:]], needs):
            best = price, [x for _, new in pick for x in new]
    if not best:
        return None
    order, left, done = [], best[1], {s["id"]: s["levels"][built[s["id"]] - 1] for s in pool if built.get(s["id"])}
    while left:             # power first, then whatever is already possible
        ready = [x for x in left if works(list({**done, x[0]["id"]: x[1]}.values()), {})] or left
        step = next((x for x in ready if "Power" in x[1]["gives"]), ready[0])
        left.remove(step)
        done[step[0]["id"]] = step[1]
        order.append(step)
    return order
