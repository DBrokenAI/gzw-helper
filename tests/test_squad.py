"""Your squad on the in-game map: never mistaken for you, and used as a teammate's true place."""
import time
from pathlib import Path

import cv2
import pytest

from gzwhelper import app, mapread
from gzwhelper.track import Tracker
from tests.test_team import Air, spot, two

SHOT = Path(__file__).resolve().parent.parent / "data/fixtures/squad1.png"


@pytest.mark.skipif(not SHOT.exists(), reason="needs the picture of the game")
def test_your_arrow_and_your_squad_are_told_apart():
    f = mapread.normalise(cv2.imread(str(SHOT)))
    arrow, n, mates = mapread.greens(f)
    assert n == 1 and abs(arrow[0] - 1283) < 5 and abs(arrow[1] - 782) < 5
    (x, y), = mates
    assert abs(x - 1217) < 3 and abs(y - 778) < 3
    f[765:800, 1262:1302] = 40                      # the arrow is hidden: then nobody is you
    assert mapread.greens(f)[0] is None and mapread.find_arrow(f) == (None, 0)


def test_a_mark_puts_your_teammate_right_and_tells_them(tmp_path):
    a, b = two(tmp_path, Air())
    a.start(), b.join(a.invite())
    a.stop.set(), b.stop.set()
    g = {"x": 142.2, "y": 168.2, "heading": 0.0, "off": 337, "lost": True, "since": time.time() - 600}
    b.place, told = lambda: g, []
    b.told = lambda x, y: told.append((x, y))
    a.tell(), b.tell()
    a.marks([(133.9, 170.4)], time.time())
    m, = a.view()["mates"]
    assert (m["x"], m["y"], m["lost"], m["off"]) == (133.9, 170.4, False, 8) and told == [(133.9, 170.4)]
    g.update(x=142.3)                               # they walk on: so does the true place
    b.tell()
    assert abs(a.view()["mates"][0]["x"] - 134.0) < .001
    g.update(x=134.5, y=170.0, off=8, lost=False, since=time.time() + 3)      # their own map knows best
    b.tell()
    assert a.view()["mates"][0]["x"] == 134.5
    a.leave(), b.leave()


def test_someone_elses_mark_is_left_alone(tmp_path):
    a, b = two(tmp_path, Air())
    a.start(), b.join(a.invite())
    a.stop.set(), b.stop.set()
    a.tell(), b.tell()                              # b is surely at 160, 141
    a.marks([(133.9, 170.4)], time.time())
    assert a.view()["mates"][0]["x"] == 160
    a.marks([(133.9, 170.4), (160.1, 141.1)], time.time())
    assert a.view()["mates"][0]["x"] == 160.1
    a.leave(), b.leave()


def test_after_logging_out_the_place_is_not_trusted():
    t = Tracker()
    t.fix(142, 168, time.time())
    t.lose()
    assert t.guess()["lost"]
    again = Tracker(t.saved())                      # also after a restart of the helper
    assert again.guess()["lost"]
    again.fix(134, 170, time.time())
    assert not again.guess()["lost"] and again.guess()["x"] == 134


def test_a_hint_only_counts_when_you_know_less(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    t = h.watcher.track
    t.fix(150, 140, time.time())
    h.told(151, 141)
    assert t.guess()["x"] == 150
    t.lose()
    h.told(151, 141)
    assert t.guess()["x"] == 151 and not t.guess()["lost"]


def test_one_unlocked_landing_zone_is_enough_for_the_team(tmp_path, monkeypatch):
    air = Air()
    a, b = two(tmp_path, air)
    a.start(), b.join(a.invite())
    a.stop.set(), b.stop.set()
    a.tell({"z": ["Echo 2", "Nowhere", 5]}), a.tell()       # and it is remembered between messages
    assert b.unlocked() == ({"Echo 2": 1}, 1)
    a.leave(), b.leave()

    h = app.Helper(state_path=tmp_path / "h.json")
    monkeypatch.setattr(h.details, "want", lambda ids: None)
    zones, have = {z["name"]: z for z in h.guide["lz"]}, {}
    monkeypatch.setattr(h.team, "unlocked", lambda: (have, 1))
    tid, s = next((t, v["spots"][0]) for t, v in h.guide["tasks"].items() if len(v["spots"]) == 1 and v["spots"][0].get("exact"))
    by = sorted(zones, key=lambda n: (zones[n]["x"] - s["x"]) ** 2 + (zones[n]["y"] - s["y"]) ** 2)
    near, far = by[0], by[25]
    h.state.d["places"]["lz"] = {far: [zones[far]["x"], zones[far]["y"]]}
    h.state.see_tasks({tid: "active"})
    trip = lambda: (h.view(), h.view())[1]["plan"]["stops"][0]
    assert trip()["lz"]["name"] == far
    have[near] = 1
    t = trip()                                      # the trip you are already on stays as it is, this is only offered
    assert t["lz"]["name"] == far and t["shorter"]["lz"] == near
    h.change({"kind": "held", "do": "best"})
    t = trip()
    assert (t["lz"]["name"], t["lz"]["state"], t["out"]["name"]) == (near, "mate", near)
    h.change({"kind": "held", "do": "lz", "name": far})
    assert trip()["lz"]["name"] == far              # your own choice stays
    have.clear()
    h.undo()
    assert trip()["lz"]["name"] == far              # nobody has it any more
