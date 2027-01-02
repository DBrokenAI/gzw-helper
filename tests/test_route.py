"""Changing the route yourself: order, skipping, adding, landing zones and undo."""
import json
import time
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


def test_add_a_quest_halfway_on_a_shared_route(h):
    """What you did stays done, and the new stop goes in between what is still ahead of you."""
    t = start(h)
    h.state.d["shared"] = share.unpack(share.pack(t), h.guide)
    first = trip(h, "shared")["route"][0]
    h.state.d["ticks"] = [{"x": first["x"], "y": first["y"], "tasks": first["tasks"], "steps": [], "at": time.time()}]
    h.plan_key = None
    before = trip(h, "shared")["route"]
    assert [p["been"] for p in before].count(True) == 1
    far = max((k for k, v in G["tasks"].items() if v["spots"] and k not in h.ids), key=lambda k: min(abs(s["x"] - t["x"]) + abs(s["y"] - t["y"]) for s in G["tasks"][k]["spots"]))
    h.state.see_tasks({far: "active"})
    h.change({"kind": "shared", "do": "add", "task": far})
    after = trip(h, "shared")["route"]
    assert [xy(p) for p in after if p["been"]] == [xy(first)]                   # still done
    new = [p for p in after if far in p["tasks"]]
    assert new and not any(p["been"] for p in new)
    assert [xy(p) for p in after if far not in p["tasks"]] == [xy(p) for p in before]       # the rest keeps its order
    h.undo()
    assert [xy(p) for p in trip(h, "shared")["route"]] == [xy(p) for p in before]


@pytest.mark.parametrize("mine", ["done", "failed", "off", "active"])
@pytest.mark.parametrize("kind", ["held", "shared"])
def test_add_what_only_your_teammate_still_needs(h, mine, kind):
    t = start(h)
    theirs = next(k for k, v in G["tasks"].items() if v["spots"] and k not in h.ids)
    spot = G["tasks"][theirs]["spots"][0]
    if kind == "shared":
        h.state.d["shared"] = share.unpack(share.pack(t), h.guide)
        h.plan_key = None
        trip(h, kind)
    h.state.d["tasks"][theirs] = {"status": mine, "at": time.time()}
    h.wanted = lambda: ({theirs: "active"}, set())
    for g in G["tasks"][theirs]["spots"]:                       # you did every step of it yourself
        h.progress.mark({"task": theirs, **g}, "you", time.time())
    h.change({"kind": kind, "do": "add", "task": theirs})
    trip(h, kind)
    on = [p for p in trip(h, kind)["route"] if theirs in p["tasks"]]
    assert on and not any(p["been"] for p in on)
    h.team.finished = lambda: {f"{theirs}@{p['x']:.2f},{p['y']:.2f}" for p in on}      # now they did it too
    h.plan_key = None
    trip(h, kind) if any(s.get(kind) for s in h.view()["plan"]["stops"]) else None
    assert all(p["been"] for p in trip(h, kind)["route"] if theirs in p["tasks"])


def test_more_to_do_where_you_have_been(h):
    """A new quest at a stop you finished opens that stop again, as one still ahead."""
    t = start(h)
    h.state.d["shared"] = share.unpack(share.pack(t), h.guide)
    first = trip(h, "shared")["route"][0]
    h.state.d["ticks"] = [{"x": first["x"], "y": first["y"], "tasks": first["tasks"], "steps": [], "at": time.time()}]
    h.plan_key = None
    trip(h, "shared")
    new = next(k for k, v in G["tasks"].items() if v["spots"] and k not in h.ids)
    h.state.see_tasks({new: "active"})
    h.planner.places = lambda *a, **k: [{"x": first["x"], "y": first["y"], "kind": "goal", "task": new, "text": "More here"}]
    h.change({"kind": "shared", "do": "add", "task": new})
    here = [s for s in h.state.d["shared"]["stops"] if xy(s) == xy(first)]
    assert len(here) == 1 and new in here[0]["tasks"] and set(first["tasks"]) <= set(here[0]["tasks"])
    trip(h, "shared")                                                           # the next look, a second and a half later
    assert not next(p for p in trip(h, "shared")["route"] if new in p["tasks"])["been"]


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


