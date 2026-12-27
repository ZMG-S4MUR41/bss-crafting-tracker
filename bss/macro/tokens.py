"""Find your tokens on the field in one picture taken from straight above (camera.OVERHEAD).

A token is a round slab, a little over a tile across, that hangs and turns above the flowers. The game shows only your
own. Its colours are flat: the rim facing the light is bright, the face is the same colour in shade, with a picture on
it. One colour alone says little (goo, balloons, planters and petals have them all), but both side by side in one oval
of the right size are hardly ever anything else. So a token is only told when both show; the ones half behind a bee or a
balloon are left out. They turn all the time and bees move on, so another look may find them.

KINDS are the ones that could be told apart in pictures of 2026-12-23 to 27. Of the others (treats, strawberries,
haste, melody, a gold star on a dark slab, an orange paw on a black one ...) there were too few, or something else looks just like them.

Token Link has no colour to go by, only a plain grey that walls, snow and white flowers have as well, so it is found by
its shape: a flat grey oval with short black rays on it. Pollen and Honey Marks look much like it, but have gold on them.
"""

import math
import re
from itertools import zip_longest
from typing import NamedTuple

from bss.macro.camera import OVERHEAD, view
from bss.macro.covered import pins_end

KINDS = {"honey": "honey", "frog": "Summon Frog", "blue_bomb": "Blue Bomb", "red_bomb": "Red Bomb",
         "blue_boost": "Blue Boost", "red_boost": "Red Boost", "link": "Token Link", "focus": "Focus",
         "blueberry": "blueberry", "balloon": "Inflate Balloons"}
# Finer kinds -> the sort they belong to, for whoever only asks for that (a quest, course.py's fixed values)
GROUP = {"frog": "blue", "blue_bomb": "blue", "blue_boost": "blue", "blue_pulse": "blue", "red_bomb": "red",
         "red_boost": "red", "focus": "white", "melody": "white", "haste": "white", "baby_love": "white",
         "honey_mark": "white", "pollen_mark": "white"}
SURE = 0.5  # what find() is at least this sure of can be walked to

# A token's middle hangs so many tiles above the flowers and is so many tiles across
ABOVE, ACROSS = 0.9, 1.1
VIEW = view(ABOVE, OVERHEAD)
STEP, FINE = 4, 3     # every so many pixels when looking for a token, and when looking at one
SEED = 8              # points of its colour that make it worth a closer look
MOST = 100            # closer looks at one picture, biggest first
# Length and breadth of its oval, in tokens. From the edge it looks longer than it is; a doubled token hangs up high and
# is bigger still, and where it shows isn't where it is
LONG, BROAD = (0.8, 1.5), 1.15
LINK_LONG, LEAST = (0.7, 1.4), 0.25  # Token Link's; seen more from the edge its rays run together
FULL, ROUND = 0.5, 0.40  # share of its colours in the oval, and just outside it
NEVER = 0.015         # share of what isn't in a token, nor right beside it
APART = 0.15, 0.35    # how far the bright side's middle is from the face's, in halves of the oval: too little, enough


class Token(NamedTuple):
    """x tiles to the right of the character, y tiles ahead of it (up in the picture)."""
    kind: str
    x: float
    y: float
    sure: float


class _Look(NamedTuple):
    """How one sort of token looks. Colours are ranges ((red from, to), (green ...), (blue ...))."""
    kind: str
    seeds: tuple   # colours it is looked for by
    bright: tuple  # its side in the light
    face: tuple    # its face in shade
    drawn: tuple   # what is drawn on the face
    least: tuple   # the smallest share of the oval for each of the three
    never: tuple = ()  # what isn't in or round it: numbers, signs and marks of the same gold have black round it


