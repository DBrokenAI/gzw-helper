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
    a.air = air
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
    a.change({"kind": "shared", "do": "add", "task": new}, agreed=True)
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


def third(a, tmp_path):
    """Someone joins when two of you are on the route already."""
    (tmp_path / "c").mkdir()
    c = app.Helper(state_path=tmp_path / "c" / "s.json")
    c.details.want = lambda ids: None
    c.team = Team(c.state, c.planner.g, spot(151, 140), [("one", 1)], a.air.link, quests=c.open_quests, zones=c.open_zones, trip=c.going)
    c.team.moved = c.moved
    c.state.see_tasks({t: "active" for t in list(a.open_quests())[3:9]})
    c.team.join(a.team.invite())
    c.team.stop.set()
    c.team.tell(), a.team.tell()
    c.view()
    return c


def answer(h, yes):
    o, = h.team.offers.values()
    h.offered(o["id"], yes)


def test_three_of_you_on_one_route(duo, tmp_path):
    a, b = duo
    joined(a, b)
    c = third(a, tmp_path)
    answer(c, True)
    a.team.tell_link(), b.team.tell_link()
    assert XY(a) == XY(b) == XY(c) and [len(h.team.along()) for h in (a, b, c)] == [2, 2, 2]
    for h in (c, b, a):
        r = shown(h)["route"]
        h.change({"kind": "shared", "do": "order", "stops": [[p["x"], p["y"]] for p in r[1:] + r[:1]]})
        assert XY(a) == XY(b) == XY(c)
    n, r = len(XY(a)), shown(c)["route"]
    c.change({"kind": "shared", "do": "skip", "x": r[0]["x"], "y": r[0]["y"]})
    assert XY(a) == XY(b) == XY(c) and len(XY(a)) == n - 1
    b.undo()
    assert XY(a) == XY(b) == XY(c) and len(XY(a)) == n
    c.team.leave()


def test_sent_again_reaches_who_declined_and_who_had_finished(duo, tmp_path):
    a, b = duo
    joined(a, b)
    c = third(a, tmp_path)
    answer(c, False)
    a.team.tell(), a.team.tell()
    assert not c.team.offers and a.team.heard() == {"yes": 1, "no": 1, "wait": 0}       # a no is a no
    a.send(shown(a))
    assert len(c.team.offers) == 1 and not b.team.offers and a.team.heard() == {"yes": 1, "no": 0, "wait": 1}
    answer(c, False)
    a.team.tell()
    assert not c.team.offers                                # asked once for each time it is sent
    a.send(shown(a))
    answer(c, True)
    a.team.tell_link()
    assert XY(a) == XY(b) == XY(c)
    c.trip_do("finish")
    a.team.tell()
    assert not c.team.offers
    r = shown(a)["route"]
    a.change({"kind": "shared", "do": "skip", "x": r[0]["x"], "y": r[0]["y"]})
    a.send(shown(a))
    answer(c, True)
    a.team.tell_link()
    assert XY(a) == XY(b) == XY(c) and len(XY(c)) == len(r) - 1         # the route as it is now
    a.team.tell(), b.team.tell(), c.team.tell()
    assert not (a.team.offers or b.team.offers or c.team.offers)
    c.team.leave()


# ---- adding something: everybody on the route is asked, most of you decide

def crew(tmp_path, n):
    air, l = Air(), []
    for c in "abc"[:n]:
        (tmp_path / c).mkdir()
        h = app.Helper(state_path=tmp_path / c / "s.json")
        h.details.want = lambda ids: None
        h.team = Team(h.state, h.planner.g, spot(150, 140), [("one", 1)], air.link, quests=h.open_quests, zones=h.open_zones, trip=h.going)
        h.team.moved, h.team.settle = h.moved, h.settle
        l.append(h)
    many = [t for t, v in l[0].guide["tasks"].items() if v["spots"] and v["region"] != "Hideout"]
    for h in l:
        h.state.see_tasks({t: "active" for t in many[:12]})
    l[0].team.start()
    for h in l[1:]:
        h.team.join(l[0].team.invite())
    for _ in range(2):
        for h in l:
            h.team.stop.set(), h.team.tell()
    for h in l:
        h.view()
    a = l[0]
    i = next(i for i, s in enumerate(a.plan["stops"]) if len(s["route"]) > 2)
    a.choose(i, a.plan["stops"][i]["region"], go=True)
    a.view()
    assert a.send(next(s for s in a.plan["stops"] if s.get("held")))
    for h in l[1:]:
        o, = h.team.offers.values()
        h.offered(o["id"], True)
    for h in l:
        h.team.tell_link(), shown(h)
    return l


