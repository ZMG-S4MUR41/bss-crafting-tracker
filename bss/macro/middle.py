"""Works out from the picture where in the field the character stands, so that the sprinkler goes in the field's middle.

A way in ends up to 20 tiles from where it ended the last time (2026-12-23, Pumpkin: the cannon flight came down in
the Cactus field in front of it), so steps counted from there can't find the middle. The picture can: outline.py tells
how well every place in and round the field fits what is seen. Here the character looks round until only one place is
left, and walks from there to the middle.

Tried on 94 looks round in 16 fields (December 2026), each with a map made without the pictures of its own visit: 84 were
sure, half of them to within 0.5 tiles and all to within 2.1.
Where many bees, players and domes hide the ground, one look may not be enough. So the points of every place are kept
from look to look, moved along with the character: each look has other things in the way. And where the game refuses the
sprinkler is a place outside the field (beside).
In a lane between walls (outline.LANES) the pictures of all places along it look alike; there its two ends tell.
A sure look does not prove that it is the right field, as some look alike: the field check in tasks.py tells that.

Places are (x, y) in tiles, x right and y ahead on the field's arrival view, whichever way the camera looks.
"""

import math
from dataclasses import dataclass, field, replace

from bss.macro import outline

WAYS = 0, 4, 2, 6  # how the camera is turned to look round, in presses (45 degrees each) to the right
# How well a place fits is told in points (outline.fits).
SOFT = 15          # so many points less make a place e times less likely
CLOSE, APART = 50, 3  # sure: the places within so many points of the best one are no more tiles apart, either way
AGREES = 25        # points the middle may be behind the best place in the one picture taken after walking there
# Points off a place for its distance from where the steps have the character: PULL for every tile after a way in, which
# mostly ends a tile or two off and now and then anywhere. After walking from a place that was sure, a tile or so off,
# PULL_AGAIN times the distance squared. (Tried on the 94 looks above, the one picture taken then halves what that walk
# was off: from 1.1 tiles to 0.55 on average.)
PULL, PULL_AGAIN = 8, 8
WALKED = 8         # tiles walked for each that such a walk may be off, instead of the one
REFUSED = 2000     # points off the places in the field where the game says that it isn't one
EDGE = 1.0         # tiles inside the field that may still be meant by that
NEAR = 2.0         # tiles; a step no longer than that needs no second look
WORST = 250        # no one picture counts more points than that against a place: it may be the one that misleads
MIX_OFF, ENOUGH = 0.22, 100  # how far the flowers' colours may be from the field's own, told from so many points
TRIES = 3
# In a lane (outline.LANES): by how many tiles its two ends may differ about the place, how far a single one may have it
# from where the steps do, and the points off for every tile further than one from there
ENDS_AGREE, END_NEAR, BY_END = 6, 6, 60
ASIDE = 9.0        # tiles to the side of where the steps of the way in end: further only when it is sure


@dataclass(frozen=True)
class Found:
    middle: tuple  # the field's middle from the character, (right, ahead)
    why: str = ""  # "" when sure, else why not
    points: list = field(default=None, repr=False, compare=False)  # how well each of outline.PLACES fits
    apart: float = field(default=0.0, compare=False)  # tiles between the places the pictures were for, each by itself

    @property
    def sure(self):
        return not self.why


