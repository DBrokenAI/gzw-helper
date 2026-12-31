import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from gzwhelper import hud
from gzwhelper.scan import Scan
from gzwhelper.towns import Towns

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(not (ROOT / "data/fixtures/field1.png").exists(), reason="no game pictures on this PC")
def test_scan_keeps_moving_pictures_with_their_place(tmp_path):
    s = Scan(tmp_path / "scans")
    big = cv2.imread(str(ROOT / "data/fixtures/field1.png"))
    s.see(0, big, hud.small(big), 90, 0, None)
    assert s.view()["pictures"] == 0                    # nothing until it is switched on
    s.switch(True, 1000)
    s.fix(1000, [150.0, 150.0])
    for i in range(40):                                 # four seconds of walking
        f = np.roll(big, i * 25, 1)
        s.see(1000 + i / 10, f, hud.small(f), 90 + i, .1, {"x": 150, "y": 150, "off": 12})
    moving = s.pictures
    for i in range(40, 80):                             # then standing still
        s.see(1000 + i / 10, f, hud.small(f), 129, 0, {"x": 150, "y": 150, "off": 12})
    assert 10 <= moving <= 16 and s.pictures - moving <= 2
    folder = s.dir
    s.switch(False)
    s.jobs.join()
    rows = [json.loads(r) for r in (folder / "log.jsonl").read_text().splitlines()]
    assert rows[0]["fix"] == [150.0, 150.0]
    pics = [r for r in rows if "pic" in r]
    assert len(pics) >= 8 and cv2.imread(str(folder / pics[0]["pic"])).shape == (720, 1280, 3) and pics[0]["at"] == [150, 150, 12]
    assert not s.view()["on"] and s.view()["mb"] >= 1


def test_chests_stand_in_their_buildings():
    """The markers were once 40 m too far north; these sit under known roofs."""
    t = Towns(json.loads((ROOT / "data/guide.json").read_text("utf8")), ROOT / "data")
    A = np.array(json.loads((ROOT / "data/map/align.json").read_text())["affine"])
    big = cv2.vconcat([cv2.hconcat([cv2.imread(str(ROOT / f"data/map/t{i}_{j}.jpg")) for i in range(8)]) for j in range(4)])
    hits = []
    for c in t.chests:
        if c["top"] and (141.4 < c["x"] < 143.7 and 129 < c["y"] < 132.2 or 170.9 < c["x"] < 172 and 165.6 < c["y"] < 166.8):
            x, y = (A @ [c["x"], c["y"], 1]).astype(int)
            b, g, r = big[y - 1:y + 2, x - 1:x + 2].reshape(-1, 3).mean(0)
            hits.append(max(b, g, r) - min(b, g, r) < 26)       # grey roof, not grass or trees
    assert len(hits) > 25 and np.mean(hits) > .75