@pytest.fixture
def three(tmp_path):
    l = crew(tmp_path, 3)
    yield l
    for h in l:
        h.team.leave()


@pytest.fixture
def two(tmp_path):
    l = crew(tmp_path, 2)
    yield l
    for h in l:
        h.team.leave()


def wish(h, loot=False, skip=()):
    have = {t for p in XY(h) for t in p[2]}
    return next(t for t in (h.planner.loots if loot else h.open_quests()) if t not in have and t not in skip and h.planner.places(t, h.state.d["shared"]["stops"], {}, None))


def on_it(h, t):
    return any(t in p[2] for p in XY(h))


def add(h, t):
    return h.change({"kind": "shared", "do": "add", "task": t})


@pytest.mark.parametrize("loot", [False, True])
def test_with_three_one_more_yes_is_enough_and_everyone_gets_it(three, loot):
    a, b, c = three
    t = wish(b, loot)
    assert add(b, t) == "asked" and not any(on_it(h, t) for h in three)
    q, = a.team.view()["asks"]
    assert (q["task"], q["who"], q["yes"], q["of"], q["vote"]) == (t, b.team.me, 1, 3, None) and t in a.view()["tasks"]
    c.team.vote(q["id"], False)
    assert not any(on_it(h, t) for h in three)
    a.team.vote(q["id"], True)
    assert all(on_it(h, t) for h in three) and XY(a) == XY(b) == XY(c)
    assert not any(h.team.view()["asks"] for h in three) and b.team.verdict["ok"]
    assert a.news["what"][0]["do"] == "add" and a.news["who"] == b.team.me


def test_two_say_no_and_it_stays_off(three):
    a, b, c = three
    t = wish(a)
    add(a, t)
    q, = b.team.view()["asks"]
    b.team.vote(q["id"], False), c.team.vote(q["id"], False)
    assert not any(on_it(h, t) or h.team.view()["asks"] for h in three) and not a.team.verdict["ok"]


def test_with_two_the_other_one_has_to_agree(two):
    a, b = two
    t = wish(a)
    add(a, t)
    assert not on_it(a, t)
    b.team.vote(b.team.view()["asks"][0]["id"], True)
    assert on_it(a, t) and XY(a) == XY(b)


def test_nobody_answers_and_it_lapses(two):
    a, b = two
    t = wish(a)
    add(a, t)
    a.team.asks[0]["at"] -= 200
    a.settle()
    assert not on_it(a, t) and a.team.verdict["late"] and not b.team.view()["asks"]


def test_both_ask_for_the_same_thing_and_that_is_a_yes(two):
    a, b = two
    t = wish(a)
    add(a, t), add(b, t)
    assert on_it(a, t) and XY(a) == XY(b) and sum(t in p[2] for p in XY(a)) <= len(a.planner.places(t, a.state.d["shared"]["stops"], {}, None))


def test_two_questions_at_once_both_get_on(three):
    a, b, c = three
    t = wish(a)
    u = wish(a, skip=[t])
    add(a, t), add(b, u)
    for q in c.team.view()["asks"]:
        c.team.vote(q["id"], True)
    assert all(on_it(h, x) for h in three for x in (t, u)) and XY(a) == XY(b) == XY(c)


def test_you_can_take_it_back_and_old_helpers_do_not_hold_you_up(two):
    a, b = two
    t = wish(a)
    add(a, t)
    a.team.vote(a.team.asks[0]["id"], None)
    assert not b.team.view()["asks"] and not a.team.asks
    a.team.mates[b.team.me]["b"] = None                 # a teammate whose version cannot answer
    assert add(a, t) != "asked" and on_it(a, t) and XY(a) == XY(b)


def test_a_strange_ballot_is_refused(two):
    a, _ = two
    for bad in ([[["x", "y", "z", 0, []]], []], [[], [["../x", 1]]], [[]], 5):
        with pytest.raises((ValueError, TypeError)):
            Team._check_ballot(bad, a.planner.g)


def test_loot_on_a_trip_of_your_own(duo):
    a, _ = duo
    s = next(s for s in a.plan["stops"] if s.get("held"))
    t = next(t for t in a.planner.loots if a.planner.places(t, s["route"], {}, None))
    a.change({"kind": "held", "do": "add", "task": t})
    assert on_it(a, t) and any(t in p["tasks"] for p in shown(a)["route"])