class FieldSight:
    """Looks round in a field. capture(): the game's picture now, or None."""

    def __init__(self, capture):
        self.capture = capture

    def look(self, field, turn, turned=0, counted=(0.0, 0.0), again=False, before=None):
        """A Found, or None when no picture shows enough of a field. The other ways are looked only as long as it isn't
        sure.

        field: its name. turn(presses) turns the camera, which is `turned` presses to the right of the field's arrival
        view and ends up as it was. counted: where the middle should be from here, going by the steps so far.
        again: it just walked there from a place it was sure of. So one picture that fits with that is enough, and it only
        puts right what that walk was off. before: what is known of each place already (Found.points, moved)."""
        lane = field in outline.LANES
        ground, expected = (outline.lane_map if lane else outline.field_map)(field), (-counted[0], -counted[1])
        ends = {}  # of a lane: which way it was seen from the arrival view -> how far off it ends there
        there = [k for k, place in enumerate(outline.PLACES) if math.dist(place, expected) <= NEAR]
        tops = []  # each picture's own best place
        points, seen, found, at = None, [], None, 0  # seen: [(outline.Seen, which way that looks)]

        def judge(points):
            points = [a + b for a, b in zip(points, before)] if before else points
            raw, points = points, _by_ends(points, ends, ground.size[1], expected[1])
            flowers = [(view, picture.flowers) for picture, view in seen]
            return replace(_judge(points, flowers, ground, expected), points=raw,
                           apart=max((math.dist(a, b) for a in tops for b in tops), default=0.0))
        for way in WAYS:
            if way != at:
                turn(way - at)
                at = way
            frame = self.capture()
            closer = frame and outline.distance(frame)
            if closer:
                seen.append((outline.Seen(frame, closer), (turned + way) % 8))
                fits = _held(outline.fits(seen[-1][0], ground, seen[-1][1]))
                tops.append(outline.PLACES[fits.index(max(fits))])
                points = [a + b for a, b in zip(points, fits)] if points else fits
                if lane and seen[-1][1] in (0, 4):
                    ends[seen[-1][1]] = outline.end_ahead(frame, closer)
            if points and (way == WAYS[1] and len(seen) == 2 or way == WAYS[-1]):
                found = judge(points)
            if again and points and way in (WAYS[0], WAYS[-1]) and not (found and found.sure):
                known = _by_ends(points, ends, ground.size[1], expected[1])
                behind = max(known) - max((known[k] for k in there), default=-math.inf)
                if behind <= (AGREES if way == WAYS[0] else CLOSE):
                    found = _from(_likeliest(known, lambda place: PULL_AGAIN * math.dist(place, expected) ** 2))
            if found and found.sure:
                break
        if at:
            turn(-at)
        if found and not found.sure:  # perhaps there is too much in front of the ground
            found = judge([sum(p) for p in zip(*(_held(outline.crowded(s, ground, view)) for s, view in seen))])
        return found


def _held(points):
    """One picture's, none of them more than WORST behind its best."""
    least = max(points) - WORST
    return [max(least, p) for p in points]


def _by_ends(points, ends, long, expected):
    """The points of the places in a lane, with those off by as far as they are along it from where its ends show the
    character. ends: {0 (ahead) or 4 (behind): tiles to that end, or None}. expected: where along it the steps have it."""
    ahead, behind = (None if ends.get(k) is None else way * (long / 2 - ends[k]) for k, way in ((0, 1), (4, -1)))
    if None not in (ahead, behind) and abs(ahead - behind) <= ENDS_AGREE:
        at = (ahead + behind) / 2
    else:  # one alone may be something that lies across the lane: only near where the steps have it
        at = min((y for y in (ahead, behind) if y is not None and abs(y - expected) <= END_NEAR),
                 key=lambda y: abs(y - expected), default=None)
    if at is None:
        return points
    return [p - min(WORST, BY_END * max(0, abs(y - at) - 1)) for p, (_x, y) in zip(points, outline.PLACES)]


def _judge(points, seen, ground, expected):
    """Where the character stands, by the points of every place and the flowers seen: [(view, Seen.flowers)]."""
    best = max(points)
    close = [place for place, p in zip(outline.PLACES, points) if p >= best - CLOSE]
    place, why = _likeliest(points), ""
    colours = _colours(seen, place, ground.size)
    if sum(colours) >= ENOUGH and max(abs(n / sum(colours) - m) for n, m in zip(colours, ground.mix)) > MIX_OFF:
        why = "other flowers"
    elif any(max(line) - min(line) > APART for line in zip(*close)):
        why = "more than one place fits"
    elif max(map(abs, place)) > outline.AWAY - 2:
        why = "too far off"
    if not why:
        return _from(place)
    return _from(_likeliest(points, lambda at: PULL * math.dist(at, expected)), why)


def _from(place, why=""):
    return Found((-place[0], -place[1]), why)


def _likeliest(points, off=lambda place: 0):
    """The best place, evened out over those next to it. off(place): so many points less."""
    points = [p - off(at) for at, p in zip(outline.PLACES, points)]
    best = max(points)
    x0, y0 = outline.PLACES[points.index(best)]
    near = [(x, y, math.exp((p - best) / SOFT)) for (x, y), p in zip(outline.PLACES, points)
            if abs(x - x0) <= APART and abs(y - y0) <= APART]
    total = sum(w for _x, _y, w in near)
    return sum(x * w for x, _y, w in near) / total, sum(y * w for _x, y, w in near) / total


