"""Places of quest steps that the game's data leaves out, each looked up by hand on 2026-12-31.

The mark on the in-game map is only the general place of a quest. For "Like a Boss - Kaptei's
Glock 17" it lies 1.3 km from the first step, for Viper's key 900 m. So a step without a place of
its own must not simply get that mark. Sources:
  map   measured on a wiki picture of the in-game map, from landing zones seen on it (they fit within 4 m)
  twin  another vendor asks for the same thing, and that quest has the exact spot
  text  the briefing or the wiki names the building, and its place is known"""
from math import hypot

HQ_RLSL, TELESCOPE, HAMLET = (150.80, 140.43), (151.52, 140.80), (152.95, 159.01)
HQ_NORTH, RESEARCH = (169.25, 152.45), (169.33, 151.02)

# quest: (start of the step, (x, y), how far around it to look in cells or 0 for the spot itself, source)
PLACES = {
    "like-a-boss-kapteis-glock-17": [("Investigate the Khamhao", (134.18, 131.60), .5, "map")],
    "like-a-boss-colonels-type-51": [("Investigate the Tiger Bay Municipal", (199.76, 129.88), .3, "text")],
    "like-a-boss-firebrands-aks-74u": [("Investigate Ban Nong", (150.5, 120.2), .8, "text")],
    "like-a-boss-yens-m700": [("Eliminate the hostiles in and around the sawmill", (139.3, 144.7), 1.5, "text"),
                              ("Eliminate the hostiles in and around  Pha Lang", (182.7, 158.7), 2, "text")],
    "a-shot-in-the-dark": [("Locate the client list", (159.09, 163.58), 0, "twin")],
    "dirt-digger": [("Locate the SD card", (171.58, 166.80), 0, "twin")],
    "felony-and-punishment": [("Search the first piece of luggage", (171.85, 166.58), 0, "twin")],
    "no-escape": [("Locate the folder in Fort Narith HQ", (143.36, 129.21), 0, "twin")],
    "line-in-the-sand": [("Locate a stash", (204.05, 139.12), 0, "twin")],
    "covert-research-main-quest-5a": [("Bring the cargo", (201.20, 162.22), 0, "twin")],
    "covert-research-main-quest-5b": [("Retrieve the cargo", (171.54, 119.49), 0, "twin")],
    "covert-research-main-quest-5c": [("Retrieve the cargo", (142.07, 162.07), 0, "twin")],
    "spit-out-the-poison": [("Locate the poison", (141.72, 134.13), 0, "twin"), ("Locate the poison", (142.15, 134.05), 0, "twin")],
    "too-close-to-the-sun": [("Locate the flight recorder", (187.99, 154.06), 0, "twin")],
    "local-golf-star": [("Locate the golf club", (169.04, 169.00), 0, "twin")],
    "neighborly-help": [("Check the first fuel gauge", (145.23, 126.86), .3, "map"), ("Check the second fuel gauge", (145.23, 126.86), .3, "map")],
    "girls-just-wanna-have-fun": [("Search the Midnight Sapphire", (173.66, 164.98), .3, "map")],
    "unattainable-luxury": [("Locate the diary", (200.22, 152.18), .3, "text")],
    "lethal-dose": [("Collect samples from the first", HAMLET, .8, "text"), ("Collect samples from the second", HAMLET, .8, "text")],
    "a-tiding-of-magpies": [("Locate the phone", (170.85, 161.10), .8, "text")],
    "hacking-to-the-limit": [("Use the USB autocracker", (182.7, 158.7), 1.2, "text")],
    "at-dooms-gate": [("Investigate the supply yard", (170.47, 153.70), .35, "map"), ("Locate intel in the accommodations", (171.44, 152.63), .35, "map"),
                      ("Locate intel in the offices", (170.36, 152.78), .3, "map"), ("Hack the radio tower", (169.61, 151.91), .3, "map"),
                      ("Gain access to the server", HQ_NORTH, .35, "map"), ("Locate a file", HQ_NORTH, .35, "map")],
    "silent-night": [("Locate intel in the adjacent offices", (149.15, 140.40), .3, "map"), ("Investigate the garages", (149.63, 140.54), .3, "map"),
                     ("Investigate the makeshift infirmary", (150.78, 142.27), .3, "map"), ("Search the administrative parts", (150.70, 141.96), .7, "map"),
                     ("Search the commander's office", HQ_RLSL, .35, "map"), ("Locate the commander's laptop", HQ_RLSL, .35, "map")],
    "distant-voice": [("Access the first server", HQ_RLSL, .35, "map"), ("Access the second server", HQ_RLSL, .35, "map"), ("Locate intel in the archive", HQ_RLSL, .35, "map"),
                      ("(Optional) Check if the backup generator", (149.60, 140.09), .2, "map"), ("(Optional) Check if the lockdown", (151.32, 139.97), .2, "map"),
                      ("Establish a remote connection", TELESCOPE, .4, "map"), ("Search the archive for intel", TELESCOPE, .4, "map"),
                      ("Search the computer labs", TELESCOPE, .4, "map"), ("Search the main computer lab", TELESCOPE, .4, "map"),
                      ("Locate the current experiment", (151.97, 141.04), .2, "map")],
    "fragile-equilibrium": [("Place the container", RESEARCH, .4, "map"), ("Locate the control terminal", RESEARCH, .4, "map"), ("Find out the whereabouts", RESEARCH, .4, "map"),
                            ("Search the hospital", (171.45, 150.89), .4, "map"), ("Use the hardware key", RESEARCH, .4, "map"), ("Initiate the boot-up", RESEARCH, .4, "map"),
                            ("Activate the machine", RESEARCH, .4, "map"), ("Extract the data drive", RESEARCH, .4, "map")],
    # the game's own circle, made smaller
    "in-the-trenches": [("Read and report the LLA Internal", (130.57, 150.90), .2, "map"), ("Read and report the LLA Operational", (129.90, 151.21), .2, "map"),
                        ("Read and report the LLA Strategic", (130.42, 149.75), .2, "map")],
    "last-flight": [("Search the airfield", (177.23, 160.46), .4, "map")],
    "last-farewell-ii": [("Mark the location", (167.05, 169.44), .25, "map")],
    "left-behind-ii": [("Confirm the identity", (167.05, 169.44), .25, "map")],
    "garbage-disposal": [("Go to Savanpha village", (146.61, 128.32), .3, "map"), ("Go to the dumping ground", (144.63, 133.58), .3, "map")],
    "the-mistress": [("Search the convenience store", (198.67, 130.64), .25, "map")],
    "observation-duty": [("Determine the status", (148.15, 131.90), .5, "map")],
    "they-are-everywhere": [("Search along the river", (187.70, 133.45), .2, "map")],
    "aye-aye-captain": [("Investigate the boat", (201.05, 131.40), .25, "map")],
    "domesticated-rat": [("Go to the shack south", (159.40, 165.05), .25, "map")],
    "the-trickster": [("Find out what happened to Somsak", (198.15, 141.09), .25, "map"), ("Locate the building in the northern", (195.87, 133.95), .25, "map")],
    "seeker-of-change": [("Search Savanpha village", (145.97, 130.41), .25, "map"), ("Head to Fort Narith barracks", (141.49, 132.09), .3, "map")],
}
# worth knowing beside the place itself. A place nobody writes down gets what is known, not a guess.
NOTES = {"fragile-equilibrium": [("Retrieve the hardware key", "The game marks the temple ruins inside Ground Zero once this step is open")],
         "sunken-hope": [("Neutralize the enemies", "The game only gives the middle of a very large area. Blue Lagoon itself is at 203, 117")],
         "unprotected-lab-rat-quest-28": [("Locate", "The wiki text and pictures here are for another faction. Go by the map")],
         "unprotected-lab-rat-quest-28c": [("Locate", "The wiki text and pictures here are for another faction. Go by the map")],
         "like-a-boss-vipers-1911-c": [("Retrieve the briefcase", "The door code is in two parts, on notes at the hidden poppy fields in cells 192, 155 and 178, 153")],
         "like-a-boss-grins-1911-c": [("Decipher the coded", "The two parts of the code are on notes in cells 189, 121 and 182, 126")]}
