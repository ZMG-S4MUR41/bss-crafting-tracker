"""Keeps the character in its field while a gather pattern runs.

A pattern only knows its own steps. Haste read too low, a tree in the way, a pattern as wide as the field: each can
carry it over the edge, and off the field no pollen comes and the way home no longer fits. sprinkler.Track knows
about where the character is; here that is turned into a place in the field, and every stretch is walked only as far
as the field goes. The pattern isn't told: where it wants to be is kept next to where the character is, and the
character stands on the spot of the field nearest to that. So a step back first makes up what was cut, and a round
doesn't creep to one side.

Places in the field are (x, y) in tiles from where the path ends, on Natro's arrival view: x right, y ahead. The
sides are numbered 0 left, 1 near, 2 right, 3 far.
"""

import math

from bss.macro.ahk import Hands, LeaveRound, Rehearsal
from bss.macro.coconuts import REACH, Coconut
from bss.macro.course import rejoin
from bss.macro.petals import Petals
from bss.macro.movement import MIN_WAIT_S, TAP_S
from bss.macro.sprinkler import AXES, shift, spin

# Tiles to stay clear of the edge. Field sizes are known to about 2 tiles and a step between two glimpses is wrong by
# up to 1; more than this would cut rounds that fit (settings.fitted_spot leaves the same room).
MARGIN = 1.5
# Patterns that line up on a wall must get there. Until the wall is found they may go this far past the edge: the field
# may be 2 tiles bigger than thought and the path have ended 1 to the side. Seen further out than NO_WALL, there is none.
# A wall shows itself by steps that are counted and not walked (LOST tiles of them); then the edge is there, and SLACK
# past it makes sure the character touches it.
SEARCH, NO_WALL, LOST, SLACK = 3.75, 3.25, 1.0, 2.0
# Unseen, the count gets worse, fast at first and then slower, as a pattern goes back and forth and its errors partly
# cancel: a tile after 6 s, 3 after a minute (steps wrong by 3% and Haste misread, tests/test_leash.py). The leash
# shortens by STALE x the root of the seconds, STALE_MOST at most, and always leaves ROOM each way to move in.
STALE, STALE_MOST, ROOM = 0.4, 4.0, 3.0
MISREAD = 0.1  # and on a long way in one direction nothing cancels: a stack of Haste missed is a tenth of it
# How far ahead of the character the pattern may get. Further is a pattern bigger than the field: it would stand at
# the edge until its steps come back in, so the rest is dropped and it goes on from the edge.
LAG = 6.0
PART = 8.0     # tiles walked at most before standing still for a look (1.2 s at movespeed 27)
LOOSE = 0.5    # tiles outside that aren't worth a step back
PAUSE = 0.15   # seconds to stand still for what was cut, so that a pattern kept at the edge doesn't spin
JOIN = 2.5     # tiles beside its start that a round's first stretch makes up for, whichever way it goes
CLOSE = 0.3    # tiles from a token, or from the way back to the pattern, that count as there
LEGS = 30      # stretches at most on the way to one of them: each ends with a picture, so after some 10 seconds
AT_TOKEN = 0.5  # and from a token that is walked to: the game takes them from about 1 tile
AT_BUBBLE = 1.0  # and from the middle of a bubble, which reaches 2 tiles round it and bursts when it is touched
ON_WAY = 0.75   # and on the way back to the pattern's: from there its next stretch leads on to where it should end
GLIDE_S = 0.1   # a pattern's pause of up to so long with nothing held is left out: Natro's patterns have 20 to 35 ms after
#                 every step and turn, to let a key go. The next step's keys simply take over
SLIVER = CLOSE / 1.5  # tiles; so little beside its way isn't put right by a step of its own. It adds up, and then it is.
#                       Not more, or a goal that isn't CLOSE yet would have no step left to it
ONWARD = 1e-5  # a step that asks for nothing new, only for what is left of the way to where the pattern wants to be
WAYS = (("w",), ("w", "d"), ("d",), ("s", "d"), ("s",), ("s", "a"), ("a",), ("w", "a"))  # by eighths to the right


def fit(at, box, middle, turns, edges, margin=MARGIN):
    """Where the middle of a round belongs in the field: `at`, moved just so far that the round stays inside the edges.
    box and middle as an ahk.Rehearsal has them, in a view turned `turns` presses right from the field's."""
    corners = [spin((x - middle[0], y - middle[1]), turns) for x in (box[0], box[2]) for y in (box[1], box[3])]
    out = []
    for axis in (0, 1):
        reach = [c[axis] for c in corners]
        low, high = edges[axis] + margin - min(reach), edges[axis + 2] - margin - max(reach)
        out.append(min(high, max(low, at[axis])) if low <= high else (low + high) / 2)
    return tuple(out)


