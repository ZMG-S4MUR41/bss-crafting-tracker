"""Tokens on the field by what is on them: where the camera is and how a token hangs says how it must look, and its icon says
what it is.

A token is an upright disc, FACE tiles from its middle to the edge and THICK tiles thick, that hangs ABOVE the flowers and turns
round a plumb line (measured on 2026-12-30 on 120 of them: the outline worked out this way lies on the real one at every
turn). From straight above most of them are seen nearly from the edge, as thin ovals, and what light falls on the face changes
as it turns; tokens.py went by the shades of the face until then and saw few of those. The rim always faces up and keeps
the colour of the slab. So:

  look()   patches in the colour of a slab, of about a token's size
  _fit()   the spot and the turn at which its rim lies on that colour, and what is beside it doesn't
  _read()  the face straightened out, at the POINTS, and compared with all icons on such a slab

The icons' colours at those points are in data/icons/token_faces.json. Brighter, darker or hazy makes no difference: only how
the colours differ from each other counts, over the whole face and from place to place."""

import json
import math
import re
from colorsys import rgb_to_hsv
from operator import mul
from pathlib import Path
from typing import NamedTuple

from bss.macro.camera import BACK, LENS, OVERHEAD, UP

try:
    from math import sumprod
except ImportError:  # before Python 3.12
    def sumprod(a, b):
        return sum(map(mul, a, b))

FACE, THICK, ABOVE = 0.46, 0.17, 0.9
TURNS = 24  # ways a token is turned that are tried, round the plumb line
STEP = 4    # every so many pixels when looking for a slab's colour

# The slabs: which icons there are on each. A rim in the haze of a bubble or at dusk may be taken for the one beside it
FOOD = "blueberry strawberry sunflower_seed pineapple treat gumdrop ticket royal_jelly coconut"
SLABS = {"gold": "honey surprise_party balloon", "yellow": "balloon fetch surprise_party honey",
         "green": "focus festive_blessing cheer", "pale": "blue_boost red_boost white_boost pollen_haze",
         "teal": "frog baby_love gumdrop_barrage " + FOOD, "jade": "frog gumdrop_barrage blue_boost red_boost " + FOOD,
         "blue": "blue_pulse map_corruption",
         "black": "blue_bomb red_bomb buzz_bomb blue_sync red_sync beamstorm impale glitch scratch",
         "white": "link haste melody honey_mark pollen_mark smiley", "grey": "link haste melody honey_mark pollen_mark smiley",
         "red": "inferno flame_fuel red_pulse festive_gift", "pink": "glob", "purple": "target_practice",
         "orange": "rage scratch tabby_love"}
SLABS = {slab: tuple(kinds.split()) for slab, kinds in SLABS.items()}
NUMBER = {slab: i + 1 for i, slab in enumerate(SLABS)}
NAME = {i: slab for slab, i in NUMBER.items()}


def _slab_of(r, g, b):
    """Which slab's rim has that colour, or None."""
    most, least = max(r, g, b), min(r, g, b)
    if most < 54:
        return "black" if most - least < 22 else None
    if least >= 222:
        return "white"
    full = (most - least) / most
    if full < 0.1:
        return "grey" if most >= 100 else None
    hue = rgb_to_hsv(r, g, b)[0] * 360
    for slab, (a, z), (dull, strong), bright in (
            ("gold", (34, 57), (0.55, 1), 85), ("yellow", (57, 70), (0.5, 1), 130), ("green", (95, 138), (0.66, 1), 90),
            ("pale", (88, 130), (0.2, 0.47), 190), ("teal", (168, 198), (0.25, 0.7), 80), ("jade", (145, 168), (0.45, 1), 80),
            ("blue", (224, 248), (0.78, 1), 90), ("red", (350, 369), (0.6, 1), 80), ("pink", (288, 325), (0.3, 1), 130),
            ("purple", (262, 300), (0.35, 1), 70), ("orange", (14, 34), (0.65, 1), 130)):
        if (a <= hue < z or a <= hue + 360 < z) and dull <= full <= strong and most >= bright:
            return slab
    return None


# From five bits each of red, green and blue to the slab's number
_TABLE = bytes(NUMBER.get(_slab_of(8 * r + 4, 8 * g + 4, 8 * b + 4), 0)
               for r in range(32) for g in range(32) for b in range(32))
_RUNS = {i: re.compile(re.escape(bytes([i])) + b"+") for i in NAME}

