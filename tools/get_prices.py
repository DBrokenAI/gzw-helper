"""Reads what every item sells for from gzwitems.com (its robots.txt allows it).

    .venv/Scripts/python.exe tools/get_prices.py

One page holds the whole list, so this is a single visit. Run it after a game
patch. The result stays on this PC in data/prices.json.
"""
import json
import re
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
page = urlopen(Request("https://gzwitems.com/", headers={"User-Agent": "Mozilla/5.0 (compatible; generic-client)"}), timeout=30).read().decode("utf8")
text = "".join(json.loads('"' + s + '"') for s in re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', page))
start = text.index('"initialItems":') + len('"initialItems":')
rows = json.JSONDecoder().raw_decode(text[start:])[0]
out = {r["name"]: {"price": r.get("sellPrice") or 0, "slots": max(1, (r.get("width") or 1) * (r.get("height") or 1)), "sell": bool(r.get("sellable")),
                   "type": r.get("type"), "group": r.get("subcategory") or r.get("category"), "to": r.get("trader")} for r in rows if r.get("name")}
assert len(out) > 500, "the page changed, keeping the old prices"
(ROOT / "data" / "prices.json").write_text(json.dumps({"source": "gzwitems.com", "updated": max(r.get("lastUpdated") or "" for r in rows)[:10], "items": out}, ensure_ascii=False), "utf8")
print(len(out), "items")
