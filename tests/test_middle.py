"""Finding a field's middle in the picture: drawn grounds, seen the way the game's camera sees them, and whole starts of
a gather with a pretend character that ends up somewhere else than the macro thinks."""

import functools
import math
import types
import unittest
import unittest.mock

from bss.core.contracts import Frame
from bss.macro import settings as st
from bss.macro.camera import view
from bss.macro.middle import FieldSight, Found, Ground, find, flower_size, walk_to_middle
from tests import test_leash

W, H = 960, 504
HORIZON, GROUND, SCALE, CAMERA = view()
COLOURS = {"red": (200, 40, 40), "blue": (60, 80, 230), "white": (220, 235, 215)}  # r, g, b
GRASS, FLOOR, GREEN = (110, 170, 60), (110, 110, 112), (40, 140, 60)
PUMPKIN, CACTUS = st.field_flowers("Pumpkin"), st.field_flowers("Cactus")


def flower(i, j, mix):
    share = (i * 7919 + j * 104729 + i * j * 31) % 97 / 97
    return COLOURS["red" if share < mix[0] else "blue" if share < mix[0] + mix[1] else "white"]


@functools.lru_cache(maxsize=None)
def picture(fields, turns=0, size=1.0):
    """What the game shows of fields ((middle, flowers wide and long, mix, round), ...), all from the character's place
    on the arrival view, with the camera turned. size: a camera pushed in shows the flowers that much bigger."""
    data = bytearray(4 * W * H)
    a = math.radians(45 * turns)
    cos, sin = math.cos(a), math.sin(a)
    for py in range(H):
        far = GROUND * H / (py - HORIZON * H) if py > HORIZON * H else 99
        for px in range(W):
            colour = FLOOR
            if far < 60:
                sx, sy = (px - W / 2) * far / (SCALE * H) / size, (far - CAMERA) / size
                x, y = sx * cos + sy * sin, sy * cos - sx * sin
                for (mx, my), (wide, long), mix, round_ in fields:
                    fx, fy = x - mx + wide / 2, y - my + long / 2
                    if not (0 <= fx < wide and 0 <= fy < long):
                        continue
                    if round_ and math.hypot((x - mx) / wide, (y - my) / long) > 0.5:
                        continue
                    i, j = int(fx), int(fy)
                    colour = flower(i, j, mix) if math.hypot(fx - i - 0.5, fy - j - 0.5) < 0.33 else GREEN
            n = 4 * (py * W + px)
            data[n:n + 4] = bytes((colour[2], colour[1], colour[0], 255))
    return Frame(W, H, data)


def laid(field, at):
    return at, field["size"], field["mix"], field["round_"]


def seen(fields, look_for, turns=(0,), size=1.0):
    ground = Ground()
    for t in turns:
        ground.look(picture(fields, t, size), t, size)
    return find(ground, **look_for)


