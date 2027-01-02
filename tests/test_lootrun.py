"""Loot runs: the reward is counted from the guide, the stakes from what is known, and a run is a trip like any other."""
import json
import time
from pathlib import Path

from gzwhelper import app, lootrun, share
from gzwhelper.planner import Planner

G = json.loads((Path(__file__).parents[1] / "data" / "guide.json").read_text("utf8"))


def test_every_container_counts_once():
    p = lootrun.places(G)
    assert len(p) >= 20 and sum(v["loot"]["n"] for v in p.values()) <= len(G["top_loot"])
    for v in p.values():
        assert v["loot"]["worth"] == sum(lootrun.WORTH[k] * n for k, n in v["loot"]["kinds"].items())


def test_best_reward_first_and_zones_you_can_use():
    plan = Planner(G)
    for z in plan.lz:
        z["state"] = "open" if z["name"] in ("Tango 1", "Hotel 2", "Golf 3", "Juliett 2", "Lima 1") else "locked"
    every = plan.loot_runs()
    for n in (None, "short", "medium", "long"):
        w = [r["loot_run"]["worth"] for r in every if r["loot_run"]["size"] == n]
        assert w and w == sorted(w, reverse=True)
    l = [r for r in every if not r["loot_run"]["size"]]
    assert len(l) >= 4
    for r in l:
        assert {r["lz"]["name"], r["out"]["name"]} <= {"Tango 1", "Hotel 2", "Golf 3", "Juliett 2", "Lima 1"}
        assert 1 <= len(r["route"]) <= lootrun.MOST and not r["theirs"] and not r["over"]
        assert r["loot_run"]["worth"] == sum(lootrun.worth(plan.loots[p["tasks"][0]]["loot"]["free"]) for p in r["route"])


def test_stakes_say_why():
    at = lambda **k: [{"x": 100.0, "y": 100.0, "region": "Ground Zero"} | k]
    assert lootrun.stakes(at(), {}, ()) == ("low", [])
    assert lootrun.stakes(at(region="Tiger Bay"), {}, ())[0] == "high"
    level, why = lootrun.stakes(at(), {"Eagle": {"x": 103, "y": 100, "owner": "enemy"}, "Thor": {"x": 101, "y": 100, "owner": "yours"}, "Nomad": {"x": 99, "y": 97, "owner": "enemy"}}, ())
    assert level == "medium" and "Eagle, Nomad" in why[0]["text"]
    assert lootrun.stakes(at(), {}, [{"x": 102, "y": 100}])[0] == "high"


def test_a_run_you_take_is_your_trip_and_ticks_itself_off(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    h.details.want = lambda ids: None
    v = h.view()
    run = v["plan"]["loot"][0]
    assert all(v["tasks"][t]["status"] == "loot" for p in run["route"] for t in p["tasks"])
    h.choose(0, run["region"], loot=True, go=True)
    assert h.state.d["started"]                                             # Go is the start, so it can be finished
    n = len(h.before)
    h.trip_do("start")                                                       # once more changes nothing, also not for Undo
    assert len(h.before) == n
    trip = h.view()["plan"]["stops"][0]
    way = lambda t: [(p["x"], p["y"]) for p in t["route"] if not p["been"]]
    assert trip["shared"] and trip["own"] and way(trip) == way(run) and not trip["theirs"]
    p = trip["route"][0]
    g = {"x": p["x"], "y": p["y"], "lost": False, "off": 10, "heading": 0, "since": 0}
    h.watcher.track.live = lambda: dict(g)
    key = f"{p['x']:.2f},{p['y']:.2f}"
    h.visited(None)
    assert key in h.dwell and key not in h.state.d["been"]                 # still looting
    h.dwell[key] = time.time() - 60
    g["x"] += 3
    assert key in h.visited(None)                                           # moved on: done
    assert not h.open_quests()                                              # it never counts as a quest of yours
    h.choose(0, run["region"], loot=True)
    h.trip_do("finish")
    assert not h.state.d["started"] and not h.state.d["shared"]
    assert key not in h.state.d["been"]                                     # the same run once more starts anew


def test_a_teammate_can_get_a_run_and_an_older_helper_ignores_it():
    plan = Planner(G)
    code = share.pack(plan.loot_runs()[0])
    assert share.unpack(code, plan.g)["stops"] and share.unpack(code, G) is None
