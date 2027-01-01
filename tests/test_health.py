"""The helper says so when it cannot read something, and after a death where your body is."""
import json
import time
from pathlib import Path

import pytest

from gzwhelper import lobby
from gzwhelper.match import ItemMatcher, TaskMatcher
from gzwhelper.state import State
from gzwhelper.watcher import BODY, Watcher

G = json.loads((Path(__file__).resolve().parent.parent / "data/guide.json").read_text("utf8"))


@pytest.fixture
def w(tmp_path):
    return Watcher(G, State(tmp_path / "s.json"), TaskMatcher(G["tasks"]), ItemMatcher(G["items"]), tmp_path)


def test_says_nothing_while_all_is_well(w):
    assert w.health() == []


def test_a_menu_that_could_not_be_read_twice(w):
    now = 1000.0
    for ok in (False, False):
        w.opened("map", now)
        w._open[2] = ok
        w.opened(None, now + 8)
        now += 20
    assert len(w.health()) == 1 and "map" in w.health()[0]
    w.opened("map", now)
    w._open[2] = True
    w.opened(None, now + 2)
    assert w.health() == []
    for _ in range(4):                                      # only a glance: says nothing
        w.opened("tasks", now), w.opened(None, now + 1)
    assert w.health() == []


def test_walking_without_a_compass_and_repeated_errors(w):
    w._lost_walk = 21
    assert "compass" in w.health()[0]
    w._lost_walk = 0
    for _ in range(4):
        w.fault(ValueError("x"))
    assert w.health() == []
    w.fault(ValueError("x"))
    assert "keeps failing" in w.health()[0]


def test_your_body_stays_an_hour_and_only_the_latest_counts(w, monkeypatch):
    now = time.time()
    monkeypatch.setattr(lobby, "killed", lambda f: f == "red")
    monkeypatch.setattr(lobby, "respawn", lambda ocr, f: ["BASE CAMP"])
    w.state.d["places"]["base"] = [133.31, 170.0]
    w.track.fix(135.8, 147.0, now - 5)
    for k in range(3):                                      # the screen stays for a while: one death
        w.died("red", now + 2 * k)
    b = w.body()
    assert (b["x"], b["y"], b["again"]) == (135.8, 147.0, False) and BODY - 30 < b["left"] <= BODY + 1
    w.died("black", now + 6)
    assert w.track.guess()["y"] == 170.0 and w.body()["y"] == 147.0
    w.died("red", now + 60)
    assert w.body()["y"] == 170.0 and w.body()["again"]
    w.got_body()
    assert w.body() is None
    w.state.d["body"] = {"x": 1, "y": 1, "off": 5, "at": now - BODY - 1, "again": False}
    assert w.body() is None


def test_a_death_at_an_unknown_place_still_counts_down(w):
    w.fell(time.time())
    assert w.body()["x"] is None and w.body()["left"] > BODY - 5
