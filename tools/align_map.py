"""One-off: lines the official map picture up with the game grid by matching it
against your own in-game map. Writes data/map/align.json."""
import json, sys, cv2, numpy as np
from gzwhelper.ocr import Ocr
from gzwhelper import mapread as m
ter = cv2.imread("data/map/terrain.webp", 0)
cl = cv2.createCLAHE(3, (8, 8))
t2 = cl.apply(cv2.resize(ter, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA))
sift = cv2.SIFT_create(9000); k2, d2 = sift.detectAndCompute(t2, None)
fl = cv2.FlannBasedMatcher(dict(algorithm=1, trees=4), dict(checks=48)); o = Ocr(); G = []; Q = []
for f in sys.argv[1:]:
    im = cv2.imread(f); s = m.read_scale(o, im)
    if not s: continue
    k = max(1.0, (1 / s["ax"]) / 20)
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)[160:1370, 420:2500]
    g = cl.apply(cv2.resize(g, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA))
    k1, d1 = sift.detectAndCompute(g, None)
    mt = [a for a, b in fl.knnMatch(d1, d2, k=2) if a.distance < .72 * b.distance]
    p = np.float32([k1[a.queryIdx].pt for a in mt]) * k + [420, 160]; q = np.float32([k2[a.trainIdx].pt for a in mt]) * 2
    gr = np.stack([s["ax"] * p[:, 0] + s["bx"], s["ay"] * p[:, 1] + s["by"]], 1)
    A, inl = cv2.estimateAffine2D(gr.astype(np.float32), q.astype(np.float32), ransacReprojThreshold=15); i = inl.ravel() > 0
    print(f[-8:], "matches", len(mt), "good", int(i.sum()), A.round(2).tolist()); G.append(gr[i]); Q.append(q[i])
G = np.vstack(G); Q = np.vstack(Q)
A, inl = cv2.estimateAffine2D(G.astype(np.float32), Q.astype(np.float32), ransacReprojThreshold=12); i = inl.ravel() > 0
e = np.linalg.norm(G @ A[:, :2].T + A[:, 2] - Q, axis=1)[i] / abs(A[0, 0])
print("all good", int(i.sum()), "of", len(i), "median error cells", np.median(e).round(3), "95%", np.percentile(e, 95).round(3))
json.dump({"size": [ter.shape[1], ter.shape[0]], "affine": A.tolist()}, open("data/map/align.json", "w")); print(A.tolist())
