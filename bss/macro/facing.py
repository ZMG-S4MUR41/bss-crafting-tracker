"""Which way the camera looks, told from the edges of the honeycombs when it stands at the hives.

The hives stand side by side against one wall, and a third of a honeycomb's edges run along it, level. Seen straight on
they are level in the picture too. Seen any other of the eight ways they all run toward one point, and where that is
depends on nothing but the camera's direction and tilt: not on where the character stands, nor on what pushes the camera
closer. So this works at the edge of a pad as well, where the view away from the hives isn't dark.

One picture can mislead: between two hives the sides of the combs look level from an eighth beside. So the pictures of a
turn count together, for the hives must then show in those ways where they would be.

A yellow wall beside a field has level edges along it too, and bees, tokens and flowers before its foot cut them as short
as a comb's. But they all lie on one or two lines, the edges of combs on many. Such a wall needn't stand along one of the
eight ways, so the lines are counted for each direction it could have.

Tried on 2026-12-24 with the pictures of 33 places along the hives, beginning each of the eight ways: right 248 times,
never wrong, and nothing 16 times (between two pads, at the wall and 3 tiles from it). Asked as off the pad (near=False):
right 213 times, never wrong, nothing 51 times. Asked like that, none of 9 places beyond the end of the row and of 100 in
the fields was taken for one at the hives, but most of those in the fields have pictures of only four of the eight ways.
Drawn yellow walls with things before them, turned any way, aren't taken for hives either. One with several level
stripes, or two of them one above the other, cut up like that, still would be; whether a field has such walls isn't known.
In the pictures at the hives something held the camera at half its distance; hives drawn as they look with it all the way
out are told too, even one alone.
"""

import math

from bss.macro.camera import LENS, TILT
from bss.macro.covered import pins_end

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
# Pieces lie on different lines this far apart: pixels where the lines are level, else degrees as seen from the point
# they all run to
LINE, LINE_TURNED = 8, 1
LEANS = 22         # degrees a wall may lean from a way at most: beyond half an eighth it is nearer to the next one
LINES = 4          # so many a picture must have to count: a plain wall has two, its foot and its top
SHOWS = 40         # points of one picture that count as seeing the hives in it
HEIGHT = 1009
# What lies over the picture, in pixels of 1920x1009: the buttons and buffs, the honey bar, the hotbar, the messages,
# pinned quests and the event's clock
COVERED = ((0, 0, 340, 170), (650, 0, 1260, 62), (690, 860, 1360, 1009), (1555, 785, 1920, 1009), (0, 170, 260, 380),
           (1800, 388, 1920, 480))


def _box(low, high):
    return bytes(low <= v <= high for v in range(256))


# The front of a comb is (248, 184, 8) by day and by night, its cells are a pure yellow
COMB = [[_box(*plane) for plane in box] for box in (((228, 255), (145, 220), (0, 50)),
                                                    ((200, 227), (126, 190), (0, 45)))]


def _comb(frame):
    """A byte for each pixel: 1 where it has the colour of a honeycomb's front, 2 where not, 0 where that is covered."""
    w, h, n = frame.width, frame.height, frame.width * frame.height
    data = bytes(frame.bgra)
    blue, green, red = data[0::4], data[1::4], data[2::4]
    number = 0
    for r, g, b in COMB:
        number |= (int.from_bytes(red.translate(r), "little") & int.from_bytes(green.translate(g), "little")
                   & int.from_bytes(blue.translate(b), "little"))
    out, unit = bytearray((int.from_bytes(b"\2" * n, "little") - number).to_bytes(n, "little")), h / HEIGHT
    for a, b, c, d in COVERED:  # the game keeps them at the sides, or in the middle, of any window
        aside = 0 if a == 0 else w - 1920 * unit if c == 1920 else w / 2 - 960 * unit
        left, right = max(0, round(a * unit + aside)), min(w, round(c * unit + aside))
        if left < right:
            if (a, b) == (0, 170):
                d = pins_end()
            for y in range(round(b * unit), min(h, round(d * unit))):
                out[y * w + left:y * w + right] = bytes(right - left)
    return bytes(out)


