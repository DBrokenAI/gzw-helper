"""Builds data/guide.json from the community guide's data (gzwarfare.com)
and Zone Intel's public map layers (zoneintel.gg).

For this PC only: the guide's sources do not allow republishing it, so data/ is
kept out of git. Usage:  python -m gzwhelper.build_data [--raw raw.json]
Without --raw it downloads the current version first (eleven reads in all, plus pictures not saved yet).
"""
import argparse
import json
import re
import time
from pathlib import Path

from . import prices
from .paths import CODE, HOME as ROOT

BASE = "https://gzwarfare.com"
UA = {"User-Agent": "Mozilla/5.0 (compatible; generic-client)"}
ZONE = "https://zoneintel.gg/api/v1"
LAYERS = ("landing_zones", "world_regions", "loot_boxes", "loot_safes", "explorable_areas")
# Zone Intel map pixels to game grid cells. Measured by matching the terrain
# itself to the in-game map and its drawn grid lines. Never fit this to the
# landing zone icons: the game draws those about 40 m north of the real spot.
PX = (1.12600087e-02, 124.851490, -1.12581904e-02, 185.124087)
# Where the game itself prints each town's name, read off the in-game map. The
# source's region points are the middle of a whole region, up to 15 cells away.
TOWNS = {"Sawmill": (139.3, 144.7), "Fort Narith": (143.1, 130.8), "Nam Thaven": (171.8, 119.6), "Hunters Paradise": (160.1, 169.5),
         "Midnight Sapphire": (171.6, 166.0), "Kiu Vongsa": (141.6, 164.0), "Pha Lang": (202.4, 163.3), "Ban Pa": (205.7, 137.4),
         "Tiger Bay": (198.3, 130.1), "Blue Lagoon": (203.2, 117.3), "Pha Lang Airfield": (182.7, 158.7), "YBL1": (142.5, 122.2),
         "Ground Zero": (168.4, 142.3)}
KINDS = {"firearms": "weapons", "gear": "gear", "valuables": "valuables", "medical": "medical", "ammo": "ammo"}
FORM = 3          # raise when guide.json changes shape, so every PC builds it again
BESIDE = 6        # metres from a locked door that count as "behind it"
WORTH = {"weapons": 3, "gear": 3, "valuables": 2, "medical": 1, "ammo": 1}


def cell(px, py):
    return {"x": round(PX[0] * px + PX[1], 2), "y": round(PX[2] * py + PX[3], 2)}


def place(p):
    """Exact spot when the source gives one. An "area" is only the middle of a
    zone, so it is never called exact."""
    src = p.get("sourceMapPx")
    if src and p.get("sourceCoordinateSystem") == "zoneintel-map-pixels":
        return dict(cell(*src), exact=p.get("precision") != "area")
    return {"x": p["x"], "y": p["y"], "exact": bool(p.get("nativeGameMap"))}


def layers(folder=None):
    """The public map layers, one request each. No enemy layers are read."""
    out = {}
    for name in LAYERS:
        if folder:
            d = json.loads((Path(folder) / f"m_{name}.json").read_text("utf8"))
        else:
            import requests
            r = requests.get(f"{ZONE}/locations/markers", params={"category": name}, headers=UA, timeout=40)
            r.raise_for_status()
            d = r.json()
            time.sleep(1)
        out[name] = [dict(zip(d["columns"], row)) for row in d["rows"]]
        out["build"] = d.get("build", "")
        out.setdefault("tables", {})[name] = d.get("tables") or []
    if folder:
        read = lambda name, path: json.loads((Path(folder) / f"{name}.json").read_text("utf8"))
    else:
        def read(name, path):
            time.sleep(1)
            r = requests.get(f"{ZONE}/{path}", headers=UA, timeout=40)
            r.raise_for_status()
            return r.json()
    out["keys"] = read("keys", "keys?limit=200")["items"]
    out["quests"] = {q["slug"]: q for q in read("quests", "quests?limit=600")["items"]}
    out["hideout"] = read("hd", "hideout")
    out["hand"] = {}
    for h in read("ho", "quests/hand-overs")["rows"]:
        if h["item"] and not h["money"]:
            out["hand"].setdefault(h["quest"]["slug"], []).append({"name": h["item"]["name"], "slug": h["item"]["slug"], "n": h["amount"]})
    return out


