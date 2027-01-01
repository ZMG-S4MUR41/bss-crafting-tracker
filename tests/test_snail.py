"""The Stump Snail: its health bar in recorded pictures, when it counts as there and as gone, the rims of Impale and Rage,
and whole stays in a pretend Stump field with it."""
import math
import types
import unittest
from unittest import mock

from bss.macro import live, rims, settings as st, snail
from bss.macro.errands import KEEP_RED, REPLACE_GREEN
from bss.macro.snail import FIELD, LEVEL_S, REACH, SAFE, TOKENS, UNSEEN_S, SnailWatch, bar_in
from bss.macro.tasks import AMULET
from tests import test_course, test_crab, test_walking_looks as looks

# Where these parts were in the pictures of 1920x1009
AT = {"snail_cave": (925, 228), "snail_close": (1500, 385), "snail_night": (820, 236), "planter_grown": (935, 308),
      "bloom_full": (300, 490), "rim_impale": (820, 680), "rim_impale_slanted": (796, 688), "rim_rage": (1064, 804),
      "rim_rage_slanted": (1100, 772)}


def screen(*names, moved=(0, 0)):
    with mock.patch.dict(test_crab.AT, AT):
        return test_crab.screen(*names, moved=moved)


class Bar(unittest.TestCase):
    def test_in_the_cave_from_close_by_and_at_night(self):
        self.assertEqual(bar_in(screen("snail_cave")), (939, 246, 58, 8))
        self.assertEqual(bar_in(screen("snail_close")), (1519, 430, 288, 44))
        self.assertEqual(bar_in(screen("snail_night")), (838, 254, 67, 10))

    def test_wherever_it_is(self):
        for moved in ((1, 0), (2, 1), (3, 1), (-300, 301)):
            self.assertIsNotNone(bar_in(screen("snail_cave", moved=moved)), moved)

    def test_with_all_its_health(self):
        full = screen("snail_close")
        self.assertIsNotNone(bar_in(full.with_rect(1722, 430, 85, 44, (31, 231, 68))))

    def test_what_else_has_a_green_bar(self):
        """A grown planter's is all green too, and the Festive one stands in this very field."""
        for name in ("planter_grown", "bloom_full"):
            self.assertIsNone(bar_in(screen(name)), name)
        self.assertIsNone(bar_in(test_crab.screen("puffshroom")))
        self.assertIsNotNone(bar_in(screen("planter_grown", "snail_cave", moved=(0, 200))))


class Rims(unittest.TestCase):
    def test_impale_and_rage_from_the_edge(self):
        for name, kind, x, y in (("rim_impale", "impale", -2.1, -4.9), ("rim_impale_slanted", "impale", -2.2, -4.7),
                                 ("rim_rage", "rage", 2.8, -6.7), ("rim_rage_slanted", "rage", 3.5, -6.2)):
            with self.subTest(name):
                (token,) = rims.find(screen(name))
                self.assertEqual(token.kind, kind)
                self.assertLess(math.dist((token.x, token.y), (x, y)), 0.2)
                self.assertLess(token.sure, 0.9)  # one look isn't enough

    def test_not_other_bars(self):
        plain = screen()
        self.assertEqual(rims.find(plain), [])
        for w, h, colour in ((50, 14, (60, 120, 240)), (50, 14, (255, 205, 40)), (20, 14, (30, 34, 38)),
                             (120, 14, (30, 34, 38)), (50, 50, (30, 34, 38)), (50, 14, (150, 150, 150))):
            with self.subTest(size=(w, h), colour=colour):
                self.assertEqual(rims.find(plain.with_rect(800, 700, w, h, colour)), [])
        self.assertEqual([t.kind for t in rims.find(plain.with_rect(800, 700, 50, 14, (30, 34, 38)))], ["impale"])

    def test_not_under_the_character(self):
        self.assertEqual(rims.find(screen().with_rect(940, 500, 50, 14, (30, 34, 38))), [])


