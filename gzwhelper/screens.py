"""Works out which game screen is open from the highlighted tab at the top."""
import numpy as np

# Left edges of the seven top tabs on a 2560x1440 picture; each is 239 wide.
TABS = ["back", "map", "character", "vendors", "hideout", "tasks", "statistics"]
TAB_X0, TAB_W = 35, 239.0
LINE_Y = (78, 87)


def scale_of(frame):
    return frame.shape[0] / 1440.0


def active_tab(frame):
    """Name of the open tab, or None when the menu isn't showing."""
    s = scale_of(frame)
    y0, y1 = int(LINE_Y[0] * s), int(LINE_Y[1] * s)
    gray = frame[y0:y1].astype(np.float32).min(axis=2)
    for bright in (200, 130):           # on a small screen the line is thin and looks grey
        best = []
        for i, name in enumerate(TABS):
            a = int((TAB_X0 + i * TAB_W + 12) * s)
            b = int((TAB_X0 + (i + 1) * TAB_W - 12) * s)
            # The open tab has a bright white line under it, along its whole width.
            best.append((float((gray[:, a:b] > bright).mean(axis=1).max()), name))
        best.sort(reverse=True)
        if best[0][0] > 0.85 and best[1][0] < 0.5:
            return best[0][1]
    return None
