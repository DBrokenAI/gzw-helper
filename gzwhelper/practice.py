"""Keeps small pictures of the game view on this PC, only to tune the tracker."""
import json
import time

import cv2
import numpy as np

LIMIT = 300 * 1024 * 1024


class Practice:
    def __init__(self, folder):
        self.dir, self.flag = folder, folder / "off"
        folder.mkdir(parents=True, exist_ok=True)
        self.size = sum(f.stat().st_size for f in folder.iterdir())
        self.last = 0.0

    @property
    def on(self):
        return not self.flag.exists() and self.size < LIMIT

    def switch(self, on):
        self.flag.unlink(missing_ok=True) if on else self.flag.touch()

    def note(self, **row):
        if self.on:
            with open(self.dir / "log.jsonl", "a", encoding="utf8") as f:
                f.write(json.dumps(row) + "\n")

    def keep(self, now, a, b, frame, **row):
        """Once a second: two small grey views, the compass and the stance icon."""
        if not self.on or now - self.last < 1:
            return
        self.last = now
        name = f"{int(now * 10)}"
        bar = np.zeros((190, 1280, 3), np.uint8)
        bar[:, :760], bar[:, 760:1000] = frame[10:200, 900:1660], frame[10:200, :240]
        self._save(name + ".jpg", np.vstack([cv2.cvtColor(np.hstack([a, b]), cv2.COLOR_GRAY2BGR), bar]), 72)
        self.note(t=round(now, 2), pic=name, **row)

    def map(self, now, frame):
        """The map itself, while numbered pins were on the compass."""
        if self.on and len(list(self.dir.glob("map_*.jpg"))) < 12:
            self._save(f"map_{int(now)}.jpg", frame, 88)

    def _save(self, name, img, q):
        data = cv2.imencode(".jpg", img, [1, q])[1].tobytes()
        (self.dir / name).write_bytes(data)
        self.size += len(data)

    def view(self):
        return {"on": self.on, "mb": round(self.size / 1048576), "limit": LIMIT // 1048576, "full": self.size >= LIMIT}