def test_taking_a_route_for_both_of_you(h, monkeypatch):
    start(h)
    both = {t: "active" for t in h.ids[:3]}
    monkeypatch.setattr(h.team, "wants", lambda: both)
    monkeypatch.setattr(h.team, "each", lambda: [both])
    v = h.view()
    r = v["plan"]["together"]["routes"]
    assert r and {t for x in r if x["kind"] == "both" for p in x["route"] for t in p["tasks"]} == set(both)
    assert trip(h, "team") == r[0]                              # the one in your list too
    want = [xy(p) for p in r[-1]["route"]]
    h.choose(len(r) - 1, r[-1]["region"], True)
    assert [xy(p) for p in trip(h, "shared")["route"]] == want
    h.undo()
    assert not any(s.get("shared") for s in h.view()["plan"]["stops"])


def test_a_route_with_quests_only_your_teammate_has(h, monkeypatch):
    """Another level, another list: his quests are on the page with name and place, also ones you never saw."""
    his = {h.ids[0]: "active"}
    for t in h.ids:
        h.state.d["tasks"].pop(t)
    h.state.see_tasks({t: "active" for t in h.ids[1:]})
    monkeypatch.setattr(h.team, "wants", lambda: his)
    monkeypatch.setattr(h.team, "each", lambda: [his])
    v = h.view()
    r = next(r for r in v["plan"]["together"]["routes"] if r["kind"] == "mixed")
    assert r["whose"][h.ids[0]] == "mate" and v["tasks"][h.ids[0]]["status"] == "theirs"
    assert all(t in v["tasks"] for x in v["plan"]["together"]["routes"] for s in [x, *x["then"]] for t in s["tasks"] + s["pick_up"] + s["theirs"])
    h.choose(v["plan"]["together"]["routes"].index(r), r["region"], True)
    monkeypatch.setattr(h.team, "wants", lambda: {})            # he drops out: the route stays, and nothing of his is ticked
    monkeypatch.setattr(h.team, "each", lambda: [])
    v = h.view()
    s = next(s for s in v["plan"]["stops"] if s.get("shared"))
    assert sorted(map(xy, s["route"])) == sorted(map(xy, r["route"])) and not any(p["been"] for p in s["route"])
    assert v["tasks"][h.ids[0]]["status"] == "theirs"


def offer(h, code, rid="a1b2c3d4"):
    h.team.secret, h.team.tell = "x", lambda extra=None: None
    h.team._route("aaaaaaaaaaaa", [rid, code])


@pytest.mark.parametrize("other", [False, True])
def test_a_route_you_are_sent_never_changes_yours(h, other):
    """Not before you accept, not after you decline, and Undo brings yours back."""
    t = start(h)
    if other:                                   # you are on a route from a teammate already
        h.state.d["shared"] = share.unpack(share.pack(t), G)
        h.plan_key = None
    kind = "shared" if other else "held"
    mine = [xy(p) for p in trip(h, kind)["route"]]
    far = next(r for r in G["regions"] if r != t["region"] and sum(v["region"] == r and bool(v["spots"]) for v in G["tasks"].values()) > 2)
    new = h.planner.plan({i: "active" for i, v in G["tasks"].items() if v["region"] == far and v["spots"]}, None, {})["stops"][0]
    new["route"] = new["route"][:12]            # a code holds 20 stops at most
    offer(h, share.pack(new))
    v = h.view()
    o, = v["plan"]["offers"]
    assert [xy(p) for p in o["route"]] == [xy(p) for p in new["route"]] and all(x in v["tasks"] for p in o["route"] for x in p["tasks"])
    assert all(v["tasks"][x]["status"] == "theirs" for p in o["route"] for x in p["tasks"] if x not in h.ids)
    assert [xy(p) for p in trip(h, kind)["route"]] == mine and bool(h.state.d.get("shared")) == other
    h.offered(o["id"], False)
    assert not h.view()["plan"]["offers"] and [xy(p) for p in trip(h, kind)["route"]] == mine and not h.before
    with pytest.raises(ValueError):
        h.offered(o["id"], True)                # answered already
    offer(h, share.pack(new))
    assert not h.view()["plan"]["offers"]
    offer(h, share.pack(new), "b1b2c3d4")
    h.offered("b1b2c3d4", True)
    assert [xy(p) for p in trip(h, "shared")["route"]] == [xy(p) for p in new["route"]] and not h.view()["plan"]["offers"]
    h.undo()
    assert [xy(p) for p in trip(h, kind)["route"]] == mine and bool(h.state.d.get("shared")) == other


