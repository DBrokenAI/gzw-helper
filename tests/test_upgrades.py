"""Updates, tasks lost by dying, what quests lead to, and trips for a whole team."""
import copy
import json
import threading
import time
from pathlib import Path

import pytest

from gzwhelper import app, updates
from gzwhelper.corrections import correct
from gzwhelper.planner import Planner
from gzwhelper.quests import FORM, Details
from gzwhelper.state import State
from gzwhelper.team import Team
from tests.test_team import Air, spot

ROOT = Path(__file__).resolve().parent.parent
G = correct(json.loads((ROOT / "data/guide.json").read_text("utf8")))


def test_versions():
    assert updates.numbers("v1.10") > updates.numbers("1.9") and updates.numbers("1.4") == updates.numbers("v1.4")


class Fake:
    def __init__(self, ok=True):
        self.ok, self.n = ok, 0

    def renew(self, stop):
        self.n += 1
        if not self.ok:
            raise ValueError("bad data")


def home(tmp_path):
    (tmp_path / "data").mkdir()
    f = tmp_path / "data" / "guide.json"
    f.write_text(json.dumps({"built": "a", "form": FORM, "loot_build": "one", "tasks": {}}))
    return f


def checker(tmp_path, handle, build, new, monkeypatch):
    f, calls = tmp_path / "data" / "guide.json", []
    monkeypatch.setattr(updates.build_data, "pictures", lambda g: None)

    def refresh():
        calls.append(1)
        f.write_text(json.dumps(new))
        return new
    return updates.Updates(handle, "1.0", tmp_path, build=lambda: build, refresh=refresh), calls


def test_new_data_is_taken_into_use_once_a_day(tmp_path, monkeypatch):
    home(tmp_path)
    h = Fake()
    u, calls = checker(tmp_path, h, "two", {"form": FORM, "built": "b", "loot_build": "two", "tasks": {"x": 1}}, monkeypatch)
    now = time.time()
    assert u.look(now) and h.n == 1
    assert not u.look(now + 3600) and len(calls) == 1               # not again the same day
    assert not u.look(now + 2 * 86400) and len(calls) == 1          # same game build: only a glance
    assert not u.look(now + 5 * 86400) and len(calls) == 2 and h.n == 1     # read again, nothing new, nothing disturbed


def test_bad_new_data_is_put_back(tmp_path, monkeypatch):
    f = home(tmp_path)
    u, _ = checker(tmp_path, Fake(False), "two", {"loot_build": "two"}, monkeypatch)
    with pytest.raises(ValueError):
        u.look()
    assert json.loads(f.read_text())["loot_build"] == "one" and not u.d.get("checked")


def test_starting_over_keeps_your_place(tmp_path):
    f = tmp_path / "state.json"
    h = app.Handle(f, watch=False)
    h.watcher.track.fix(150.0, 140.0, time.time())
    h.state.see_tasks({"proof-of-concept": "active"})
    old = h.now
    h.renew(threading.Event())
    g = h.watcher.track.live()
    assert h.now is not old and (g["x"], g["y"]) == (150.0, 140.0) and h.state.status("proof-of-concept") == "active"


def test_quest_details_are_fetched_again_after_a_patch(tmp_path):
    tid = next(t for t, v in G["tasks"].items() if v["zi"])
    (tmp_path / f"{tid}.json").write_text(json.dumps({"v": FORM, "spots": [], "steps": [], "items": [], "caps": [], "build": "old"}))
    d = Details(G, tmp_path, get=lambda p: {})
    d.want([tid])
    assert d.wanted == [tid] and d.load(tid)["build"] == "old"      # the old ones still show meanwhile
    d.fetch(tid)
    d.want([tid])
    assert d.wanted == []
    (tmp_path / f"{tid}.json").write_text(json.dumps({"spots": [{"x": 1, "y": 1}], "items": [], "caps": [], "build": d.build}))
    d = Details(G, tmp_path, get=lambda p: {})
    d.want([tid])
    assert d.wanted == [tid] and d.load(tid) is None         # from a version with wrong places: not shown at all