class Watch(unittest.TestCase):
    def setUp(self):
        self.t, self.said, self.above = 0.0, [], False
        self.w = SnailWatch(None, lambda e, **i: self.said.append((e, i)), now=lambda: self.t)
        self.w.begin(lambda: self.above)
        self.snail, self.nothing = screen("snail_cave"), test_crab.screen()

    def looks(self, frame, seconds):
        with mock.patch.object(snail, "bar_in", return_value=frame is self.snail), \
                mock.patch.object(snail, "hurt_in", return_value=False):
            for _ in range(seconds):
                self.t += 1
                self.w.look(frame)

    def test_one_look_alone_is_nothing(self):
        self.looks(self.snail, 1)
        self.looks(self.nothing, 20)
        self.looks(self.snail, 1)
        self.assertFalse(self.w.there)
        self.looks(self.snail, 1)
        self.assertTrue(self.w.there)
        (event, info), = self.said
        self.assertEqual((event, info["here"], info["sign"]), ("snail", True, "its health bar"))

    def test_health_lost_is_a_sign(self):
        for _ in range(2):
            self.t += 1
            self.w.look(test_crab.screen("health_orange"))
        self.assertTrue(self.w.there)

    def test_gone_only_after_a_look_with_the_camera_level(self):
        self.looks(self.snail, 2)
        self.above = True
        self.looks(self.nothing, UNSEEN_S)
        self.assertFalse(self.w.doubtful())
        self.looks(self.nothing, 30)
        self.assertTrue(self.w.there and self.w.doubtful())
        self.above = False
        self.looks(self.nothing, LEVEL_S - 1)
        self.assertTrue(self.w.there)
        self.looks(self.nothing, 1)
        self.assertFalse(self.w.there or self.w.doubtful())
        self.assertEqual([i["here"] for _e, i in self.said], [True, False])

    def test_seen_again_meanwhile(self):
        self.looks(self.snail, 2)
        self.looks(self.nothing, UNSEEN_S - 5)
        self.looks(self.snail, 1)
        self.looks(self.nothing, UNSEEN_S - 5)
        self.assertTrue(self.w.there)

    def test_no_picture_says_nothing(self):
        self.looks(self.snail, 2)
        for _ in range(300):
            self.t += 1
            self.w.look(None)
        self.assertTrue(self.w.there)

    def test_only_during_a_stay(self):
        self.w.end()
        self.looks(self.snail, 5)
        self.assertFalse(self.w.there or self.said)

    def test_a_new_amulet_is_offered(self):
        """Once the buttons showed twice in a row; whoever answers it says so, and then the snail is gone at once."""
        offer = self.nothing.with_rect(800, 600, 150, 40, KEEP_RED).with_rect(980, 600, 150, 40, REPLACE_GREEN)
        self.looks(self.snail, 2)
        for frame, seconds, seen in ((offer, 1, False), (self.nothing, 1, False), (offer, 1, False), (offer, 1, True)):
            self.looks(frame, seconds)
            self.assertIs(self.w.choice, seen)
        self.w.beaten()
        self.assertFalse(self.w.choice or self.w.there)
        self.assertEqual([i["here"] for _e, i in self.said], [True, False])
        self.looks(offer, 2)
        self.w.end()
        self.assertFalse(self.w.choice)
        self.looks(offer, 3)
        self.assertFalse(self.w.choice)

    def test_a_run_has_it(self):
        self.assertLessEqual({"SnailWatch", "wire_watches"}, set(live.run.__wrapped__.__code__.co_names))
        ctx = types.SimpleNamespace(controller=types.SimpleNamespace())
        live.wire_watches(ctx, None, None, None, snails=self.w)
        self.assertIs(ctx.snails, self.w)


class Snails:
    """A watch that knows when the snail is there: from..to, in seconds. offer_at: then it is beaten."""
    offer_at = None

    def __init__(self, now, *times):
        self.now, self.times, self.begun, self.answered = now, times, 0, False

    @property
    def choice(self):
        return self.offer_at is not None and self.now() >= self.offer_at and not self.answered

    def beaten(self):
        self.answered, self.times = True, ()

    def begin(self, above):
        self.begun += 1

    def end(self):
        pass

    def doubtful(self):
        return False

    @property
    def there(self):
        return any(a <= self.now() < b for a, b in self.times)


class Swarm(test_course.Meadow):
    """It lies on its back what the bees drop that attack it, and all else."""
    KINDS, gap = ("honey", "blue", "blue", "white", "impale", "rage", "blueberry"), 1.0
    far = None

    def advance(self):
        super().advance()
        if self.sprinkler:
            self.far = self.far or []
            self.far.append((self.clock.now(), max(abs(self.x), abs(self.y))))


