"""A route as a short code to send to a teammate. It holds the stops, quests and
landing zones of one trip: nothing about you, your position or your loot.
A code comes from someone else, so everything in it is checked before use."""
import base64
import json
import re
import zlib

CODE = re.compile(r"GZW1\.([A-Za-z0-9_-]{8,4000})")


def pack(trip):
    left = [p for p in trip["route"] if not p["been"]] or trip["route"]
    return code({"region": trip["region"], "stops": left, "lz": trip["lz"]["name"], "out": trip["out"]["name"], "back": trip["back"]["name"] if trip["back"] and trip["back"]["take"] else None})


def code(r):
    """A route as it is kept (see unpack)."""
    d = {"r": r["region"], "s": [[round(p["x"], 2), round(p["y"], 2), int(p["rough"]), p["tasks"]] for p in r["stops"]], "z": r["lz"], "o": r["out"], "b": r.get("back")}
    raw = zlib.compress(json.dumps(d, separators=(",", ":")).encode(), 9)
    return "GZW1." + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def unpack(text, guide, most=40):
    """The route in a message, or None if there is none that makes sense here."""
    m = CODE.search(text or "")
    if not m:
        return None
    try:
        raw = zlib.decompressobj().decompress(base64.urlsafe_b64decode(m[1] + "=" * (-len(m[1]) % 4)), 20000)
        d = json.loads(raw)
        zones, regions = {z["name"] for z in guide["lz"]}, set(guide["regions"]) | {t["region"] for t in guide["tasks"].values()}
        stops = []
        for x, y, rough, tasks in d["s"][:most]:
            x, y = round(float(x), 2), round(float(y), 2)
            tasks = [t for t in tasks[:12] if isinstance(t, str) and t in guide["tasks"]]
            if not (90 < x < 260 and 90 < y < 190) or not tasks:
                return None
            stops.append({"x": x, "y": y, "rough": bool(rough), "tasks": tasks})
        if not stops or d["r"] not in regions or d["z"] not in zones or d["o"] not in zones:
            return None
        back = d.get("b")
        return {"region": d["r"], "stops": stops, "lz": d["z"], "out": d["o"], "back": back if isinstance(back, str) and re.fullmatch(r"[A-Za-z ]{3,20}", back) else None}
    except (ValueError, KeyError, TypeError, zlib.error, RecursionError):
        return None


def _api():
    import ctypes as c
    from ctypes import wintypes as w
    u, k = c.WinDLL("user32"), c.WinDLL("kernel32")
    for f, res, args in ((u.OpenClipboard, w.BOOL, [w.HWND]), (u.GetClipboardData, c.c_void_p, [w.UINT]), (u.SetClipboardData, c.c_void_p, [w.UINT, c.c_void_p]),
                         (k.GlobalAlloc, c.c_void_p, [w.UINT, c.c_size_t]), (k.GlobalLock, c.c_void_p, [c.c_void_p]), (k.GlobalUnlock, w.BOOL, [c.c_void_p]), (k.GlobalSize, c.c_size_t, [c.c_void_p])):
        f.restype, f.argtypes = res, args
    import time
    for _ in range(10):                     # another program may hold it for a moment
        if u.OpenClipboard(None):
            return c, u, k
        time.sleep(.03)
    raise OSError("the clipboard is busy")


def copied():
    """The text you copied. Only read when you press the button."""
    c, u, k = _api()
    try:
        h = u.GetClipboardData(13)
        p = h and k.GlobalLock(h)
        if not p:
            return ""
        try:
            return c.string_at(p, min(k.GlobalSize(h), 40000)).decode("utf-16-le", "ignore").split("\0")[0]
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def copy(text):
    c, u, k = _api()
    try:
        raw = text.encode("utf-16-le") + b"\0\0"
        h = k.GlobalAlloc(2, len(raw))
        c.memmove(k.GlobalLock(h), raw, len(raw))
        k.GlobalUnlock(h)
        u.EmptyClipboard()
        u.SetClipboardData(13, h)
    finally:
        u.CloseClipboard()
