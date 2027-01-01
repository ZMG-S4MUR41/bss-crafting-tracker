"""Blooms and their petals: finds both in a picture taken from straight above (camera.OVERHEAD), and chooses where to be
for a quest that asks for petals.

A bloom is a flower two tiles across that stands in the field for 20 seconds. When enough pollen was collected round it,
it bursts: its petals fly out into a ring some 4 tiles from it, tumble down and are gone 2 seconds later. Whoever touches one
has caught it. Then a bigger bloom of the same colour stands there, for a minute after the first. (Wiki, "Bloom",
2026-12-28; the ring and the 2 seconds are from 14 minutes of pictures in Pineapple, 9 a second, of the same day.)
So nobody gets to a petal from across the field: the macro stands by a bloom until it bursts, which also puts the pollen
of the bees there, and then runs from petal to petal.

Every bloom has the same sign over it, whatever its colour: a tan disc with its seconds, and right of that a pink flower.
What colour it has is read from its petals. A petal is one plain colour all over, in the shape of a leaf and nearly two
tiles long; nothing else in a field is, but for pieces of what just blew up.
"""

import math
from functools import lru_cache
from typing import NamedTuple

from bss.macro.camera import OVERHEAD, view
from bss.macro.coconuts import way
from bss.macro.tokens import _bits, _oval, _patches, _tables, covered

ABOVE = 1.2           # tiles above the flowers that petals and blooms are, about
VIEW = view(ABOVE, OVERHEAD)
STEP, FINE = 6, 3     # every so many pixels when looking, and when looking at a sign

# Red, green and blue of a petal in the sun, from the wiki's pictures; yellow, green, violet and white seen like that in the
# game too. Scarlet has no picture there and is a guess
COLOURS = {"red": (222, 58, 47), "scarlet": (150, 10, 30), "blue": (49, 77, 254), "cyan": (45, 224, 253),
           "yellow": (250, 215, 88), "merigold": (234, 184, 60), "green": (50, 252, 25), "pink": (251, 141, 214),
           "violet": (106, 46, 202), "periwinkle": (168, 174, 250), "white": (250, 250, 250), "grey": (133, 133, 133),
           "black": (24, 24, 24)}
FLOWERS = {"white", "grey", "periwinkle", "blue"}  # flowers, clouds and balloons have these: only a big, full leaf counts
SHADES = 1.0, 0.8, 0.64, 0.5  # its side in the shade, and at night
WIDE, MORE = 0.11, 9  # so much each of them may be off: this share, and so many
# Seen from its edge it is thin, and high up it looks bigger. In tiles
LONG, BROAD = (0.75, 3.0), (0.22, 1.9)
FULL, ROUND = 0.75, 0.25  # share of its colour in its oval at least, and just outside it at most

_TAN, _WHITE, _PINK = ((192, 220), (144, 172), (78, 112)), ((205, 255),) * 3, ((212, 255), (50, 185), (75, 195))
DISC, ICON = 14, (26, 7)  # pixels from the middle of a sign's disc to its rim and to its pink flower
_SIGN = _tables([_TAN, _WHITE, _PINK])
_TANS, _WHITES, _PINKS = (bytes(v >> i & 1 for v in range(256)) for i in range(3))
FLOWER = 43, 61       # pixels from the middle of the disc to the middle of the flower
SIZE = 47.0           # pixels across a tile where that was measured


class Bloom(NamedTuple):
    """x tiles to the right of the character, y tiles ahead of it. colours: those of its petals."""
    x: float
    y: float
    colours: frozenset


class Petal(NamedTuple):
    colour: str
    x: float
    y: float
    sure: float


def _tile(y, height):
    """Pixels across a tile in that row, or 0 above the horizon."""
    below = y / height - VIEW.horizon
    return VIEW.scale * height * below / VIEW.drop if below > 0.05 else 0


def place(x, y, width, height):
    """The tiles (to the right, ahead) from the character to what shows at a pixel."""
    far = VIEW.drop / (y / height - VIEW.horizon)
    return (x - width / 2) * far / (VIEW.scale * height), far - VIEW.here