def containers(z):
    """Every container with the loot table it draws from: [x, y, name, table]."""
    names, rows = {}, []
    for layer in ("loot_boxes", "loot_safes"):
        slugs = {t["i"]: t["slug"] for t in z["tables"][layer]}
        for b in z[layer]:
            if b["table"] in slugs:
                c = cell(b["px"], b["py"])
                rows.append([c["x"], c["y"], b["container"], names.setdefault(slugs[b["table"]], len(names))])
    return {"tables": list(names), "rows": rows}


def photos(raw):
    """Photos of doors and pickup places, by key, item or task."""
    out = {}
    dull = re.compile(r"publisher|not been|verified|recording|separate from|established|preview|source", re.I)
    for v in raw.values():
        if not isinstance(v, dict):
            continue
        for i in (v.get("images") or []) + (v.get("additionalImages") or []):
            if isinstance(i, dict) and re.fullmatch(r"/assets/evidence/[\w/.-]+\.(png|webp|jpg)", str(i.get("src"))):
                text = " ".join(s for s in re.split(r"(?<=\.) ", i.get("captionEn") or "") if not dull.search(s))
                for e in i.get("entityIds") or []:
                    out.setdefault(e, []).append({"src": i["src"], "text": text or i.get("alt") or "", "id": i["id"]})
        for b in v.get("bindings") or []:
            if isinstance(b, dict) and b.get("taskId") and b.get("imageIds"):
                by = {i["id"]: i for i in v.get("images") or []}
                steps = b.get("stepsEn") or [""]
                out.setdefault(b["taskId"], []).extend(
                    {"src": by[x]["src"], "text": steps[min(n, len(steps) - 1)], "id": x} for n, x in enumerate(b["imageIds"]) if x in by)
    return out


def stations(z, items):
    """Hideout stations: what each level costs, gives and needs first."""
    ids, out = {v["name"].lower(): k for k, v in items.items()}, []
    for room in z["hideout"]["rooms"]:
        for d in room["devices"]:
            levels = []
            for lv in sorted(d["levels"], key=lambda l: l["level"]):
                cost = []
                for c in lv["build_cost"]:
                    iid = ids.get(c["item"]["name"].lower())
                    if not iid:         # money and the like, which the guide does not list
                        iid = ids[c["item"]["name"].lower()] = "item-" + slug_of(c["item"]["name"])
                        items[iid] = {"name": c["item"]["name"], "cat": "money", "icon": None}
                    cost.append([iid, c["amount"]])
                gives = dict(lv["capabilities_provided"], **lv["infrastructure_provided"])
                levels.append({"level": lv["level"], "name": lv["name"], "cost": cost, "gives": gives,
                               "asks": dict(lv["capabilities_required"], **lv["infrastructure_required"])})
            out.append({"id": d["slug"], "room": room["name"], "slot": d["slot_name"], "levels": levels})
    names = {k: v["name"] for k, v in z["hideout"]["labels"]["capabilities"].items()}
    return {"stations": out, "capabilities": dict(names, Power="Power")}


def slug_of(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("'", "")).strip("-")


def fetch_pictures(guide):
    """Place photos, and pictures of what quests ask for. Once each."""
    import requests
    s, new = requests.Session(), 0

    def save(url, dest):
        try:
            r = s.get(url, headers=UA, timeout=20)
        except requests.RequestException:
            return 0
        time.sleep(0.15)
        ok = r.ok and (r.content[:4] in (b"\x89PNG", b"RIFF") or r.content[:2] == b"\xff\xd8")
        if ok:
            dest.write_bytes(r.content)
        return int(ok)

    folder = ROOT / "data" / "photos"
    folder.mkdir(parents=True, exist_ok=True)
    for src in {p["src"] for v in guide["photos"].values() for p in v}:
        dest = folder / src.rsplit("/", 1)[1]
        new += 0 if dest.exists() else save(BASE + src, dest)
    icons = ROOT / "data" / "icons"
    asked = {h["name"]: h["pic"] for t in guide["tasks"].values() for h in t["hand"]}
    paths = {i["name"]: i["icon"] for i in guide["items"].values() if i["icon"]}
    tried_file = icons / "missing.json"
    tried = set(json.loads(tried_file.read_text("utf8"))) if tried_file.exists() else set()
    for name, pic in asked.items():
        dest = icons / f"{pic}.webp"
        if dest.exists() or pic in tried:
            continue
        got = save(BASE + paths[name], dest) if name in paths else save(f"https://gzwitems.com/item-images/{pic[5:]}-icon.png", dest)
        new += got
        if not got:
            tried.add(pic)
    tried_file.write_text(json.dumps(sorted(tried)), "utf8")
    return new


