"""Find your Supreme Saturator on screen and work out where the character stands from it.

Every move is a timed key hold, so a gather pattern slowly drifts. The Saturator's body is one flat
colour (0, 216, 255), lit the same day and night, so it can be found in any field; where it sits on
screen tells how far away it is, front-back as well as left-right. The idea of lining up on the
Saturator is Natro Macro's (nm_fieldDriftCompensation, GPL-3.0); this code is our own.

Other players' Saturators look the same. Between two looks the character drifts only a little, so
yours is the one closest to where it should be; anything far from there is ignored, and when two fit
about equally well no answer is given.

The colour alone is lost when a balloon or bubble hangs in front: the body turns (24, 192, 255), (24, 108,
255) or even (80, 136, 176). The dial's little green lamp settles those. A see-through colour in front
shifts lamp and body alike, so the difference between the two stays, and the lamp's place gives the
body's middle even when half of it is hidden (see find_lamps).

Positions are (x, y) in tiles: the character's place seen from the sprinkler, x to the right and y
away from the camera.
"""

import math
from collections import Counter, deque
from dataclasses import dataclass

from bss.core.contracts import Frame
from bss.macro.camera import OVERHEAD, view
from bss.macro.covered import SHORT as PINS_SHORT, TOP as PINS_TOP, WIDTH as PINS_WIDTH, pins_end

COLOUR = (0, 216, 255)
TOLERANCE = 12  # flat colour; blue bubbles, balloons and bees in Pine Tree stay outside this (68 frames)
STEP = 4        # look at every 4th pixel
MIN_POINTS = 12
# Shares of the game area's height: below the buff icons, above the hotbar
TOP, BOTTOM = 0.10, 0.85

# Where the body shows, camera all the way out and level (camera.py). Its middle is BODY_UP tiles above the flowers and
# from the front it is BODY_WIDE tiles wide. Beside the middle of the picture its side shows too, and its top, nearer to
# the camera, leans outwards: BODY_SIDE tiles more for each tile beside the middle per tile away, up to 1.4 times as
# wide (75 pictures of 2026-12-23 against the tiles in them). Lengths are shares of the height.
BODY_UP, BODY_WIDE, BODY_SIDE = 0.62, 1.65, 0.65
HORIZON, DROP, SCALE, DEPTH = view(BODY_UP)
ABOVE = view(BODY_UP, OVERHEAD)
# Nothing else makes a body look wider, only narrower (bees in front). So where one is too wide for its place,
# something behind the camera (a wall, a hedge) has pushed it closer, by as much as the body is too wide. The middle of
# the body is as high as the point the camera looks at, so all distances shrink alike. (2026-12-23: in a third of the
# pictures taken with the camera turned it was closer, down to a third of the way.)
TOO_WIDE, WIDEST = 1.08, 3.8

# The lamp on the dial is neon (9, 255, 95). (red, green, blue) ranges it is looked for in, and the fewest
# points: behind blue it loses green, behind gold it gains red, behind much gold it loses its blue as well
LAMPS = (((0, 35), (205, 255), (60, 130), 2), ((36, 60), (250, 255), (60, 130), 2),
         ((70, 115), (165, 255), (0, 42), 6))
