"""The loot log, keep-or-sell, outposts and trips that move on by themselves."""
import json
from pathlib import Path

import cv2
import pytest

from gzwhelper import loot
from gzwhelper.match import ItemMatcher
from gzwhelper.planner import Planner
from gzwhelper.state import State

ROOT = Path(__file__).resolve().parent.parent
G = json.loads((ROOT / "data/guide.json").read_text("utf8"))
P = loot.Prices(ROOT / "data/prices.json")
SHOTS = ROOT / "data/fixtures/loot"
HERE = {"x": 135.7, "y": 168.3, "off": 12, "lost": False}


def finds(tmp_path):
    return loot.Finds(State(tmp_path / "s.json"), P, ItemMatcher(G["items"]), G["loot"])


@pytest.mark.skipif(not SHOTS.is_dir(), reason="no game pictures on this PC")
def test_names_are_read_off_the_real_screen():
    from gzwhelper.ocr import Ocr
    ocr, want = Ocr(threads=2), {"cola": ("Sunrise Cola", ["Take"]), "case": ("Briefcase", ["Loot"]), "door": ("Door", ["Open", "Close", "Unlock"]), "none": None}
    for n, w in want.items():
        f = cv2.resize(cv2.imread(str(SHOTS / f"{n}.jpg")), (2560, 1440), interpolation=cv2.INTER_CUBIC)
        assert loot.prompt_open(f) == bool(w) and (not w or loot.read_prompt(ocr, f) == w), n
    f = cv2.resize(cv2.imread(str(SHOTS / "bag.jpg")), (2560, 1440), interpolation=cv2.INTER_CUBIC)
    assert loot.looting(ocr, f) and "Common Credit Card" in [P.label(t) for t in loot.labels(ocr, f, loot.CARRIED)]


def test_a_container_is_one_entry_with_what_you_took(tmp_path):
    f = finds(tmp_path)
    f.seen("Briefcase", ["Loot"], HERE, 1000)
    f.search([], ["Mackerel"], HERE, 1001)
    f.search(["Gold Credit Card", "Sunrise Cola"], ["Mackerel"], HERE, 1002)
    f.search(["Sunrise Cola"], ["Mackerel", "Gold Credit Card"], HERE, 1003)
    log = f.s.d["finds"]
    assert len(log) == 1 and log[0]["box"] == "Briefcase" and sorted(log[0]["in"]) == ["Gold Credit Card", "Sunrise Cola"] and log[0]["took"] == ["Gold Credit Card"]
    f.seen("Purse", ["Loot"], HERE, 1100)               # grabbed too quickly to be seen inside
    f.search([], ["Gold Credit Card"], HERE, 1101)
    f.search([], ["Gold Credit Card", "Diamond Ring"], HERE, 1102)
    assert log[1]["took"] == ["Diamond Ring"] == log[1]["in"]


def test_your_best_spots_come_first(tmp_path):
    f = finds(tmp_path)
    far = dict(HERE, x=140.0)
    for i in range(3):
        f._add("Safe", ["Diamond Ring"] if i else ["Sunrise Cola"], HERE, 1000 + i)
    f._add("Safe", ["Plutonium Canister"], far, 2000)
    f._add("Safe", ["Plutonium Canister"], dict(far, x=150, off=300), 2000)       # no idea where that was
    top = f.spots()
    assert [s["x"] for s in top] == [140.0, 135.7] and top[1]["looks"] == 3 and top[1]["each"] == round(2 * 7700 / 3)


def test_keep_sell_or_leave():
    a = loot.Advice(G, P)
    t, h = next((t, h) for t, v in G["tasks"].items() for h in v.get("hand") or [] if h["name"] in P.items)
    assert a.about(h["name"], {t: "active"}, {}, {})["do"] == "keep"
    assert a.about("Diamond Ring", {t: "done" for t in G["tasks"]}, {}, {})["do"] in ("sell", "later")
    assert a.about("Sunrise Cola", {t: "done" for t in G["tasks"]}, {}, {})["do"] == "small"
    part = next(i for i, v in G["items"].items() if v["cat"] == "hideout" and v["name"] in P.items)
    got = a.about(G["items"][part]["name"], {}, {part: 2}, {})
    assert got["do"] == "keep" and "2 more" in " ".join(got["why"])


def plan(status, **k):
    return Planner(G).plan(status, k.pop("pos", None), {}, now=1000, **k)["stops"]


def test_quests_you_are_on_come_first_and_finished_stops_move_on():
    with_spots = [t for t, v in G["tasks"].items() if v["spots"] and v["region"] != "Hideout"]
    mine, rest = with_spots[0], with_spots[1:30]
    status = {mine: "active"} | {t: "available" for t in rest}
    stops = plan(status)
    assert mine in stops[0]["tasks"] + [x for s in stops[0]["then"] for x in s["tasks"]]
    been = {f"{p['x']:.2f},{p['y']:.2f}" for p in stops[0]["route"]}
    later = plan(status, been=been)
    assert not later[0]["over"] and later[-1]["over"]
    half = plan(status, been=set(list(been)[:1]))
    assert sum(p["been"] for s in half for p in s["route"]) >= 1


