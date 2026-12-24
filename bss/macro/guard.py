"""Shop guard: stop the macro the moment a shop opens.

Walking onto a shop's platform opens the shop by itself (2026-12-21: a blind walk home ended in the
Ticket Shop, with a "Buy for 1.68B Honey" button on screen). Nothing in the macro presses buy, but a held
mouse button or a stray key in a shop could spend honey, so the guard reads the E prompt band in the
background and, on "Leave Shop", sets the stop event: every wait then raises StopRequested and all
keys and the mouse button are let go. The run ends there; leaving the shop is left to the player. While the run is
paused it is the player who opened the shop: that ends nothing, and live.after_a_pause looks before it goes on.
"""

import re
import threading


def shop_open(text):
    """Whether prompt text says a shop is open ("Leave Shop"), allowing for OCR noise."""
    key = re.sub(r"[^a-z]", "", (text or "").lower())
    return "leaveshop" in key or ("leave" in key and "shop" in key)


class ShopGuard:
    def __init__(self, read_prompt, stop, log=None, interval=0.5, paused=lambda: False):
        self.paused = paused
        self.read_prompt, self.stop, self.log, self.interval = read_prompt, stop, log, interval
        self.tripped = None  # the prompt text that stopped the run
        self._quit = threading.Event()
        self._thread = None

    def check(self):
        """Look once; returns True (and stops the run) when a shop is open."""
        if self.paused():
            return False
        text = self.read_prompt()
        if not shop_open(text) or self.paused():
            return False
        self.tripped = text
        self.stop.set()
        if self.log:
            self.log("shop", message=f"a shop opened ({text!r}): stopped, every key and the mouse let go")
        return True

    def _loop(self):
        while not self._quit.is_set() and self.tripped is None:
            try:
                self.check()
            except Exception:  # a failed look is just skipped
                pass
            self._quit.wait(self.interval)

    def __enter__(self):
        self._thread = threading.Thread(target=self._loop, name="shop-guard", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._quit.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        return False
