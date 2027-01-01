"""The shortest walk that still does the steps of every quest in their order."""
import random
import time
from itertools import permutations
from math import hypot

import pytest

from gzwhelper import app, planner
from test_route import G

KAPTEI = "like-a-boss-kapteis-glock-17"
far = lambda a, b: hypot(a["x"] - b["x"], a["y"] - b["y"])


def points(rnd, n):
    out = [{"x": rnd.uniform(130, 150), "y": rnd.uniform(130, 150), "steps": {}, "after": {}} for _ in range(n)]
    for quest, group in (("a", out[:3]), ("b", out[3:5])):          # two quests with steps in order, the rest is free
        for k, p in enumerate(group, 1):
            p["steps"][quest], p["after"][quest] = [k], list(range(1, k))
    return out


def test_it_is_really_the_shortest():
    rnd = random.Random(4)
    for n in (1, 2, 4, 6, 7):
        p, (start, *exits) = points(rnd, n), points(rnd, 4)
        order, length = planner.ways(p, exits)(start)
        walk = lambda o: far(start, o[0]) + sum(map(far, o, o[1:])) + min(far(o[-1], z) for z in exits)
        assert not planner.early(order) and abs(walk(order) - length) < 1e-6
        assert abs(length - min(walk(o) for o in permutations(p) if not planner.early(o))) < 1e-6


def test_ten_stops_are_quick_and_more_still_work():
    p = points(random.Random(1), 10)
    t = time.time()
    planner.ways(p, p[:2])(p[0])
    assert time.time() - t < 1.5 and planner.ways(p + p[:1], p[:2]) is None


