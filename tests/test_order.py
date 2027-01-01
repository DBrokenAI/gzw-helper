"""The helicopter you order: read off the map while you order it, then followed without another look."""
import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper.track import MOVING
from gzwhelper import app, flight, mapread
from tests.test_team import Air

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "data" / "fixtures"
G = json.loads((ROOT / "data/guide.json").read_text("utf8"))
LZ = {z["name"]: (z["name"], z["x"], z["y"]) for z in G["lz"]}
GOLF, HOTEL = LZ["Golf 3"], LZ["Hotel 4"]
pics = pytest.mark.skipif(not (FIX / "flight1.png").exists(), reason="no game pictures on this PC")


@pytest.fixture(scope="module")
def ocr():
    from gzwhelper.ocr import Ocr
    return Ocr(threads=1)


@pytest.fixture
def helper(tmp_path):
    h = app.Helper(state_path=tmp_path / "state.json")
    h.state.d["left"] = 0
    h.watcher.flights = flight.Notes(tmp_path / "flights")
    return h


def waiting():
    """A real map where someone's helicopter flies to its pickup, made yours: its icon in green, the other in blue."""
    y0, y1, x0, x1 = mapread.AIR
    part = cv2.imread(str(FIX / "flight1.png"))[y0:y1, x0:x1].copy()
    y = mapread._lime(part[:, :56])[0][1]
    hsv = cv2.cvtColor(part, cv2.COLOR_BGR2HSV)
    row = lambda a: (slice(a - 4, a + 40), slice(0, 56))
    for at, frm, to in ((y, (36, 52), 105), (y + 55, (95, 115), 44)):
        c = hsv[row(at)]
        c[..., 0][(c[..., 0] >= frm[0]) & (c[..., 0] <= frm[1]) & (c[..., 1] > 120)] = to
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


@pics
def test_your_line_is_read(ocr):
    a = mapread.read_air(ocr, waiting())
    assert (a["pickup"], a["to"], a["left"], a["on"], a["waits"]) == ("HOTEL 4", "GOLF 3", 52, False, True)
    y0, y1, x0, x1 = mapread.AIR
    a = mapread.read_air(ocr, cv2.imread(str(FIX / "flight1.png"))[y0:y1, x0:x1])
    assert a["on"] and a["to"] == "DELTA 2" and a["left"] == 27
    assert mapread.read_air(ocr, cv2.imread(str(FIX / "map3.png"))[y0:y1, x0:x1]) is None       # those are other people's


@pics
def test_order_then_called_off(ocr, helper):
    w, now = helper.watcher, time.time()
    w.ordered(ocr, now, waiting())
    assert w.order["from"] == HOTEL and w.order["to"] == GOLF and abs(w.order["pickup"] - now - 52) < 1
    assert helper.view()["order"]["to"] == "Golf 3" and w.telling()[:2] == ("Hotel 4", "Golf 3")
    empty = np.zeros_like(waiting())
    w.ordered(ocr, now + 3, empty)
    assert w.order                                      # one unreadable look changes nothing
    w.ordered(ocr, now + 6, empty)
    assert not w.order and w.telling() is None and helper.view()["order"] is None


def order(helper, now, pickup=0.):
    w = helper.watcher
    w.track.fix(HOTEL[1], HOTEL[2], now - 60)
    w.order = w.told_order = {"from": HOTEL, "to": GOLF, "pickup": now + pickup, "at": now}
    return w, flight.bearing(HOTEL[1:], GOLF[1:])


def play(w, t, secs, way, look=lambda i: 0., moving=True, step=.1):
    """A piece of the game view: `way` is where the ground takes you, look(i) where you look."""
    view = np.zeros((90, 160), np.uint8)
    for i in range(int(secs / step)):
        h = look(i) % 360
        w.boarding(t + i * step, view, h, ((way - h) % 360, 60. if moving else 0., .9, 1.))
    return t + secs


def test_takeoff_and_landing_are_noticed(helper):
    now = time.time()
    w, way = order(helper, now)
    t = play(w, now, 12, way, moving=False)             # standing, then on board and looking around all the time
    assert not w.track.flight
    play(w, t, 10, way + 12, look=lambda i: i * 7)
    f = w.track.flight
    assert f and f["guess"] and f["to"] == GOLF and abs(f["at"] - t) < 1 and w.order is None
    assert abs(f["end"] - f["at"] - flight.seconds(HOTEL[1:], GOLF[1:])) < .1
    g = w.track.guess(f["end"] + 1)
    assert "flying" not in g and (g["x"], g["y"]) == GOLF[1:] and not g["lost"] and w.track.landed == GOLF[1:]
    assert w.telling()                                  # a teammate on board still needs it


