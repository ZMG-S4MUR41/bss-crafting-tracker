"""Find your tokens on the field in one picture taken from straight above (camera.OVERHEAD).

A token is a round slab, a little over a tile across, that hangs and turns above the flowers. The game shows only your
own. Its colours are flat: the rim facing the light is bright, the face is the same colour in shade, with a picture on
it. One colour alone says little (goo, balloons, planters and petals have them all), but both side by side in one oval
of the right size are hardly ever anything else. So a token is only told when both show; the ones half behind a bee or a
balloon are left out. They turn all the time and bees move on, so another look may find them.

KINDS are the ones that could be told apart in pictures of 2026-12-23 and 24. Of the others (treats, strawberries,
bombs, balloons, haste, focus, melody, token link ...) there were too few, or something else looks just like them.
"""

import math
import re
from itertools import zip_longest
from typing import NamedTuple

from bss.macro.camera import OVERHEAD, view
from bss.macro.covered import pins_end

KINDS = {"honey": "honey", "blue": "blue ability", "red": "red ability", "blueberry": "blueberry"}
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
LOOKS = (
    _Look("honey", (_GOLD, _DARK_GOLD), (_GOLD,), (_DARK_GOLD,), (), (0.06, 0.07, 0),
          (((0, 47), (0, 47), (0, 47)), _BADGE, ((225, 255), (225, 255), (0, 60)))),  # the last: sunflowers
    # At night nothing shines on it: all of it is one dark gold, and only the drop stands out
    _Look("honey", (_DARK_GOLD,), (), (((102, 117), (82, 97), (0, 16)),), (((118, 215), (62, 160), (0, 90)),
          ((70, 101), (45, 81), (0, 20))), (0, 0.3, 0.12), (((160, 255), (161, 225), (0, 99)),)),
    _Look("blueberry", (((6, 41), (20, 83), (32, 103)),), (((100, 174), (225, 255), (215, 255)),
          ((55, 83), (128, 163), (126, 161))), _BERRY, (), (0.1, 0.22, 0)),
    # Summon Frog
    _Look("blue", (((34, 65), (96, 149), (76, 121)),), (((62, 151), (165, 255), (132, 217)),),
          (((34, 65), (96, 149), (76, 121)),), (((20, 42), (50, 95), (30, 75)),), (0.14, 0.18, 0.1)),
    # Blue Bomb: a black slab with a blue star on it, by day and at night. The last four keep out numbers, goo and bees
    _Look("blue", (_BLACK,), (), (_BLACK,), (((40, 76), (72, 140), (148, 236)), ((22, 60), (48, 100), (95, 165))),
          (0, 0.42, 0.08), (((120, 255), (0, 90), (0, 60)), ((0, 90), (130, 255), (0, 110)), ((200, 255), (150, 200), (0, 70)),
                           ((225, 255), (225, 255), (225, 255)))),
    # Blue Boost and Red Boost: the same slab with another flower
    _Look("blue", (_BLUE_FLOWER,), (_PALE,), (_DARK_PALE,), (_BLUE_FLOWER,), (0.1, 0.07, 0.1)),
    _Look("red", (_RED_FLOWER,), (_PALE,), (_DARK_PALE,), (_RED_FLOWER,), (0.1, 0.07, 0.1)),
)


def _tables(colours):
    """For red, green and blue a table from the value to the colours it fits, one bit each."""
    return [bytes(sum(1 << i for i, c in enumerate(colours) if c[part][0] <= v <= c[part][1]) for v in range(256))
            for part in range(3)]


_SEEDS = {colour: [look for look in LOOKS if colour in look.seeds] for look in LOOKS for colour in look.seeds}
_SEED_TABLES = _tables(list(_SEEDS))
_BIT = [bytes(v >> i & 1 for v in range(256)) for i in range(8)]
_ANY = bytes(0 < v < 4 for v in range(256))
_RUN = re.compile(rb"\x01+")


def _close_tables(look):
    """The tables for all colours of a look, and one from their bits to 1 (bright), 2 (face), 3 (drawn) or 4 (never)."""
    parts = [1] * len(look.bright) + [2] * len(look.face) + [3] * len(look.drawn) + [4] * len(look.never)
    return (_tables(look.bright + look.face + look.drawn + look.never),
            bytes(next((part for i, part in enumerate(parts) if v >> i & 1), 0) for v in range(256)))


_CLOSE = {look: _close_tables(look) for look in LOOKS}


def covered(width, height, menu_open=False):
    """The places (left, top, right, bottom) where the game's own buttons, bars and messages show, not the field."""
    out = [(0, 0, width, 66), (0, 66, 660, 100), (0, 100, 330, 170), (width - 100, 90, width - 50, 150),
           (width // 2 - 270, height - 147, width // 2 + 400, height), (width - 360, height - 370, width, height),
           (0, height - 149, 690, height), (0, 170, 262, pins_end(440))]  # the last: quests that are pinned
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


def _seeds(frame, areas):
    """(looks, x, y, points) of the patches that have a colour and about the size of a token."""
    W, H, data = frame.width, frame.height, frame.bgra
    cols = (W + STEP - 1) // STEP
    found = [[] for _ in _SEEDS]
    for y in range(66, H, STEP):
        flags = _bits(data[y * W * 4:(y + 1) * W * 4], _SEED_TABLES, STEP)
        if not flags:
            continue
        for left, top, right, bottom in areas:
            if top <= y < bottom and left < W:
                a, b = max(0, left) // STEP, min(cols, (right + STEP - 1) // STEP)
                flags = flags[:a] + bytes(b - a) + flags[b:]
        for i, rows in enumerate(found):
            one = flags.translate(_BIT[i])
            if 1 in one:
                rows.append((y // STEP, one))
    out = []
    for looks, rows in zip(_SEEDS.values(), found):
        for p in _patches(rows, 1):
            if p[0] >= SEED:
                x, y = p[1] / p[0] * STEP, p[2] / p[0] * STEP
                size = _size(y, H)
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
                found.append((look, *seen))
    found.sort(key=lambda t: -t[3])
    out, kept = [], []
    for look, x, y, sure in found:
        if sure > 0 and not any(math.hypot(x - a, y - b) < 0.5 * _size(y, H) for a, b in kept):
            kept.append((x, y))
            out.append(Token(look.kind, *place(x, y, W, H), sure))
    return out
