"""Helicopter flights: the game hides your arrow on board and shows a green helicopter."""
import json
import time
from math import hypot
from pathlib import Path

import cv2
import pytest

from gzwhelper import mapread
from gzwhelper.match import ItemMatcher, TaskMatcher
from gzwhelper.state import State
from gzwhelper.track import CELL, Tracker, to_go
from gzwhelper.watcher import Watcher

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "data" / "fixtures"
G = json.loads((ROOT / "data/guide.json").read_text("utf8"))
DELTA = next((z["name"], z["x"], z["y"]) for z in G["lz"] if z["name"] == "Delta 2")
T = 1_000_000.0


def test_the_dot_flies_and_lands():
    t = Tracker()
    t.fix(133.7, 170.4, T)
    t.fly(142.14, 144.07, T + 100, 27, DELTA)
    was = None
    for s in range(27):
        g = t.guess(T + 100 + s)
        left = hypot(g["x"] - DELTA[1], g["y"] - DELTA[2]) * CELL
        assert g["flying"]["to"] == "Delta 2" and not g["lost"]
        assert was is None or 0 <= was - left < 50              # always closer, never faster than a helicopter
        was = left
    assert was < 5
    # turning your head on board is not walking
    t.step(T + 110, 90., (0., 60., .9, 1.)), t.step(T + 110.2, 90., (0., 60., .9, 1.))
    assert not t.walked
    g = t.guess(T + 128)
    assert (g["x"], g["y"]) == DELTA[1:] and "flying" not in g and t.landed == DELTA[1:] and g["off"] <= 40


def test_walking_goes_on_from_the_landing_zone():
    t = Tracker()
    t.fly(142.14, 144.07, T, 5, DELTA)
    for i in range(200):
        t.step(T + 4 + i * .1, 90., (0., 60., .9, 1.))
    g = t.guess(T + 24)
    assert 30 < (g["x"] - DELTA[1]) * CELL < 100 and abs(g["y"] - DELTA[2]) < .05 and not t.d["checks"]


def test_a_map_look_in_between_wins():
    t = Tracker()
    t.fly(142.14, 144.07, T, 27, DELTA)
    t.fix(145.58, 135.99, T + 10)
    g = t.guess(T + 60)
    assert (g["x"], g["y"]) == (145.58, 135.99) and "flying" not in g and not t.d["checks"]


def test_unknown_destination_admits_it():
    t = Tracker()
    t.fly(142, 144, T, 20, None)
    assert t.guess(T + 5)["flying"]["to"] is None and t.guess(T + 30)["lost"] and t.landed is None


def test_speed_fits_the_recorded_flight():
    assert abs(to_go(27) - hypot(142.14 - DELTA[1], 144.07 - DELTA[2]) * CELL) < 40


needs = pytest.mark.skipif(not (FIX / "flight1.png").exists(), reason="no game pictures on this PC")


@needs
def test_real_flight(tmp_path):
    from gzwhelper.ocr import Ocr
    s = State(tmp_path / "s.json")
    s.see_position([133.7, 170.4])
    w = Watcher(G, s, TaskMatcher(G["tasks"]), ItemMatcher(G["items"]), tmp_path)
    w.ocr = Ocr()
    air, gone = cv2.imread(str(FIX / "flight1.png")), cv2.imread(str(FIX / "flight2.png"))
    now = time.time()
    w.read("map", air, now)
    f = w.track.flight
    assert f["to"] == DELTA and hypot(f["x"] - 142.14, f["y"] - 144.07) < .3 and 26 < f["end"] - now < 28
    base = s.d["places"]["base"]
    assert hypot(base[0] - 133.7, base[1] - 170.3) < 1 and w.destination("BASE CAMP")[0] == "Base Camp"
    # you got out, and the empty helicopter just flies over your arrow: do not go along
    w.track.fix(145.58, 135.99, now + 40)
    w.read("map", gone, now + 41)
    assert mapread.read_map(w.ocr, gone)["position"] is None and mapread.find_heli(gone, w._scale)
    assert w.track.flight is None and w.track.fixed[:2] == (145.58, 135.99)
    w.read("map", cv2.imread(str(FIX / "flight3.png")), now + 44)
    assert hypot(s.d["position"]["x"] - 145.58, s.d["position"]["y"] - 135.99) < .1


@needs
def test_no_helicopter_is_seen_on_other_maps():
    scale = {"ax": .05, "bx": 80, "ay": -.05, "by": 180}
    for p in FIX.glob("*.png"):
        if not p.name.startswith("flight"):
            assert mapread.find_heli(mapread.normalise(cv2.imread(str(p))), scale) is None, p.name
