"""Where the door codes and the quest keys are, looked up by hand on 2026-12-31. The guides say it in words
or in pictures only. The code itself differs per server, so only its place can be told.

A place is (x, y, how far around it in cells or 0 for right there, what to look for)."""

SAW, LEADERS_FN, LEADERS_MS = (139.10, 144.70), "Carried by the Fort Narith commander, who is at one of three spots", "Carried by the Midnight Sapphire commander, who is at one of three spots"

CODES = {
    "sunny-skies": ("Basement door, its keypad is beside the door on the ground floor", (178.18, 161.42),
                    [(178.18, 161.42, 0, "Post-it note in the bedroom on the top floor of the guest house")]),
    "like-a-boss-vipers-1911-c": ("Door at Na Xieng Farms where the briefcase is. The code is in two halves, you need both", (184.61, 165.86),
                                  [(192.30, 155.02, .1, "First half: sticky note in the big open shed at the eastern hidden poppy field"),
                                   (178.33, 153.20, .1, "Second half: sticky note in the big open shed at the north edge of the southern hidden poppy field")]),
    "like-a-boss-grins-1911-c": ("The coded message", None,
                                 [(189.43, 121.27, .3, "First note, at Fanny Paradise"), (182.41, 126.47, .4, "Second note, at Kahok Car Repair")]),
    "like-a-boss-brokers-m9a1": ("Locked structure at the Kiu Vongsa mayor's mansion. The code is on four notes", (146.3, 171.91),
                                 [(167.7, 158.13, .2, "Sunset Chalet, on a table upstairs in the restaurant"), (157.73, 158.13, .2, "Ban Phouphienge, on a desk in the town hall"),
                                  (151.36, 156.39, .2, "Phiengdao Viewpoint, on a pillar inside the building"), (150.41, 164.9, .3, "Construction site, on a shelf in a container")]),
    "livestock": ("Locked door at Kahok Car Repair", (182.29, 126.44), [(182.76, 127.67, .15, "Isolated house north of the repair shop, in the folder in front of the TV")]),
    "freedom-fighter": ("Locked door at the LLA outpost", (159.62, 150.95), [(159.62, 150.95, .4, "Folder on the table in the main hut of the outpost")]),
    "the-negotiator": ("Door in YBL-1", None, [(142.77, 121.75, .3, "Folder in the office at the main entrance, outside the bunker")]),
    "i-went-i-saw-i-conquered": ("Locked door at the Sawmill", None, [(*SAW, .4, "Folder in front of the saw, in the barbecue area")]),
    "a-voice-from-the-stars-labrat-quest-36": ("Cabinet in the hermit's hut", (164.27, 133.57), [(164.27, 133.57, .15, "Four sticky notes in and around the hut, one of them outside a window")]),
    "duty-to-the-country": ("Locked door", None, [(150.66, 134.76, .9, "Building with the red LLA sign beside the radio mast, on a table next to the radio")]),
    "ripper": ("Door at the back of the building", (201.04, 126.8), [(201.08, 126.82, 0, "Sticky note in front of the TV in the living room")]),
    "the-last-broadcast": ("Server room of the Siang Radio Station", (193.08, 147.17), [(193.22, 147.21, .2, "Main building, upstairs in the office, on the cup of pencils on the desk")]),
    "cult-business": ("Locked room in Ban Pa", None, [(205.93, 136.72, .3, "Stilt house, two doors from the one with the Elder's Room Key")]),
    "mystery-machines": ("Generator room in YBL-1", None, [(142.83, 121.76, .5, "Underground in YBL-1, on the large table in the briefing room")]),
    "the-most-dangerous-game": ("Locked door at Hunter's Paradise", None, [(159.82, 168.69, .8, "Small grey house behind the warehouse, sticky note on the wall above the desk")]),
    "unlisted-flight": ("The cabin at the wind turbine, and the black box at the Sawmill", (135.51, 147.02),
                        [(135.8, 146.95, .4, "For the cabin: sticky note on the red pickup truck near it"), (139.5, 143.97, .2, "For the black box: document in the Sawmill offices")]),
    "no-questions-asked": ("Safe beside the bed in Villa Anna Jana", (172.24, 165.05), [(172.24, 165.05, .15, "Blue post-it in the villa: on a table, a desk, a PC screen or the back of a canvas")]),
    "the-snitch": ("Storage room of the cement factory", (196.26, 132.34), [(195.98, 132.6, .3, "Sticky note on the desk in the office across from the storage room")]),
}

