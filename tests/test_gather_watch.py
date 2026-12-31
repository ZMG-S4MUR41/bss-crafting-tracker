"""Gathering with the quest menu open: leaving the moment the objective is done, also in the middle of a round, and what
happens to the menu on every way out of the field."""

import math
import threading
import types
import unittest
from unittest import mock

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend, StopRequested
from bss.core.input import FocusGuard, FocusLost
from bss.macro import live
from bss.macro import settings as st
from bss.macro.ahk import AhkPattern, Hands, LeaveRound
from bss.macro.engine import Engine, TaskFailed
from bss.macro.errands import DispenserTask
from bss.macro.leash import Leash, LeashedHands
from bss.macro.middle import Found
from bss.macro.movement import Directions, Walker
from bss.macro.patterns import get_pattern, run_pattern
from bss.macro.quests import Objective, Plan, Quest
from bss.macro.sprinkler import Track, spin
from bss.macro.tasks import GatherTask, QuestTask
from bss.macro.webhook import Notifier
from tests.test_leash import gather

DONE = "quest objective done"


class Watch:
    """A pretend quests.QuestWatch. Notes every call with the time and the keys down; fails[i]: the i-th show does."""

    def __init__(self, clock, keys, at=None, fails=(), lost_at=(), progress=lambda t: None):
        self.clock, self.keys, self.at, self.fails = clock, keys, at, list(fails)
        self.lost_at, self.count = list(lost_at), progress
        self.calls, self.gave_up, self.lost_now, self.shows = [], False, False, 0
        self.raises = {}

    def note(self, name):
        self.calls.append((name, self.clock.now(), set(self.keys())))
        if name in self.raises:
            raise self.raises[name]

    def show(self, name):
        self.note(name)
        failed = self.shows < len(self.fails) and self.fails[self.shows]
        self.shows += 1
        self.clock.sleep(3)
        self.lost_now = failed
        self.gave_up = self.shows >= 3 and all(self.fails[self.shows - 3:self.shows]) and len(self.fails) >= self.shows
        return not failed

    def open(self):
        return self.show("open")

    def again(self):
        return self.show("again")

    def close(self):
        self.note("close")

    def drop(self):
        self.note("drop")

    @property
    def done(self):
        return DONE if self.at is not None and self.clock.now() >= self.at else None

    @property
    def lost(self):
        if self.lost_at and self.clock.now() >= self.lost_at[0]:
            self.lost_at.pop(0)
            self.lost_now = True
        return self.lost_now

    @property
    def progress(self):
        return self.count(self.clock.now())

    @property
    def names(self):
        return [c[0] for c in self.calls]


class Pinned(Watch):
    """The same of a quest that is pinned: it can begin before the sprinkler stands."""
    pinned, little = True, True

    def begin(self):
        self.note("begin")
        return True


