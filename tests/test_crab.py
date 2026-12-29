"""The Coconut Crab: known from pictures of 2026-12-23, when it killed the character 27 seconds after that had come into
the Coconut field, and whole stays of a pretend character, which has to be out of that field within seconds whatever it
is doing when the crab comes. And what it does for the two hours after."""

import functools
import math
import random
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend
from bss.core.png import load_png
from bss.macro import crab, live
from bss.macro import settings as st
from bss.macro.ahk import AhkPattern, Hands
from bss.macro.crab import AGAIN_S, AWAY_S, Crab, CrabWatch, hurt_in, left_alone, tag_in, way_out
from bss.macro.died import DeathWatch, Died
from bss.macro.dryrun import route_names
from bss.macro.engine import Engine, Task, TaskFailed, load_fields
from bss.macro.errands import DispenserTask
from bss.macro.middle import Found
from bss.macro.movement import ZOOM_STEPS, Walker
from bss.macro.quests import Quest, parse_objective
from bss.macro.routes import RouteRunner, load_route
from bss.macro.session import HoneyMeter, Tally
from bss.macro.tasks import RotationTask
from tests import test_leash
from tests import test_walking_looks as looks
from tests.test_gather_watch import Watch as Menu
from tests.test_leash import World, gather

PICTURES = Path(__file__).parent / "pictures"
# Where these parts were in the pictures of 1920x1009
AT = {"crab_far": (696, 172), "crab_icons": (112, 100), "crab_close": (340, 84), "puffshroom": (996, 324),
      "aphid": (770, 272), "health_full": (1770, 0), "health_green": (1770, 0), "health_orange": (1770, 0),
      "health_gone": (1770, 0)}
SKY = (55, 106, 153)


@functools.lru_cache(maxsize=None)
def part(name):
    return load_png(PICTURES / f"{name}.png")


def paste(data, w, h, piece, x, y):
    """piece into the bytes of a picture w wide; what lies outside of it is left out."""
    seen = piece.crop(max(0, -x), max(0, -y), w - max(0, x), h - max(0, y))
    for r in range(seen.height):
        at = ((max(0, y) + r) * w + max(0, x)) * 4
        data[at:at + seen.width * 4] = seen.bgra[r * seen.width * 4:(r + 1) * seen.width * 4]


def screen(*names, moved=(0, 0)):
    """A whole picture with nothing in it but these parts of recorded ones."""
    w, h = 1920, 1009
    data = bytearray(Frame.solid(w, h, SKY).bgra)
    for name in names:
        paste(data, w, h, part(name), AT[name][0] + moved[0], AT[name][1] + moved[1])
    return Frame(w, h, bytes(data))


class Tag(unittest.TestCase):
    def test_from_far_from_close_and_under_the_icons(self):
        """The game's own icons lay half transparent over the brown bar once: only its last lines were as always."""
        for name, bar in (("crab_far", (703, 211)), ("crab_icons", (124, 163)), ("crab_close", (352, 135))):
            x, y = tag_in(screen(name))
            self.assertEqual(x, bar[0], name)
            self.assertAlmostEqual(y, bar[1], delta=2, msg=name)

    def test_wherever_it_is(self):
        for moved in ((-703, 0), (-730, -172), (1108, 779), (1150, 300), (1, 1), (2, 2), (3, 0)):
            self.assertIsNotNone(tag_in(screen("crab_far", moved=moved)), moved)

    def test_a_puffshroom_has_a_time_bar_too(self):
        """They can grow in any field. This one was almost done: hardly any dark green was left in its bar."""
        self.assertIsNone(tag_in(screen("puffshroom")))
        self.assertIsNotNone(tag_in(screen("puffshroom", "crab_far")))

    def test_an_aphid_has_a_time_bar_too(self):
        """A small mob that goes after half a minute; this one was in Pine Tree on 2026-12-23. Its two bars touch."""
        self.assertIsNone(tag_in(screen("aphid")))
        self.assertIsNotNone(tag_in(screen("aphid", "crab_far")))

    def test_the_games_red_question_mark_over_its_bar(self):
        """As over a Mondo Chick's: red and white make pink, and a Puffshroom is known by its pink flower."""
        self.assertIsNotNone(tag_in(screen("crab_far").with_rect(745, 207, 18, 18, (240, 160, 170))))

    def test_a_mob_without_a_time_bar(self):
        no_time = screen("crab_far").with_rect(696, 190, 108, 17, SKY)
        self.assertIsNone(tag_in(no_time))

    def test_the_bars_have_to_begin_at_the_same_place(self):
        """Something brown above any mob's bar: a cliff, a wall."""
        for x, w in ((690, 114), (712, 90)):
            wall = screen("crab_far").with_rect(696, 190, 108, 17, SKY).with_rect(x, 192, w, 13, (157, 114, 73))
            self.assertIsNone(tag_in(wall), x)

    def test_nothing_there(self):
        green = (31, 231, 68)
        for frame in (screen(), screen("health_green"), Frame.solid(3, 2, green), Frame.solid(400, 90, green)):
            self.assertIsNone(tag_in(frame))


class Health(unittest.TestCase):
    def test_its_own_bar_is_there_while_some_is_lost(self):
        self.assertTrue(hurt_in(screen("health_green")))
        self.assertTrue(hurt_in(screen("health_orange")))
        self.assertFalse(hurt_in(screen("health_full")))
        self.assertFalse(hurt_in(screen()))

    def test_the_bar_of_who_is_dead_already_is_empty(self):
        self.assertFalse(hurt_in(screen("health_gone")))

    def test_a_picture_too_small_for_it(self):
        self.assertFalse(hurt_in(part("health_green")))


