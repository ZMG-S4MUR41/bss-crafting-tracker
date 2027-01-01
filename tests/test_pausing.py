"""Pausing a run and letting it go on: what the keys, the clock, the engine, the threads and the looks at the game do.
No key, window or named event here is real; the event itself is in test_keys."""

import threading
import time
import types
import unittest
from unittest import mock

from bss.core.contracts import BrokenOff, Controller, FakeClock, Frame, RealClock, RecordingBackend, StopRequested
from bss.core.input import FocusGuard, FocusLost, SendInputBackend
from bss.macro import crab, engine, errands, live, pausing, quests
from bss.macro.buffs import LiveSpeed
from bss.macro.detect import Detect
from bss.macro.died import DeathWatch
from bss.macro.engine import Engine, Task, rest
from bss.macro.guard import ShopGuard
from bss.macro.movement import SpeedModel, Walker
from bss.macro.pausing import MOVED, MOVES, OPENS, Hands, Pause, same_prompt
from bss.macro.rejoin import rejoin
from bss.macro.routes import RouteRunner
from bss.macro.tasks import QuestTask
from tests.test_whole_round import HiveRow


class Signal(threading.Event):
    ask = threading.Event.set


class Clock(FakeClock):
    """at: [(time, what happens then)]."""

    def __init__(self):
        super().__init__()
        self.at = []

    def sleep(self, seconds):
        super().sleep(seconds)
        while self.at and self.t >= self.at[0][0] - 1e-9:
            self.at.pop(0)[1]()


class Player:
    """In the place of Hands. does: what the player does at each look while it is paused; the last thing is Continue."""

    def __init__(self, signal, *does):
        self.signal, self.does, self.moved, self.clicked, self.typing = signal, list(does), False, False, False
        self.front, self.looks = True, 0
        self.in_front = lambda: self.front

    def begin(self):
        self.moved = self.clicked = self.typing = False

    def look(self):
        self.looks += 1
        if self.does:
            self.does.pop(0)()
        elif self.signal.is_set():
            self.signal.clear()

    def walks(self):
        self.moved = True

    def clicks(self):
        self.clicked = True


class Case(unittest.TestCase):
    def setUp(self):
        for name in ("LOOK_S", "SETTLE_S"):
            p = mock.patch.object(pausing, name, 0.001)
            p.start()
            self.addCleanup(p.stop)
        self.clock, self.stop, self.signal, self.log, self.cues = Clock(), threading.Event(), Signal(), [], []
        self.pause = Pause(self.signal, self.stop, say=self.cues.append)
        self.pause.clock, self.pause.hands = self.clock, Player(self.signal)
        self.pause.log = lambda event, **info: self.log.append((event, info))
        self.player = self.pause.hands
        self.keys = RecordingBackend(self.clock)
        self.c = Controller(self.keys, self.clock, self.stop)
        self.c.pausing = self.pause

    def pause_at(self, *times):
        self.clock.at = [(t, self.signal.set) for t in times]

    def events(self):
        return [(round(t, 2), k, what) for t, k, what in self.keys.events]

    def said(self):
        return [e for e, _i in self.log]


class Keys(Case):
    def test_a_walk_goes_on_for_the_rest_of_its_time(self):
        self.pause_at(0.8)
        self.c.hold(("w", "d"), 2)
        self.assertEqual(self.events(), [(0, "w", "down"), (0, "d", "down"), (0.8, "d", "up"), (0.8, "w", "up"),
                                         (0.8, "d", "down"), (0.8, "w", "down"), (2, "w", "up"), (2, "d", "up")])
        self.assertEqual(self.said(), ["paused", "continued"])

    def test_nothing_goes_down_while_it_is_on(self):
        self.signal.set()
        self.player.does = [lambda: self.assertEqual((self.keys.events, self.clock.still), ([], True))] * 5
        self.c.down("w")
        self.assertEqual((self.player.looks > 5, self.events()), (True, [(0, "w", "down")]))

    def test_a_turn_of_the_camera_is_pressed_once(self):
        self.pause_at(0.02)
        self.c.tap("comma", 0.05)
        self.c.wait(0.1)
        self.assertEqual(self.events(), [(0, "comma", "down"), (0.05, "comma", "up")])
        self.assertEqual(self.said(), ["paused", "continued"])

    def test_every_pause_of_two(self):
        self.pause_at(0.5, 1.0)
        self.c.hold("w", 2)
        self.assertEqual(self.said(), ["paused", "continued"] * 2)
        self.assertEqual([t for t, _k, what in self.events() if what == "up"], [0.5, 1.0, 2.0])

    def test_twice_quickly(self):
        """Paused and on again before anybody noticed: nothing happens."""
        self.clock.at = [(0.5, lambda: (self.signal.set(), self.signal.clear()))]
        self.c.hold("w", 1)
        self.assertEqual((len(self.keys.events), self.log), (2, []))

    def test_a_stop_ends_it(self):
        self.pause_at(0.5)
        self.player.does = [self.stop.set]
        with self.assertRaises(StopRequested) as e:
            self.c.hold("w", 1)
        self.assertNotIsInstance(e.exception, BrokenOff)
        self.assertEqual([what for _t, _k, what in self.keys.events], ["down", "up"])
        self.assertFalse(self.clock.still)

    def test_a_pause_while_it_is_stopping(self):
        self.stop.set()
        self.signal.set()
        self.assertRaises(StopRequested, self.c.check_stop)
        self.assertEqual(self.log, [])

    def test_the_player_walked(self):
        self.pause_at(0.5)
        self.player.does = [self.player.walks]
        why = []
        self.pause.off_course = why.append
        with self.assertRaisesRegex(BrokenOff, MOVED):
            self.c.hold("w", 1)
        self.assertEqual(([what for _t, _k, what in self.keys.events], why), (["down", "up"], [MOVED]))
        self.assertIn(MOVED, self.log[-1][1]["message"])

    def test_paused_again_on_the_way_back(self):
        looks = []

        def look(*_a):
            looks.append(1)
            if len(looks) == 1:
                self.player.does = [self.signal.set]
            self.pause.settle(0)
            return None, None
        self.pause.look = look
        self.pause_at(0.5)
        self.c.hold("w", 1)
        self.assertEqual((len(looks), self.said()), (2, ["paused", "continued"]))

    def test_it_stays_paused_and_says_why(self):
        answers, looks = [("a shop is open", None), (None, None)], []
        self.pause.look = lambda *_a: looks.append(self.player.looks) or answers.pop(0)
        self.pause_at(0.5)
        self.c.hold("w", 1)
        self.assertEqual((self.said(), self.cues), (["paused", "paused", "continued"], ["no"]))
        self.assertIn("a shop is open", self.log[1][1]["message"])
        self.assertGreater(looks[1] - looks[0], 1)  # until Continue was pressed once more

    def test_a_look_that_fails(self):
        self.pause.look = lambda *_a: 1 / 0
        self.pause_at(0.5)
        self.assertRaises(BrokenOff, self.c.hold, "w", 1)

    def test_a_jump_and_a_flight_cannot_be_cut(self):
        def cut(work, at):
            seen = []
            self.pause.look = lambda _before, _key, _resting, flying: seen.append(flying) or (None, None)
            self.pause_at(self.clock.now() + at)
            work()
            return seen
        walker = Walker(self.c, lambda: 28)
        shot = {"hold": ["d"], "deploy_after_ms": 400, "glide_ms": 2000, "land_ms": 1000}
        fly = {"actions": [["w", 0, 2]], "land_ms": 1000}
        hop = {"ops": [["down", "w"], ["tap", "space", 1], ["ms", 2000], ["up", "w"]]}
        walk = {"ops": [["down", "w"], ["ms", 2000], ["up", "w"]]}
        runner = RouteRunner(self.c, walker, lambda name: True)

        def jump(*keys):
            self.c.down(*keys)
            walker.jump()
            self.c.wait(1.5)
            self.c.release_all()
        self.assertEqual(cut(lambda: jump("w"), 0.4), [True])
        self.assertEqual(cut(lambda: jump("w"), 1.3), [False])
        self.assertEqual(cut(jump, 0.4), [False])  # on the spot
        self.assertEqual(cut(lambda: runner._do_cannon("x", 0, {}, shot), 1.5), [True])
        self.assertEqual(cut(lambda: runner._do_fly("x", 0, {}, fly), 1.5), [True])
        self.assertEqual(cut(lambda: runner._do_keys("x", 0, {}, hop), 1.5), [True])
        self.assertEqual(cut(lambda: runner._do_keys("x", 0, {}, walk), 1.5), [False])
        self.assertEqual(cut(lambda: self.c.wait(1), 0.5), [False])

    def test_a_run_without_one(self):
        c = Controller(self.keys, self.clock, self.stop)
        self.signal.set()
        c.hold("w", 0.1)
        c.check_pause()
        rest(types.SimpleNamespace(controller=c), 1)
        self.assertEqual(self.log, [])


