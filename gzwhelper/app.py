"""Starts the watcher, a page only this PC can open, and the helper window."""
import argparse
import copy
import ctypes
import json
import os
import re
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import hypot
from pathlib import Path
from urllib.parse import unquote

from . import bring, progress, build_data, capture, codes, contacts, learn, live, match, questmap, share, wiki
from .corrections import correct
from .readers import is_outpost
from .team import Team
from .loot import Advice
from .match import ItemMatcher, TaskMatcher
from .paths import CODE, FROZEN, HOME as ROOT
from .planner import Planner, shortest, way
from .pvp import REPORTED
from .places import sure
from .quests import Details
from .state import State
from .towns import Towns
from .updates import Updates
from .source import Problem
from .upgrade import Upgrade, after
from .watcher import Watcher

PORT = 8791
SHOW_3D = False         # buildings from walks and the Scan button, put aside for now


VERSION = "1.29"


class Helper:
    def __init__(self, root=ROOT, state_path=None):
        self.guide = correct(json.loads((root / "data" / "guide.json").read_text("utf8")))
        self.align = json.loads((root / "data" / "map" / "align.json").read_text("utf8"))
        self.state = State(state_path or root / "data" / "state.json")
        self.planner = Planner(self.guide)
        self.state.names = {t: v["name"] for t, v in self.guide["tasks"].items()}
        self.plan_key = self.plan = None
        self.news = {"at": 0}           # what a teammate last changed on the route you share
        self.before = []                # routes to go back to with Undo
        self.near = []                  # quests close to your trip it may ask about
        self.begun = time.time()
        self.both, self.both_bad, self.both_new = None, None, None      # the team trip shown, since when a quest on it is closed, and since when another one is better
        self.towns = Towns(self.guide, root / "data")
        self.details = Details(self.guide, root / "data" / "quests")
        self.dwell, self.keys = {}, None
        self.watcher = Watcher(self.guide, self.state, TaskMatcher(self.guide["tasks"]), ItemMatcher(self.guide["items"]), root)
        self.advice = Advice(self.guide, self.watcher.finds.p)
        g = self.watcher.track.live()
        if not g or g["lost"]:                  # it was not running a moment ago: you may be anywhere by now
            self.state.d["left"] = time.time()
        with self.state.lock:
            posts = self.state.d["outposts"]
            for name in list(posts):
                if not is_outpost(name, self.watcher.not_outposts):     # read by an older version that took other names for outposts
                    del posts[name]
                elif "v" not in posts[name]:                # it also put them about 20 m too far north; the next look makes it exact
                    posts[name] |= {"v": 2, "y": round(posts[name]["y"] - .2, 2)}
            self.state.one_name()
        self.updates = None
        self.planning = threading.RLock()       # two pages asking at once must not plan into each other's list
        if "started" not in self.state.d:          # from before trips were started and finished: you are on the one you have
            self.state.d["started"] = time.time() if self.state.d.get("trip") or self.state.d.get("shared") else None
        self.team = Team(self.state, self.planner.g, self.here, quests=self.open_quests, zones=self.open_zones, order=self.watcher.telling, done=self.finished, trip=self.going)
        self.watcher.mate_order, self.watcher.steps_of, self.watcher.quest_places = self.mate_order, self.steps_of, self.quest_places
        self._places = (0, None, {})
        self.progress = self.watcher.progress
        self.watcher.squad, self.team.told, self.team.moved = self.team.marks, self.told, self.moved
        self.watcher.noted = self.noted
        self.team.settle, self.won = self.settle, []
        self.contacts = contacts.Contacts()
        self.team.calls = lambda: self.contacts.telling(time.time())
        self.team.news, self.team.adopt, self.watcher.looks = self.walked, self.watcher.track.adopt, self.team.looks
        self.watcher.mates, self.watcher.sighted = self.team.places, self.team.sighted

    def noted(self, row):
        """A code is read: then the stop where you get it is done."""
        if row["code"] and row["quest"]:
            x, y = codes.CODES[row["quest"]][2][row["part"]][:2]
            for s in (self.known(row["quest"]) or {"spots": []})["spots"]:
                if s.get("code") and s.get("x") is not None and abs(s["x"] - x) + abs(s["y"] - y) < .05:
                    self.progress.mark(dict(s, task=row["quest"]), "you")
            self.state.save()

    def steps_of(self, t):
        d = self.details.load(t)
        return progress.twins(d["spots"] + d["steps"] if d else self.planner.g["tasks"][t]["spots"])

    def known(self, t):
        """What is known about a quest, with the places of its door code as stops."""
        d = self.details.load(t)
        return d and dict(d, spots=codes.along(t, progress.twins(d["spots"])))

    def quest_places(self):
        """Where each quest of your faction has its mark on the in-game map."""
        at, faction, out = self._places
        if faction != self.state.d["faction"] or time.time() - at > 120:       # the details of all quests come in bit by bit
            out = {}
            for t, q in questmap.mine(self.guide["tasks"], self.state.d["faction"]).items():
                d, m = self.details.load(t), q.get("mark")
                out[t] = {"at": d and d.get("at") or m and [m["x"], m["y"]], "kind": q["type"], "spots": [(s["x"], s["y"]) for s in (d["spots"] if d else q["spots"])]}
            self._places = (time.time(), self.state.d["faction"], out)
        return out

    def mate_order(self):
        f = self.team.ordered()
        a, b = (self.watcher.destination(n) for n in f[:2]) if f else (None, None)
        return {"from": a, "to": b, "pickup": f[2], "mate": True} if a and b else None

    def order(self):
        """The helicopter on its way, for the page."""
        o = self.watcher.coming()
        return o and {"from": o["from"][0], "to": o["to"][0], "x": o["to"][1], "y": o["to"][2], "left": max(0, round(o["pickup"] - time.time())), "mate": bool(o.get("mate"))}

    def placed(self):
        """Where you are, or None from leaving a raid until something shows where you are in the next one."""
        left, pos, g = self.state.d.get("left", 0), self.state.d["position"], self.watcher.track.live()
        if self.watcher.away:
            return None
        if pos and pos["at"] > left:
            return pos
        return {"x": g["x"], "y": g["y"], "at": g["since"]} if g and not g["lost"] and g["since"] > left else None

    def here(self):
        """The moving dot, for this page and for your team."""
        return self.watcher.track.live() if self.placed() else None

    def contact(self):
        """You were shot at and look where it came from. Pressed again right after: about how far."""
        if not (one := self.contacts.call(self.here(), time.time())):
            raise ValueError
        self.team.tell({"r": None})
        return one

    def contact_view(self):
        now = time.time()
        return self.contacts.view(self.team.called_out if self.team.secret else {}, self.here(), now) | {"key": self.state.d.get("call_key"), "keys": list(contacts.KEYS), "taken": contacts.Key.taken}

    def open_zones(self):
        with self.state.lock:
            return sorted(z["name"] for z in self.guide["lz"] if z["name"] in self.state.d["places"]["lz"])

    def open_quests(self):
        st = self.state
        with st.lock:
            return {t: s for t in sorted({**st.d["tasks"], **st.d["fixes"]}) if t in self.guide["tasks"] and (s := st.status(t)) in ("active", "available")}

    def layers(self):
        """The parts of the map that never change while the helper runs."""
        g = self.guide
        return {k: g[k] for k in ("lz", "regions", "top_loot", "hotspots", "doors", "key_guide", "photos")} | {"places": [{"id": i, "x": t["spots"][0]["x"], "y": t["spots"][0]["y"], "name": t["name"], "region": t["region"], **{k: t["loot"][k] for k in ("kinds", "n", "locked", "keys")}} for i, t in self.planner.loots.items()]} | {"howto": HOWTO.view()} | codes.view() | {"bases": [{"name": n, "x": x, "y": y} for n, x, y in match.BASES.values()], "align": self.align, "pvp": REPORTED, "show3d": SHOW_3D,
            "sites": [dict(s, ready=s["ready"] and SHOW_3D) for s in self.towns.list() if SHOW_3D or not s["model"]]}

    def view(self):
        with self.planning:
            if not self.plan:
                # Which steps are done is only known once there is a plan. The first one after a start is a try:
                # it must not put your stops in another order.
                was = copy.deepcopy({k: self.state.d.get(k) for k in ("trip", "shared", "started", "been")})
                self._view()
                with self.state.lock:
                    self.state.d.update({k: v for k, v in was.items() if v is not None})
                self.plan_key = None
            return self._view()

    def _view(self):
        st, g = self.state, self.planner.g
        with st.lock:
            tasks = {t: st.status(t) for t in {**st.d["tasks"], **st.d["fixes"]}}
            seen = {t: v["at"] for t, v in st.d["tasks"].items()}
            pos, fixes, faction = self.placed(), dict(st.d["fixes"]), st.d["faction"]
        have = st.stock()
        with st.lock:
            self.planner.learn(st.d["places"], self.team.unlocked()[0])
            goals, outposts = dict(st.d["goals"]), {k: dict(v) for k, v in st.d["outposts"].items()}
            built = {k: v["next"] - 1 for k, v in st.d["stations"].items()}
            fights = [dict(f) for f in st.d["fights"]]
            theirs = st.d.get("shared")
        offers = list(self.team.offers.items())         # routes you were sent and have not answered
        going = self.team.trips()                       # the trips your teammates are on
        wants, _ = self.wanted()
        orphans = self.orphans(tasks, wants)
        theirs, going = self.without(theirs, orphans), {w: r for w, r in ((w, self.without(r, orphans)) for w, r in going.items()) if r}
        extra = {t for r in (theirs, *(o["route"] for _, o in offers), *going.values()) if r for p in r["stops"] for t in p["tasks"]}
        used = set(tasks) & set(g["tasks"])
        mates = {t for t, s in wants.items() if s == "active" and t in g["tasks"] and tasks.get(t) != "active"}
        ask = self.asking()
        # a teammate who is away for a moment has not finished anything: their quest stays on your trip
        guests = {t: k for t, k in ask["add"].items() if tasks.get(t) != "active" and (t in mates or not wants and t not in orphans if k == "mate" else tasks.get(t) == "available")}
        mates |= set(guests) - set(tasks)
        live = [t for t in (used | extra | mates) - set(self.planner.loots) if t in extra | mates or tasks[t] in ("active", "available", "seen")]
        self.details.want(live)
        details = {t: d for t in live if (d := self.known(t))}
        for t in details:
            if tasks.get(t) == "active" and t in codes.STOPS:
                self.progress.codes(t, details[t]["spots"])
        been = self.visited(pos, {t for t, s in tasks.items() if s in ("active", "off")}, {t for t, s in tasks.items() if s in ("done", "failed")})
        now = [f for f in fights if time.time() - f["last"] < 600]
        post = self.posting(outposts, pos)
        key = json.dumps([st.d.get("regear"), tasks, bool((g1 := self.watcher.track.live()) and g1.get("flying")), pos and [round(pos["x"]), round(pos["y"])], have, sorted(details), goals, built, len(now), outposts,
                          [z["state"] for z in self.planner.lz], sorted(been), theirs, bool(st.d.get("started")), [o["id"] for _, o in offers], going, sorted(wants.items()), sorted(orphans), self.team.each(), ask, [n for n, o in outposts.items() if (o["until"] or 0) > time.time()]], sort_keys=True)
        if st.d.get("started") and not theirs and not self.held():            # home again, or not touched for hours: that trip is over
            st.d["started"] = None
        if key != self.plan_key:            # planning only when something changed keeps the processor free
            held = self.held()
            if held and held.get("route"):          # off your trip, not greyed out as if they were done
                held["route"] = (self.without(held, orphans, "route") or {"route": []})["route"]
            self.plan_key, self.plan = key, self.planner.plan(tasks | {t: "active" for t in guests}, pos, have, details, goals, built, now, outposts, been, time.time(), keep=held, guests=guests)
            self.hold(self.plan["stops"])
            for u in (u for s in self.plan["stops"] for u in [s, *s["then"]]):          # whose is whose
                for t in [t for t in u["tasks"] if t in guests]:
                    u["tasks"].remove(t)
                    u["pick_up" if guests[t] == "free" else "theirs"] = [*u.get("pick_up" if guests[t] == "free" else "theirs", []), t]
            trip = next((s for s in self.plan["stops"] if s.get("held") or not s["over"]), None)
            options = {t: "free" for t, s in tasks.items() if s == "available"} | {t: "mate" for t in mates} | {t: "own" for t, s in tasks.items() if s == "active"}
            self.near = self.planner.nearby(trip, options, pos, details, been | {f"{s['x']:.2f},{s['y']:.2f}" for s in self.state.d["trip"].get("skip", ())}, ask["no"]) if trip else []
            mine, rest = {t: tasks[t] for t in tasks if t in g["tasks"]}, (pos, have, details, goals, built, now, outposts, been, time.time())
            self.plan["together"] = same = self.planner.together(mine, self.team.each(), *rest)
            yours = next((s for s in self.plan["stops"] if s.get("held") and not s["over"]), None)
            if theirs and (on := self.planner.shared(theirs, tasks, pos, details, outposts, been, now)) and not on["over"]:
                yours = on
            if yours and going and (one := self.planner.join(yours, list(going.values()), mine, self.team.each(), pos, details, outposts, time.time(), now)):
                same["routes"].insert(0, one)
            same["routes"] = self.planner.suggest(same["routes"], same["fresh"])
            both = next((t for t in same["routes"] if t["kind"] in ("join", "both", "mixed")), None) or wants and self.planner.team(mine, wants, *rest)
            if orphans and self.both and (kept := self.without(self.both, orphans, "route")) != self.both:
                self.both = kept                # the rest stays in the order it has
                here = None
                for p in (p for p in (kept or {}).get("route", ()) if not p["been"]):
                    if here:
                        p["cells"], p["way"] = round(hypot(p["x"] - here["x"], p["y"] - here["y"]), 1), way(here, p)
                    here = p
                for k in ("tasks", "pick_up", "theirs") if kept else ():
                    kept[k] = [t for t in kept.get(k) or [] if t not in orphans]
            both = self.steady(both, mine, wants, been)
            if both:
                self.plan["stops"].insert(0, both)
            if theirs:
                trip = self.planner.shared(theirs, tasks, pos, details, outposts, been, now)
                key = self.plan["stops"]
                key.insert(len(key) if trip["over"] else 0, trip)
            self.plan["offers"] = [dict(self.planner.shared(o["route"], tasks, pos, details, outposts, been, now), id=o["id"], who=w) for w, o in offers]
            self.plan["loot"] = self.planner.loot_runs(pos, outposts, now, have)
            self.plan["sized"] = self.planner.sized(mine, self.team.each(), pos, details, outposts, been, time.time(), now)
            if post:
                for s in self.plan["stops"]:
                    if (s.get("shared") or s.get("held")) and not s["over"]:
                        self.planner.regear(s, post, pos, bool(st.d["regear"].get("there")))
            air = self.watcher.track.live()
            for s in [*self.plan["stops"], *self.plan["together"]["routes"], *self.plan["offers"], *(s for s in self.plan["loot"] if not s["loot_run"]["size"])]:        # one of a chosen length keeps that length
                self.planner.fly(s, None if air and air.get("flying") else pos, outposts, st.d["places"].get("base"))
        plan = self.plan
        used |= {t for s in [*plan["stops"], *plan["together"]["routes"]] for u in [s, *s["then"]] for t in u.get("theirs") or ()} | set(plan["together"]["fresh"])
        used |= {t for s in [*plan["stops"], *plan["together"]["routes"]] for p in s["route"] for t in p["tasks"]}         # finished ones on your route too
        used |= {t for r in (st.d.get("trip"), theirs) for s in (r or {}).get("skip", ()) for t in s["tasks"]} | {q["task"] for q in self.near} | extra | {t for s in plan["stops"] for u in [s, *s["then"]] for t in u.get("theirs") or ()}
        used |= {t for s in [*plan["loot"], *plan["sized"]] for p in s["route"] for t in p["tasks"]}
        used |= {a["task"] for a in self.team.view().get("asks", ())}
        used |= set(wants) & set(g["tasks"])            # every quest of theirs has a name on your page
        items = {i for t in used for i in g["tasks"][t]["items"]} | set(have)
        items |= {p["id"] for u in plan["shopping"] for p in u["parts"]}
        w = self.watcher
        return {
            "contacts": self.contact_view(), "papers": [dict(o) for o in st.d.get("papers", [])], "friends": w.friends.view(time.time()), "regear": {"on": post and post["name"], "there": bool(post and st.d["regear"].get("there")), "posts": self.planner.posts(pos, outposts, time.time())[:6] if pos else []}, "health": w.health(), "read_at": w.read_at(), "body": w.body(), "started": bool(st.d.get("started")), "doubt": dict(st.d["doubt"]), "scroll": st.scrolled(), "unread": len(w._roll), "list_full": st.d.get("list_full"),
            "unsure": st.d.get("jumped", 0) > max(st.d.get("tasks_read") or 0, st.d.get("map_read") or 0) > 0, "map_read": st.d.get("map_read"), "updates": self.updates and self.updates.view(), "version": VERSION, "losses": st.losses(), "team": self.team.view(), **self.who(), "going": going, "now": time.time(), "note": w.note, "error": w.error, "tab": w.tab, "reads": w.reads,
            "position": pos, "guess": pos and w.track.guess(), "away": w.away, "base": st.d["places"].get("base"), "order": self.order(), "steps": {t: {k: dict(v) for k, v in s.items()} for t, s in list(st.d["steps"].items())}, "left": st.d.get("left"), "tasks_read": st.d.get("tasks_read"), "checks": w.track.d["checks"][-5:], "learned": {"walks": len(w.track.d["legs"]), "on": bool(w.track.d["model"]), "score": w.track.d["score"], "need": learn.ENOUGH}, "practice": w.practice.view(), "scan": w.scan.view(), "faction": faction, "locker_at": st.locker_seen(), "have": have, "fixes": fixes, "fights": fights, "outposts": outposts,
            "tasks": {t: dict(self.task(t, "loot" if t in self.planner.loots else tasks.get(t) or ("theirs" if t in extra | mates | set(wants) else "done"), seen.get(t), details.get(t)), progress=goals.get(t) or []) for t in used},
            "items": {i: g["items"][i]["name"] for i in items if i in g["items"]},
            "keys": {k: g["keys"][k] for s in [*plan["stops"], *plan["together"]["routes"], *plan["offers"], *plan["sized"]] for k in s["keys"]},
            "lz_team": self.team.unlocked(), "undo": len(self.before), "news": self.news if time.time() - self.news["at"] < 60 else None, "skipped": {k: [{x: s[x] for x in ("x", "y", "tasks")} for s in (st.d.get(n) or {}).get("skip", [])] for k, n in (("held", "trip"), ("shared", "shared"))}, "nearby": [{k: v for k, v in q.items() if k != "goals"} for q in self.near], "plan": plan, "finds": {"spots": w.finds.spots(), "recent": w.finds.recent(), "count": len(st.d["finds"]), "prices": w.finds.p.updated}, "lz": {z["name"]: z["state"] for z in self.planner.lz},
            "guide": {k: g[k] for k in ("built", "game_version", "checked", "source", "loot_date")}, "howto": HOWTO.d.get("made"),
        }


    def steady(self, new, mine, wants, been):
        """The team trip on your page. It is worked out from where both of you are and what both of you still have, so it would
        come out different every few seconds. The one you have stays until it is finished or a quest on it is closed for
        both of you; before you start a trip also until another one has been better for a while."""
        now, old, opened = time.time(), self.both, ("active", "available")
        if now - self.begun < 30:               # just opened: your teammates are still telling what they are on
            return new
        if old:
            route, ids = old["route"], {t for p in old["route"] for t in p["tasks"]}
            for p in route:
                p["been"] = f"{p['x']:.2f},{p['y']:.2f}" in been
            good = all(mine.get(t) in opened or t in wants or all(p["been"] for p in route if t in p["tasks"]) for t in ids)
            self.both_bad = None if good else self.both_bad or now          # a teammate whose line drops for a moment closes nothing
            left = lambda s: {(p["x"], p["y"]) for p in s["route"] if not p["been"]}
            self.both_new = None if not new or left(new) == left(old) else self.both_new or now
            late = lambda since: since and now - since >= 60
            if left(old) and not late(self.both_bad) and (self.state.d.get("started") or not late(self.both_new)):
                every = [*dict.fromkeys(old["tasks"] + old["pick_up"] + (old.get("theirs") or []))]
                old["tasks"], old["pick_up"] = ([t for t in every if mine.get(t) == k] for k in opened)
                old["theirs"] = [t for t in every if mine.get(t) not in opened]
                return copy.deepcopy(old)
        self.both, self.both_bad, self.both_new = copy.deepcopy(new) if new and not new["over"] else None, None, None
        return new

    def asking(self):
        """What you said to the quests it asked about: taken along, or not now (for three hours)."""
        a = self.state.d.setdefault("asked", {"add": {}, "no": {}})
        for t in [t for t, at in a["no"].items() if time.time() - at > 3 * 3600]:
            del a["no"][t]
        return a

    def answer(self, tid, do):
        """Your answer: 'add' it to the trip you are on, 'no', or 'drop' it again."""
        a, trip = self.asking(), self.state.d.get("trip")
        q = next((q for q in self.near if q["task"] == tid), None)
        if tid not in self.guide["tasks"] or not trip or do == "add" and not q:
            raise ValueError
        with self.state.lock:
            if do != "no":
                self.remember()
            a["no"].pop(tid, None)
            if do == "add":
                for g in q["goals"]:
                    s = next((s for s in trip["stops"] if hypot(s["x"] - g["x"], s["y"] - g["y"]) <= 5), None)
                    if not s:
                        trip["stops"].append(s := {"x": g["x"], "y": g["y"], "goals": []})
                    s["goals"] = [*s["goals"], g]
                if q["kind"] != "own":
                    a["add"][tid] = q["kind"]
            else:
                a["no"][tid] = time.time()
                a["add"].pop(tid, None)
                if do == "drop":
                    for s in trip["stops"]:
                        s["goals"] = [g for g in s["goals"] if g["task"] != tid]
        self.plan_key = None

    def walked(self):
        """What showed where you are since the last time, for the one sum of your whole squad."""
        t = self.watcher.track
        with t.lock:
            l = [[k if not isinstance(k, float) else round(k, 4) for k in n] for n in t.news]
            t.news.clear()
        return l

    def told(self, x, y, off=15):
        """A teammate's map shows you here, or their compass, within off metres. Only news if you know less yourself."""
        t, now = self.watcher.track, time.time()
        if self.watcher.away:
            return
        g = t.live()
        if g and (g.get("flying") or not g["lost"] and (now - g["since"] < 10 or g["off"] < max(20, 1.5 * off))):
            return
        t.hint(x, y, now, off)

    def remember(self):
        """So Undo can bring back the route as it is now."""
        d = self.state.d
        self.before = self.before[-19:] + [json.dumps({k: d.get(k) for k in TRIP})]

    def undo(self):
        with self.state.lock:
            now = self.state.d.get("link")
            self.state.d.update(json.loads(self.before.pop()))
            old = self.state.d.get("link")
            if old and now and old["id"] == now["id"]:          # taken back is a change too: your teammates get it
                self.state.d["link"] = now
                self.changed()
        self.plan_key = None
        self.state.save()
        self.team.tell_link()

    # ---- one route for the whole team: once a teammate accepted it, what one of you changes, all of you get
    @staticmethod
    def on(p, l):
        return any(hypot(p["x"] - q["x"], p["y"] - q["y"]) < .05 for q in l)

    def gone(self, r):
        """The stops of a route that are done for you."""
        return [p for p in r["stops"] if f"{p['x']:.2f},{p['y']:.2f}" in self.state.d.get("been", {})]

    def changed(self, rid=None):
        """You changed the route you share (or share it now, as rid). Held under the lock; team.tell_link() sends it."""
        d = self.state.d
        k, r = {"id": rid, "n": -1} if rid else d.get("link"), d.get("shared")
        if k and r:
            done = self.gone(r)
            left = [p for p in r["stops"] if not self.on(p, done)] or r["stops"]
            d["link"] = {"id": k["id"], "n": k["n"] + 1, "by": self.team.me, "code": share.code(r), "offer": share.code(dict(r, stops=left[:40])), "done": [i for i, p in enumerate(r["stops"]) if self.on(p, done)]}

    def moved(self, who, n, by, new, done):
        """A teammate changed the route you are on together: yours changes along, and you are told what. What you have
        done stays on it, what only they have done does not come back to you. Undo takes it back, for all of you."""
        st = self.state
        with st.lock:
            d, r = st.d, st.d.get("shared")
            if not r or not d.get("link"):
                return
            old = r["stops"]
            mine, name = self.gone(r), lambda l: [self.planner.g["tasks"][t]["name"] for t in dict.fromkeys(t for p in l for t in p["tasks"])][:3]
            stops = [p for i, p in enumerate(new["stops"]) if i not in done or self.on(p, old)]
            out = [p for p in old if not self.on(p, stops)]
            stops = [p for p in out if self.on(p, mine)] + stops
            out = [p for p in out if not self.on(p, mine)]
            if not stops:
                return
            had = lambda p: next((set(q["tasks"]) for q in old if self.on(q, [p])), set())
            more = [dict(p, tasks=[t for t in p["tasks"] if t not in had(p)]) for p in stops if not set(p["tasks"]) <= had(p)]
            both = [p for p in stops if self.on(p, old)]
            what = [{"do": "add", "names": name(more)}] if more else []
            what += [{"do": "skip", "names": name(out)}] if out else []
            if any(not self.on(a, [b]) for a, b in zip(both, [p for p in old if self.on(p, stops)])):
                what.append({"do": "order"})
            what += [{"do": k, "names": [new[k]]} for k in ("lz", "out") if new[k] != r[k]]
            if what:
                self.remember()
                for p in more:                                  # there is something new to do there
                    d.setdefault("been", {}).pop(f"{p['x']:.2f},{p['y']:.2f}", None)
                skip = [s for s in r.get("skip", []) if not self.on(s, stops)]
                d["shared"] = dict(r, stops=stops, lz=new["lz"], out=new["out"], back=new["back"], region=new["region"],
                                   skip=skip + [{k: p[k] for k in ("x", "y", "rough", "tasks")} | {"goals": [], "i": old.index(p)} for p in out])
                self.news = {"at": time.time(), "who": who, "what": what}
            self.changed()                                      # as it is for you now, under their number
            d["link"].update(n=n, by=by)
            self.plan_key = None
        st.save()

    def send(self, trip):
        """You send a route to your team. Is it the one you are on, then it becomes one route for all who accept it."""
        st, team = self.state, self.team
        if not team.secret:
            return False
        if not (trip.get("shared") or trip.get("held")):
            return team.send_route(share.pack(trip))
        if trip.get("shared") and st.d.get("link") and team.along():            # they have it already
            team.tell_link()
            return team.send_route(st.d["link"]["offer"], st.d["link"]["id"])
        fresh = team.send_route(share.pack(trip))
        with st.lock:
            if trip.get("held"):
                self.remember()
                st.d["shared"] = self.own(trip, True)
            self.changed(team.route[0])
            self.plan_key = None
        st.save()
        team.tell_link()
        return fresh

    def settle(self):
        """What most of you said yes to goes on the route, for all of you."""
        for task, good in self.team.decided():
            if good:
                try:
                    self.change({"kind": "shared", "do": "add", "task": task}, agreed=True)
                    self.won = [*self.won[-3:], (task, self.state.d["link"]["n"], time.time())]
                except (ValueError, KeyError, TypeError, StopIteration):
                    self.team.verdict = {"task": task, "ok": False, "late": False, "at": time.time()}
        link, r = self.state.d.get("link"), self.state.d.get("shared")
        for w in list(self.won):                        # two of you changed the route in the same moment and theirs counted: once more
            if time.time() - w[2] > 20 or not link or not r:
                self.won.remove(w)
            elif link["n"] == w[1] and link["by"] != self.team.me and not any(w[0] in p["tasks"] for p in r["stops"]):
                self.won.remove(w)
                self.change({"kind": "shared", "do": "add", "task": w[0]}, agreed=True)

    def change(self, d, agreed=False):
        """You change the route yourself. d: kind (held, shared or team: which trip) and do:
        order (stops, as [x, y] in your order), best, skip or back (x, y), lz or out (name), add (task)."""
        st, do, zones = self.state, d["do"], {z["name"]: z for z in self.planner.lz}
        if do == "add" and d["kind"] == "shared" and not agreed and st.d.get("link") and st.d.get("shared"):
            t = d["task"]
            if t not in self.planner.g["tasks"] or not self.planner.places(t, st.d["shared"]["stops"], {t: k} if (k := self.known(t)) else {}, st.d["position"]):
                raise ValueError
            if self.team.ask(t):
                return "asked"
        at = lambda p: (float(p[0]), float(p[1]))
        same = lambda s, p: hypot(s["x"] - p[0], s["y"] - p[1]) < .8
        with st.lock:
            trip = next((t for t in self.plan["stops"] if (t.get(d["kind"]) if d["kind"] != "held" else not t.get("team") and not t.get("shared") and not t["over"])), None)
            if not trip:
                raise ValueError
            left = [p for p in trip["route"] if not p["been"]] or trip["route"]
            old = json.dumps({k: st.d.get(k) for k in TRIP})
            if d["kind"] == "held":
                r = dict(st.d["trip"], skip=list(st.d["trip"].get("skip", [])))
            elif d["kind"] == "team":           # from here on it is a route of its own
                r = self.own(trip)
            else:
                r = dict(st.d["shared"], stops=list(st.d["shared"]["stops"]), skip=list(st.d["shared"].get("skip", [])))
            mine = d["kind"] == "held"
            if mine and do == "add" and d["task"] in self.planner.loots:        # a loot place is no quest of yours: from here on a route of its own
                mine, r = False, self.own(trip, True)
                st.d["link"] = None
            if do == "order":
                want = [at(p) for p in d["stops"]]
                rank = lambda s: next((i for i, p in enumerate(want) if same(s, p)), len(want))
                if mine:
                    r.update(order=[[p["x"], p["y"]] for p in sorted(trip["route"], key=rank)], mine=True)
                else:
                    r["stops"].sort(key=rank)
            elif do == "best":
                if mine:                                # the landing zone is weighed again too
                    r.update(order=[], mine=False, lz=None)
                    for k in ("lz_mine", "out"):
                        r.pop(k, None)
                else:
                    r["stops"] = shortest(zones[r["lz"]], r["stops"], [zones[r["out"]]])[0]
            elif do == "skip":
                p = at((d["x"], d["y"]))
                rank = lambda s: next((i for i, q in enumerate(r["order"]) if same(s, q)), len(r["order"])) if mine else left.index(s)
                gone = [s for s in left if same(s, p)]
                if not gone or len(gone) == len(left):          # an empty route is no route
                    raise ValueError
                goals = [g for s in [trip, *trip["then"]] for g in s["goals"] if same(g, p)]
                r["skip"] += [{k: s[k] for k in ("x", "y", "rough", "tasks")} | {"goals": goals, "i": rank(s)} for s in gone]
                if not mine:
                    r["stops"] = [s for s in r["stops"] if not same(s, p)]
            elif do == "back":
                p = at((d["x"], d["y"]))
                again = [s for s in r["skip"] if same(s, p)]
                r["skip"] = [s for s in r["skip"] if not same(s, p)]
                for s in again:                                 # to the place in the order it had
                    if mine:
                        r["order"] = [*r["order"][:s["i"]], [s["x"], s["y"]], *r["order"][s["i"]:]]
                        self.put(r, s["goals"])
                    else:
                        r["stops"].insert(s["i"], {k: s[k] for k in ("x", "y", "rough", "tasks")})
            elif do in ("lz", "out"):
                if zones[d["name"]] not in self.planner.usable():
                    raise ValueError
                r[do] = d["name"]
                if do == "lz":
                    r["lz_mine"] = True
            elif do == "add":
                self.add(d["task"], r, mine, trip, left)
            else:
                raise ValueError
            if mine and do != "lz":                     # the way out goes with the last stop
                r.pop("exit", None)
            self.before = self.before[-19:] + [old]
            st.d["trip" if mine else "shared"] = r
            if d["kind"] == "team":
                st.d["link"] = None
            elif not mine:
                self.changed()
            self.plan_key = None
        st.save()
        if not mine:
            self.team.tell_link()

    @staticmethod
    def put(r, goals):
        """More to do on the trip you are on."""
        r["stops"] = [dict(s) for s in r["stops"]]
        for g in goals:
            s = next((s for s in r["stops"] if hypot(s["x"] - g["x"], s["y"] - g["y"]) <= 5), None)
            if not s:
                r["stops"].append(s := {"x": g["x"], "y": g["y"], "goals": []})
            s["goals"] = [*s["goals"], g]

    def add(self, tid, r, mine, trip, left):
        a, status = self.asking(), self.state.status(tid)
        goals = self.planner.places(tid, left, {tid: d} if (d := self.known(tid)) else {}, self.state.d["position"])
        if not goals:
            raise ValueError
        near = lambda s, g: hypot(s["x"] - g["x"], s["y"] - g["y"])
        r["skip"] = [s for s in r["skip"] if not any(near(s, g) < .8 for g in goals)]
        # Nothing left to do there for you, only for a teammate: that stop is done when they are, not because you once were.
        if self.wanted()[0].get(tid) == "active" and (status != "active" or all(self.progress.done(g) for g in goals)):
            self.state.d["for_mate"] = [q for q in self.state.d.get("for_mate", []) if q["t"] != tid and time.time() - q["at"] < 12 * 3600] + [{"t": tid, "x": g["x"], "y": g["y"], "at": time.time()} for g in goals]
        if not mine:
            # Halfway the new stop goes in between what is still ahead, seen from where you are. What you did stays done.
            todo = [s for s in r["stops"] if any(near(s, p) < .05 for p in left)]
            live = self.watcher.track.live()
            you = live if live and not live["lost"] else self.state.d["position"]
            start = you if you and (trip["walk"] or len(todo) < len(r["stops"])) else trip["lz"]
            for g in goals:
                s = next((s for s in todo if near(s, g) < .8), None)
                if s:
                    s["tasks"] = [*dict.fromkeys([*s["tasks"], tid])]
                    continue
                past = next((s for s in r["stops"] if near(s, g) < .8), None)           # you were there, now there is more to do
                if past:
                    r["stops"] = [s for s in r["stops"] if s is not past]
                    self.state.d.setdefault("been", {}).pop(f"{past['x']:.2f},{past['y']:.2f}", None)
                new = dict(past, tasks=[*dict.fromkeys([*past["tasks"], tid])]) if past else {"x": g["x"], "y": g["y"], "rough": not g.get("exact", True) and g["kind"] != "hunt", "tasks": [tid]}
                way = [start, *todo, trip["out"]]           # in where it costs the least walking
                i = min(range(1, len(way)), key=lambda i: near(way[i - 1], g) + near(g, way[i]) - near(way[i - 1], way[i])) - 1
                at = next((k for k, s in enumerate(r["stops"]) if i < len(todo) and s is todo[i]), len(r["stops"]))
                r["stops"].insert(at, new)
                todo.insert(i, new)
            return
        self.put(r, goals)
        a["no"].pop(tid, None)
        if status != "active":
            if status != "available" and self.wanted()[0].get(tid) != "active":
                raise ValueError
            a["add"][tid] = "free" if status == "available" else "mate"

    def wanted(self):
        """(the quests of your teammates, those of teammates who are not heard right now). After a start here, or when a
        line drops, theirs are unknown for a while. Their stops on your trip then stay as they were, in their own place."""
        self.team.ears()
        now, here = time.time(), self.team.lists()
        with self.state.lock:
            last = self.state.d.setdefault("heard", {})
            did, ink, names = self.team.told_done(), self.team.painted(), self.team.called()
            last.update({i: {"at": now, "q": q, "d": did.get(i, last.get(i, {}).get("d") or []), "c": ink.get(i), "n": names.get(i) or last.get(i, {}).get("n")} for i, q in here.items()})
            for i in [i for i, m in last.items() if not self.team.secret and i not in here or now - m["at"] > 4 * 3600]:
                del last[i]
            out_of = self.state.d.setdefault("gone", {})
            for i in [i for i, m in out_of.items() if i in here or not self.team.secret or now - m["at"] > 4 * 3600]:       # back again: so are their quests
                del out_of[i]
            for i in [i for i, m in last.items() if i not in here and self.team.left(i, m["at"])]:
                self._parted(i)
            away = {i: m["q"] for i, m in last.items() if i not in here}
        out = self.team.wants()
        silent = {t for q in away.values() for t, s in q.items() if s == "active" and out.get(t) != "active"}
        return {t: s for q in away.values() for t, s in q.items()} | out | {t: "active" for t in silent}, silent

    def _parted(self, i):
        """A teammate is not playing with you any more: their quests go, and so does what they still wanted from you."""
        m = self.state.d["heard"].pop(i)
        self.state.d["gone"][i] = {"at": time.time(), "q": m["q"]}
        with self.team.lock:
            self.team.offers = {w: o for w, o in self.team.offers.items() if w != i}
        self.news = {"at": time.time(), "who": i, "name": m.get("n"), "what": [{"do": "left"}]}
        self.plan_key = None

    def part(self, i):
        """You say that a teammate who is not heard any more has left."""
        with self.state.lock:
            if i not in self.state.d.get("heard", {}) or i in self.team.lists():
                raise ValueError
            self._parted(i)
        self.state.save()

    def orphans(self, tasks, wants):
        """Quests only someone who left had: nobody here is on them."""
        with self.state.lock:
            theirs = {t for m in self.state.d.get("gone", {}).values() for t in m["q"]}
        return {t for t in theirs if t not in wants and tasks.get(t) not in ("active", "available")} - set(self.planner.loots)

    def without(self, r, orphans, where="stops"):
        """A route without the stops that were only for someone who left. The order stays, and so do stops that are done.
        The stored route is not touched: when they come back, their stops are back too."""
        if not r or not orphans:
            return r
        done = self.state.d.get("been", {})
        stops = [p if f"{p['x']:.2f},{p['y']:.2f}" in done else dict(p, tasks=[t for t in p["tasks"] if t not in orphans]) for p in r[where]]
        stops = [p for p in stops if p["tasks"]]
        return dict(r, **{where: stops}) if stops else None

    def who(self):
        """Whose quests are whose, for your page: also of a teammate whose line dropped, or who closed the helper, as they
        told it last. Without that their stops would look like yours."""
        now = time.time()
        with self.state.lock:
            known = {i: dict(m) for i, m in sorted(self.state.d.get("heard", {}).items())}
        whose = {}
        for i, m in known.items():
            for t, s in m["q"].items():
                if s == "active" and t in self.guide["tasks"]:
                    whose.setdefault(t, []).append(i)
        return {"whose": whose, "did": {i: m.get("d") or [] for i, m in known.items()},
                "quests": {i: m["q"] for i, m in known.items() if now - m["at"] < 600},       # longer than that, and they are not playing with you now
                "silent": {i: {"color": m.get("c"), "name": m.get("n"), "ago": round(now - m["at"])} for i, m in known.items()}}

    def held(self):
        """The trip you are on, unless you have not touched it for hours."""
        h, base = self.state.d.get("trip"), self.state.d["places"].get("base")
        if h and h.get("over"):                 # finished and home again: time for the next one
            pos = self.placed()
            if self.watcher.away or pos and base and hypot(pos["x"] - base[0], pos["y"] - base[1]) < 2:
                return None
        return dict(h, mates=bool(self.team.secret), no=list(self.asking()["no"]), started=bool(self.state.d.get("started"))) if h and time.time() - h["at"] < 4 * 3600 else None

    def posting(self, outposts, pos):
        """The outpost you go by to unload and restock, or None. Being there is noticed by itself, and so is leaving again."""
        r = self.state.d.get("regear")
        if not r:
            return None
        post = outposts.get(r["name"])
        trip = self.state.d.get("shared") or self.state.d.get("trip")
        far = post and pos and hypot(pos["x"] - post["x"], pos["y"] - post["y"])
        if not post or not trip or time.time() - r["at"] > 3 * 3600 or r.get("there") and far is not None and far > 2:
            self.state.d["regear"] = None
            return None
        g = self.watcher.track.live()
        if far is not None and far <= .7 and not r.get("there") and g and not g["lost"] and not g.get("flying"):
            self.state.d["regear"] = dict(r, there=True)
        return dict(post, name=r["name"])

    def regear(self, d):
        """Go by an outpost first: the best one from where you are, or the one you name. "done": back to the quests."""
        st = self.state
        with st.lock:
            if d["do"] == "done":
                new = None
            else:
                live = self.watcher.track.live()
                here = live if live and not live["lost"] else st.d["position"]
                good = self.planner.posts(here, st.d["outposts"], time.time()) if here else []
                name = d.get("name") or (good[0]["name"] if good else None)
                if name not in st.d["outposts"] or not (st.d.get("shared") or st.d.get("trip")):
                    raise ValueError
                new = {"name": name, "at": time.time()}
            self.remember()
            st.d["regear"], self.plan_key = new, None
        st.save()

    def trip_do(self, do):
        """You start the trip on your page, or finish it: with stops left those quests simply stay open for a next one."""
        d = self.state.d
        with self.state.lock:
            if do == "start" and (d.get("shared") or d.get("trip")):
                if not d.get("started"):
                    self.remember()
                    d["started"] = time.time()
            elif do == "finish" and d.get("started"):
                self.remember()
                d.update(trip=None, shared=None, asked={"add": {}, "no": {}}, started=None, regear=None, link=None)
            else:
                raise ValueError
            self.plan_key = None
        self.state.save()

    def hold(self, stops):
        first = next((s for s in stops if s.get("held")), None) or next((s for s in stops if not s["over"]), None)
        old = self.state.d.get("trip") or {}
        yours = {k: old[k] for k in ("mine", "skip", "out", "lz_mine") if first and first.get("held") and k in old}       # what you changed yourself stays
        self.state.d["trip"] = first and self.planner.hold(first) | yours | {"at": time.time()}

    def going(self):
        """The trip you are on, as a code for your teammates' helpers. None while you are on none."""
        l = (getattr(self, "plan", None) or {}).get("stops") or ()
        s = next((s for s in l if s.get("shared") and not s["over"]), None) or next((s for s in l if s.get("held") and not s["over"]), None)
        return share.pack(s) if s and len([p for p in s["route"] if not p["been"]]) <= 40 else None

    @staticmethod
    def own(trip, whole=False):
        """The team trip as a route of its own. whole: with the stops that are done."""
        return {"region": trip["region"], "stops": [{k: p[k] for k in ("x", "y", "rough", "tasks")} for p in [p for p in trip["route"] if whole or not p["been"]] or trip["route"]], "lz": trip["lz"]["name"],
                "out": trip["out"]["name"], "back": trip["back"]["name"] if trip["back"] and trip["back"]["take"] else None, "own": True, "skip": []}

    def finished(self):
        """The places where your quests are done, for teammates with the same route: "quest@x,y"."""
        out = []
        for t, s in self.open_quests().items():
            at = {}
            for g in (self.steps_of(t) if s == "active" else ()):
                if "x" in g:
                    at.setdefault(f"{t}@{g['x']:.2f},{g['y']:.2f}", []).append(self.watcher.progress.done(dict(g, task=t)))
            out += [k for k, l in at.items() if all(l)]
        return out[:60]

    def choose(self, i, region, together=False, loot=False, go=False, sized=False):
        """You picked another trip: that one stays from now on. together: one of the routes for all of you, loot: a loot run, sized: one of the length you asked for.
        go: you pressed Go, so the trip has begun and can be finished. Undo brings the old one back in one go."""
        trip = (self.plan["sized"] if sized else self.plan["loot"] if loot else self.plan["together"]["routes"] if together else self.plan["stops"])[i]
        if trip["region"] != region:                    # the plan just changed
            raise ValueError
        if loot:                                        # a new run, also where you have been before
            with self.state.lock:
                for p in trip["route"]:
                    self.state.d.setdefault("been", {}).pop(f"{p['x']:.2f},{p['y']:.2f}", None)
                self.state.d["ticks"] = [t for t in self.state.d.get("ticks", []) if not any(hypot(t["x"] - p["x"], t["y"] - p["y"]) < .8 and set(t["tasks"]) & set(p["tasks"]) for p in trip["route"])]
        if trip.get("team") or loot:                    # worked out anew all the time: the one you take stays as it is
            self.remember()
            self.state.d["shared"], self.state.d["link"], self.plan_key = self.own(trip), None, None
        elif not trip.get("shared"):
            self.remember()
            self.hold([trip])
            self.state.d["asked"] = {"add": {}, "no": {}}
            self.plan_key = None
        if go:
            self.state.d["started"] = self.state.d.get("started") or time.time()
            self.state.save()

    def offered(self, route, yes):
        """Your answer to a route a teammate sent. Only a yes puts it in place of yours, and Undo brings yours back."""
        o = next((o for o in self.team.offers.values() if o["id"] == route), None)
        if not o:
            raise ValueError
        if yes:
            with self.state.lock:
                self.remember()
                self.state.d["shared"], self.state.d["started"], self.plan_key = o["route"], time.time(), None
                self.changed(route)
                self.state.d["link"].update(n=0, by="")                 # theirs counts, not yours
        self.team.answer(route, yes)
        self.team.tell_link()
        self.plan_key = None

    def visited(self, pos, active=(), ended=()):
        """Stops that are done, so the trip moves on by itself. With steps of your own quests that is when
        all of them are finished (see progress.py), with a teammate's when their helper says so. Standing
        there only counts where you search for something: it is no progress of a quest."""
        now, been = time.time(), self.state.d.setdefault("been", {})
        for k in [k for k, t in been.items() if now - t > 4 * 3600]:
            del been[k]
        g = self.watcher.track.live()
        sure = g and not g["lost"] and g["off"] <= 40 and not g.get("flying")
        self.progress.keep(active)
        key = lambda p: f"{p['x']:.2f},{p['y']:.2f}"
        points, goals = {}, {}
        given = self.state.d.get("for_mate", [])
        only = lambda t, p: any(q["t"] == t and now - q["at"] < 12 * 3600 and hypot(q["x"] - p["x"], q["y"] - p["y"]) < .8 for q in given)      # you added it for a teammate
        for t in self.plan["stops"] if self.plan else ():
            mine = [h for u in [t, *t["then"]] for h in u["goals"] if h["kind"] == "goal" and h["task"] in active and not only(h["task"], h)]
            goals |= {(h["task"], h["text"], key(h)): h for h in mine}
            for p in t["route"]:
                points.setdefault(key(p), (p, []))[1].extend(h for h in mine if h["task"] in p["tasks"] and h.get("n") in (p.get("ns") or {}).get(h["task"], (h.get("n"),)) and hypot(h["x"] - p["x"], h["y"] - p["y"]) < .8)
        for k, (p, own) in points.items():
            if own and k in been:               # from an older version
                for h in own:
                    self.progress.how(h) or self.progress.mark(h, "left", been[k])      # only asks you
                del been[k]
        if sure:
            self.progress.walk(list(goals.values()), g, now)
        elif g and g.get("flying"):
            self.progress.visit.clear()         # flying off says nothing about a step
        done = {key(h) for h in goals.values() if self.progress.done(h)} - set(points)
        done |= {k for k, (_, own) in points.items() if own and all(self.progress.done(h) for h in own)}
        (wants, silent), told = self.wanted(), self.team.finished()
        unsaid = self.team.unsaid() | silent
        for k, (p, own) in points.items():
            theirs = [t for t in p["tasks"] if wants.get(t) == "active"]
            if not own and (on := [t for t in p["tasks"] if t in active]) and not theirs and all(self.progress.whole(t) for t in on):
                done.add(k)
            if own or any(t in active and not only(t, p) for t in p["tasks"]):
                continue
            if theirs:
                if all(f"{t}@{k}" in told for t in theirs):
                    been[k] = now
                elif not unsaid & set(theirs):          # they say it is open, not that they did not say yet
                    been.pop(k, None)
            elif p["tasks"] and all(t in ended for t in p["tasks"]):
                done.add(k)
        if sure:
            for k, (p, own) in points.items():
                if p["tasks"] and all(t in self.planner.loots for t in p["tasks"]):         # looted: you were there for a while and moved on
                    if hypot(p["x"] - g["x"], p["y"] - g["y"]) * 97.5 < 120:
                        self.dwell.setdefault(k, now)
                    elif now - self.dwell.pop(k, now) > 45:
                        been[k] = now
                    continue
                if own or not any(t in active for t in p["tasks"]):
                    continue
                if hypot(p["x"] - g["x"], p["y"] - g["y"]) * 97.5 > (60 if p["rough"] else max(20, g["off"])):
                    self.dwell.pop(k, None)
                elif now - self.dwell.setdefault(k, now) > 20:
                    been[k] = now
        # Stops you ticked off yourself: whatever kind they are, and whoever's quest it is.
        ticks = self.state.d.setdefault("ticks", [])
        ticks[:] = [t for t in ticks if now - t["at"] < 12 * 3600]
        hit = lambda p: any(hypot(p["x"] - t["x"], p["y"] - t["y"]) < .8 and set(p["tasks"]) <= set(t["tasks"]) for t in ticks)
        return set(been) | done | {k for k, (p, _) in points.items() if hit(p)}

    def stop_done(self, d):
        """Done with a whole stop, or not after all. d: x, y, tasks, and the steps that were still open there."""
        known = self.planner.g["tasks"]
        x, y, tasks = float(d["x"]), float(d["y"]), [t for t in d["tasks"][:20] if t in known]
        if not tasks:
            raise ValueError
        ticks = self.state.d.setdefault("ticks", [])
        if d["done"] is True:
            steps = [{"task": s["task"], "text": str(s["text"])[:400], "x": s.get("x"), "y": s.get("y")} for s in d["steps"][:20] if s["task"] in tasks]
            for s in steps:
                self.progress.mark(self.step(s), "you")
            ticks.append({"x": x, "y": y, "tasks": tasks, "steps": steps, "at": time.time()})
        else:
            for t in [t for t in ticks if hypot(t["x"] - x, t["y"] - y) < .8 and set(t["tasks"]) & set(tasks)]:
                ticks.remove(t)
                for s in t["steps"]:
                    self.progress.clear(self.step(s))
        self.state.save()

    def step(self, d):
        """A step as the page names it. Steps with the same words are told apart by their place."""
        h = {"task": d["task"], "text": str(d["text"])[:400]}
        if h["task"] not in self.planner.g["tasks"]:
            raise ValueError
        return next((dict(s, task=h["task"]) for s in self.steps_of(h["task"]) if s.get("twin") and s["text"] == h["text"] and [s["x"], s["y"]] == [d.get("x"), d.get("y")]), h)

    def looking(self):
        """What you are looking at right now, and whether it is worth taking."""
        look = self.watcher.finds.look
        if not look or time.time() - look["at"] > 5 or not look["take"]:
            return None
        if not self.keys or self.keys[0] != (look["name"], self.plan_key):
            st, short = self.state, {}
            with st.lock:
                tasks = {t: st.status(t) for t in {**st.d["tasks"], **st.d["fixes"]}}
            for u in (self.plan or {"shopping": []})["shopping"]:
                for p in u["parts"]:
                    short[p["id"]] = short.get(p["id"], 0) + p["need"] - p["have"]
            self.keys = (look["name"], self.plan_key), self.advice.about(look["name"], tasks, short, st.stock(), {k: v["next"] - 1 for k, v in st.d["stations"].items()})
        return self.keys[1]

    def task(self, tid, status, at, extra):
        t = dict(self.planner.g["tasks"][tid], keys=self.planner.keys_of(tid), status=status, at=at, opens=self.planner.opens.get(tid, 0))
        if extra:
            t["spots"], t["steps"] = extra["spots"] or t["spots"], extra["steps"]       # steps: the ones without a place
            t["hunts"] = [] if t["spots"] else self.planner.hunts(tid, extra)
            t["ways"] = {i["slug"]: {"loose": i["loose"], "enemies": i["enemies"]} for i in extra["items"]}
        howto = HOWTO.d.get("tasks", {}).get(tid)
        t["take"], t["find"] = bring.take(tid, self.guide["items"], (extra or {}).get("req")), bring.find(tid, t, howto, self.state.d["faction"], self.guide["items"])
        named = HOWTO.cells(tid)
        t["spots"] = [dict(s, sure=sure(s, named)) for s in t["spots"]]
        c = self.planner.centre.get(t["region"])
        if c and t["region"] != "Hideout" and not t["spots"] and not t.get("hunts"):
            t["about"] = {"x": c["x"], "y": c["y"]}         # the source gives no place: only the region is sure
        return t


