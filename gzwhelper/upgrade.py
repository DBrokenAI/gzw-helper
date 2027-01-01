"""Puts a new version of the .exe in place by itself.

It is fetched beside the data, checked against the checksum GitHub gives for it,
started once to see that it runs on this computer, and swapped in when the helper
opens or closes, never while you play. The version before stays until the new
one has opened."""
import ctypes
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from .paths import CODE, FROZEN, HOME

FILES = "https://github.com/DBrokenAI/gzw-helper/releases/download/"
ME = Path(sys.executable)
SPEED = 4e6                     # bytes a second at most while the game is open, so it keeps its connection


def playing():
    from .capture import find_game_window
    return bool(find_game_window())


def numbers(version):
    return tuple(int(n) for n in (version or "").split("."))


class Upgrade:
    def __init__(self, mine, exe=ME, home=HOME, frozen=FROZEN):
        self.mine, self.exe, self.on, self.restart = mine, Path(exe), frozen, False
        self.lock, self.hurry = threading.RLock(), False        # hurry: you pressed Update and are waiting for it
        self.dir = home / "data" / "update"
        self.new, self.note = self.dir / "new.exe", self.dir / "new.json"
        self.old = self.exe.with_name(self.exe.stem + ".old.exe")

    def ready(self):
        """The version that waits to be put in place."""
        try:
            d = json.loads(self.note.read_text("utf8"))
            if self.on and numbers(d["version"]) > numbers(self.mine) and self.new.stat().st_size == d["size"]:
                return d
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def fetch(self, version, asset, get=None, runs=None, playing=playing):
        """asset: what GitHub says about the file. True when it is ready."""
        with self.lock:
            return self._fetch(version, asset, get, runs, playing)

    def _fetch(self, version, asset, get, runs, playing):
        have = self.ready()
        if not self.on or have and have["version"] == version:
            return bool(have)
        url, size, digest = asset["browser_download_url"], asset["size"], str(asset.get("digest"))
        if not url.startswith(FILES) or not digest.startswith("sha256:") or not 1e6 < size < 1e9:
            raise ValueError("not a file to install")
        if not get:
            import requests
            from .build_data import UA
            get = lambda u: requests.get(u, headers=UA, timeout=30, stream=True)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.note.unlink(missing_ok=True)
        part, sha, n, t, slow, seen = self.dir / "part.exe", hashlib.sha256(), 0, time.time(), playing(), time.time()
        try:
            with get(url) as r, open(part, "wb") as f:
                r.raise_for_status()
                for block in r.iter_content(1 << 18):
                    f.write(block), sha.update(block)
                    n += len(block)
                    if n > size:
                        break
                    now = time.time()
                    if now - seen > 1:              # you may open the game meanwhile
                        slow, seen = playing(), now
                    if slow and not self.hurry:
                        time.sleep(max(0, len(block) / SPEED - (now - t)))
                    t = time.time()
            if n != size or "sha256:" + sha.hexdigest() != digest:
                raise ValueError("the file did not arrive whole")
            if not (runs or self.runs)(part):
                raise ValueError("the new version does not start on this computer")
            os.replace(part, self.new)
        finally:
            part.unlink(missing_ok=True)
        self.note.write_text(json.dumps({"version": version, "size": size, "digest": digest}), "utf8")
        return True

    def runs(self, exe):
        return subprocess.run([str(exe), "--hello"], env=self.env(), timeout=120, creationflags=0x4000).returncode == 0

    def env(self, **more):
        # Without this a one-file program started by another one looks for its parts in the wrong place.
        return {k: v for k, v in os.environ.items() if not k.startswith("_PYI")} | {"PYINSTALLER_RESET_ENVIRONMENT": "1"} | more

    def install(self, start=None):
        """Swaps the files and opens the new version. False: nothing to do, or it could not, and all is as it was."""
        d = self.ready()
        if not d:
            return False
        try:
            with open(self.new, "rb") as f:             # it lay on the disk for a while
                if "sha256:" + hashlib.file_digest(f, "sha256").hexdigest() != d["digest"]:
                    raise ValueError("the file changed")
            beside = self.exe.with_name(self.exe.stem + ".new.exe")
            try:
                import shutil
                shutil.copyfile(self.new, beside)       # perhaps from another disk; the swap itself is then instant
                self.old.unlink(missing_ok=True)
                os.replace(self.exe, self.old)          # Windows lets a running program be renamed, not overwritten
                try:
                    os.replace(beside, self.exe)
                except OSError:
                    os.replace(self.old, self.exe)
                    raise
            finally:
                beside.unlink(missing_ok=True)
            self.note.unlink(missing_ok=True)
            self.new.unlink(missing_ok=True)
        except (OSError, ValueError) as e:
            print("update:", e)
            if isinstance(e, ValueError):
                self.note.unlink(missing_ok=True)
            return False
        (start or self.start)()
        return True

    def start(self):
        subprocess.Popen([str(self.exe), *([] if self.on else ["-m", "gzwhelper.app"]), *sys.argv[1:]], cwd=None if self.on else CODE, env=self.env(GZW_AFTER=str(os.getpid())), close_fds=True)

    def opened(self):
        """This version runs, so the one before can go. Its last bit may still be closing."""
        if not self.on:
            return
        for _ in range(20):
            try:
                return self.old.unlink(missing_ok=True)
            except OSError:
                time.sleep(3)


def after():
    """Started by the version before: let it finish first."""
    pid = os.environ.pop("GZW_AFTER", "")
    if pid.isdigit():
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x100000, False, int(pid))
        if h:
            k.WaitForSingleObject(ctypes.c_void_p(h), 30000)
            k.CloseHandle(ctypes.c_void_p(h))
