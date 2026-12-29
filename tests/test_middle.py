"""Finding a field's middle: real looks round in Clover and Pine Tree (December 2026, only the six kinds of colour are
kept of them), what is made of a look, and whole starts of a gather with a pretend character that ends up somewhere else
than the macro thinks."""

import functools
import math
import types
import unittest
from pathlib import Path

from bss.core.contracts import Frame
from bss.core.png import load_png
from bss.macro import settings as st
from bss.macro.middle import CLOSE, FieldSight, Found, _by_ends, _judge, _moved, beside, walk_to_middle
from bss.macro.outline import AWAY, PLACES, field_map
from tests import test_leash

PICTURES = Path(__file__).parent / "pictures"
CLOVER, PINE_TREE = (7.4, 9.2), (5.1, 7.3)  # where the middles were, by the flowers counted in the full pictures


@functools.lru_cache(None)
def shot(field, way):
    return load_png(PICTURES / f"{field}_{way}.png")


class LookingRound(unittest.TestCase):
    def look(self, field, pictures, turned=0, **kw):
        """pictures(way): what the camera shows, `way` presses to the right of the arrival view."""
        at, self.turns = [turned], []

        def turn(presses):
            self.turns.append(presses)
            at[0] += presses
        found = FieldSight(lambda: pictures(at[0] % 8)).look(field, turn, turned, **kw)
        self.assertEqual(at[0], turned)  # looking where it looked before
        return found

    def near(self, found, middle):
        self.assertTrue(found.sure, found)
        self.assertLess(math.dist(found.middle, middle), 1, found)

    def clover(self, way):
        return shot("clover", way)

    def pine_tree(self, way):
        return shot("pine_tree", way)

    def test_two_ways_are_enough(self):
        self.near(self.look("Pine Tree", self.pine_tree), PINE_TREE)  # with a tree behind the camera in one of them
        self.assertEqual(self.turns, [4, -4])

    def test_the_others_when_these_show_too_little(self):
        # one way a planter and a leaf hide the field, and the other way nothing shows at all
        self.near(self.look("Clover", lambda way: self.clover(way) if way != 4 else None), CLOVER)
        self.assertEqual(self.turns, [4, -2, 4, -6])

    def test_with_the_camera_turned(self):
        for turned in (2, 4, -2):
            self.near(self.look("Clover", self.clover, turned), CLOVER)

    def test_one_picture_after_walking_there(self):
        """It is enough, and puts right what the walk there was off."""
        for off in ((0, 0), (1.2, 0), (0, -1.2), (-0.9, 0.9)):
            counted = PINE_TREE[0] + off[0], PINE_TREE[1] + off[1]
            found = self.look("Pine Tree", self.pine_tree, counted=counted, again=True)
            self.assertEqual((found.sure, self.turns), (True, []))
            self.assertLess(math.dist(found.middle, PINE_TREE), 1)

    def test_all_of_them_when_that_is_somewhere_else(self):
        self.near(self.look("Pine Tree", self.pine_tree, counted=(0.0, 0.0), again=True), PINE_TREE)
        self.assertEqual(self.turns, [4, -4])

    def test_a_lane_by_its_two_ends(self):
        """Bamboo and Blue Flower as recorded on 2026-12-27, arriving in one and gathering in the other: along them one
        place looks like the next, so it goes by how far off they end."""
        for field, name, middle in ("Bamboo", "bamboo", (2.1, -6.6)), ("Blue Flower", "blue_flower", (0.0, -1.3)):
            for off in 0, 5, -12:  # wherever the steps have it
                found = self.look(field, functools.partial(shot, name), counted=(middle[0], middle[1] + off))
                self.near(found, middle)
                self.assertEqual(self.turns, [4, -4])

    def test_one_end_alone_counts_only_where_the_steps_have_it(self):
        at = PLACES.index((0, 3)), PLACES.index((0, -9))
        for ends, expected, less in (({0: 18.5}, 2, True), ({0: 18.5}, -9, False), ({0: 18.5, 4: 24.5}, -9, True),
                                     ({0: 18.5, 4: 8.0}, 14, False), ({0: None}, 3, False)):
            points = _by_ends([0] * len(PLACES), ends, 43, expected)
            self.assertEqual(points[at[0]], 0)
            self.assertEqual(points[at[1]] < -100, less, (ends, expected))

    def test_what_one_look_does_not_tell_two_do(self):
        def only(shown):
            return lambda way: self.clover(way) if way == shown else None
        first, second = (self.look("Clover", only(way)) for way in (0, 2))
        self.assertEqual((first.sure, second.sure), (False, False))
        self.near(self.look("Clover", only(2), before=first.points), CLOVER)

    def test_refused_it_stands_beside_the_field(self):
        """Whatever the pictures look like."""
        x, y = self.look("Clover", self.clover, before=beside("Clover")).middle
        wide, long = field_map("Clover").size
        self.assertTrue(abs(x) > wide / 2 - 2 or abs(y) > long / 2 - 2, (x, y))

    def test_another_field(self):
        for field, pictures in (("Pine Tree", self.clover), ("Pumpkin", self.clover), ("Rose", self.pine_tree)):
            found = self.look(field, lambda way: pictures(way if pictures == self.clover else way // 4 * 4))
            self.assertFalse(found and found.sure, (field, found))

    def test_nothing_to_see(self):
        for frame in (None, Frame(960, 504, bytes(4 * 960 * 504))):
            self.assertIsNone(self.look("Clover", lambda way: frame))
            self.assertIsNone(self.look("Clover", lambda way: frame, again=True))


class Deciding(unittest.TestCase):
    CLOVER = [(0, [(2, 3, [round(400 * share) for share in field_map("Clover").mix])])]  # the field's own flowers

    def judge(self, *peaks, seen=CLOVER, expected=(0, 0)):
        """peaks: ((x, y), points). Each tile away from one costs 30 points."""
        points = [max(p - 30 * math.dist(at, place) for at, p in peaks) for place in PLACES]
        return _judge(points, seen, field_map("Clover"), expected)

    def test_one_place(self):
        found = self.judge(((4, -7), 300))
        self.assertTrue(found.sure)
        self.assertLess(math.dist(found.middle, (-4, 7)), 0.1)
        self.assertTrue(self.judge(((4, -7), 300), ((-9, 0), 299 - CLOSE)).sure)

    def test_between_two_tiles(self):
        found = self.judge(((4, -7), 300), ((5, -7), 300))
        self.assertTrue(found.sure)
        self.assertLess(math.dist(found.middle, (-4.5, 7)), 0.1)

    def test_two_places_it_takes_the_one_the_steps_are_for(self):
        for expected, middle in (((3, -5), (-4, 7)), ((-6, 1), (9, 0))):
            found = self.judge(((4, -7), 300), ((-9, 0), 290), expected=expected)
            self.assertEqual(found.why, "more than one place fits")
            self.assertLess(math.dist(found.middle, middle), 1)

    def test_other_flowers(self):
        self.assertEqual(self.judge(((4, -7), 300), seen=[(0, [(2, 3, (300, 50, 50))])]).why, "other flowers")
        self.assertTrue(self.judge(((4, -7), 300), seen=[(0, [(2, 3, (60, 10, 10))])]).sure)  # too few to tell
        # those beside the field don't count: from (4, -7) a spot 22 tiles to the right of the camera is in it one way
        for way, why in ((0, ""), (2, ""), (4, ""), (6, "other flowers")):
            seen = self.CLOVER + [(way, [(22, 3, (900, 50, 50))])]
            self.assertEqual(self.judge(((4, -7), 300), seen=seen).why, why, way)

    def test_the_best_place_may_be_further_off_still(self):
        self.assertEqual(self.judge(((AWAY, 0), 300)).why, "too far off")


class WalkingThere(unittest.TestCase):
    def walk(self, start, *looks, counted=None):
        """start: where it begins, from the middle. looks: what each gives, made of where the middle is from there."""
        at, looks, self.asked, self.steps, self.known = list(start), iter(looks), [], [], []

        def look(counted, again, before):
            self.asked.append((counted, again))
            self.known.append(before)
            return next(looks)(-at[0], -at[1])

        def step(x, y):
            at[0], at[1] = at[0] + x, at[1] + y
            self.steps.append((x, y))
        told = walk_to_middle(look, step, counted or (-start[0], -start[1]))
        self.at = tuple(at)
        return told

    @staticmethod
    def right(x, y):
        return Found((x, y))

    @staticmethod
    def doubt(x, y):
        return Found((x, y), "more than one place fits")

    @staticmethod
    def nothing(x, y):
        return None

    def test_it_looks_again_after_walking(self):
        self.assertEqual(self.walk((3, -16), self.right, self.right, counted=(0, 5)), ((-3, 16), 2, ""))
        self.assertEqual((self.at, self.asked), ((0, 0), [((0, 5), False), ((0.0, 0.0), True)]))

    def test_not_after_a_small_step(self):
        self.assertEqual(self.walk((1.2, -0.9), self.right), ((-1.2, 0.9), 1, ""))
        self.assertEqual(self.walk((0.2, 0.3), self.right), ((0, 0), 1, ""))
        self.assertEqual(self.steps, [])

    def test_a_first_look_that_was_wrong(self):
        self.assertEqual(self.walk((3, -16), lambda x, y: Found((x + 9, y)), self.right, self.right)[1:], (3, ""))
        self.assertEqual(self.at, (0, 0))

    def test_not_sure_it_goes_to_the_likeliest_place_and_looks_from_there(self):
        self.assertEqual(self.walk((3, -16), self.doubt, self.right)[1:], (2, ""))
        self.assertEqual(self.asked[1], ((0.0, 0.0), False))
        self.assertEqual(self.walk((3, -16), self.doubt, self.doubt), ((-3, 16), 2, "more than one place fits"))
        self.assertEqual(self.at, (0, 0))

    def test_what_it_knows_moves_along(self):
        points = [-10 * math.dist(place, (3, -16)) for place in PLACES]
        for second in (self.doubt, self.nothing):  # the likeliest place is kept, seen or not
            self.walk((3, -16), lambda x, y: Found((-3, 10), "more than one place fits", points), second, self.right,
                      counted=(0, 6))
            first, then, *last = self.known
            self.assertIsNone(first)
            self.assertEqual(PLACES[then.index(max(then))], (0, -6))
            if last:
                self.assertEqual(PLACES[last[0].index(max(last[0]))], (0, 0))

    def test_moved_off_the_edge(self):
        points = _moved([0] * len(PLACES), 20.0, 0.0)
        self.assertEqual(len(points), len(PLACES))
        points = _moved([100 * (place == (-20, 3)) for place in PLACES], 20.6, 0.0)
        self.assertEqual(PLACES[points.index(max(points))], (1, 3))

    def test_nothing_seen_it_goes_by_the_steps(self):
        self.assertEqual(self.walk((3, -16), self.nothing, self.right, self.right, counted=(-3, 10))[1:], (3, ""))
        self.assertEqual(self.steps, [(-3, 10), (0, 6)])
        self.assertEqual(self.walk((0, 0), self.nothing), ((0, 0), 1, "no field seen"))

    def test_nothing_seen_after_a_sure_look(self):
        """Then something is in the way: it walked there and is there."""
        self.assertEqual(self.walk((3, -16), self.right, self.nothing), ((-3, 16), 2, ""))

    def test_it_never_walks_back(self):
        """2026-12-23, Bamboo: walked 4 tiles to the middle, saw it under its feet but one edge less, and went back."""
        for second in (self.right, self.doubt, self.nothing):
            self.walk((3, -16), self.right, second)
            self.assertEqual(self.at, (0, 0))

    def test_a_far_guess_to_the_side_is_not_believed(self):
        """2026-12-27 03:00, Pine Tree: it walked (18.3, -8.0) and gathered on the path beside Pumpkin."""
        def wrong(x, y):
            return Found((20, -6), "other flowers")
        off, _looks, why = self.walk((2, 2), wrong, lambda x, y: Found((0, 0), "other flowers"))
        self.assertEqual((self.at, off), ((0, 0), (-2, -2)))
        self.assertIn("back to where the steps end", why)
        self.walk((0, -20), self.doubt, self.doubt, counted=(1, 0))  # ahead is another matter: Blue Flower's way ends short
        self.assertEqual(self.at, (0, 0))
        self.walk((20, 0), self.right, self.right, counted=(0, 0))  # and so is a place it is sure of
        self.assertEqual(self.at, (0, 0))

    def test_a_far_guess_ahead_is_not_believed_when_the_pictures_contradict_each_other(self):
        """2026-12-27, Blue Flower: it walked 15 tiles on and gathered at the field's end."""
        for apart, at in ((33, (0, 0)), (8, (0, 13))):
            _off, _looks, why = self.walk((0, -2), lambda x, y: Found((0, 15), "more than one place fits", apart=apart),
                                          lambda x, y: Found((0, 0), "more than one place fits"), counted=(0, 2))
            self.assertEqual(self.at, at)
            self.assertEqual("13 tiles ahead, so back to where the steps end" in why, apart == 33)

    def test_nor_when_a_last_look_calls_it_sure(self):
        """2026-12-27, Blue Flower: 13 tiles past the middle, and there it was sure, by what the look before had seen."""
        def look(x, y):
            return Found((0, 15), "more than one place fits", apart=42)
        _off, _looks, why = self.walk((0, -2), look, lambda x, y: Found((0, 0), apart=42), counted=(0, 2))
        self.assertEqual(self.at, (0, 0))
        self.assertIn("back to where the steps end", why)
        self.walk((0, -15), lambda x, y: Found((0, 15), apart=42), self.right, counted=(0, 2))  # sure from the start
        self.assertEqual(self.at, (0, 0))

    def test_it_gives_up_after_a_few_tries(self):
        looks = [lambda x, y: Found((6.0, 0.0))] * 3
        self.assertEqual(self.walk((0, 0), *looks), ((18, 0), 3, "not there after 3 looks"))


class AWholeStart(unittest.TestCase):
    """The way in ends far from where the macro thinks (start)."""

    def gather(self, field, start, look=None, s=None, **kw):
        s = s or test_leash.Gathering.settings(self, field)

        def prepare(world, ctx):
            self.looks, self.known = 0, []
            task = world.task
            arrival = 0 if task.ahk else st.natro_field(field)[0]  # the world is laid out on the view the task runs in

            def see(where, turn, turned=0, counted=None, again=False, before=None):
                self.assertEqual(where, field)
                self.looks += 1
                world.advance()
                x, y = -world.x, -world.y
                a = math.radians(45 * arrival)
                x, y = x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)
                self.assertEqual(turned % 8, -arrival % 8)
                if self.looks == 1:  # what the steps say is wrong by as much as the way in was
                    off = [a - b for a, b in zip(counted, (x, y))]
                    self.assertAlmostEqual(math.hypot(*off), math.hypot(*start))
                if before:  # refused: it is to be beside the field
                    self.known.append(before)
                return look(x, y) if look else Found((x, y))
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

    def test_not_sure_goes_to_the_likeliest_place_and_says_so(self):
        w = self.gather("Pumpkin", (3.0, -14.0), lambda x, y: Found((x, y), "other flowers"))
        self.assertEqual(w.presses, 1)
        self.assertLess(math.hypot(*w.sprinkler), 2)  # by the steps it would have ended 14 short: outside the field
        self.assertNotIn("middle", [e for e, _i in w.events])
        warned = [i["message"] for e, i in w.events if e == "warn"]
        self.assertTrue(any("not sure where the middle of Pumpkin is (other flowers)" in m for m in warned), warned)

    def test_refused_it_looks_again_and_goes_to_the_middle(self):
        """2026-12-24, Pine Tree: three looks that weren't sure led onto the grass beside the field. The sprinkler was
        refused there, and by single steps it came to stand just inside the edge."""
        def look(x, y):
            return Found((x, y) if self.known else (x + 2, y - 20), "more than one place fits")
        for s in (None, test_leash.Gathering.settings(self, "Pine Tree", test_leash.CORNER, turns=4),
                  test_leash.Gathering.settings(self, "Pine Tree", test_leash.CORNER, turns=1)):
            if s:
                s["sprinkler_middle"] = True
            with self.subTest(turns=s and "own"):
                w = self.gather("Pine Tree", (2.0, 1.0), look, s=s, seen=0.6)
                self.assertIsNone(w.failed)
                self.assertEqual(w.presses, 2)  # one refused, one that placed it
                self.assertLess(math.hypot(*w.sprinkler), 2)
                self.assertEqual(self.known[0], beside("Pine Tree"))

    def test_refused_again_it_searches_by_steps(self):
        w = self.gather("Pine Tree", (2.0, 1.0), lambda x, y: Found((x + 2, y - 20), "more than one place fits"))
        self.assertIsNone(w.failed)
        self.assertGreater(w.presses, 2)
        self.assertLess(max(abs(v) - h for v, h in zip(w.sprinkler, w.half)), 0)

    def test_nothing_seen_counts_the_steps_and_says_so(self):
        w = self.gather("Pumpkin", (0.0, 0.0), lambda x, y: None)
        self.assertEqual(w.presses, 1)
        self.assertLess(math.hypot(*w.sprinkler), 2)  # the path ended where it should
        self.assertNotIn("middle", [e for e, _i in w.events])
        warned = [i["message"] for e, i in w.events if e == "warn"]
        self.assertTrue(any("(no field seen)" in m for m in warned), warned)


if __name__ == "__main__":
    unittest.main()
