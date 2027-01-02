"""Going by an outpost to unload and restock, halfway a trip."""
import time
from math import hypot

import pytest

from gzwhelper.track import Tracker
from tests.test_route import h, start, trip, xy  # noqa: F401


def put(h, x, y):
    h.state.see_position((x, y), time.time())
    h.watcher.track.fix(x, y, time.time())
    h.plan_key = None


@pytest.fixture
def out(h):  # noqa: F811
    t = start(h)
    p = t["route"][0]
    now, post = time.time(), lambda dx, owner, until=None: {"v": 2, "x": p["x"] + dx, "y": p["y"] + 3, "owner": owner, "at": now, "until": until}
    h.state.d["outposts"] = {"HAWK": post(0, "enemy"), "FALCON": post(2, "yours"), "SHUT": post(.5, "enemy", now + 900)}
    put(h, p["x"] + .5, p["y"] + 1.5)
    h.trip_do("start")
    return h


def test_the_best_outpost_comes_first_and_the_quests_stay(out):
    before = [xy(p) for p in trip(out)["route"]]
    v = out.view()
    assert [o["name"] for o in v["regear"]["posts"]] == ["FALCON", "HAWK"]          # yours before one you would have to take; the shut one not at all
    out.regear({"do": "go"})
    t = trip(out)
    assert t["back"]["name"] == "FALCON" and t["back"]["regear"] and t["back"]["hold"] and [xy(p) for p in t["route"]] == before
    f, n = out.state.d["outposts"]["FALCON"], t["route"][0]
    assert abs(n["cells"] - hypot(f["x"] - n["x"], f["y"] - n["y"])) < .06         # the walk to the next stop starts at the outpost
    out.regear({"do": "go", "name": "HAWK"})
    assert trip(out)["back"]["name"] == "HAWK" and not trip(out)["back"]["hold"]
    out.undo()
    assert trip(out)["back"]["name"] == "FALCON"
    out.regear({"do": "done"})
    assert not (trip(out)["back"] or {}).get("regear") and [xy(p) for p in trip(out)["route"]] == before


def test_being_there_and_leaving_is_noticed(out):
    out.regear({"do": "go"})
    f = out.state.d["outposts"]["FALCON"]
    assert not out.view()["regear"]["there"]
    put(out, f["x"] + .2, f["y"])
    out.view()
    v = out.view()
    assert v["regear"] | {"posts": 0} == {"on": "FALCON", "there": True, "posts": 0} and trip(out)["back"]["there"]
    put(out, f["x"] + 3, f["y"])
    assert out.view()["regear"]["on"] is None


def test_finishing_the_trip_ends_it_and_nonsense_is_refused(out):
    with pytest.raises(ValueError):
        out.regear({"do": "go", "name": "NOWHERE"})
    out.regear({"do": "go"})
    out.trip_do("finish")
    assert out.view()["regear"]["on"] is None
    out.state.d["outposts"] = {}
    with pytest.raises(ValueError):
        out.regear({"do": "go"})


def test_a_heading_on_the_map_is_no_outpost(h):  # noqa: F811
    from gzwhelper.readers import is_outpost
    assert not is_outpost("SHARED TASKS", h.watcher.not_outposts) and is_outpost("FALCON", h.watcher.not_outposts)