LAMP_STEP = 3
BODY = 1.86 * SCALE  # the box round a body in which the lamp's place is measured: width x tiles from the camera
# The open quest menu and a little round it, in pixels: how far it reaches from the left, where it begins, and how far
# above the game area's bottom it ends
MENU_RIGHT, MENU_TOP, MENU_ABOVE = 328, 160, 109
LAMP_MOST = 60  # lamp-green patches looked at in one screenshot, biggest first
# Lamp minus body, for each of red, green, blue: hardly changed by a see-through colour in front of both
LAMP_BODY = ((-8, 25), (25, 130), (-205, -95))
# From straight above (camera.OVERHEAD) the body is a bar with the yellow dial on top of its middle, which can cut it in
# two. The dial's lamp is out of sight. Behind a balloon or bubble it stays one flat colour, only less green: (red,
# green, blue) ranges for all of them. Its box is some ABOVE_BODY tiles across whichever way it is turned. Less than the
# smaller of ABOVE_WIDE and most of it is hidden; more than the larger and the camera is closer than it should be.
# (274 pictures of Pine Tree Forest, 2026-12-23 and 24. Two that stood there for a while came out 9.9 to 10.4 tiles
# apart in every picture, two others 10.3 to 11)
ABOVE_COLOURS = (0, 60), (105, 228), (250, 255)
# In the haze of a Snow Storm, half a minute long, all of it is this instead
ABOVE_HAZED = (94, 114), (214, 230), (250, 255)
ABOVE_BODY, ABOVE_WIDE = 1.75, (1.0, 2.3)
ABOVE_FLAT = 0.6   # share of its two commonest colours: water, petals and goo have many
# Points it has at least, and its bigger end alone; the share of its box it fills (a Blue Clay planter's ring of dots
# fills less)
ABOVE_POINTS, ABOVE_END, ABOVE_FULL = 45, 24, 0.17
DIAL_SHARE = 0.15  # points of the dial for each of the body
BODY_SHARE = 0.055  # share of the body's box in one flat colour; bees and numbers stay under it
# Seen from the side the lamp sticks out past the body, which then lies to one side of it and fills little of
# the box: its place says nothing then (Pumpkin and Mushroom, camera turned: up to 1.2 tiles wrong)
SIDE, SIDE_SHARE = 0.15, 0.15
BODY_TALL = 0.76    # body height / width

MAX_DRIFT = 8    # tiles from the expected place; further off it is somebody else's
SAME = 2.0       # tiles; patches this close are parts of one sprinkler
CLEAR_BY = 1.5   # the second-best sprinkler must fit at least this many tiles worse
LOST_S = 45      # unseen for so many seconds, it is time for more than a glance
FAR = 3.0        # tiles from the count; a glimpse further off needs a second one that agrees
OTHER = 14.0     # a glimpse this near, but too far to be believed, may still be ours and the count wrong
MAYBE_S, JUMPED_S = 10, 600  # how long to reckon with such a place, and with the old one after a jump
# Pictures after a jump that show the sprinkler where it is counted now, and none where the old count has it: were the
# old one right, yours would show there about as often as the other one does here. So many settle it
SETTLED = 8
# Pictures taken while the character walks (Track.take)
TRAIL_S = 6.0      # seconds of steps kept, to know where it was at the moment of a picture
AGAIN_S = 0.6      # a second glimpse this soon after the first may show the same passing thing
TURNING_S = 0.06   # a picture this near to a turn of the camera may show it from before or after the turn
TURN_FITS = 1.0    # tiles; see Track.check_turns


@dataclass(frozen=True)
class Blob:
    points: int
    x: float  # middle, in pixels
    y: float
    width: int
    height: int


def behind_menu(frame):
    """(left, top, right, bottom) of what the open quest menu covers."""
    return 0, MENU_TOP, min(frame.width, MENU_RIGHT), max(MENU_TOP, frame.height - MENU_ABOVE)


def blank(frame, area):
    """The frame with that area black, which is neither the body's colour nor the lamp's."""
    left, top, right, bottom = area
    out, nothing = bytearray(frame.bgra), bytes(4 * (right - left))
    for y in range(top, min(bottom, frame.height)):
        start = (y * frame.width + left) * 4
        out[start:start + len(nothing)] = nothing
    return Frame(frame.width, frame.height, out)


def _cut_by(b, area, near=2 * STEP):
    """Whether a patch reaches up to the area: then part of it is behind, and its middle isn't the sprinkler's."""
    left, top, right, bottom = area
    return (b.x - b.width / 2 < right + near and b.x + b.width / 2 > left - near
            and b.y - b.height / 2 < bottom + near and b.y + b.height / 2 > top - near)


def find_blobs(frame, colour=COLOUR, tol=TOLERANCE, step=STEP, covered=None):
    """Patches of the Saturator's colour, biggest first, and bodies known by their lamp. covered: an area that shows
    something else than the field (behind_menu); nothing in it counts, nor a patch it cuts off. A body whose lamp
    shows beside it still does."""
    if covered:
        frame = blank(frame, covered)
    plain = _plain(frame, colour, tol, step)
    # A patch reaching far outside the lamp's body: the sprinkler is seen from the side, or the camera is
    # closer than it should be. The patch is the one to go by then
    lit = [a for a in find_lamps(frame)
           if not any(_same_body(b, a) and (abs(b.x - a.x) + b.width / 2 > 0.7 * a.width
                                            or b.width > TOO_WIDE * a.width and _whole(b)) for b in plain)]
    # Else the lamp gives a better middle than a patch with a bee in front, so it replaces what it covers
    plain = [b for b in plain if not any(_same_body(b, a) for a in lit) and not (covered and _cut_by(b, covered))]
    return sorted(lit + plain, key=lambda b: -b.points)


