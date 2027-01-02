"""One route for the whole team: once it is accepted, a change by one of you reaches the other."""
import json

import pytest

from gzwhelper import app
from gzwhelper.team import Team
from test_team import Air, spot

XY = lambda h: [(round(p["x"], 2), round(p["y"], 2), sorted(p["tasks"])) for p in h.state.d["shared"]["stops"]]


def shown(h):
    h.plan_key = None
    h.view()
    return next(s for s in h.plan["stops"] if s.get("shared"))


@pytest.fixture
def duo(tmp_path):
    air, out = Air(), []
    for n in "ab":
        (tmp_path / n).mkdir()
        h = app.Helper(state_path=tmp_path / n / "s.json")
        h.details.want = lambda ids: None
        h.team = Team(h.state, h.planner.g, spot(150, 140), [("one", 1)], air.link, quests=h.open_quests, zones=h.open_zones, trip=h.going)
        h.team.moved = h.moved
        out.append(h)
    a, b = out
    many = [t for t, v in a.guide["tasks"].items() if v["spots"] and v["region"] != "Hideout"]
    a.state.see_tasks({t: "active" for t in many[:12]})
    b.state.see_tasks({t: "active" for t in many[6:16]})
    a.team.start(), b.team.join(a.team.invite())
    a.team.stop.set(), b.team.stop.set()
    a.team.tell(), b.team.tell()
    a.view(), b.view()
    i = next(i for i, s in enumerate(a.plan["stops"]) if len(s["route"]) > 2)
    a.choose(i, a.plan["stops"][i]["region"], go=True)
    a.view()
    yield a, b
    a.team.leave(), b.team.leave()


def joined(a, b):
    before = [(p["x"], p["y"]) for p in next(s for s in a.plan["stops"] if s.get("held"))["route"]]
    assert a.send(next(s for s in a.plan["stops"] if s.get("held")))
    assert [(p["x"], p["y"]) for p in shown(a)["route"]] == before          # sharing changes nothing for you
    assert not b.state.d.get("shared")                                       # and nothing for them until they say yes
    o, = b.team.offers.values()
    b.offered(o["id"], True)
    a.team.tell_link()
    assert XY(a) == XY(b) and not b.news["at"]
    assert a.team.along() == [b.team.me] and b.team.along() == [a.team.me]


def test_every_change_goes_both_ways(duo):
    a, b = duo
    joined(a, b)
    for me, other in ((a, b), (b, a)):
        r = shown(me)["route"]
        me.change({"kind": "shared", "do": "order", "stops": [[p["x"], p["y"]] for p in r[::-1]]})
        assert XY(a) == XY(b) and [w["do"] for w in other.news["what"]] == ["order"] and other.news["who"] == me.team.me
        r = shown(me)["route"]
        me.change({"kind": "shared", "do": "skip", "x": r[1]["x"], "y": r[1]["y"]})
        assert XY(a) == XY(b) and len(XY(a)) == len(r) - 1 and other.news["what"][0]["do"] == "skip" and other.news["what"][0]["names"]
        shown(other)
        other.change({"kind": "shared", "do": "back", "x": r[1]["x"], "y": r[1]["y"]})      # the other can bring it back
        assert XY(a) == XY(b) and len(XY(a)) == len(r) and me.news["what"][0]["do"] == "add"
    have = {t for p in XY(a) for t in p[2]}
    shown(a)
    new = next(t for t in a.open_quests() if t not in have and a.planner.places(t, a.state.d["shared"]["stops"], {}, None))
    a.change({"kind": "shared", "do": "add", "task": new})
    assert XY(a) == XY(b) and any(new in p[2] for p in XY(b)) and a.guide["tasks"][new]["name"] in b.news["what"][0]["names"]
    z = next(z["name"] for z in a.planner.usable() if z["name"] != a.state.d["shared"]["out"])
    shown(a)
    a.change({"kind": "shared", "do": "out", "name": z})
    assert b.state.d["shared"]["out"] == z and shown(b)["out"]["name"] == z


def test_undo_takes_it_back_for_both(duo):
    a, b = duo
    joined(a, b)
    was = XY(a)
    r = shown(a)["route"]
    a.change({"kind": "shared", "do": "skip", "x": r[0]["x"], "y": r[0]["y"]})
    assert XY(b) != was
    b.undo()                    # the one who got the change does not want it
    assert XY(a) == XY(b) == was


def test_what_you_did_stays_done_and_what_they_did_does_not_come_back(duo):
    a, b = duo
    joined(a, b)
    r = shown(b)["route"]
    k = f"{r[0]['x']:.2f},{r[0]['y']:.2f}"
    b.state.d["been"][k] = 9e9
    a.change({"kind": "shared", "do": "skip", "x": r[0]["x"], "y": r[0]["y"]})
    a.change({"kind": "shared", "do": "order", "stops": [[p["x"], p["y"]] for p in shown(a)["route"][::-1]]})
    assert len(XY(b)) == len(r) and [p["been"] for p in shown(b)["route"]].count(True) == 1 and k in b.state.d["been"]
    b.change({"kind": "shared", "do": "order", "stops": [[p["x"], p["y"]] for p in shown(b)["route"] if not p["been"]][::-1]})
    assert len(XY(a)) == len(r) - 1                         # skipped by you, done by them: not on yours again


def test_a_lost_message_a_restart_and_two_changes_at_once_end_the_same(duo):
    a, b = duo
    joined(a, b)
    links = a.team.links, b.team.links
    a.team.links = b.team.links = []                        # nothing gets through
    r = shown(a)["route"]
    a.change({"kind": "shared", "do": "skip", "x": r[0]["x"], "y": r[0]["y"]})
    b.change({"kind": "shared", "do": "order", "stops": [[p["x"], p["y"]] for p in shown(b)["route"][::-1]]})
    assert XY(a) != XY(b)
    a.team.links, b.team.links = links
    for _ in range(2):
        a.team.tell_link(), b.team.tell_link()
    assert XY(a) == XY(b)
    assert json.loads(a.state.path.read_text("utf8"))["link"]["id"] == b.state.d["link"]["id"]      # still together after a restart


def test_finishing_or_another_trip_is_only_yours(duo):
    a, b = duo
    joined(a, b)
    was = XY(b)
    a.trip_do("finish")
    a.team.tell_link()
    assert XY(b) == was and not a.state.d["shared"] and not a.state.d["link"]
    r = shown(b)["route"]
    b.change({"kind": "shared", "do": "skip", "x": r[0]["x"], "y": r[0]["y"]})
    assert not a.state.d["shared"]


@pytest.mark.parametrize("u", [1, [], ["x", 1, "y", "z", []], ["ID", 9, "f" * 12, "junk", []], ["ID", -1, "f" * 12, "GZW1.abcdefgh", []], ["ID", 9, "f" * 12, "GZW1.abcdefgh", [[]]]])
def test_junk_changes_nothing(duo, u):
    a, b = duo
    joined(a, b)
    was = XY(b)
    a.team.tell({"r": None, "u": [b.state.d["link"]["id"] if x == "ID" else x for x in u] if isinstance(u, list) else u})
    assert XY(b) == was and not b.news["at"]


def test_after_leaving_the_team_your_route_still_works(duo):
    a, b = duo
    joined(a, b)
    a.team.leave()
    a.team = Team(a.state, a.planner.g, spot(150, 140), [], None)           # and after a restart
    r, was = shown(a)["route"], XY(b)
    a.change({"kind": "shared", "do": "skip", "x": r[0]["x"], "y": r[0]["y"]})
    assert len(XY(a)) == len(r) - 1 and XY(b) == was
