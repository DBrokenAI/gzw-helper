"""One sum for the whole squad: what one of you knows puts the others right, and nothing is counted twice."""
import json
import secrets
import time
from math import cos, hypot, radians, sin

import numpy as np
import pytest

from gzwhelper import app
from gzwhelper.joint import CELL, Squad
from gzwhelper.team import Team
from gzwhelper.track import Tracker
from tests.test_team import Air

AT = lambda x, y, off=10, lost=False: {"x": x, "y": y, "off": off, "lost": lost}
far = lambda a, x, y: hypot(a["x"] - x, a["y"] - y) * CELL


def squad(*places):
    s = Squad()
    for i, p in zip("abc", places):
        s.moved(i, [1, 0.0, 0.0, 0.0], p)
    return s


def test_a_sure_place_helps_everyone_who_was_seen_together():
    s = squad(AT(150, 140), AT(150.5, 140))
    for i in "ab":                          # both walk 300 m north, and get unsure
        s.moved(i, [1, 0.0, 300.0, 0.0], AT(0, 0))
    was = s.at("b")["off"]
    s.looks("a", [(round(.5 * CELL), 90.0, 1.5)], 10.0)
    assert s.at("b")["off"] > .6 * was              # seeing each other tells neither of you where you are
    s.fix("a", 150.2, 143.3, 6, (0.0, 300.0))           # a's map: 20 m east, 22 m on
    b = s.at("b")
    assert b["off"] < .5 * was and far(b, 150.7, 143.3) < 12


def test_looking_at_each_other_for_long_makes_nobody_sure():
    s = squad(AT(150, 140, 60), AT(151, 140, 60))
    was = s.at("a")["off"]
    for k in range(200):
        s.looks("ab"[k % 2], [(round(CELL), 90.0 + 180 * (k % 2), 1.5)], float(k))
    assert s.at("a")["off"] > .6 * was


def test_news_that_comes_late_counts_from_where_it_was_made():
    s = squad(AT(150, 140, 50))
    s.moved("a", [1, 0.0, 40.0, 0.0], AT(0, 0))
    s.fix("a", 150.0, 140.0, 6, (0.0, 0.0))             # looked at the map 40 m ago
    assert far(s.at("a"), 150, 140 + 40 / CELL) < 4


def test_dying_or_flying_starts_over():
    s = squad(AT(150, 140), AT(150.5, 140))
    s.looks("a", [(49, 90.0, 1.5)], 1.0)
    s.fix("a", 134.0, 170.0, 6, (0.0, 0.0))             # back at the base
    assert far(s.at("a"), 134, 170) < 1 and far(s.at("b"), 150.5, 140) < 15
    s.moved("b", None, AT(150, 140))
    assert s.at("b") is None
    s.moved("b", [2, 0.0, 0.0, 0.0], AT(170, 120, 30))
    assert far(s.at("b"), 170, 120) < 1


def test_unseen_for_a_while_is_unsure():
    s = squad(AT(150, 140))
    s.moved("a", [1, 0.0, 0.0, 30.0], AT(0, 0))
    assert s.at("a")["off"] > 60


def test_walk_matches_the_tracker():
    t, now = Tracker(), time.time()
    t.fix(150, 140, now)
    s, g = Squad(), t.live()
    s.moved("a", g["odo"], g)
    for k in range(1, 200):
        t.step(now + k * .1, 30.0, (0, 20, .9, 12))
    s.moved("a", t.live()["odo"], t.live())
    g = t.live()
    assert g["walked"] > 60 and far(s.at("a"), g["x"], g["y"]) < 2


