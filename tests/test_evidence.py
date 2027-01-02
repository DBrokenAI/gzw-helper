"""What ends a quest and what does not, and what a waypoint says about you."""
import json
from pathlib import Path

import numpy as np
import pytest

from gzwhelper import app, marks, readers
from gzwhelper.match import TaskMatcher
from gzwhelper.track import Tracker

ROOT = Path(__file__).resolve().parent.parent
G = json.loads((ROOT / "data/guide.json").read_text("utf8"))
M, REGIONS = TaskMatcher(G["tasks"]), {t["region"] for t in G["tasks"].values()}


def line(t, x, y, w=150):
    return {"t": t, "x": x, "x2": x + w, "y": y, "y2": y + 20, "s": 1.0}


def view(top=True, hideout="Hideout (2)"):
    """As on a real picture of 31 Dec: one quest in Fort Narith, two for the hideout, then the finished ones."""
    r = [line("ACTIVE TASKS", 66, 160)] if top else []
    r += [line("Fort Narith Region (1)", 80, 217), line("LIKE A BOSS - BURAN'S AK-74N", 185, 276, 284), line("IN PROGRESS", 634, 288), line(hideout, 80, 379)]
    r += [line("TECHNICAL FOUNDATION", 184, 435), line("IN PROGRESS", 633, 451), line("PROOF OF CONCEPT", 184, 536), line("IN PROGRESS", 633, 550)]
    return r + [line("COMPLETED TASKS (67)", 66, 640), line("PLAN B", 168, 697), line("DONE", 716, 710), line("MIRE JOB", 168, 797), line("FAILED", 716, 810)]


@pytest.fixture
def h(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    h.state.d["faction"] = "CSI"
    return h


def test_hideout_quests_are_a_group_of_their_own():
    v = readers.read_task_view(view(), M, "CSI", REGIONS)
    assert v["top"] and v["end"] and not v["bad"]
    assert [(g[0], g[1], len(g[2])) for g in v["groups"] if g[0]] == [("Fort Narith", 1, 1), ("Hideout", 2, 2)]
    assert readers.read_task_view(view(hideout="Hide0xx (2)"), M, "CSI", REGIONS)["bad"]         # a heading nobody can read: no proof


def test_a_whole_list_with_hideout_quests_lets_go_of_old_ones(h):
    st = h.state
    st.see_tasks({"scandal-snatcher": "active", "proof-of-concept": "active"}, 100)
    h.watcher.listed(view(), 9000)
    assert st.d["list_full"] == 9000 and st.status("scandal-snatcher") is None and st.status("proof-of-concept") == "active"


def test_an_old_row_among_the_finished_ones_ends_nothing_you_took_again(h):
    st = h.state
    st.see_tasks({"mire-job": "active"}, 100)
    h.watcher.listed(view(top=False), 9000)                     # opened at the bottom
    assert st.status("mire-job") == "active" and st.status("plan-b") == "done"
    st.doubts(["mire-job"], 9500)                               # you died since: now it says something
    h.watcher.listed(view(top=False), 9600)
    assert st.status("mire-job") == "failed"


def test_a_message_about_a_quest_nobody_saw_you_take(h, monkeypatch):
    w, st = h.watcher, h.state
    said = lambda *t: monkeypatch.setattr(readers, "lines", lambda *a, **k: [line(x, 10, 30 * i) for i, x in enumerate(t)])
    box = np.zeros((20, 20, 3), np.uint8)
    said("Mire Job", "Task failed")
    w.message(None, 1000.0, box)
    assert st.status("mire-job") == "failed"
    said("Like a Boss - Buran's AK-74N", "Task completed")
    w.message(None, 1100.0, box)
    assert st.status("like-a-boss-burans-ak-74n") == "active" and h.progress.whole("like-a-boss-burans-ak-74n")
    n = len(st.d["tasks"])
    said("Location Discovered", "Mire Job")
    w.message(None, 1200.0, box)
    assert len(st.d["tasks"]) == n


def lost(h, monkeypatch, read, mates):
    """You are 300 m from where the helper thinks, and the waypoint says so."""
    w = h.watcher
    w.track.fix(150, 150, 1000.0)
    w.state.d["pin"], w._pin_read, w.mates = [150, 160], read, lambda now: mates
    monkeypatch.setattr(marks, "read", lambda ocr, img: [("pin", 0, 675)])
    for k in range(9):
        w.marked(None, 1001.0 + k, None, 0)
    return w.state.d["pin"], w.track.guess(1010.0)


def test_a_known_waypoint_stays_and_puts_you_right(h, monkeypatch):
    pin, g = lost(h, monkeypatch, True, [])
    assert pin == [150, 160] and abs(g["y"] - (160 - 675 / 97.5)) < .1


def test_with_teammates_it_may_be_their_waypoint(h, monkeypatch):
    pin, g = lost(h, monkeypatch, True, [{"id": "a"}])
    assert pin == [150, 160] and abs(g["y"] - 150) < .1


def test_a_waypoint_moved_unseen_is_still_worked_out_anew(h, monkeypatch):
    assert lost(h, monkeypatch, False, [])[0] is None


def test_the_same_number_again_is_no_new_proof():
    T = Tracker()
    T.fix(150, 150, 1000.0)
    T.bins, T.extra = {}, 60
    assert T.mark(150, 155, 470, 1001.0)
    one = T.guess(1001.0)["off"]
    for k in range(40):
        assert T.mark(150, 155, 470, 1002.0 + k)
    assert T.guess(1042.0)["off"] >= one and T.marked == 1041.0