def _colours(seen, place, size):
    """How many points of red, blue and white flowers were seen in the field, with the character at this place."""
    colours, (wide, long) = [0, 0, 0], size
    for view, flowers in seen:
        for right, ahead, counts in flowers:
            x, y = {0: (right, ahead), 2: (ahead, -right), 4: (-right, -ahead), 6: (-ahead, right)}[view]
            if abs(place[0] + x) <= wide / 2 and abs(place[1] + y) <= long / 2:
                colours = [a + b for a, b in zip(colours, counts)]
    return colours


def _moved(points, x, y):
    """The points of the places after walking (x, y). Such a walk ends a tile off, a long one more: Haste is misread now
    and then, or a planter is in the way. Of what comes from further off than PLACES go nothing is known."""
    side, unknown, off = 2 * outline.AWAY + 1, max(points) - WORST, max(1.0, math.hypot(x, y) / WALKED)
    lines = [points[k:k + side] for k in range(0, len(points), side)]  # a line for every x, as PLACES has them
    for tiles in (y, x):  # one way at a time, each time ending with the lines across
        steps = [(k, PULL_AGAIN * ((k - tiles) / off) ** 2)
                 for k in range(math.floor(tiles - 2 * off), math.ceil(tiles + 2 * off) + 1)]
        lines = [[max((line[at - k] if 0 <= at - k < side else unknown) - less for k, less in steps)
                  for at in range(side)] for line in lines]
        lines = list(zip(*lines))
    return [p for line in lines for p in line]


def beside(name):
    """What is known of each place once the game has refused a sprinkler in this field: it isn't one inside it."""
    wide, long = (v / 2 - EDGE for v in outline.field_size(name))
    return [-REFUSED * (abs(x) < wide and abs(y) < long) for x, y in outline.PLACES]


def walk_to_middle(look, step, counted, before=None):
    """Walk to the field's middle: look(counted, again, before), as FieldSight.look has them, step(right, ahead), and
    after more than a small step look again. counted: the middle from here by the steps of the way in. That is where it
    goes when no picture tells anything; when it isn't sure, to the likeliest place. before: what is known of each place
    already. Returns (how far that was in all, how many looks, "" or why it isn't sure to be the middle).
    A likeliest place more than ASIDE to the side isn't believed: it goes back to where the steps end. (2026-12-27, Pine
    Tree: 12 to 18 tiles to the right, "other flowers", and each time it gathered beside Pumpkin or Cactus.) Nor is one
    so far ahead, when the pictures by themselves are for places twice as far from each other. (2026-12-27, Blue Flower:
    at the far end by one and at the near end by the other, so it walked 15 on and gathered at the field's end.) Else it is: that
    way in ends short now and then."""
    walked, again, left = (0.0, 0.0), False, counted  # left: how far to go when nothing is seen
    by_steps, apart, doubt = counted, 0.0, ""
    for looks in range(1, TRIES + 1):
        found = look(counted, again, before)
        x, y = found.middle if found else left
        why = found.why if found else "" if again else "no field seen"  # surely there, but now something is in the way
        far = math.hypot(x, y)
        before = found and found.points or before
        apart = max(apart, found.apart if found else 0.0)
        doubt = why if why in ("other flowers", "more than one place fits") else doubt
        if far >= 0.5:
            step(x, y)
            before = before and _moved(before, x, y)
            walked = walked[0] + x, walked[1] + y
        if far < 0.5 or far <= NEAR and not why:
            break
        # When it isn't sure, the steps of the way in go on counting: each look may lead further off
        counted, again, left = (counted[0] - x, counted[1] - y) if why else (0.0, 0.0), not why, (0.0, 0.0)
    else:
        why = why or f"not there after {TRIES} looks"
    side, ahead = walked[0] - by_steps[0], walked[1] - by_steps[1]
    # Ahead, a look that is sure at last doesn't undo the doubt: it goes by what the ones before it saw. (Blue Flower
    # again, 13 tiles past the middle and "sure".) To the side it does: that is how a way in that ends beside is found
    if why in ("other flowers", "more than one place fits") and abs(side) > ASIDE or (
            doubt and abs(ahead) > ASIDE and apart > 2 * ASIDE):
        step(-side, -ahead)
        off = f"{side:.0f} tiles to the side" if abs(side) > ASIDE else f"{ahead:.0f} tiles ahead"
        why, walked = f"{why or doubt}, {off}, so back to where the steps end", by_steps
    return (round(walked[0], 1), round(walked[1], 1)), looks, why
