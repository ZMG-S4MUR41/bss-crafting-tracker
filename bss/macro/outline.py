"""Where in its field the character stands: what the pictures show round it, laid over a map of the field.

A field is told from what is round it by its ground, a green with more blue in it than the lawns have, and by the
flowers on it. Which flower grows where is new on every server, but the field's edges and the lawns, walls and fields
beside it always stand the same. So bss/data/field_maps.json says of every half tile in and round a field how likely it
is field or lawn. It was worked out from 380 pictures of 94 places (December 2026), and so was how often each of these
shows as what: the further off, the less clearly. (Coconut came last, with only nine pictures.) Where one field lies
beside another (Pine Tree, Pumpkin and Cactus), its map goes on with the other one's.

A picture is read in squares of a tile round the character (the camera's place is known, see camera.py), and the
character stands where the squares and the map agree best. One edge hidden by a tree or by bees doesn't matter: every
square counts. On a full server bees, players and see-through domes hide most of the ground. That looked like the walls
and trees far outside a field (2026-12-24, Pine Tree: taken to be 20 tiles from where it was). So pictures that don't
tell are read once more as ones with a part of the ground hidden (crowded), where a square that shows neither field nor
lawn says little.

A wall behind the camera pushes it closer. How close tell the flowers, which stand a tile apart
everywhere (distance): a picture without that beat shows no field, or not enough of it to go by.

Places are (x, y) in tiles, x right and y ahead on the field's arrival view, whichever way the camera looks.
"""

import base64
import json
import math
import struct
import zlib
from functools import lru_cache
from itertools import chain
from operator import itemgetter, mul
from pathlib import Path

from bss.macro.camera import BACK, TILT, view
from bss.macro.covered import pins_end

MAPS = Path(__file__).resolve().parent.parent / "data" / "field_maps.json"
GROUND, GRASS, OTHER, RED, BLUE, WHITE = range(6)  # what a pixel shows: a field's ground, a lawn's, ..., a flower
FIELD, LAWN, END, UNSEEN = range(4)  # what a square shows. END: something else, and no field further off behind it

CLOSEST, FURTHER = 0.26, 1.06  # the camera's distance, 1 being all the way out, that is looked for
ALL_OUT = 0.975   # what is taken for all the way out
BEAT, BEATS = 0.015, 1.5  # how strong the flowers' beat must be, and how much stronger than at any other distance
POINTS = 4        # looked at along each side of a square
HEIGHT = 1009
# What lies over the ground, in pixels of 1920x1009: the hotbar, the messages, the menu buttons, the honey bar, two or
# three pinned quests and the event's clock
COVERED = ((685, 860, 1355, 1009), (1555, 785, 1920, 1009), (0, 0, 330, 120), (1500, 0, 1920, 40), (0, 175, 260, 380),
           (1800, 388, 1920, 480))
CROWDS = 0.0, 0.3, 0.7  # the share of the squares that bees, players and domes hide, as it is tried
COLUMNS = 192     # the picture's width is cut into so many to tell what is behind what

HALF = 32         # tiles from the middle of a map to its edges
SIDE = 4 * HALF + 1  # half tiles along a side of it
UNKNOWN = 33      # a map's code for a spot nobody has seen
ZERO, STEP = 15, 0.15  # how well a square fits a spot: ZERO is no better than chance, each more or less is worth STEP
AWAY = 25         # tiles from the field's middle that the character is looked for
REACH = 40        # tiles to either side of the character whose squares are read
PAD = REACH + AWAY - HALF  # unknown spots put on either side of a map's row


def kind(r, g, b):
    """What a pixel shows. Only ratios count, as at night everything is at half its brightness."""
    high, low = max(r, g, b), min(r, g, b)
    if high < 14:
        return OTHER
    if g >= 1.15 * r and g >= 1.15 * b:
        if r - b >= 0.12 * g and b <= 0.38 * g and r <= 0.66 * g:
            return GRASS
        if b >= r - 0.03 * g and r <= 0.53 * g and b <= 0.66 * g:
            return GROUND
        if g < 60 and b > 0.66 * g and r <= 0.75 * g and b >= r + 0.1 * g:
            return GROUND  # at dusk everything goes blue
        return OTHER
    if high < 30:
        return OTHER
    if r > 1.6 * g and r > 1.5 * b:
        return RED
    if b > 1.45 * g and b > 1.45 * r:
        return BLUE
    if low >= 0.72 * high or g == high and low >= 0.55 * high:
        return WHITE  # or, far off, white and green in one
    return OTHER


