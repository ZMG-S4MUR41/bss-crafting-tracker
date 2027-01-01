"""Open-loop movement: the movespeed model, walking a distance, camera presses and direction keys.

Distances are in tiles (1 tile = 4 studs). A walk holds its keys until speed x elapsed time adds up
to the distance, the way the game's own movement works; nothing here looks at the screen.
"""

import math
from dataclasses import dataclass

STUDS_PER_TILE = 4
ROTATE_DEG = 45  # camera turn per , or . press (4 presses = half a turn); unverified, configurable
TAP_S = 0.05     # how long a jump or zoom key is held
TAP_GAP_S = 0.05
# How long a key that turns or tilts the camera is down, and up again before the next press. A game at 60 pictures a
# second makes one every 16.7 ms, so one whole picture falls into each. (2026-12-23, in the game, standing still: of 96
# turns at 30 down to 10 ms none was lost.) Put 0.05 here if turns do get lost; a run does so by itself, until it ends,
# once it looks like that (sprinkler.Track.check_turns, "turn_lost" in the log).
TURN_S = 0.02
# The camera tilts in steps of 15 degrees, from straight down over the character (80 degrees) to straight up (-80). Level
# (Walker.level, 20 degrees) is this many presses of Page Up from the one end and this many whole ones of Page Down from
# the other; pressed on, it stays at the end.
TILT_UP, TILT_DOWN = 4, 6
# The game zooms one step for every press, however long the key is held (2026-12-27: held for 0.85 s five times in a row, the
# camera came out a step each time). From beside the character it takes 5 to where it goes no further.
ZOOM_STEPS = 7
TILT_PAUSE_S = 0.15  # longer than a frame of the game, however slow it runs
STOP_LOOK_S = 0.15  # a walk that ends within this isn't asked any more whether to stop: a picture takes a third of it
MIN_WAIT_S = 1e-4  # smallest wait in a walk, so float rounding can't stall the clock

# Buff multipliers used by the speed model and by from_entered_speed.
HASTY_GUARD = 1.1
GIFTED_HASTY = 1.15
BOTH_GUARDS = HASTY_GUARD * GIFTED_HASTY  # 1.265


@dataclass
class SpeedModel:
    """Movespeed in studs per second from a base speed and buffs.

    base is the whole-number speed without hasty guard / gifted hasty; the user enters their unbuffed
    in-game speed and from_entered_speed works out base and the two guards from it.
    """

    base: float = 28.0
    coconut_haste: int = 0
    bear_morph: bool = False
    hasty_guard: bool = False
    gifted_hasty: bool = False
    haste_stacks: int = 0
    haste_plus: bool = False
    oil: bool = False
    smoothie: bool = False
    ambiguous: bool = False  # set by from_entered_speed when more than one reading fits

    def speed(self):
        v = self.base + 10 * self.coconut_haste + (4 if self.bear_morph else 0)
        if self.hasty_guard:
            v *= HASTY_GUARD
        if self.gifted_hasty:
            v *= GIFTED_HASTY
        v *= 1 + 0.1 * self.haste_stacks
        if self.haste_plus:
            v *= 2
        if self.oil:
            v *= 1.2
        if self.smoothie:
            v *= 1.25
        return v

    @classmethod
    def from_entered_speed(cls, value, tol=0.06):
        """Read base and guards from the speed shown in game with no temporary buffs.

        A reading fits when value / factor is within tol of a whole number. A whole-number value is
        taken as plain (no guards) even if a guard reading also fits, e.g. 33 = 33 or 30 x 1.1; that
        case is flagged ambiguous. speed() returns the entered value either way; the reading only
        matters once additive buffs (coconut haste, bear morph) are added before the multipliers.
        Otherwise the closest fitting guard reading wins. If nothing fits, base = value, no guards.
        """
        value = float(value)
        if value <= 0:
            raise ValueError(f"movespeed must be positive, got {value}")
        readings = (
            (1.0, False, False),
            (HASTY_GUARD, True, False),
            (GIFTED_HASTY, False, True),
            (BOTH_GUARDS, True, True),
        )
        fits = []
        for factor, hasty, gifted in readings:
            base = round(value / factor)
            err = abs(value - base * factor)
            if base > 0 and err <= tol:
                fits.append((err, factor, base, hasty, gifted))
        if not fits:
            return cls(base=value)
        plain = [f for f in fits if f[1] == 1.0]
        _err, _factor, base, hasty, gifted = plain[0] if plain else min(fits)
        return cls(base=float(base), hasty_guard=hasty, gifted_hasty=gifted, ambiguous=len(fits) > 1)


