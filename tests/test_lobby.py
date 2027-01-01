"""In a raid or not, and what the page and the team are told about your place."""
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import app, lobby
from gzwhelper.state import State

FIX = Path(__file__).resolve().parent.parent / "data" / "fixtures"
MENU = FIX / "menu1.jpg"
menu = pytest.mark.skipif(not MENU.exists(), reason="no pictures on this PC")


@pytest.fixture(scope="module")
def ocr():
    from gzwhelper.ocr import Ocr
    return Ocr(threads=2)


@pytest.fixture
def helper(tmp_path):
    h = app.Helper(state_path=tmp_path / "state.json")
    assert not h.team.secret
    h.state.d["left"] = 0                               # as if it had been running all along
    return h


def size(img, w, h):
    k = h / img.shape[0]
    img = cv2.resize(img, (round(img.shape[1] * k), h), interpolation=cv2.INTER_AREA)
    side = (w - img.shape[1]) // 2
    return cv2.copyMakeBorder(img, 0, 0, side, side, cv2.BORDER_REPLICATE) if side > 0 else img[:, :w]


@menu
@pytest.mark.parametrize("w,h", [(2560, 1440), (1920, 1080), (1920, 1200), (3440, 1440), (1280, 720)])
def test_the_main_menu_is_known_on_any_screen(ocr, w, h):
    assert lobby.main_menu(ocr, size(cv2.imread(str(MENU)), w, h))


@menu
def test_nothing_in_a_raid_looks_like_the_main_menu():
    others = [f for f in FIX.glob("*.*g") if f != MENU]
    assert others and not [f.name for f in others if lobby.play(cv2.imread(str(f)))]


def test_an_orange_button_alone_is_not_the_menu():
    img = np.zeros((1440, 2560, 3), np.uint8)
    img[900:992, 304:796] = (0, 168, 255)
    assert lobby.play(img) and not lobby.main_menu(lambda i: [], img)


def test_leaving_and_coming_back(helper, monkeypatch):
    w, black, now = helper.watcher, np.zeros((1440, 2560, 3), np.uint8), time.time()
    monkeypatch.setattr(lobby, "main_menu", lambda ocr, frame: shown)
    helper.state.see_position([142.6, 167.5], now - 5)
    w.track.fix(142.6, 167.5, now - 5)
    shown = False
    w.where(black, now)
    assert w.away is None and helper.view()["position"] and helper.here()      # a black or loading picture says nothing
    shown = True
    w.where(black, now + 3)
    v = helper.view()
    assert w.away == "menu" and v["away"] == "menu" and v["position"] is None and v["guess"] is None and helper.here() is None
    helper.told(150, 150)                               # a teammate's map cannot put you in a raid
    assert helper.here() is None
    shown = False
    for i in range(5):                                  # loading: still not in
        w.where(black, now + 6 + i)
    assert w.away == "menu"
    w._heading_at = now + 20                            # the compass is there again
    w.where(black, now + 20.1)
    assert w.away == "menu"
    w.where(black, now + 20.9)
    assert w.away is None and helper.view()["position"] is None and helper.here() is None        # in, but where?
    at = time.time() + .01
    helper.state.see_position([150.0, 140.0], at)
    w.track.fix(150.0, 140.0, at)
    assert helper.view()["position"]["x"] == 150.0 and helper.here()["x"] == 150.0


def test_a_look_at_the_task_list_also_means_you_are_in(helper):
    w = helper.watcher
    w.leave("closed")
    w.tab = "tasks"
    w.where(None, time.time()), w.where(None, time.time())
    assert w.away is None


def test_closing_the_game_from_the_menu_keeps_the_first_moment(helper):
    w = helper.watcher
    w.leave("menu")
    left = helper.state.d["left"]
    w.leave("closed")
    assert w.away == "closed" and helper.state.d["left"] == left
    w.where(np.zeros((90, 160, 3), np.uint8), time.time())
    assert w.away == "menu"                             # started again: its menu, until the compass shows


def test_the_place_stays_unknown_after_a_restart(helper, tmp_path):
    helper.state.see_position([142.6, 167.5], time.time() - 5)
    helper.watcher.leave("closed")
    helper.state.save()
    again = app.Helper(state_path=tmp_path / "state.json")
    assert again.watcher.away is None and again.placed() is None


def test_your_trip_does_not_change_when_you_leave(helper):
    now = time.time()
    helper.state.d["tasks"] = {t: {"status": "active", "at": now} for t in ("combat-sweep", "mystery-machines", "bad-batch-v", "a-single-drop")}
    helper.state.see_position([150.0, 150.0], now - 5)
    before = helper.view()["plan"]["stops"][0]
    helper.watcher.leave("menu")
    after = helper.view()["plan"]["stops"][0]
    assert after["held"] and set(after["tasks"]) >= set(before["tasks"]) and not after["walk"] and after["from_you"] is None


