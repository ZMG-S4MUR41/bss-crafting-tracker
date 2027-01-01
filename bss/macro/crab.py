"""Notices the Coconut Crab, and leaves the Coconut field when it has to.

It comes out of its cave at the back wall about 4 seconds after the character is in the field, every time, unless the
player has beaten it in the last 36 hours, and goes back in as soon as the player has left. On 2026-12-23 it was in
sight 5 seconds after the way in had ended; 14 seconds later the character lost most of its health, after 22 it died.

Two signs, either is enough. Its tag: over the green bar with its health, which any mob has, and a little apart from it
a brown one with the time it stays. In 10,000 saved pictures only Mondo Chick and a Windy Bee had that too, elsewhere.
And the player's own health bar, which the game draws only while some of it is lost: in this field nothing else takes
any, and the tag can be out of sight.

A thread of its own looks, only from the end of the way in until the way home begins. Whoever waits on the controller
then gets Crab, with every key let go. Since 2027-01-01 a stay that can see tokens from above goes on beside it, out of its
reach (begin's stays; dodge.py), for as long as no more than a third of the health is gone. Any other one, and that one
then, runs out of the field from wherever the character stands (tasks.GatherTask.flee; Steps, way_out), and the field is
left alone for a while. Another player's crab looks the same and counts the same.
"""

import math
import threading
import time

from bss.macro.sprinkler import shift

FIELD = "Coconut"
STAND_IN = "Pumpkin"  # white like Coconut
AWAY_S = 2 * 3600     # by then the player may have beaten it, or it was another player's
EVERY = 1.0
EVERY_BESIDE = 0.4    # and beside it
LEAST = 0.66          # of the health: with less than that it is time to go. One of its coconuts takes two thirds
AGAIN_S = 2           # Crab comes once more after that, if whoever got it only carried on


class Crab(Exception):
    """The Coconut Crab is there: out of the field, and nothing else first."""


# -- its tag

# (blue, green, red), each from .. to. The tag is drawn as it is in any light: brown (157, 114, 73) or one off, green
# (31, 231, 68) to (33, 228, 67). Not wider: the giant coconut in this field is (153, 106, 79) to (158, 108, 81).
BROWN, GREEN = ((69, 77), (110, 118), (153, 161)), ((63, 72), (224, 235), (27, 37))
# A Puffshroom, which can grow in any field, has a time bar as well. In the green one under it stands a flower
# (244, 171, 186), left of the numbers, and the pollen it still wants is dark green (15, 118, 34) where a mob's lost
# health is dark red. Counted no further right than it stands: the game's own red "?" can lie over a boss's bar.
FLOWER, WANTED = ((120, 205), (90, 195), (205, 255)), ((29, 39), (113, 123), (10, 20))
ROWS, STEP = 3, 4  # looked at first: every 3rd line of the picture, and every 4th pixel of it
HIGH = 6, 80       # a bar is 13 pixels high from the middle of the field and 35 from close by, and 7 times as wide


def _table(low, high):
    return bytes(low <= v <= high for v in range(256))


_BROWN, _GREEN, _FLOWER, _WANTED = ([_table(*part) for part in colour] for colour in (BROWN, GREEN, FLOWER, WANTED))


def _marks(frame, y, x0, x1, tables, step=1):
    """A byte for every (step-th) pixel of a line from x0 up to x1: 1 where it has the colour."""
    x0, x1 = max(0, x0), min(frame.width, x1)
    if x0 >= x1 or not 0 <= y < frame.height:
        return b""
    row = frame.bgra[4 * (y * frame.width + x0):4 * (y * frame.width + x1)]
    blue, green, red = (row[i::4 * step].translate(t) for i, t in enumerate(tables))
    both = int.from_bytes(blue, "big") & int.from_bytes(green, "big") & int.from_bytes(red, "big")
    return both.to_bytes(len(blue), "big")


def tag_in(frame):
    """(x, y) of the tag's green bar, or None: a green bar with a brown one right above it that starts just as far
    left. The health it has lost is dark red, at the bar's right end."""
    for y in range(0, frame.height, ROWS):
        marks, at = _marks(frame, y, 0, frame.width, _GREEN, STEP), 0
        while (at := marks.find(b"\1\1", at)) >= 0:
            x = at * STEP
            while x and _marks(frame, y, x - 1, x, _GREEN) == b"\1":
                x -= 1
            if _is_tag(frame, x, y):
                return x, y
            at = marks.find(b"\0", at)
            if at < 0:
                break
    return None