class Paced(Rehearsal):
    """A rehearsal that keeps every stretch as (tiles right, tiles ahead, how long it takes in tiles walked)."""

    def __init__(self):
        super().__init__()
        self.steps = []

    def cover(self, tiles):
        x, y = self.x, self.y
        super().cover(tiles)
        self.steps.append((self.x - x, self.y - y, tiles))

    def wait(self, seconds):
        super().wait(seconds)
        if not any(k in "wasd" for k in self.held):
            self.steps.append((0.0, 0.0, seconds * 27 / 4))  # at movespeed 27


def one_round(steps, start, low, high, lag):
    """A round walked from `start` the way Leash.plan walks it, kept between low and high, and back to its start:
    (where it is on average, tiles left out)."""
    at, want, total, out, time = list(start), list(start), [0.0, 0.0], 0.0, 0.0

    def go(to, takes):
        nonlocal at, time
        time += takes
        for axis in (0, 1):
            total[axis] += takes * (at[axis] + to[axis]) / 2
        at = to
    for *step, takes in steps:
        to = []
        for axis, v in enumerate(step):
            want[axis] = min(high[axis] + lag, max(low[axis] - lag, want[axis] + v))
            to.append(max(at[axis], min(want[axis], high[axis])) if v > 1e-6 else
                      min(at[axis], max(want[axis], low[axis])) if v < -1e-6 else at[axis])
        length, walked = math.hypot(*step), math.dist(at, to)
        out += max(0.0, length - walked)
        go(to, walked + max(0.0, takes - length))
    go([start[0], at[1]], abs(start[0] - at[0]))
    go(list(start), abs(start[1] - at[1]))
    return ((total[0] / time, total[1] / time) if time else tuple(start)), out


# How far from the sprinkler a round may be on average, and the share of its steps it may lose for that, before the
# other way of centring it is tried. Past OFF_MOST or CUT_MOST little is left of the pattern: then another one.
OFF_GOOD, CUT_GOOD, OFF_MOST, CUT_MOST = 0.5, 0.1, 2.0, 0.75


def round_about(steps, low, high):
    """How to walk a round so that on average it is at the sprinkler, (0, 0), and never outside low..high:
    (start, limits, lag, average, tiles left out). limits: None, or (low, high) for a pattern that lines up on a wall:
    it gets an edge just so far from the sprinkler that what it does from there on goes round the sprinkler. There, as
    at a real wall, the count stops with the character (lag 0)."""
    tiles = sum(math.hypot(x, y) for x, y, _t in steps)
    best = None
    for lag, walls in ((LAG, False), (0.0, True)):
        moved, found = [0.0, 0.0], None
        for _ in range(80):
            lo, hi = list(low), list(high)
            if walls:
                lo = [min(0.0, max(v, v - m)) for v, m in zip(low, moved)]
                hi = [max(0.0, min(v, v - m)) for v, m in zip(high, moved)]
            start = [min(h, max(v, -m)) for v, h, m in zip(lo, hi, moved)]
            average, out = one_round(steps, start, lo, hi, lag)
            off = math.hypot(*average)
            if found is None or off < found[0] - 1e-3:
                found = off, out, tuple(start), (tuple(lo), tuple(hi)) if walls else None, lag, average
            if off < 0.1:
                break
            moved = [max(-60.0, min(60.0, m + a / 2)) for m, a in zip(moved, average)]
        if best is None or (max(OFF_GOOD, found[0]), found[1]) < (max(OFF_GOOD, best[0]), best[1]):
            best = found
        if best[0] <= OFF_GOOD and best[1] <= CUT_GOOD * tiles:
            break
    _off, out, start, limits, lag, average = best
    return start, limits, lag, average, out


