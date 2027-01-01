"""Reading your Tasks while you scroll fast, and the two lists on the left of the map."""
import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import app, readers
from gzwhelper.match import TaskMatcher
from gzwhelper.ocr import Ocr

ROOT = Path(__file__).resolve().parent.parent
G = json.loads((ROOT / "data/guide.json").read_text("utf8"))
M = TaskMatcher(G["tasks"])


def side(*names, full=True):
    r, y = [{"t": "Hideout Tasks", "x": 83, "y": 181}, {"t": "Proof of Concept", "x": 140, "y": 218}, {"t": "IN PROGRESS", "x": 140, "y": 241}, {"t": "Long-Term Contracts", "x": 84, "y": 337}], 370
    for n, s in names:
        r += [{"t": n, "x": 139, "y": y}, {"t": s, "x": 140, "y": y + 23}]
        y += 57
    r += [{"t": "Weather Forecast", "x": 82, "y": 866}] if full else []
    return [dict(a, s=1.0, x2=a["x"] + 100, y2=a["y"] + 17) for a in r]


FIVE = [("Lab Assistant III", "IN PROGRESS"), ("Mysterious Justice II", "IN PROGRESS"), ("Mysterious Justice VII", "IN PROGRESS"), ("Friendly Conveyance", "IN PROGRESS"), ("Mysterious Justice IV", "IN PROGRESS")]


def test_what_the_map_lists_leave_out():
    look = lambda r: readers.read_map_lists(r, M, "CSI").get("contracts")
    assert look(side(*FIVE))[1:] == (False, False)                       # five accepted: there may be more
    assert look(side(*FIVE[:4], ("Cutbacks", "AVAILABLE")))[1:] == (True, False)
    assert look(side(*FIVE[:3]))[1:] == (True, True)
    assert look(side(*FIVE[:2], ("M8sxxer", "IN PROGRESS"))) is None     # a name that cannot be read: says nothing
    assert look(side(*FIVE[:3], full=False)) is None


def test_a_contract_missing_from_the_map_is_let_go(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    st, kind = h.state, {"mysterious-justice": "contracts", "lab-assistant-iii": "contracts"}
    st.see_tasks({"mysterious-justice": "active", "lab-assistant-iii": "active", "plan-b": "active"}, 100)
    short, full = (readers.read_map_lists(side(*l), M, "CSI") for l in (FIVE[:2], FIVE))
    for at in (200, 202, 204, 206):
        assert st.see_lists(full, kind, at) == []
    assert st.see_lists(short, kind, 210) == [] and st.see_lists(short, kind, 210.5) == [] and st.see_lists(short, kind, 212) == []
    assert st.see_lists(short, kind, 214) == ["mysterious-justice"] and st.status("mysterious-justice") == "off"
    assert st.status("lab-assistant-iii") == "active" and st.status("plan-b") == "active"


@pytest.mark.skipif(not (ROOT / "data/fixtures/map1.png").exists(), reason="no picture on this PC")
def test_the_lists_on_a_real_map():
    rows = readers.lines(Ocr(), cv2.imread(str(ROOT / "data/fixtures/map1.png")), readers.MAP_LISTS)
    got = readers.read_map_lists(rows, M, "CSI")
    assert got["hideout"] == ({"proof-of-concept": "active", "technical-foundation": "available"}, True, False)
    assert list(got["contracts"][0]) == ["lab-assistant-iii", "mysterious-justice-ii", "timber", "chopping-blocks", "mysterious-justice-vii"] and got["contracts"][1:] == (True, False)


def test_a_quick_flick_through_the_list_is_enough(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    w, st = h.watcher, h.state
    w.ocr = Ocr()
    sizes = {r: [t for t, v in G["tasks"].items() if v["region"] == r and len(M.whole.get(t.replace("-", ""), [t])) == 1 and M.find(v["name"].upper(), None, r) == t and len(v["name"]) < 24][:9] for r in ("Sawmill", "YBL1", "Pha Lang Airfield")}
    y, tall = 60, np.full((5200, 2560, 3), 18, np.uint8)
    put = lambda t, x, y, k=.8: cv2.putText(tall, t, (x, y), cv2.FONT_HERSHEY_SIMPLEX, k, (235, 235, 235), 2, cv2.LINE_AA)
    put("ACTIVE TASKS", 66, y)
    for r, ids in sizes.items():
        y += 60
        put(f"{r} Region ({len(ids)})", 81, y, .7)
        for t in ids:
            y += 100
            put(G["tasks"][t]["name"].upper(), 185, y - 20), put("IN PROGRESS", 655, y - 6, .7)
    for n in ("PLAN B", "MIRE JOB", "LAST FLIGHT"):
        y += 100
        put(n, 169, y - 20), put("FAILED", 704, y - 6, .7)
    st.d["faction"] = "CSI"
    mine = {t for l in sizes.values() for t in l}
    t0 = time.time() - 30
    st.see_tasks({t: "active" for t in mine} | {"bad-batch-vii": "active", "mysterious-justice": "active"}, t0 - 9000)
    for i, top in enumerate([*range(0, y - 1150, 430), y - 1150]):        # 430 pixels between two pictures: the whole list in a second
        frame = np.zeros((1440, 2560, 3), np.uint8)
        frame[150:1405] = tall[top:top + 1255]
        w.rolling(frame, t0 + i * .1)
    kept = len(w._roll)
    while w.unroll():
        pass
    assert kept >= 6 and st._scroll["full"], (kept, st._scroll, {k: (g["n"], len(g["ids"]), g["odd"]) for k, g in st._lists.items()})
    assert st.status("bad-batch-vii") is None and st.status("mysterious-justice") is None
    assert all(st.status(t) == "active" for t in mine - {"plan-b", "mire-job", "last-flight"})


def test_the_quick_planner_finds_the_same_walks():
    import random
    from gzwhelper import planner as p
    r = random.Random(5)
    spot = lambda: {"x": round(r.uniform(130, 160), 2), "y": round(r.uniform(130, 160), 2)}
    for _ in range(60):
        stops = []
        for _ in range(r.randint(11, 16)):
            t, m = r.choice("abcd"), r.randint(1, 4)
            stops.append(spot() | {"steps": {t: [m]}, "after": {t: [q for q in range(1, m) if r.random() < .5]}})
        start, exits = spot(), [spot() for _ in range(5)]
        length = lambda o: p.dist(start, o[0]) + sum(p.dist(a, b) for a, b in zip(o, o[1:])) + min(p.dist(o[-1], z) for z in exits)
        want = p.in_order(p.shortest(start, stops, exits)[0], length)
        for _ in range(2):                                       # worked out, and remembered
            got, l = p.by_hand(start, stops, exits)
            assert [id(s) for s in got] == [id(s) for s in want] and l == length(want)