_GOLD, _DARK_GOLD = ((160, 255), (130, 225), (0, 99)), ((92, 169), (72, 135), (0, 41))
_BADGE = (184, 215), (200, 231), (56, 88)  # the ring of the round badges that pop up over the character
_BERRY = ((6, 26), (20, 58), (34, 80)), ((22, 42), (46, 84), (62, 104))
_PALE, _DARK_PALE = ((125, 195), (190, 255), (110, 184)), ((62, 91), (104, 133), (70, 99))
_BLACK = (0, 24), (0, 26), (0, 30)
_BLUE_FLOWER, _RED_FLOWER = ((38, 73), (66, 111), (92, 145)), ((92, 151), (32, 67), (32, 63))
_GREEN, _LIGHT_GREEN = ((3, 48), (88, 255), (0, 9)), ((21, 48), (180, 255), (0, 24))  # bamboo has more blue in it
_NAVY, _DEEP, _OLIVE = ((0, 32), (14, 100), (62, 200)), ((0, 26), (16, 92), (92, 180)), ((74, 178), (74, 178), (0, 66))
_NOT_BALLOON = (((60, 150), (188, 245), (212, 255)),  # the party hat of a blue bee with yellow stripes
                ((125, 178), (80, 108), (0, 60)), _BADGE, ((184, 215), (200, 231), (40, 88)))  # honey's shade; badges
LOOKS = (
    _Look("honey", (_GOLD, _DARK_GOLD), (_GOLD,), (_DARK_GOLD,), (), (0.06, 0.07, 0),
          (((0, 47), (0, 47), (0, 47)), _BADGE, ((225, 255), (225, 255), (0, 60)))),  # the last: sunflowers
    # At night nothing shines on it: all of it is one dark gold, and only the drop stands out
    _Look("honey", (_DARK_GOLD,), (), (((102, 117), (82, 97), (0, 16)),), (((118, 215), (62, 160), (0, 90)),
          ((70, 101), (45, 81), (0, 20))), (0, 0.3, 0.12), (((160, 255), (161, 225), (0, 99)),)),
    _Look("blueberry", (((6, 41), (20, 83), (32, 103)),), (((100, 174), (225, 255), (215, 255)),
          ((55, 83), (128, 163), (126, 161))), _BERRY, (), (0.1, 0.22, 0)),
    _Look("frog", (((34, 65), (96, 149), (76, 121)),), (((62, 151), (165, 255), (132, 217)),),
          (((34, 65), (96, 149), (76, 121)),), (((20, 42), (50, 95), (30, 75)),), (0.14, 0.18, 0.1)),
    # Blue Bomb: a black slab with a blue star on it, by day and at night. The last four keep out numbers, goo and bees
    _Look("blue_bomb", (_BLACK,), (), (_BLACK,),
          (((40, 76), (72, 140), (148, 236)), ((22, 60), (48, 100), (95, 165))), (0, 0.42, 0.08),
          (((120, 255), (0, 90), (0, 60)), ((0, 90), (130, 255), (0, 110)), ((200, 255), (150, 200), (0, 70)),
           ((225, 255), (225, 255), (225, 255)))),
    # The same with a red star. Another black slab has orange blotches, which are never as red
    _Look("red_bomb", (_BLACK,), (), (_BLACK,), (((82, 200), (14, 66), (0, 46)),), (0, 0.3, 0.08)),
    # Focus: a black slab with a green eye and a green rim, by day and at night. Petals of that green have nothing black
    _Look("focus", (_GREEN,), (), (((0, 17), (0, 19), (0, 17)),), (_GREEN, _LIGHT_GREEN),
          (0, 0.1, 0.2), (((225, 255),) * 3,)),
    # Inflate Balloons: a yellow slab with a blue balloon on it, darker than a flower's blue by day
    _Look("balloon", (_DEEP,), (((179, 255), (179, 255), (0, 125)),), (_OLIVE,), (_NAVY,), (0.05, 0.12, 0.08),
          _NOT_BALLOON),
    # and at night, when nothing shines on it
    _Look("balloon", (_DEEP,), (), (((74, 205), (74, 205), (0, 82)),), (_NAVY,), (0, 0.3, 0.1), _NOT_BALLOON),
    # The same slab with another flower
    _Look("blue_boost", (_BLUE_FLOWER,), (_PALE,), (_DARK_PALE,), (_BLUE_FLOWER,), (0.1, 0.07, 0.1)),
    _Look("red_boost", (_RED_FLOWER,), (_PALE,), (_DARK_PALE,), (_RED_FLOWER,), (0.1, 0.07, 0.1)),
)