@lru_cache(1)
def _kinds():
    """The kind of every colour, 64 steps each of red, green and blue."""
    steps = range(2, 256, 4)
    return bytes(kind(r, g, b) for r in steps for g in steps for b in steps)


def _read(frame, pixels):
    """The kinds of these pixels of a picture."""
    table = _kinds()
    return bytes([table[(v >> 6 & 0x3F000) | (v >> 4 & 0xFC0) | (v >> 2 & 0x3F)]
                  for v in pixels(memoryview(frame.bgra).cast("I"))])


def _square(ground, grass, other):
    """What a square shows, by how many of its 16 points are each."""
    flowers = 16 - ground - grass - other
    if flowers >= 2 and ground >= 3 and grass <= 1 and flowers + ground >= 11:
        return FIELD
    return LAWN if grass >= 12 and not flowers else END


_SQUARES = bytes(_square(a, b, c) if a + b + c <= 16 else END for a in range(17) for b in range(17) for c in range(17))


def _covered(width, height):
    unit, mid = height / HEIGHT, width / 2
    return [((a - 960) * unit + mid, b * unit, (c - 960) * unit + mid, (d if (a, b) != (0, 175) else pins_end()) * unit) for a, b, c, d in COVERED]


# -- how close the camera is

# Where the beat is looked for, in tiles as if the camera were all the way out: from it, and to either side
AWAY_FROM, BESIDE = [7 + 0.2 * k for k in range(121)], [0.2 * k - 16 for k in range(161)]
_FLOWERS = bytes((0, 0, 0, 1, 1, 1, *[0] * 250))
_BARE = bytes((1, *[0] * 255))


@lru_cache(2)
def _beat_spots(width, height):
    """(pixels, seen): the picture's pixels at AWAY_FROM and BESIDE, and a number that has a byte of ones for each that
    shows ground."""
    v, mid, covered = view(tilt=TILT), width / 2, _covered(width, height)
    pixels, seen = [], bytearray()
    for far in AWAY_FROM:
        py = (v.horizon + v.drop / far) * height
        for x in BESIDE:
            px = mid + v.scale * height * x / far
            there = 0 <= px < width and py < height and not any(a < px < c and b < py < d for a, b, c, d in covered)
            pixels.append(int(py) * width + int(px) if there else 0)
            seen.append(255 * there)
    return itemgetter(*pixels), int.from_bytes(seen, "little")


@lru_cache(1)
def _waves():
    """[(distance, waves across, waves along)]: one a tile, for the tiles as they are with the camera that close."""
    drops = [view(tilt=TILT, back=BACK * r).drop for r in (CLOSEST, FURTHER, 1.0, 0.0)]
    low, high, zero = drops[0] / drops[2], drops[1] / drops[2], drops[3] / drops[2]
    out, n = [], round((high - low) / 0.004)
    for k in range(n + 1):
        size = low + (high - low) * k / n  # all distances shrink alike when the camera comes closer
        waves = ([[f(2 * math.pi * size * t) for t in line] for f in (math.cos, math.sin)]
                 for line in (BESIDE, AWAY_FROM))
        out.append(((size - zero) / (1 - zero), *waves))
    return out


def beats(frame):
    """(the camera's distance by the flowers' beat, how strong that is, how strong at best at any other distance)."""
    pixels, seen = _beat_spots(frame.width, frame.height)
    shown = _read(frame, pixels)
    wide, n = len(BESIDE), len(shown)
    flowers, bare = ((int.from_bytes(shown.translate(t), "little") & seen).to_bytes(n, "little")
                     for t in (_FLOWERS, _BARE))
    all_flowers, known = flowers.count(1), flowers.count(1) + bare.count(1)
    if known < 0.1 * n:
        return None, 0.0, 0.0
    share = all_flowers / known

    def more(cut):  # flowers there than on average
        f = flowers[cut].count(1)
        return f - share * (f + bare[cut].count(1))
    across = [more(slice(k, n, wide)) for k in range(wide)]
    along = [more(slice(k, k + wide)) for k in range(0, n, wide)]
    strong = []
    for r, waves_across, waves_along in _waves():
        a, b = (math.hypot(*(sum(map(mul, line, w)) for w in waves))
                for line, waves in ((across, waves_across), (along, waves_along)))
        strong.append((math.sqrt(a * b) / known, r))  # there must be a beat both ways
    best, r = max(strong)
    return r, best, max((s for s, q in strong if not 0.92 < q / r < 1.08), default=0.0)