class Stay(unittest.TestCase):
    """Whole gathers in test_leash's pretend field, which really moves with the keys."""

    LONG = ("Loop 3 {\nnm_CameraRotation(\"Right\", 2)\nnm_CameraRotation(\"Up\", 2)\nnm_Walk(6, FwdKey)\n"
            "nm_Walk(9, RightKey)\nnm_Walk(6, BackKey)\nnm_Walk(9, LeftKey)\nSleep(4000)\n}\n"
            "nm_CameraRotation(\"Left\", 6)\nnm_CameraRotation(\"Down\", 6)")
    WATCH = Watch
    LAP = "Loop 9 {\nnm_Walk(8, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nnm_Walk(6, BackKey)\n}"

    def stay(self, text=LAP, field="Mushroom", seed=0, setup=None, prepare=None, minutes=10, seen=0.6, **watch):
        s = st.json.loads(st.json.dumps(st.DEFAULTS))
        s["move"] = "walk"
        if text:
            s["fields"][field] = {"pattern": "x", "minutes": minutes, **(setup or {})}

        def ready(world, ctx):
            task = world.task
            self.ctx, self.home = ctx, None
            self.watch = task.watch = self.WATCH(world.clock, lambda: world.held, **watch)
            task.max_s, task.stay, ctx.deadline = minutes * 60, False, None
            ctx.aim_mouse = lambda: self.watch.calls.append(("aim", world.clock.now(), set(world.held)))
            self.sight = ctx.sprinkler
            real = ctx.runner.run

            def run(route):
                if not route.startswith("gtf") and self.home is None:
                    world.advance()
                    stands = world.sprinkler or (0.0, 0.0)
                    from_sprinkler = spin((world.x - stands[0], world.y - stands[1]),
                                          -(task.setup.turns if task.setup else 0))
                    self.home = types.SimpleNamespace(
                        route=route, at=world.clock.now(), turn=world.turn, tilt=world.tilt, held=set(world.held),
                        off=math.dist(from_sprinkler, [a - b for a, b in zip(task.leave_from, task.stands)]),
                        menu=self.sight.menu_open)
                real(route)
            ctx.runner.run = run
            if prepare:
                prepare(world, ctx)
        with mock.patch.object(st, "load_pattern", lambda name, folder=None: AhkPattern(text) if text else None):
            world = gather(s, field, minutes, seed=seed, prepare=ready, seen=seen)
        self.gathered = next((i for e, i in world.events if e == "gathered"), None)
        return world

    def test_leaves_in_the_middle_of_a_round(self):
        for seed in range(6):
            w = self.stay(at=60, seed=seed)
            self.assertEqual((w.failed, self.gathered["reason"]), (None, DONE))
            self.assertEqual(self.gathered["cycles"], 2)  # a round is 37 s and more
            closed = next(t for n, t, _k in self.watch.calls if n == "close")
            self.assertLess(closed, 62.5)
            self.assertLess(self.home.off, 3, "the way home starts from the setup's leaving spot")
            self.assertEqual((self.home.held, self.home.menu), (set(), False))

    def test_the_cameras_turns_and_tilt_are_undone(self):
        for turns in (0, 1, -2):
            for at in (30, 34, 38, 42, 46):
                w = self.stay(self.LONG, at=at, setup={"turns": turns}, seed=at)
                self.assertEqual(self.gathered["reason"], DONE)
                self.assertLess(next(t for n, t, _k in self.watch.calls if n == "close"), at + 3)
                self.assertEqual(((self.home.turn + st.natro_field("Mushroom")[0]) % 8, self.home.tilt), (0, 0))
                self.assertLess(self.home.off, 3)
                self.assertEqual(w.task.track.tilt, 0)

    def test_a_built_in_pattern_too(self):
        w = self.stay(None, field="Sunflower", at=40)
        self.assertEqual((w.failed, self.gathered["reason"]), (None, DONE))
        self.assertLess(self.home.off, 2.5)

    def test_the_menu_is_only_touched_with_nothing_held(self):
        self.stay(at=200, lost_at=(60, 120))
        self.assertEqual([n for n in self.watch.names if n != "aim"], ["open", "again", "again", "close"])
        for name, _t, held in self.watch.calls:
            self.assertEqual(held, set(), name)
        # and the pointer goes back before the button goes down again
        names = self.watch.names
        self.assertTrue(all(names[i + 1] == "aim" for i, n in enumerate(names) if n != "aim"))

    def test_the_sight_knows_when_the_menu_is_open(self):
        seen = []

        def prepare(world, ctx):
            once = ctx.sprinkler.once
            ctx.sprinkler.once = lambda *a: seen.append((world.clock.now(), ctx.sprinkler.menu_open)) or once(*a)
            ctx.sprinkler.menu_open = False
        self.stay(at=90, prepare=prepare)
        opened, closed = (next(t for n, t, _k in self.watch.calls if n == name) for name in ("open", "close"))
        during = {is_open for t, is_open in seen if opened + 3 < t < closed}
        self.assertEqual(during, {True})
        self.assertEqual({is_open for t, is_open in seen if t < opened or t >= closed}, {False})

    def test_time_up_and_bag_full_close_it_too(self):
        self.stay(minutes=2)
        self.assertEqual((self.gathered["reason"], self.watch.names[-2:]), ("time", ["close", "aim"]))

        def full(world, ctx):
            ctx.detect.value = lambda n: 99.0
            world.task.check_gathering = lambda ctx: None
        with mock.patch.object(GatherTask, "hold_place"):
            self.stay(prepare=lambda world, ctx: setattr(world.task, "until_pct", 5))
        self.assertEqual((self.gathered["reason"], self.watch.names[-2:]), ("bag full", ["close", "aim"]))
        self.assertIsNotNone(self.home)

    def test_the_runs_end_closes_it_when_it_stays_in_the_field(self):
        w = self.stay(prepare=lambda world, ctx: setattr(ctx, "deadline", 90))
        self.assertEqual((self.gathered["reason"], self.watch.names[-2:]), ("run time", ["close", "aim"]))
        self.assertIsNone(self.home)
        self.assertIsNone(w.failed)

    def test_a_first_round_broken_off_still_looks_which_field_it_is(self):
        def elsewhere(world, ctx):
            ctx.fields_here = lambda: ["Rose"]
        w = self.stay(at=20, prepare=elsewhere)
        self.assertIn("landed in Rose", w.failed)
        self.assertEqual(self.ctx.state["field_here"], "Rose")
        self.assertEqual(self.watch.names[-2:], ["close", "aim"])

    def test_no_wait_for_pollen_when_it_is_done_in_the_first_round(self):
        with mock.patch.object(GatherTask, "check_gathering") as check:
            self.stay(at=20)
        check.assert_not_called()
        self.assertEqual(self.gathered["cycles"], 1)

    def test_a_failure_closes_it_before_the_way_home(self):
        def lost(world, ctx):
            world.task.find_again = mock.Mock(side_effect=TaskFailed("sprinkler lost"))
            ctx.sprinkler.once = ctx.sprinkler.look = lambda *a: None
        w = self.stay(prepare=lost)
        self.assertEqual(w.failed, "sprinkler lost")
        self.assertEqual(self.watch.names[-2:], ["close", "aim"])
        self.assertEqual(self.watch.calls[-1][2], set())
        self.assertFalse(self.sight.menu_open)

    def test_no_input_without_a_connection(self):
        class Detect:
            value = staticmethod(lambda n: 5.0)

            def __call__(self, name):
                return self.clock.now() > 60

        def cut(world, ctx):
            ctx.detect = Detect()
            ctx.detect.clock = world.clock
        w = self.stay(prepare=cut)
        self.assertEqual(w.failed, "disconnected")
        self.assertEqual([n for n in self.watch.names if n != "aim"], ["open", "drop"])
        self.assertFalse(self.sight.menu_open)

    def test_a_stop_in_the_middle_of_a_round_sends_nothing(self):
        def stop(world, ctx):
            sleep = world.clock.sleep

            def later(s):
                sleep(s)
                if world.clock.now() > 60:
                    ctx.controller.stop.set()
            world.clock.sleep = later
        w = self.stay(prepare=stop)
        self.assertIsNone(self.gathered)
        self.assertEqual([n for n in self.watch.names if n != "aim"], ["open", "drop"])
        self.assertEqual(w.held, set())

    def test_no_click_into_another_window_after_a_failure(self):
        def away(world, ctx):
            def fail(ctx):
                ctx.controller.stop.set()  # as FocusGuard does it: the next check raises
                raise TaskFailed("landed in Rose")
            world.task.check_field = fail
        w = self.stay(prepare=away)
        self.assertIsNone(w.failed)  # the stop is what comes out
        self.assertEqual([n for n in self.watch.names if n != "aim"], ["open", "drop"])

    def test_a_menu_that_will_not_close_hides_no_failure(self):
        def broken(world, ctx):
            world.task.check_field = mock.Mock(side_effect=TaskFailed("landed in Rose"))
            world.task.watch.raises["close"] = OSError("no window")
        w = self.stay(prepare=broken)
        self.assertEqual(w.failed, "landed in Rose")
        self.assertEqual(self.watch.names[-2:], ["close", "drop"])
        self.assertTrue(any("not closed" in i.get("message", "") for e, i in w.events if e == "warn"))

    def test_the_old_check_takes_over_when_it_gives_up(self):
        asked = []

        def prepare(world, ctx):
            world.task.check = lambda ctx: asked.append(world.clock.now()) or (DONE if len(asked) == 2 else None)
        self.stay(fails=(True, True, True), prepare=prepare, minutes=20)
        self.assertEqual([n for n in self.watch.names if n != "aim"], ["open", "again", "again", "close"])
        self.assertEqual((len(asked), self.gathered["reason"]), (2, DONE))
        self.assertGreater(asked[1] - asked[0], 179)

    def test_no_old_check_while_the_menu_is_open(self):
        self.stay(prepare=lambda world, ctx: setattr(world.task, "check", self.fail), minutes=8)
        self.assertEqual(self.gathered["reason"], "time")

    def test_progress_once_a_minute_and_not_on_discord(self):
        w = self.stay(text="nm_Walk(4, FwdKey)\nnm_Walk(4, BackKey)", minutes=6,
                      progress=lambda t: (int(t) * 1000, 36_000_000) if t < 200 else (200_000, 36_000_000))
        said = [i["progress"] for e, i in w.events if e == "quest"]
        at = [int(s.split(",")[0]) for s in said]
        self.assertTrue(all(b - a >= 60 for a, b in zip(at[:-1], at[1:-1])), said)
        self.assertEqual((len(said), said[-1]), (5, "200,000/36,000,000"))  # nothing more once it stands still
        sent = []
        hook = {**st.DEFAULTS["webhook"], "on": True, "url": "https://discord.com/api/webhooks/12345/" + "a" * 30,
                "groups": dict.fromkeys(st.DEFAULTS["webhook"]["groups"], True)}
        n = Notifier({**st.DEFAULTS, "webhook": hook})
        n._put = lambda *a, **k: sent.append(a)
        n.event("quest", {"progress": said[0]})
        self.assertEqual(sent, [])



