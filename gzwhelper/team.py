"""See your teammates live, also from another network.

Both computers call out to free public message relays, so no router needs
changing. The invite code holds a random secret. It makes the key every message
is locked with and the name of the channel, so a relay only ever passes on
scrambled bytes. Nothing is sent unless you start or join a team, and then only
your name in the game, your place on the map, the names of your open quests and unlocked landing zones, and the routes you share."""
import base64
import hashlib
import json
import re
import secrets
import threading
import time
import uuid
from math import cos, hypot, radians, sin

from .contacts import Contacts
from . import share
from .friends import who as match_marks
from .joint import Squad
from .readers import NAME

INVITE = re.compile(r"GZWT1\.([A-Za-z0-9_-]{22})(?![A-Za-z0-9_-])")
RELAYS = [("broker.emqx.io", 8084), ("test.mosquitto.org", 8081)]
TICK = .2                       # seconds between two looks at where you are
# The colors to choose from for your dot and your stops. Not red, yellow or amber: those are enemies, landing zones and the next step.
COLORS = ("green", "blue", "purple", "pink", "teal", "orange", "lime")
CLOSED, SILENT = 120, 600        # seconds until someone who closed the helper, or went silent, is not playing with you any more
GONE = 90                       # seconds without a word before a teammate leaves the map
ASKED = 180                     # seconds a question to the team stays open


class Relay:
    """One public relay. It reconnects by itself."""
    def __init__(self, host, port, topic, got):
        import certifi
        import paho.mqtt.client as mqtt
        self.topic, self.up = topic, False
        c = self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport="websockets")
        c.ws_set_options(path="/mqtt")
        c.tls_set(ca_certs=certifi.where())
        c.reconnect_delay_set(2, 60)

        def on(client, _, flags, code, props):
            if not code.is_failure:
                client.subscribe(topic)

        def joined(client, _, mid, codes, props):       # some relays connect but never let you listen
            self.up = not any(x.is_failure for x in codes)

        def off(*_):
            self.up = False
        c.on_connect, c.on_disconnect, c.on_subscribe = on, off, joined
        c.on_message = lambda client, _, m: got(m.payload)
        c.connect_async(host, port, keepalive=30)
        c.loop_start()

    def send(self, raw):
        if self.up:
            return self.c.publish(self.topic, raw)

    def close(self):
        self.up = False
        self.c.disconnect()
        self.c.loop_stop()


