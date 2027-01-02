"""Starting the helper again leaves your route as it was: the same stops, in the same order, the same ones done."""
import json

from gzwhelper import app

LOOK = lambda h: [(p["x"], p["y"], p["been"]) for p in next(s for s in h.plan["stops"] if s.get("held"))["route"]]


def start(path):
    h = app.Helper(state_path=path)
    h.details.want = lambda ids: None
    return h


def test_a_restart_keeps_the_order_and_what_is_done(tmp_path):
    h = start(tmp_path / "s.json")
    h.state.see_tasks({t: "active" for t in [t for t, v in h.guide["tasks"].items() if v["spots"] and v["region"] != "Hideout"][:25]})
    h.view()
    trip = max((s for s in h.plan["stops"] if not s["over"]), key=lambda s: len(s["route"]))
    h.choose(h.plan["stops"].index(trip), trip["region"], go=True)
    h.view()
    held = next(s for s in h.plan["stops"] if s.get("held"))
    for g in [g for s in [held, *held["then"]] for g in s["goals"]][:3]:
        h.progress.mark(g, "done", 1)
    for _ in range(3):
        h.plan_key = None
        h.view()
    was = LOOK(h)
    assert any(b for *_, b in was) and not all(b for *_, b in was)
    for n in range(3):
        h.state.save()
        (tmp_path / f"{n}.json").write_text(json.dumps(h.state.d), "utf8")
        h = start(tmp_path / f"{n}.json")
        h.view()
        assert LOOK(h) == was                   # also the very first look
        h.plan_key = None
        h.view()
        assert LOOK(h) == was
