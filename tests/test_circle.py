"""The red cannon's circle: seen in real pictures, and walked to by looking."""

import math
import random
import unittest
from pathlib import Path

from bss.core.contracts import Frame
from bss.core.png import load_png
from bss.macro.circle import RADIUS, beside_ramp, circle_in
from bss.macro.routes import RouteFailed
from tests.test_routes import Prompts, RampAndCannon

W, H = 960, 504


def picture(name=None, at=(134, 150)):
    """A part of a real picture (2026-12-30, half as fine) where it was, brown round it."""
    buf = bytearray(b"\x40\x60\x90\xff" * (W * H))
    if name:
        part = load_png(Path(__file__).parent / "pictures" / f"{name}.png")
        for row in range(part.height):
            to = ((at[1] + row) * W + at[0]) * 4
            buf[to:to + part.width * 4] = part.bgra[row * part.width * 4:(row + 1) * part.width * 4]
    return Frame(W, H, bytes(buf))


class Seen(unittest.TestCase):
    def test_in_real_pictures(self):
        """A step to the right of it, held at the platform's edge: the pictures of the trip that failed."""
        for name in ("cannon_circle", "cannon_circle_bees"):
            with self.subTest(name):
                right, ahead = circle_in(picture(name))
                self.assertTrue(-6 < right < -2 and abs(ahead) < 2.5, (right, ahead))

    def test_only_its_edge_beside_the_quests(self):
        right, _ahead = circle_in(picture("cannon_circle_edge"))
        self.assertLess(right, -3)

    def test_nothing_there(self):
        self.assertIsNone(circle_in(picture()))
        self.assertIsNone(circle_in(None))


class BesideTheRamp(unittest.TestCase):
    """2026-12-31, by day against the hives' wall in the ramp's own shade, a few tiles out, and at night."""

    def frame(self, wood, share=1.0):
        buf = bytearray()
        for _y in range(H):
            for x in range(W):
                r, g, b = wood if x < share * 0.4 * W else (120, 190, 230)
                buf += bytes((b, g, r, 255))
        return Frame(W, H, bytes(buf))

    def test_its_wood_on_the_left(self):
        for wood in ((44, 35, 20), (85, 69, 46), (90, 68, 44), (104, 82, 57)):
            self.assertTrue(beside_ramp(self.frame(wood)), wood)
            self.assertFalse(beside_ramp(self.frame(wood, 0.6)), wood)

    def test_not_the_ground_nor_the_dark(self):
        for other in ((120, 190, 230), (15, 15, 25), (60, 60, 60), (230, 180, 40), (70, 55, 2), (90, 20, 20)):
            self.assertFalse(beside_ramp(self.frame(other)), other)
        self.assertFalse(beside_ramp(None))


