"""The helper gets better by itself: how you move, which quests you have, and a route that stays."""
import json
from math import hypot
from pathlib import Path

import numpy as np
import pytest

from gzwhelper import learn, readers
from gzwhelper.match import TaskMatcher
from gzwhelper.planner import Planner
from gzwhelper.state import State
from gzwhelper.track import CELL, Tracker

ROOT = Path(__file__).resolve().parent.parent
G = json.loads((ROOT / "data/guide.json").read_text("utf8"))
PLAIN = learn.PLAIN


def walks(p, n, seed=1, shift=0):
    rng, out = np.random.default_rng(seed), []
    for _ in range(n):
        b, h = {}, rng.uniform(0, 360)
        for _ in range(rng.integers(2, 6)):
            h += rng.normal(0, 35)
            key = int(np.clip(rng.normal(3 if rng.random() < .6 else -3, 1.5), -12, 12)) + shift
            learn.add(b, key, rng.uniform(6, 25), h + rng.choice([0, 0, 45, -45]), h)
        at = learn.went(p, b)[0] * (1 + rng.normal(0, .06) + 1j * rng.normal(0, .06))
        if rng.random() < .08:                          # died and came back somewhere else
            at += complex(*rng.normal(0, 150, 2))
        out.append({"at": 0, "to": [at.real, at.imag], "bins": b})
    return out


def test_it_learns_a_player_who_moves_differently():
    legs = walks(PLAIN | {"run": 5.8, "walk": 2.6, "turn": 5.0, "cut": 2}, 60, shift=1)
    model, plain, mine = learn.learn(legs[:30])
    assert model and mine < plain and abs(model["turn"] - 5) < 2.5
    new = legs[30:]                                     # walks it never saw
    assert learn.miss(model, new).mean() < .85 * learn.miss(learn.scale(legs[:30]), new).mean()


def test_it_leaves_well_alone_and_drops_a_bad_lesson():
    for seed in range(4):
        assert learn.learn(walks(PLAIN, 24, seed))[0] is None
    bad = PLAIN | {"turn": 14.0}
    t = Tracker({"v": 2, "legs": walks(PLAIN, 12), "model": bad, "score": [.1, .05]})
    assert t.how is not None and t.how["turn"] == 14
    t.fix(150, 150, 0), t.step(0, 90, (0., 0., 1., None))
    for i in range(60):
        t.step(i + 1, 90, (0., 60., .9, 12.))
    t.fix(150 + 60 * learn.RUN / CELL, 150, 61)
    assert t.d["model"] is None and len(t.d["legs"]) == 13 and t.d["score"][0] <= t.d["score"][1] / .98


def test_flights_and_short_hops_teach_nothing():
    t = Tracker()
    t.fix(150, 150, 0), t.step(0, 0, (0., 0., 1., None))
    for i in range(30):
        t.step(i + 1, 0, (0., 60., .9, 12.))
    t.fix(150, 190, 31)
    assert t.d["legs"] == []


def rows(names, heads):
    out = [{"t": f"{h} Region ({n})", "s": .99, "x": 80, "x2": 300, "y": y, "y2": y + 20} for h, n, y in heads]
    for name, y in names:
        out += [{"t": name.upper(), "s": .99, "x": 189, "x2": 420, "y": y, "y2": y + 20}, {"t": "IN PROGRESS", "s": .99, "x": 640, "x2": 760, "y": y + 14, "y2": y + 34}]
    return out


@pytest.fixture
def reader(tmp_path):
    st, m, reg = State(tmp_path / "s.json"), TaskMatcher(G["tasks"]), {t: v["region"] for t, v in G["tasks"].items()}

    def read(names, heads, now):
        r = rows(names, heads)
        st.see_tasks(readers.read_tasks_tab(r, m, "CSI", set(reg.values())), now)
        return st.see_groups(readers.read_task_groups(r, m, "CSI", set(reg.values())), reg, now)
    return st, read


