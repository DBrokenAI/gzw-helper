from gzwhelper import wiki

PAGE = """{{Infobox quest
 |vendor     =[[Banshee]]
}}
==Objectives==
* not this
==Guide==
===Required Items===
{| class="fandom-table"
|-
!Faction
!Icon
!Item name
!Provided
!Amount
!Notes
|-
|MSS
|<center>[[File:X icon.png|50px]]</center>
|[[NT Doc|Nam Thaven Doctor's Office Key]]
|<center>[[File:Red Cross.png|50px]]</center>
|<center>1</center>
|Opens the office.<br>Dropped by [[enemies]].
|}
===Investigate the house and report to [[Banshee]]===
The player have to use the [[Hangar 03 Key]].
<gallery widths="300">
File:House A.png|The [[house|building]].
File:Banshee banner.png|no
</gallery>
====Basement access code====
The 4-digit code is on a note.[[File:code_b.jpg|thumb|Where the code is|430x430px]]
===Access the database | Retrieve the drive and report back to Banshee===
<gallery>
File:PC.png|thumb|The computer
</gallery>
===LRI===
Only for them.
===Something else===
<gallery>
File:Else.png
</gallery>
===Attachments===
<gallery>
File:Paper.png|a paper
</gallery>
"""
KEY = """{{Infobox key
 | usage         = Unlocks '''Hangar 03'''
}}
==Key Location==
* In pockets of enemies
* On a desk
==Lock Location==
This key opens the door at 177 , 158
<gallery>
File:Door.png|The door.
</gallery>
==Behind the lock==
* loot
"""
STEPS = ["Investigate the house and report to Banshee", "Access the database", "Extract the drive", "Leave the area"]


def made(vendor="Banshee"):
    task = {"name": "Sunny skies", "vendor": vendor, "spots": [{"text": s} for s in STEPS], "goals": []}
    names = ["House A.png", "Code b.jpg", "PC.png", "Else.png", "Door.png"]
    return wiki.build({"t": task}, {"Sunny Skies": {"at": "2026-10-24T00:00:00Z", "text": PAGE}}, {"Hangar 03 Key": {"at": "2026-04-12T00:00:00Z", "text": KEY}},
                      {n: "https://static.wikia.nocookie.net/" + n for n in names})


def test_each_picture_is_on_its_own_step():
    s = made()["tasks"]["t"]["steps"]
    house, code = s[wiki.same(STEPS[0])]
    assert house["pics"] == [["wiki-house-a-png.jpg", "The building."]] and house["text"].startswith("You need to use the Hangar 03 Key")
    assert code["code"] and code["pics"] == [["wiki-code-b-jpg.jpg", "Where the code is"]]
    assert s[wiki.same(STEPS[1])] == s[wiki.same(STEPS[2])] and s[wiki.same(STEPS[1])][0]["pics"][0][1] == "The computer"
    assert wiki.same(STEPS[3]) not in s


def test_what_fits_no_step_is_kept_apart():
    more = made()["tasks"]["t"]["more"]
    assert [p["title"] for p in more] == ["LRI", "Something else"] and more[0]["for"] == ["LRI"]


def test_keys_and_where_they_are():
    d = made()
    k = d["keys"]["hangar03key"]
    assert k["where"] == ["In pockets of enemies", "On a desk"] and k["cell"] == [177, 158] and k["door"][0][1] == "The door." and "Hangar 03" in k["opens"]
    n = d["tasks"]["t"]["needs"][0]
    assert n["name"] == "Nam Thaven Doctor's Office Key" and n["for"] == ["MSS"] and "Dropped by enemies" in n["note"]


def test_another_vendors_quest_with_the_same_name():
    assert not made("Gunny")["tasks"]


def test_unsure_headings_match_nothing():
    steps = ["Search for the supplies at the farm", "Search for the supplies at the shack", "Pick up the magazine", "Locate the computer"]
    for title in ("Supplies", "Deliver the magazine to Gunny", "Locate the diary", "Key Spawn #1"):
        assert wiki.step_of(title, steps) is None, title
    assert wiki.step_of("Rice Depot", ["Search the Rice Depot for intel", "Leave"]) == "Search the Rice Depot for intel"


def test_pictures_only_from_the_wiki(tmp_path):
    h = wiki.Howto(tmp_path)
    h.d = {"files": {"wiki-a.jpg": "http://127.0.0.1/secret"}}
    assert h.picture("wiki-a.jpg") is None and h.picture("../guide.json") is None
    assert h.pictures_of(["nothing"]) == []
