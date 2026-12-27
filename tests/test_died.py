"""The character dies: noticed from recorded pictures of 2026-12-23, whatever was being done stops, and it goes on from
the hive. And how late the pictures of a stay are."""

import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend
from bss.core.png import load_png
from bss.macro import died, errands, live, lookout, tasks
from bss.macro.died import AGAIN_S, IGNORE_S, DeathWatch, Died
from bss.macro.engine import Engine, Task
from bss.macro.routes import RouteFailed
from tests import test_leash
from tests import test_walking_looks as looks
from tests.test_leash import World

PICTURES = Path(__file__).parent / "pictures"
# What the reader made of them
READ = {"died_dark": ["ou died! our ees mus recover a the Ive", "You died! Your bees must recover at the hive."],
        "died_hive": ["@ You died! Your bees must recover at the hive."],
        "died_reset": ["You died! Your bees must recover at the hive."],
        "feed_honey": ["+1,354 Honey (from Pumpkin Patch)", "+1 Treat (from Cactus Field)"]}


def screen(name):
    """A whole picture with nothing in it but that part of a recorded one."""
    part = load_png(PICTURES / f"{name}.png")
    w, h = 1920, 1009
    x, y = int(w * died.FEED[0]), int(h * died.FEED[1])
    data = bytearray(Frame.solid(w, h, (70, 160, 80)).bgra)
    for r in range(part.height):
        at = ((y + r) * w + x) * 4
        data[at:at + part.width * 4] = part.bgra[r * part.width * 4:(r + 1) * part.width * 4]
    return Frame(w, h, bytes(data))


def wide(test):
    """Settings with a pattern as wide as the field in Mushroom."""
    return test_leash.Gathering.settings(test, "Mushroom", test_leash.Gathering.WIDE)


class Message(unittest.TestCase):
    def read(self, name, bag_empty=True, lines=None):
        self.reads = 0

        def ocr(crop, masks):
            self.reads += 1
            return {"lines": [{"text": t} for t in (READ[name] if lines is None else lines)]}
        return died.shows_death(screen(name), bag_empty, ocr)

    def test_in_the_dark_and_at_the_hive(self):
        for name in ("died_dark", "died_hive", "died_reset"):
            self.assertTrue(self.read(name), name)
            self.assertTrue(self.read(name, bag_empty=None), name)
            self.assertTrue(self.read(name, lines=READ[name][:1]), name)  # with the letters it lost

    def test_other_messages(self):
        self.assertFalse(self.read("feed_honey"))
        self.assertEqual(self.reads, 1)

    def test_nothing_is_read_with_something_in_the_bag_or_an_empty_feed(self):
        self.assertFalse(self.read("died_hive", bag_empty=False))
        self.assertEqual(self.reads, 0)
        self.assertFalse(died.shows_death(Frame.solid(1920, 1009, (70, 160, 80)), True, self.fail))
        self.assertFalse(died.shows_death(None, True, self.fail))


class Look(unittest.TestCase):
    def test_the_one_a_run_makes(self):
        for name, dead in (("died_hive", True), ("feed_honey", False)):
            game = types.SimpleNamespace(game_frame=lambda name=name: screen(name))
            with mock.patch.object(live, "ScreenDriver", lambda: game):
                look = live.death_look(lambda crop, masks: {"lines": [{"text": t} for t in READ[name]]}, FakeClock())
            self.assertEqual(look(), dead)


class Watch(unittest.TestCase):
    def setUp(self):
        self.clock, self.said = FakeClock(100), []
        self.watch = DeathWatch(None, log=lambda e, **i: self.said.append(e), now=self.clock.now)
        self.keys = RecordingBackend(self.clock)
        self.c = Controller(self.keys, self.clock, threading.Event())
        self.c.interrupt = self.watch.check

    def test_a_held_walk_ends_with_every_key_let_go(self):
        self.c.down("w")
        self.watch.look(lambda: True)
        with self.assertRaises(Died):
            self.c.wait(5)
        self.assertEqual((self.c.held, self.keys.events[-1][1:], self.said), (set(), ("w", "up"), ["died"]))

    def test_told_again_when_nobody_dealt_with_it(self):
        self.watch.look(lambda: True)
        with self.assertRaises(Died):
            self.c.wait(1)
        self.c.wait(AGAIN_S - 1)  # time to let go of things and close a menu
        with self.assertRaises(Died):
            self.c.wait(2)
        self.assertEqual(self.said, ["died"])

    def test_an_expected_one_and_what_is_left_of_its_message(self):
        with self.watch.quiet():
            self.watch.look(lambda: True)
            self.c.wait(1)
        self.watch.look(lambda: True)
        self.assertEqual((self.watch.died, self.said), (False, []))
        self.clock.sleep(IGNORE_S)
        self.watch.look(lambda: True)
        self.assertTrue(self.watch.died)

    def test_a_look_that_was_on_when_a_reset_began(self):
        def slow():
            self.watch.busy += 1
            return True
        self.watch.look(slow)
        self.assertFalse(self.watch.died)

    def test_its_thread(self):
        with mock.patch.object(died, "EVERY", 0.01):
            seen, tries = threading.Event(), []

            def make():
                def look():
                    tries.append(1)
                    if len(tries) == 1:
                        raise OSError("no picture")
                    return True
                return look
            with DeathWatch(make, log=lambda e, **i: seen.set()) as watch:
                self.assertTrue(seen.wait(5))
            self.assertFalse(watch._thread.is_alive())