class AlreadyThere(unittest.TestCase):
    """2026-12-31: 90,000 pollen were there before the sprinkler was, and it gathered on for 20 s."""
    WATCH, LAP, stay = Pinned, Stay.LAP, Stay.stay
    SETUP = {"turns": 2, "sprinkler": "Upper Left", "distance": 6}

    def come(self, at, text=Stay.LAP, sure="", little=True, **kw):
        def prepare(world, ctx):
            def look(*_a):
                world.advance()
                return Found((-world.x, -world.y), sure)
            ctx.field_sight, self.watch.little = types.SimpleNamespace(look=look), little
        return self.stay(text, setup=self.SETUP, prepare=prepare, at=at, **kw)

    def off(self, world):
        """How far from where the way home begins, with no sprinkler to see it by."""
        t = world.task
        goal = [s + a - m for s, a, m in zip(t.spot, spin(t.leave_from, t.setup.turns), t.field_middle)] if t.ahk else (
            t.leave_from)
        return math.dist((world.x, world.y), goal if t.ahk else spin(goal, world.turn))

    def test_it_leaves_without_a_sprinkler(self):
        for at in (0, 5):  # done on the way there, or in the field's middle with the tool
            for text in (self.LAP, None):
                w = self.come(at, text)
                self.assertEqual((w.failed, self.gathered["reason"], self.gathered["cycles"]), (None, DONE, 0), text)
                self.assertEqual((w.presses, w.sprinkler), (0, None))
                self.assertLess(self.home.at, at + 12)
                self.assertLess(self.off(w), 1.5)
                self.assertEqual((self.home.held, w.task.stayed), (set(), 0.0))
                self.assertEqual([n for n in self.watch.names if n != "aim"], ["begin", "close"])

    def test_not_for_long(self):
        """What takes longer is gathered as ever, and the quest isn't shown a second time."""
        for little in (True, False):
            w = self.come(90, little=little)
            self.assertEqual((w.failed, self.gathered["reason"], w.presses), (None, DONE, 1))
            self.assertGreater(self.gathered["cycles"], 0)
            self.assertLess(self.home.off, 3)
            self.assertEqual([n for n in self.watch.names if n != "aim"], ["begin", "close"])

    def test_done_while_the_sprinkler_is_placed(self):
        seen = 0
        for at in (2, 2.5, 3, 3.5, 4, 5, 7, 9):
            w = self.come(at, little=False)
            self.assertEqual((w.failed, self.gathered["reason"]), (None, DONE))
            self.assertLess(self.home.at, at + 14)
            if w.sprinkler and not self.gathered["cycles"]:
                seen += 1
                self.assertLess(self.home.off, 3)
        self.assertGreater(seen, 1)

    def test_not_sure_where_it_stands_it_places_the_sprinkler(self):
        w = self.come(0, sure="other flowers")
        self.assertEqual((self.gathered["reason"], self.gathered["cycles"], w.presses), (DONE, 0, 1))

    def test_whatever_goes_wrong_ends_the_looks(self):
        for error, last in ((StopRequested(), "drop"), (TaskFailed("x"), "close")):
            def prepare(world, ctx):
                ctx.field_sight = types.SimpleNamespace(look=mock.Mock(side_effect=error))
            self.stay(self.LAP, setup=self.SETUP, prepare=prepare)
            self.assertEqual([n for n in self.watch.names if n != "aim"], ["begin", last])