def _is_tag(frame, x, y):
    top = bottom = y
    while bottom - top < HIGH[1] and _marks(frame, top - 1, x + 2, x + 3, _GREEN) == b"\1":
        top -= 1
    while bottom - top < HIGH[1] and _marks(frame, bottom + 1, x + 2, x + 3, _GREEN) == b"\1":
        bottom += 1
    high = bottom - top + 1
    if not HIGH[0] <= high <= HIGH[1]:
        return False
    # The brown bar is as high, and the gap between them 0.4 of that. An Aphid has no gap (a small mob that stays for 30
    # seconds): there the brown bar covers the upper part of the green one.
    if _marks(frame, top - 1, x, x + high, _BROWN).count(1) > 0.2 * high:
        return False
    # The brown bar's text begins further right than this looks, but the icons at the left of the screen can lie half
    # transparent over all of it except its last lines.
    good = 0
    for line in range(round(top - 1.4 * high), round(top - 0.4 * high)):
        bar, beside = _marks(frame, line, x, x + high, _BROWN), _marks(frame, line, x - high, x - 2, _BROWN)
        good += bar.count(1) > 0.8 * high and beside.count(1) < 0.2 * high
    if good < 2:
        return False
    flower, wanted = (sum(_marks(frame, line, x, x + wide * high, colour).count(1) for line in range(top, bottom + 1))
                      for wide, colour in ((2, _FLOWER), (6, _WANTED)))
    return flower < 0.1 * high * high and wanted < 0.3 * high * high


# -- the player's own health

def hurt_in(frame):
    """Whether the player's health bar is there, at the top right: a dark ring, and in it, from the left, what is left
    of the health in one bright colour, green to yellow to red. Places in pixels from the right edge."""
    if frame.width < 200 or frame.height < 40:
        return False

    def at(x, y):
        return frame.pixel(frame.width - x, y)
    ring = [at(x, y) for x in range(24, 134, 10) for y in (10, 29)] + [at(x, y) for x in (15, 138) for y in (16, 20, 24)]
    if max(map(max, ring)) > 56:  # a fifth of what is behind it: 51 at most
        return False
    left = [at(x, y) for x in (130, 132, 134) for y in (15, 19, 23)]
    return min(max(r, g) - b for r, g, b in left) > 100 and max(r + g for r, g, _b in left) > 210 and \
        all(max(c) - min(c) <= 8 for c in zip(*left))


def health_in(frame):
    """The share of the health that is left, or None while the bar isn't there: then nothing is lost."""
    if not hurt_in(frame):
        return None
    left = 0
    for x in range(134, 17, -2):
        r, g, b = frame.pixel(frame.width - x, 19)
        if max(r, g) - b <= 90:
            break
        left += 2
    return left / 118


# -- the way out

class Steps:
    """Where the character stands in the field and how the camera is turned, going by the keys that are down and for how
    long. The rounds count whole steps and whole turns, and the crab comes in the middle of one. tick() is called at
    every wait of the controller, which is every 10 ms.

    place: in tiles from the end of the way in, on the field's arrival view (x right, y ahead, to the back wall).
    view: presses to the right from the routes' way of facing to that view. told(): where the rounds' own count has the
    character, or None; every glimpse of the sprinkler puts that right, so whenever it changes it is believed."""

    def __init__(self, controller, speed, view, turned=0, told=lambda: None):
        self.c, self.speed, self.view, self.told = controller, speed, view, told
        self.place, self.turned = (0.0, 0.0), turned  # turned: presses to the right from the routes' way of facing
        self.last, self.held, self.was_told = controller.clock.now(), frozenset(), None

    def tick(self):
        now, held, told = self.c.clock.now(), frozenset(self.c.held), self.told()
        # Down now and the last time: what went down or up in between was so for no time at all
        x, y = shift(held & self.held, self.speed() / 4 * (now - self.last), self.turned - self.view)
        self.place = told if told and told != self.was_told else (self.place[0] + x, self.place[1] + y)
        self.turned += ("period" in held - self.held) - ("comma" in held - self.held)
        self.last, self.held, self.was_told = now, held, told

    def late(self, studs):
        """Walker.late: Haste changed on the way, and was noticed only now."""
        x, y = shift(self.held, studs / 4, self.turned - self.view)
        self.place = self.place[0] + x, self.place[1] + y


# Along the field's right side runs a lane, two tiles higher. As far as pictures show (two ways home, 2026-12-22 and -23)
# the way home gets onto it over the side of the giant coconut (x 9 to 13, y -3 to 5), follows it to its near end
# (y -9.7) and jumps off there. Left of x = 2 the field's near edge is open: the character falls off, and is lost.
LANE, LINE = 12.9, 0.5  # the x of the lane, and the y along which the way leads there
BESIDE = 5.5            # an x with the coconut still well to the right
SPARE = 7.4             # tiles to push on against the hedge behind it, as many as Natro's own way does from where the
#                         path ends: the count may be wrong, and that side is steep
WAY_HOME = "wf_coconut"
JUMP = 1                # the step of it that goes along the lane and over its end; way_out is instead of those before


