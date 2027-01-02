"""Short, medium and long routes: each really has that length, and taking one is like taking any other trip."""
import pytest

from gzwhelper import app, lengths
from gzwhelper.planner import Planner

WALK = lambda s: sum(p["cells"] for p in s["route"]) + s["out"]["cells"]
ON = lambda s: {t for p in s["route"] for t in p["tasks"]}


def quests(g, a, b):
    return {t: "active" for t in [t for t, v in g["tasks"].items() if v["spots"] and v["region"] != "Hideout"][a:b]}


@pytest.fixture
def solo(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    h.details.want = lambda ids: None
    h.state.see_tasks(quests(h.guide, 0, 30))
    h.view()
    return h


def test_slipping_in_adds_up():
    spots = [(0, 0), (4, 0), (2, 0), (2, 3)]
    far = [[((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5 for b in spots] for a in spots]
    order, long = lengths.put((), far, [1, 1, 5, 9], range(4))
    assert sorted(order) == [0, 1, 2, 3]
    assert long == pytest.approx(1 + 1 + sum(far[a][b] for a, b in zip(order, order[1:])) - (1 - [1, 1, 5, 9][order[0]]) - (1 - [1, 1, 5, 9][order[-1]]))


def test_every_route_has_the_length_it_says(solo):
    l = solo.plan["sized"]
    assert {s["size"] for s in l} == set(lengths.SIZES) and {s["for_"] for s in l} == {"me"}
    for s in l:
        lo, hi = lengths.SIZES[s["size"]]
        assert lo < WALK(s) + .5 and WALK(s) <= hi + .5 and len(s["route"]) <= lengths.MOST[s["size"]]
        assert not s["shared"] and not s["over"]
    best = {n: max(len(ON(s)) for s in l if s["size"] == n) for n in lengths.SIZES}
    assert best["short"] <= best["medium"] <= best["long"] and best["short"] < best["long"]


def test_looking_changes_nothing_and_taking_one_stays(solo):
    before = solo.state.d["trip"]["order"]
    solo.plan_key = None
    solo.view()
    assert solo.state.d["trip"]["order"] == before
    i, s = next((i, s) for i, s in enumerate(solo.plan["sized"]) if s["size"] == "medium")
    want = [(p["x"], p["y"]) for p in s["route"]]
    solo.choose(i, s["region"], sized=True, go=True)
    for _ in range(3):
        solo.plan_key = None
        solo.view()
    held = next(t for t in solo.plan["stops"] if t.get("held"))
    assert [(p["x"], p["y"]) for p in held["route"]] == want and solo.state.d["started"]
    solo.undo()
    assert solo.state.d["trip"]["order"] == before


def test_team_routes_have_something_for_all_of_you(solo):
    mates = [quests(solo.guide, 10, 34), quests(solo.guide, 20, 44)]
    solo.team.each = lambda: mates
    solo.plan_key = None
    solo.view()
    l = [(i, s) for i, s in enumerate(solo.plan["sized"]) if s["for_"] == "team"]
    assert l
    for _, s in l:
        assert ON(s) & set(quests(solo.guide, 0, 30)) and all(ON(s) & set(m) for m in mates)
        assert sum(s["gain"].values()) == len(ON(s)) and s["gain"]["both"] == len(ON(s) & set(quests(solo.guide, 20, 30)))
    i, s = l[0]
    solo.choose(i, s["region"], together=True, sized=True, go=True)
    solo.view()
    now = next(t for t in solo.plan["stops"] if t.get("shared"))
    assert [(p["x"], p["y"]) for p in now["route"]] == [(p["x"], p["y"]) for p in s["route"]]


def test_loot_runs_by_length(solo):
    plan = Planner(solo.guide)
    l = [r for r in plan.loot_runs() if r["loot_run"]["size"]]
    assert {r["loot_run"]["size"] for r in l} == set(lengths.SIZES)
    for r in l:
        lo, hi = lengths.SIZES[r["loot_run"]["size"]]
        assert lo <= WALK(r) + .5 and WALK(r) <= hi + .5


def test_nothing_to_do_gives_no_route():
    assert lengths.build({}, [{"x": 1, "y": 1}], "short") == [] and lengths.build({"a": (1, [(1, 1)])}, [], "short") == []
    assert lengths.build({"a": (1, [(1, 1)])}, [{"x": 1, "y": 2}], "long") == []          # one quest close by is no long route