def test_a_quest_gone_from_the_game_goes_from_the_helper(reader):
    st, read = reader
    three = [("Timber", 300), ("Bad Batch V", 400), ("Chopping Blocks", 500)]
    assert read(three, [("Sawmill", 3, 200)], 1000) == [] and len(st.d["tasks"]) == 3
    # half the list in view: nothing may be thrown out yet
    assert read([("Timber", 1300)], [("Sawmill", 2, 1200)], 5000) == []
    # the heading is scrolled away, the rest of that region comes into view: now it is complete
    assert read([("Chopping Blocks", 200)], [("Hunters Paradise", 4, 900)], 5002) == ["bad-batch-v"]
    assert st.status("bad-batch-v") is None and st.status("timber") == "active"


def test_a_misread_name_never_removes_a_quest(reader):
    st, read = reader
    read([("Timber", 300), ("Bad Batch V", 400)], [("Sawmill", 2, 200)], 1000)
    assert read([("Timber", 300), ("8ad 8xxch", 400)], [("Sawmill", 2, 200)], 5000) == [] and st.status("bad-batch-v") == "active"


def test_a_region_without_quests_has_no_heading(tmp_path):
    st, m, reg = State(tmp_path / "s.json"), TaskMatcher(G["tasks"]), {t: v["region"] for t, v in G["tasks"].items()}
    st.names = {t: v["name"] for t, v in G["tasks"].items()}
    who = m, "CSI", set(reg.values())
    top = {"t": "ACTIVE TASKS", "s": .99, "x": 66, "x2": 200, "y": 178, "y2": 198}
    over = [{"t": "PLAN B", "s": .99, "x": 169, "x2": 300, "y": 900, "y2": 920}, {"t": "FAILED", "s": .99, "x": 704, "x2": 760, "y": 914, "y2": 934}]

    def look(r, now):
        found = readers.read_tasks_tab(r, *who)
        st.see_tasks(found, now)
        return st.see_list(readers.read_task_view(r, *who), reg, now)
    old = {"bad-batch-vii": "active", "plan-b": "active", "timber": "active"}
    st.see_tasks(old, 1000)
    st.doubts(old, 1500)                                         # you died
    assert set(st.d["doubt"]) == set(old)
    a, b = rows([("Timber", 300), ("Bad Batch V", 400)], [("Sawmill", 3, 230)]), rows([("Bad Batch V", 300), ("Chopping Blocks", 400)], [])
    assert look([top, *a], 5000) == [] and st.status("bad-batch-vii") == "active"
    assert look(b + over, 5002) == ["bad-batch-vii"]             # all of it went by, and Hunters Paradise was not in it
    assert st.status("plan-b") == "failed" and st.status("timber") == "active" and not st.d["doubt"]
    st.see_tasks({"bad-batch-vii": "active"}, 6000)              # scrolled too fast: a part is missing, so nothing goes
    look([top, *rows([("Timber", 300)], [("Sawmill", 1, 230)])], 9000)
    assert look(rows([("Last Flight", 300)], [("Pha Lang Airfield", 1, 230)]) + over, 9002) == [] and st.status("bad-batch-vii") == "active"