class Watching(unittest.TestCase):
    def setUp(self):
        self.clock, self.said = FakeClock(100), []
        self.watch = CrabWatch(None, log=lambda e, **i: self.said.append((e, i)), now=self.clock.now)
        self.keys = RecordingBackend(self.clock)
        self.c = Controller(self.keys, self.clock, threading.Event())
        self.c.interrupt = self.watch.check
        self.ctx = types.SimpleNamespace(crabs=self.watch)

    def begin(self):
        self.watch.begin(crab.Steps(self.c, lambda: 27.0, 4))

    def test_its_tag_is_enough_and_every_key_is_let_go(self):
        self.begin()
        self.c.down("w", "lmb")
        self.c.wait(1)
        self.watch.look(screen("crab_far"))
        with self.assertRaises(Crab):
            self.c.wait(5)
        self.assertEqual((self.clock.now(), self.c.held), (101, set()))
        (event, info), = self.said
        self.assertEqual((event, info["field"], info["sign"], info["hours"]), ("crab", "Coconut", "its tag", 2))
        self.assertEqual(info["message"], "the Coconut Crab is here: leaving, and staying away for 2 hours")

    def test_health_lost_twice_in_a_row_is_enough(self):
        """Its tag can be out of sight: the camera looked the other way in two of the ten pictures."""
        self.begin()
        for names, there in ((("health_green",), False), ((), False), (("health_green",), False),
                             (("health_orange",), True)):
            self.watch.look(screen(*names))
            self.assertEqual(self.watch.there, there)
        self.assertEqual(self.said[0][1]["sign"], "health is being lost")

    def test_no_picture_is_no_sign(self):
        self.begin()
        for _ in range(3):
            self.watch.look(screen("health_green"))
            self.watch.look(None)
        self.assertFalse(self.watch.there)

    def test_told_again_when_nobody_dealt_with_it(self):
        self.begin()
        self.watch.look(screen("crab_far"))
        with self.assertRaises(Crab):
            self.c.wait(1)
        self.c.wait(AGAIN_S - 0.1)  # time to turn the camera back
        with self.assertRaises(Crab):
            self.c.wait(1)
        self.watch.end()
        self.c.wait(60)
        self.assertEqual(len(self.said), 1)

    def test_it_was_faster(self):
        """Who has died needn't run from anything any more, so that is what a run hears first."""
        deaths = DeathWatch(None, now=self.clock.now)
        live.wire_watches(types.SimpleNamespace(controller=self.c), deaths, self.watch, None)
        self.begin()
        self.watch.look(screen("crab_far"))
        deaths.look(lambda: True)
        for first in (Died, Crab):
            with self.assertRaises(first):
                self.c.wait(1)

    def test_only_in_its_field(self):
        self.watch.look(screen("crab_far"))
        self.begin()
        self.watch.end()
        self.watch.look(screen("crab_far"))
        self.c.wait(5)
        self.assertEqual((self.said, left_alone(self.ctx)), ([], set()))

    def test_the_field_is_left_alone_for_two_hours(self):
        self.assertEqual(left_alone(types.SimpleNamespace()), set())  # a dry run has no watch
        self.begin()
        self.assertEqual(left_alone(self.ctx), set())
        self.watch.look(screen("crab_far"))
        self.watch.end()
        self.assertEqual(left_alone(self.ctx), {"Coconut"})
        self.clock.sleep(AWAY_S - 1)
        self.assertEqual(left_alone(self.ctx), {"Coconut"})
        self.clock.sleep(1)
        self.assertEqual(left_alone(self.ctx), set())
        self.begin()  # and there it is again
        self.watch.look(screen("crab_far"))
        self.assertEqual((left_alone(self.ctx), len(self.said)), ({"Coconut"}, 2))

    def test_its_thread(self):
        looked, failed, seen = [], [], threading.Event()

        def make():
            def grab():
                if not failed:
                    failed.append(1)
                    raise OSError("no picture")
                looked.append(1)
                return screen("crab_far")
            return grab
        with mock.patch.object(crab, "EVERY", 0.01):
            with CrabWatch(make, log=lambda e, **i: seen.set()) as watch:
                self.assertFalse(seen.wait(0.1))
                self.assertEqual((looked, failed), ([], []))  # not there: no picture is taken
                watch.begin(crab.Steps(self.c, lambda: 27.0, 4))
                self.assertTrue(seen.wait(5))
                with self.assertRaises(Crab):
                    watch.check()
            self.assertFalse(watch._thread.is_alive())

    def test_the_one_a_run_makes(self):
        """live.run itself needs the game. All that it does about the crab is in these, and every stay further down goes
        by the wires as well."""
        self.assertLessEqual({"CrabWatch", "crab_eyes", "wire_watches"}, set(live.run.__wrapped__.__code__.co_names))
        seen, game = threading.Event(), types.SimpleNamespace(game_frame=lambda: screen("crab_far"))
        with mock.patch.object(crab, "EVERY", 0.01), mock.patch.object(live, "ScreenDriver", lambda: game), \
                CrabWatch(live.crab_eyes, log=lambda e, **i: seen.set()) as watch:
            watch.begin(crab.Steps(self.c, lambda: 27.0, 4))
            self.assertTrue(seen.wait(5))


class Even(random.Random):
    """No step errors and no Haste in tests.test_leash's World."""

    def gauss(self, mu=0.0, sigma=1.0):
        return mu

    def choice(self, seq):
        return seq[0]


