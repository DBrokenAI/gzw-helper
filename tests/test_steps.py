"""Every step of every quest: in order, at the place the game itself marks."""
import copy
import json
from math import hypot
from pathlib import Path

import pytest

from gzwhelper.build_data import cell
from gzwhelper.corrections import WRONG, correct
from gzwhelper.planner import Planner, in_order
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


@raw
def test_the_tankers_stand_in_the_circles_of_the_game():
    """Seen on the user's own map on 2026-12-31: the first one ticked at 178, 156, the line going on to 189, 161."""
    q = json.loads((FIX / "quests_raw.json").read_text("utf8"))["a-single-drop"]
    for got in (steps(q), G["tasks"]["a-single-drop"]["spots"]):
        assert [(int(s["x"]), int(s["y"])) for s in got] == [(178, 156), (189, 161)]
    assert steps(q)[0]["old"] == [182.25, 156.78] and steps(q)[0]["marks"] == [[178.08, 156.71]]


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
    def areas(objs):
        for o in objs or []:
            ours.extend(cell(*p["map_px"]) for p in o["positions"] if p["property"] == "AreaCenter")
            areas(o["sub_objectives"])
    for q in quests.values():
        if (q.get("location") or {}).get("map_px"):
            ours.append(cell(*q["location"]["map_px"]))
        ours += [s for s in steps(q) if "x" in s]
        areas(q["objectives"])                          # the game draws these, also where the thing itself is elsewhere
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


def test_all_steps_of_a_quest_share_a_trip():
    t = "a-single-drop"
    plan = Planner(G).plan({t: "active", "combat-sweep-vi": "active"}, None, {})
    route = next(s["route"] for s in plan["stops"] if t in [x for p in s["route"] for x in p["tasks"]])
    assert {(int(p["x"]), int(p["y"])) for p in route if t in p["tasks"]} == {(178, 156), (189, 161)}
    # also on the trip you already hold with only its first step
    p = Planner(G)
    trip = p.plan({t: "active"}, None, {})["stops"][0]
    keep = p.hold(trip) | {"at": 0}
    for s in keep["stops"]:
        s["goals"] = [g for g in s["goals"] if "first" in g["text"]]
    keep["stops"], keep["order"] = [s for s in keep["stops"] if s["goals"]], keep["order"][:1]
    again = p.plan({t: "active"}, None, {}, keep=keep)["stops"][0]
    assert again["held"] and {(int(x["x"]), int(x["y"])) for x in again["route"]} == {(178, 156), (189, 161)}


def test_you_pick_it_up_before_you_bring_it():
    q = {"objectives": [goal("Bring", [at(3000)], [goal("Pick up", [at(1000)])])]}
    s = steps(q)
    assert s[1]["after"] == [1] and "after" not in s[0]
    a, b = ({"x": g["x"], "y": g["y"], "steps": {"t": [g["n"]]}, "after": {"t": g.get("after", [])}} for g in s)
    assert in_order([b, a]) == [a, b] and in_order([a, b]) == [a, b]


def test_you_report_after_you_looked():
    s = [x for x in steps({"objectives": [goal("Investigate", [at(1000)]), goal("Report Findings", [at(1200)])]}) if "x" in x]
    assert "after" not in s[0] and s[1]["after"] == [1]
    if (FIX / "quests_raw.json").exists():
        s = [x for x in steps(json.loads((FIX / "quests_raw.json").read_text("utf8"))["a-single-drop"]) if "x" in x]
        assert not any("after" in x for x in s)                         # the tankers can go in any order


def test_the_route_does_not_run_back_and_forth():
    """The user's own trip on 2026-12-31: standing between two stops, sent away from the nearest."""
    from gzwhelper.planner import steady
    pts = [(182.25, 156.78), (179.48, 154.38), (181.18, 159.16), (183.06, 158.04), (178.18, 161.42), (177.55, 162.28), (177.49, 160.33), (176.98, 158.61), (174.54, 158.42), (173.36, 155.6)]
    P = [{"x": x, "y": y, "steps": {"p": [n]}, "after": {}} for n, (x, y) in enumerate(pts)]
    P[7]["after"] = {"p": [1]}                                           # the package, before the place it goes to
    pos, out = {"x": 182.06, "y": 158.98}, [{"x": 174.4, "y": 153.7}]
    d = lambda a, b: hypot(a["x"] - b["x"], a["y"] - b["y"])
    ln = lambda o: d(pos, o[0]) + sum(map(d, o, o[1:])) + d(o[-1], out[0])
    best = in_order(P, ln)
    assert ln(best) < 29 < ln(P) and best.index(P[1]) < best.index(P[7])
    got = steady(pos, best, pts, out)
    assert got.index(P[1]) < got.index(P[7]) and [p for p in got if p not in (P[1], P[7])] == [p for p in P if p not in (P[1], P[7])]     # yours stays, however long
    assert steady(pos, best, [(p["x"], p["y"]) for p in got], out) == got


def test_what_is_right_beside_you_comes_first():
    """On 2026-12-31 the next part of a quest lay 90 m away and stood seventh on the route."""
    on = {t: "active" for t in ("a-single-drop", "business-or-pleasure", "letter-from-beyond", "last-flight", "sunny-skies", "delayed-package-turncoat-quest-5")}
    p, me = Planner(G), {"x": 182.06, "y": 158.98}
    been = {f"{s['x']:.2f},{s['y']:.2f}" for t, w in (("a-single-drop", "first"), ("business-or-pleasure", "wreckyard")) for s in G["tasks"][t]["spots"] if w in s["text"]}
    trip = next(s for s in p.plan(on, me, {}, been=been)["stops"] if s["walk"])
    first = trip["route"][0]
    assert "business-or-pleasure" in first["tasks"] and hypot(first["x"] - me["x"], first["y"] - me["y"]) < 2.5
    again = p.plan(on, me, {}, been=been, keep=p.hold(trip))["stops"][0]
    assert [(r["x"], r["y"]) for r in again["route"]] == [(r["x"], r["y"]) for r in trip["route"]]