def test_what_failed_and_what_stayed(tmp_path):
    s = State(tmp_path / "s.json")
    s.see_tasks({"a": "active", "b": "active", "c": "active", "d": "available"}, 1000)
    assert s.losses() == {}
    s.see_tasks({"a": "failed", "b": "active", "d": "failed"}, 2000)        # d was never accepted
    s.see_tasks({"c": "active"}, 2030)                                      # the rest of the list, scrolled to
    assert s.losses() == {"a": [1, 0], "b": [0, 1], "c": [0, 1]}
    s.see_tasks({"b": "active"}, 9000)
    assert s.losses()["b"] == [0, 1]
    s.see_tasks({"a": "active"}, 9500)
    s.see_tasks({"a": "failed"}, 9900)
    assert s.losses()["a"] == [2, 0]


def test_first_look_blames_nothing(tmp_path):
    s = State(tmp_path / "s.json")
    s.see_tasks({"a": "failed", "b": "active"}, 1000)
    assert s.losses() == {}


def test_what_a_quest_leads_to():
    p = Planner(G)
    assert p.opens and all(n >= 0 for n in p.opens.values())
    names = {}
    for t, n in p.opens.items():
        assert n < len(G["tasks"]) / 4
        names.setdefault(G["tasks"][t]["name"], set()).add(n)
    leaf = [t for t in G["tasks"] if not any(t in v["prereq"] for v in G["tasks"].values())]
    assert not any(p.opens.get(t) for t in leaf)


def spots(region, n):
    return [t for t, v in G["tasks"].items() if v["region"] == region and any(s["exact"] for s in v["spots"])][:n]


def test_one_trip_for_two():
    p = Planner(G)
    a, b, c = spots("Tiger Bay", 3)
    far = spots("Kiu Vongsa", 1)[0]
    trip = p.team({a: "active", far: "active", c: "available"}, {b: "active", c: "active"}, None, {})
    groups = [trip, *trip["then"]]
    mine = {t for s in groups for t in s["tasks"] + s["pick_up"]}
    theirs = {t for s in groups for t in s["theirs"]}
    assert trip["team"] and mine and mine <= {a, c, far} and theirs <= {b}
    assert theirs or any(s["both"] for s in groups)
    assert all(c not in s["tasks"] for s in groups)                 # you still have to accept that one
    assert p.team({a: "active"}, {}, None, {}) is None
    k = spots("Kiu Vongsa", 4)
    first = p.team({far: "active", a: "available", b: "available", c: "available"}, {far: "active", a: "active"}, None, {})
    assert far in first["both"] + [t for s in first["then"] for t in s["both"]] and k       # the quest you are both on wins


def test_quests_travel_only_inside_the_team(tmp_path):
    air = Air()
    a = Team(State(tmp_path / "a.json"), G, spot(150, 140), [("one", 1)], air.link, quests=lambda: {"proof-of-concept": "active", "timber": "available"})
    b = Team(State(tmp_path / "b.json"), G, spot(151, 141), [("one", 1)], air.link)
    a.start(), b.join(a.invite())
    b.tell()
    until = time.time() + 4
    while not b.wants() and time.time() < until:
        time.sleep(.1)
    assert b.wants() == {"proof-of-concept": "active", "timber": "available"}
    a.tell()                                                        # an ordinary message does not wipe them
    assert b.wants() and b.view()["mates"][0]["quests"] == 1
    assert all(b"proof" not in r for r in air.raw)
    a.tell({"q": [["not-a-quest", 5], "x"]})
    assert "not-a-quest" not in b.wants()
    big = list(G["tasks"])
    n = len(air.raw)
    a.tell({"r": None, "q": [big[:60], big[60:120]]})
    assert len(air.raw[n]) < 8000 and len(b.wants()) == 120         # the longest list still fits
    a.leave(), b.leave()
    assert not b.wants()


