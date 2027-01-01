"""Finds the game window and grabs its picture with Windows Graphics Capture.

This is the same public Windows feature that OBS uses. Nothing here opens the
game's process, reads its memory or files, or sends it any input.
"""
import ctypes
import threading
import time
from ctypes import wintypes

import cv2

cv2.setNumThreads(1)        # small pictures: spreading them over every core costs more than it saves, and the game needs those
user32 = ctypes.windll.user32
GAME_TITLE = "gray zone warfare"
GAME_CLASS = "UnrealWindow"


def find_game_window():
    """Return (hwnd, title) of the game's own window, or None."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(256)
            cls = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, title, 256)
            user32.GetClassNameW(hwnd, cls, 256)
            name = title.value.strip().lower()
            if cls.value == GAME_CLASS and (GAME_TITLE in name or name.startswith("gzw")):
                found.append((hwnd, title.value))
        return True

    user32.EnumWindows(visit, 0)
    return found[0] if found else None


def is_foreground(hwnd):
    return user32.GetForegroundWindow() == hwnd


def is_minimised(hwnd):
    return bool(user32.IsIconic(hwnd))


def inside(hwnd, w, h):
    """The part of a w x h picture of the window that is the game itself, without
    title bar and edges: (left, top, right, bottom)."""
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    old = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))      # real pixels, whatever Windows zoom is set
    try:
        c, f, p = wintypes.RECT(), wintypes.RECT(), wintypes.POINT(0, 0)
        ok = user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(c)) and user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(p)) \
            and ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(f), ctypes.sizeof(f)) == 0
    finally:
        if old:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))
    x, y = p.x - f.left, p.y - f.top
    if ok and abs(f.right - f.left - w) <= 2 and abs(f.bottom - f.top - h) <= 2 and x >= 0 and y >= 0 and c.right > 300 and c.bottom > 200:
        return x, y, min(x + c.right, w), min(y + c.bottom, h)
    return 0, 0, w, h


class GameCapture:
    """One steady capture of the game window.

    A single session is kept open instead of starting one per picture, and the
    yellow Windows capture border is switched off, so nothing blinks in game.
    """

    def __init__(self, hwnd, every_ms=500):
        from windows_capture import WindowsCapture

        self.hwnd, self.closed = hwnd, False
        self._lock, self._frame, self._at = threading.Lock(), None, 0.0
        self.pace = self.quick = every_ms * .7 / 1000           # seconds between two pictures; slower in menus, where nothing moves
        self.began, self.size, self.how = time.time(), None, ""

        def on_frame_arrived(frame, control):
            if time.time() - self._at < self.pace:      # also where Windows cannot hold the pace itself
                return
            whole = frame.frame_buffer
            x0, y0, x1, y1 = inside(hwnd, whole.shape[1], whole.shape[0])
            picture = cv2.cvtColor(whole[y0:y1, x0:x1], cv2.COLOR_BGRA2BGR)       # a copy, seven times faster than numpy's
            with self._lock:
                self._frame, self._at, self.size = picture, time.time(), (whole.shape[1], whole.shape[0])

        def on_closed():
            self.closed = True

        # Older Windows versions do not know every setting: leave out what they refuse.
        for how in ({"cursor_capture": False, "draw_border": False, "minimum_update_interval": every_ms},
                    {"cursor_capture": False, "draw_border": False}, {"cursor_capture": False}, {"cursor_capture": None}):
            try:
                cap = WindowsCapture(window_hwnd=hwnd, **how)
                cap.event(on_frame_arrived)
                cap.event(on_closed)
                self._control, self.how = cap.start_free_threaded(), ", ".join(how)
                break
            except Exception as e:
                problem = e
        else:
            raise problem

    def latest(self):
        """(picture, time it was taken); picture is None until the first one."""
        with self._lock:
            return self._frame, self._at

    def stop(self):
        self.closed = True
        try:
            self._control.stop()
        except Exception:
            pass
