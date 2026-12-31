from gzwhelper.match import TaskMatcher, ItemMatcher
from gzwhelper.planner import Planner
from gzwhelper.state import State


def task(name, region="Sawmill", spots=(), **k):
    return dict({"name": name, "vendor": "Gunny", "region": region, "type": "", "level": 1, "prereq": [], "summary": "",
                 "goals": [], "rewards": [], "spots": list(spots), "items": [], "url": ""}, **k)


def spot(x, y, text="go"):
    return {"x": x, "y": y, "text": text, "exact": False, "off": 3}


TASKS = {"mj2": task("Mysterious Justice II"), "mj3": task("Mysterious Justice III"),
         "lf-k": task("Lost and Found", "Kiu Vongsa"), "lf-p": task("Lost and Found", "Pha Lang")}


def test_numerals_never_mix():
    m = TaskMatcher(TASKS)
    assert m.find("Mysterious Justice II") == "mj2"
    assert m.find("Mysterious Justlce Ill") == "mj3"
    assert m.find("Mysterious Justice") is None
    assert m.find("Mysterious Justice IV") is None


def test_shared_names_need_your_faction():
    m = TaskMatcher(TASKS)
    assert m.find("Lost and Found") is None
    assert m.find("Lost and Found", "CSI") == "lf-k"


def test_items():
    names = ["Water Pump", "Mechanical Parts", "Military Software", "Refrigerant", "Graphics Card"]
    m = ItemMatcher({n: {"name": n, "cat": "hideout"} for n in names})
    assert [m.find(t) for t in ("Water", "MParts", "MilSoft", "Refrige...", "GPU", "FMJ 5...")] == \
        [None, "Mechanical Parts", "Military Software", "Refrigerant", "Graphics Card", None]


def guide(tasks):
    return {"tasks": tasks, "items": {}, "keys": {}, "upgrades": [], "loot": [], "item_spots": [], "top_loot": [], "regions": {},
            "lz": [{"name": "A", "x": 100, "y": 100}, {"name": "B", "x": 150, "y": 150}]}


def test_shared_trip_beats_single_and_done_is_dropped():
    g = guide({"a": task("A", spots=[spot(149, 150)]), "b": task("B", spots=[spot(151, 150)]), "c": task("C", spots=[spot(101, 100)])})
    p, me = Planner(g), {"x": 125, "y": 125}
    stops = p.plan({"a": "active", "b": "active", "c": "active"}, me, {})["stops"]
    assert stops[0]["tasks"] == ["a", "b"] and stops[0]["lz"]["name"] == "B"
    assert [s["tasks"] for s in p.plan({"a": "done", "b": "ignored", "c": "active"}, me, {})["stops"]] == [["c"]]
    assert p.plan({}, None, {})["stops"] == []


def test_correction_holds_until_the_game_changes(tmp_path):
    s = State(tmp_path / "s.json")
    s.see_tasks({"a": "active"}); s.fix_task("a", "done"); s.see_tasks({"a": "active"})
    assert s.status("a") == "done"
    s.see_tasks({"a": "available"})
    assert s.status("a") == "available"


def test_locked_zone_is_shown_but_not_used():
    p = Planner(guide({"a": task("A", spots=[spot(149, 150)])}))
    p.learn({"lz": {"A": [100, 100]}, "absent": {"B": 2}, "region": {}})
    s = p.plan({"a": "active"}, None, {})["stops"][0]
    assert s["lz"]["name"] == "A" and s["unlock"]["name"] == "B"
    assert {z["name"]: z["state"] for z in p.lz} == {"A": "open", "B": "locked"}


