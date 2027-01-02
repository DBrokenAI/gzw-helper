"""Looks at the game window about once a second and updates the memory."""
import re
import threading
import time
from pathlib import Path

from collections import deque
from math import cos, hypot, radians, sin

import cv2
import numpy as np

from . import match, capture, fit, flight, hud, lobby, loot, mapread, marks, minimap, papers, progress, questmap, readers, screens
from .friends import WIDE, Friends, who
from .practice import Practice
from .scan import Scan
from .track import MOVING, Tracker


BODY = 3600             # seconds what you carried stays on your body (patch notes of February 2025)
MAP_AGAIN = 10               # seconds until an open map that lies still is read in full once more
LOOK = 120                  # milliseconds between two pictures of the game: Windows keeps to this, about eight a second
STRIDE, STILL_FOR, REST = .19, 3, .38     # standing still for a while, the scene is compared half as often
NO_MINI = hud.MASK.copy()               # with the small map open the steps are measured beside it
NO_MINI[minimap.BOX[0] - 6:minimap.BOX[1] + 6, minimap.BOX[2] - 6:minimap.BOX[3] + 6] = 0


class Watcher(threading.Thread):
    _roll, _roll_small, _lists_at, _lists_n = (), None, 0.0, 0
    _reader = threading.Lock()
    order = told_order = None                       # the helicopter you ordered
    mate_order = staticmethod(lambda: None)         # or a teammate did

    def __init__(self, guide, state, matcher, items, root):
        super().__init__(daemon=True)
        self.guide, self.state, self.matcher, self.items = guide, state, matcher, items
        self.samples = Path(root) / "data" / "samples"
        self.note, self.tab, self.last_read, self.error = "Starting", None, None, None
        self.reads = {}
        self.scan = Scan(Path(root) / "data" / "scans")
        self.track, self.practice = Tracker(state.d.get("track")), Practice(Path(state.path).parent / "raids")          # beside your own state, so a test never writes into it
        self._heading_at = self._slow_at = self._marks_at = 0.0
        self._lost_walk, self._walk_at, self._faults = 0.0, 0.0, []     # seconds you walked without a compass to read
        self._open, self._unread = [None, 0.0, False], {"map": 0, "tasks": 0}         # times a menu was open and could not be read
        self._pin_read = False
        self.mini, self._mini, self._mini_at, self._mini_shot, self._mini_far = minimap.MiniMap(Path(root) / "data" / "map"), 0, 0.0, None, None      # the small map: looks in a row, and a place far from where you were
        self._mini_scan = 0.0
        self._mark_shot, self._metres = None, {}          # the strip above the compass, and the last distance read there
        self._saved, self._misses, self._beside = 0.0, 0, {}
        self._slow, self._views, self._move, self.cap = (0.0, None), [], (0.0, None, None), None
        self._moved_at = self._toast_at = self._name_at = 0.0
        self._name, self._name_tries = None, 0
        self.finds = loot.Finds(state, loot.Prices(Path(root) / "data" / "prices.json"), items, guide["loot"] + guide["top_loot"])
        self._shot, self._named, self._bag_at = None, (0.0, None), 0.0
        self.fast = hud.FastCompass(Path(root) / "data" / "compass.npy")
        self.papers, self.noted = papers.Papers(state, guide, Path(state.path).parent / "papers"), lambda row: None
        self.regions = {t["region"] for t in guide["tasks"].values()}
        self.stations = {l["name"].lower(): (d["id"], l["level"]) for d in guide["hideout"]["stations"] for l in d["levels"]}
        self.parts = {v["name"].lower(): k for k, v in guide["items"].items() if v["cat"] in ("hideout", "tools")}
        self.not_outposts = [z["name"] for z in guide["lz"]] + list(self.regions) + sorted({t["vendor"] for t in guide["tasks"].values()})
        self._near = False              # someone of your squad is close: then the compass is read twice as often
        self.looks = lambda seen, now, total=None, rest=None: None         # your squad on your compass, for the sum of all of you
        self.friends, self.mates, self.sighted = Friends(), lambda now: [], lambda who, x, y, off, now: None
        self.squad = lambda marks, now: None            # who wants to know where your squad is
        self.stop_flag = threading.Event()
        self.ocr = self.compass = self._bags = None
        self.key_items = {k: v["name"] for k, v in guide["items"].items() if v["cat"] == "keys"}
        self.fit, self._sought, self._dark, self.seen = fit.Fit(state.d.get("fit")), 0.0, None, {}
        self._prev = self._done = self._scale = self._late = None
        self._wait_until = 0.0
        self._takeoff = self._air_shot = self._full = None
        self._said, self._twin = {}, {}
        self._roll, self._roll_small = deque(), None                 # your Tasks while you scroll, to be read in order
        self._lists_at, self._lists_n = 0.0, 0
        self._after, self._after_at = deque(maxlen=16), 0.0          # what came on screen right after you died
        self._full_at, self.notes_dir = 0.0, Path(root) / "data" / "notices"
        self.progress, self.steps_of = progress.Progress(state), lambda t: guide["tasks"][t]["spots"]
        self._air_at, self._no_line, self.flights = 0.0, 0, flight.Notes(Path(root) / "data" / "flights")
        self.quest_places, self._quests_at, self._steps_at = dict, 0.0, 0.0              # the app says where each quest's mark belongs
        if not match.own_base(state.d["places"].get("base"), state.d["faction"], guide["regions"]):
            state.d["places"]["base"] = None                          # another faction's was once taken for yours
        self._camp = None, 0, 0                                       # the menu shows base camp or not: since when, last look
        self._by_menu = None                                          # the order of a flight only the menu told about
        self._dead, self._dead_at, self._reborn = None, 0, 0          # the screen after you were killed, and when you came back
        self.away, self._menu_at, self._back = None, 0.0, 0         # "menu" or "closed" while you are not in a raid

    def run(self):
        cap = None
        threading.Thread(target=self.follow, daemon=True).start()
        threading.Thread(target=self.items_seen, daemon=True).start()
        while not self.stop_flag.wait(0.8):
            try:
                self.reader()
                if cap is None or cap.closed:
                    if cap and not capture.user32.IsWindow(cap.hwnd):
                        self.track.lose()
                        cap = self.cap = None
                    found = capture.find_game_window()
                    if not found:
                        self.note, self.tab = "Waiting for the game to start", None
                        self.leave("closed")
                        self.stop_flag.wait(3)
                        continue
                    cap = self.cap = capture.GameCapture(found[0], LOOK)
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
                    self.where(frame, time.time())
                    self.died(frame, time.time())
                    if self.away and not (self._dark and time.time() - self._dark > 10):
                        self.note = "In the main menu"
                    elif self.tab is None:
                        if self._dark and time.time() - self._dark > 10:
                            self.note = "The game's picture is black. If this stays, set the game to Borderless or Windowed"
                        elif not self.fit.sure(frame) and abs(frame.shape[1] / frame.shape[0] - 16 / 9) > .01 and time.time() - self._heading_at > 3:
                            self.note = "Open your map in the game once, so the helper can fit itself to this screen"
                    if time.time() - self._saved > 10:
                        self._saved, self.state.d["track"] = time.time(), self.track.saved()
                        self.state.save()
                self.error = None
            except Exception as e:      # keep watching; show the problem in the window
                self.fault(e)
                self.stop_flag.wait(3)
        if cap:
            cap.stop()

    def fault(self, e):
        self.error = f"{type(e).__name__}: {e}"
        self._faults = [t for t in self._faults if time.time() - t < 60][-20:] + [time.time()]

    def health(self):
        """What the helper cannot read right now, in words, so it never goes wrong without telling you."""
        out, now = [], time.time()
        if self.note.startswith(("The game is open, but", "The game's picture is black", "Open your map in the game once, so")):
            out.append(self.note + ".")
        if self._lost_walk > 20:
            out.append("The helper cannot read your compass, so your dot stays behind. Is it visible at the top of your screen? Open your map to set the dot right.")
        if self._unread["map"] >= 2:
            out.append("Your map was open, but the helper could not read the numbers along its edge. Zoom in or out a little and keep it open for a moment.")
        if self._unread["tasks"] >= 2:
            out.append("Your task list was open, but the helper could not read any quest in it.")
        if len([t for t in self._faults if now - t < 60]) >= 5:
            out.append(f"Reading the screen keeps failing ({self.error or 'unknown reason'}). Start the helper again.")
        return out

    def read_at(self):
        """When each thing was last read, 0 for never."""
        d = self.state.d
        return {"compass": self._heading_at, "marker": self.track.marked, "map": d.get("map_read") or 0, "tasks": d.get("tasks_read") or 0,
                "locker": self.state.locker_seen() or 0, "hideout": max((s["at"] for s in d["stations"].values()), default=0)}

    def opened(self, tab, now):
        """Counts menus that were open for a while without anything being read from them."""
        was, since, ok = self._open
        if tab == was:
            return
        if was in self._unread and (ok or now - since > 5):
            self._unread[was] = 0 if ok else self._unread[was] + 1
        self._open = [tab, now, False]

    def body(self):
        """Where you died last, as long as what you carried can still be there."""
        b = self.state.d.get("body")
        return dict(b, left=round(BODY - (time.time() - b["at"]))) if b and time.time() - b["at"] < BODY else None

    def got_body(self):
        self.state.d["body"] = None
        self.state.save()

    def fell(self, now):
        """You were just killed. Only the latest body can be looted, so this one takes the place of an older one."""
        g, old = self.track.guess(now), self.body()
        known = g and not g["lost"] and not g.get("flying")
        self.state.d["body"] = {"x": g["x"] if known else None, "y": g["y"] if known else None, "off": g["off"] if known else None, "at": now, "again": bool(old)}
        with self.state.lock:
            self.state.doubts([t for t in self.state.d["tasks"] if self.guide["tasks"].get(t, {}).get("region") != "Hideout"], now)

    def leave(self, how):
        """You are out of the raid: the last place says nothing about where you start next."""
        if self.away != how:
            if not self.away:
                self.track.lose()
                self.order = self.told_order = None
                self.state.d["left"] = time.time()
                self.progress.forget_codes()
                self.papers.leave()
                self.state.save()
            self.away, self._back = how, 0

    def where(self, frame, now):
        """In a raid or not? The main menu says no. Only the compass or a menu of the raid says yes again,
        so loading screens in between change nothing."""
        here = now - self._heading_at < 1 or self.tab in ("map", "character", "vendors", "hideout", "tasks")
        if self.away:
            self._back = self._back + 1 if here else 0
            if self._back >= 2:
                self.away = None
            elif self.away == "closed" and not here:
                self.leave("menu")
        elif not here and self.tab is None and now - self._heading_at > 2 and now - self._menu_at > 2.5:
            self._menu_at = now
            if lobby.main_menu(self.ocr, frame):
                self.leave("menu")

    def died(self, frame, now):
        """You were killed: from then on you are where you respawn, not where you were."""
        if self.tab is None and now - self._heading_at > .5 and lobby.killed(frame):
            if now - self._dead_at > 1:
                self._dead_at = now
                names = lobby.respawn(self.ocr, frame)
                if names:
                    if not self._dead and now - self._reborn > 5:
                        self.fell(now)
                    self._dead = now, names
                    self.order = self.told_order = self._takeoff = None
        elif self._dead:                                # that screen is gone: you are back
            (at, names), self._dead = self._dead, None
            spot = next((p for n in names[:1] if (p := self.spawn(n))), None)
            if spot:
                self.moved(spot, at, 150)
            else:
                self.track.lose()
            self._reborn = now

    def spawn(self, name):
        """Where a respawn button brings you: base camp or one of your outposts."""
        plain = readers._plain(name)
        base = self.state.d["places"].get("base")
        if plain.startswith("base"):
            return tuple(base) if base else None
        return next(((o["x"], o["y"]) for n, o in list(self.state.d["outposts"].items()) if readers._plain(n) == plain), None)

    def moved(self, spot, now, loose):
        self.track.hint(*spot, now, loose)
        self.state.see_position([round(v, 2) for v in spot], now, flew=True)
        self.state.save()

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

    def rolling(self, menu, at):
        """Keeps every new view of your Tasks, so you can scroll as fast as you like: reading them can wait."""
        y0, y1, x0, x1 = readers.TASK_LIST
        part = cv2.cvtColor(mapread.normalise(menu)[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        small = cv2.resize(part, (80, 126), interpolation=cv2.INTER_AREA).astype(np.int16)
        if (self._roll_small is None or np.abs(small - self._roll_small).mean() > .6) and len(self._roll) < 80:
            self._roll_small = small
            self._roll.append((at, part))

    def unroll(self, budget=1.2):
        """Reads the kept views, oldest first. Returns whether some are left."""
        t = time.time()
        while self._roll and time.time() - t < budget:
            at, part = self._roll.popleft()
            y0, _, x0, _ = readers.TASK_LIST
            rows = [dict(r, x=r["x"] + x0, x2=r["x2"] + x0, y=r["y"] + y0, y2=r["y2"] + y0) for r in readers.lines(self.ocr, cv2.cvtColor(part, cv2.COLOR_GRAY2BGR), (0, part.shape[0], 0, part.shape[1]))]
            self.listed(rows, at)
            if not self._roll:
                self.state.save()
        return bool(self._roll)

    def named(self, frame, now):
        """Your name in the game, for your team. It stands in every menu and hardly ever changes: once it is
        known a look every ten minutes is enough, and a new one counts when two looks agree."""
        have = self.state.d.get("names")
        if 0 <= now - self._name_at < (600 if have and not self._name else 2 if self._name_tries < 8 else 30):
            return
        self._name_at, before = now, self._name
        got = self._name = readers.read_names(self.ocr, mapread.normalise(frame))
        self._name_tries = 0 if got else self._name_tries + 1
        if got == have:
            self._name = None
        elif got and got == before:
            with self.state.lock:
                self.state.d["names"], self._name = got, None
            self.state.save()

    def look(self, frame, now=None):
        now = now or time.time()
        tab = screens.active_tab(frame)
        self.tab = tab
        self.opened(tab, now)
        if self._roll and self.unroll() and tab in ("tasks", None):
            return False                                # first what you scrolled past, in its order
        if self._late and tab != "tasks":               # you accepted something and left at once: read that last picture now
            late, self._late = self._late, None
            self.read("tasks", mapread.normalise(late[1]), late[0])
            self.reads["tasks"] = late[0]
            self.state.save()
        if tab not in ("map", "tasks", "character", "hideout", "vendors"):
            on = now - self._heading_at < 3
            self.note = "In the air" if self.track.flight else "Your helicopter is on its way" if self.coming(now) else "Watching" if not on else "Following you by compass" if self.track.fixed and self.track.blind < 900 else "Open your map once so the helper knows where you start"
            self._prev = None
            return False
        self.named(frame, now)
        if tab == "character":
            self.bags(mapread.normalise(frame), now)
        # Read only once the picture has settled, and only if it changed.
        what, small = self.glance(tab, frame)
        settled = self._prev is not None and self._prev[0] == what and np.abs(small - self._prev[1]).mean() < 1.0
        self._prev = what, small
        same = self._done is not None and self._done[0] == what and (self.alike(tab, small, self._done[1])
                or tab == "map" and 0 <= now - self.reads.get("map", 0) < MAP_AGAIN and self.only_dots(small, self._done[1]))
        if tab == "map" and self._scale and same:
            self._open[2] = True
            whole = mapread.normalise(frame)
            self.fights(whole, now)                         # a new circle is too small to count as a change
            self.pinned(whole)
            if not 0 <= now - self._steps_at < 1.4:
                self._steps_at = now
                self.steps_on_map(whole, now)
            self.map_lists(self.ocr, whole, now)
            arrow, _, mates = mapread.greens(whole)
            marks = mapread.places(mates, self._scale)       # your squad walking on
            if arrow:
                self.strolled(mapread.places([arrow], self._scale)[0], now)
            if marks:
                self.squad(marks, now)
            self.company_on_map(whole, marks, now)
            f = self.track.flight
            at = f and now < f["end"] - 2 and mapread.find_heli(whole, self._scale)
            if at:                                          # so is your helicopter moving on
                self.track.fly(*at, now, f["end"] - now, f["to"])
        self._late = (now, frame.copy()) if tab == "tasks" and not same else None
        if not settled or same or now < self._wait_until:
            return False
        self.note = f"Reading {tab}"
        t = time.time()
        self.read(tab, mapread.normalise(frame), now)
        self._done, self._late = (what, small), None
        self._wait_until = now + max(1.5, 2 * (time.time() - t))
        self.last_read = {"tab": tab, "at": now}
        self.reads[tab] = now
        self.note = f"Read your {'locker' if tab == 'character' else tab}"
        self.state.save()
        return True

    def bags(self, frame, now):
        """Keys are in holders inside bags. Point at one and the game writes its full name: only the spot that changed
        is read, so this costs next to nothing. In the field only your own side counts, not the crate you have open."""
        y0, y1, x0, x1 = readers.BAGS
        gray = cv2.cvtColor(frame[y0:y1, x0:x1 if readers.locker_open(frame) else 1640], cv2.COLOR_BGR2GRAY)
        old, self._bags = self._bags, gray
        if old is None or old.shape != gray.shape:
            return set()
        on = cv2.dilate((cv2.absdiff(old, gray) > 25).astype(np.uint8), np.ones((15, 41), np.uint8))
        found = set()
        for x, y, w, h, n in sorted(cv2.connectedComponentsWithStats(on)[2][1:].tolist(), key=lambda b: -b[4])[:3]:
            if w < 90 or h < 30:
                continue
            a = max(y - 20, 0), min(y + h + 20, gray.shape[0]), max(x - 40, 0), min(x + w + 40, gray.shape[1])
            found |= readers.key_names(readers.lines(self.ocr, frame, (a[0] + y0, a[1] + y0, a[2] + x0, a[3] + x0)), self.key_items)
        for k in found:
            self.state.own_key(k, True, "seen", now)
        return found

    @staticmethod
    def glance(tab, frame):
        """A small picture to see whether there is anything new to read. Beside the locker stands your
        character, who never stops moving: there only the locker itself counts."""
        if tab != "character":
            return tab, cv2.resize(frame, (192, 108), interpolation=cv2.INTER_AREA).astype(np.int16)
        frame = mapread.normalise(frame)
        y0, y1, x0, x1 = readers.LOCKER
        return (tab, readers.locker_open(frame)), cv2.resize(frame[y0:y1, x0:x1], (94, 145), interpolation=cv2.INTER_AREA).astype(np.int16)

    @staticmethod
    def alike(tab, a, b):
        """In the locker one number may be all that changed, so any spot counts; a still one differs by 1 at most."""
        d = np.abs(a - b)
        return d.max() <= 3 if tab == "character" else d.mean() < 0.35

    @staticmethod
    def only_dots(a, b):
        """The map itself lies still and only players and helicopters move on it: that is under 1 % of the picture,
        while moving or zooming the map changes a quarter and more. Reading every word again would say nothing new."""
        return (np.abs(a - b).max(axis=2) > 10).mean() < .012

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
                menu = self.fit.menu(frame)
                tab = screens.active_tab(menu)
                cap.pace = cap.quick if tab is None and not self.away else .1 if tab == "tasks" else .2
                if tab == "tasks":
                    self.rolling(menu, at)
                else:
                    self._roll_small = None
                if at - self._full_at > .5 and not 0 <= at - self._toast_at < .3 and (top := self.toast(menu, at)) is not None:
                    y0, (_, y1, x0, x1) = top, progress.TOAST
                    self._full_at, self._full = at, (at, menu[y0:y1, x0:x1].copy())
                if tab is None and at - self._dead_at < 60 and at - self._after_at > .25:
                    small = cv2.resize(menu, (1600, 900), interpolation=cv2.INTER_AREA)
                    if not self._after or np.abs(small[::8, ::8].astype(np.int16) - self._after[-1][1][::8, ::8]).mean() > 1:
                        self._after_at = at
                        self._after.append((at, small))
                if tab is None:
                    self.walk(self.fit.game(frame), at)
                else:
                    self.left_camp(at, screens.at_camp(menu))
                    if tab == "map":
                        y0, y1, x0, x1 = mapread.AIR
                        self._air_shot = at, menu[y0:y1, x0:x1].copy()
                    self._views, self._move, self.track.go = [], (0.0, None, None), 0
            except Exception as e:
                self.fault(e)
                self.stop_flag.wait(1)

    def toast(self, menu, at):
        self._toast_at = at
        return progress.toast_at(menu)

    def walk(self, frame, now):
        """The normal game view: follow the compass and your steps."""
        heading = self.fast.read(frame)
        if heading is None and now - self._slow[0] < 1.5:
            heading = self._slow[1]
        if heading is not None:
            self._heading_at, self._misses = now, 0
        # Compare with the picture from about a fifth of a second ago.
        # That is most of the work here, and two such pairs in a row say the same: every other picture is enough.
        if 0 <= now - self._move[0] < (REST if now - self._moved_at > STILL_FOR else STRIDE):
            old, view, move = None, *self._move[1:]
        else:
            view = hud.small(frame)
            mini = minimap.is_open(view)
            self._mini = self._mini + 1 if mini else 0
            if self._mini > 1 and now - self._mini_at >= .5:
                self._mini_at, self._mini_shot = now, (now, view)
                y0, y1, x0, x1 = (4 * n for n in minimap.BOX)
                self.practice.part(now, "mini", frame[y0:y1, x0:x1])
            old = next((v for v in reversed(self._views) if .17 <= now - v[0] < .6), None)
            self._views = [v for v in self._views if now - v[0] < .6] + [(now, view)]
            move = hud.motion(old[1], view, now - old[0], NO_MINI if mini else hud.MASK) if old else None
            self._move = now, view, move
            if not move or move[1] > MOVING / 2:
                self._moved_at = now
        rate = move and round(move[1], 1)
        if heading is not None or self.away or self._dead or self.track.flight:
            self._lost_walk = 0.0
        elif move and move[1] > MOVING and move[3]:
            self._lost_walk += min(now - self._walk_at, .3)
        self._walk_at = now
        self.track.step(now, heading, move)
        self.boarding(now, view, heading, move)
        self.scan.see(now, frame, view, heading, rate, self.track.guess())
        if heading is None or loot.prompt_open(frame) or self.papers.waiting(now) or self.papers.due(now):
            self._shot = (now, frame, heading is not None)
        if heading is not None and now - self._marks_at > (.45 if self._near else .8):
            self._marks_at, self._mark_shot = now, (now, marks.strip(frame, self.fast.row).copy(), heading)
        if old:                                 # every measurement as numbers, and now and then the two pictures it came from
            self.practice.keep(now, old[1], view, frame, dt=round(now - old[0], 3), heading=heading and round(heading, 1),
                               move=move and [None if v is None else round(v, 2) for v in move], at=self.track.where())

    def strolled(self, spot, now):
        """You walk on with the map open: your arrow moves and the map does not, so the dot goes along."""
        was = self.track.fixed
        if was and not self.track.flight and now > was[2]:
            far = flight.metres(was[:2], spot)
            if 3 < far < 9 * (now - was[2]) + 3 and now - was[2] < 30:
                self.state.see_position(spot, now)
                self.track.fix(*spot, now)

    def small_map(self, now, view):
        """You hold the small map open: it shows where you are, and you walk on."""
        g = self.track.guess()
        if g and g.get("flying"):
            return
        got = self.mini.find(view, (g["x"], g["y"], g["off"]) if g and not g["lost"] else None, now - self._mini_scan > 5)
        if not got:
            if now - self._mini_scan > 5:
                self._mini_scan = now
                self.practice.note(t=round(now, 2), mini=None)
            return
        x, y, like = (round(float(v), 3) for v in got)
        self.practice.note(t=round(now, 2), mini=[x, y, like, round(self.mini.zoom, 2)], guess=g)
        if not g or g["lost"] or hypot(x - g["x"], y - g["y"]) * 97.5 > 3 * g["off"] + 60:          # nothing to compare with, or that far off: only when the next look says so too
            far, self._mini_far = self._mini_far, (now, x, y)
            if not far or now - far[0] > 4 or hypot(x - far[1], y - far[2]) * 97.5 > 40:
                return
        self._mini_far = None
        self.state.see_position((x, y), now)
        self.track.glance(x, y, now)

    def pinned(self, frame):
        """Your own waypoint on the open map: from then on the distance on your compass says where you are."""
        spot = mapread.find_pin(frame, self._scale)
        if spot and spot != self.state.d.get("pin"):
            self.state.d["pin"] = list(spot)
            self._metres.pop("pin", None)
        self._pin_read = bool(spot)             # a waypoint can only be moved on the map, so one read off it stays put until the next time

    def marked(self, ocr, now, img, heading):
        """The distances above the compass. One reading alone may be a misread digit: the next one has to go with it."""
        seen = marks.read(ocr, img)
        if seen:
            self.practice.note(t=round(now, 2), marks=seen, pin=self.state.d.get("pin"), to=heading and round(heading, 1))
        for kind, off, metres in seen:
            before, self._metres[kind] = self._metres.get(kind), (now, metres)
            if not before or now - before[0] > 6 or abs(metres - before[1]) > 9 * (now - before[0]) + 4:
                continue
            way, sure = marks.bearing(heading, off, hud.STEP) if off is not None else (None, None)
            if kind == "pin":
                pin = self.state.d.get("pin")
                if not pin:
                    self.track.sight(metres, now, way, sure)
                elif not self.track.mark(*pin, metres, now, way, sure) and self.track.odd >= 6:
                    if not self._pin_read:
                        self.state.d["pin"] = None      # moved while the helper could not see it: work out the new place
                    elif way is not None and not self.mates(now):       # the waypoint is right, so it is you who is somewhere else. In a squad it may be a teammate's
                        self.track.place(*pin, metres, now, way, sure)
            else:
                near = self.track.fits([(z["x"], z["y"]) for z in self.guide["lz"]], metres)
                if len(near) == 1:
                    self.track.mark(*near[0], metres, now, way, sure, 10)

    def near_by(self, now):
        """Is someone of your squad probably less than 100 m away? Then two digits at the start of a covered distance are all there are."""
        me = self.track.live()
        return bool(me) and any(hypot(m["x"] - me["x"], m["y"] - me["y"]) * 97.5 < 90 for m in self.mates(now) if not m["lost"])

    def company(self, now, heading, seen, rest=None):
        """The friends above your compass. A teammate there puts both of you right; anyone else goes on your map."""
        t, me = self.track, self.track.live()
        if not me or me.get("flying") or self.away:
            return
        spots = []
        for kind, off, metres in seen:
            if off is not None:
                way, sure = marks.bearing(heading, off, hud.STEP)
                spots.append((kind, metres, way, sure, sin(radians(way)) * metres / 97.5, cos(radians(way)) * metres / 97.5))
        squad = [m for k, m, *_ in spots if k == "green"]
        self._near = min(squad) < 150 if squad else self._near and any(k == "green" for k, *_ in seen)
        team, green = self.mates(now), any(k == "green" for k, *_ in seen)
        # Green is your squad. Without any green your teammate may be in another squad: then they are blue like everyone else.
        mine = [s for s in spots if s[0] == "green"] if green else spots
        both = self.looks([(s[1], s[2], s[3]) for s in mine], now, sum(rest[1:3]) + len(rest[3]) + len(mine) if rest else sum(k == "green" for k, *_ in seen), rest) if (green or rest and rest[3]) and (mine or rest) else None
        if both is not None:
            known = [s for s in mine if (s[1], s[2], s[3]) in both]
            return self.friends.see((me["x"], me["y"]), heading, [(me["x"] + s[4], me["y"] + s[5], me["off"] + max(3, s[1] * radians(s[3])), s[0], s[1]) for s in spots if s not in known], now) if not me["lost"] else None
        if not green:                                   # a blue one is only a teammate where you both know well where you are
            team = [m for m in team if not me["lost"] and not m["lost"] and me["off"] + m["off"] <= 90]
        elif sum(k == "green" for k, *_ in seen) > len(mine):           # one more outside your view: who that is stays open
            team = [m for m in team if not m["lost"]]
        pairs = [(team[i], mine[j]) for i, j in who([((me["x"] + s[4]) * 97.5, (me["y"] + s[5]) * 97.5, 3 + s[1] * radians(s[3])) for s in mine],
                 [None if m["lost"] else (m["x"] * 97.5, m["y"] * 97.5, (m["off"] + 8) / 1.3) for m in team], WIDE if me["lost"] else (me["off"] + 8) / 1.3).items()] if team and mine else []
        known = []
        for m, s in sorted(pairs, key=lambda p: p[0]["off"]):           # the one who knows best first
            old, key = self._beside.get(m["id"]), (now, s[1], s[0])
            self._beside[m["id"]] = key
            if not old or now - old[0] > 6 or abs(s[1] - old[1]) > 14 * (now - old[0]) + 4:
                known.append(s)                         # a number alone may be misread: the next one has to go with it
                continue
            if t.live()["lost"] and not m["lost"] and m["off"] <= 150:           # you could be anywhere, they are not: start from them
                t.hint(m["x"] - s[4], m["y"] - s[5], now, m["off"] + 5)
            if m["lost"] or t.beside(m["x"], m["y"], s[1], s[2], s[3], m["off"], now):
                g = t.live()
                if not g["lost"]:
                    self.sighted(m["id"], g["x"] + s[4], g["y"] + s[5], round(max(3, s[1] * radians(s[3])) + min(g["off"], 400)), now)
                known.append(s)
        me = t.live()
        if not me["lost"]:
            self.friends.see((me["x"], me["y"]), heading, [(me["x"] + s[4], me["y"] + s[5], me["off"] + max(3, s[1] * radians(s[3])), s[0], s[1]) for s in spots if s not in known], now)

    def company_on_map(self, frame, mates, now):
        """Everyone of your faction on the open map, where the game draws them."""
        if self._scale:
            s, (y0, y1, x0, x1) = self._scale, mapread.MAP_BOX
            x, y = sorted((s["ax"] * x0 + s["bx"], s["ax"] * x1 + s["bx"])), sorted((s["ay"] * y0 + s["by"], s["ay"] * y1 + s["by"]))
            self.friends.on_map(mapread.places(mapread.blues(frame), s), "blue", now, (*x, *y))
            team = self.mates(now)
            self.friends.on_map([p for p in mates if not any(m["x"] is not None and hypot(p[0] - m["x"], p[1] - m["y"]) * 97.5 < 2 * m["off"] + 100 for m in team)], "green", now, (*x, *y))

    def reader(self):
        """The one text reader: both threads that read share it, for it takes about 90 MB."""
        with self._reader:
            if self.ocr is None:
                from .ocr import Ocr
                self.ocr = Ocr(threads=2)
        return self.ocr

    def items_seen(self):
        """Reads names off the screen on its own, so the dot never waits for it."""
        while not self.stop_flag.wait(.12):
            shot, self._shot = self._shot, None
            strip, self._mark_shot = self._mark_shot, None
            small, self._mini_shot = self._mini_shot, None
            if small:
                try:
                    self.small_map(*small)
                except Exception as e:
                    self.fault(e)
                    self.stop_flag.wait(1)
            if strip and marks.squares(strip[1]):
                try:
                    seen = marks.friends(self.reader(), strip[1], self.near_by(strip[0]))
                    self.company(strip[0], strip[2], seen, marks.rest(seen, strip[1], strip[2], hud.STEP))
                except Exception as e:
                    self.fault(e)
            elif strip:
                self.company(strip[0], strip[2], [])
            if strip and marks.boxes(strip[1]):
                try:
                    ocr = self.reader()
                    self.marked(ocr, *strip)
                except Exception as e:
                    self.fault(e)
                    self.stop_flag.wait(1)
            if self._after:
                try:
                    ocr = self.reader()
                    self.lost_quests(ocr, *self._after.popleft())
                except Exception as e:
                    self.fault(e)
                    self.stop_flag.wait(1)
            air, self._air_shot = self._air_shot, None
            full, self._full = self._full, None
            if full:
                try:
                    ocr = self.reader()
                    self.message(ocr, *full)
                except Exception as e:
                    self.fault(e)
                    self.stop_flag.wait(1)
            if air:
                try:
                    ocr = self.reader()
                    self.ordered(ocr, *air)
                except Exception as e:
                    self.fault(e)
                    self.stop_flag.wait(1)
            if shot:
                try:
                    ocr = self.reader()
                    self.item_look(ocr, *shot)
                except Exception as e:
                    self.fault(e)
                    self.stop_flag.wait(1)

    def steps_on_map(self, frame, now):
        """The map marks what is done and what comes next, every time you open it."""
        if not self._scale:
            return
        seen = mapread.task_marks(frame)
        done, todo = (mapread.places(l, self._scale) for l in seen)
        self.quests_on_map(frame, now, seen[1])
        if done or todo:
            with self.state.lock:
                on = [t for t in self.state.d["tasks"] if self.state.status(t) == "active" and t in self.guide["tasks"]]
            steps = [dict(s, task=t) for t in on for s in self.steps_of(t) if "x" in s]
            self.progress.map(steps, done, todo, max(.15, 4 * abs(self._scale["ax"])), now)

    def quests_on_map(self, frame, now, todo=None):
        """Which quests you have and which you could take, from the marks, so you never have to open Tasks for it."""
        if now - self._quests_at < 1.5 or questmap.covered(frame):
            return
        self._quests_at, st = now, self.state
        quests = self.quest_places()
        with st.lock:
            known = {t: v["status"] for t, v in st.d["tasks"].items()}
            pos = st.d["position"]
            covers = [(o["x"], o["y"]) for o in st.d["outposts"].values()] + [(f["x"], f["y"]) for f in st.d["fights"] if now - f["last"] < 600] + ([(pos["x"], pos["y"])] if pos else [])
        covers += [(z["x"], z["y"] + up) for z in self.guide["lz"] for up in (0, .4)] + ([tuple(base)] if (base := st.d["places"].get("base")) else [])
        st.see_map(*questmap.tell(questmap.marks(frame, todo), self._scale, quests, known, covers), now)

    def map_lists(self, ocr, frame, now, anew=False):
        """The long-term contracts and hideout tasks on the left of the map: a few looks each time you open it."""
        if not anew and (now - self._lists_at < 1.5 or self._lists_n >= 4 and now - self._lists_at < 20):
            return
        self._lists_n = self._lists_n + 1 if now - self._lists_at < 20 else 1
        self._lists_at = now
        kind = {t: "contracts" if v["type"] == "Long Term Contract" else "hideout" for t, v in self.guide["tasks"].items() if v["type"] == "Long Term Contract" or v["region"] == "Hideout"}
        rows = readers.lines(ocr, frame, readers.MAP_LISTS)
        if anew:
            self.state.see_tasks(readers.read_task_list([r for r in rows if r["y2"] < readers.MAP_TASKS[1]], self.matcher, self.state.d["faction"]), now)
        lists = readers.read_map_lists(rows, self.matcher, self.state.d["faction"])
        for found, *_ in lists.values():
            self.state.see_tasks(found, now)
        if self.state.see_lists(lists, kind, now):
            self.state.save()

    def panel_on_map(self, frame, now):
        """A quest you clicked on the map: the same panel with boxes as on the Tasks screen."""
        y0, y1, x0, x1 = readers.PANEL_TITLE
        who = self.matcher, self.state.d["faction"], self.regions
        if any(r["t"].isupper() and self.matcher.find(r["t"], who[1], None) for r in readers.lines(self.ocr, frame, (y0, y1, x0, x1))):
            panel = readers.read_task_panel(readers.lines(self.ocr, frame, readers.TASK_PANEL), *who, frame=frame)
            if panel:
                self.state.see_panel(panel, now)
                self.progress.panel(panel["task"], self.own_words(panel), now, self.steps_of(panel["task"]))

    def own_words(self, panel):
        """The steps as the guide writes them, so a letter read wrong does not matter."""
        from rapidfuzz import fuzz, process
        t = panel["task"]
        known = {s["text"] for s in self.steps_of(t)}
        out = []
        for text, box in panel["boxes"]:
            hit = known and process.extractOne(text, known, scorer=fuzz.ratio, score_cutoff=85)
            if hit:
                out.append((hit[0], box))
        return out

    def lost_quests(self, ocr, now, frame):
        """The screens you click through after you died: the quests they name have failed."""
        rows = readers.lines(ocr, frame, (0, frame.shape[0], 0, frame.shape[1]))
        with self.state.lock:
            active = {t for t in self.state.d["tasks"] if self.state.status(t) == "active"}
        lost = readers.read_failed(rows, self.matcher, self.state.d["faction"], active)
        if lost:
            self.state.see_tasks({t: "failed" for t in lost}, now)
            self.state.save()
        if lost or any("fail" in r["t"].lower() for r in rows):          # kept on this PC, to learn what this screen looks like
            self.notes_dir.mkdir(parents=True, exist_ok=True)
            if len(list(self.notes_dir.glob("dead_*.jpg"))) < 60:
                cv2.imwrite(str(self.notes_dir / f"dead_{int(now * 10)}_{len(lost)}.jpg"), frame, [1, 85])
        return lost

    def message(self, ocr, now, part):
        """The box at the bottom right: is it about a step of your quests?"""
        big = cv2.resize(part, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
        rows = readers.lines(ocr, big, (0, big.shape[0], 0, big.shape[1]))
        said = " / ".join(progress.plain(r["t"]) for r in rows)           # the dots at the end are read as two, then as three
        if not rows or now - self._said.get(said, 0) < 20:
            return
        self._said = {k: t for k, t in self._said.items() if now - t < 20} | {said: now}
        every = {v["name"] for v in self.guide["tasks"].values()}
        names = {t: (v["name"], self.steps_of(t)) for t, v in self.guide["tasks"].items() if self.state.status(t) == "active"}
        done, failed = progress.toast(rows, names, every), progress.toast_failed(rows, names, every)
        if not done and not failed and any(progress.WORDS.search(r["t"]) for r in rows):        # about a quest nobody saw you take: the game says that you have it
            names = {t: (v["name"], self.steps_of(t)) for t, v in self.guide["tasks"].items() if t not in names and self.matcher.find(v["name"], self.state.d["faction"]) == t}
            done, failed = progress.toast(rows, names, every), progress.toast_failed(rows, names, every)
            self.state.see_tasks({g["task"]: "active" for g in done}, now)
        for t in failed:
            self.state.see_tasks({t: "failed"}, now)
        for g in done:
            if g.get("whole"):
                self.progress.complete(g["task"], now)
            elif not g.get("twin"):
                self.progress.mark(g, "notice", now)
            elif now - self._twin.get((g["task"], g["text"]), 0) > 12:             # else it is the same message, read a bit differently
                if one := self.progress.which(g, names[g["task"]][1], self.track.guess()):
                    self._twin[g["task"], g["text"]] = now
                    self.progress.mark(one, "notice", now)
                    for s in names[g["task"]][1]:       # a message before this one was missed: the game opens them one after another
                        if s.get("twin") and s["text"] == one["text"] and s["n"] in one.get("after", ()) and not self.progress.done(dict(s, task=g["task"])):
                            self.progress.mark(dict(s, task=g["task"]), "after", now)
        if done or any(progress.WORDS.search(r["t"]) for r in rows) and not any(progress.PLACE.search(r["t"]) for r in rows):        # kept on this PC, to learn what else it can say
            self.notes_dir.mkdir(parents=True, exist_ok=True)
            if len(list(self.notes_dir.glob("*.jpg"))) < 200:
                cv2.imwrite(str(self.notes_dir / f"{int(now)}{'_done' if done else ''}.jpg"), part, [1, 88])

    def ordered(self, ocr, now, part):
        """The map is open: is a helicopter on its way to you? Its line stands there from the moment you order."""
        if now - self._air_at < (2.5 if self.order else .4):
            return
        self._air_at = now
        a = mapread.read_air(ocr, part)
        if a and a["on"] and (o := self.coming(now)) and self.destination(a["to"] or "") == o["to"]:
            self.took_off(now + a["left"] - self.takes(o), o)       # you saw nothing of it leaving, but your map says so
            return
        if not a or a["on"]:                            # called off, or it already flew
            self._no_line += 1
            if self._no_line >= 2:
                self.order = None
                if not a:
                    self.told_order = None
            return
        self._no_line = 0
        if a["waits"] and a["to"] and a["pickup"]:
            to, pick = self.destination(a["to"]), self.destination(a["pickup"])
            if to and pick and to[0] != pick[0]:
                self.order = self.told_order = {"from": pick, "to": to, "pickup": now + a["left"], "at": now}
                g = self.track.guess(now)               # just back from the dead: you wait where it picks you up
                if now - self._reborn < 900 and (not g or g["lost"] or flight.metres((g["x"], g["y"]), pick[1:]) > 500):
                    self.moved(pick[1:], now, 150)
                self._reborn = 0

    def coming(self, now=None):
        """The helicopter you may get on: yours, or one a teammate ordered. None when there is none."""
        o = self.order or self.mate_order()
        return o if o and not self.track.flight and not self.away and (now or time.time()) < o["pickup"] + flight.LATE else None

    def telling(self):
        """What your team hears about it. A little longer than it matters to you, so nobody misses it on board."""
        o = self.told_order
        return (o["from"][0], o["to"][0], o["pickup"]) if o and time.time() < o["pickup"] + flight.LATE else None

    def takes(self, o):
        return flight.seconds(o["from"][1:], o["to"][1:], self.state.d.get("pace", ()))

    def took_off(self, at, o, menu=False):
        self.track.fly(*o["from"][1:], at, self.takes(o), o["to"], guess=True)
        self.order = self._takeoff = None
        self._by_menu = o if menu else None

    def left_camp(self, now, camp):
        """You sat in a menu while the helicopter left: outside base camp the menu has fewer tabs."""
        if camp is None:
            return
        if self._camp[0] != camp or now - self._camp[2] > 1:
            self._camp = camp, now, now
        self._camp = camp, self._camp[1], now
        steady = now - self._camp[1]
        o = self.coming(now)
        if o and not camp and steady >= 1 and o["from"][0] == "Base Camp" and now > o["pickup"] - flight.EARLY:
            self.took_off(now, o, True)
        elif camp and steady >= 3 and self._by_menu and self.track.flight:      # you did not get on after all
            (_, x, y), self._by_menu = self._by_menu["from"], None
            self.track.hint(x, y, now, 60)
        elif camp and steady >= 3 and not self.away and not self.track.flight:
            # All seven tabs: you are in base camp, or at an outpost of yours. Close to an outpost it is that one,
            # but a lost dot says nothing: you may have flown home since.
            base, g = self.state.d["places"].get("base"), self.track.guess(now)
            known = g and not g["lost"] and g["since"] > self.state.d.get("left", 0)
            post = g and not g["lost"] and any(flight.metres((g["x"], g["y"]), (o["x"], o["y"])) < 300 + min(g["off"], 300) for o in list(self.state.d["outposts"].values()))
            if base and not post and (not known or flight.metres((g["x"], g["y"]), tuple(base)) > 1000):
                self.moved(tuple(base), now, 100)

    def boarding(self, now, view, heading, move):
        """Notices that the helicopter left with you."""
        o = self.coming(now)
        if self.track.flight and now - self.track.flight["at"] < 400 or o and now > o["pickup"] - 5:
            self.flights.keep(now, view, heading=heading and round(heading, 1), move=move and [None if v is None else round(v, 2) for v in move], flying=bool(self.track.flight))
        g = self.track.guess(now)
        if not o or now < o["pickup"] - flight.EARLY or not g or g["lost"] or flight.metres((g["x"], g["y"]), o["from"][1:]) > 150 + g["off"]:
            self._takeoff = None
            return
        way = flight.bearing(o["from"][1:], o["to"][1:])
        if not self._takeoff or self._takeoff.way != way:
            self._takeoff = flight.Takeoff(way)
        if move is None or heading is None or move[2] <= .35:          # not measured well enough to say anything
            return
        left = self._takeoff.feed(now, (heading + move[0]) % 360 if move[1] > MOVING else None)
        if left:
            self.took_off(left, o)
            self.flights.note(t=round(now, 2), left=round(left, 2), order=[o["from"][0], o["to"][0]])

    def paper(self, ocr, now, frame, prompt):
        """A paper you point at or have open: the code on it, and the door it is for."""
        p = self.papers
        with self.state.lock:
            active = {t for t in self.state.d["tasks"] if self.state.status(t) == "active"}
        row = p.look(ocr, frame, now, active, prompt) if p.waiting(now) and self.tab is None else p.end(now, active)
        if row:
            self.noted(row)

    def item_look(self, ocr, now, frame, walking):
        open_ = walking and loot.prompt_open(frame)
        if self.papers.now and not open_:
            self.paper(ocr, now, frame, False)
            if walking:
                return
        if walking:                                     # the game view, with a prompt open
            y0, y1, x0, x1 = loot.PROMPT
            crop = frame[y0:y0 + 40, x0:x1].min(axis=2) > 150            # the white name: read again only when it changes
            old = self._named
            if old[1] is not None and now - old[0] < 4 and (crop != old[1]).mean() < .004:
                if self.papers.now and now - self.papers.now["at"] < 4:
                    self.papers.still(now)
                    self._named = (now, old[1])
                    return self.paper(ocr, now, frame, True)
                if self.finds.look and now - old[0] < 1:
                    self.finds.look["at"] = now
                    self._named = (now, old[1])
                    return
            got = loot.read_prompt(ocr, frame)
            self._named = (now, crop)
            if got and "Read" in got[1]:
                self.papers.point(got[0], self.track.guess(), now)
                if "Take" not in got[1]:
                    return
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
            self._open[2] = self._open[2] or bool(r["scale"])
            self.pinned(frame)
            self.steps_on_map(frame, now)
            self.panel_on_map(frame, now)
            if r["mates"]:
                self.squad(r["mates"], now)
            self.company_on_map(frame, r["mates"], now)
            if r["position"]:
                st.see_position(r["position"], now)
                self.practice.note(t=round(now, 2), fix=r["position"], guess=self.track.guess())
                self.track.fix(*r["position"], now)
                self.scan.fix(now, r["position"])
            flight = None if r["position"] else self.flying(frame, now)
            self.map_lists(self.ocr, frame, now, True)
            rows = readers.lines(self.ocr, frame, readers.MAP_VIEW)
            st.d["faction"] = st.d["faction"] or readers.read_faction(rows)
            places = readers.read_places(rows, r["scale"], self.guide["lz"], self.regions, frame)
            own = lambda p: match.own_base(p.get("base"), st.d["faction"], self.guide["regions"])
            if not own(places):
                places["base"] = None
            st.see_places(places)
            if not own(st.d["places"]):
                st.d["places"]["base"] = None
            if flight and self.track.flight and not self.track.flight["to"]:     # this same look may show where home is
                self.track.fly(*flight[:4], self.destination(flight[4]))
            st.see_outposts(readers.read_outposts(frame, rows, r["scale"], self.not_outposts), now)
            self.fights(frame, now)
        elif tab == "tasks":
            who = self.matcher, st.d["faction"], self.regions
            self.listed(readers.lines(self.ocr, frame, readers.TASK_LIST), now)
            panel = readers.read_task_panel(readers.lines(self.ocr, frame, readers.TASK_PANEL), *who, frame=frame)
            if panel:
                st.see_panel(panel, now)
                self.progress.panel(panel['task'], self.own_words(panel), now, self.steps_of(panel['task']))
            self.sample(tab, frame)
        elif tab == "character" and readers.locker_open(frame):
            items, _ = readers.read_locker(self.ocr, frame, self.items)
            if items:
                st.see_locker(readers.scroll_spot(frame), items, now)
                for k in items.keys() & self.key_items.keys():      # a key that leaves the locker is mostly in a bag, not gone
                    st.own_key(k, True, "seen", now)
        elif tab == "hideout":
            card = readers.read_station(readers.lines(self.ocr, frame, readers.STATION), self.parts, self.stations)
            if card:
                st.see_station(card, now)
            self.sample(tab, frame)
        elif tab == "vendors":
            self.sample(tab, frame)

    def listed(self, rows, now):
        """One view of the list on the Tasks screen."""
        st = self.state
        who = self.matcher, st.d["faction"], self.regions
        found = readers.read_tasks_tab(rows, *who)
        view, mine = readers.read_task_view(rows, *who), st.on_list()
        mine = mine | {t for g in view["groups"] for t in g[2]}
        # A quest can stand among the finished ones from last time, and among yours again. So an old row there ends nothing you
        # have, unless you died since it was last seen; a list read from top to end lets go of the others (see_list).
        with st.lock:
            have = {t for t in found if st.status(t) == "active" and t not in st.d["doubt"]}
        st.see_tasks({t: s for t, s in found.items() if s not in ("done", "failed") or t not in mine and t not in have}, now)
        if found:                           # a bright line in the game can look like this tab for a moment
            st.d["tasks_read"] = now
            self._open[2] = True
        st.see_list(view, {t: v["region"] for t, v in self.guide["tasks"].items()}, now)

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
        to = self.destination(trip[0])
        self.track.fly(*at, now, trip[1], to)
        self._by_menu = None                            # your map says so: no doubt about it any more
        self.order = None
        fast = to and flight.pace(at, to[1:], trip[1])
        if fast:                                        # how fast yours really fly
            self.state.d["pace"] = [*self.state.d.get("pace", []), fast][-15:]
            self.flights.note(t=round(now, 2), seen=at, to=to[0], left=trip[1])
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
