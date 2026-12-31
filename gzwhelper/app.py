"""Starts the watcher, a page only this PC can open, and the helper window."""
import argparse
import ctypes
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import hypot
from pathlib import Path
from urllib.parse import unquote

from . import build_data, capture, learn, live, share
from .corrections import correct
from .readers import is_outpost
from .team import Team
from .loot import Advice
from .match import ItemMatcher, TaskMatcher
from .paths import CODE, FROZEN, HOME as ROOT
from .planner import Planner, shortest
from .pvp import REPORTED
from .quests import Details
from .state import State
from .towns import Towns
from .updates import Updates
from .upgrade import Upgrade, after
from .watcher import Watcher

PORT = 8791
SHOW_3D = False         # buildings from walks and the Scan button, put aside for now


VERSION = "1.10"


class Helper:
    def __init__(self, root=ROOT, state_path=None):
        self.guide = correct(json.loads((root / "data" / "guide.json").read_text("utf8")))
        self.align = json.loads((root / "data" / "map" / "align.json").read_text("utf8"))
        self.state = State(state_path or root / "data" / "state.json")
        self.planner = Planner(self.guide)
        self.plan_key = self.plan = None
        self.before = []                # routes to go back to with Undo
        self.near = []                  # quests close to your trip it may ask about
        self.towns = Towns(self.guide, root / "data")
        self.details = Details(self.guide, root / "data" / "quests")
        self.dwell, self.keys = {}, None
        self.watcher = Watcher(self.guide, self.state, TaskMatcher(self.guide["tasks"]), ItemMatcher(self.guide["items"]), root)
        self.advice = Advice(self.guide, self.watcher.finds.p)
        with self.state.lock:
            posts = self.state.d["outposts"]
            for name in list(posts):
                if not is_outpost(name, self.watcher.not_outposts):     # read by an older version that took other names for outposts
                    del posts[name]
                elif "v" not in posts[name]:                # it also put them about 20 m too far north; the next look makes it exact
                    posts[name] |= {"v": 2, "y": round(posts[name]["y"] - .2, 2)}
            self.state.one_name()
        self.updates = None
        self.team = Team(self.state, self.guide, self.watcher.track.live, quests=self.open_quests, zones=self.open_zones)
        self.watcher.squad, self.team.told = self.team.marks, self.told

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
        return {k: g[k] for k in ("lz", "regions", "top_loot", "hotspots", "doors", "key_guide", "photos")} | {"align": self.align, "pvp": REPORTED, "show3d": SHOW_3D,
            "sites": [dict(s, ready=s["ready"] and SHOW_3D) for s in self.towns.list() if SHOW_3D or not s["model"]]}

    def view(self):
        st, g = self.state, self.guide
        with st.lock:
            tasks = {t: st.status(t) for t in {**st.d["tasks"], **st.d["fixes"]}}
            seen = {t: v["at"] for t, v in st.d["tasks"].items()}
            pos, fixes, faction = st.d["position"], dict(st.d["fixes"]), st.d["faction"]
        have = st.stock()
        with st.lock:
            self.planner.learn(st.d["places"], self.team.unlocked()[0])
            goals, outposts = dict(st.d["goals"]), {k: dict(v) for k, v in st.d["outposts"].items()}
            built = {k: v["next"] - 1 for k, v in st.d["stations"].items()}
            fights = [dict(f) for f in st.d["fights"]]
            theirs = st.d.get("shared")
        extra = {t for p in theirs["stops"] for t in p["tasks"]} if theirs else set()
        used = set(tasks) & set(g["tasks"])
        wants = self.team.wants()
        mates = {t for t, s in wants.items() if s == "active" and t in g["tasks"] and tasks.get(t) != "active"}
        live = [t for t in used | extra | mates if t in extra | mates or tasks[t] in ("active", "available", "seen")]
        self.details.want(live)
        details = {t: d for t in live if (d := self.details.load(t))}
        been = self.visited(pos)
        now = [f for f in fights if time.time() - f["last"] < 600]
        ask = self.asking()
        guests = {t: k for t, k in ask["add"].items() if tasks.get(t) != "active" and (t in mates if k == "mate" else tasks.get(t) == "available")}
        key = json.dumps([tasks, pos and [round(pos["x"]), round(pos["y"])], have, sorted(details), goals, built, len(now), outposts,
                          [z["state"] for z in self.planner.lz], sorted(been), theirs, sorted(wants.items()), ask, [n for n, o in outposts.items() if (o["until"] or 0) > time.time()]], sort_keys=True)
        if key != self.plan_key:            # planning only when something changed keeps the processor free
            self.plan_key, self.plan = key, self.planner.plan(tasks | {t: "active" for t in guests}, pos, have, details, goals, built, now, outposts, been, time.time(), keep=self.held(), guests=guests)
            self.hold(self.plan["stops"])
            for u in (u for s in self.plan["stops"] for u in [s, *s["then"]]):          # whose is whose
                for t in [t for t in u["tasks"] if t in guests]:
                    u["tasks"].remove(t)
                    u["pick_up" if guests[t] == "free" else "theirs"] = [*u.get("pick_up" if guests[t] == "free" else "theirs", []), t]
            trip = next((s for s in self.plan["stops"] if not s["over"]), None)
            options = {t: "free" for t, s in tasks.items() if s == "available"} | {t: "mate" for t in mates} | {t: "own" for t, s in tasks.items() if s == "active"}
            self.near = self.planner.nearby(trip, options, pos, details, been | {f"{s['x']:.2f},{s['y']:.2f}" for s in self.state.d["trip"].get("skip", ())}, ask["no"]) if trip else []
            both = wants and self.planner.team({t: tasks[t] for t in tasks if t in g["tasks"]}, wants, pos, have, details, goals, built, now, outposts, been, time.time())
            if both:
                self.plan["stops"].insert(0, both)
            if theirs:
                trip = self.planner.shared(theirs, tasks, pos, details, outposts, been, now)
                key = self.plan["stops"]
                key.insert(len(key) if trip["over"] else 0, trip)
        plan = self.plan
        used |= {t for r in (st.d.get("trip"), theirs) for s in (r or {}).get("skip", ()) for t in s["tasks"]} | {q["task"] for q in self.near} | extra | {t for s in plan["stops"] for u in [s, *s["then"]] for t in u.get("theirs") or ()}
        items = {i for t in used for i in g["tasks"][t]["items"]} | set(have)
        items |= {p["id"] for u in plan["shopping"] for p in u["parts"]}
        w = self.watcher
        return {
            "unsure": st.d.get("jumped", 0) > st.d.get("tasks_read", 0) > 0, "updates": self.updates and self.updates.view(), "version": VERSION, "losses": st.losses(), "team": self.team.view(), "now": time.time(), "note": w.note, "error": w.error, "tab": w.tab, "reads": w.reads,
            "position": pos, "guess": w.track.guess(), "checks": w.track.d["checks"][-5:], "learned": {"walks": len(w.track.d["legs"]), "on": bool(w.track.d["model"]), "score": w.track.d["score"], "need": learn.ENOUGH}, "practice": w.practice.view(), "scan": w.scan.view(), "faction": faction, "locker_at": st.locker_seen(), "have": have, "fixes": fixes, "fights": fights, "outposts": outposts,
            "tasks": {t: dict(self.task(t, tasks.get(t, "theirs"), seen.get(t), details.get(t)), progress=goals.get(t) or []) for t in used},
            "items": {i: g["items"][i]["name"] for i in items if i in g["items"]},
            "keys": {k: g["keys"][k] for s in plan["stops"] for k in s["keys"]},
            "lz_team": self.team.unlocked(), "undo": len(self.before), "skipped": {k: [{x: s[x] for x in ("x", "y", "tasks")} for s in (st.d.get(n) or {}).get("skip", [])] for k, n in (("held", "trip"), ("shared", "shared"))}, "nearby": [{k: v for k, v in q.items() if k != "goals"} for q in self.near], "plan": plan, "finds": {"spots": w.finds.spots(), "recent": w.finds.recent(), "count": len(st.d["finds"]), "prices": w.finds.p.updated}, "lz": {z["name"]: z["state"] for z in self.planner.lz},
            "guide": {k: g[k] for k in ("built", "game_version", "checked", "source", "loot_date")},
        }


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

    def told(self, x, y):
        """A teammate's map shows you here. Only news if yours was not looked at just now."""
        t, now = self.watcher.track, time.time()
        g = t.live()
        if g and (g.get("flying") or not g["lost"] and (now - g["since"] < 10 or g["off"] < 20)):
            return
        t.hint(x, y, now, 15)

    def remember(self):
        """So Undo can bring back the route as it is now."""
        d = self.state.d
        self.before = self.before[-19:] + [json.dumps({k: d.get(k) for k in ("trip", "shared", "asked")})]

    def undo(self):
        with self.state.lock:
            self.state.d.update(json.loads(self.before.pop()))
        self.plan_key = None

    def change(self, d):
        """You change the route yourself. d: kind (held, shared or team: which trip) and do:
        order (stops, as [x, y] in your order), best, skip or back (x, y), lz or out (name), add (task)."""
        st, do, zones = self.state, d["do"], {z["name"]: z for z in self.planner.lz}
        at = lambda p: (float(p[0]), float(p[1]))
        same = lambda s, p: hypot(s["x"] - p[0], s["y"] - p[1]) < .8
        with st.lock:
            trip = next((t for t in self.plan["stops"] if (t.get(d["kind"]) if d["kind"] != "held" else not t.get("team") and not t.get("shared") and not t["over"])), None)
            if not trip:
                raise ValueError
            left = [p for p in trip["route"] if not p["been"]] or trip["route"]
            old = json.dumps({k: st.d.get(k) for k in ("trip", "shared", "asked")})
            if d["kind"] == "held":
                r = dict(st.d["trip"], skip=list(st.d["trip"].get("skip", [])))
            elif d["kind"] == "team":           # from here on it is a route of its own
                r = {"region": trip["region"], "stops": [{k: p[k] for k in ("x", "y", "rough", "tasks")} for p in left], "lz": trip["lz"]["name"], "out": trip["out"]["name"],
                     "back": trip["back"]["name"] if trip["back"] and trip["back"]["take"] else None, "own": True, "skip": []}
            else:
                r = dict(st.d["shared"], stops=list(st.d["shared"]["stops"]), skip=list(st.d["shared"].get("skip", [])))
            mine = d["kind"] == "held"
            if do == "order":
                want = [at(p) for p in d["stops"]]
                rank = lambda s: next((i for i, p in enumerate(want) if same(s, p)), len(want))
                if mine:
                    r.update(order=[[p["x"], p["y"]] for p in sorted(trip["route"], key=rank)], mine=True)
                else:
                    r["stops"].sort(key=rank)
            elif do == "best":
                if mine:
                    r.update(order=[], mine=False)
                else:
                    r["stops"] = shortest(zones[r["lz"]], r["stops"], [zones[r["out"]]])[0]
            elif do == "skip":
                p = at((d["x"], d["y"]))
                gone = [s for s in left if same(s, p)]
                if not gone or len(gone) == len(left):          # an empty route is no route
                    raise ValueError
                goals = [g for s in [trip, *trip["then"]] for g in s["goals"] if same(g, p)]
                r["skip"] += [{k: s[k] for k in ("x", "y", "rough", "tasks")} | {"goals": goals, "i": left.index(s)} for s in gone]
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
            self.before = self.before[-19:] + [old]
            st.d["trip" if mine else "shared"] = r
            self.plan_key = None
        st.save()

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
        goals = self.planner.places(tid, left, {tid: d} if (d := self.details.load(tid)) else {}, self.state.d["position"])
        if not goals:
            raise ValueError
        near = lambda s, g: hypot(s["x"] - g["x"], s["y"] - g["y"])
        r["skip"] = [s for s in r["skip"] if not any(near(s, g) < .8 for g in goals)]
        if not mine:
            for g in goals:
                s = next((s for s in r["stops"] if near(s, g) < .8), None)
                if s:
                    s["tasks"] = [*dict.fromkeys([*s["tasks"], tid])]
                else:
                    new = {"x": g["x"], "y": g["y"], "rough": not g.get("exact", True) and g["kind"] != "hunt", "tasks": [tid]}
                    way = [trip["lz"], *r["stops"], trip["out"]]        # in where it costs the least walking
                    i = min(range(1, len(way)), key=lambda i: near(way[i - 1], g) + near(g, way[i]) - near(way[i - 1], way[i]))
                    r["stops"].insert(i - 1, new)
            return
        self.put(r, goals)
        a["no"].pop(tid, None)
        if status != "active":
            if status != "available" and self.team.wants().get(tid) != "active":
                raise ValueError
            a["add"][tid] = "free" if status == "available" else "mate"

    def held(self):
        """The trip you are on, unless you have not touched it for hours."""
        h = self.state.d.get("trip")
        return dict(h, no=list(self.asking()["no"])) if h and time.time() - h["at"] < 4 * 3600 else None

    def hold(self, stops):
        first = next((s for s in stops if not s["over"]), None)
        old = self.state.d.get("trip") or {}
        yours = {k: old[k] for k in ("mine", "skip", "out", "lz_mine") if first and first.get("held") and k in old}       # what you changed yourself stays
        self.state.d["trip"] = first and self.planner.hold(first) | yours | {"at": time.time()}

    def choose(self, i, region):
        """You picked another trip: that one stays from now on."""
        trip = self.plan["stops"][i]
        if trip["region"] != region:                    # the plan just changed
            raise ValueError
        if not trip.get("team") and not trip.get("shared"):
            self.remember()
            self.hold([trip])
            self.state.d["asked"] = {"add": {}, "no": {}}
            self.plan_key = None

    def visited(self, pos):
        """Stops you have stood at for a while lately, so the trip moves on by itself."""
        now, been = time.time(), self.state.d.setdefault("been", {})
        for k in [k for k, t in been.items() if now - t > 4 * 3600]:
            del been[k]
        g = self.watcher.track.live()
        if self.plan and g and not g["lost"] and g["off"] <= 40:
            for p in (p for t in self.plan["stops"] for p in t["route"]):
                k = f"{p['x']:.2f},{p['y']:.2f}"
                if hypot(p["x"] - g["x"], p["y"] - g["y"]) * 97.5 > (60 if p["rough"] else max(20, g["off"])):
                    self.dwell.pop(k, None)
                elif now - self.dwell.setdefault(k, now) > 20:
                    been[k] = now
        return set(been)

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
            self.keys = (look["name"], self.plan_key), self.advice.about(look["name"], tasks, short, st.stock())
        return self.keys[1]

    def task(self, tid, status, at, extra):
        t = dict(self.guide["tasks"][tid], keys=self.planner.task_keys.get(tid, []), status=status, at=at, opens=self.planner.opens.get(tid, 0))
        if extra:
            t["spots"], t["steps"] = extra["spots"] or t["spots"], extra["steps"]       # steps: the ones without a place
            t["hunts"] = [] if t["spots"] else self.planner.hunts(tid, extra)
            t["ways"] = {i["slug"]: {"loose": i["loose"], "enemies": i["enemies"]} for i in extra["items"]}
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