def test_the_screens_after_a_death_say_what_failed(tmp_path, monkeypatch):
    import cv2
    from gzwhelper import app
    from gzwhelper.ocr import Ocr
    h = app.Helper(state_path=tmp_path / "s.json")
    w, h.watcher.notes_dir = h.watcher, tmp_path / "n"
    h.state.see_tasks({"cache-report-iii": "active", "plan-b": "active", "timber": "active"}, 1000)
    w.fell(1500)
    assert set(h.state.d["doubt"]) == {"cache-report-iii", "plan-b", "timber"}

    def screen(*lines):
        img = np.full((900, 1600, 3), (10, 10, 40), np.uint8)
        for i, l in enumerate(lines):
            cv2.putText(img, l, (500, 250 + 70 * i), cv2.FONT_HERSHEY_SIMPLEX, 1, (235, 235, 235), 2, cv2.LINE_AA)
        return img
    ocr = Ocr(threads=1)
    assert w.lost_quests(ocr, 1502, screen("YOU WERE KILLED BY", "RESPAWN IN BASE CAMP")) == []
    assert w.lost_quests(ocr, 1503, screen("TASK FAILED", "CACHE REPORT III")) == ["cache-report-iii"]
    assert w.lost_quests(ocr, 1504, screen("PLAN B", "IN PROGRESS", "TIMBER", "FAILED")) == []           # a list of what you have: read by its own reader
    assert h.state.status("cache-report-iii") == "failed" and h.state.status("plan-b") == "active"
    assert set(h.state.d["doubt"]) == {"plan-b", "timber"}       # not named: still asked about, until your list is read


def test_the_game_says_a_quest_failed():
    from gzwhelper import progress
    r = [{"t": "Cache Report III", "y": 10}, {"t": "Task failed", "y": 40}]
    names = {v["name"] for v in G["tasks"].values()}
    assert progress.toast_failed(r, {"cache-report-iii": ("Cache Report III", []), "plan-b": ("Plan B", [])}, names) == ["cache-report-iii"]
    assert progress.toast_failed(r, {"cache-report": ("Cache Report", [])}, names) == []


def test_accepting_quests_keeps_your_route():
    p = Planner(G)
    ids = [t for t, v in G["tasks"].items() if v["region"] in ("Pha Lang Airfield", "Sawmill", "YBL1")]
    rng = np.random.default_rng(3)
    pos, looked, moved = {"x": 148.5, "y": 135.6}, 0, 0
    for _ in range(12):
        mine = list(rng.choice(ids, 14, replace=False))
        tasks = {t: "active" for t in mine[:4]}
        first = p.plan(tasks, pos, {})["stops"][0]
        where, keep = (first["region"], first["lz"]["name"]), p.hold(first)
        order = [(r["x"], r["y"]) for r in first["route"]]
        for t in mine[4:]:
            tasks[t] = "active"
            stops = p.plan(tasks, pos, {}, keep=keep)["stops"]
            now = [(r["x"], r["y"]) for r in stops[0]["route"]]
            assert stops[0]["held"] and stops[0]["lz"]["name"] == where[1]
            back = [min(range(len(order)), key=lambda i: hypot(order[i][0] - x, order[i][1] - y)) for x, y in now if any(hypot(a - x, b - y) < .8 for a, b in order)]
            looked, moved = looked + 1, moved + (back != sorted(back))
            assert len(set(back)) == len(order)         # nothing you had is lost
            everything = {g["task"] for s in stops for u in [s, *s["then"]] for g in u["goals"]}
            assert t in everything or t in p.plan(tasks, pos, {})["placeless"] or len(stops) == 8
            keep = p.hold(stops[0])
            order = now
    assert moved <= looked * .05, (moved, looked)


def test_the_route_stays_when_its_quests_are_done():
    p = Planner(G)
    a = p.plan({"timber": "active", "sunny-skies": "active"}, None, {})["stops"][0]
    rest = {t: "active" for t in ("timber", "sunny-skies") if t not in a["tasks"] + [x for s in a["then"] for x in s["tasks"]]}
    after = p.plan(rest | {t: "done" for t in a["tasks"]}, None, {}, keep=p.hold(a))["stops"]
    assert after[0]["held"] and after[0]["over"] and after[0]["region"] == a["region"] and after[0]["out"]["name"] == a["out"]["name"]
    assert {(r["x"], r["y"]) for r in after[0]["route"]} == {(r["x"], r["y"]) for r in a["route"]} and all(r["been"] for r in after[0]["route"])


