"""Works out from the picture where in the field the character stands, so that the sprinkler goes in the field's middle.

A way in ends up to 20 tiles from where it ended the last time (2026-12-23, Pumpkin: the cannon flight came down in
the Cactus field in front of it), so steps counted from there can't find the middle. The ground can: it is flat, the
camera always has the same tilt, so every spot on screen is a spot on the ground, and a field is a rectangle full of
flowers one tile apart on green. The ground round the character is cut into squares of a tile. A square with both green
and flower colours in it is field, any other isn't. Then the rectangle of the field's known size is laid where it
holds the most field and leaves the least right outside its edges.

Places are (x, y) in tiles from the character, x right and y ahead on the field's arrival view, whichever way the
camera looks.
"""

import math
from dataclasses import dataclass, replace

# The camera all the way out on a 1920x1009 game area, fitted on the flowers 2026-12-23: with these the squares come
# out one tile wide and long, near and far, in ten fields. A spot `far` tiles in front of the camera and x beside it is
# on screen at (middle + SCALE * x / far, HORIZON + GROUND / far), all as shares of the height.
HEIGHT = 1009
HORIZON, GROUND, SCALE = 200 / HEIGHT, 5450 / HEIGHT, 778 / HEIGHT
CAMERA = 16.0    # tiles from the camera to the character
REACH = 36       # tiles looked at round the character
NEAREST, FURTHEST = 6.0, 46.0  # tiles from the camera; further off a flower's colours run into the green
POINTS = 4       # looked at along each side of a square
# What lies over the ground, in pixels of 1920x1009: (left, top, right, bottom) of the hotbar and the messages
COVERED = ((685, 860, 1355, 1009), (1555, 785, 1920, 1009))
GREEN, RED, BLUE, WHITE, OTHER = range(5)

RING = 2         # squares right outside the edge that count against a place when they are field
APART = 3        # tiles; places closer than this are one place
SIDE_PAIRS, SIDE_CLEAR = 6, 0.6   # squares along an edge that must show it, and the share of them that does
SIDE_DROP = 0.33   # how much fuller of field the two rows inside an edge are than the three outside
LIKELY_FULL = 0.72  # the same, for a place that was seen from all sides but has a doubt left
SMALL_DOUBTS = ("flowers go on past", "flowers show past", "too few edges")
LIKELY_FAR = 10  # tiles; further off than that a doubt is one too many
FULL = 0.55      # share of the squares seen in the rectangle that are field
NEAR, FAR = 2.0, 30.0  # tiles from the middle that are near enough, and that no way in is ever off
MIX_OFF = 0.22   # how far the flower colours may be from the field's own


def kind(r, g, b):
    """What a pixel shows. Only ratios count, as at night everything is at half its brightness."""
    if g > 1.6 * r and 1.25 * g >= b and g > r + 8:
        return GREEN  # also behind a bubble, which takes the red away
    high, low = max(r, g, b), min(r, g, b)
    if high < 30:
        return OTHER
    if r > 1.6 * g and r > 1.5 * b:
        return RED
    if b > 1.45 * g and b > 1.45 * r:
        return BLUE
    if low >= 0.72 * high or g == high and low >= 0.55 * high:
        return WHITE  # or, far off, white and green in one
    return OTHER


_KINDS = bytes(kind(8 * r + 4, 8 * g + 4, 8 * b + 4) for r in range(32) for g in range(32) for b in range(32))


def _view(frame, scale):
    """pixel(x, y) of the ground x tiles beside the character and y ahead of it as the camera looks, or None.
    scale: how much bigger than usual the ground shows, as something keeps the camera closer (see flower_size)."""
    W, H, data, kinds = frame.width, frame.height, frame.bgra, _KINDS
    mid, wide, drop, top, bottom = W / 2, SCALE * H, GROUND * H, HORIZON * H, H - 5
    unit = HEIGHT / H
    covered = [((a - 960) / unit + mid, b / unit, (c - 960) / unit + mid, d / unit) for a, b, c, d in COVERED]

    def pixel(x, y):
        x, y = x * scale, y * scale
        far = y + CAMERA
        if not NEAREST <= far <= FURTHEST:
            return None
        px, py = mid + wide * x / far, top + drop / far
        if not 0 <= px < W or not 0 <= py < bottom:
            return None
        if -1.4 < x < 1.4 and -1 < y < 13:  # the character itself
            return None
        for a, b, c, d in covered:
            if a < px < c and b < py < d:
                return None
        i = (int(py) * W + int(px)) * 4
        return kinds[data[i + 2] >> 3 << 10 | data[i + 1] >> 3 << 5 | data[i] >> 3]
    return pixel