@pytest.fixture
def duo(tmp_path):
    air, out = Air(), []
    for n in "ab":
        (tmp_path / n).mkdir()
        h = app.Helper(state_path=tmp_path / n / "s.json")
        h.state.d["position"], t = {"x": 150, "y": 140, "at": time.time()}, h.watcher.track
        t.fix(150.0 if n == "a" else 150.5, 140.0, time.time() - 30)
        h.team = Team(h.state, h.planner.g, t.live, [("one", 1)], air.link)
        h.team.news, h.team.adopt, h.watcher.looks, h.team.told = h.walked, t.adopt, h.team.looks, h.told
        h.watcher.mates, h.watcher.sighted = h.team.places, h.team.sighted
        out.append(h)
    out[0].team.start(), out[1].team.join(out[0].team.invite())
    for h in out:
        h.team.stop.set()
    yield out
    for h in out:
        h.team.leave()


def talk(*l, n=3):
    for _ in range(n):
        for h in l:
            h.team.together(h.watcher.track.live(), time.time())
            h.team.tell()


def walk(h, metres):
    """Their steps say so, in the direction north."""
    t = h.watcher.track
    with t.lock:
        from gzwhelper import learn
        per = learn.went(t.how, {"12": [0, 1, 0, 1, 1]})[1]
        t._add(12, metres / per, 0, 0)


def test_your_map_puts_your_teammate_right_on_their_own_screen(duo):
    a, b = duo
    talk(a, b)
    assert a.team.joint() and b.team.joint()
    for h in duo:
        walk(h, 300)
    talk(a, b)
    was = b.watcher.track.live()
    a.team.marks([(150.9, 143.0)], time.time())                     # really 40 m more to the east
    talk(a, b)
    g = b.watcher.track.live()
    assert far(g, 150.9, 143.0) < 12 and g["off"] < was["off"] / 2
    (m,) = a.team.view()["mates"]
    assert far(m, 150.9, 143.0) < 12


def test_with_an_older_helper_in_the_team_it_works_as_before(duo, monkeypatch):
    a, b = duo
    talk(a, b)
    (m,) = a.team.mates.values()
    m["o"] = 0                                      # never said how they walk
    assert not a.team.joint() and a.team.looks([(49, 90.0, 1.5)], time.time()) is None
    a.team.marks([(150.9, 140.0)], time.time())
    assert a.team.view()["mates"][0]["x"] == 150.9


def test_junk_about_walking_does_nothing(duo):
    a, b = duo
    talk(a, b)
    was, me = json.dumps([a.team.squad.at(i) for i in a.team.squad.ids]), b.team
    for bad in ({"o": [1, "x", 0, 0]}, {"o": [1, float("nan"), 0, 0]}, {"o": {"a": 1}}, {"j": [[1, "f", 1, 0, 0, 1e9, 2, 3]]}, {"j": [[1, "zz", 1, 0, 0]]}, {"j": [[1, "m", 1, 0, 0, [["a", 2]]]]}, {"j": 7}):
        me.last += 1
        g = me.place()
        d = {"i": me.me, "n": me.last, "p": {"v": [0, 0], "x": g["x"], "y": g["y"], "h": None, "off": 5, "lost": False, "age": 1}, "o": g["odo"]} | bad
        nonce = secrets.token_bytes(12)
        a.team.receive(nonce + me.box.encrypt(nonce, json.dumps(d).encode(), me.topic.encode()))
    assert json.dumps([a.team.squad.at(i) for i in a.team.squad.ids]) == was


def test_the_same_news_counts_once(duo):
    a, b = duo
    talk(a, b)
    walk(b, 200)
    talk(a, b)
    b.team._send(["f", *b.watcher.track.odo[:3], 150.5, 142.0, 6])
    b.team.tell()
    one = a.team.squad.at(b.team.me)
    b.team.tell(), b.team.tell()
    assert a.team.squad.at(b.team.me) == one


def test_a_teammate_without_a_place_gets_one_from_your_compass(duo):
    a, b = duo
    with b.watcher.track.lock:
        b.watcher.track.fixed = None
    talk(a, b)
    assert b.watcher.track.live() is None
    a.team.looks([(195, 30.0, 2.0)], time.time())
    g = b.watcher.track.live()
    assert far(g, 150 + 195 * sin(radians(30)) / CELL, 140 + 195 * cos(radians(30)) / CELL) < 3 and g["off"] < 60


