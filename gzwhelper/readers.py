"""Reads task lists and the locker from a picture of the open menu."""
import re

import cv2
import numpy as np
from rapidfuzz import fuzz

from . import progress
from .match import FACTION_TEXT
from .mapread import normalise

MAP_TASKS = (175, 660, 80, 415)
MAP_LISTS = (170, 885, 80, 415)         # the same lists, as far down as they can grow
TASKS_AREA = (150, 1405, 35, 2525)
LOCKER = (245, 1404, 1738, 2488)
STATUS = [("in progress", "active"), ("ready to", "active"), ("completed", "done"), ("complete", "done"),
          ("finished", "done"), ("available", "available"), ("locked", "locked"), ("failed", "failed"), ("done", "done")]


def lines(ocr, frame, area, scale=1.0):
    y0, y1, x0, x1 = area
    img = frame[y0:y1, x0:x1]
    if scale != 1.0:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    out = []
    for text, box, score in ocr(img):
        b = np.asarray(box) / scale
        out.append({"t": text.strip(), "s": score, "x": float(b[:, 0].min() + x0), "x2": float(b[:, 0].max() + x0),
                    "y": float(b[:, 1].min() + y0), "y2": float(b[:, 1].max() + y0)})
    return out


def status_of(text):
    low = re.sub(r"\s+", " ", text.lower())
    if "no task" in low or "available tasks" in low:
        return None
    # "INPROGRESS" is a common way for the gap to be lost.
    low = low.replace("inprogress", "in progress")
    return next((v for k, v in STATUS if low.startswith(k)), None)


def read_task_list(rows, matcher, faction=None):
    """Task names paired with the status word printed just under (or beside) them."""
    found = {}
    marks = [(r, status_of(r["t"])) for r in rows]
    marks = [(r, s) for r, s in marks if s]
    for r in rows:
        if r["s"] < 0.75 or status_of(r["t"]):
            continue
        tid = matcher.find(r["t"], faction)
        if not tid:
            continue
        near = []
        for m, s in marks:
            below = -4 <= m["y"] - r["y2"] <= 26 and abs(m["x"] - r["x"]) < 40
            beside = abs((m["y"] + m["y2"]) - (r["y"] + r["y2"])) < 16 and 0 < m["x"] - r["x2"] < 420
            if below or beside:
                near.append((0 if below else 1, m["y"] - r["y2"], s))
        status = min(near)[2] if near else "seen"
        if found.get(tid) in (None, "seen"):
            found[tid] = status
    return found


TASK_LIST = (150, 1405, 35, 830)
TASK_PANEL = (150, 640, 1760, 2520)
PANEL_TITLE = (160, 210, 1825, 2440)
STATION = (180, 900, 1970, 2520)


HEAD = re.compile(r"(.+?)\s*(?:Region\s*)?\((\d+)\)?$")


def heading(r):
    """(name, how many) when this line is the heading of a group of your quests: "Sawmill Region (4)" or "Hideout (2)"."""
    m = HEAD.match(r["t"].strip()) if r["x"] < 130 and not re.search(r"\bTASKS\b", r["t"]) else None
    return m and (m[1], int(m[2]))


def read_tasks_tab(rows, matcher, faction=None, regions=()):
    """The Tasks screen's list. Each row is 100 px high, with the name upper
    left and the status on the right, about 14 px lower."""
    known = {_plain(r): r for r in regions if r}
    marks = [(r, status_of(r["t"])) for r in rows if r["x"] > 600]
    region, found = None, {}
    for r in sorted(rows, key=lambda r: r["y"]):
        if head := heading(r):
            region = known.get(_plain(head[0]))
            continue
        if _ending(r):
            region = None
        if r["s"] < 0.75 or not 140 < r["x"] < 215 or r["x2"] > 640:
            continue
        tid = matcher.find(r["t"], faction, region)
        if tid:
            mid = (r["y"] + r["y2"]) / 2
            near = [s for m, s in marks if s and -10 < (m["y"] + m["y2"]) / 2 - mid < 35]
            found[tid] = near[0] if near else found.get(tid, "seen")      # a row cut off at the edge has no status
    return found


