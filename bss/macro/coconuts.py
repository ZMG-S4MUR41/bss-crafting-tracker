"""Falling coconuts: finds where they will land in a picture taken from straight above (camera.OVERHEAD), says how
long that still takes, and chooses the ones the character can stand under in time.

Who stands under one gets pollen out of the bag as honey, a stack of Haste, and with the Coconut Clogs Coconut Haste.
The Coconut Canister drops five of them, half a second apart, with every fifth stack of Inspire and when a mob hurts the
character (wiki, "Coconut", "Coconut Canister", "Coconut Clogs", 2026-12-27; of harm from these it says nothing). The
Coconut Crab's hurt: where that may come the camera stays level (tasks.tend_camera), and beside it only the red discs of
its own are looked for, to keep away from them (claws.py, dodge.py).

Where one lands a flat green disc lies on the flowers. It comes on thin, is full after some 0.8 seconds and stays so for
2.3 more; then the coconut is there and the disc is gone. So only while it still gets thicker does its colour say how much
time is left, and who stands on one stays until it is gone. The coconut itself shows only in the last half second.

What this rests on: 1,271 pictures of 2026-12-26 and 27, most from above and three seconds and more apart. All that
find() took, and what it nearly took, looked at by eye: 33 discs in 19 of those from above and nothing else; one on green
goo it misses, and very thin ones it leaves for the next picture. And one disc in grey pictures of a level camera, ten a second, up to its end.
How it goes on in time is from four discs filmed from their beginning to their end in Pineapple (9 pictures a second,
2026-12-27). Before that the times here were too short, and the character walked away 0.8 s too soon.
How near is near enough was never measured.
"""

import math
from typing import NamedTuple

from bss.macro.camera import OVERHEAD, view
from bss.macro.tokens import _bits, _feed, _patches, _tables, covered

ACROSS = 5.2          # tiles; 5.17 to 5.33 in four that nothing covers
VIEW = view(0.0, OVERHEAD)
STEP = 8              # every so many pixels, both ways
SIDES = 330, 1640     # columns of a picture 1920 wide. Further out is too far to walk; on the left is the quest menu
_MAYBE = _tables([((0, 180), (125, 255), (0, 195))])  # any green that can be a disc's, for a quick look
GREEN = 95            # so much more green than red and blue; grass has at most 75, and green goo up to 100
PATCH = 60            # points that make a patch worth a closer look (a whole disc has 800), and so many looks at most
LOOKS = 6
THICK = 118           # a disc's own green, as 6 of 10 of its points are below it: thinner, goo looks like it
FILLED, ROUND = 0.4, 0.12  # share of green in it at least (bees and numbers lie on it), and just outside it at most
SHOWS = 0.45          # share of it that lies in the picture and not under a button, at least
# Its green -> seconds until it lands, at most: a full one (205 and more) may have been so for long, and with something
# on it or under it one looks thinner than it is. So the least time counts (Coconuts.saw)
LEFT = ((108, 3.2), (140, 2.9), (170, 2.65), (205, 2.35))
# The disc the character stands on, with its bees and balloons on it: the share of green in a disc's round near it, and
# how much more than just outside. In the film 0.31 to 0.71 until it landed, and 0.2 without one
UNDER, MORE = 0.27, 0.18
UNDER_AT = [(0.7 * i, 0.7 * j) for i in range(-3, 4) for j in range(-3, 4) if math.hypot(i, j) < 3.2]

# -- which one to stand under. How near is near enough was never measured: this is well inside the disc
REACH = 1.5           # tiles from its middle
FAR = 12.0            # tiles; the furthest one that is walked to
SAME = 2.0            # tiles; two discs in two pictures this close together are one
SPARE = 0.1           # seconds it wants to be there before
LAST = 0.15           # a disc that still shows is not hit yet: it has at least so many seconds left
STANDS = 3.0          # tiles; the disc round the character is the one that is at most so far from it
WAIT = 0.3            # seconds to wait on when it should have landed. Its disc is hidden or gone by then
MISSED = 2            # so many pictures in a row without its disc and it was none, unless it is about to land
LONGEST = 4.0         # seconds; what shows for longer is something else that is green. A disc shows for about 3.2
HASTY = 1.0           # Coconut Haste not seen for so many seconds is over; if it shows again another one was caught


class Coconut(NamedTuple):
    """x tiles to the right of the character, y tiles ahead of it, as tokens.Token; left: seconds until it lands, at most.
    None: only that the disc the character stands on is still there."""
    kind: str
    x: float
    y: float
    sure: float
    left: float | None