def handler(helper, port=PORT):
    ui = (CODE / "gzwhelper" / "ui.html").read_bytes()
    picture = (ROOT / "data" / "map" / "ui.jpg").read_bytes()
    ours = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, body, kind, code=200, cache="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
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
                return self.send(ui, "text/html; charset=utf-8")
            if self.path == "/map.jpg":
                return self.send(picture, "image/jpeg", cache="max-age=86400")
            if self.path == "/state":
                return self.send(json.dumps(helper.view()).encode(), "application/json")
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
                return self.send(json.dumps({"me": helper.watcher.track.live(), "look": helper.looking(), "team": helper.team.view()}).encode(), "application/json")
            if self.path == "/layers":
                return self.send(json.dumps(helper.layers()).encode(), "application/json")
            m = re.fullmatch(r"/(close|wide)/(\d{1,3}(?:\.\d{1,2})?)_(\d{1,3}(?:\.\d{1,2})?)(?:_(\d(?:\.\d{1,2})?))?", self.path)
            if m:
                return self.send(close_up(float(m[2]), float(m[3]), helper.align, m[1] == "wide", float(m[4] or 0)), "image/jpeg", cache="max-age=86400")
            m = re.fullmatch(r"/photo/([\w-]+\.(?:png|webp|jpg))", self.path)
            if m and (f := ROOT / "data" / "photos" / m[1]).is_file():
                kind = {"png": "png", "webp": "webp", "jpg": "jpeg"}[f.suffix[1:]]
                return self.send(f.read_bytes(), f"image/{kind}", cache="max-age=86400")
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
            if self.headers.get("Host") not in ours or self.headers.get("X-Helper") != "1" or self.path not in ("/fix", "/practice", "/scan", "/share", "/route", "/team", "/report", "/pick", "/nearby", "/update", "/change", "/undo"):
                return self.send(b"", "text/plain", 403)
            try:
                d = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 2000)))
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
                    sent = helper.team.send_route(share.pack(trip)) if helper.team.secret else False
                    return self.send(json.dumps({"sent": sent}).encode(), "application/json")
                if self.path == "/nearby":
                    for t in d["tasks"][:20]:
                        helper.answer(t, d["do"] if d["do"] in ("add", "drop") else "no")
                    return self.send(b"{}", "application/json")
                if self.path == "/update":              # close, swap the file, open again
                    up = helper.updates and helper.updates.upgrade
                    if not up or not up.ready():
                        raise ValueError
                    self.send(b"{}", "application/json")
                    up.restart = True
                    import webview
                    return webview.windows[0].destroy()
                if self.path == "/change":
                    helper.change(d)
                    return self.send(b"{}", "application/json")
                if self.path == "/undo":
                    helper.undo()
                    return self.send(b"{}", "application/json")
                if self.path == "/pick":
                    helper.choose(int(d["i"]), d["region"])
                    return self.send(b"{}", "application/json")
                if self.path == "/report":
                    share.copy(report(helper))
                    return self.send(b"{}", "application/json")
                if self.path == "/team":
                    team, do = helper.team, d["do"]
                    if do == "leave":
                        team.leave()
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
                    route = share.unpack(share.copied(), helper.guide) if d["on"] else None
                    if d["on"] and not route:
                        raise ValueError
                    with helper.state.lock:
                        helper.state.d["shared"] = route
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
        helper.now.updates = Updates(helper, VERSION)
        helper.updates.start()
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