straight = lambda t: t.replace("’", "'")


def settle(tid, steps):
    """The steps of a quest with these places filled in. An area the game itself gives for a step is only made smaller, never moved."""
    out, done = [], set()
    for s in steps:
        text = straight(s["text"])
        hits = [p for p in PLACES.get(tid, ()) if text.startswith(p[0])]
        if hits and not s.get("exact") and ("x" not in s or s.get("mark") or hypot(s["x"] - hits[0][1][0], s["y"] - hits[0][1][1]) <= max(1, s.get("r", 0))):
            if s["n"] in done:
                continue
            done.add(s["n"])
            rest = {k: v for k, v in s.items() if k not in ("x", "y", "r", "exact", "mark", "old")}
            for _, (x, y), r, src in hits:
                out.append(rest | {"x": x, "y": y, "exact": not r, "src": src} | ({"r": r} if r else {}))
            continue
        note = next((n for start, n in NOTES.get(tid, ()) if text.startswith(start)), None)
        out.append(s | {"note": note} if note else s)
    return out


def sure(s, seen=()):
    """How sure a step's place is. seen: places the wiki names in this quest.
    checked: the game data and the wiki agree, one: only the game data, area: only roughly where, mark: just the quest's
    own mark, wiki: looked up by hand because the game gives no exact place, twin: another vendor's quest for the same thing."""
    if s.get("src"):
        return "twin" if s["src"] == "twin" else "wiki"
    if any(hypot(s["x"] - x, s["y"] - y) <= 1.1 for x, y in seen):
        return "checked"
    if s.get("mark"):
        return "mark"
    return "one" if s.get("exact", True) else "area"
