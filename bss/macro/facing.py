"""Which way the camera looks, told from the edges of the honeycombs when it stands at the hives.

The hives stand side by side against one wall, and a third of a honeycomb's edges run along it, level. Seen straight on
they are level in the picture too. Seen any other of the eight ways they all run toward one point, and where that is
depends on nothing but the camera's direction and tilt: not on where the character stands, nor on what pushes the camera
closer. So this works at the edge of a pad as well, where the view away from the hives isn't dark.

One picture can mislead: between two hives the sides of the combs look level from an eighth beside. So the pictures of a
turn count together, for the hives must then show in those ways where they would be.

Tried on 2026-12-24 with the pictures of 33 places along the hives, beginning each of the eight ways: right 240 times,
never wrong, and nothing 24 times (against the wall at the ramp, and up to 3 tiles from it between two pads). Off the
pad (near=False) none of 100 places in the fields was taken for one at the hives. In those pictures something held the
camera at half its distance; hives drawn as they look with it all the way out are told too, even one alone.
"""

import math

from bss.macro.camera import LENS, TILT

SHORT = 20         # pixels an edge must be long, at 1009 high as all of these: zoomed out, a comb's are about 30
WIDE = 15          # ... to either side at most over which its slope is taken
EVERY = 8          # pixels from one such piece to the next
LONG = 300         # no edge of a comb is longer; the yellow walls beside some fields have such edges
NEAR = 0.06        # how far off a slope may be
CHANCE = 0.06      # the share of pieces that fits any way by chance
HORIZON = 40       # pixels above and below the horizon where the ways can't be told apart
# So many points (see points), and so many times as many as the next best way has, tell the way at once ...
SURE, FAR_AHEAD = 250, 3
ENOUGH, AHEAD = 100, 2  # ... and so many after a whole turn
SHOWS = 40         # points of one picture that count as seeing the hives in it
HEIGHT = 1009
# What lies over the picture, in pixels of 1920x1009: the buttons and buffs, the honey bar, the hotbar, the messages
COVERED = ((0, 0, 340, 170), (650, 0, 1260, 62), (690, 860, 1360, 1009), (1555, 785, 1920, 1009))


def _box(low, high):
    return bytes(low <= v <= high for v in range(256))


# The front of a comb is (248, 184, 8) by day and by night, its cells are a pure yellow
COMB = [[_box(*plane) for plane in box] for box in (((228, 255), (145, 220), (0, 50)),
                                                    ((200, 227), (126, 190), (0, 45)))]


def _comb(frame):
    """A byte for each pixel: 1 where it has the colour of a honeycomb's front."""
    w, h, n = frame.width, frame.height, frame.width * frame.height
    data = bytes(frame.bgra)
    blue, green, red = data[0::4], data[1::4], data[2::4]
    number = 0
    for r, g, b in COMB:
        number |= (int.from_bytes(red.translate(r), "little") & int.from_bytes(green.translate(g), "little")
                   & int.from_bytes(blue.translate(b), "little"))
    out, unit = bytearray(number.to_bytes(n, "little")), h / HEIGHT
    for a, b, c, d in COVERED:  # the game keeps them at the sides, or in the middle, of any window
        aside = 0 if a == 0 else w - 1920 * unit if c == 1920 else w / 2 - 960 * unit
        left, right = max(0, round(a * unit + aside)), min(w, round(c * unit + aside))
        if left < right:
            for y in range(round(b * unit), min(h, round(d * unit))):
                out[y * w + left:y * w + right] = bytes(right - left)
    return bytes(out)


def _edges(comb, w):
    """Two numbers with a byte of 1 for each pixel at the lower and at the upper edge of something comb-coloured."""
    n = len(comb)
    rows = [int.from_bytes(comb[k * w:n - (3 - k) * w], "little") for k in range(4)]
    bare = int.from_bytes(b"\1" * (n - 3 * w), "little")
    return [(a & b & (c ^ bare) & (d ^ bare)).to_bytes(n - 3 * w, "little") for a, b, c, d in (rows, rows[::-1])]


