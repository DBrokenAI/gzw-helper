"""Steps that are finished, and nothing else that looks like it."""
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import progress, readers
from gzwhelper.progress import TOAST, Progress, toast, toast_at
from gzwhelper.state import State

FIX = Path(__file__).resolve().parent.parent / "data" / "fixtures"
TANK = {"task": "a-single-drop", "text": "Check the first tanker truck", "x": 182.25, "y": 156.78, "exact": True}
RECON = {"task": "combat-sweep-vi", "text": "Recon the construction site", "x": 174.54, "y": 158.42, "exact": True, "by": "reach"}
GUEST = {"task": "sunny-skies", "text": "Investigate the Sunny Skies Guest House and report your findings to Banshee", "x": 178.18, "y": 161.42, "exact": True}
NAMES = {"a-single-drop": "A Single Drop", "combat-sweep-vi": "Combat Sweep VI", "sunny-skies": "Sunny Skies"}
at = lambda g, m=0: {"x": g["x"] + m / 97.5, "y": g["y"], "off": 8}


def said(*lines):
    return [{"t": t, "x": 20, "x2": 300, "y": 10 + 26 * i, "y2": 30 + 26 * i, "s": .99} for i, t in enumerate(lines)]


SECOND = TANK | {"text": "Check the second tanker truck", "x": 183.06, "y": 158.04}
MINE = {"a-single-drop": ("A Single Drop", [TANK, SECOND]), "combat-sweep-vi": ("Combat Sweep VI", [RECON]), "sunny-skies": ("Sunny Skies", [GUEST]),
        "business-or-pleasure": ("Business or Pleasure", [{"text": "Use the SD autocracker to access and transfer all the data from a PC", "n": 2},
                                                            {"text": "Access the flight manifest database", "n": 4}])}


@pytest.mark.parametrize("lines", [("Terminal", "Location Discovered", "+30 Experience points earned"), ("Sunny Skies", "Location Discovered", "+30 Experience points earned"),
                                   ("Construction site", "Location Discovered", "+30 Experience points earned"), ("Level up", "20"), ("+300 Experience points earned",),
                                   ("Some Other Quest", "Objective completed:", "Check the first tanker truck")])
def test_xp_for_a_new_place_never_finishes_a_step(lines):
    assert toast(said(*lines), MINE) == []


@pytest.mark.parametrize("lines, step", [
    (("Business or Pleasure", "Objective completed:", "Use the SD autocracker to access an..."), "Use the SD"), (("A Single Drop", "Objective completed:", "Check the second tanker truck"), "Check the second"),
    (("A Single Drop", "Objective completed", "Check the first tanker truck"), "Check the first"), (("Sunny Skies", "Objective completed:", "Investigate the Sunny Skies Guest H..."), "Investigate")])
def test_the_message_of_the_game_does(lines, step):
    got = toast(said(*lines), MINE)
    assert len(got) == 1 and got[0]["text"].startswith(step) and MINE[got[0]["task"]][0] == lines[0]


def test_two_messages_at_once():
    got = toast(said("Terminal", "Location Discovered", "+30 Experience points earned", "A Single Drop", "Objective completed:", "Check the second tanker truck",
                     "Business or Pleasure", "Objective completed:", "Access the flight manifest data..."), MINE)
    assert [g["text"][:10] for g in got] == ["Check the ", "Access the"]


