"""Your quests from the marks on real pictures of the in-game map."""
import json
from pathlib import Path

import cv2
import pytest

from gzwhelper import codes, mapread, questmap
from gzwhelper.quests import mark_at, steps
from gzwhelper.state import State

FIX = Path(__file__).resolve().parent.parent / "data" / "fixtures"
RAW = FIX / "raw_quests.json"
pytestmark = pytest.mark.skipif(not RAW.exists(), reason="needs the local pictures")


@pytest.fixture(scope="module")
def quests():
    guide, raw = json.loads((FIX.parent / "guide.json").read_text("utf8")), json.loads(RAW.read_text("utf8"))
    return {t: {"at": mark_at(raw[t]), "kind": q["type"], "spots": [(s["x"], s["y"]) for s in steps(raw[t]) if "x" in s]} for t, q in questmap.mine(guide["tasks"], "CSI").items()}


@pytest.fixture(scope="module")
def ocr():
    from gzwhelper.ocr import Ocr
    return Ocr(threads=2)


def look(name, ocr):
    frame = mapread.normalise(cv2.imread(str(FIX / name)))
    return questmap.marks(frame), mapread.read_scale(ocr, frame)


def test_every_mark_belongs_to_a_quest(quests, ocr):
    for name, least in (("map5.png", 12), ("flight1.png", 25), ("map2.png", 13)):
        seen, scale = look(name, ocr)
        said, _ = questmap.tell(seen, scale, quests, {})
        assert len(said) >= least, name


def test_accepted_is_not_available(quests, ocr):
    seen, scale = look("flight1.png", ocr)
    said, _ = questmap.tell(seen, scale, quests, {})
    assert [t for t, s in said.items() if s == "active"] == ["like-a-boss-burans-ak-74n"]
    seen, scale = look("map5.png", ocr)
    said, _ = questmap.tell(seen, scale, quests, {"in-the-trenches": "active"})
    assert said["in-the-trenches"] == "available"              # remembered as accepted, but the map shows it black


def test_open_step_keeps_a_quest(quests, ocr):
    seen, scale = look("done1.png", ocr)
    said, gone = questmap.tell(seen, scale, quests, {"business-or-pleasure": "active", "a-single-drop": "active"})
    assert said["business-or-pleasure"] == said["a-single-drop"] == "active" and not gone


def test_quests_without_a_mark_are_let_go_only_when_in_view(quests, ocr):
    seen, scale = look("map5.png", ocr)
    at = lambda px, py: [scale["ax"] * px + scale["bx"], scale["ay"] * py + scale["by"]]
    fake = {"free": at(1300, 900), "outside": at(4000, 900), "panel": at(200, 400), "covered": at(1500, 900), "listed": at(1300, 1000)}
    assert all(abs(x - 1300) > 40 or abs(y - 900) > 40 for _, _, x, y in seen)
    more = quests | {t: {"at": p, "kind": "Long Term Contract" if t == "listed" else "Side Quest", "spots": []} for t, p in fake.items()}
    _, gone = questmap.tell(seen, scale, more, {t: "active" for t in fake}, [tuple(fake["covered"])])
    assert gone == {"free"}
    assert questmap.tell(seen[:2], scale, more, {"free": "active"})[1] == set()          # marks switched off: nothing is taken away
    assert questmap.tell(seen, None, more, {"free": "active"}) == ({}, set())


def test_one_look_changes_nothing(tmp_path):
    st = State(tmp_path / "s.json")
    st.see_tasks({"a": "active", "b": "active"}, 100)
    assert st.see_map({"a": "available"}, {"b"}, 200) == {} and st.see_map({"a": "available"}, {"b"}, 200.5) == {}
    assert st.see_map({"a": "available"}, {"b"}, 202) == {"a": "available"} and st.status("b") == "active"
    st.see_map({"a": "available"}, set(), 204)                  # its mark was seen again: count from the start
    for at in (206, 208):
        assert st.see_map({}, {"b"}, at) == {}
    assert st.see_map({}, {"b"}, 210) == {"b": "off"}
    st.fix_task("b", "active")
    st.see_map({}, {"b"}, 212)
    assert st.status("b") == "active"                           # you said you still have it


def test_codes_lie_on_the_map_and_name_real_quests():
    guide = json.loads((FIX.parent / "guide.json").read_text("utf8"))
    v = codes.view()
    assert set(v["codes"]) <= set(guide["tasks"])
    for l in [c["at"] for c in v["codes"].values()] + list(v["keyspots"].values()):
        assert l and all(100 < p["x"] < 220 and 100 < p["y"] < 180 and p["text"] for p in l)


def test_an_offer_that_is_gone_is_forgotten(tmp_path):
    st = State(tmp_path / "s.json")
    st.see_tasks({"a": "available"}, 100)
    for at in (200, 202, 204, 206):
        st.see_map({}, {"a"} if "a" in st.d["tasks"] else set(), at)
    assert "a" not in st.d["tasks"]


def test_chat_over_the_map_hides_nothing_from_your_list():
    from gzwhelper import readers, screens
    if not (FIX / "chat1.jpg").exists():
        pytest.skip("no picture on this PC")
    look = lambda f: questmap.covered(mapread.normalise(cv2.imread(str(f))))
    assert look(FIX / "chat1.jpg")
    maps = [f for f in FIX.glob("*.png") if screens.active_tab(cv2.imread(str(f))) == "map"]
    assert len(maps) > 10 and not [f.name for f in maps if look(f)]
    assert not readers.is_outpost("PICKUP AT", []) and readers.is_outpost("AQUILA", [])
