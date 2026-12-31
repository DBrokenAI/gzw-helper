"""Buildings rebuilt from a walk: right place, right size, nothing lost on the way to the page."""
import json
from pathlib import Path

import numpy as np
import pytest

from gzwhelper.towns import Towns

ROOT = Path(__file__).resolve().parent.parent
MADE = sorted((ROOT / "data" / "places").glob("*.json"))


@pytest.mark.skipif(not MADE, reason="no building scanned yet")
def test_walked_buildings_open_in_3d():
    t = Towns(json.loads((ROOT / "data/guide.json").read_text("utf8")), ROOT / "data")
    mine = [s for s in t.list() if s["model"]]
    assert len(mine) == len(MADE) and all(s["ready"] for s in mine)
    for s in mine:
        p = t.place(s["id"])
        A = np.array(p["matrix"])
        size = np.linalg.norm(A[:3, 0])
        assert np.allclose(A[:3, :3] @ A[:3, :3].T, np.eye(3) * size ** 2, atol=1e-3 * size ** 2)      # turned and sized, never bent
        assert np.linalg.det(A[:3, :3]) > 0                                                            # and never mirrored
        eyes = [w[2] for w in p["walk"][-5:]]
        assert all(1.2 < e < 2.4 for e in eyes), eyes                                                  # you walk on its ground
        assert (ROOT / "data/places" / f"{s['model']}.ply").stat().st_size > 50_000
        assert not p["buildings"]


@pytest.mark.skipif(not (ROOT / "data/places/villa.json").is_file(), reason="villa not built")
def test_villa_holds_its_three_containers():
    t = Towns(json.loads((ROOT / "data/guide.json").read_text("utf8")), ROOT / "data")
    s = next(s for s in t.list() if s["model"] == "villa")
    near = {c["box"] for c in t.place(s["id"])["chests"] if np.hypot(c["x"] - s["x"], c["y"] - s["y"]) * 97.5 < 15}
    assert {"Food Storage", "Briefcase", "Duffle Bag"} <= near
