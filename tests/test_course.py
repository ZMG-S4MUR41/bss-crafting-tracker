"""Tokens first, while a gather pattern goes on: which one is walked to, the way there and back by the leash's hands, the
camera straight above during the rounds, and whole gathers of tests.test_leash's pretend character in a field where tokens
come and go."""

import math
import random
import types
import unittest
from collections import namedtuple
from unittest import mock

from bss.macro import lookout as lo
from bss.macro.buffbar import LASTS, Buff
from bss.macro.bubbles import STAR_S
from bss.macro.course import (AGAIN_S, ASIDE, B_AGAIN_S, B_MISSED, CHANGES, FORGET_S, HIVES, LINK, MISSED, PURSE, SAY_S, SURE, WISH, Course, need,
                              rejoin, way, worth)
from bss.macro.engine import load_fields
from bss.macro.leash import MARGIN, WalkingHands
from bss.macro.movement import TILT_UP
from bss.macro.outline import field_mix
from bss.macro.sprinkler import spin
from bss.macro.tasks import BLIND_S, LEVEL_S, GatherTask
from bss.macro.tokens import KINDS
from tests import test_leash, test_walking_looks as looks

Token = namedtuple("Token", "kind x y sure")  # as tokens.Token
NOWHERE = (0.0, 0.0)


def anywhere(_place):
    return True


