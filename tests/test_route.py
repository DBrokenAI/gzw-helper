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