def _whole(b):
    """Whether a patch has the shape of a body: not one cut off by a bee, nor two side by side."""
    return 0.8 * BODY_TALL <= b.height / b.width <= 1.25 * BODY_TALL


def _same_body(b, body):
    return abs(b.x - body.x) < 0.7 * body.width and abs(b.y - body.y) < 0.6 * body.width


def _plain(frame, colour=COLOUR, tol=TOLERANCE, step=STEP):
    """Patches of the Saturator's colour, biggest first."""
    return _patches(frame, [_range_table(c - tol, c + tol) for c in colour], step)


def _patches(frame, colours, step=STEP):
    """Patches of what fits the tables for red, green and blue, biggest first."""
    W, H, data = frame.width, frame.height, frame.bgra
    tables = colours[::-1]
    cols = (W + step - 1) // step
    out, open_ = [], []  # a patch: [points, left, right, top, bottom, its runs in the last two rows]
    for y in range(int(H * TOP), int(H * BOTTOM), step):
        row = data[y * W * 4:(y + 1) * W * 4]
        hit = -1
        for c, table in enumerate(tables):
            hit &= int.from_bytes(row[c::4 * step].translate(table), "big")
        at, still = y // step, []
        for p in open_:  # a patch may skip one row
            p[5] = [r for r in p[5] if at - r[0] <= 2]
            (still if p[5] else out).append(p)
        open_ = still
        if not hit:
            continue
        flags = hit.to_bytes(cols, "big")
        x = flags.find(1)
        while x >= 0:
            end = flags.find(0, x)
            end = cols if end < 0 else end
            new, apart = [end - x, x, end, at, at, [(at, x, end)]], []
            for p in open_:
                if any(a - 2 < end and x - 2 < b for _y, a, b in p[5]):
                    new = [new[0] + p[0], min(new[1], p[1]), max(new[2], p[2]), min(new[3], p[3]), at, new[5] + p[5]]
                else:
                    apart.append(p)
            open_ = [*apart, new]
            x = flags.find(1, end)
    return [Blob(n, (x0 + x1) * step / 2, (y0 + y1 + 1) * step / 2, (x1 - x0) * step, (y1 - y0 + 1) * step)
            for n, x0, x1, y0, y1, _runs in out + open_ if n >= MIN_POINTS]


def _range_table(low, high):
    return bytes(low <= v <= high for v in range(256))


_ABOVE_TABLES = [_range_table(*r) for r in ABOVE_COLOURS]
_HAZED_TABLES = [_range_table(*r) for r in ABOVE_HAZED]
_LAMP_TABLES = [[_range_table(*r) for r in lamp[:3]] for lamp in LAMPS]


def _wide(x, away, width, height):
    """How wide, in pixels, a whole body looks that far away, with its middle at x and the camera all the way out."""
    return (BODY_WIDE * SCALE * height + BODY_SIDE * abs(x - width / 2)) / away


def _body_of(lamp_x, lamp_y, width, height):
    """(middle x, middle y, width) of the body a lamp at this pixel belongs to, or None above the horizon.
    The lamp sits below the body's middle, further to the side the further the sprinkler is from the
    middle of the screen."""
    y = lamp_y - 0.02 * height
    for _ in range(6):
        below = y / height - HORIZON
        if below <= 0.05:
            return None
        body = BODY * height * below / DROP
        y = lamp_y - body * (0.157 + 0.82 * (y / height - 0.466))
    return lamp_x - body * (0.39 * (lamp_x - width / 2) / height - 0.005), y, body


