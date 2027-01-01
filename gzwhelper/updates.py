"""Keeps the helper current: new quest and loot data after a game patch, and word
of a new version of the program. A glance a minute asks only for the number of the
newest version, without loading a page; the rest is read when that changed. It says
nothing about you: it only reads public pages."""
import json
import re
import shutil
import threading
import time

from . import build_data
from .paths import HOME
from .source import Problem, Source
from .upgrade import Upgrade

LATEST = "https://api.github.com/repos/DBrokenAI/gzw-helper/releases/latest"
PAGE = "https://github.com/DBrokenAI/gzw-helper/releases/latest"
DAY = 86400
GLANCE, HOUR = 60, 3600
WEB = None


def numbers(version):
    return tuple(int(n) for n in re.findall(r"\d+", version or "")[:3])


def latest():
    """The number of the newest version: GitHub's short link points to it, so there is no page to load."""
    global WEB
    if not WEB:
        import requests
        WEB = requests.Session()        # kept: setting up a secure line anew is nearly all the work of a glance
    r = WEB.head(PAGE, headers=build_data.UA, timeout=15, allow_redirects=False)
    r.raise_for_status()
    m = re.search(r"/releases/tag/v?(\d+(?:\.\d+){1,2})$", r.headers.get("Location", ""))
    return m and m[1]


def newer(mine):
    """The latest version on offer and its .exe, if it is newer than this one."""
    import requests
    r = requests.get(LATEST, headers=build_data.UA, timeout=20)
    r.raise_for_status()
    d = r.json()
    tag = str(d.get("tag_name", ""))
    if re.fullmatch(r"v?\d+(\.\d+){1,2}", tag) and numbers(tag) > numbers(mine):
        return tag.lstrip("v"), next((a for a in d.get("assets", []) if a.get("name") == "Gray-Zone-helper.exe"), None)


def loot_build():
    """One small page tells which game build the public map data is from."""
    import requests
    r = requests.get(f"{build_data.ZONE}/locations/markers", params={"category": "landing_zones"}, headers=build_data.UA, timeout=30)
    r.raise_for_status()
    return r.json().get("build") or ""


def same(a, b):
    skip = ("built",)
    return json.dumps({k: v for k, v in a.items() if k not in skip}, sort_keys=True) == json.dumps({k: v for k, v in b.items() if k not in skip}, sort_keys=True)


class Updates(threading.Thread):
    def __init__(self, handle, version, home=HOME, newer=newer, build=loot_build, refresh=build_data.refresh, latest=latest):
        super().__init__(daemon=True)
        self.handle, self.version, self.data = handle, version, home / "data"
        self.newer, self.build, self.refresh, self.latest = newer, build, refresh, latest
        self.asked, self.again, self.looked, self.wait = None, 0, None, GLANCE
        self.offer, self.stop_flag, self.upgrade = None, threading.Event(), Upgrade(version, home=home)
        try:
            self.d = json.loads((self.data / "updates.json").read_text("utf8"))
        except (OSError, ValueError):
            self.d = {}

    def take(self, source=None):
        """You pressed Update: gets the new version now, if it is not here yet. Afterwards the helper can restart."""
        up = self.upgrade
        if up.ready():
            return
        if not self.offer:
            raise Problem("This is already the newest version.")
        up.hurry = True                     # also speeds up a download that is already under way
        try:
            with up.lock:
                if up.ready():
                    return
                if not up.on:
                    return (source or Source()).take(self.offer)
                found = self.newer(self.version)
                if not found or not found[1]:
                    raise Problem("The file is not on GitHub yet. Try again in a few minutes.")
                up.fetch(*found)
        except (OSError, ValueError) as e:
            print("update:", e)
            raise Problem("The download did not work. Try again in a moment.") from e
        finally:
            up.hurry = False

    def view(self):
        ready = self.upgrade.ready()
        return {"offer": self.offer, "ready": ready and ready["version"], "checked": self.d.get("checked"), "changed": self.d.get("changed")}

    def run(self):
        wait = 5
        while not self.stop_flag.wait(wait):
            wait = self.program(time.time())
            if self.looked is None or time.time() - self.looked >= HOUR:
                self.looked = time.time()
                try:
                    self.look()
                except Exception as e:
                    print("data check:", e)

    def program(self, now):
        """A glance at the newest version, and only for a new one the details and the file. Returns how long to wait."""
        try:
            tag = self.latest()
            self.wait = GLANCE
        except Exception as e:              # offline, or GitHub wants fewer questions: ask less and less often
            print("version check:", e)
            self.wait = min(2 * self.wait, HOUR / 4)
            return self.wait
        if tag and numbers(tag) <= numbers(self.version):
            self.offer = None
        elif tag != self.asked or now >= self.again:        # without a number: the long way, once an hour
            self.asked, self.again = tag, now + HOUR        # a file that does not work is not fetched again every minute
            try:
                found = self.newer(self.version)
                self.offer = found and found[0]
                if found and found[1]:
                    self.upgrade.fetch(*found)
                elif tag:                   # the file is still on its way, or GitHub's answer is a minute old
                    self.again = now + 2 * GLANCE
            except Exception as e:
                print("version check:", e)
        return self.wait

    def look(self, now=None):
        """Once a day a glance, and everything once the game build changed or three days passed."""
        now = now or time.time()
        old = json.loads((self.data / "guide.json").read_text("utf8"))
        stale = old.get("form", 1) < build_data.FORM                       # from before the quests' own marks were used
        if now - self.d.get("checked", 0) < DAY and not stale:
            return False
        changed = False
        if stale or self.build() != old.get("loot_build") or now - self.d.get("full", 0) > 3 * DAY:
            keep = self.data / "guide.old.json"
            shutil.copyfile(self.data / "guide.json", keep)
            new = self.refresh()
            changed = not same(old, new)
            if changed:
                try:
                    self.handle.renew(self.stop_flag)
                except Exception:           # the new data does not work here: go on with the old
                    shutil.copyfile(keep, self.data / "guide.json")
                    raise
                self.d["changed"] = now
                build_data.pictures(new)
            self.d["full"] = now
        self.d["checked"] = now
        (self.data / "updates.json").write_text(json.dumps(self.d), "utf8")
        return changed
