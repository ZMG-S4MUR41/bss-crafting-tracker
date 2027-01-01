"""Beside the Coconut Crab: tokens, Impale and Rage first, while its claws and its coconuts miss.

It walks along the back wall and takes turns (wiki, "Coconut Crab"; Natro Macro, GPL-3.0, whose fight has the same turns
of 24 seconds). Three times it lines up with the player, waits a moment and jabs seven times to where the player was
then: who keeps walking sideways isn't there any more. After that it jumps eight times in the middle of the wall, and
with every jump a coconut comes down, the first on the player. Red discs show where (claws.py). One of them took two
thirds of the health on 2026-12-23, a jab a sixth.

So the character never stands still. It walks from side to side through the front half of the field, as Natro does, where
the claws hardly reach, and to tokens on the way there. Twenty times a second it looks at all eight ways the keys lead: what
would be in the way within the next two seconds, and which one brings it nearer to where it wants to be. Out of a red disc
comes first, then away from the claws, then the field's edge (leaving it, the crab goes back in and heals; over the near
one the character falls), and only then tokens.

All places are in tiles from the end of the way in, on the field's arrival view, as crab.Steps has them.
"""

import math

from bss.macro.claws import RADIUS
from bss.macro.leash import AT_BUBBLE, WAYS, WalkingHands
from bss.macro.sprinkler import shift

TOKENS = frozenset({"impale", "rage"})
GONE = "the Coconut Crab is gone"
HARMED = "health is being lost beside the Coconut Crab"
BLIND = "no pictures beside the Coconut Crab"

# The palm and the coconuts at the left begin at x = -12, the giant one at the right at 8; the near edge is at y = -10, the
# back wall at 11 and the crab in front of it.
LEFT, RIGHT, NEAR = -10.5, 6.0, -7.3
HOME = -2.2, -1.0      # where it is best while coconuts come down: from there most ways lead out of the next one
LINE = -4.5           # the y it walks from side to side on
OUT_OF_REACH = -3.6   # up to there nothing is feared of the claws, and a token is gone to wherever the crab stands
FAR, FAR_FREE = 0.5, 6.0  # no further ahead than that; the other while coconuts come down, as it jabs at nobody then
LOOT = 6.5            # and that when nothing has been seen of it for QUIET_S: what it drops lies all over the field
QUIET_S, GONE_S = 10.0, 40.0  # the second: it has been beaten, or it went back in
CLAWS_IN = -11.0, -6.5, 8.5, 12.0  # grey pieces elsewhere are the cave and the stones beside the field

ROOM = 0.8            # tiles to stay away from a red disc
CLAW_ROOM = 2.2       # and from the claws, which are quick
BESIDE = 1.5          # and to either side of the crab as long as OUT_OF_REACH is behind: there it jabs next
SAME = 2.5            # two discs in two pictures this close together are one
DISC_S, CLAW_S = 0.9, 0.8  # a disc or claw not seen again for so long is no danger any more; bees hide one for a moment
DISC_MOST = 6.0       # seconds; what shows for longer is no coconut's
CLEAR_S = 1.0         # so long without a red disc, and no coconut is coming down any more
# The way out of the field leads past the claws. Right after the last coconut the crab still stands in the middle, so that
# is when it sets out, or when nothing is to be seen of the crab; but after LEAVE_MOST seconds, more than a turn, anyway
JUST, LEAVE_MOST = 2.5, 26.0
TICK = 0.05
AHEAD = 0.15, 0.35, 0.6, 0.9, 1.2, 1.6, 2.0  # seconds: where each way would have it then
FIRST = 3             # so many of them on the first way; then it may go another one
# A disc of the player's own shows for some 3 seconds (coconuts.py); this crab's were never timed. One that is new can
# still be walked through, an older one less and less: (seconds since it was first seen, how much it counts up to then)
COUNTS = (1.0, 0.25), (1.6, 0.6)
WEIGHT = 6.0          # tiles of detour that one tile too far into a danger is worth, for each of those moments
TURNS = 0.4           # tiles another way has to be better by
STANDS = 3.0
CLOSE = 0.6