def three(off=60):
    from gzwhelper.joint import Squad
    s = Squad()
    for i in "abc":
        s.moved(i, (1, 0.0, 0.0, 0.0), {"x": 150.0, "y": 140.0, "off": off, "lost": False})
    return s


def test_two_compasses_together_tell_who_is_who():
    s = three()
    assert s.looks("b", [(18, 180.0, 2.0)], 100.0) in ({}, {"a": 0}, {"c": 0})         # somebody 18 m south of b
    got = s.looks("a", [(18, 0.0, 2.0), (30, 90.0, 2.0)], 100.5, total=2)               # a sees one 18 m north: that is b, so the other one is c
    assert got == {"b": 0, "c": 1}
    for i, east, north in (("b", 0, 18), ("c", 30, 0)):
        x, y, off = s.apart("a", i)
        assert abs(x - east) < 6 and abs(y - north) < 6 and off < 15


def test_an_old_look_or_one_that_fits_two_names_nobody():
    s = three()
    s.heard["b"] = 100.0, [(18, 180.0, 2.0)]
    assert s._echo("a", [(18, 0.0, 2.0)], ["b", "c"], 110.0) == {}
    s.heard["c"] = 100.0, [(18, 180.0, 2.0)]
    assert s._echo("a", [(18, 0.0, 2.0)], ["b", "c"], 100.2) == {}


def test_both_close_by_are_used_before_the_names_are_known_but_not_far_apart_ones():
    s = three()
    assert set(s.looks("a", [(5, 10.0, 2.0), (18, 200.0, 2.0)], 100.0, total=2)) == {"b", "c"}
    assert sorted(round(hypot(*s.apart("a", i)[:2]) / 6) for i in "bc") == [1, 3]
    s = three()
    assert s.looks("a", [(5, 10.0, 2.0), (18, 200.0, 2.0)], 100.0, total=3) == {}              # a fourth one: could be anybody
    s = three(300)
    assert s.looks("a", [(150, 10.0, 2.0), (160, 200.0, 2.0)], 100.0, total=2) == {}


def test_a_look_with_the_count_of_your_squad_is_checked_too():
    from gzwhelper.team import Team
    t = Team.__new__(Team)
    assert t._check([1, "s", 1, 0.0, 0.0, [[5, 1.0, 2.0]], 2])[-1] == 2 and len(t._check([1, "s", 1, 0.0, 0.0, [[5, 1.0, 2.0]]])) == 6
    with pytest.raises(ValueError):
        t._check([1, "s", 1, 0.0, 0.0, [[5, 1.0, 2.0]], 99])


def test_who_is_hidden_behind_another_marker_is_in_that_direction():
    s = three(40)
    for i, e, n in (("b", 0, 20), ("c", 25, 30)):
        s._name("a", i, np.array([float(e), float(n)]), np.eye(2) * 100)
    before = s.apart("a", "c")
    for k in range(6):
        s.looks("a", [(20, 0.0, 2.0)], 100.0 + 4 * k, total=1, rest=[0.0, 0, 0, []])
    east, north, _ = s.apart("a", "c")
    assert abs(east) < abs(before[0]) * .6 and north > 10 and abs(s.apart("a", "b")[1] - 20) < 5


def test_a_weak_hint_said_again_and_again_makes_nobody_sure():
    s = three(60)
    off = s.apart("a", "b")[2]
    for k in range(40):
        s.looks("a", [], 100.0 + .5 * k, total=1, rest=[0.0, 0, 1, []])
    assert s.apart("a", "b")[2] > .6 * off


def test_what_the_compass_says_without_numbers_is_checked():
    t = Team.__new__(Team)
    ok = [1, "s", 1, 0.0, 0.0, [], 2, [10.0, 0, 1, [[20.0, 3.0]]]]
    assert t._check(ok)[-1] == [10.0, 0, 1, [(20.0, 3.0)]]
    with pytest.raises((ValueError, TypeError)):
        t._check([*ok[:-1], [10.0, 0, 1, [["x", 3.0]]]])