class Rig(unittest.TestCase):
    """A pretend way home on which the character dies; it comes back at the hive after a while."""

    def rig(self, dies_at=20.0, back_after=5.0, on_pad=True, clear=True):
        clock, self.ran, self.events = FakeClock(100), [], []
        self.clock = clock
        c = Controller(RecordingBackend(clock), clock, threading.Event())
        watch = DeathWatch(None, log=lambda e, **i: self.events.append((e, i)), now=clock.now)
        self.dead = None

        def interrupt():
            if self.dead is None and clock.now() - 100 >= dies_at:
                self.dead = clock.now()
            if self.dead is not None and clock.now() - self.dead < 8:  # as long as the message is there
                watch.look(lambda: True)
            watch.check()
        c.interrupt = interrupt

        def run(name):
            self.ran.append((round(clock.now() - 100), name))
            if name == "orient_at_hive":
                if not clear:
                    raise RouteFailed(name, 2, {"orient": {}}, "retry", "not clear")
            elif name.startswith("wf_"):
                for _ in range(300):
                    c.wait(1)

        def detect(name):
            back = self.dead is not None and clock.now() - self.dead >= back_after
            return name == "hive_banner" and on_pad and back
        self.ctx = types.SimpleNamespace(
            state={"where": "field", "field_here": "Pumpkin", "turned": 4}, controller=c, deaths=watch, detect=detect,
            log=lambda e, **i: self.events.append((e, i)), field_here=lambda: "Pumpkin",
            walker=types.SimpleNamespace(rotate=lambda n: None, walk=lambda *a: None, level=lambda: None),
            runner=types.SimpleNamespace(run=run))
        return self.ctx


class WayHome(Rig):
    def test_it_goes_on_from_the_hive(self):
        ctx = self.rig()
        self.assertEqual(tasks.walk_home(ctx, bag=6.8), "already")
        self.assertEqual([name for _t, name in self.ran], ["wf_pumpkin", "orient_at_hive"])
        self.assertLess(self.ran[-1][0], 30)  # not after five minutes; and not before it is back
        self.assertGreaterEqual(self.ran[-1][0], 25)
        self.assertEqual((ctx.state["where"], ctx.state["field_here"], ctx.state["turned"], ctx.state["facing_unknown"]),
                         ("hive", None, 0, False))
        self.assertEqual([e for e, _i in self.events], ["died", "home"])
        self.assertEqual(self.events[1][1]["how"], "after_death")
        ctx.controller.wait(60)  # and that was all

    def test_beside_the_pad_it_lines_up_and_does_not_ask_the_feed(self):
        ctx, asked = self.rig(on_pad=False), []
        ctx.walker.zoom_out = lambda: None
        ctx.hive_sight = types.SimpleNamespace(way=lambda turn, near: asked.append(near) or 0)
        self.assertEqual(tasks.walk_home(ctx), "home_approach")
        self.assertEqual([name for _t, name in self.ran], ["wf_pumpkin", "home_approach"])
        self.assertEqual(asked, [False])  # the pad wasn't seen, so one view that looks like the hives isn't enough

    def test_not_back_in_time_a_dark_view_is_not_believed(self):
        """Its pad was never seen, so it may still be in the field: one way can be as dark there as inside the hive."""
        ctx = self.rig(on_pad=False)
        self.assertEqual(tasks.walk_home(ctx), "reset")
        self.assertEqual([name for _t, name in self.ran], ["wf_pumpkin", "reset_to_hive"])

    def test_a_reset_only_when_the_direction_cannot_be_told(self):
        ctx = self.rig(on_pad=False, clear=False)
        self.assertEqual(tasks.walk_home(ctx), "reset")
        self.assertEqual(self.ran[-1][1], "reset_to_hive")
        self.assertFalse({name for _t, name in self.ran} & {"home_approach", "leave_alcove"})

    def test_a_task_that_ends_with_it_goes_on_from_the_hive_too(self):
        ctx = self.rig()

        class Out(Task):
            def run(self, ctx):
                ctx.controller.wait(300)
        Engine(ctx, [Out()], recover=tasks.recover, log=ctx.log).run(max_tasks=1)
        self.assertEqual([name for _t, name in self.ran], ["orient_at_hive"])
        self.assertEqual([e for e, _i in self.events], ["start", "died", "fail", "home", "end"])
        self.assertEqual(ctx.state["where"], "hive")

    def test_on_the_way_home_from_an_errand(self):
        ctx = self.rig()
        with mock.patch.object(errands, "places", lambda: {"glue": {"home": "wf_glue"}}):
            errands.go_home(ctx, "glue", arrived=True)
        self.assertEqual([name for _t, name in self.ran], ["wf_glue", "orient_at_hive"])
        self.assertEqual(ctx.state["where"], "hive")

    def test_where_dying_is_part_of_it(self):
        ctx = self.rig(dies_at=0)

        def run(name):
            ctx.controller.wait(5)
        ctx.runner.run = run
        tasks.reset_to_hive(ctx)
        ctx.controller.wait(IGNORE_S + 5)
        self.assertEqual(self.events, [])
        for work in (errands.fight, tasks.after_death, live.back_in_game, live.find_slot_at_start,
                     live.face_the_routes_way):
            self.assertTrue(hasattr(work, "__wrapped__"), work.__name__)


