"""Tokens seen from their edge, for a stay beside the Stump Snail (snail.py): Impale and Rage, by the slab alone.

From straight above a token that turns shows little of its face, and tokens.py and faces.py name only what they can read
there. On 2027-01-01 an Impale and a Rage lay near the character for more than 15 seconds and neither was named. What
does show all the time is the rim: a bar about as long as a token is wide, dark at both ends and light in the middle.
Impale's is black and Rage's orange. Others have such slabs too (faces.SLABS: bombs on black, Scratch and Tabby Love on
orange), and all of them are worth the few steps there. So this is asked only while the snail is there.
"""

import math
import re
from colorsys import rgb_to_hsv

from bss.macro.tokens import Token, _oval, _patches, _size, covered, place

KINDS = {1: "impale", 2: "rage"}  # by the slab, see above
SURE = 0.6       # less than course.SURE: it takes two pictures with it in the same place. What moves is a bee
REACH, CLOSE = 7.5, 1.0  # tiles to each side of the character; and what is closer is taken anyway, or is its own hat
STEP = 4
LONG, BROAD = (0.62, 1.15), (0.1, 0.55)  # of the bar, in a token's width
DARK, LIGHT = 1, 2  # the slab's own colour, and where the light falls on it. The same for orange, 2 more
FULL, SLAB, AROUND = 0.62, 0.45, 0.25  # shares: of the bar that is either, that is the slab's own; of what lies beside


def _class(r, g, b):
    most, least = max(r, g, b), min(r, g, b)
    if most < 80:
        return DARK if most - least < 32 else 0
    if most - least < 24:
        return LIGHT if most < 212 else 0
    hue, full = rgb_to_hsv(r, g, b)[0] * 360, (most - least) / most
    if 22 <= hue < 35 and full >= 0.5 and most >= 116:
        return DARK + 2
    return LIGHT + 2 if most >= 200 and 24 <= hue < 46 and full >= 0.25 else 0


_TABLE = bytes(_class(8 * r + 4, 8 * g + 4, 8 * b + 4) for r in range(32) for g in range(32) for b in range(32))
_RUNS = {1: re.compile(b"[\1\2]+"), 2: re.compile(b"[\3\4]+")}


def find(frame, menu_open=False):
    """[Token] of the black and the orange ones round the character, whichever way they are turned."""
    W, H, data, table = frame.width, frame.height, frame.bgra, _TABLE
    half = int(REACH * _size(H / 2, H) / 0.92)
    left, right = max(0, W // 2 - half) // STEP * STEP, min(W, W // 2 + half)
    areas, rows = covered(W, H, menu_open), []
    for y in range(max(66, H // 2 - half) // STEP * STEP, min(H, H // 2 + half), STEP):
        row = data[(y * W + left) * 4:(y * W + right) * 4]
        line = bytes([table[r >> 3 << 10 | g >> 3 << 5 | b >> 3]
                      for b, g, r in zip(row[::4 * STEP], row[1::4 * STEP], row[2::4 * STEP])])
        for a_left, top, a_right, bottom in areas:
            if top <= y < bottom and a_right > left:
                a, b = max(0, a_left - left) // STEP, min(len(line), (a_right - left + STEP - 1) // STEP)
                if b > a:
                    line = line[:a] + bytes(b - a) + line[b:]
        rows.append((y // STEP, line))
    out = []
    for slab, run in _RUNS.items():
        for patch in _patches(rows, 1, run):
            at = _bar(frame, patch, slab, left)
            token = at and Token(KINDS[slab], *place(*at, W, H), SURE)
            if token and math.hypot(token.x, token.y) > CLOSE:
                out.append(token)
    return out


def _bar(frame, patch, slab, left):
    """The pixel in the middle of the bar which that patch is, or None."""
    x, y, long, broad, cos, sin = _oval(patch)
    x, y, size = x * STEP + left, y * STEP, _size(y * STEP, frame.height)
    long, broad = long * STEP * 0.87, broad * STEP * 0.87  # half of it: _oval counts on a round one
    if not (LONG[0] * size <= 2 * long <= LONG[1] * size and BROAD[0] * size <= 2 * broad <= BROAD[1] * size):
        return None
    W, H, data = frame.width, frame.height, frame.bgra

    def at(a, b):
        px, py = int(x + a * long * cos - b * broad * sin + 0.5), int(y + a * long * sin + b * broad * cos + 0.5)
        if not (0 <= px < W and 0 <= py < H):
            return 0
        i = (py * W + px) * 4
        seen = _TABLE[data[i + 2] >> 3 << 10 | data[i + 1] >> 3 << 5 | data[i] >> 3]
        return seen - 2 * (slab - 1) if 2 * slab - 2 < seen <= 2 * slab else 0
    across = (-0.6, -0.2, 0.2, 0.6)
    inside = [[at(a / 8, b) for b in across] for a in range(-7, 8)]
    flat = [v for some in inside for v in some]
    ends = [sum(v == DARK for some in part for v in some) / (3 * len(across)) for part in (inside[:3], inside[-3:])]
    beside = [at(a / 4, b) for a in range(-4, 5) for b in (-2.2, 2.2)] + [at(a, b) for a in (-1.4, 1.4) for b in (-0.5, 0.5)]
    if (sum(map(bool, flat)) < FULL * len(flat) or flat.count(DARK) < SLAB * len(flat) or min(ends) < 0.4
            or sum(map(bool, beside)) > AROUND * len(beside)):
        return None
    return x, y