def flower_size(frame):
    """How big the flowers' squares show, 1.0 being the camera all the way out: bigger when a wall or tree behind
    keeps the camera closer. None when no regular flowers are seen near the character."""
    pixel = _view(frame, 1.0)
    lags = range(27)
    found = []
    rows = [[(-11 + 0.1 * i, -8 + 0.6 * q) for i in range(221)] for q in range(22)]
    beside = [side + 0.9 * q for side in (-13, 2) for q in range(12)]
    rows += [[(x, -8 + 0.1 * i) for i in range(181)] for x in beside]
    for part in (rows[:22], rows[22:]):
        sums, counts = [0.0] * len(lags), [0] * len(lags)
        for points in part:
            line = [pixel(x, y) for x, y in points]
            known = [k == GREEN for k in line if k is not None and k != OTHER]
            if len(known) < 60:
                continue
            mean = sum(known) / len(known)
            if not 0.15 < mean < 0.95:
                continue
            values = [None if k is None or k == OTHER else (k == GREEN) - mean for k in line]
            for lag in lags:
                both = [a * b for a, b in zip(values, values[lag:]) if a is not None and b is not None]
                sums[lag] += sum(both)
                counts[lag] += len(both)
        if min(counts) < 200 or not sums[0]:
            continue
        same = [s / c for s, c in zip(sums, counts)]
        same = [v / same[0] for v in same]
        tops = [n for n in range(7, 26) if same[n] >= same[n - 1] and same[n] > same[n + 1] and same[n] > 0.12]
        if tops:
            best = max(same[n] for n in tops)
            if any(n in (9, 10, 11) and same[n] >= 0.4 * best for n in tops):
                return 1.0
            n = next(n for n in tops if same[n] >= 0.75 * best)  # its double shows up as well
            a, b, c = same[n - 1:n + 2]
            found.append((n + 0.5 * (a - c) / ((a - 2 * b + c) or 1)) / 10)
    if len(found) < 2 or abs(found[0] - found[1]) > 0.07 * found[0]:
        return None
    return sum(found) / 2


class Ground:
    """The squares round the character that were seen: (i, j) reaches from i to i + 1 to the right and j to j + 1
    ahead."""

    def __init__(self):
        self.field = {}    # square -> whether flowers grow there
        self.colours = {}  # square -> (red, blue, white) points, of the flowers near enough to tell them

    def look(self, frame, turns=0, scale=1.0):
        """Add what a picture shows, taken with the camera turned `turns` presses (45 degrees each) to the right."""
        pixel = _view(frame, scale)
        cos, sin = math.cos(math.radians(45 * turns)), math.sin(math.radians(45 * turns))
        inner = [((u + 0.5) / POINTS, (v + 0.5) / POINTS) for u in range(POINTS) for v in range(POINTS)]
        most, colours_to = len(inner), (CAMERA + 14) / scale
        reach = FURTHEST / scale
        side = 960 / HEIGHT / SCALE  # how far to the side the picture shows, a tile ahead
        for i in range(-REACH, REACH):
            for j in range(-REACH, REACH):
                x, y = (i + 0.5) * cos - (j + 0.5) * sin, (i + 0.5) * sin + (j + 0.5) * cos
                far = y + CAMERA / scale
                if not 0 < far < reach or abs(x) > side * far + 1:
                    continue
                n = [0] * 5
                for u, v in inner:
                    k = pixel((i + u) * cos - (j + v) * sin, (i + u) * sin + (j + v) * cos)
                    if k is not None:
                        n[k] += 1
                seen = sum(n)
                if seen < 0.6 * most:
                    continue
                flowers = n[RED] + n[BLUE] + n[WHITE]
                is_field = n[GREEN] >= 0.2 * seen and flowers >= 0.08 * seen and n[OTHER] <= 0.3 * seen
                # What hides the ground in one view doesn't in another; flowers aren't seen where there are none
                self.field[i, j] = is_field or self.field.get((i, j), False)
                if is_field and far < colours_to:
                    self.colours[i, j] = n[RED], n[BLUE], n[WHITE]


