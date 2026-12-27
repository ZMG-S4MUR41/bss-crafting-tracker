"""Reads the Haste buff off the buff bar so walks follow the real movespeed.

Bees drop Haste tokens while gathering; each stack is +10% movespeed for a while, so a route walked
at the base speed overshoots by that much. The buff bar is a row of 38-pixel icons from the left
edge, 58 pixels down (measured at 1920x1009). The Haste icon is a grey running figure on white,
with "xN" in its bottom-right corner when there is more than one stack. As a buff runs out, its icon
turns see-through from the top down, and there light and dark change places. So it's matched in 4-row
bands, each with the full look and the see-through one (2026-12-23: with the full look alone the last
third of a buff read as no Haste, and at six stacks a walk home went 60 % too far).

Coconut Haste, for 4 seconds after a falling coconut is caught, has the same icon, to the right of Haste's; it adds 10 to
the base speed. Both as Natro has it (lib/Walk.ahk, GPL-3.0). Not counted, a character with speed 27 went a third too
far (2026-12-26, hunting in Spider: over the field's edge).
"""

import json
import threading
import time
from dataclasses import replace
from pathlib import Path

from bss.core.png import load_png

ICON = 38
BAR_Y = 58
SLOTS = 24  # 14 until 2026-12-27: with a full bar Haste stood further right in one picture of eight, and counted as none
BAND = 4
COUNT_X, COUNT_Y = 14, 20  # the "xN" corner, left out of the shape match
MATCH = 0.5                # mean band correlation; every icon above it in 2,870 saved frames was a running figure
FLAT = 12                  # shades of grey: a band with less between its lightest and darkest is wall or sky
MAX_STACKS = 10
ICONS = Path(__file__).resolve().parent.parent / "data" / "icons"
TEMPLATE = ICONS / "haste.png"
FADED = ICONS / "haste_faded.png"  # the see-through look: there the figure is lighter than what is round it
DIGITS = ICONS / "count_digits.json"
MIN_TEXT = 20    # dark outline pixels in the count cell for there to be a count at all
MAX_DIGIT_DIST = 30  # mismatched pixels (of 224) to still take the nearest digit
HIDDEN_S = 0.6       # an icon behind an effect is missing for a moment: two looks nearer together say the same


def _grey(frame, x, y):
    w, b = frame.width, frame.bgra
    out = []
    for r in range(y, y + ICON):
        row = []
        for c in range(x, x + ICON):
            i = (r * w + c) * 4
            row.append((b[i] + b[i + 1] + b[i + 2]) / 3)
        out.append(row)
    return out


def _chroma(frame, x, y):
    """Mean colourfulness of an icon's bottom rows (the last part to turn see-through): Haste is grey
    and white, so a colourful icon is skipped without the shape match."""
    w, b = frame.width, frame.bgra
    total = n = 0
    for r in range(y + ICON - 8, y + ICON, 2):
        for c in range(x, x + ICON, 2):
            i = (r * w + c) * 4
            total += max(b[i:i + 3]) - min(b[i:i + 3])
            n += 1
    return total / n