class Handle:
    """Stands in for the helper, so it can start over with new data while its page stays open."""
    def __init__(self, state_path=None, watch=True):
        self.now, self.path, self.watch = Helper(state_path=state_path), state_path, watch

    def __getattr__(self, name):
        return getattr(self.now, name)

    def quiet(self):
        g = self.now.watcher.track.live()
        return not self.now.watcher.tab and not (g and g["moving"])

    def renew(self, stop, patience=1800):
        """Waits for a moment you are standing still, then takes the new data into use.
        Your place, quests and team stay."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            Helper(state_path=Path(d) / "state.json")       # does the new data work at all? If not this stops here
        until = time.time() + patience
        while not self.quiet() and time.time() < until:
            if stop.wait(3):
                return
        old = self.now
        old.watcher.stop_flag.set()
        if self.watch:
            old.watcher.join(10)
        old.team.close()
        for x in old.team.links:
            x.close()
        with old.state.lock:
            old.state.d["track"] = old.watcher.track.saved()
        old.state.save()
        new = Helper(state_path=self.path)
        new.updates = old.updates
        new.details.start()
        self.now = new
        if self.watch:
            new.watcher.start()


HOWTO = wiki.Howto()
CLOSE = {}


def close_up(x, y, align, wide=False, area=0):
    """A sharp piece of the real map around a spot, with the spot ringed.
    area: cells around it that the game marks, when the exact spot is not known."""
    import cv2
    key = (x, y, wide, area)
    if key not in CLOSE:
        if len(CLOSE) > 200:
            CLOSE.clear()
        a = align["affine"]
        px, py = (a[r][0] * x + a[r][1] * y + a[r][2] for r in (0, 1))
        ring = area * hypot(a[0][0], a[1][0])                                   # in map pixels
        h = max(120, min(int(ring * 2.5), 540))
        w, h = (440, 260) if wide else (h * 11 // 6, h)       # about 850 or 430 m across
        x0, y0 = int(min(max(px - w / 2, 0), 8192 - w)), int(min(max(py - h / 2, 0), 4096 - h))
        c, r = x0 // 1024, y0 // 1024
        def tile(i, j):
            f = ROOT / "data" / "map" / f"t{min(i, 7)}_{min(j, 3)}.jpg"
            return cv2.imread(str(f))
        big = cv2.vconcat([cv2.hconcat([tile(c, r + j), tile(c + 1, r + j)]) for j in (0, 1)])
        img = big[y0 - r * 1024:, x0 - c * 1024:][:h, :w]
        k = 3 if wide else 360 / h
        img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k >= 1 else cv2.INTER_AREA)
        at, ring = (int((px - x0) * k), int((py - y0) * k)), max(34, round(ring * k))
        if not wide:
            cv2.circle(img, at, ring, (20, 24, 18), 7, cv2.LINE_AA)
            cv2.circle(img, at, ring, (46, 171, 255), 3, cv2.LINE_AA)
        CLOSE[key] = cv2.imencode(".jpg", img, [1, 85])[1].tobytes()
    return CLOSE[key]


TRIP = ("trip", "shared", "asked", "started", "regear", "link")        # what Undo brings back


def slim(view, had=()):
    """The page's data. Your quests and routes are nearly all of it and seldom change, so a page that says which ones
    it has (two short marks) does not get the same again: less to send, to read and to clean up after."""
    parts = {k: json.dumps(view[k]) for k in ("tasks", "plan")}
    tags = [f"{zlib.crc32(t.encode()):08x}" for t in parts.values()]
    rest = json.dumps({k: v for k, v in view.items() if k not in parts} | {"tags": tags})
    new = [f'"{k}": {t}' for (k, t), tag, old in zip(parts.items(), tags, [*had, "", ""]) if tag != old]
    return (rest[:-1] + "".join(", " + n for n in new) + "}").encode()


def handler(helper, port=PORT):
    picture = (ROOT / "data" / "map" / "ui.jpg").read_bytes()
    ours = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        protocol_version, timeout = "HTTP/1.1", 60      # one line stays open: the page asks eight times a second

        def log_message(self, *a):
            pass

        def send(self, body, kind, code=200, cache="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            if code >= 400:                              # what came with it may be unread: start clean next time
                self.close_connection = True
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") not in ours:
                return self.send(b"", "text/plain", 403)
            if self.path in ("/app.png", "/favicon.ico"):
                return self.send((CODE / "gzwhelper" / "app.png").read_bytes(), "image/png", cache="max-age=86400")
            if self.path == "/favicon.ico":
                return self.send(b"", "image/x-icon", 204)
            if self.path == "/":
                return self.send((CODE / "gzwhelper" / "ui.html").read_bytes(), "text/html; charset=utf-8")
            if self.path == "/map.jpg":
                return self.send(picture, "image/jpeg", cache="max-age=86400")
            if self.path == "/state" or self.path.startswith("/state?have="):
                return self.send(slim(helper.view(), self.path.partition("?have=")[2].split(",")), "application/json")
            m = re.fullmatch(r"/lib/(three|orbit|splats|icons)\.js|/(town)\.js", self.path)
            if m:
                return self.send((CODE / "gzwhelper" / ("town.js" if m[2] else f"lib/{m[1]}.js")).read_bytes(), "text/javascript; charset=utf-8", cache="max-age=86400" if m[1] else "no-store")
            m = re.fullmatch(r"/place/([a-z0-9-]+)\.ply", self.path)
            if m and (f := ROOT / "data" / "places" / f"{m[1]}.ply").is_file():
                return self.send(f.read_bytes(), "application/octet-stream")
            m = re.fullmatch(r"/town/(\d{1,2})(\.jpg)?", self.path)
            if m and int(m[1]) < len(helper.towns.sites):
                if m[2]:
                    return self.send(helper.towns.picture(int(m[1]), helper.align, ROOT / "data" / "map"), "image/jpeg")
                return self.send(json.dumps(helper.towns.place(int(m[1]))).encode(), "application/json")
            if self.path == "/live":
                return self.send((CODE / "gzwhelper" / "live.html").read_bytes(), "text/html; charset=utf-8")
            if self.path == "/live/status":
                return self.send(json.dumps(live.read()).encode(), "application/json")
            if self.path.split("?")[0] == "/live/now.jpg" and (live.HOME / "now.jpg").is_file():
                return self.send((live.HOME / "now.jpg").read_bytes(), "image/jpeg")
            if self.path == "/me":
                return self.send(json.dumps({"me": helper.here(), "order": helper.order(), "look": helper.looking(), "team": helper.team.view(), "friends": helper.watcher.friends.view(time.time()), "contacts": helper.contact_view()}).encode(), "application/json")
            if self.path == "/layers":
                return self.send(json.dumps(helper.layers()).encode(), "application/json")
            m = re.fullmatch(r"/(close|wide)/(\d{1,3}(?:\.\d{1,2})?)_(\d{1,3}(?:\.\d{1,2})?)(?:_(\d(?:\.\d{1,2})?))?", self.path)
            if m:
                return self.send(close_up(float(m[2]), float(m[3]), helper.align, m[1] == "wide", float(m[4] or 0)), "image/jpeg", cache="max-age=86400")
            m = re.fullmatch(r"/photo/([\w-]+\.(?:png|webp|jpg))(?:\?\d)?", self.path)
            if m and (f := HOWTO.picture(m[1])):
                b = f.read_bytes()
                return self.send(b, f"image/{wiki.kind(b) or 'jpeg'}", cache="max-age=86400")
            m = re.fullmatch(r"/paper/(\d{6,16})\.jpg", self.path)
            if m and (f := helper.watcher.papers.folder / f"{m[1]}.jpg").is_file():
                return self.send(f.read_bytes(), "image/jpeg")
            m = re.fullmatch(r"/tile/(\d_\d)|/icon/([a-z0-9-]+)|/find/([a-z0-9-]+)", unquote(self.path))
            if m and m[3]:
                return self.send(json.dumps(helper.planner.where(m[3])).encode(), "application/json")
            if m:
                f = ROOT / "data" / (f"map/t{m[1]}.jpg" if m[1] else f"icons/{m[2]}.webp")
                if f.is_file():
                    return self.send(f.read_bytes(), "image/jpeg" if m[1] else "image/webp", cache="max-age=86400")
            self.send(b"", "text/plain", 404)

        def do_POST(self):
            # The extra header stops other web pages from sending changes here.
            if self.headers.get("Host") not in ours or self.headers.get("X-Helper") != "1" or self.path not in ("/fix", "/body", "/done", "/trip", "/regear", "/still", "/practice", "/scan", "/share", "/route", "/team", "/report", "/pick", "/nearby", "/update", "/change", "/undo", "/step", "/offer", "/key", "/paper", "/vote", "/contact"):
                return self.send(b"", "text/plain", 403)
            try:
                d = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 12000)))
                if self.path == "/practice":
                    helper.watcher.practice.switch(bool(d["on"]))
                    return self.send(b"{}", "application/json")
                if self.path == "/scan":
                    helper.watcher.scan.switch(bool(d["on"]))
                    return self.send(b"{}", "application/json")
                if self.path == "/share":
                    trip = helper.plan["stops"][int(d["i"])]
                    if trip["region"] != d["region"]:           # the plan just changed
                        raise ValueError
                    n = len([p for p in trip["route"] if not p["been"]]) or len(trip["route"])
                    share.copy(f"Gray Zone route: {trip['region']}, {n} stop{'s' * (n != 1)}\n{share.pack(trip)}")
                    sent = helper.send(trip)
                    return self.send(json.dumps({"sent": sent}).encode(), "application/json")
                if self.path == "/nearby":
                    for t in d["tasks"][:20]:
                        helper.answer(t, d["do"] if d["do"] in ("add", "drop") else "no")
                    return self.send(b"{}", "application/json")
                if self.path == "/update":              # close, swap the file, open again
                    if not helper.updates:
                        raise ValueError
                    up = helper.updates.upgrade
                    try:
                        helper.updates.take()
                    except Problem as e:
                        return self.send(json.dumps({"problem": str(e)}).encode(), "application/json")
                    self.send(b"{}", "application/json")
                    up.restart = True
                    import webview
                    return webview.windows[0].destroy()
                if self.path == "/change":
                    return self.send(json.dumps({"asked": helper.change(d) == "asked"}).encode(), "application/json")
                if self.path == "/contact":
                    if "key" in d:
                        if d["key"] is not None and d["key"] not in contacts.KEYS:
                            raise ValueError
                        helper.state.d["call_key"] = d["key"]
                        helper.state.save()
                    elif "clear" in d:
                        helper.contacts.clear(d["clear"] and str(d["clear"]))
                        helper.team.tell({"r": None})
                    else:
                        helper.contact()
                    return self.send(b"{}", "application/json")
                if self.path == "/vote":
                    helper.team.vote(str(d["id"]), None if d["yes"] is None else d["yes"] is True)
                    helper.settle()
                    return self.send(b"{}", "application/json")
                if self.path == "/offer":
                    helper.offered(str(d["id"]), d["yes"] is True)
                    return self.send(b"{}", "application/json")
                if self.path == "/undo":
                    helper.undo()
                    return self.send(b"{}", "application/json")
                if self.path == "/still":
                    helper.state.sure()
                    helper.state.save()
                    return self.send(b"{}", "application/json")
                if self.path == "/regear":
                    helper.regear(d)
                    return self.send(b"{}", "application/json")
                if self.path == "/paper":
                    if d.get("drop") is True:
                        helper.watcher.papers.drop(str(d["id"]))
                        helper.state.save()
                    else:
                        helper.noted(helper.watcher.papers.change(str(d["id"]), d.get("code"), d.get("quest"), int(d.get("part") or 0)))
                    return self.send(b"{}", "application/json")
                if self.path == "/key":
                    helper.state.own_key(helper.guide["key_guide"][d["key"]]["item"], d["have"] is True)
                    helper.state.save()
                    return self.send(b"{}", "application/json")
                if self.path == "/trip":
                    helper.trip_do(d["do"])
                    return self.send(b"{}", "application/json")
                if self.path == "/done":
                    helper.stop_done(d)
                    return self.send(b"{}", "application/json")
                if self.path == "/body":
                    helper.watcher.got_body()
                    return self.send(b"{}", "application/json")
                if self.path == "/step":
                    h = helper.step(d)
                    helper.progress.mark(h, "you") if d["done"] else helper.progress.clear(h)
                    return self.send(b"{}", "application/json")
                if self.path == "/pick":
                    helper.choose(int(d["i"]), d["region"], bool(d.get("together")), bool(d.get("loot")), d.get("go") is True, bool(d.get("sized")))
                    return self.send(b"{}", "application/json")
                if self.path == "/report":
                    share.copy(report(helper))
                    return self.send(b"{}", "application/json")
                if self.path == "/team":
                    team, do = helper.team, d["do"]
                    if do == "leave":
                        team.leave()
                    elif do == "gone":
                        helper.part(d["id"])
                    elif do == "color":
                        team.paint(d["color"])
                    elif do == "name":
                        team.call(d["pick"])
                    elif do == "join":
                        if not team.join(share.copied()):
                            raise ValueError
                    elif do in ("start", "copy"):
                        if do == "start" and not team.secret:
                            team.start()
                        share.copy(team.invite())
                    else:
                        raise ValueError
                    return self.send(b"{}", "application/json")
                if self.path == "/route":
                    route = share.unpack(share.copied(), helper.planner.g) if d["on"] else None
                    if d["on"] and not route:
                        raise ValueError
                    with helper.state.lock:
                        helper.state.d["shared"], helper.state.d["started"], helper.state.d["link"] = route, time.time() if route else None, None
                    helper.state.save()
                    return self.send(b"{}", "application/json")
                task, status = d["task"], d["status"]
            except (ValueError, KeyError, TypeError, IndexError, OSError):
                return self.send(b"", "text/plain", 400)
            if task not in helper.guide["tasks"] or status not in (None, "active", "done", "ignored"):
                return self.send(b"", "text/plain", 400)
            helper.state.fix_task(task, status)
            helper.state.save()
            self.send(b"{}", "application/json")

    return H


def second_screen(webview):
    screens = webview.screens
    return next((s for s in screens if (s.x, s.y) != (0, 0)), screens[0])


WELCOME = """<!doctype html><meta charset="utf8"><style>body{margin:0;height:100vh;display:grid;place-content:center;justify-items:center;gap:10px;
background:#12160f;color:#eef0e8;font:16px "Segoe UI",sans-serif;text-align:center}h1{margin:0;font:600 34px Bahnschrift,"Segoe UI"}p{margin:0;color:#b9c0b0;max-width:52ch}
#now{color:#ffab2e;font-weight:600;min-height:1.5em;margin-top:14px}#now.bad{color:#ff8468}</style><h1>Gray Zone helper</h1><p id="what">Starting</p><p id="now"></p>"""


def report(helper):
    """What to send along when something does not work. No names, tasks or places."""
    import platform
    w, f = helper.watcher, capture.find_game_window()
    return "\n".join(["Gray Zone helper report", f"version: {VERSION}, {'exe' if FROZEN else 'source'}", f"windows: {platform.version()}",
        f"game window: {'found' if f else 'not found'}", f"picture: {w.seen or 'none'}", f"fit: {dict(w.fit.known) or 'not yet'}",
        f"now: {w.note} | menu: {w.tab}", f"read: { {k: f'{time.time() - v:.0f} s ago' for k, v in w.reads.items()} or 'nothing yet'}", f"problem: {w.error or 'none'}"])


def check():
    """Proves the parts that only show up while playing."""
    out = []
    def reads():
        import cv2
        import numpy as np
        from .ocr import Ocr
        img = np.zeros((90, 420, 3), np.uint8)
        cv2.putText(img, "Diamond Ring", (15, 58), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 255), 3)
        got = " ".join(t for t, _, _ in Ocr()(img))
        assert got.replace(" ", "") == "DiamondRing", got
        return got
    def capture():
        import windows_capture
        from . import capture
        return f"{windows_capture.WindowsCapture.__name__} and {capture.GameCapture.__name__} load"
    def guide():
        from py_mini_racer import MiniRacer
        return MiniRacer().eval("6*7")
    def team():
        from .team import RELAYS, Relay
        for host, port in RELAYS:
            got = []
            r = Relay(host, port, f"gz/check{time.time_ns()}", got.append)
            for _ in range(20):
                time.sleep(.5)
                r.send(b"hello")
                if got:
                    break
            r.close()
            if got:
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM
                AESGCM(b"k" * 32).encrypt(b"n" * 12, b"hello", None)
                return f"a message came back through {host}"
        raise OSError("no relay answered")
    for name, test in (("team link", team), ("text reading", reads), ("screen capture", capture), ("guide reader", guide)):
        try:
            out.append(f"{name}: ok, {test()}")
        except Exception as e:
            out.append(f"{name}: FAILED, {type(e).__name__}: {e}")
    (ROOT / "data").mkdir(parents=True, exist_ok=True)
    (ROOT / "data" / "check.txt").write_text("\n".join(out), "utf8")


