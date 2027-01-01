"""The shortest walk that still does the steps of every quest in their order."""
import random
import time
from itertools import permutations
from math import hypot

import pytest

from gzwhelper import app, planner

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