class Counting(unittest.TestCase):
    """Where the character stands, at any moment."""

    def rig(self, turn=-4, view=4):
        clock = FakeClock()
        self.world = World(clock, (99, 99), (0.0, 0.0), turn, Even(1))
        self.c = Controller(self.world, clock, threading.Event())
        self.told = None
        self.steps = crab.Steps(self.c, lambda: 27.0, view, told=lambda: self.told)
        self.c.interrupt = self.steps.tick
        self.walker = Walker(self.c, lambda: 27.0)

    def right(self, delta=0.01):
        self.world.advance()
        for counted, true in zip(self.steps.place, (self.world.x, self.world.y)):
            self.assertAlmostEqual(counted, true, delta=delta)
        self.assertEqual((self.steps.turned - 4) % 8, self.world.turn % 8)

    def test_whole_and_broken_off_steps_with_the_camera_turned(self):
        self.rig()
        rng = random.Random(5)
        for _ in range(30):
            self.walker.rotate(rng.randint(-3, 3))
            self.c.wait(0.1)
            keys = rng.choice(("w", "a", "s", "d", "wa", "sd", "ws"))
            self.c.down(*keys)
            self.c.wait(rng.uniform(0, 2))
            self.right()  # in the middle of it
            self.c.wait(0.3)
            self.c.up(keys[0])
            self.c.wait(0.2)
            self.c.release_all()
            self.right()
        self.assertGreater(math.hypot(*self.steps.place), 3)

    def test_a_turn_broken_off_half_way(self):
        self.rig()
        real, self.steps.tick = self.steps.tick, None

        def tick():
            real()
            if self.steps.turned == 3:
                raise Crab
        self.c.interrupt = tick
        with self.assertRaises(Crab):
            self.walker.rotate(4)
        self.assertEqual((self.steps.turned, self.world.turn), (3, -1))

    def test_a_turn_right_after_another(self):
        """The same key again with no moment in between: when a round ends with a turn, the turn back begins with it."""
        self.rig()
        for _ in range(3):
            AhkPattern("Loop 4 {\nnm_Walk(1, FwdKey)\nnm_CameraRotation(\"Right\", 1)\n}").run(Hands(self.walker))
            self.right()

    def test_a_glimpse_of_the_sprinkler_puts_it_right(self):
        self.rig()
        self.walker.walk(4, "w")
        self.told = (1.0, -5.0)
        self.c.wait(0.1)
        self.assertEqual(self.steps.place, (1.0, -5.0))
        self.walker.walk(2, "w")  # not counted by the rounds yet: they do so at the step's end
        self.assertAlmostEqual(self.steps.place[1], -7.0, delta=0.01)
        self.told = (1.5, -6.5)
        self.c.wait(0.1)
        self.assertEqual(self.steps.place, (1.5, -6.5))


