"""What the Coconut Crab does to the player, in a picture taken from straight above (camera.OVERHEAD): where its coconuts
will land and where its claws and legs are (crab.py, dodge.py).

A red disc lies on the flowers where one of its coconuts lands; the player's own are green and smaller (coconuts.py). It
comes on thin and gets thicker until it is hit. Red laid over the field's two colours makes pink of the white flowers and
olive, then orange, of the leaves, and both side by side are in nothing else there: a red flower has neither, the giant
coconuts and the palms are one brown. The claws and legs are blue grey to grey, in pieces larger than anything of a hive.

What this rests on: two pictures of 2026-12-23 with a level camera, the only ones of this crab's discs. One disc there is
8 to 9 tiles across. Of its claws there are four, level as well. From above none of it has been seen yet: how a level
picture's colours look from there was tried on pictures of other fields with such discs and claws laid into them.
"""

import math
from functools import lru_cache
from typing import NamedTuple

from bss.macro.camera import OVERHEAD, view
from bss.macro.tokens import _feed, covered

RADIUS = 4.5      # tiles, of a red disc
VIEW = view(0.0, OVERHEAD)
CELL = 0.5        # tiles; the ground is looked at in squares of that size, at four points each
WIDE, NEAR, FAR = 18, 9.5, 10.5  # tiles to either side of the character, behind it and ahead of it
PINK, OLIVE, RED, GREY = 1, 2, 4, 8
FILLED = 0.4      # share of a disc's points that are any of the first three; bees, numbers and the character lie on it, and
#                   while it is thin goo and balloons hide some of it. Without a disc it is 0.28 at most
BOTH = 0.07       # and share of each of the first two at least, as long as it isn't red all over: a thick one is that
SOLID = 0.7
SHOWS = 0.35      # share of a disc that can be seen at all
MOST = 8          # coconuts come down in one go
PIECE = 14        # squares in one piece of a claw or leg, at least: 3.5 tiles
OWN = 2.6         # tiles round the character in which its hat, its bag and its tool may be grey


class Danger(NamedTuple):
    """kind: "red", the middle of a disc, or "claw", one square of a claw or leg. Places as tokens.Token has them: x tiles
    to the right of the character, y ahead of it."""
    kind: str
    x: float
    y: float
    sure: float


def _class(r, g, b):
    most, least = max(r, g, b), min(r, g, b)
    if r >= 1.06 * g and r - g >= 8:
        if g < 0.45 * r and b < 0.45 * r and r > 120:
            return RED if g < 1.45 * b else OLIVE
        if g >= 1.45 * b:
            return OLIVE if r < 2.6 * g else RED
        if r >= 1.1 * g and b <= 1.12 * g and (b >= 0.8 * g or r >= 195 or r >= 1.6 * g):  # the last: by night
            return PINK if g >= 60 else 0
        return 0
    if 64 <= most <= 218 and (most - least <= 12 or b >= g >= r and b - r <= 0.24 * most):
        return GREY
    return OLIVE if r >= 1.02 * g and g >= 1.6 * b and r > 90 else 0


_TABLE = bytes(_class(8 * r + 4, 8 * g + 4, 8 * b + 4) for r in range(32) for g in range(32) for b in range(32))
COLS, ROWS = round(2 * WIDE / CELL), round((NEAR + FAR) / CELL)


def pixel(x, y, width, height):
    """Where a spot on the flowers shows, x tiles to the right of the character and y ahead."""
    far = VIEW.here + y
    return width / 2 + x * VIEW.scale * height / far, (VIEW.drop / far + VIEW.horizon) * height


def middle(col, row):
    return (col + 0.5) * CELL - WIDE, (row + 0.5) * CELL - NEAR


@lru_cache(maxsize=4)
def _spots(width, height, menu_open):
    """For every row of squares, for every square, where its four points are in the picture's bytes; none if one is
    under a button or outside the picture."""
    areas = [*covered(width, height, menu_open), _feed(width)]
    out = []
    for row in range(ROWS):
        line = []
        for col in range(COLS):
            x, y = middle(col, row)
            points = [pixel(x + dx, y + dy, width, height) for dx in (-0.12, 0.12) for dy in (-0.12, 0.12)]
            points = [(int(a), int(b)) for a, b in points]
            if all(0 <= a < width and 0 <= b < height and not any(l <= a < r and t <= b < u for l, t, r, u in areas)
                   for a, b in points):
                line.append(tuple(4 * (b * width + a) for a, b in points))
            else:
                line.append(None)
        out.append(line)
    return out


