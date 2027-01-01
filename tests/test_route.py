"""Changing the route yourself: order, skipping, adding, landing zones and undo."""
import json
from pathlib import Path

import pytest

from gzwhelper import app, share
from gzwhelper.corrections import correct

G = correct(json.loads((Path(__file__).resolve().parent.parent / "data/guide.json").read_text("utf8")))
xy = lambda p: [p["x"], p["y"]]


@pytest.fixture
def h(tmp_path, monkeypatch):
    h = app.Helper(state_path=tmp_path / "s.json")
    monkeypatch.setattr(h.details, "want", lambda ids: None)
    big = max((r for r in G["regions"]), key=lambda r: sum(v["region"] == r and 0 < len(v["spots"]) < 4 for v in G["tasks"].values()))
    h.ids = [t for t, v in G["tasks"].items() if v["region"] == big and 0 < len(v["spots"]) < 4][:5]
    h.state.see_tasks({t: "active" for t in h.ids})
    return h


def trip(h, kind="held"):
    return next(s for s in h.view()["plan"]["stops"] if s.get(kind))


def start(h):
    h.view(), h.view()
    h.plan_key = None
    t = trip(h)
    assert len(t["route"]) >= 4
    return t


def test_your_order_stays(h):
    t = start(h)
    want = [xy(p) for p in t["route"]][::-1]
    want = want[1:] + want[:1]
    h.change({"kind": "held", "do": "order", "stops": want})
    assert [xy(p) for p in trip(h)["route"]] == want
    more = next(t for t, v in G["tasks"].items() if v["region"] == "Hideout")
    h.state.see_tasks({more: "active"})                         # another quest does not touch it
    h.plan_key = None
    assert [xy(p) for p in trip(h)["route"]] == want
    h.change({"kind": "held", "do": "best"})
    best = trip(h)["route"]
    assert [xy(p) for p in best] != want
    h.undo()
    assert [xy(p) for p in trip(h)["route"]] == want


def test_skip_and_put_back(h):
    t = start(h)
    p = t["route"][1]
    h.change({"kind": "held", "do": "skip", "x": p["x"], "y": p["y"]})
    v = h.view()
    assert xy(p) not in [xy(q) for q in trip(h)["route"]] and v["skipped"]["held"][0]["tasks"] == p["tasks"]
    h.plan_key = None
    assert xy(p) not in [xy(q) for q in trip(h)["route"]]       # and it does not sneak back in
    h.change({"kind": "held", "do": "back", "x": p["x"], "y": p["y"]})
    assert [xy(q) for q in trip(h)["route"]] == [xy(q) for q in t["route"]] and not h.view()["skipped"]["held"]
    for q in trip(h)["route"][1:]:
        h.change({"kind": "held", "do": "skip", "x": q["x"], "y": q["y"]})
    q, = trip(h)["route"]
    with pytest.raises(ValueError):                             # the last one stays
        h.change({"kind": "held", "do": "skip", "x": q["x"], "y": q["y"]})


def test_landing_zones(h):
    t = start(h)
    names = [z["name"] for z in h.planner.lz if z["name"] not in (t["lz"]["name"], t["out"]["name"])][:2]
    h.change({"kind": "held", "do": "lz", "name": names[0]})
    h.change({"kind": "held", "do": "out", "name": names[1]})
    h.view()
    h.plan_key = None
    t = trip(h)
    assert (t["lz"]["name"], t["out"]["name"]) == tuple(names)
    with pytest.raises(KeyError):
        h.change({"kind": "held", "do": "lz", "name": "Nowhere"})


def test_add_a_quest_from_far_away(h):
    t = start(h)
    far = max((k for k, v in G["tasks"].items() if v["spots"] and k not in h.ids), key=lambda k: min(abs(s["x"] - t["x"]) + abs(s["y"] - t["y"]) for s in G["tasks"][k]["spots"]))
    h.state.see_tasks({far: "active"})
    assert not any(far in p["tasks"] for p in trip(h)["route"])
    h.change({"kind": "held", "do": "add", "task": far})
    assert any(far in p["tasks"] for p in trip(h)["route"])
    free = next(k for k, v in G["tasks"].items() if v["spots"] and k not in (*h.ids, far))
    with pytest.raises(ValueError):                             # nobody has this one
        h.change({"kind": "held", "do": "add", "task": free})
    h.state.see_tasks({free: "available"})
    h.change({"kind": "held", "do": "add", "task": free})
    assert any(free in p["tasks"] for p in trip(h)["route"])


def test_a_teammates_route_can_be_changed_too(h):
    t = start(h)
    h.state.d["shared"] = share.unpack(share.pack(t), h.guide)
    r = [xy(p) for p in trip(h, "shared")["route"]]
    h.change({"kind": "shared", "do": "order", "stops": r[::-1]})
    assert [xy(p) for p in trip(h, "shared")["route"]] == r[::-1]
    h.change({"kind": "shared", "do": "skip", "x": r[0][0], "y": r[0][1]})
    assert [xy(p) for p in trip(h, "shared")["route"]] == r[:0:-1]
    h.change({"kind": "shared", "do": "back", "x": r[0][0], "y": r[0][1]})
    h.change({"kind": "shared", "do": "best"})
    assert sorted(xy(p) for p in trip(h, "shared")["route"]) == sorted(r)
    for _ in range(4):
        h.undo()
    assert [xy(p) for p in trip(h, "shared")["route"]] == r