@pytest.mark.skipif(not (FIX / "toast" / "done.jpg").exists(), reason="no game pictures on this PC")
def test_the_two_real_messages():
    """Both seen in one raid on 2026-12-31, two minutes apart."""
    from gzwhelper.ocr import Ocr
    ocr, (y0, y1, x0, x1) = Ocr(threads=1), TOAST
    got = {}
    for n in ("done", "found"):
        f = cv2.resize(cv2.imread(str(FIX / "toast" / f"{n}.jpg")), (2560, 1440), interpolation=cv2.INTER_CUBIC)
        assert (toast_at(f) is not None) == (n == "done"), n             # the green edge
        part = cv2.resize(f[1270:y1, x0:x1], None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
        got[n] = [g["text"][:10] for g in toast(readers.lines(ocr, part, (0, part.shape[0], 0, part.shape[1])), MINE)]
    assert got == {"done": ["Use the SD"], "found": []}


@pytest.mark.skipif(not (FIX / "map1.png").exists(), reason="no game pictures on this PC")
def test_no_box_in_other_pictures():
    for f in [*FIX.glob("*.png"), *FIX.glob("hud*.jpg")]:
        assert toast_at(cv2.resize(cv2.imread(str(f)), (2560, 1440))) is None, f.name


def test_a_tick_on_a_shared_circle_is_the_first_step_there(tmp_path):
    """Three steps of Business or Pleasure share the circle at the terminal."""
    p = Progress(State(tmp_path / "s.json"))
    S = [{"task": "b", "text": f"step {n}", "n": n, "x": 182.8, "y": 158.4, "marks": [[182.87, 158.5]]} for n in (2, 4, 5)]
    assert [g["n"] for g in p.map(S, [(182.87, 158.5)], [(183.0, 158.4)])] == [2]
    assert p.map(S, [(182.87, 158.5)], []) == [] and not p.how(S[1])


def test_being_there_and_leaving(tmp_path):
    p, t = Progress(State(tmp_path / "s.json")), 1000
    for i in range(30):
        assert p.walk([TANK], at(TANK), t + i) == [TANK]
    assert not p.how(TANK)                                              # standing there proves nothing yet
    p.walk([TANK], at(TANK, 200), t + 40)
    assert p.how(TANK) == "left" and not p.done(TANK)                   # only a reason to ask
    p.mark(TANK, "notice")
    assert p.done(TANK)
    p.clear(TANK)                                                       # "Not yet"
    p.walk([TANK], at(TANK, 220), t + 60)
    assert not p.how(TANK)
    for i in range(5):                                                  # only walking past
        p.walk([TANK], at(TANK), t + 100 + i)
    p.walk([TANK], at(TANK, 200), t + 120)
    assert not p.how(TANK)


def test_a_go_there_step_is_done_on_arrival(tmp_path):
    p = Progress(State(tmp_path / "s.json"))
    for i in range(6):
        p.walk([RECON], at(RECON), 1000 + i)
    assert p.how(RECON) == "reach"


def test_the_box_in_the_game_has_the_last_word(tmp_path):
    p = Progress(State(tmp_path / "s.json"))
    p.mark(TANK, "left")
    p.panel("a-single-drop", [[TANK["text"], False]])
    assert not p.how(TANK)
    p.panel("a-single-drop", [[TANK["text"], True]])
    assert p.how(TANK) == "tasks"
    p.clear(TANK), p.mark(TANK, "left"), p.mark(TANK, "you")
    assert len(p.d["a-single-drop"]) == 1                               # the guess, and its question, are gone
    p.keep({"combat-sweep-vi"})                                         # failed: next time from the start
    assert not p.how(TANK)


@pytest.mark.skipif(not (FIX / "tasks1.png").exists(), reason="no game pictures on this PC")
def test_boxes_on_the_real_tasks_screen():
    from gzwhelper.ocr import Ocr
    f = cv2.imread(str(FIX / "tasks1.png"))
    ocr = Ocr(threads=2)
    import json
    from gzwhelper.match import TaskMatcher
    m = TaskMatcher(json.loads((FIX.parent / "guide.json").read_text("utf8"))["tasks"])
    read = lambda f: readers.read_task_panel(readers.lines(ocr, f, readers.TASK_PANEL), m, None, ["Hideout"], frame=f)["boxes"]
    got = read(f)
    assert len(got) >= 4 and not any(b for _, b in got), got
    # No picture of a ticked one yet, so tick one in every likely way: a mark or a full box, white, green or orange.
    row = next(r for r in readers.lines(ocr, f, readers.TASK_PANEL) if r["t"].startswith("Heat"))
    x, y = int(row["x"]) - 27, int((row["y"] + row["y2"]) / 2) - 3
    for colour in ((235, 235, 235), (90, 200, 90), (40, 170, 255)):
        a, b = f.copy(), f.copy()
        cv2.line(a, (x - 5, y), (x - 1, y + 4), colour, 2), cv2.line(a, (x - 1, y + 4), (x + 6, y - 5), colour, 2)
        cv2.rectangle(b, (x - 7, y - 7), (x + 7, y + 7), colour, -1)
        for g in (a, b):
            assert [t.split()[0] for t, on in read(g) if on] == ["Heat"], colour


@pytest.mark.skipif(not (FIX / "done1.png").exists(), reason="no game pictures on this PC")
def test_the_ticks_on_the_real_map(tmp_path):
    """The user's own map on 2026-12-31: first tanker and wreckyard ticked, their next steps still marked."""
    import json
    from gzwhelper import mapread
    from gzwhelper.ocr import Ocr
    from gzwhelper.quests import steps
    raw, ocr = json.loads((FIX / "quests_raw.json").read_text("utf8")), Ocr(threads=2)
    f = mapread.normalise(cv2.imread(str(FIX / "done1.png")))
    scale = mapread.read_scale(ocr, f)
    done, todo = (mapread.places(l, scale) for l in mapread.task_marks(f))
    assert len(done) == 2 and len(todo) == 4
    on = ("a-single-drop", "business-or-pleasure", "last-flight", "sunny-skies", "combat-sweep-vi", "letter-from-beyond")
    mine = [dict(s, task=t) for t in on for s in steps(raw[t]) if "x" in s]
    p = Progress(State(tmp_path / "s.json"))
    second = next(g for g in mine if "second tanker" in g["text"])
    p.mark(second, "left")                                              # a wrong guess is put right too
    assert {g["text"] for g in p.map(mine, done, todo)} == {"Check the first tanker truck", "Locate the SD autocracker at the wreckyard"}
    assert {g["text"] for g in mine if p.how(g)} == {"Check the first tanker truck", "Locate the SD autocracker at the wreckyard"}
    small = cv2.resize(f, (1920, 1080), interpolation=cv2.INTER_AREA)    # another screen
    assert len(mapread.task_marks(mapread.normalise(small))[0]) == 2


@pytest.mark.skipif(not (FIX / "map1.png").exists(), reason="no game pictures on this PC")
def test_no_ticks_where_there_are_none():
    from gzwhelper import mapread
    seen = {n: mapread.task_marks(mapread.normalise(cv2.imread(str(FIX / f"map{n}.png"))))[0] for n in range(1, 9)}
    assert not any(seen.values()), seen


def test_dying_there_is_not_leaving(tmp_path):
    """2026-12-31: killed beside the hard drive, back at Base Camp, and it counted as done."""
    p = Progress(State(tmp_path / "s.json"))
    for i in range(60):
        p.walk([TANK], at(TANK), 1000 + i)
    p.walk([TANK], {"x": 133.31, "y": 170.0, "off": 8}, 1061)
    assert not p.how(TANK)


@pytest.mark.skipif(not (FIX / "toast" / "panel_on_map.jpg").exists(), reason="no game pictures on this PC")
def test_real_ticks_in_the_quest_panel():
    import json
    from gzwhelper.match import TaskMatcher
    from gzwhelper.ocr import Ocr
    guide = json.loads((FIX.parent / "guide.json").read_text("utf8"))
    f = cv2.resize(cv2.imread(str(FIX / "toast" / "panel_on_map.jpg")), (2560, 1440), interpolation=cv2.INTER_CUBIC)
    p = readers.read_task_panel(readers.lines(Ocr(threads=2), f, readers.TASK_PANEL), TaskMatcher(guide["tasks"]), "CSI", {t["region"] for t in guide["tasks"].values()}, frame=f)
    assert p["task"] == "business-or-pleasure"
    assert [(t[:11], on) for t, on in p["boxes"]] == [("Search Pha ", True), ("Access the ", True), ("Retrieve th", False), ("Extract the", False)], p


# What the game wrote in the raids of 2026-12-31.
STATIONS = {"cryptic-signals": ("Cryptic Signals", [{"text": f"Transfer the data from the {n} station", "x": x, "y": 156, "n": i} for i, (n, x) in enumerate((("first", 130), ("second", 132), ("third", 133)), 1)])}
CACHE = "Locate the cache and report back to Gunny"
CACHES = [{"text": CACHE, "x": x, "y": y, "n": i, "exact": True} for i, (x, y) in enumerate(((135.85, 147.44), (134.74, 149.35), (138.08, 148.46), (138.55, 146.36)), 1)]


@pytest.mark.parametrize("words", ["Transfer the data from the third stati..", "Transfer the data from the third stati..."])
def test_steps_that_differ_by_one_word(words):
    assert [g["n"] for g in toast(said("Cryptic Signals", "Objective completed:", words), STATIONS)] == [3]
    assert not toast(said("Cryptic Signals", "Objective completed:", "Transfer the data from the"), STATIONS)           # could be any of them


def test_task_completed_finishes_all_of_it(tmp_path):
    """The last step is never announced on its own, and until 2026-12-31 this was overlooked."""
    assert toast(said("Cryptic Signals", "Task completed"), STATIONS) == [{"task": "cryptic-signals", "whole": True}]
    p, steps = Progress(State(tmp_path / "s.json")), [dict(g, task="cryptic-signals") for g in STATIONS["cryptic-signals"][1]]
    p.complete("cryptic-signals", 1)
    assert p.whole("cryptic-signals") and all(p.done(g) for g in steps) and not p.done(dict(steps[0], task="other"))
    p.panel("cryptic-signals", [[steps[0]["text"], False]])             # taken again: the Tasks screen has the last word
    assert not any(p.done(g) for g in steps)


def test_a_message_of_another_quest_in_the_row():
    on = {"market-research-x": ("Market Research X", [{"text": "Locate the box of samples"}])}
    names = {"Market Research IX", "Market Research X", "Market Research XI"}
    assert toast(said("Market Research X", "Objective completed:", "Locate the box of samples"), on, names)
    for other in ("Market Research IX", "Market Research XI"):
        assert not toast(said(other, "Objective completed:", "Locate the box of samples"), on, names)
        assert not toast(said(other, "Task completed"), on, names)


def test_four_caches_are_four_steps(tmp_path):
    from gzwhelper.progress import twins
    p, task = Progress(State(tmp_path / "s.json")), "cache-report-iii"
    steps = twins(CACHES)
    left = lambda: [s["n"] for s in steps if not p.done(dict(s, task=task))]
    at = lambda x, y, **k: {"x": x, "y": y, "off": 20} | k
    g = toast(said("Cache Report III", "Objective completed:", "Locate the cache and report back to.."), {task: ("Cache Report III", steps)})[0]
    assert all(s["twin"] for s in steps) and not any(s.get("twin") for s in twins(STATIONS["cryptic-signals"][1]))
    assert not p.which(g, steps, None) and not p.which(g, steps, at(100, 100)) and not p.which(g, steps, at(134.7, 149.3, lost=True))
    p.mark(p.which(g, steps, at(134.9, 149.2)), "notice")
    assert left() == [1, 3, 4]
    p.map([dict(s, task=task) for s in steps], [(138.08, 148.46)], [])              # a tick on the map is for that place alone
    assert left() == [1, 4]
    p.panel(task, [[CACHE, True], [CACHE, False], [CACHE, True], [CACHE, False]], steps=steps)
    assert left() == [2, 4]
    p.panel(task, [[CACHE, False]], steps=steps)                                    # not all in view: that says nothing
    assert left() == [2, 4]
    p.clear(dict(steps[0], task=task))
    assert left() == [1, 2, 4]


def test_one_message_ticks_one_cache(tmp_path, monkeypatch):
    """It stays on screen for seconds and is read several times, with two dots at the end or three."""
    from types import SimpleNamespace as N
    from gzwhelper import watcher
    from gzwhelper.progress import twins
    w, state = watcher.Watcher.__new__(watcher.Watcher), State(tmp_path / "s.json")
    state.d["tasks"]["c"] = {"status": "active", "at": 1}
    w.state, w.progress, w.guide, w._said, w._twin, w.notes_dir = state, Progress(state), {"tasks": {"c": {"name": "Cache Report III"}}}, {}, {}, tmp_path / "n"
    here = {"x": 135.85, "y": 147.44, "off": 15}
    w.steps_of, w.track = lambda t: twins(CACHES), N(guess=lambda: here)
    show = lambda now, *words: (monkeypatch.setattr(watcher.readers, "lines", lambda *a: said(*words)), w.message(None, now, np.zeros((40, 40, 3), np.uint8)))
    left = lambda: [s["n"] for s in CACHES if not w.progress.done(dict(s, task="c"))]
    for i, end in enumerate(("to..", "to...", "t..", "to..")):
        show(100 + i, "Cache Report III", "Objective completed:", "Locate the cache and report back " + end)
    assert left() == [2, 3, 4]
    here.update(x=134.74, y=149.35)
    show(200, "Cache Report III", "Objective completed:", "Locate the cache and report back to..")
    assert left() == [3, 4]
    show(300, "Cache Report III", "Task completed")
    assert left() == []