def test_an_old_place_does_not_count_after_a_break(helper, tmp_path):
    """Started while you are already in: it never saw the menu, but last night's place is still worth nothing."""
    now = time.time()
    helper.state.see_position([142.6, 167.5], now - 9 * 3600)
    helper.state.save()
    assert app.Helper(state_path=tmp_path / "state.json").placed() is None
    helper.state.see_position([142.6, 167.5], now - 60)      # restarted a moment ago, in the middle of a raid
    helper.watcher.track.fix(142.6, 167.5, now - 60)
    helper.state.d["track"] = helper.watcher.track.saved()
    helper.state.save()
    again = app.Helper(state_path=tmp_path / "state.json")
    assert again.placed()["x"] == 142.6 and again.here()


KILLED = FIX / "killed1.jpg"
killed = pytest.mark.skipif(not KILLED.exists(), reason="no pictures on this PC")


@killed
@pytest.mark.parametrize("w,h", [(2560, 1440), (1920, 1080), (1920, 1200), (3440, 1440), (1280, 720)])
def test_the_screen_after_you_were_killed(ocr, w, h):
    img = size(cv2.imread(str(KILLED)), w, h)
    assert lobby.killed(img) and [n.replace(" ", "") for n in lobby.respawn(ocr, img)] == ["BASECAMP", "AQUILA"]


@killed
def test_nothing_else_looks_like_being_killed():
    assert not [f.name for f in FIX.glob("*.*g") if f != KILLED and lobby.killed(cv2.imread(str(f)))]


@killed
def test_after_you_were_killed_you_are_where_you_respawn(helper, ocr):
    w, now, red, black = helper.watcher, time.time(), cv2.imread(str(KILLED)), np.zeros((1440, 2560, 3), np.uint8)
    helper.state.d["places"]["base"] = [133.31, 170.0]
    helper.state.d["outposts"]["Aquila"] = {"x": 137.0, "y": 141.2}
    w.ocr, w.tab = ocr, None
    w.track.fix(135.8, 147.0, now - 5)
    w.order = w.told_order = {"from": ("a", 1, 1), "to": ("b", 2, 2), "pickup": now + 20, "at": now}
    w.died(red, now)
    assert w.order is None and w.track.guess()["x"] == 135.8            # not back yet
    w.died(black, now + 1)
    g = w.track.guess()
    assert (g["x"], g["y"]) == (133.31, 170.0) and g["off"] >= 150 and not g["lost"]
    assert helper.state.d["position"]["x"] == 133.31
    assert w.spawn("AQUILA") == (137.0, 141.2) and w.spawn("RIPCORD") is None


@pytest.mark.parametrize("back,there", [(10, True), (2000, False)])
def test_your_order_says_where_you_came_back(helper, monkeypatch, back, there):
    from gzwhelper import mapread
    w, now = helper.watcher, time.time()
    helper.state.d["places"]["base"] = [133.31, 170.0]
    w.track.fix(137.0, 141.2, now - 5)
    w._reborn = now - back
    monkeypatch.setattr(mapread, "read_air", lambda ocr, part: {"on": False, "waits": True, "to": "Echo 1", "pickup": "Base Camp", "left": 28})
    w.ordered(None, now, None)
    assert w.order and (abs(w.track.guess()["y"] - 170.0) < .01) == there       # you can also order one to somewhere you are not


def test_another_factions_base_is_never_yours(tmp_path):
    from gzwhelper.match import own_base
    towns = app.Helper(state_path=tmp_path / "a.json").guide["regions"]
    west, east = [133.8, 170.1], [207.9, 170.6]                 # both say BASE CAMP on the map
    assert own_base(west, "CSI", towns) and not own_base(east, "CSI", towns)
    assert own_base(east, "MSS", towns) and not own_base(west, "MSS", towns)
    assert own_base(east, None, towns) and not own_base(None, "CSI", towns)      # unknown faction: believed for now
    st = State(tmp_path / "b.json")
    st.d["faction"], st.d["places"]["base"] = "CSI", east
    st.save()
    assert app.Helper(state_path=tmp_path / "b.json").state.d["places"]["base"] is None      # a wrong one from before is gone


@pytest.mark.skipif(not (FIX / "order_list1.jpg").exists(), reason="no pictures on this PC")
def test_only_the_blue_sign_is_your_base(ocr):
    from gzwhelper import mapread, readers
    def signs(name):
        f = mapread.normalise(cv2.imread(str(FIX / name)))
        return [readers.blue_badge(f, r) for r in readers.lines(ocr, f, readers.MAP_VIEW) if readers._plain(r["t"]) == "basecamp"]
    assert signs("flight1.png") == signs("map2.png") == signs("squad1.png") == [True]
    assert signs("order_list1.jpg") == [False]                  # the list you order a helicopter from