def _ending(r):
    """The heading of the finished quests. They stand further left than yours and belong to no region."""
    return r["x"] < 130 and re.search(r"\bTASKS\b", r["t"]) and not re.search(r"ACTIVE", r["t"], re.I)


def _past(rows):
    """Where the finished quests begin on this view, or None."""
    marks = [(r, status_of(r["t"])) for r in rows if r["x"] > 600]
    tops = [r["y"] for r in rows if _ending(r)]
    for r in rows:
        if 155 < r["x"] < 178 and r["x2"] < 640 and any(s in ("done", "failed") and -10 < (m["y"] + m["y2"]) / 2 - (r["y"] + r["y2"]) / 2 < 35 for m, s in marks):
            tops.append(r["y"])
    return min(tops, default=None)


def read_task_view(rows, matcher, faction=None, regions=()):
    """What one view of the Tasks screen says about the whole list: {"top": its beginning is in view, "end": the
    finished quests or nothing of yours follows, "bad": a heading could not be read, "groups": as read_task_groups}."""
    past = _past(rows)
    mine = [r for r in rows if past is None or r["y"] < past]
    known = {_plain(r) for r in regions if r}
    heads = [r for r in mine if heading(r) or r["x"] < 130 and re.search(r"Region", r["t"], re.I)]
    good = [r for r in heads if (h := heading(r)) and r["t"].rstrip().endswith(")") and _plain(h[0]) in known]
    return {"top": any(re.search(r"ACTIVE\s*TASKS", r["t"]) for r in rows), "end": past is not None, "bad": len(heads) != len(good), "groups": read_task_groups(rows, matcher, faction, regions)}


def read_task_groups(rows, matcher, faction=None, regions=()):
    """[(region or None, how many quests the game says it has, the ones on screen, names nobody knows)].
    None is the region whose heading is scrolled off the top."""
    past = _past(rows)
    rows = [r for r in rows if past is None or r["y"] < past]
    heads = sorted((r["y"], *h) for r in rows if (h := heading(r)) and r["t"].rstrip().endswith(")"))
    known, out = {_plain(r): r for r in regions if r}, []
    marks = [r for r in rows if r["x"] > 600 and status_of(r["t"])]
    for i, (y, name, n) in enumerate([(-1, None, None), *heads]):
        end = heads[i][0] if i < len(heads) else 9999
        part = [r for r in rows if y <= r["y"] < end]
        if name is None or _plain(name) in known:
            region = name and known[_plain(name)]
            ids = list(read_tasks_tab(part, matcher, faction, regions))
            odd = [r["t"] for r in part if 140 < r["x"] < 215 and r["x2"] <= 640 and len(_plain(r["t"])) > 3 and not matcher.find(r["t"], faction, region)
                   and any(-10 < (m["y"] + m["y2"]) / 2 - (r["y"] + r["y2"]) / 2 < 35 for m in marks)]
            out.append((region, n, ids, odd))
    return out


def read_map_lists(rows, matcher, faction=None):
    """The two lists on the left of the map: {"hideout" or "contracts": ({quest: status}, all you accepted are on it,
    all you could accept too)}. Every picture so far showed five contracts, the accepted ones first, so the game may
    well stop at five: only a shorter list, or one that goes on to those you have not accepted, leaves nothing out.
    A list with a name that cannot be read is left out."""
    rows, out = sorted(rows, key=lambda r: r["y"]), {}
    low = lambda r: _plain(r["t"])
    heads = [(r["y"], k) for r in rows if r["x"] < 125 for k, w in (("hideout", "hideouttasks"), ("contracts", "longtermcontracts"), (None, "weatherforecast")) if low(r) == w]
    for (y, k), (end, _) in zip(heads, heads[1:]):              # without the next heading nobody knows where it ends
        part = [r for r in rows if y < r["y"] < end and 125 < r["x"] < 165]
        words = [r for r in part if status_of(r["t"])]
        found = read_task_list(part, matcher, faction)
        said = [s for _, s in sorted((next(r["y"] for r in part if matcher.find(r["t"], faction) == t), s) for t, s in found.items())]
        if k and words and len(words) == len(found) == len(part) - len(words) and all(s in ("active", "available") for s in said):
            free = "available" in said
            out[k] = found, free or k == "contracts" and len(said) < 5, k == "contracts" and len(said) < 5
    return out


