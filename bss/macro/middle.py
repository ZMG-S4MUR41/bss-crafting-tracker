"""Works out from the picture where in the field the character stands, so that the sprinkler goes in the field's middle.

A way in ends up to 20 tiles from where it ended the last time (2026-12-23, Pumpkin: the cannon flight came down in
the Cactus field in front of it), so steps counted from there can't find the middle. The picture can: outline.py tells
how well every place in and round the field fits what is seen. Here the character looks round until only one place is
left, and walks from there to the middle.

Tried on 94 looks round in 16 fields (December 2026), each with a map made without the pictures of its own visit: 82 were
sure, half of them to within 0.5 tiles and all to within 1.8.
A sure look does not prove that it is the right field, as some look alike: the field check in tasks.py tells that.

Places are (x, y) in tiles, x right and y ahead on the field's arrival view, whichever way the camera looks.
"""

import math
from dataclasses import dataclass

from bss.macro import outline

WAYS = 0, 4, 2, 6  # how the camera is turned to look round, in presses (45 degrees each) to the right
# How well a place fits is told in points (outline.fits).
SOFT = 15          # so many points less make a place e times less likely
CLOSE, APART = 50, 3  # sure: the places within so many points of the best one are no more tiles apart, either way
AGREES = 25        # points the middle may be behind the best place in the one picture taken after walking there
# Points off a place for its distance, squared, from where the steps have the character: after a way in, which may end
# anywhere, and after walking from a place that was sure, a tile or so off. (Tried on the 94 looks above, the one picture
# taken then halves what that walk was off: from 1.1 tiles to 0.55 on average.)
PULL, PULL_AGAIN = 0.5, 8
NEAR = 2.0         # tiles; a step no longer than that needs no second look
WORST = 250        # no one picture counts more points than that against a place: it may be the one that misleads
MIX_OFF, ENOUGH = 0.22, 100  # how far the flowers' colours may be from the field's own, told from so many points
TRIES = 3


@dataclass(frozen=True)
class Found:
    middle: tuple  # the field's middle from the character, (right, ahead)
    why: str = ""  # "" when sure, else why not

    @property
    def sure(self):
        return not self.why


class FieldSight:
    """Looks round in a field. capture(): the game's picture now, or None."""

    def __init__(self, capture):
        self.capture = capture

    def look(self, field, turn, turned=0, counted=(0.0, 0.0), again=False):
        """A Found, or None when no picture shows enough of a field. The other ways are looked only as long as it isn't
        sure.

        field: its name. turn(presses) turns the camera, which is `turned` presses to the right of the field's arrival
        view and ends up as it was. counted: where the middle should be from here, going by the steps so far.
        again: it just walked there from a place it was sure of. So one picture that fits with that is enough, and it only
        puts right what that walk was off."""
        ground, expected = outline.field_map(field), (-counted[0], -counted[1])
        there = [k for k, place in enumerate(outline.PLACES) if math.dist(place, expected) <= NEAR]
        points, seen, found, at = None, [], None, 0
        for way in WAYS:
            if way != at:
                turn(way - at)
                at = way
            frame = self.capture()
            closer = frame and outline.distance(frame)
            if closer:
                picture, view = outline.Seen(frame, closer), (turned + way) % 8
                seen.append((view, picture.flowers))
                fits = outline.fits(picture, ground, view)
                least = max(fits) - WORST
                fits = [max(least, p) for p in fits]
                points = [a + b for a, b in zip(points, fits)] if points else fits
            if points and (way == WAYS[1] and len(seen) == 2 or way == WAYS[-1]):
                found = _judge(points, seen, ground, expected)
            if again and points and way in (WAYS[0], WAYS[-1]) and not (found and found.sure):
                behind = max(points) - max((points[k] for k in there), default=-math.inf)
                if behind <= (AGREES if way == WAYS[0] else CLOSE):
                    found = _from(_likeliest(points, expected, PULL_AGAIN))
            if found and found.sure:
                break
        if at:
            turn(-at)
        return found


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
    return _from(_likeliest(points, expected, PULL), why) if why else _from(place)


def _from(place, why=""):
    return Found((-place[0], -place[1]), why)


def _likeliest(points, expected=(0, 0), pull=0):
    """The best place, evened out over those next to it. pull: so many points off for the distance, squared, from the
    expected one."""
    points = [p - pull * math.dist(at, expected) ** 2 for at, p in zip(outline.PLACES, points)]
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


def walk_to_middle(look, step, counted):
    """Walk to the field's middle: look(counted, again), as FieldSight.look has them, step(right, ahead), and after more
    than a small step look again. counted: the middle from here by the steps of the way in. That is where it goes when
    no picture tells anything; when it isn't sure, to the likeliest place. Returns (how far that was in all, how many
    looks, "" or why it isn't sure to be the middle)."""
    walked, again = (0.0, 0.0), False
    for looks in range(1, TRIES + 1):
        found = look(counted, again)
        x, y = found.middle if found else counted
        why = found.why if found else "" if again else "no field seen"  # surely there, but now something is in the way
        far = math.hypot(x, y)
        if far >= 0.5:
            step(x, y)
            walked = walked[0] + x, walked[1] + y
        if far < 0.5 or far <= NEAR and not why:
            break
        counted, again = (0.0, 0.0), not why
    else:
        why = why or f"not there after {TRIES} looks"
    return (round(walked[0], 1), round(walked[1], 1)), looks, why