def distance(frame):
    """How far the camera is from the character, 1 being all the way out, or None when no field is seen that tells."""
    r, best, other = beats(frame)
    if best < BEAT or best < BEATS * other:
        return None
    return 1.0 if r >= ALL_OUT else r


# -- the maps

@lru_cache(1)
def _data():
    return json.loads(MAPS.read_text(encoding="utf-8"))


def _chances(code):
    """How likely a map's spot is field, lawn and something else. code: 8 * f + l, f fifteenths of being field and l
    sevenths of the rest of being lawn."""
    field = 0.02 + 0.94 * (code >> 3) / 15
    lawn = 0.02 + (0.96 - field) * (code & 7) / 7
    return field, lawn, 1 - field - lawn


@lru_cache(len(CROWDS))
def _levels(crowd):
    """(levels, chance), each [distance][what a square shows]. levels: how well that fits each code of a map, as a table
    to translate it with. chance: the logarithm of how likely it is over a spot nobody has seen. The distances are those
    between two numbers of "far", in tiles from the camera. crowd: the share of the squares that is hidden."""
    shows = _data()["shows"]  # shows[what is there][distance][what it shows]: how often
    out, unknown = [], []
    for far in range(len(shows[0])):
        out.append([])
        unknown.append([])
        for what in (FIELD, LAWN, END):
            chances = [sum(p * there[far][what] for p, there in zip(_chances(code), shows)) for code in range(128)]
            chances = [(1 - crowd) * c + crowd * (what == END) for c in chances]
            levels = (ZERO + round(math.log(c / chances[UNKNOWN]) / STEP) for c in chances)
            out[-1].append(bytes([min(2 * ZERO - 2, max(0, v)) for v in levels]) + bytes(128))
            unknown[-1].append(math.log(chances[UNKNOWN]))
    return out, unknown


def _number(values):
    """Small values as one number, 16 bits each, the first one lowest."""
    spread = bytearray(2 * len(values))
    spread[::2] = values
    return int.from_bytes(spread, "little")


class FieldMap:
    """What is where in and round a field.

    codes: one for each of SIDE * SIDE spots (see _chances), from left to right, each column from near to far, the
    field's middle in the middle. size: how many tiles the field is wide and long. mix: the shares of red, blue and
    white flowers it has on average."""

    def __init__(self, codes, size, mix):
        self.codes, self.size, self.mix = codes, size, mix
        self._rows = {}

    def row(self, way, j, far, crowd):
        """A row across the map as a camera turned `way` presses to the right sees it, j half tiles from its near end:
        three numbers to multiply those of Seen.rows with. far: which of the distances it is seen from. crowd: as
        _levels has it."""
        key = way, j, far, crowd
        if key not in self._rows:
            p, k = self.codes, SIDE - 1 - j
            line = bytes([UNKNOWN]) * SIDE if not 0 <= j < SIDE else p[j::SIDE] if way == 0 else \
                p[k::SIDE][::-1] if way == 4 else p[j * SIDE:j * SIDE + SIDE][::-1] if way == 2 else \
                p[k * SIDE:k * SIDE + SIDE]
            line = bytes([UNKNOWN]) * PAD + line[::2] + bytes([UNKNOWN]) * PAD
            self._rows[key] = [_number(line.translate(levels)) for levels in _levels(crowd)[0][far]]
        return self._rows[key]


def field_size(name):
    """How many flowers, and so tiles, a field is wide and long on its arrival view."""
    return tuple(_data()["fields"][name]["size"])


def field_mix(name):
    """The shares of red, blue and white flowers a field has on average, or None for one without a map (Ant Field)."""
    field = _data()["fields"].get(name)
    return field and tuple(field["mix"])