class Red:
    def __init__(self, place, t):
        self.place, self.began, self.last = place, t, t

    def counts(self, now):
        return next((share for until, share in COUNTS if now - self.began < until), 1.0)


class Dangers:
    """What is dangerous now. edges: the field's, [left, near, right, far]."""

    def __init__(self, edges):
        self.edges, self.reds, self.claws, self.claws_at = edges, [], {}, None
        self.seen, self.last_red, self.last = 0, None, None  # discs so far; when one, and when anything, was seen last
        self.searched = None  # (when, the box, value) of the last ways_out
        self.sign = None  # when something was seen that only the crab does

    def saw(self, found, t):
        """A picture of time t: [(kind, place)]."""
        self.searched = None
        left, near, right, far = self.edges
        reds = [p for kind, p in found if kind == "red" and left - 1 < p[0] < right + 1 and near - 1 < p[1] < far + 1]
        old = list(self.reds)
        for place in reds:
            one = min((r for r in old), default=None, key=lambda r: math.dist(r.place, place))
            if one and math.dist(one.place, place) <= SAME:
                old.remove(one)
                one.place, one.last = place, t
            else:
                self.reds.append(Red(place, t))
                self.seen += 1
        self.reds = [r for r in self.reds if t - r.last <= DISC_S]
        low = {}  # column of half tiles -> the nearest y a claw has there
        for kind, (x, y) in found:
            if kind == "claw" and CLAWS_IN[0] < x < CLAWS_IN[2] and CLAWS_IN[1] < y < CLAWS_IN[3]:
                low[round(2 * x) / 2] = min(y, low.get(round(2 * x) / 2, y))
        if low:
            self.claws, self.claws_at = low, t
        fresh = [r for r in self.reds if t - r.began < DISC_MOST]
        if fresh:
            self.last_red = self.sign = t
        if fresh or low:
            self.last = t

    def moved(self, by):
        """The count of steps was put right by so much."""
        self.searched = None
        for one in self.reds:
            one.place = one.place[0] + by[0], one.place[1] + by[1]

    def on(self, now):
        return [r for r in self.reds if now - r.last <= DISC_S and now - r.began < DISC_MOST]

    def red(self, now):
        return [r.place for r in self.on(now)]

    def claw(self, now):
        return self.claws if self.claws_at is not None and now - self.claws_at <= CLAW_S else {}

    def clear(self, now):
        return not self.red(now) and (self.last_red is None or now - self.last_red > CLEAR_S)

    def quiet(self, now, since):
        return now - (since if self.last is None else max(since, self.last)) > QUIET_S

    def near_claws(self, place, now):
        """How many tiles too near to the claws a place is, or too far ahead with the crab in front of it."""
        claws, (x, y) = self.claw(now), place
        if not claws:
            return 0.0
        # Whatever is further ahead than a claw's near end is under the crab
        worst = max(0.0, max(CLAW_ROOM - math.hypot(at - x, max(0.0, low - y)) for at, low in claws.items()))
        if y > OUT_OF_REACH and min(claws) - BESIDE < x < max(claws) + BESIDE and not self.red(now):
            worst = max(worst, min(2.0, 0.5 + y - OUT_OF_REACH))
        return worst

    def under(self, place, now, later=0.0):
        """How many tiles too far into red discs a place is, so many seconds from now."""
        return sum(max(0.0, RADIUS + ROOM - math.dist(place, r.place)) * r.counts(now + later) for r in self.on(now))


SQUARE, STEP, STEPS = 0.9, 0.4, 5  # tiles, seconds and how many of them: how the ways out from under coconuts are searched
KEEPS = 0.16          # seconds such a search is good for, unless another picture came
DRAWN = 0.1           # for every tile from HOME at the end of that


