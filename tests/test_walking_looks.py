"""Looks while the character walks: the count put right by pictures of a moment ago, hands that never stand still for a
look, the threads that take the pictures, and whole gathers of tests.test_leash's pretend character with all of it."""

import math
import random
import statistics
import threading
import time
import types
import unittest
from unittest import mock

from bss.core.contracts import Controller, FakeClock, RecordingBackend, StopRequested
from bss.macro import leash
from bss.macro import lookout as lo
from bss.macro.ahk import AhkPattern, Hands, LeaveRound
from bss.macro.buffs import LiveSpeed
from bss.macro.leash import Leash, WalkingHands
from bss.macro.lookout import Lookout
from bss.macro.movement import TAP_S, TURN_S, SpeedModel, Walker
from bss.macro.sprinkler import SETTLED, Track, spin
from bss.macro.tasks import GatherTask
from tests import test_leash
from tests.test_leash import Gathering, World, gather

SPEED = 27 / 4  # tiles a second


class Film:
    """A Lookout in pretend time: a picture every now and then, looked through a while later; facts as told."""

    def __init__(self, now, every=0.8, delay=(0.1, 0.1), rng=None):
        self.now, self.every, self.delay, self.rng = now, every, delay, rng or random.Random(0)
        self.queue, self.facts, self.lags = [], {}, []
        self.hurry = self.often = self.doubtful = self.stopped = self.sleeping = False
        self.taken = self.seen = 0
        self.late = self.error = None
        self.next = now() + 0.3
        self.world, self.beside = None, 0.0  # beside: tiles something else in the sprinkler's colours is to its left

    @property
    def pictures(self):
        if self.world:
            self.world.advance()
        return [p for ready, p in self.queue if ready <= self.now()]

    def news(self):
        out, self.queue = self.pictures, [q for q in self.queue if q[0] > self.now()]
        return out

    def fact(self, name, newer_than=None, within=None):
        found = self.facts.get(name)
        found = found(self.now()) if found else None
        if not found or newer_than is not None and found[0] <= newer_than or \
                within is not None and self.now() - found[0] > within:
            return None
        return found

    def asleep(self):
        return self.sleeping

    def stop(self):
        self.stopped = True


class Filmed(World):
    """The pretend field with somebody taking pictures of it at the times the film wants them."""
    film = None

    def advance(self):
        film = self.film
        while film and not film.stopped and film.next <= self.clock.now():
            t, real = film.next, self.clock
            film.next = t + (0.3 if film.hurry else lo.OFTEN if film.often else film.every)
            self.clock = types.SimpleNamespace(now=lambda: t)
            place = self.filmed_place()  # brings the character to where it was at t
            tokens = self.tokens_seen()
            self.clock = real
            places = [(place[0] + film.beside, place[1])] if place else []
            film.queue.append((t + self.rng.uniform(*film.delay), (t, places, (0, False), tokens, *self.buffs_seen(t))))
        super().advance()

    def filmed_place(self):
        return World.once(self, (0, 0), 1e9)

    def tokens_seen(self):
        return []

    def buffs_seen(self, _t):
        return ()