class InThePicture(unittest.TestCase):
    def near(self, found, middle, tiles=1.0):
        self.assertTrue(found.sure, found)
        self.assertLessEqual(math.dist(found.middle, middle), tiles, found)

    def test_a_field_seen_whole(self):
        self.near(seen((laid(PUMPKIN, (0.5, 9.5)),), PUMPKIN), (0.5, 9.5))

    def test_a_round_one(self):
        stump = st.field_flowers("Stump")
        self.near(seen((laid(stump, (1.5, 2.0)),), stump), (1.5, 2.0))

    def test_two_edges_are_enough(self):
        self.near(seen((laid(PUMPKIN, (10.5, -4.5)),), PUMPKIN), (10.5, -4.5))

    def test_the_field_next_door_is_told_by_its_flowers(self):
        # as in the game's picture of 2026-12-23: in Cactus, with Pumpkin right in front
        both = (laid(CACTUS, (0.5, -8.0)), laid(PUMPKIN, (0.5, 11.5)))
        self.near(seen(both, PUMPKIN, (0, 4)), (0.5, 11.5))
        self.near(seen(both, CACTUS, (0, 4)), (0.5, -8.0))

    def test_only_the_other_field(self):
        found = seen((laid(CACTUS, (0.5, 5.0)),), PUMPKIN)
        self.assertFalse(found.sure)
        self.assertEqual(found.step, (0.0, 0.0))

    def test_no_edge_in_sight_is_not_a_middle(self):
        big = ((0.5, 0.0), (80, 80), PUMPKIN["mix"], False)
        found = seen((big,), PUMPKIN)
        self.assertFalse(found.sure)
        self.assertEqual(found.step, (0.0, 0.0))

    def test_one_edge_tells_the_way_there_only(self):
        found = seen((laid(PUMPKIN, (0.5, -5.5)),), PUMPKIN)
        self.assertFalse(found.sure)
        self.assertEqual(found.step[0], 0.0)
        self.assertAlmostEqual(found.step[1], -5.5, delta=1)

    def test_no_field_at_all(self):
        self.assertIsNone(seen((), PUMPKIN))

    def test_a_camera_pushed_in(self):
        frame = picture((laid(CACTUS, (0.5, -2.0)),), 0, 1.6)
        self.assertAlmostEqual(flower_size(frame), 1.6, delta=0.05)
        self.assertEqual(flower_size(picture((laid(PUMPKIN, (0.5, 9.5)),))), 1.0)

    def test_the_other_ways_only_when_needed_and_back_again(self):
        fields = (laid(PUMPKIN, (0.5, -5.5)),)
        camera = types.SimpleNamespace(at=0, turns=0)

        def turn(presses):
            camera.at, camera.turns = camera.at + presses, camera.turns + 1
        sight = FieldSight(lambda: picture(fields, camera.at % 8))
        self.near(sight.look(PUMPKIN, turn), (0.5, -5.5))
        self.assertGreater(camera.turns, 0)
        self.assertEqual(camera.at % 8, 0)
        fields, camera.turns = (laid(PUMPKIN, (0.5, 9.5)),), 0
        self.near(sight.look(PUMPKIN, turn), (0.5, 9.5))
        self.assertEqual((camera.turns, camera.at % 8), (2, 0))  # somewhere to walk to: looked at from behind as well

    def test_what_shows_from_one_side_only_is_not_walked_to(self):
        """2026-12-23: bubbles in Blue Flower and a tree in Pine Tree looked like edges, up to 25 tiles off."""
        at = [0]
        sight = FieldSight(lambda: picture((laid(PUMPKIN, (0.5, 9.5) if at[0] % 8 == 0 else (0.5, -1.5)),), at[0] % 8))
        found = sight.look(PUMPKIN, lambda presses: at.__setitem__(0, at[0] + presses))
        self.assertTrue(found is None or found.step == (0.0, 0.0) or abs(found.step[1] + 1.5) <= 2, found)

    def test_flowers_of_unknown_size_tell_nothing(self):
        with unittest.mock.patch("bss.macro.middle.flower_size", return_value=None):
            sight = FieldSight(lambda: picture((laid(PUMPKIN, (0.5, 9.5)),)))
            self.assertIsNone(sight.look(PUMPKIN, lambda presses: None))

    def test_every_field_has_its_flowers_and_they_fit_its_size(self):
        for field in st.load_fields():
            f, half = st.field_flowers(field), st.field_half(field)
            self.assertAlmostEqual(sum(f["mix"]), 1, delta=0.02, msg=field)
            if field not in ("Clover", "Stump"):  # Clover: a guess; Stump: a square that lies inside
                for flowers, play, h in zip(f["size"], f["play"], half):
                    self.assertLessEqual(abs(flowers - 2 * h), play + 4, field)


def place(x, y, why="", sides=("left", "far"), size=(33, 17)):
    return Found((x, y), sides, 0.8, None, why, size)


class AfterAllFourSides(unittest.TestCase):
    """What the four looks gave in the game on 2026-12-23, beside what the picture from above showed."""

    def found(self, middle, sides, full, why, size):
        return Found(middle, sides, full, (0.2, 0.2, 0.6), why, size).after_all_sides()

    def test_a_small_doubt_is_let_go(self):
        for f in (self.found((-0.5, 2.5), ("right", "far"), 0.74, "flowers go on past the left edge", (31, 31)),
                  self.found((0.5, -2.0), ("right", "far"), 0.94, "flowers go on past the near edge", (33, 20)),
                  self.found((-2.0, -6.0), ("left", "near", "right", "far"), 0.92, "flowers show past the far edge", (28, 22)),
                  self.found((-4.0, 0.0), ("left", "far"), 0.93, "flowers go on past the right edge", (18, 38))):
            self.assertTrue(f.sure and f.likely, f)
            self.assertEqual(f.step, f.middle)

    def test_a_big_one_is_not(self):
        for f in (self.found((-1.5, 3.5), ("right",), 0.66, "nothing grows at the far edge", (23, 31)),  # Pine Tree, 4 off
                  self.found((4.5, 4.5), ("left",), 0.7, "flowers go on past the far edge", (31, 33)),
                  self.found((0.5, 14.0), ("left", "near"), 0.9, "flowers go on past the far edge", (33, 17)),
                  self.found((0.5, 2.0), ("left", "near"), 0.9, "other flowers", (33, 17)),
                  self.found((0.5, 2.0), ("left", "near"), 0.9, "seen from one side only", (33, 17))):
            self.assertFalse(f.sure or f.likely, f)

