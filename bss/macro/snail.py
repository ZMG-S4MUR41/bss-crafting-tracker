"""The Stump Snail: whether it is in the Stump field, and how to gather beside it.

It waits in the cave at the field's back, comes out some 5 seconds after the character has come, and then goes round the
field along its edge, once in about 90 seconds, for as long as it has any of its 30 million health. That is kept from one
visit to the next, and it comes again 4 days after it was beaten. Touching its head costs health.

On 2026-12-22 two films show it on three and a half rounds. What is nearest of it was 7.6 to 12.7 tiles from the
character, which stood about in the field's middle and lost no health. The field goes 13.5 tiles to the sides and 12.5
ahead. So with the snail there the rounds stay within SAFE tiles of the middle, it goes no further than REACH from there
for a token, and Impale and Rage come before all others: both are damage. rims.py finds them from the edge as well. Without
it nothing is done here, and the field's own pattern is walked as it is.

Its sign is the bar with its health, which the game draws over its head in two flat colours in any light, in the cave and
at night too. When it is beaten the game offers a new Shell Amulet, in a window with a red and a green button: the
watch sees that as well, and errands.snail_amulet answers it. No other mob lives in this field. A thread of its own looks for it, as for the Coconut Crab (crab.py). Seen
from straight above only what is beside the character is in the picture, not what is far ahead of it or behind; so when
it hasn't been seen for longer than a round takes, the camera looks level for a while before it counts as gone. Health
lost in this field is a sign as well: nothing else there takes any.
"""

import threading
import time

from bss.macro.crab import _FLOWER, _GREEN, _WANTED, HIGH, STEP, _marks, _table, hurt_in

FIELD = "Stump"
TOKENS = {"impale", "rage"}
SAFE = 4.5       # tiles from the field's middle to each side: 6.4 into a corner
REACH = 6.2      # tiles from it, whichever way, to a token. It is picked up from a tile away, and then it goes back
EVERY = 1.0
SIGNS = 2        # looks that showed it, no more than APART seconds from first to last: one alone may be something else
APART = 12.0
UNSEEN_S = 110   # after so long there should have been a sign of it: a look with the camera level, then
LEVEL_S = 25     # so long. It is out of sight there only while it passes behind the camera

ROWS = 2         # looked at first: every 2nd line. In the cave the bar is 8 pixels high, the numbers leave 2 of them free
RED = (22, 30), (15, 23), (102, 112)  # (blue, green, red) of the health it has lost
WIDE = 5.5, 8.0  # a bar is so many times as wide as it is high
# While it has lost nothing its bar is all green, as that of a grown planter is, and one may well stand in this field. But
# a planter's name is in its bar, and a mob's above it: light letters with a black line round them, as wide as the bar
LETTERS = 0.25, 0.4  # the share of the columns above the bar with something light in them, and with something black
_RED = [_table(*part) for part in RED]
_LIGHT, _BLACK = [_table(150, 255)] * 3, [_table(0, 70)] * 3


def _run(frame, y, x, tables):
    """How many pixels from x on to the right have the colour."""
    marks = _marks(frame, y, x, x + 9 * HIGH[1], tables)
    end = marks.find(b"\0")
    return len(marks) if end < 0 else end


def bar_in(frame):
    """(x, y, width, height) of a mob's health bar, or None: green, and from there on dark red for what is lost."""
    for y in range(0, frame.height, ROWS):
        marks, at = _marks(frame, y, 0, frame.width, _GREEN, STEP), 0
        while (at := marks.find(b"\1\1", at)) >= 0:
            x = at * STEP
            while x and _marks(frame, y, x - 1, x, _GREEN) == b"\1":
                x -= 1
            found = _bar(frame, x, y)
            if found:
                return found
            at = marks.find(b"\0", at)
            if at < 0:
                break
    return None


def _bar(frame, x, y):
    top = bottom = y
    while bottom - top <= HIGH[1] and _marks(frame, top - 1, x + 1, x + 2, _GREEN) == b"\1":
        top -= 1
    while bottom - top <= HIGH[1] and _marks(frame, bottom + 1, x + 1, x + 2, _GREEN) == b"\1":
        bottom += 1
    high = bottom - top + 1
    if not HIGH[0] <= high <= HIGH[1]:
        return None
    if any(1 in _marks(frame, line, x - 2 * high, x - 1, _GREEN) for line in range(top, bottom + 1)):
        return None  # a piece of one, between two letters
    for line in (top + 1, bottom - 1):  # the numbers leave one of them free, or both
        left = _run(frame, line, x, _GREEN)
        wide = left + _run(frame, line, x + left, _RED)
        if WIDE[0] * high <= wide <= WIDE[1] * high:
            break
    else:
        return None
    # A Puffshroom's bar is as green, see crab.py
    flower, wanted = (sum(_marks(frame, line, x, x + part * high, colour).count(1) for line in range(top, bottom + 1))
                      for part, colour in ((2, _FLOWER), (6, _WANTED)))
    if flower >= 0.1 * high * high or wanted >= 0.3 * high * high:
        return None
    # A Bloom's bar has round ends: further in it is higher than at its end
    if any(_marks(frame, line, x + high, x + high + 1, _GREEN) == b"\1" for line in (top - 2, bottom + 2)):
        return None
    return (x, top, wide, high) if wide > left or _named(frame, x, top, left, high) else None