def test_walking_about_is_no_takeoff(helper):
    now = time.time()
    w, way = order(helper, now)
    t = play(w, now, 20, way + 90)                      # off to the side
    for _ in range(4):                                  # back and forth
        t = play(w, play(w, t, 5, way), 4, way + 180)
    assert not w.track.flight
    w.order["pickup"] = t + 60                          # right way, but it is not here yet
    play(w, t, 12, way)
    assert not w.track.flight


def test_far_from_the_pickup_or_too_late_is_no_takeoff(helper):
    now = time.time()
    w, way = order(helper, now)
    w.track.fix(HOTEL[1] + 6, HOTEL[2], now - 1)
    play(w, now, 12, way)
    assert not w.track.flight
    w.track.fix(HOTEL[1], HOTEL[2], now - 1)
    play(w, now + flight.LATE + 1, 12, way)
    assert not w.track.flight and w.coming(now + flight.LATE + 1) is None


def test_your_map_always_wins(helper):
    now = time.time()
    w, way = order(helper, now)
    play(w, now, 12, way)
    assert w.track.flight
    w.track.fix(HOTEL[1], HOTEL[2], now + 13)           # the map shows you never left
    assert not w.track.flight


def test_it_learns_the_pace():
    assert flight.pace((160.54, 158.06), (170.75, 156.9), 35) == pytest.approx(36.4, abs=.5)       # a real flight
    assert flight.pace((169.16, 157.04), (170.75, 156.9), 14) is None
    a, b = (133.7, 170.2), (170.75, 156.9)
    assert flight.seconds(a, b, [45, 45, 45]) < flight.seconds(a, b) < 125


def test_the_team_hears_about_it(tmp_path):
    from gzwhelper.state import State
    from gzwhelper.team import Team
    air, said = Air(), {"f": ("Hotel 4", "Golf 3", time.time() + 40)}
    a = Team(State(tmp_path / "a.json"), G, lambda: None, link=air.link, order=lambda: said["f"])
    b = Team(State(tmp_path / "b.json"), G, lambda: None, link=air.link)
    try:
        a.start(), b.join(a.invite())
        until = time.time() + 12
        while not b.ordered() and time.time() < until:
            time.sleep(.1)
        f = b.ordered()
        assert f[:2] == ("Hotel 4", "Golf 3") and abs(f[2] - said["f"][2]) < 2
        said["f"] = None
        until = time.time() + 12
        while b.ordered() and time.time() < until:
            time.sleep(.1)
        assert b.ordered() is None
    finally:
        a.close(), b.close()


def test_a_passenger_flies_along(helper, monkeypatch):
    now = time.time()
    w, way = order(helper, now)
    w.order = w.told_order = None
    monkeypatch.setattr(helper.team, "ordered", lambda: ("Hotel 4", "Golf 3", now))
    assert helper.view()["order"]["mate"]
    play(w, now, 12, way, look=lambda i: 90)
    assert w.track.flight["to"] == GOLF


REAL = Path(__file__).parent.parent / "data" / "fixtures" / "takeoff.json"


@pytest.mark.skipif(not REAL.exists(), reason="no recorded flight on this PC")
def test_a_real_takeoff_and_a_real_walk_about():
    """2026-12-31, Base Camp to Echo 1, looking out of the side; before it two minutes on foot."""
    rows = [(t, None if h is None else (h + m[0]) % 360 if m[1] > MOVING else None) for t, h, m in json.loads(REAL.read_text()) if m and h is not None and m[2] > .35]

    def first(way, part):
        k = flight.Takeoff(way)
        return next((t for t, c in part if k.feed(t, c)), None)
    assert 3 < first(171, rows) < 20                    # 0 is the moment it left the ground
    assert all(first(way, [r for r in rows if r[0] < 0]) is None for way in range(0, 360, 10))


FIELD = pytest.mark.skipif(not (FIX / "field1.jpg").exists(), reason="no game pictures on this PC")
BASE = ("Base Camp", 133.31, 170.0)