def find_lamps(frame):
    """Bodies recognised by the lamp on their dial with the body's flat colour round it, whatever colour
    hangs in front. Each comes as a whole body's Blob, also when only part of it shows."""
    W, H, data, step = frame.width, frame.height, frame.bgra, LAMP_STEP
    cols = (W + step - 1) // step
    points = {}
    for y in range(int(H * TOP), int(H * BOTTOM), step):
        row = data[y * W * 4:(y + 1) * W * 4]
        red, green, blue = row[2::4 * step], row[1::4 * step], row[0::4 * step]
        hit = 0
        for r, g, b in _LAMP_TABLES:
            some = int.from_bytes(green.translate(g), "big")
            if some:
                some &= int.from_bytes(red.translate(r), "big")
            if some:
                hit |= some & int.from_bytes(blue.translate(b), "big")
        if hit:
            flags = hit.to_bytes(cols, "big")
            x = flags.find(1)
            while x >= 0:
                end = flags.find(0, x)
                end = cols if end < 0 else end
                if end - x < 10:  # wider is grass or a token
                    for i in range(x, end):
                        points[i, y] = red[i], green[i], blue[i]
                x = flags.find(1, end)
    lamps = []
    while points:
        first, colour = points.popitem()
        todo, group = [first], [(*first, colour)]
        while todo:
            x, y = todo.pop()
            for near in ((x - 1, y), (x + 1, y), (x, y - step), (x, y + step)):
                if near in points:
                    group.append((*near, points.pop(near)))
                    todo.append(near)
        if len(group) >= 2:
            lamps.append(group)
    lamps.sort(key=lambda g: -len(g))
    out = []
    for group in lamps[:LAMP_MOST]:
        blob = _lit_body(frame, group)
        if blob:
            out.append(blob)
    out.sort(key=lambda b: -b.points)
    kept = []
    for b in out:  # two green spots on one body: the one with more of the body round it
        if not any(_same_body(b, k) for k in kept):
            kept.append(b)
    return kept


