"""A global hotkey (RegisterHotKey) that works while the game has focus.
"""

import ctypes
import os
import threading
from ctypes import wintypes


# ================================================================ hotkey

VK_KEYS = {"F6": 0x75, "F7": 0x76, "F8": 0x77, "F10": 0x79, "Insert": 0x2D, "Home": 0x24, "Pause": 0x13}


class HotKey:
    """A system-wide key (works while the game has focus) via RegisterHotKey."""

    WM_HOTKEY, WM_QUIT, MOD_NOREPEAT = 0x0312, 0x0012, 0x4000

    def __init__(self, on_press):
        self.on_press = on_press
        self.thread = None
        self.thread_id = None

    def start(self, key):
        self.stop()
        if os.name != "nt" or key not in VK_KEYS:
            return False
        ready = threading.Event()
        result = {"ok": False}

        def run():
            user32 = ctypes.windll.user32
            self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
            result["ok"] = bool(user32.RegisterHotKey(None, 1, self.MOD_NOREPEAT, VK_KEYS[key]))
            ready.set()
            if not result["ok"]:
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == self.WM_HOTKEY:
                    self.on_press()
            user32.UnregisterHotKey(None, 1)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(2)
        return result["ok"]

    def stop(self):
        if self.thread and self.thread.is_alive() and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, self.WM_QUIT, 0, 0)
            self.thread.join(1)
        self.thread = None