def test_take_an_outpost_before_a_big_trip():
    t = next(t for t, v in G["tasks"].items() if len(v["spots"]) >= 4 and max(abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]) for a in v["spots"] for b in v["spots"]) < 6
             and len({(round(s["x"]), round(s["y"])) for s in v["spots"]}) >= 4)
    s = G["tasks"][t]["spots"][0]
    near = lambda owner, until=None, d=2: {"x": s["x"] + d, "y": s["y"], "owner": owner, "at": 900, "until": until}
    far = near("yours", d=25)
    back = lambda posts: plan({t: "active"}, outposts=posts)[0]["back"]
    b = back({"Gladiator": near("enemy"), "Knight": far})
    assert b["name"] == "Gladiator" and b["take"] and b["instead"]["name"] == "Knight"
    assert back({"Gladiator": near("enemy", until=2000), "Knight": far})["name"] == "Knight"      # just captured: nobody can take it yet
    b = back({"Argos": near("yours"), "Gladiator": near("enemy", d=3)})
    assert b["name"] == "Argos" and not b["take"]
    assert back({}) is None
    # halfway through, or already standing among the stops: no long way round for one
    posts, stop = {"Gladiator": near("enemy"), "Knight": far}, plan({t: "active"})[0]["route"][0]
    assert not plan({t: "active"}, outposts=posts, been={f"{stop['x']:.2f},{stop['y']:.2f}"})[0]["back"]["take"]
    away = {"Cobra": near("enemy", d=9), "Knight": far}
    assert not plan({t: "active"}, outposts=away, pos={"x": s["x"] - 2, "y": s["y"]})[0]["back"]["take"]


def test_the_trip_ends_where_you_fly_out():
    from gzwhelper.planner import dist, shortest
    a, b, c = ({"x": x, "y": 0} for x in (1, 2, 3))
    assert shortest({"x": 2, "y": 1}, [a, b, c], [{"x": 0, "y": 0}])[0][-1] is a        # the way out decides the order
    status = {t: "active" for t, v in list(G["tasks"].items())[:40] if v["spots"]}
    for s in plan(status):
        assert s["out"]["cells"] == round(min(dist(s["route"][-1], z) for z in G["lz"]), 1), s["region"]
    s = plan(status)[0]
    camp = {"Cobra": {"x": s["out"]["x"], "y": s["out"]["y"], "owner": "enemy", "at": 900, "until": 2000}}
    moved = plan(status, outposts=camp)[0]
    assert dist(moved["out"], camp["Cobra"]) > 2.5


def test_a_finished_trip_still_shows_the_way_out():
    status = {t: "active" for t, v in list(G["tasks"].items())[:40] if v["spots"]}
    first = plan(status)[0]
    been = {f"{p['x']:.2f},{p['y']:.2f}" for p in first["route"]}
    end = {k: first["route"][-1][k] for k in ("x", "y")}
    after = plan(status, been=been, pos=end)
    assert after[-1]["over"] and all(s["leave"] == after[-1]["out"] for s in after if not s["over"] and not s["walk"])
    assert any(s["leave"] for s in after)
    assert not any(s["leave"] for s in plan(status, been=been, pos={"x": end["x"] + 60, "y": end["y"]}))      # flown home


def test_what_is_built_asks_for_nothing_and_crafting_parts_are_kept():
    s = next(s for s in G["hideout"]["stations"] for l in s["levels"][:1] if any(G["items"][i]["name"] in P.items for i, _ in l["cost"]))
    part = next(i for i, _ in s["levels"][0]["cost"] if G["items"][i]["name"] in P.items)
    name, done = G["items"][part]["name"], {t: "done" for t in G["tasks"]}
    g = dict(G, recipes=[])
    all_built = {s["id"]: len(s["levels"]) for s in G["hideout"]["stations"]}
    assert loot.Advice(g, P).about(name, done, {}, {}, {})["do"] == "later"
    assert loot.Advice(g, P).about(name, done, {}, {}, all_built)["do"] != "later"
    craft = dict(G, recipes=[{"makes": "Test Kit", "needs": [[part, 2]], "gives": [], "apart": False}])
    got = loot.Advice(craft, P).about(name, done, {}, {}, all_built)
    assert got["do"] == "later" and got["why"] == ["Crafts Test Kit"]
    assert loot.Advice(craft, P).about(name, done, {}, {part: 2}, all_built)["do"] != "later"      # enough for one already
    apart = dict(G, recipes=[{"makes": "x", "needs": [[part, 1]], "gives": [[part, 3]], "apart": True}])
    got = loot.Advice(apart, P).about(name, done, {}, {}, all_built)
    assert got["do"] != "later" and "take it apart" in got["why"][-1]