class WalkedTo(unittest.TestCase):
    def ground(self, scale=1.0, noise=0.0, hold=None, **world):
        ground, chance = RampAndCannon(**world), random.Random(3)

        def seen():
            if ground.x > -0.4:
                return None  # from the ground or the ramp's foot the platform hides it
            y = ground.AGAINST - 0.5 if ground.against else 0
            return tuple(scale * v + chance.uniform(-noise, noise) for v in (-7 - ground.x, y - ground.y))
        ground.runner.circle, ground.runner.beside_ramp = seen, lambda: 0.4 < ground.x < 1
        return ground

    def test_from_anywhere_up_there_however_wrong_the_scale(self):
        for x in (-3, -7, -11, -14, -20):
            for y in (-5, -2, 0, 3):
                for scale in (0.6, 1.0, 1.7):
                    with self.subTest(x=x, y=y, scale=scale):
                        ground = self.ground(scale, noise=0.4)
                        ground.x, ground.y = x, y
                        ground.runner.run("cannon_see")
                        self.assertTrue(ground.sees("cannon_prompt"))
                        self.assertEqual(ground.runner.log.count("route cannon_jump"), 0)
                        self.assertLess(ground.clock.now(), 12)

    def test_held_at_the_edge_it_jumps(self):
        """2026-12-30: a step beside the circle, and home again from there, twice in one trip."""
        for against in (False, True):
            ground = self.ground(boxed=True, against=against)
            ground.runner.run("natro_ramp")
            ground.runner.run("natro_cannon")
            self.assertTrue(ground.sees("cannon_prompt"))
            self.assertEqual(ground.runner.log.count("route leave_cannon"), 0)
            self.assertTrue(any("with a jump" in str(line) for line in ground.runner.log))
            self.assertLess(ground.clock.now(), 20)

    def test_fallen_back_beside_the_ramp_it_jumps_again(self):
        """2026-12-31: from down there no circle shows, and it went home first, 45 s in all."""
        for short in (1, 2):
            ground = self.ground(short=short)
            ground.runner.run("hive_to_cannon")
            self.assertTrue(ground.sees("cannon_prompt"))
            self.assertIn("route cannon_again", ground.runner.log)
            if short == 1:
                self.assertNotIn("route leave_cannon", ground.runner.log)
                self.assertLess(ground.clock.now(), 16)

    def test_hidden_until_it_steps_back(self):
        """2026-12-30: beside the cannon the circle is out of the picture, and every way of the search led nowhere."""
        ground = self.ground()
        shown, ground.x, ground.y = ground.runner.circle, -3, 5
        ground.runner.circle = lambda: shown() if ground.y < 3 else None
        ground.runner.run("cannon_see")
        self.assertTrue(ground.sees("cannon_prompt"))
        self.assertIn("no circle to be seen; a little back", ground.runner.log)
        self.assertNotIn("route cannon_back", ground.runner.log)

    def test_one_picture_without_it_is_no_reason_to_search(self):
        ground = self.ground()
        shown, looks = ground.runner.circle, []
        ground.runner.circle = lambda: looks.append(1) or (shown() if len(looks) % 3 == 0 else None)
        ground.x, ground.y = -14, 0
        ground.runner.run("cannon_see")
        self.assertTrue(ground.sees("cannon_prompt"))
        self.assertNotIn("no circle to be seen; a little back", ground.runner.log)

    def test_a_prompt_only_passed_by_doesnt_count(self):
        ground = self.ground()
        ground.x, ground.y = -3, 0
        real = ground.sees
        ground.sees = lambda name: ground.clock.now() < 0.2 or real(name)  # up for a moment, while it slides past
        ground.runner.run("cannon_see")
        self.assertTrue(real("cannon_prompt"))

    def test_behind_it_first_back(self):
        """Straight there it ran into the cannon's sign (2026-12-30)."""
        ground = self.ground()
        ground.x, ground.y = -17, 2.5
        ground.runner.run("cannon_see")
        self.assertIn("2.5 ahead: s", next(line for line in ground.runner.log if "the circle is" in line))
        self.assertTrue(ground.sees("cannon_prompt"))

    def test_it_doesnt_show(self):
        ground = self.ground()
        ground.runner.circle = lambda: None
        ground.x, ground.y = -11, 0
        ground.runner.run("cannon_see")
        self.assertIn("route cannon_back", ground.runner.log)
        self.assertTrue(ground.sees("cannon_prompt"))

    def test_somebody_else_on_it(self):
        """It waits there for that player to go, not for ever, and never presses E."""
        for goes, fails in ((3, False), (999, True)):
            ground = self.ground()
            real = ground.sees
            ground.sees = lambda name: real(name) and ground.clock.now() > goes
            ground.runner.detect = Prompts(ground, real)
            ground.x, ground.y = -3, 0
            if fails:
                with self.assertRaises(RouteFailed):
                    ground.runner.run("cannon_see")
                self.assertLess(ground.clock.now(), 70)
            else:
                ground.runner.run("cannon_see")
                self.assertTrue(ground.sees("cannon_prompt"))

    def test_the_radius_is_one_of_a_circle_to_stand_on(self):
        self.assertTrue(1 < RADIUS < 6)
        self.assertFalse(math.isnan(RADIUS))


if __name__ == "__main__":
    unittest.main()