def filmed(settings, field, minutes, facts=None, delay=(0.08, 0.3), prepare=None, **kw):
    """test_leash.gather with a lookout. facts: name -> time -> (when, what). The World gets films: one for each stay."""
    def ready(world, ctx):
        world.films, world.looks = [], []

        def lookout():
            film = Film(world.clock.now, delay=delay, rng=world.rng)
            film.facts = {"disconnected": lambda t: (t // 4 * 4, False), "bag": lambda t: (t // 2 * 2, 5.0),
                          "fields": lambda t: (t // 6 * 6, [field]), **(facts or {})}
            film.world = world
            world.film = film
            world.films.append(film)
            return film
        ctx.lookout = lookout
        look, once = world.look, world.once
        ctx.sprinkler = types.SimpleNamespace(
            look=lambda *a: world.looks.append(world.clock.now()) or look(*a),
            once=lambda *a: world.looks.append(world.clock.now()) or once(*a))
        if prepare:
            prepare(world, ctx)
    with mock.patch.object(test_leash, "World", Filmed):
        return gather(settings, field, minutes, prepare=ready, **kw)


class Turns(unittest.TestCase):
    def setUp(self):
        self.keys, self.clock = RecordingBackend(clock := FakeClock()), clock
        self.walker = Walker(Controller(self.keys, clock, threading.Event()), lambda: 27.0)

    def times(self):
        """(seconds down, seconds up before the next press) of every press."""
        events = self.keys.events
        downs, ups = ([e[0] for e in events if e[2] == way] for way in ("down", "up"))
        return [round(b - a, 4) for a, b in zip(downs, ups)], [round(b - a, 4) for a, b in zip(ups, downs[1:])]

    def test_a_press_lasts_a_whole_picture(self):
        self.assertGreaterEqual(TURN_S, 1 / 60)
        self.walker.rotate(3)
        self.walker.tilt(-2)
        down, _up = self.times()
        self.assertEqual(down, [TURN_S] * 5)

    def test_the_hands_turn_as_fast_and_back(self):
        h = Hands(self.walker)
        h.tap("period", 3)
        h.finish()
        down, up = self.times()
        self.assertEqual((down, up[:2], up[3:]), ([TURN_S] * 6, [TURN_S] * 2, [TURN_S] * 2))
        self.assertEqual(sum(e[1] == "comma" for e in self.keys.events), 6)  # three down, three up

    def test_one_number_makes_all_turns_slower(self):
        self.walker.turn_s = 0.05
        self.walker.rotate(2)
        Hands(self.walker).tap("comma", 1)
        self.assertEqual(self.times()[0], [0.05] * 3)

    def test_jumps_and_zooms_are_as_long_as_before(self):
        self.walker.jump()
        self.walker.zoom(1)
        Hands(self.walker).tap("o", 1)
        self.assertEqual(self.times()[0], [TAP_S] * 3)


class Haste(unittest.TestCase):
    def setUp(self):
        self.model = SpeedModel(base=27)
        self.speed = LiveSpeed(self.model, lambda: None, None, now=lambda: 0.0)

    def test_more_counts_at_once_and_from_between_the_two_pictures(self):
        self.assertIsNone(self.speed.noted((0, False), 10.0))
        times, since = self.speed.noted((5, False), 10.8)
        self.assertAlmostEqual(times, 1.5)
        self.assertAlmostEqual(since, 10.4)
        self.assertEqual(self.model.haste_stacks, 5)

    def test_less_only_at_the_second_look_and_not_right_after(self):
        self.speed.noted((5, False), 10.0)
        self.assertIsNone(self.speed.noted((0, False), 10.8))  # behind an effect?
        self.assertIsNone(self.speed.noted((0, False), 11.0))
        self.assertEqual(self.model.haste_stacks, 5)
        times, since = self.speed.noted((0, False), 11.6)
        self.assertAlmostEqual(times, 1 / 1.5)
        self.assertAlmostEqual(since, 10.4)

    def test_hidden_for_one_picture_changes_nothing(self):
        self.speed.noted((5, False), 10.0)
        self.assertEqual([self.speed.noted((n, False), t) for n, t in ((0, 10.8), (5, 11.6), (0, 12.4), (5, 13.2))], [None] * 4)

    def test_nothing_read(self):
        self.assertIsNone(self.speed.noted(None, 10.0))


class Pictures(unittest.TestCase):
    def setUp(self):
        self.track = Track(object())
        self.track.mark(0.0)

    def walk(self, keys, seconds, t):
        for i in range(round(seconds * 20)):
            self.track.moved(keys, SPEED / 20, t + (i + 1) / 20)

    def test_the_place_belongs_to_the_moment_of_the_picture(self):
        self.walk("w", 1.0, 0.0)
        self.assertTrue(self.track.take([(0.5, SPEED * 0.4 + 0.5)], 0.4))  # looked through 0.6 s later
        self.assertAlmostEqual(self.track.x, 0.5)
        self.assertAlmostEqual(self.track.y, SPEED + 0.5)
        self.assertEqual(self.track.last_seen, 0.4)

    def test_in_the_view_the_camera_had_then(self):
        self.walk("w", 1.0, 0.0)
        self.track.turned(2, 1.0, 1.1)
        self.walk("w", 1.0, 1.1)
        self.assertTrue(self.track.take([(0.0, SPEED * 0.8)], 0.8))
        self.assertTrue(self.track.take([spin((SPEED * 0.4, SPEED), -2)], 1.5))
        self.assertAlmostEqual(self.track.x, SPEED)
        self.assertAlmostEqual(self.track.y, SPEED)

    def test_not_while_the_camera_turned_or_was_tilted(self):
        self.walk("w", 1.0, 0.0)
        self.track.turned(1, 1.0, 1.1)
        self.assertFalse(self.track.take([(0.0, SPEED)], 1.05))
        self.track.tilt = 4
        self.track.camera_moved(0, 1.5, 1.6)
        self.assertFalse(self.track.take([(0.0, SPEED)], 2.0))
        self.assertIsNone(self.track.last_seen)

    def test_an_older_picture_than_the_last_good_one_says_nothing_new(self):
        self.walk("w", 1.0, 0.0)
        self.assertTrue(self.track.take([(0.0, SPEED * 0.8)], 0.8))
        self.assertFalse(self.track.take([(2.0, SPEED * 0.3)], 0.3))

    def test_far_off_only_at_the_second_picture_and_not_right_after_the_first(self):
        self.walk("w", 2.0, 0.0)
        self.assertFalse(self.track.take([(5.0, SPEED * 0.5)], 0.5))
        self.assertFalse(self.track.take([(5.0, SPEED * 0.8)], 0.8))
        self.assertTrue(self.track.take([(5.0, SPEED * 1.3)], 1.3))
        self.assertAlmostEqual(self.track.x, 5.0)

    def test_steps_counted_at_the_wrong_speed(self):
        self.walk("w", 2.0, 0.0)
        by = self.track.rescale(1.5, 1.0)
        self.assertAlmostEqual(by[1], SPEED * 0.5)
        self.assertAlmostEqual(self.track.y, SPEED * 2.5)
        self.assertAlmostEqual(self.track.since(1.5)[1], SPEED * 0.75)

    def test_a_glimpse_has_put_right_what_was_before_it(self):
        self.walk("w", 2.0, 0.0)
        self.track.take([(0.0, SPEED * 1.8)], 1.6)  # faster than counted
        self.assertAlmostEqual(self.track.rescale(1.5, 1.0)[1], SPEED * 0.2)


    def jump(self):
        self.walk("w", 1.0, 0.0)
        for t in (0.2, 0.9):  # 5 tiles beside the count: believed at the second one
            self.track.take([(5.0, SPEED * t)], t)
        self.assertAlmostEqual(self.track.maybe(1.0)[0], -5)

    def test_the_place_before_a_jump_is_given_up_when_the_sprinkler_never_shows_there(self):
        self.jump()
        for i in range(SETTLED):
            self.assertIsNotNone(self.track.maybe(1.0))
            self.track.mark(2.0 + i)
            self.track.take([self.track.place], 2.0 + i)
        self.assertIsNone(self.track.maybe(20.0))

    def test_and_kept_while_one_shows_there_too(self):
        self.jump()
        x, y = self.track.place
        for i in range(3 * SETTLED):
            self.track.mark(2.0 + i)
            self.track.take([(x, y), (x - 5, y)] if i % 4 == 0 else [(x, y)], 2.0 + i)
        self.assertAlmostEqual(self.track.maybe(30.0)[0], -5)

    def test_no_picture_from_before_a_walk_nobody_timed(self):
        for other in (lambda: self.track.moved(("w",), 3), lambda: self.track.turned(1), lambda: self.track.mark(None)):
            self.setUp()
            self.walk("w", 1.0, 0.0)
            other()
            self.track.mark(3.0)  # the next round begins
            self.assertFalse(self.track.take([(0.0, SPEED * 0.8)], 0.8))
            self.assertFalse(self.track.take([(0.0, SPEED)], 2.0))
            self.assertTrue(self.track.take([spin(self.track.place, -self.track.turn)], 3.1))


class MissedTurn(unittest.TestCase):
    """The camera was to turn and did not: the steps go 45 degrees beside where they are counted to."""

    def go(self, missed, legs=6):
        """The steps after it, a picture now and then. Returns the Track; self.at: where the character really is."""
        track, t = Track(object()), 0.0
        track.mark(t)
        self.at, real = (0.0, 0.0), 0

        def walk(keys, seconds):
            nonlocal t
            for _ in range(round(seconds * 20)):
                t += 0.05
                track.moved(keys, SPEED / 20, t)
                x, y = spin(tuple(v * SPEED / 20 for v in {"w": (0, 1), "d": (1, 0)}[keys]), real)
                self.at = self.at[0] + x, self.at[1] + y
            track.take([spin(self.at, -real)], t)
        walk("w", 1.0)
        track.turned(1, t, t + 0.04)
        t += 0.04
        real += 0 if missed else 1
        for i in range(legs):
            walk("dw"[i % 2], 0.7)
        return track

    def test_it_is_noticed(self):
        track = self.go(missed=True)
        self.assertEqual((track.turn_lost, track.turn), (1, 1))  # noticed, and nothing turned because of it

    def test_nothing_missed(self):
        track = self.go(missed=False)
        self.assertEqual((track.turn_lost, track.turn), (0, 1))
        self.assertLess(math.dist(track.place, self.at), 0.01)


class Walking(unittest.TestCase):
    def hands(self, half=(30.0, 30.0), leave=None):
        self.clock = FakeClock()
        self.keys = RecordingBackend(self.clock)
        self.c = Controller(self.keys, self.clock, threading.Event())
        self.track = Track(types.SimpleNamespace(once=self.stand, look=self.stand))
        self.stood = []
        self.track.last_seen = 0.0
        self.said, self.film = [], Film(self.clock.now)
        self.l = Leash(half, self.track, self.clock.now, say=lambda e, **i: self.said.append((e, i)))
        return WalkingHands(Walker(self.c, lambda: 27.0), self.track, self.l, leave, self.film)

    def stand(self, expected, drift):
        self.stood.append(self.c.held.copy())

    def test_a_long_stretch_without_letting_go(self):
        h = self.hands()
        for i in range(20):  # pictures that show nothing
            self.film.queue.append((i / 4, (i / 4, [], 0, [])))
        h.walk(25, "w")
        h.finish()
        self.assertEqual([e[1:] for e in self.keys.events], [("w", "down"), ("w", "up")])
        self.assertAlmostEqual(self.clock.now(), 25 / SPEED, delta=0.06)
        self.assertAlmostEqual(self.track.y, 25, delta=0.1)
        self.assertEqual((self.film.taken, self.stood), (15, []))

    def test_a_picture_on_the_way_does_not_change_the_length(self):
        h = self.hands()
        self.film.queue.append((1.0, (0.8, [(0.0, SPEED * 0.8 + 2)], (0, False), [])))  # two tiles further than counted
        h.walk(20, "w")
        h.finish()
        self.assertAlmostEqual(self.clock.now(), 20 / SPEED, delta=0.06)
        self.assertAlmostEqual(self.track.y, 22, delta=0.1)
        self.assertEqual(len(self.keys.events), 2)

    def test_seen_outside_it_goes_back_in_there_and_then(self):
        h = self.hands(half=(30.0, 10.0))
        self.film.queue.append((0.45, (0.3, [(0.0, 5 + SPEED * 0.3 + 2.9)], (0, False), [])))
        self.track.y = 5.0
        self.l.new_round()
        h.walk(8, "w")
        turned = next(t for t, key, way in self.keys.events if (key, way) == ("w", "up"))
        self.assertLess(turned, 0.5)  # as soon as the picture is there
        self.assertIn("s", [key for _t, key, way in self.keys.events if way == "down"])
        self.assertLess(self.track.y, 9)

    def test_one_step_runs_into_the_next(self):
        h = self.hands()
        AhkPattern("nm_Walk(4, FwdKey)\nSleep(20)\nnm_Walk(4, FwdKey, RightKey)\nSleep(35)\nnm_Walk(4, BackKey)").run(h)
        self.assertAlmostEqual(self.clock.now(), 12 / SPEED, delta=0.05)  # not a moment for the pauses
        self.assertEqual([e[1:] for e in self.keys.events],
                         [("w", "down"), ("d", "down"), ("w", "up"), ("d", "up"), ("s", "down"), ("s", "up")])
        self.assertAlmostEqual(self.track.x, 4 * 0.7071, delta=0.3)
        self.assertAlmostEqual(self.track.y, 4 * 0.7071, delta=0.3)

    def test_a_long_pause_stands_still(self):
        h = self.hands()
        AhkPattern("nm_Walk(4, FwdKey)\nSleep(700)\nnm_Walk(4, FwdKey)").run(h)
        self.assertEqual([e[1:] for e in self.keys.events], [("w", "down"), ("w", "up")] * 2)
        self.assertAlmostEqual(self.clock.now(), 8 / SPEED + 0.7, delta=0.05)

    def test_from_above_other_keys_do_for_a_turn(self):
        text = "\n".join(f"nm_CameraRotation(\"{way}\", {n})\nnm_Walk(5, FwdKey)\nnm_Walk(4, FwdKey, RightKey)"
                         for way, n in (("Right", 1), ("Left", 3), ("Right", 4), ("Left", 1)))
        places = []
        for above in (False, True):
            h = self.hands()
            h.above = above
            AhkPattern(text).run(h)
            places.append((self.track.place, self.clock.now()))
            self.assertEqual({"comma", "period"} & {key for _t, key, _way in self.keys.events},
                             set() if above else {"comma", "period"})
        self.assertLess(math.dist(places[0][0], places[1][0]), 0.6)
        self.assertLess(places[1][1], places[0][1] - 0.2)  # the turns' time

    def test_the_turns_count_without_pictures_too(self):
        h = self.hands()
        h.above, self.film.sleeping = True, True
        AhkPattern("nm_CameraRotation(\"Right\", 2)\nnm_Walk(5, FwdKey)").run(h)
        self.assertAlmostEqual(self.track.x, 5, delta=0.1)
        self.assertAlmostEqual(self.track.y, 0, delta=0.1)

    def test_no_step_for_next_to_nothing(self):
        h = self.hands()
        self.track.x = 0.15  # beside where the pattern wants to be
        h.walk(6, "w")
        h.finish()
        self.assertEqual({key for _t, key, _way in self.keys.events}, {"w"})

    def test_there_is_always_a_step_to_what_is_not_close_yet(self):
        h = self.hands()
        for i in range(2000):
            x, y = 0.3001 * math.cos(i / 300), 0.3001 * math.sin(i / 300)
            move = [v if abs(v) >= leash.CLOSE / 1.5 else 0.0 for v in (x, y)]
            self.assertTrue(h.leash.ways(move), (x, y))

    def test_a_reason_to_leave_lets_go_first(self):
        asked = []

        def leave():
            asked.append(self.clock.now())
            return "bag full" if self.clock.now() > 1 else None
        h = self.hands(leave=leave)
        self.film.queue.append((1.5, (1.4, [], (0, False), [])))
        with self.assertRaises(LeaveRound):
            h.walk(25, "w")
        self.assertEqual(self.c.held, set())
        self.assertLess(self.clock.now(), 1.6)

    def test_a_failure_lets_go_too(self):
        def leave():
            raise RuntimeError("landed elsewhere")
        h = self.hands(leave=leave)
        h.press(("w",))
        self.assertRaises(RuntimeError, h.may_leave)
        self.assertEqual(self.c.held, set())

    def test_no_pictures_any_more_stands_still_for_looks(self):
        h = self.hands()
        self.film.sleeping = True
        h.walk(25, "w")
        self.assertGreaterEqual(len(self.stood), 3)
        self.assertEqual(set(map(frozenset, self.stood)), {frozenset()})
        self.assertAlmostEqual(self.track.y, 25, delta=0.1)

    def test_time_between_two_stretches_counts_as_well(self):
        h = self.hands()
        h.down("w")
        h.cover(3)
        self.clock.sleep(0.2)  # the pattern works something out, or Windows is busy
        h.cover(3)
        h.up("w")
        self.assertAlmostEqual(self.clock.now(), 6 / SPEED, delta=0.01)
        self.assertAlmostEqual(self.track.y, 6, delta=0.05)

    def test_a_round_begins_where_the_last_one_ended(self):
        h = self.hands()
        self.track.x, self.track.y = 3.0, -5.0
        self.l.want, self.l.cut = [0.0, 0.0], [3.0, -5.0]  # tasks.GatherTask.begin_from
        h.walk(6, "w")
        h.walk(4, "a")
        h.finish()
        self.assertAlmostEqual(self.track.x, -4, delta=0.1)
        self.assertAlmostEqual(self.track.y, 6, delta=0.1)
        self.assertLess(self.clock.now(), (11 + 7 + 0.5) / SPEED)  # nothing there and back

    def test_the_camera_is_never_tilted(self):
        h = self.hands()
        AhkPattern("nm_CameraRotation(\"up\", 4)\nnm_Walk(3, FwdKey)").run(h)
        self.assertEqual({key for _t, key, _way in self.keys.events}, {"w"})
        self.assertEqual(self.track.tilt, 0)

    def test_after_a_missed_turn_it_turns_more_slowly(self):
        h = self.hands()
        self.track.turn_lost = 1
        h.heed()
        self.assertEqual((self.track.turn_lost, h.walker.turn_s, self.keys.events), (0, TAP_S, []))
        self.assertIn(("turn_lost", {"presses": 1}), self.said)


class RoundEnds(unittest.TestCase):
    """tasks.GatherTask.carry_on: where the last rounds left off short of where they are counted to."""

    def end(self, held_back, seen):
        """A round begun at 10 s ends at 30 s, the sprinkler last seen at `seen`. Returns where it is counted then."""
        clock = FakeClock()
        clock.sleep(30)
        task = GatherTask.__new__(GatherTask)
        task.track, task.lookout = Track(object(), (1.0, 2.0)), Film(clock.now)
        task.track.last_seen, task.round_began, task.zoomed_at = 30.0, 10.0, 30.0
        task.leash = Leash((30.0, 30.0), task.track, clock.now)
        task.track.last_seen = seen
        task.home, task.lap, task.centred, task.sure, task.held_back = (0.0, 0.0), (1.0, 2.0), True, False, held_back
        task.carry_on(types.SimpleNamespace(controller=types.SimpleNamespace(clock=clock)))
        return task.track.place

    def test_a_glimpse_in_the_round_has_put_the_count_right(self):
        self.assertEqual(self.end([(-8.0, 0.0), (-9.0, 0.0)], seen=20.0), (1.0, 2.0))

    def test_not_one_glimpse_and_a_tree_every_round(self):
        self.assertEqual(self.end([(-8.0, 0.0), (-9.0, 0.0)], seen=8.0), (-7.5, 2.0))

    def test_one_round_alone_may_have_been_counted_wrong(self):
        self.assertEqual(self.end([(0.5, 0.0), (-9.0, 0.0)], seen=8.0), (1.0, 2.0))


class Threads(unittest.TestCase):
    def lookout(self, look=lambda: ([(1.0, 2.0)], 3), read=lambda name: name):
        for name, value in (("EVERY", 0.02), ("HURRY", 0.02), ("READ", dict.fromkeys(lo.READ, 0.05))):
            patch = mock.patch.object(lo, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.on = []

        def make(what):
            self.on.append(threading.current_thread())
            return what
        out = Lookout(lambda: make(look), lambda: make(read))
        self.addCleanup(out.stop)
        return out

    def until(self, true, seconds=5):
        end = time.perf_counter() + seconds
        while not true():
            self.assertLess(time.perf_counter(), end)
            time.sleep(0.01)

    def test_pictures_go_with_the_time_they_were_taken(self):
        def slow():
            time.sleep(0.1)
            return [], 0
        out = self.lookout(slow)
        began = time.perf_counter()
        out.start()
        self.until(lambda: out.pictures)
        self.assertGreater(time.perf_counter() - began, 0.1)
        self.assertLess(out.pictures[0][0] - began, 0.05)

    def test_they_end_with_the_stay(self):
        out = self.lookout().start()
        self.until(lambda: out.pictures and out.fact("bag"))
        out.stop()
        self.assertFalse(any(t.is_alive() for t in out._threads))
        self.assertTrue(out.asleep())
        self.assertEqual(len(set(self.on)), 2)  # each made what it uses on its own thread
        self.assertNotIn(threading.current_thread(), self.on)

    def test_an_error_is_a_look_that_saw_nothing(self):
        def broken(*_):
            raise OSError("no picture")
        out = self.lookout(broken, broken).start()
        self.until(lambda: out.error)
        self.assertTrue(all(t.is_alive() for t in out._threads))
        self.assertEqual((out.news(), out.fact("bag")), ([], None))
        self.assertIn("no picture", out.error)

    def test_no_pictures_for_a_while_is_asleep(self):
        t = [0.0]
        out = Lookout(None, None, lambda: t[0])
        out.last = 0.0
        self.assertFalse(out.asleep())
        t[0] = lo.ASLEEP + 0.1
        self.assertTrue(out.asleep())

    def test_the_hive_only_while_in_doubt_and_unreadable_changes_nothing(self):
        said = ["Rose"]
        out = self.lookout(read=lambda name: said[0] if name == "fields" else name).start()
        self.until(lambda: out.fact("fields") and out.fact("bag"))
        self.assertIsNone(out.fact("hive"))
        out.doubtful, said[0] = True, None
        self.until(lambda: out.fact("hive"))
        self.assertEqual(out.fact("fields")[1], "Rose")

    def test_the_honey_only_after_a_while(self):
        """It is counted when a stay begins too."""
        out = self.lookout(read=lambda name: name)
        with mock.patch.dict(lo.READ, honey=1.0):
            out.start()
            self.until(lambda: out.fact("bag"))
            self.assertIsNone(out.fact("honey"))
            self.until(lambda: out.fact("honey"))

    def test_what_was_counted_in_the_field(self):
        """Each count once, with the time it was read at."""
        from bss.macro.tasks import GatherTask
        out, counted = Lookout(None, None, lambda: 100.0), []
        gather = GatherTask.__new__(GatherTask)
        gather.lookout, gather.track, gather.full, gather.until_pct = out, mock.Mock(**{"unseen.return_value": 0}), 0, 95
        gather.feed_at = gather.bag_at = gather.honey_at = None
        ctx = mock.Mock(count_honey=lambda *said: counted.append(said), hunt=None, hop=None)
        for when, honey in ((40.0, 5), (40.0, 5), (90.0, 7)):
            out.facts["honey"] = when, honey
            self.assertIsNone(gather.told(ctx))
        self.assertEqual(counted, [(40.0, 5), (90.0, 7)])

    def test_how_old_a_fact_may_be(self):
        t = [100.0]
        out = Lookout(None, None, lambda: t[0])
        out.facts["bag"] = 95.0, 40
        self.assertEqual(out.fact("bag", within=10), (95.0, 40))
        self.assertIsNone(out.fact("bag", within=4))
        self.assertIsNone(out.fact("bag", newer_than=95.0))


class Stay(Gathering):
    """Whole gathers. LAP ends five tiles from where it began."""
    LAP = "nm_Walk(8, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nnm_Walk(11, BackKey)"

    def stay(self, facts=None, text=None, minutes=6, field="Mushroom", setup=None, **kw):
        return filmed(self.settings(field, text or self.LAP, **(setup or {})), field, minutes, facts, **kw)

    def rounds(self, w):
        return [i for e, i in w.events if e == "round"]

    def test_hardly_longer_than_the_walk_itself(self):
        w = self.stay(seen=0.4)
        self.assertIsNone(w.failed)
        ideal = (8 + 6 + 8 + 11) / SPEED
        self.assertGreater(len(self.rounds(w)), (6 * 60 - 25) / (1.08 * ideal))
        self.assertEqual(w.out, 0)
        after = [t for t in w.looks if t > w.films[0].next - 6 * 60 + 40]
        self.assertEqual([t for t in after if t < 6 * 60 - 1], [])  # no standing look in between

    def test_it_stays_round_the_sprinkler(self):
        for seed in range(3):
            w = self.stay(seed=seed, seen=0.25)
            ends = [i["ended"] for i in self.rounds(w)][3:]
            self.assertLess(abs(statistics.mean(x for x, _y in ends)), 1.5)
            self.assertLess(abs(statistics.mean(y for _x, y in ends) + 5), 1.5)  # the lap ends 5 further back
            self.assertEqual(w.out, 0)

    def test_as_wide_as_the_field_with_late_pictures_and_few_glimpses(self):
        for seed in range(4):
            w = self.stay(text=self.WIDE, minutes=8, seed=seed, seen=0.12, delay=(0.2, 0.9), setup={"turns": seed % 3})
            self.assertIsNone(w.failed)
            self.assertLess(w.out, 1.0)

    def test_a_built_in_pattern(self):
        w = filmed(self.settings("Blue Flower"), "Blue Flower", 5)
        self.assertIsNone(w.failed)
        self.assertEqual(w.out, 0)
        self.assertLess(abs(w.reached[0] + w.reached[2]), 3)

    def test_a_pattern_that_tilts_the_camera_all_round(self):
        text = "send \"{PgUp 4}\"\n" + self.LAP + "\nsend \"{PgDn 4}\""
        w = self.stay(text=text, seen=0.3)
        self.assertIsNone(w.failed)
        self.assertEqual((w.out, w.tilt), (0, 0))
        self.assertGreater(w.films[0].seen, 80)  # it is walked without the tilt, so all pictures count

    def test_the_lookout_ends_with_the_stay(self):
        w = self.stay(minutes=2, home=True, setup={"minutes": 2})
        self.assertTrue(w.films[0].stopped)
        self.assertEqual([i["pictures"] for e, i in w.events if e == "looks"], [w.films[0].taken])

    def test_and_with_a_stop_or_an_error(self):
        def stop(world, ctx):
            sleep = world.clock.sleep

            def later(s):
                sleep(s)
                if world.clock.now() > 40:
                    ctx.controller.stop.set()
            world.clock.sleep = later
        self.assertTrue(self.stay(prepare=stop).films[0].stopped)
        w = self.stay({"disconnected": lambda t: (t, t > 40)})
        self.assertEqual((w.failed, w.films[0].stopped), ("disconnected", True))

    def test_without_a_connection_it_ends_within_seconds(self):
        w = self.stay({"disconnected": lambda t: (t // 4 * 4, t // 4 * 4 >= 60)}, text=self.WIDE)
        self.assertEqual(w.failed, "disconnected")
        self.assertLess(w.clock.now(), 64)

    def test_a_full_bag_in_the_middle_of_a_round(self):
        w = self.stay({"bag": lambda t: (t // 2 * 2, 99.0 if t // 2 * 2 >= 60 else 5.0)}, text=self.WIDE, home=True,
                      seen=0.6)
        self.assertEqual([i["reason"] for e, i in w.events if e == "gathered"], ["bag full"])
        self.assertLess(w.clock.now(), 85)  # one round alone takes 25 s, and then the way to where it leaves

    def test_one_reading_of_a_full_bag_is_not_enough(self):
        w = self.stay({"bag": lambda t: (t // 2 * 2, 99.0 if t // 2 % 5 == 0 and t % 10 > 9 else 5.0)}, minutes=4)
        self.assertNotIn("gathered", [e for e, _i in w.events][:-3])
        self.assertGreater(w.clock.now(), 230)

    def test_pictures_of_a_menu_the_old_quest_check_opens(self):
        wrong = []

        def prepare(world, ctx):
            def check(ctx):
                world.film.beside = 6.0  # the menu's green bars, in every picture meanwhile
                ctx.controller.wait(3)
                world.advance()
                world.film.beside = 0.0

            def news(film):
                if world.clock.now() > 40:
                    (x, y), track = world.sprinkler, world.task.track
                    wrong.append(math.dist(track.place, (world.x - x, world.y - y)))
                return real(film)
            real, Film.news = Film.news, news
            self.addCleanup(setattr, Film, "news", real)
            world.task.check, world.task.check_s = check, 20
        self.assertIsNone(self.stay(prepare=prepare, seen=0.9).failed)
        self.assertGreater(len(wrong), 200)
        self.assertLess(max(wrong), 2)

    def test_in_another_field(self):
        w = self.stay({"fields": lambda t: (t // 6 * 6, ["Mushroom" if t // 6 * 6 < 60 else "Sunflower"])},
                      text=self.WIDE)
        self.assertEqual(w.failed, "landed in Sunflower, not Mushroom")
        self.assertLess(w.clock.now(), 80)

    def test_another_field_named_for_a_moment(self):
        w = self.stay({"fields": lambda t: (t // 6 * 6, ["Mushroom", "Sunflower"][t // 6 % 3 == 0:][:1])}, minutes=4)
        self.assertIsNone(w.failed)

    def test_defeated_it_is_back_at_the_hive(self):
        def hive(world, ctx):
            detect = type(ctx.detect)
            detect.__call__ = lambda self, name: name == "hive_banner" and world.clock.now() > 60
            once = world.once
            world.once = lambda *a: None if world.clock.now() > 60 else once(*a)

        def blind(world, ctx):
            hive(world, ctx)
            films = ctx.lookout

            def lookout():
                film = films()
                film.world, world.seen = world, 0.5
                return film
            ctx.lookout = lookout
            sleep = world.clock.sleep

            def later(s):
                sleep(s)
                world.seen = 0.0 if world.clock.now() > 60 else world.seen
            world.clock.sleep = later
        with mock.patch("bss.macro.tasks.orient_at_hive"):
            w = self.stay({"hive": lambda t: (t // 4 * 4, t // 4 * 4 >= 60)}, text=self.WIDE, prepare=blind)
        self.assertIn("back at the hive", w.failed)
        self.assertLess(w.clock.now(), 80)

    # those of the base class are about looks while it stands
    for _name in [n for n in dir(Gathering) if n.startswith("test_")]:
        locals()[_name] = None
    del _name


class Aim(unittest.TestCase):
    def test_the_mouse_is_only_moved_when_it_is_elsewhere(self):
        from bss.macro import live
        at, moves = [(500, 500)], []
        drv = types.SimpleNamespace(game_window=lambda: (1, 100, 50, 1000, 800), cursor=lambda: at[0],
                                    move=lambda x, y: (moves.append((x, y)), at.append((round(x), round(y)))))
        live.aim(drv)
        live.aim(drv)
        self.assertEqual(len(moves), 2)  # still elsewhere: somebody holds the mouse
        at[0] = at[-1]
        live.aim(drv)
        self.assertEqual(len(moves), 2)


class NoInput(unittest.TestCase):
    def test_what_the_threads_run_has_no_hands(self):
        """live.field_eyes and field_reader: a driver whose keys, clicks and moves would be noticed."""
        from bss.macro import live
        calls = []

        class Driver:
            def game_frame(self):
                calls.append("frame")

            def __getattr__(self, name):
                raise AssertionError(name)
        with mock.patch.object(live, "ScreenDriver", Driver):
            self.assertIsNone(live.field_eyes(None, None)())
            read = live.field_reader(None, FakeClock())
            self.assertEqual([read(n) for n in ("bag", "disconnected", "fields", "honey")], [None] * 4)
            self.assertFalse(read("hive"))
        self.assertGreaterEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
