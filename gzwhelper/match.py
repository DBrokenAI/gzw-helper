"""Turns slightly misread screen text into known task and item names."""
import re
from collections import defaultdict

from rapidfuzz import fuzz, process

ROMAN = re.compile(r"^[ivxl1|!]{1,5}$", re.I)
def own_base(at, faction, towns):
    """Every faction's base says BASE CAMP on the map. Yours is the one beside your own faction's town."""
    known = {f: towns[t] for f, t in FACTION_REGION.items() if t in towns}
    if not at:
        return False
    if faction not in known:            # not seen yet: believe it until it is
        return True
    far = {f: (r["x"] - at[0]) ** 2 + (r["y"] - at[1]) ** 2 for f, r in known.items()}
    return min(far, key=far.get) == faction


FACTION_REGION = {"MSS": "Pha Lang", "CSI": "Kiu Vongsa", "LRI": "Nam Thaven"}
# The three base camps. They look alike from above: a house with a blue roof beside a ring of villas.
BASES = {"CSI": ("Crimson Shield", 133.9, 170.0), "MSS": ("Mithras", 207.6, 171.6), "LRI": ("Lamang Recovery", 172.5, 108.0)}
FACTION_TEXT = {"mithras security": "MSS", "crimson shield": "CSI", "lamang recovery": "LRI"}


def split_name(text):
    """('lab assistant', 'iii'): the numeral is kept apart so II never becomes III."""
    words = re.sub(r"[^\w\s|!]", " ", text.lower().replace("’", "").replace("'", "")).split()
    if len(words) > 1 and ROMAN.match(words[-1]):
        return " ".join(words[:-1]), re.sub(r"[l1|!]", "i", words[-1])
    return " ".join(words), ""


def squash(text):
    """A name without its gaps: screen text often comes as BAD BATCHV. 1, l and | read as i."""
    return re.sub(r"[l1|!]", "i", re.sub(r"[^a-z0-9|!]", "", text.lower()))


class TaskMatcher:
    def __init__(self, tasks):
        self.tasks = tasks
        self.whole = defaultdict(list)
        for tid, t in tasks.items():
            self.whole[squash(t["name"])].append(tid)
        self.by_numeral = defaultdict(lambda: defaultdict(list))
        for tid, t in tasks.items():
            base, num = split_name(t["name"])
            self.by_numeral[num][base].append(tid)

    def find(self, text, faction=None, region=None):
        if exact := self.whole.get(squash(text)):
            return self._one(exact, faction, region)
        base, num = split_name(text)
        if num not in self.by_numeral:
            return None
        pool = self.by_numeral[num]
        if len(base) < 4 and base not in pool:
            return None
        cutoff = 88 if len(base) >= 8 else 93
        hits = process.extract(base, list(pool), scorer=fuzz.ratio, limit=2, score_cutoff=cutoff)
        if not hits or (len(hits) > 1 and hits[0][1] - hits[1][1] < 4):
            return None
        # A numeral stuck to the name: BAD BATCHV is not Bad Batch.
        if not num and (tail := re.search(r"[ivxl1|!]+$", squash(text))) and not squash(hits[0][0]).endswith(tail[0]):
            return None
        return self._one(pool[hits[0][0]], faction, region)

    def _one(self, ids, faction, region):
        if len(ids) > 1 and region:
            ids = [i for i in ids if self.tasks[i]["region"] == region] or ids
        if len(ids) > 1:      # same task name for each faction
            own = [i for i in ids if self.tasks[i]["region"] == FACTION_REGION.get(faction)]
            if len(own) != 1:
                return None
            ids = own
        return ids[0]


# Tile labels the game shortens in ways no rule would guess.
SHORT = {
    "hgh": "Human Growth Hormone", "gpu": "Graphics Card", "imsi": "IMSI Catcher", "aind": "Analog Indicator",
    "ram": "RAM", "cpu": "CPU", "fan": "PC Fan", "psu": "Power Supply", "mmeter": "Multimeter",
    "methol": "Methanol", "paracet": "Paracetamol Bottle", "ibalin": "Ibalin Bottle",
}


def _abbreviates(label, name):
    """How well a short label fits a full name (0 = doesn't). BoneDS, MParts..."""
    lab, words = label.lower(), re.findall(r"[a-z0-9]+", name.lower())
    if not words or not lab or lab[0] != words[0][0]:
        return 0
    if len(lab) < 3 or (len(words) > 1 and lab in words):
        return 0        # "Water" is a drink, not a Water Pump
    full = "".join(words)
    if full.startswith(lab):
        return 0.9 + 0.1 * len(lab) / len(full) if len(lab) >= 4 or lab == full else 0
    # CamelCase pieces must each start a word, in order: Mil+Soft, B... D S
    parts = [p.lower() for p in re.findall(r"[A-Z][a-z]*|[a-z]+|\d+", label)]
    if len(parts) > 1 and len(parts) == len(words) and all(w.startswith(p) for p, w in zip(parts, words)):
        return 0.85
    if len(parts) == 1 and len(lab) >= 6 and len(words) == 1:
        r = fuzz.ratio(lab, full[:len(lab) + 2]) / 100
        return 0.8 * r if r > 0.75 else 0
    return 0


class ItemMatcher:
    def __init__(self, items):
        self.names = {v["name"].lower(): k for k, v in items.items()}
        self.names_by_id = {k: v["name"] for k, v in items.items()}
        self.useful = {k: v["name"] for k, v in items.items() if v["cat"] in ("hideout", "tools")}
        self.cache = {}

    def find(self, label):
        label = label.strip(" .…")
        if label not in self.cache:
            self.cache[label] = self._find(label)
        return self.cache[label]

    def _find(self, label):
        low = label.lower()
        if low in SHORT:
            return self.names.get(SHORT[low].lower())
        if low in self.names:
            return self.names[low]
        # Capital I and small l look the same in the game's font.
        for lab in {label, label.replace("l", "I", 1) if label[1:2] == "l" else label}:
            if lab.lower() in SHORT:
                return self.names.get(SHORT[lab.lower()].lower())
        ranked = sorted(((_abbreviates(label, n), k) for k, n in self.useful.items()), reverse=True)[:2]
        if ranked and ranked[0][0] >= 0.6 and ranked[0][0] - ranked[1][0] >= 0.03:
            return ranked[0][1]
        return None