def test_only_chests_beside_a_door_count_as_locked():
    from gzwhelper.build_data import locks, top_loot
    access = [{"id": "k", "type": "key", "name": "Villa\u2019s Key", "region": "R", "relatedItemIds": ["i"],
               "positions": [{"type": "possible-enemy-camp", "labelEn": n, "region": "R", "sourceMapPx": [900, 900]} for n in ("Camp", "Boss")]},
              {"id": "d", "type": "door", "name": "door", "region": "R", "relatedAccessIds": ["k"], "positions": [{"sourceMapPx": [100, 100]}]},
              {"id": "code", "type": "door", "name": "keypad", "region": "R", "positions": []}]
    box = lambda x, tier="A3", kind="gear": {"px": x, "py": 100, "container": "Crate", "tier": tier, "type": kind}
    z = {"loot_boxes": [box(103), box(101, "A1", "common"), box(140)], "loot_safes": [box(99, kind="valuables")],
         "keys": [{"name": "Villa's Key", "found_in": {"quests": [{"name": "Big Fish"}], "loose_spots": [], "area_hints": []}}]}
    best = top_loot(z)
    doors, keys = locks(access, z, best)
    assert [b.get("lock") for b in best] == [0, None, 0]
    assert len(doors) == 1 and sum(b["n"] for b in doors[0]["boxes"]) == 3
    assert keys["k"]["doors"] == [0] and keys["k"]["quests"] == ["Big Fish"]
    assert [s["what"] for s in keys["k"]["sources"]] == ["Camp, Boss"]


def test_a_fight_is_one_entry_until_it_ends(tmp_path):
    s = State(tmp_path / "s.json")
    s.see_position([100, 100], now=1000)
    assert s.see_fights([(150, 150, 2)], now=1000) == 1
    assert s.see_fights([(150.3, 150, 2)], now=1300) == 0          # the same circle, still there
    assert s.see_fights([(150, 150, 2), (101, 100, 2)], now=2000) == 2   # over ten minutes later: new
    assert [f["mine"] for f in s.d["fights"]] == [False, False, False]   # position too old to say
    s.see_position([101, 101], now=3000)
    s.see_fights([(101, 100, 2)], now=3000)
    assert s.d["fights"][-1]["mine"]


def test_quest_markers_and_containers():
    from gzwhelper.quests import markers, where_from
    at = lambda x: {"map_px": [x, 100], "property": "AreaCenter"}
    hidden = [{"visible": False, "description": None, "positions": [at(x)]} for x in (100, 200)]
    goal = {"visible": True, "description": "Find him", "positions": []}
    m = markers({"objectives": hidden + [goal]})
    assert len(m) == 2 and m[0]["text"] == "Find him (one of 2 possible spots)" and not m[0]["exact"]
    assert len(markers({"objectives": hidden + [dict(goal, positions=[at(5)])]})) == 1
    src = [{"table": {"slug": "purse"}, "rule_share": .5, "containers": {"loot_boxes": 3}},
           {"table": {"slug": "lab"}, "family": "loose", "containers": {}, "location_tag": "LootSystem.LooseLoot.Misc.Drugs.Laboratory"}]
    w = where_from(src, {"ai": {"regions": [{"region": "Ban Pa"}]}})
    assert w == {"tables": {"purse": .5}, "loose": ["laboratory drugs"], "enemies": ["Ban Pa"]}
    g = guide({"a": task("A", region="R", hand=[{"name": "Pass", "slug": "p", "n": 2, "pic": "x"}])})
    g["regions"] = {"R": {"x": 100, "y": 100}}
    g["areas"], g["boxes"] = [], {"tables": ["purse", "other"], "rows": [[101, 100, "Purse", 0], [101.2, 100, "Purse", 0], [140, 140, "Purse", 0], [100, 100, "Bin", 1]]}
    stop = Planner(g).plan({"a": "active"}, None, {}, {"a": {"spots": [], "items": [w]}})["stops"][0]
    assert stop["kind"] == "hunt" and stop["goals"][0]["boxes"] == [("Purse", 2)]