def read_failed(rows, matcher, faction, active):
    """After you die the game shows which quests failed, and you click through them. Wherever they stand on that
    screen: the names of quests you were on, as long as it says "failed" and is no list of quests you still have."""
    if not any(re.search(r"fail", r["t"], re.I) for r in rows) or any(status_of(r["t"]) in ("active", "available") for r in rows):
        return []
    out = []
    for r in rows:
        name = re.sub(r"^.*fail(ed|ure)?\s*[:\-]\s*|\s*[:\-]?\s*(task|quest|contract)?\s*failed\W*$", "", r["t"], flags=re.I).strip()
        tid = matcher.find(name, faction) if r["s"] >= .7 and len(name) > 3 else None
        if tid in active and tid not in out:
            out.append(tid)
    return out


def read_task_panel(rows, matcher, faction=None, regions=(), frame=None):
    """The quest you have open: its status and each goal with its count.
    A goal cut off at the bottom keeps its count under an empty name."""
    rows = sorted(rows, key=lambda r: r["y"])
    known = {_plain(r): r for r in regions if r}
    region = next((known[_plain(r["t"])] for r in rows if 235 < r["y"] < 275 and _plain(r["t"]) in known), None)
    title = next((r for r in rows if 165 < r["y"] < 205 and r["x"] > 1830), None)
    tid = matcher.find(title["t"], faction, region) if title else None
    start = next((r["y"] for r in rows if r["t"].lower().startswith("objectives")), None)
    if not tid or start is None:
        return None
    status = next((status_of(r["t"].split("-", 1)[1].strip()) for r in rows if 200 < r["y"] < 230 and "-" in r["t"]), None)
    goals = []
    for r in rows:
        m = re.fullmatch(r"(\d+)\s*/\s*(\d+)", r["t"])
        if m and r["y"] > start and r["x"] > 2350:
            mid = (r["y"] + r["y2"]) / 2
            name = next((n["t"] for n in rows if n["x"] < 2300 and abs((n["y"] + n["y2"]) / 2 - mid) < 16), "")
            goals.append([name, int(m[1]), int(m[2])])
    end = next((r["y"] for r in rows if r["y"] > start and r["t"].lower().startswith("rewards")), 640)
    boxes, texts = [], [dict(r) for r in rows if start + 15 < r["y"] < end - 20 and r["x"] < 2300 and len(r["t"]) > 2 and not re.fullmatch(r"\d+\s*/\s*\d+", r["t"])]
    for r in texts if frame is not None else ():
        mid = (r["y"] + r["y2"]) / 2
        box = progress.ticked(frame, r["x"], mid)
        if box is not None:
            boxes.append([r["t"], box, r])
        elif boxes and mid - boxes[-1][2]["y2"] < 30 and abs(r["x"] - boxes[-1][2]["x"]) < 12:        # a long step on two lines
            boxes[-1][0] += " " + r["t"]
            boxes[-1][2] = r
    return {"task": tid, "status": status, "goals": goals, **({} if frame is None else {"boxes": [b[:2] for b in boxes]})}