# Reasons not to be sure that leave open whether it is the right field at all
UNKNOWN = ("other flowers", "flowers too far to tell", "too few flowers seen", "two places fit",
           "seen from one side only")


@dataclass(frozen=True)
class Found:
    middle: tuple     # the field's middle from the character, (right, ahead)
    sides: tuple      # which edges were seen: "left", "near", "right", "far"
    full: float       # share of the squares seen in the rectangle that are field
    mix: tuple        # (red, blue, white) shares of its flowers, or None
    why: str          # "" when sure, else what is missing
    size: tuple       # flowers wide and long
    likely: bool = False  # not sure, but good enough to go by once it has been looked at from all sides

    @property
    def sure(self):
        return not self.why

    @property
    def beside(self):
        """Whether the character stands outside this field, whose own flowers and edge toward the character are seen. On
        another height a field looks bigger or smaller than it is, so the rest needn't fit (Pumpkin from Cactus)."""
        (x, y), (wide, long) = self.middle, self.size
        toward = {side for side, out in (("left", x - wide / 2), ("near", y - long / 2), ("right", -x - wide / 2),
                                         ("far", -y - long / 2)) if out > 0}
        return bool(toward) and toward <= set(self.sides) and self.why not in UNKNOWN

    def after_all_sides(self):
        """This place, seen from all sides (or all but one): good enough when the character stands in it, most of it
        shows its flowers and so does an edge each way. What is left are flowers past an edge: a leaf, a player's
        balloon, or the field being a tile longer than thought (2026-12-23: six fields, all within 2 tiles by eye.
        Pine Tree, two thirds seen and one edge, was 4 off)."""
        (x, y), (wide, long), sides = self.middle, self.size, set(self.sides)
        doubt = self.why.startswith(SMALL_DOUBTS)
        fits = doubt and self.full >= LIKELY_FULL and sides & {"left", "right"} and sides & {"near", "far"} \
            and abs(x) < wide / 2 and abs(y) < long / 2 and math.hypot(x, y) <= LIKELY_FAR
        return replace(self, why="", likely=True) if fits else self

    @property
    def step(self):
        """Where to walk for a better look, (right, ahead): to the middle, or as far as the edges seen tell. (0, 0)
        when they tell nothing."""
        x, y = self.middle
        if self.beside:
            return self.middle
        if self.why not in ("", "too few edges seen"):
            return 0.0, 0.0
        return x if {"left", "right"} & set(self.sides) else 0.0, y if {"near", "far"} & set(self.sides) else 0.0


def _rows(wide, long, round_):
    """(left, right) of each row of the field from near to far, in squares from its left edge."""
    if not round_:
        return [(0, wide)] * long
    half = [math.sqrt(1 - ((j + 0.5) / long * 2 - 1) ** 2) * wide / 2 for j in range(long)]
    return [(round(wide / 2 - r), round(wide / 2 + r)) for r in half]


