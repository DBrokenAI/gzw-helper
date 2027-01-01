"""What you carry for a quest: what has to be with you before you fly, and what you only pick up out there.

Before you fly: the game's own list of what a quest hands you when you accept it ("requisites"), checked on
all 456 quests on 2026-12-31, and the few things it does not list, looked up by hand. Keys are kept apart (`codes`).
"""
import re

TRACKER, MULTI = "item-quest-is-quest-item-gpstracker", "item-quest-is-quest-item-survival-multitool"
SENT = "You got it when you accepted the quest. Look in your messages and your locker"
# quest: [item, how many, in which steps one is used, where it is, does it stay yours]
_T = lambda n, use: [(TRACKER, n, use, SENT, False)]
TAKE = {
    **{f"controlled-delivery{r}": _T(1, "gps tracker") for r in ("", "-ii", "-iii", "-iv", "-v", "-vi", "-vii", "-viii")},
    "dishonest-practices": _T(1, "tracker"),
    "hide-and-seek": _T(2, "^mark a "),
    "jetsnmarks": _T(3, "position of a military jet"),
    **{f"last-farewell-{r}": _T(1, "^mark the location") for r in ("gunny-quest-5a", "gunny-quest-5b", "gunny-quest-5c", "ii")},
    "freedom-for-all": [("item-quest-is-quest-item-unsupplies", 1, "package from your locker", "In your locker", False)],
    "postman-rings-twice": [("item-quest-is-quest-item-supplies-for-poor", 1, "supplies in a box", SENT, False)],
    "handyman": [(MULTI, 1, "repair the radio tower", SENT, True)],
    "hacker": [("item-quest-is-quest-item-camera-wiretap", 4, "hack the camera at|hack the camera in", SENT + ". Lost it? Handshake sells it", False),
               (MULTI, 1, "hack the (radio|central|satellite)", SENT + ". Lost it? Handshake sells it", True)],
    "controlled-substances": [("item-advanced-hacking-tool", 1, "west wing|pure sample", "You build it in the workshop of your hideout", True)],
    **{f"native-negotiations-handshake-quest-79{r}": [("item-quest-is-quest-item-briefcase", 1, "place the briefcase", "In the command tent at your base camp", False)] for r in "abc"},
}
NO_ROOM = re.compile(r"can't be picked up", re.I)
ROOM = re.compile(r"(\d) ?x ?(\d)")
_same = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())


def requisites(q):
    """[[item slug, how many]] the game hands you with a quest, or []."""
    return [[r["item"]["slug"], r.get("count") or 1] for r in q.get("requisites") or () if r.get("kind") == "item" and (r.get("item") or {}).get("slug")]


def take(tid, items, fresh=None):
    """Things to have with you before you leave. fresh: the game's list, newer than the one above after a patch."""
    out = [{"id": i, "name": items[i]["name"] if i in items else i, "n": n, "use": use, "where": where, **({"keeps": True} if keeps else {})}
           for i, n, use, where, keeps in TAKE.get(tid, ())]
    for slug, n in fresh or ():
        i = "item-quest-" + slug
        old = next((o for o in out if o["id"] == i), None)
        if old:
            old["n"] = n
        elif i in items:
            out.append({"id": i, "name": items[i]["name"], "n": n, "use": "", "where": SENT})
    return out


def find(tid, task, howto, faction, items):
    """Things you only get out there, with the room they need in your backpack when somebody wrote it down."""
    out, have = [], {_same(t["name"]) for t in take(tid, items)}
    for n in (howto or {}).get("needs", ()):
        if n.get("key") or _same(n["name"]) in have or n["for"] and faction not in n["for"] or NO_ROOM.search(n["note"]):
            continue
        m = ROOM.search(n["note"])
        out.append({"name": n["name"], **({"room": f"{m[1]} x {m[2]}"} if m else {})})
    for h in task.get("hand") or ():
        if _same(h["name"]) not in have and not any(_same(h["name"]) in _same(o["name"]) or _same(o["name"]) in _same(h["name"]) for o in out):
            out.append({"name": h["name"], **({"n": h["n"]} if h["n"] > 1 else {})})
    return out
