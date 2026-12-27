"""Shared pieces every macro module builds on: key names, clocks, the key controller and frames.

Nothing here touches the screen or the keyboard. Real input lives in bss/core/input.py and is only
used once the macro is armed against the game; tests and dry runs use FakeClock with a recording or
simulated backend instead.
"""

import contextlib
import threading
import time

# Key names the macro uses. Backends map them to scancodes (real input) or meaning (simulator).
MOVE_KEYS = ("w", "a", "s", "d")
CAMERA_KEYS = ("comma", "period", "pageup", "pagedown", "i", "o")  # , . turn; PgUp PgDn tilt; I O zoom
ACTION_KEYS = ("space", "e", "r", "esc", "enter", "shift", "tab")
HOTBAR_KEYS = ("1", "2", "3", "4", "5", "6", "7")
MOUSE_KEYS = ("lmb",)  # the left mouse button, held like a key (the tool swings while it's down)
KEYBOARD_KEYS = MOVE_KEYS + CAMERA_KEYS + ACTION_KEYS + HOTBAR_KEYS
KEYS = KEYBOARD_KEYS + MOUSE_KEYS
# What goes on for as long as the key is down. After a pause these are pressed again for the rest of their time. Every
# other key does its work once, when it goes down: pressed again, the camera would turn twice.
HELD_KEYS = MOVE_KEYS + MOUSE_KEYS + ("i", "o")
TAP_S = 0.25  # a pause waits for the end of a tap that began less than this long ago
JUMP_S = 1.0  # after that a jump is over


class StopRequested(Exception):
    """Raised inside any wait when the user pressed stop; every key is released first."""


class BrokenOff(StopRequested):
    """After a pause the macro doesn't know any more where the character is: the player walked, say. What it was doing is
    over, but not the run. It is a StopRequested because it needs the same of whoever is at work: end now, without
    another key or click. The engine then begins again from the hive."""


class RealClock:
    """The run's time: wall time, less the time it stood still (a pause). Sleeps are accurate to about a millisecond
    (plain time.sleep is ~15 ms on Windows)."""

    SPIN = 0.002  # spin-wait the last 2 ms
    _still, _lost = None, 0.0  # since when it stands still; how much it has stood still before

    def now(self):
        still = self._still
        return time.perf_counter() - self._lost if still is None else still

    def stand_still(self):
        if self._still is None:
            self._still = self.now()

    def go_on(self):
        still = self._still
        if still is not None:
            self._lost = time.perf_counter() - still
            self._still = None

    def sleep(self, seconds):
        end = time.perf_counter() + max(0.0, seconds)
        while True:
            left = end - time.perf_counter()
            if left <= 0:
                return
            if left > self.SPIN:
                time.sleep(left - self.SPIN)


class FakeClock:
    """Simulated time for tests and dry runs: sleep() just moves the clock forward."""

    def __init__(self, start=0.0):
        self.t = float(start)
        self.still = False

    def now(self):
        return self.t

    def sleep(self, seconds):
        if self.still:
            raise AssertionError("a wait on a clock that stands still never ends")
        self.t += max(0.0, seconds)

    def stand_still(self):
        self.still = True

    def go_on(self):
        self.still = False


class KeyBackend:
    """Where key presses go. Subclasses: RecordingBackend (tests), the simulator, SendInputBackend."""

    def key_down(self, key):
        raise NotImplementedError

    def key_up(self, key):
        raise NotImplementedError


class RecordingBackend(KeyBackend):
    """Keeps [(time, key, "down"|"up")] using the controller's clock; never touches the system."""

    def __init__(self, clock):
        self.clock = clock
        self.events = []

    def key_down(self, key):
        self.events.append((self.clock.now(), key, "down"))

    def key_up(self, key):
        self.events.append((self.clock.now(), key, "up"))


