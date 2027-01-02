"""The small map (hold M): it shows where you are, and you walk on with it open."""
from math import hypot
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import app, hud, minimap
from gzwhelper.track import Tracker

ROOT = Path(__file__).resolve().parent.parent
FIX, MAP = ROOT / "data/fixtures", ROOT / "data/map"
pytestmark = pytest.mark.skipif(not (MAP / "align.json").exists() or not (FIX / "mini1.jpg").exists(), reason="no pictures on this PC")


@pytest.fixture(scope="module")
def mini():
    m = minimap.MiniMap(MAP)
    m._load()
    return m


def real(n):
    return cv2.imread(str(FIX / f"mini{n}.jpg"), 0)[:360, 640:]


def drawn(m, x, y, zoom, seed=0):
    """The small map at a place, drawn over a busy picture of the game, half see-through and with things on it."""
    r = np.random.default_rng(seed)
    view = cv2.resize(r.integers(0, 255, (90, 160), np.uint8), (640, 360)).astype(np.float32)
    y0, y1, x0, x1 = minimap.BOX
    k = minimap.CELL / zoom
    u, v = m.to[:, :2] @ np.array([x, y]) + m.to[:, 2]
    A = np.array([[k, 0, u - minimap.YOU[0] * k], [0, k, v - minimap.YOU[1] * k]])
    whole = cv2.warpAffine(m.map, A, (640, 360), flags=cv2.INTER_AREA | cv2.WARP_INVERSE_MAP).astype(np.float32)
    part = .72 * whole[y0:y1, x0:x1] + .18 * view[y0:y1, x0:x1] + r.normal(0, 4, (y1 - y0, x1 - x0))
    part = np.ascontiguousarray(np.clip(part, 0, 255).astype(np.uint8))
    for _ in range(6):
        a, b = r.integers(10, 220, 2)
        cv2.putText(part, "Ban Pa", (int(a), int(b) + 20), cv2.FONT_HERSHEY_SIMPLEX, .35, 230, 1)
    view[y0:y1, x0:x1] = part
    cv2.rectangle(view, (x0, y0), (x1 - 1, y1 - 1), 200, 1)
    return np.clip(view, 0, 255).astype(np.uint8)


def test_real_pictures(mini):
    """Read off the numbers at its edges by eye: 146.6, 121.0, and a moment later a little further west."""
    a, b = (mini.find(real(n), (146.8, 120.8, 66)) for n in (1, 2))
    assert minimap.is_open(real(1)) and minimap.is_open(real(2))
    assert hypot(a[0] - 146.6, a[1] - 121.0) < .1 and .08 < a[0] - b[0] < .2 and abs(a[1] - b[1]) < .1
    assert mini.find(real(1))[:2] == pytest.approx(a[:2], abs=.02)           # also without knowing where you were


def test_places_all_over_the_map(mini):
    r, off, none = np.random.default_rng(4), [], 0
    for i in range(60):
        x, y = r.uniform(118, 190), r.uniform(112, 168)
        mini.zoom = zoom = float(r.choice([13, 19.8, 30, 45]))
        got = mini.find(drawn(mini, x, y, zoom, i), (x + r.normal(0, .5), y + r.normal(0, .5), 60))
        none += got is None
        if got:
            off.append(hypot(got[0] - x, got[1] - y) * 97.5)
    mini.zoom = 19.8
    assert none <= 6 and np.median(off) < 3 and max(off) < 15, (none, sorted(off)[-5:])


def test_another_zoom_is_found_and_kept(mini):
    got = mini.find(drawn(mini, 150, 140, 31), (150.3, 139.8, 40))
    assert hypot(got[0] - 150, got[1] - 140) < .1 and mini.zoom == pytest.approx(31, rel=.02)
    mini.zoom = 19.8


def test_a_view_without_it_leads_nowhere(mini):
    for f in ("field1.png", "hud1.jpg", "hud6.jpg", "sky1.jpg"):
        v = hud.small(cv2.resize(cv2.imread(str(FIX / f)), (2560, 1440)))
        assert not minimap.is_open(v) and mini.find(v, (146, 121, 60)) is None, f


@pytest.fixture
def w(tmp_path):
    w = app.Helper(state_path=tmp_path / "s.json").watcher
    w.mini.dir = MAP
    return w


def test_the_dot_follows_it(w, mini):
    w.track.fix(150.4, 140, 1000.0)
    w.track.heading, w.track.extra = 90.0, 60
    w.small_map(1001.0, drawn(mini, 150, 140.2, 19.8))
    g = w.track.guess(1001.0)
    assert hypot(g["x"] - 150, g["y"] - 140.2) < .06 and g["off"] < 12 and g["heading"] == 90.0
    assert w.state.d["position"]["at"] == 1001.0


def test_a_place_far_away_needs_a_second_look(w, mini):
    w.track.fix(170, 150, 1000.0)
    far = drawn(mini, 150, 140.2, 19.8)
    w.mini.find = lambda view, guess, anew: (150.0, 140.2, .7)
    w.small_map(1001.0, far)
    assert abs(w.track.guess(1001.0)["x"] - 170) < .01
    w.small_map(1001.6, far)
    assert abs(w.track.guess(1001.6)["x"] - 150) < .01


def test_steps_are_measured_beside_it():
    """The panel stands still on your screen while the world goes by."""
    from gzwhelper.watcher import NO_MINI
    a = hud.small(cv2.resize(cv2.imread(str(FIX / "field1.png")), (2560, 1440)))
    b = cv2.warpAffine(a, np.array([[1.03, 0, -9.6], [0, 1.03, -5.4]]), (640, 360))
    y0, y1, x0, x1 = minimap.BOX
    plain = hud.motion(a, b, .2, NO_MINI)
    for v in (a, b):
        v[y0:y1, x0:x1] = real(1)[y0:y1, x0:x1]
    assert hud.motion(a, b, .2, NO_MINI) == pytest.approx(plain, rel=.25, abs=6)


def test_your_squad_hears_of_it_now_and_then():
    T = Tracker()
    T.fix(150, 150, 1000.0)
    n = len(T.news)
    for k in range(20):
        T.glance(150 + k * .01, 150, 1001.0 + k * .5)
    assert 2 <= len(T.news) - n <= 5 and T.guess(1011.0)["x"] == 150.19
