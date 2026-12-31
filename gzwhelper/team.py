"""See your teammates live, also from another network.

Both computers call out to free public message relays, so no router needs
changing. The invite code holds a random secret. It makes the key every message
is locked with and the name of the channel, so a relay only ever passes on
scrambled bytes. Nothing is sent unless you start or join a team, and then only
your place on the map, the names of your open quests and the routes you share."""
import base64
import hashlib
import json
import re
import secrets
import threading
import time
import uuid

from . import share

INVITE = re.compile(r"GZWT1\.([A-Za-z0-9_-]{22})(?![A-Za-z0-9_-])")
RELAYS = [("broker.emqx.io", 8084), ("test.mosquitto.org", 8081)]
TICK = .2                       # seconds between two looks at where you are
GONE = 90                       # seconds without a word before a teammate leaves the map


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
    def __init__(self, state, guide, place, relays=RELAYS, link=Relay, quests=lambda: {}):
        self.quests = quests
        self.state, self.guide, self.place, self.relays, self.link = state, guide, place, relays, link
        self.lock, self.links, self.mates, self.route, self.last = threading.RLock(), [], {}, None, 0
        self.secret, self.path, self.v = None, [], (0, 0)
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
            self.tell({"bye": 1})
            links, self.links = self.links, []
            threading.Thread(target=lambda: (time.sleep(.5), [x.close() for x in links]), daemon=True).start()
        self.secret, self.mates, self.route = None, {}, None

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
        before, full, told, told_at = None, 0, None, 0
        while not stop.wait(TICK):
            try:
                g = self.place()
                speed = self.speed(g, time.time())
                now = (g["x"], g["y"], g["heading"] and round(g["heading"] / 3), g["lost"], g["since"], speed) if g else None
                if time.time() - full >= 5:             # the shared route only goes along now and then
                    before, full = now, time.time()
                    self.tell()
                elif now != before:
                    before = now
                    self.tell({"r": None})
                # Your open quests, for one trip that suits you both: when they change, when someone joins, and now and then.
                q, here = self.quests(), {i for i, m in list(self.mates.items()) if m["at"]}
                if here and (q, here) != told or time.time() - told_at > 30:
                    told, told_at = (q, here), time.time()
                    self.tell({"r": None, "q": [[t for t, s in q.items() if s == k][:60] for k in ("active", "available")]})
            except Exception as e:          # never take the helper down with it
                print("team:", e)

    def speed(self, g, now):
        """How fast you go, in cells a second east and north, so your dot keeps moving on their map between two messages."""
        if not g or self.path and self.path[-1][3] != g["since"]:       # your map just gave the true spot: that jump is no speed
            self.path = []
        if g:
            self.path = [p for p in self.path if now - p[0] < .9] + [(now, g["x"], g["y"], g["since"])]
        self.v = (0, 0)
        if g and g.get("moving", 1) and not g["lost"]:
            t, x, y, _ = self.path[0]
            if now - t > .3:
                self.v = round((g["x"] - x) / (now - t), 4), round((g["y"] - y) / (now - t), 4)
        return self.v

    def tell(self, extra=None):
        g = self.place()
        p = g and {"v": self.v, "x": g["x"], "y": g["y"], "h": g["heading"], "off": g["off"], "lost": bool(g["lost"]), "age": max(0, round(time.time() - g["since"]))}
        with self.lock:
            if not self.secret:
                return
            self.last = max(self.last + 1, time.time_ns() // 1_000_000)
            raw = json.dumps({"i": self.me, "n": self.last, "p": p or None, "r": self.route} | (extra or {}), separators=(",", ":")).encode()
            nonce = secrets.token_bytes(12)
            raw, links = nonce + self.box.encrypt(nonce, raw, self.topic.encode()), list(self.links)
        for x in links:
            x.send(raw)

    def send_route(self, code):
        """Goes along with every message from now on, so a teammate who joins later gets it too."""
        with self.lock:
            self.route = [secrets.token_hex(4), code]
            fresh = any(time.time() - m["at"] < 20 for m in self.mates.values())
        if self.secret:
            self.tell()
        return fresh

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
                self.mates[who] = {"n": n, "at": time.time(), "p": p, "q": q if q is not None else (old or {}).get("q") or {}}
                r = d.get("r")
            except Exception:
                return
        if r:
            self._route(r)

    def _route(self, r):
        if not (isinstance(r, list) and len(r) == 2 and all(isinstance(x, str) for x in r)) or r[0] == self.state.d.get("shared_id"):
            return
        route = share.unpack(r[1], self.guide)
        if route:
            with self.state.lock:           # once: a route you removed stays removed
                self.state.d["shared"], self.state.d["shared_id"] = route, r[0]
            self.state.save()

    def wants(self):
        """Every quest a teammate who is here is on or could accept."""
        out = {}
        with self.lock:
            for m in self.mates.values():
                if time.time() - m["at"] < GONE:
                    for t, s in (m.get("q") or {}).items():
                        out[t] = "active" if "active" in (s, out.get(t)) else s
        return out

    def view(self):
        with self.lock:
            now = time.time()
            mates = [{"id": i, "quiet": round(now - m["at"]), "ago": round(now - m["at"], 3), **(m["p"] or {}), "placed": bool(m["p"]), "quests": sum(s == "active" for s in (m.get("q") or {}).values())}
                     for i, m in sorted(self.mates.items()) if now - m["at"] < GONE]
            return {"on": bool(self.secret), "up": any(x.up for x in self.links), "mates": mates, "route": self.state.d.get("shared_id")}
