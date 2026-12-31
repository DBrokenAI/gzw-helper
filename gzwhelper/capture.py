"""Finds the game window and grabs its picture with Windows Graphics Capture.

This is the same public Windows feature that OBS uses. Nothing here opens the
game's process, reads its memory or files, or sends it any input.
"""
import ctypes
import threading
import time
from ctypes import wintypes

import numpy as np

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


class GameCapture:
    """One steady capture of the game window.

    A single session is kept open instead of starting one per picture, and the
    yellow Windows capture border is switched off, so nothing blinks in game.
    """

    def __init__(self, hwnd, every_ms=500):
        from windows_capture import WindowsCapture

        self.hwnd, self.closed = hwnd, False
        self._lock, self._frame, self._at = threading.Lock(), None, 0.0
        cap = WindowsCapture(cursor_capture=False, draw_border=False,
                             minimum_update_interval=every_ms, window_hwnd=hwnd)

        @cap.event
        def on_frame_arrived(frame, control):
            picture = np.array(frame.frame_buffer[:, :, :3], copy=True)
            with self._lock:
                self._frame, self._at = picture, time.time()

        @cap.event
        def on_closed():
            self.closed = True

        self._control = cap.start_free_threaded()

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
