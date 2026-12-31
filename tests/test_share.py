"""Sharing a route with a teammate as a code."""
import base64
import json
import zlib
from pathlib import Path

import pytest

from gzwhelper import share
from gzwhelper.planner import Planner

G = json.loads((Path(__file__).resolve().parent.parent / "data/guide.json").read_text("utf8"))
ids = [t for t, v in G["tasks"].items() if v["spots"] and v["region"] != "Hideout"][:30]


def code(d):
    return "GZW1." + base64.urlsafe_b64encode(zlib.compress(json.dumps(d).encode())).decode().rstrip("=")


def test_a_teammate_gets_the_same_route():
    p = Planner(G)
    mine = p.plan({t: "active" for t in ids}, {"x": 150, "y": 150}, {})["stops"][0]
    text = "look at this\nGray Zone route\n" + share.pack(mine) + "\nlets go"
    r = share.unpack(text, G)
    got = p.shared(r, {ids[0]: "active"}, None)
    assert [(a["x"], a["y"], a["tasks"]) for a in got["route"]] == [(round(b["x"], 2), round(b["y"], 2), b["tasks"]) for b in mine["route"]]
    assert got["lz"]["name"] == mine["lz"]["name"] and got["out"]["name"] == mine["out"]["name"]
    assert set(got["tasks"]) <= {ids[0]} and got["theirs"] and not got["pick_up"]
    assert len(share.pack(mine)) < 700                      # fits any chat
    assert set(mine) - {"cells", "way"} <= set(got) | {"score"}     # the page finds everything it needs


def test_their_stops_tick_off_and_keep_their_order():
    p = Planner(G)
    mine = p.plan({t: "active" for t in ids}, None, {})["stops"][0]
    r = share.unpack(share.pack(mine), G)
    a = r["stops"][0]
    got = p.shared(r, {}, {"x": a["x"], "y": a["y"]}, been={f"{a['x']:.2f},{a['y']:.2f}"})
    assert got["route"][-1]["been"] and not got["over"] or len(r["stops"]) == 1
    every = p.shared(r, {}, {"x": a["x"], "y": a["y"]}, been={f"{q['x']:.2f},{q['y']:.2f}" for q in r["stops"]})
    assert every["over"]


@pytest.mark.parametrize("bad", [
    "hello", "GZW1.", "GZW1.notrealcode", code([1, 2]), code({"r": "Nowhere", "s": [], "z": "x", "o": "y"}),
    code({"r": "Fort Narith", "s": [[150, 9999, 0, [ids[0]]]], "z": G["lz"][0]["name"], "o": G["lz"][0]["name"]}),
    code({"r": "Fort Narith", "s": [[150, 150, 0, ["<img src=x>"]]], "z": G["lz"][0]["name"], "o": G["lz"][0]["name"]}),
    code({"r": "Fort Narith", "s": [[float("nan"), 150, 0, [ids[0]]]], "z": G["lz"][0]["name"], "o": G["lz"][0]["name"]}),
    code({"r": "Fort Narith", "s": [[150, 150, 0, [ids[0]]]], "z": "x" * 50000, "o": "y"})])
def test_nonsense_is_refused(bad):
    assert share.unpack(bad, G) is None