class Stay(unittest.TestCase):
    def test_a_stay_ends_with_it(self):
        def prepare(world, ctx):
            watch = DeathWatch(None, now=world.clock.now)
            world.ctx, world.at, self.world = ctx, None, world

            def interrupt():
                if world.clock.now() > 90:
                    watch.look(lambda: True)
                try:
                    watch.check()
                except Died:
                    world.at = world.at or world.clock.now()
                    raise
            ctx.deaths, ctx.controller.interrupt = watch, interrupt
        with self.assertRaises(Died):
            looks.filmed(wide(self), "Mushroom", 6, prepare=prepare)
        self.assertLess(self.world.at, 90.1)
        self.assertEqual(self.world.held, set())
        self.assertTrue(self.world.films[0].stopped)


class LatePictures(unittest.TestCase):
    """Lookout.late is what LATE is corrected by, so it has to say what is true."""

    def logged(self, late):
        def advance(self):
            film = self.film
            while film and not film.stopped and film.next <= self.clock.now():
                t, real = film.next, self.clock
                film.next = t + (0.3 if film.hurry else film.every)
                self.clock = types.SimpleNamespace(now=lambda: t)
                place = World.once(self, (0, 0), 1e9)
                self.clock = real
                film.queue.append((t + late + 0.2, (t + late, [place] if place else [], 0, [])))  # shows it as it was at t
            World.advance(self)
        said = []
        with mock.patch.object(looks.Filmed, "advance", advance):
            for seed in range(4):  # its steps are off by luck, some by more
                lags = sorted(looks.filmed(wide(self), "Mushroom", 4, seen=0.7, seed=seed).films[0].lags)
                self.assertGreater(len(lags), 40)
                said.append(lags[len(lags) // 2])
        return sum(said) / len(said)

    def test_above_0_means_later_than_reckoned(self):
        said = [self.logged(late) for late in (-0.1, 0.0, 0.1, 0.17)]
        self.assertLess(said[0], -0.05)
        self.assertAlmostEqual(said[1], 0, delta=0.015)
        self.assertGreater(said[2], 0.05)
        self.assertGreater(said[3], said[2] + 0.02)  # and says so when it is a good deal

    def test_what_two_stays_in_the_game_said_is_made_up_for(self):
        self.assertAlmostEqual(lookout.LATE, 0.035 + (0.092 + 0.107) / 2, delta=0.02)
        out = lookout.Lookout(lambda: lambda: ([], 0, []), lambda: lambda name: None)
        out._stop.wait = lambda s: out._stop.set()
        out.now = lambda: 50.0
        out._look()
        self.assertEqual(out.pictures[0][0], 50.0 - lookout.LATE)


if __name__ == "__main__":
    unittest.main()
