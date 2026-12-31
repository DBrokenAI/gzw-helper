"""Every step of every quest: in order, at the place the game itself marks."""
import copy
import json
from math import hypot
from pathlib import Path

import pytest

from gzwhelper.build_data import cell
from gzwhelper.corrections import WRONG, correct
from gzwhelper.planner import Planner
from gzwhelper.quests import steps

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "data" / "fixtures"
G = correct(json.loads((ROOT / "data" / "guide.json").read_text("utf8")))
raw = pytest.mark.skipif(not (FIX / "quests_raw.json").exists(), reason="no quest data on this PC")


def at(x, y=1000, kind="AreaCenter"):
    return {"map_px": [x, y], "property": kind}


def goal(text, places=(), parts=(), kind="InteractWithObject"):
    return {"visible": True, "description": text, "condition_type": kind, "positions": list(places), "sub_objectives": list(parts)}


def brief(q, bad=()):
    return [(s["text"], s.get("x"), s.get("exact")) for s in steps(q, bad)]


X = lambda px: cell(px, 1000)["x"]


def test_an_exact_point_must_lie_in_its_area():
    near, far = at(1010, kind="SpawnPos"), at(2000, kind="SpawnPos")
    assert brief({"objectives": [goal("A", [at(1000), near])]}) == [("A", X(1010), True)]
    assert brief({"objectives": [goal("A", [at(1000), far])]}) == [("A", X(1000), False)]
    assert brief({"objectives": [goal("A", [far])]}) == [("A", X(2000), True)]           # nothing says otherwise
    assert brief({"objectives": [goal("A", [at(1000), at(5000, kind="TriggerTransform.Scale3D")])]}) == [("A", X(1000), False)]


def test_swapped_points_are_put_right():
    q = {"objectives": [goal("A", [at(1000), at(2010, kind="P")]), goal("B", [at(2000), at(1010, kind="P")])]}
    assert brief(q) == [("A", X(1010), True), ("B", X(2010), True)]


def test_pick_up_comes_before_bringing_and_every_step_is_named():
    q = {"objectives": [goal("Bring", [at(3000)], [goal("Pick up", [at(1000)])]), goal("Report", kind="HandOver")]}
    s = steps(q)
    assert [(x["text"], x["n"]) for x in s] == [("Pick up", 1), ("Bring", 2), ("Report", 3)] and "x" not in s[2]


def test_a_quest_without_places_uses_its_own_mark():
    q = {"location": dict(at(1500), radius=2200.0), "objectives": [goal("Sabotage")]}
    s = steps(q)
    assert (s[0]["x"], s[0]["exact"], s[0]["r"]) == (X(1500), False, .23)


@raw
def test_the_marks_in_the_game_are_where_we_say():
    quests, marks = json.loads((FIX / "quests_raw.json").read_text("utf8")), json.loads((FIX / "quest_marks.json").read_text("utf8"))
    ours = []
    for q in quests.values():
        if (q.get("location") or {}).get("map_px"):
            ours.append(cell(*q["location"]["map_px"]))
        ours += [s for s in steps(q) if "x" in s]
    off = [min(hypot(s["x"] - x, s["y"] - y) for s in ours) * 97.5 for _, x, y in marks]
    assert len(off) >= 30 and max(off) < 45, off


@raw
def test_every_step_of_every_quest():
    quests, placed = json.loads((FIX / "quests_raw.json").read_text("utf8")), 0
    assert len(quests) == 456
    for t, q in quests.items():
        said, s = [], steps(q, WRONG.get(t, ()))

        def walk(objs):
            for o in objs or []:
                if o.get("visible") and o.get("description") and not (o["condition_type"] == "EmptyObjective" and any(p.get("visible") and p.get("description") for p in o["sub_objectives"])):
                    said.append(o["description"])
                walk(o["sub_objectives"])
        walk(q["objectives"])
        assert {x["text"].split(" (one of ")[0] for x in s} == set(said), t                       # no step lost
        assert [x["n"] for x in s] == sorted(x["n"] for x in s)
        for x in s:
            if "x" in x:
                assert 100 < x["x"] < 220 and 90 < x["y"] < 190, (t, x)
                assert hypot(x["x"] - 170.97, x["y"] - 139.01) > .1, t                             # the junk point 42 quests share
                assert not any(hypot(x["x"] - a, x["y"] - b) < .1 for a, b in WRONG.get(t, ())), t
        placed += any("x" in x for x in s)
        here = q.get("location") or {}
        assert not here.get("radius") or any("x" in x for x in s), t                               # the game marks it, so do we
    assert placed >= 415


def test_loot_found_anywhere_never_pulls_the_trip():
    g = copy.deepcopy(G)
    ex = {"mysterious-justice-ii": {"spots": [], "steps": [], "items": [{"tables": {b: 1 for b in g["boxes"]["tables"][:4]}, "loose": [], "enemies": []}]}}
    plan = Planner(g).plan({"mysterious-justice-ii": "active", "combat-sweep": "active"}, None, {}, ex)
    kinds = {x["kind"] for s in plan["stops"] for u in [s, *s["then"]] for x in u["goals"]}
    assert kinds == {"goal"}
    assert {x["kind"] for s in Planner(g).plan({"mysterious-justice-ii": "active"}, None, {}, ex)["stops"] for x in s["goals"]} == {"hunt"}


def test_old_guide_data_gets_the_marks_too():
    assert G["tasks"]["bad-batch-v"]["spots"] and hypot(G["tasks"]["bad-batch-v"]["spots"][0]["x"] - 131.77, G["tasks"]["bad-batch-v"]["spots"][0]["y"] - 143.84) < .05
    assert not G["tasks"]["mysterious-justice-ii"]["spots"]                                        # nothing in the game marks it
