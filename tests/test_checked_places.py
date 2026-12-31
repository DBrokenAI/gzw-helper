"""Places the game leaves out, the order of steps, and how sure the page says it is."""
import json
from pathlib import Path

import pytest

from gzwhelper.corrections import WRONG
from gzwhelper.places import PLACES, settle, sure
from gzwhelper.planner import in_order
from gzwhelper.quests import Details, steps
from test_steps import at, goal

ROOT = Path(__file__).resolve().parent.parent
GUIDE = json.loads((ROOT / "data" / "guide.json").read_text("utf8")) if (ROOT / "data" / "guide.json").exists() else None
RAW = ROOT / "data" / "fixtures" / "raw_quests.json"
have = pytest.mark.skipif(not RAW.exists() or not GUIDE, reason="no quest data on this PC")
MARK = {"visible": False, "description": None, "condition_type": "MapMarker", "positions": [at(3000)], "sub_objectives": []}


@pytest.fixture(scope="module")
def all_steps():
    raw = json.loads(RAW.read_text("utf8"))
    return {t: settle(t, steps(q, WRONG.get(t, ()))) for t, q in raw.items()}


def test_the_general_mark_is_never_sold_as_the_place_of_a_step():
    s = steps({"objectives": [MARK, goal("Investigate the depot"), goal("Locate the laptop", [at(1000, kind="SpawnPos")])]})
    assert s[0]["mark"] and not s[0]["exact"] and sure(s[0]) == "mark"
    assert "mark" not in s[1] and sure(s[1]) == "one" and sure(s[1], [(s[1]["x"] + .5, s[1]["y"])]) == "checked"
    assert sure({"x": 1, "y": 1, "src": "map"}, [(1, 1)]) == "wiki" and sure({"x": 1, "y": 1, "src": "twin"}) == "twin"
    s = steps({"objectives": [goal("Search")], "location": {"map_px": [1000, 1000]}})
    assert s[0]["mark"]


def test_a_later_step_waits_for_the_one_before():
    s = steps({"objectives": [goal("Investigate", [at(1000)]), goal("Locate the key", [at(2000)]), goal("Locate the box", [at(3000)])]})
    assert [x.get("after", []) for x in s] == [[], [1], [1]]           # the two of one kind are open together
    stop = lambda n, after: {"steps": {"q": [n]}, "after": {"q": after}, "x": n}
    assert [p["x"] for p in in_order([stop(2, [1]), stop(1, [])])] == [1, 2]


def test_the_games_own_area_stays():
    own = {"text": "Investigate the Khamhao Rice Depot", "n": 1, "x": 150, "y": 150, "exact": False, "r": 1}
    assert settle("like-a-boss-kapteis-glock-17", [own]) == [own]
    assert settle("some-other-quest", [own]) == [own]


@have
def test_kaptei_starts_at_the_rice_depot(all_steps):
    a, b, _, c, _ = all_steps["like-a-boss-kapteis-glock-17"]
    assert (a["x"], a["y"]) == (134.18, 131.60) and a["marks"] == [[137.81, 144.08]]        # the game ticks it off at its mark
    assert (int(b["x"]), int(b["y"])) == (130, 150) and b["after"] == [1]
    assert (int(c["x"]), int(c["y"])) == (135, 137) and 2 in c["after"]


@have
@pytest.mark.parametrize("tid", PLACES)
def test_every_checked_place_is_used(all_steps, tid):
    for start, (x, y), r, src in PLACES[tid]:
        assert any(s["text"].replace("\u2019", "'").startswith(start) and (s.get("x"), s.get("y")) == (x, y) and s["src"] == src and s["exact"] == (not r) for s in all_steps[tid]), start


@have
def test_every_step_you_must_go_to_has_a_place_or_says_so(all_steps):
    raw, bad = json.loads(RAW.read_text("utf8")), []
    go = {"InteractWithObject", "InteractWithIntel", "PickUpItem", "MoveToPosition"}

    def kinds(objs):
        for o in objs or []:
            yield o.get("description"), o["condition_type"]
            yield from kinds(o.get("sub_objectives"))
    for t, l in all_steps.items():
        k = dict(kinds(raw[t]["objectives"]))
        bad += [(t, s["text"]) for s in l if "x" not in s and k.get(s["text"]) in go and not s.get("note")]
    assert not bad


@have
def test_no_exact_spot_lies_off_the_map(all_steps):
    assert len(all_steps) == 456
    assert all(100 < s["x"] < 225 and 95 < s["y"] < 185 for l in all_steps.values() for s in l if "x" in s)