def way_out(place):
    """[(keys, tiles)] from this place in the field (see Steps) onto the lane, in the routes' way of facing: there a is
    the field's right and w is away from the back wall, where the crab is."""
    x, y = place
    legs, back = [], y - LINE  # back: so much nearer to the back wall
    if x > BESIDE and abs(back) > 1:  # behind the coconut or in front of it: round it
        legs, x = [("d", x - BESIDE)], BESIDE
    key, slant = "w" if back > 0 else "s", min(abs(back), max(0.0, BESIDE - x))
    legs += [(key, abs(back) - slant), (("a", key), slant * math.sqrt(2)), ("a", LANE + SPARE - x - slant)]
    return [(tuple(keys), tiles) for keys, tiles in legs if tiles >= 0.25]


# -- the watch

class CrabWatch:
    """make_grab() gives grab() -> a Frame, or None without a picture; both are called on the watch's thread. It looks
    between begin() and end() only. check() is for the controller (Controller.interrupt): it raises Crab. paused(): the
    run is, and nothing is looked at."""

    def __init__(self, make_grab, log=lambda event, **info: None, now=time.perf_counter, paused=lambda: False):
        self.make_grab, self.log, self.now, self.paused = make_grab, log, now, paused
        self.steps = None      # of the stay in the field; None: not there, and nothing is looked at
        self.there = False     # noticed and not dealt with yet
        self.hurt = 0          # looks in a row that showed the player's own health bar
        self.stays = False     # whether the stay can go on beside the crab
        self.beside = False    # and does so now: then nobody is told to run
        self.tag_at = 0.0      # when its tag was last seen, and the health then left: None is all of it
        self.health = None
        self.until = self.again = 0.0  # until: when the field needn't be left alone any more
        self._lock, self._quit, self._thread = threading.Lock(), threading.Event(), None

    def begin(self, steps, stays=False):
        """The character has come into the field; steps: a Steps that begins there. stays: what follows can go on beside
        the crab (tasks.GatherTask.beside_crab)."""
        with self._lock:
            self.steps, self.there, self.hurt, self.again = steps, False, 0, 0.0
            self.stays, self.beside, self.health = stays, False, None

    def end(self):
        with self._lock:
            self.steps, self.there, self.beside = None, False, False

    def leave(self, sign):
        """Away from it after all: for a while nobody goes there."""
        self.until = self.now() + AWAY_S
        self.log("crab", field=FIELD, sign=sign, hours=AWAY_S // 3600,
                 message=f"the Coconut Crab is here: leaving, and staying away for {AWAY_S // 3600} hours")

    def harmed(self):
        return self.health is not None and self.health < LEAST

    def look(self, frame):
        """One look at a picture; None: there wasn't one."""
        tag, hurt = (tag_in(frame), hurt_in(frame)) if frame else (None, False)
        with self._lock:
            self.hurt = self.hurt + 1 if hurt else 0
            self.tag_at = self.now() if tag else self.tag_at
            self.health = health_in(frame) if hurt else self.health if frame is None else None
            if not self.steps or self.there or not (tag or self.hurt >= 2):
                return
            self.there, sign = True, "its tag" if tag else "health is being lost"
        if self.stays and not self.harmed():
            self.log("crab_here", field=FIELD, sign=sign,
                     message="the Coconut Crab is here: staying out of its reach, Impale and Rage first")
        else:
            self.stays = False
            self.leave(sign)

    def check(self):
        if not self.steps:
            return
        self.steps.tick()
        if self.there and not self.beside and self.now() >= self.again:
            self.again = self.now() + AGAIN_S
            raise Crab("the Coconut Crab is here")

    def _loop(self):
        grab = None
        while not self._quit.wait(EVERY_BESIDE if self.beside else EVERY):
            if not self.steps or self.paused():
                self.hurt = 0
                continue
            try:
                grab = grab or self.make_grab()
                self.look(grab())
            except Exception:  # a failed look saw nothing
                self.hurt = 0

    def __enter__(self):
        self._thread = threading.Thread(target=self._loop, name="crab watch", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._quit.set()
        self._thread.join(2)
        return False


def left_alone(ctx):
    """The fields to stay away from for now."""
    watch = getattr(ctx, "crabs", None)
    return {FIELD} if watch and watch.now() < watch.until else set()


def stand_in(settings):
    """The field to gather in instead, meanwhile."""
    return next((f for f in settings["rotation"] if f not in (FIELD, settings["field"])), STAND_IN)
