"""Every point on the map: nothing copied from another task, no made-up outposts."""
import copy
import json
from math import hypot
from pathlib import Path

import cv2
import pytest

from gzwhelper import mapread, readers
from gzwhelper.corrections import ALSO, MOVED, NAMED, WRONG, correct
from gzwhelper.ocr import Ocr
from gzwhelper.state import State

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "data" / "fixtures"
RAW = json.loads((ROOT / "data" / "guide.json").read_text("utf8"))
G = correct(copy.deepcopy(RAW))
KNOWN = [z["name"] for z in G["lz"]] + [t["region"] for t in G["tasks"].values()]
REAL = "Bearcat Argos Lancer Walker Atlas Thor Panther Falcon Mystic Crusader Aquila Gladiator Cobra Savanna Tomahawk Eagle Knight Wildcat Belfast Bronco Nomad Winchester".split()


def test_wrong_spots_are_gone_and_named_places_used():
    for t, bad in WRONG.items():
        assert t in G["tasks"]
        assert not any(hypot(s["x"] - x, s["y"] - y) < .1 for s in G["tasks"][t]["spots"] for x, y in bad), t
    for t, places in NAMED.items():
        for part, x, y in places:
            assert any((s["x"], s["y"]) == (x, y) and part in s["text"] and not s["exact"] for s in G["tasks"][t]["spots"]), (t, part)
    assert correct(copy.deepcopy(G)) == G
    changed = {t for t in G["tasks"] if RAW["tasks"][t]["spots"] and {s["text"] for s in G["tasks"][t]["spots"]} != {s["text"] for s in RAW["tasks"][t]["spots"]}}
    assert changed <= set(WRONG) | {m[0] for m in MOVED} | set(ALSO)            # no other task lost a goal


def test_outpost_names():
    assert all(readers.is_outpost(n, KNOWN) for n in REAL)
    for n in ("CHAR", "CHARLIE", "GROUNI", "BASLAMP", "BAXCAMP", "BASE CAMP", "MIDNI", "SIERR", "NOVEM", "QUEBE", "FOXTRO"):
        assert not readers.is_outpost(n, KNOWN), n


def test_a_new_outpost_counts_once_read_twice(tmp_path):
    s = State(tmp_path / "s.json")
    s.see_outposts({"Viper": [150, 150, "enemy", 0]}, 1)
    assert not s.d["outposts"]
    s.see_outposts({"Viper": [150.1, 150, "enemy", 0]}, 2)
    assert s.d["outposts"]["Viper"]["owner"] == "enemy" and not s.d["maybe"]


@pytest.mark.skipif(not (FIX / "map1.png").exists(), reason="no game pictures on this PC")
def test_markers_stand_on_the_spot_at_every_zoom():
    ocr, seen = Ocr(threads=2), {}
    zones = {z["name"]: z for z in G["lz"]}
    for n in (2, 3, 7, 8):
        f = cv2.imread(str(FIX / f"map{n}.png"))
        scale, rows = mapread.read_scale(ocr, f), readers.lines(ocr, f, readers.MAP_VIEW)
        for name, (x, y) in readers.read_places(rows, scale, G["lz"], {t["region"] for t in G["tasks"].values()})["lz"].items():
            assert hypot(x - zones[name]["x"], y - zones[name]["y"]) < .16, name
        for name, (x, y, _, _) in readers.read_outposts(f, rows, scale, KNOWN).items():
            seen.setdefault(name, []).append((x, y))
    assert len(seen) >= 8 and set(seen) <= set(REAL)
    for name, spots in seen.items():
        assert max(hypot(a[0] - b[0], a[1] - b[1]) for a in spots for b in spots) < .15, (name, spots)


def test_vendors_and_cut_names_are_no_outposts(tmp_path):
    vendors = {t["vendor"] for t in G["tasks"].values()}
    assert all(not readers.is_outpost(v.upper(), KNOWN + sorted(vendors)) for v in vendors if " " not in v)
    assert all(readers.is_outpost(n, KNOWN + sorted(vendors)) for n in REAL + ["Shepherd", "Gator", "Diamond", "Gladius", "Warden"])
    s = State(tmp_path / "s.json")
    for t in (1, 2):
        s.see_outposts({"Chester": [188.8, 147.5, "enemy", 0], "Gladius": [185.9, 134.4, "yours", 0]}, t)
    for t in (3, 4, 5):
        s.see_outposts({"Winchester": [188.7, 147.4, "enemy", 0]}, t)
    s.see_outposts({"Chester": [188.8, 147.5, "enemy", 0]}, 6)
    assert set(s.d["outposts"]) == {"Winchester", "Gladius"} and not s.d["maybe"]


def test_a_misread_letter_is_no_second_outpost(tmp_path):
    s = State(tmp_path / "s.json")
    for t in range(1, 6):
        s.see_outposts({"Gladiator": [148.3, 135.5, "yours", 0]}, t)
    for t in (6, 7, 8):
        s.see_outposts({"Gladiatof": [148.29, 135.55, "yours", 0]}, t)
    s.see_outposts({"Lancer": [146.4, 164.6, "neutral", 0], "Atlas": [141.5, 158.7, "yours", 0]}, 9)
    s.see_outposts({"Lancer": [146.4, 164.6, "neutral", 0], "Atlas": [141.5, 158.7, "yours", 0]}, 10)
    assert set(s.d["outposts"]) == {"Gladiator", "Lancer", "Atlas"}


def test_each_base_camp_lies_by_its_own_factions_town():
    import json
    from gzwhelper import match
    towns = json.loads((Path(__file__).resolve().parent.parent / "data/guide.json").read_text("utf8"))["regions"]
    for f, (_, x, y) in match.BASES.items():
        assert match.own_base([x, y], f, towns)


def test_the_circle_around_an_enemy_base_is_no_fight(tmp_path):
    s = State(tmp_path / "s.json")
    assert s.see_fights([(207.8, 172.3, 1.5), (172.5, 108.6, 1.4)], 1000) == 0 and not s.d["fights"]
    assert s.see_fights([(207.8, 169.0, 1.5), (172.5, 112, 1.4)], 1000) == 2       # one close by still counts
    s.d["fights"].append({"x": 207.8, "y": 172.3, "r": 1.5, "first": 1, "last": 1, "mine": False})
    s.save()
    assert len(State(tmp_path / "s.json").d["fights"]) == 2         # and what an older version noted is gone