class Leash:
    """The field round a Track. half: half its width and length; at: where the sprinkler stands in it; turns: camera
    presses from the field's view to the track's; say(event, **info): the macro's log; middle: the field's own."""

    def __init__(self, half, track, now, at=(0.0, 0.0), turns=0, say=None, middle=(0.0, 0.0)):
        self.half, self.track, self.now, self.at, self.turns = half, track, now, at, turns
        self.say, self.middle = say or (lambda event, **info: None), middle
        self.edges = [middle[0] - half[0], middle[1] - half[1], middle[0] + half[0], middle[1] + half[1]]
        self.limits = None  # ((left, near), (right, far)): the round is kept in here, by the count (round_about)
        self.walls = set()  # sides the pattern lines up on
        self.found, self.first = {}, {}  # where the wall of a side was found, and the edge thought of before
        self.lag = LAG
        self.whole = None  # (edges, walls) of the whole field, while only its middle may be walked in (within)
        self.reach = None  # and then: so far from the middle, whichever way, it may go to a token
        self.sliver = 0.05  # a part of a way shorter than this is left out (ways)
        self.extra = 0.0    # tiles to stay further in while there is doubt about the place (the feed names another field)
        self.began, self.outside = now(), False
        self.new_round()

    def field(self, p):
        """A place seen from the sprinkler, as a place in the field."""
        x, y = spin(p, self.turns)
        return self.at[0] + x, self.at[1] + y

    def from_sprinkler(self, p):
        return spin((p[0] - self.at[0], p[1] - self.at[1]), -self.turns)

    def new_round(self):
        self.want = list(self.field(self.track.place))
        self.cut, self.cuts = [0.0, 0.0], 0  # walked, less what the pattern asked for; how many steps that was
        self.pulled = False  # had to be brought back in
        if self.unseen() < 1:
            self.sure = self.field(self.track.place)  # where it was when the count was last surely right
        self.furthest = [abs(v - m) for v, m in zip(self.want, self.middle)]

    def report(self):
        """For the log: how far from the middle the round got, of how far the field goes, and the steps cut."""
        return {"furthest": tuple(round(v, 1) for v in self.furthest), "edge": tuple(round(v, 1) for v in self.half),
                "cut": self.cuts}

    def within(self, tiles, reach=None):
        """Nowhere further than so many tiles to a side of the field's middle; None: in the whole field again. reach: to a
        token so far, all ways. Who calls this lays the round out afresh before the next one."""
        self.reach = reach
        if self.whole:
            (self.edges, self.walls), self.whole = self.whole, None
        if tiles is None:
            return
        self.whole = self.edges, self.walls
        half = tiles + MARGIN  # box keeps so far away from an edge
        self.edges, self.walls, self.limits, self.lag = list(self.edges), set(), None, LAG
        for axis in (0, 1):
            low, high = self.whole[0][axis], self.whole[0][axis + 2]
            if high - low > 2 * half:
                middle = min(high - half, max(low + half, self.middle[axis]))
                self.edges[axis], self.edges[axis + 2] = middle - half, middle + half

    # -- what is known of the edges
    def lean(self, box, start):
        """A pattern that needs its walls: the sides its round, begun at `start`, goes past are the ones it leans on.
        There the count stops with the character, as Natro's patterns expect of a wall."""
        corners = [self.field((start[0] + x, start[1] + y)) for x in (box[0], box[2]) for y in (box[1], box[3])]
        for axis in (0, 1):
            if min(c[axis] for c in corners) < self.edges[axis]:
                self.walls.add(axis)
            if max(c[axis] for c in corners) > self.edges[axis + 2]:
                self.walls.add(axis + 2)
        if self.walls:
            self.lag = 0.0

    def edge_between(self, refused, stands):
        """The game took the sprinkler at `stands` and refused it at the `refused` places: an edge lies between, so the
        path didn't end in the middle. It may be right beside the sprinkler; the far edge is a field's size from the
        nearest refusal."""
        found = {}
        ways = []
        for q in refused:
            v = q[0] - stands[0], q[1] - stands[1]
            ways.append(([(axis, v[axis] > 0) for axis in (0, 1) if abs(v[axis]) > 0.5 * abs(v[1 - axis])], q))
        for sides, q in sorted(ways, key=lambda w: len(w[0])):
            if len(sides) == 2 and any(s in found for s in sides):
                continue  # off to one side and ahead, and one of the two explains it already
            for axis, ahead in sides:
                near = min if ahead else max
                found[axis, ahead] = near(found.get((axis, ahead), q[axis]), q[axis])
        for (axis, ahead), q in found.items():
            sign = 1 if ahead else -1
            self.edges[axis + 2 if ahead else axis] = stands[axis] + sign * MARGIN
            self.edges[axis if ahead else axis + 2] = q - sign * 2 * self.half[axis]

    def past(self, side):
        """How far past a side's edge the pattern may go."""
        return 0.0 if side not in self.walls else SLACK if side in self.found else SEARCH

    def feel(self, here, was):
        """A glimpse puts the character at `here`, the count had it at `was`: what does that say of the walls?"""
        for side in tuple(self.walls):
            axis, sign = side % 2, 1 if side > 1 else -1
            out = sign * (here[axis] - self.edges[side])
            if side in self.found and out > LOST:
                del self.found[side]  # it went on past that place
                self.edges[side] = self.first[side]
                out = sign * (here[axis] - self.edges[side])
            if out > NO_WALL:
                self.walls.discard(side)
            elif side not in self.found and out > -MARGIN and sign * (was[axis] - here[axis]) > LOST:
                self.first = {**self.first, side: self.edges[side]}
                self.found[side] = self.edges[side] = here[axis]

    # -- where it may go
    def unseen(self):
        seen = self.track.last_seen
        return self.now() - (self.began if seen is None else seen)

    def box(self, limits=True):
        """((left, right), (near, far)): how far the character may go right now. limits: without them where a token may
        be gone to, as they only keep the pattern round the sprinkler."""
        since = STALE * math.sqrt(max(0.0, self.unseen())) + MISREAD * math.dist(self.sure, self.field(self.track.place))
        tighter = self.extra + min(STALE_MOST, since)
        maybe = self.track.maybe(self.now())  # it may stand there instead: then that place stays in the field too
        maybe = spin(maybe, self.turns) if maybe else (0.0, 0.0)
        out = []
        for axis in (0, 1):
            low, high = self.edges[axis], self.edges[axis + 2]
            room = (high - low) / 2 - ROOM
            margins = []
            for side, other in ((axis, axis + 2), (axis + 2, axis)):
                if side in self.walls:
                    margins.append(-self.past(side))
                else:  # held by the other side's wall, the character is up to so much further this way than counted
                    more = tighter + self.past(other) + max(0.0, maybe[axis] * (1 if side > 1 else -1))
                    margins.append(max(min(MARGIN, room), min(MARGIN + more, room)))
            low, high = low + margins[0], high - margins[1]
            if self.limits and limits:
                low, high = max(low, min(high, self.limits[0][axis])), min(high, max(low, self.limits[1][axis]))
            out.append((low, high))
        return out

    def inside(self, p):
        """The place nearest to p that the leash allows; both seen from the sprinkler."""
        return self.from_sprinkler([min(high, max(low, v)) for v, (low, high) in zip(self.field(p), self.box())])

    def holds(self, p):
        """Whether the character may go to p for a token: where the leash lets it, and never toward a wall that a pattern
        leans on, which may not be there."""
        if self.reach:
            doubt = STALE * math.sqrt(max(0.0, self.unseen() - 1))  # pictures come more often than that
            return math.dist(self.field(p), self.middle) + doubt <= self.reach
        return all(max(low, self.edges[axis] + MARGIN) <= v <= min(high, self.edges[axis + 2] - MARGIN)
                   for axis, (v, (low, high)) in enumerate(zip(self.field(p), self.box(limits=False))))

    def near(self, p, within):
        """The place nearest to p that the character may go to (holds), if it is that near; else None."""
        q = self.field(p)
        to = [max(low, self.edges[axis] + MARGIN, min(v, high, self.edges[axis + 2] - MARGIN))
              for axis, (v, (low, high)) in enumerate(zip(q, self.box(limits=False)))]
        return self.from_sprinkler(to) if math.dist(q, to) <= within else None

    def off_by(self, p):
        """Tiles that a place seen from the sprinkler is past the field's edge (below 0: inside)."""
        q = self.field(p)
        return max(sign * (q[side % 2] - self.edges[side]) - self.past(side)
                   for side, sign in enumerate((-1, -1, 1, 1)))

    def free(self, move):
        """A move without its part toward or away from the walls the pattern lines up on: how far off it is there, the
        count can't tell."""
        return spin([0.0 if {axis, axis + 2} & self.walls else v for axis, v in enumerate(spin(move, self.turns))],
                    -self.turns)

    # -- during a round
    def ways(self, move):
        """A move in the field as [(keys, tiles)]: both axes together first, then the rest of the longer one."""
        both = min(abs(move[0]), abs(move[1]))
        first = [math.copysign(both, v) for v in move]
        out = []
        for x, y in (first, (move[0] - first[0], move[1] - first[1])):
            if math.hypot(x, y) >= self.sliver:
                eighths = round(math.degrees(math.atan2(x, y)) / 45) - self.turns - self.track.turn
                out.append((WAYS[eighths % 8], math.hypot(x, y)))
        return out

    def plan(self, keys, tiles):
        """What to walk when the pattern holds these keys for so many tiles: ([(keys, tiles)], tiles not walked)."""
        step = spin(shift(keys, tiles, self.track.turn), self.turns)
        here, box = self.field(self.track.place), self.box()
        start = [min(high, max(low, v)) for v, (low, high) in zip(here, box)]
        if math.dist(here, start) > LOOSE:  # a glimpse showed it outside, or the leash got shorter: first back in
            out = self.ways((start[0] - here[0], start[1] - here[1]))
            self.pulled = True
        else:
            out, start = [], here
        end = []
        for axis, (low, high) in enumerate(box):
            want = self.want[axis] = min(high + self.lag, max(low - self.lag, self.want[axis] + step[axis]))
            if step[axis] > 1e-6:
                end.append(max(start[axis], min(want, high)))
            elif step[axis] < -1e-6:
                end.append(min(start[axis], max(want, low)))
            else:
                end.append(start[axis])
        out += self.ways((end[0] - start[0], end[1] - start[1]))
        walked = [spin(shift(held, n, self.track.turn), self.turns) for held, n in out]
        self.cut = [c + sum(w[axis] for w in walked) - step[axis] for axis, c in enumerate(self.cut)]
        short = max(0.0, math.hypot(*step) - math.dist(start, end))
        self.cuts += short > 0.25
        return out, short

    def seen(self, before):
        """A glimpse put the count right (it was `before`). The pattern goes on from the true place; what that is too
        far out was a wrong count and not the pattern's wish, so it isn't made up later."""
        here, was = self.field(self.track.place), self.field(before)
        self.sure = here
        self.feel(here, was)
        for axis, (low, high) in enumerate(self.box()):
            self.want[axis] += min(high, max(low, here[axis])) - was[axis]
        self.watch("seen")

    def watch(self, how):
        """Say so once when the character is outside, and once when it is back."""
        here = self.track.place
        self.furthest = [max(f, abs(v - m)) for f, v, m in zip(self.furthest, self.field(here), self.middle)]
        by = self.off_by(here)
        if by > LOOSE and not self.outside:
            self.outside = True
            self.say("off_field", by=round(by, 1), how=how)
        elif by <= 0 and self.outside:
            self.outside = False
            self.say("back_on_field")


