"""Looks at the game window about once a second and updates the memory."""
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from . import capture, fit, hud, loot, mapread, readers, screens
from .practice import Practice
from .scan import Scan
from .track import Tracker


class Watcher(threading.Thread):
    def __init__(self, guide, state, matcher, items, root):
        super().__init__(daemon=True)
        self.guide, self.state, self.matcher, self.items = guide, state, matcher, items
        self.samples = Path(root) / "data" / "samples"
        self.note, self.tab, self.last_read, self.error = "Starting", None, None, None
        self.reads = {}
        self.scan = Scan(Path(root) / "data" / "scans")
        self.track, self.practice = Tracker(state.d.get("track")), Practice(Path(root) / "data" / "practice")
        self._pins_at = self._heading_at = self._slow_at = 0.0
        self._saved, self._misses = 0.0, 0
        self._slow, self._views, self.cap = (0.0, None), [], None
        self.finds = loot.Finds(state, loot.Prices(Path(root) / "data" / "prices.json"), items, guide["loot"] + guide["top_loot"])
        self._shot, self._named, self._bag_at = None, (0.0, None), 0.0
        self.fast = hud.FastCompass(Path(root) / "data" / "compass.npy")
        self.regions = {t["region"] for t in guide["tasks"].values()}
        self.stations = {l["name"].lower(): (d["id"], l["level"]) for d in guide["hideout"]["stations"] for l in d["levels"]}
        self.parts = {v["name"].lower(): k for k, v in guide["items"].items() if v["cat"] in ("hideout", "tools")}
        self.not_outposts = [z["name"] for z in guide["lz"]] + list(self.regions) + sorted({t["vendor"] for t in guide["tasks"].values()})
        self.squad = lambda marks, now: None            # who wants to know where your squad is
        self.stop_flag = threading.Event()
        self.ocr = self.compass = None
        self.fit, self._sought, self._dark, self.seen = fit.Fit(state.d.get("fit")), 0.0, None, {}
        self._prev = self._done = self._scale = self._late = None
        self._wait_until = 0.0

    def run(self):
        cap = None
        threading.Thread(target=self.follow, daemon=True).start()
        threading.Thread(target=self.items_seen, daemon=True).start()
        while not self.stop_flag.wait(0.8):
            try:
                if self.ocr is None:
                    from .ocr import Ocr
                    self.ocr = Ocr(threads=2)
                if cap is None or cap.closed:
                    if cap and not capture.user32.IsWindow(cap.hwnd):
                        self.track.lose()
                        cap = self.cap = None
                    found = capture.find_game_window()
                    if not found:
                        self.note, self.tab = "Waiting for the game to start", None
                        self.stop_flag.wait(3)
                        continue
                    cap = self.cap = capture.GameCapture(found[0], 90)
                    continue
                if not capture.user32.IsWindow(cap.hwnd):
                    cap.stop()
                    cap = self.cap = None
                    self.track.lose()
                    continue
                frame, _ = cap.latest()
                if frame is None:
                    if time.time() - cap.began > 8:
                        self.note = "The game is open, but Windows gives no picture of it. Set the game to Borderless or Windowed"
                else:
                    self.seen = {"window": cap.size, "game": (frame.shape[1], frame.shape[0]), "light": round(float(frame[::16, ::16].mean()), 1), "settings": cap.how}
                    self._dark = (self._dark or time.time()) if self.seen["light"] < 1.5 else None
                    self.look(self.fitted(frame, time.time()))
                    self.track.guess()
                    if self.track.landed:
                        self.state.see_position([round(v, 2) for v in self.track.landed], flew=True)
                        self.track.landed = None
                    if self.tab is None:
                        self.find_compass(self.fit.game(frame), time.time())
                        if self._dark and time.time() - self._dark > 10:
                            self.note = "The game's picture is black. If this stays, set the game to Borderless or Windowed"
                        elif not self.fit.sure(frame) and abs(frame.shape[1] / frame.shape[0] - 16 / 9) > .01 and time.time() - self._heading_at > 3:
                            self.note = "Open your map in the game once, so the helper can fit itself to this screen"
                    if time.time() - self._saved > 10:
                        self._saved, self.state.d["track"] = time.time(), self.track.saved()
                        self.state.save()
                self.error = None
            except Exception as e:      # keep watching; show the problem in the window
                self.error = f"{type(e).__name__}: {e}"
                self.stop_flag.wait(3)
        if cap:
            cap.stop()

    def fitted(self, raw, now):
        """The menus as they look on the screen the readers were built on."""
        if not self.fit.sure(raw):
            usual = abs(raw.shape[1] / raw.shape[0] - 16 / 9) < .01        # most likely fits already
            if screens.active_tab(self.fit.menu(raw)) is None and now - self._heading_at < 3 or now - self._sought < (4 if usual else 1.5):
                return self.fit.menu(raw)       # walking around: no menu to measure
            self._sought = now
            place = fit.find(self.ocr, raw)
            if place:
                self.fit.learn(raw, place)
                self.state.d["fit"] = self.fit.known
        return self.fit.menu(raw)

    def look(self, frame, now=None):
        now = now or time.time()
        tab = screens.active_tab(frame)
        self.tab = tab
        if self._late and tab != "tasks":               # you accepted something and left at once: read that last picture now
            late, self._late = self._late, None
            self.read("tasks", mapread.normalise(late[1]), late[0])
            self.reads["tasks"] = late[0]
            self.state.save()
        if tab not in ("map", "tasks", "character", "hideout", "vendors"):
            on = now - self._heading_at < 3
            self.note = "In the air" if self.track.flight else "Watching" if not on else "Following you by compass" if self.track.fixed else "Open your map once so the helper knows where you start"
            self._prev = None
            return False
        # Read only once the picture has settled, and only if it changed.
        small = cv2.resize(frame, (192, 108), interpolation=cv2.INTER_AREA).astype(np.int16)
        settled = self._prev is not None and np.abs(small - self._prev).mean() < 1.0
        self._prev = small
        if tab == "map" and self._scale and self._done and np.abs(small - self._done[1]).mean() < 0.35:
            self.fights(mapread.normalise(frame), now)      # a new circle is too small to count as a change
            marks = mapread.places(mapread.greens(mapread.normalise(frame))[2], self._scale)       # your squad walking on
            if marks:
                self.squad(marks, now)
            f = self.track.flight
            at = f and now < f["end"] - 2 and mapread.find_heli(mapread.normalise(frame), self._scale)
            if at:                                          # so is your helicopter moving on
                self.track.fly(*at, now, f["end"] - now, f["to"])
        same = self._done is not None and self._done[0] == tab and np.abs(small - self._done[1]).mean() < 0.35
        self._late = (now, frame.copy()) if tab == "tasks" and not same else None
        if not settled or same or now < self._wait_until:
            return False
        self.note = f"Reading {tab}"
        t = time.time()
        self.read(tab, mapread.normalise(frame), now)
        self._done, self._late = (tab, small), None
        self._wait_until = now + max(1.5, 2 * (time.time() - t))
        self.last_read = {"tab": tab, "at": now}
        self.reads[tab] = now
        self.note = f"Read your {'locker' if tab == 'character' else tab}"
        self.state.save()
        return True

    def follow(self):
        """Runs beside the menu reader, about ten times a second."""
        seen = 0
        while not self.stop_flag.wait(.03):
            cap = self.cap
            if cap is None or cap.closed:
                self.stop_flag.wait(.5)
                continue
            try:
                frame, at = cap.latest()
                if frame is None or at == seen:
                    continue
                seen = at
                if screens.active_tab(self.fit.menu(frame)) is None:
                    self.walk(self.fit.game(frame), at)
                else:
                    self._views, self.track.go = [], 0
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
                self.stop_flag.wait(1)

    def walk(self, frame, now):
        """The normal game view: follow the compass and your steps."""
        heading, view = self.fast.read(frame), hud.small(frame)
        if heading is None and now - self._slow[0] < 1.5:
            heading = self._slow[1]
        if heading is not None:
            self._heading_at, self._misses = now, 0
        # Compare with the picture from about a fifth of a second ago.
        old = next((v for v in reversed(self._views) if .17 <= now - v[0] < .6), None)
        self._views = [v for v in self._views if now - v[0] < .6] + [(now, view)]
        move = hud.motion(old[1], view, now - old[0]) if old else None
        rate = move and round(move[1], 1)
        self.track.step(now, heading, move)
        self.scan.see(now, frame, view, heading, rate, self.track.guess())
        if heading is None or loot.prompt_open(frame):
            self._shot = (now, frame, heading is not None)
        marks = hud.pins(frame, self.fast.row, heading, hud.STEP) if heading is not None else []
        if marks:
            self._pins_at = now
        if old:
            self.practice.keep(now, old[1], view, frame, dt=round(now - old[0], 3), heading=heading and round(heading, 1),
                               rate=rate, move=move and [None if v is None else round(v, 2) for v in move], pins=marks)

    def items_seen(self):
        """Reads names off the screen on its own, so the dot never waits for it."""
        ocr = None
        while not self.stop_flag.wait(.12):
            shot, self._shot = self._shot, None
            if shot:
                try:
                    if ocr is None:
                        from .ocr import Ocr
                        ocr = Ocr(threads=1)
                    self.item_look(ocr, *shot)
                except Exception as e:
                    self.error = f"{type(e).__name__}: {e}"
                    self.stop_flag.wait(1)

    def item_look(self, ocr, now, frame, walking):
        if walking:                                     # the game view, with a prompt open
            y0, y1, x0, x1 = loot.PROMPT
            crop = frame[y0:y0 + 40, x0:x1].min(axis=2) > 150            # the white name: read again only when it changes
            old = self._named
            if old[1] is not None and now - old[0] < 4 and (crop != old[1]).mean() < .004:
                if self.finds.look and now - old[0] < 1:
                    self.finds.look["at"] = now
                    self._named = (now, old[1])
                    return
            got = loot.read_prompt(ocr, frame)
            self._named = (now, crop)
            if got:
                spot = self.track.guess()
                home = self.finds.seen(*got, spot, now)
                if home and spot["off"] > 14:           # you stand at a container whose place is known
                    self.track.hint(home["x"], home["y"], now)
        elif now - self._bag_at > .6 and frame[:1440].mean() < 60 and loot.looting(ocr, frame):
            self._bag_at = now
            self.finds.search(loot.labels(ocr, frame, loot.INSIDE), loot.labels(ocr, frame, loot.CARRIED), self.track.guess(), now)
        elif now - self._bag_at > .6:
            self._bag_at = now

    def find_compass(self, frame, now):
        """Slow reading by text, only when the quick way finds nothing."""
        if now - self._heading_at < 1 or now - self._slow_at < (1 if self._slow[0] > now - 4 else 5 if self._misses < 12 else 15):
            return          # nothing for a minute: a lobby or a loading screen. The quick way keeps looking all the time
        self._slow_at = now
        self.compass = self.compass or hud.Compass(self.ocr)
        got = self.compass.read(mapread.normalise(frame))
        if got:
            self._slow, self._misses = (now, got[0]), 0
        else:
            self._misses += 1
            self.fit.low = not self.fit.low         # try the other height next time

    def read(self, tab, frame, now):
        st = self.state
        if tab == "map":
            r = mapread.read_map(self.ocr, frame)
            self._scale = r["scale"]
            if r["mates"]:
                self.squad(r["mates"], now)
            if r["position"]:
                st.see_position(r["position"], now)
                self.practice.note(t=round(now, 2), fix=r["position"], guess=self.track.guess())
                self.track.fix(*r["position"], now)
                self.scan.fix(now, r["position"])
                if now - self._pins_at < 600:
                    self.practice.map(now, frame)
            flight = None if r["position"] else self.flying(frame, now)
            rows = readers.lines(self.ocr, frame, readers.MAP_TASKS)
            st.see_tasks(readers.read_task_list(rows, self.matcher, st.d["faction"]), now)
            rows = readers.lines(self.ocr, frame, readers.MAP_VIEW)
            st.d["faction"] = st.d["faction"] or readers.read_faction(rows)
            places = readers.read_places(rows, r["scale"], self.guide["lz"], self.regions)
            st.see_places(places)
            if flight and self.track.flight and not self.track.flight["to"]:     # this same look may show where home is
                self.track.fly(*flight[:4], self.destination(flight[4]))
            st.see_outposts(readers.read_outposts(frame, rows, r["scale"], self.not_outposts), now)
            self.fights(frame, now)
        elif tab == "tasks":
            who = self.matcher, st.d["faction"], self.regions
            rows = readers.lines(self.ocr, frame, readers.TASK_LIST)
            st.see_tasks(readers.read_tasks_tab(rows, *who), now)
            st.d["tasks_read"] = now
            st.see_groups(readers.read_task_groups(rows, *who), {t: v["region"] for t, v in self.guide["tasks"].items()}, now)
            panel = readers.read_task_panel(readers.lines(self.ocr, frame, readers.TASK_PANEL), *who)
            if panel:
                st.see_panel(panel, now)
            self.sample(tab, frame)
        elif tab == "character" and readers.locker_open(frame):
            items, _ = readers.read_locker(self.ocr, frame, self.items)
            if items:
                st.see_locker(readers.scroll_spot(frame), items, now)
        elif tab == "hideout":
            card = readers.read_station(readers.lines(self.ocr, frame, readers.STATION), self.parts, self.stations)
            if card:
                st.see_station(card, now)
            self.sample(tab, frame)
        elif tab == "vendors":
            self.sample(tab, frame)

    def destination(self, name):
        """Where a flight goes, by the name in the air traffic list."""
        plain = readers._plain(name)
        z = next((z for z in self.guide["lz"] if readers._plain(z["name"]) == plain), None)
        if z:
            return z["name"], z["x"], z["y"]
        base = self.state.d["places"].get("base")
        return ("Base Camp", *base) if plain.startswith("base") and base else None

    def flying(self, frame, now):
        """No arrow on the map: are you in your helicopter?"""
        at = mapread.find_heli(frame, self._scale)
        trip = at and mapread.read_flight(self.ocr, frame)
        if not trip:
            return None
        self.track.fly(*at, now, trip[1], self.destination(trip[0]))
        return *at, now, trip[1], trip[0]

    def fights(self, frame, now):
        zones = mapread.find_zones(frame, self._scale) if self._scale else []
        if zones and self.state.see_fights(zones, now):
            self.sample("conflict", frame)
            self.state.save()

    def sample(self, tab, frame, keep=6):
        """Keep a few pictures of screens still being tuned, on this PC only."""
        self.samples.mkdir(parents=True, exist_ok=True)
        n = len(list(self.samples.glob(f"{tab}_*.png")))
        if n < keep:
            cv2.imwrite(str(self.samples / f"{tab}_{n + 1}.png"), frame)