@FIELD
def test_the_menu_tells_camp_from_field():
    from gzwhelper import screens
    see = lambda n: cv2.imread(str(FIX / n))
    assert screens.at_camp(see("camp1.jpg")) and screens.active_tab(see("camp1.jpg")) == "character"
    assert not screens.at_camp(see("field1.jpg")) and not screens.at_camp(see("field2.jpg"))
    assert screens.active_tab(see("field1.jpg")) == "character" and screens.active_tab(see("field2.jpg")) == "map"
    img = see("field1.jpg")                         # the same bar with its fourth tab open: Tasks, not Vendors
    s = img.shape[0] / 1440
    img[int(78 * s):int(87 * s)] = 0
    img[int(80 * s):int(85 * s), int((35 + 3 * 239) * s):int((35 + 4 * 239) * s)] = 255
    assert screens.active_tab(img) == "tasks"


def test_you_sat_in_a_menu_while_it_left(helper):
    w, now = helper.watcher, time.time()
    helper.state.d["places"]["base"] = list(BASE[1:])
    w.track.fix(*BASE[1:], now - 5)
    order = {"from": BASE, "to": LZ["Echo 1"], "pickup": now + 20, "at": now}
    w.order = w.told_order = order
    def sit(start, camp, secs):
        for i in range(int(secs * 10) + 1):
            w.left_camp(start + i / 10, camp)
    sit(now, False, 2)
    assert not w.track.flight                       # it is not there yet
    sit(now + 21, True, 2)
    assert not w.track.flight                       # still in camp
    sit(now + 23.1, False, 1.5)
    assert w.track.flight["to"][0] == "Echo 1" and w.order is None
    sit(now + 25, True, 1)
    assert w.track.flight                           # a flicker says nothing
    sit(now + 27, True, 4)
    assert not w.track.flight and abs(w.track.guess()["x"] - 133.31) < .01      # you did not get on
    w.order = order | {"from": LZ["Golf 3"]}
    sit(now + 33, False, 2)
    assert not w.track.flight                       # elsewhere the menu says nothing


@FIELD
def test_a_bright_sky_is_no_tab():
    from gzwhelper import screens
    see = lambda n: cv2.imread(str(FIX / n))
    assert not [n for n in ("sky1.jpg", "sky2.jpg", "sky3.jpg") if screens.at_camp(see(n))]
    assert screens.at_camp(see("camp2.jpg")) is None        # an open bag covers the last tab: no telling


def test_a_covered_bar_changes_nothing(helper):
    w, now = helper.watcher, time.time()
    w.track.fix(*BASE[1:], now - 5)
    w.order = {"from": BASE, "to": LZ["Echo 1"], "pickup": now, "at": now}
    for i in range(40):
        w.left_camp(now + i / 10, None)
    assert not w.track.flight and w.order


@FIELD
def test_your_map_says_it_already_flies(helper, ocr):
    w, now = helper.watcher, time.time()
    f = mapread.normalise(cv2.imread(str(FIX / "field2.jpg")))
    y0, y1, x0, x1 = mapread.AIR
    helper.state.d["places"]["base"] = list(BASE[1:])
    w.track.fix(*BASE[1:], now - 40)
    w.order = w.told_order = {"from": BASE, "to": LZ["Echo 1"], "pickup": now - 30, "at": now - 57}
    w.ordered(ocr, now, f[y0:y1, x0:x1])
    assert w.track.flight and abs(w.track.flight["end"] - (now + 51)) < 1
    g = w.track.guess(now)
    assert 146.45 < g["y"] < 170.0 and g["flying"]["to"] == "Echo 1"


def test_the_menu_of_base_camp_says_where_you_are(helper):
    w, st, now = helper.watcher, helper.state, time.time()
    st.d["places"]["base"] = list(BASE[1:])

    def sit(since, camp, long):
        for i in range(int(long * 10) + 1):
            w.left_camp(since + i / 10, camp)
    w.track.fix(150, 150, now - 60)
    w.leave("menu")                                         # out of the raid: the old place is gone
    sit(now + 1, True, 5)
    assert helper.placed() is None                          # still in the main menu
    w.away = None
    sit(now + 10, False, 5)
    assert helper.placed() is None                          # the menu in the field says nothing
    sit(now + 20, True, 2)
    assert helper.placed() is None
    sit(now + 30, True, 4)
    assert (helper.placed()["x"], helper.placed()["y"]) == (round(BASE[1], 2), BASE[2])
    w.track.fix(133.0, 170.5, now + 40)                     # a real map look is better and stays
    sit(now + 41, True, 5)
    assert round(w.track.guess(now + 47)["x"], 1) == 133.0
    w.track.fly(*BASE[1:], now + 50, 90, LZ["Echo 1"], guess=True)
    sit(now + 51, True, 5)
    assert w.track.flight