def _sums(rows):
    """Running sums along every row, for quick counts of any stretch of it."""
    out = []
    for row in rows:
        line, total = [0], 0
        for v in row:
            total += v
            line.append(total)
        out.append(line)
    return out


def _round(radius):
    """(row off the middle, squares to either side) of a circle."""
    n = int(radius / CELL)
    return [(i, int(math.sqrt(max(0.0, (radius / CELL) ** 2 - i * i)))) for i in range(-n, n + 1)]


_DISC = _round(0.94 * RADIUS)
_ALL = sum(2 * half + 1 for _i, half in _DISC)


def _count(sums, col, row):
    total = 0
    for i, half in _DISC:
        if 0 <= row + i < ROWS:
            line = sums[row + i]
            total += line[min(COLS, max(0, col + half + 1))] - line[min(COLS, max(0, col - half))]
    return total


def find(frame, menu_open=False):
    """[Danger] of one picture."""
    data, table = frame.bgra, _TABLE
    seen, kinds = [], {kind: [] for kind in (PINK, OLIVE, RED, GREY)}
    for line in _spots(frame.width, frame.height, bool(menu_open)):
        here = [None if spot is None else [table[data[p + 2] >> 3 << 10 | data[p + 1] >> 3 << 5 | data[p] >> 3]
                                           for p in spot] for spot in line]
        seen.append([0 if c is None else 4 for c in here])
        for kind, rows in kinds.items():
            rows.append([0 if c is None else c.count(kind) for c in here])
    return [*_discs(seen, kinds[PINK], kinds[OLIVE], kinds[RED]), *_claws(kinds[GREY])]


def _discs(seen, pink, olive, red):
    out = []
    if sum(map(sum, pink)) + sum(map(sum, olive)) + sum(map(sum, red)) < FILLED * SHOWS * 4 * _ALL:
        return out
    for _ in range(MOST):
        shown, *parts = (_sums(rows) for rows in (seen, pink, olive, red))

        def good(col, row):
            """(red less what isn't, the shares)."""
            n = _count(shown, col, row)
            if n < SHOWS * 4 * _ALL:
                return -1.0, None
            shares = [_count(part, col, row) / n for part in parts]
            return n * (sum(shares) - FILLED), shares
        best, at = max((good(col, row), (col, row)) for col in range(1, COLS, 3) for row in range(1, ROWS, 3))
        if best[1] is None:
            break
        for step in (2, 1, 1):
            best, at = max((good(at[0] + i, at[1] + j), (at[0] + i, at[1] + j)) for i in (-step, 0, step)
                           for j in (-step, 0, step))
        if best[0] <= 0:
            break
        p, o, r = best[1]
        if min(p, o) >= BOTH or p + o + r >= SOLID:
            out.append(Danger("red", *middle(*at), min(1.0, p + o + r)))
        for i, half in _DISC:
            if 0 <= at[1] + i < ROWS:  # no part of another one
                a, b = max(0, at[0] - half), min(COLS, at[0] + half + 1)
                for rows in (seen, pink, olive, red):
                    rows[at[1] + i][a:b] = [0] * max(0, b - a)
    return out


def _claws(grey):
    left = {(col, row) for row, line in enumerate(grey) for col, n in enumerate(line) if n >= 4}
    out = []
    while left:
        piece, edge = [], [left.pop()]
        while edge:
            col, row = at = edge.pop()
            piece.append(at)
            for near in ((col - 1, row), (col + 1, row), (col, row - 1), (col, row + 1)):
                if near in left:
                    left.remove(near)
                    edge.append(near)
        places = [middle(*at) for at in piece]
        if len(piece) >= PIECE and any(math.hypot(*p) > OWN for p in places):
            out += [Danger("claw", *p, 1.0) for p in places]
    return out
