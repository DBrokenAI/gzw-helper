"""Turns one recorded walk into a 3D place for the helper.

    tools/sfm/Scripts/python.exe tools/build_place.py <scan folder> --id villa --name "Luxury Villa"

1. keeps the clear pictures of the game world (menus have no compass)
2. works out where you stood for each one        pycolmap  (BSD-3)
3. turns the pictures into 3D                    Brush     (Apache-2.0)
4. turns it to true north by your compass, sizes it by your eye height and
   puts it where your map said you were
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pycolmap as pc

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gzwhelper import live                      # noqa: E402

BRUSH = ROOT / "tools" / "brush" / "brush_app.exe"
LENS = .4425                                    # the game's lens, focal length over picture width; the same in every good piece
CELL, EYE, W, H = 97.5, 1.7, 1280, 720          # metres in a map square, eye height of a standing soldier
WORKERS = 6                                     # leaves the game most of the processor


def mask():
    """White where the world shows: not the screen text, your weapon or its sight."""
    m = np.full((H, W), 255, np.uint8)
    m[:112] = m[690:] = m[430:, 190:] = m[285:430, 530:790] = 0
    return m


def clear(scan):
    """Every sharp picture of the world with its exact compass direction."""
    from gzwhelper import hud
    compass, out = hud.FastCompass(ROOT / "data" / "compass.npy"), []
    for line in (scan / "log.jsonl").read_text("utf8").splitlines():
        r = json.loads(line)
        if "pic" not in r or not (scan / r["pic"]).is_file():
            continue
        h = compass.read(cv2.resize(cv2.imread(str(scan / r["pic"])), (2560, 1440), interpolation=cv2.INTER_CUBIC))
        if h is not None:
            out.append((r["pic"], h, r["t"]))
    return out


def path(scan, pics, work):
    """Where the camera was for each picture, solved for the whole walk at once.

    Adding pictures one by one with a guessed lens broke the villa walk into six
    pieces, two of them bent (41 of 163 pictures in the best). With the lens
    locked and everything solved together all 163 landed in one piece.
    """
    for d in ("look", "hide", "pieces"):
        (work / d).mkdir(parents=True)
    m, clahe = mask(), cv2.createCLAHE(2.5, (8, 8))
    for name, *_ in pics:                       # brightened, so dark corners still give something to hold on to
        g = cv2.cvtColor(cv2.imread(str(scan / name)), cv2.COLOR_BGR2GRAY)
        cv2.imwrite(str(work / "look" / name), clahe.apply((255 * (g / 255.) ** .6).astype(np.uint8)))
        cv2.imwrite(str(work / "hide" / (name + ".png")), m)
    db = work / "a.db"
    r = pc.ImageReaderOptions(camera_model="SIMPLE_PINHOLE", mask_path=work / "hide", default_focal_length_factor=LENS)
    e = pc.FeatureExtractionOptions(num_threads=WORKERS, use_gpu=False)
    e.sift.max_num_features, e.sift.peak_threshold = 3500, .003
    pc.extract_features(db, work / "look", camera_mode=pc.CameraMode.SINGLE, reader_options=r, extraction_options=e)
    d = pc.Database.open(db)
    for c in d.read_all_cameras():
        c.params, c.has_prior_focal_length = [LENS * W, W / 2, H / 2], True
        d.update_camera(c)
    d.close()
    f = pc.FeatureMatchingOptions(num_threads=WORKERS, use_gpu=False)
    pc.match_sequential(db, matching_options=f, pairing_options=pc.SequentialPairingOptions(overlap=8, quadratic_overlap=True, num_threads=WORKERS))
    k = [p[0] for p in pics][::5]
    (work / "pairs.txt").write_text("\n".join(f"{a} {b}" for i, a in enumerate(k) for b in k[i + 2:]))
    pc.match_image_pairs(db, matching_options=f, pairing_options=pc.ImportedPairingOptions(match_list_path=work / "pairs.txt"))
    g = pc.GlobalPipelineOptions()
    g.mapper.bundle_adjustment.refine_focal_length = False
    pc.global_mapping(db, work / "look", work / "pieces", g)
    return work / "pieces"


def north(rec, heading):
    """Turns a piece so x is east, y is north and z is up; says how well your compass agrees."""
    ims = sorted((i for i in rec.images.values() if i.has_pose), key=lambda i: i.name)
    E = np.stack([i.cam_from_world().matrix() for i in ims])
    up = np.linalg.svd(E[:, 0, :3])[2][2]       # you never tilt your head, so "right" is always level
    up = -up if (E[:, 1, :3] @ up).mean() > 0 else up
    f = E[:, 2, :3].mean(0)
    f = f - up * (f @ up)
    f /= np.linalg.norm(f)
    M = np.stack([np.cross(f, up), f, up])
    look = E[:, 2, :3] @ M.T
    a = np.degrees(np.arctan2(look[:, 0], look[:, 1]))
    h = np.array([heading.get(i.name, np.nan) for i in ims])
    k = ~np.isnan(h)
    t = np.angle(np.exp(1j * np.radians(h[k] - a[k])).mean())
    miss = float(np.median(np.abs((h[k] - a[k] - np.degrees(t) + 180) % 360 - 180)))
    R = np.array([[np.cos(t), np.sin(t), 0], [-np.sin(t), np.cos(t), 0], [0, 0, 1]]) @ M
    return R, np.stack([-(e[:, :3].T @ e[:, 3]) for e in E]) @ R.T, [i.name for i in ims], miss


def ground(points, cams):
    """Height of the ground under the walk and the usual eye height above it, in the model's own units."""
    drop = []
    for c in cams:
        n = points[np.linalg.norm(points[:, :2] - c[:2], axis=1) < 1.2][:, 2]
        if len(n) > 15:
            drop.append(np.sort(n)[:8].mean() - c[2])
    eye = -float(np.median([d for d in drop if d < -.3 * abs(min(drop))]))
    return float(np.median(cams[-len(cams) // 3:, 2])) - eye, eye


def model(scan, rec_dir, names, work, steps):
    """Brush learns the place from the pictures; masked parts (your weapon) are ignored."""
    for d in ("images", "masks", "sparse/0", "out"):
        (work / "b" / d).mkdir(parents=True, exist_ok=True)
    m = mask()
    for n in names:
        i = cv2.imread(str(scan / n))
        cv2.imwrite(str(work / "b/images" / n), np.clip(255 * (i / 255.) ** .75, 0, 255).astype(np.uint8), [1, 95])
        cv2.imwrite(str(work / "b/masks" / n.replace(".jpg", ".png")), m)
    pc.Reconstruction(str(rec_dir)).write(str(work / "b/sparse/0"))
    subprocess.run([str(BRUSH), str(work / "b"), "--total-steps", str(steps), "--max-resolution", "1280", "--sh-degree", "0", "--eval-every", "1000000",
                    "--export-every", str(steps), "--export-path", str(work / "b/out"), "--export-name", "m.ply"], check=True, capture_output=True)
    return work / "b/out/m.ply"


def trim(src, dst, R, scale, floor, middle, reach):
    """Leaves out the sky, far hills and smears, so only the place itself is shown."""
    raw = src.read_bytes()
    end = raw.index(b"end_header\n") + 11
    head = raw[:end].decode()
    props = [ln.split()[2] for ln in head.splitlines() if ln.startswith("property float")]
    if "list" in head or head.count("property") != len(props):
        raise ValueError("Brush changed its file layout")
    n = int(next(ln for ln in head.splitlines() if ln.startswith("element vertex")).split()[2])
    a = np.frombuffer(raw, "<f4", n * len(props), end).reshape(n, -1)
    c = {p: i for i, p in enumerate(props)}
    p = a[:, [c["x"], c["y"], c["z"]]] @ R.T
    big = np.exp(a[:, [c[f"scale_{i}"] for i in range(3)]]).max(1) * scale
    see = 1 / (1 + np.exp(-a[:, c["opacity"]]))
    high = (p[:, 2] - floor) * scale
    ok = (np.hypot(*((p[:, :2] - middle) * scale).T) < reach) & (high > -4) & (high < 16) & (big < 3) & (see > .06) & np.isfinite(a).all(1)
    dst.write_bytes(head.replace(f"element vertex {n}", f"element vertex {ok.sum()}").encode() + a[ok].tobytes())
    return int(ok.sum()), n


def main():
    q = argparse.ArgumentParser()
    q.add_argument("scan", type=Path)
    q.add_argument("--id", required=True)
    q.add_argument("--name", required=True)
    q.add_argument("--pieces", type=Path, help="camera paths worked out earlier")
    q.add_argument("--piece", type=int, help="use this piece instead of the largest good one")
    q.add_argument("--pin", type=float, nargs=4, metavar=("E", "N", "X", "Y"), help="a spot in the turned model and where it is on the map, when the walk holds no map check")
    q.add_argument("--stood", nargs=3, metavar=("PICTURE", "X", "Y"), help="where on the map one picture was taken, when the walk holds no map check")
    q.add_argument("--only", type=int, nargs=2, help="first and last picture to use")
    q.add_argument("--middle", type=float, nargs=2, help="map position of the building")
    q.add_argument("--reach", type=float, default=38, help="metres to keep round the building")
    q.add_argument("--steps", type=int, default=12000)
    o = q.parse_args()
    t0, work = time.time(), ROOT / "data" / "work" / o.id
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    def say(x):
        print(f"{time.time() - t0:.0f}s {x}", flush=True)
        live.say(x)
    pics = [p for p in clear(o.scan) if not o.only or o.only[0] <= int(p[0][:5]) <= o.only[1]]
    heading, when = {p[0]: p[1] for p in pics}, {p[0]: p[2] for p in pics}
    say(f"{len(pics)} clear pictures")
    pieces, good = o.pieces or path(o.scan, pics, work), []
    for d in sorted(x for x in pieces.iterdir() if x.is_dir()):
        r = pc.Reconstruction(str(d))
        if r.num_points3D() < 200:
            continue
        R, cams, names, miss = north(r, heading)
        say(f"Piece {d.name}: {len(names)} pictures, compass agrees to {miss:.1f} degrees")
        if miss < 3 and o.piece in (None, int(d.name)):
            good.append((len(names), d, r, R, cams, names, miss))
    if not good:
        sys.exit("No piece agrees with the compass. Walk it again, slower and in daylight.")
    _, d, r, R, cams, names, miss = max(good, key=lambda g: g[0])
    pts = np.array([p.xyz for p in r.points3D.values() if p.track.length() > 3 and p.error < 1]) @ R.T
    floor, eye = ground(pts, cams)
    scale = EYE / eye
    if o.pin:
        spot, at = np.array(o.pin[:2]), np.array(o.pin[2:])
    elif o.stood:
        spot, at = cams[names.index(o.stood[0]), :2], np.array([float(v) for v in o.stood[1:]])
    else:                                       # the moments you opened your map on the way
        fixes = [json.loads(x) for x in (o.scan / "log.jsonl").read_text("utf8").splitlines()]
        near = [(min(range(len(names)), key=lambda i: abs(when[names[i]] - f["t"])), f) for f in fixes if "fix" in f]
        near = [(i, f["fix"]) for i, f in near if abs(when[names[i]] - f["t"]) < 4]
        if not near:
            sys.exit("Your map was not opened during this part of the walk, so its place on the map is unknown.")
        at = np.median([np.array(f[:2]) - cams[i, :2] * scale / CELL for i, f in near], 0)
        spot = np.zeros(2)
    middle = spot + (np.array(o.middle) - at) * CELL / scale if o.middle else np.median(pts[:, :2], 0)
    say(f"One unit is {scale:.2f} m. Building the 3D")
    ply, home = model(o.scan, d, names, work, o.steps), ROOT / "data" / "places"
    home.mkdir(exist_ok=True)
    kept, n = trim(ply, home / f"{o.id}.ply", R, scale, floor, middle, o.reach)
    where = at + (middle - spot) * scale / CELL
    A = np.eye(4)                               # model -> metres east, north and up from the middle of the place
    A[:3, :3], A[:3, 3] = R * scale, -np.array([*middle, floor]) * scale
    (home / f"{o.id}.json").write_text(json.dumps({"id": o.id, "name": o.name, "x": round(float(where[0]), 4), "y": round(float(where[1]), 4), "reach": o.reach,
                                                   "matrix": A.round(6).tolist(), "compass": round(miss, 2), "pictures": len(names), "parts": kept,
                                                   "walk": [[round(float(v), 2) for v in (A[:3, :3] @ (R.T @ c) + A[:3, 3])] for c in cams[::4]], "scan": o.scan.name, "built": time.strftime("%Y-%m-%d")}))
    shutil.rmtree(work)
    say(f"{o.name} is ready: {kept} of {n} parts kept")


if __name__ == "__main__":
    main()