class Boundaries(unittest.TestCase):
    """Where a round may be broken off."""

    def setUp(self):
        self.clock = FakeClock()
        self.c = Controller(RecordingBackend(self.clock), self.clock, threading.Event())
        self.walker = Walker(self.c, lambda: 27.0)
        self.track = Track(None)

    def test_never_with_a_key_down(self):
        asked = []
        hands = Hands(self.walker, self.track, lambda: asked.append(set(self.c.held)) and None)
        AhkPattern("Send(\"{w down}\")\nWalk(3)\nSend(\"{d down}\")\nWalk(3)\nSend(\"{w up}\")\nWalk(3)\n"
                   "Send(\"{d up}\")\nSleep(500)\nnm_Walk(3, FwdKey, LeftKey)\nSend(\"{space}\")").run(hands)
        self.assertEqual(asked, [set()] * 4)  # before w, the pause, the diagonal, the jump

    def test_the_count_is_right_there(self):
        hands = Hands(self.walker, self.track, lambda: DONE if self.clock.now() > 1 else None)
        with self.assertRaisesRegex(LeaveRound, DONE):
            AhkPattern("Loop 9 {\nnm_Walk(3, FwdKey)\nnm_Walk(3, RightKey)\n}").run(hands)
        self.assertEqual(self.track.place, (3, 6))  # 0.44 s a step, and it is asked before each

    def test_a_long_pause_is_no_obstacle(self):
        for leash in (None, Leash((20.0, 20.0), self.track, self.clock.now)):
            began = self.clock.now()

            def leave():
                return DONE if self.clock.now() > began + 5 else None
            hands = LeashedHands(self.walker, self.track, leash, leave) if leash else \
                Hands(self.walker, self.track, leave)
            with self.assertRaises(LeaveRound):
                AhkPattern("Sleep(60000)").run(hands)
            self.assertLess(self.clock.now() - began, 7)

    def test_a_pause_is_as_long_as_before(self):
        AhkPattern("Sleep(3500)").run(Hands(self.walker, self.track, lambda: None))
        self.assertAlmostEqual(self.clock.now(), 3.5)

    def test_on_a_leash_also_while_a_key_is_held_all_the_time(self):
        leash = Leash((30.0, 30.0), self.track, self.clock.now)
        hands = LeashedHands(self.walker, self.track, leash, lambda: DONE if self.clock.now() > 2 else None)
        with self.assertRaises(LeaveRound):
            AhkPattern("Send(\"{w down}\")\nLoop 30 {\nnm_Walk(3, RightKey)\nnm_Walk(3, LeftKey)\n}").run(hands)
        self.assertLess(self.clock.now(), 4)
        self.assertEqual(self.c.held, set())

    def test_a_built_in_pattern_without_a_leash_walks_back_to_its_start(self):
        for name in ("snake", "corner_x_snake", "squares"):
            for at in (0.5, 1.5, 3, 5):
                self.setUp()
                walked = Track(None)
                walker = types.SimpleNamespace(walk=lambda t, *k: (self.walker.walk(t, *k), walked.moved(k, t)))
                why = run_pattern(walker, Directions(invert_lr=True), get_pattern(name),
                                  lambda: DONE if self.clock.now() > at else None)
                self.assertEqual(why, DONE)
                self.assertLess(math.dist(walked.place, (0, 0)), 0.36)

    def test_not_where_the_count_cannot_be_trusted(self):
        ctx = types.SimpleNamespace(controller=self.c)
        task = GatherTask("Coconut", "gtf_coconut", ahk=AhkPattern("Sleep(1)"), setup=st.FieldSetup(pattern="x"))
        task.watch = types.SimpleNamespace(done=DONE)
        task.track, task.leash, task.centred, task.held_back = self.track, types.SimpleNamespace(walls=set()), True, []
        self.track.last_seen = 0.0
        self.clock.sleep(20)
        self.assertEqual(task.leave_now(ctx), DONE)
        task.held_back = [(0.5, -9.0), (0.0, -8.0)]  # a palm stops it in every round
        self.assertIsNone(task.leave_now(ctx))
        self.track.last_seen = 18.0
        self.assertEqual(task.leave_now(ctx), DONE)
        task.leash, task.centred = None, False  # leans on a wall, and nothing says where that is
        self.assertIsNone(task.leave_now(ctx))

    def test_a_pattern_that_zoomed_in_is_zoomed_out_again(self):
        task = GatherTask("Rose", "gtf_rose", ahk=AhkPattern("Send(\"{i 3}\")\nnm_Walk(3, FwdKey)\nSend(\"{o 3}\")"),
                          setup=st.FieldSetup(pattern="x"), click=False)
        task.watch = types.SimpleNamespace(done=None)
        task.leave_now = lambda ctx: DONE if self.clock.now() > 0.2 else None
        zooms = []
        self.walker.zoom_out = lambda: zooms.append("out")
        self.assertEqual(task.one_cycle(types.SimpleNamespace(walker=self.walker, controller=self.c)), DONE)
        self.assertEqual(zooms, ["out"])


