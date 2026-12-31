"""Reads what every item sells for from gzwitems.com (its robots.txt allows it).

    python -m gzwhelper.prices

One page holds the whole list, so this is a single visit. Run it after a game
patch. The result stays on this PC in data/prices.json.
"""
import json
import re

from .paths import HOME


def fetch():
    import requests
    r = requests.get("https://gzwitems.com/", headers={"User-Agent": "Mozilla/5.0 (compatible; generic-client)"}, timeout=30)
    r.raise_for_status()
    text = "".join(json.loads('"' + s + '"') for s in re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', r.content.decode("utf8")))
    start = text.index('"initialItems":') + len('"initialItems":')
    rows = json.JSONDecoder().raw_decode(text[start:])[0]
    out = {r["name"]: {"price": r.get("sellPrice") or 0, "slots": max(1, (r.get("width") or 1) * (r.get("height") or 1)), "sell": bool(r.get("sellable")),
                       "type": r.get("type"), "group": r.get("subcategory") or r.get("category"), "to": r.get("trader")} for r in rows if r.get("name")}
    if len(out) < 500:
        raise RuntimeError("the price page changed, keeping the old prices")
    (HOME / "data" / "prices.json").write_text(json.dumps({"source": "gzwitems.com", "updated": max(r.get("lastUpdated") or "" for r in rows)[:10], "items": out}, ensure_ascii=False), "utf8")
    return len(out)


if __name__ == "__main__":
    print(fetch(), "items")
