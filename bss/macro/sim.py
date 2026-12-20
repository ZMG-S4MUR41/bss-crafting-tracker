"""A pretend player for tests and dry runs: turns key presses into a 2D position and camera yaw.

Model (simple on purpose):
- Position is (x, y) in tiles on a flat map; yaw is the camera heading in degrees, clockwise,
  0 = facing +y (away from the hive after a reset). w/s move along the heading, d/a across it.
  Two keys at once move along the diagonal at full speed; opposite keys cancel.
- Walking speed is speed_fn() studs per second, sampled each time the state is brought up to date
  (every key event or read), so it is constant between events.
- . and , turn the camera rotate_deg per press (on key down).
- Cannon: an E press (when e_launches) starts a launch and adds the optional launch vector (world
  tiles). Until the second Space press the player is in the air and keys do nothing; from the
  second Space to the third the glider is open and held direction keys move at glide_speed tiles
  per second; the third Space closes it and walking resumes. Falling time is not modelled.
"""

import math

from bss.core.contracts import KeyBackend
from bss.macro.movement import ROTATE_DEG, STUDS_PER_TILE


class SimBackend(KeyBackend):
    def __init__(self, clock, speed_fn, rotate_deg=ROTATE_DEG, glide_speed=12.0,
                 launch=(0.0, 0.0), e_launches=True, start=(0.0, 0.0), yaw=0.0):
        self.clock = clock
        self.speed_fn = speed_fn
        self.rotate_deg = rotate_deg
        self.glide_speed = glide_speed
        self.launch = launch
        self.e_launches = e_launches
        self._x, self._y = float(start[0]), float(start[1])
        self._yaw = float(yaw)
        self.held = set()
        self.state = "walk"  # walk | launched | gliding
        self._spaces = 0
        self._last = clock.now()
        self.path = [(self._x, self._y)]
        self.presses = []  # (time, key) of every key down

    # -- KeyBackend
    def key_down(self, key):
        self._advance()
        self.held.add(key)
        self.presses.append((self.clock.now(), key))
        if key == "period":
            self._yaw = (self._yaw + self.rotate_deg) % 360
        elif key == "comma":
            self._yaw = (self._yaw - self.rotate_deg) % 360
        elif key == "e" and self.e_launches and self.state == "walk":
            self.state, self._spaces = "launched", 0
            self._move_to(self._x + self.launch[0], self._y + self.launch[1])
        elif key == "space" and self.state == "launched":
            self._spaces += 1
            if self._spaces >= 2:
                self.state = "gliding"
        elif key == "space" and self.state == "gliding":
            self.state = "walk"

    def key_up(self, key):
        self._advance()
        self.held.discard(key)

    # -- state
    @property
    def position(self):
        self._advance()
        return self._x, self._y

    @property
    def yaw(self):
        return self._yaw

    def _move_to(self, x, y):
        if (x, y) != (self._x, self._y):
            self._x, self._y = x, y
            self.path.append((x, y))

    def _advance(self):
        now = self.clock.now()
        dt, self._last = now - self._last, now
        if dt <= 0 or self.state == "launched":
            return
        fwd = ("w" in self.held) - ("s" in self.held)
        side = ("d" in self.held) - ("a" in self.held)
        if not fwd and not side:
            return
        if self.state == "gliding":
            speed = self.glide_speed
        else:
            speed = self.speed_fn() / STUDS_PER_TILE
        norm = math.hypot(fwd, side)
        rad = math.radians(self._yaw)
        # heading (sin, cos); right of heading (cos, -sin)
        dx = (fwd * math.sin(rad) + side * math.cos(rad)) / norm
        dy = (fwd * math.cos(rad) - side * math.sin(rad)) / norm
        self._move_to(self._x + dx * speed * dt, self._y + dy * speed * dt)
