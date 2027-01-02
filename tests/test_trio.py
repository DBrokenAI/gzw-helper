"""Two and three players: one look at a map, or at the compass, puts everyone right, and nobody is mixed up with somebody else."""
import time
from math import hypot

import pytest

from gzwhelper import app
from gzwhelper.friends import who
from gzwhelper.team import Team
from tests.test_friends import CELL, look, mate, px
from tests.test_team import Air, spot


def test_two_marks_are_told_apart_together():
    mates = [(0, 300, 60), (40, 420, 60)]
    assert who([(5, 310, 3), (45, 415, 3)], mates) == {0: 0, 1: 1}
    assert who([(45, 415, 3), (5, 310, 3)], mates) == {0: 1, 1: 0}
    # You are 150 m off yourself, so both marks are, the same way. One at a time they would be taken for each other.
    assert who([(5, 430, 3), (45, 550, 3)], mates, shared=150) == {0: 0, 1: 1}


def test_no_guessing():
    assert who([(20, 360, 3)], [(0, 300, 60), (40, 420, 60)]) == {}                    # either of them
    assert who([(0, 900, 3)], [(0, 300, 30)]) == {}                                     # surely elsewhere: a stranger
    assert who([(0, 0, 3), (500, 0, 3)], [None, None]) == {}                            # two without a place
    assert who([(0, 300, 3), (500, 0, 3), (900, 0, 3)], [(0, 300, 30), None]) == {0: 0}      # one too many in your squad


def test_what_is_left_over_is_the_one_without_a_place():
    assert who([(500, 0, 3), (0, 300, 3)], [(0, 305, 30), None]) == {0: 1, 1: 0}
    assert who([(500, 0, 3)], [None]) == {0: 0}


@pytest.fixture
def trio(tmp_path):
    air, l = Air(), []
    for n, place in zip("abc", (spot(150, 140), spot(160, 141), lambda: None)):
        (tmp_path / n).mkdir()
        h = app.Helper(state_path=tmp_path / n / "s.json")
        h.team = Team(h.state, h.planner.g, place, [("one", 1)], air.link)
        h.team.told = h.told
        l.append(h)
    l[0].team.start()
    for h in l[1:]:
        h.team.join(l[0].team.invite())
    for _ in range(2):
        for h in l:
            h.team.stop.set(), h.team.tell()
    yield l
    for h in l:
        h.team.leave()


def test_one_open_map_finds_the_one_without_a_place(trio):
    a, b, c = trio
    assert c.watcher.track.live() is None
    a.team.marks([(155.0, 150.0), (160.05, 141.0)], time.time())
    g = c.watcher.track.live()
    assert (g["x"], g["y"], g["lost"]) == (155.0, 150.0, False) and g["off"] < 25
    assert next(m for m in a.team.view()["mates"] if m["id"] == b.team.me)["x"] == 160.05


def test_a_teammate_in_sight_is_told_where_they_are(trio):
    a, b, c = trio
    a.team.sighted(c.team.me, 151.0, 142.0, 30, time.time())
    g = c.watcher.track.live()
    assert (g["x"], g["y"]) == (151.0, 142.0) and 25 < g["off"] < 60
    a.team.sent.clear()
    a.team.sighted(b.team.me, 161.0, 142.0, 30, time.time())         # they know that better themselves
    assert b.watcher.track.live() is None


def test_a_hint_never_makes_you_less_sure(trio):
    t = trio[0].watcher.track
    t.fix(150, 140, time.time() - 60)
    was = t.live()
    trio[0].told(151, 140, 60)
    assert t.live()["x"] == was["x"]


def test_both_on_your_compass_at_once(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    h.watcher.track.fix(150, 140, time.time())
    team = [mate(150.2, 142.3, 60, i="a" * 12), mate(150.9, 142.2, 60, i="b" * 12)]
    assert not look(h, team=team, seen=[("green", 0.0, 195), ("green", px(20), 208)])           # so unsure that it could be the other way round
    for m in team:
        m["off"] = 25
    said = look(h, team=team, seen=[("green", 0.0, 195), ("green", px(20), 208)])
    at = {s[0]: s[1:3] for s in said}
    assert set(at) == {"a" * 12, "b" * 12}
    assert hypot(at["a" * 12][0] - 150, at["a" * 12][1] - 142) * CELL < 4
    assert hypot(at["b" * 12][0] - 150.73, at["b" * 12][1] - 142.0) * CELL < 6


def test_lost_between_two_who_know(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    h.watcher.track.fix(190, 110, time.time())
    h.watcher.track.lose()
    team = [mate(150.0, 142.0, 12, i="a" * 12), mate(150.73, 142.0, 12, i="b" * 12)]
    look(h, team=team, seen=[("green", 0.0, 195), ("green", px(20), 208)])
    g = h.watcher.track.live()
    assert not g["lost"] and hypot(g["x"] - 150, g["y"] - 140) * CELL < 15