def _named(frame, x, top, wide, high):
    """Whether a name stands above the bar, as wide as that."""
    light, black = bytearray(wide), bytearray(wide)
    for line in range(round(top - 1.1 * high), top - 1):
        for seen, tables in ((light, _LIGHT), (black, _BLACK)):
            for i, mark in enumerate(_marks(frame, line, x, x + wide, tables)):
                seen[i] |= mark
    ends = wide // 6
    return all(sum(seen) >= share * wide for seen, share in zip((light, black), LETTERS)) and \
        any(light[:ends]) and any(light[-ends:])


class SnailWatch:
    """make_grab() gives grab() -> a Frame, or None without a picture; both are called on the watch's thread. It looks
    between begin() and end() only. there: whether the snail is. paused(): the run is, and nothing is looked at."""

    def __init__(self, make_grab, log=lambda event, **info: None, now=time.perf_counter, paused=lambda: False):
        self.make_grab, self.log, self.now, self.paused = make_grab, log, now, paused
        self.on = self.there = False
        self.choice = False  # the window with the new amulet is open
        self._open = 0       # so many looks in a row showed it
        self.signs = []      # when it was seen, the last SIGNS times
        self.level = 0.0     # seconds looked with the camera level since then
        self.above = lambda: False
        self._looked = None  # when the last look was
        self._lock, self._quit, self._thread = threading.Lock(), threading.Event(), None

    def begin(self, above=lambda: False):
        """The character has come into the field. above(): whether the camera looks straight down."""
        with self._lock:
            self.on, self.there, self.signs, self.level, self._looked, self.above = True, False, [], 0.0, None, above
            self.choice, self._open = False, 0

    def end(self):
        with self._lock:
            self.on = self.there = self.choice = False

    def beaten(self):
        """The choice was answered: it is gone, without looking for it any further."""
        with self._lock:
            was, self.there, self.choice, self._open, self.signs = self.there, False, False, 0, []
        if was:
            self.log("snail", field=FIELD, here=False, sign="a new amulet",
                     message="the Stump Snail is beaten: the whole field again")

    def unseen(self):
        """Seconds without a sign of it; 0 while it isn't there."""
        return self.now() - self.signs[-1] if self.there and self.signs else 0.0

    def doubtful(self):
        """It is time to look for it with the camera level."""
        return self.unseen() > UNSEEN_S and self.level < LEVEL_S

    def look(self, frame):
        """One look at a picture; None: there wasn't one."""
        from bss.macro.errands import choice_open  # which needs half of the macro
        now = self.now()
        self._open = self._open + 1 if frame and choice_open(frame) else 0
        if self.on and self._open >= SIGNS:
            self.choice = True
        sign = "its health bar" if frame and bar_in(frame) else "health is being lost" if frame and hurt_in(frame) else None
        with self._lock:
            since, self._looked = now - (self._looked if self._looked is not None else now), now
            if not self.on or not frame:
                return
            if sign:
                self.signs, self.level = [*self.signs, now][-SIGNS:], 0.0
                if self.there or len(self.signs) < SIGNS or now - self.signs[0] > APART:
                    return
                self.there = True
            else:
                self.level += 0.0 if self.above() else min(since, 2 * EVERY)
                if not self.there or self.unseen() <= UNSEEN_S or self.level < LEVEL_S:
                    return
                self.there = False
        self.log("snail", field=FIELD, here=self.there, **({"sign": sign} if sign else {}), message=(
            f"the Stump Snail is here: staying within {SAFE:g} tiles of the middle, Impale and Rage first" if self.there else
            "the Stump Snail is gone: the whole field again"))

    def _loop(self):
        grab = None
        while not self._quit.wait(EVERY):
            if not self.on or self.paused():
                self._looked = None
                continue
            try:
                grab = grab or self.make_grab()
                self.look(grab())
            except Exception:  # a failed look saw nothing
                self._looked = None

    def __enter__(self):
        self._thread = threading.Thread(target=self._loop, name="snail watch", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._quit.set()
        self._thread.join(2)
        return False
