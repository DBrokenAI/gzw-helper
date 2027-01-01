"""The trip you are on and the one your teammate is on, in one walk."""
import time
from math import hypot
from pathlib import Path

import pytest

from gzwhelper import share
from gzwhelper.planner import Planner, early
from gzwhelper.team import Team
from gzwhelper.state import State
from tests.test_team import G, Air, spot

ON = lambda *t: dict.fromkeys(t, "active")


def trip(p, tasks, pos=None):
    return next(s for s in p.plan(tasks, pos, {})["stops"] if not s["over"])


def routes(p, a, b):
    """Your trip, and theirs the way it comes in over the team link."""
    return trip(p, a), share.unpack(share.pack(trip(p, b)), G)


def pairs(p):
    """Pairs of quests, each with a trip of its own."""
    ids = [t for t, v in G["tasks"].items() if v["region"] != "Hideout" and any(g["kind"] == "goal" for g in p._goals(t, None, None))]
    return list(zip(ids[::9], ids[4::9]))[:25]


def test_every_stop_of_both_is_on_it_once_and_you_see_whose_it_is():
    p, n = Planner(G), 0
    for a, b in pairs(p):
        mine, other = routes(p, ON(a), ON(b))
        one = p.join(mine, [other], ON(a), [ON(b)])
        if not one:
            continue
        n += 1
        for q in [*mine["route"], *other["stops"]]:
            for t in q["tasks"]:
                assert any(t in s["tasks"] and hypot(s["x"] - q["x"], s["y"] - q["y"]) < .9 for s in one["route"]), (a, b, t)
        assert one["whose"][a] == "you" and one["whose"][b] == "mate" and one["theirs"] == [b] and one["tasks"] == [a]
        spots = [(s["x"], s["y"]) for s in one["route"]]
        assert len(set(spots)) == len(spots)
    assert n >= 15


def test_it_is_never_longer_than_one_route_after_the_other():
    p = Planner(G)
    walk = lambda l, out: sum(hypot(a["x"] - b["x"], a["y"] - b["y"]) for a, b in zip(l, [*l[1:], out]))
    for a, b in pairs(p):
        mine, other = routes(p, ON(a), ON(b))
        one = p.join(mine, [other], ON(a), [ON(b)])
        if one:
            out = next(z for z in p.lz if z["name"] == other["out"])
            assert walk([one["lz"], *one["route"]], one["out"]) <= walk([mine["lz"], *mine["route"], *other["stops"]], out) + .1, (a, b)


def test_a_quest_you_are_both_on_counts_for_both():
    p = Planner(G)
    a, b = next((a, b) for a, b in pairs(p) if p.join(*(lambda m, o: (m, [o]))(*routes(p, ON(a), ON(b))), ON(a), [ON(b)]))
    mine, other = routes(p, ON(a), ON(a, b))
    one = p.join(mine, [other], ON(a), [ON(a, b)])
    if one:
        assert one["whose"][a] == "both" and a in one["both"]


def test_on_a_joined_trip_your_own_quests_stay_yours(tmp_path):
    p, air = Planner(G), Air()
    a_id, b_id, one = next((a, b, one) for a, b in pairs(p) if (one := p.join(*(lambda m, o: (m, [o]))(*routes(p, ON(a), ON(b))), ON(a), [ON(b)])))
    a = Team(State(tmp_path / "a.json"), G, spot(150, 140), [("one", 1)], air.link)
    b = Team(State(tmp_path / "b.json"), G, spot(151, 141), [("one", 1)], air.link)
    a.start(), b.join(a.invite())
    a.stop.set(), b.stop.set()
    b.tell({"q": [[b_id], []], "t": share.pack(one)})          # they accepted it: now it is their trip as well
    assert list(a.whose()) == [b_id] and a.trips()
    mine = trip(p, ON(a_id))
    assert p.join(mine, list(a.trips().values()), ON(a_id), a.each()) is None       # all of yours is on theirs already
    a.leave(), b.leave()


def test_the_same_route_twice_is_no_new_one():
    p = Planner(G)
    a = pairs(p)[0][0]
    mine, other = routes(p, ON(a), ON(a))
    assert p.join(mine, [other], ON(a), [ON(a)]) is None


def test_it_is_quick_with_two_long_routes():
    p = Planner(G)
    ids = [t for t, v in G["tasks"].items() if v["region"] != "Hideout"]
    mine, other = routes(p, ON(*ids[:40]), ON(*ids[40:80]))
    t = time.perf_counter()
    p.join(mine, [other], ON(*ids[:40]), [ON(*ids[40:80])])
    assert time.perf_counter() - t < 1.5


def test_the_trip_you_are_on_reaches_your_teammate_and_goes_when_you_drop_it(tmp_path):
    p, air, on = Planner(G), Air(), {}
    a_id, b_id = pairs(p)[0]
    on["t"] = share.pack(trip(p, ON(a_id)))
    a = Team(State(tmp_path / "a.json"), G, spot(150, 140), [("one", 1)], air.link, quests=lambda: ON(a_id), trip=lambda: on["t"])
    b = Team(State(tmp_path / "b.json"), G, spot(151, 141), [("one", 1)], air.link)
    a.start(), b.join(a.invite())

    def soon(f):
        end = time.time() + 8
        while time.time() < end and not f():
            time.sleep(.05)
        return f()
    assert soon(lambda: b.trips()) and next(iter(b.trips().values())) == share.unpack(on["t"], G)
    assert list(b.whose()) == [a_id] and b.whose()[a_id] == list(b.trips())
    on["t"] = None
    assert soon(lambda: not b.trips())
    a.leave(), b.leave()


@pytest.mark.parametrize("bad", ["GZW1.nonsense", 7, ["x"], "", {"a": 1}])
def test_a_broken_trip_is_left_out(tmp_path, bad):
    air = Air()
    a = Team(State(tmp_path / "a.json"), G, spot(150, 140), [("one", 1)], air.link)
    b = Team(State(tmp_path / "b.json"), G, spot(151, 141), [("one", 1)], air.link)
    a.start(), b.join(a.invite())
    a.stop.set(), b.stop.set()
    a.tell({"q": [[], []], "t": bad})
    assert b.trips() == {} and len(b.view()["mates"]) == 1
    a.leave(), b.leave()