class Stay(unittest.TestCase):
    WIDE = test_course.Stay.WIDE

    def stay(self, *times, pattern=None, text=None, minutes=5, seed=0, above=True, field=FIELD, tokens=None, **setup):
        settings = test_course.Stay.settings(self, field, text, **setup)
        if pattern:
            settings["fields"][field] = {"pattern": pattern, **setup}

        def ready(world, ctx):
            world.sight, world.ctx = ctx.sprinkler, ctx
            world.sight.overhead = False
            world.task.overhead, world.task.tokens = above, {"hive": "blue", "wish": None, **(tokens or {})}
            ctx.snails = world.snails = Snails(world.clock.now, *times)
        with mock.patch.object(looks, "Filmed", Swarm):
            w = looks.filmed(settings, field, minutes, None, prepare=ready, seed=seed)
        self.assertIsNone(w.failed)
        return w

    def furthest(self, w, start, end):
        return max(d for t, d in w.far if start <= t < end)

    def share(self, w, kinds):
        return sum(t[0] in kinds for t in w.got) / max(1, sum(t[0] in kinds for t in w.came))

    def test_never_far_from_the_middle(self):
        """A pattern as wide as the field, and built-in ones. Its nearest part was 7.6 tiles away."""
        for how in ({"text": self.WIDE}, {"pattern": "snake"}, {"pattern": "corner_x_snake", "size": "L"},
                    {"pattern": "stationary"}):
            for above in (True, False):
                with self.subTest(**how, above=above):
                    w = self.stay((0, 1e9), above=above, minutes=4, **how)
                    self.assertLess(self.furthest(w, 0, 1e9), REACH + 0.5)
                    if above or how.get("pattern") != "stationary":  # from level it sees no tokens to go to
                        self.assertGreater(w.tiles, 100)

    def test_the_fields_own_pattern_without_it(self):
        for how in ({"text": self.WIDE}, {"pattern": "snake", "size": "L"}):
            with self.subTest(**how):
                never, other = self.stay(**how), self.stay((1e9, 2e9), **how)
                self.assertEqual([t[:2] for t in never.far[::50]], [t[:2] for t in other.far[::50]])
                self.assertGreater(self.furthest(never, 0, 1e9), SAFE + 2)

    def test_it_comes_and_is_beaten(self):
        for how in ({"text": self.WIDE}, {"pattern": "snake", "size": "L"}):
            with self.subTest(**how):
                w = self.stay((60, 180), minutes=6, **how)
                self.assertGreater(self.furthest(w, 0, 60), SAFE + 2)
                self.assertLess(self.furthest(w, 64, 180), REACH + 0.5)
                self.assertGreater(self.furthest(w, 200, 360), SAFE + 2)

    def test_impale_and_rage_first(self):
        shares = []
        for times in ((), ((0, 1e9),)):
            got = [self.stay(*times, text=self.WIDE, seed=seed) for seed in range(3)]
            inside = [[t for t in w.came if max(map(abs, t[1:3])) < SAFE] for w in got]
            shares.append(sum(t in w.got for w, near in zip(got, inside) for t in near if t[0] in TOKENS) /
                          sum(t[0] in TOKENS for near in inside for t in near))
        self.assertGreater(shares[1], 0.8)
        self.assertGreater(shares[1], shares[0] + 0.1)

    def test_the_rims_count_only_while_it_is_there(self):
        asked = []
        real = Swarm.advance

        def advance(world):
            real(world)
            rims_count = getattr(world.sight, "rims", None) if hasattr(world, "sight") else None
            if rims_count:
                asked.append((world.clock.now(), rims_count()))
        with mock.patch.object(Swarm, "advance", advance):
            w = self.stay((60, 120), text=self.WIDE, minutes=3)
        self.assertTrue(asked and all(on == (60 <= t < 120) for t, on in asked))
        self.assertIsNone(w.sight.rims)  # not in the next field

    def test_the_new_amulet_is_answered_between_two_rounds(self):
        for settled in (True, False):
            with self.subTest(settled=settled):
                asked = []

                def answer(ctx):
                    self.assertNotIn("lmb", ctx.controller.held)
                    asked.append(ctx.controller.clock.now())
                    return settled
                with mock.patch.object(Snails, "offer_at", 60), mock.patch("bss.macro.errands.snail_amulet", answer):
                    w = self.stay((0, 1e9), text=self.WIDE, minutes=4)
                self.assertEqual(len(asked), 1)
                self.assertLess(asked[0], 90)
                (left,) = [i for e, i in w.events if e == "gathered"]
                self.assertEqual(left["reason"] == AMULET, not settled)
                self.assertEqual(w.clock.now() < 100, not settled)  # with the choice open it goes nowhere
                if settled:
                    self.assertGreater(self.furthest(w, 100, 240), SAFE + 2)  # the whole field again

    def test_what_a_quest_needs_stays_first_too(self):
        w = self.stay((0, 20), text=self.WIDE, minutes=2, tokens={"wish": {"blueberry"}})
        self.assertEqual(w.task.tokens["wish"], {"blueberry"})
        course = test_course.Course("blue", {"blueberry"})
        course.first(TOKENS)
        self.assertEqual(course.wish, {"blueberry", *TOKENS})

    def test_it_looks_level_when_it_may_be_gone(self):
        with mock.patch.object(Snails, "doubtful", lambda self: 100 <= self.now() < 125):
            w = self.stay((0, 1e9), text=self.WIDE, minutes=4)
        views = [(i["view"], i["why"]) for e, i in w.events if e == "camera"]
        self.assertEqual(views[:3], [("overhead", "gathering"), ("level", "looking for the Stump Snail"),
                                     ("overhead", "gathering")])

    def test_only_in_its_own_field(self):
        self.assertEqual(self.stay((0, 1e9), text=self.WIDE, minutes=1, field="Mushroom").snails.begun, 0)
        self.assertEqual(self.stay((0, 1e9), text=self.WIDE, minutes=1).snails.begun, 1)


if __name__ == "__main__":
    unittest.main()