# Keys the guide has no place for, by their plain name.
KEYS = {
    "dropoffboxkey": [(186.96, 159.34, 0, "In the car parked at the riverside shack")],
    "sunnyskiesguesthousebasementkey": [(178.18, 161.42, 0, "Inside the guest house, always at the same spot. The basement door also takes the code")],
    "fortnarithoperationsroomkeycard": [(143.04, 129.39, 0, LEADERS_FN), (142.77, 129.75, 0, LEADERS_FN), (144.64, 127.62, 0, LEADERS_FN)],
    "fortnarithhqarchivekey": [(143.25, 129.45, 1.5, "Carried by enemies in Fort Narith")],
    "fortnarithinfirmaryicukey": [(142.05, 131.05, .3, "In the infirmary: look in the doctor's office on the second floor and on the first floor")],
    "kiuvongsamayorsmansionroomkey": [(146.73, 171.94, .8, "Carried by enemies around the mayor's mansion")],
    "midnightsapphirehotelofficekey": [(171.67, 166.82, 0, LEADERS_MS), (169.86, 167.01, 0, LEADERS_MS), (173.12, 165.58, 0, LEADERS_MS)],
    "sawmillofficestorageroomkey": [(139.03, 144.68, 1.2, "On a table in the shed in the lumber area, or carried by enemies at the Sawmill")],
}
SAME = {"ntdoc": "namthavendoctorsofficekey", "pldoc": "phalangdoctorsofficekey", "hotelsupplyclosetkey": "hotelsupplyclosetkeycard", "msemployeehousingofficekey": "midnightsapphireemployeehousingofficekey"}

# Where the code lies away from its door, it is a stop of its own: {quest: (the step it opens, which of its places)}.
STOPS = {"like-a-boss-vipers-1911-c": (3, (0, 1)), "like-a-boss-grins-1911-c": (1, (0, 1)), "like-a-boss-brokers-m9a1": (1, (0, 1, 2, 3)),
         "livestock": (2, (0,)), "unlisted-flight": (6, (1,))}
GET = "Get the code: "


def along(tid, spots):
    """A quest's places with the ones of its door code put in, before the step that needs it."""
    if tid not in STOPS or not spots:
        return spots
    door, which = STOPS[tid]
    notes = [CODES[tid][2][i] for i in which]
    # The game data may hang a later step on the notes themselves (Broker's): that is this same visit.
    own = [dict(s) for s in spots if s.get("n", 0) <= door or not any(abs(s["x"] - p[0]) < .3 and abs(s["y"] - p[1]) < .3 for p in notes)]
    ns = [round(door - .5 + i / 100, 2) for i in range(len(notes))]
    for s in own:
        if s.get("n", 0) >= door:
            s["after"] = [*(s.get("after") or ()), *ns]
    return own + [{"x": p[0], "y": p[1], "text": GET + p[3][0].lower() + p[3][1:], "n": n, "code": door, "src": "wiki", "exact": p[2] <= .15, **({"r": p[2]} if p[2] > .15 else {})}
                  for n, p in zip(ns, notes)]


def view():
    """For the page."""
    row = lambda p: {"x": p[0], "y": p[1], **({"r": p[2], "exact": False} if p[2] else {"exact": True}), "text": p[3]}
    return {"codes": {t: {"opens": o, "door": d and {"x": d[0], "y": d[1]}, "at": [row(p) for p in l]} for t, (o, d, l) in CODES.items()},
            "keyspots": {k: [row(p) for p in l] for k, l in KEYS.items()}, "keysame": SAME}