def test_data_from_before_the_marks_is_built_again_at_once(tmp_path, monkeypatch):
    f = home(tmp_path)
    f.write_text(json.dumps({"built": "a", "loot_build": "one", "tasks": {}}))
    u, calls = checker(tmp_path, Fake(), "one", {"form": FORM, "built": "b", "loot_build": "one", "tasks": {"x": 1}}, monkeypatch)
    u.d["checked"] = u.d["full"] = time.time()
    assert u.look() and len(calls) == 1
    assert not u.look() and len(calls) == 1


def test_routes_of_quests_you_both_have():
    p = Planner(G)
    a, b, c, d = spots("Tiger Bay", 4)
    far = spots("Kiu Vongsa", 1)[0]
    mine = {a: "active", b: "active", c: "available", far: "active", d: "available"}
    got = p.together(mine, [{a: "active", c: "active", far: "active", d: "available", "timber": "active"}], None, {})
    on = lambda r: {t for q in r["route"] for t in q["tasks"]}
    of = lambda k, l=got["routes"]: [r for r in l if r["kind"] == k]
    assert got["routes"] == of("both") + of("share") + of("mixed") + of("accept")
    assert set().union(*map(on, of("both"))) == {a, far} and not any(r["accept"] for r in of("both"))
    assert set().union(*map(on, of("accept"))) == {c} and all(r["accept"] == {c: "you"} for r in of("accept"))
    assert set().union(set(), *map(on, of("share"))) == {d} - {t for t in [d] if p.unshared(t)}        # neither of you took it
    for r in got["routes"]:
        assert {t for s in [r, *r["then"]] for t in s["tasks"] + s["pick_up"] + s["theirs"]} >= on(r) and r["lz"] and r["out"]
    half = p.together({b: "active"}, [{b: "available"}], None, {})["routes"]
    assert half and half[0]["accept"] == {b: "mate"}
    assert p.together(mine, [], None, {})["routes"] == []
    three = p.together(mine, [{a: "active", far: "active"}, {a: "active"}], None, {})["routes"]
    assert set().union(*map(on, of("both", three))) == {a}                  # all of you, not just two


def test_a_teammate_at_another_level():
    """Nothing in common: yours and theirs on one route where they lie close together, and it says whose is whose."""
    p = Planner(G)
    a, b = spots("Tiger Bay", 2)
    far = spots("Kiu Vongsa", 1)[0]
    r, = p.together({a: "active"}, [{b: "active", far: "active"}], None, {})["routes"]
    assert r["kind"] == "mixed" and r["whose"] == {a: "you", b: "mate"} and {t for q in r["route"] for t in q["tasks"]} == {a, b}
    assert {t for s in [r, *r["then"]] for t in s["theirs"]} == {b} and {t for s in [r, *r["then"]] for t in s["tasks"]} == {a}
    assert p.together({a: "active"}, [{far: "active"}], None, {})["routes"] == []       # the other side of the island: no route for both
    assert p.together({a: "active"}, [{b: "active"}, {far: "active"}], None, {})["routes"] == []        # of no use to the third


def test_every_pair_of_levels_gets_sound_routes():
    """Early, middle and late quests against each other, for every faction's town."""
    import random
    p, rnd = Planner(G), random.Random(7)
    ids, found = [t for t, v in G["tasks"].items() if v["region"] != "Hideout"], 0
    step = len(ids) // 4
    for i in range(4):
        for j in range(4):
            mine = dict.fromkeys(rnd.sample(ids[i * step:(i + 1) * step], 9), "active")
            his = dict.fromkeys(rnd.sample(ids[j * step:(j + 1) * step], 9), "active")
            for r in p.together(mine, [his], {"x": 150, "y": 140}, {})["routes"]:
                here = {t for q in r["route"] for t in q["tasks"]}
                found += 1
                assert here & set(mine) and here & set(his) and here <= set(mine) | set(his) and set(r["whose"]) == here
                assert all((r["whose"][t] == "both") == (t in mine and t in his) for t in here)
                p.fly(r, {"x": 150, "y": 140}, {}, [133.9, 170.1])
    assert found >= 10