class ForAQuest(unittest.TestCase):
    """QuestTask gives the stay its watch."""

    def go(self, plan, make_watch):
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=FakeClock()))
        gather = types.SimpleNamespace(run=lambda ctx: None, watch="none yet")
        QuestTask(lambda ctx, only=None: [], lambda quests, ctx: plan, lambda *_args: gather, "Sunflower",
                  make_watch=make_watch).run(ctx)
        return gather.watch

    def test_with_an_objective(self):
        o = Objective("Collect 5 Pollen from the Rose Field.", "pollen", "Rose")
        plan = Plan("Rose", "", Quest("Bucko Bee", "Goo", [o]), o)
        watch = self.go(plan, lambda title, objective: types.SimpleNamespace(done=None, of=(title, objective)))
        self.assertEqual(watch.of, ("Bucko Bee: Goo", o))
        self.assertIsNone(self.go(plan, None))

    def test_not_there_and_back_for_ever(self):
        """The watch sees it done by its colours; the words at the hive say it isn't, time and again."""
        o = Objective("Collect 5 Pollen from the Rose Field.", "pollen", "Rose")
        plan = Plan("Rose", "", Quest("Bucko Bee", "Goo", [o]), o)
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=FakeClock()))
        watches = []

        def make_gather(_field, _minutes, _check, _wish):
            gather = types.SimpleNamespace(watch=None)
            gather.run = lambda ctx: watches.append(bool(gather.watch))
            return gather
        task = QuestTask(lambda ctx, only=None: [plan.quest],
                         lambda quests, ctx: plan if any(q.objectives for q in quests) else None, make_gather, "Sunflower",
                         make_watch=lambda title, objective: types.SimpleNamespace(done="quest objective done"))
        for _ in range(4):
            task.run(ctx)
        self.assertEqual(watches, [True, False, False, False])  # the third as there is nothing else to do
        self.assertGreater(task.stays[task._key(plan.quest, o)][2], 0)  # set aside for an hour

    def test_not_for_the_field_in_between(self):
        self.assertIsNone(self.go(None, lambda *a: self.fail("nothing to watch for")))