# Places on the face, to its right and up, in FACEs; as many as fit the picture's own fineness
POINTS = [(far * math.cos(2 * math.pi * i / n), far * math.sin(2 * math.pi * i / n))
          for far, n in ((0.15, 8), (0.35, 14), (0.55, 20), (0.72, 26), (0.88, 30)) for i in range(n)]


def _round(far, first, last, step):
    return [(far * math.cos(math.radians(a)), far * math.sin(math.radians(a))) for a in range(first, last, step)]


_RIM, _OVER, _UNDER = _round(1, 26, 155, 16), _round(1.34, 18, 163, 24), _round(1.3, 205, 336, 26)
_WEIGHED = [(a, b, w / len(some)) for some, w in ((_RIM, 1), (_OVER, -0.7), (_UNDER, -0.4)) for a, b in some]
_WAYS = [(math.cos(2 * math.pi * i / TURNS), math.sin(2 * math.pi * i / TURNS)) for i in range(TURNS)]

_TILT = math.radians(OVERHEAD)
_FAR, _HIGH = (math.cos(_TILT), -math.sin(_TILT)), (math.sin(_TILT), math.cos(_TILT))  # (ahead, up) of its view and its top
_EYE = -BACK * _FAR[0], UP - BACK * _FAR[1]


class Disc(NamedTuple):
    """kind: whose icon is most like it; x, y: the pixel of its middle; rim, edge, whole, drawn, clear: see _judge."""
    kind: str
    x: float
    y: float
    slab: str
    turn: int
    rim: float
    edge: float
    whole: float
    drawn: float
    clear: float
    sure: float


def _normal(colours):
    """The colours of a face without how light it is: (all of it against its middle grey, each place against its middle colour)"""
    n = len(colours)
    middle = [sum(part) / n for part in zip(*colours)]
    grey = sum(middle) / 3
    whole = [v - grey for c in colours for v in c]
    drawn = [v - m for c in colours for v, m in zip(c, middle)]
    return tuple((some, math.sqrt(sumprod(some, some))) for some in (whole, drawn))


ICONS = {kind: tuple([v / size for v in some] for some, size in _normal(colours)) for kind, colours in
         json.loads((Path(__file__).parents[1] / "data" / "icons" / "token_faces.json").read_text(encoding="utf-8")).items()}
FLAT = 60.0  # a face that differs less from place to place than that has no drawing to go by


class _Place:
    """What the camera makes of a token whose middle shows at a pixel: how many pixels to the right and down its picture goes for
    every tile to the right, ahead and up."""

    def __init__(self, x, y, W, H):
        scale = LENS * H
        right, up = x - W / 2, H / 2 - y
        ahead, high = _FAR[0] * scale + _HIGH[0] * up, _FAR[1] * scale + _HIGH[1] * up
        k = (ABOVE - _EYE[1]) / high
        right, up, near = k * right, k * up, 1 / k
        self.right = near, 0.0
        self.ahead = -right * _FAR[0] * near / (k * scale), -(_HIGH[0] - up * _FAR[0] / (k * scale)) * near
        self.up = -right * _FAR[1] * near / (k * scale), -(_HIGH[1] - up * _FAR[1] / (k * scale)) * near
        self.x, self.y = right, k * ahead  # tiles from the eye

    def across(self, turn):
        """The way along its face, FACE long. (cos, sin) of the turn is where the face looks."""
        cos, sin = _WAYS[turn]
        return (FACE * (-sin * self.right[0] + cos * self.ahead[0]), FACE * (-sin * self.right[1] + cos * self.ahead[1]))

    def forward(self, turn):
        """The way from its middle to the side that looks at the camera, a tile long, and whether that is the side of the turn."""
        cos, sin = _WAYS[turn]
        ours = 1 if cos * self.x + sin * self.y < 0 else -1
        return (ours * (cos * self.right[0] + sin * self.ahead[0]), ours * (cos * self.right[1] + sin * self.ahead[1])), ours


