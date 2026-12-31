"""How to do each quest step, from the community wiki (gray-zone-warfare.fandom.com, CC BY-SA):
what to do, pictures of the place, which key or code a door needs, and where to find that key.
Everything stays on this PC, in data/howto.json and data/photos."""
import json
import re
import time
from pathlib import PurePath

from rapidfuzz import fuzz

from .paths import HOME as ROOT

API = "https://gray-zone-warfare.fandom.com/api.php"
PAGE = "https://gray-zone-warfare.fandom.com/wiki/"
UA = {"User-Agent": "Mozilla/5.0 (compatible; generic-client)"}
FORM = 1
DULL = re.compile(r"\bicon\b|banner|red cross|green check|check ?mark|attachment", re.I)
SKIP = re.compile(r"^(briefing|objectives?|rewards?|failure penalty|attachments?|required items|gallery|trivia|see also|references)$", re.I)
FACTIONS = ("LRI", "CSI", "MSS")
IS_KEY = re.compile(r"\bkey( ?card)?s?\b", re.I)
CODE = re.compile(r"\b(keypad|\d-digit|(door|access|room)( \w+)? code|code location|code (for|to) )", re.I)
same = lambda t: re.sub(r"[^a-z0-9]", "", t.lower().replace("&", "and"))


def plain(t):
    """Wiki markup as ordinary text."""
    t = re.sub(r"<!--.*?-->|<ref.*?</ref>", "", t, flags=re.S)
    t = re.sub(r"\{\{[^{}]*\}\}", "", t)
    t = re.sub(r"\[\[(?:File|Image|Category):(?:[^\[\]]|\[\[[^\]]*\]\])*\]\]", "", t, flags=re.I)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\[https?://\S+ ([^\]]*)\]", r"\1", t)
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]*>|'''?|\]\]|\[\[", "", t).replace("\ufffd", "'").replace("&nbsp;", " ")
    t = re.sub(r"\bThe players?(?: will)? (?:have|has|needs?) to gets?\b", "You need to get", t, flags=re.I)
    t = re.sub(r"\bThe players?(?: will)? (?:have|has|needs?) to\b", "You need to", t, flags=re.I)
    return re.sub(r"[ \t]+", " ", re.sub(r"\s*\n\s*", "\n", re.sub(r"^[*#:;]+\s*", "", t, flags=re.M))).strip()


def pics(t):
    """[file, caption] for every picture in a piece of a page, in order."""
    out = []
    for m in re.finditer(r"(?:File|Image):([^|\]\n\[]+?\.(?:png|jpe?g|webp))([^\n]*)", t, re.I):
        name = m[1].strip().replace("_", " ")
        if DULL.search(name):
            continue
        name, rest = name[0].upper() + name[1:], m[2]
        if m.start() >= 2 and t[m.start() - 2:m.start()] == "[[":           # [[File:x.png|thumb|caption]]
            rest = re.split(r"\]\](?!\w)|\[\[(?:File|Image):", rest)[0]
        parts = [p for p in re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", rest).split("|")
                 if p.strip() and not re.fullmatch(r"\s*(thumb|left|right|center|centered|none|frameless|frame|border|[\dx]+px)\s*", p)]
        if name not in [o[0] for o in out]:
            out.append([name, plain(parts[-1]) if parts else ""])
    return out


def needed(t):
    """The rows of "Required Items": name, page, note, for which faction."""
    out = []
    for table in re.findall(r"\{\|.*?\n\|\}", t, re.S):
        head = [plain(h).lower() for h in re.findall(r"^!(.*)$", table, re.M)]
        if "item name" not in head:
            continue
        for row in re.split(r"^\|-.*$", table, flags=re.M)[1:]:
            cells = [c.strip() for c in re.split(r"^\|", row, flags=re.M)[1:]]
            if len(cells) < len(head):
                continue
            c = dict(zip(head, cells))
            link = re.search(r"\[\[([^\]|]+)(?:\|([^\]]*))?\]\]", c["item name"])
            name = plain(c["item name"])
            who = [f for f in FACTIONS if f in c.get("faction", "")]
            if name:
                out.append({"name": name, "page": link[1].strip() if link else name, "note": plain(c.get("notes", "")).replace("\n", " "),
                            "given": "check" in c.get("provided", "").lower(), "for": who if len(who) < 3 else []})
    return out


def sections(t):
    """A page's guide in parts: title, level, text, pictures, keys named there, faction."""
    parts = re.split(r"^==\s*Guide\s*==\s*$", t, flags=re.M)
    t = parts[-1]
    t = re.sub(r"\{\|.*?\n\|\}", "", t, flags=re.S)
    out, title, level, who, off = [], "", 0, [], 0
    for bit in re.split(r"^(=+[^=\n].*?=+\s*|\|-\|.*|<tabber>.*|</tabber>.*)$", t, flags=re.M):
        h = re.fullmatch(r"(=+)\s*(.*?)\s*=+\s*", bit)
        tab = re.fullmatch(r"(?:\|-\||<tabber>)\s*([^=]*)=?.*", bit)
        if h:
            level, title = len(h[1]), plain(h[2])
            off = 0 if off and level <= off else off
            if SKIP.match(title) and not off:
                off = level
            who = [f for f in FACTIONS if re.search(rf"\b{f}\b", title)] or (who if level > 3 else [])
            continue
        if tab:
            who = [f for f in FACTIONS if f in tab[1]]
            continue
        if bit.startswith("</tabber>"):
            who = []
            continue
        text, p = plain(re.sub(r"<gallery.*?</gallery>", "", bit, flags=re.S)), pics(bit)
        if off or not (text or p):
            continue
        keys = [m[0].strip() for m in re.findall(r"\[\[([^\]|]+)(\|[^\]]*)?\]\]", bit) if IS_KEY.search(m[0] + m[1])]
        out.append({"title": title, "level": level, "text": re.sub(r"^(thumb|\|.*)$", "", re.sub(r"^\W*(File|Image):.*$", "", text, flags=re.M), flags=re.M).strip(), "pics": p,
                    "keys": list(dict.fromkeys(keys)), "code": bool(CODE.search(title + " " + text)), "for": who})
    return out


HAND = re.compile(r"^(deliver|bring|hand|report|return|store|place|plant)\b", re.I)
SMALL = set("the a an and at in on of to for from with by its is are it find locate search investigate retrieve extract pick up collect get out any what who near nearby".split())


def core(t):
    """What a step is about, without the verb in front and "and report back to ..." behind."""
    t = re.split(r"\b(?:and|then) (?:report|hand|deliver|bring|return|store|give|place)\b", t, flags=re.I)[0]
    return [w for w in re.findall(r"[a-z0-9]+", t.lower().replace("\u2019", "'").replace("'s", "")) if w not in SMALL]


def step_of(title, steps):
    """The one step a heading is about, or None when that is not certain."""
    best = max(((fuzz.ratio(same(title), same(s)), s) for s in steps), default=(0, None))
    if best[0] >= 86:
        return best[1]
    mine = core(title)
    if not mine:
        return None
    hits = []
    for s in steps:
        its = core(s)
        if its and bool(HAND.match(title)) == bool(HAND.match(s)) and (mine == its or len(" ".join(mine)) > 7 and set(mine) <= set(its)):
            hits.append(s)
    return hits[0] if len({same(s) for s in hits}) == 1 else None


def by_step(parts, steps):
    """Which part tells about which step. A smaller heading belongs to the step above it;
    what fits no step is kept apart, never put on a step by guessing."""
    out, rest, now, depth = {}, [], None, 9
    for p in parts:
        found = list(dict.fromkeys(same(s) for one in p["title"].split("|") if one.strip() and (s := step_of(one, steps))))
        if found:
            now, depth = found[0], p["level"]
            for also in found[1:]:              # one heading for two steps
                out.setdefault(also, []).append(p)
        elif not (now and p["level"] > depth):
            now = None
        (out.setdefault(now, []) if now else rest).append(p)
    if not out and rest and len({same(s) for s in steps}) == 1:
        return {same(steps[0]): rest}, []
    return out, rest


def key_page(t):
    """Where a key is found, what it opens, and what its door looks like."""
    def part(name):
        m = re.search(rf"^==+\s*{name}\s*==+\s*$(.*?)(?=^==[^=]|\Z)", t, re.M | re.S | re.I)
        return m[1] if m else ""
    use = re.search(r"^\s*\|\s*usage\s*=\s*(.*)$", t, re.M)
    clean = lambda s: re.sub(r"<gallery.*?</gallery>", "", s, flags=re.S)
    at = re.search(r"\b(\d{3})\s*[,:/]\s*(\d{3})\b", part("Lock Location"))
    return {"opens": plain(use[1]) if use else "", "where": [w for w in plain(clean(part("Key Location"))).split("\n") if w][:8],
            "spot": pics(part("Key Location"))[:6], "door": pics(part("Lock Location"))[:4], "cell": [int(at[1]), int(at[2])] if at else None}


def build(tasks, pages, keys, files):
    """The whole of data/howto.json. `pages` and `keys` are {title: {at, text}}, `files` {file: address}."""
    by = {}
    for title, p in pages.items():
        for n in [title] + p.get("from", []):
            by.setdefault(same(n), (title, p))
    twins = {}
    for t in tasks.values():
        twins[t["name"]] = twins.get(t["name"], 0) + 1
    shot = lambda l: [[photo(f), c] for f, c in l if f in files]
    ids, out = {}, {}

    def key(page):
        kid = same(page)
        if kid not in ids:
            k = keys.get(page)
            ids[kid] = dict(key_page(k["text"]), at=k["at"][:10]) if k else {"opens": "", "where": [], "spot": [], "door": [], "cell": None}
            ids[kid].update(name=page, spot=shot(ids[kid]["spot"]), door=shot(ids[kid]["door"]))
        return kid

    for tid, t in tasks.items():
        title, p = by.get(same(t["name"]), (None, None))
        vendor = re.search(r"\|\s*vendor\s*=\s*(.*)", p["text"]) if p else None
        if not p or vendor and plain(vendor[1]) and same(t["vendor"]) not in same(vendor[1]):
            continue                            # another vendor's quest with the same name
        steps = list(dict.fromkeys([s["text"] for s in t["spots"] + t.get("steps", []) if s.get("text")] + t["goals"]))
        parts = sections(p["text"])
        for s in parts:
            s["pics"], s["keys"] = shot(s["pics"]), [key(k) for k in s["keys"]]
        mine, rest = by_step(parts, steps)
        items = [dict(i, key=key(i["page"]) if IS_KEY.search(i["name"]) else None) for i in needed(p["text"])]
        if mine or rest or items:
            out[tid] = {"page": PAGE + title.replace(" ", "_"), "at": p["at"][:10], "steps": mine, "more": rest, "needs": items, "towns": twins[t["name"]] > 1}
    return {"form": FORM, "made": round(time.time()), "tasks": out, "keys": ids, "files": {photo(f): a for f, a in files.items()}}


def photo(name):
    """The name a wiki picture gets on this PC."""
    return "wiki-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") + ".jpg"


def download(tasks, say=lambda text: None):
    import requests
    s = requests.Session()

    def ask(**q):
        time.sleep(.3)
        r = s.post(API, data=dict(q, action="query", format="json", formatversion=2), headers=UA, timeout=30)
        r.raise_for_status()
        return r.json()

    def texts(names):
        out = {}
        for i in range(0, len(names), 40):
            q = ask(prop="revisions", rvprop="content|timestamp", rvslots="main", redirects=1, titles="|".join(names[i:i + 40]))["query"]
            back = {}
            for r in q.get("normalized", []) + q.get("redirects", []):
                back.setdefault(r["to"], []).append(r["from"])
            for p in q.get("pages", []):
                if p.get("revisions"):
                    r = p["revisions"][0]
                    out[p["title"]] = {"at": r["timestamp"], "text": r["slots"]["main"]["content"], "from": back.get(p["title"], [])}
        return out

    say("Getting how-to notes for each quest step")
    titles, more = {}, {}
    while True:                                 # the wiki writes some names with other capitals
        d = ask(list="allpages", aplimit=500, apfilterredir="nonredirects", **more)
        titles.update({same(p["title"]): p["title"] for p in d["query"]["allpages"]})
        if "continue" not in d:
            break
        more = {"apcontinue": d["continue"]["apcontinue"]}
    pages = texts(sorted({titles.get(same(t["name"]), t["name"]) for t in tasks.values()}))
    asked = {k for p in pages.values() for s in sections(p["text"]) for k in s["keys"]} | {i["page"] for p in pages.values() for i in needed(p["text"]) if IS_KEY.search(i["name"])}
    keys = texts(sorted(asked))
    for title, k in list(keys.items()):
        for n in k["from"]:
            keys[n] = k
    names = sorted({f for p in pages.values() for s in sections(p["text"]) for f, _ in s["pics"]}
                   | {f for k in keys.values() for part in ("spot", "door") for f, _ in key_page(k["text"])[part]})
    files = {}
    for i in range(0, len(names), 50):
        for p in ask(prop="imageinfo", iiprop="url", iiurlwidth=1280, titles="|".join("File:" + n for n in names[i:i + 50]))["query"].get("pages", []):
            if p.get("imageinfo"):
                files[p["title"].split(":", 1)[1]] = p["imageinfo"][0].get("thumburl") or p["imageinfo"][0]["url"]
    return pages, keys, files


class Howto:
    """The how-to notes on this PC, and their pictures, fetched the first time they are wanted."""
    def __init__(self, data=None):
        self.data = data or ROOT / "data"
        self.file = self.data / "howto.json"
        self.d = self.read()

    def read(self):
        try:
            d = json.loads(self.file.read_text("utf8"))
            return d if d.get("form") == FORM else {}
        except (OSError, ValueError):
            return {}

    def cells(self, tid):
        """The map squares the wiki names in a quest, as their middles."""
        h = self.d.get("tasks", {}).get(tid)
        if not h:
            return []
        parts = h["more"] + [p for l in h["steps"].values() for p in l]
        found = re.findall(r"\b(1\d\d|2[0-3]\d)\s*[,:/]\s*(1\d\d)\b", " ".join(p["text"] + " " + " ".join(c for _, c in p["pics"]) for p in parts))
        return [(int(x) + .5, int(y) + .5) for x, y in found if int(x) > 95 and int(y) < 190]

    def view(self):
        return {k: self.d.get(k, {}) for k in ("tasks", "keys")}

    def refresh(self, tasks, say=lambda text: None):
        d = build(tasks, *download(tasks, say))
        if len(d["tasks"]) < max(100, .8 * len(self.d.get("tasks", ()))):
            raise RuntimeError("the how-to notes look incomplete; keeping the old ones")
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), "utf8")
        tmp.replace(self.file)
        self.d = d

    def run(self, helper):
        """Gets the notes once a week, and the pictures of your open quests before you need them."""
        tried = {}
        while True:
            try:
                if time.time() - self.d.get("made", 0) > 7 * 86400 and time.time() - tried.get("", 0) > 3600:
                    tried[""] = time.time()
                    self.refresh(helper.guide["tasks"])
            except Exception as e:              # offline or changed: keep what is here, try again in an hour
                print("how-to notes:", e)
            quests = helper.open_quests()
            for name in self.pictures_of(sorted(quests, key=lambda t: quests[t] != "active")):
                if not (self.data / "photos" / name).is_file() and time.time() - tried.get(name, 0) > 3600:
                    tried[name] = time.time()
                    self.picture(name)
                    time.sleep(.4)
            time.sleep(20)

    def picture(self, name):
        """A picture's file; gets it first if it is not here yet. None if there is none."""
        dest = self.data / "photos" / PurePath(name).name
        if dest.is_file():
            return dest
        url = self.d.get("files", {}).get(name)
        if not url or not re.match(r"https://static\.wikia\.nocookie\.net/", url):
            return None
        import requests
        try:
            r = requests.get(url, headers=UA, timeout=20)
        except requests.RequestException:
            return None
        if not r.ok or not kind(r.content):
            return None
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f"{dest.name}.{time.time_ns()}.tmp")
        tmp.write_bytes(r.content)
        tmp.replace(dest)
        return dest

    def pictures_of(self, tasks):
        """Every picture for these quests and their keys."""
        T, K, out = self.d.get("tasks", {}), self.d.get("keys", {}), []
        for t in tasks:
            h = T.get(t)
            if not h:
                continue
            parts = [p for l in h["steps"].values() for p in l] + h["more"]
            out += [f for p in parts for f, _ in p["pics"]]
            for k in [k for p in parts for k in p["keys"]] + [n["key"] for n in h["needs"] if n["key"]]:
                out += [f for f, _ in K[k]["spot"] + K[k]["door"]]
        return list(dict.fromkeys(out))


def kind(b):
    return "png" if b[:4] == b"\x89PNG" else "webp" if b[:4] == b"RIFF" else "jpeg" if b[:2] == b"\xff\xd8" else None