def test_hideout_builds_only_what_the_quest_needs():
    from gzwhelper.hideout import cheapest
    lv = lambda n, cost, gives, asks={}: {"level": n, "name": str(n), "cost": cost, "gives": gives, "asks": asks}
    S = [{"id": "pit", "room": "Lab", "levels": [lv(1, [["steel", 3]], {"Heat": 1})]},
         {"id": "tank", "room": "Lab", "levels": [lv(1, [["steel", 1]], {"Ext": 2}, {"Heat": 1}), lv(2, [["gold", 9]], {"Ext": 5}, {"Heat": 1})]},
         {"id": "drum", "room": "Lab", "levels": [lv(1, [["plastic", 2]], {"Ext": 1})]},
         {"id": "fan", "room": "Lab", "levels": [lv(1, [["pc", 1]], {"Safe": 1}, {"Power": 1})]},
         {"id": "glass", "room": "Lab", "levels": [lv(1, [], {"Ana": 1})]},
         {"id": "gen", "room": "Utility", "levels": [lv(1, [["oil", 1]], {"Power": 9})]}]
    ids = [s["id"] for s, _ in cheapest(S, "Lab", {"Ext": 3, "Heat": 1, "Safe": 1}, {}, {"steel": 5})]
    assert set(ids) == {"pit", "tank", "drum", "fan", "gen"}           # not the glass set, and not the dear tank
    assert ids.index("gen") < ids.index("fan") and ids.index("pit") < ids.index("tank")
    assert [s["id"] for s, _ in cheapest(S, "Lab", {"Ext": 3}, {"pit": 1, "drum": 1}, {})] == ["tank"]
    assert cheapest(S, "Lab", {"Ext": 99}, {}, {}) is None


def test_trips_include_quests_you_could_accept_and_avoid_fights():
    g = guide({"a": task("A", spots=[spot(149, 150)]), "b": task("B", spots=[spot(151, 150)]), "c": task("C", spots=[spot(150, 160)])})
    st = {"a": "active", "b": "available", "c": "available"}
    trip = Planner(g).plan(st, None, {})["stops"][0]
    assert trip["tasks"] == ["a"] and trip["pick_up"] == ["b"] and not trip["then"]
    assert [t["pick_up"] for t in Planner(g).plan(st, None, {})["stops"]] == [["b"], ["c"]]        # not accepted: a trip of its own, after yours
    calm = Planner(g).plan(st, None, {})["stops"][0]["score"]
    hot = Planner(g).plan(st, None, {}, fights=[{"x": 150, "y": 150}], outposts={"Thor": {"x": 152, "y": 150, "owner": "enemy"}})["stops"][0]
    assert hot["score"] == calm - 9 and hot["foes"][0]["name"] == "Thor"


def test_hideout_totals_beat_an_older_locker_reading(tmp_path):
    s = State(tmp_path / "s.json")
    s.see_locker(0, {"ind": 1, "steel": 5}, now=100)
    s.see_station({"station": "tank", "level": 1, "parts": {"ind": [3, 1]}}, now=200)
    assert s.stock() == {"ind": 3, "steel": 5}
    s.see_locker(0, {"ind": 2, "steel": 5}, now=300)
    assert s.stock()["ind"] == 2


def test_the_route_only_visits_real_markers():
    g = guide({"a": task("A", spots=[spot(149, 150), spot(152, 153)]), "b": task("B", spots=[spot(150, 160)])})
    trip = Planner(g).plan({"a": "active", "b": "active"}, None, {})["stops"][0]
    marks = {(149, 150), (152, 153), (150, 160)}
    assert {(p["x"], p["y"]) for p in trip["route"]} == marks and (trip["x"], trip["y"]) in marks
    assert trip["lz"]["cells"] == trip["route"][0]["cells"]


def test_shortest_walk():
    from gzwhelper.planner import shortest
    pts = [{"x": x, "y": 0} for x in (5, 1, 9, 3, 7, 2, 8, 4)]
    assert [p["x"] for p in shortest({"x": 0, "y": 0}, pts)[0]] == [1, 2, 3, 4, 5, 7, 8, 9]


