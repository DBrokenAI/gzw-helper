"""Traces roofs on the overhead map with a general outlining model (SAM).

Run once per map version, with a Python that has torch and transformers:
  python -I tools/trace_roofs.py <windows.json> <out.json> [cpu|cuda]
windows.json is a list of [x0, y0, size] squares in map-picture pixels.
"""
import json
import sys
import time
from pathlib import Path


import cv2
import numpy as np
import torch
from transformers import SamModel, SamProcessor

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gzwhelper import live          # noqa: E402  shows progress on the Live testing page


def main(windows, out, device="cpu"):
    torch.set_num_threads(3)          # a game may be running beside this
    big = cv2.vconcat([cv2.hconcat([cv2.imread(str(ROOT / f"data/map/t{i}_{j}.jpg")) for i in range(8)]) for j in range(4)])
    name = "facebook/sam-vit-base"
    model, proc = SamModel.from_pretrained(name).to(device).eval(), SamProcessor.from_pretrained(name)
    a = np.array(json.loads((ROOT / "data/map/align.json").read_text())["affine"])
    guide = json.loads((ROOT / "data/guide.json").read_text("utf8"))
    loot = np.array([a @ [b["x"], b["y"], 1] for b in guide["loot"]])
    found = []
    todo = json.loads(Path(windows).read_text())
    total = len(todo)
    for n, (x0, y0, size) in enumerate(todo):
        live.step(2, "running", f"Square {n + 1} of {total}")
        t = time.time()
        img = cv2.resize(big[y0:y0 + size, x0:x0 + size], (1024, 1024), interpolation=cv2.INTER_CUBIC)
        k = size / 1024
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        green = cv2.inRange(hsv, (30, 45, 0), (95, 255, 255)) > 0
        g = np.arange(20, 1024, 41)
        pts = [[float(a), float(b)] for b in g for a in g if not green[max(0, b - 3):b + 4, max(0, a - 3):a + 4].mean() > .5]
        near = (loot - [x0, y0]) / k
        pts = [p.tolist() for p in near[((near > 4) & (near < 1020)).all(1)]] + pts       # chests first: they usually have a roof over them
        done, asked = np.zeros((1024, 1024), np.uint8), 0
        inp = proc(img[:, :, ::-1].copy(), return_tensors="pt").to(device)
        with torch.no_grad():
            emb = model.get_image_embeddings(inp["pixel_values"])
            i = -32
            while pts:
                i += 32
                batch = []                          # skip spots already under a good outline
                while pts and len(batch) < 32:
                    a, b = pts.pop(0)
                    if not done[int(b), int(a)] and all(abs(a - c) + abs(b - d) > 14 for c, d in batch):
                        batch.append([a, b])
                if not batch:
                    break
                asked += len(batch)
                if i % 64 == 0:
                    show = img.copy()
                    for r in found:
                        cv2.polylines(show, [((np.array(r["shape"]) - [x0, y0]) / k).astype(int)], True, (0, 255, 255), 1, cv2.LINE_AA)
                    for a, b in batch:
                        cv2.circle(show, (int(a), int(b)), 3, (60, 60, 255), -1, cv2.LINE_AA)
                    live.picture(show, f"Square {n + 1} of {total}: yellow is a roof it found, red is where it is looking now")
                p = torch.tensor(batch, dtype=torch.float32, device=device)[None, :, None, :]
                r = model(image_embeddings=emb, input_points=p, multimask_output=True)
                score, low = r.iou_scores[0].cpu().numpy(), r.pred_masks[0].cpu().numpy()
                for q in range(low.shape[0]):
                    for m in range(3):
                        if score[q, m] < .86:
                            continue
                        lm = low[q, m]
                        steady = (lm > 1).sum() / max((lm > -1).sum(), 1)
                        area = (lm > 0).sum() * (size / 256) ** 2 * 3.81        # square metres
                        if steady < .85 or not 18 < area < 9000:
                            continue
                        full = (cv2.resize(lm, (1024, 1024), interpolation=cv2.INTER_LINEAR) > 0).astype(np.uint8)
                        c = max(cv2.findContours(full, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0], key=cv2.contourArea)
                        if c[:, 0].min() < 3 or c[:, 0].max() > 1020:
                            continue
                        a = cv2.contourArea(c)
                        w, h = cv2.minAreaRect(c)[1]
                        leafy = float(green[full > 0].mean())
                        if a / max(w * h, 1) < .62 or a / max(cv2.contourArea(cv2.convexHull(c)), 1) < .75 or leafy > .35 or min(w, h) < 6:
                            continue
                        if score[q, m] * steady > .88 and a / (w * h) > .72 and a * k * k * 3.81 < 2500:
                            cv2.fillPoly(done, [c], 1)
                        c = cv2.approxPolyDP(c, 3, True)[:, 0] * k + [x0, y0]
                        found.append({"score": round(float(score[q, m] * steady), 3), "area": round(float(a * k * k * 3.81)), "box": round(a / (w * h), 2),
                                      "leafy": round(leafy, 2), "shape": np.round(c, 1).tolist()})
        print(n, "points", asked, "found so far", len(found), "seconds", round(time.time() - t, 1), flush=True)
        Path(out).write_text(json.dumps(found))
        live.say(f"Square {n + 1} finished in {time.time() - t:.0f} s")
    live.step(2, "passed", f"{total} squares")


if __name__ == "__main__":
    main(*sys.argv[1:])