class Focus(Case):
    def setUp(self):
        super().setUp()
        self.front = True
        self.c.backend = FocusGuard(self.keys, lambda: self.front)

    def away(self):
        self.front = False

    def left_alone(self, *does, windows=(), untouched=0.0):
        """The pause that begins by itself. does: what happens at each look; windows: where the game's window is, the
        last one for good."""
        for name, value in (("BUTTON_S", 0.01), ("AGAIN_S", 0.02), ("EVERY_S", 0.002)):
            p = mock.patch.object(pausing, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.where, self.still, windows = pausing.COVERED, untouched, list(windows)

        def window():
            if windows:
                self.where = windows.pop(0)
            return self.where
        steps = list(does)

        def look():
            self.player.looks += 1
            self.assertLess(self.player.looks, 3000, "it never went on")
            if steps:
                steps.pop(0)()

        def back(*_a):
            self.front = True
            return None, None
        self.player.look, self.pause.window, self.pause.untouched = look, window, lambda: self.still
        self.pause.look = back
        self.clock.at = [(0.5, self.away)]

    def pressed(self):
        return [(t, what) for t, _k, what in self.events()]

    def test_a_popup_in_the_night(self):
        """It ended the run (2026-12-26)."""
        self.left_alone(*[lambda: None] * 5, lambda: setattr(self, "still", pausing.AWAY_S))
        self.c.hold("w", 1)
        self.assertEqual(self.pressed(), [(0, "down"), (0.5, "up"), (0.5, "down"), (1, "up")])
        self.assertEqual(self.said(), ["paused", "continued"])
        self.assertIn("by itself", self.log[0][1]["message"])
        self.assertGreater(self.player.looks, 5)
        self.assertEqual((self.signal.is_set(), self.pause.away, self.cues), (False, None, []))

    def test_a_pause_from_outside_lasts(self):
        """/pause while another window has the game paused: then it is the player's pause, and doesn't end by itself."""
        self.pause.hold = Signal()
        self.left_alone(*[lambda: None] * 5, self.pause.hold.set, *[lambda: None] * 40,
                        lambda: (self.assertTrue(self.signal.is_set()), self.assertIsNone(self.pause.away)),
                        self.signal.clear, untouched=0.0)
        real, looks = self.player.look, []

        def look():
            real()
            looks.append(1)
            if self.pause.hold.is_set():
                self.still = pausing.AWAY_S  # nobody is there: any other pause would end now
        self.player.look = look
        self.c.hold("w", 1)
        self.assertGreater(len(looks), 45)
        self.assertEqual(self.said(), ["paused", "continued"])
        self.assertFalse(self.pause.hold.is_set())  # it is over with the pause

    def test_a_pause_in_the_moment_when_the_other_one_ends(self):
        self.pause.hold = hold = Signal()
        self.left_alone(untouched=pausing.AWAY_S)
        self.pause.away, self.pause._try_at, self.pause._look_at = pausing.COVERED, 0, 0
        self.signal.set()
        real = self.signal.clear
        self.signal.clear = lambda: (hold.set(), real())
        self.pause._by_itself()
        self.assertTrue(self.signal.is_set())
        self.assertIsNone(self.pause.away)

    def test_not_while_somebody_uses_the_computer(self):
        self.left_alone(untouched=pausing.AWAY_S - 1)
        with mock.patch.object(pausing, "LOOK_S", 0.0001):
            threading.Timer(0.8, self.stop.set).start()
            with mock.patch.object(self.player, "look", lambda: None):
                self.assertRaises(StopRequested, self.c.hold, "w", 1)
        self.assertEqual(self.said(), ["paused"])

    def test_the_game_is_in_front_again(self):
        """Then only a moment without mouse and keyboard: the player may have come back to play."""
        self.left_alone(untouched=pausing.BACK_S)
        self.where = pausing.FRONT
        self.c.hold("w", 1)
        self.assertEqual(self.said(), ["paused", "continued"])

    def test_the_player_played_meanwhile(self):
        self.left_alone(self.player.walks, windows=[pausing.COVERED], untouched=pausing.AWAY_S)
        self.pause._try_at = 0
        lost = []
        self.pause.off_course = lost.append
        self.still = 0.0
        real, self.player.look = self.player.look, lambda: (real(), setattr(self, "still", pausing.AWAY_S))
        self.assertRaises(BrokenOff, self.c.hold, "w", 1)
        self.assertEqual(lost, [MOVED])

    def test_minimised_is_the_end_as_ever(self):
        self.left_alone(windows=[pausing.MINIMISED], untouched=pausing.AWAY_S)
        self.assertRaises(FocusLost, self.c.hold, "w", 1)
        self.assertEqual((self.log, self.signal.is_set(), self.clock.still), ([], False, False))

    def test_minimised_while_it_waits(self):
        self.left_alone(windows=[pausing.COVERED, pausing.COVERED, pausing.MINIMISED], untouched=pausing.AWAY_S)
        self.assertRaisesRegex(StopRequested, "minimised", self.c.hold, "w", 1)
        self.assertFalse(isinstance(self.pause.away, float))

    def test_no_other_pause_on_the_way_out(self):
        """The camera is turned back then (AhkPattern.run): that began another pause, which nothing ended."""
        for where, does in ((pausing.MINIMISED, 0.0), (pausing.CLOSED, 0.0)):
            with self.subTest(where):
                self.setUp()
                self.left_alone(windows=[pausing.COVERED, pausing.COVERED, where], untouched=does)
                with self.assertRaises(StopRequested):
                    try:
                        self.c.hold("w", 1)
                    finally:
                        self.assertRaises(StopRequested, self.c.tap, "comma")
                self.assertEqual((self.signal.is_set(), self.stop.is_set(), self.said()), (False, True, ["paused"]))
        self.doCleanups()

    def test_crashed_long_after_somebody_used_the_computer(self):
        """That was before it crashed, or it was the macro's own Alt that should bring the game to the front."""
        self.left_alone(windows=[pausing.COVERED] * 6 + [pausing.CLOSED])
        began = time.monotonic()
        touched = [began + 0.02]  # after it was covered
        self.pause.untouched = lambda: time.monotonic() - touched[0]
        self.pause.look = lambda *_a: (None, live.CLOSED)
        with mock.patch.object(pausing, "AWAY_S", 0.15):
            self.assertRaisesRegex(BrokenOff, "closed", self.c.hold, "w", 1)

    def test_keys_that_windows_did_not_let_go_of(self):
        """On a lock screen. They stayed down until the run ended."""
        self.left_alone(*[lambda: None] * 30, lambda: setattr(self, "still", pausing.AWAY_S))
        locked, sent = [False], []

        class User32:
            def SendInput(_self, _n, events, _size):
                if locked[0]:
                    return 0
                sent.append(events[0].ki.dwFlags & 2)
                return 1
        sender = SendInputBackend(user32=User32())
        self.addCleanup(sender.close)
        sender.arm()
        self.c.backend = FocusGuard(sender, lambda: self.front)
        self.pause.let_go = self.c.backend.release_left
        self.clock.at = [(0.5, lambda: (self.away(), locked.__setitem__(0, True)))]
        begun, begin = [], self.player.begin
        self.player.begin = lambda: (begun.append(self.player.looks), begin())
        real = self.player.look

        def look():
            real()
            if self.player.looks == 10:
                self.assertEqual((sender.held, sent), ({"w"}, [0]))
                locked[0] = False
            if self.player.looks == 25:
                self.assertEqual((sender.held, sent), (set(), [0, 2]))
        self.player.look = look
        self.c.hold("w", 1)
        self.assertEqual((sent, len(begun)), ([0, 2, 0, 2], 2))

    def test_the_players_own_pause_just_as_it_goes_on(self):
        self.left_alone(untouched=pausing.AWAY_S)
        real, times, aways = self.keys.key_down, [], []

        def key_down(key):
            times.append(key)
            if len(times) == 2:  # a click on the tracker's Pause button: first the focus, then the signal
                self.signal.set()
                raise FocusLost("again")
            real(key)

        def back(*_a):
            aways.append(self.pause.away is None)
            return None, None
        self.keys.key_down, self.pause.look = key_down, lambda *a: (setattr(self, "front", True), back())[1]
        with mock.patch.object(self.pause, "sit_out", side_effect=self.pause.sit_out) as sat:
            threading.Timer(0.3, lambda: self.signal.clear()).start()
            self.c.hold("w", 1)
        self.assertEqual((sat.call_count, aways), (2, [False, True]))

    def test_closed_by_the_player(self):
        """Who goes on using the computer has closed it; if nobody does, it crashed, and it is opened again."""
        self.left_alone(windows=[pausing.CLOSED], untouched=0.0)
        self.assertRaisesRegex(StopRequested, "closed", self.c.hold, "w", 1)

    def test_crashed(self):
        self.left_alone(windows=[pausing.CLOSED], untouched=pausing.AWAY_S)
        self.pause.look = lambda *_a: (None, live.CLOSED)
        self.assertRaisesRegex(BrokenOff, "closed", self.c.hold, "w", 1)
        self.assertEqual(self.said(), ["paused", "continued"])

    def test_it_cannot_go_on_yet(self):
        """On a lock screen, say: tried again every minute, without a word more."""
        self.left_alone(untouched=pausing.AWAY_S)
        stays = ["Windows didn't put it in front"] * 4 + ["a shop is open"] + [None]

        def look(*_a):
            stay = stays.pop(0)
            self.front = not stay
            return stay, None
        self.pause.look = look
        with mock.patch.object(pausing, "AGAIN_S", 0.02):
            self.c.hold("w", 1)
        self.assertEqual((self.said(), self.cues), (["paused"] * 3 + ["continued"], ["no", "no"]))

    def test_the_players_own_pause_meanwhile(self):
        """Once lets it go on; once more, and it stays paused whoever is away."""
        self.left_alone(untouched=pausing.AWAY_S)
        looks = []

        def back(*_a):
            looks.append(self.pause.away)
            if len(looks) == 1:
                self.signal.set()
                self.player.looks, self.player.does = 0, [lambda: None] * 40
                self.player.look = lambda: Player.look(self.player)
            else:
                self.front = True
            self.pause.settle(0)
            return None, None
        self.pause.look = back
        self.c.hold("w", 1)
        self.assertEqual([away is None for away in looks], [False, True])
        self.assertGreater(self.player.looks, 40)

    def test_covered_again_just_as_it_goes_on(self):
        self.left_alone(untouched=pausing.AWAY_S)
        real, times = self.keys.key_down, []

        def key_down(key):
            times.append(key)
            if len(times) in (2, 3):
                raise FocusLost("again")
            real(key)
        self.keys.key_down = key_down
        self.c.hold("w", 1)
        self.assertEqual(self.pressed(), [(0, "down"), (0.5, "up"), (0.5, "down"), (1, "up")])
        self.assertEqual(self.said(), ["paused", "continued"] * 3)

    def test_covered_as_a_key_goes_down_twice(self):
        self.left_alone(untouched=pausing.AWAY_S)
        self.clock.at, self.front, fronts = [], False, [False, True]

        def back(*_a):
            self.front = fronts.pop(0)
            return None, None
        self.pause.look = back
        self.c.down("w")
        self.assertEqual((self.c.held, len(self.keys.events), fronts), ({"w"}, 1, []))

    def test_where_the_window_is(self):
        for small, there, front, want in ((True, True, True, pausing.MINIMISED), (False, False, False, pausing.CLOSED),
                                          (False, True, True, pausing.FRONT), (False, True, False, pausing.COVERED)):
            drv = types.SimpleNamespace(minimized=lambda: small, game_window=lambda: (1, 0, 0, 9, 9) if there else None)
            self.assertEqual(live.window_of(drv, types.SimpleNamespace(in_front=lambda: front)), want)

    def test_how_long_nobody_touched_anything(self):
        self.assertGreaterEqual(pausing.untouched(), 0.0)

    def test_nobody_can_say_where_the_game_is(self):
        self.clock.at = [(0.5, self.away)]
        with mock.patch.object(pausing, "BUTTON_S", 0.02):
            self.assertRaises(FocusLost, self.c.hold, "w", 1)
        self.assertEqual(([what for _t, _k, what in self.keys.events], self.log), (["down", "up"], []))
        self.assertFalse(self.clock.still)

    def test_a_click_on_the_trackers_pause_button(self):
        """It takes the focus from the game before the button does anything."""
        self.clock.at = [(0.5, lambda: (self.away(), threading.Timer(0.05, self.signal.set).start()))]

        def back(*_a):
            self.front = True
            return None, None
        self.pause.look = back
        self.c.hold("w", 1)
        self.assertEqual([(t, what) for t, _k, what in self.events()],
                         [(0, "down"), (0.5, "up"), (0.5, "down"), (1, "up")])

    def test_just_as_a_key_goes_down(self):
        self.away()
        threading.Timer(0.05, self.signal.set).start()

        def back(*_a):
            self.front = True
            return None, None
        self.pause.look = back
        self.c.interrupt = None
        self.c.down("w")
        self.assertEqual((self.c.held, len(self.keys.events)), ({"w"}, 1))

    def test_away_from_the_game_while_it_is_paused(self):
        self.pause_at(0.5)
        self.player.does = [self.away] + [lambda: None] * 5

        def back(*_a):
            self.front = True
            return None, None
        self.pause.look = back
        self.c.hold("w", 1)
        self.assertEqual(self.said(), ["paused", "continued"])


class Time(Case):
    def test_the_clock_stands_still(self):
        clock = RealClock()
        clock.stand_still()
        clock.stand_still()
        at = clock.now()
        time.sleep(0.05)
        self.assertEqual(clock.now(), at)
        clock.go_on()
        clock.go_on()
        self.assertLess(clock.now() - at, 0.03)
        time.sleep(0.05)
        self.assertGreaterEqual(clock.now() - at, 0.04)

    def test_a_rest_is_none_the_shorter_and_breaks_nothing_off(self):
        ctx = types.SimpleNamespace(controller=self.c, deadline=100)
        self.pause_at(3)
        self.player.does = [self.player.walks]
        why = []
        self.pause.off_course = why.append
        rest(ctx, 10)
        self.assertEqual((round(self.clock.now(), 2), why), (10, [MOVED]))

    def test_what_goes_by_real_time_has_come_nearer(self):
        quest = QuestTask.__new__(QuestTask)
        quest.name, quest.stays, quest.field_failures = "quests", {"a": [None, 0, 3600.0]}, {"Rose": [2, 100.0]}
        quest.not_first, quest.no_use = 900.0, {"Polar Bear: Poppers": 700.0}
        other = Task()
        ctx = types.SimpleNamespace(state={"mob_visits": {("Ladybug", "Clover"): 50.0}, "balloon_at": 20.0},
                                    crabs=types.SimpleNamespace(until=7200.0), controller=self.c)
        e = Engine(ctx, [quest, other])
        e.next_ready["task"] = 900.0
        live.time_passed(ctx, e, 600)
        self.assertEqual((ctx.state["mob_visits"], ctx.state["balloon_at"]), ({("Ladybug", "Clover"): -550.0}, -580.0))
        self.assertEqual((quest.stays["a"][2], quest.field_failures["Rose"][1]), (3000.0, -500.0))
        self.assertEqual((quest.not_first, quest.no_use), (300.0, {"Polar Bear: Poppers": 100.0}))
        self.assertEqual((ctx.crabs.until, e.next_ready["task"]), (6600.0, 300.0))

    def test_haste_is_looked_at_again(self):
        """The run's clock says that the last look was just now."""
        model, seen = SpeedModel.from_entered_speed(28), [5]
        speed = LiveSpeed(model, lambda: None, types.SimpleNamespace(read=lambda _f: (seen[0], False)), now=self.clock.now)
        speed.after_pause()
        self.assertEqual(model.haste_stacks, 5)
        seen[0] = 0
        speed.refresh()
        self.assertEqual(model.haste_stacks, 5)
        speed.after_pause()
        self.assertEqual(model.haste_stacks, 0)

    def test_the_last_picture_is_an_old_one(self):
        frames = [Frame.solid(4, 4, (1, 1, 1)), Frame.solid(4, 4, (2, 2, 2))]
        d = Detect({}, lambda: frames.pop(0), self.clock)
        first = d.frame()
        self.assertIs(d.frame(), first)
        d.forget()
        self.assertIsNot(d.frame(), first)


class Overdue(Case):
    def test_a_run_that_is_busy_lets_go_too(self):
        """It reads a picture with a key down, say: stopping.Ear asks this ten times a second."""
        let_go = mock.Mock()
        with mock.patch.object(pausing, "NOTICE_S", 0.02):
            self.pause.overdue(let_go)
            self.signal.set()
            self.pause.overdue(let_go)
            let_go.assert_not_called()
            time.sleep(0.03)
            self.pause.overdue(let_go)
            self.pause.overdue(let_go)
        let_go.assert_called_once()
        self.assertTrue(self.clock.still)

    def test_what_the_player_does_meanwhile_counts(self):
        with mock.patch.object(pausing, "NOTICE_S", 0):
            self.signal.set()
            for _ in range(2):
                self.pause.overdue(mock.Mock())
            self.player.does = [self.player.walks]
            self.pause.overdue(mock.Mock())
        self.assertTrue(self.player.moved)
        self.signal.clear()  # and on again before the run looked up
        self.assertRaises(BrokenOff, self.c.check_stop)
        self.assertFalse(self.clock.still)
        self.c.hold("w", 1)


    def test_in_the_middle_of_a_short_press(self):
        """The clock then stands still while the key is down, and its time would never be over."""
        def busy():
            with mock.patch.object(pausing, "NOTICE_S", 0):
                self.signal.set()
                for _ in range(2):
                    self.pause.overdue(mock.Mock())
        self.clock.at = [(0.02, busy)]
        self.c.tap("comma", 0.05)
        self.c.wait(0.1)
        self.assertEqual(self.said(), ["paused", "continued"])
        self.assertEqual([what for _t, _k, what in self.keys.events], ["down", "up"])


class HandsOfThePlayer(unittest.TestCase):
    def setUp(self):
        self.down, self.pressed, self.front, self.t = set(), set(), True, 0.0

        def state(number):
            name = next(n for n, v in {**MOVES, **OPENS}.items() if v == number)
            was = name in self.pressed
            self.pressed.discard(name)
            return name in self.down, was
        self.hands = Hands(lambda: self.front, state, lambda: self.t)
        self.look()

    def look(self, *down, pressed=(), seconds=0.03):
        self.t += seconds
        self.down, self.pressed = set(down), {*self.pressed, *pressed}
        self.hands.look()
        return self.hands.moved, self.hands.clicked

    def test_walking_and_turning(self):
        for key in ("w", "left", "space", "e", "esc", "shift", "right button", "comma"):
            self.hands.begin()
            self.look()
            self.assertEqual(self.look(key), (True, False), key)

    def test_a_press_between_two_looks(self):
        self.assertEqual(self.look(pressed=["w"]), (True, False))

    def test_the_macros_own_keys_do_not_count(self):
        self.pressed = {"w", "left button"}  # until the pause
        self.hands.begin()
        self.assertEqual(self.look(), (False, False))

    def test_only_in_the_game(self):
        self.front = False
        self.look("w", pressed=["d"])
        self.look("right button")
        self.look()
        self.front = True
        self.assertEqual(self.look(), (False, False))

    def test_the_click_that_brings_the_game_back(self):
        self.front = False
        self.look()
        self.front = True
        self.look("left button")
        self.look("left button")
        self.assertEqual(self.look(), (False, False))
        self.assertEqual(self.look("left button"), (False, True))

    def test_what_is_written_in_the_chat_moves_nothing(self):
        self.look("chat")
        for key in "wasd":
            self.look(key)
            self.look()
        self.assertTrue(self.hands.typing)
        self.look("enter")
        self.assertEqual((self.hands.typing, self.hands.moved), (False, False))
        self.look()
        self.assertEqual(self.look("w"), (True, False))

    def test_but_a_key_held_down_does(self):
        self.look("chat")
        for _ in range(30):
            self.look("w")
        self.assertTrue(self.hands.moved)


class SamePrompt(unittest.TestCase):
    def test_it(self):
        for a, b, same in (("E | Make Honey", "Make Honey", True), ("Use the Wealth Clock", "Use the Wea1th Clock", True),
                           ("Talk to Black Bear", "Talk to Brown Bear", False), ("Make Honey", "Leave Shop", False),
                           ("Make Honey", "", False), ("", "", False)):
            self.assertIs(same_prompt(a, b), same, (a, b))


class Running(Case):
    """The engine, after a pause in which the player walked."""

    def engine(self, work):
        task = Task()
        task.name, task.max_failures, task.run = "gather", 1, work
        self.homes = []
        ctx = types.SimpleNamespace(controller=self.c, state={})
        return Engine(ctx, [task], recover=lambda ctx: self.homes.append(self.clock.now()),
                      log=lambda event, **info: self.log.append((event, info)))

    def test_it_is_no_failure(self):
        self.pause_at(1)
        self.player.does = [self.player.walks]
        e = self.engine(lambda ctx: self.c.hold("w", 2))
        self.assertEqual(e.run(max_tasks=2), "max tasks")
        self.assertEqual((e.failures, e.skipped, len(self.homes)), ({"gather": 0}, set(), 1))
        self.assertEqual([x for x in self.said() if x in ("fail", "broken_off", "done")], ["broken_off", "done"])

    def test_nothing_touched_and_it_goes_on_where_it_was(self):
        self.pause_at(1)
        e = self.engine(lambda ctx: self.c.hold("w", 2))
        e.run(max_tasks=1)
        self.assertEqual((self.homes, self.said()), ([], ["start", "paused", "continued", "done", "end"]))

    def test_between_two_tasks(self):
        self.signal.set()
        self.player.does = [self.player.walks]
        e = self.engine(lambda ctx: None)
        self.assertEqual(e.run(max_tasks=1), "max tasks")
        self.assertEqual((e.amiss, len(self.homes)), (0, 1))

    def test_in_the_way_back_after_a_task(self):
        """A BrokenOff is a StopRequested: it would end the run."""
        e = self.engine(lambda ctx: 1 / 0 if not self.homes else None)

        def recover(ctx):
            self.homes.append(1)
            if len(self.homes) == 1:
                raise BrokenOff(MOVED)
        e.recover = recover
        self.assertEqual((e.run(max_tasks=1), len(self.homes)), ("max tasks", 2))

    def test_between_two_tries_to_get_back(self):
        """It stands still for minutes then. Where it was moved to, the next try can begin at once."""
        ctx = types.SimpleNamespace(controller=self.c, state={})
        drv = types.SimpleNamespace(minimized=lambda: False, game_window=lambda: (1, 0, 0, 9, 9))
        with mock.patch.object(self.c, "check_stop", side_effect=BrokenOff(MOVED)):
            live.stand_by(ctx, drv, 300)
        self.assertLess(self.clock.now(), 2)

    def test_on_the_way_back(self):
        """bring_back begins again, without a pause and without counting it as a try that failed."""
        row = HiveRow(way=0, bag=0.0, where="field")
        drv = types.SimpleNamespace(minimized=lambda: False, game_window=lambda: (1, 0, 0, 9, 9))
        tries = []

        def way_back(*_a):
            tries.append(1)
            if len(tries) < 3:
                raise BrokenOff(MOVED)
        with mock.patch.object(live, "way_back", way_back):
            live.bring_back(row.ctx, None, drv)
        self.assertEqual((len(tries), [e for e, _i in row.log if e in ("not_back", "broken_off")]),
                         (3, ["broken_off"] * 2))


class Looking(Case):
    """live.after_a_pause: what it finds in the game before the run goes on."""

    def setUp(self):
        super().setUp()
        self.window, self.small, self.prompts, self.dialog, self.values = True, False, "", None, {}
        self.fronts, self.did = [], []
        self.frame = Frame.solid(8, 8, (9, 9, 9))
        self.drv = types.SimpleNamespace(minimized=lambda: self.small, game_frame=lambda: self.frame,
                                         game_window=lambda: (1, 0, 0, 9, 9) if self.window else None)
        detect = lambda name: self.values.get(name)  # noqa: E731
        detect = types.SimpleNamespace(value=detect, __call__=detect, forget=lambda: self.did.append("forget"))

        class Detector:
            value = staticmethod(lambda name: self.values.get(name))
            forget = staticmethod(lambda: self.did.append("forget"))

            def __call__(_self, name):
                return self.values.get(name)
        self.ctx = types.SimpleNamespace(
            controller=self.c, state={"where": "field", "facing_unknown": False}, detect=Detector(),
            sprinkler=types.SimpleNamespace(menu_open=False), walker=types.SimpleNamespace(speed_fn=lambda: 28),
            log=lambda event, **info: self.log.append((event, info)), deaths=mock.Mock())
        self.menu = types.SimpleNamespace(hide=lambda: self.did.append("hide"))
        for target, new in ((live, {"focus_game": lambda drv: self.fronts.append(1),
                                    "aim": lambda drv: self.did.append("aim"), "at_hive": lambda d: self.values.get("hive"),
                                    "prompt_text": lambda ocr, frame: self.prompts}),
                            (errands, {"find_dialog": lambda frame: self.dialog, "choice_open": lambda frame: False})):
            p = mock.patch.multiple(target, **new)
            p.start()
            self.addCleanup(p.stop)

    def look(self, before=None, key=None, resting=False, flying=False):
        real = self.pause.settle
        with mock.patch.object(self.pause, "settle", lambda s: real(0)):
            return live.after_a_pause(self.ctx, self.drv, None, self.menu, before, key, resting, flying)

    def pressed(self):
        return [k for _t, k, what in self.keys.events if what == "down"]

    def test_nothing_has_changed(self):
        self.assertEqual(self.look(), (None, None))
        self.assertEqual((len(self.fronts), self.did, self.pressed()), (1, ["forget", "aim"], ["o"]))

    def test_a_rest_goes_on_without_a_key(self):
        self.assertEqual(self.look(resting=True), (None, None))
        self.assertEqual((self.pressed(), self.did), ([], ["forget"]))

    def test_what_has_to_be_closed_first(self):
        """Nothing is pressed or clicked over it."""
        def shop():
            self.prompts = "E | Leave Shop"

        def chat():
            self.player.typing = True

        def talk():
            self.player.clicked, self.dialog = True, (1, 1)

        def behind():
            self.player.front = False

        def dark():
            self.frame = None
        for what, words in ((shop, "shop"), (chat, "chat"), (talk, "talk"), (behind, "in front"), (dark, "picture")):
            with self.subTest(words):
                self.setUp()
                what()
                stay, lost = self.look()
                self.assertIn(words, stay)
                self.assertIsNone(lost)
                self.assertEqual((self.pressed(), [d for d in self.did if d != "forget"]), ([], []))
        self.doCleanups()

    def test_a_dialog_of_its_own_is_no_reason(self):
        self.dialog, self.ctx.state["where"] = (1, 1), "errand"
        self.assertEqual(self.look(), (None, None))

    def test_the_place_is_lost(self):
        self.player.moved = True
        self.assertEqual(self.look(), (None, MOVED))
        self.assertEqual((self.did, self.pressed()), (["forget", "hide"], []))
        self.player.moved = False
        self.pause.lose("the character died")
        self.assertEqual(self.look()[1], "the character died")
        self.pause.over()
        self.assertIn("in the air", self.look(flying=True)[1])
        self.values["hive"] = True
        self.assertIn("back at the hive", self.look()[1])

    def test_roblox_was_closed_or_lost_its_connection(self):
        self.values["disconnected"] = True
        self.assertEqual(self.look(), (None, live.CUT_OFF))
        self.window = False
        self.assertEqual(self.look(), (None, live.CLOSED))
        self.assertEqual((len(self.fronts), self.pressed()), (1, []))

    def test_a_click_in_the_game(self):
        self.player.clicked = True
        self.assertEqual(self.look(), (None, None))
        self.assertIn("hide", self.did)  # the quest menu may be open now
        self.did.clear()
        self.ctx.sprinkler.menu_open = True  # that is the run's own
        self.look()
        self.assertNotIn("hide", self.did)
        self.ctx.state["where"] = "errand"
        self.assertIn("you clicked", self.look()[1])

    def test_e_only_on_the_prompt_that_was_read(self):
        self.prompts = "E | Make Honey"
        self.assertEqual(self.look("Make Honey", "e"), (None, None))
        self.prompts = "Talk to Black Bear"
        self.assertIn("prompt", self.look("Make Honey", "e")[1])
        self.prompts = ""
        self.assertIn("prompt", self.look("Make Honey", "e")[1])
        self.assertNotIn("e", self.pressed())

    def test_a_whole_pause_before_e(self):
        self.pause.prompt = lambda: "Make Honey"
        self.pause.look = lambda *now: self.look(*now)
        self.prompts = "Leave the Bee Swarm"
        self.signal.set()
        self.assertRaises(BrokenOff, self.c.tap, "e")
        self.assertNotIn("e", self.pressed())

    def test_the_game_went_behind_again(self):
        def key_down(_key):
            raise FocusLost("away")
        self.c.backend = types.SimpleNamespace(key_down=key_down)
        self.assertIn("in front", self.look()[0])

    def test_where_it_is_afterwards(self):
        self.ctx.state.update(away=True)
        live.off_course(self.ctx, live.CUT_OFF)  # it joins again, and comes to the spawn point
        self.assertNotIn("wandered", self.ctx.state)
        live.off_course(self.ctx, MOVED)
        s = self.ctx.state
        self.assertEqual((s["where"], s["facing_unknown"], s["wandered"]), ("unknown", True, True))
        self.ctx.deaths.forget.assert_called()

    def test_a_click_whose_place_was_worked_out_before(self):
        why = []
        self.pause.off_course = why.append
        live.before_click(self.ctx)
        self.signal.set()
        live.before_click(self.ctx)  # nobody touched anything
        self.signal.set()
        self.player.does = [self.player.clicks]
        self.assertRaises(BrokenOff, live.before_click, self.ctx)
        self.assertEqual(len(why), 1)

    def test_a_prompt_that_cannot_be_read(self):
        """No failure of the task's, and no E."""
        self.pause.prompt = lambda: 1 / 0
        self.pause.look = lambda *now: self.look(*now)
        self.prompts = "Make Honey"
        self.signal.set()
        self.assertRaises(BrokenOff, self.c.tap, "e")
        self.assertNotIn("e", self.pressed())

    def test_a_click_while_the_quest_menu_is_read(self):
        """It may be closed since. Reading on, the last click would open it, and there it stays."""
        shown, did = [True], []

        def read(only=None):
            did.append("read")
            shown[0] = True
            menu.wait(0.5)
            shown[0] = not shown[0]
            return [only]

        def hide():
            did.append("hide")
            menu.wait(0.1)
            shown[0] = False
        menu = types.SimpleNamespace(read=read, hide=hide, wait=self.c.wait)
        reader = live.quest_reader(self.ctx, menu)
        self.assertEqual((reader("a"), did, shown), (["a"], ["read"], [False]))
        did.clear()
        self.pause_at(self.clock.now() + 0.2)
        self.assertEqual((reader("a"), did), (["a"], ["read"]))  # nothing touched
        did.clear()
        self.pause_at(self.clock.now() + 0.2)
        self.player.does = [self.player.clicks, lambda: shown.__setitem__(0, False)]
        self.assertEqual((reader(), did, shown), ([None], ["read", "hide", "read"], [False]))
        self.assertEqual(menu.wait, self.c.wait)
        self.ctx.controller = Controller(self.keys, self.clock, self.stop)  # a run that can't be paused
        self.assertEqual(reader("b"), ["b"])
        self.assertIn("quest_reader", live.run.__wrapped__.__code__.co_names)

    def test_the_wiring(self):
        c = Controller(self.keys, self.clock, self.stop)
        self.ctx.controller, self.ctx.log = c, lambda event, **info: None
        pause = Pause(self.signal, self.stop, say=lambda name: None)
        with mock.patch.object(live, "Hands", lambda: self.player):
            live.wire_pause(self.ctx, pause, self.drv, None, Engine(self.ctx, []))
        self.assertIs(c.pausing, pause)
        self.ctx.crabs = types.SimpleNamespace(until=0.0)
        self.signal.set()
        self.player.does = [self.player.walks]
        self.assertRaises(BrokenOff, c.check_stop)
        self.assertEqual(self.ctx.state["where"], "unknown")
        self.assertLess(self.ctx.crabs.until, 0)
        self.assertIn("wire_pause", live.run.__wrapped__.__code__.co_names)  # which itself needs the game


class PutAway(Case):
    def ctx(self):
        return types.SimpleNamespace(controller=self.c, state={}, log=lambda *a, **k: None)

    def test_minimised_while_it_is_paused(self):
        small = [True]
        drv = types.SimpleNamespace(minimized=lambda: small[0])
        self.assertTrue(live.put_away(self.ctx(), drv))  # that stops the macro, as ever
        self.signal.set()
        self.pause.look = lambda *_a: small.__setitem__(0, False) or (None, None)
        self.assertFalse(live.put_away(self.ctx(), drv))

    def test_the_game_is_not_brought_to_the_front(self):
        did = []
        self.signal.set()
        self.player.does = [lambda: did.append("paused")] * 3
        with mock.patch.object(live, "focus_game", lambda drv: did.append("front")):
            live.to_the_front(self.ctx(), None, 0.1)
        self.assertEqual(did, ["paused"] * 3 + ["front"])

    def test_getting_back_into_the_game(self):
        """Neither Reconnect nor the link while it is paused, and the wait for the game isn't over sooner."""
        did, paused = [], [True]
        drv = types.SimpleNamespace(minimized=lambda: paused[0], game_window=lambda: None, game_frame=lambda: None)

        def sleep(seconds):
            did.append(seconds)
            if seconds == 0:
                paused[0] = False
            self.clock.sleep(seconds)
        self.assertFalse(rejoin(drv, None, log=lambda m: None, sleep=sleep, launch=lambda link: did.append("launch"),
                                now=self.clock.now, timeout_s=30, paused=lambda: paused[0]))
        self.assertEqual(did[:4], [0, 3, "launch", 20])


class Nothing:
    """In the place of whatever a run opens and closes again. Keeps what it was made with."""

    made = {}

    def __init__(self, *args, **kw):
        Nothing.made[type(self).__name__] = kw
        self.menu_open, self.wait, self.until = False, None, 0.0

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def close(self):
        pass

    def event(self, *_a):
        pass

    def forget(self):
        pass

    hide = check = value = __call__ = lambda self, *_a, **_kw: None


class TheWholeRun(Case):
    def test_everything_in_it_knows_of_the_pause(self):
        """live.run itself, with nothing real in it."""
        fakes = {name: type(name, (Nothing,), {}) for name in (
            "OcrService", "SpareOcr", "Notifier", "ShopGuard", "DeathWatch", "CrabWatch", "Detect", "SprinklerSight",
            "FieldSight", "HiveSight", "HasteReader")}
        menus = {name: type(name, (Nothing,), {}) for name in ("QuestMenu", "QuestWatch")}
        frame = Frame.solid(8, 8, (9, 9, 9))
        drv = types.SimpleNamespace(minimized=lambda: False, game_window=lambda: (1, 0, 0, 9, 9),
                                    game_frame=lambda: frame)
        seen, tries, pointer = [], [], []

        def bring_back(*_a):
            tries.append(1)
            if len(tries) == 1:
                raise BrokenOff(MOVED)

        def make_tasks(ctx, settings, gather, names, fields, read, click, make_watch, pins):
            task, made = Task(), Nothing.made

            def work(ctx):
                watch = make_watch("a quest", None)
                asks = [made["ShopGuard"]["paused"], made["CrabWatch"]["paused"], watch.paused]
                seen.append([ask() for ask in asks])
                self.signal.set()
                seen.append([ask() for ask in asks])
                seen.append(made["DeathWatch"]["pause"] is self.pause)
                self.player.does = [lambda: seen.append(list(pointer))]
                ctx.aim_mouse()
                seen.append(self.signal.is_set())
                self.stop.set()
            task.run = work
            return [task]
        self.stop.pause = self.pause
        everything = dict(
            fakes, ScreenDriver=lambda: drv, focus_game=lambda _drv: True, game_is_on=lambda *_a: True, Hands=lambda: self.player,
            make_controller=lambda stop, armed: Controller(self.keys, self.clock, stop), make_tasks=make_tasks,
            bring_back=bring_back, take_honey=lambda *_a: None, bag_first=lambda _c: None, load_profile=lambda: None, at_hive=lambda _d: False,
            prompt_text=lambda *_a: "", save_run=lambda _s, name: "nowhere", aim=lambda _drv: pointer.append(1))
        with mock.patch.multiple(live, **everything), mock.patch.multiple(live.questlog, **menus), \
                mock.patch("bss.macro.now.save_run"):
            settings = {**live.macro_settings.DEFAULTS, "minutes": 10}
            ctx = live.run.__wrapped__(settings, stop=self.stop, print_fn=lambda *_a, **_kw: None)
        self.assertEqual((ctx.result, len(tries)), ("stopped", 2))
        self.assertEqual(seen, [[False] * 3, [True] * 3, True, [], False])
        self.assertIn("continued", ctx.events.counts)


class Threads(Case):
    def test_a_shop_the_player_opened(self):
        guard = ShopGuard(lambda: "Leave Shop", self.stop, paused=lambda: self.pause.on)
        self.signal.set()
        self.assertFalse(guard.check() or self.stop.is_set())
        self.signal.clear()
        self.assertTrue(guard.check() and self.stop.is_set())

    def test_a_shop_seen_just_as_it_was_paused(self):
        def read():
            self.signal.set()
            return "Leave Shop"
        self.assertFalse(ShopGuard(read, self.stop, paused=lambda: self.pause.on).check() or self.stop.is_set())

    def test_a_death_during_it(self):
        said = []
        watch = DeathWatch(lambda: lambda: True, log=lambda e, **i: said.append(e), pause=self.pause)
        self.signal.set()
        for _ in range(3):
            watch.look(lambda: True)
        watch.check()
        self.assertEqual((said, self.pause.lost), ([], "the character died"))
        self.assertRaises(BrokenOff, self.c.check_stop)

    def test_a_death_is_looked_for_in_new_pictures(self):
        """By the run's clock the first picture of a pause is new for all of it."""
        pictures = []

        def driver():
            return types.SimpleNamespace(game_frame=lambda: pictures.append(1) or Frame.solid(8, 8, (9, 9, 9)))
        with mock.patch.multiple(live, ScreenDriver=driver, load_profile=lambda: types.SimpleNamespace(detectors={}),
                                 shows_death=lambda frame, _empty, _ocr: len(pictures) == 3):
            look = live.death_look(None, self.clock)
            self.clock.stand_still()
            self.assertEqual([look() for _ in range(3)], [False, False, True])

    def test_a_death_during_one_that_was_over_before_the_run_noticed(self):
        self.signal.set()
        self.pause.lose("the character died")
        self.signal.clear()
        self.assertRaises(BrokenOff, self.c.check_stop)
        self.c.check_stop()

    def test_the_crab_is_not_looked_for(self):
        looked = []
        with mock.patch.object(crab, "EVERY", 0.005):
            watch = crab.CrabWatch(lambda: lambda: looked.append(1), paused=lambda: self.pause.on)
            watch.begin(mock.Mock())
            self.signal.set()
            with watch:
                time.sleep(0.05)
                self.assertEqual(looked, [])
                self.signal.clear()
                end = time.monotonic() + 5
                while not looked and time.monotonic() < end:
                    time.sleep(0.005)
        self.assertTrue(looked)

    def test_the_quest_menu_is_not_looked_at(self):
        glances = []
        menu = types.SimpleNamespace(glance=lambda title: glances.append(1))
        watch = quests.QuestWatch(None, lambda: menu, "x", None)
        watch.paused = lambda: self.pause.on
        self.signal.set()
        watch._start()
        time.sleep(0.05)
        self.assertEqual(glances, [])
        watch._halt(2)


if __name__ == "__main__":
    unittest.main()