def test_glued_names_are_the_right_quest():
    m, wrong = TaskMatcher(G["tasks"]), []
    for t in G["tasks"].values():
        words = t["name"].split()
        for text in ("".join(words), " ".join(words[:-1]) + words[-1], t["name"].upper()):
            got = m.find(text, "CSI", t["region"])
            if got and G["tasks"][got]["name"] != t["name"]:
                wrong.append((text, got))
    assert not wrong
    assert m.find("BAD BATCHV") == "bad-batch-v" and m.find("CONTROLLED DELIVERYII") == "controlled-delivery-ii"


def test_only_accepted_quests_make_the_route():
    p = Planner(G)
    ids = [t for t, v in G["tasks"].items() if v["region"] in ("Pha Lang Airfield", "Sawmill", "YBL1")]
    rng = np.random.default_rng(5)
    for _ in range(15):
        mine = list(rng.choice(ids, 12, replace=False))
        tasks = {t: "active" if i < 5 else "available" for i, t in enumerate(mine)}
        for keep in (None, p.hold(p.plan(tasks, None, {})["stops"][0])):
            for s in p.plan(tasks, None, {}, keep=keep)["stops"]:
                on = {t for r in s["route"] for t in r["tasks"]}
                assert on <= set(mine[:5]) or not on & set(mine[:5]), "accepted and not accepted mixed"
    assert p.plan({mine[0]: "available"}, None, {})["stops"]        # nothing accepted yet: then show what you could take


def test_an_accept_right_before_you_leave_is_not_missed(tmp_path):
    import cv2
    from gzwhelper import screens
    from gzwhelper.watcher import Watcher
    w = Watcher.__new__(Watcher)
    st = State(tmp_path / "s.json")
    w.state, w.reads, w._prev, w._done, w._scale, w._late, w._wait_until, w._heading_at, w.track = st, {}, None, None, None, None, 0.0, 0.0, Tracker()
    w._open, w._unread = [None, 0.0, False], {"map": 0, "tasks": 0}
    read = []
    w.read = lambda tab, frame, now: read.append((tab, int(frame[0, 0, 0])))
    before = cv2.imread(str(ROOT / "data/fixtures/tasks2.png"))
    after = before.copy()
    after[600:640, 640:760] = 250                       # one status changes
    after[1200:1300, 1800:2200] = 250
    after[0, 0] = 77
    for i, f in enumerate((before, before, after)):
        w.look(f, 100 + i * .8)
    assert screens.active_tab(before) == "tasks" and len(read) == 1
    w.look(np.zeros_like(before), 102.4)                # closed at once
    assert len(read) == 2 and read[1][0] == "tasks" and w.reads["tasks"] == 100 + 2 * .8
    w.look(np.zeros_like(before), 103.2)
    assert len(read) == 2


def test_after_a_death_it_asks_for_a_look_at_your_quests(tmp_path):
    st = State(tmp_path / "s.json")
    st.see_position([150, 135], 1000), st.see_position([152, 137], 1100)
    assert "jumped" not in st.d
    st.see_position([142.4, 152.6], 1160, flew=True)
    assert "jumped" not in st.d
    st.see_position([133.7, 170.4], 1200)
    assert st.d["jumped"] == 1200


def test_no_two_page_functions_share_a_name():
    import re
    page = (ROOT / "gzwhelper/ui.html").read_text("utf8")
    names = re.findall(r"^(?:async )?function (\w+)|^const (\w+)=", page, re.M)
    names = [a or b for a, b in names]
    assert len(names) == len(set(names)), {n for n in names if names.count(n) > 1}


def test_every_accepted_quest_gets_a_trip():
    p = Planner(G)
    placed = [t for t, v in G["tasks"].items() if v["region"] != "Hideout"]
    rng = np.random.default_rng(7)
    for n in (32, 60):
        mine = set(rng.choice(placed, n, replace=False))
        plan = p.plan({t: "active" for t in mine}, {"x": 150, "y": 140}, {})
        got = {g["task"] for s in plan["stops"] for u in [s, *s["then"]] for g in u["goals"]}
        assert mine - got - set(plan["placeless"]) == set()


