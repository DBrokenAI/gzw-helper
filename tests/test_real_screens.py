"""Checks the readers against real pictures of the game (kept in data/fixtures)."""
import json
from pathlib import Path

import cv2
import pytest

from gzwhelper import mapread, readers, screens
from gzwhelper.match import ItemMatcher, TaskMatcher
from gzwhelper.ocr import Ocr
from gzwhelper.watcher import Watcher
from gzwhelper.state import State

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "data" / "fixtures"
pytestmark = pytest.mark.skipif(not (FIX / "map1.png").exists(), reason="no game pictures on this PC")


@pytest.fixture(scope="session")
def kit():
    g = json.loads((ROOT / "data" / "guide.json").read_text("utf8"))
    return g, Ocr(), TaskMatcher(g["tasks"]), ItemMatcher(g["items"])


@pytest.mark.parametrize("n", range(1, 9))
def test_position(kit, n):
    f = cv2.imread(str(FIX / f"map{n}.png"))
    assert screens.active_tab(f) == "map"
    r = mapread.read_map(kit[1], f)
    if n == 5:      # you are outside the visible part: must not guess
        assert r["position"] is None
    else:
        assert abs(r["position"][0] - 133.6) < 0.4 and abs(r["position"][1] - 170.1) < 0.4


def test_tasks_on_map(kit):
    rows = readers.lines(kit[1], cv2.imread(str(FIX / "map1.png")), readers.MAP_TASKS)
    assert readers.read_task_list(rows, kit[2]) == {
        "proof-of-concept": "active", "technical-foundation": "available", "lab-assistant-iii": "active",
        "mysterious-justice-ii": "active", "timber": "available", "chopping-blocks": "available",
        "mysterious-justice-vii": "available"}


def test_locker_never_overcounts(kit):
    want = {"IMSI Catcher": 2, "Bone Density Stimulant": 1, "Bromopyridine": 2, "Human Growth Hormone": 1, "Methanol": 1,
            "Analog Indicator": 3, "Civilian Software": 1, "Graphics Card": 2, "Mechanical Parts": 1, "Military Software": 1,
            "Multimeter": 2, "PC Fan": 3, "Plastics": 2, "Plumbing Parts": 1, "RAM": 1, "Refrigerant": 1, "Steel": 5}
    f = cv2.imread(str(FIX / "locker1.png"))
    assert screens.active_tab(f) == "character" and readers.locker_open(f)
    got = {kit[0]["items"][k]["name"]: v for k, v in readers.read_locker(kit[1], f, kit[3])[0].items()}
    assert set(got) == set(want)
    assert all(got[k] <= want[k] for k in want) and sum(got[k] == want[k] for k in want) >= 16


def test_watcher_end_to_end(kit, tmp_path):
    g, ocr, tm, im = kit
    w = Watcher(g, State(tmp_path / "s.json"), tm, im, tmp_path)
    w.ocr = ocr
    m, l = cv2.imread(str(FIX / "map7.png")), cv2.imread(str(FIX / "locker1.png"))
    assert not w.look(m, 100) and w.look(m, 101)      # waits for the picture to settle
    assert not w.look(m, 110)                         # unchanged: no repeat work
    assert not w.look(l, 120) and w.look(l, 121)
    again = State(tmp_path / "s.json")
    assert again.d["faction"] == "CSI" and again.d["position"]["x"] == pytest.approx(133.6, abs=.3)
    assert again.status("lab-assistant-iii") == "active" and again.stock()["item-steel"] == 5


def test_places_come_from_your_map(kit):
    from gzwhelper.planner import Planner
    g, ocr, _, _ = kit
    st = State(ROOT / "data" / "none.json")
    regions = {t["region"] for t in g["tasks"].values()}
    for n in (6, 7):
        f = cv2.imread(str(FIX / f"map{n}.png"))
        rows = readers.lines(ocr, f, readers.MAP_VIEW)
        st.see_places(readers.read_places(rows, mapread.read_scale(ocr, f), g["lz"], regions))
    print(st.d["places"])
    p = Planner(g)
    p.learn(st.d["places"])
    s = p.plan({"lab-assistant-iii": "active"}, {"x": 133.6, "y": 170.1}, {})["stops"][0]
    assert s["lz"]["name"] == "Foxtrot 1" and s["lz"]["state"] == "open"
    assert abs(s["x"] - 161) < 1.5 and abs(s["y"] - 169) < 1.5
    # the map data and your own map agree on where every zone is
    at = {z["name"]: z for z in g["lz"]}
    assert all(abs(at[n]["x"] - x) < .4 and abs(at[n]["y"] - y) < .4 for n, (x, y) in st.d["places"]["lz"].items())