def locks(access, z, best):
    """Which key opens which door, what stands right beside that door, and where
    the key can come from. No source says which side of a door a container is on,
    so "beside it" is only a likely answer, and the page has to say so.
    Marks each locked container in `best` with its door's number."""
    plain = lambda n: n.replace("\u2019", "'")
    metre = 900000 / 8192 / 100         # one map pixel
    keys = {a["id"]: a for a in access if a["type"] == "key"}
    more = {plain(k["name"]): k for k in z["keys"]}
    doors = []
    for a in access:
        opened_by = [k for k in a.get("relatedAccessIds") or [] if k in keys]
        px = next((p["sourceMapPx"] for p in a.get("positions") or [] if p.get("sourceMapPx")), None)
        if a["type"] == "door" and opened_by and px:
            doors.append(dict(cell(*px), px=px, region=a["region"], keys=opened_by, boxes={}))
    # Same order as top_loot(), so each best container can be marked.
    marks = iter(best)
    for b in z["loot_boxes"] + z["loot_safes"]:
        top = next(marks) if b["tier"] == "A3" and b["type"] in KINDS else None
        near = [(((b["px"] - d["px"][0]) ** 2 + (b["py"] - d["px"][1]) ** 2) ** .5 * metre, i) for i, d in enumerate(doors)]
        gap, i = min(near, default=(99, 0))
        if gap > BESIDE:
            continue
        if top:
            top["lock"] = i
        row = doors[i]["boxes"].setdefault((b["container"], bool(top)),
                                           {"box": b["container"], "kind": KINDS.get(b["type"]), "top": bool(top), "n": 0})
        row["n"] += 1
    for d in doors:
        del d["px"]
        d["boxes"] = sorted(d["boxes"].values(), key=lambda r: (not r["top"], -WORTH.get(r["kind"], 0), -r["n"]))
    out = {}
    for kid, a in keys.items():
        found = more.get(plain(a["name"]), {}).get("found_in") or {}
        sources = []
        for p in a.get("positions") or []:
            if p.get("sourceMapPx"):
                camp = p["type"] == "possible-enemy-camp"
                sources.append(dict(cell(*p["sourceMapPx"]), what=p.get("labelEn") or p["region"], kind="camp" if camp else "box"))
        loose = [s["label"] for s in found.get("loose_spots") or []]
        for h in found.get("area_hints") or []:
            sources.append(dict(cell(*h["map_px"]), what=h.get("place") or ", ".join(loose) or h["region"], kind="spot",
                                r=round(h["radius_cm"] / 100 / 97.5, 2)))
        spots = {}
        for s in sources:           # two camps can share one spot
            old = spots.setdefault((s["x"], s["y"], s["kind"]), s)
            if s["what"] not in old["what"].split(", "):
                old["what"] += ", " + s["what"]
        out[kid] = {"name": a["name"], "item": next(iter(a.get("relatedItemIds") or []), None), "region": a["region"],
                    "doors": [i for i, d in enumerate(doors) if kid in d["keys"]],
                    "sources": list(spots.values()), "loose": loose,
                    "quests": list(dict.fromkeys(q["name"] for q in found.get("quests") or [])),
                    "url": f"{BASE}/guide/access/{kid}/"}
    return doors, out


def top_loot(z):
    """Only the game's own best tier (A3), in the kinds worth a detour."""
    out = [dict(cell(b["px"], b["py"]), box=b["container"], kind=KINDS[b["type"]])
           for b in z["loot_boxes"] + z["loot_safes"] if b["tier"] == "A3" and b["type"] in KINDS]
    return out


