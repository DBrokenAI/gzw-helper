"""Where you are, from the small map (hold M). You stand in its middle, and you can walk on with it open.

Nothing on it is read as text: its picture is looked up on the whole map, which is on this PC. The place found has to
be clearly better than any other, so a wall or a bush that looks like its frame leads nowhere."""
import json

import cv2
import numpy as np

BOX = (34, 326, 382, 621)           # y0, y1, x0, x1 of the small map on a game view of 640 x 360
YOU = (502.8, 181.5)                # where your arrow stands on it
CELL = 20                           # pixels a grid cell has while comparing
ZOOMS = np.geomspace(5, 90, 150)    # pixels a cell can have on the small map: 2 % apart
GOOD, CLEAR = .45, .15              # how alike it has to look, and by how much more than the next best place
NEAR = 7                            # cells around the last known place that are looked at first


def _step(d):
    return abs(float(np.median(d)))


def is_open(view):
    """Is its frame there? Straight lines at four known places. view: hud.small."""
    g = view.astype(np.int16)
    y0, y1, x0, x1 = BOX
    sides = [max(_step(g[y0 + 8:y1 - 8, x] - g[y0 + 8:y1 - 8, x - 2]) for x in range(c - 4, c + 5)) for c in (x0, x1)]
    ends = [max(_step(g[y, x0 + 8:x1 - 8] - g[y - 2, x0 + 8:x1 - 8]) for y in range(c - 4, c + 5)) for c in (y0, y1)]
    return sorted(sides + ends)[1] >= 7


def _plain(img):
    """Without the slow changes of light: the game shines through the small map."""
    img = cv2.GaussianBlur(img.astype(np.float32), (0, 0), .8)
    return img - cv2.GaussianBlur(img, (0, 0), 12)


class MiniMap:
    def __init__(self, folder):
        self.dir, self.map, self.zoom = folder, None, 19.8        # the zoom it opened with on a real picture

    def _load(self):
        a = json.loads((self.dir / "align.json").read_text("utf8"))
        w, h = (n // 1024 for n in a["size"])
        whole = np.vstack([np.hstack([cv2.imread(str(self.dir / f"t{x}_{y}.jpg"), cv2.IMREAD_GRAYSCALE) for x in range(w)]) for y in range(h)])
        k = CELL / abs(a["affine"][0][0])
        self.to = np.array(a["affine"]) * k                     # cell -> pixel on self.map
        self.back = np.linalg.inv(self.to[:, :2])
        self.map = cv2.resize(whole, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)

    def _cell(self, u, v):
        return self.back @ (np.array([u, v]) - self.to[:, 2])

    def _look(self, part, zoom, near):
        """(how alike, how alike the next best place is, x, y) at one zoom. near: (x, y, cells around it) or None."""
        k = CELL / zoom
        p = cv2.resize(part, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
        h, w = p.shape
        H, W = self.map.shape
        x0, y0, x1, y1 = 0, 0, W, H
        if near:
            u, v = self.to[:, :2] @ np.array(near[:2]) + self.to[:, 2]
            r = near[2] * CELL
            x0, x1, y0, y1 = int(max(u - w / 2 - r, 0)), int(min(u + w / 2 + r, W)), int(max(v - h / 2 - r, 0)), int(min(v + h / 2 + r, H))
        if x1 - x0 <= w or y1 - y0 <= h:
            return None
        m, p = _plain(self.map[y0:y1, x0:x1]), _plain(p)
        hit = cv2.matchTemplate(m, p, cv2.TM_CCOEFF_NORMED)
        # Where the map is empty everything looks alike: those places do not count.
        full = cv2.boxFilter(m * m, -1, (w, h), anchor=(0, 0), borderType=cv2.BORDER_REPLICATE)[:hit.shape[0], :hit.shape[1]]
        hit[(full < .2 * float(p.var())) | ~np.isfinite(hit)] = -1
        _, best, _, (x, y) = cv2.minMaxLoc(hit)
        at = [x, y]
        for i, line, n in ((0, hit[y], x), (1, hit[:, x], y)):  # between two pixels: a pixel is five metres
            if 0 < n < len(line) - 1:
                a, b, c = float(line[n - 1]), float(line[n]), float(line[n + 1])
                if a > -1 and c > -1 and a + c < 2 * b:
                    at[i] += .5 * (a - c) / (a - 2 * b + c)
        hit[max(0, y - 12):y + 13, max(0, x - 12):x + 13] = -1
        return best, float(hit.max()), *self._cell(x0 + at[0] + (YOU[0] - BOX[2] - 4) * k, y0 + at[1] + (YOU[1] - BOX[0] - 4) * k)

    def find(self, view, guess=None, anew=True):
        """(x, y, how alike) in grid cells, or None. guess: (x, y, metres it may be off), if there is one.
        anew: may it look for another zoom too? That takes seconds."""
        if self.map is None:
            self._load()
        y0, y1, x0, x1 = BOX
        part = view[y0 + 4:y1 - 4, x0 + 4:x1 - 4]
        places = [(guess[0], guess[1], min(NEAR + guess[2] / 50, 25))] if guess else []
        good = lambda r: r and r[0] >= GOOD and r[0] - r[1] >= CLEAR
        for near in [*places, None]:
            if self.zoom and good(r := self._look(part, self.zoom, near)):
                return r[2], r[3], r[0]
        for near in places if anew else ():                                     # another zoom than last time
            tries = [(r, z) for z in ZOOMS if (r := self._look(part, z, near))]
            r, z = max(tries, key=lambda t: t[0][0], default=(None, None))
            if good(r):
                self.zoom = z
                return r[2], r[3], r[0]
        return None