def test_quest_keys_open_a_door_at_the_quest():
    p, checked = Planner(G), 0
    for tid, keys in p.task_keys.items():
        for k in keys:
            doors, spots = [G["doors"][i] for i in G["key_guide"][k]["doors"]], G["tasks"][tid]["spots"]
            if doors and spots:
                checked += 1
                assert min(hypot(d["x"] - s["x"], d["y"] - s["y"]) for d in doors for s in spots) * CELL < 30, (tid, k)
    assert checked >= 15
    assert p.task_keys["delayed-package-turncoat-quest-5"] == [next(k for k, v in G["key_guide"].items() if v["name"] == "Hangar 03 Key")]
    trip = p.plan({"delayed-package-turncoat-quest-5": "active"}, None, {})["stops"][0]
    assert any("hangar-03" in k for s in [trip, *trip["then"]] for k in s["keys"])


def test_it_asks_before_a_quest_joins_your_trip(tmp_path, monkeypatch):
    from gzwhelper import app
    h = app.Helper(state_path=tmp_path / "s.json")
    monkeypatch.setattr(h.details, "want", lambda ids: None)
    mates = {}
    monkeypatch.setattr(h.team, "wants", lambda: dict(mates))
    p = h.planner
    # a quest of mine with others lying near its way
    exact = [t for t, v in G["tasks"].items() if v["spots"] and v["region"] not in (None, "Hideout")]
    for mine in exact:
        trip = p.plan({mine: "active"}, None, {})["stops"][0]
        close = [q for q in p.nearby(trip, {t: "mate" for t in exact if t != mine}) if q["extra"] > 1]
        if len(close) > 2:
            break
    own, mate, free = (q["task"] for q in close[:3])
    h.state.see_tasks({mine: "active"})
    yours = lambda v: next(s for s in v["plan"]["stops"] if not s.get("team"))       # a trip for the whole team is only offered
    route = lambda v: [t for r in yours(v)["route"] for t in r["tasks"]]
    first = h.view()
    assert first["nearby"] == [] and set(route(first)) == {mine}
    h.state.see_tasks({own: "active"})
    mates[mate] = "active"
    v = h.view()
    kinds = {q["task"]: q["kind"] for q in v["nearby"]}
    assert set(route(v)) - {own} == {mine} and kinds[mate] == "mate"          # asked, not added
    h.answer(mate, "add")
    v = h.view()
    s = yours(v)
    assert mate in route(v) and mate in [t for u in [s, *s["then"]] for t in u.get("theirs", [])] and mate not in [t for u in [s, *s["then"]] for t in u["tasks"]]
    assert mine in route(v) and mate not in [q["task"] for q in v["nearby"]]
    assert not any(mate in r["tasks"] for o in v["plan"]["stops"] if o is not s and not o.get("team") for r in o["route"])     # only on this trip
    assert v["tasks"][mate]["status"] == "theirs"
    h.answer(mate, "drop")
    v = h.view()
    assert mate not in route(v) and mate not in [q["task"] for q in v["nearby"]]       # taken off and not asked again
    h.state.d["asked"]["no"].clear()
    h.plan_key = None
    h.view(), h.answer(mate, "add"), h.view()
    mates.clear()                                                   # they left for a moment: nothing is finished
    assert [r["been"] for r in yours(h.view())["route"] if mate in r["tasks"]] and not any(r["been"] for r in yours(h.view())["route"] if mate in r["tasks"])
    mates[free] = "active"                                          # back, and their quest is finished: still on your route, as done
    assert all(r["been"] for r in yours(h.view())["route"] if mate in r["tasks"]) and mate in route(h.view())
    mates.clear()
    if own in kinds:
        h.answer(own, "add")
        assert own in route(h.view())
    with pytest.raises(ValueError):
        h.answer("no-such-quest", "add")