def _patches(frame, areas):
    """(slab, points, x, y, left, right, top, bottom, xx, yy, xy) of every patch of one slab's colour, in steps of STEP."""
    from bss.macro.tokens import _patches as together  # it looks here itself
    W, H, data, table = frame.width, frame.height, frame.bgra, _TABLE
    rows = []
    for y in range(66, H, STEP):
        row = data[y * W * 4:(y + 1) * W * 4]
        line = bytes([table[r >> 3 << 10 | g >> 3 << 5 | b >> 3]
                      for b, g, r in zip(row[::4 * STEP], row[1::4 * STEP], row[2::4 * STEP])])
        for left, top, right, bottom in areas:
            if top <= y < bottom and left < W:
                a, b = max(0, left) // STEP, min(len(line), (right + STEP - 1) // STEP)
                line = line[:a] + bytes(b - a) + line[b:]
        rows.append((y // STEP, line))
    for number, run in _RUNS.items():
        for patch in together([(y, line) for y, line in rows if number in line], 1, run):
            yield number, patch


def _fit(frame, number, patch, size):
    """(how well, x, y, turn) of the token whose rim that patch may be, or None. The rim is the upper part of the oval."""
    from bss.macro.tokens import _oval
    W, H, data, table = frame.width, frame.height, frame.bgra, _TABLE
    x, y = patch[1] / patch[0] * STEP, patch[2] / patch[0] * STEP
    room = int(1.6 * size)
    if not (room < x < W - room and room < y < H - room):
        return None
    place = _Place(x, y, W, H)
    up_x, up_y = FACE * place.up[0], FACE * place.up[1]
    ways = [place.across(turn) for turn in range(TURNS)]
    _x, _y, long, broad, cos, sin = _oval(patch)
    slim = long / max(broad, 0.3)
    off = math.sin(0.35) if slim > 2.2 else math.sin(0.7) if slim > 1.5 else 2  # so far from the patch's own direction
    wide = 4 * W

    def fits(x, y, turn):
        ax, ay = ways[turn]
        x, y, good = x + 0.5, y + 0.5, 0.0
        for a, b, weight in _WEIGHED:
            at = int(y + a * ay + b * up_y) * wide + int(x + a * ax + b * up_x) * 4
            if table[data[at + 2] >> 3 << 10 | data[at + 1] >> 3 << 5 | data[at] >> 3] == number:
                good += weight
        return good
    best = max(((fits(x - k * up_x, y - k * up_y, turn), x - k * up_x, y - k * up_y, turn)
                for turn, (ax, ay) in enumerate(ways[:TURNS // 2]) if abs(ax * sin - ay * cos) <= off * math.hypot(ax, ay)
                for k in (0, 0.4, 0.8)), default=(0,))
    if best[0] < 0.15:
        return None
    step = size / 8
    while step >= 1:
        _good, x, y, turn = before = best
        for dx, dy, by in ((step, 0, 0), (-step, 0, 0), (0, step, 0), (0, -step, 0), (0, 0, 1), (0, 0, -1)):
            good = fits(x + dx, y + dy, (turn + by) % TURNS)
            if good > best[0] + 1e-9:
                best = good, x + dx, y + dy, (turn + by) % TURNS
        if best is before:
            step /= 2
    return best


def _around(frame, x, y, turn):
    """(share of the rim's outer edge with another colour beyond it, share of all round it that differs from the rim)."""
    W, H, data = frame.width, frame.height, frame.bgra
    place = _Place(x, y, W, H)
    (ax, ay), ux, uy = place.across(turn), FACE * place.up[0], FACE * place.up[1]
    (nx, ny), _ours = place.forward(turn)

    def at(a, b, back=0.0):
        i = (int(y + a * ay + b * uy + back * ny + 0.5) * W + int(x + a * ax + b * ux + back * nx + 0.5)) * 4
        return data[i + 2], data[i + 1], data[i]
    rim = [at(a, b) for a, b in _RIM]
    middle = [sorted(part)[len(rim) // 2] for part in zip(*rim)]

    def other(colour, much):
        return max(abs(v - m) for v, m in zip(colour, middle)) > much
    edge = sum(other(at(1.17 * a, 1.17 * b, -THICK * 0.3), 32) for a, b in _RIM) / len(_RIM)
    beyond = _OVER + _UNDER
    return edge, sum(other(at(a, b), 40) for a, b in beyond) / len(beyond)


def _face(frame, x, y, turn):
    """The colours at the POINTS of the face that looks at the camera, or None at the picture's edge."""
    W, H, data = frame.width, frame.height, frame.bgra
    place = _Place(x, y, W, H)
    (nx, ny), ours = place.forward(turn)
    ax, ay = place.across(turn)
    ax, ay, ux, uy = ours * ax, ours * ay, FACE * place.up[0], FACE * place.up[1]
    x, y, out = x + THICK / 2 * nx + 0.5, y + THICK / 2 * ny + 0.5, []
    for a, b in POINTS:
        px, py = int(x + a * ax + b * ux), int(y + a * ay + b * uy)
        if not (0 <= px < W and 0 <= py < H):
            return None
        i = (py * W + px) * 4
        out.append((data[i + 2], data[i + 1], data[i]))
    return out


def _alike(colours, kinds):
    """[(how much alike, kind, over the whole face, from place to place)] for these icons, the likest first."""
    (whole, size), (drawn, much) = _normal(colours)
    if not size:
        return []
    out = []
    for kind in kinds:
        a, b = ICONS[kind]
        a, b = sumprod(whole, a) / size, sumprod(drawn, b) / much if much > FLAT else 0.0
        out.append(((a + b) / 2, kind, a, b))
    return sorted(out, reverse=True)


NEAR = 4  # pixels; so far off what the rim says the face may lie


def _settle(frame, x, y, turn, slab):
    """(how much alike..., x, y, turn) with the face moved to where it is most like one of the icons."""
    colours = _face(frame, x, y, turn)
    seen = _alike(colours, SLABS[slab]) if colours else None
    if not seen:
        return None
    kinds, best, step = [s[1] for s in seen[:4]], (seen[0][0], x, y, turn), NEAR
    while step >= 1:
        _alike_so, at_x, at_y, at_turn = before = best
        for dx, dy, by in ((step, 0, 0), (-step, 0, 0), (0, step, 0), (0, -step, 0), (0, 0, 1), (0, 0, -1)):
            if by and step < NEAR or abs(at_x + dx - x) > NEAR or abs(at_y + dy - y) > NEAR:
                continue
            colours = _face(frame, at_x + dx, at_y + dy, (at_turn + by) % TURNS)
            now = _alike(colours, kinds) if colours else []
            alike = now[0][0] if now else 0  # all of one colour it is like nothing
            if alike > best[0] + 0.004:
                best = alike, at_x + dx, at_y + dy, (at_turn + by) % TURNS
        if best is before:
            step /= 2
    _alike_so, x, y, turn = best
    return _alike(_face(frame, x, y, turn), SLABS[slab]), x, y, turn


def look(frame, areas, slabs=None):
    """Every Disc that may be a token, the surest first. areas: where the field doesn't show; slabs: only these."""
    from bss.macro.tokens import _size
    found = []
    for number, patch in _patches(frame, areas):
        slab, y = NAME[number], patch[2] / patch[0] * STEP
        if slabs and slab not in slabs:
            continue
        size = _size(y, frame.height)
        long, much = STEP * max(patch[7] - patch[6], patch[9] - patch[8]), patch[0] * STEP * STEP
        if not (0.45 * size <= long <= 1.25 * size and 0.05 * size * size <= much <= 0.85 * size * size):
            continue
        fit = _fit(frame, number, patch, size)
        if not fit or fit[0] < 0.4:
            continue
        rim, x, y, turn = fit
        edge, beyond = _around(frame, x, y, turn)
        if 0.5 * rim + 0.4 * edge + 0.4 * beyond < 0.95:
            continue
        settled = _settle(frame, x, y, turn, slab)
        if settled and settled[0]:
            seen, x, y, turn = settled
            _so, kind, whole, drawn = seen[0]
            clear = seen[0][0] - (seen[1][0] if len(seen) > 1 else 0)
            found.append(Disc(kind, x, y, slab, turn, rim, edge, whole, drawn, clear, 
                              _judge(slab, rim, edge, whole, drawn, clear, _face(frame, x, y, turn))))
    found.sort(key=lambda disc: -disc.sure)
    out = []
    for disc in found:
        if all(math.hypot(disc.x - o.x, disc.y - o.y) > 0.5 * _size(o.y, frame.height) for o in out):
            out.append(disc)
    return out


def _judge(slab, rim, edge, whole, drawn, clear, colours):
    """0 to 1: how sure it is a token. The weights are fitted to 1,700 finds in 80 pictures by day and night, 107 of them tokens
    (told apart by eye): in pictures that weren't used for it, of those from 0.4 up 64 were tokens and 7 weren't."""
    light = sorted(sum(c) / 3 for c in colours)
    much = min(1.0, (light[len(light) * 9 // 10] - light[len(light) // 10]) / 60)
    so = (-16.2 + 5.84 * rim + 4.07 * edge + 5.43 * whole + 6.62 * drawn + 1.28 * clear + 1.24 * much
          - (2.37 if slab in ("teal", "jade") else 1.95 if slab in ("red", "blue", "pink", "green") else 0))
    return 1 / (1 + math.exp(-so))
