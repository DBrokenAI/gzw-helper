"""Less work with the same result: only what changed is read, and only what changed is written."""
import subprocess
import sys

import cv2
import numpy as np
import pytest

from gzwhelper import readers
from gzwhelper.ocr import Ocr
from gzwhelper.state import State
from gzwhelper.watcher import Watcher


def page(*words):
    img = np.full((60 * len(words) + 20, 420, 3), 24, np.uint8)
    for i, w in enumerate(words):
        cv2.putText(img, w, (20, 50 + 60 * i), cv2.FONT_HERSHEY_SIMPLEX, 1, (230, 230, 230), 2, cv2.LINE_AA)
    return img


@pytest.fixture(scope="module")
def ocr():
    return Ocr()


def test_only_new_lines_are_read(ocr):
    asked, real = [], ocr.recognise
    ocr.recognise = lambda img: asked.append(len(img)) or real(img)
    try:
        a = ocr(page("Water filter", "Bandage", "Copper wire"))
        again = ocr(page("Water filter", "Bandage", "Copper wire"))
        assert [(t, s) for t, _, s in a] == [(t, s) for t, _, s in again] and len(a) == 3 and asked == [3]
        assert [t for t, _, _ in ocr(page("Water filter", "Splint", "Copper wire"))] == ["Water filter", "Splint", "Copper wire"] and asked[1] < 3
        assert ocr(page("")) == []
    finally:
        ocr.recognise = real


def test_it_does_not_remember_forever(ocr, monkeypatch):
    monkeypatch.setattr("gzwhelper.ocr.KEEP", 2)
    assert len(ocr(page("One", "Two", "Three", "Four"))) == 4 and len(ocr.known) == 2


def locker(n="12", hero=0):
    f = np.full((1440, 2560, 3), 20, np.uint8)
    f[165:195, 1668:1676] = 200                         # its first side button is lit
    f[300:1300, 200:1500] = hero                        # your character, always moving
    for y in range(250, 1390, 75):
        cv2.putText(f, "Bandage", (1745, y + 18), cv2.FONT_HERSHEY_SIMPLEX, .45, (190, 190, 190), 1, cv2.LINE_AA)
    cv2.putText(f, n, (1790, 318), cv2.FONT_HERSHEY_SIMPLEX, .45, (220, 220, 220), 1, cv2.LINE_AA)
    return f


def test_a_moving_character_is_no_reason_to_read_the_locker_again():
    look = lambda f: Watcher.glance("character", f)
    (what, a), (_, b) = look(locker()), look(locker(hero=140))
    assert what == ("character", True) and Watcher.alike("character", a, b)
    for n in ("13", "17", "2", ""):                     # one number in one corner is
        assert not Watcher.alike("character", a, look(locker(n))[1])
    shut = locker()
    shut[165:195, 1668:1676] = 0
    assert look(shut)[0] != what


def test_the_disk_is_left_alone_when_nothing_changed(tmp_path):
    s = State(tmp_path / "s.json")
    s.save()
    at = s.path.stat().st_mtime_ns
    s.save()
    assert s.path.stat().st_mtime_ns == at
    s.d["faction"] = "CSI"
    s.save()
    assert State(s.path).d["faction"] == "CSI"


def test_numpy_keeps_no_threads_waiting():
    say = "import os, gzwhelper; print(os.environ['OPENBLAS_NUM_THREADS'])"
    assert subprocess.run([sys.executable, "-c", say], capture_output=True, text=True, cwd=readers.__file__.rsplit("gzwhelper", 1)[0]).stdout.strip() == "1"
