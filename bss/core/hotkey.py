"""Global hotkeys (RegisterHotKey), which work while the game has focus, and the short sounds that go with them.
"""

import ctypes
import os
import sys
import threading
from ctypes import wintypes


# ================================================================ hotkey

# Roblox uses F9 and F11 and Windows F12, so they aren't here. Natro Macro uses F1 to F4: yours to choose, never ours
VK_KEYS = {"F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F6": 0x75, "F7": 0x76, "F8": 0x77, "F10": 0x79,
           "Insert": 0x2D, "Home": 0x24, "Pause": 0x13}


class HotKey:
    """A system-wide key (works while the game has focus) via RegisterHotKey. on_press runs on the key's own thread, so
    it doesn't wait for a busy window. ok: Windows gave it to us; False when another program has it."""

    WM_HOTKEY, WM_QUIT, MOD_NOREPEAT = 0x0312, 0x0012, 0x4000

    def __init__(self, on_press):
        self.on_press = on_press
        self.thread = None
        self.thread_id = None
        self.ok = False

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
                    try:
                        self.on_press()
                    except Exception:  # the key goes on working
                        sys.excepthook(*sys.exc_info())
            user32.UnregisterHotKey(None, 1)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(2)
        self.ok = result["ok"]
        return self.ok

    def stop(self):
        if self.thread and self.thread.is_alive() and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, self.WM_QUIT, 0, 0)
            self.thread.join(1)
        self.thread = None
        self.ok = False


# ================================================================ sounds

CUES = {"start": ((660, 90), (990, 120)), "stop": ((660, 90), (440, 140)), "pause": ((780, 80), (780, 80)),
        "go on": ((780, 80), (990, 120)), "on": ((880, 70),), "off": ((520, 70),),
        "no": ((220, 160),)}  # (pitch in Hz, milliseconds) one after the other


def cue(name):
    """A short sound, for a player who has the game in front and not the tracker. Nothing waits for it."""
    def play():
        try:
            import winsound
            for pitch, ms in CUES[name]:
                winsound.Beep(pitch, ms)
        except (ImportError, RuntimeError):
            pass  # no sound here
    threading.Thread(target=play, daemon=True).start()