def number(v, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise ValueError
    return v


class Team:
    def __init__(self, state, guide, place, relays=RELAYS, link=Relay, quests=lambda: {}, zones=lambda: [], order=lambda: None, done=lambda: [], trip=lambda: None):
        self.done, self.trip = done, trip
        self.quests, self.zones, self.order, self.told = quests, zones, order, lambda x, y: None
        self.moved = lambda who, n, by, route, done: None       # a teammate changed the route you are on together
        self.state, self.guide, self.place, self.relays, self.link = state, guide, place, relays, link
        self.lock, self.links, self.mates, self.route, self.last = threading.RLock(), [], {}, None, 0
        self.again = None               # changes when you send the same route once more
        self.secret, self.me, self.path, self.v = None, "", [], (0, 0)
        self.sent = {}
        self.byes, self.up_since = {}, None       # who said goodbye: {teammate: (when, left for good)}, and since when you can hear them
        self.asks, self.votes, self.verdict = [], {}, None       # what you asked to add to the route you share, what you said to theirs, how your last one ended
        self.settle = lambda: None
        self.calls, self.called_out = lambda: [], {}            # contact calls: yours to tell, and theirs
        self.squad, self.news, self.adopt, self.out, self.last_look, self.told_news = Squad(), lambda: [], lambda z, C, now: None, [], [], 0
        self.offers = {}                # {teammate: a route they sent that you have not answered}. Yours never changes by itself.
        old = state.d.get("team")
        if isinstance(old, str) and INVITE.fullmatch("GZWT1." + old):
            self._open(old)

    # ---- starting and leaving
    def _open(self, secret):
        with self.lock:
            self._shut()
            self.secret, raw = secret, secret.encode()
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            self.box = AESGCM(hashlib.sha256(b"gzw key " + raw).digest())
            self.topic = "gz/" + hashlib.sha256(b"gzw channel " + raw).hexdigest()[:32]
            # the same after a restart, different on every computer, and says nothing about it
            self.me = hashlib.sha256(raw + str((uuid.getnode(), str(self.state.path))).encode()).hexdigest()[:12]
            self.links = [self.link(h, p, self.topic, self.receive) for h, p in self.relays]
            self.stop = threading.Event()
            threading.Thread(target=self._talk, args=(self.stop,), daemon=True).start()

    def _shut(self):
        if self.secret:
            self.stop.set()
            self.tell({"bye": 2})                  # left the team. 1 is only a closed helper, which may be back in a moment
            links, self.links = self.links, []
            threading.Thread(target=lambda: (time.sleep(.5), [x.close() for x in links]), daemon=True).start()
        self.secret, self.mates, self.route, self.offers = None, {}, None, {}
        self.called_out, self.byes, self.up_since = {}, {}, None
        self.squad.clear()
        self.out, self.last_look = [], []

    def _keep(self, secret):
        with self.state.lock:
            self.state.d["team"] = secret
        self.state.save()

    def start(self):
        secret = base64.urlsafe_b64encode(secrets.token_bytes(16)).decode().rstrip("=")
        self._open(secret)
        self._keep(secret)

    def join(self, text):
        m = INVITE.search(text or "")
        if not m:
            return False
        if m[1] != self.secret:
            self._open(m[1])
            self._keep(m[1])
        return True

    def leave(self):
        with self.lock:
            self._shut()
        self.state.d["link"] = None             # your route is only yours again
        self._keep(None)

    def close(self):
        """The helper is closing: teammates see it at once."""
        if self.secret:
            self.stop.set()
            self.tell({"bye": 1})
            time.sleep(.3)

    def invite(self):
        return f"Join my team in Gray Zone helper: copy this whole message, then press Team, Join.\nGZWT1.{self.secret}"

    # ---- talking
    def _talk(self, stop):
        """Five times a second while you move or turn, every five seconds otherwise."""
        before, full, told, told_at, asked = None, 0, None, 0, 0
        while not stop.wait(TICK):
            try:
                g = self.place()
                self.together(g, time.time())
                speed = self.speed(g, time.time())
                now = (g["x"], g["y"], g["heading"] and round(g["heading"] / 3), g["lost"], g["since"], speed) if g else None
                if time.time() - full >= 5:             # the shared route only goes along now and then
                    before, full = now, time.time()
                    self.tell()
                    self.tell_link()                    # again and again, so a lost message or a restart never leaves you on two routes
                elif now != before or any(o[1] for o in self.out):
                    before = now
                    self.tell({"r": None})
                # Your open quests, for one trip that suits you both: when they change, when someone joins, and now and then.
                if time.time() - asked >= 1:            # these change now and then, not five times a second
                    self.settle()
                    asked, q, lz, did, trip = time.time(), self.quests(), self.zones(), self.done(), self.trip()
                here, o = {i for i, m in list(self.mates.items()) if m["at"]}, self.order()
                fly = o and (o[0], o[1], round(o[2] / 4))
                if here and (q, lz, here, fly, did, trip) != told or time.time() - told_at > 30:
                    told, told_at = (q, lz, here, fly, did, trip), time.time()
                    self.tell({"r": None, "a": self.answers(), "d": did, "t": trip, "z": lz, "f": o and [o[0], o[1], round(o[2] - time.time())], "q": [[t for t, s in q.items() if s == k][:60] for k in ("active", "available")]})
            except Exception as e:          # never take the helper down with it
                print("team:", e)

    def color(self):
        """The color you picked for yourself, or None."""
        c = self.state.d.get("color")
        return c if c in COLORS else None

    def name(self):
        """What your team calls you: your account's name in the game, your operator's, or what you typed. None: not seen yet."""
        d = self.state.d
        pick, names = d.get("called"), d.get("names") or {}
        return pick["own"] if isinstance(pick, dict) else names.get(pick or "account")

    def call(self, pick):
        """You choose what your team calls you: "account", "operator" or {"own": a name}."""
        if isinstance(pick, dict):
            pick = {"own": " ".join(str(pick["own"]).split())}
            if not NAME.fullmatch(pick["own"]):
                raise ValueError
        elif pick not in ("account", "operator"):
            raise ValueError
        with self.state.lock:
            self.state.d["called"] = pick
        self.state.save()
        self.tell()

    def paint(self, color):
        """You pick a color: your team sees you in it right away. None: back to the usual ones."""
        if color is not None and color not in COLORS:
            raise ValueError
        with self.state.lock:
            self.state.d["color"] = color
        self.state.save()
        self.tell({"r": None})

    def speed(self, g, now):
        """How fast you go, in cells a second east and north, so your dot keeps moving on their map between two messages."""
        if not g or self.path and self.path[-1][3] != g["since"]:       # your map just gave the true spot: that jump is no speed
            self.path = []
        if g:
            a, b = g.get("nudged", (0, 0))          # put right by the compass: no speed either
            x1, y1 = g["x"] - a, g["y"] - b
            self.path = [p for p in self.path if now - p[0] < .9] + [(now, x1, y1, g["since"])]
        self.v = (0, 0)
        if g and g.get("moving", 1) and not g["lost"]:
            t, x, y, _ = self.path[0]
            if now - t > .3:
                self.v = round((x1 - x) / (now - t), 4), round((y1 - y) / (now - t), 4)
        return self.v

    # ---- where all of you are, worked out together
    def joint(self, now=None):
        """Only when everyone in your team has a helper that tells how they walk. Otherwise each place is worked out by itself."""
        here = [m for m in self.mates.values() if (now or time.time()) - m["at"] < GONE]
        return bool(self.secret and here) and all(m.get("o", 0) != 0 for m in here)

    def together(self, g, now):
        """Your own part: how you walked, and what showed where you are. Then back: what your squad knows about you."""
        with self.lock:
            fresh = self.news()
            if not self.secret:
                return
            self.squad.moved(self.me, g and g.get("odo"), g)
            for i in [i for i in self.squad.ids if i != self.me and (i not in self.mates or now - self.mates[i]["at"] > GONE)]:
                self.squad.drop(i)
            for k in fresh:
                self._event(self.me, k, now)
                self._send(k)
            part = self.squad.part(self.me) if self.joint(now) and self.me in self.squad.ids else None
        if part:
            self.adopt(*part, now)

    def _send(self, k):
        self.told_news = max(self.told_news + 1, time.time_ns() // 1_000_000)
        self.out = self.out[-11:] + [[[self.told_news, *k], 3]]           # three times: a message may get lost

    def _event(self, i, k, now):
        kind, walk, east, north, *what = k
        s = self.squad
        free = [j for j in [self.me, *(j for j, m in self.mates.items() if now - m["at"] < GONE)] if j != i and j not in s.ids]
        if kind == "m":
            return s.marks(i, what[0], free)
        if i not in s.ids or s.odo[i][0] != walk:
            return {}
        if kind == "f":
            s.fix(i, *what, (east, north))
        elif kind == "k":
            s.pin(i, *what, (east, north))
        elif kind == "s":
            return s.looks(i, what[0], now, free, *what[1:3])
        return {}

    def _check(self, k):
        """One piece of news from a teammate, every number in it checked."""
        n, kind, walk, east, north, *what = k
        at = [number(n, 0, 1e14), kind, number(walk, 0, 1e9), number(east, -1e6, 1e6), number(north, -1e6, 1e6)]
        if kind == "f":
            x, y, off = what
            return [*at, number(x, 80, 270), number(y, 80, 200), number(off, 0, 1e5)]
        if kind == "k":
            x, y, metres, way, sure, loose = what
            return [*at, number(x, 80, 270), number(y, 80, 200), number(metres, 0, 3e4), None if way is None else number(way, -720, 720), None if sure is None else number(sure, 0, 90), number(loose, 0, 1e3)]
        if kind == "m":
            return [*at, [(number(x, 80, 270), number(y, 80, 200)) for x, y in what[0][:5]]]
        if kind == "s":
            return [*at, [(number(m, 0, 3e4), number(w, -720, 720), number(s, 0, 90)) for m, w, s in what[0][:5]], *(int(number(t, 0, 9)) for t in what[1:2]), *(self._check_rest(r) for r in what[2:3])]
        raise ValueError

    @staticmethod
    def _check_rest(r):
        heading, left, right, ways = r
        return [number(heading, -720, 720), int(number(left, 0, 9)), int(number(right, 0, 9)), [(number(w, -720, 720), number(s, 0, 90)) for w, s in ways[:5]]]

    def looks(self, seen, now, total=None, rest=None):
        """Your compass shows your squad: [(metres, way, how sure)]. Which of them are teammates, or None when your team cannot do this yet."""
        with self.lock:
            o = self.squad.odo.get(self.me)
            if not self.joint(now) or not o:
                return None
            k = ["s", *o[:3], [[m, round(w, 1), round(s, 1)] for m, w, s in seen], *([] if total is None else [total] if rest is None else [total, rest])]
            fresh = now - self.squad.looked.get(self.me, 0) >= .4
            if fresh:
                got = self._event(self.me, k, now)
                self._send(k)
                self.last_look = [seen[j] for j in got.values()]
                me = self.squad.at(self.me)
                for i, j in got.items():
                    if i not in self.squad.ids and me and me["off"] <= 150 and now - self.sent.get(i, 0) > 3:           # nobody knew where they are: now you do
                        self.sent[i], (m, w, sure) = now, seen[j]
                        self.tell({"r": None, "e": [i, round(me["x"] + m * sin(radians(w)) / 97.5, 4), round(me["y"] + m * cos(radians(w)) / 97.5, 4), round(me["off"] + 5 + m * radians(sure))]})
            return [s for s in seen if any(abs(s[0] - m) < 15 and abs((s[1] - w + 180) % 360 - 180) < 8 for m, w, _ in self.last_look)]

    def _at(self, i, m):
        """A teammate's place, the best there is. Close to you it is measured from your own dot: how you stand to each other is
        known far better than where on the map you both are."""
        b, j = self.best(m), self.squad.at(i) if self.joint() else None
        if not (j and b):
            return b
        me, g = self.squad.at(self.me), self.place()
        if me and g and not g.get("flying") and not g["lost"] and (apart := self.squad.apart(self.me, i)) and apart[2] < 60 and hypot(*apart[:2]) < 250:
            return dict(b, x=round(g["x"] + apart[0] / 97.5, 4), y=round(g["y"] + apart[1] / 97.5, 4), off=round(apart[2]), lost=False)
        return dict(b, x=j["x"], y=j["y"], off=j["off"], lost=False) if j["off"] <= 400 else b

    def tell(self, extra=None):
        g = self.place()
        p = g and {"v": self.v, "x": g["x"], "y": g["y"], "h": g["heading"], "off": g["off"], "lost": bool(g["lost"]), "age": max(0, round(time.time() - g["since"]))}
        with self.lock:
            if not self.secret:
                return
            self.last = max(self.last + 1, time.time_ns() // 1_000_000)
            new = [o[0] for o in self.out if o[1]][:6]
            for o in self.out:
                o[1] -= o[0] in new
            raw = json.dumps(({"o": g and g["odo"], "j": new} if not g or "odo" in g else {}) | {"i": self.me, "n": self.last, "p": p or None, "r": self.route, "g": self.again, "c": self.color()} | ({"l": l} if (l := self.calls()) else {}) | ({"b": self._ballot()} if extra is None or extra.pop("b", None) else {}) | ({"w": self.name()} if extra is None else extra), separators=(",", ":")).encode()
            nonce = secrets.token_bytes(12)
            raw, links = nonce + self.box.encrypt(nonce, raw, self.topic.encode()), list(self.links)
        for x in links:
            x.send(raw)

    def marks(self, spots, now):
        """Your in-game map shows your squad exactly, so one of you opening it puts all of you right. All marks and teammates
        are weighed together, also one whose place nobody knows yet: what is left over is them."""
        out = []
        with self.lock:
            here = [(i, m) for i, m in self.mates.items() if now - m["at"] < GONE]
            if self.joint(now) and (o := self.squad.odo.get(self.me, (0, 0, 0))):
                k = ["m", *o[:3], [[round(x, 3), round(y, 3)] for x, y in spots[:5]]]
                got = self._event(self.me, k, now)
                if now - self.sent.get("m", 0) > 2:
                    self.sent["m"] = now
                    self._send(k)
                out = [[i, *spots[j]] for i, j in got.items() if i not in self.squad.ids]
                here = []
            best = [self.best(m) for _, m in here]
            seen = match_marks([(x * 97.5, y * 97.5, 5) for x, y in spots], [(p["x"] * 97.5, p["y"] * 97.5, (p["off"] + 25) / 1.3) if p and not p["lost"] and p["off"] <= 150 else None for p in best])
            for k, (i, m) in enumerate(here):
                if k in seen:
                    (x, y), p = spots[seen[k]], m["p"]
                    if p:                       # without one their helper takes it over and says it itself
                        m["true"] = {"x": x, "y": y, "at": now, "dx": x - p["x"], "dy": y - p["y"], "off": p["off"], "since": p["since"]}
                    out.append([i, x, y])
        for spot in out:
            if now - self.sent.get(spot[0], 0) > 3:         # their own helper wants to know too
                self.sent[spot[0]] = now
                self.tell({"r": None, "s": spot})

    def places(self, now):
        """Where each teammate is right now: [{id, x, y, off, lost}], moved on since their last word."""
        out = []
        with self.lock:
            for i, m in self.mates.items():
                if not m["p"] and now - m["at"] < 20:
                    out.append({"id": i, "x": None, "y": None, "off": 1e5, "lost": True})
                elif m["p"] and now - m["at"] < 20:
                    b, dt = self._at(i, m) if self.joint(now) else self.best(m, seen=False), min(max(now - m["at"], 0), 2)
                    out.append({"id": i, "x": b["x"] + b.get("vx", 0) * dt, "y": b["y"] + b.get("vy", 0) * dt, "off": b["off"] + 5 * max(now - m["at"] - 2, 0), "lost": b["lost"]})
        return out

    def sighted(self, who, x, y, off, now):
        """You have them in sight, so you know exactly where they are from you: show them there, and move them on from there."""
        with self.lock:
            m = self.mates.get(who)
            b = m and m["p"] and self.best(m, seen=False)
            if b:
                dt = min(max(now - m["at"], 0), 2)
                m["near"] = {"dx": x - b["x"] - b.get("vx", 0) * dt, "dy": y - b["y"] - b.get("vy", 0) * dt, "off": off, "at": now, "since": b["since"]}
            tell = m and now - m["at"] < 20 and (not b or b["lost"] or b["off"] > 1.5 * off + 25) and now - self.sent.get(who, 0) > 3
            if tell:
                self.sent[who] = now
        if tell:                    # they know less about where they are than you do
            self.tell({"r": None, "e": [who, round(x, 4), round(y, 4), round(off)]})

    @staticmethod
    def best(m, seen=True):
        """A teammate's place: what your map showed, moved on by how they moved since, until their own map says better."""
        n = seen and m.get("near")
        if n and m["p"] and time.time() - n["at"] < 30:
            b = Team.best(m, False)
            if abs(b["since"] - n["since"]) < 2:
                old = time.time() - n["at"]
                return dict(b, x=round(b["x"] + n["dx"], 4), y=round(b["y"] + n["dy"], 4), off=round(n["off"] + .5 * old), lost=False, sight=round(old, 1))
        p, t = m["p"], m.get("true")
        if not p or not t or p["since"] > max(t["at"], t["since"]) + 2:
            return p or {}
        if abs(p["since"] - t["since"]) > 2:        # their helper took the hint over: it says it itself now
            return p
        return dict(p, x=round(p["x"] + t["dx"], 4), y=round(p["y"] + t["dy"], 4), off=max(8, p["off"] - t["off"] + 8), lost=p["lost"] and time.time() - t["at"] > 60, since=t["at"])

    def tell_link(self):
        """The route you are on together, as it is now: [route, change, who made it, the route, the stops you have done]."""
        k = self.state.d.get("link")
        if k and self.secret:
            with self.lock:
                if self.route and self.route[0] == k["id"]:
                    self.route = [k["id"], k["offer"]]          # who still has to answer gets to see the newest one
            self.tell({"r": None, "u": [k["id"], k["n"], k["by"], k["code"], k["done"]]})

    # ---- adding something to the route you share: one asks, everybody on it is asked, and most of you decide
    def _ballot(self):
        """Held under the lock."""
        now = time.time()
        return [[[a["id"], a["link"], a["task"], round(now - a["at"]), a["voters"]] for a in self.asks], [[k, int(v)] for k, v in list(self.votes.items())[-12:]]]

    @staticmethod
    def _check_ballot(b, guide):
        asks, votes = b
        ids = lambda l: all(isinstance(x, str) and re.fullmatch(r"[0-9a-f]{8}|[0-9a-f]{12}", x) for x in l)
        out = []
        for i, link, task, age, voters in asks[:4]:
            if not ids([i, link, *voters[:8]]):
                raise ValueError
            if isinstance(task, str) and task in guide["tasks"]:
                out.append({"id": i, "link": link, "task": task, "at": time.time() - number(age, 0, 1e4), "voters": voters[:8]})
        if not ids([k for k, _ in votes[:12]]):
            raise ValueError
        return out, {k: v == 1 for k, v in votes[:12]}

    def _count(self, a, who):
        """(how many vote, yes, no). Who asks is for it. Held under the lock."""
        said = [self.votes.get(a["id"]) if i == self.me else (self.mates.get(i, {}).get("b") or ([], {}))[1].get(a["id"]) for i in a["voters"] if i != who]
        return 1 + len(said), 1 + said.count(True), said.count(False)

    def ask(self, task):
        """Ask everybody on your route. False: nobody there can answer (alone, or a version without this), so just add it."""
        link, here = self.state.d.get("link"), self.along()
        with self.lock:
            voters = [i for i in here if self.mates[i].get("b")]
            if not link or not voters:
                return False
            same = next((a for i in voters for a in self.mates[i]["b"][0] if a["task"] == task and a["link"] == link["id"] and self.me in a["voters"] and time.time() - a["at"] < ASKED), None)
            if same:                                    # a teammate asked for the very same
                self.votes[same["id"]] = True
            elif not any(a["task"] == task for a in self.asks):
                if len(self.asks) >= 4:
                    raise ValueError
                self.asks.append({"id": secrets.token_hex(4), "link": link["id"], "task": task, "at": time.time(), "voters": voters})
        self.tell({"r": None, "b": 1})
        return True

    def vote(self, ask, yes):
        """yes: True, False, or None to take back what you asked yourself."""
        with self.lock:
            if yes is None:
                self.asks = [a for a in self.asks if a["id"] != ask]
            elif any(a["id"] == ask for m in self.mates.values() for a in (m.get("b") or ((), 0))[0]):
                self.votes = dict([*((k, v) for k, v in self.votes.items() if k != ask), (ask, yes)][-12:])
            else:
                raise ValueError
        self.tell({"r": None, "b": 1})

    def decided(self):
        """What you asked and is settled now: [(task, added or not)]. Only the helper of who asked counts, so it is added once."""
        out, now, link = [], time.time(), (self.state.d.get("link") or {}).get("id")
        with self.lock:
            for a in list(self.asks):
                n, yes, no = self._count(a, self.me)
                over = a["link"] != link or now - a["at"] > ASKED
                if yes * 2 > n or (n - no) * 2 <= n or over:
                    self.asks.remove(a)
                    good = yes * 2 > n and a["link"] == link
                    self.verdict = {"task": a["task"], "ok": good, "late": over and not good, "at": now}
                    out.append((a["task"], good))
        if out:
            self.tell({"r": None, "b": 1})
        return out

    def open_asks(self):
        """Every question on your route right now, yours and theirs. Held under the lock."""
        link, now, out = (self.state.d.get("link") or {}).get("id"), time.time(), []
        for who, l in [(self.me, self.asks), *((i, (m.get("b") or ((), 0))[0]) for i, m in sorted(self.mates.items()) if now - m["at"] < GONE)]:
            for a in l:
                if a["link"] == link and now - a["at"] < ASKED and (who == self.me or self.me in a["voters"]):
                    n, yes, no = self._count(a, who)
                    out.append({"id": a["id"], "task": a["task"], "who": None if who == self.me else who, "of": n, "yes": yes, "no": no, "vote": self.votes.get(a["id"])})
        return out

    def along(self):
        """The teammates who are on the same route right now: what you change, they get."""
        k = self.state.d.get("link")
        with self.lock:
            return [i for i, m in sorted(self.mates.items()) if k and m.get("u") and m["u"][0] == k["id"] and time.time() - m["u"][1] < 30 and time.time() - m["at"] < GONE]

    def send_route(self, code, rid=None):
        """Goes along with every message from now on, so a teammate who joins later gets it too.
        rid: the route you share already, sent once more: asks again who declined it or is off it by now."""
        with self.lock:
            self.again = secrets.token_hex(4) if rid else None
            self.route = [rid or secrets.token_hex(4), code]
            fresh = any(time.time() - m["at"] < 20 for m in self.mates.values())
        if self.secret:
            self.tell()
        return fresh

    def answers(self):
        """What you said to the routes you were sent, so the sender knows: [[route, 1 or 0]]."""
        return [[k, int(v)] for k, v in list(self.state.d.get("answered", {}).items())[-7:]]

    def answer(self, route, yes):
        with self.lock:
            self.offers = {w: o for w, o in self.offers.items() if o["id"] != route}
        with self.state.lock:
            self.state.d["answered"] = dict([*((k, v) for k, v in self.state.d.get("answered", {}).items() if k != route), (route, bool(yes))][-20:])
        self.state.save()
        self.tell({"r": None, "a": self.answers()})

    def heard(self):
        """What your teammates said to the route you sent: {"yes", "no", "wait"}, or None if you sent none."""
        with self.lock:
            if not self.route:
                return None
            said = [(m.get("a") or {}).get(self.route[0]) for m in self.mates.values() if time.time() - m["at"] < GONE]
        return {"yes": said.count(True), "no": said.count(False), "wait": said.count(None)}

    def receive(self, raw):
        """Anyone can send bytes to a public channel, so only what the key opens counts, and that is checked too."""
        with self.lock:
            if not self.secret or not 40 < len(raw) < 8000:
                return
            try:
                d = json.loads(self.box.decrypt(raw[:12], raw[12:], self.topic.encode()))
                who, n = d["i"], number(d["n"], 0, 1e14)
                if who == self.me or not re.fullmatch(r"[0-9a-f]{12}", who):
                    return
                old = self.mates.get(who)
                if old and n <= old["n"] or not old and len(self.mates) >= 7:       # the same message by another relay
                    return
                if d.get("bye"):
                    self.mates[who] = {"n": n, "at": 0, "p": None}
                    self.byes[who] = (time.time(), d["bye"] == 2)
                    return
                p = d["p"]
                if p is not None:
                    sent = p.get("v")
                    p = {"x": number(p["x"], 80, 270), "y": number(p["y"], 80, 200), "heading": None if p["h"] is None else number(p["h"], -720, 720),
                         "off": number(p["off"], 0, 1e5), "lost": p["lost"] is True, "since": time.time() - number(p["age"], 0, 1e7)}
                    if sent is not None:
                        p["vx"], p["vy"] = (number(k, -2, 2) for k in sent)
                    else:                       # an older helper: work it out from its last two places
                        b, dt = (old or {}).get("p"), time.time() - (old or {}).get("at", 0)
                        same = b and .5 < dt < 2.5 and abs(b["since"] - p["since"]) < 2
                        dx, dy = (p["x"] - b["x"], p["y"] - b["y"]) if same else (0, 0)
                        p["vx"], p["vy"] = (dx / dt, dy / dt) if abs(dx) + abs(dy) < 2 * dt else (0, 0)
                        if b and dt <= .5:                      # two messages right after each other say nothing about speed
                            p["vx"], p["vy"] = b["vx"], b["vy"]
                q = d.get("q")
                if q is not None:
                    a, b = ([t for t in x[:60] if isinstance(t, str) and t in self.guide["tasks"]] for x in q)
                    q = {**dict.fromkeys(b, "available"), **dict.fromkeys(a, "active")}
                self.mates[who] = {"n": n, "at": time.time(), "p": p, "q": q if q is not None else (old or {}).get("q"), "true": (old or {}).get("true"), "near": (old or {}).get("near"),
                                   "o": (old or {}).get("o", 0), "c": c if isinstance(c := d.get("c"), str) and c in COLORS else None}
                if "o" in d:
                    o = d["o"]
                    self.mates[who]["o"] = o = o and [int(number(o[0], 0, 1e9)), number(o[1], -1e6, 1e6), number(o[2], -1e6, 1e6), number(o[3], 0, 1e6)]
                    self.squad.moved(who, o, p)
                    for k in [self._check(k) for k in (d.get("j") or [])[:6]]:
                        if (who, k[0]) not in self.squad.had:
                            self.squad.had.append((who, k[0]))
                            self._event(who, k[1:], time.time())
                w = d.get("w")                          # comes along every few seconds
                self.mates[who]["w"] = w if isinstance(w, str) and NAME.fullmatch(w) else (old or {}).get("w")
                did = d.get("d")
                self.mates[who]["d"] = [k for k in did[:60] if isinstance(k, str) and k.split("@")[0] in self.guide["tasks"]] if isinstance(did, list) else (old or {}).get("d")
                # The trip they are on, to put it together with yours. It comes along with their quests.
                t = d.get("t")
                self.mates[who]["t"] = (old or {}).get("t") if q is None else None if not isinstance(t, str) else old["t"] if old and (old.get("t") or {}).get("code") == t else \
                    (r := share.unpack(t, self.guide)) and dict(r, code=t)
                a = d.get("a")
                self.mates[who]["a"] = {k: v == 1 for k, v in a[:7] if isinstance(k, str)} if isinstance(a, list) else (old or {}).get("a") or {}
                if d.get("z") is not None:              # the landing zones they have unlocked
                    self.mates[who]["z"] = [z for z in d["z"][:120] if z in {l["name"] for l in self.guide["lz"]}]
                    f, names = d.get("f"), {l["name"] for l in self.guide["lz"]} | {"Base Camp"}
                    self.mates[who]["f"] = (f[0], f[1], time.time() + number(f[2], -600, 1200)) if f and f[0] in names and f[1] in names else None
                elif old and "z" in old:
                    self.mates[who]["f"] = old.get("f")
                    self.mates[who]["z"] = old["z"]
                calls = Contacts.check(d.get("l") or [], time.time())
                self.mates[who]["b"] = self._check_ballot(d["b"], self.guide) if d.get("b") is not None else (old or {}).get("b")
                s = d.get("s")
                hint = (number(s[1], 80, 270), number(s[2], 80, 200)) if s and s[0] == self.me else None
                if (e := d.get("e")) and e[0] == self.me:           # seen on a teammate's compass: less exact than on their map
                    hint = number(e[1], 80, 270), number(e[2], 80, 200), number(e[3], 0, 1e5)
                r, again = d.get("r"), d.get("g")
                u, self.mates[who]["u"] = d.get("u"), (old or {}).get("u")
                if u is not None:
                    k, n1, by, text, did1 = u
                    if not (isinstance(k, str) and re.fullmatch(r"[0-9a-f]{8}", k) and isinstance(by, str) and re.fullmatch(r"([0-9a-f]{12})?", by) and isinstance(text, str) and isinstance(did1, list)):
                        raise ValueError
                    self.mates[who]["u"] = (k, time.time())
                    u = (k, int(number(n1, 0, 1e6)), by, text, {i for i in did1[:80] if isinstance(i, int)})
            except Exception:
                return
        if hint:
            self.told(*hint)
        self.called_out[who] = calls
        self.byes.pop(who, None)
        if d.get("b") is not None:
            self.settle()
        link = self.state.d.get("link")
        if u and link and u[0] == link["id"] and (u[1], u[2]) > (link["n"], link["by"]):        # the same order everywhere, so everyone ends up with the same route
            route = share.unpack(u[3], self.guide, 80)
            if route:
                self.moved(who, u[1], u[2], route, u[4])
        if r:
            self._route(who, r, again)

    def _route(self, who, r, again=None):
        """A route a teammate sent is only an offer: your own stays until you accept it. Asked once, also when it is sent again."""
        if not (isinstance(r, list) and len(r) == 2 and all(isinstance(x, str) for x in r)) or not re.fullmatch(r"[0-9a-f]{8}", r[0]):
            return
        d = self.state.d
        if r[0] in d.get("answered", {}) and (d.get("link") or {}).get("id") != r[0] and isinstance(again, str) and re.fullmatch(r"[0-9a-f]{8}", again) and d.get("again", {}).get(r[0]) != again:
            with self.state.lock:           # they ask once more, so your old answer no longer counts. Each time only once
                d["again"] = dict([*((k, v) for k, v in d.get("again", {}).items() if k != r[0]), (r[0], again)][-20:])
                d["answered"] = {k: v for k, v in d["answered"].items() if k != r[0]}
            self.state.save()
            self.tell({"r": None, "a": self.answers()})
        if r[0] in d.get("answered", {}) or r[0] == self.state.d.get("shared_id") or self.offers.get(who, {}).get("code") == r:
            return
        route = share.unpack(r[1], self.guide)
        if route:
            with self.lock:
                if self.secret:
                    self.offers = {**self.offers, who: {"id": r[0], "route": route, "code": r}}        # their newest one counts

    def wants(self):
        """Every quest a teammate who is here is on or could accept."""
        out = {}
        with self.lock:
            for m in self.mates.values():
                if time.time() - m["at"] < GONE:
                    for t, s in (m.get("q") or {}).items():
                        out[t] = "active" if "active" in (s, out.get(t)) else s
        return out

    def ears(self):
        """Keeps since when you can hear the others, without a break."""
        with self.lock:
            self.up_since = (self.up_since or time.time()) if any(x.up for x in self.links) else None

    def left(self, who, at):
        """Is a teammate who was last here at that time really gone? At once when they left the team, soon after they closed the
        helper (it may only be a restart or an update), and later when they just went silent (a line that drops). The time in
        which you could not hear anybody yourself does not count."""
        now = time.time()
        with self.lock:
            if not self.up_since or not self.secret:
                return False
            bye = self.byes.get(who)
        return bool(bye and (bye[1] or now - bye[0] > CLOSED)) or now - max(at, self.up_since) > SILENT

    def each(self):
        """The open quests of each teammate who is here: [{quest: status}]."""
        with self.lock:
            return [dict(m["q"]) for m in self.mates.values() if time.time() - m["at"] < GONE and m.get("q")]

    def lists(self):
        """The open quests of each teammate who is here and told them, by who it is: {teammate: {quest: status}}. None left is an answer too."""
        with self.lock:
            return {i: dict(m["q"]) for i, m in sorted(self.mates.items()) if time.time() - m["at"] < GONE and m.get("q") is not None}

    def told_done(self):
        """{teammate: the places where their own quests are done}, of those who are here and told it."""
        with self.lock:
            return {i: list(m["d"]) for i, m in self.mates.items() if time.time() - m["at"] < GONE and m.get("d") is not None}

    def painted(self):
        """{teammate: the color they picked, or None}, of those who are here."""
        with self.lock:
            return {i: m.get("c") for i, m in self.mates.items() if time.time() - m["at"] < GONE}

    def called(self):
        """{teammate: their name in the game, or None}, of those who are here."""
        with self.lock:
            return {i: m.get("w") for i, m in self.mates.items() if time.time() - m["at"] < GONE}

    def trips(self):
        """The trip each teammate who is here is on: {teammate: route}."""
        with self.lock:
            return {i: {k: v for k, v in m["t"].items() if k != "code"} for i, m in sorted(self.mates.items()) if time.time() - m["at"] < GONE and m.get("t")}

    def whose(self):
        """{quest: the teammates who are on it}."""
        out = {}
        with self.lock:
            for i, m in sorted(self.mates.items()):
                if time.time() - m["at"] < GONE:
                    for t in (t for t, s in (m.get("q") or {}).items() if s == "active"):       # not from their trip: on a joined one are yours too
                        out.setdefault(t, []).append(i)
        return out

    def finished(self):
        """Places where a teammate's own quest is done, as their helper tells it: {"quest@x,y"}."""
        with self.lock:
            return {k for m in self.mates.values() if time.time() - m["at"] < GONE for k in m.get("d") or ()}

    def unsaid(self):
        """Open quests of teammates whose helper did not tell yet what is done, as in the first seconds after a start."""
        with self.lock:
            return {t for m in self.mates.values() if time.time() - m["at"] < GONE and m.get("d") is None for t, s in (m.get("q") or {}).items() if s == "active"}

    def ordered(self):
        """The helicopter a teammate ordered last: (from, to, when it picks up), or None."""
        with self.lock:
            now = time.time()
            all_ = [m["f"] for m in self.mates.values() if now - m["at"] < GONE and m.get("f") and now < m["f"][2] + 75]
        return max(all_, key=lambda f: f[2], default=None)

    def unlocked(self):
        """{landing zone: how many teammates have it}, and how many teammates told theirs."""
        with self.lock:
            lists = [m["z"] for m in self.mates.values() if time.time() - m["at"] < GONE and m.get("z") is not None]
        return {z: sum(z in l for l in lists) for z in sorted({z for l in lists for z in l})}, len(lists)

    def view(self):
        with self.lock:
            now = time.time()
            mates = [{"id": i, "quiet": round(now - m["at"]), "ago": round(now - m["at"], 3), **self._at(i, m), "placed": bool(m["p"]), "color": m.get("c"), "name": m.get("w"), "quests": sum(s == "active" for s in (m.get("q") or {}).values())}
                     for i, m in sorted(self.mates.items()) if now - m["at"] < GONE]
            return {"on": bool(self.secret), "color": self.color(), "name": self.name(), "names": self.state.d.get("names"), "colors": COLORS, "up": any(x.up for x in self.links), "mates": mates, "offers": [{"id": o["id"], "who": w} for w, o in self.offers.items()], "sent": self.heard(), "along": self.along(), "asks": self.open_asks(), "verdict": self.verdict,
                    "votes": bool(self.state.d.get("link")) and any(self.mates[i].get("b") for i in self.along())}
