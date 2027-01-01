"""What to take along: it must be exactly what the game hands you, and lead to a real step and a real item."""
import json
import re
from pathlib import Path

import pytest

from gzwhelper import bring

ROOT = Path(__file__).resolve().parent.parent

G = json.loads((ROOT / "data/guide.json").read_text("utf8"))
RAW = json.loads((ROOT / "data/fixtures/raw_quests.json").read_text("utf8"))


def texts(objs):
    for o in objs or ():
        if o.get("visible") and o.get("description"):
            yield o["description"]
        yield from texts(o.get("sub_objectives"))


def test_everything_the_game_hands_you_is_listed_with_the_right_number():
    given = {t: bring.requisites(q) for t, q in RAW.items() if bring.requisites(q)}
    assert len(given) >= 19
    for t, req in given.items():
        assert {(i["id"], i["n"]) for i in bring.take(t, G["items"])} >= {("item-quest-" + s, n) for s, n in req}, t


@pytest.mark.parametrize("tid", sorted(bring.TAKE))
def test_each_item_exists_and_is_used_in_a_step(tid):
    for i in bring.take(tid, G["items"]):
        assert i["id"] in G["items"], i
        uses = [x for x in texts(RAW[tid]["objectives"]) if re.search(i["use"], x, re.I)]
        assert uses, (tid, i["use"])
        if not i.get("keeps"):
            assert len(uses) == i["n"], (tid, uses)


def test_things_you_find_out_there_are_not_on_the_packing_list():
    howto = {"needs": [{"name": "GPS Tracker", "note": "needs to be picked up in the world. You will need at least 1x1 of free space", "key": None, "for": []}]}
    t = "cache-retrieval-gunny-quest-1a"
    assert not bring.take(t, G["items"])
    assert bring.find(t, G["tasks"][t], howto, "CSI", G["items"]) == [{"name": "GPS Tracker", "room": "1 x 1"}]


def test_a_newer_list_from_the_game_wins():
    i = G["items"]
    assert bring.take("jetsnmarks", i, [["is-quest-item-gpstracker", 5]])[0]["n"] == 5
    assert [x["name"] for x in bring.take("a-single-drop", i, [["is-quest-item-survival-multitool", 1]])] == ["Pro Multitool"]
