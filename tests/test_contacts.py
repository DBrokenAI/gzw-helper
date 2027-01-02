"""Contact calls: a player's own word, seen by the whole team, and an area where two of them cross."""
import time
from math import hypot

import pytest

from gzwhelper import contacts
from gzwhelper.contacts import Contacts, cross
from tests.test_trio import trio  # noqa: F401

CELL = 97.5


def me(e=0, n=0, way=0.0, **k):
    return {"x": 150 + e / CELL, "y": 140 + n / CELL, "off": 8, "lost": False, "heading": way} | k


def test_one_press_is_a_direction_the_next_ones_a_distance():
    c = Contacts()
    assert c.call(me(way=90), 100)["far"] is None
    assert [c.call(me(way=200), 101 + i)["far"] for i in range(4)] == [50, 150, 300, None]
    assert [x["way"] for x in c.mine] == [90]                       # where you looked first
    c.call(me(way=10), 120)
    assert len(c.mine) == 2


@pytest.mark.parametrize("bad", [None, me(lost=True), me(heading=None), me(flying={"to": None})])
def test_no_call_when_nobody_knows_where_you_are_or_look(bad):
    c = Contacts()
    assert c.call(bad, 100) is None and not c.mine


def test_two_calls_cross_where_it_is():
    a = Contacts().call(me(0, 0, 45), 100)
    b = Contacts().call(me(200, 0, 315), 100)
    o = cross(a, b)
    assert hypot((o["x"] - 150) * CELL - 100, (o["y"] - 140) * CELL - 100) < 2 and 15 <= o["r"] < 60


@pytest.mark.parametrize("b", [me(200, 0, 45), me(200, 0, 135), me(5, 0, 315), me(200, 0, 40)])
def test_no_area_side_by_side_away_from_each_other_or_from_the_same_place(b):
    assert cross(Contacts().call(me(0, 0, 45), 100), Contacts().call(b, 100)) is None


def test_the_view_has_the_area_from_where_you_are_and_forgets():
    c = Contacts()
    c.call(me(0, 0, 45), 100)
    them = {"b": [Contacts().call(me(200, 0, 315), 110)]}
    v = c.view(them, me(100, 0), 111)
    o, = v["areas"]
    assert len(v["calls"]) == 2 and o["from"] == {"way": "north", "m": 100} and {x["who"] for x in v["calls"]} == {None, "b"}
    assert not c.view({"b": [Contacts().call(me(200, 0, 315), 170)]}, me(), 171)["areas"]       # a minute apart: something else
    assert c.view(them, me(), 400)["calls"] == []


@pytest.mark.parametrize("row", [["x", 150, 140, 8, 90, None, 1], ["0" * 8, 1, 140, 8, 90, None, 1], ["0" * 8, 150, 140, 8, 900, None, 1], ["0" * 8, 150, 140, 8, 90, 77, 1], [1], ["0" * 8, float("nan"), 140, 8, 90, None, 1]])
def test_a_strange_call_is_refused(row):
    with pytest.raises((ValueError, TypeError)):
        Contacts.check([row], 100)


def test_your_team_sees_it_and_it_can_be_cleared(trio):  # noqa: F811
    a, b, c = trio
    for h in trio:
        h.team.calls = lambda h=h: h.contacts.telling(time.time())
    a.here = lambda: me(0, 0, 45)
    b.here = lambda: me(200, 0, 315)
    a.contact()
    x, = c.contact_view()["calls"]
    assert x["who"] == a.team.me and x["word"] == "north-east" and x["far"] is None
    a.contact()
    assert c.contact_view()["calls"][0]["far"] == 50
    b.contact()
    assert len(c.contact_view()["areas"]) == len(a.contact_view()["areas"]) == 1
    a.contacts.clear()
    a.team.tell({"r": None})
    assert [x["who"] for x in c.contact_view()["calls"]] == [b.team.me] and not c.contact_view()["areas"]


def test_the_key_is_only_taken_while_wanted(monkeypatch):
    log = []

    class User:
        def RegisterHotKey(self, *a): log.append(("on", a[3])); return 1
        def UnregisterHotKey(self, *a): log.append("off")
        def PeekMessageW(self, *a): return 0
    want = iter([None, "F8", "F8", None, None])
    monkeypatch.setattr(contacts.ctypes, "windll", type("W", (), {"user32": User()}))
    monkeypatch.setattr(contacts.time, "sleep", lambda s: None)
    with pytest.raises(StopIteration):
        contacts.Key(lambda: next(want), lambda: None).run()
    assert log == [("on", 0x77), "off"]