def find(ground, size, mix=None, play=(0, 0), round_=False):
    """Where the field lies: a Found, or None when no flowers were seen. size: how many flowers it is wide and long on
    the arrival view; play: by how many that may be wrong, and then both edges have to be seen. mix: the field's own
    flower colours (red, blue, white), to tell it from the field next to it."""
    if sum(ground.field.values()) < 40:
        return None
    n = 2 * REACH + 1
    sums = [[0] * n]  # sums[j][i]: the field squares less the others, of all nearer and further left
    for j in range(-REACH, REACH):
        row, total = [0], 0
        for i, above in zip(range(-REACH, REACH), sums[-1][1:]):
            f = ground.field.get((i, j))
            total += 0 if f is None else 1 if f else -1
            row.append(total + above)
        sums.append(row)
    clip = [0] * 60 + list(range(n)) + [n - 1] * 60

    def held(left, near, right, far):
        up, down = sums[clip[far + 60]], sums[clip[near + 60]]
        left, right = clip[left + 60], clip[right + 60]
        return up[right] - up[left] - down[right] + down[left]
    scored = []
    for wide in range(size[0] - play[0], size[0] + play[0] + 1):
        for long in range(size[1] - play[1], size[1] + play[1] + 1):
            rows = _rows(wide, long, round_)
            for left in range(REACH - wide - 14, REACH + 15):
                for near in range(REACH - long - 26, REACH + 27):
                    if round_:
                        inside = sum(held(left + a, near + j, left + b, near + j + 1) for j, (a, b) in enumerate(rows))
                        both = sum(held(left + a - RING, near + j, left + b + RING, near + j + 1)
                                   for j, (a, b) in enumerate(rows))
                    else:
                        inside = held(left, near, left + wide, near + long)
                        both = held(left - RING, near - RING, left + wide + RING, near + long + RING)
                    scored.append((2 * inside - both, left - REACH, near - REACH, wide, long))
    scored.sort(reverse=True)
    places = []
    for place in scored[:20000]:
        if place[0] < 0.4 * scored[0][0] or len(places) == 8:
            break
        x, y = place[1] + place[3] / 2, place[2] + place[4] / 2
        if all(max(abs(x - p[1] - p[3] / 2), abs(y - p[2] - p[4] / 2)) > APART for p in places):
            places.append(place)
    found = [(_judge(ground, left, near, wide, long, _rows(wide, long, round_), mix, play, round_), score)
             for score, left, near, wide, long in places]
    own = [f for f in found if f[0].why != "other flowers"]
    if not own:
        return found[0][0]
    best, score = own[0]
    if best.sure and any(f.sure and s > 0.9 * score for f, s in own[1:]):
        return replace(best, why="two places fit")
    return best


def _judge(ground, left, near, wide, long, rows, mix, play, round_):
    field = ground.field
    inside = [(left + i, near + j) for j, (a, b) in enumerate(rows) for i in range(a, b)]
    known = [field[q] for q in inside if q in field]
    full = sum(known) / len(known) if known else 0.0
    edges = {side: [] for side in ("left", "near", "right", "far")}
    for j, (a, b) in enumerate(rows):
        edges["left"].append(((left + a, near + j), (-1, 0)))
        edges["right"].append(((left + b - 1, near + j), (1, 0)))
    for i in range(wide):
        up = [j for j, (a, b) in enumerate(rows) if a <= i < b]
        if up:
            edges["near"].append(((left + i, near + up[0]), (0, -1)))
            edges["far"].append(((left + i, near + up[-1]), (0, 1)))
    seen, wrong = [], None
    for side, squares in edges.items():
        shows = goes_on = pairs = 0

        def grown(*lines):
            there = [(i + k * di, j + k * dj) for (i, j), (di, dj) in squares for k in lines]
            return [field[q] for q in there if q in field]
        rim, inner, outer = grown(0, -1, -2), grown(0, -1), grown(1, 2, 3)
        if len(rim) >= 12 and sum(rim) < 0.15 * len(rim):
            wrong = f"nothing grows at the {side} edge"
        for (i, j), (di, dj) in squares:
            within = [field.get((i - k * di, j - k * dj)) for k in (0, 1, 2)]
            beyond = [field.get((i + k * di, j + k * dj)) for k in (1, 2, 3)]
            if None in within or None in beyond or sum(within) < 2:
                continue  # not in the picture, or something stands on it
            pairs += 1
            shows += sum(beyond) <= 1 and not beyond[1]
            goes_on += sum(beyond) >= 2
        if pairs >= SIDE_PAIRS:
            drop = sum(inner) / len(inner) - sum(outer) / len(outer)
            if shows >= SIDE_CLEAR * pairs and drop >= SIDE_DROP:
                seen.append(side)
            elif goes_on > 0.5 * pairs and not round_:  # beyond a round field's rim is more of its rim
                wrong = f"flowers go on past the {side} edge"
    counts = [ground.colours[q] for q in inside if q in ground.colours]
    total = sum(map(sum, counts))
    own = tuple(round(sum(c[k] for c in counts) / total, 2) for k in range(3)) if total >= 100 else None
    for side in seen:  # bees and bubbles can look like an edge: then more of the same flowers show further out
        squares = [(i + k * di, j + k * dj) for (i, j), (di, dj) in edges[side] for k in range(1, 9)]
        there = [field[q] for q in squares if q in field]
        if sum(there) > 0.2 * len(there):
            beyond = [ground.colours[q] for q in squares if q in ground.colours]
            n = sum(map(sum, beyond))
            if not own or n < 100 or max(abs(sum(c[k] for c in beyond) / n - own[k]) for k in range(3)) < MIX_OFF:
                wrong = wrong or f"flowers show past the {side} edge"
    # A strip right across without flowers: that is the gap between two fields
    gap = False
    for lines in ([[(left + i, near + j) for i in range(wide)] for j in range(1, long - 1)],
                  [[(left + i, near + j) for j in range(long)] for i in range(1, wide - 1)]):
        for line in lines:
            there = [field[q] for q in line if q in field]
            gap = gap or len(there) >= 10 and sum(there) < 0.12 * len(there)
    across, along = {"left", "right"} & set(seen), {"near", "far"} & set(seen)
    if mix and own and max(abs(a - b) for a, b in zip(own, mix)) > MIX_OFF:
        why = "other flowers"
    elif mix and not own:
        why = "flowers too far to tell"
    elif full < FULL:
        why = "too few flowers seen"
    elif gap:
        why = "a gap across it"
    elif wrong:
        why = wrong
    elif len(across) < 1 + bool(play[0]) or len(along) < 1 + bool(play[1]):
        why = "too few edges seen"
    else:
        why = ""
    return Found((left + wide / 2, near + long / 2), tuple(seen), round(full, 2), own, why, (wide, long))