class LeashedHands(Hands):
    """Hands that stay in the field. The keys a pattern holds go down only while it walks, and only the ones that keep
    the character inside; every PART tiles it stands still for a look."""

    def __init__(self, walker, track, leash, leave=None):
        super().__init__(walker, track, leave)
        self.leash = leash
        self.pressed = ()  # movement keys really down
        self.run = 0.0     # tiles since the last look

    def press(self, keys):
        self.c.up(*(k for k in self.pressed if k not in keys))
        self.c.down(*(k for k in keys if k not in self.pressed))
        self.pressed = tuple(keys)

    def down(self, key):
        if key not in AXES:
            super().down(key)
        elif key not in self.held:
            if not self.held:
                self.may_leave()
            self.held.append(key)

    def up(self, key):
        if key in self.held and key in AXES:
            self.held.remove(key)
            self.press([k for k in self.pressed if k != key])
        else:
            super().up(key)

    def tap(self, key, times):
        self.press(())  # a turn or a jump takes time that no step counts
        super().tap(key, times)

    def walk(self, tiles, *keys):
        """For the built-in patterns (patterns.run_pattern)."""
        for k in keys:
            self.down(k)
        self.cover(tiles)
        for k in keys:
            self.up(k)

    def look(self):
        self.press(())
        self.may_leave()  # a pattern may hold one key or another all through a round
        self.run = 0.0
        self.walker.refresh_speed()
        now = self.c.clock.now
        began = now()
        lost = self.track.lost(began)
        if lost:  # long unseen: the camera may have come closer, and one screenshot isn't enough
            self.walker.zoom_out()
        before = self.track.place
        # A glimpse far from the count isn't settled by a second one from here: whatever looked like the sprinkler is
        # still there. Until the next look the leash keeps both places in the field (Track.maybe).
        if self.track.glance(began, hard=lost):
            self.leash.seen(before)

    def moving(self):
        """The keys that lead where the pattern wants to go now."""
        return [k for k in self.held if k in AXES]

    def cover(self, tiles):
        moving = self.moving()
        if shift(moving, 1) == (0.0, 0.0):  # nothing held (or two that cancel): only time passes
            self.press(())
            self.may_leave()
            self.walker.cover(tiles)
            return
        while tiles > 1e-9:
            part = min(tiles, PART)
            tiles -= part
            if not self.pressed or self.run > PART - 1e-9:
                self.look()
            walks, short = self.leash.plan(moving, part)
            for keys, n in walks:
                self.press(keys)
                self.walker.cover(n)
                self.track.moved(keys, n)
            self.run += part
            self.leash.watch("count")
            if short > 0.05 or set(self.pressed) != set(moving):
                self.press(())
                self.c.wait(min(PAUSE, short * 4 / self.walker.speed_fn()))

    def wait(self, seconds):
        if shift([k for k in self.held if k in AXES], 1) == (0.0, 0.0):
            self.press(())
            self.rest(seconds)
        else:  # some patterns walk by holding a key through a Sleep
            self.cover(seconds * self.walker.speed_fn() / 4)