class Coconut(looks.Filmed):
    """The field as the pictures of two ways home show it (2026-12-22 and -23): at its right side a giant coconut, over
    whose side one gets onto a lane two tiles up; at that lane's near end a jump leads out. Hedges and walls elsewhere,
    but the near side is open left of x = 2: whoever goes over it falls. place: in tiles from the end of the way in, on
    the arrival view."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.began, self.way = self.turn, 1 if self.turn else -1  # a built-in pattern's world lies the other way round
        self.keys, self.lane, self.left, self.fell = [], False, None, False
        self.let_go = {}  # key -> when it last came up

    @property
    def place(self):
        return self.way * self.x - 2.5, self.way * self.y + 0.5

    @place.setter
    def place(self, at):
        self.x, self.y = self.way * (at[0] + 2.5), self.way * (at[1] - 0.5)

    def check(self):
        self.advance()  # at every wait of the controller

    def advance(self):
        was = self.place
        super().advance()
        if self.left is None and self.place != was:
            self.place = self.ground(was, *self.place)

    def ground(self, was, x, y):
        if self.lane:
            return min(max(x, 12.5), 14.0), max(y, -9.7)
        if math.dist((x, y), (12.7, 0.9)) < 3.9:
            x = was[0] + 0.6 * (x - was[0])  # uphill
            if x <= was[0] or not -2.4 < y < 4:
                return was
            self.lane = x > 12
        self.fell = self.fell or y < -10 and x < 2.2
        return min(max(x, -17.5), 12.5), min(max(y, -10.0), 11.0)

    def key_down(self, key):
        super().key_down(key)
        self.keys.append((self.clock.now(), key))
        if key == "space" and self.lane and self.place[1] < -9:
            self.left = self.clock.now()

    def key_up(self, key):
        super().key_up(key)
        self.let_go[key] = self.clock.now()


def corner(name):
    """A small picture with that part of a recorded one at its top right."""
    data = bytearray(Frame.solid(200, 40, SKY).bgra)
    paste(data, 200, 40, part(name), 50, 0)
    return Frame(200, 40, bytes(data))


class Field(unittest.TestCase):
    # Rounds with the camera turned and tilted; 23 seconds each
    ROUND = "Loop 3 {\nnm_CameraRotation(\"Right\", 2)\nnm_CameraRotation(\"Up\", 2)\nnm_Walk(6, FwdKey)\n" \
            "nm_Walk(9, RightKey)\nnm_Walk(6, BackKey)\nnm_Walk(9, LeftKey)\nSleep(3000)\n}\n" \
            "nm_CameraRotation(\"Left\", 6)\nnm_CameraRotation(\"Down\", 6)"

    def settings(self, text=ROUND, field="Coconut", **setup):
        return test_leash.Gathering.settings(self, field, text, **setup)

    def stay(self, comes=math.inf, settings=None, shows=part("crab_far"), minutes=2, lookout=True, field="Coconut",
             watched=True, prepare=None, **kw):
        """A whole stay in which the crab shows from `comes` on, in seconds from the end of the way in."""
        def ready(world, ctx):
            world.ctx, world.times = ctx, []
            crabs = CrabWatch(None, log=ctx.log, now=world.clock.now)
            world.next, world.looked, world.noticed = comes % crab.EVERY if comes < math.inf else 0.0, 0, None

            def interrupt():
                now = world.clock.now()
                if crabs.steps and now >= world.next:
                    while now >= world.next:
                        world.next += crab.EVERY
                    world.looked += 1
                    crabs.look(shows if now >= comes else part("puffshroom"))
                    if crabs.there and world.noticed is None:
                        world.noticed, world.at, world.counted = now, world.place, crabs.steps.place
                check()
            if watched:
                world.hide = lambda: None
                live.wire_watches(ctx, DeathWatch(None, log=ctx.log, now=world.clock.now), crabs, lambda: world.hide())
                check, ctx.controller.interrupt = ctx.controller.interrupt, interrupt
            log = ctx.log
            ctx.log = lambda e, **i: world.times.append((world.clock.now(), e)) or log(e, **i)
            runner = RouteRunner(ctx.controller, ctx.walker, lambda name: True, hive_slot=3)
            ctx.runner.run = lambda name, *part: None if name.startswith("gtf") else runner.run(name, *part)
            if not lookout:
                world.looks = []
                look, once = world.look, world.once
                ctx.sprinkler = types.SimpleNamespace(
                    look=lambda *a: world.looks.append(world.clock.now()) or look(*a),
                    once=lambda *a: world.looks.append(world.clock.now()) or once(*a))
            if prepare:
                prepare(world, ctx)
        settings, world = settings or self.settings(), Coconut if field == "Coconut" else looks.Filmed
        if lookout:
            with mock.patch.object(looks, "Filmed", world):
                return looks.filmed(settings, field, minutes, prepare=ready, home=True, **kw)
        with mock.patch.object(test_leash, "World", world):
            return gather(settings, field, minutes, prepare=ready, home=True, **kw)

    def out_of_it(self, w, within=9.0):
        """What has to be true whenever it came."""
        self.assertIsNone(w.failed)
        self.assertLess(w.left - w.noticed, within)
        self.assertFalse(w.fell)
        after = {key for t, key in w.keys if t > w.noticed}
        self.assertFalse(after & {"1", "lmb"}, "no sprinkler any more, and the tool is left alone")
        self.assertEqual([t for t in w.looks if t > w.noticed], [], "nothing is looked for any more")
        self.assertEqual((w.held, w.tilt, (w.turn - w.began) % 8), (set(), 0, 0))
        state = w.ctx.state
        self.assertEqual((state["where"], state["field_here"], state["turned"], state["need_convert"]),
                         ("hive", None, 0, True))
        said = [e for e, _i in w.events]
        self.assertEqual((said.count("crab"), said[-1]), (1, "home"))
        self.assertEqual({"fail", "warn", "gathered"} & set(said), set())
        self.assertFalse(w.ctx.crabs.steps)


class WayOut(Field):
    def flight(self, at, wrong=(0.0, 0.0), seed=0):
        """The crab comes while the character stands there, counted that much wrong."""
        def prepare(world, ctx):
            def stand(ctx):
                world.place = at
                world.task.steps.place = at[0] + wrong[0], at[1] + wrong[1]
                ctx.controller.wait(60)
            world.task.gather = stand
        return self.stay(0, self.done, lookout=False, prepare=prepare, seed=seed)

    def setUp(self):
        self.done = self.settings()

    def test_from_everywhere_in_the_field(self):
        errors = (0.0, 0.0), (1.5, 1.5), (-1.5, 1.5), (0.0, 0.0), (1.5, -1.5), (-1.5, -1.5)
        for i, (x, y) in enumerate((x, y) for x in (-17, -11, -6, -1, 4, 8) for y in (-9, -4, 0.5, 5, 10)):
            with self.subTest(at=(x, y), wrong=errors[i % 6]):
                self.out_of_it(self.flight((x, y), errors[i % 6], seed=i), within=10.2)

    def test_from_the_middle_and_from_the_end_of_the_way_in(self):
        for at in ((-2.5, 0.5), (0.0, 0.0)):
            self.assertLess(self.flight(at).left, 7.5)

    def test_never_nearer_to_the_crab_than_it_has_to(self):
        """The crab is at the back wall, 11 tiles ahead of where the way in ends."""
        for x, y in ((-16, 9), (-2.5, 0.5), (8, 6), (3, 10)):
            (keys, _tiles), *_rest = legs = way_out((x, y))
            self.assertFalse(any("s" in keys for keys, _t in legs))
            self.assertEqual("w" in keys or "d" in keys, y > 1, (x, y))
        self.assertEqual(way_out((-2.5, 0.5)), [(("a",), crab.LANE + crab.SPARE + 2.5)])

    def test_the_way_home_still_goes_that_way(self):
        """flee walks the first steps of it by itself, and takes over at the one that jumps off."""
        steps = load_route(crab.WAY_HOME)["steps"]
        self.assertEqual(steps[0]["walk"]["keys"], ["a"])
        self.assertGreater(steps[0]["walk"]["tiles"], crab.LANE + 7)
        (_down, along), _tiles, (_down, jump) = steps[crab.JUMP]["keys"]["ops"][:3]
        self.assertEqual((crab.JUMP, along, jump), (1, "w", "space"))


class Stays(Field):
    def test_whenever_it_comes(self):
        """Level, zoomed out and turned (1.7 seconds from the end of the way in), the sprinkler goes in (at 2.5) and is
        looked at from beside it. From 6.3 on there are rounds, which turn and tilt the camera."""
        quiet = self.stay(minutes=1)
        placed, rounds = (next(t for t, key in quiet.keys if key == first) for first in ("1", "lmb"))
        turning = next(t for t, key in quiet.keys if key == "period")
        self.assertLess(turning + 0.5, placed)
        self.assertLess(placed + 3.1, rounds)
        moments = [0.0, 0.2, 0.45, 1.0] + [turning + s for s in (0, 0.05, 0.2, 0.3, 0.5)] + [placed - 0.1] + \
                  [placed + s for s in (0.4, 1.0, 1.6, 2.3, 3.1)] + \
                  [rounds + s for s in (0, 0.05, 0.1, 0.6, 1.4, 2.6, 3.5, 5.3, 7.1, 7.14, 7.8, 21.2, 21.4, 45.3, 72)]
        for i, comes in enumerate(moments):
            with self.subTest(comes=comes, lookout=i % 2):
                w = self.stay(comes, lookout=i % 2)
                self.assertLess(w.noticed - comes, 1.3)  # a good look at the sprinkler is not broken off
                self.out_of_it(w)
                self.assertEqual(w.presses, int(comes > placed))

    def test_while_the_camera_turns(self):
        """Its key is let go, and if the shorter way back goes on in that direction, it goes down again at once."""
        quiet = self.stay(minutes=1, lookout=False)
        begins = next(t for t, key in quiet.keys if key == "lmb")
        turns = [t for t, key in quiet.keys if key in ("period", "comma") and begins < t < begins + 23]
        self.assertEqual(len(turns), 11)  # one round, but for its first
        for comes in turns:
            with self.subTest(comes):
                self.out_of_it(self.stay(comes + 0.005, lookout=False))

    def test_a_built_in_pattern(self):
        for i, comes in enumerate((0.0, 0.2, 0.45, 1.0, 2.2, 3.5, 5.0, 9.1, 33.3, 71.0)):
            with self.subTest(comes=comes, lookout=i % 2):
                self.out_of_it(self.stay(comes, self.settings(None), lookout=i % 2, seed=i))

    def test_health_lost_with_its_tag_out_of_sight(self):
        w = self.stay(30, shows=corner("health_green"))
        self.assertAlmostEqual(w.noticed, 31, delta=0.1)  # at the second look
        self.out_of_it(w)

    def test_while_it_looks_for_the_middle(self):
        """As on 2026-12-23: the way in had ended 1.8 tiles beside where it should have, and the crab was there before
        the first look at the middle was over, for which the camera turns all the way round."""
        seen, before = [], 0

        def prepare(world, ctx):
            def look(field, turn, turned, counted, again, before):
                for _ in range(4):
                    turn(2)
                world.advance()
                seen.append(world.clock.now())
                return Found((-world.x, -world.y))
            ctx.field_sight = types.SimpleNamespace(look=look)
        quiet = self.stay(minutes=1, prepare=prepare, start=(-1.5, 1.0))
        begins, placed = (next(t for t, key in quiet.keys if key == first) for first in ("period", "1"))
        looked = seen[0]
        moments = [begins + (looked - begins) * i / 5 for i in range(5)] + \
                  [looked + (placed - looked) * i / 5 for i in range(1, 5)]
        for i, comes in enumerate(moments):
            with self.subTest(i):
                del seen[:]
                w = self.stay(comes, prepare=prepare, start=(-1.5, 1.0), lookout=i % 2)
                self.out_of_it(w)
                self.assertEqual(w.presses, 0)
                before += not seen
                if seen:
                    self.assertLess(math.dist(w.counted, w.at), 0.5)  # and from then on it knows better
        self.assertEqual(before, 5)

    def test_after_a_middle_that_was_not_there(self):
        """The first look is sure of itself but wrong. The next one, from where that led, isn't, and so is the count."""
        looks = []

        def prepare(world, ctx):
            looks.clear()

            def look(field, turn, turned, counted, again, before):
                world.advance()
                looks.append(world.clock.now())
                return Found((-6.0, -4.0) if len(looks) == 1 else (-world.x, -world.y))
            ctx.field_sight = types.SimpleNamespace(look=look)
        self.stay(prepare=prepare, minutes=1)
        for comes in [looks[1] + 0.1 + i for i in range(3)]:
            w = self.stay(comes, prepare=prepare)
            self.assertLess(math.dist(w.counted, w.at), 1)
            self.assertLess(w.left - w.noticed, 9)

    def test_after_looks_that_were_not_sure(self):
        """The character goes to the likeliest place. Where the steps had it before is as far off as the way in was."""
        def prepare(world, ctx):
            ctx.field_sight = types.SimpleNamespace(look=lambda *_a: Found((-world.x, -world.y), "more than one place fits"))
        for start in ((-9, -3), (6, 5)):
            quiet = self.stay(minutes=1, prepare=prepare, start=start)
            placed = next(t for t, key in quiet.keys if key == "1")
            w = self.stay(placed + 0.3, prepare=prepare, start=start)
            self.assertLess(math.dist(w.counted, w.at), 1)
            self.assertLess(w.left - w.noticed, 9)

    def test_late_in_a_long_stay(self):
        """Every step is a little off. The rounds put that right by the sprinkler: by its steps alone the character would
        be taken to be 3 to 5 tiles from where it is by then, and run past the lane."""
        for seed, settings in ((4, self.settings()), (7, self.settings()), (3, self.settings(None))):
            w = self.stay(200, settings, minutes=5, seed=seed)
            self.assertLess(math.dist(w.counted, w.at), 1.6)
            self.out_of_it(w)

    def test_a_pattern_that_had_zoomed_in(self):
        """The way home is found by pictures from all the way out."""
        w = self.stay(12, self.settings("send \"{\" ZoomIn \" 3}\"\n" + self.ROUND))
        self.out_of_it(w)
        zooms = [(t, key) for t, key in w.keys if key in "io"]
        self.assertEqual("".join(key for _t, key in zooms)[-10:], "iii" + "o" * ZOOM_STEPS)  # a step for each press
        self.assertGreater(zooms[-1][0], w.left)

    def test_while_it_searches_the_sprinkler(self):
        quiet = self.stay(seen=0.0, lookout=False)
        begins = next(t for t, key in quiet.keys if key == "o" and t > 40)  # it zooms out first
        self.assertIn("sprinkler", [e for t, e in quiet.times if t > begins])
        for after in (0.5, 1.2, 2.5, 4.0, 6.0):
            w = self.stay(begins + after, seen=0.0, lookout=False)
            self.out_of_it(w)

    def test_on_the_way_to_where_the_way_home_begins(self):
        quiet = self.stay(seen=0.6)
        done = next(t for t, e in quiet.times if e == "gathered")
        w = self.stay(done + 0.1, seen=0.6)
        self.assertAlmostEqual(w.noticed, done + 0.1, delta=0.1)
        self.assertLess(w.left - w.noticed, 9)
        self.assertEqual([e for e, _i in w.events][-3:], ["looks", "crab", "home"])
        w = self.stay(quiet.left - 5, seen=0.6)  # that way has begun, and there is no quicker one
        self.assertIsNone(w.noticed)
        self.assertEqual((w.keys, w.left), (quiet.keys, quiet.left))

    def test_while_the_honey_is_read(self):
        """A run does that at the end of every stay, before the way home: three looks at the counter."""
        def prepare(world, ctx):
            log = ctx.log

            def say(event, **info):
                log(event, **info)
                if event == "gathered":
                    live.take_honey(ctx, HoneyMeter(), 0.0, event)
            ctx.log = say
        read = next(t for t, e in self.stay(prepare=prepare).times if e == "honey")
        w = self.stay(read - 0.3, prepare=prepare)
        self.assertAlmostEqual(w.noticed, read - 0.3, delta=0.1)
        self.assertEqual({"warn", "honey"} & {e for e, _i in w.events}, set())
        self.assertLess(w.left - w.noticed, 9)

    def with_menu(self, comes, **kw):
        """A stay with the quest menu open, and with nothing seen of the objective being done."""
        def prepare(world, ctx):
            world.menu = world.task.watch = Menu(world.clock, lambda: world.held)
        return self.stay(comes, prepare=prepare, **kw)

    def test_the_quest_menu_is_closed_once_it_is_out(self):
        for comes in (3.0, 9.0, 14.2, 30.0):
            w = self.with_menu(comes)
            self.out_of_it(w)
            opened = [t for name, t, _held in w.menu.calls if name in ("open", "again")]
            closed = [(t >= w.left, held) for name, t, held in w.menu.calls if name == "close" and t > w.noticed]
            self.assertEqual((closed, len(opened)), ([(True, set())], int(comes > 5)))
            self.assertFalse(w.ctx.sprinkler.menu_open)

    def test_while_the_whole_menu_is_read(self):
        """Without a watch of its own a quest has the menu opened, read and closed again every 3 minutes."""
        def prepare(world, ctx):
            world.menu = []

            def check(ctx):
                world.menu.append("open")
                ctx.controller.wait(4)
                self.fail("this was to be broken off")

            def hide():
                world.menu.append((world.clock.now() >= world.left, world.held))
            world.task.check, world.task.check_s, world.hide = check, 20, hide
        quiet = next(t for t, key in self.stay().keys if t > 27)  # the round's end after 20 s of rounds
        w = self.stay(quiet + 1.5, prepare=prepare)
        self.out_of_it(w)
        self.assertEqual(w.menu, ["open", (True, set())])

    def test_while_the_menu_is_closed_because_something_else_went_wrong(self):
        """The feed had named another field for a while, and so the stay had failed. Closing the menu takes seconds."""
        def prepare(world, ctx):
            world.menu = world.task.watch = Menu(world.clock, lambda: world.held)
            close, told = world.menu.close, world.task.told

            def astray(ctx):
                if world.clock.now() > 20 and not world.astray:
                    world.astray = world.clock.now()
                    raise TaskFailed("landed in Pepper, not Coconut")
                return told(ctx)
            world.astray, world.task.told = None, astray
            world.menu.close = lambda: ctx.controller.wait(1.5) or close()
        astray = self.stay(minutes=1, prepare=prepare).astray
        for after in (0.3, 0.8, 1.3):
            w = self.stay(astray + after, prepare=prepare)
            self.assertTrue(w.astray)
            self.out_of_it(w)
            self.assertEqual(w.menu.names, ["open", "drop", "close"])

    def test_when_the_menu_does_not_close(self):
        def prepare(world, ctx):
            def hide():
                raise OSError("no picture")
            world.hide = hide
        w = self.stay(8, prepare=prepare)
        self.assertEqual([i["message"] for e, i in w.events if e == "warn"],
                         ["quest menu not closed (OSError: no picture)"])
        self.assertEqual(w.ctx.state["where"], "hive")

    def test_dying_all_the_same(self):
        """On the way out, and with the menu being closed: on from the hive, as ever."""
        for after in (0.5, 3.0, 8.0):
            def prepare(world, ctx):
                check = ctx.controller.interrupt

                def interrupt():
                    dead = world.noticed is not None and world.clock.now() > world.noticed + after
                    if dead and not world.died:
                        world.died = True
                        ctx.deaths.look(lambda: True)
                    check()
                world.died, ctx.controller.interrupt = False, interrupt
                ctx.detect = type("Detect", (), {"value": lambda s, n: 5.0, "__call__": lambda s, name:
                                                 name == "hive_banner" and world.died})()
            w = self.stay(20, prepare=prepare)
            said = [e for e, _i in w.events]
            self.assertEqual((said[-1], w.events[-1][1]["how"], said.count("died")), ("home", "after_death", 1))
            self.assertNotIn("fail", said)
            self.assertEqual((w.ctx.state["where"], w.ctx.state["need_convert"], w.held), ("hive", True, set()))
            self.assertEqual(left_alone(w.ctx), {"Coconut"})

    def test_stopped_on_the_way_out(self):
        """Roblox isn't in front any more: no click, and no more keys."""
        def prepare(world, ctx):
            world.menu = world.task.watch = Menu(world.clock, lambda: world.held)
            world.hide = lambda: self.fail("a click into another window")
            check = ctx.controller.interrupt

            def interrupt():
                if world.noticed is not None and world.clock.now() > world.noticed + 2:
                    ctx.controller.stop.set()
                check()
            ctx.controller.interrupt = interrupt
        w = self.stay(20, prepare=prepare)
        self.assertEqual((w.left, w.held, w.menu.names[-1]), (None, set(), "drop"))
        self.assertLess(w.clock.now(), 22.2)