def test_what_you_can_start_together():
    """The game shares only quests nobody has accepted, and some kinds never."""
    p = Planner(G)
    a, b, c = [t for t in spots("Tiger Bay", 30) if not p.unshared(t)][:3]
    long = next(t for t, v in G["tasks"].items() if v["type"] == "Long Term Contract")
    town = next(t for t, v in G["tasks"].items() if v["region"] == "Nam Thaven" and v["type"] == "Side Quest")
    boss, cham = "like-a-boss-burans-ak-74n", "chameleon-m700-gc"
    bare = next(t for t, v in G["tasks"].items() if not v["spots"] and not v["mark"] and v["region"] and p.unshared(t) is None)
    mine = dict.fromkeys([a, b, c, long, town, boss, cham, bare], "available")
    got = p.together(mine, [mine | {b: "active"}], None, {})
    assert got["fresh"][a] is None and got["fresh"][bare] is None and got["fresh"][boss] == "maybe" and b not in got["fresh"]
    assert all(got["fresh"][t] not in (None, "maybe") for t in (long, town, cham))
    at = {k: {t for r in got["routes"] if r["kind"] == k for q in r["route"] for t in q["tasks"]} for k in ("share", "accept")}
    assert {a, c} <= at["share"] and not at["share"] & {b, long, town, cham} and at["accept"] == {b}
    lone = dict(mine)
    del lone[a]                                 # not on their list: finished, started or not unlocked
    assert a not in p.together(mine, [mine, lone], None, {})["fresh"] and p.together(mine, [], None, {})["fresh"] == {}


def test_a_mixed_route_has_something_of_one_of_you():
    p = Planner(G)
    a, b, c = spots("Tiger Bay", 3)
    for r in p.together({a: "active", b: "active"}, [{a: "active", b: "active", c: "active"}], None, {})["routes"]:
        assert r["kind"] != "mixed" or set(r["whose"].values()) != {"both"}


def test_a_failure_counts_when_the_map_let_go_of_it_first(tmp_path):
    s = State(tmp_path / "s.json")
    s.see_tasks({"a": "active", "b": "active"}, 1000)
    s.see_tasks({"a": "off"}, 1100)
    s.see_tasks({"a": "failed", "b": "active"}, 1200)
    s.see_tasks({"a": "failed"}, 5000)
    assert s.losses()["a"][0] == 1 and s.losses()["b"] == [0, 1]


def test_suggested_routes_put_the_most_for_all_of_you_first():
    p = Planner(G)
    a, b, c, d = [t for t in spots("Tiger Bay", 30) if not p.unshared(t)][:4]
    mine, his = {a: "active", b: "active", d: "available"}, {a: "active", c: "active", d: "available"}
    got = p.together(mine, [his], None, {})
    l = p.suggest(got["routes"], got["fresh"])
    on = lambda r: {t for q in r["route"] for t in q["tasks"]}
    assert l and l[0]["gain"]["both"] == 1 and len(l) <= len(got["routes"])
    assert all(sum(r["gain"].values()) == len(on(r)) for r in l)
    assert any(d in on(r) and r["gain"]["take"] and r["kind"] == "mixed" for r in l)           # the one you could take together is on the way
    other = p.together(his, [mine], None, {})
    other = p.suggest(other["routes"], other["fresh"])
    assert [(on(r), r["gain"]["both"], r["gain"]["you"], r["gain"]["mate"]) for r in other] == [(on(r), r["gain"]["both"], r["gain"]["mate"], r["gain"]["you"]) for r in l]
