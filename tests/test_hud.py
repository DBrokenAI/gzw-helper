"""The compass on the game's own store pictures, and movement on made-up steps."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import hud

FIX = Path(__file__).resolve().parent.parent / "data" / "fixtures"
pytestmark = pytest.mark.skipif(not (FIX / "hud1.jpg").exists(), reason="no game pictures on this PC")


def pic(n):
    return cv2.resize(cv2.imread(str(FIX / f"hud{n}.jpg")), (2560, 1440), interpolation=cv2.INTER_CUBIC)


@pytest.fixture(scope="module")
def ocr():
    from gzwhelper.ocr import Ocr
    return Ocr()


def test_compass_is_right_or_silent(ocr):
    want, read = {1: 293, 2: 347, 6: 91, 7: 345.5, 8: 121, 9: 151, 10: 185, 12: 90.5}, 0
    for n, deg in want.items():
        c = hud.Compass(ocr).read(pic(n))
        read += c is not None
        assert c is None or abs((c[0] - deg + 180) % 360 - 180) < 2, (n, c)
    assert read >= 7
    assert all(hud.Compass(ocr).read(pic(n)) is None for n in (3, 4, 11, 13, 14))


def step(g, v, dt=.2, yaw=0, wind=0):
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[0:360, 0:640].astype(np.float32)
    k = 1 + v * dt / np.where(yy > 185, np.clip(560 / np.maximum(yy - 180, 1), 3, 120), 40)
    sway = cv2.GaussianBlur(rng.normal(0, 1, g.shape).astype(np.float32), (0, 0), 8)
    out = cv2.remap(g, ((xx - 320) / k + 320 - yaw + sway / sway.std() * wind).astype(np.float32),
                    ((yy - 180) / k + 180).astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    out[hud.MASK == 0] = g[hud.MASK == 0]
    return np.clip(out + rng.normal(0, 2, g.shape), 0, 255).astype(np.uint8)


def test_standing_and_turning_are_not_walking():
    from gzwhelper.track import MOVING
    for n in (4, 7, 9, 12):
        g = hud.small(pic(n))
        for k in (0, 4, 12):                        # degrees turned, seen through the game's lens
            a = np.radians(k)
            turn = hud.LENS @ np.array([[np.cos(a), 0, -np.sin(a)], [0, 1, 0], [np.sin(a), 0, np.cos(a)]]) @ np.linalg.inv(hud.LENS)
            m = hud.motion(g, np.where(hud.MASK > 0, cv2.warpPerspective(g, turn, (640, 360), borderMode=cv2.BORDER_REFLECT), g), .2)
            assert m is None or m[1] < MOVING, (n, k, m)
        m = hud.motion(g, step(g, v=3.5), .2)
        assert m and m[1] > MOVING and abs(m[0]) < 25, (n, m)


@pytest.mark.skipif(not (FIX / "moves.npz").exists(), reason="no recorded steps")
def test_the_way_you_run_is_read_from_the_scene():
    """Real steps, with the way known from a walk rebuilt from its own pictures."""
    d = np.load(FIX / "moves.npz")
    off = [abs((hud.motion(a, b, float(t))[0] - w + 180) % 360 - 180) for a, b, t, w in zip(d["a"], d["b"], d["dt"], d["way"])]
    assert np.median(off) < 5 and max(off) < 23, off


def test_watcher_moves_the_dot_and_keeps_practice_pictures(ocr, tmp_path):
    import json
    from gzwhelper.match import ItemMatcher, TaskMatcher
    from gzwhelper.state import State
    from gzwhelper.watcher import Watcher
    g = json.loads((FIX.parent / "guide.json").read_text("utf8"))
    w = Watcher(g, State(tmp_path / "s.json"), TaskMatcher(g["tasks"]), ItemMatcher(g["items"]), tmp_path)
    w.ocr = ocr
    assert not w.practice.on                        # nobody is recorded unasked
    w.practice.switch(True)
    w.fast = hud.FastCompass(FIX.parent / "compass.npy")
    a = cv2.imread(str(FIX / "field1.png"))         # facing 295 degrees
    b = cv2.resize(a, None, fx=1.03, fy=1.03)[21:21 + 1440, 38:38 + 2560]        # everything a little nearer
    b[:200] = a[:200]
    w.track.fix(150, 150, 0)
    for i in range(100):                            # ten seconds, ten looks a second
        w._views = [(i / 10 - .2, hud.small(a))]
        w.walk(b, i / 10)
    got = w.track.live()
    assert got["moving"] == 1 and got["x"] < 149.8 and got["y"] > 150.08 and abs(got["heading"] - 295) < 1
    assert 2 <= len(list((tmp_path / "raids").glob("*.jpg"))) <= 4
    rows = [json.loads(l) for f in (tmp_path / "raids").glob("*.jsonl") for l in f.read_text("utf8").splitlines()]
    assert len(rows) > 30 and abs(rows[-1]["at"][0] - got["x"]) < .05 and rows[-1]["move"]
    w.practice.switch(False)
    assert not w.practice.on


def test_fast_compass_is_right_and_never_fooled():
    c = hud.FastCompass(FIX.parent / "compass.npy")
    assert abs(c.read(cv2.imread(str(FIX / "field1.png"))) - 295) < 1
    for n, want in ((8, 121), (9, 151), (10, 185)):          # drawn higher up, without the quick bar
        assert abs(c.read(pic(n)) - want) < 1.5
    for f in [pic(n) for n in (3, 4, 11, 13, 14)] + [cv2.imread(str(FIX / f"{n}.png")) for n in ("map1", "locker1", "tasks1", "hideout1")]:
        assert c.read(f) is None


def test_compass_in_the_users_own_game(ocr):
    c = hud.Compass(ocr)
    got = c.read(cv2.imread(str(FIX / "field1.png")))       # with the quick bar shown, so lower down
    assert abs(got[0] - 295) < 2 and 160 < c.row < 170


def test_a_dark_picture_is_read_with_more_contrast_and_a_light_one_as_it_is():
    rng = np.random.default_rng(3)
    base = cv2.GaussianBlur(rng.integers(0, 255, (400, 700), np.uint8), (0, 0), 3)
    base = cv2.normalize(base, None, 20, 230, cv2.NORM_MINMAX)
    a, b = base[20:380, 30:670], base[20:380, 30:670]
    dark = lambda x: np.uint8(x * .05 + 1)
    light = hud.motion(a, b, .25)
    assert light == hud._motion(a, b, .25) and light[1] == 0
    m = hud.motion(dark(a), dark(b), .25)
    assert m and m[1] < 6 and (hud._motion(dark(a), dark(b), .25) or m[3] is None)
    assert hud.motion(np.zeros((360, 640), np.uint8), np.zeros((360, 640), np.uint8), .25) is None
