"""The code on a paper you read, and the door it is for."""
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import app, codes, loot, papers

REAL = app.ROOT / "data" / "fixtures" / "read1.jpg"
ACT = "mystery-machines"


@pytest.fixture(scope="module")
def ocr():
    from gzwhelper.ocr import Ocr
    return Ocr(threads=1)


@pytest.fixture
def h(tmp_path):
    return app.Helper(state_path=tmp_path / "s.json")


def screen(*lines, hand=cv2.FONT_HERSHEY_SIMPLEX, tone=200):
    f = np.full((1440, 2560, 3), 40, np.uint8)
    cv2.rectangle(f, (900, 300), (1700, 1100), (tone,) * 3, -1)
    for k, t in enumerate(lines):
        cv2.putText(f, t, (980, 420 + 90 * k), hand, 1.7, (20, 20, 20), 4, cv2.LINE_AA)
    return f


def row(t, x=1200, y=700):
    return {"t": t, "s": .9, "x": x, "x2": x + 80, "y": y, "y2": y + 30}


def spot(x, y, off=10):
    return {"x": x, "y": y, "off": off, "lost": False}


def test_what_is_a_code_and_what_is_not():
    c = papers.code_in
    assert c([row("4821")]) == "4821" and c([row("48 21")]) == "4821" and c([row("Code: 4821")]) == "4821"
    assert c([row("The generator room"), row("door code is"), row("0937")]) == "0937"
    assert c([row("12.04.1999")]) is None and c([row("250 m")]) is None and c([row("18:45")]) is None
    assert c([row("EQUIPMENT"), row("4821")]) is None                                   # your bag, not a paper
    assert c([row("Dear brother I write to you from the camp where we have been since the spring of the year")] + [row("1968")]) is None
    assert c([row("47")]) is None and c([row("47")], short=True) == "47"                  # half a code
    assert c([row("1111", 400, 300), row("2222", 1250, 720)]) == "2222"                    # the one you look at


def test_the_door_follows_from_the_place_the_words_and_your_quests():
    at = spot(142.83, 121.76)
    assert papers.doors(at, "generator room keypad")[0][0] == "mystery-machines"
    assert papers.doors(at, "", {"the-negotiator"})[0][0] == "the-negotiator"
    assert papers.doors(spot(120, 160), "generator") == []
    east, south = papers.doors(spot(192.30, 155.02))[0], papers.doors(spot(178.33, 153.20))[0]
    assert east[:2] == ("like-a-boss-vipers-1911-c", 0) and south[:2] == ("like-a-boss-vipers-1911-c", 1)


def read(h, ocr, frame, name="Document", at=(142.83, 121.76), active=(), looks=6, now=None):
    now, p, got = now or time.time(), h.watcher.papers, None
    p.point(name, spot(*at), now)
    for k in range(looks):
        got = got or (p.look(ocr, frame, now + 1 + k, active) if p.waiting(now + 1 + k) else None)
    return got


def test_a_paper_is_read_kept_and_tied_to_its_door(h, ocr):
    r = read(h, ocr, screen("YBL-1 Generator", "Door code: 4821"), active={ACT})
    assert (r["code"], r["quest"], r["left"]) == ("4821", ACT, False)
    assert (h.watcher.papers.folder / f"{r['id']}.jpg").is_file() and h.view()["papers"][0]["code"] == "4821"
    again = read(h, ocr, screen("YBL-1 Generator", "Door code: 7350"), active={ACT}, now=time.time() + 60)
    assert again["code"] == "7350" and len(h.state.d["papers"]) == 1                    # a new server's code takes the old one's place
    h.watcher.leave("menu")
    assert h.state.d["papers"][0]["left"]


def test_in_doubt_you_are_asked_and_can_put_it_right(h, ocr):
    r = read(h, ocr, screen("4821"))
    assert r["quest"] is None and {"mystery-machines", "the-negotiator"} <= {t for t, _ in r["maybe"]}
    p = h.watcher.papers
    assert p.change(r["id"], "4827", "the-negotiator", 0)["code"] == "4827"
    for bad in (("12a4", None), (None, "no-such-quest")):
        with pytest.raises(ValueError):
            p.change(r["id"], *bad)
    p.drop(r["id"])
    assert h.state.d["papers"] == [] and not list(p.folder.glob("*.jpg"))


def test_a_number_that_cannot_be_read_leaves_the_picture(h, ocr):
    p, now = h.watcher.papers, time.time()
    read(h, ocr, screen("Remember the", "generator door"), active={ACT}, looks=3, now=now)
    assert p.end(now + 4) is None                              # still time to open it
    r = p.end(now + 20, {ACT})
    assert r["code"] is None and r["quest"] == ACT and p.end(now + 30) is None


def test_where_no_code_is_known_nothing_is_made_up(h, ocr):
    now = time.time()
    assert read(h, ocr, screen("All men report", "to the north gate"), at=(120, 160), now=now) is None
    assert h.watcher.papers.end(now + 20) is None and h.state.d.get("papers", []) == []


def test_reading_it_ends_the_stop_where_you_get_it(h, ocr):
    t, (_, _, at) = "livestock", codes.CODES["livestock"]
    read_ = read(h, ocr, screen("4821"), at=at[0][:2], active={t})
    assert read_["quest"] == t
    h.noted(read_)
    assert any(k.startswith("getthecode") or "get the code" in k.lower() for k in h.progress.d.get(t, {}))


@pytest.mark.skipif(not REAL.is_file(), reason="the picture stays on this PC")
def test_the_games_own_prompt(ocr):
    f = cv2.resize(cv2.imread(str(REAL)), (2560, 1440))
    assert loot.prompt_open(f)
    name, acts = loot.read_prompt(ocr, f)
    assert name == "LLA Strategic Directive" and "Read" in acts


def test_the_whole_way_from_the_prompt_to_the_code(h, ocr, monkeypatch):
    w, now, seen = h.watcher, time.time(), []
    w.track.fix(142.83, 121.76, now)
    w.noted = seen.append
    opened = [True]
    monkeypatch.setattr(loot, "prompt_open", lambda f: opened[0])
    monkeypatch.setattr(loot, "read_prompt", lambda o, f: ("Generator Note", ["Read"]) if opened[0] else None)
    w.item_look(ocr, now, screen(), True)
    assert w.papers.now["name"] == "Generator Note" and not w.finds.look
    opened[0] = False
    for k in range(1, 7):
        w.item_look(ocr, now + k, screen("4821"), False)
    assert [r["code"] for r in seen] == ["4821"] and not w.papers.waiting(now + 5)


@pytest.mark.parametrize("hand", [cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX, cv2.FONT_HERSHEY_TRIPLEX, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX])
def test_a_note_with_nothing_but_a_number(h, ocr, hand):
    for n, code in enumerate(("4821", "0937", "7350")):
        r = read(h, ocr, screen(code, hand=hand), at=(195.98, 132.6), looks=12, now=time.time() + 100 * n)
        assert r and r["code"] == code and r["quest"] == "the-snitch"