class WalkingThere(unittest.TestCase):
    def walk(self, start, look):
        self.at, self.steps = list(start), []

        def step(x, y):
            self.at = [self.at[0] + x, self.at[1] + y]
            self.steps.append((x, y))
        return walk_to_middle(lambda: look(-self.at[0], -self.at[1]), step)

    def test_it_looks_again_after_walking(self):
        off, looks, why = self.walk((3, -16), place)
        self.assertEqual((off, looks, why, self.at), ((-3, 16), 2, "", [0, 0]))

    def test_a_first_look_that_was_wrong(self):
        looks = iter((lambda x, y: place(x + 9, y), place, place))
        _off, n, why = self.walk((3, -16), lambda x, y: next(looks)(x, y))
        self.assertEqual((n, why, self.at), (3, "", [0, 0]))

    def test_not_sure_puts_it_back_where_it_was(self):
        looks = iter((place(0, 7, "too few edges seen", ("far",)), place(5, 5, "a gap across it")))
        _off, n, why = self.walk((3, -16), lambda x, y: next(looks))
        self.assertEqual((n, why, self.at), (2, "a gap across it", [3, -16]))
        self.assertEqual(self.steps, [(0.0, 7), (0.0, -7)])
        self.assertEqual(self.walk((1, 1), lambda x, y: None)[1:], (1, "no flowers seen"))

    def test_a_hidden_edge_in_the_middle_does_not_send_it_back(self):
        """2026-12-23, Bamboo: walked 4 tiles to the middle, saw it under its feet but one edge less, and went back."""
        looks = iter((place(1, -4), place(0, 0, "too few edges seen", ("left", "right"))))
        off, n, why = self.walk((-1, 4), lambda x, y: next(looks))
        self.assertEqual((off, n, why, self.at), ((1, -4), 2, "", [0, 0]))
        looks = iter((place(1, -4), place(0, -1, "flowers go on past the far edge", ("right",))))
        self.assertEqual(self.walk((-1, 4), lambda x, y: next(looks))[1:], (2, ""))
        looks = iter((place(1, -4), place(0, -1, "other flowers", ("right",))))
        self.assertEqual((self.walk((-1, 4), lambda x, y: next(looks))[1:], self.at), ((2, "other flowers"), [-1, 4]))
        # but not without a sure look before it
        self.assertEqual(self.walk((0, 0), lambda x, y: place(0, 0, "too few edges seen", ("left",)))[1:],
                         (1, "too few edges seen"))

    def test_it_gives_up_after_a_few_tries(self):
        _off, n, why = self.walk((0, 0), lambda x, y: place(6, 0))
        self.assertEqual((n, why, self.at), (4, "not there after 4 looks", [0, 0]))

    def test_from_beside_the_field_it_walks_in_first(self):
        self.assertEqual(place(0, 14, "flowers go on past the far edge", ("left", "near")).step, (0, 14))
        self.assertEqual(place(0, 4, "flowers go on past the far edge", ("left", "near")).step, (0.0, 0.0))
        self.assertEqual(place(0, 14, "other flowers", ("left", "near")).step, (0.0, 0.0))
        self.assertEqual(place(0, 14, "a gap across it", ("left", "far")).step, (0.0, 0.0))

    def test_not_sure_any_more_inside_it_does_not_go_back_beside_the_field(self):
        looks = iter((place(-1, 16, "a gap across it", ("near",)), place(5, 5, "a gap across it")))
        off, n, why = self.walk((0, -16), lambda x, y: next(looks))
        self.assertEqual((off, n, why, self.at), ((-1, 16), 2, "a gap across it", [-1, 0]))


