"""Mistakes in the guide's own map points, found by checking every point against
its goal, the aerial photo and the in-game map (2026-12-30). A few spots belong
to one task and were copied into others by the source. "Duty to the Country" keeps both
of its places: the text says FN-3, but walkthroughs found the body in YBL-1."""
from math import hypot

# task: spots that contradict the task's own text
WRONG = {
    "groundbreaking-prototype": [(173.65, 168.79), (172.22, 168.22)],       # Fort Narith, not the lake at Midnight Sapphire
    "binary-choir": [(173.65, 168.79), (172.22, 168.22)],                   # a motel in Savanpha village
    "dirge-of-the-fallen": [(138.61, 144.34), (139.29, 144.6)],             # inside YBL-1, not the Sawmill
    "lagoon-shipment": [(138.61, 144.34), (139.29, 144.6)],                 # around Blue Lagoon, not the Sawmill
    "cutthroat-island": [(202.87, 119.21), (205.6, 116.7)],                 # the stilt houses of Ban Pa, not Blue Lagoon
    "girls-just-wanna-have-fun": [(141.23, 132.25)],                        # Villa Elena at Midnight Sapphire
    "garbage-disposal": [(141.23, 132.25)],                                 # the dumping ground
    "when-a-tree-falls": [(141.23, 132.25)],                                # the road south of the Sawmill
    "hacking-to-the-limit": [(207.44, 138.9)],                              # Pha Lang Airfield, not Ban Pa
    "its-like-cutting": [(198.34, 129.83)],                                 # the Sawmill's toilet, not Tiger Bay
    "cache-retrieval-gunny-quest-1a": [(199.96, 163.57)],                   # the contractor lies beside the cache
    "cache-retrieval-gunny-quest-1b": [(172.36, 119.87)],
    "cache-retrieval-gunny-quest-1c": [(172.36, 119.87)],                   # Kiu Vongsa, not Nam Thaven
}
WRONG |= {t: [(142.6, 130.54)] for t in ("chameleon-g3-zh", "chameleon-glock-18c-wb", "chameleon-sa-vz-58-bd", "chameleon-aug-a3-ds",
                                         "chameleon-benelli-m4-re", "chameleon-l403a1-sg")}      # a Fort Narith spot in tasks for other towns
# where the text itself names a known place: (part of the goal, x, y). Shown as an area to search.
NAMED = {
    "groundbreaking-prototype": [("one of the hangars", 144.16, 127.76), ("Narith HQ", 143.19, 129.49)],
    "binary-choir": [("motel rooms", 145.3, 130.14)],
    "dirge-of-the-fallen": [("Locate the first military", 142.99, 121.9), ("Locate the second military", 142.99, 121.9), ("Locate the third military", 142.99, 121.9)],
    "cutthroat-island": [("stilt houses", 205.93, 136.72)],
}


# moved by a patch the guide has not caught up with: task, part of the goal, x, y, new text
MOVED = [("like-a-boss-burans-ak-74n", "encryption hard drive", 143.19, 129.49,
          "Locate the encryption hard drive in the communications room of the Fort Narith HQ (moved there in patch 0.5.2.0, no hacking tool needed)")]


# worth a look besides the place the game marks: walkthroughs found it here
ALSO = {"duty-to-the-country": [{"x": 142.46, "y": 121.91, "exact": True, "text": "Not at FN-3? Walkthroughs found the body here, in YBL-1"}]}


def correct(guide):
    """Changes the guide in place. Doing it twice changes nothing."""
    for tid, t in guide["tasks"].items():
        spots = t.get("spots") or []
        # The game draws the area of a step, so an exact point far outside it belongs to something else.
        area = lambda s: [a for a in spots if not a["exact"] and a["text"] == s["text"]]
        t["spots"] = [s for s in spots if not s["exact"] or not area(s) or min(hypot(a["x"] - s["x"], a["y"] - s["y"]) for a in area(s)) <= 2.6]
        t["spots"] += [dict(p) for p in ALSO.get(tid, ()) if p not in t["spots"]]
    for tid, t in guide["tasks"].items():
        spots = t.get("spots") or []
        bad = WRONG.get(tid, [])
        lost = [s for s in spots if any(hypot(s["x"] - x, s["y"] - y) < .1 for x, y in bad)]
        keep = [s for s in spots if s not in lost]
        for part, x, y in NAMED.get(tid, []):
            text = next((s["text"] for s in lost if part in s["text"]), None)
            if text:
                keep.append({"x": x, "y": y, "exact": False, "text": text})
        # An exact spot and the middle of its area are one place, not two stops.
        t["spots"] = [s for s in keep if s["exact"] or not any(
            q["exact"] and q["text"] == s["text"] and hypot(q["x"] - s["x"], q["y"] - s["y"]) < 2.6 for q in keep)]
        # No step has a place: the quest's own mark on the in-game map, unless it is loot found anywhere.
        if not t["spots"] and t.get("mark") and all(h["slug"].startswith(("is-quest", "is-intel")) for h in t.get("hand") or ()):
            t["spots"] = [dict(t["mark"], exact=False, text=(t.get("goals") or [t.get("summary") or t["name"]])[0])]
    for tid, part, x, y, text in MOVED:
        for s in guide["tasks"].get(tid, {}).get("spots") or []:
            if part in s["text"] and "communications room" not in s["text"]:       # the source knows by itself now
                s.update(x=x, y=y, exact=False, text=text)
    return guide
