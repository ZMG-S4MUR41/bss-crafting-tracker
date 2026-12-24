"""Notices that the character died.

It comes back at the hive with an empty bag and the camera any way round, but nobody told the macro: on 2026-12-23 it
died in the Werewolf's cave on its way home, and went on with that way from the hive for five minutes. Two signs
together: the pollen bar is empty, and the message feed says "You died! Your bees must recover at the hive." The
message stays for 3 to 11 seconds (there in the pictures of 301.7 and 305.1 s, not in those of 298.2 and 308.9).

A thread of its own looks. Whoever waits on the controller then gets Died, with every key let go; tasks.walk_home goes
on from the hive. A reset of the macro's own gives the same message, and a lost ant challenge is dealt with where it is
fought: those are marked with @expected.
"""

import contextlib
import functools
import re
import threading
import time

FEED = (0.77, 0.76, 0.226, 0.225)  # x, y, w, h as shares of the game area: the feed's newest lines
BOX = (20, 60), (70, 110), (140, 185)  # red, green, blue of the message's box: (34, 87, 168) to (44, 90, 160)
BOX_POINTS = 100   # every 4th pixel each way; one line has about 400
EVERY = 1.0
AGAIN_S = 8        # Died comes once more after that, if whoever got it only carried on
IGNORE_S = 15      # after one that was expected or dealt with its message is still there


class Died(Exception):
    """The character died: whatever was being done is over, and it stands at the hive in a moment."""


def said_so(lines):
    """Whether feed lines say it, allowing for letters the reader lost ("ou died! our ees mus recover a the Ive")."""
    text = re.sub(r"[^a-z]", "", " ".join(lines).lower())
    return "oudied" in text and "recover" in text


def box_there(crop):
    """Whether something in the colour of the message's box is in the feed: else there is nothing to read."""
    n = 0
    for y in range(0, crop.height, 4):
        row = crop.bgra[y * crop.width * 4:(y + 1) * crop.width * 4]
        n += sum(BOX[0][0] <= r <= BOX[0][1] and BOX[1][0] <= g <= BOX[1][1] and BOX[2][0] <= b <= BOX[2][1]
                 for b, g, r in zip(row[0::16], row[1::16], row[2::16]))
    return n >= BOX_POINTS


def shows_death(frame, bag_empty, ocr):
    """bag_empty: True, False or None (can't tell), see the detector backpack_empty."""
    if frame is None or bag_empty is False:
        return False
    x, y, w, h = FEED
    crop = frame.crop(int(frame.width * x), int(frame.height * y), int(frame.width * w), int(frame.height * h))
    if not box_there(crop):
        return False
    result = ocr(crop, masks=[0.22]) or {}
    return said_so([line.get("text", "") for line in result.get("lines", [])])


class DeathWatch:
    """make_look() gives look() -> whether the message is there; both are called on the watch's thread. check() is for
    the controller (Controller.interrupt): it raises Died. pause: the run's pausing.Pause, if it has one: a death while
    that is on isn't told to anybody but it."""

    def __init__(self, make_look, log=lambda event, **info: None, now=time.perf_counter, pause=None):
        self.make_look, self.log, self.now, self.pause = make_look, log, now, pause
        self.died = False            # noticed and not dealt with yet
        self.busy, self.ignore, self.again = 0, 0.0, 0.0
        self._lock, self._quit, self._thread = threading.Lock(), threading.Event(), None

    def _deaf(self):
        return self.died or self.busy or self.now() < self.ignore

    def look(self, look):
        """One look; not while a death is expected, nor when that began or ended during it."""
        if self._deaf() or not look():
            return
        with self._lock:
            if self._deaf():
                return
            if self.pause and self.pause.on:
                self.pause.lose("the character died")
                self.ignore = self.now() + IGNORE_S
                return
            self.died = True
        self.log("died", message="died; stopping here and going on from the hive")

    def check(self):
        if self.died and not self.busy and self.now() >= self.again:
            self.again = self.now() + AGAIN_S
            raise Died("the character died")

    def forget(self):
        """Everything begins again from the hive, whatever happened before."""
        with self._lock:
            if self.died:
                self.died, self.again, self.ignore = False, 0.0, self.now() + IGNORE_S

    @contextlib.contextmanager
    def quiet(self):
        """While a death is expected or being dealt with. After it all is as if there had been none."""
        with self._lock:
            self.busy += 1
        try:
            yield
        finally:
            with self._lock:
                self.busy -= 1
                self.died, self.again, self.ignore = False, 0.0, self.now() + IGNORE_S

    def _loop(self):
        look = None
        while not self._quit.wait(EVERY):
            try:
                look = look or self.make_look()
                self.look(look)
            except Exception:  # a failed look is just skipped
                pass

    def __enter__(self):
        self._thread = threading.Thread(target=self._loop, name="death watch", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._quit.set()
        self._thread.join(2)
        return False


def has_died(ctx):
    watch = getattr(ctx, "deaths", None)
    return bool(watch and watch.died)


def expected(work):
    """For a function of ctx during which dying is part of it, or being dealt with."""
    @functools.wraps(work)
    def quietly(ctx, *args, **kw):
        watch = getattr(ctx, "deaths", None)
        with watch.quiet() if watch else contextlib.nullcontext():
            return work(ctx, *args, **kw)
    return quietly
