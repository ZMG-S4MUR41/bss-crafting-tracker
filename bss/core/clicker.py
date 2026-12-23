"""The autoclicker: clicks the left mouse button where the pointer is, again and again, until it is switched off.

It never moves the pointer. Before every click, and all the time in between, it asks whether it still may, and is off
for good when it may not: it doesn't start again by itself. Nothing here loads a Win32 function until the first click.
"""

import ctypes
import functools
import threading
import time
from ctypes import wintypes

from bss.core.input import SendInputBackend, _load_user32, high_resolution_timer

HOLD_S = 0.03  # how long the button is down, or half the pace: two pictures of a game that runs at 60 a second
BUTTON = "lmb"
LOOK_S = 0.1  # at least so often it asks whether it still may, also between two clicks far apart


def not_over_the_game(user32=None):
    """Why a click now wouldn't land in the game, or "". On any other window it could press something there."""
    u = user32 or _user32()
    game = u.FindWindowW(None, "Roblox")
    if not game or u.GetForegroundWindow() != game:
        return "Roblox isn't in front"
    at = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(at))
    if u.GetAncestor(u.WindowFromPoint(at), 2) != game:  # 2: the whole window that this part belongs to
        return "the pointer isn't over the game"
    return ""


@functools.cache
def _user32():
    u = _load_user32()
    u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u.WindowFromPoint.argtypes, u.WindowFromPoint.restype = [wintypes.POINT], ctypes.c_void_p
    u.GetAncestor.argtypes, u.GetAncestor.restype = [ctypes.c_void_p, wintypes.UINT], ctypes.c_void_p
    return u


class AutoClicker:
    """pace(): seconds from one click to the next. why_not(): why it may not click now, or "". told(why): it went off
    by itself. Every method can be called from any thread."""

    def __init__(self, pace, why_not, told=lambda why: None, make=SendInputBackend):
        self.pace, self.why_not, self.told, self.make = pace, why_not, told, make
        self._lock = threading.Lock()
        self._quit = self._thread = None

    @property
    def on(self):
        quit = self._quit
        return quit is not None and not quit.is_set()

    def toggle(self):
        """On, or off again. Returns why it stays off, or ""."""
        if self.on:
            self.off()
            return ""
        with self._lock:
            why = self.why_not()
            if not why and not self.on:
                self._quit = threading.Event()
                self._thread = threading.Thread(target=self._work, args=(self._quit,), name="autoclicker", daemon=True)
                self._thread.start()
            return why

    def off(self):
        """Off. The button is up when this returns."""
        with self._lock:
            quit, thread = self._quit, self._thread
        if quit is not None:
            quit.set()
            thread.join(1)

    def _work(self, quit):
        why, backend = "", None
        try:
            backend = self.make()
            backend.arm()
            with high_resolution_timer():  # else a wait of 100 ms takes up to 16 more
                due = time.perf_counter()
                while not quit.is_set():
                    why = self.why_not()
                    if why:
                        break
                    left = due - time.perf_counter()
                    if left > 0:
                        quit.wait(min(LOOK_S, left))
                        continue
                    pace = self.pace()
                    backend.key_down(BUTTON)
                    try:
                        quit.wait(min(HOLD_S, pace / 2))
                    finally:
                        backend.key_up(BUTTON)
                    due = max(due + pace, time.perf_counter())  # held up: go on from here, not with a burst of clicks
        except Exception as e:
            why = f"it couldn't click ({e})"
        try:
            if backend is not None:
                backend.close()  # lets go of the button if it is still down
        except Exception as e:
            why = why or f"it couldn't let go of the button ({e})"
        by_itself = not quit.is_set()
        quit.set()
        if by_itself and why:
            self.told(why)
