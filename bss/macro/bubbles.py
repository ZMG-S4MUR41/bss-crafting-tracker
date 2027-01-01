"""Pop Star and bubbles: whether the Pop Star is on, and where bubbles are in a picture taken from straight above
(camera.OVERHEAD).

While a Pop Star is there, for 45 seconds after every 30th Boost token, each bubble popped gives 1 % more blue pollen and 4
seconds of Bubble Bloat, a golden one 6. A bubble lasts 4 seconds, those of the Bubble Bombs 8. (Wiki, "Passive
Abilities" and "Bubble", 2027-01-01.) So only those nearby are worth walking to.

The Pop Star has an icon in the buff bar: a pale star with two bubbles. It is see-through, so it has no colour of its own
as others have (buffbar.py), and is known by its drawing.

A bubble is a ball some 4 tiles across that tints everything behind it, turquoise or, a golden one, yellow. So the picture
changes the same way all round its rim, and nowhere but in a ball does it do so in a circle of that size: the turquoise
squares on the ground have corners, and the Pop Star's own ring is much bigger. What could be taken for one is a balloon:
- A blue one has next to no green in it, so to the colour looked for here it isn't there at all.
- A golden one is as yellow and as big. But the bar with its pollen hangs right in front of its middle, always. A bubble
  has none, and is left out when a balloon hangs just there.
(1,400 pictures of 2026-12-27 and 28, half of them with a Pop Star.)
"""

import json
import math
from functools import lru_cache
from itertools import accumulate
from pathlib import Path

from bss.macro.buffbar import BAR_Y, ICON, SLOTS
from bss.macro.camera import OVERHEAD, view
from bss.macro.tokens import Token, covered

BUBBLES = "bubble", "gold_bubble"
VIEW = view(0.5, OVERHEAD)
WIDE, ACROSS = (1.85, 2.0, 2.15), 2.0  # tiles from a bubble's middle to its rim
AHEAD, ASIDE = 7.5, 9.0    # tiles from the character that are looked at: further off it is gone before one gets there
SECTORS = 16
INSIDE, OUTSIDE = (0.70, 0.97), (1.05, 1.34)  # the rings that are compared, in bubbles
MORE = 0.25                # so much more of the ring inside is tinted than of the one outside, in each sector
WHOLE = 0.30               # the same for the whole ball and what is round it: then it is worth a closer look
ROUND = 0.80               # share of the sectors that show it
LOOKS = 10                 # closer looks for each of the two
BAR = 12                   # dark green points of a balloon's bar


STAR = Path(__file__).resolve().parent.parent / "data" / "icons" / "pop_star.json"
STAR_LIKE = 0.72           # how much an icon is like the star's: those of a Pop Star have 0.8 and more, others up to 0.65
STAR_S = 3.0               # not seen for so long, it is over: an effect or a slide of the icons hides it for a moment


@lru_cache(maxsize=1)
def _star():
    """How many points each row has, all of them less their mean, and the root of the sum of their squares."""
    rows = [[v for v in row if v >= 0] for row in json.loads(STAR.read_text(encoding="utf-8"))["rows"]]
    flat = [v for row in rows for v in row]
    mean = sum(flat) / len(flat)
    return [len(row) for row in rows], [v - mean for v in flat], math.sqrt(sum((v - mean) ** 2 for v in flat))


def star_likeness(frame, slot):
    """-1 to 1: how much the icon in that slot of the buff bar looks like the Pop Star's."""
    wide, star, size = _star()
    seen = []
    for dy, n in enumerate(wide):
        at = ((BAR_Y + 2 * dy) * frame.width + slot * ICON) * 4 + 1
        seen += frame.bgra[at:at + 8 * n:8]
    mean = sum(seen) / len(seen)
    spread = math.sqrt(sum([(v - mean) ** 2 for v in seen]))
    return sum([a * b for a, b in zip(star, seen)]) / (size * spread) if spread > 40 else 0.0