# Token Link is a slab of plain grey with six black rays on it, three to a side. Plain means that red, green and blue are
# the same, so all three lie in one of these; how light it is depends on the sun. In 1271 pictures of 2026-12-27 all 27
# it was sure of were real, very roughly two thirds of those to be seen; most numbers were chosen on 718 of them
_GREYS = tuple((v, v + 19) for v in range(108, 204, 12))
WIDER = 5            # every so many pixels when looking for them
PLAIN, FLAT = 13, 5  # so far apart are its red, green and blue at most, and its face from one grey all over
TURN = 72            # places looked at on each ring round its middle
RINGS = 0.15, 0.3, 0.45, 0.55, 0.65, 0.75, 0.85  # in halves of the oval; the first two are inside the rays
THIN = 7             # places in a row that a ray is broad at most; a note and numbers have broader pieces
CLEAR, BLACK = 0.8, 0.5  # so much of the rings is grey or black, and so black are the rays, at the least


def _tables(colours):
    """For red, green and blue a table from the value to the colours it fits, one bit each."""
    return [bytes(sum(1 << i for i, c in enumerate(colours) if c[part][0] <= v <= c[part][1]) for v in range(256))
            for part in range(3)]


_SEEDS = {colour: [look for look in LOOKS if colour in look.seeds] for look in LOOKS for colour in look.seeds}
# A point's colours are bits of one byte: the picture is gone through once for every eight colours
_SEED_TABLES = [_tables(list(_SEEDS)[i:i + 8]) for i in range(0, len(_SEEDS), 8)]
_BIT = [bytes(v >> i & 1 for v in range(256)) for i in range(8)]
_ANY = bytes(0 < v < 4 for v in range(256))
_GREY_TABLES, _GREY = _tables([(grey,) * 3 for grey in _GREYS]), bytes(v > 0 for v in range(256))
_ROUND = [[(far * math.cos(2 * math.pi * i / TURN), far * math.sin(2 * math.pi * i / TURN)) for i in range(TURN)]
          for far in RINGS]
_RUN = re.compile(rb"\x01+")


def _close_tables(look):
    """The tables for all colours of a look, and one from their bits to 1 (bright), 2 (face), 3 (drawn) or 4 (never)."""
    parts = [1] * len(look.bright) + [2] * len(look.face) + [3] * len(look.drawn) + [4] * len(look.never)
    return (_tables(look.bright + look.face + look.drawn + look.never),
            bytes(next((part for i, part in enumerate(parts) if v >> i & 1), 0) for v in range(256)))


_CLOSE = {look: _close_tables(look) for look in LOOKS}