def test_a_team_trip_becomes_a_route_you_can_change(h, monkeypatch):
    start(h)
    monkeypatch.setattr(h.team, "wants", lambda: {t: "active" for t in h.ids})
    r = [xy(p) for p in trip(h, "team")["route"]]
    h.change({"kind": "team", "do": "order", "stops": r[::-1]})
    s = trip(h, "shared")
    assert s["own"] and [xy(p) for p in s["route"]] == r[::-1]


def same_route(a, b):
    near = lambda p, r: any(abs(p["x"] - q["x"]) < .8 and abs(p["y"] - q["y"]) < .8 for q in r["route"])     # a pin for two quests moves to what is left
    return len(a["route"]) == len(b["route"]) and all(near(p, b) for p in a["route"]) and [a[k]["name"] for k in ("lz", "out")] == [b[k]["name"] for k in ("lz", "out")] and a["region"] == b["region"]


@pytest.mark.parametrize("how", ["done", "failed", "gone"])
def test_finishing_quests_never_changes_the_route(h, how):
    h.watcher.away = None
    t, seen = start(h), []
    for q in [q for q in h.ids if any(q in p["tasks"] for p in t["route"])]:
        if how == "gone":
            del h.state.d["tasks"][q]
        else:
            h.state.see_tasks({q: how})
        seen.append(q)
        h.plan_key = None
        v = h.view()
        now = next(s for s in v["plan"]["stops"] if s.get("held"))
        assert same_route(now, t)
        ahead = [p["tasks"] for p in now["route"] if not p["been"]]
        assert ahead == [l for p in t["route"] if (l := [i for i in p["tasks"] if i not in seen])]
        assert all(i in v["tasks"] for p in now["route"] for i in p["tasks"])           # the page needs their names
    assert now["over"] and v["plan"]["stops"][0] is now
    h.state.see_tasks({seen[1]: "active"})                     # it was misread: back in its own place
    h.plan_key = None
    assert [p["tasks"] for p in trip(h)["route"] if not p["been"]] == [[seen[1]] for p in t["route"] if seen[1] in p["tasks"]]


def test_walking_about_never_changes_the_route(h):
    t = start(h)
    for p in t["route"][::-1]:
        h.state.see_position((p["x"] + .5, p["y"]))
        h.plan_key = None
        now = trip(h)
        assert same_route(now, t) and [xy(q) for q in now["route"]] == [xy(q) for q in t["route"]]


def test_a_finished_route_makes_room_once_you_are_home(h):
    t = start(h)
    h.state.see_tasks({q: "done" for q in h.ids})
    other = next(k for k, v in G["tasks"].items() if v["spots"] and v["region"] not in (t["region"], "Hideout") and k not in h.ids)
    h.state.see_tasks({other: "active"})
    assert trip(h)["over"]
    h.watcher.away, h.plan_key = "menu", None
    h.view()
    h.plan_key = None
    assert other in trip(h)["tasks"] and not trip(h)["over"]


def test_places_with_the_same_step_do_not_pile_up(h):
    h.state.see_tasks({"plan-b": "active"})
    for _ in range(6):
        h.plan_key = None
        h.view()
        for s in h.state.d["trip"]["stops"]:
            k = [(g["task"], g["text"], g["x"], g["y"]) for g in s["goals"]]
            assert len(k) == len(set(k))


def test_standing_at_a_teammates_stop_is_no_progress(h, monkeypatch):
    t = start(h)
    q = h.ids[0]
    h.state.d["shared"] = share.unpack(share.pack(t), h.guide)
    del h.state.d["tasks"][q]                                   # only your teammate has this one
    wants, told = {q: "active"}, set()
    monkeypatch.setattr(h.team, "wants", lambda: wants)
    monkeypatch.setattr(h.team, "finished", lambda: told)
    p = next(p for p in trip(h, "shared")["route"] if p["tasks"] == [q])
    monkeypatch.setattr(h.watcher.track, "live", lambda: {"x": p["x"], "y": p["y"], "off": 5, "lost": False, "since": 0})
    clock = app.time.time()
    monkeypatch.setattr(app.time, "time", lambda: clock)
    been = lambda: next(s["been"] for s in trip(h, "shared")["route"] if xy(s) == xy(p))
    for _ in range(5):
        clock += 30
        assert not been()
    told.add(f"{q}@{p['x']:.2f},{p['y']:.2f}")                  # their helper says so
    assert been()
    told.clear()
    assert not been()


def test_the_team_trip_you_take_stays(h, monkeypatch):
    start(h)
    monkeypatch.setattr(h.team, "wants", lambda: {t: "active" for t in h.ids})
    v = h.view()
    i, t = next((i, s) for i, s in enumerate(v["plan"]["stops"]) if s.get("team"))
    h.choose(i, t["region"])
    h.state.see_tasks({h.ids[0]: "done"})
    assert sorted(xy(p) for p in trip(h, "shared")["route"]) == sorted(xy(p) for p in t["route"])


def test_a_teammate_dropping_out_keeps_the_landing_zones(h, monkeypatch):
    zones, t = h.planner.lz, start(h)
    there = {t["lz"]["name"], t["out"]["name"]}
    have = {n: 1 for n in there}
    monkeypatch.setattr(h.team, "unlocked", lambda: (have, 1))
    h.team.secret = b"x"
    h.state.d["places"]["absent"] = {n: 2 for n in there}
    h.state.d["places"]["lz"] = {z["name"]: [z["x"], z["y"]] for z in zones if z["name"] not in there}
    h.plan_key = None
    assert same_route(trip(h), t)
    have.clear()
    for _ in range(2):
        h.plan_key = None
        assert same_route(trip(h), t)
    h.team.secret = None                                        # you left the team: nobody can order it any more
    h.plan_key = None
    assert not there & {trip(h)[k]["name"] for k in ("lz", "out")}