class Wiring(unittest.TestCase):
    """What live.py gives the menu and its thread."""

    def test_every_click_and_scroll_is_checked(self):
        did, front = [], [True]
        drv = types.SimpleNamespace(game_frame=None, game_window=None, click=lambda x, y: did.append("click"),
                                    wheel=lambda x, y, n: did.append(n))
        guard = FocusGuard(RecordingBackend(FakeClock()), lambda: front[0])
        c = Controller(guard, FakeClock(), threading.Event())
        mouse = live.CheckedMouse(drv, c.check_stop)
        mouse.click(1, 2)
        mouse.wheel(1, 2, 12)
        mouse.wheel(1, 2, -5)
        self.assertEqual(did, ["click", 5, 5, 2, -5])
        drv.wheel = lambda x, y, n: did.append(n) or front.__setitem__(0, False)  # Roblox is left while it scrolls
        del did[:]
        with self.assertRaises(FocusLost):
            mouse.wheel(1, 2, 30)
        with self.assertRaises(StopRequested):
            mouse.click(1, 2)
        self.assertEqual(did, [5])

    def test_the_threads_menu_cannot_click(self):
        with mock.patch.object(live, "ScreenDriver") as driver:
            menu = live.quest_eyes(None)
        self.assertEqual(sorted(vars(menu.driver)), ["game_frame", "game_window"])
        self.assertIs(menu.driver.game_frame, driver.return_value.game_frame)

    def test_the_second_text_reader(self):
        made = []

        def make():
            made.append(mock.Mock(return_value={"lines": []}))
            return made[-1]
        live.SpareOcr(make).close()
        self.assertEqual(made, [])  # a run without quests starts none
        spare = live.SpareOcr(make)
        self.assertEqual([spare(Frame.solid(1, 1, (0, 0, 0))), spare("x")], [{"lines": []}] * 2)
        self.assertEqual(len(made), 1)
        made[0].side_effect = lambda *a: spare.close() or {}  # the run ends during a look
        spare("x")
        self.assertEqual(made[0].close.call_count, 2)
        self.assertIsNone(spare("x"))
        self.assertEqual(made[0].call_count, 3)

    def test_the_quest_task_gets_it(self):
        ctx = types.SimpleNamespace(errands=None, state={})
        make = object()
        tasks = live.make_tasks(ctx, {**st.DEFAULTS, "mode": "quests"}, None, (), {}, None, make_watch=make)
        self.assertIs(tasks[-1].make_watch, make)
        self.assertIsNone(tasks[-1].errand)  # no dispenser is switched on

    def test_a_dispenser_calls_it_home(self):
        clock, due = FakeClock(), []
        ctx = types.SimpleNamespace(errands=types.SimpleNamespace(due=lambda name, now: name in due), now=lambda: 0.0,
                                    controller=types.SimpleNamespace(clock=clock), deadline=3600, state={})
        dispensers = {**st.DEFAULTS["dispensers"], "ant_pass": True}
        for mode in ("quests", "field"):
            gather = types.SimpleNamespace()
            tasks = live.make_tasks(ctx, {**st.DEFAULTS, "mode": mode, "dispensers": dispensers}, gather, (), {}, None)
            errand = tasks[-1].errand if mode == "quests" else gather.check
            due[:] = ["blueberry"]  # not switched on
            self.assertIsNone(errand(ctx))
            due[:] = ["ant_pass"]
            self.assertEqual(errand(ctx), "ant pass dispenser is ready")
            both = {**dispensers, "wealth_clock": True}
            tasks = live.make_tasks(ctx, {**st.DEFAULTS, "mode": mode, "dispensers": both}, gather, (), {}, None)
            due[:] = ["ant_pass", "wealth_clock"]  # called home for the one that is then collected
            ctx.settings = {"dispensers": both}
            self.assertEqual((tasks[-1].errand if mode == "quests" else gather.check)(ctx), "wealth clock is ready")
            self.assertEqual(DispenserTask.next(ctx), "wealth_clock")
            ctx.deadline = 300  # it would be home too late for the trip
            self.assertIsNone(errand(ctx))
            ctx.deadline = 3600


class Recovering(unittest.TestCase):
    def test_the_menu_is_closed_before_recover(self):
        """Through the engine, as in a run."""
        order, clock = [], FakeClock()
        c = Controller(RecordingBackend(clock), clock, threading.Event())
        ctx = types.SimpleNamespace(state={}, log=lambda e, **i: None, controller=c, walker=Walker(c, lambda: 27.0),
                                    runner=types.SimpleNamespace(run=lambda r: None), detect=lambda name: False)
        ctx.detect = type("D", (), {"value": lambda s, n: 5.0, "__call__": lambda s, n: False})()
        task = GatherTask("Rose", "gtf_rose", sprinkler_key=None)
        task.watch = Watch(clock, lambda: c.held)
        task.check_field = mock.Mock(side_effect=TaskFailed("landed in Clover"))
        Engine(ctx, [task], recover=lambda ctx: order.append(list(task.watch.names))).run(max_tasks=1)
        self.assertEqual(order, [["open", "close"]])


if __name__ == "__main__":
    unittest.main()