RUNS, STILL = (0, 40, .9, 11), (0, 1, .9, None)


def _walk(t, start, heading, seconds, move=RUNS):
    for i in range(int(seconds)):
        t.step(start + i + 1, heading, move)
    return start + int(seconds)


def test_dot_follows_the_compass_and_learns_your_pace():
    from gzwhelper.track import CELL, RUN, Tracker
    t = Tracker()
    assert t.guess() is None                       # no start without a map
    t.fix(150, 150, 0); t.step(0, 90, STILL)
    now = _walk(t, 0, 90, 60)
    g = t.guess()
    assert abs(g["x"] - 150 - 60 * RUN / CELL) < .15 and abs(g["y"] - 150) < .01 and g["off"] > 40
    # you are really a sixth faster: each map check brings the guess closer
    x, errors = 150, []
    for _ in range(6):
        x += 60 * 5.8 / CELL
        errors.append(abs(t.guess()["x"] - x) * CELL)
        t.fix(x, 150, now); t.step(now, 90, STILL)
        now = _walk(t, now, 90, 60)
    assert errors[-1] < 25 < 45 < errors[0]


def test_diagonal_running_and_walking_pace():
    from gzwhelper.track import WALK, Tracker
    t = Tracker(); t.fix(150, 150, 0); t.step(0, 0, STILL)
    now = _walk(t, 0, 0, 40, (43, 40, .9, 11))     # facing north, running forward and right
    g = t.guess()
    assert abs((g["x"] - 150) - (g["y"] - 150)) < .02 and g["x"] > 151
    t.fix(150, 150, now); t.step(now, 0, STILL)
    _walk(t, now, 0, 40, (0, 20, .9, 4))           # the ground goes by slowly: walking
    assert 30 * WALK < t.guess()["walked"] < 45 * WALK


def test_standing_flights_and_no_compass_do_not_mislead():
    from gzwhelper.track import Tracker
    t = Tracker(); t.fix(150, 150, 0); t.step(0, 0, STILL)
    _walk(t, 0, 45, 30, STILL)                     # looking around on the spot
    assert (t.guess()["x"], t.guess()["y"]) == (150, 150)
    now = _walk(t, 30, 0, 30)
    t.fix(150, 190, now)                           # 3.9 km in a minute was a helicopter
    assert t.d["den"] == 0 and not t.d["checks"] and t.guess()["y"] == 190
    t.step(now, 0, STILL); _walk(t, now, None, 90)     # compass gone: stop guessing and say so
    assert t.guess()["lost"] and t.guess()["walked"] < 45


def test_a_known_container_stops_the_drift_but_teaches_nothing():
    from gzwhelper.track import Tracker
    t = Tracker(); t.fix(150, 150, 0); t.step(0, 90, STILL); now = _walk(t, 0, 90, 60)
    t.hint(152.8, 150.1, now)
    assert (t.guess()["x"], t.guess()["y"]) == (152.8, 150.1) and t.guess()["off"] < 16
    t.fix(153, 150, now + 5)
    assert not t.d["checks"] and t.d["den"] == 0


def test_a_restart_carries_on_from_where_you_were():
    from time import time
    from gzwhelper.track import Tracker
    t = Tracker(); now = time()
    t.fix(150, 150, now - 40); t.step(now - 40, 90, STILL); _walk(t, now - 40, 90, 40)
    kept = t.saved(); again = Tracker(dict(kept))
    assert again.guess()["x"] == t.guess()["x"] > 150.8 and again.guess()["off"] > t.guess()["off"]
    again.fix(153, 150, now + 60)                   # a carried-over start is too loose to learn from
    assert not again.d["checks"] and again.guess()["off"] == 8
    kept["here"][2] -= 600                          # too long ago: wait for the map instead
    assert Tracker(kept).guess() is None