def test_red_circles_on_the_map():
    """Drawn onto real maps, to cover other places and zoom levels."""
    import cv2
    from gzwhelper import mapread
    for n, scale in ((1, dict(ax=.0735967, bx=76.7636, ay=-.0736149, by=196.4653)), (2, dict(ax=.0301665, bx=109.3087, ay=-.0301486, by=188.161))):
        f = cv2.imread(f"data/fixtures/map{n}.png")
        assert mapread.find_zones(f, scale) == []           # Ground Zero and icons are not fights
        veil = f.copy()
        cv2.circle(veil, (1000, 1100), round(2.05 / scale["ax"]), (30, 20, 210), -1)
        z = mapread.find_zones(cv2.addWeighted(veil, .3, f, .7, 0), scale)
        assert len(z) == 1
        assert abs(z[0][0] - (scale["ax"] * 1000 + scale["bx"])) < .4 and abs(z[0][1] - (scale["ay"] * 1100 + scale["by"])) < .4


def test_tasks_screen(kit):
    g, ocr, tm, _ = kit
    who = tm, "CSI", {t["region"] for t in g["tasks"].values()}
    pic = lambda n: cv2.imread(str(FIX / f"{n}.png"))
    a = readers.read_tasks_tab(readers.lines(ocr, pic("tasks1"), readers.TASK_LIST), *who)
    assert [g["tasks"][k]["name"] for k, v in a.items() if v == "done"] == ["Unresponsive"] and sorted(a.values()) == ["done"] + ["failed"] * 11
    b = readers.read_tasks_tab(readers.lines(ocr, pic("tasks2"), readers.TASK_LIST), *who)
    assert sorted(b.values()) == ["available"] * 10 + ["seen"]           # the last row is cut off
    assert readers.read_task_panel(readers.lines(ocr, pic("tasks2"), readers.TASK_PANEL), *who) == {
        "task": "proof-of-concept", "status": "active",
        "goals": [["Filtration & Processing", 0, 1], ["Extraction & Reaction", 0, 3], ["Heat Control", 0, 1], ["", 0, 1]]}


def test_hideout_cards(kit, tmp_path):
    g, ocr, tm, im = kit
    w = Watcher(g, State(tmp_path / "s.json"), tm, im, tmp_path)
    want = {"hideout1": ("chem-lab-heat-source", {"Steel": [5, 3], "Construction Material": [0, 2], "Wood": [0, 1]}),
            "hideout2": ("chem-lab-extraction-vessel", {"Steel": [5, 1], "Copper": [0, 1], "Plumbing Parts": [1, 1], "Analog Indicator": [3, 1]}),
            "hideout4": ("support-power", {"Steel": [5, 1], "Mechanical Parts": [1, 1], "Motor Oil": [0, 1], "Dynamo": [0, 1]})}
    for n, (station, parts) in want.items():
        c = readers.read_station(readers.lines(ocr, cv2.imread(str(FIX / f"{n}.png")), readers.STATION), w.parts, w.stations)
        assert c["station"] == station and c["level"] == 1 and c["complete"]
        assert {g["items"][k]["name"]: v for k, v in c["parts"].items()} == parts


def test_real_fight_and_outposts(kit):
    g, ocr, _, _ = kit
    f = cv2.imread(str(FIX / "conflict1.png"))
    s = mapread.read_scale(ocr, f)
    (x, y, r), = mapread.find_zones(f, s)
    assert abs(x - 164.9) < .3 and abs(y - 166.8) < .3 and abs(r - 2.1) < .3
    names = [z["name"] for z in g["lz"]] + list({t["region"] for t in g["tasks"].values()})
    o = readers.read_outposts(f, readers.lines(ocr, f, readers.MAP_VIEW), s, names)
    assert {n: v[2] for n, v in o.items()} == {
        "Bearcat": "enemy", "Thor": "enemy", "Falcon": "enemy", "Argos": "yours", "Tomahawk": "yours", "Atlas": "yours",
        "Lancer": "neutral", "Walker": "neutral", "Panther": "neutral"}
    assert o["Argos"][3] == 29 * 60 + 22


def test_town_names_stand_where_your_map_prints_them(kit):
    g, ocr, _, _ = kit
    f = cv2.imread(str(FIX / "conflict1.png"))
    got = readers.read_places(readers.lines(ocr, f, readers.MAP_VIEW), mapread.read_scale(ocr, f), g["lz"], set(g["regions"]))["region"]
    assert len(got) >= 3
    assert all(abs(g["regions"][n]["x"] - x) < .3 and abs(g["regions"][n]["y"] - y) < .3 for n, (x, y) in got.items())