def ways_out(ways, dangers, box, now, begins):
    """value(place): how bad it gets from there, begun so many seconds from now, by the best way of all there are through
    the red discs in STEPS steps, each of them in any of the directions."""
    left, near, right, far = box
    wide, long = int((right - left) / SQUARE) + 1, int((far - near) / SQUARE) + 1
    squares = [(left + i * SQUARE, near + j * SQUARE) for j in range(long) for i in range(wide)]
    always = [dangers.near_claws(at, now) for at in squares] if dangers.claw(now) else [0.0] * len(squares)
    reds = [(r, [max(0.0, RADIUS + ROOM - math.dist(at, r.place)) for at in squares]) for r in dangers.on(now)]
    moves = [(round(dx * STEP / SQUARE), round(dy * STEP / SQUARE)) for _keys, dx, dy in ways]
    after = [DRAWN * math.dist(at, HOME) for at in squares]
    for step in reversed(range(STEPS)):
        here = always
        for red, deep in reds:
            share = red.counts(now + begins + step * STEP)
            here = [h + share * d for h, d in zip(here, deep)]
        if step == STEPS - 1:
            after = [a + b for a, b in zip(here, after)]
            continue
        best = []
        for j in range(long):
            to = [(a, (j + b) * wide) for a, b in moves if 0 <= j + b < long]
            for i in range(wide):
                best.append(here[j * wide + i] + min(after[row + i + a] for a, row in to if 0 <= i + a < wide))
        after = best

    def value(place):
        i, j = round((place[0] - left) / SQUARE), round((place[1] - near) / SQUARE)
        return after[min(long - 1, max(0, j)) * wide + min(wide - 1, max(0, i))]
    return value


def steer(here, to, speed, dangers, box, now, held=()):
    """The keys to hold now: () is to stand. box: (left, near, right, far) to stay in; held: the keys held until now."""
    known = {}

    def bad(place, seconds):
        key = round(4 * place[0]), round(4 * place[1]), seconds
        if key not in known:
            out = max(0.0, box[0] - place[0], place[0] - box[2]), max(0.0, box[1] - place[1], place[1] - box[3])
            known[key] = dangers.under(place, now, seconds) + dangers.near_claws(place, now) + 1.5 * math.hypot(*out)
        return known[key]
    ways = [(keys, *(shift(keys, speed) if keys else (0.0, 0.0))) for keys in (*WAYS, ())]
    value, known_ways = None, dangers.searched
    if dangers.on(now):
        if not known_ways or known_ways[1] != box or now - known_ways[0] > KEEPS:
            known_ways = dangers.searched = now, box, ways_out(ways, dangers, box, now, AHEAD[FIRST])
        value = known_ways[2]
    best, most = (), None
    for keys, dx, dy in ways:
        cost, near = 0.0, math.dist(here, to)
        for seconds in AHEAD[:FIRST]:
            place = here[0] + dx * seconds, here[1] + dy * seconds
            near = min(near, math.dist(place, to))
            cost += bad(place, seconds)
            if near < CLOSE:  # there, and from there on it goes another way
                break
        cost = WEIGHT * cost + near + (TURNS if keys != tuple(held) else 0.0) + (0.0 if keys else STANDS)
        if most is not None and cost >= most:
            continue
        if value:
            then = value((here[0] + dx * AHEAD[FIRST], here[1] + dy * AHEAD[FIRST]))
        else:
            then = min(sum(bad((place[0] + x * (s - seconds), place[1] + y * (s - seconds)), s) for s in AHEAD[FIRST:])
                       for _keys, x, y in ways)
        if most is None or cost + WEIGHT * then < most:
            best, most = keys, cost + WEIGHT * then
    return best