def _shades(colour):
    """The ranges for a colour in the sun and in the shade."""
    out = []
    for f in SHADES if colour != "black" else (1.0,):
        # A pure colour's weak parts are all but gone in the shade
        out.append(tuple((int(max(0, v * f * (1 - WIDE) - MORE)) if v > 60 else 0, int(min(255, v * f * (1 + WIDE) + MORE)))
                         for v in COLOURS[colour]))
    return out


@lru_cache(maxsize=None)
def _looking_for(colours):
    """[(tables, {bits: colour's number})] for those colours, two to a table: each has four shades."""
    out, colours = [], list(colours)
    for i in range(0, len(colours), 2):
        ranges, owners = [], []
        for colour in colours[i:i + 2]:
            shades = _shades(colour)
            ranges += shades
            owners += [colour] * len(shades)
        parts = [(c, bytes(any(v >> k & 1 for k, o in enumerate(owners) if o == c) for v in range(256)))
                 for c in colours[i:i + 2]]
        out.append((_tables(ranges), parts))
    return out


def _rows(frame, areas, tables, step):
    W, H, data = frame.width, frame.height, frame.bgra
    cols = (W + step - 1) // step
    for y in range(66, H, step):
        flags = _bits(data[y * W * 4:(y + 1) * W * 4], tables, step)
        if not flags:
            continue
        for left, top, right, bottom in areas:
            if top <= y < bottom and left < W:
                a, b = max(0, left) // step, min(cols, (right + step - 1) // step)
                flags = flags[:a] + bytes(b - a) + flags[b:]
        yield y // step, flags


def _leaves(rows, height, strict):
    """(x, y, how sure) of the patches in rows of (number, flags) that have a petal's size and shape."""
    lines = dict(rows)
    for p in _patches(lines.items()):
        if p[0] < 8:
            continue
        x, y, long, broad, cos, sin = _oval(p)
        tile = _tile(y * STEP, height) / STEP
        if not tile or not LONG[0] <= 2 * long / tile <= LONG[1] or not BROAD[0] <= 2 * broad / tile <= BROAD[1]:
            continue
        if strict and 4 * long * broad / tile ** 2 < 0.6:
            continue
        inside = own = near = other = 0
        for row in range(int(y - long - 2), int(y + long + 3)):
            flags = lines.get(row, b"")
            for col in range(int(x - long - 2), int(x + long + 3)):
                a, b = col - x, row - y
                u, v = abs(a * cos + b * sin), abs(b * cos - a * sin)
                has = 0 <= col < len(flags) and flags[col]
                if (u / long) ** 2 + (v / broad) ** 2 <= 1:
                    inside, own = inside + 1, own + has
                elif (u / (long + 1.8)) ** 2 + (v / (broad + 1.8)) ** 2 <= 1:
                    near, other = near + 1, other + has
        if inside and own >= (0.88 if strict else FULL) * inside and other <= ROUND * max(1, near):
            yield x * STEP, y * STEP, min(1.0, 0.5 + (own / inside - FULL) / (1 - FULL) / 2)


def petals(frame, colours, menu_open=False):
    """The petals of those colours in one picture, the surest first."""
    W, H = frame.width, frame.height
    areas, out = covered(W, H, menu_open), []
    for tables, parts in _looking_for(tuple(colours)):
        rows = list(_rows(frame, areas, tables, STEP))
        for colour, table in parts:
            for x, y, sure in _leaves([(n, flags.translate(table)) for n, flags in rows], H, colour in FLOWERS):
                if _named(frame, x, y) == colour:  # yellow in the shade is as dark as merigold
                    out.append(Petal(colour, *place(x, y, W, H), sure))
    return sorted(out, key=lambda p: -p.sure)


