"""The distance above the compass says where you are, without opening the map."""
import cv2
import numpy as np
import pytest

from gzwhelper import learn, mapread, marks
from gzwhelper.track import CELL, Tracker


def pin(img, x, y):
    """A waypoint as the game draws it: a square, a thin line, a triangle on its tip. Returns where the tip is."""
    cv2.rectangle(img, (x - 9, y), (x + 8, y + 15), (255, 255, 255), -1)
    for k in range(13):
        w = round(9 * (1 - k / 13))
        cv2.line(img, (x - w, y + 18 + k), (x + w - 1, y + 18 + k), (255, 255, 255), 1)
    return y + 31


def sky(metres=None, x=0, kind="pin"):
    img = np.full((102, 580, 3), 90, np.uint8)
    mid = 290 + x
    if kind == "pin":
        pin(img, mid, 52)
        top = 52
    else:
        top = 38
        box = cv2.resize(np.where(marks.LZ > 128, 255, 20).astype(np.uint8), (28, 17))
        img[top:top + 17, mid - 14:mid + 14] = box[..., None]
    if metres:
        text = f"{metres}m"
        w = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, .6, 2)[0][0]
        cv2.putText(img, text, (mid - w // 2, top - 8), cv2.FONT_HERSHEY_SIMPLEX, .6, (255, 255, 255), 2, cv2.LINE_AA)
    return img


@pytest.fixture(scope="module")
def ocr():
    from gzwhelper.ocr import Ocr
    return Ocr(threads=1)


def test_reads_the_distance_and_knows_a_pin_from_a_landing_zone(ocr):
    (kind, off, metres), = marks.read(ocr, sky(437, 60))
    assert (kind, metres) == ("pin", 437) and abs(off - 60) < 3
    (kind, off, metres), = marks.read(ocr, sky(312, -40, "lz"))
    assert (kind, metres) == ("lz", 312) and abs(off + 40) < 3
    (kind, off, metres), = marks.read(ocr, sky(620, 225))
    assert off is None and metres == 620                        # behind you: only the distance counts
    assert marks.read(ocr, sky()) == [] and marks.read(ocr, np.full((102, 580, 3), 90, np.uint8)) == []


def test_finds_your_pin_on_the_map():
    img, scale = np.full((1440, 2560, 3), 60, np.uint8), {"ax": .01, "bx": 100, "ay": -.01, "by": 160}
    assert mapread.find_pin(img, scale) is None
    tip = pin(img, 900, 700)
    x, y = mapread.find_pin(img, scale)
    assert abs(x - 109) < .02 and abs(y - (160 - tip * .01)) < .02
    pin(img, 1200, 500)
    assert mapread.find_pin(img, scale) is None                  # two: which one is yours is not sure


def walk(pace, turn, goal=(0, 1000), seen=False, metres=600):
    """Walk north while the helper thinks you go `pace` times as fast and `turn` degrees aside. Metres off at the end."""
    t, T, real = 1000.0, Tracker(), 0.0
    T.fix(150, 150, t)
    p = learn.pace(T.how, "?")
    v = p[0] * T.how["walk"] + p[1] * T.how["run"]
    while real < metres:
        t, real = t + 1, real + v
        T._add("?", pace, turn, turn)
        if seen:
            d = np.hypot(goal[0], goal[1] - real)
            way = np.degrees(np.arctan2(goal[0], goal[1] - real))
            T.mark(150 + goal[0] / CELL, 150 + goal[1] / CELL, round(d), t, way, 3)
    g = T.guess(t)
    return np.hypot((g["x"] - 150) * CELL, (g["y"] - 150) * CELL - real), g["off"]


def test_a_marker_keeps_you_on_the_spot():
    for pace, turn in ((1.3, 0), (.7, 0), (1, 10), (1.25, -8)):
        alone, _ = walk(pace, turn)
        off, said = walk(pace, turn, seen=True)
        assert alone > 90 and off < 20 and said < 40, (pace, turn, alone, off, said)


def unseen(pace, turn, goal, moved=None, metres=600, seed=0):
    """The same walk towards a pin nobody saw on the map. moved: where it is put halfway."""
    rng = np.random.default_rng(seed)
    t, T, real = 1000.0, Tracker(), 0.0
    T.fix(150, 150, t)
    p = learn.pace(T.how, "?")
    v = p[0] * T.how["walk"] + p[1] * T.how["run"]
    while real < metres:
        t, real = t + 1, real + v
        T._add("?", pace, turn, turn)
        e, n = moved if moved and real > metres / 2 else goal
        T.sight(round(np.hypot(e, n - real)), t, np.degrees(np.arctan2(e, n - real)) + rng.normal(0, 1), 3)
    g = T.guess(t)
    return np.hypot((g["x"] - 150) * CELL, (g["y"] - 150) * CELL - real), g["off"], T


def test_a_pin_nobody_saw_on_the_map_stops_the_drift():
    for pace, turn in ((1.3, 0), (.7, 0), (1, 10), (1.25, -8)):
        alone, _ = walk(pace, turn)
        off, said, T = unseen(pace, turn, (100, 1000))
        assert alone > 90 and off < 45 and off < said * 2, (pace, turn, alone, off, said)
        assert np.hypot(*(T.spot - 150 * CELL - (100, 1000))) < 60


def test_an_unseen_pin_that_is_moved_starts_over():
    off, said, T = unseen(1.2, 0, (0, 1000), (900, 300))
    assert np.hypot(*(T.spot - 150 * CELL - (900, 300))) < 90 and off < 90, (off, T.spot)


def test_your_map_makes_an_unseen_pin_surer():
    _, _, T = unseen(1.2, 5, (100, 1000), metres=400)
    before = np.trace(T.cov[4:, 4:])
    real = 400 // (T.how["walk"] + .0) and T.guess(1e4)
    T.fix(real["x"], real["y"], 2000.0)
    assert T.spot is not None and np.trace(T.cov[4:, 4:]) <= before + 1e-6 and T.guess(2000.0)["off"] <= 10


def test_a_pin_says_nothing_without_a_start_or_a_direction():
    T = Tracker()
    assert not T.sight(400, 1000.0, 90, 3)
    T.fix(150, 150, 1000.0)
    assert not T.sight(400, 1001.0) and T.spot is None


def test_a_wrong_distance_changes_nothing():
    T = Tracker()
    T.fix(150, 150, 1000.0)
    before = T.guess(1001.0)
    assert not T.mark(150, 155, 2400, 1001.0) and T.odd == 1
    after = T.guess(1001.0)
    assert (after["x"], after["y"]) == (before["x"], before["y"])
    assert not Tracker().mark(150, 155, 480, 1001.0)             # nowhere to start from


def test_only_a_place_that_fits_counts_as_the_landing_zone():
    T = Tracker()
    T.fix(150, 150, 1000.0)
    assert T.fits([(150, 154), (150, 160), (145, 150)], 390) == [(150, 154)]


def test_two_readings_that_go_together_move_you(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from gzwhelper.match import ItemMatcher, TaskMatcher
    from gzwhelper.state import State
    from gzwhelper.watcher import Watcher
    G = json.loads((Path(__file__).resolve().parent.parent / "data/guide.json").read_text("utf8"))
    w = Watcher(G, State(tmp_path / "s.json"), TaskMatcher(G["tasks"]), ItemMatcher(G["items"]), tmp_path)
    w.track.fix(150, 150, 1000.0)
    w.state.d["pin"] = [150, 155]
    seen = []
    monkeypatch.setattr(marks, "read", lambda ocr, img: [("pin", None, seen[-1])])
    say = lambda now, metres: (seen.append(metres), w.marked(None, now, None, 0), w.track.guess(now)["y"])[2]
    start = say(1001.0, 470)
    assert start == 150                                          # one reading alone is not enough
    assert say(1002.0, 870) == 150 and say(1003.0, 468) == 150   # a misread digit, and the one after it
    assert say(1004.0, 467) > 150.03
    for k in range(20):                                          # the pin was moved while the helper could not see it
        say(1010.0 + k, 3000)
    assert w.state.d["pin"] is None
    # and with the map open your arrow takes the dot along, but never in a jump
    w.track.fix(150, 150, 2000.0)
    w.strolled((150.1, 150), 2003.0)
    assert w.track.guess(2003.0)["x"] == 150.1
    w.strolled((155, 150), 2004.0)
    assert w.track.guess(2004.0)["x"] == 150.1


def test_a_correction_is_no_speed_for_your_teammate():
    from gzwhelper.team import Team
    T, team = Tracker(), Team.__new__(Team)
    team.path, team.v = [], (0, 0)
    T.fix(150, 150, 1000.0)
    team.speed(dict(T.guess(1000.0), moving=1), 1000.0)
    assert T.mark(150, 155, 478, 1000.4)
    g = T.guess(1000.5)
    assert g["y"] > 150.02 and g["since"] == 1000.0
    assert max(map(abs, team.speed(dict(g, moving=1), 1000.5))) < .001


def test_time_out_of_sight_counts_once_and_not_at_every_reading():
    T = Tracker()
    T.fix(150, 150, 1000.0)
    T.blind = 40.0
    for k in range(12):
        assert T.mark(150, 155, 488, 1001.0 + k, 0 if k % 4 == 0 else None, 2)
    assert T.blind == 0 and T.guess(1013.0)["off"] < 30


def test_a_message_is_still_read_while_a_pin_is_in_sight(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from gzwhelper import progress, readers
    from gzwhelper.match import ItemMatcher, TaskMatcher
    from gzwhelper.state import State
    from gzwhelper.watcher import Watcher
    G = json.loads((Path(__file__).resolve().parent.parent / "data/guide.json").read_text("utf8"))
    w = Watcher(G, State(tmp_path / "s.json"), TaskMatcher(G["tasks"]), ItemMatcher(G["items"]), tmp_path)
    w.track.fix(150, 150, 1000.0)
    w.state.d["pin"] = [150, 155]
    monkeypatch.setattr(marks, "read", lambda ocr, img: [("pin", None, 480)])
    monkeypatch.setattr(readers, "lines", lambda *a, **k: [{"t": "Hello there", "x": 0, "x2": 9, "y": 0, "y2": 9}])
    looked = []
    monkeypatch.setattr(progress, "toast", lambda *a: looked.append(1) or [])
    w.marked(None, 1001.0, None, 0)
    w.message(None, 1002.0, np.zeros((20, 20, 3), np.uint8))
    w.marked(None, 1003.0, None, 0)
    assert looked and w.track.marked == 1003.0                   # neither forgets the other


def test_a_dark_arrow_at_the_edge_of_the_quest_list_is_found():
    """Base camp on 2027-01-01: a dark scene behind the map, the arrow in the gap between two lists, over the squad mate's square."""
    import cv2
    import pytest
    from pathlib import Path
    from gzwhelper import mapread
    f = cv2.imread(str(Path(__file__).resolve().parent.parent / "data/fixtures/map_dark_arrow.png"))
    if f is None:
        pytest.skip("no picture on this PC")
    arrow, n, _ = mapread.greens(f)
    assert n == 1 and abs(arrow[0] - 404) < 8 and abs(arrow[1] - 347) < 8
