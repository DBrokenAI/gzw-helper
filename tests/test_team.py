"""Teammates seeing each other, over a pretend relay."""
import json
import time
from pathlib import Path

from gzwhelper import share
from gzwhelper.planner import Planner
from gzwhelper.state import State
from gzwhelper.team import Team

G = json.loads((Path(__file__).resolve().parent.parent / "data/guide.json").read_text("utf8"))


class Air:
    """Everything sent on a channel reaches everyone on it, twice, like two relays would."""
    def __init__(self):
        self.on, self.raw = [], []

    def link(self, host, port, topic, got):
        air = self

        class One:
            up = True

            def send(self, raw):
                air.raw.append(raw)
                for t, g in list(air.on):
                    if t == topic:
                        g(raw)

            def close(self):
                self.up = False
        self.on.append((topic, got))
        return One()


def spot(x, y):
    return lambda: {"x": x, "y": y, "heading": 90.0, "off": 12, "lost": False, "since": time.time() - 30, "walked": 40}


def two(tmp_path, air):
    a = Team(State(tmp_path / "a.json"), G, spot(150.5, 140.25), [("one", 1), ("two", 2)], air.link)
    b = Team(State(tmp_path / "b.json"), G, spot(160, 141), [("one", 1), ("two", 2)], air.link)
    return a, b


def test_they_see_each_other_and_nobody_else_can(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    assert not a.view()["on"]
    a.tell()
    assert not air.raw                          # nothing leaves before a team is made
    a.start()
    assert not b.join("hello") and b.join("hey " + a.invite())
    a.tell(), b.tell()
    m, = b.view()["mates"]
    assert (m["x"], m["y"], m["off"]) == (150.5, 140.25, 12) and 28 < time.time() - m["since"] < 33
    assert a.view()["mates"][0]["x"] == 160
    assert all(b"150.5" not in r and a.secret.encode() not in r for r in air.raw)
    c = Team(State(tmp_path / "c.json"), G, spot(1, 1), [("one", 1)], air.link)
    c.start()
    c.topic = a.topic
    c.receive(air.raw[-1])                      # right channel, wrong key
    assert not c.view()["mates"]
    a.leave()
    assert not b.view()["mates"] and not a.view()["on"] and a.state.d["team"] is None
    b.leave(), c.leave()


def test_junk_and_old_messages_do_nothing(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    a.start(), b.join(a.invite())
    a.tell()
    old = air.raw[-1]
    a.place = spot(151, 140)
    a.tell()
    b.receive(old)
    assert b.view()["mates"][0]["x"] == 151
    for bad in (b"", b"x" * 100, old[:-1] + b"0", b"y" * 9000):
        b.receive(bad)
    a.place = spot(float("nan"), 140)
    a.tell()
    assert b.view()["mates"][0]["x"] == 151
    a.leave(), b.leave()


def test_a_shared_route_arrives_once(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    a.start(), b.join(a.invite())
    b.tell()
    ids = [t for t, v in G["tasks"].items() if v["spots"] and v["region"] != "Hideout"][:9]
    trip = Planner(G).plan({t: "active" for t in ids}, None, {})["stops"][0]
    assert a.send_route(share.pack(trip))
    assert b.state.d["shared"]["region"] == trip["region"]
    b.state.d["shared"] = None                  # removed by hand
    a.tell()
    assert b.state.d["shared"] is None
    a.leave(), b.leave()


def test_it_comes_back_after_a_restart(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    a.start()
    again = Team(State(tmp_path / "a.json"), G, spot(150, 140), [("one", 1)], air.link)
    assert again.secret == a.secret and again.me == a.me
    a.leave(), again.leave()