class AWholeStart(unittest.TestCase):
    """The way in ends far from where the macro thinks (start)."""

    def gather(self, field, start, look=None, s=None, **kw):
        s = s or test_leash.Gathering.settings(self, field)

        def prepare(world, ctx):
            self.looks = 0
            task = world.task
            arrival = 0 if task.ahk else st.natro_field(field)[0]  # the world is laid out on the view the task runs in

            def see(flowers, turn, turned=0):
                self.looks += 1
                world.advance()
                x, y = -world.x, -world.y
                a = math.radians(45 * arrival)
                x, y = x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)
                self.assertEqual(turned % 8, -arrival % 8)
                return look(x, y) if look else place(x, y, size=flowers["size"])
            ctx.field_sight = types.SimpleNamespace(look=see)
            self.leaving = task.to_leaving_spot

            def leaving(ctx):
                self.leaving(ctx)
                world.advance()
                self.left_from = world.x, world.y
            task.to_leaving_spot = leaving
        return test_leash.gather(s, field, 3, start=start, prepare=prepare, **kw)

    def test_the_sprinkler_goes_in_the_middle_with_one_press(self):
        for field, start in (("Pumpkin", (3.0, -16.0)), ("Strawberry", (-7.0, 9.0)), ("Rose", (8.0, 12.0))):
            with self.subTest(field):
                w = self.gather(field, start, seen=0.6, home=True)
                self.assertIsNone(w.failed)
                self.assertEqual(w.presses, 1)
                self.assertLess(math.hypot(*w.sprinkler), 2)
                said = [i for e, i in w.events if e == "middle"]
                self.assertEqual(len(said), 1)
                self.assertGreaterEqual(said[0]["looks"], 2)

    def test_the_way_home_starts_where_the_path_should_have_ended(self):
        w = self.gather("Pumpkin", (3.0, -16.0), seen=0.6, home=True)
        x, y = w.task.field_middle
        self.assertLess(math.dist(self.left_from, (-x, -y)), 3)

    def test_with_a_setup_of_its_own(self):
        for field, turns in (("Strawberry", 2), ("Rose", 1)):
            for centre in (True, False):
                with self.subTest(field, centre=centre):
                    s = test_leash.Gathering.settings(self, field, test_leash.CORNER, turns=turns,
                                                      sprinkler="Lower Left", distance=5)
                    s["sprinkler_middle"] = centre
                    w = self.gather(field, (6.0, -14.0), s=s, seen=0.6, home=True)
                    spot = [a - b for a, b in zip(w.task.spot, w.task.field_middle)]
                    self.assertIsNone(w.failed)
                    self.assertEqual(w.presses, 1)
                    self.assertLess(math.dist(w.sprinkler, spot), 2)
                    self.assertEqual(centre, math.hypot(*spot) < 0.1)
                    own = [a - b for a, b in zip(st.sprinkler_walk(field, w.task.setup), w.task.field_middle)]
                    own = [max(-h, min(h, v)) for v, h in zip(own, w.half)]
                    self.assertLess(math.dist(self.left_from, own), 3)

    def test_from_the_field_in_front(self):
        def look(x, y):  # sure of nothing but which side the field is on, then of nothing at all
            return place(x, y, "a gap across it", ("near",) if y > 10 else ())
        w = self.gather("Pumpkin", (3.0, -14.0), look)  # counted steps would end 14 short: outside it
        self.assertEqual(w.presses, 1)
        self.assertLess(math.hypot(*w.sprinkler), 2)
        self.assertNotIn("middle", [e for e, _i in w.events])
        self.assertTrue(any("into it from beside it" in i["message"] for e, i in w.events if e == "warn"))

    def test_not_sure_counts_the_steps_and_says_so(self):
        w = self.gather("Pumpkin", (0.0, 0.0), lambda x, y: place(x, y, "too few flowers seen"))
        self.assertEqual((w.presses, self.looks), (1, 1))
        self.assertLess(math.hypot(*w.sprinkler), 2)  # the path ended where it should
        self.assertNotIn("middle", [e for e, _i in w.events])
        warned = [i["message"] for e, i in w.events if e == "warn"]
        self.assertTrue(any("wasn't found in the picture (too few flowers seen)" in m for m in warned), warned)


if __name__ == "__main__":
    unittest.main()
