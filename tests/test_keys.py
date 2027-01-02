"""Your keys: read where the game writes a full name, or ticked by you, and what they mean for a loot run."""
import json
import time
from pathlib import Path

import cv2
import numpy as np

from gzwhelper import app, lootrun, readers
from gzwhelper.planner import Planner

G = json.loads((Path(__file__).parents[1] / "data" / "guide.json").read_text("utf8"))
NAMES = {k: v["name"] for k, v in G["items"].items() if v["cat"] == "keys"}
ID = {v["name"]: v["item"] for v in G["key_guide"].values()}


def row(t, y=100, x=900):
    return {"t": t, "x": x, "x2": x + 200, "y": y, "y2": y + 18, "s": .9}


def test_only_a_full_name_counts():
    read = lambda *r: readers.key_names(list(r), NAMES)
    assert read(row("A210 Key")) == {ID["A210 Key"]}
    assert read(row("Fort Narith Motel"), row("Makeshift Armory Key", 124)) == {ID["Fort Narith Motel Makeshift Armory Key"]}
    assert read(row("Key H"), row("KeyH"), row("Leather Key Holder"), row("Villa"), row("Hardware Key")) == set()
    assert read(row("Hangar 08 Key"), row("YBL-1 Office 03 Key")) == set()                     # another number is another key
    for i, n in NAMES.items():
        assert read(row(n)) == {i}


def test_every_kind_of_run_keeps_its_word():
    plan = Planner(G)
    for z in plan.lz:
        z["state"] = "open"
    assert {r["loot_run"]["way"] for r in plan.loot_runs()} == {"none"}
    mine = {"access-a210-key", "access-unlra-hq-lab-key"}
    runs = plan.loot_runs(have={G["key_guide"][k]["item"]: 1 for k in mine})
    by = {w: [r for r in runs if r["loot_run"]["way"] == w] for w in lootrun.WAYS}
    assert all(by.values())
    for r in by["none"]:
        assert not r["loot_run"]["use"]
    for r in by["mine"]:
        assert all(e["use"] for e in r["loot_run"]["each"])
    for w, l in by.items():
        for r in l:
            u = r["loot_run"]
            assert set(u["use"]) <= mine and not set(u["miss"]) & mine and len(u["each"]) == len(r["route"])
            assert u["n"] == sum(u["kinds"].values()) == sum(e["n"] for e in u["each"])
            assert w == "none" or u["use"]


def test_a_tick_lasts_and_you_can_take_it_back(tmp_path):
    h = app.Helper(state_path=tmp_path / "s.json")
    h.details.want = lambda ids: None
    i = ID["A210 Key"]
    h.state.see_locker(0, {"item-toolset": 1}, time.time() - 50)
    h.state.own_key(i)
    v = h.view()
    assert v["have"][i] == 1 and v["have"]["item-toolset"] == 1
    h.state.save()
    assert app.Helper(state_path=tmp_path / "s.json").state.stock()[i] == 1
    h.state.own_key(i, False)
    assert i not in h.state.stock()


def test_pointing_at_a_key_ticks_it(tmp_path):
    w = app.Helper(state_path=tmp_path / "s.json").watcher
    w.reader()
    a = np.full((1440, 2560, 3), 22, np.uint8)
    assert w.bags(a, 1) == set()
    b = a.copy()
    cv2.rectangle(b, (1085, 1215), (1400, 1250), (10, 10, 10), -1)
    cv2.putText(b, "Hangar 03 Key", (1095, 1240), cv2.FONT_HERSHEY_DUPLEX, .75, (230, 230, 230), 1, cv2.LINE_AA)
    assert w.bags(b, 2) == {ID["Hangar 03 Key"]} and w.state.stock()[ID["Hangar 03 Key"]] == 1
    c = a.copy()                                                        # the same in a crate in the field is not yours
    cv2.putText(c, "Sawmill Office Key", (1900, 700), cv2.FONT_HERSHEY_DUPLEX, .75, (230, 230, 230), 1, cv2.LINE_AA)
    w._bags = None
    w.bags(a, 3)
    assert w.bags(c, 4) == set()
