"""A teammate who leaves takes their quests along; one whose line drops, or who only restarts, does not."""
import pytest

from gzwhelper import app, team
from tests.test_team import G
from tests.test_trio import trio  # noqa: F401

P = [(t, v["spots"][0]) for t, v in G["tasks"].items() if v["region"] == "Midnight Sapphire" and len(v["spots"]) == 1]
MINE, THEIRS, OTHER = P[0], P[1], P[2]


@pytest.fixture
def three(trio, monkeypatch):  # noqa: F811
    for h, (t, _) in zip(trio, (MINE, THEIRS, OTHER)):
        h.details.want = lambda ids: None
        h.state.see_tasks({t: "active"})
        h.mine = t
    keep(trio)
    lz = trio[0].planner.lz[0]["name"]
    trio[0].state.d["shared"] = {"region": "Midnight Sapphire", "lz": lz, "out": lz, "back": None, "at": app.time.time(),
                                 "stops": [{"x": s["x"], "y": s["y"], "rough": False, "tasks": [t]} for t, s in (THEIRS, OTHER, MINE)]}
    shift = [0]
    real = app.time.time
    monkeypatch.setattr(app.time, "time", lambda: real() + shift[0])
    yield *trio, shift


def route(h):
    h.plan_key = None
    v = h.view()
    s = next((s for s in v["plan"]["stops"] if s.get("shared")), None)
    return v, [t for p in s["route"] for t in p["tasks"]] if s else []


def keep(l):
    for h in l:
        h.team.tell({"r": None, "d": [], "q": [[h.mine], []]})


def test_leaving_the_team_takes_their_quests_away_at_once_and_the_order_stays(three):
    a, b, c, _ = three
    v, r = route(a)
    assert r == [THEIRS[0], OTHER[0], MINE[0]] and THEIRS[0] in v["whose"]
    b.team.leave()
    v, r = route(a)
    assert r == [OTHER[0], MINE[0]] and THEIRS[0] not in v["whose"] and b.team.me not in v["silent"]
    assert v["news"]["what"] == [{"do": "left"}] and OTHER[0] in v["whose"]


def test_closing_the_helper_may_be_a_restart(three):
    a, b, c, shift = three
    route(a)
    b.team.close()
    assert route(a)[1][0] == THEIRS[0]
    shift[0] = team.CLOSED + 5
    keep([c])
    assert route(a)[1] == [OTHER[0], MINE[0]]
    keep([b])                             # and there they are again
    v, r = route(a)
    assert r == [THEIRS[0], OTHER[0], MINE[0]] and THEIRS[0] in v["whose"]


def test_a_line_that_drops_keeps_their_stops_for_a_while(three):
    a, b, c, shift = three
    route(a)
    shift[0] = 300
    keep([c])
    assert route(a)[1][0] == THEIRS[0]
    shift[0] = team.SILENT + 100
    keep([c])
    assert route(a)[1] == [OTHER[0], MINE[0]]


def test_when_your_own_line_is_down_nobody_left(three):
    a, b, c, shift = three
    route(a)
    for x in a.team.links:
        x.up = False
    shift[0] = 3000
    assert route(a)[1] == [THEIRS[0], OTHER[0], MINE[0]]
    for x in a.team.links:
        x.up = True
    assert route(a)[1] == [THEIRS[0], OTHER[0], MINE[0]]            # only now can you hear them again


def test_you_can_say_it_yourself_but_not_of_someone_who_is_here(three):
    a, b, c, shift = three
    route(a)
    with pytest.raises(ValueError):
        a.part(b.team.me)
    shift[0] = 100
    keep([c])
    route(a)
    a.part(b.team.me)
    assert route(a)[1] == [OTHER[0], MINE[0]]


def test_a_quest_you_have_too_stays(three):
    a, b, c, _ = three
    a.state.see_tasks({THEIRS[0]: "active", MINE[0]: "active"})
    route(a)
    b.team.leave()
    assert route(a)[1] == [THEIRS[0], OTHER[0], MINE[0]]


def test_a_quest_you_took_along_for_them_goes_too(three):
    a, b, c, _ = three
    a.state.d["shared"] = None
    a.state.d["asked"] = {"add": {THEIRS[0]: "mate"}, "no": {}}
    route(a)
    s = THEIRS[1]
    a.state.d["trip"]["stops"].append({"x": s["x"], "y": s["y"], "goals": [dict(s, task=THEIRS[0], kind="goal")]})
    on = lambda: {t for s in route(a)[0]["plan"]["stops"] if s.get("held") for p in s["route"] for t in p["tasks"]}
    assert THEIRS[0] in on()
    b.team.leave(), c.team.leave()
    assert THEIRS[0] not in on() and MINE[0] in on()