def test_the_menu_at_an_outpost_of_yours_is_not_base_camp(helper):
    w, st, now = helper.watcher, helper.state, time.time()
    st.d["places"]["base"] = list(BASE[1:])
    st.d["outposts"]["Bearcat"] = {"v": 2, "x": 153.86, "y": 167.89, "owner": "yours", "at": now, "until": None}
    w.away = None

    def sit(since):
        for i in range(51):
            w.left_camp(since + i / 10, True)
    w.track.fix(153.9, 167.9, now)
    sit(now + 1)
    assert w.track.guess(now + 7)["x"] == 153.9             # both menus have all seven tabs
    w.track.fix(160.0, 150.0, now + 10)
    sit(now + 11)
    assert round(w.track.guess(now + 17)["x"], 1) == round(BASE[1], 1)      # far from every outpost: base camp after all
    w.track.fix(153.9, 167.9, now + 20)
    w.track.lose()                                          # you flew home without it noticing: that you were at the outpost says nothing now
    sit(now + 21)
    assert round(w.track.guess(now + 27)["x"], 1) == round(BASE[1], 1)


def relayed(tmp_path, position):
    """Cache Report IV: Gunny marks the first cache and relays the next one when that is done."""
    import json as js
    from gzwhelper import app
    from gzwhelper.quests import FORM
    spots = [(154.75, 171.22), (153.06, 170.87), (152.12, 169.6), (154.39, 168.97)]
    h = app.Helper(state_path=tmp_path / "s.json")
    h.details.want, h.details.folder = lambda ids: None, tmp_path
    h.details.memory.pop("cache-report-iv", None)
    saved = {"v": FORM, "spots": [{"x": x, "y": y, "exact": True, "text": "Locate the cache and report back to Gunny", "n": n} for n, (x, y) in enumerate(spots, 1)],
             "steps": [], "items": [], "caps": [], "at": None, "build": h.details.build}
    (tmp_path / "cache-report-iv.json").write_text(js.dumps(saved), "utf8")         # as an older version saved it
    h.state.see_tasks({"cache-report-iv": "active"})
    h.watcher.track.fix(*position, time.time())
    return h, spots


def test_caches_that_open_one_by_one_are_visited_in_that_order(tmp_path):
    h, spots = relayed(tmp_path, (154.4, 168.9))            # right beside the last one
    way = lambda: [(p["x"], p["y"]) for p in next(s for s in h.view()["plan"]["stops"] if "cache-report-iv" in s["tasks"])["route"] if not p["been"]]
    assert way() == spots
    h.view()
    h.state.d["trip"]["order"] = [list(p) for p in spots[::-1]]                      # a trip that was already under way the wrong way round
    h.plan_key = None
    assert way() == spots


def test_the_message_ticks_the_next_cache(tmp_path):
    h, spots = relayed(tmp_path, (154.4, 168.9))
    steps, g = h.steps_of("cache-report-iv"), {"task": "cache-report-iv", "text": "Locate the cache and report back to Gunny", "twin": True}
    at = lambda p, off=10, lost=False: {"x": p[0], "y": p[1], "off": off, "lost": lost}
    assert h.progress.which(g, steps, None)["n"] == 1                               # even without knowing where you are
    assert h.progress.which(g, steps, at(spots[3], off=300))["n"] == 1
    assert h.progress.which(g, steps, at(spots[1]))["n"] == 2                        # surely at the second: the first message was missed
    h.progress.mark(h.progress.which(g, steps, None), "notice")
    assert h.progress.which(g, steps, None)["n"] == 2


def test_the_vendors_words_say_whether_places_open_one_by_one():
    from gzwhelper.quests import steps
    q = {"objectives": [{"description": "Recon the house", "visible": True, "condition_type": "Reach", "positions": [{"map_px": [2000 + 300 * i, 1300], "property": "AreaCenter"}]} for i in range(3)]}
    after = lambda said: [s.get("after", []) for s in steps(q | {"accept_message": said})]
    assert after("I've marked the first one. Take care of it, and I'll relay the rest to you as you go.") == [[], [1], [1, 2]]
    assert after("I'll mark each point of interest on your tactical map.") == after("I'll relay more info once you get in.") == [[], [], []]