def _signs(frame, areas):
    """(x, y) of the discs over the blooms: something tan that fits in one, a white number in it, and the pink flower
    right of it. What is left of the 20 seconds is tan, and the rest of the disc lets the field show through."""
    W, H, data = frame.width, frame.height, frame.bgra
    for p in _patches([(y, flags.translate(_TANS)) for y, flags in _rows(frame, areas, _SIGN, FINE)], 3):
        left, right, top, bottom = (v * FINE for v in p[6:10])
        if p[0] < 7 or max(right - left, bottom - top) > 2 * DISC + 6:
            continue
        x0, x1 = max(0, left), min(W, left + 60)
        pinks = [(x0 + 2 * i, y) for y in range(max(66, top - 12), min(H, bottom + 24), 2)
                 for i, v in enumerate(_bits(data[(y * W + x0) * 4:(y * W + x1) * 4], _SIGN, 2).translate(_PINKS)) if v]
        if not pinks:
            continue
        mx, my = (sorted(at[i] for at in pinks)[len(pinks) // 2] for i in (0, 1))
        icon = [at for at in pinks if math.dist(at, (mx, my)) <= 8]
        if len(icon) < 8 or len(icon) < 0.6 * len(pinks):
            continue
        x, y = (round(sum(at[i] for at in icon) / len(icon)) - ICON[i] for i in (0, 1))
        if math.dist((x, y), (p[1] / p[0] * FINE, p[2] / p[0] * FINE)) > DISC or \
                max(x - left, right - x, y - top, bottom - y) > DISC + 7:
            continue
        white = sum(_bits(data[(row * W + x - 10) * 4:(row * W + x + 11) * 4], _SIGN, 2).translate(_WHITES).count(1)
                    for row in range(max(0, y - 7), min(H, y + 8), 2))
        if white >= 6:
            yield x, y


def blooms(frame, menu_open=False):
    """The blooms in one picture."""
    W, H = frame.width, frame.height
    areas, out = covered(W, H, menu_open), []
    for x, y in _signs(frame, areas):
        k = _tile(y + FLOWER[1], H) / SIZE
        x, y = x + FLOWER[0] * k, y + FLOWER[1] * k
        if any(math.hypot(x - a, y - b) < SIZE for a, b, _c in out):
            continue
        out.append((x, y, _colours(frame, x, y, k * SIZE)))
    return [Bloom(*place(x, y, W, H), colours) for x, y, colours in out if y < H]


def _colours(frame, x, y, tile):
    """The colours of the petals round the middle of a flower: each is one colour from near the middle to its end."""
    W, H, data, found = frame.width, frame.height, frame.bgra, {}
    for i in range(36):
        names = set()
        for far in (0.45, 0.55, 0.65):
            a, b = int(x + far * tile * math.cos(i * math.pi / 18)), int(y + far * tile * math.sin(i * math.pi / 18))
            at = (min(H - 1, max(0, b)) * W + min(W - 1, max(0, a))) * 4
            names.add(_name(*data[at:at + 3][::-1]))
        if len(names) == 1:
            colour = names.pop()
            found[colour] = found.get(colour, 0) + 1
    return frozenset(c for c, n in found.items() if c and n >= 3)


@lru_cache(maxsize=4096)
def _name(red, green, blue):
    """The petals' colour that this is nearest to, in the sun or in the shade, or None."""
    light, plain = max(red, green, blue), max(red, green, blue) - min(red, green, blue)
    if light < 45:
        return "black"
    if plain < 0.1 * light:
        return "white" if light > 205 else "grey"
    best, least = None, 0.2
    for colour, base in COLOURS.items():
        if max(base) - min(base) < 0.1 * max(base):
            continue
        off = math.dist([v / light for v in (red, green, blue)], [v / max(base) for v in base]) + \
            0.3 * max(0.0, light / 255 - max(base) / 255)
        if off < least:
            best, least = colour, off
    return best


def _named(frame, x, y):
    """What most of the points round the middle of a petal are called."""
    W, H, data, found = frame.width, frame.height, frame.bgra, {}
    for dx in range(-6, 7, 3):
        for dy in range(-6, 7, 3):
            at = (min(H - 1, max(0, int(y) + dy)) * W + min(W - 1, max(0, int(x) + dx))) * 4
            colour = _name(*data[at:at + 3][::-1])
            found[colour] = found.get(colour, 0) + 1
    return max(found, key=found.get)


# -- where to be. All places are seen from the sprinkler
SAME = 2.0            # tiles; two glimpses this close together are of one bloom, or of one petal
RING = 7.5            # tiles; what looks like a petal this near to a bloom just seen is one, and else at the second look
LASTS = 2.2           # seconds from the first sight of a petal until it is gone
TOUCH = 0.8           # tiles from a petal's middle where it is surely caught
REACH = 1.5           # tiles; one beyond the edge of the field may be caught from this far off
FAR = 18.0            # tiles; the furthest bloom that is walked to
ROUND_IT = 1.2        # tiles; it walks round a bloom that far from it, as more pollen comes in than on one spot
MISSED, NEAR = 5, (0.0, 8.0)  # so many pictures without a bloom that should show in them, and it has gone
STANDS = 24.0         # seconds; not seen for so long, a bloom is gone in any case
AGAIN_S = 4.0         # so long a place is left alone after a petal was caught there
STILL_S = 45.0        # and so long if it stayed there for more than a petal's time
LONGEST = 100.0       # seconds; then a round of the pattern, whatever still stands there


class _Standing:
    def __init__(self, place, t):
        self.place, self.last, self.times, self.missed, self.votes = place, t, 0, 0, {}

    def is_of(self, wish):
        """2: a petal it asks for is on it; 1: nobody could tell yet; 0: it has others."""
        if not wish or not self.votes:
            return 2 if not wish else 1
        return 2 if any(self.votes.get(c, 0) * 3 >= max(self.votes.values()) for c in wish) else 0


class _Falling:
    def __init__(self, colour, place, t):
        self.colour, self.place, self.began, self.last, self.times = colour, place, t, t, 0
        self.sure = False


class Petals:
    """The blooms and petals of one stay in a field, for a quest that asks for petals of those colours (None: any). It
    takes the place of a course.Course, but goes for nothing else."""

    coconuts = buffs = None

    def __init__(self, colours=None):
        self.wish = frozenset(colours or ())
        self.standing, self.falling, self.done = [], [], []  # done: [place, left alone until]
        self.began = self.rested = None  # when it left the pattern's way; not again before
        self.corner = 0
        self.tiles, self.blooms, self.burst, self.seen, self.caught = 0.0, 0, 0, 0, 0
        self.bag = None

    @property
    def colours(self):
        """What to look for in a picture."""
        return tuple(c for c in COLOURS if not self.wish or c in self.wish)

    @property
    def hurry(self):
        return bool(self.standing or self.falling)

    # -- what is known
    def saw(self, found, here, t):
        """A picture of time t, taken from `here`: [(a Bloom or Petal, its place)]."""
        self.done = [d for d in self.done if t < d[1]]
        shown = []
        for bloom, at in found:
            if not isinstance(bloom, Bloom):
                continue
            one = min(self.standing, default=None, key=lambda b: math.dist(b.place, at))
            if one is None or math.dist(one.place, at) > SAME:
                one = _Standing(at, t)
                self.standing.append(one)
            one.place, one.last, one.missed, one.times = at, t, 0, one.times + 1
            self.blooms += one.times == 2
            for colour in bloom.colours:
                one.votes[colour] = one.votes.get(colour, 0) + 1
            shown.append(one)
        for petal, at in found:
            if isinstance(petal, Bloom) or any(math.dist(at, place) <= SAME for place, _until in self.done):
                continue
            if any(math.dist(at, b.place) < 1.0 for b in shown):  # still on its bloom
                continue
            alike = [f for f in self.falling if f.colour == petal.colour and f.last < t]
            one = min(alike, default=None, key=lambda f: math.dist(f.place, at))
            if one is None or math.dist(one.place, at) > SAME:
                one = _Falling(petal.colour, at, t)
                self.falling.append(one)
            one.place, one.last, one.times = at, t, one.times + 1
            if not one.sure and (one.times > 1 or any(math.dist(at, b.place) <= RING and t - b.last < 4 and b.times > 1
                                                      for b in self.standing)):
                one.sure, self.seen = True, self.seen + 1
        for one in self.standing:
            if one not in shown and NEAR[0] <= math.dist(one.place, here) < NEAR[1]:
                one.missed += 1
        gone = [b for b in self.standing if b.missed >= MISSED or t - b.last > STANDS]
        self.burst += sum(b.times > 1 and b.missed >= MISSED for b in gone)
        self.standing = [b for b in self.standing if b not in gone]
        for one in [f for f in self.falling if t - f.began > LASTS]:
            self._over(one, t, STILL_S)  # something else that lies there, like the sprinkler, which is cyan and yellow
        self.falling = [f for f in self.falling if t - f.last < 0.8]

    def _over(self, one, now, wait=AGAIN_S):
        self.falling = [f for f in self.falling if f is not one]
        self.done.append([one.place, now + wait])

    def moved(self, by):
        """The count of steps was put right by so much."""
        for one in (*self.standing, *self.falling):
            one.place = one.place[0] + by[0], one.place[1] + by[1]
        for one in self.done:
            one[0] = one[0][0] + by[0], one[0][1] + by[1]

    def first(self, kinds):
        """As course.Course: petals come before any token."""

    def stood(self, tiles):
        """As course.Course: there is no purse for petals."""

    def walked(self, tiles, here, now, detour):
        self.tiles += tiles * detour
        for one in [f for f in self.falling if f.sure and math.dist(f.place, here) <= TOUCH]:
            self.caught += 1
            self._over(one, now)

    # -- where to go
    def goal(self, now, here, speed, stand):
        """The place to walk to now from `here`, at so many tiles a second, or None: on with the pattern. stand(place,
        reach): where the character may be that is so near to a place, or None."""
        petal = self._petal(now, here, speed, stand)
        if petal:
            return petal
        if self.rested is not None and now < self.rested:
            return None
        if self.began is not None and now - self.began > LONGEST:
            self.rested = now + 10
            return None
        best, most = None, 0.0
        for one in self.standing:
            spot = one.times > 1 and stand(one.place, REACH + 1)
            if not spot:
                continue
            tiles = way(here, spot)
            worth = (0.4, 0.8, 1.0)[one.is_of(self.wish)] * (1.0 - tiles / (2 * FAR)) if tiles <= FAR else 0
            if worth > most:
                best, most = one, worth
        if best is None:
            return None
        for _ in range(4):
            a = math.pi / 4 + self.corner * math.pi / 2
            to = stand((best.place[0] + ROUND_IT * math.cos(a), best.place[1] + ROUND_IT * math.sin(a)), REACH)
            if to and math.dist(here, to) > 0.4:
                return to
            self.corner = (self.corner + 1) % 4
        return stand(best.place, REACH + 1)

    def _petal(self, now, here, speed, stand):
        spots = [(f, stand(f.place, REACH)) for f in self.falling if f.sure]
        spots = [(f, at) for f, at in spots if at]

        def most(at, when, left):
            """(how many can still be caught one after the other, less the tiles that takes, the way to the first)."""
            best = 0, 0.0, None
            for i, (one, spot) in enumerate(left):
                tiles = way(at, spot)
                there = when + max(0.0, tiles - TOUCH) / speed
                if there > one.began + LASTS:
                    continue
                more, rest, _spot = most(spot, there, left[:i] + left[i + 1:])
                best = max(best, (more + 1, rest - tiles, spot), key=lambda b: b[:2])
            return best
        return most(here, now, sorted(spots, key=lambda s: math.dist(s[1], here))[:5])[2]

    def report(self):
        """For the log."""
        return {"blooms": self.blooms, "burst": self.burst, "seen": self.seen, "caught": self.caught,
                "of": ", ".join(sorted(self.wish)) or "any colour", "tiles": round(self.tiles)}