def time_left(green):
    """Seconds until a disc of that green is hit, at most."""
    if green <= LEFT[0][0]:
        return LEFT[0][1]
    for (low, more), (high, less) in zip(LEFT, LEFT[1:]):
        if green <= high:
            return more + (less - more) * (green - low) / (high - low)
    return LEFT[-1][1]


def place(x, y, width, height):
    """The tiles (to the right, ahead) from the character to what lies on the flowers at a pixel."""
    far = VIEW.drop / (y / height - VIEW.horizon)
    return (x - width / 2) * far / (VIEW.scale * height), far - VIEW.here


def pixel(x, y, width, height):
    """The other way round."""
    far = VIEW.here + y
    return width / 2 + x * VIEW.scale * height / far, (VIEW.drop / far + VIEW.horizon) * height


def _spread(low, high, half):
    """Middles for discs side by side from low to high."""
    if high - low <= 2.4 * half:
        return [(low + high) / 2]
    n = min(4, math.ceil((high - low) / half) - 1)
    return [low + half + (high - low - 2 * half) * i / (n - 1) for i in range(n)]


def _and(one, other):
    return (int.from_bytes(bytes(one), "big") & int.from_bytes(other, "big")).to_bytes(len(other), "big")


class _Picture:
    """The points of a picture that are green enough, and the ones where the field shows at all, as rows of bytes."""

    def __init__(self, frame, menu_open):
        W, H, data = frame.width, frame.height, frame.bgra
        self.height, self.data = H, data
        self.left, right = (round(side * W / 1920) // STEP * STEP for side in SIDES)
        self.cols, self.top, self.bytes = (right - self.left) // STEP, 72, W * 4
        self.rows = range(self.top, H, STEP)
        self.seen = [bytearray(b"\1" * self.cols) for _ in self.rows]
        for left, top, right, bottom in [*covered(W, H, menu_open), _feed(W)]:
            a, b = self._col(left), self._col(right + STEP - 1)
            if a < b:
                for row in range(max(0, (top - self.top) // STEP), min(len(self.rows), -((self.top - bottom) // STEP))):
                    self.seen[row][a:b] = bytes(b - a)
        self.green = []
        for i, seen in enumerate(self.seen):
            start, row = (self.top + i * STEP) * self.bytes + 4 * self.left, bytearray(self.cols)
            maybe = _bits(data[start:start + 4 * STEP * self.cols], _MAYBE, STEP)
            a, b = maybe.find(1), maybe.rfind(1) + 1
            if b - a > 2:  # only there is it worth the sums
                row[a:b] = _and([v > GREEN for v in self.more_green(i, a, b)], seen[a:b])
            self.green.append(row)

    def _col(self, x):
        return min(self.cols, max(0, (x - self.left) // STEP))

    def more_green(self, row, a, b):
        """How much more green than red and blue the points a to b of a row have."""
        start = (self.top + row * STEP) * self.bytes + 4 * self.left
        first, last, step = start + 4 * STEP * a, start + 4 * STEP * b, 4 * STEP
        data = self.data
        return [g - (r if r > b else b) for b, g, r in
                zip(data[first:last:step], data[first + 1:last:step], data[first + 2:last:step])]

    def radius(self, row):
        """Half a disc, in points, with its middle in that row."""
        return ACROSS / 2 * VIEW.scale * self.height * self._below(row) / VIEW.drop / STEP

    def _below(self, row):
        return (self.top + row * STEP) / self.height - VIEW.horizon

    def chords(self, x, y, radius):
        """(row, first point, one past the last) of a circle, as far as it lies in the picture."""
        for row in range(max(0, math.ceil(y - radius)), min(len(self.rows), int(y + radius) + 1)):
            half = math.sqrt(max(0.0, radius * radius - (row - y) ** 2))
            a, b = max(0, math.ceil(x - half)), min(self.cols, int(x + half) + 1)
            if a < b:
                yield row, a, b

    def count(self, x, y, radius):
        """(green points, points where the field shows) in a circle."""
        green = seen = 0
        for row, a, b in self.chords(x, y, radius):
            green += self.green[row].count(1, a, b)
            seen += self.seen[row].count(1, a, b)
        return green, seen

    def fit(self, x, y):
        """(share of a disc's points that are green, share of it that shows)."""
        radius = 0.96 * self.radius(y)
        green, seen = self.count(x, y, radius)
        return green / max(1, seen), seen / (math.pi * radius ** 2)

    def round_it(self, x, y):
        """The share of green points just outside a disc."""
        near, wide = (self.count(x, y, self.radius(y) * r) for r in (1.08, 1.3))
        return (wide[0] - near[0]) / max(1, wide[1] - near[1])

    def middle(self, patch):
        """Where a disc fits best on a patch: the most green in it, the least round it."""
        def good(at):
            radius = self.radius(at[1])
            (green, seen), wide = self.count(*at, 0.98 * radius), self.count(*at, 1.25 * radius)
            return green - (wide[0] - green) - 0.35 * (seen - green)
        points, over, down, *_kinds, left, right, top, bottom = patch
        starts, half = [(over / points, down / points)], self.radius((top + bottom) / 2)
        if max(right - left, bottom - top) > 2.4 * half:  # more than one, or one on something green
            starts += [(x, y) for x in _spread(left, right, half) for y in _spread(top, bottom, half)]
        most, best = max((good(at), at) for at in starts)
        for step in (6, 3, 1.5, 0.75):
            for _ in range(5):
                score, at = max((good(at), at) for at in ((best[0] + step, best[1]), (best[0] - step, best[1]),
                                                          (best[0], best[1] + step), (best[0], best[1] - step)))
                if score <= most:
                    break
                best, most = at, score
        return best

    def take_out(self, x, y):
        """The green of a disc, as 6 of 10 of its green points are below it. It is no part of another disc then."""
        found = []
        for row, a, b in self.chords(x, y, self.radius(y) + 0.5):
            found += [v for v, green in zip(self.more_green(row, a, b), self.green[row][a:b]) if green]
            self.green[row][a:b] = self.seen[row][a:b] = bytes(b - a)
        return sorted(found)[len(found) * 6 // 10] if found else 0


def _under(picture, frame):
    """The disc the character stands on or beside, or None."""
    best = None
    for x, y in UNDER_AT:
        at_x, at_y = pixel(x, y, frame.width, frame.height)
        at = (at_x - picture.left) / STEP, (at_y - picture.top) / STEP
        filled = picture.fit(*at)[0]
        if filled >= UNDER:
            more = filled - picture.round_it(*at)
            if more >= MORE and (best is None or more > best[0]):
                best = more, Coconut("coconut", x, y, filled, None)
    return best and best[1]


def find(frame, menu_open=False):
    """The falling coconuts of one picture taken from straight above, the next to land first; at the end, with no time, the
    one the character stands on when that can't be told apart any more."""
    picture, discs, out = _Picture(frame, menu_open), [], []
    whole = [bytes(row) for row in picture.green], [bytes(row) for row in picture.seen]
    for _ in range(LOOKS):
        patch = max(_patches([(i, bytes(row)) for i, row in enumerate(picture.green) if 1 in row]), default=None,
                    key=lambda p: p[0])
        if patch is None or patch[0] < PATCH:
            break
        x, y = picture.middle(patch)
        filled, shows = picture.fit(x, y)
        green = picture.take_out(x, y)
        if not green:  # the disc went elsewhere: this patch can't be one
            for row in range(patch[8], patch[9]):
                picture.green[row][patch[6]:patch[7]] = bytes(patch[7] - patch[6])
        elif filled >= FILLED and shows >= SHOWS and green >= THICK:
            discs.append((x, y, filled, green))
    for x, y, filled, green in discs:  # another disc beside it is no reason against it, anything else green is
        picture.green, picture.seen = (list(map(bytearray, rows)) for rows in whole)
        for other in discs:
            if other[:2] != (x, y):
                picture.take_out(*other[:2])
        round_it = picture.round_it(x, y)
        if round_it <= ROUND:
            at = place(picture.left + x * STEP, picture.top + y * STEP, frame.width, frame.height)
            out.append(Coconut("coconut", *at, min(1.0, 0.5 + (filled - FILLED) - round_it), time_left(green)))
    picture.green, picture.seen = (list(map(bytearray, rows)) for rows in whole)
    under = _under(picture, frame) if any(1 in row for row in whole[0]) else None
    out.sort(key=lambda c: c.left)
    return [*out, under] if under and all(math.hypot(c.x, c.y) > STANDS for c in out) else out


class Falling:
    """One on its way down: its place seen from the sprinkler, and when it lands."""

    def __init__(self, place, lands, t):
        self.place, self.lands, self.began, self.last, self.missed = place, lands, t, t, 0

    def until(self):
        """So long it is worth waiting there: a little longer than it was seen, whatever the time said."""
        return min(max(self.lands, self.last) + WAIT, self.began + LONGEST)


class Coconuts:
    """The ones that are falling now, for one stay in a field. All places are seen from the sprinkler."""

    def __init__(self):
        self.falling, self.target = [], None
        self.done = []  # [place, last seen] of those that are over; while one still shows there it is no new one
        self.seen = self.under = self.hastes = 0  # so many seen, stood under when they landed, and Coconut Hastes begun
        self.tiles = 0.0
        self.hasty = None  # when Coconut Haste was last seen

    def saw(self, found, here, t):
        """A picture of time t, taken from `here`: [(place, seconds left at most, or None: see Coconut)]."""
        old, matched = list(self.falling), []
        self.done = [d for d in self.done if t - d[1] < 1]
        for place, left in found:
            if left is None:  # where exactly can't be told, but it is still there
                one = min((f for f in old if f not in matched), default=None, key=lambda f: math.dist(f.place, here))
                if one and math.dist(one.place, here) <= STANDS:
                    matched.append(one)
                    one.last, one.missed = t, 0
                continue
            again = next((d for d in self.done if math.dist(place, d[0]) <= SAME), None)
            if again:
                again[1] = max(again[1], t)
                continue
            one = min((f for f in old if f not in matched), default=None, key=lambda f: math.dist(f.place, place))
            if one is None or math.dist(one.place, place) > SAME:
                self.falling.append(Falling(place, t + left, t))
                matched.append(self.falling[-1])
                self.seen += 1
                continue
            matched.append(one)
            # Whatever lies on or under a disc makes it look thinner, never thicker: the least time counts
            one.lands = max(min(one.lands, t + left), t + LAST)
            one.place, one.last, one.missed = place, t, 0
        for one in old:
            if one not in matched and t > one.last and math.dist(one.place, here) < FAR:
                one.missed += 1
        for one in self.falling:
            if t - one.began > LONGEST:
                self.done.append([one.place, t])
        self.falling = [f for f in self.falling if t - f.began <= LONGEST and t < f.until()
                        and (f.missed < MISSED or f.lands - t < 2 * WAIT)]

    def moved(self, by):
        """The count of steps was put right by so much."""
        self.done = [[(x + by[0], y + by[1]), last] for (x, y), last in self.done]
        for one in self.falling:
            one.place = one.place[0] + by[0], one.place[1] + by[1]

    def haste(self, on, t):
        """Whether a picture of time t showed Coconut Haste. Caught while it is still on, another one doesn't show."""
        if on:
            self.hastes += self.hasty is None or t - self.hasty > HASTY
            self.hasty = t

    def over(self, one, now):
        """It has landed, or it never was one."""
        return one not in self.falling or now > one.until()

    def next(self, here, now, speed, stand):
        """The one to go to now from `here`, at so many tiles a second, or None: the first of those that can be caught one
        after the other, as many as possible. stand(place): where the character may stand for one there, or None."""
        spots = [(f, stand(f.place)) for f in self.falling if now < f.lands]
        spots = [(f, at) for f, at in spots if at and way(here, at) <= FAR]

        def most(at, when, left):
            """(how many more, less the tiles that takes, the first of them)."""
            best = 0, 0.0, None
            for i, (one, spot) in enumerate(left):
                tiles = way(at, spot)
                if when + max(0.0, tiles - REACH) / speed + SPARE > one.lands and tiles > REACH:
                    continue
                more, rest, _one = most(spot, max(one.lands + WAIT, when), left[:i] + left[i + 1:])
                best = max(best, (more + 1, rest - tiles, one), key=lambda b: b[:2])
            return best
        return most(here, now, sorted(spots, key=lambda s: s[0].lands)[:5])[2]

    def in_time(self, one, here, now, speed):
        """Whether it still pays to go on to one; a little late is no reason to turn round."""
        return now + max(0.0, math.dist(here, one.place) - REACH) / speed < one.until()

    def landed(self, one, here, now):
        """Done with that one, whatever came of it."""
        self.done.append([one.place, now])
        self.under += math.dist(one.place, here) <= REACH + 0.5
        self.falling = [f for f in self.falling if f is not one]
        self.target = None

    def report(self):
        """For the log."""
        return f"{self.seen} seen, {self.under} stood under, Coconut Haste {self.hastes} times, {self.tiles:.0f} tiles"


def way(a, b):
    """Tiles walked from a to b: the keys lead in eight directions."""
    x, y = sorted((abs(a[0] - b[0]), abs(a[1] - b[1])))
    return y + (math.sqrt(2) - 1) * x