def _edges(comb, w):
    """Bytes of 1 for each pixel at the lower and at the upper edge of something comb-coloured. What is covered has none:
    its own borders are level."""
    n = len(comb)
    rows = [int.from_bytes(comb[k * w:n - (3 - k) * w], "little") for k in range(4)]
    return [(a & b & c >> 1 & d >> 1).to_bytes(n - 3 * w, "little") for a, b, c, d in (rows, rows[::-1])]


def pieces(frame):
    """[(x, y, slope)] of the straight pieces of comb edge in a picture, in heights of it from the middle of its top."""
    w, h = frame.width, frame.height
    if w < 200 or h < 100:  # a window made as small as it goes
        return []
    short, wide = max(14, round(SHORT * h / HEIGHT)), max(10, round(WIDE * h / HEIGHT))
    every, long = max(4, round(EVERY * h / HEIGHT)), LONG * h / HEIGHT
    # The next pixel of an edge, which may have a gap, to the left and to the right: (columns on, rows down, how much
    # further in the picture's bytes)
    ways = [[(c, r, r * w + side * c) for c, r in ((1, 0), (1, -1), (1, 1), (2, 0), (2, -1), (2, 1), (3, 0), (3, -1),
                                                   (3, 1), (2, -2), (2, 2), (3, -2), (3, 2))] for side in (-1, 1)]
    out = []
    for edge in _edges(_comb(frame), w):
        edge = bytearray(edge)
        n, at = len(edge), edge.find(1)
        while at >= 0:
            edge[at], halves = 0, []
            for on in ways:  # it was found at its highest pixel: the right end of one that rises to the right
                here, y, ys = at, at // w, []
                while here >= 0:
                    for columns, rows, step in on:
                        there = here + step
                        if 0 <= there < n and edge[there]:
                            edge[there] = 0
                            ys += [y] * (columns - 1)
                            y += rows
                            ys.append(y)
                            here = there
                            break
                    else:
                        here = -1
                halves.append(ys)
            x0, ys = at % w - len(halves[0]), halves[0][::-1] + [at // w] + halves[1]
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


def _lines(places):
    """On how many different lines the pieces lie that are at these places, counted in widths of a line."""
    count, last = 0, -math.inf
    for place in sorted(places):
        if place >= last + 1:
            count, last = count + 1, place
    return count


def _many_lines(fits, way, side):
    """Whether the pieces (x, height under the horizon) that fit a way lie on many lines, however the wall they are on
    leans from that way: along one that leans a little a single line still fits, but goes up or down on its way."""
    for lean in range(-LEANS, LEANS + 1):
        near = math.tan(math.radians(45 * (way - 4) + lean)) / side  # 1 / x of the point the wall's lines run to
        if way == 4:  # far off: their heights in the middle of the picture
            places = [up / (1 - x * near) * HEIGHT / LINE for x, up in fits if x * near != 1]
        else:
            places = [math.degrees(math.atan2(up, x - 1 / near) % math.pi) / LINE_TURNED for x, up in fits]
        if _lines(places) < LINES:
            return False
    return True


def points(edges, tilt=TILT):
    """How well a picture fits each of the eight ways, counted in presses to the right of the routes' way (which has
    the hives in the camera's back, so 4 looks straight at them). Those that show no hives have 0, and so have those
    whose fitting pieces lie on too few different lines: also on the pad, where it costs no answer."""
    t = math.radians(tilt)
    horizon, side = 0.5 - LENS * math.tan(t), LENS / math.cos(t)
    n, fits, out = 0, {way: [] for way in range(2, 7)}, [0.0] * 8  # by the way: where the fitting pieces are
    for x, y, slope in edges:
        up = y - horizon
        if abs(up) * HEIGHT < HORIZON:
            continue
        n += 1
        if abs(slope) < NEAR:
            fits[4].append((x, up))
        for way, along in ((3, x + side), (5, x - side), (2 if x > 0 else 6, x)):  # from the point its lines run to
            if along and abs(slope - up / along) < NEAR:
                fits[way].append((x, up))
    for way, places in fits.items():
        sure = _points(len(places), n)
        if sure and _many_lines(places, way, side):
            out[way] = sure
    return out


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