class FieldSight:
    """Looks for a field in the game's picture. capture: the game's picture now, or None."""

    def __init__(self, capture):
        self.capture = capture

    def look(self, field, turn, turned=0):
        """A Found or None. turn(presses) turns the camera, which is `turned` presses to the right of the field's
        arrival view. When one picture doesn't tell, it looks the other ways too; the camera ends up as it was.
        A middle to walk to, in this field or beside it, has to come out the same with a second picture from another
        side: a bubble or a dark tree that looks like the field's edge from one side doesn't from the other."""
        ground, found, at, before, agreed, seen = Ground(), None, 0, None, None, 0
        for way in (0, 4, 2, 6):
            if way != at:
                turn(way - at)
                at = way
            frame = self.capture()
            if frame is None:
                continue
            size = flower_size(frame)
            if size is None or size >= 2.5:
                continue  # no telling how far away anything in it is
            ground.look(frame, turned + way, max(1.0, size))
            seen += 1
            found = find(ground, **field)
            place = found.middle if found and (found.sure or found.beside) else None
            agreed = place and before and math.dist(place, before) <= APART
            if found and found.sure and (agreed or math.hypot(*place) <= NEAR):
                break
            before = place
        else:
            if before and not agreed:
                found = replace(found, why="seen from one side only")
            elif found and seen >= 3:  # one may be hidden behind a leaf
                found = found.after_all_sides()
        if at:
            turn(-at)
        return found


def walk_to_middle(look, step, tries=4):
    """Walk to the field's middle: look (a Found or None), step(right, ahead), look again. Returns (how far that was
    in all, how many looks, "" or why it isn't sure to be the middle). Not sure, the character goes back to where it
    was, unless that was beside the field and the last look showed it inside: then it stays there."""
    moved, beside, found, why = [], False, None, f"not there after {tries} looks"
    for looks in range(1, tries + 1):
        found = look()
        x, y = found.step if found else (0.0, 0.0)
        far = math.hypot(x, y)
        if found and found.sure and far <= (APART if found.likely else NEAR):
            if far >= 0.5:
                step(x, y)
                moved.append((x, y))
            why = ""
            break
        if moved and found and found.why.startswith(SMALL_DOUBTS) and math.hypot(*found.middle) <= NEAR:
            why = ""  # where the last look sent it, this one sees the same middle
            break
        if far < 1 or far > FAR:
            why = "no flowers seen" if found is None else found.why or "too far off"
            break
        beside = beside or not moved and found.beside
        step(x, y)
        moved.append((x, y))
    inside = found and not found.beside and found.why not in UNKNOWN
    if why and not (beside and inside):
        for x, y in reversed(moved):
            step(-x, -y)
        moved = []
    return (round(sum(x for x, _y in moved), 1), round(sum(y for _x, y in moved), 1)), looks, why