class WithoutIt(Field):
    def test_nothing_changes(self):
        """No key more, and none a moment later."""
        for settings in (self.settings(), self.settings(None)):
            for lookout in (True, False):
                a, b = (self.stay(settings=settings, lookout=lookout, watched=watched) for watched in (True, False))
                self.assertEqual((a.keys, a.clock.now()), (b.keys, b.clock.now()))
                self.assertGreater(a.looked, 100)
                self.assertEqual((b.looked, a.noticed), (0, None))
                self.assertEqual([e for e, _i in a.events], [e for e, _i in b.events])

    def test_in_any_other_field_nobody_looks(self):
        settings = self.settings(field="Pumpkin")
        a, b = (self.stay(0, settings, field="Pumpkin", watched=watched, minutes=1) for watched in (True, False))
        self.assertEqual((a.looked, a.noticed, a.task.steps), (0, None, None))
        self.assertEqual((a.tiles, a.clock.now()), (b.tiles, b.clock.now()))


class TwoHours(Field):
    """What it does after that."""

    def setUp(self):
        self.enterContext(mock.patch.object(live, "gather_task", self.gather_task))
        self.clock, self.said, self.went, self.crabs_there = FakeClock(), [], [], True
        c = Controller(RecordingBackend(self.clock), self.clock, threading.Event())
        self.ctx = types.SimpleNamespace(state={}, log=lambda e, **i: self.said.append((e, i)), controller=c,
                                         errands=types.SimpleNamespace(keep_mobs=lambda times: None),
                                         now=self.clock.now, crabs=CrabWatch(None, now=self.clock.now))

    def gather_task(self, settings, field, *_names, check=None, stay=None, click=True, **_kw):
        def run(ctx):
            self.went.append(field)
            if field == "Coconut" and self.crabs_there:
                ctx.crabs.until = self.clock.now() + AWAY_S  # the watch saw it, and the stay ended like any other
            self.clock.sleep(600)
        return types.SimpleNamespace(field=field, name=f"gather {field}", max_s=600, run=run, check=check, check_s=180,
                                     stay=stay, click=click, ready=lambda ctx: not ctx.state.get("need_convert"))

    def task(self, read=None, **settings):
        settings = {**st.DEFAULTS, **settings}
        self.gather = self.gather_task(settings, settings["field"])
        return live.make_tasks(self.ctx, settings, self.gather, (), load_fields(), read, click="as told")[-1]

    def runs(self, task, times):
        del self.went[:]
        for _ in range(times):
            task.run(self.ctx)
        return self.went

    def quests(self, *fields):
        """One for each of these fields, a little further on with every look at them."""
        def read(only=None):
            looks.append(1)
            return [Quest("Black Bear", f"Pollen {i}", [parse_objective(
                f"Collect 900 Pollen from the {f} Field. {len(looks)}/900")]) for i, f in enumerate(fields)]
        looks = []
        return read

    def test_fields_in_turn(self):
        task = self.task(rotation=["Coconut", "Clover", "Rose"])
        self.assertEqual(self.runs(task, 6), ["Coconut", "Clover", "Rose", "Clover", "Rose", "Clover"])
        self.assertEqual([i["field"] for e, i in self.said if e == "turn"], self.went)
        self.clock.sleep(AWAY_S)
        self.crabs_there = False  # beaten meanwhile
        self.assertEqual(self.runs(task, 4), ["Rose", "Coconut", "Clover", "Rose"])

    def test_the_next_quest(self):
        task = self.task(self.quests("Coconut", "Rose"), mode="quests", quest_order="list")
        self.assertEqual(self.runs(task, 4), ["Coconut", "Rose", "Rose", "Rose"])
        self.assertEqual(self.ctx.state["quest_blocked"], {"Coconut"})
        self.clock.sleep(AWAY_S)
        self.assertEqual(self.runs(task, 2), ["Coconut", "Rose"])

    def test_nothing_to_do_for_a_quest(self):
        for rotation, instead in ((["Coconut", "Clover"], "Clover"), ([], "Pumpkin"), (["Rose"], "Rose")):
            task = self.task(self.quests(), mode="quests", field="Coconut", rotation=rotation)
            self.assertEqual(self.runs(task, 3), ["Coconut", instead, instead])
            self.assertEqual([i["field"] for e, i in self.said if e == "quest"][-2:], [instead] * 2)
            self.clock.sleep(AWAY_S)

    def test_no_stay_without_progress_and_no_failure(self):
        """Two of those in a row, and an objective is set aside for an hour; two failures, and a field is."""
        same = [Quest("Black Bear", "Pollen", [parse_objective("Collect 900 Pollen from the Coconut Field. 5/900")])]
        task = self.task(lambda only=None: same, mode="quests")
        for _ in range(5):
            self.assertEqual(self.runs(task, 1), ["Coconut"])
            self.clock.sleep(AWAY_S)
        self.assertEqual((task.stays, task.field_failures), ({}, {}))
        self.crabs_there = False
        self.assertEqual(self.runs(task, 4), ["Coconut"] * 3 + [st.DEFAULTS["field"]])  # the third: nothing else to do

    def test_one_field_for_the_whole_run(self):
        task = self.task(field="Coconut")
        self.assertEqual((task.name, self.runs(task, 2)), ("gather Coconut", ["Coconut", "Pumpkin"]))
        self.assertEqual([i["field"] for e, i in self.said if e == "turn"], ["Pumpkin"])
        self.assertEqual((task.meanwhile.stay, task.meanwhile.click), (True, "as told"))  # as in the field of the run
        self.ctx.state["need_convert"] = True
        self.assertFalse(task.ready(self.ctx))
        leave = task.meanwhile.check  # asked every 3 minutes there
        self.clock.sleep(AWAY_S - 1201)
        self.assertIsNone(leave(self.ctx))
        self.clock.sleep(1)
        self.assertEqual(leave(self.ctx), "back to Coconut")
        self.assertEqual(self.runs(task, 2), ["Coconut", "Pumpkin"])
        self.assertIs(self.task(field="Rose"), self.gather)

    def test_a_dispenser_calls_it_home_from_there_too(self):
        self.ctx.errands.due = lambda name, now: name in due
        due, dispensers = set(), {**st.DEFAULTS["dispensers"], "ant_pass": True}
        task = self.task(field="Coconut", dispensers=dispensers)
        self.runs(task, 1)
        self.assertEqual((self.gather.check(self.ctx), task.meanwhile.check(self.ctx)), (None, None))
        due.add("ant_pass")
        self.assertEqual({self.gather.check(self.ctx), task.meanwhile.check(self.ctx)}, {"ant pass dispenser is ready"})
        # Asked sooner after the last one, it would walk home and find that nobody collects the next one yet
        self.assertGreater(min(self.gather.check_s, task.meanwhile.check_s), DispenserTask.cooldown_s)

    def test_through_the_engine(self):
        """As in a run: it converts, and the next field is another one. Nothing has failed."""
        class Convert(Task):
            name, priority = "convert", 10

            def ready(self, ctx):
                return ctx.state.get("need_convert")

            def run(self, ctx):
                self.at = ctx.state["where"]
                ctx.state["need_convert"] = False
        convert, clover = Convert(), self.gather_task({}, "Clover")

        def prepare(world, ctx):
            stay, ctx.events = world.task, world.events
            engine = Engine(ctx, [convert, RotationTask([stay, clover])], log=ctx.log,
                            recover=lambda ctx: self.fail("there is nothing to recover from"))
            world.task = types.SimpleNamespace(run=lambda ctx: engine.run(max_tasks=4))
        w = self.stay(12, prepare=prepare)
        self.assertEqual([i["task"] for e, i in w.events if e == "start"],
                         ["fields in turn", "convert", "fields in turn", "fields in turn"])
        self.assertEqual((convert.at, self.went), ("hive", ["Clover", "Clover"]))
        self.assertNotIn("fail", [e for e, _i in w.events])
        w.ctx.events = Tally()
        for e, i in w.events:
            w.ctx.events.add(0, e, i)
        summary = live.run_summary(w.ctx, types.SimpleNamespace(summary=dict), "Coconut + Clover", 600)
        self.assertEqual((summary["events"]["crab"], summary["events"]["home_wf_coconut"]), (1, 1))


class StandIn(unittest.TestCase):
    def test_a_pattern_that_was_deleted(self):
        """Pumpkin's set-up named one, and a run in Coconut alone did not start any more."""
        said, ways, fields = [], route_names(), load_fields()
        ctx = types.SimpleNamespace(state={}, log=lambda e, **i: said.append((e, i["message"])))
        for mode in ("field", "quests"):
            settings = {**st.DEFAULTS, "mode": mode, "field": "Coconut", "fields": {"Pumpkin": {"pattern": "Deleted"}}}
            gather = live.gather_task(settings, "Coconut", ways, fields)
            task = live.make_tasks(ctx, settings, gather, ways, fields, None)[-1]
            instead = task.meanwhile if mode == "field" else task.make_gather(task.meanwhile, 10, None, None)
            self.assertEqual((instead.field, instead.pattern), ("Pumpkin", st.FieldSetup().pattern))
        self.assertEqual(said, [("warn", "Pumpkin: no pattern called 'Deleted'; import it first. Until then it is the "
                                         "built-in snake there")] * 2)