def pieces(frame):
    """[(x, y, slope)] of the straight pieces of comb edge in a picture, in heights of it from the middle of its top."""
    w, h = frame.width, frame.height
    if w < 200 or h < 100:  # a window made as small as it goes
        return []
    short, wide = max(14, round(SHORT * h / HEIGHT)), max(10, round(WIDE * h / HEIGHT))
    every, long = max(4, round(EVERY * h / HEIGHT)), LONG * h / HEIGHT
    # The next pixel of an edge, which may have a gap: (columns on, rows down, how much further in the picture's bytes)
    on = [(c, r, r * w + c) for c, r in ((1, 0), (1, -1), (1, 1), (2, 0), (2, -1), (2, 1), (3, 0), (3, -1), (3, 1),
                                         (2, -2), (2, 2), (3, -2), (3, 2))]
    out = []
    for edge in _edges(_comb(frame), w):
        edge = bytearray(edge)
        n, at = len(edge), edge.find(1)
        while at >= 0:
            x0, y, here, ys = at % w, at // w, at, []
            while here >= 0:  # along the edge to the right
                edge[here] = 0
                ys.append(y)
                for columns, rows, step in on:
                    there = here + step
                    if 0 < there < n and edge[there]:
                        ys += [y] * (columns - 1)
                        y += rows
                        here = there
                        break
                else:
                    here = -1
            if short <= len(ys) <= long:
                half = min(wide, (len(ys) - 1) // 2)
                for k in range(half, len(ys) - half, every):
                    a, y, b = ys[k - half], ys[k], ys[k + half]
                    if abs(a + b - 2 * y) <= 2:
                        out.append(((x0 + k - w / 2) / h, (y + 1.5) / h, (b - a) / (2 * half)))
            at = edge.find(1, at)
    return out


def _points(hits, n):
    """How sure it is that more of the pieces fit than by chance (the log of the odds)."""
    if n == 0 or hits <= CHANCE * n:
        return 0.0
    share = hits / n
    return n * (share * math.log(share / CHANCE)
                + (0 if hits == n else (1 - share) * math.log((1 - share) / (1 - CHANCE))))


def points(edges, tilt=TILT):
    """How well a picture fits each of the eight ways, counted in presses to the right of the routes' way (which has
    the hives in the camera's back, so 4 looks straight at them). Those that show no hives have 0."""
    t = math.radians(tilt)
    horizon, side = 0.5 - LENS * math.tan(t), LENS / math.cos(t)
    n = hits2 = hits3 = hits4 = hits5 = hits6 = 0
    for x, y, slope in edges:
        up = y - horizon
        if abs(up) * HEIGHT < HORIZON:
            continue
        n += 1
        hits4 += abs(slope) < NEAR
        for_3, for_5 = x + side, x - side
        hits3 += for_3 != 0 and abs(slope - up / for_3) < NEAR
        hits5 += for_5 != 0 and abs(slope - up / for_5) < NEAR
        if x and abs(slope - up / x) < NEAR:
            if x > 0:
                hits2 += 1
            else:
                hits6 += 1
    return [0.0, 0.0, *(_points(v, n) for v in (hits2, hits3, hits4, hits5, hits6)), 0.0]


class HiveSight:
    """Looks round at the hives. capture(): the game's picture now, or None."""

    def __init__(self, capture):
        self.capture = capture

    def way(self, turn, near=True):
        """How many presses to the right of the routes' way the camera looks, or None when a whole turn doesn't tell.
        turn(presses) turns the camera and waits until that shows. The camera is level (Walker.level).

        near: the character is known to stand on its pad. If not, the hives must show in two pictures.
        It turns before the first picture too: the game's turning keys always end on one of its eight ways, but a
        player's mouse may have left the camera between two of them."""
        total, shows = [0.0] * 8, [0] * 8  # by the way the first picture was taken
        for k in range(8):
            turn(1)
            frame = self.capture()
            seen = points(pieces(frame)) if frame else [0.0] * 8
            for first in range(8):
                total[first] += seen[(first + k) % 8]
                shows[first] += seen[(first + k) % 8] >= SHOWS
            *_, next_best, best = sorted(total)
            first = total.index(best)
            if best >= SURE and best >= FAR_AHEAD * next_best and (near or shows[first] >= 2) \
                    or near and k == 7 and best >= ENOUGH and best >= AHEAD * next_best:
                return (first + k) % 8
        return None