@lru_cache(4)
def field_map(name):
    """The map of a field."""
    d = _data()["fields"][name]
    return FieldMap(zlib.decompress(base64.b64decode(d["map"])), field_size(name), tuple(d["mix"]))


# -- lanes: long, narrow fields between walls

# Along such a field one place looks like the next, and what is far off is a blur of green and white. But its end shows:
# ground right across the lane, and right behind it none. (2026-12-29, recordings of 2026-12-27: the map alone had Blue
# Flower's middle 13 to 16 tiles too far ahead in 12 of 12 visits, going by a lawn beside it that a wall hides.)
LANES = "Bamboo", "Blue Flower"
ASIDE, FURTHEST = 6, 44  # tiles to either side and ahead of the character that are looked at
BARE, PATCH = 9, 5  # so many of a spot's PATCH * PATCH points show ground, where it is field
ACROSS = 5         # so many of the 2 * ASIDE + 1 lines have to end at the same distance


@lru_cache(len(LANES))
def lane_map(name):
    """The map of a lane: nothing but its field, as the walls beside it look different from every place."""
    size, mix = field_size(name), tuple(_data()["fields"][name]["mix"])
    line = [k / 2 - HALF for k in range(SIDE)]
    return FieldMap(bytes(14 << 3 if abs(x) < size[0] / 2 and abs(y) < size[1] / 2 else 0 for x in line for y in line),
                    size, mix)


def _soil(b, g, r):
    """The ground of a field, near or far off, by day or at night."""
    return g >= 14 and 0.36 * g <= r <= 0.9 * g and 0.95 * r <= b and 0.45 * g <= b <= 0.86 * g


def end_ahead(frame, closer=1.0):
    """How many tiles ahead of the character the lane it looks along ends, or None when that doesn't show."""
    v, m = view(tilt=TILT, back=BACK * closer), memoryview(frame.bgra)
    width, height = frame.width, frame.height
    lines = []  # for each line ahead: whether it is field, every half tile from 2 tiles on
    for x in range(-ASIDE, ASIDE + 1):
        line = []
        for k in range(4, 2 * FURTHEST + 1):
            n = 0
            for p in range(PATCH):
                away = (k + (2 * p + 1) / PATCH - 1) / 2 + v.here
                y = int((v.horizon + v.drop / away) * height)
                if y > 0.83 * height:  # the hotbar
                    break
                for q in range(PATCH):
                    px = int(width / 2 + v.scale * height * (x + (q + 0.5) / PATCH - 0.5) / away)
                    if 0 <= px < width:
                        at = 4 * (y * width + px)
                        n += _soil(*m[at:at + 3])
            line.append(n >= BARE)
        lines.append(line)
    best = 0, None
    for k in range(4, len(lines[0]) - 4):
        ends = sum(sum(line[k - 3:k + 1]) >= 3 and not any(line[k + 1:k + 4]) for line in lines)
        goes_on = sum(sum(line[k + 1:k + 4]) >= 2 for line in lines)
        best = max(best, (ends - goes_on, k), key=lambda b: b[0])
    return best[1] / 2 + 2.25 if best[0] >= ACROSS else None


# -- what a picture shows

@lru_cache(8)
def _grid(width, height, closer):
    """How to read a picture: (pixels, rows). pixels: 16 for each square wholly in the picture; rows, from far to near:
    (tiles ahead, which distance that is, [(tiles right, the columns of the picture it covers, the one of its middle)]),
    both columns as bits."""
    v = view(tilt=TILT, back=BACK * closer)
    unit, mid, covered = height / HEIGHT, width / 2, _covered(width, height)
    edges = _data()["far"]
    pixels, rows = [], []
    inner = [(p + 0.5) / POINTS - 0.5 for p in range(POINTS)]
    for ahead in range(math.floor(edges[-1] - v.here), math.ceil(edges[0] - v.here) - 1, -1):
        away = ahead + v.here
        squares = []
        for right in range(REACH, -REACH - 1, -1):
            spots = []
            for q in inner:
                y = ahead + q
                py = (v.horizon + v.drop / (y + v.here)) * height
                if not 0 <= py < height - 5 * unit:
                    break
                for p in inner:
                    x = right + p
                    px = mid + v.scale * height * x / (y + v.here)
                    if not 0 <= px < width or abs(x) < 1.2 * closer + 0.2 and -1 < y < 10 \
                            or any(a < px < c and b < py < d for a, b, c, d in covered):
                        break
                    spots.append(int(py) * width + int(px))
                else:
                    continue
                break
            if len(spots) == POINTS * POINTS:
                pixels += spots
                left, at, end = (min(COLUMNS, max(0, int((mid + v.scale * height * (right + e) / away) * COLUMNS / width)))
                                 for e in (-0.5, 0, 0.5))
                squares.append((right, (1 << end + 1) - (1 << left), 1 << at))
        if squares:
            rows.append((ahead, max(k for k, edge in enumerate(edges[:-1]) if away >= edge), squares))
    return itemgetter(*pixels), rows