def covered(width, height, menu_open=False):
    """The places (left, top, right, bottom) where the game's own buttons, bars and messages show, not the field."""
    out = [(0, 0, width, 66), (0, 66, 950, 100), (0, 100, 330, 170), (width - 100, 90, width - 50, 150),
           (width // 2 - 270, height - 147, width // 2 + 400, height), (width - 360, height - 370, width, height),
           (0, height - 149, 690, height), (width - 185, 388, width, 572),  # the last: a weekend's blessing
           (0, 170, 262, pins_end(440))]  # quests that are pinned
    return out + [(0, 160, 330, height - 109)] if menu_open else out


def _feed(width):
    """Where the game's messages run by, over the field: their letters are black with blue icons between them."""
    return width - 490, 100, width - 230, 360


def _bits(row, tables, step):
    """For each step-th pixel of a row the colours it has."""
    red, green, blue = tables
    hit = (int.from_bytes(row[2::4 * step].translate(red), "big")
           & int.from_bytes(row[1::4 * step].translate(green), "big")
           & int.from_bytes(row[0::4 * step].translate(blue), "big"))
    return hit.to_bytes((len(row) // 4 + step - 1) // step, "big") if hit else b""


def _patches(rows, gap=0):
    """Patches in rows of (y, flags), each with the points, then the sums of x, y, xx, yy, xy, then left, right, top,
    bottom. gap: runs of a row this far apart still touch."""
    runs, parent = [], []
    before, at = [], None  # the runs of the row above: (left, right, number)
    for y, flags in rows:
        if at != y - 1:
            before = []
        at, now, i = y, [], 0
        for found in _RUN.finditer(flags):
            a, b = found.span()
            mine = me = len(parent)
            parent.append(me)
            runs.append((y, a, b))
            while i < len(before) and before[i][1] + gap < a:
                i += 1
            j = i
            while j < len(before) and before[j][0] <= b + gap:
                other = before[j][2]
                while parent[other] != other:
                    other = parent[other]
                if other != mine:  # the older one stays, so a run's parent always comes before it
                    old, new = (other, mine) if other < mine else (mine, other)
                    parent[new] = mine = old
                j += 1
            now.append((a, b, me))
        before = now
    out = {}
    for me, (y, a, b) in enumerate(runs):
        top = parent[me] = parent[parent[me]]
        n = b - a
        some, squares = n * (a + b - 1) / 2, (b * (b - 1) * (2 * b - 1) - a * (a - 1) * (2 * a - 1)) / 6
        p = out.get(top)
        if p is None:
            out[top] = [n, some, n * y, squares, n * y * y, some * y, a, b, y, y + 1]
            continue
        p[0] += n
        p[1] += some
        p[2] += n * y
        p[3] += squares
        p[4] += n * y * y
        p[5] += some * y
        if a < p[6]:
            p[6] = a
        if b > p[7]:
            p[7] = b
        p[9] = y + 1
    return list(out.values())


def _oval(p):
    """(middle x, middle y, half length, half breadth, cosine, sine of its direction) of the oval a patch fills."""
    n, x, y, xx, yy, xy = p[:6]
    x, y = x / n, y / n
    a, b, c = xx / n - x * x + 1 / 12, yy / n - y * y + 1 / 12, xy / n - x * y
    half = math.hypot((a - b) / 2, c)
    turn = math.atan2(2 * c, a - b) / 2
    return (x, y, 2 * math.sqrt((a + b) / 2 + half), 2 * math.sqrt(max((a + b) / 2 - half, 0.05)),
            math.cos(turn), math.sin(turn))


def _chord(long, broad, cos, sin, down):
    """Where a row that many points below its middle enters and leaves an oval, or None."""
    a = (cos / long) ** 2 + (sin / broad) ** 2
    b = down * cos * sin * (1 / long ** 2 - 1 / broad ** 2)
    c = down * down * ((sin / long) ** 2 + (cos / broad) ** 2) - 1
    under = b * b - a * c
    if under <= 0:
        return None
    root = math.sqrt(under)
    return (-b - root) / a, (-b + root) / a


def _size(y, height):
    """How many pixels across a token shows with its middle in that row, or 0 above the horizon."""
    below = y / height - VIEW.horizon
    return ACROSS * VIEW.scale * height * below / VIEW.drop if below > 0.05 else 0


def _rows(frame, areas, tables, step=STEP):
    """(number, colours) of every step-th row, without those areas."""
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


def _seeds(frame, areas):
    """(looks, x, y, points) of the patches that have a colour and about the size of a token."""
    found = [[] for _ in _SEEDS]
    for i, tables in enumerate(_SEED_TABLES):
        for y, flags in _rows(frame, areas, tables):
            for bit, rows in zip(_BIT, found[8 * i:]):
                one = flags.translate(bit)
                if 1 in one:
                    rows.append((y, one))
    out = []
    for looks, rows in zip(_SEEDS.values(), found):
        for p in _patches(rows, 1):
            if p[0] >= SEED:
                x, y = p[1] / p[0] * STEP, p[2] / p[0] * STEP
                size = _size(y, frame.height)
                if 0.3 * size <= STEP * max(p[7] - p[6], p[9] - p[8]) <= LONG[1] * 1.1 * size:
                    out.append((looks, x, y, p[0]))
    return sorted(out, key=lambda s: -s[3])


def _close(frame, look, x, y):
    """(x, y, how sure) of the token of this look round a pixel, or None."""
    W, H, data = frame.width, frame.height, frame.bgra
    size = _size(y, H)
    reach = int(1.05 * size)
    left, right = max(0, int(x) - reach), min(W, int(x) + reach)
    top = max(66, int(y) - reach)
    tables, part_of = _CLOSE[look]
    empty = bytes((right - left + FINE - 1) // FINE)

    def read(first):
        return [_bits(data[(at * W + left) * 4:(at * W + right) * 4], tables, FINE).translate(part_of) or empty
                for at in range(top + first * FINE, min(H, int(y) + reach), 2 * FINE)]

    thin = 0.12 * (size / FINE) ** 2  # points of a token seen almost from its edge
    rows = read(0)  # every other row is enough to see that a colour isn't there
    if any(2 * sum(row.count(part + 1) for row in rows) < 0.5 * least * thin for part, least in enumerate(look.least)):
        return None
    rows = [row for pair in zip_longest(rows, read(1)) for row in pair if row is not None]
    flags = [row.translate(_ANY) for row in rows]
    at, row = (x - left) / FINE, (y - top) / FINE  # the patch it is looked for by, not the token next to it
    patch = max((p for p in _patches(enumerate(flags)) if p[6] - 2 <= at <= p[7] + 2 and p[8] - 2 <= row <= p[9] + 2),
                default=None, key=lambda p: p[0])
    if patch is None or patch[0] < 0.8 * thin:
        return None
    cx, cy, long, broad, cos, sin = _oval(patch)
    full, wide = 2 * long * FINE / size, 2 * broad * FINE / size
    if not LONG[0] <= full <= LONG[1] or wide > BROAD:
        return None
    inside = own = outside = near = never = 0
    parts = [[0, 0, 0] for _ in range(3)]  # points of each part, and the sums of their x and y
    for i in range(max(0, int(cy - long - 4)), min(len(rows), int(cy + long + 5))):
        wider = _chord(long + 1.7, broad + 1.7, cos, sin, i - cy)
        if not wider:
            continue
        a, b = max(0, round(cx + wider[0])), min(len(empty), round(cx + wider[1]) + 1)
        near += b - a
        outside += flags[i].count(1, a, b)
        never += rows[i].count(4, a, b)
        inner = _chord(long, broad, cos, sin, i - cy)
        if inner:
            a, b = max(0, round(cx + inner[0])), min(len(empty), round(cx + inner[1]) + 1)
            inside += b - a
            own += flags[i].count(1, a, b)
            for part in range(3):
                x = rows[i].find(part + 1, a, b)
                while x >= 0:
                    p = parts[part]
                    p[0], p[1], p[2] = p[0] + 1, p[1] + x, p[2] + i
                    x = rows[i].find(part + 1, x + 1, b)
    bright, dark = parts[0], [face + drawn for face, drawn in zip(parts[1], parts[2])]
    if look.bright and not bright[0] or not dark[0] or never > NEVER * near:
        return None
    filled, round_it = own / inside, (outside - own) / max(1, near - inside)
    if filled < FULL - 0.1 or round_it > ROUND + 0.1:
        return None
    # The bright side lies along one side of the oval, never round the face
    apart = 1.0
    if look.bright:
        x, y = bright[1] / bright[0] - dark[1] / dark[0], bright[2] / bright[0] - dark[2] / dark[0]
        apart = math.hypot((x * cos + y * sin) / long, (y * cos - x * sin) / broad)
    # Half way at the least it needs of each thing, certain at half as much again
    sure = (min(1.0, 0.5 + (filled - FULL) / 0.3) * min(1.0, 0.5 + (ROUND - round_it) / 0.3) ** 0.5)
    for points, least in zip([p[0] for p in parts], look.least):
        sure *= min(1.0, points / inside / least) ** 2 if least else 1.0
    sure *= min(1.0, max(0.0, (apart - APART[0]) / (APART[1] - APART[0])))
    if wide > 0.85 and bright[0] > 0.35 * inside:
        return None  # a ball: a token seen this much from the front shows little of its side
    return left + cx * FINE, top + cy * FINE, sure


def _grey_seeds(frame, areas):
    """(x, y) of the patches of plain grey that fill about the oval of a token, the biggest first."""
    out = []
    for p in _patches([(y, flags.translate(_GREY)) for y, flags in _rows(frame, areas, _GREY_TABLES, WIDER)]):
        if p[0] < SEED:
            continue
        x, y = p[1] / p[0] * WIDER, p[2] / p[0] * WIDER
        size = _size(y, frame.height)
        if 0.5 * size <= WIDER * max(p[7] - p[6], p[9] - p[8]) <= 1.6 * size:
            _x, _y, long, broad, _cos, _sin = _oval(p)
            if 0.6 * size <= 2 * long * WIDER <= 1.7 * size and p[0] >= 0.5 * math.pi * long * broad:
                out.append((p[0], x, y))
    return [(x, y) for _n, x, y in sorted(out, reverse=True)]


def _hull(points):
    """The corners of the smallest shape without dents round these points, in order."""
    def side(points):
        out = []
        for x, y in points:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (y - out[-2][1])
                                    <= (out[-1][1] - out[-2][1]) * (x - out[-2][0])):
                out.pop()
            out.append((x, y))
        return out[:-1]
    points = sorted(points)
    return side(points) + side(points[::-1])


def _slab(frame, x, y):
    """The grey face of a slab round a pixel: (x, y, half length, half breadth, cosine, sine of its direction, how light
    it is), or None. The rays leave holes in it and a bee may hide a part, so it is the oval of its outline."""
    W, H, data = frame.width, frame.height, frame.bgra
    size = _size(y, H)
    reach = int(0.95 * size)
    left, right = max(0, int(x) - reach), min(W, int(x) + reach)
    top, bottom = max(66, int(y) - reach), min(H, int(y) + reach)

    def read(at, step):
        row = data[(at * W + left) * 4:(at * W + right) * 4]
        return [g if -PLAIN < r - g < PLAIN and -PLAIN < g - b < PLAIN and -PLAIN < r - b < PLAIN else 255
                for b, g, r in zip(row[::4 * step], row[1::4 * step], row[2::4 * step])]

    # Which grey most of it has. Flowers and snow have many, and nothing black
    near, often = 0.42 * size, [0] * 256
    for at in range(max(top, int(y - near)), min(bottom, int(y + near) + 1), 2 * FINE):
        for v in read(at, 2 * FINE)[max(0, int((x - near - left) / 2 / FINE)):int((x + near - left) / 2 / FINE) + 1]:
            often[v] += 1
    plain = sum(often[:255])
    face = max(range(100, 212), key=lambda v: sum(often[v - FLAT:v + FLAT + 1]))
    if sum(often[face - FLAT:face + FLAT + 1]) < 0.22 * plain or sum(often[:face * 2 // 3]) < 0.02 * plain:
        return None
    grid = [read(at, FINE) for at in range(top, bottom, FINE)]
    wide = len(grid[0]) + 2
    low, high = face - FLAT, face + FLAT
    flat = bytearray(wide) + b"".join(bytes((0, *(low <= v <= high for v in row), 0)) for row in grid) + bytearray(wide)
    best, near = [], near / FINE
    row, col = (y - top) / FINE + 1, (x - left) / FINE + 1
    for i in range(max(1, int(row - near)), min(len(grid), int(row + near)) + 1, 2):  # its biggest piece
        for start in range(i * wide + max(1, int(col - near)), i * wide + min(wide - 2, int(col + near)) + 1, 2):
            if flat[start] == 1:
                flat[start], todo, piece = 2, [start], []
                while todo:
                    at = todo.pop()
                    piece.append(at)
                    for beside in (-1, 1, -wide, wide, -wide - 1, 1 - wide, wide - 1, wide + 1):
                        if flat[at + beside] == 1:
                            flat[at + beside] = 2
                            todo.append(at + beside)
                best = max(best, piece, key=len)
    if len(best) < 30:
        return None
    ends = {}
    for at in best:
        i, k = divmod(at, wide)
        a, b = ends.get(i, (k, k))
        ends[i] = min(a, k), max(b, k)
    corners = _hull([(k, i + e) for i, (a, b) in ends.items() for k in (a - 0.5, b + 0.5) for e in (-0.5, 0.5)])
    n = mx = my = xx = yy = xy = 0.0
    for (a, b), (c, d) in zip(corners, corners[1:] + corners[:1]):
        two = a * d - b * c
        n, mx, my = n + two / 2, mx + (a + c) * two / 6, my + (b + d) * two / 6
        xx, yy = xx + (a * a + a * c + c * c) * two / 12, yy + (b * b + b * d + d * d) * two / 12
        xy += (a * d + 2 * a * b + 2 * c * d + c * b) * two / 24
    # _oval() counts points of 1 by 1 and adds their own breadth, which an outline already has
    cx, cy, long, broad, cos, sin = _oval((n, mx, my, xx - n / 12, yy - n / 12, xy))
    if (n < 0.96 * math.pi * long * broad or not LINK_LONG[0] <= 2 * long * FINE / size <= LINK_LONG[1]
            or 2 * broad * FINE < LEAST * size):
        return None  # not an oval, or seen from its edge
    return left + (cx - 1) * FINE, top + (cy - 1) * FINE, long * FINE, broad * FINE, cos, sin, face


def _link(frame, x, y):
    """(x, y, how sure) of the Token Link round a pixel, or None: on rings round its middle the rays are short dark
    pieces, the same ones on each. A note, a number or a flower on such a slab has few, or something in its middle."""
    slab = _slab(frame, x, y)
    if not slab:
        return None
    x, y, long, broad, cos, sin, face = slab
    W, H, data = frame.width, frame.height, frame.bgra
    rings = []
    for ring in _ROUND:
        dark = []
        for a, b in ring:
            a, b = a * long, b * broad
            px, py = int(x + a * cos - b * sin + 0.5), int(y + a * sin + b * cos + 0.5)
            if not (0 <= px < W and 0 <= py < H):
                return None
            at = (py * W + px) * 4
            b, g, r = data[at], data[at + 1], data[at + 2]
            plain = max(b, g, r) - min(b, g, r) <= PLAIN + 5 and g <= face + 20
            dark.append(max(0.0, min(1.0, (face - 6 - g) / (0.75 * face))) if plain else -1.0)
        rings.append(dark)
    drawn = sorted(d for ring in rings[2:] for d in ring if d >= 0)
    middle = [d for ring in rings[:2] for d in ring if d >= 0]
    if len(drawn) < CLEAR * 5 * TURN or len(middle) < 0.6 * 2 * TURN:
        return None  # letters or a coloured picture on it, or bees all over it
    black = drawn[int(0.95 * len(drawn))]
    if black < BLACK:
        return None
    counts = []
    for ring in rings[2:]:
        rays = [d > 0.4 * black for d in ring]
        starts = [i for i in range(TURN) if rays[i] and not rays[i - 1]]
        lengths = [next(n for n in range(1, TURN + 1) if not rays[(i + n) % TURN]) for i in starts]
        counts.append(sum(1 if n <= THIN else -1 for n in lengths))
    count = sorted(counts)[2]
    # With only three, a picture on a slab seen from its edge could be mistaken for them, so its middle has to be clear
    if count < 3 or sum(d > 0.3 * black for d in middle) > (0.25 if count == 3 else 0.4) * len(middle):
        return None
    return x, y, (min(1.0, 0.1 + 0.15 * count) * min(1.0, (black - 0.3) / 0.4)
                  * min(1.0, (len(drawn) / 5 / TURN - 0.6) / 0.3))


def place(x, y, width, height):
    """The tiles (to the right, ahead) from the character to the token whose middle shows at a pixel."""
    far = VIEW.drop / (y / height - VIEW.horizon)
    return (x - width / 2) * far / (VIEW.scale * height), far - VIEW.here


def find(frame, menu_open=False):
    """The tokens in one picture taken from straight above, the surest first."""
    W, H = frame.width, frame.height
    areas = covered(W, H, menu_open)
    found = []
    for looks, x, y, _points in _seeds(frame, areas)[:MOST]:
        if any(t[0] in looks and math.hypot(t[1] - x, t[2] - y) < 0.4 * _size(y, H) for t in found):
            continue
        look, seen = max(((look, _close(frame, look, x, y)) for look in looks), key=lambda s: s[1][2] if s[1] else 0)
        if seen:
            left, top, right, bottom = _feed(W)
            if _BLACK in look.seeds and left < seen[0] < right and top < seen[1] < bottom:
                continue
            near = 0.45 * _size(seen[1], H)  # half behind a button its middle is somewhere else
            if not any(l - near < seen[0] < r + near and t - near < seen[1] < b + near for l, t, r, b in areas):
                found.append((look.kind, *seen))
    for x, y in _grey_seeds(frame, areas + [_feed(W)]):
        seen = _link(frame, x, y)
        if seen:
            found.append(("link", *seen))
    found.sort(key=lambda t: -t[3])
    out, kept = [], []
    for kind, x, y, sure in found:
        if sure > 0 and not any(math.hypot(x - a, y - b) < 0.5 * _size(y, H) for a, b in kept):
            kept.append((x, y))
            out.append(Token(kind, *place(x, y, W, H), sure))
    return out