def hotspots(loot, areas, regions, limit=25):
    """Places with the most top-tier containers within a short walk."""
    near = lambda a, b: (a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2 <= 1.0
    left, spots = list(loot), []
    while left and len(spots) < limit:
        groups = ([q for q in left if near(p, q)] for p in left)
        group = max(groups, key=lambda g: sum(WORTH[q["kind"]] for q in g))
        ids = {id(q) for q in group}
        left = [q for q in left if id(q) not in ids]
        x, y = sum(q["x"] for q in group) / len(group), sum(q["y"] for q in group) / len(group)
        named = min(areas, key=lambda a: (a["x"] - x) ** 2 + (a["y"] - y) ** 2)
        town = min(regions, key=lambda n: (regions[n]["x"] - x) ** 2 + (regions[n]["y"] - y) ** 2)
        mid = min(group, key=lambda q: (q["x"] - x) ** 2 + (q["y"] - y) ** 2)      # a real container, not the middle
        kinds = {}
        for q in group:
            kinds[q["kind"]] = kinds.get(q["kind"], 0) + 1
        spots.append({"x": mid["x"], "y": mid["y"], "name": named["name"], "region": town, "kinds": kinds,
                      "worth": sum(WORTH[q["kind"]] for q in group)})
    return spots


def download():
    import requests
    page = requests.get(BASE + "/uppdrag/", headers=UA, timeout=30)
    page.raise_for_status()
    app = re.search(r'/_astro/App\.[\w-]+\.js', page.text)
    if not app:
        raise RuntimeError("the guide's page layout changed; keeping the old data")
    js = requests.get(BASE + app.group(), headers=UA, timeout=60)
    js.raise_for_status()
    # Our own reader goes through the file as text for plain data; the site's code never runs.
    from py_mini_racer import MiniRacer
    lib, js_engine = CODE / "gzwhelper" / "lib", MiniRacer()
    js_engine.eval("var module={exports:{}},exports=module.exports;" + (lib / "acorn.js").read_text("utf8") + ";var acorn=module.exports;0")
    js_engine.eval((lib / "extract.js").read_text("utf8") + ";0")
    return json.loads(js_engine.call("extract", js.content.decode("utf8")))


def table(raw, *keys):
    """The site's build renames its tables, so find each by what it contains."""
    hits = [v for v in raw.values() if isinstance(v, dict) and all(k in v for k in keys)]
    if not hits:
        raise RuntimeError(f"no table with {keys}; keeping the old data")
    return max(hits, key=lambda v: len(json.dumps(v)))


def fetch_icons(guide, kinds=("hideout", "tools")):
    """Item pictures for the parts lists; only those not saved yet."""
    import requests
    folder = ROOT / "data" / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    s, new = requests.Session(), 0
    for iid, i in guide["items"].items():
        dest = folder / f"{iid}.webp"
        if i["cat"] not in kinds or dest.exists() or not re.fullmatch(r"/assets/items/[\w.-]+\.webp", i["icon"] or ""):
            continue
        r = s.get(BASE + i["icon"], headers=UA, timeout=20)
        if r.ok and r.content[8:12] == b"WEBP":
            dest.write_bytes(r.content)
            new += 1
        time.sleep(0.15)
    return new


def prepare():
    """What a new computer lacks: the map picture and the two small files
    measured from the game (compass ring, map alignment)."""
    import cv2
    import requests
    folder, seed = ROOT / "data" / "map", CODE / "gzwhelper" / "seed"
    folder.mkdir(parents=True, exist_ok=True)
    for name, dest in (("compass.npy", ROOT / "data"), ("align.json", folder)):
        if not (dest / name).exists():
            (dest / name).write_bytes((seed / name).read_bytes())
    terrain = folder / "terrain.webp"
    if not terrain.exists():
        r = requests.get(BASE + "/assets/evidence/maps/lamang-05-terrain.webp", headers=UA, timeout=120)
        r.raise_for_status()
        if r.content[8:12] != b"WEBP":
            raise SystemExit("the map picture has moved")
        terrain.write_bytes(r.content)
    if not (folder / "ui.jpg").exists():
        cv2.imwrite(str(folder / "ui.jpg"), cv2.resize(cv2.imread(str(terrain)), (4096, 2048), interpolation=cv2.INTER_AREA), [1, 82])


def cut_tiles():
    """Sharp map pieces, loaded only when you zoom in."""
    import cv2
    folder = ROOT / "data" / "map"
    img = cv2.imread(str(folder / "terrain.webp"))
    for r in range(4):
        for c in range(8):
            cv2.imwrite(str(folder / f"t{c}_{r}.jpg"), img[r * 1024:(r + 1) * 1024, c * 1024:(c + 1) * 1024], [1, 84])


def loot_date(build):
    """The build stamp carries the game build's time: gzw-<id>-<unix time>+..."""
    m = re.search(r"-(\d{10})\b", build)
    return time.strftime("%Y-%m-%d", time.gmtime(int(m.group(1)))) if m else ""


def objective_text(p):
    m = re.match(r"Source objective: (.+?) Source (?:position|centre|area)", p.get("descriptionEn") or "")
    return m.group(1).strip() if m else None


def build(raw, z):
    tasks_t = table(raw, "tasks", "vendors")
    items_t = table(raw, "items", "metadata")
    hide_t = table(raw, "rooms", "stations", "recipes", "access")
    loot_t = table(raw, "points", "lootTables")
    spots_t = next(v for v in raw.values() if isinstance(v, dict) and v.get("points")
                   and isinstance(v["points"][0], dict) and "itemId" in v["points"][0])
    vendors = {v["id"]: v["name"] for v in tasks_t["vendors"]}

    items = {i["id"]: {"name": i["name"], "cat": i["category"],
                       "icon": (i.get("identificationImage") or {}).get("src")} for i in items_t["items"]}
    names = sorted(((v["name"].lower(), k) for k, v in items.items() if len(v["name"]) > 3), key=lambda n: -len(n[0]))
    linked = {}
    for i in items_t["items"]:
        for u in i.get("uses") or []:
            if u["type"] == "quest-objective-association" and u.get("targetId"):
                linked.setdefault(u["targetId"], set()).add(i["id"])

    tasks = {}
    for t in tasks_t["tasks"]:
        if t.get("recordKind") != "visible-task":
            continue
        spots, seen = [], set()
        for p in t.get("positions") or []:
            text = objective_text(p) or p.get("labelEn") or ""
            key = (p["x"], p["y"], text)
            if key not in seen:
                seen.add(key)
                spots.append(dict(place(p), text=text))
        goals = [g for g in t.get("objectivesEn") or []]
        if not goals:
            goals = list(dict.fromkeys(s["text"] for s in spots if s["text"] and "reference" not in s["text"].lower()))
        body = " ".join([t.get("summaryEn") or ""] + goals + [s["text"] for s in spots]).lower()
        need = set(linked.get(t["id"], ()))
        for low, iid in names:
            if re.search(r"\b" + re.escape(low) + r"(?:e?s)?\b", body):
                need.add(iid)
                body = body.replace(low, " ")
        tasks[t["id"]] = {
            "name": t["name"], "vendor": vendors.get(t["vendorId"], t["vendorId"]), "region": t["region"],
            "type": t["type"], "level": t.get("level"), "prereq": t.get("prerequisites") or [],
            "summary": t.get("summaryEn") or "", "goals": goals, "rewards": t.get("rewards") or [],
            "zi": t.get("sourceAssetSlug") if t.get("sourceAssetSlug") in z["quests"] else None,
            "hand": [dict(h, pic="hand-" + slug_of(h["name"])) for h in z["hand"].get(t.get("sourceAssetSlug"), [])],
            "mark": cell(*z["quests"][t["sourceAssetSlug"]]["location_px"]) if (z["quests"].get(t.get("sourceAssetSlug")) or {}).get("location_px") else None,
            "spots": spots, "items": sorted(need), "url": f"{BASE}/guide/task/{t['id']}/",
        }

    keys = {}
    for a in hide_t["access"]:
        pos = [dict(place(p), text=p.get("labelEn") or "", kind=p.get("type"))
               for p in a.get("positions") or [] if p.get("x") is not None]
        keys[a["id"]] = {"name": a["name"], "type": a["type"], "spots": pos,
                         "url": f"{BASE}/guide/access/{a['id']}/"}

    upgrades = []
    for s in hide_t["stations"]:
        for lv in s.get("levels") or []:
            upgrades.append({"station": s["name"], "room": s.get("room"), "level": lv["level"],
                             "needs": [[m["itemId"], m["quantity"]] for m in lv.get("materials") or []],
                             "requirements": lv.get("requirements") or []})

    # What the hideout makes of things, so a part is not called junk while something is built from it.
    recipes = [{"makes": r["name"], "needs": [[i["itemId"], i["quantity"]] for i in r.get("inputs") or [] if i["itemId"] in items],
                "gives": [[i["itemId"], i["quantity"]] for i in r.get("outputs") or [] if i["itemId"] in items], "apart": r.get("type") == "dismantle"}
               for r in hide_t.get("recipes") or []]

    loot = [dict(place(p), box=p["containerName"], items=p.get("relatedGuideIds") or []) for p in loot_t["points"]]
    known = [{"x": p["x"], "y": p["y"], "item": p["itemId"], "area": p.get("area") or ""} for p in spots_t["points"]
             if p.get("itemId") and p.get("x") is not None]
    # The guide's own suggested search areas, for parts with no known container.
    for v in raw.values():
        for p in (v.get("points") or []) if isinstance(v, dict) and v is not loot_t else []:
            if not isinstance(p, dict) or p.get("type") not in ("place", "loot") or not p.get("relatedGuideIds"):
                continue
            xy = re.findall(r"\d+", p.get("sourceCoordinatesLiteral") or "") if p.get("x") is None else [p["x"], p["y"]]
            if len(xy) == 2:
                known += [{"x": int(xy[0]), "y": int(xy[1]), "item": i, "area": p.get("nameEn") or p.get("area") or ""}
                          for i in p["relatedGuideIds"] if i in items]
    known = list({(k["x"], k["y"], k["item"]): k for k in known}.values())
    best = top_loot(z)
    doors, key_guide = locks(hide_t["access"], z, best)
    hideout = stations(z, items)
    regions = {p["name"]: cell(p["px"], p["py"]) for p in z["world_regions"]}
    regions.update({n: {"x": x, "y": y} for n, (x, y) in TOWNS.items() if n in regions})
    areas = [dict(cell(p["px"], p["py"]), name=p["name"]) for p in z["explorable_areas"] if p["name"]]
    return {
        "form": FORM, "built": time.strftime("%Y-%m-%d"), "source": BASE,
        "game_version": tasks_t.get("liveVersion") or "", "checked": (tasks_t.get("reviewedAt") or "")[:10],
        "tasks": tasks, "items": items, "keys": keys, "upgrades": upgrades, "recipes": recipes, "loot": loot, "item_spots": known,
        "lz": [dict(cell(p["px"], p["py"]), name=p["name"]) for p in z["landing_zones"]],
        "regions": regions,
        "top_loot": best, "doors": doors, "key_guide": key_guide, "photos": photos(raw), "boxes": containers(z), "hideout": hideout,
        "areas": areas, "hotspots": hotspots(best, areas, regions), "loot_build": z["build"], "loot_date": loot_date(z["build"]),
    }


def ready():
    """Everything the helper cannot start without."""
    d = ROOT / "data"
    return all((d / f).exists() for f in ("guide.json", "compass.npy", "map/align.json", "map/ui.jpg", "map/t7_3.jpg"))


def refresh(raw=None, saved=None, say=lambda text: None):
    say("Getting quests, keys and landing zones")
    raw = json.loads(Path(raw).read_text("utf8")) if raw else download()
    say("Getting loot spots and hideout parts")
    g = build(raw, layers(saved))
    if len(g["tasks"]) < 300 or len(g["lz"]) < 40 or len(g["top_loot"]) < 100 or len(g["doors"]) < 50:
        raise RuntimeError("that looks incomplete; keeping the old data")
    try:
        old = json.loads((ROOT / "data" / "guide.json").read_text("utf8"))
    except (OSError, ValueError):
        old = {}
    if any(len(g[k]) < .8 * len(old.get(k) or ()) for k in ("tasks", "lz", "top_loot", "doors", "loot")):
        raise RuntimeError("a big part is missing; keeping the old data")
    say("Getting the map")
    prepare()
    if not (ROOT / "data" / "map" / "t7_3.jpg").exists():
        cut_tiles()
    say("Getting prices")
    try:
        prices.fetch()
    except Exception as e:                  # the helper works without them
        print("prices:", e)
    out = ROOT / "data" / "guide.json"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(g, ensure_ascii=False), "utf8")
    tmp.replace(out)
    return g


def pictures(g):
    """The slow part, so it may run while the helper is already open. Picks up where it stopped."""
    done = ROOT / "data" / "pictures.done"
    print("new item pictures:", fetch_icons(g), "photos:", fetch_pictures(g))
    done.write_text(time.strftime("%Y-%m-%d"), "utf8")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--raw")
    a.add_argument("--layers", help="folder with already saved map layers")
    args = a.parse_args()
    g = refresh(args.raw, args.layers, print)
    pictures(g)
    print({k: len(v) if hasattr(v, "__len__") and not isinstance(v, str) else v for k, v in g.items()})


if __name__ == "__main__":
    main()