class Dodge(WalkingHands):
    """Hands that walk no pattern. The camera is straight above and turned as on arrival, and so are track and leash.
    sign(t): told when the crab was surely there."""

    def __init__(self, walker, track, leash, leave, lookout, course, sign=lambda t: None):
        super().__init__(walker, track, leash, leave, lookout, course, above=True)
        self.dangers, self.sign = Dangers(list(leash.edges)), sign
        self.why, self.why_at = None, None
        self.to_right = self.place()[0] < (LEFT + RIGHT) / 2
        self.stood = 0.0
        self.inside = 0.0  # seconds in a red disc

    def place(self):
        return self.leash.field(self.track.place)

    # -- what the pictures say
    def note_tokens(self, tokens, t):
        if not self.track.steady(t) or self.track.tilt:
            return
        gone = self.track.since(t)
        here = self.leash.field((self.track.x - gone[0], self.track.y - gone[1]))
        self.dangers.saw([(d.kind, (here[0] + d.x, here[1] + d.y)) for d in tokens if d.kind in ("red", "claw")], t)
        if self.dangers.sign == t:
            self.sign(t)
        super().note_tokens([token for token in tokens if token.kind not in ("red", "claw")], t)

    def moved_tokens(self, by):
        super().moved_tokens(by)
        self.dangers.moved(by)

    def may_leave(self):
        """Not at once: see good_moment."""
        why = self.leave()
        if why and not self.why:
            self.why, self.why_at = why, self.c.clock.now()

    def good_moment(self, now):
        seen = self.dangers
        return now - self.why_at > LEAVE_MOST or seen.quiet(now, self.began) or \
            seen.clear(now) and seen.last_red is not None and now - seen.last_red < JUST and self.place()[0] > -2

    # -- where to
    def box(self, now):
        """(left, near, right, far): less of it the longer the sprinkler hasn't been seen."""
        far = LOOT if self.dangers.quiet(now, self.began) else FAR if self.dangers.clear(now) else FAR_FREE
        (left, right), (near, ahead) = self.leash.box(limits=False)
        low = min(max(LEFT, left), -2.0), min(max(NEAR, near), LINE)
        return *low, max(min(RIGHT, right), 0.0), max(min(far, ahead), LINE + 1)

    def may(self, place, box, now):
        x, y = self.leash.field(place)
        if not (box[0] <= x <= box[2] and box[1] <= y <= box[3]):
            return False
        return not any(math.dist((x, y), red) < RADIUS + ROOM for red in self.dangers.red(now)) and \
            not self.dangers.near_claws((x, y), now)

    def token(self, now, box):
        """The one it is walking to, or another one on its way from side to side; None: none that is safe."""
        course, track = self.course, self.track

        def may(place):
            return self.may(place, box, now)
        one = course.target
        if one and course.there() and may(one.place):
            if math.dist(one.place, track.place) > (AT_BUBBLE if one.ball else CLOSE):
                return one
            course.arrived(now)
        elif one:
            course.put_off()
        x, _y = self.place()
        one = course.next(now, track.place, track.place, ((RIGHT if self.to_right else LEFT) - x, 0.0), may)
        if one:
            course.set_out(one)
        return one

    # -- and there
    def stay(self):
        """Until there is a reason to leave, and nothing is coming down just then; or until the crab is gone."""
        clock = self.c.clock
        self.began = last = clock.now()
        while True:
            self.heed()
            self.lookout.hurry = True
            now = clock.now()
            if self.why and self.good_moment(now):
                return self.why
            if self.lookout.asleep():
                return BLIND
            if now - max(self.began, self.dangers.sign or 0.0, self.tag_at()) > GONE_S:
                return GONE
            here, box = self.place(), self.box(now)
            if self.to_right and here[0] > box[2] - 1 or not self.to_right and here[0] < box[0] + 1:
                self.to_right = not self.to_right
            token = self.token(now, box) if not self.why else None
            self.to_right = self.to_right or bool(self.why and not self.dangers.clear(now))  # to where the way out is
            to = self.leash.field(token.place) if token else (box[2] if self.to_right else box[0], LINE)
            if not token and not self.dangers.clear(now):
                to = HOME
            keys = steer(here, to, self.walker.speed_fn() / 4, self.dangers, box, now, self.pressed)
            if not token and not self.dangers.clear(now) and shift(keys, 1)[0] * (1 if self.to_right else -1) < -0.5:
                self.to_right = not self.to_right  # a disc is in the way: back to the other side
            self.press(keys)
            self.c.wait(TICK)
            self.count()
            passed, last = clock.now() - last, clock.now()
            self.stood += 0.0 if keys else passed
            self.inside += passed if any(math.dist(here, red) < RADIUS for red in self.dangers.red(now)) else 0.0

    tag_at = staticmethod(lambda: 0.0)  # when the crab's tag was last seen

    def report(self):
        return {"discs": self.dangers.seen, "in_discs_s": round(self.inside, 1), "stood_s": round(self.stood, 1)}
