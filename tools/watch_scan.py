"""Watches a scan while it runs: one line per thing worth knowing, and the
latest picture on the Live testing page. Ends when the scan is stopped."""
import json
import sys
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gzwhelper import live          # noqa: E402


def state():
    try:
        return json.loads(urllib.request.urlopen("http://127.0.0.1:8791/state", timeout=4).read())
    except (OSError, ValueError):
        return None


def tell(text):
    print(text, flush=True)
    live.say(text)


def overlap(a, b, orb=cv2.ORB_create(1500), bf=cv2.BFMatcher(cv2.NORM_HAMMING)):
    """How many points two pictures share: too few and the 3D breaks there."""
    a, b = (cv2.resize(i, (640, 360))[50:260] for i in (a, b))          # leave out the compass row and the weapon
    (ka, da), (kb, db) = orb.detectAndCompute(a, None), orb.detectAndCompute(b, None)
    if da is None or db is None or min(len(ka), len(kb)) < 20:
        return 0
    good = [m[0] for m in bf.knnMatch(da, db, k=2) if len(m) == 2 and m[0].distance < .75 * m[1].distance]
    if len(good) < 8:
        return len(good)
    F, ok = cv2.findFundamentalMat(np.float32([ka[m.queryIdx].pt for m in good]), np.float32([kb[m.trainIdx].pt for m in good]), cv2.FM_RANSAC, 2)
    return int(ok.sum()) if ok is not None else 0


def main():
    began = time.time()
    tell("Watching. Waiting for Scan to be pressed")
    while not ((s := state()) and s["scan"]["on"]):
        if time.time() - began > 3000:
            return tell("No scan was started in 50 minutes, stopped watching")
        time.sleep(1)
    live.step(4, "running", "Scanning now")
    folder = max((ROOT / "data/scans").iterdir(), key=lambda f: f.stat().st_mtime)
    tell(f"Scan started: {folder.name}")
    pos = 0
    rows, shared, dark, last_pic, said, summary, weak, none_since = [], [], [], None, {}, time.time(), 0, time.time()

    def once(key, text, gap=25):
        if time.time() - said.get(key, 0) > gap:
            said[key] = time.time()
            tell(text)
    while True:
        s = state()
        log = folder / "log.jsonl"
        new = []
        if log.is_file():
            with open(log, encoding="utf8") as f:
                f.seek(pos)
                for line in iter(f.readline, ""):
                    if not line.endswith("\n"):
                        break
                    pos = f.tell()
                    new.append(json.loads(line))
        for r in new:
            rows.append(r)
            if "fix" in r:
                tell(f"Map check: true spot {r['fix'][0]:.2f}, {r['fix'][1]:.2f}")
        pics = [r for r in new if "pic" in r]
        if pics:
            none_since = time.time()
        elif s and s["scan"]["on"] and time.time() - none_since > 20:
            once("none", f"No new pictures for {time.time() - none_since:.0f} s (standing still, or a menu is open: {s['tab']})")
        for r in pics[-6:]:                         # keep up even if pictures arrive faster than this checks them
            img = cv2.imread(str(folder / r["pic"]))
            if img is None:
                continue
            dark.append(float(np.percentile(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 70)))
            if last_pic is not None:
                n = overlap(last_pic, img)
                shared.append(n)
                weak = weak + 1 if n < 25 else 0
                if weak >= 4:
                    once("weak", f"Pictures not joining up near {r['pic']} (only {n} shared points): turning too fast, too dark or facing a bare wall")
            last_pic = img
            if np.mean(dark[-8:]) < 22:
                once("dark", f"Very dark around {r['pic']}")
        if pics and last_pic is not None:
            live.picture(last_pic, f"Your scan now: picture {pics[-1]['pic'][:5]}")
        if time.time() - summary > 45:
            summary = time.time()
            n = [r for r in rows if "pic" in r]
            tell(f"{len(n)} pictures, {sum('fix' in r for r in rows)} map checks, joins typical {np.median(shared[-60:]) if shared else 0:.0f} points, "
                 f"weak {sum(x < 25 for x in shared)} of {len(shared)}, brightness {np.mean(dark[-20:]) if dark else 0:.0f}, spot {n[-1]['at'] if n else None}")
        if s and not s["scan"]["on"] and not new:
            break
        time.sleep(.8)
    n = [r for r in rows if "pic" in r]
    live.step(4, "passed", f"{len(n)} pictures")
    tell(f"SCAN STOPPED: {len(n)} pictures, {sum('fix' in r for r in rows)} map checks, weak joins {sum(x < 25 for x in shared)} of {len(shared)}, folder {folder}")


if __name__ == "__main__":
    main()