def read_station(rows, items, stations):
    """The upgrade card on the Hideout screen: which station and level, and
    exactly how many of each part you have and need."""
    from rapidfuzz import process
    title = next((r["t"] for r in rows if 195 < r["y"] < 215 and r["x"] < 2300 and len(r["t"]) > 2), None)
    hit = title and process.extractOne(title.lower(), list(stations), scorer=fuzz.ratio, score_cutoff=85)
    if not hit:
        return None
    parts, seen = {}, 0
    for r in rows:
        m = re.fullmatch(r"(\d+)\s*/\s*(\d+)", r["t"])
        if not m:
            continue
        seen += 1
        left = STATION[2] + 20 + 125.3 * int((r["x"] - STATION[2] - 20) // 125.3)      # tiles are 125 px wide
        words = [w for w in rows if left - 8 < w["x"] < left + 60 and 60 < r["y"] - w["y"] < 125]
        name = " ".join(w["t"] for w in sorted(words, key=lambda w: w["y"])).lower()
        part = name and process.extractOne(name, list(items), scorer=fuzz.ratio, score_cutoff=85)
        if part:
            parts[items[part[0]]] = [int(m[1]), int(m[2])]
    return {"station": stations[hit[0]][0], "level": stations[hit[0]][1], "parts": parts, "complete": len(parts) == seen}


def _owner(frame, x, y):
    """Colour of the outpost triangle above its name: yours, enemy or neutral."""
    y0, x0 = int(y - 36), int(x - 17)
    if y0 < 0 or x0 < 0:
        return None
    hsv = cv2.cvtColor(frame[y0:int(y - 3), x0:x0 + 34], cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    masks = {"enemy": ((h < 8) | (h > 172)) & (s > 150) & (v > 140), "yours": (h > 98) & (h < 118) & (s > 130) & (v > 170),
             "neutral": (s < 30) & (v > 140) & (v < 215)}
    best = max(masks, key=lambda k: masks[k].sum())
    ys, xs = np.nonzero(masks[best])
    if len(ys) < 40:
        return None
    return best, float(xs.mean() + x0), float(ys.mean() + y0)


def is_outpost(name, taken):
    """False for the names of other things on the map, also when cut off or misread:
    "CHAR" is Charlie 2, "GROUNI" is Ground Zero, "BAXCAMP" your base camp, "SHARED TASKS" a heading."""
    n = _plain(name)
    return len(n) >= 4 and not n.startswith("pickup") and not re.search("task|quest|squad|legend", n) and all(fuzz.ratio(n, k[:len(n)]) < 70 and fuzz.ratio(n, k) < 70 for k in [_plain(t) for t in taken if t] + ["basecamp"])


def read_outposts(frame, rows, scale, taken):
    """Combat outposts drawn on your map: {name: [x, y, owner, seconds locked]}."""
    if not scale:
        return {}
    out = {}
    for r in rows:
        if r["s"] < 0.9 or r["x"] < MAP_VIEW[2] + 12 or not re.fullmatch(r"[A-Z]{4,}(?: [A-Z]+)?", r["t"]) or not is_outpost(r["t"], taken):
            continue
        mid = (r["x"] + r["x2"]) / 2
        hit = _owner(frame, mid, r["y"])
        if not hit:
            continue
        clock = next((c["t"] for c in rows if re.fullmatch(r"\d{1,2}:\d\d", c["t"]) and abs((c["x"] + c["x2"]) / 2 - mid) < 30
                      and 0 < c["y"] - r["y"] < 40), None)
        left = int(clock.split(":")[0]) * 60 + int(clock.split(":")[1]) if clock else 0
        out[r["t"].title()] = [round(scale["ax"] * mid + scale["bx"], 2), round(scale["ay"] * ((r["y"] + r["y2"]) / 2 - POST[bool(clock)]) + scale["by"], 2), hit[0], left]
    return out


MAP_VIEW = (160, 1372, 420, 2518)
# How far above the middle of its name the true spot is, in pixels at every zoom. Solved from
# the same places on maps at different zooms, and checked against the camps on the aerial photo.
ANCHOR = 12             # landing zones
POST = (19, 28.5)       # outposts, without and with a countdown under the name


def _plain(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def blue_badge(frame, r):
    """Your own base has a blue sign right above its name. The list you order a helicopter from says BASE CAMP too, without one."""
    mid, y = int((r["x"] + r["x2"]) / 2), int(r["y"])
    part = frame[max(0, y - 46):max(1, y - 2), max(0, mid - 34):mid + 34]
    return float((cv2.inRange(cv2.cvtColor(part, cv2.COLOR_BGR2HSV), (99, 121, 151), (117, 255, 255)) > 0).mean()) > .1


def read_places(rows, scale, guide_lz, regions, frame=None):
    """Landing zones and towns as your own map shows them, plus which guide
    landing zones should be in view but are not there."""
    if not scale:
        return {"lz": {}, "region": {}, "absent": []}
    to_x = lambda px: scale["ax"] * px + scale["bx"]
    to_y = lambda py: scale["ay"] * py + scale["by"]
    base = next(([round(to_x((r["x"] + r["x2"]) / 2), 1), round(to_y((r["y"] + r["y2"]) / 2 - ANCHOR), 1)] for r in rows if _plain(r["t"]) == "basecamp" and (frame is None or blue_badge(frame, r))), None)
    if 1 / scale["ax"] < 25:                   # zoomed out, the map hides many of them
        return {"lz": {}, "region": {}, "absent": [], "base": base}
    lz_names, region_names = {_plain(z["name"]): z for z in guide_lz}, {_plain(r): r for r in regions if r}
    lz, region = {}, {}
    for r in rows:
        key, mid = _plain(r["t"]), (r["x"] + r["x2"]) / 2
        if key in lz_names:       # the true spot is halfway between the marker and its name
            z = lz_names[key]
            x, y = to_x(mid), to_y((r["y"] + r["y2"]) / 2 - ANCHOR)
            if abs(x - z["x"]) < 1.5 and abs(y - z["y"]) < 1.5:
                lz[z["name"]] = [round(x, 1), round(y, 1)]
        elif key in region_names and (r["t"] != r["t"].upper() or key == "ybl1"):
            region[region_names[key]] = [round(to_x(mid), 1), round(to_y((r["y"] + r["y2"]) / 2), 1)]
    y0, y1, x0, x1 = MAP_VIEW
    m = 90      # stay clear of the edges, where names are cut off
    absent = [z["name"] for z in guide_lz if z["name"] not in lz
              and x0 + m < (z["x"] - scale["bx"]) / scale["ax"] < x1 - m
              and y0 + m < (z["y"] - scale["by"]) / scale["ay"] < y1 - m]
    return {"lz": lz, "region": region, "base": base, "absent": absent if len(lz) >= 3 else []}


NAME = re.compile(r"[\w\-.\[\]#~|][\w\-.\[\]#~| ]{1,23}")
NAMES = (18, 74, 1760, 2226)           # your operator's name and your account's under it, at the top right of every menu


def read_names(ocr, frame):
    """What the game calls you: {"operator", "account"}, or None. frame: 2560 wide (mapread.normalise)."""
    rows = [r for r in lines(ocr, frame, NAMES, 2.0) if r["s"] > .9 and r["x2"] > 2130]
    top, low = [r for r in rows if r["y"] < 36], [r for r in rows if r["y"] >= 42]
    if len(top) != 1 or len(low) != 1:
        return None
    # The level stands before the operator's name, and the icons behind it sometimes read as a letter.
    name, account = re.sub(r"\s+[xX×✕]?$", "", re.sub(r"^\d{1,2}\s*(?=\S{3})", "", top[0]["t"])).strip(), low[0]["t"].strip()
    return {"operator": name, "account": account} if NAME.fullmatch(name) and NAME.fullmatch(account) else None


def read_faction(rows):
    for r in rows:
        low = r["t"].lower()
        for text, code in FACTION_TEXT.items():
            if text in low:
                return code
    return None


def locker_open(frame):
    """The locker shows with no filter only when its first side button is lit."""
    return float(frame[165:195, 1668:1676].mean()) > 55


BAGS = (150, 1400, 870, 2540)        # your bags, pockets and the windows of what you opened, without the moving character


def key_names(rows, names):
    """The keys whose full name stands there, as in the box that shows when you point at one. names: {item id: name}.
    The short labels on the tiles are never guessed: dozens of keys would fit them."""
    texts, out = [], set()
    for r in rows:
        texts.append(r["t"])
        low = [q for q in rows if abs(q["x"] - r["x"]) < 14 and 0 < q["y"] - r["y"] < 1.9 * (r["y2"] - r["y"])]
        texts += [r["t"] + " " + q["t"] for q in low]                       # a long name takes two lines
    plain = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())
    known = {plain(n): i for i, n in names.items()}
    for t in texts:
        p = plain(t)
        if "key" not in p or len(p) < 6:
            continue
        ranked = sorted(((fuzz.ratio(p, k), i, k) for k, i in known.items()), reverse=True)[:2]
        if ranked and ranked[0][0] >= 94 and ranked[0][0] - (ranked[1][0] if len(ranked) > 1 else 0) >= 3 and re.findall(r"\d+", p) == re.findall(r"\d+", ranked[0][2]):
            out.add(ranked[0][1])
    return out


def scroll_spot(frame):
    """Rough scroll position of the locker, so each part is remembered once."""
    bar = frame[250:1400, 2488:2498].min(axis=2).max(axis=1) > 180
    ys = np.flatnonzero(bar)
    return int(ys[0] // 25) if len(ys) > 30 else 0


CELL, LEFT_EDGE = 74.7, 1740.0


def tile_finder(frame, labels):
    """Returns a function giving the top-left cell of the tile at a point.

    The locker is a grid of square cells with a thin line around each item, so
    walking left and up until a line is met finds the item a number belongs to.
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)
    offs = [(l["y"] - 254) % CELL for l in labels] or [0.0]
    # Scrolling shifts the rows; names sit at a fixed height in their cell.
    ang = np.angle(np.mean(np.exp(2j * np.pi * np.array(offs) / CELL))) / (2 * np.pi) * CELL
    top = 250 + ang

    def line(strip):       # strip: 15 pixels across a possible border
        # Neighbouring tiles each draw a one-pixel edge, four pixels apart.
        v = np.median(strip, axis=1)
        return any(min(v[i], v[i - 4]) - max(v[i - 2], v[i + 2]) > 12 for i in range(5, 11))

    def cell(x, y):
        c, r = int((x - LEFT_EDGE) // CELL), int((y - top) // CELL)
        while c > 0:
            ex, y0 = int(round(LEFT_EDGE + c * CELL)), int(top + r * CELL)
            if line(gray[max(y0 + 6, 0):y0 + 68, ex - 7:ex + 8].T):
                break
            c -= 1
        while r > 0:
            ey, x0 = int(round(top + r * CELL)), int(LEFT_EDGE + c * CELL)
            if line(gray[max(ey - 7, 0):ey + 8, x0 + 6:x0 + 68]):
                break
            r -= 1
        return c, r

    return cell


def read_locker(ocr, frame, matcher):
    """{item id: how many are in view} plus the labels we could not identify."""
    rows = lines(ocr, frame, LOCKER, 1.0)
    labels, counts = [], []
    for r in rows:
        t = r["t"].replace(" ", "")
        if re.fullmatch(r"\d{1,3}(/\d{1,3})?", t):
            counts.append((r, t))
        elif r["s"] > 0.7 and re.search(r"[A-Za-z]{2}", t) and r["y2"] - r["y"] > 11:
            labels.append(r)
    got = {}
    cell = tile_finder(frame, labels)
    by_tile = {cell(l["x"] + 12, (l["y"] + l["y2"]) / 2): l for l in sorted(labels, key=lambda l: -l["y"])}
    for c, t in counts:
        l = by_tile.get(cell(c["x2"] - 6, (c["y"] + c["y2"]) / 2))
        if l:
            # "32/150" is one bottle part full, not 32 bottles.
            got[id(l)] = 1 if "/" in t else max(int(t), 1)
    items, unknown = {}, []
    for l in labels:
        iid = matcher.find(l["t"])
        if iid:
            items[iid] = items.get(iid, 0) + got.get(id(l), 1)
        else:
            unknown.append(l["t"])
    return items, unknown
