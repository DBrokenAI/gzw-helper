"""What your team calls you: your name in the game, read from the menu."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import mapread, readers
from test_team import Air, two

FIX = Path(__file__).resolve().parent.parent / "data/fixtures"


def rows(*l):
    return lambda img: [(t, np.array([[x, y], [x2, y], [x2, y + 40], [x, y + 40]], float), .99) for t, x, x2, y in l]


@pytest.mark.parametrize("top", ["20 Some Man", "20Some Man", "20 Some Man X", "Some Man"])
def test_the_level_and_the_icons_are_no_part_of_it(top):
    got = readers.read_names(rows((":24", 0, 75, 55), (top, 560, 870, 15), ("Acc_1", 690, 913, 60)), np.zeros((1440, 2560, 3), np.uint8))
    assert got == {"operator": "Some Man", "account": "Acc_1"}


def test_half_a_picture_gives_no_name():
    f = np.zeros((1440, 2560, 3), np.uint8)
    assert readers.read_names(rows(("EMOTES", 30, 180, 5)), f) is None
    assert readers.read_names(rows(("Acc_1", 690, 913, 60)), f) is None


@pytest.mark.skipif(not (FIX / "map1.png").exists(), reason="no pictures on this PC")
def test_every_menu_gives_the_same_names():
    from gzwhelper.ocr import Ocr
    ocr, seen = Ocr(), set()
    for n in ("map1.png", "tasks1.png", "hideout4.png", "locker1.png", "done1.png", "camp1.jpg", "chat1.jpg"):
        got = readers.read_names(ocr, mapread.normalise(cv2.imread(str(FIX / n))))
        seen.add((got["operator"], got["account"]))
    assert len(seen) == 1
    for n in ("field1.png", "killed1.jpg", "hud1.jpg"):             # and nobody else's from the rest
        assert readers.read_names(ocr, mapread.normalise(cv2.imread(str(FIX / n)))) is None


def test_it_counts_when_two_looks_agree(tmp_path, monkeypatch):
    from gzwhelper import app
    w = app.Helper(state_path=tmp_path / "s.json").watcher
    looks = iter([{"operator": "A1", "account": "Bb"}, {"operator": "A1", "account": "8b"}, None, {"operator": "A1", "account": "Bb"}, {"operator": "A1", "account": "Bb"}])
    monkeypatch.setattr(readers, "read_names", lambda *_: next(looks))
    f = np.zeros((1440, 2560, 3), np.uint8)
    for i in range(5):
        assert not w.state.d.get("names")
        w.named(f, 1000 + 3 * i)
        w.named(f, 1000.5 + 3 * i)                                  # not at every picture
    assert w.state.d["names"]["account"] == "Bb"
    w.named(f, 1100)                                                # known: no more looks for a while


def test_your_team_sees_your_name(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    a.start(), b.join(a.invite())
    a.tell()
    name = lambda: b.view()["mates"][0]["name"]
    assert name() is None                                           # not read yet, or an older helper
    a.state.d["names"] = {"operator": "Some Man", "account": "Acc_1"}
    a.tell()
    assert name() == "Acc_1" and b.called() == {a.me: "Acc_1"}
    a.tell({"r": None})                                             # the quick messages go without it
    assert name() == "Acc_1"
    a.call("operator")
    assert name() == "Some Man"
    a.call({"own": "  Big   Foo "})
    assert name() == "Big Foo" == a.view()["name"]
    for bad in ("x", "<img src=x>", "a" * 40, {"own": "<b>hi</b>"}, {"own": ""}):
        with pytest.raises(ValueError):
            a.call(bad)
    for bad in ("<b>hi</b>", "a" * 40, 5, ["x"]):
        a.tell({"r": None, "w": bad})
        assert name() == "Big Foo"
    a.leave(), b.leave()
