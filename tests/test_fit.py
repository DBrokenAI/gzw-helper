"""Any screen: the real game pictures put on other sizes and shapes."""
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import fit, mapread, screens
from gzwhelper.ocr import Ocr
from gzwhelper.state import State
from gzwhelper.watcher import Watcher

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "data" / "fixtures"
pytestmark = pytest.mark.skipif(not (FIX / "map1.png").exists(), reason="no game pictures on this PC")
SCREENS = {"720p": (1280, 720, .5, 0, 0), "768p": (1366, 768, 768 / 1440, 0, 0), "1080p": (1920, 1080, .75, 0, 0), "4K": (3840, 2160, 1.5, 0, 0),
           "16:10 with bars": (1920, 1200, .75, 0, 60), "16:10 at the top": (2560, 1600, 1, 0, 0), "wide, middle": (3440, 1440, 1, 440, 0),
           "wide, left": (2560, 1080, .75, 0, 0), "very wide": (5120, 1440, 1, 1280, 0), "5:4": (1280, 1024, .5, 0, 152), "odd window": (1500, 900, 1500 / 2560, 0, 28)}


def on(name, w, h, s, x, y):
    f = cv2.imread(str(FIX / name))
    f = cv2.resize(f, (round(2560 * s), round(1440 * s)), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    out = np.full((h, w, 3), 20, np.uint8)
    part = out[y:y + f.shape[0], x:x + f.shape[1]]
    part[:] = f[:part.shape[0], :part.shape[1]]
    return out


@pytest.fixture(scope="module")
def ocr():
    return Ocr(threads=2)


@pytest.mark.parametrize("screen", SCREENS)
def test_every_screen_reads_your_place(ocr, screen, tmp_path):
    w = Watcher(json.loads((ROOT / "data" / "guide.json").read_text("utf8")), State(tmp_path / "s.json"), None, None, tmp_path)
    w.ocr = ocr
    for name, tab in (("map1.png", "map"), ("tasks1.png", "tasks"), ("locker1.png", "character"), ("hideout1.png", "hideout")):
        raw = on(name, *SCREENS[screen])
        view = w.fitted(raw, 100)
        assert w.fit.sure(raw) and screens.active_tab(view) == tab
        if tab == "map":
            p = mapread.read_map(ocr, view)["position"]
            assert abs(p[0] - 133.6) < .4 and abs(p[1] - 170.1) < .4


def test_the_usual_screen_stays_untouched():
    f = np.zeros((1440, 2560, 3), np.uint8)
    assert fit.Fit().menu(f) is f and fit.Fit().game(f) is f