class Directions:
    """Maps pattern directions to w/a/s/d.

    Abstract directions are relative to the field: away_fb / toward_fb on the front-back axis,
    away_lr / toward_lr on the left-right axis. By default away_fb = w, toward_fb = s, away_lr = d,
    toward_lr = a; invert_fb / invert_lr swap a pair. Plain forward/back/left/right never invert.
    """

    ABSTRACT = ("away_fb", "toward_fb", "away_lr", "toward_lr")
    PLAIN = {"forward": "w", "back": "s", "left": "a", "right": "d"}
    OPPOSITE = {"w": "s", "s": "w", "a": "d", "d": "a"}

    def __init__(self, invert_fb=False, invert_lr=False):
        fb = ("s", "w") if invert_fb else ("w", "s")
        lr = ("a", "d") if invert_lr else ("d", "a")
        self.map = dict(self.PLAIN)
        self.map.update(away_fb=fb[0], toward_fb=fb[1], away_lr=lr[0], toward_lr=lr[1])
        for k in "wasd":
            self.map[k] = k

    def key(self, name):
        try:
            return self.map[name]
        except KeyError:
            raise ValueError(f"unknown direction {name!r}") from None

    def keys(self, direction):
        """A direction or a pair of them (a diagonal) as a tuple of keys."""
        names = (direction,) if isinstance(direction, str) else tuple(direction)
        return tuple(self.key(n) for n in names)