def test_other_quests_are_fetched_slowly_and_completed_when_needed(tmp_path):
    asked = []

    def get(path):
        asked.append(path)
        return {"objectives": [goal("Go", [at(1000)])]} if path.startswith("quests/") else []
    guide = {"loot_build": "b", "tasks": {"a": {"zi": "za", "hand": [{"slug": "is-quest-x"}]}}}
    d = Details(guide, tmp_path, get=get)
    d.fetch("a", part=True)
    assert asked == ["quests/za"] and d.ready("a", True) and not d.ready("a")
    d.want(["a"])
    assert d.wanted == ["a"]


def test_misleading_steps_say_so():
    from gzwhelper.places import NOTES
    for tid in ("sunken-hope", "unprotected-lab-rat-quest-28", "unprotected-lab-rat-quest-28c"):
        text = NOTES[tid][0][0]
        assert settle(tid, [{"text": text + " x", "n": 1, "x": 1, "y": 2, "exact": True}])[0]["note"] == NOTES[tid][0][1]


def test_a_box_you_need_twice_is_two_stops(tmp_path):
    """Viper: secure the drop-off box, fetch the briefcase at Na Xieng Farms, bring it back to the same box."""
    from gzwhelper import app
    h, tid = app.Helper(state_path=tmp_path / "s.json"), "like-a-boss-vipers-1911-c"
    if not h.details.load(tid):
        pytest.skip("needs the quest details")
    h.state.see_tasks({tid: "active"})
    trip = next(s for s in h.view()["plan"]["stops"] if tid in s["tasks"])
    visits = [(p["ns"][tid] if "ns" in p else None, round(p["x"])) for p in trip["route"] if tid in p["tasks"] and round(p["x"]) not in (178, 192)]      # those two are the code
    assert visits == [(None, 187), ([2], 177), (None, 185), ([4], 177)]
    for g in (g for g in h.known(tid)["spots"] if g["n"] in (1, 2)):
        h.progress.mark(dict(g, task=tid), "map")
    left = [p["ns"][tid] for s in h.view()["plan"]["stops"] for p in s["route"] if tid in p["tasks"] and not p["been"] and "ns" in p]
    assert left == [[4]]                # done there once is not done there twice


def code_trip(tmp_path, tid):
    from gzwhelper import app
    h = app.Helper(state_path=tmp_path / "s.json")
    if not h.details.load(tid):
        pytest.skip("needs the quest details")
    h.state.see_tasks({tid: "active"})
    return h


def test_you_get_the_code_before_the_door(tmp_path):
    h, tid = code_trip(tmp_path, "like-a-boss-vipers-1911-c"), "like-a-boss-vipers-1911-c"
    way = lambda: [(round(p["x"]), round(p["y"])) for p in next(s for s in h.view()["plan"]["stops"] if tid in s["tasks"])["route"] if not p["been"]]
    stops = way()
    assert {(192, 155), (178, 153), (185, 166)} <= set(stops) and max(stops.index((192, 155)), stops.index((178, 153))) < stops.index((185, 166))
    spots = h.known(tid)["spots"]
    first = dict(next(s for s in spots if s.get("code")), task=tid)
    h.progress.mark(first, "you")
    assert (192, 155) not in way() and (178, 153) in way()
    h.progress.forget_codes()                       # another raid, maybe another server
    assert (192, 155) in way()
    h.progress.mark({"task": tid, "text": next(s for s in spots if s["n"] == 3)["text"]}, "map")
    assert not {(192, 155), (178, 153)} & set(way())        # through the door: the code is of no use any more
    assert not any(s.get("code") for s in h.details.load(tid)["spots"])     # the game's own steps stay as they are


def test_brokers_notes_come_before_the_mansion(tmp_path):
    h, tid = code_trip(tmp_path, "like-a-boss-brokers-m9a1"), "like-a-boss-brokers-m9a1"
    spots = h.known(tid)["spots"]
    assert sum(bool(s.get("code")) for s in spots) == 4 and not [s for s in spots if s["n"] == 3]
    for s in h.view()["plan"]["stops"]:
        seen = [{g["n"] for g in s["goals"] + [g for u in s["then"] for g in u["goals"]] if abs(g["x"] - p["x"]) < .8 and abs(g["y"] - p["y"]) < .8} for p in s["route"]]
        doors = [i for i, n in enumerate(seen) if 1 in n]
        notes = [i for i, n in enumerate(seen) if any(k < 1 for k in n)]
        assert not doors or not notes or max(notes) < min(doors)