class Seen:
    """What a picture shows of the ground round the character, for one distance of the camera.

    rows: [(tiles ahead, which distance that is, numbers)] with three numbers for its squares that show field, lawn and
    the END, to multiply those of a map's row with: 16 bits a square, the one furthest right first.
    count: how many squares that are. flowers: [(tiles right, tiles ahead, (red, blue, white) points)] of the field's
    squares near enough to tell their colours."""

    COLOURS_TO = 14  # tiles ahead of the character

    def __init__(self, frame, closer=1.0):
        pixels, rows = _grid(frame.width, frame.height, closer)
        points = _read(frame, pixels)
        self.rows, self.flowers, self.count = [], [], 0
        n = behind = 0  # behind: the columns of the picture in which field shows further off
        for ahead, far, squares in rows:
            numbers, here = [0, 0, 0], 0
            for right, columns, middle in squares:
                s = points[n:n + 16]
                n += 16
                what = _SQUARES[(s.count(GROUND) * 17 + s.count(GRASS)) * 17 + s.count(OTHER)]
                if what == FIELD:
                    here |= columns
                    if ahead <= self.COLOURS_TO:
                        self.flowers.append((right, ahead, (s.count(RED), s.count(BLUE), s.count(WHITE))))
                elif what == END and behind & middle:
                    continue  # a bee, a player or a leaf in front of the field: it says nothing of the ground there
                numbers[what] |= 1 << 16 * (REACH - right)
                self.count += 1
            behind |= here
            self.rows.append((ahead, far, numbers))


_LINE = range(-AWAY, AWAY + 1)
PLACES = [(x, y) for x in _LINE for y in _LINE]  # where the character may stand, from the field's middle


def crowded(seen, field_map, way):
    """fits, with that one of CROWDS hidden that explains the picture best."""
    def likely(crowd, points):
        chance = _levels(crowd)[1]
        return max(points) + sum(n.bit_count() * c for _ahead, far, row in seen.rows for n, c in zip(row, chance[far]))
    tried = [(crowd, fits(seen, field_map, way, crowd)) for crowd in CROWDS]
    return max(tried, key=lambda t: likely(*t))[1]


def fits(seen, field_map, way, crowd=0.0):
    """How well what is seen fits with the character standing at each of PLACES: a list of points, 0 being no better than
    chance. crowd: the share of the squares that is hidden."""
    first = 2 * (REACH + HALF + PAD - AWAY)  # byte of the product with the leftmost place
    cut, most = struct.Struct(f"<{first}x{len(_LINE)}H"), 2 * (2 * REACH + 1 + 2 * PAD + 2 * HALF + 1)
    out = []
    for at in _LINE:
        total = 0
        for ahead, far, (field, lawn, end) in seen.rows:
            a, b, c = field_map.row(way, 2 * (ahead + at + HALF), far, crowd)
            total += field * a + lawn * b + end * c
        out.append(cut.unpack_from(total.to_bytes(most, "little")))
    if way in (0, 4):
        flat = list(chain.from_iterable(zip(*out)))
        flat = flat[::-1] if way == 4 else flat
    else:
        flat = list(chain.from_iterable(row[::-1] for row in out) if way == 2 else chain.from_iterable(out[::-1]))
    return [STEP * (v - ZERO * seen.count) for v in flat]