class Worth(unittest.TestCase):
    def order(self, hive, *kinds, wish=None):
        return sorted(kinds, key=lambda kind: -worth(kind, hive, wish))

    def test_a_blue_hive(self):
        kinds = ["link", "blue", "ticket", "blueberry", "white", "honey", "red"]
        self.assertEqual(self.order("blue", *reversed(kinds)), kinds)
        for kind in ("morph", "gumdrop", "ticket"):
            self.assertGreater(worth(kind, "blue", None), worth("honey", "blue", None))
        self.assertGreater(worth("red", "blue", None), 0)

    def test_other_hives(self):
        self.assertEqual(self.order("red", "blue", "honey", "red", "link"), ["link", "red", "honey", "blue"])
        self.assertEqual(self.order("white", "red", "honey", "white"), ["white", "red", "honey"])
        self.assertEqual(worth("blue", "mixed", None), worth("red", "mixed", None))

    def test_what_a_quest_needs_comes_before_everything_else(self):
        self.assertEqual(self.order("blue", "link", "strawberry", "red", wish={"red", "strawberry"}),
                         ["strawberry", "red", "link"])
        # however far away it is
        self.assertGreater(worth("red", "blue", {"red"}) - PURSE / 2.5, worth("link", "blue", None))

    def test_the_tokens_known_by_their_icons(self):
        """What gives tokens before what brings pollen, that before what only helps in a fight; and a quest before all."""
        self.assertEqual(self.order("blue", "rage", "inspire", "festive_gift", "buzz_bomb", "honey"),
                         ["festive_gift", "buzz_bomb", "inspire", "honey", "rage"])
        self.assertEqual(self.order("blue", "festive_gift", "rage", wish={"rage"}), ["rage", "festive_gift"])
        blue, white = (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
        self.assertGreater(worth("white_boost", "blue", None, field=white), worth("white_boost", "blue", None, field=blue))
        self.assertEqual(worth("buzz_bomb", "blue", None, field=white), worth("buzz_bomb", "blue", None, field=blue))
        none, full = {"inspire": Buff(0, None)}, {"inspire": Buff(50, 5.0)}
        self.assertGreater(worth("inspire", "blue", None, none), worth("inspire", "blue", None, full))

    def test_a_balloon_first_but_for_what_a_quest_needs(self):
        others = [kind for kind in KINDS if kind != "balloon"]
        for hive in HIVES:
            self.assertEqual(worth("surprise_party", hive, None), worth("balloon", hive, None))  # its balloons drop tokens
            self.assertGreater(worth("balloon", hive, None),
                               max(worth(kind, hive, None) for kind in others if kind != "surprise_party"))
        self.assertGreater(worth("honey", "blue", {"honey"}), worth("balloon", "blue", {"honey"}))
        self.assertGreater(worth("link", "blue", None, {"focus": Buff(0, None)}, ["balloon"]),
                           worth("link", "blue", None, {"focus": Buff(0, None)}, []))  # it takes the balloon's too

    def test_a_finer_kind_is_worth_what_its_group_is(self):
        for kind, group in (("frog", "blue"), ("blue_bomb", "blue"), ("blue_boost", "blue"), ("red_boost", "red"),
                            ("focus", "white")):
            for hive in ("blue", "red", "white", "mixed"):
                self.assertEqual(worth(kind, hive, None), worth(group, hive, None))
                self.assertEqual(worth(kind, hive, {group}), worth(group, hive, {group}))
        self.assertGreater(worth("frog", "blue", {"frog"}), worth("blue_bomb", "blue", {"frog"}))  # a quest may name one

    def test_by_the_flowers_of_the_field(self):
        """Asked for on 2026-12-29. A bomb takes pollen from flowers of its colour only."""
        def at(field, kind, hive="blue", **more):
            return worth(kind, hive, None, field=field_mix(field), **more)
        self.assertGreater(at("Pine Tree", "blue_bomb"), at("Clover", "blue_bomb"))
        self.assertGreater(at("Clover", "blue_bomb"), at("Rose", "blue_bomb"))
        self.assertEqual(at("Pine Tree", "blue_bomb"), worth("blue_bomb", "blue", None))
        for hive, field, own, other in (("blue", "Rose", "red", "blue"), ("red", "Pine Tree", "blue", "red")):
            self.assertGreater(at(field, f"{own}_boost", hive), at(field, f"{other}_boost", hive))  # whatever the hive
            self.assertLess(at(field, f"{own}_boost", hive), at(field, "link", hive))
        self.assertGreater(at("Spider", "focus"), at("Spider", "blue_boost"))  # all white there
        for kind in ("honey", "focus"):
            self.assertLess(at("Pine Tree", kind), at("Pine Tree", "blue_boost"))
        for kind in ("balloon", "link", "honey", "focus", "frog", "blueberry"):
            self.assertEqual({at(field, kind) for field in ("Rose", "Spider", "Pine Tree")}, {worth(kind, "blue", None)})
        for hive in HIVES:
            for field in load_fields():
                for kind in ("blue_bomb", "red_bomb", "blue_boost", "red_boost"):
                    self.assertTrue(0 < at(field, kind, hive) < worth("link", hive, None), (field, kind, hive))
        self.assertIsNone(field_mix("Ant Field"))

    def test_the_field_and_the_buffs_together(self):
        def at(field, kind, buff=None, **more):
            return worth(kind, "blue", None, {kind: buff} if buff else {"bomb_combo": Buff(0, 0.0)}, field=field_mix(field), **more)
        ending, full = Buff(10, 1.0), Buff(10, 15.0)
        self.assertGreater(at("Pine Tree", "blue_boost", ending), at("Rose", "blue_boost", ending))
        self.assertGreater(at("Rose", "red_boost", ending), at("Rose", "red_boost", full))
        self.assertGreater(at("Rose", "blue_boost", ending), at("Pine Tree", "blue_boost", full))
        around = ["blue_bomb"] * 4
        self.assertGreater(at("Pine Tree", "link", around=around), at("Rose", "link", around=around))

    def test_a_quest_comes_before_the_flowers(self):
        self.assertEqual(worth("blue_bomb", "blue", {"blue"}, field=field_mix("Rose")), worth("blue_bomb", "blue", {"blue"}))

    def test_a_course_knows_its_field(self):
        for field, first in (("Rose", "red_bomb"), ("Pine Tree", "blue_bomb"), (None, "blue_bomb")):
            for buffs in (False, True):
                course = Course("blue", buffs=buffs, field=field)
                course.saw([("red_bomb", (0.0, 3.0), 0.95), ("blue_bomb", (3.0, 0.0), 0.95)], NOWHERE, 0.0)
                self.assertEqual(course.next(0.0, NOWHERE, NOWHERE, NOWHERE, anywhere).kind, first, (field, buffs))

    def test_a_kind_nobody_knows(self):
        self.assertEqual(worth("new", "blue", None), worth("other", "blue", None))


class Sprinkler(unittest.TestCase):
    def test_its_own_top_is_no_token(self):
        """2026-12-31: white with a golden hexagon, it was found 6 times in three minutes, once as a Surprise Party."""
        course = Course("blue")
        for i in range(3):
            course.saw([("surprise_party", (0.4, -0.3), 0.66), ("honey", (3, 0), 0.6)], (4, 4), 0.35 * i)
        self.assertEqual([s.kind for s in course.spots], ["honey"])
        course.saw([("link", (0.4, -0.3), 0.98)], (4, 4), 1.1)  # that sure it is one that lies there
        self.assertEqual({s.kind for s in course.spots}, {"honey", "link"})


class Choice(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch("bss.macro.course.MIDDLE", 0))  # no sprinkler in the way
        self.course = Course("blue")

    def see(self, *tokens, here=NOWHERE, times=2, t=0.0):
        """The same picture so many times. tokens: (kind, place) or (kind, place, sure)."""
        for i in range(times):
            self.course.saw([(*token, 0.7)[:3] for token in tokens], here, t + 0.35 * i)
        self.now = t + 0.35 * times

    def next(self, here=NOWHERE, base=None, ahead=NOWHERE, may=anywhere):
        spot = self.course.next(self.now, here, base or here, ahead, may)
        return spot and spot.place

    def visit(self, place):
        self.course.set_out(next(s for s in self.course.spots if s.place == place))
        self.course.arrived(self.now)

    def test_the_most_useful_first_and_a_near_one_on_the_way(self):
        self.see(("honey", (4, 0)), ("blue", (0, 4)))
        self.assertEqual(self.next(), (0, 4))
        self.course = Course("blue")
        self.see(("honey", (0.6, 0)), ("blue", (0, 5)))
        self.assertEqual(self.next(), (0.6, 0))

    def test_one_beside_the_way_to_a_better_one_is_taken_with_it(self):
        self.see(("blue", (0, 5)), ("honey", (0.8, 2.5)), ("honey", (4, 2.5)))
        self.assertEqual(self.next(), (0.8, 2.5))
        self.visit((0.8, 2.5))
        self.assertEqual(self.next(here=(0.8, 2.5), base=NOWHERE), (0, 5))

    def test_what_a_quest_needs_doesnt_wait_for_the_purse(self):
        for wish, goes in ((None, None), ({"blue_boost"}, (5, 0))):
            self.course = Course("blue", wish=wish)
            self.course.purse = 2.0
            self.see(("blue_boost", (5, 0)))
            self.assertEqual(self.next(), goes)
        self.course.walked(5.0, (5, 0), self.now, True)
        self.assertEqual(self.course.purse, 0.0)

    def test_two_half_sure_glimpses_are_surer_than_one(self):
        self.see(("blue", (3, 0), 0.5), times=1)
        self.assertEqual(self.course.spots[0].sure, 0.5)
        self.see(("blue", (3, 0), 0.5), times=1, t=0.3)
        self.assertEqual(self.course.spots[0].sure, 0.75)
        self.see(("blue", (3, 0), 0.5), times=9, t=0.6)
        self.assertLessEqual(self.course.spots[0].sure, SURE)

    def test_red_only_where_nothing_else_is(self):
        self.see(("red", (0.5, 0.5)))
        self.assertEqual(self.next(), (0.5, 0.5))
        self.see(("red", (0.5, 0.5)), ("honey", (-1, 0)))
        self.assertEqual(self.next(), (-1, 0))

    def test_a_wish_from_the_other_end(self):
        self.course.wish = {"red"}
        self.see(("red", (10, 0)), ("link", (0, 1)))
        self.assertEqual(self.next(), (10, 0))

    def test_seen_once_it_is_worth_a_step_only(self):
        self.see(("blue", (5, 0)), times=1)
        self.assertIsNone(self.next())
        self.see(("blue", (5, 0)), times=1, t=0.4)
        self.assertEqual(self.next(), (5, 0))
        self.course = Course("blue")
        self.see(("blue", (5, 0), 0.95), ("blue", (0, 1)), times=1)
        self.assertEqual(self.next(), (0, 1))
        self.visit((0, 1))
        self.assertEqual(self.next(), (5, 0))

    def test_not_too_far_from_the_patterns_way(self):
        self.course.wish = {"blue"}
        self.see(("blue", (ASIDE + 0.5, 0)))
        self.assertIsNone(self.next())
        self.assertEqual(self.next(ahead=(4, 0)), (ASIDE + 0.5, 0))  # the pattern goes there itself for a bit

    def test_not_outside_the_leash(self):
        self.see(("blue", (5, 0)))
        self.assertIsNone(self.next(may=lambda place: place[0] < 4))

    def test_what_the_pattern_walks_over_anyway(self):
        self.see(("blue", (5, 0.2)))
        self.assertIsNone(self.next(ahead=(8, 0)))
        self.assertIsNotNone(self.next(ahead=(0, 8)))
        self.course.walked(5, (5, 0), self.now, False)
        self.assertEqual((self.course.spots, self.course.report()["on_the_way"]), ([], 1))

    def test_the_same_place_is_left_alone_for_a_while_and_then_for_longer(self):
        self.see(("blue", (3, 0)))
        self.visit((3, 0))
        self.see(("blue", (3.4, 0)), t=1)  # there it is still, or a flower that looks like one
        self.assertIsNone(self.next())
        self.see(("blue", (3, 0)), t=AGAIN_S + 1)
        self.assertEqual(self.next(), (3, 0))
        self.visit((3, 0))
        self.see(("blue", (3, 0)), t=2 * AGAIN_S + 5)
        self.assertIsNone(self.next())

    def test_it_is_forgotten_when_pictures_show_it_no_more(self):
        self.see(("blue", (3, 0)), ("blue", (12, 0)))
        self.see(times=MISSED, t=0.8)
        self.assertEqual([s.place for s in self.course.spots], [(12, 0)])  # that may be outside the picture
        self.now = 1 + FORGET_S
        self.assertIsNone(self.next())

    def test_a_token_is_kept_through_the_pictures_that_are_looked_at_in_another_way(self):
        self.see(("inspire", (3, 0)))
        for i in range(MISSED - 1):
            self.course.saw([], NOWHERE, 0.8 + 0.1 * i)
        self.assertEqual([s.place for s in self.course.spots], [(3, 0)])
        self.course.saw([], NOWHERE, 2.0)
        self.assertEqual(self.course.spots, [])

    def test_the_purse(self):
        self.course.purse = 5.0
        self.see(("blue", (3, 0)))
        self.assertIsNone(self.next())  # 6 there and back
        self.course.walked(1.5, NOWHERE, self.now, False)
        self.assertEqual(self.next(), (3, 0))
        self.course.walked(1000, NOWHERE, self.now, False)
        self.assertEqual(self.course.purse, PURSE)

    def test_a_count_put_right_moves_what_was_seen(self):
        self.see(("blue", (3, 0)))
        self.course.moved((1.0, -1.0))
        self.assertEqual(self.next(), (4, -1))

    def test_one_sure_glimpse_will_do_but_for_honey(self):
        """A gold number that drifts by looks just like it."""
        self.see(("blue", (4, 0), 1.0), ("honey", (-4, 0), 1.0), times=1)
        self.assertEqual({spot.kind: spot.known for spot in self.course.spots}, {"blue": True, "honey": False})
        self.see(("honey", (-4, 0), 1.0), times=1, t=0.4)
        self.assertTrue(all(spot.known for spot in self.course.spots))

    def test_most_glimpses_say_what_it_is(self):
        for kind in ("blue", "red", "blue"):
            self.see((kind, (3, 0)), times=1)
        self.assertEqual(self.course.spots[0].kind, "blue")
        self.assertEqual(self.course.report()["kinds"], {"blue": "0 of 1"})

    def test_ways(self):
        self.assertAlmostEqual(way((0, 0), (3, -4)), 3 * math.sqrt(2) + 1)
        self.assertEqual(rejoin((2, 5), NOWHERE, (8, 0)), (0.25, (2, 0)))
        self.assertEqual(rejoin((2, 5), (1, 1), NOWHERE), (0.0, (1, 1)))


FRESH, ENDING, HALF = Buff(10, 14.0), Buff(10, 2.0), Buff(5, 14.0)


class Bubbles(unittest.TestCase):
    """Only for a blue hive, in a stay for pollen, while its Pop Star is on."""

    def course(self, star=True, hive="blue", pollen=True, **kw):
        course = Course(hive, pollen=pollen, **kw)
        course.buffed({"pop_star": star}, 0.0)
        return course

    def next(self, course, *tokens, t=0.0):
        course.saw(tokens, NOWHERE, t)
        return course.next(t, NOWHERE, NOWHERE, NOWHERE, anywhere)

    def test_when(self):
        ball = ("bubble", (4.0, 0.0), 1.0)
        self.assertEqual(self.next(self.course(), ball).kind, "bubble")
        self.assertIsNone(self.next(self.course(star=False), ball))
        self.assertIsNone(self.next(self.course(pollen=False), ball))
        for hive in ("red", "white", "mixed"):
            self.assertIsNone(self.next(self.course(hive=hive), ball))
        self.assertIsNone(self.next(Course("blue", pollen=True), ball))

    def test_a_moment_after_it_was_seen_last(self):
        course = self.course()
        self.assertTrue(course.starry(STAR_S))
        self.assertIsNone(self.next(course, ("bubble", (4.0, 0.0), 1.0), t=STAR_S + 0.1))

    def test_a_golden_one_before_another_and_the_best_tokens_before_both(self):
        golden, plain = ("gold_bubble", (0.0, 4.0), 1.0), ("bubble", (0.0, -4.0), 1.0)
        self.assertEqual(self.next(self.course(), plain, golden).kind, "gold_bubble")
        for kind in ("balloon", "blue_bomb", "blue_boost"):
            self.assertEqual(self.next(self.course(), golden, (kind, (4.0, 0.0), 1.0)).kind, kind)
        self.assertEqual(self.next(self.course(wish={"white"}), golden, ("focus", (5.0, 0.0), 1.0)).kind, "focus")

    def test_less_where_no_flowers_are_blue(self):
        for kind in ("bubble", "gold_bubble"):
            rose, pine = (worth(kind, "blue", None, field=field_mix(f)) for f in ("Rose", "Pine Tree"))
            self.assertLess(rose, 0.6 * pine)

    def test_a_token_under_a_bubble_is_something_else(self):
        course = self.course()
        self.next(course, ("bubble", (4.0, 0.0), 1.0), ("blue_bomb", (4.2, 0.0), 1.0))
        self.assertEqual(sorted(s.kind for s in course.spots), ["blue_bomb", "bubble"])

    def test_a_new_one_may_come_where_one_burst(self):
        course, ball = self.course(), ("bubble", (4.0, 0.0), 1.0)
        course.set_out(self.next(course, ball))
        course.arrived(0.0)
        self.assertIsNone(self.next(course, ball, t=1.0))
        self.assertEqual(self.next(course, ("blue_bomb", (4.0, 0.0), 1.0), t=1.0).kind, "blue_bomb")
        course.buffed({"pop_star": True}, B_AGAIN_S + 0.1)
        self.assertLess(B_AGAIN_S, AGAIN_S)
        self.next(course, ball, t=B_AGAIN_S + 0.1)
        self.assertIn("bubble", [s.kind for s in course.spots])

    def test_burst_it_is_soon_given_up(self):
        course = self.course()
        self.next(course, ("bubble", (4.0, 0.0), 1.0))
        for n in range(B_MISSED):
            course.saw([], NOWHERE, 0.3 * (n + 1))
        self.assertEqual(course.spots, [])

    def test_the_stars_are_counted(self):
        course = self.course()
        for t in (1.0, 40.0, 60.0, 61.0):
            course.buffed({"pop_star": t != 40.0}, t)
        self.assertEqual(course.report()["pop_stars"], 2)
        self.assertNotIn("pop_stars", self.course(star=False).report())

    def test_the_buffs_are_read_as_before(self):
        course = self.course(buffs=True)
        course.buffed({"pop_star": True, "focus": Buff(3, 9.0)}, 1.0)
        self.assertEqual(course.buffs.at(1.0), {"focus": Buff(3, 9.0)})


class ByBuffs(unittest.TestCase):
    """What the tokens are worth while buffs are on."""

    def boost(self, buff, kind="blue_boost", **more):
        return worth(kind, "blue", None, {"blue_boost": buff}, **more)

    def test_nothing_known_nothing_changes(self):
        for hive in ("blue", "red", "white", "mixed"):
            for kind in (*CHANGES, "blue", "red", "link", "honey", "frog", "blue_bomb", "blueberry", "ticket", "what"):
                for wish in (None, {"blue"}, {"honey"}):
                    fixed = worth(kind, hive, wish)
                    self.assertEqual(worth(kind, hive, wish, None, ["blue"] * 9, 99), fixed)
                    self.assertEqual(worth(kind, hive, wish, {}, ["blue"] * 9, 99), fixed)
        self.assertEqual(worth("blue_boost", "blue", None, {"focus": FRESH}), 7)  # that one isn't known
        self.assertEqual(worth("blue_boost", "blue", None), worth("blue", "blue", None))
        self.assertEqual(worth("focus", "blue", None), worth("white", "blue", None))

    def test_a_boost_full_and_fresh_needs_none(self):
        self.assertLess(self.boost(FRESH), 0.3 * worth("blue_boost", "blue", None))
        self.assertGreater(self.boost(FRESH), 0)  # it still counts for the Pop Star
        self.assertGreater(self.boost(HALF), 7)
        self.assertGreater(self.boost(ENDING), 7)
        self.assertGreater(self.boost(Buff(9, 2.0)), self.boost(Buff(2, 2.0)))  # more to lose
        self.assertGreater(self.boost(Buff(0, 0.0)), 7)
        by_time = [self.boost(Buff(10, left)) for left in range(16)]
        self.assertEqual(by_time, sorted(by_time, reverse=True))

    def test_need(self):
        for name, (lasts, most) in LASTS.items():
            for stacks in range(most + 1):
                for left in (None,) if lasts is None else (0.1, lasts / 2, lasts):
                    self.assertTrue(0 <= need(Buff(stacks, left), name) <= 1)
        self.assertEqual((need(Buff(0, 0.0), "melody"), need(Buff(1, 30.0), "melody")), (1, 0))

    def test_other_buffs(self):
        for kind in ("focus", "melody", "haste", "baby_love"):
            lasts, most = LASTS[kind]
            low, high = (worth(kind, "blue", None, {kind: buff}) for buff in (Buff(most, lasts), Buff(0, 0.0)))
            self.assertLess(low, 1.01 * worth(kind, "blue", None) / 3 + 0.01)
            self.assertGreater(high, worth(kind, "blue", None))
        combo = [worth("blue_bomb", "blue", None, {"bomb_combo": Buff(n, 4.0 if n else 0.0)}) for n in (0, 5, 10)]
        self.assertEqual(combo, sorted(combo))
        self.assertLess(self.boost(HALF, "red_boost"), self.boost(FRESH))  # nothing makes a red one worth much to it

    def test_a_link_by_what_lies_about(self):
        def link(*around, **more):
            return worth("link", "blue", None, {"blue_boost": HALF}, around, **more)
        self.assertEqual(link(), LINK[2][0])
        self.assertLess(link("blue_boost"), link("blue_boost", "focus", "blue_bomb"))
        self.assertEqual(link(*["blue_boost"] * 20), LINK[2][1])
        self.assertLess(LINK[2][1], WISH)
        self.assertEqual(link("honey", "blueberry", "link"), link())  # it doesn't take those
        full = {"blue_boost": FRESH}
        self.assertLess(worth("link", "blue", None, full, ["blue_boost"] * 4), link(*["blue_boost"] * 4))

    def test_the_bag(self):
        self.assertEqual(self.boost(HALF, "blue_bomb", bag=50), self.boost(HALF, "blue_bomb"))
        self.assertLess(self.boost(HALF, "blue_bomb", bag=94), 0.7 * self.boost(HALF, "blue_bomb"))
        self.assertGreater(self.boost(HALF, "honey", bag=94), self.boost(HALF, "blue_bomb", bag=94))
        self.assertLess(self.boost(HALF, "honey", bag=50), self.boost(HALF, "blue_bomb", bag=50))

    def test_a_quest_comes_before_all_of_it(self):
        best = max(worth(kind, "blue", None, {kind: Buff(0, 0.0)}, ["blue"] * 30, 95)
                   for kind in (*CHANGES, "link", "honey"))
        for wish, kind in (({"blue"}, "blue_boost"), ({"blue_boost"}, "blue_boost"), ({"red"}, "red_boost"),
                           ({"honey"}, "honey")):
            self.assertEqual(worth(kind, "blue", wish, {kind: FRESH}, [], 95), worth(kind, "blue", wish))
            self.assertGreater(worth(kind, "blue", wish, {kind: FRESH}, [], 95), best)

    def course(self, buffs, *tokens):
        course = Course("blue", buffs=True)
        for t in (0.0, 0.35):
            course.saw([(kind, place, 0.9) for kind, place in tokens], NOWHERE, t)
            course.buffed(buffs, t)
        return course

    def next(self, course):
        spot = course.next(0.7, NOWHERE, NOWHERE, NOWHERE, anywhere)
        return spot and spot.kind

    def test_what_it_walks_to(self):
        lying = ("blue_boost", (4.0, 0.0)), ("honey", (0.0, 2.0))
        self.assertEqual(self.next(self.course({}, *lying)), "blue_boost")
        self.assertEqual(self.next(self.course({"blue_boost": FRESH}, *lying)), "honey")
        self.assertEqual(self.next(self.course({"blue_boost": Buff(10, 3.0)}, *lying)), "blue_boost")
        self.assertIsNone(self.next(self.course({"blue_boost": FRESH}, lying[0])))

    def test_too_late_for_what_ends_before_it_is_there(self):
        """Ten stacks that are gone by then: only a first one of a new row is left to win."""
        far = ("blue_boost", (8.0, 0.0))
        course = self.course({"blue_boost": Buff(10, 1.0)}, far)
        self.assertEqual(course.buffs.at(0.7, 8 / 6.75)["blue_boost"].stacks, 0)
        self.assertEqual(course.buffs.at(0.7)["blue_boost"].stacks, 10)

    def test_said_seldom_and_counted(self):
        course = self.course({"blue_boost": FRESH}, ("blue_boost", (4.0, 0.0)), ("honey", (0.0, 2.0)))
        course.bag = 40.0
        self.assertIsNone(course.told())
        course.set_out(course.next(0.7, NOWHERE, NOWHERE, NOWHERE, anywhere))
        said = course.told()
        self.assertEqual((said["goes_to"], said["instead_of"], said["bag"]), ("honey", "blue_boost", 40))
        self.assertRegex(said["buffs"], r"^blue_boost x10 1\d s$")
        self.assertIsNone(course.told())
        course.arrived(1.0)
        for _ in range(3):  # looked at again and again, it is left lying once
            self.assertIsNone(self.next(course))
        self.assertIsNone(course.told())  # not again within SAY_S
        self.assertGreater(SAY_S, 30)
        self.assertEqual(course.report()["by_buffs"], "1 others gone to, 1 left")
        self.assertNotIn("by_buffs", Course("blue").report())


class Detour(looks.Walking):
    """The hands of a round, in pretend time, with pictures as told."""

    def hands(self, half=(30.0, 30.0), leave=None):
        h = super().hands(half, leave)
        h.course = self.course = Course("blue")
        return h

    def picture(self, t, *tokens, places=()):
        self.film.queue.append((t + 0.1, (t, list(places), (0, False), [Token(*token) for token in tokens])))

    def ahead(self, t):
        return looks.SPEED * t

    def two(self, x, y, kind="blue"):
        """The token at that place, in pictures of 0.2 and 0.5 s of a walk straight ahead from 0, 0."""
        for t in (0.2, 0.5):
            self.picture(t, (kind, x, y - self.ahead(t), 0.7))

    def path(self, h):
        """Every place the hands count, as they go."""
        out, moved = [], self.track.moved
        self.track.moved = lambda *a: (moved(*a), out.append(self.track.place))
        return out

    def test_there_and_back_onto_the_way_and_the_round_ends_where_it_should(self):
        h = self.hands()
        self.two(4.0, 6.0)
        path = self.path(h)
        h.walk(16, "w")
        h.walk(3, "a")
        h.finish()
        self.assertLess(min(math.dist(p, (4, 6)) for p in path), 0.5)
        self.assertAlmostEqual(self.track.x, -3, delta=0.35)
        self.assertAlmostEqual(self.track.y, 16, delta=0.35)
        self.assertLess(self.clock.now() * looks.SPEED, 16 + 3 + 8 + 1)
        self.assertLess(max(map(abs, self.l.cut)), 0.35)  # nothing was in the way
        said = self.course.report()
        self.assertAlmostEqual(said.pop("tiles"), 8, delta=2)
        self.assertEqual(said, {"seen": 1, "gone_to": 1, "on_the_way": 0, "kinds": {"blue": "1 of 1"}})

    def test_with_the_camera_turned(self):
        for turns in range(1, 8):
            h = self.hands()
            self.track.turn = turns  # the pattern has turned it, and w leads elsewhere
            path = self.path(h)
            self.two(4.0, 6.0)  # as the picture shows it
            h.walk(16, "w")
            h.finish()
            self.assertLess(min(math.dist(p, spin((4, 6), turns)) for p in path), 0.5)
            self.assertLess(math.dist(self.track.place, spin((0, 16), turns)), 0.35)

    def test_a_chain(self):
        h = self.hands()
        for t in (0.2, 0.5):
            self.picture(t, ("blue", 4, 6 - self.ahead(t), 0.7), ("link", 6, 7 - self.ahead(t), 0.7))
        path = self.path(h)
        h.walk(16, "w")
        self.assertLess(min(math.dist(p, (4, 6)) for p in path), 1)
        self.assertLess(min(math.dist(p, (6, 7)) for p in path), 0.5)
        self.assertLess(self.clock.now() * looks.SPEED, 16 + 12 + 1)  # one after the other, not back in between

    def test_never_outside(self):
        h = self.hands(half=(5.0, 30.0))
        self.two(4.5, 6.0)
        path = self.path(h)
        h.walk(16, "w")
        self.assertEqual(max(x for x, _y in path), 0)
        h = self.hands(half=(5.0, 30.0))
        self.l.walls = {2}  # where a pattern may press on past the edge, for its wall
        self.two(5.5, 6.0)
        path = self.path(h)
        h.walk(16, "w")
        self.assertLessEqual(max(x for x, _y in path), 5 - MARGIN)

    def test_a_token_that_is_gone_on_the_way(self):
        h = self.hands()
        self.two(9.0, 4.0, "link")
        for i in range(MISSED):
            self.picture(0.7 + 0.1 * i)
        path = self.path(h)
        h.walk(16, "w")
        h.finish()
        self.assertLess(max(x for x, _y in path), 5)
        self.assertLess(math.dist(self.track.place, (0, 16)), 0.35)

    def test_the_count_is_put_right_on_the_way(self):
        h = self.hands()
        self.two(5.0, 6.0)
        t = 0.75
        self.picture(t, places=[(2.0, self.ahead(t) + 1.0)])  # in truth it is beside where it is counted
        with mock.patch.object(self.course, "saw", wraps=self.course.saw) as saw:
            h.walk(16, "w")
            h.finish()
        self.assertEqual(saw.call_count, 3)
        self.assertEqual(self.film.seen, 1)
        x, y = self.track.place
        self.assertAlmostEqual(x, self.l.field(self.track.place)[0])
        self.assertLess(math.dist(self.l.want, (x, y)), 0.5)
        self.assertFalse(h.detour)

    def test_a_reason_to_leave_during_a_detour(self):
        h = self.hands(leave=lambda: "bag full" if self.clock.now() > 1.0 else None)
        self.two(5.0, 6.0)
        self.picture(0.95)
        self.assertRaises(looks.LeaveRound, h.walk, 16, "w")
        self.assertEqual((self.c.held, h.detour), (set(), False))
        self.assertGreater(self.track.x, 1)

    def test_the_mouse_button_stays_down(self):
        h = self.hands()
        self.c.down("lmb")
        self.two(4.0, 6.0)
        h.walk(16, "w")
        h.finish()
        self.assertEqual(self.c.held, {"lmb"})

    def test_no_picture_from_while_the_camera_turned(self):
        h = self.hands()
        self.picture(0.2, ("blue", 4, 4, 0.95))
        self.track.turning.append((0.1, 0.3, 1, (0, 0)))
        with mock.patch.object(self.course, "saw") as saw:
            h.walk(6, "w")
        saw.assert_not_called()

    for _name in [n for n in dir(looks.Walking) if n.startswith("test_")]:
        locals()[_name] = None
    del _name


class Meadow(looks.Filmed):
    """The pretend field with tokens in it: one more every `gap` seconds on average, round the character as bees drop
    them, also past the edge, there for 4 to 20 seconds. Pictures from above miss a quarter of them, are 0.2 tiles off,
    call one in ten something else, show things that aren't there, and in places flowers that always look like one."""
    KINDS = ("blue", "honey", "honey", "white", "red", "link", "blueberry")
    gap, REACH, flowers = 1.2, 1.0, ()
    blind = False  # trees hang over the picture from above

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.luck = random.Random()  # of its own: without tokens to go to, the steps are as they always were
        self.luck.setstate(self.rng.getstate())
        self.lying, self.got, self.came, self.next_token = [], [], [], 0.0
        self.cells, self.sight, self.tilts = {}, None, []

    def above(self):
        return self.tilt == TILT_UP

    def once(self, expected, drift=8):
        """Read for the wrong tilt, a picture shows the sprinkler somewhere else."""
        tilt, wrong = self.tilt, bool(self.sight and self.sight.overhead) != self.above()
        if self.above() and not self.blind:
            self.tilt = 0
        place = super().once(expected, drift)
        self.tilt = tilt
        return (place[0] + 5, place[1] - 5) if place and wrong else place

    def filmed_place(self):
        return self.once(NOWHERE, 1e9)

    def tokens_seen(self):
        if not (self.sight and self.sight.overhead):
            return []
        luck, out = self.luck, []
        for kind, x, y, _until in self.lying + [("blue", *flower, 0) for flower in self.flowers]:
            dx, dy = spin((x - self.x, y - self.y), -self.turn)
            if abs(dx) < 15 and abs(dy) < 9 and luck.random() < 0.75:
                kind = luck.choice(self.KINDS) if luck.random() < 0.1 else kind
                out.append(Token(kind, dx + luck.gauss(0, 0.2), dy + luck.gauss(0, 0.2), luck.uniform(0.5, 0.95)))
        if luck.random() < 0.3:
            out.append(Token("blue", luck.uniform(-12, 12), luck.uniform(-8, 8), luck.uniform(0.3, 0.8)))
        return out

    def advance(self):
        super().advance()
        now, luck = self.clock.now(), self.luck
        if not self.sprinkler:
            self.next_token = now
            return
        while self.next_token <= now:
            self.next_token += luck.expovariate(1 / self.gap)
            at = self.x + luck.gauss(0, 5), self.y + luck.gauss(0, 5)
            self.lying.append((luck.choice(self.KINDS), *at, now + luck.uniform(4, 20)))
            self.came.append(self.lying[-1])
        for token in list(self.lying):
            if math.dist(token[1:3], (self.x, self.y)) <= self.REACH:
                self.got.append(token)
                self.lying.remove(token)
            elif token[3] < now:
                self.lying.remove(token)
        cell = round((self.x - self.sprinkler[0]) / 3), round((self.y - self.sprinkler[1]) / 3)
        self.cells[cell] = self.cells.get(cell, 0) + 1

    def key_down(self, key):
        super().key_down(key)
        if key in ("pageup", "pagedown"):
            self.tilts.append((self.clock.now(), self.tilt))


class Buffed(Meadow):
    """Tokens of the finer kinds, and the buffs they give, as the bar would show them."""
    KINDS = ("blue_boost", "blue_boost", "blue_boost", "focus", "focus", "red_boost", "honey", "honey", "honey",
             "blue_bomb", "blue_bomb", "link", "melody")
    gap = 1.0

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.on, self.counted, self.stacks, self.looked = {}, 0, {}, 0

    def advance(self):
        super().advance()
        now = self.clock.now()
        self.on = {name: b for name, b in self.on.items() if b[1] > now}
        while self.counted < len(self.got):
            kind, x, y, _until = self.got[self.counted]
            self.counted += 1
            if kind == "link":  # all others but the honey of the flowers
                linked = [t for t in self.lying if t[0] not in ("link", "honey")]
                self.lying = [t for t in self.lying if t not in linked]
                self.got += linked
            name = {"blue_bomb": "bomb_combo"}.get(kind, kind)
            if name in LASTS:
                lasts, most = LASTS[name]
                self.on[name] = min(most, self.on.get(name, (0, 0))[0] + 1), now + lasts
        if self.sprinkler:
            self.looked += 1
            for name, (stacks, _until) in self.on.items():
                self.stacks[name] = self.stacks.get(name, 0) + stacks

    def buffs_seen(self, t):
        return ({name: Buff(self.on[name][0], self.on[name][1] - t) if name in self.on and self.on[name][1] > t
                else Buff(0, 0.0) for name in LASTS},)

    def mean(self, name):
        return self.stacks.get(name, 0) / self.looked


class Starry(Buffed):
    """A Pop Star for 45 of every 100 seconds; then a bubble every second and a half, there for 4 seconds."""
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.balls, self.burst, self.blown, self.next_ball = [], 0, 0, 0.0

    def star(self, t):
        return t % 100 < 45

    def advance(self):
        super().advance()
        now, luck = self.clock.now(), self.luck
        while self.next_ball <= now:
            self.next_ball += luck.expovariate(1 / 1.5)
            if self.star(now):
                self.balls.append((luck.choice(("bubble", "bubble", "gold_bubble")), self.x + luck.gauss(0, 5),
                                   self.y + luck.gauss(0, 5), now + 4))
                self.blown += 1
        for ball in list(self.balls):
            if math.dist(ball[1:3], (self.x, self.y)) <= 1.6:
                self.burst += 1
                self.balls.remove(ball)
            elif ball[3] < now:
                self.balls.remove(ball)

    def tokens_seen(self):
        out = super().tokens_seen()
        if self.sight and self.sight.overhead and self.sight.bubbles():
            for kind, x, y, _until in self.balls:
                dx, dy = spin((x - self.x, y - self.y), -self.turn)
                if abs(dx) < 9 and abs(dy) < 7 and self.luck.random() < 0.6:
                    out.append(Token(kind, dx + self.luck.gauss(0, 0.2), dy + self.luck.gauss(0, 0.2), 0.94))
        return out

    def buffs_seen(self, t):
        return ({**super().buffs_seen(t)[0], "pop_star": self.star(t) and self.sight.bubbles()},)


class Stay(test_leash.Gathering):
    """Whole gathers. LAP comes back to where it begins; WIDE is as wide as the field."""
    LAP = "nm_Walk(4, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nloop 2 {\nnm_Walk(3, BackKey)\n" \
          "nm_Walk(8, RightKey)\nnm_Walk(3, BackKey)\nnm_Walk(8, LeftKey)\n}\nnm_Walk(6, FwdKey)\nnm_Walk(4, RightKey)"

    def stay(self, text=None, minutes=6, field="Mushroom", above=True, tokens=None, prepare=None, world=None, facts=None,
             setup=None, meadow=Meadow, **kw):
        kind = type("World", (meadow,), world or {})

        def ready(world, ctx):
            world.sight, world.ctx = ctx.sprinkler, ctx
            world.sight.overhead = False
            task = world.task
            task.overhead, task.tokens = above, {"hive": "blue", "wish": None, **(tokens or {})} if tokens != 0 else None
            if prepare:
                prepare(world, ctx)
        with mock.patch.object(looks, "Filmed", kind):
            return looks.filmed(self.settings(field, text or self.LAP, **(setup or {})), field, minutes, facts,
                                prepare=ready, **kw)

    @staticmethod
    def said(w, event):
        return [i for e, i in w.events if e == event]

    def ends(self, w):
        return [i["ended"] for i in self.said(w, "round")]

    def off(self, *worlds):
        """The share of rounds that ended more than 1.5 tiles from where they began."""
        ends = [end for w in worlds for end in self.ends(w)]
        return sum(max(map(abs, end)) > 1.5 for end in ends) / len(ends)

    def test_many_more_tokens_and_the_pattern_as_well(self):
        for text in (self.LAP, self.WIDE):
            got, bare, cells, bare_cells, stays = [], [], 0, 0, ([], [])
            for seed in range(4):
                w, b = (self.stay(text, seed=seed, above=above, seen=0.4) for above in (True, False))
                self.assertEqual((w.failed, b.failed), (None, None))
                self.assertLess(w.out, 0.5)
                got.append(len(w.got) / len(w.came))
                bare.append(len(b.got) / len(b.came))
                often = {cell for cell, n in b.cells.items() if n > 20}
                cells, bare_cells = cells + len(often & w.cells.keys()), bare_cells + len(often)
                stays[0].append(w), stays[1].append(b)
            self.assertGreater(sum(got), 1.4 * sum(bare))
            self.assertGreater(cells, 0.9 * bare_cells)
            rounds, bare_rounds = (sum(len(self.ends(w)) for w in ws) for ws in stays)
            self.assertGreater(rounds, 0.5 * bare_rounds)  # as Course.purse has it
            # A round ends where it did before. Four stays differ by 0.05 from chance alone; in 6 others on 2026-12-30 it was
            # 0.12 with the tokens and 0.19 without
            self.assertLess(self.off(*stays[0]), self.off(*stays[1]) + 0.15)

    def test_what_a_quest_wants_comes_first(self):
        shares = []
        for wish in (None, {"red"}):
            got = came = 0
            for seed in range(3):
                w = self.stay(seed=seed, tokens={"wish": wish})
                got, came = got + sum(t[0] == "red" for t in w.got), came + sum(t[0] == "red" for t in w.came)
            shares.append(got / came)
        self.assertGreater(shares[1], 1.3 * shares[0])

    def test_by_the_buffs_that_are_on(self):
        """Finer kinds and a buff bar: it chooses otherwise now and then, says so seldom, and the pattern is as alive as
        with fixed values. How many stacks that is worth differs too much from field to field for a test. Measured
        2026-12-27 on 48 fields for each of LAP and WIDE that nothing had been tuned on, mean stacks with fixed values ->
        by the buffs: tokens every second, Blue Boost 6.8 -> 6.5 and 6.1 -> 6.2 (no difference beyond chance), Focus
        4.9 -> 5.5 and 4.2 -> 4.7; every 2.5 s, Blue Boost 2.0 -> 2.2 and 1.4 -> 1.7, Focus 1.3 -> 1.5 and 1.1 -> 1.3.
        The way for tokens was as long or up to 2 in 100 of all steps longer."""
        plain, by_buffs = ([self.stay(self.WIDE, seed=seed, tokens={"buffs": buffs}, meadow=Buffed, home=True)
                            for seed in range(2)] for buffs in (False, True))
        for was, w in zip(plain, by_buffs):
            self.assertEqual((was.failed, w.failed), (None, None))
            self.assertLess(w.out, 0.5)
            self.assertGreater(len(w.cells), 0.85 * len(was.cells))
            self.assertNotIn("by_buffs", self.said(was, "tokens")[0])
            self.assertRegex(self.said(w, "tokens")[0]["by_buffs"], r"^[1-9]\d* others gone to, \d+ left$")
            self.assertEqual(self.said(was, "tokens_by_buffs"), [])
            self.assertTrue(1 <= len(self.said(w, "tokens_by_buffs")) <= 1 + w.clock.now() / SAY_S)

    def test_bubbles_while_the_pop_star_is_on(self):
        """In a stay for pollen more of them burst than by chance, and the pattern goes on; in any other stay none is gone to."""
        shares, cells = [], []
        for pollen in (False, True):
            def prepare(world, ctx, pollen=pollen):
                world.task.pollen = pollen
            burst = blown = often = 0
            for seed in range(3):
                w = self.stay(self.WIDE, seed=seed, tokens={"buffs": True}, meadow=Starry, prepare=prepare, home=True)
                self.assertIsNone(w.failed)
                self.assertLess(w.out, 0.5)
                said = self.said(w, "tokens")[0]
                self.assertEqual(("pop_stars" in said, "bubble" in said["kinds"]), (pollen, pollen))
                burst, blown, often = burst + w.burst, blown + w.blown, often + len(w.cells)
            shares.append(burst / blown)
            cells.append(often)
        self.assertGreater(shares[1], 1.25 * shares[0])
        self.assertGreater(cells[1], 0.85 * cells[0])

    def test_no_way_for_a_boost_that_is_full_and_fresh(self):
        """Nothing but Blue Boost, and the bar says all the time that it is full and has just come."""
        class Full(Buffed):
            KINDS, gap = ("blue_boost",), 4.0

            def buffs_seen(self, t):
                return ({"blue_boost": Buff(10, 15.0)},)
        ways = []
        for buffs in (False, True):
            w = self.stay(tokens={"buffs": buffs}, meadow=Full, home=True)
            ways.append(self.said(w, "tokens")[0]["tiles"])
        self.assertLess(ways[1], 0.5 * ways[0])

    def test_flowers_that_look_like_tokens(self):
        w = self.stay(world={"flowers": ((-3, 5), (4, -4), (8, 0)), "gap": 1e6})
        said = self.said(w, "tokens")[0]
        self.assertLess(said["tiles"], 0.28 * w.tiles)
        self.assertEqual((w.failed, w.out), (None, 0))

    def test_steps_far_off_and_few_glimpses(self):
        for seed in range(3):
            w = self.stay(self.WIDE, seed=seed, seen=0.12, delay=(0.2, 0.9))
            self.assertIsNone(w.failed)
            self.assertLess(w.out, 1.0)

    def test_the_camera_looks_down_for_the_rounds_only(self):
        w = self.stay(home=True, minutes=3, setup={"minutes": 3})
        self.assertEqual([(i["view"], i["why"]) for i in self.said(w, "camera")],
                         [("overhead", "gathering"), ("level", "leaving")])
        self.assertEqual((w.tilt, w.sight.overhead, w.task.above), (0, False, False))
        self.assertGreater(w.films[0].seen, 50)  # of 520; by chance 60 to 290
        self.assertLess(max(abs(v) for end in self.ends(w) for v in end), 4)

    def test_one_line_at_the_end(self):
        w = self.stay(home=True, minutes=3, setup={"minutes": 3})
        said, = self.said(w, "tokens")
        self.assertEqual(set(said), {"seen", "gone_to", "on_the_way", "tiles", "kinds"})
        self.assertGreater(said["seen"], said["gone_to"])
        self.assertGreater(said["gone_to"], 10)

    def test_the_camera_without_tokens(self):
        w = self.stay(tokens=0)
        self.assertEqual((w.failed, self.said(w, "tokens"), w.films[0].often), (None, [], False))
        self.assertEqual([i["view"] for i in self.said(w, "camera")], ["overhead", "level"])
        self.assertGreater(w.films[0].seen, 50)

    def test_nothing_seen_from_above(self):
        w = self.stay(minutes=12, world={"blind": True}, seen=0.5)
        self.assertIsNone(w.failed)
        said = [i["view"] for i in self.said(w, "camera")]
        self.assertEqual(said[:4], ["overhead", "level", "overhead", "level"])
        self.assertLessEqual(len(said), 6)  # each time it waits longer
        self.assertIn("isn't seen", self.said(w, "camera")[1]["why"])
        self.assertEqual(self.said(w, "sprinkler")[2:], [])  # no search, as it shows at once with the camera level
        self.assertLess(w.out, 1)
        self.assertGreater(LEVEL_S, 3 * BLIND_S)

    def test_after_a_failure_it_is_level(self):
        w = self.stay(facts={"fields": lambda t: (t // 6 * 6, ["Mushroom" if t // 6 * 6 < 60 else "Sunflower"])})
        self.assertIn("landed in Sunflower", w.failed)
        self.assertEqual((w.tilt, w.sight.overhead, w.held), (0, False, set()))

    def test_no_key_after_a_stop(self):
        def prepare(world, ctx):
            sleep = world.clock.sleep

            def later(s):
                sleep(s)
                if world.clock.now() > 40:
                    ctx.controller.stop.set()
            world.clock.sleep = later
        w = self.stay(prepare=prepare)
        self.assertEqual((w.tilt, w.sight.overhead), (TILT_UP, False))
        self.assertLess(w.tilts[-1][0], 40)

    def test_not_while_the_crab_is_watched_for(self):
        def prepare(world, ctx):
            world.task.watch_for_crab = lambda ctx: setattr(world.task, "steps", types.SimpleNamespace(place=NOWHERE))
            world.task.watch_no_more = lambda ctx: setattr(world.task, "steps", None)
        w = self.stay(prepare=prepare, minutes=2)
        self.assertEqual((self.said(w, "camera"), w.tilt), ([], 0))

    def test_no_pictures_any_more(self):
        def prepare(world, ctx):
            films = ctx.lookout

            def lookout():
                film = films()
                film.asleep = lambda: world.clock.now() > 60
                return film
            ctx.lookout = lookout
        w = self.stay(prepare=prepare)
        self.assertIsNone(w.failed)
        self.assertEqual([i["view"] for i in self.said(w, "camera")], ["overhead", "level"])
        self.assertEqual(w.tilt, 0)

    def test_a_built_in_pattern(self):
        w = self.stay(field="Blue Flower", setup={"pattern": "snake"})
        b = self.stay(field="Blue Flower", setup={"pattern": "snake"}, above=False)
        self.assertEqual((w.failed, w.out), (None, 0))
        self.assertGreater(len(w.got) / len(w.came), 1.2 * len(b.got) / len(b.came))

    def test_without_it_nothing_changes(self):
        """The same keys at the same times as from a task that was never told of any of it."""
        def keys(**kw):
            pressed = []

            def prepare(world, ctx):
                for name in ("key_down", "key_up"):
                    real = getattr(world, name)
                    setattr(world, name, lambda key, real=real, name=name: (
                        pressed.append((round(world.clock.now(), 6), name, key)), real(key)))
            if kw:
                self.stay(self.WIDE, minutes=3, prepare=prepare, **kw)
            else:
                looks.filmed(self.settings("Mushroom", self.WIDE), "Mushroom", 3, prepare=prepare)
            return pressed
        old = keys()
        self.assertGreater(len(old), 100)
        self.assertEqual(keys(above=False, world={"gap": 1e6}), old)

    # those of the base class are about looks while it stands
    for _name in [n for n in dir(test_leash.Gathering) if n.startswith("test_")]:
        locals()[_name] = None
    del _name


class Level(unittest.TestCase):
    def test_off_unless_asked_for(self):
        task = GatherTask("Rose", "gtf_rose", field_info={"length": 30, "width": 20})
        self.assertEqual((task.overhead, task.tokens, task.above, task.course), (False, None, False, None))

    def test_pictures_come_more_often_with_tokens(self):
        self.assertLess(lo.OFTEN, lo.EVERY / 2)
        self.assertLess(lo.HURRY, lo.OFTEN)


class Eyes(unittest.TestCase):
    def test_tokens_are_looked_for_only_from_above(self):
        from bss.macro import live
        looked = []
        module = types.SimpleNamespace(
            find=lambda frame, menu_open, turn: looked.append((frame, menu_open, turn)) or ["token"], TURNS=3)
        sight = types.SimpleNamespace(places=lambda frame: ["place"], menu_open=True, overhead=False)
        haste = types.SimpleNamespace(read=lambda frame: (0, False))
        with mock.patch.object(live, "ScreenDriver", lambda: types.SimpleNamespace(game_frame=lambda: "frame")), \
                mock.patch.dict("sys.modules", {"bss.macro.tokens": module}):
            look = live.field_eyes(sight, haste)
            self.assertEqual((look(), looked), ((["place"], (0, False), []), []))
            sight.overhead = True
            self.assertEqual((look(), looked), ((["place"], (0, False), ["token"]), [("frame", True, 0)]))
            for _ in range(3):  # the kinds that take turns
                look()
            self.assertEqual([turn for *_, turn in looked], [0, 1, 2, 0])


if __name__ == "__main__":
    unittest.main()