def busy(port):
    import socket
    with socket.socket() as s:
        s.settimeout(.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def helper_contact(helper):
    return lambda: helper.contact()             # asked each time: the helper behind it may have started over


def open_up(args):
    """The helper itself: its page, its watcher and the pictures still missing."""
    helper = Handle(args.state, not args.no_watch)
    ThreadingHTTPServer.request_queue_size = 64      # the page asks for dozens of pictures at once; five made some fail
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(helper, args.port))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    helper.details.start()
    threading.Thread(target=Upgrade(VERSION).opened, daemon=True).start()
    if not args.no_watch:
        helper.watcher.start()
        contacts.Key(lambda: helper.state.d.get("call_key") if helper.here() else None, helper_contact(helper)).start()
        helper.now.updates = Updates(helper, VERSION)
        helper.updates.start()
    threading.Thread(target=HOWTO.run, args=(helper,), daemon=True).start()
    if not (ROOT / "data" / "pictures.done").exists():
        def rest():
            try:
                build_data.pictures(helper.guide)
            except Exception as e:          # the next start tries again
                print("pictures:", e)
        threading.Thread(target=rest, daemon=True).start()
    return helper


def first_start(window, args, opened):
    """Runs beside the window: gets the data if it is not there yet, then shows the helper."""
    def put(where, text, bad=False):
        window.evaluate_js(f"document.getElementById({where!r}).textContent={json.dumps(text)};document.getElementById('now').className={'bad' if bad else ''!r}")
    try:
        if not build_data.ready():
            put("what", "First start: getting the map and quest data. This takes about a minute and only happens once.")
            build_data.refresh(say=lambda t: put("now", t))
        opened.append(open_up(args))
        window.load_url(f"http://127.0.0.1:{args.port}/")
    except Exception as e:
        put("what", "That did not work. Check your internet connection, then close this window and open the helper again.")
        put("now", f"{type(e).__name__}: {e}"[:300], True)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--no-window", action="store_true", help="page only, no window")
    a.add_argument("--port", type=int, default=PORT)
    a.add_argument("--state", type=Path, help="use another progress file (for testing)")
    a.add_argument("--no-watch", action="store_true", help="do not look at the game (for checking the page)")
    a.add_argument("--check", action="store_true", help="try the text reading and screen capture, write the result to data/check.txt")
    a.add_argument("--hello", action="store_true", help="only show that this program starts here")
    args = a.parse_args()
    if args.hello:
        return
    if args.check:
        return check()
    # Below-normal priority: the game always goes first.
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(ctypes.windll.kernel32.GetCurrentProcess()), 0x4000)
    after()
    if not busy(args.port) and Upgrade(VERSION).install():      # fetched last time: swap the file and open that one
        return
    if args.no_window:
        if not build_data.ready():
            build_data.refresh(say=print)
        helper = open_up(args)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    else:
        # The game needs the graphics card for itself: the processor draws this window.
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--disable-gpu"
        import webview
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GrayZoneHelper")      # its own taskbar button, not Python's
        if busy(args.port):
            if FROZEN:
                ctypes.windll.user32.MessageBoxW(None, "The Gray Zone helper is already open.", "Gray Zone helper", 0x40)
            raise SystemExit("The helper is already running.")
        opened = []
        window = webview.create_window("Gray Zone helper", html=WELCOME, screen=second_screen(webview), width=1500, height=950, background_color="#12160f")
        webview.start(first_start, (window, args, opened), icon=str(CODE / "gzwhelper" / "app.ico"))
        if not opened:
            return
        helper = opened[0]
    if helper.updates:
        helper.updates.stop_flag.set()
    helper.team.close()
    helper.watcher.stop_flag.set()
    if not args.no_watch:
        helper.watcher.join(5)
        helper.state.save()
    if helper.updates and helper.updates.upgrade.restart:
        up = helper.updates.upgrade
        up.install() or up.start()


if __name__ == "__main__":
    main()