@pytest.mark.parametrize("kind", ["held", "shared"])
def test_a_failed_quest_comes_back_when_you_take_it_again(h, kind):
    t = start(h)
    if kind == "shared":
        h.state.d["shared"] = share.unpack(share.pack(t), G)
        h.plan_key = None
        t = trip(h, kind)
    q = t["route"][0]["tasks"][0]
    at = lambda s: [p["been"] for p in s["route"] if p["tasks"] == [q]]
    assert at(t) and not any(at(t))
    h.state.see_tasks({q: "failed"})
    h.view()
    now = trip(h, kind)
    assert same_route(now, t) and all(at(now))          # ticked as failed, the rest of the route as it was
    h.state.see_tasks({q: "active"})
    h.view()
    now = trip(h, kind)
    assert same_route(now, t) and not any(at(now))


def test_two_pages_at_once_get_every_trip_once(h):
    from threading import Thread
    t = start(h)
    h.state.d["shared"] = share.unpack(share.pack(t), G)
    for _ in range(6):
        h.plan_key, out = None, []
        l = [Thread(target=lambda: out.append(h.view())) for _ in range(6)]
        [x.start() for x in l], [x.join() for x in l]
        assert len(out) == 6 and all(sum(bool(s.get("shared")) for s in v["plan"]["stops"]) == 1 for v in out)


def test_every_quest_of_your_teammate_is_on_your_page(h, monkeypatch):
    """Also one you never saw and one they could accept, never called done because you do not have it."""
    start(h)
    new = [t for t in h.guide["tasks"] if t not in h.state.d["tasks"]][:2]
    his = {new[0]: "active", new[1]: "available", h.ids[0]: "active"}
    monkeypatch.setattr(h.team, "wants", lambda: his)
    monkeypatch.setattr(h.team, "each", lambda: [his])
    monkeypatch.setattr(h.team, "lists", lambda: {"a" * 12: his})
    v = h.view()
    assert v["quests"] == {"a" * 12: his} and [v["tasks"][t]["status"] for t in new] == ["theirs"] * 2 and v["tasks"][h.ids[0]]["status"] == "active"


def test_done_finishes_the_whole_stop_and_can_be_taken_back(h):
    start(h)
    ahead = lambda: [p for p in trip(h)["route"] if not p["been"]]
    first, rest = ahead()[0], [xy(p) for p in ahead()[1:]]
    assert rest
    say = {"x": first["x"], "y": first["y"], "tasks": first["tasks"]}
    steps = [{"task": t, "text": s["text"], "x": s.get("x"), "y": s.get("y")} for t in first["tasks"] for s in h.steps_of(t) if "x" in s and abs(s["x"] - first["x"]) + abs(s["y"] - first["y"]) < .1]
    h.stop_done(dict(say, done=True, steps=steps))
    assert [xy(p) for p in ahead()] == rest                      # the next one is next, in the same order
    h.stop_done(dict(say, done=False, steps=[]))
    assert xy(first) in [xy(p) for p in ahead()] and len(ahead()) == len(rest) + 1
    h.stop_done(dict(say, done=True, steps=[]))                  # a search area, or a quest that is not yours: no step to tick
    assert [xy(p) for p in ahead()] == rest
    with pytest.raises(ValueError):
        h.stop_done(dict(say, tasks=["nothing"], done=True, steps=[]))


def test_a_trip_starts_and_finishes_when_you_say_so(h):
    start(h)
    assert not h.view()["started"]
    with pytest.raises(ValueError):
        h.trip_do("finish")
    h.trip_do("start")
    was = [xy(p) for p in trip(h)["route"]]
    assert h.view()["started"]
    r = h.held()                                                 # a quest right beside the way asks, it does not join
    g = dict(h.planner._goals(h.ids[0], None, None)[0], task="new", x=r["order"][0][0] + .9, y=r["order"][0][1])
    own = [x for s in r["stops"] for x in s["goals"]]
    joins = lambda k: {x["task"] for s in h.planner._held(k, own + [g], {"new", *h.ids}, set(), lambda l: {"tasks": [x["task"] for x in l], "goals": l}) for x in s["goals"]}
    assert "new" in joins(dict(r, started=False)) and "new" not in joins(r)
    h.trip_do("finish")
    assert not h.view()["started"]
    h.undo()
    assert h.view()["started"] and [xy(p) for p in trip(h)["route"]] == was
