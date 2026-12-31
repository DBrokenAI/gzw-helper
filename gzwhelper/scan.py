"""Records a walk so the place can be rebuilt in 3D afterwards.

Colour pictures of the game view, each with your heading and estimated spot.
Opening the in-game map during a walk stores the true spot, which is what
lines the finished 3D up with the map. Only runs while Scan is switched on.
"""
import json
import queue
import threading
import time

import cv2

LIMIT = 3 * 1024 ** 3
EVERY = .25             # one picture per quarter second, the sharpest of them


class Scan:
    def __init__(self, folder):
        self.home, self.dir = folder, None
        self.size = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) if folder.is_dir() else 0
        self.lock, self.jobs = threading.Lock(), queue.Queue(maxsize=12)
        self._reset()
        threading.Thread(target=self._write, daemon=True).start()

    def _reset(self):
        self.pictures = self.fixes = self.fast = 0
        self.began = self.slot = 0.0
        self.best = self.last = None

    def switch(self, on, now=None):
        with self.lock:
            now = now or time.time()
            if on and not self.dir and self.size < LIMIT:
                self._reset()
                self.began = now
                self.dir = self.home / time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
                self.dir.mkdir(parents=True, exist_ok=True)
            elif not on and self.dir:
                self._flush()
                self.dir = None

    def see(self, now, frame, small, heading, rate, guess):
        """Called for every look at the game view, about ten a second."""
        with self.lock:
            if not self.dir:
                return
            sharp = float(cv2.Laplacian(small, cv2.CV_32F).var())
            if now - self.slot >= EVERY:
                self._flush()
                self.slot = now
            if self.best is None or sharp > self.best[0]:
                self.best = (sharp, frame, small, dict(t=round(now, 3), heading=heading, rate=rate, at=guess and [guess["x"], guess["y"], guess["off"]], sharp=round(sharp, 1)))

    def fix(self, now, position):
        """The in-game map just showed the true spot."""
        with self.lock:
            if self.dir:
                self.fixes += 1
                self._put((self.dir, None, {"t": round(now, 3), "fix": position}))

    def _flush(self):
        best, self.best = self.best, None
        if not best:
            return
        sharp, frame, small, row = best
        # Standing still adds nothing new.
        if self.last is not None and cv2.absdiff(small, self.last[1]).mean() < 2.2 and row["t"] - self.last[0] < 5:
            return
        turned = self.last and self.last[2] is not None and row["heading"] is not None and row["t"] > self.last[0] and \
            abs((row["heading"] - self.last[2] + 180) % 360 - 180) / (row["t"] - self.last[0])
        self.fast += bool(turned and turned > 110)
        self.last = (row["t"], small, row["heading"])
        self.pictures += 1
        self._put((self.dir, frame, dict(row, pic=f"{self.pictures:05d}.jpg")))

    def _put(self, job):
        try:
            self.jobs.put_nowait(job)
        except queue.Full:
            pass                    # the disk is busy: skip one rather than slow the game

    def _write(self):
        while True:
            folder, frame, row = self.jobs.get()
            try:
                if frame is not None:
                    data = cv2.imencode(".jpg", cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA), [1, 90])[1].tobytes()
                    (folder / row["pic"]).write_bytes(data)
                    self.size += len(data)
                with open(folder / "log.jsonl", "a", encoding="utf8") as f:
                    f.write(json.dumps(row) + "\n")
                if self.size >= LIMIT:
                    self.switch(False)
            except OSError:
                pass
            finally:
                self.jobs.task_done()

    def view(self):
        return {"on": bool(self.dir), "pictures": self.pictures, "fixes": self.fixes, "seconds": round(time.time() - self.began) if self.dir else 0,
                "mb": round(self.size / 1048576), "full": self.size >= LIMIT, "fast": self.pictures > 40 and self.fast > .2 * self.pictures}
