"""Records your raids on this PC, only to test the tracker on real walks: every reading as numbers, and every four
seconds the two small grey views it was measured from. Off until you switch it on, and nothing of it ever leaves the PC."""
import json
import time

import cv2
import numpy as np

LIMIT, EVERY = 300 * 1024 * 1024, 4          # bytes in all, seconds between two pictures


class Practice:
    def __init__(self, folder):
        self.dir, self.flag = folder, folder / "on"
        self.size = sum(f.stat().st_size for f in folder.iterdir()) if folder.exists() else 0
        self.last, self.parts, self.wanted = 0.0, {}, self.flag.exists()

    @property
    def on(self):
        return self.wanted and self.size < LIMIT

    def switch(self, on):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.flag.touch() if on else self.flag.unlink(missing_ok=True)
        self.wanted = on

    def note(self, **row):
        if self.on:
            line = json.dumps(row, separators=(",", ":")) + "\n"
            with open(self.dir / f"{time.strftime('%Y%m%d')}.jsonl", "a", encoding="utf8", newline="\n") as f:
                f.write(line)
            self.size += len(line)

    def keep(self, now, a, b, frame, **row):
        """One measurement: the two views it came from, the compass, and the stance and stamina at the top left."""
        if not self.on:
            return
        if now - self.last >= EVERY:
            self.last = now
            row["pic"] = f"{int(now * 10)}"
            bar = np.zeros((190, 1280, 3), np.uint8)
            bar[:, :760], bar[:, 760:1000] = frame[10:200, 900:1660], frame[10:200, :240]
            self._save(row["pic"] + ".jpg", np.vstack([cv2.cvtColor(np.hstack([a, b]), cv2.COLOR_GRAY2BGR), bar]), 72)
        self.note(t=round(now, 2), **row)

    def part(self, now, name, img, every=10):
        """A piece of the picture at full size, now and then, to check a reading against."""
        if self.on and now - self.parts.get(name, 0) >= every:
            self.parts[name] = now
            self._save(f"{name}_{int(now * 10)}.jpg", img, 88)

    def _save(self, name, img, q):
        data = cv2.imencode(".jpg", img, [1, q])[1].tobytes()
        (self.dir / name).write_bytes(data)
        self.size += len(data)

    def view(self):
        return {"on": self.on, "mb": round(self.size / 1048576), "limit": LIMIT // 1048576, "full": self.size >= LIMIT}