class WalkingHands(LeashedHands):
    """LeashedHands that never stand still for a look: a lookout.Lookout takes the pictures meanwhile. Steps are counted
    by the clock from one change of the keys to the next, so what is walked between two of them counts too. A picture
    that changes the count breaks into the stretch being walked and the rest is worked out anew: seen outside the field
    or close to its edge, the character goes back in there and then. One pair of hands walks one round.

    course (course.Course), with the camera straight above: tokens are walked to first (fetch). The pattern isn't told of
    that either, and a detour is nothing that was in the way: it leaves the leash's cut as it was.

    Nor is it told that one step runs into the next without letting go of the keys, and that from straight above (above)
    the camera isn't turned at all: a press turns it by 45 degrees, so with other keys the same way is walked at once.
    (2026-12-30, in Pine Tree: a tenth of the time stood still for these two, 120 turns and 430 pauses in 5 minutes.)"""

    STAND = 0.25  # seconds of a wait between two looks for tokens

    def __init__(self, walker, track, leash, leave, lookout, course=None, above=False):
        super().__init__(walker, track, leash, leave)
        self.lookout, self.course = lookout, course
        self.above, self.facing = above, 0  # facing: presses to the right the pattern believes the camera has turned
        leash.sliver = SLIVER
        self.petals = isinstance(course, Petals)
        self.detour = False  # on the way to a token or back from one
        self.counting, self.counted = True, self.c.clock.now()
        self.first = True  # the round's first stretch isn't over yet
        track.mark(self.counted)

    # -- counting
    def count(self):
        """Counts what was walked since the last time; returns the tiles."""
        now, tiles = self.c.clock.now(), 0.0
        if self.counting and shift(self.pressed, 1) != (0.0, 0.0):
            tiles = self.walker.speed_fn() / 4 * (now - self.counted)
            self.track.moved(self.pressed, tiles, now)
            if self.detour:
                self.not_as_planned(shift(self.pressed, tiles, self.track.turn), 1)
            if self.course:
                self.course.walked(tiles, self.track.place, now, self.detour)
        self.counted = now
        return tiles

    def press(self, keys):
        self.count()
        super().press(keys)

    def tap(self, key, times):
        # Tilting the camera changes nothing about where the keys lead, but no picture can be read then (Track.take),
        # all round in Pine Tree's Kettle: 50 seconds by the count alone, and a stop to look at every end of a round
        if key in ("pageup", "pagedown"):
            return
        if self.above and key in self.turned:
            self.facing += times if key == "period" else -times
            return
        super().tap(key, times)

    def up(self, key):
        """Only the pattern lets go: the key stays down until the next step's take over, or it stands still."""
        if key in self.held and key in AXES:
            self.held.remove(key)
        else:
            super().up(key)

    def wait(self, seconds):
        if self.moving() or seconds > GLIDE_S:
            super().wait(seconds)

    def moving(self):
        """The keys that lead where the pattern wants to go now; none if nothing is held, or two that cancel."""
        x, y = shift([k for k in self.held if k in AXES], 1)
        if (x, y) == (0.0, 0.0):
            return ()
        return WAYS[(round(math.degrees(math.atan2(x, y)) / 45) + self.facing) % 8]

    def _tell_turn(self, key, times):
        now = self.c.clock.now()
        self.track.turned(times if key == "period" else -times, now - 2 * times * self.walker.turn_s, now)

    # -- looking
    def heed(self):
        """Takes in the pictures that came since the last time. True if one changed the count."""
        self.count()
        track, leash, changed = self.track, self.leash, False
        noted = getattr(self.walker.speed_fn, "noted", lambda stacks, t: None)
        for t, places, stacks, tokens, *buffs in self.lookout.news():
            self.lookout.taken += 1
            change = noted(stacks, t)
            if change:
                by = track.rescale(*change)
                self.not_as_planned(by, 1)
                self.moved_tokens(by)
                changed = True
            before, gone = track.place, track.since(t)
            if track.take(places, t):
                changed = True
                self.lookout.seen += 1
                self.how_late(before, gone)
                self.put_right(before, gone)
                self.moved_tokens([a - b for a, b in zip(track.place, before)])
            self.note_buffs(buffs, t)  # first: whether the Pop Star is on says whether bubbles count
            self.note_tokens(tokens, t)
            if self.course and self.course.coconuts and stacks:
                self.course.coconuts.haste(stacks[1], t)
        if track.turn_lost:  # maybe (Track.check_turns): turn more slowly from now on, as before 2026-12-23
            self.walker.turn_s = max(self.walker.turn_s, TAP_S)
            leash.say("turn_lost", presses=track.turn_lost)
            track.turn_lost = 0
        self.lookout.hurry = bool(track.sight) and track.unseen(self.c.clock.now()) > 6 and not track.tilt or \
            bool(self.course and self.course.coconuts and self.course.coconuts.falling) or \
            bool(self.petals and self.course.hurry)
        self.may_leave()
        return changed

    def moved_tokens(self, by):
        if self.course:
            self.course.moved(by)

    def note_tokens(self, tokens, t):
        """The tokens of a picture of time t, at their places seen from the sprinkler."""
        track = self.track
        if not self.course or not track.steady(t) or track.tilt:
            return
        turn, gone = track.then(t)[2], track.since(t)
        x, y = here = track.x - gone[0], track.y - gone[1]
        places = [(token, spin((token.x, token.y), turn)) for token in tokens]
        places = [(token, (x + dx, y + dy)) for token, (dx, dy) in places]
        if self.petals:
            self.course.saw(places, here, t)
            return
        falling = [(token, at) for token, at in places if isinstance(token, Coconut)]  # there is a token of a coconut, too
        self.course.saw([(token.kind, at, token.sure) for token, at in places if not isinstance(token, Coconut)], here, t)
        if self.course.coconuts:
            # Only those it can stand under: the cactus beside the Cactus Field looks like one from above (2026-12-27)
            self.course.coconuts.saw([(at, token.left) for token, at in falling
                                      if token.left is None or self.leash.near(at, REACH)], here, t)

    def note_buffs(self, buffs, t):
        """What a picture of time t says of the buffs (none, if they weren't read), and how full the bag is."""
        if self.course and buffs:
            self.course.buffed(buffs[0], t)
            bag = self.lookout.fact("bag", within=10)
            self.course.bag = bag[1] if bag else None

    def put_right(self, before, gone):
        """Tells the leash as things were when the picture was taken: what was walked since, maybe into a wall, says
        nothing about where the walls are."""
        track = self.track
        here = track.place
        track.x, track.y = here[0] - gone[0], here[1] - gone[1]
        self.leash.seen((before[0] - gone[0], before[1] - gone[1]))
        track.x, track.y = here

    def how_late(self, before, gone):
        """Seen further back on its way than counted: the picture is older than reckoned (Lookout.late)."""
        far, speed = math.hypot(*gone), self.walker.speed_fn() / 4
        off = [a - b for a, b in zip(self.track.place, before)]
        if far > 0.3 and math.hypot(*off) < 3:  # with 2 it never said more than 0.13 s, however late they were
            self.lookout.lags.append(-(off[0] * gone[0] + off[1] * gone[1]) / far / speed)

    def may_leave(self):
        try:
            why = self.leave() if self.leave else None
        except Exception:
            self.press(())
            raise
        if why:
            self.press(())
            raise LeaveRound(why)

    # -- walking
    def not_as_planned(self, tiles, sign):
        """Steps walked (sign 1) that no plan of the leash knows of, or planned (-1) and not walked."""
        self.leash.cut = [c + sign * v for c, v in zip(self.leash.cut, spin(tiles, self.leash.turns))]

    def stretch(self, keys, tiles):
        """Walks until that is done or a picture has come in; returns the tiles left."""
        self.press(keys)
        while tiles > 1e-6:
            self.c.wait(max(MIN_WAIT_S, min(self.c.STEP, tiles * 4 / self.walker.speed_fn())))
            tiles -= self.count()
            if self.lookout.pictures:
                break
        return tiles

    def along(self, walks, again):
        """Walks [(keys, tiles)]; again() works out the rest anew after a picture that changed the count."""
        while walks:
            keys, tiles = walks[0]
            tiles = self.stretch(keys, tiles)
            walks = [(keys, tiles), *walks[1:]] if tiles > 1e-6 else walks[1:]
            left = [shift(held, n, self.track.turn) for held, n in walks]
            if self.lookout.pictures:
                changed = self.heed()
                if self.fetch(left) or changed:
                    for step in left:
                        self.not_as_planned(step, -1)
                    walks = again()

    # -- tokens
    def fetch(self, left=()):
        """Walks to the tokens that are worth it, one after the other, and back to the pattern's way: the point of the
        rest of this stretch (left, as moves) that is nearest to the last of them. True if there was one."""
        if not self.course:
            return False
        course, track, leash = self.course, self.track, self.leash
        ahead = tuple(sum(step[axis] for step in left) for axis in (0, 1))
        if self.petals:
            return self.hunt_petals(ahead)
        gap = [w - v for w, v in zip(leash.want, leash.field(track.place))]

        def base():
            """Where it left the pattern's way. A picture that puts the count right moves what the pattern wants too."""
            return leash.from_sprinkler([w - g for w, g in zip(leash.want, gap)])

        def spot():
            return course.next(self.c.clock.now(), track.place, base(), ahead, leash.holds)

        def better():
            """A coconut that can be caught, unless a quest needs the token."""
            return self.coconut() if not (token and course.wanted(token)) else None
        token = spot()
        self.say_why()
        if not (token or better()):
            return False
        self.detour = True
        try:
            while token or better():
                one = better()
                if one:
                    self.stand_under(one)
                    token = spot()
                    continue
                course.set_out(token)
                self.say_why()
                self.go(lambda: token.place if course.there() and leash.holds(token.place) and not better() else None,
                        AT_BUBBLE if token.ball else AT_TOKEN)
                if better():
                    course.put_off()
                    continue
                course.arrived(self.c.clock.now())
                token = spot()
            share = rejoin(track.place, base(), ahead)[0]
            self.go(lambda: leash.inside([b + share * a for b, a in zip(base(), ahead)]), ON_WAY)
            course.resumed(share * math.hypot(*ahead))
        finally:
            self.detour = False
        leash.watch("count")
        return True

    def hunt_petals(self, ahead):
        """fetch for a quest that asks for petals (petals.Petals): stays by a bloom until it bursts, runs from petal to
        petal, and goes back when there is nothing more."""
        course, track, leash, clock = self.course, self.track, self.leash, self.c.clock
        gap = [w - v for w, v in zip(leash.want, leash.field(track.place))]

        def goal():
            return course.goal(clock.now(), track.place, self.walker.speed_fn() / 4, leash.near)
        to = goal()
        if not to:
            return False
        self.detour, course.began = True, clock.now()
        try:
            while to:
                move = [b - a for a, b in zip(leash.field(track.place), leash.field(to))]
                if math.hypot(*move) < CLOSE:
                    self.press(())
                    self.c.wait(0.05)
                else:
                    move = [v if abs(v) >= CLOSE / 1.5 else 0.0 for v in move]
                    self.stretch(*leash.ways(move)[0])
                self.heed()
                to = goal()
            base = leash.from_sprinkler([w - g for w, g in zip(leash.want, gap)])
            share = rejoin(track.place, base, ahead)[0]
            self.go(lambda: leash.inside([b + share * a for b, a in zip(base, ahead)]), ON_WAY)
        finally:
            self.detour, course.began = False, None
        leash.watch("count")
        return True

    # -- falling coconuts
    def coconut(self):
        """The one to go to now (coconuts.Coconuts.next), or None."""
        coconuts, now = self.course.coconuts, self.c.clock.now()
        if not (coconuts and coconuts.falling):
            return None
        return coconuts.next(self.track.place, now, self.walker.speed_fn() / 4, lambda at: self.leash.near(at, REACH))

    def stand_under(self, one):
        """Walks to where a coconut will land and stands there until it has."""
        coconuts, clock = self.course.coconuts, self.c.clock
        coconuts.target = one
        try:
            for _ in range(10 * LEGS):  # Coconuts.over ends it long before
                now, here = clock.now(), self.track.place
                to = self.leash.near(one.place, REACH)
                if not to or coconuts.over(one, now) or not coconuts.in_time(one, here, now, self.walker.speed_fn() / 4):
                    break
                move = [b - a for a, b in zip(self.leash.field(here), self.leash.field(to))]
                if math.hypot(*move) < CLOSE:
                    self.press(())
                    self.c.wait(0.05)
                else:
                    move = [v if abs(v) >= CLOSE / 1.5 else 0.0 for v in move]
                    self.stretch(*self.leash.ways(move)[0])
                self.heed()
        finally:
            coconuts.landed(one, self.track.place, clock.now())

    def say_why(self):
        news = self.course.told()
        if news:
            self.leash.say("tokens_by_buffs", **news)

    def go(self, goal, close):
        """Walks to within `close` of goal(), a place seen from the sprinkler that every picture may change; None: not
        any more."""
        for _ in range(LEGS):
            to = goal()
            if to is None:
                return
            move = [b - a for a, b in zip(self.leash.field(self.track.place), self.leash.field(to))]
            if math.hypot(*move) < close:
                return
            move = [v if abs(v) >= CLOSE / 1.5 else 0.0 for v in move]  # no other key for next to nothing
            keys, tiles = self.leash.ways(move)[0]
            self.stretch(keys, tiles)
            if self.lookout.pictures:
                self.heed()

    def join(self, walks):
        """A round begins where the last one ended, and the leash knows where it should have begun: a step makes up for
        that along its own axis. Far off across it, the round's first stretch goes there too."""
        if not self.first:
            return walks
        steps = [spin(shift(keys, n, self.track.turn), self.leash.turns) for keys, n in walks]
        to = [v + sum(s[axis] for s in steps) for axis, v in enumerate(self.leash.field(self.track.place))]
        wish = [min(high, max(low, v)) for v, (low, high) in zip(self.leash.want, self.leash.box())]
        across = [w - v if abs(w - v) > JOIN else 0.0 for w, v in zip(wish, to)]
        if across == [0.0, 0.0]:
            return walks
        self.not_as_planned(spin(across, -self.leash.turns), 1)
        return self.leash.ways([sum(s[axis] for s in steps) + across[axis] for axis in (0, 1)])

    def cover(self, tiles):
        moving = self.moving()
        if self.lookout.asleep():
            self.stand_and_look(tiles)
            return
        if not moving:
            self.press(())
            self.rest(tiles * 4 / self.walker.speed_fn())
            return
        while tiles > 1e-9:
            part = min(tiles, PART)
            tiles -= part
            self.heed()
            self.fetch()
            walks, short = self.leash.plan(moving, part)
            walks = self.join(walks)
            self.along(walks, lambda: self.join(self.leash.plan(moving, ONWARD)[0]))
            self.first = False
            self.leash.watch("count")
            if short > 0.05 and not walks:
                self.press(())
                self.c.wait(min(PAUSE, short * 4 / self.walker.speed_fn()))

    def stand_and_look(self, tiles):
        """No pictures come any more: as without a lookout."""
        self.press(())
        self.counting = False
        try:
            super().cover(tiles)
        finally:
            self.press(())
            self.counting = True
            self.track.mark(self.counted)

    def rest(self, seconds):
        """The pattern stands still for so long. Tokens are gone to all the same, and the way there and back is part of that
        time. (Until 2027-01-01 none was: a pattern that only stands got 1 in 100 of them.)"""
        now = self.c.clock.now
        until = now() + seconds
        while True:
            self.heed()
            if self.course and not self.lookout.asleep() and self.fetch():
                self.press(())
            left = until - now()
            if left <= 1e-6:
                return
            part = min(left, self.STAND if self.course else self.REST)
            self.c.wait(part)
            if self.course:
                self.course.stood(part * self.walker.speed_fn() / 4)

    def finish(self):
        self.press(())
        super().finish()
