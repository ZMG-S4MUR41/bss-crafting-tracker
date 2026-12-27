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
from bss.macro.course import AGAIN_S, ASIDE, FORGET_S, MISSED, PURSE, Course, rejoin, way, worth
from bss.macro.leash import MARGIN, WalkingHands
from bss.macro.movement import TILT_UP
from bss.macro.sprinkler import spin
from bss.macro.tasks import BLIND_S, LEVEL_S, GatherTask
from tests import test_leash, test_walking_looks as looks

Token = namedtuple("Token", "kind x y sure")  # as tokens.Token
NOWHERE = (0.0, 0.0)


def anywhere(_place):
    return True


class Worth(unittest.TestCase):
    def order(self, hive, *kinds, wish=None):
        return sorted(kinds, key=lambda kind: -worth(kind, hive, wish))

    def test_a_blue_hive(self):
        kinds = ["link", "blue", "ticket", "blueberry", "honey", "white", "red"]
        self.assertEqual(self.order("blue", *reversed(kinds)), kinds)
        for kind in ("morph", "gumdrop", "ticket"):
            self.assertGreater(worth(kind, "blue", None), worth("honey", "blue", None))
        self.assertGreater(worth("red", "blue", None), 0)

    def test_other_hives(self):
        self.assertEqual(self.order("red", "blue", "honey", "red", "link"), ["link", "red", "honey", "blue"])
        self.assertEqual(self.order("white", "red", "honey", "white"), ["white", "honey", "red"])
        self.assertEqual(worth("blue", "mixed", None), worth("red", "mixed", None))

    def test_what_a_quest_needs_comes_before_everything_else(self):
        self.assertEqual(self.order("blue", "link", "strawberry", "red", wish={"red", "strawberry"}),
                         ["strawberry", "red", "link"])
        # however far away it is
        self.assertGreater(worth("red", "blue", {"red"}) - PURSE / 2.5, worth("link", "blue", None))

    def test_a_finer_kind_is_worth_what_its_group_is(self):
        for kind, group in (("frog", "blue"), ("blue_bomb", "blue"), ("blue_boost", "blue"), ("red_boost", "red"),
                            ("focus", "white")):
            for hive in ("blue", "red", "white", "mixed"):
                self.assertEqual(worth(kind, hive, None), worth(group, hive, None))
                self.assertEqual(worth(kind, hive, {group}), worth(group, hive, {group}))
        self.assertGreater(worth("frog", "blue", {"frog"}), worth("blue_bomb", "blue", {"frog"}))  # a quest may name one

    def test_a_kind_nobody_knows(self):
        self.assertEqual(worth("new", "blue", None), worth("other", "blue", None))


class Choice(unittest.TestCase):
    def setUp(self):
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
        self.see(("honey", (0.8, 0)), ("blue", (0, 7)))
        self.assertEqual(self.next(), (0.8, 0))

    def test_red_only_where_nothing_else_is(self):
        self.see(("red", (0.5, 0.5)))
        self.assertEqual(self.next(), (0.5, 0.5))
        self.see(("red", (0.5, 0.5)), ("honey", (2, 0)))
        self.assertEqual(self.next(), (2, 0))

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


class Stay(test_leash.Gathering):
    """Whole gathers. LAP comes back to where it begins; WIDE is as wide as the field."""
    LAP = "nm_Walk(4, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nloop 2 {\nnm_Walk(3, BackKey)\n" \
          "nm_Walk(8, RightKey)\nnm_Walk(3, BackKey)\nnm_Walk(8, LeftKey)\n}\nnm_Walk(6, FwdKey)\nnm_Walk(4, RightKey)"

    def stay(self, text=None, minutes=6, field="Mushroom", above=True, tokens=None, prepare=None, world=None, facts=None,
             setup=None, **kw):
        kind = type("World", (Meadow,), world or {})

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
            self.assertLess(self.off(*stays[0]), self.off(*stays[1]) + 0.1)  # a round ends where it did before

    def test_what_a_quest_wants_comes_first(self):
        shares = []
        for wish in (None, {"red"}):
            got = came = 0
            for seed in range(3):
                w = self.stay(seed=seed, tokens={"wish": wish})
                got, came = got + sum(t[0] == "red" for t in w.got), came + sum(t[0] == "red" for t in w.came)
            shares.append(got / came)
        self.assertGreater(shares[1], 1.3 * shares[0])

    def test_flowers_that_look_like_tokens(self):
        w = self.stay(world={"flowers": ((-3, 5), (4, -4), (8, 0)), "gap": 1e6})
        said = self.said(w, "tokens")[0]
        self.assertLess(said["tiles"], 0.25 * w.tiles)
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
        self.assertGreater(w.films[0].seen, 100)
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
        module = types.SimpleNamespace(find=lambda frame, menu_open: looked.append((frame, menu_open)) or ["token"])
        sight = types.SimpleNamespace(places=lambda frame: ["place"], menu_open=True, overhead=False)
        haste = types.SimpleNamespace(read=lambda frame: (0, False))
        with mock.patch.object(live, "ScreenDriver", lambda: types.SimpleNamespace(game_frame=lambda: "frame")), \
                mock.patch.dict("sys.modules", {"bss.macro.tokens": module}):
            look = live.field_eyes(sight, haste)
            self.assertEqual((look(), looked), ((["place"], (0, False), []), []))
            sight.overhead = True
            self.assertEqual((look(), looked), ((["place"], (0, False), ["token"]), [("frame", True)]))


if __name__ == "__main__":
    unittest.main()