class Walker:
    """Walks distances and works the camera through a Controller.

    speed_fn() returns the current movespeed in studs per second; it is sampled every
    controller.STEP so a buff that changes mid-walk is followed (trapezoid integration).
    A diagonal (two keys) is measured along the diagonal: the game moves at full speed that way.
    """

    def __init__(self, controller, speed_fn, rotate_deg=ROTATE_DEG):
        self.controller = controller
        self.speed_fn = speed_fn
        self.rotate_deg = rotate_deg
        self.turn_s = TURN_S
        self.late = None  # told of studs that were covered but only counted later (below 0: too many were), at once

    def walk(self, tiles, *keys, stop=None):
        """Hold keys until tiles x 4 studs are covered, or stop says so (see cover). Returns the seconds held."""
        if not keys:
            raise ValueError("walk needs at least one key")
        if tiles <= 0:
            return 0.0
        c = self.controller
        self.refresh_speed()
        c.down(*keys)
        try:
            return self.cover(tiles, look=True, stop=stop)
        finally:
            c.up(*keys)

    def cover(self, tiles, look=False, stop=None):
        """Wait while whatever keys are already held carry the player tiles x 4 studs (for key
        sequences that press and release keys part way through a move). Returns the seconds. look: also
        watch for a new speed on the way (LiveSpeed.on_the_way); not inside a jump or a flight. stop(tiles so far): asked
        on the way, True ends it there. It may take a picture's time to answer; not asked any more near the end, where
        that would make the walk longer."""
        if tiles <= 0:
            return 0.0
        c = self.controller
        target = tiles * STUDS_PER_TILE
        done = 0.0
        news = getattr(self.speed_fn, "on_the_way", None) if look else None
        v_prev = self._speed()
        start = last = c.clock.now()
        while done < target - 1e-9:
            c.wait(max(MIN_WAIT_S, min(c.STEP, (target - done) / v_prev)))
            now = c.clock.now()
            v = self._speed()
            done += (v_prev + v) / 2 * (now - last)
            last, v_prev = now, v
            studs = news(now - start) if news else 0.0
            if studs:
                done += studs
                if self.late:
                    self.late(studs)
            if stop and target - done > STOP_LOOK_S * v and stop(done / STUDS_PER_TILE):
                break
        return last - start

    def refresh_speed(self):
        """Let a speed_fn that reads buffs off the screen (buffs.LiveSpeed) look again. Called before
        keys go down, so the time the look takes is never counted as walking."""
        refresh = getattr(self.speed_fn, "refresh", None)
        if refresh is not None:
            refresh()

    def _speed(self):
        v = self.speed_fn()
        if v <= 0:
            raise ValueError(f"movespeed must be positive, got {v}")
        return v

    def _taps(self, key, n):
        if n > 0:
            self.controller.tap(key, TAP_S, times=n, gap=TAP_GAP_S)

    def camera(self, key, n):
        """n presses of a key that turns, tilts or zooms the camera."""
        if n > 0:
            self.controller.check_stop()  # without it crab.Steps takes this press and one right before it for one
            self.controller.tap(key, self.turn_s, times=n, gap=self.turn_s)

    def rotate(self, n):
        """Turn the camera n presses: positive = . (right), negative = , (left)."""
        self.camera("period" if n > 0 else "comma", abs(n))

    def zoom(self, n):
        """Zoom n presses: positive = o (out), negative = i (in)."""
        self._taps("o" if n > 0 else "i", abs(n))

    def zoom_out(self):
        """All the way out, after a turn and before a look. Whatever is behind the camera (a tree, the ramp, a hive)
        pushes it closer, and there it stays when nothing is behind it any more (2026-12-23), so one thing in the way
        spoiled every look after it."""
        self.camera("o", ZOOM_STEPS)

    def tilt(self, n):
        """Tilt n presses: positive = Page Up, negative = Page Down."""
        self.camera("pageup" if n > 0 else "pagedown", abs(n))

    def together(self, ups):
        """That many presses up with one out along with every one of them: the camera does both at once."""
        c, s = self.controller, self.turn_s
        c.check_stop()
        for i in range(max(ups, ZOOM_STEPS)):
            keys = ("pageup", "o") if i < min(ups, ZOOM_STEPS) else ("pageup",) if i < ups else ("o",)
            c.down(*keys)
            try:
                c.wait(s)
            finally:
                c.up(*keys)
            c.wait(s)

    def look_down(self):
        """From level (Walker.level) to straight above and all the way out, with two presses to spare. 0.3 seconds."""
        self.together(TILT_UP + 2)

    def look_down_from_any(self):
        """look_down from any tilt. 0.4 seconds."""
        self.together(TILT_UP + TILT_DOWN + 1)

    def look_level(self):
        """From straight above (look_down) back to level, and all the way out. Up a little first, in case a press got
        lost: level is counted from the top. Half a second."""
        self.together(2)
        self.controller.wait(max(0.0, TILT_PAUSE_S - self.turn_s))
        self.tilt(-TILT_UP)

    def level_out(self):
        """level and zoom_out in one, from anywhere."""
        self.together(TILT_UP + TILT_DOWN + 1)
        self.controller.wait(TILT_PAUSE_S)
        self.tilt(-TILT_UP)

    def level(self):
        """The camera looking down as camera.py has it: up to where it goes no further, straight over the character,
        and four presses back. A respawn leaves it at 22.9 degrees, joining the game at 20, a player anywhere.
        The game adds up what is pressed within one frame before it looks how far the camera may go. So without a pause
        the last press up could swallow the first one down (2026-12-23: in two of five times the camera ended at 35)."""
        self.overhead()
        self.tilt(-TILT_UP)

    def overhead(self):
        """The camera straight above the character (camera.OVERHEAD), from any tilt: more presses up than there are steps,
        as it goes no further than that. With the pause after them a press down right behind counts."""
        self.tilt(TILT_UP + TILT_DOWN + 1)
        self.controller.wait(TILT_PAUSE_S)

    def jump(self):
        self._taps("space", 1)


def diagonal_parts(tiles):
    """How far a diagonal move of this length goes along each axis."""
    return tiles / math.sqrt(2)