def pop_star(frame):
    """Whether the player's own Pop Star is on, by the buff bar."""
    if frame.height < BAR_Y + ICON:
        return False
    return any(star_likeness(frame, slot) >= STAR_LIKE for slot in range(min(SLOTS, frame.width // ICON)))


def _tile(y, height):
    """Pixels across a tile in that row, or 0 above the horizon."""
    below = y / height - VIEW.horizon
    return VIEW.scale * height * below / VIEW.drop if below > 0.05 else 0


def _place(x, y, width, height):
    far = VIEW.drop / (y / height - VIEW.horizon)
    return (x - width / 2) * far / (VIEW.scale * height), far - VIEW.here


@lru_cache(maxsize=256)
def _rings(radius, width):
    """For each sector the places inside and outside the rim, counted from the middle in a grid that is so wide. radius:
    in points of the grid."""
    out = [([], []) for _ in range(SECTORS)]
    far = int(radius * OUTSIDE[1]) + 1
    for dy in range(-far, far + 1):
        for dx in range(-far, far + 1):
            r = math.hypot(dx, dy) / radius
            ring = 0 if INSIDE[0] <= r <= INSIDE[1] else 1 if OUTSIDE[0] <= r <= OUTSIDE[1] else None
            if ring is not None:
                out[int((math.atan2(dy, dx) / math.tau + 1) * SECTORS) % SECTORS][ring].append(dy * width + dx)
    return [(a, b, MORE * len(a) * len(b)) for a, b in out], far


@lru_cache(maxsize=128)
def _spans(radius, width):
    """For rows of a grid with sums: where each row of the ball begins and ends, and the same for the ring round it
    (with a second pair to take away), and how many points there are in each."""
    def rows(r):
        return {dy: int(math.sqrt(r * r - dy * dy)) for dy in range(-int(r), int(r) + 1)}
    ball, hole, all_ = rows(radius * 0.95), rows(radius * 1.05), rows(radius * OUTSIDE[1])
    def ends(of):
        return [(dy * (width + 1) - n, dy * (width + 1) + n + 1) for dy, n in of.items()]
    count = [sum(2 * n + 1 for n in of.values()) for of in (ball, hole, all_)]
    return ends(ball), ends(hole), ends(all_), count[0], count[2] - count[1]


def _roundness(tint, at, rings, least):
    """Share of the sectors with more tint inside than outside; 0 as soon as it can't be `least` any more."""
    may_miss, hits = SECTORS * (1 - least), 0
    for inside, outside, more in rings:
        if len(outside) * sum([tint[at + i] for i in inside]) - len(inside) * sum([tint[at + i] for i in outside]) > more:
            hits += 1
        else:
            may_miss -= 1
            if may_miss < 0:
                return 0.0
    return hits / SECTORS


def has_bar(frame, x, y, tile):
    """Whether a balloon's bar hangs there: dark green with white figures."""
    W, data = frame.width, frame.bgra
    left, right = max(0, int(x - 0.9 * tile)), min(W, int(x + 0.9 * tile))
    rows = []
    for row in range(max(0, int(y - 0.6 * tile)), min(frame.height, int(y + 0.6 * tile)), 3):
        line = data[(row * W + left) * 4:(row * W + right) * 4]
        rows.append(sum(r < 50 and 55 < g < 135 and b < 75 and g - r > 40 and g - b > 30
                        for b, g, r in zip(line[::16], line[1::16], line[2::16])))
        if sum(rows[-6:]) >= BAR:
            return True
    return False


def find(frame, menu_open=False):
    """The bubbles in one picture taken from straight above, as tokens.Token, the surest first."""
    W, H = frame.width, frame.height
    step = max(4, round(H / 126))
    middle = W // 2, (VIEW.horizon + VIEW.drop / VIEW.here) * H
    here = _tile(middle[1], H)
    edge = (ACROSS * OUTSIDE[1] * 1.1) * here
    x0, x1 = (int(max(0, min(W, middle[0] + s * (ASIDE * here + edge)))) for s in (-1, 1))
    y0, y1 = (int(max(66, min(H, middle[1] + s * (AHEAD * here + edge)))) for s in (-1, 1))
    tints, wide = ([], []), len(range(x0, x1, step))
    for y in range(y0, y1, step):
        line = frame.bgra[(y * W + x0) * 4:(y * W + x1) * 4]
        points = list(zip(line[::4 * step], line[1::4 * step], line[2::4 * step]))
        # Turquoise: as much green as blue, and less red. Yellow: as much red as green, and less blue
        tints[0].extend([g - r > 22 and b - r > 22 and -26 < g - b < 20 for b, g, r in points])
        tints[1].extend([r - b > 30 and g - b > 30 and -45 < g - r < 45 for b, g, r in points])
    high = len(tints[0]) // wide if wide else 0
    areas, out = covered(W, H, menu_open), []
    for kind, tint in zip(BUBBLES, tints):
        sums = []
        for j in range(high):
            sums += accumulate(tint[j * wide:(j + 1) * wide], initial=0)
        found = []
        for j in range(0, high, 2):
            radius = round(ACROSS * _tile(y0 + j * step, H) / step * 2) / 2
            far = int(radius * OUTSIDE[1]) + 1
            if radius < 3 or not far <= j < high - far:
                continue
            ball, hole, round_it, n, m = _spans(radius, wide)
            for i in range(far, wide - far, 2):
                at = j * (wide + 1) + i
                share = sum([sums[at + b] - sums[at + a] for a, b in ball]) / n
                if share > WHOLE:
                    share -= sum([sums[at + b] - sums[at + a] for a, b in round_it]) / m
                    if share > WHOLE - 1:
                        share += sum([sums[at + b] - sums[at + a] for a, b in hole]) / m
                        if share > WHOLE:
                            found.append((share, i, j))
        found.sort(reverse=True)
        tried, kept = [], []
        for _share, i, j in found:
            tile = _tile(y0 + j * step, H)
            if any(math.hypot(i - a, j - b) * step < 0.8 * tile for a, b in tried):
                continue
            if len(tried) == LOOKS:
                break
            tried.append((i, j))
            best = (0.0, i, j)
            for across in WIDE:
                rings, far = _rings(round(across * tile / step * 2) / 2, wide)
                for dj in (-1, 0, 1):
                    for di in (-1, 0, 1):
                        if far <= j + dj < high - far and far <= i + di < wide - far:
                            share = _roundness(tint, (j + dj) * wide + i + di, rings, max(ROUND, best[0]))
                            best = max(best, (share, i + di, j + dj))
            share, x, y = best[0], x0 + best[1] * step, y0 + best[2] * step
            if share and not any(math.hypot(x - a, y - b) < 1.2 * tile for _s, a, b in kept) and \
                    not any(l <= x < r and t <= y < b for l, t, r, b in areas) and not has_bar(frame, x, y, tile):
                kept.append((share, x, y))
        out += [Token(kind, *_place(x, y, W, H), share) for share, x, y in kept]
    return sorted(out, key=lambda token: -token.sure)
