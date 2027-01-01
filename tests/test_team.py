"""Teammates seeing each other, over a pretend relay."""
import json
import time
from pathlib import Path

import pytest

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


def route_of(n=0, count=9):
    ids = [t for t, v in G["tasks"].items() if v["spots"] and v["region"] != "Hideout"][n:n + count]
    return Planner(G).plan({t: "active" for t in ids}, None, {})["stops"][0]


def test_a_sent_route_is_only_an_offer(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    a.start(), b.join(a.invite())
    b.tell()
    trip = route_of()
    assert a.heard() is None and a.send_route(share.pack(trip))
    assert not b.state.d.get("shared")          # what you are on stays
    o, = b.view()["offers"]
    assert o["who"] == a.me and b.offers[a.me]["route"]["region"] == trip["region"]
    assert a.heard() == {"yes": 0, "no": 0, "wait": 1}
    b.answer(o["id"], False)
    assert a.heard() == {"yes": 0, "no": 1, "wait": 0}
    a.tell(), b.tell()
    assert not b.view()["offers"] and a.heard()["no"] == 1              # asked once, and the answer is not forgotten
    a.send_route(share.pack(route_of(9)))
    a.send_route(share.pack(route_of(20)))
    o, = b.view()["offers"]                     # only their newest
    assert a.heard()["wait"] == 1
    b.answer(o["id"], True)
    assert a.heard() == {"yes": 1, "no": 0, "wait": 0}
    a.leave(), b.leave()
    assert not b.offers


def test_two_teammates_send_a_route_and_an_answer_survives_a_restart(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    c = Team(State(tmp_path / "c.json"), G, spot(155, 141), [("one", 1)], air.link)
    a.start(), b.join(a.invite()), c.join(a.invite())
    for t in (a, b, c):
        t.tell()
    a.send_route(share.pack(route_of())), c.send_route(share.pack(route_of(20)))
    a.tell(), c.tell(), a.tell()
    assert {o["who"] for o in b.view()["offers"]} == {a.me, c.me}
    b.answer(b.offers[a.me]["id"], False)
    assert [o["who"] for o in b.view()["offers"]] == [c.me] and a.heard()["no"] == 1 and c.heard()["no"] == 0
    again = Team(State(tmp_path / "b.json"), G, spot(160, 141), [("one", 1)], air.link)
    a.tell(), c.tell()
    assert [o["who"] for o in again.view()["offers"]] == [c.me]
    a.leave(), b.leave(), c.leave(), again.leave()


def test_junk_offers_and_answers_do_nothing(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    a.start(), b.join(a.invite())
    b.tell()
    good = share.pack(route_of())
    for bad in (["nothex!!", good], ["a1b2c3d4", "GZW1.nonsense"], [1, good], "x", ["a1b2c3d4"], ["a" * 400, good]):
        a.tell({"r": bad})
    a.tell({"a": "x"}), a.tell({"a": [["a1b2c3d4", "yes"]]}), a.tell({"a": [5]})
    assert not b.offers and not b.state.d.get("shared")
    b.state.d["shared_id"] = "a1b2c3d4"         # taken over from a version where it opened by itself
    a.tell({"r": ["a1b2c3d4", good]})
    assert not b.offers
    a.leave(), b.leave()


def test_it_comes_back_after_a_restart(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    a.start()
    again = Team(State(tmp_path / "a.json"), G, spot(150, 140), [("one", 1)], air.link)
    assert again.secret == a.secret and again.me == a.me
    a.leave(), again.leave()


def test_the_dot_keeps_moving_between_messages(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    a.start(), b.join(a.invite())
    a.stop.set(), b.stop.set()                  # this test does the talking itself
    g = {"x": 150.0, "y": 140.0, "heading": 90.0, "off": 12, "lost": False, "since": time.time() - 30, "moving": 1}
    now = time.time()
    a.place = lambda: g
    for i in range(6):
        g["x"] = 150 + i * .01
        a.speed(g, now + i * .2)
    a.tell()
    m, = b.view()["mates"]
    assert abs(m["vx"] - .05) < .001 and m["vy"] == 0 and 0 <= m["ago"] < 1
    g["moving"] = 0                             # standing still is told at once
    a.speed(g, now + 1.2), a.tell()
    assert b.view()["mates"][0]["vx"] == 0
    g.update(moving=1, x=155.0, since=time.time())      # the map gave the true spot: no speed from that jump
    a.speed(g, now + 1.4), a.tell()
    assert b.view()["mates"][0]["vx"] == 0 and b.view()["mates"][0]["x"] == 155
    a.v = (50, 0)                               # nonsense is thrown away
    a.tell()
    assert b.view()["mates"][0]["vx"] == 0
    a.leave(), b.leave()


def test_an_older_helper_still_moves_smoothly(tmp_path):
    air = Air()
    a, b = two(tmp_path, air)
    a.start(), b.join(a.invite())
    a.stop.set(), b.stop.set()
    g = {"x": 150.0, "y": 140.0, "heading": 90.0, "off": 12, "lost": False, "since": time.time() - 30}
    a.place = lambda: g
    a.v = None                                  # 1.6 sends no speed
    a.tell()
    b.mates[a.me]["at"] -= 1
    g["x"] += .05
    a.tell()
    assert .04 < b.view()["mates"][0]["vx"] < .06
    a.leave(), b.leave()


def test_finished_steps_travel_to_the_team(tmp_path):
    air, did = Air(), ["proof-of-concept@150.10,140.20"]
    a = Team(State(tmp_path / "a.json"), G, spot(150, 140), [("one", 1)], air.link, quests=lambda: {"proof-of-concept": "active"}, done=lambda: list(did))
    b = Team(State(tmp_path / "b.json"), G, spot(151, 141), [("one", 1)], air.link)
    a.start(), b.join(a.invite())
    b.tell()
    until = time.time() + 4
    while not b.finished() and time.time() < until:
        time.sleep(.1)
    assert b.finished() == set(did)
    a.tell()                                                        # an ordinary message does not wipe them
    assert b.finished() == set(did)
    a.stop.set()
    a.tell({"d": ["not-a-quest@1,2", 5]})
    assert not b.finished()
    a.leave(), b.leave()


def test_your_team_sees_the_color_you_picked(tmp_path):
    a, b = two(tmp_path, Air())
    a.start()
    b.join(a.invite())
    a.tell()
    b.tell()
    assert b.view()["mates"][0]["color"] is None and a.view()["color"] is None      # nobody picked: the usual colors
    a.paint("purple")
    assert a.view()["color"] == "purple" and b.view()["mates"][0]["color"] == "purple"      # at once, not with the next message
    assert State(tmp_path / "a.json").d["color"] == "purple"                        # and still after a restart
    with pytest.raises(ValueError):
        a.paint("url(x)")
    a.tell({"c": "url(x)"})                                                         # only colors from the list count
    assert b.view()["mates"][0]["color"] is None
    a.leave()
    b.leave()