def _lit_body(frame, group):
    W, H, data, step = frame.width, frame.height, frame.bgra, LAMP_STEP
    xs, ys = [p[0] * step for p in group], [p[1] for p in group]
    left, right, top, bottom = min(xs), max(xs) + step, min(ys), max(ys) + step
    body = _body_of((left + right) / 2, (top + bottom) / 2, W, H)
    if body is None:
        return None
    x, y, wide = body
    long, short = max(right - left, bottom - top), min(right - left, bottom - top)
    if not 0.045 * wide <= long <= 0.2 * wide + step or long > 2 * short:
        return None
    colour = sorted((p[2] for p in group), key=lambda c: c[1])[len(group) // 2]
    if len(group) < min((few for *ranges, few in LAMPS if all(a <= c <= b for c, (a, b) in zip(colour, ranges))),
                        default=W):
        return None
    (r0, r1), (g0, g1), (b0, b1) = [(c - high, c - low) for c, (low, high) in zip(colour, LAMP_BODY)]
    tall = BODY_TALL * wide
    x0, x1 = max(0, int(x - 0.47 * wide)), min(W, int(x + 0.47 * wide))
    looked, flat = 0, {}
    for py in range(max(0, int(y - tall / 2)), min(H, int(y + tall / 2)), STEP):
        row = data[(py * W + x0) * 4:(py * W + x1) * 4]
        looked += len(row[0::4 * STEP])
        for px, b, g, r in zip(range(x0, x1, STEP), row[0::4 * STEP], row[1::4 * STEP], row[2::4 * STEP]):
            if b0 <= b <= b1 and g0 <= g <= g1 and r0 <= r <= r1:
                flat.setdefault((r, g, b), []).append(px)
    if not flat:
        return None
    r, g, b = max(flat, key=lambda c: len(flat[c]))
    across = [px for c, found in flat.items() if max(abs(c[0] - r), abs(c[1] - g), abs(c[2] - b)) <= 3 for px in found]
    same = len(across)
    if same < MIN_POINTS or same < BODY_SHARE * looked:
        return None
    lamp_x = (left + right) / 2
    fewer = min(sum(px < lamp_x - 0.08 * wide for px in across), sum(px > lamp_x + 0.08 * wide for px in across))
    if fewer < SIDE * same and same < SIDE_SHARE * looked:
        return None
    return Blob(same, x, y, round(_wide(x, DROP / (y / H - HORIZON), W, H)), round(tall))


def position(blob, width, height):
    """Where the character stands seen from this sprinkler, or None if the patch can't be one (at or
    above the horizon, or far too wide or too thin for its distance)."""
    below = blob.y / height - HORIZON
    if below <= 0.05:
        return None
    away = DROP / below  # tiles from the camera to the sprinkler
    box, body = BODY * height / away, _wide(blob.x, away, width, height)
    if not 0.35 * box <= blob.width <= WIDEST * box or blob.width > 1.5 * box and not _whole(blob):
        return None
    closer = body / blob.width if blob.width > TOO_WIDE * body else 1.0
    return closer * (width / 2 - blob.x) * away / (SCALE * height), closer * (DEPTH - away)


def find_overhead(frame, covered=None):
    """Bodies in a picture taken from straight above, as Blobs of their whole box, biggest first."""
    if covered:
        frame = blank(frame, covered)
    return _bodies(frame, covered, _ABOVE_TABLES) or _bodies(frame, covered, _HAZED_TABLES)


def _bodies(frame, covered, tables):
    out = []
    for b in _patches(frame, tables):
        tile = _tile(b.y, frame.height)
        if covered and _cut_by(b, covered) or max(b.width, b.height) > WIDEST * tile or not _is_body(frame, b, tables):
            continue
        for i, other in enumerate(out):  # the two ends of one body, with the dial between them
            both = _join(b, other)
            if max(both.width, both.height) <= ABOVE_WIDE[1] * tile:
                out[i] = both
                break
        else:
            if b.points >= ABOVE_END:
                out.append(b)
    return sorted((b for b in out if b.points >= ABOVE_POINTS
                   and b.points * STEP ** 2 >= ABOVE_FULL * b.width * b.height), key=lambda b: -b.points)


def _tile(y, height):
    """How many pixels wide a tile is in that row, from straight above."""
    horizon, drop, scale, _here = ABOVE
    return scale * height * (y / height - horizon) / drop


def _join(a, b):
    left, right = min(a.x - a.width / 2, b.x - b.width / 2), max(a.x + a.width / 2, b.x + b.width / 2)
    top, bottom = min(a.y - a.height / 2, b.y - b.height / 2), max(a.y + a.height / 2, b.y + b.height / 2)
    return Blob(a.points + b.points, (left + right) / 2, (top + bottom) / 2, int(right - left), int(bottom - top))


def _is_body(frame, b, tables):
    """Whether a patch is in the Saturator's own colour or, behind something see-through, in one or two flat colours
    with its yellow dial beside them. A Blue Clay planter, a goo tile and a blue bee aren't."""
    W, data, reach = frame.width, frame.bgra, _tile(b.y, frame.height) / 3
    left, right = max(0, int(b.x - b.width / 2 - reach)), min(W, int(b.x + b.width / 2 + reach))
    red, green, blue = tables
    seen, dial = Counter(), 0
    for y in range(max(0, int(b.y - b.height / 2 - reach)), min(frame.height, int(b.y + b.height / 2 + reach)), STEP):
        row = data[(y * W + left) * 4:(y * W + right) * 4]
        for blueness, g, r in zip(row[0::4 * STEP], row[1::4 * STEP], row[2::4 * STEP]):
            if blue[blueness] and green[g] and red[r]:
                seen[r >> 2, g >> 2] += 1
            elif r > blueness + 35 and abs(r - g) < 40:
                dial += 1
    two = seen.most_common(2)
    if any(n >= MIN_POINTS and r << 2 <= TOLERANCE and abs((g << 2) - COLOUR[1]) <= TOLERANCE for (r, g), n in two):
        return True
    return sum(n for _colour, n in two) >= ABOVE_FLAT * seen.total() and dial >= DIAL_SHARE * seen.total()


def position_overhead(blob, width, height):
    """Where the character stands seen from this sprinkler, in a picture taken from straight above, or None."""
    horizon, drop, scale, here = ABOVE
    size = max(blob.width, blob.height) / _tile(blob.y, height)
    if size < ABOVE_WIDE[0]:
        return None
    away = drop / (blob.y / height - horizon)
    closer = ABOVE_BODY / size if size > ABOVE_WIDE[1] else 1.0
    return closer * (width / 2 - blob.x) * away / (scale * height), closer * (here - away)


def pick(places, expected, max_drift=MAX_DRIFT, clear_by=CLEAR_BY):
    """The place closest to the expected one; None if all are too far off or two fit about as well."""
    ranked = sorted((math.dist(p, expected), p) for p in places)
    if not ranked or ranked[0][0] > max_drift:
        return None
    # A sprinkler half hidden behind a bee shows as two patches close together: that is one place
    others = [d for d, p in ranked[1:] if math.dist(p, ranked[0][1]) > SAME]
    if others and others[0] <= max_drift and others[0] - ranked[0][0] < clear_by:
        return None
    return ranked[0][1]


class SprinklerSight:
    """look(expected) -> the character's place from your sprinkler, or None. Bees and effects hide it for
    moments, so it takes several screenshots and answers with the middle of the ones that show it.

    menu_open: set by whoever opens the quest menu over the field and clears it again (tasks.GatherTask).
    overhead: whether the camera looks straight down (Walker.overhead), so that places() reads its pictures that way."""

    def __init__(self, frame_source, wait, looks=6, gap=0.2, enough=3):
        self.frame_source, self.wait = frame_source, wait
        self.looks, self.gap, self.enough = looks, gap, enough
        self.menu_open = self.overhead = False
        self.rims = None  # says whether black and orange tokens count by their rims alone (rims.py)
        self.bubbles = None  # bubbles() says whether those are looked for while the Pop Star is on (bubbles.py)
        self.dangers = False  # whether the Coconut Crab's claws and red discs are looked for as well (claws.py)
        self.petals = None  # the colours of petals that are looked for instead of tokens (petals.py)

    def look(self, expected, max_drift=MAX_DRIFT):
        found = []
        for i in range(self.looks):
            place = self.once(expected, max_drift)
            if place:
                found.append(place)
                if len(found) >= self.enough:
                    break
            if i < self.looks - 1:
                self.wait(self.gap)
        if not found:
            return None
        xs, ys = sorted(p[0] for p in found), sorted(p[1] for p in found)
        return xs[len(xs) // 2], ys[len(ys) // 2]

    def once(self, expected, max_drift=MAX_DRIFT):
        """One screenshot's answer (about 30 ms)."""
        frame = self.frame_source()
        return None if frame is None else pick(self.places(frame), expected, max_drift)

    def places(self, frame):
        """Where the character may stand, seen from everything on the frame that looks like a sprinkler."""
        # Two or three pinned quests never were in the way; a longer list comes nearer to the character
        covered = behind_menu(frame) if self.menu_open else None
        if covered is None and pins_end() > PINS_SHORT:
            covered = 0, PINS_TOP, PINS_WIDTH, pins_end()
        blobs, position_ = ((find_overhead(frame, covered), position_overhead) if self.overhead
                            else (find_blobs(frame, covered=covered), position))
        return [p for p in (position_(b, frame.width, frame.height) for b in blobs) if p]


AXES = {"w": (0, 1), "s": (0, -1), "a": (-1, 0), "d": (1, 0)}


def shift(keys, tiles, turn=0):
    """(right, away) moved by holding keys for tiles, with the camera turned that many presses right; in the
    view before the turns."""
    dx, dy = sum(AXES[k][0] for k in keys if k in AXES), sum(AXES[k][1] for k in keys if k in AXES)
    if not (dx or dy):
        return 0.0, 0.0
    a = math.atan2(dx, dy) + math.radians(45 * turn)
    return tiles * math.sin(a), tiles * math.cos(a)


def spin(p, presses):
    """A place or move as seen with the camera turned `presses` to the right, in the view before those turns."""
    a = math.radians(45 * presses)
    return p[0] * math.cos(a) + p[1] * math.sin(a), p[1] * math.cos(a) - p[0] * math.sin(a)


class Track:
    """Where the character is, seen from the sprinkler, all through a gather: steps are counted, and every
    glimpse of the sprinkler corrects the count. Bees, effects and planters hide it most of the time
    (Mushroom, 2026-12-22: seen in 1 of 10 screenshots, never at the end of a round), so one look at the end
    of a round isn't enough; a glance a second during it is. Positions are in the view it started with.

    Told the time of every step (now), it also takes pictures looked through a while after they were taken (take):
    what was walked since is added to the place they show."""

    def __init__(self, sight, start=(0.0, 0.0), every=0.8):
        self.sight, self.every = sight, every
        self.x, self.y = start
        self.turn = self.tilt = 0
        self.last_glance = self.last_seen = self.began = self.last_hard = None
        self.doubt = None  # a glimpse far from the count: believed once a second one agrees
        self.doubt_since = None
        self.other = None  # (tiles from the count to another place where it may be, until when)
        self.settled = 0   # pictures against that place, see SETTLED
        self.walked = (0.0, 0.0)  # all steps so far, whatever glimpses say
        self.trail = deque()      # [when, walked, turn, tilt], the last TRAIL_S seconds
        self.turning = deque(maxlen=64)  # (from, to, presses to the right, walked then): turns no glimpse confirms yet
        self.turn_doubt = None    # (presses to the right that seem to be missing, when): a second picture decides
        self.turn_lost = 0        # as many, once it did, until somebody has taken note of it

    @property
    def place(self):
        return self.x, self.y

    def moved(self, keys, tiles, now=None):
        dx, dy = shift(keys, tiles, self.turn)
        self.x, self.y = self.x + dx, self.y + dy
        self.walked = self.walked[0] + dx, self.walked[1] + dy
        if self.doubt:
            self.doubt = self.doubt[0] + dx, self.doubt[1] + dy
        self.mark(now)

    def mark(self, now):
        if now is None:  # when it was there isn't known: no picture until now can be placed any more
            self.trail.clear()
            return
        self.trail.append([now, self.walked, self.turn, self.tilt])
        while len(self.trail) > 2 and self.trail[1][0] < now - TRAIL_S:
            self.trail.popleft()

    def turned(self, presses, began=None, now=None):
        self.turn += presses
        self.camera_moved(presses, began, now)

    def camera_moved(self, presses, began, now):
        """Turned (presses to the right) or tilted (0) between these two times."""
        if now is not None:
            self.turning.append((began, now, presses, self.walked))
        self.mark(now)

    def maybe(self, now):
        """Another place where the character may be, in tiles from the count, or None: a glimpse too far off to be
        believed yet, or the count before a jump (the sprinkler seen may be another player's)."""
        return self.other[0] if self.other and now < self.other[1] else None

    def set_other(self, place, now, seconds):
        self.other, self.settled = ((place[0] - self.x, place[1] - self.y), now + seconds), 0

    def unseen(self, now):
        """Seconds since the sprinkler was last seen (or first looked for)."""
        since = self.began if self.last_seen is None else self.last_seen
        return 0.0 if since is None else now - since

    def lost(self, now):
        """Unseen for LOST_S, and not looked for properly for as long."""
        return bool(self.sight) and self.tilt == 0 and self.unseen(now) > LOST_S and (
            self.last_hard is None or now - self.last_hard > LOST_S)

    def glance(self, now, force=False, hard=False):
        """Look once, if the last look is a while ago; hard: over several screenshots (about a second). True if the
        sprinkler was seen and believed. Not with the camera tilted, which the distances aren't worked out for
        (2026-12-22, Pine Tree: a pattern that tilts it was told it stood 13 tiles off)."""
        if self.sight is None or self.tilt or not (force or hard) and self.last_glance is not None \
                and now - self.last_glance < self.every:
            return False
        self.last_glance = now
        self.last_hard = now if hard else self.last_hard
        self.began = now if self.began is None else self.began
        # Steps into a wall are counted but not walked, so the longer it is unseen the further off the count
        # may be (2026-12-22, Rose: 6 to 11 tiles after two rounds, and the sprinkler in plain sight was
        # taken for somebody else's). Far ones still need a second glimpse that agrees.
        drift = min(25.0, MAX_DRIFT + self.unseen(now) / 5)
        seen = (self.sight.look if hard else self.sight.once)(spin(self.place, -self.turn), max(drift, OTHER))
        return seen is not None and self.believe(spin(seen, self.turn), drift, now)

    def believe(self, seen, drift, now, apart=0.0):
        """A glimpse says the character is at `seen` now. apart: seconds between two that are to agree."""
        off, before = math.dist(seen, self.place), self.place
        agrees = bool(self.doubt) and math.dist(seen, self.doubt) < 2
        if off > drift or off > FAR and not (agrees and now - (self.doubt_since or 0.0) >= apart):
            if off <= drift and not agrees:
                self.doubt, self.doubt_since = seen, now
            if self.maybe(now) is None or self.other[1] <= now + MAYBE_S:
                self.set_other(seen, now, MAYBE_S)
            return False
        self.x, self.y = seen
        if off > FAR:
            self.set_other(before, now, JUMPED_S)
        self.doubt, self.last_seen = None, now
        return True

    # -- pictures looked through while the character walks on
    def then(self, t):
        """[t, walked, turn, tilt] at that time; as far back as is known if that is too long ago; None with no trail."""
        after = None
        for step in reversed(self.trail):
            if step[0] <= t:
                if after is None:
                    return [t, *step[1:]]
                part = (t - step[0]) / (after[0] - step[0])
                return [t, tuple(a + part * (b - a) for a, b in zip(step[1], after[1])), *step[2:]]
            after = step
        return after

    def steady(self, t):
        """Whether the camera's direction at that time is known."""
        return bool(self.trail) and self.trail[0][0] <= t and not any(
            a - TURNING_S < t < b + TURNING_S for a, b, _n, _w in self.turning)

    def since(self, t):
        """(right, away) walked since that time."""
        then = self.then(t)
        return (self.walked[0] - then[1][0], self.walked[1] - then[1][1]) if then else (0.0, 0.0)

    def rescale(self, times, since):
        """The steps since then were so many times as long as they were counted. Returns by how much that moves the
        place; a glimpse since then has put right all before it."""
        dx, dy = self.since(since if self.last_seen is None else max(since, self.last_seen))
        by = dx * (times - 1), dy * (times - 1)
        self.x, self.y = self.x + by[0], self.y + by[1]
        first = (self.then(since) or [0, None])[1]
        for step in self.trail:
            if first and step[0] > since:
                step[1] = tuple(a + times * (b - a) for a, b in zip(first, step[1]))
        if self.trail:
            self.walked = self.trail[-1][1]
        return by

    def take(self, places, t):
        """What a picture taken at t shows (SprinklerSight.places). True if the sprinkler was seen and believed."""
        if self.sight is None or not self.steady(t) or self.last_seen is not None and t < self.last_seen:
            return False
        _t, walked, turn, tilt = self.then(t)
        if tilt:
            return False
        self.last_glance = t
        self.began = t if self.began is None else self.began
        gone = self.walked[0] - walked[0], self.walked[1] - walked[1]
        was = self.x - gone[0], self.y - gone[1]
        drift = min(25.0, MAX_DRIFT + self.unseen(t) / 5)
        seen = pick(places, spin(was, -turn), max(drift, OTHER))
        x, y = spin(seen, turn) if seen else (math.inf, math.inf)
        seen = x + gone[0], y + gone[1]
        self.check_turns(places, t, was, turn, walked)
        off = math.dist((x, y), was)
        if not (x < math.inf and self.believe(seen, drift, t, AGAIN_S)):
            return False
        if self.other and off <= FAR:
            there = was[0] + self.other[0][0], was[1] + self.other[0][1]
            seen_at = [spin(p, turn) for p in places]
            shown = any(math.dist(p, there) <= FAR and math.dist(p, (x, y)) > SAME for p in seen_at)
            self.settled = 0 if shown else self.settled + 1
            if self.settled >= SETTLED:
                self.other = None
        return True

    def check_turns(self, places, t, was, turn, walked):
        """Whether the game seems to have missed a press that turns the camera: then every step since went 45 degrees
        beside where it was counted to, and the picture shows the sprinkler just as far off as that makes for one of
        the turns since the last good glimpse. Two pictures have to say so. Only a sign, nothing is put right by it:
        with nothing but the sprinkler to go by, somebody else's in such a place looks the same."""
        if min((math.dist(spin(p, turn), was) for p in places), default=math.inf) <= FAR:
            self.turn_doubt = None
            if math.hypot(*was) > 2 * FAR:  # so far from the sprinkler a missed turn would show
                while self.turning and self.turning[0][1] < t - TURNING_S:
                    self.turning.popleft()
            return
        fits = []
        for _began, over, presses, before in self.turning:
            at = was[0] - walked[0] + before[0], was[1] - walked[1] + before[1]  # where it was turned
            for n in range(1, min(2, abs(presses)) + 1) if over < t else ():
                n = n if presses > 0 else -n
                x, y = spin((was[0] - at[0], was[1] - at[1]), -n)
                fits += [(math.dist(spin(p, turn - n), (at[0] + x, at[1] + y)), n) for p in places]
        off, n = min(fits, default=(math.inf, 0))
        if off > TURN_FITS:
            self.turn_doubt = None if places else self.turn_doubt
        elif not self.turn_doubt or self.turn_doubt[0] != n:
            self.turn_doubt = n, t
        elif t - self.turn_doubt[1] >= AGAIN_S:
            self.turn_lost, self.turn_doubt = n, None
            self.turning.clear()