def _ncc(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    da = [v - ma for v in a]
    db = [v - mb for v in b]
    va, vb = sum(v * v for v in da), sum(v * v for v in db)
    if va < 1e-6 or vb < 1e-6:
        return None
    return sum(p * q for p, q in zip(da, db)) / (va * vb) ** 0.5


def load_digits(path=DIGITS):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    temps = [(t["digit"], tuple(1 if ch == "#" else 0 for row in t["rows"] for ch in row)) for t in d["templates"]]
    return tuple(d["cell"]), d["dark_below"], temps


class HasteReader:
    """Finds the Haste icon and reads its stack count from the digit templates (OCR misreads the
    small outlined "xN" text, e.g. "x3" as "13", and finds nothing once it's enlarged)."""

    def __init__(self, template=None, digits=None):
        self.cell, self.dark_below, self.digits = digits if digits is not None else load_digits()
        t = template if template is not None else load_png(TEMPLATE)
        self.template = _grey(t, 0, 0)
        faded = _grey(load_png(FADED), 0, 0) if template is None else self.template
        self._bands = []
        for y0 in range(0, ICON, BAND):
            cells = [(r, c) for r in range(y0, min(ICON, y0 + BAND)) for c in range(ICON)
                     if not (c >= COUNT_X and r >= COUNT_Y)]
            tv = [self.template[r][c] for r, c in cells]
            mean = sum(tv) / len(tv)
            var = sum((v - mean) ** 2 for v in tv) / len(tv)
            if var > 25:  # a band with some of the figure in it
                self._bands.append((cells, tv, [faded[r][c] for r, c in cells], var))

    def score(self, frame, slot):
        x = slot * ICON
        if x + ICON > frame.width or BAR_Y + ICON > frame.height:
            return 0.0
        if _chroma(frame, x, BAR_Y) > 25:
            return 0.0
        g = _grey(frame, x, BAR_Y)
        total = weight = 0.0
        for cells, full, faded, var in self._bands:
            seen = [g[r][c] for r, c in cells]
            if max(seen) - min(seen) >= FLAT:
                total += max(_ncc(full, seen) or 0.0, _ncc(faded, seen) or 0.0) * var
            weight += var
        return total / weight if weight else 0.0

    def find(self, frame):
        """The slots with a running figure, from the left."""
        return [s for s in range(SLOTS) if self.score(frame, s) >= MATCH]

    def count(self, frame, slot):
        """The number in an icon's bottom-right corner: None with no text, else 2-10 (0 means 10)."""
        cx, cy, cw, ch = self.cell
        x0, y0 = slot * ICON + cx, BAR_Y + cy
        w, b = frame.width, frame.bgra
        bits = []
        for r in range(y0, y0 + ch):
            for c in range(x0, x0 + cw):
                i = (r * w + c) * 4
                bits.append(1 if (b[i] + b[i + 1] + b[i + 2]) / 3 < self.dark_below else 0)
        if sum(bits) < MIN_TEXT:
            return None
        dist, digit = min((sum(p != q for p, q in zip(bits, t)), d) for d, t in self.digits)
        if dist > MAX_DIGIT_DIST:
            return None
        return 10 if digit == "0" else int(digit)

    def read(self, frame):
        """(Haste stacks showing, whether Coconut Haste is too): 0 with no icon, 1 with no count, else the count (at
        most 10). One figure alone is taken for Haste, which comes with every catch too and lasts longer."""
        slots = self.find(frame)
        if not slots:
            return 0, False
        n = self.count(frame, slots[0])
        return n if n and 1 <= n <= MAX_STACKS else 1, len(slots) > 1


def _on_a_thread(look):
    threading.Thread(target=look, name="haste", daemon=True).start()


class LiveSpeed:
    """speed_fn for the Walker: the model's speed with Haste read off the screen.

    refresh() reads the buff bar (at most every min_gap_s); the walker calls it before keys go down,
    so the time spent reading never goes uncounted. A new stack count is used once two looks agree.

    A long walk (up to 89 tiles, 13 s) can outlast its Haste. on_the_way() looks during it, on a thread of its own
    so that the keys keep their time; background grabs the screen for it (None: no such looks).

    While it gathers, lookout.Lookout reads the buffs off the pictures it takes anyway and hands them to noted().
    """

    def __init__(self, model, grab, reader, min_gap_s=1.0, now=time.monotonic, log=None, background=None,
                 start=_on_a_thread):
        self.model, self.grab, self.reader = model, grab, reader
        self.min_gap_s, self.now, self.log = min_gap_s, now, log
        self.background, self.start = background, start
        self._last = None
        self._candidate = None  # what the previous look read
        self._since = 0.0       # when that look was
        self._agreed = None     # the last look that showed the speed in use
        self._looking = False   # a look on the way is still going on
        self._late = None       # (how much faster, since when): a change the walk hasn't counted yet

    def refresh(self):
        self._late = None  # standing still: the walk it was for is over
        if not self._looking and self._due():
            self._look(self.grab)

    def after_pause(self):
        """Haste ran out in real time, while the run's clock stood still: two looks now, standing still."""
        self._late = self._candidate = None
        for _ in range(2):
            self._look(self.grab)

    def on_the_way(self, walking_s):
        """Called again and again while walking, walking_s seconds in. Returns the studs covered that nobody counted
        (below 0: counted too many): a new speed is believed only at the second look, but it held since the first."""
        if self.background and not self._looking and self._due():
            self._looking = True
            self.start(self._look_behind)
        late, self._late = self._late, None
        return late[0] * min(walking_s, max(0.0, self.now() - late[1])) if late else 0.0

    def _due(self):
        return self._last is None or self.now() - self._last >= self.min_gap_s

    def _look_behind(self):
        try:
            self._look(self.background)
        finally:
            self._looking = False

    def _look(self, grab):
        t = self._last = self.now()
        try:
            haste = self.reader.read(grab())
        except Exception:
            return
        change = self._believe(haste, t)
        if change:
            before, since, _agreed = change
            self._late = self.model.speed() - before, since

    def _faster(self, haste):
        """By how much the character is faster with that than the model has it now."""
        return replace(self.model, haste_stacks=haste[0], coconut_haste=int(haste[1])).speed() - self.model.speed()

    def _believe(self, haste, t, more_at_once=False):
        """haste, as HasteReader.read has it, seen at t. When that changes the speed: (the speed before, when it was
        first seen, when the old one was last seen or None)."""
        # One look can miss the icon behind field effects (2026-12-21 on Sunflower: 6, 0, 6 within
        # seconds, 122 changes in 37 minutes). Change the speed only when two looks in a row agree.
        candidate, since, self._candidate, self._since = self._candidate, self._since, haste, t
        more = more_at_once and self._faster(haste) > 0
        if more and haste != candidate:
            since = t
        if haste == (self.model.haste_stacks, bool(self.model.coconut_haste)):
            self._agreed = t
        elif haste == candidate or more:
            if self.log:
                self.log("haste", stacks=haste[0], **({"coconut": True} if haste[1] else {}))
            before, agreed, self._agreed = self.model.speed(), self._agreed, t
            self.model.haste_stacks, self.model.coconut_haste = haste[0], int(haste[1])
            return before, since, agreed
        return None

    def noted(self, haste, t):
        """What somebody else read off a picture of time t. When that changes the speed: (how many times as fast,
        since when about), for the steps counted at the old speed meanwhile; else None. More Haste is believed at once:
        an icon can be hidden but nothing else looks like it, and nobody stands still meanwhile (seven stacks more are
        five tiles a second further than counted, over the field's edge). Less is, as ever, at the second look."""
        if haste is None or haste == self._candidate and self._faster(haste) < 0 and t - self._since < HIDDEN_S:
            return None
        self._last = t
        change = self._believe(haste, t, more_at_once=True)
        if not change:
            return None
        before, since, agreed = change
        # It changed some time between the last picture with the old one and the first with the new one
        return self.model.speed() / before, since if agreed is None else since - min(1.0, max(0.0, since - agreed)) / 2

    def __call__(self):
        return self.model.speed()