class Controller:
    """Presses keys through a backend, waits on a clock, and stops cleanly.

    Every wait goes through wait(), which checks the stop event in small steps, so a stop request
    takes effect within ~10 ms and always releases held keys.
    """

    STEP = 0.01

    def __init__(self, backend, clock=None, stop=None):
        self.backend = backend
        self.clock = clock or RealClock()
        self.stop = stop or threading.Event()
        self.held = set()
        self.interrupt = None  # called at every check_stop: may raise to break off what is being done
        self.pausing = None    # a pausing.Pause, for a run that can be paused
        self.flying = 0        # above 0: in the air, where letting go of the keys changes where it lands
        self._pressed = self._jumped = float("-inf")  # when the last key went down, and when Space did

    # -- keys
    def down(self, *keys):
        for k in keys:
            if k not in KEYS:
                raise ValueError(f"unknown key {k!r}")
            if k not in self.held:
                self.check_pause(k)
                held = set(self.held)
                while True:
                    try:
                        self.backend.key_down(k)
                        break
                    except StopRequested:  # e.g. the game lost focus: the backend already let go of its keys
                        self.held.clear()
                        if not self._pause_comes():
                            raise
                        self._sit_out(held, k)
                self.held.add(k)
                self._pressed = self.clock.now()
                if k == "space":
                    self._jumped = self._pressed

    def up(self, *keys):
        for k in keys:
            if k in self.held:
                self.backend.key_up(k)
                self.held.discard(k)

    def release_all(self):
        for k in sorted(self.held):
            self.backend.key_up(k)
        self.held.clear()

    # -- a pause
    def check_pause(self, key=None, resting=False):
        """Sits a pause out, if there is one: every key up, and the clock stands still. Then what was held goes down
        again for the rest of its time. Raises StopRequested when the run is stopped meanwhile, and BrokenOff when the
        macro has lost its place. key: the one about to go down. resting: nothing is being done (engine.rest), so there
        is nothing to break off."""
        if self.pausing and self.pausing.wanted() and (resting or not self._tapping()):
            self._sit_out(set(self.held), key, resting)

    def _tapping(self):
        """In the middle of a short press, which has to stay long enough for the game to see it. Not when somebody has
        let go of the keys already and stopped the clock (Pause.overdue): it would never be over."""
        return not self.pausing.behind and any(k not in HELD_KEYS for k in self.held) \
            and self.clock.now() - self._pressed < TAP_S

    def _pause_comes(self):
        """The game isn't in front any more. Whether that is a pause; if not, it ends the run."""
        return bool(self.pausing) and self.pausing.comes()

    def _sit_out(self, held, key=None, resting=False):
        jumping = self.clock.now() - self._jumped < JUMP_S and not held.isdisjoint(MOVE_KEYS)
        try:
            while True:
                self.clock.stand_still()
                try:
                    self.release_all()
                except OSError:  # see FocusGuard.check
                    self.held.clear()
                self.pausing.sit_out(key, resting, jumping or self.flying > 0)
                try:
                    for k in sorted(held.intersection(HELD_KEYS)):
                        self.backend.key_down(k)
                        self.held.add(k)
                    return
                except StopRequested:  # and away from the front again
                    self.held.clear()
                    if not self._pause_comes():
                        raise
        finally:
            self.pausing.over()

    @contextlib.contextmanager
    def in_the_air(self):
        self.flying += 1
        try:
            yield
        finally:
            self.flying -= 1

    # -- time
    def check_stop(self):
        """Raise StopRequested (keys released) if stop was pressed or the backend's own check fails,
        e.g. FocusGuard.check() when the game window is no longer in front during a long hold."""
        if self.stop.is_set():
            try:
                self.release_all()
            except OSError:  # see FocusGuard.check
                self.held.clear()
            raise StopRequested()
        self.check_pause()
        check = getattr(self.backend, "check", None)
        if check:
            held = set(self.held)
            try:
                check()
            except StopRequested:  # the backend already let go of its keys
                self.held.clear()
                if not self._pause_comes():
                    raise
                self._sit_out(held)
        if self.interrupt:
            try:
                self.interrupt()
            except Exception:
                self.release_all()
                raise

    def wait(self, seconds):
        end = self.clock.now() + max(0.0, seconds)
        while True:
            self.check_stop()
            left = end - self.clock.now()
            if left <= 0:
                return
            self.clock.sleep(min(self.STEP, left))

    def hold(self, keys, seconds):
        """Hold one or more keys together for a time, then let go."""
        keys = (keys,) if isinstance(keys, str) else tuple(keys)
        self.down(*keys)
        try:
            self.wait(seconds)
        finally:
            self.up(*keys)

    def tap(self, key, seconds=0.05, times=1, gap=0.05):
        for i in range(times):
            self.hold(key, seconds)
            if i + 1 < times:
                self.wait(gap)


class Frame:
    """A screenshot as ScreenDriver.grab returns it: BGRA bytes, top row first, 4 bytes a pixel."""

    def __init__(self, width, height, bgra):
        if len(bgra) != width * height * 4:
            raise ValueError("pixel buffer doesn't match width x height")
        self.width, self.height, self.bgra = width, height, bgra

    @classmethod
    def solid(cls, width, height, rgb):
        r, g, b = rgb
        return cls(width, height, bytes((b, g, r, 255)) * (width * height))

    def pixel(self, x, y):
        """(r, g, b) at a point."""
        i = (y * self.width + x) * 4
        b, g, r = self.bgra[i], self.bgra[i + 1], self.bgra[i + 2]
        return r, g, b

    def crop(self, x, y, w, h):
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.width, x + w), min(self.height, y + h)
        rows = [self.bgra[(r * self.width + x0) * 4:(r * self.width + x1) * 4] for r in range(y0, y1)]
        return Frame(max(0, x1 - x0), max(0, y1 - y0), b"".join(rows))

    def doubled(self):
        """Twice as wide and high, for words too small to be read."""
        b, w = self.bgra, self.width * 4
        rows = []
        for y in range(self.height):
            row = b[y * w:(y + 1) * w]
            wide = b"".join(row[i:i + 4] * 2 for i in range(0, w, 4))
            rows += (wide, wide)
        return Frame(self.width * 2, self.height * 2, b"".join(rows))

    def with_rect(self, x, y, w, h, rgb):
        """A copy with a filled rectangle: for building test frames."""
        r, g, b = rgb
        px = bytes((b, g, r, 255))
        buf = bytearray(self.bgra)
        for row in range(max(0, y), min(self.height, y + h)):
            start = (row * self.width + max(0, x)) * 4
            end = (row * self.width + min(self.width, x + w)) * 4
            buf[start:end] = px * ((end - start) // 4)
        return Frame(self.width, self.height, bytes(buf))