@pytest.fixture
def helper(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    if not h.details.load(KAPTEI):
        pytest.skip("needs the quest details")
    h.state.see_tasks({KAPTEI: "active"})
    return h


def test_you_land_where_the_quest_starts(helper):
    trip = next(s for s in helper.view()["plan"]["stops"] if KAPTEI in s["tasks"])
    first = trip["route"][0]
    assert (round(first["x"]), round(first["y"])) == (134, 132)                       # the rice depot comes first
    assert far(trip["lz"], first) <= min(far(z, first) for z in helper.planner.usable()) + .1


def test_your_trip_is_kept_and_the_shorter_way_offered(helper):
    trip = next(s for s in helper.view()["plan"]["stops"] if KAPTEI in s["tasks"])
    good, held = trip["lz"]["name"], helper.state.d["trip"]
    held["lz"], helper.plan_key = "Echo 4", None                                       # as an older version picked it
    trip = helper.view()["plan"]["stops"][0]
    assert trip["held"] and trip["lz"]["name"] == "Echo 4" and trip["shorter"]["lz"] == good and trip["shorter"]["save"] > 4
    helper.change({"kind": "held", "do": "best"})
    trip = helper.view()["plan"]["stops"][0]
    assert trip["held"] and trip["lz"]["name"] == good and "shorter" not in trip
    helper.undo()
    assert helper.view()["plan"]["stops"][0]["lz"]["name"] == "Echo 4"


def test_what_you_chose_yourself_is_not_questioned(helper):
    helper.view()
    helper.change({"kind": "held", "do": "lz", "name": "Echo 4"})
    trip = helper.view()["plan"]["stops"][0]
    assert trip["lz"]["name"] == "Echo 4" and "shorter" not in trip


def test_a_long_walk_becomes_a_flight_from_the_closest_landing_zone():
    """On 2026-12-31 the next stop was 1.8 km away, with landing zones close to both ends."""
    p = planner.Planner(G)
    z = {k["name"]: k for k in p.lz}
    a, b = max(((a, b) for a in p.lz for b in p.lz), key=lambda c: 15 < far(*c) < 25)
    me = {"x": a["x"] + .6, "y": a["y"]}
    stop = lambda d, **k: {"x": b["x"] + d, "y": b["y"], "been": False, "tasks": ["t"]} | k
    trip = lambda *r, **k: {"over": False, "walk": True, "leave": None, "back": None, "lz": b, "route": list(r)} | k
    t = p.fly(trip(stop(.5), stop(1.5)), me, base=[0, 0])
    hop = t["route"][0]["hop"]
    assert far(me, hop["from"]) == min(far(me, k) for k in p.lz) and hop["cells"] + planner.HOP <= hop["straight"]
    assert "hop" not in t["route"][1]                           # round the corner you just walk
    for k in range(1, 10):                                      # on the way to it the advice does not flip
        step = {"x": me["x"] + (hop["from"]["x"] - me["x"]) * k / 9, "y": me["y"] + (hop["from"]["y"] - me["y"]) * k / 9}
        now = p.fly(trip(stop(.5)), step, base=[0, 0])["route"][0]["hop"]
        assert (now["from"]["name"], now["to"]["name"]) == (hop["from"]["name"], hop["to"]["name"])
    there = {"x": hop["to"]["x"], "y": hop["to"]["y"]}
    assert "hop" not in p.fly(trip(stop(.5)), there, base=[0, 0])["route"][0]          # landed
    offer = lambda save: p.fly(trip(stop(.5), shorter={"now": 30, "save": save}), me, base=[0, 0]).get("shorter")
    gain = hop["straight"] - hop["cells"]
    assert not offer(gain + 1) and abs(offer(gain + 9)["save"] - 9) < .11             # a flight did that already
    # a trip that starts with a flight: out of the closest one too, but not at base camp or in a finished trip
    t = p.fly(trip(stop(.5), walk=False), me, base=[0, 0])
    assert t["leave"]["name"] == hop["from"]["name"] and t["leave"]["near"]
    assert "hop" not in p.fly(trip(stop(.5), walk=False, lz=a), None)["route"][0]      # no second helicopter right after landing
    assert not p.fly(trip(stop(.5), walk=False), me, base=[me["x"], me["y"]])["leave"]
    assert not p.fly(trip(stop(.5), walk=False, over=True), me, base=[0, 0])["leave"]
    # a landing zone at an enemy outpost is not for waiting
    foe = {"Cobra": {"x": hop["from"]["x"], "y": hop["from"]["y"], "owner": "enemy"}}
    other = p.fly(trip(stop(.5)), me, foe, [0, 0])["route"][0].get("hop")
    assert not other or other["from"]["name"] != hop["from"]["name"]


def test_flying_between_stops_never_changes_the_route(helper):
    helper.state.d["places"]["base"] = [133.9, 170.1]
    helper.view()
    helper.plan_key = None
    trip = lambda: next(s for s in helper.view()["plan"]["stops"] if s.get("held"))
    was = trip()
    away = min((z for z in helper.planner.lz if min(far(z, p) for p in [was["lz"], *was["route"]]) > 12), key=lambda z: far(z, was["lz"]))
    helper.state.d["left"] = 0
    helper.state.see_position((away["x"], away["y"]))
    helper.plan_key = None
    now = trip()
    assert [(p["x"], p["y"]) for p in now["route"]] == [(p["x"], p["y"]) for p in was["route"]]
    assert (now["lz"]["name"], now["out"]["name"]) == (was["lz"]["name"], was["out"]["name"])
    assert now["leave"]["name"] == away["name"] and now["leave"]["near"]


def test_out_on_a_trip_it_never_sends_you_back_to_its_first_landing_zone():
    """On 2026-12-31 the next stop was 940 m north. The advice: fly south first, then walk 1.9 km."""
    p = planner.Planner(G)
    z = {k["name"]: k for k in p.lz}
    for k in p.lz:
        k["state"] = "open" if k["name"] in ("Delta 4", "Echo 1", "Echo 4") else "locked"
    me, base = {"x": 131.99, "y": 144.29}, [133.9, 170.1]
    stop = lambda x, y, been=False: {"x": x, "y": y, "been": been, "tasks": ["t"], "cells": 19.5, "way": "north"}
    trip = lambda *r, **k: {"over": False, "walk": False, "leave": None, "back": None, "lz": z["Delta 4"], "route": list(r)} | k
    left = [stop(130.34, 153.23), stop(131.88, 156.54), stop(127.75, 154.5)]
    for done in ([stop(131.77, 143.75, True)], []):             # also before the first stop: it saves no walking
        t = p.fly(trip(*map(dict, left), *done, shorter={"save": 9, "now": 30}), me, base=base)
        assert t["walk"] and not t["leave"] and "shorter" not in t and not any(s.get("hop") for s in t["route"][:1])
        assert (t["route"][0]["cells"], t["route"][0]["way"]) == (9.1, "north")
        assert [(s["x"], s["y"]) for s in t["route"]] == [(s["x"], s["y"]) for s in left + done]
    # far away it is still a flight, from the closest landing zone to the one closest to the stop
    t = p.fly(trip(*map(dict, left), stop(137, 147, True)), {"x": 135.5, "y": 133}, base=base)
    assert (t["route"][0]["hop"]["from"]["name"], t["route"][0]["hop"]["to"]["name"]) == ("Delta 4", "Echo 4")
    # at base camp, or with an outpost to take first, the trip starts as planned
    assert not p.fly(trip(*map(dict, left)), {"x": base[0], "y": base[1]}, base=base)["walk"]
    assert not p.fly(trip(*map(dict, left), back={"take": True, "x": 130, "y": 150}), me, base=base)["walk"]
