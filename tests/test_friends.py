"""Friends the game shows you: read off the compass and the map, and used to put you and your teammate right."""
import time
from math import atan2, cos, degrees, hypot, radians, sin
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import app, hud, mapread, marks
from gzwhelper.friends import Friends
from gzwhelper.track import CELL, Tracker

DATA = Path(__file__).resolve().parent.parent / "data"
INK = {"blue": (255, 144, 20), "green": (41, 238, 148)}


def square(img, x, y, kind, size=18):
    a = size // 2
    cv2.rectangle(img, (x - a, y - a), (x + a - 1, y + a - 1), INK[kind], -1)
    cv2.line(img, (x - a + 1, y - a + 1), (x + a - 2, y + a - 2), (40, 30, 10), 1)
    cv2.line(img, (x + a - 2, y - a + 1), (x - a + 1, y + a - 2), (40, 30, 10), 1)


def sky(*who):
    img = np.full((102, 580, 3), 90, np.uint8)
    for kind, off, metres in who:
        x, y = 290 + off, 102 - (30 if abs(off) > 243 else 35)
        square(img, x, y, kind)
        if metres:
            w = cv2.getTextSize(f"{metres}m", cv2.FONT_HERSHEY_SIMPLEX, .6, 2)[0][0]
            cv2.putText(img, f"{metres}m", (x - w // 2, y - 15), cv2.FONT_HERSHEY_SIMPLEX, .6, (255, 255, 255), 2, cv2.LINE_AA)
    return img


@pytest.fixture(scope="module")
def ocr():
    from gzwhelper.ocr import Ocr
    return Ocr(threads=1)


def test_reads_who_is_how_far(ocr):
    got = marks.friends(ocr, sky(("green", -60, 137), ("blue", 90, 68), ("blue", 250, None)))
    assert sorted((k, m) for k, _, m in got if m) == [("blue", 68), ("green", 137)] and ("blue", None, None) in got
    assert all(abs(o - {137: -60, 68: 90}[m]) < 2 for _, o, m in got if m)
    plain = np.full((102, 580, 3), 90, np.uint8)
    cv2.circle(plain, (300, 67), 9, INK["blue"], -1)                # a lamp is nobody
    assert marks.friends(ocr, plain) == []


@pytest.mark.skipif(not (DATA / "monitor").exists(), reason="needs pictures of the game")
@pytest.mark.parametrize("name, want", [("1798745615", [68]), ("1798745630", []), ("1798745732", [72]), ("1798746956", [9, 41]), ("1798751977", [23, 26]), ("1798751771", [33])])
def test_real_pictures(ocr, name, want):
    f = DATA / "monitor" / f"{name}.jpg"
    if not f.exists():
        pytest.skip("picture gone")
    f = mapread.normalise(cv2.imread(str(f)))
    c = hud.FastCompass(DATA / "compass.npy")
    assert c.read(f) is not None
    got = marks.friends(ocr, marks.strip(f, c.row))
    assert sorted(m for _, _, m in got if m) == want and {k for k, *_ in got} <= {"blue"}


@pytest.mark.skipif(not (DATA / "fixtures/squad1.png").exists(), reason="needs the picture of the game")
def test_the_map_shows_your_faction_too():
    f = mapread.normalise(cv2.imread(str(DATA / "fixtures/squad1.png")))
    assert any(abs(x - 1174) < 3 and abs(y - 836) < 3 for x, y in mapread.blues(f))
    assert mapread.blues(np.full((1440, 2560, 3), 60, np.uint8)) == []


def spot(me, way, metres, kind="blue", off=8):
    return me[0] + sin(radians(way)) * metres / CELL, me[1] + cos(radians(way)) * metres / CELL, off, kind, metres


def test_a_friend_is_followed_and_forgotten():
    f, me, t = Friends(), (150, 140), 1000.0
    f.see(me, 0, [spot(me, 10, 200)], t)
    assert f.view(t) == []                                          # one number may be misread
    for k in range(1, 6):
        f.see(me, 0, [spot(me, 10 + k, 200 - 4 * k)], t + k)
    (one,) = f.view(t + 5)
    assert abs(hypot(one["x"] - 150, one["y"] - 140) * CELL - 180) < 2 and one["kind"] == "blue"
    f.see(me, 180, [], t + 20)                                      # you look away: still there, less sure
    assert f.view(t + 20)[0]["id"] == one["id"] and f.view(t + 20)[0]["off"] > one["off"]
    for k in range(3):                                              # you look right there and nobody is
        f.see(me, 15, [], t + 22 + k)
    assert f.view(t + 25) == []


def test_the_map_has_the_last_word():
    f, t = Friends(), 1000.0
    f.see((150, 140), 0, [spot((150, 140), 0, 100)], t)
    f.see((150, 140), 0, [spot((150, 140), 0, 100)], t + 1)
    f.on_map([(150.1, 141.2), (152, 143)], "blue", t + 2, (140, 160, 130, 150))
    assert sorted((p["x"], p["y"]) for p in f.view(t + 2)) == [(150.1, 141.2), (152, 143)] and len({p["id"] for p in f.view(t + 2)}) == 2
    f.on_map([(152, 143)], "blue", t + 3, (140, 160, 130, 150))
    assert len(f.view(t + 3)) == 1


def unsure(x, y, blind=0.0, walked=0.0):
    t = Tracker()
    t.fix(x, y, time.time())
    t.extra = walked
    return t


def test_the_one_who_knows_better_helps_the_other():
    me, they = (150.0, 140.0), (151.0, 141.0)                       # the truth
    d, way = hypot(1, 1) * CELL, 45.0
    t = unsure(me[0] + .8, me[1] - .5, walked=90)                   # 92 m off, and not sure
    before = t.guess()["off"]
    assert t.beside(*they, d, way, 2, 8, time.time())
    g = t.guess()
    assert hypot(g["x"] - 150, g["y"] - 140) * CELL < 12 and g["off"] < before / 3 and g["mark"] is not None
    sure = unsure(*me)
    was = sure.guess()
    assert sure.beside(they[0] + .6, they[1], d, way, 2, 80, time.time())      # they are the unsure one: you stay
    assert hypot(sure.guess()["x"] - was["x"], sure.guess()["y"] - was["y"]) * CELL < 2


def test_two_unsure_helpers_do_not_talk_each_other_into_being_sure():
    d, way = 100.0, 90.0
    a, b = unsure(150, 140, walked=60), unsure(150 + 100 / CELL, 140, walked=60)
    first = a.guess()["off"]
    for _ in range(60):
        g, h = a.guess(), b.guess()
        a.beside(h["x"], h["y"], d, way, 2, h["off"], time.time())
        b.beside(g["x"], g["y"], d, way + 180, 2, g["off"], time.time())
    assert a.guess()["off"] > .8 * first and b.guess()["off"] > .8 * first


def test_what_cannot_be_true_changes_nothing():
    t = unsure(150, 140)
    assert not t.beside(160, 140, 100, 90, 2, 10, time.time())
    assert t.guess()["x"] == 150


@pytest.fixture
def h(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    h.watcher.track.fix(150, 140, time.time())
    return h


def look(h, n=3, team=(), seen=(), heading=0.0):
    w, said = h.watcher, []
    w.mates, w.sighted, now = lambda t: [dict(m) for m in team], lambda *a: said.append(a), time.time()
    for k in range(n):
        w.company(now + k * .8, heading, list(seen))
    return said


def px(way):
    return way * marks.STRETCH / hud.STEP


def mate(x, y, off=60, lost=False, i="a" * 12):
    return {"id": i, "x": x, "y": y, "off": off, "lost": lost}


def test_your_teammate_is_known_and_a_stranger_goes_on_the_map(h):
    said = look(h, team=[mate(150.3, 142.4)], seen=[("green", 0.0, 195), ("blue", px(20), 300)])
    assert said and abs(said[-1][1] - 150) < .02 and abs(said[-1][2] - 142) < .02 and said[-1][3] < 30
    (one,) = h.watcher.friends.view(time.time() + 2)
    assert one["kind"] == "blue" and abs(hypot(one["x"] - 150, one["y"] - 140) * CELL - 300) < 3


def test_a_teammate_in_another_squad_is_blue(h):
    said = look(h, team=[mate(150.1, 142.1, 30)], seen=[("blue", 0.0, 195)])
    assert said and h.watcher.friends.view(time.time() + 2) == []
    h.watcher._beside = {}
    assert not look(h, team=[mate(150.1, 142.1, 30)], seen=[("blue", 0.0, 195), ("blue", px(6), 205)])      # either of two: nobody is guessed
    assert len(h.watcher.friends.view(time.time() + 2)) == 2


def test_lost_players_find_back_by_the_one_who_knows(h):
    h.watcher.track.lose()
    look(h, team=[mate(170.0, 145.0, 12)], seen=[("green", 0.0, 195)])
    g = h.watcher.track.guess()
    assert not g["lost"] and abs(g["x"] - 170) < .05 and abs(g["y"] - 143) < .05 and g["off"] < 40
    h2 = look(h, team=[mate(120, 120, 300, True)], seen=[("green", 0.0, 195)])
    assert h2 and abs(h2[-1][1] - 170) < .05                                    # and the other way round


def test_the_page_gets_them(h):
    look(h, seen=[("blue", 0.0, 120)])
    assert len(h.view()["friends"]) == 1


def test_your_squad_has_the_games_own_green_and_one_waiting_at_the_end_hides_no_number(ocr):
    got = marks.friends(ocr, sky(("green", -222, 31), ("green", -250, None), ("blue", 60, 69)))
    assert ("green", -222.0, 31) in [(k, o and round(o), m) for k, o, m in got] and ("green", None, None) in got
    assert ("blue", 69) in [(k, m) for k, _, m in got]
    assert not marks.squares(cv2.cvtColor(np.full((110, 580, 3), (60, 200, 200), np.uint8), cv2.COLOR_HSV2BGR))            # a green wall is nobody


def test_someone_close_is_looked_at_twice_as_often(h):
    look(h, team=[mate(150.3, 142.4)], seen=[("green", 0.0, 40)])
    assert h.watcher._near
    look(h, team=[mate(150.3, 142.4)], seen=[("green", None, None)])
    assert h.watcher._near
    look(h, team=[mate(150.3, 142.4)], seen=[("green", 0.0, 400)])
    assert not h.watcher._near


def test_two_markers_half_over_each_other_are_two_and_a_lone_one_at_the_end_has_its_side():
    img = sky(("green", 10, None), ("green", -2, None), ("green", 250, None))
    assert len([q for q in marks.squares(img) if abs(q[1] - 289.5) < 100]) == 2
    heading, left, right, ways = marks.rest([], img, 90.0, hud.STEP)
    assert (heading, left, right, len(ways)) == (90.0, 0, 1, 2) and all(abs(w - 90) < 4 for w, _ in ways)


COVERED = Path(__file__).parents[1] / "data" / "fixtures"


@pytest.mark.skipif(not (COVERED / "covered0.png").exists(), reason="pictures of the game stay on this PC")
@pytest.mark.parametrize("name, pin, mates", [("covered0", 132, [-76, 157]), ("covered12", 11, [-199, 34]), ("covered13", 70, [-139, 94])])
def test_a_teammate_right_beside_your_marker_hides_neither(ocr, name, pin, mates):
    """Running to a marker together: its 25 m lay over the teammate's 5 m, and the helper read neither."""
    img = cv2.imread(str(COVERED / f"{name}.png"))
    assert marks.read(ocr, img) == [("pin", pin, 25)]
    assert marks.friends(ocr, img) == [("green", x, 5) for x in mates]


@pytest.mark.skipif(not (COVERED / "covered0.png").exists(), reason="pictures of the game stay on this PC")
@pytest.mark.parametrize("dx", [-33, -27, 24, 30, 42])
def test_two_numbers_side_by_side_are_never_one(ocr, dx):
    img = cv2.imread(str(COVERED / "covered0.png"))
    out = np.zeros_like(img)
    out[20:, 300 + dx - 30:300 + dx + 30] = img[20:, 64 - 30:64 + 30]              # the 677 m marker
    part = img[20:, 421 - 20:421 + 21]
    out[20:, 300 - 20:300 + 21] = part                                            # and the 25 m one in front of it
    assert marks.read(ocr, out) == [("pin", pytest.approx(10.5, abs=1.5), 25)]


READ = {"behind042": (343, [13]), "behind045": (346, []), "behind046": (346, []), "behind050": (344, [8, 16]), "behind053": (344, []), "behind056": (344, []),
        "behind059": (344, [20, 17]), "behind060": (344, [20, 17]), "behind061": (344, [24, 21]), "behind062": (344, [25])}


@pytest.mark.skipif(not (COVERED / "behind042.png").exists(), reason="pictures of the game stay on this PC")
@pytest.mark.parametrize("name", READ)
def test_what_still_shows_behind_a_marker_is_read_and_nothing_is_made_up(ocr, name):
    """From a real raid: "16" and "344 m" became 6344 m, and seven of ten teammates had no distance."""
    img = cv2.imread(str(COVERED / f"{name}.png"))
    metres, mates = READ[name]
    assert [m for _, _, m in marks.read(ocr, img)] == [metres]
    assert [m for _, x, m in marks.friends(ocr, img) if x is not None] == mates
    assert all(m >= 100 or len(mates) for _, x, m in marks.friends(ocr, img, close=False) if x is not None)
