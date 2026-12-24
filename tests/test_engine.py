import threading
import types
import unittest
from unittest import mock

from bss.core.contracts import Controller, FakeClock, RecordingBackend, StopRequested
from bss.macro.died import Died
from bss.macro.engine import Engine, Task, TaskFailed, load_fields, rest


def make_ctx(stop=None):
    clock = FakeClock()
    return types.SimpleNamespace(controller=Controller(RecordingBackend(clock), clock, stop))


class Counting(Task):
    def __init__(self, name, priority=0, cooldown_s=0.0, fail_times=0, seconds=1.0, max_failures=5):
        self.name, self.priority, self.cooldown_s = name, priority, cooldown_s
        self.fail_times, self.seconds, self.max_failures = fail_times, seconds, max_failures
        self.runs = 0

    def run(self, ctx):
        self.runs += 1
        ctx.controller.hold("w", self.seconds)
        if self.runs <= self.fail_times:
            raise TaskFailed("not yet")


class EngineTests(unittest.TestCase):
    def test_higher_priority_runs_first(self):
        ctx, order = make_ctx(), []
        a, b = Counting("gather", 1), Counting("quest", 5)
        eng = Engine(ctx, [a, b], log=lambda ev, **i: order.append((ev, i.get("task"))))
        eng.run(max_tasks=1)
        self.assertEqual(order[0], ("start", "quest"))

    def test_cooldown_lets_lower_priority_run(self):
        ctx = make_ctx()
        quest, gather = Counting("quest", 5, cooldown_s=100), Counting("gather", 1)
        Engine(ctx, [quest, gather]).run(max_tasks=4)
        self.assertEqual((quest.runs, gather.runs), (1, 3))

    def test_failure_recovers_and_retries(self):
        ctx, recovered = make_ctx(), []
        t = Counting("gather", fail_times=2)
        Engine(ctx, [t], recover=lambda c: recovered.append(c.controller.clock.now())).run(max_tasks=3)
        self.assertEqual((t.runs, len(recovered)), (3, 2))
        self.assertEqual(ctx.controller.held, set())

    def test_task_skipped_after_max_failures(self):
        ctx, events = make_ctx(), []
        bad = Counting("bad", 9, fail_times=99, max_failures=3)
        good = Counting("good", 1)
        result = Engine(ctx, [bad, good], log=lambda ev, **i: events.append((ev, i.get("task")))).run(max_tasks=6)
        self.assertEqual(result, "max tasks")
        self.assertEqual(bad.runs, 3)
        self.assertIn(("skip", "bad"), events)
        self.assertEqual(good.runs, 3)

    def test_a_task_that_rests_is_never_out_for_good(self):
        ctx, events = make_ctx(), []
        bad = Counting("bad", 9, fail_times=5, max_failures=3)
        bad.rest_s = 100
        Engine(ctx, [bad], log=lambda ev, **i: events.append((ev, round(ctx.controller.clock.now())))).run(max_tasks=6)
        self.assertEqual(bad.runs, 6)
        self.assertEqual([t for e, t in events if e == "rest"], [3, 104, 205])
        self.assertEqual([t for e, t in events if e == "done"], [306])

    def test_a_failure_after_hours_of_work_is_none_in_a_row(self):
        """A stay in the field for as long as the run goes on, and the connection is lost every few hours."""
        for seconds, rests in ((7200, 0), (60, 6)):
            ctx, events = make_ctx(), []
            stay = Counting("gather", fail_times=99, seconds=1, max_failures=3)
            stay.rest_s, stay.run = 600, lambda ctx, s=seconds: (ctx.controller.clock.sleep(s), Counting.run(stay, ctx))
            Engine(ctx, [stay], log=lambda ev, **i: events.append((ev, i.get("failures")))).run(max_tasks=8)
            self.assertEqual(len([e for e, _n in events if e == "rest"]), rests)
            self.assertEqual([n for e, n in events if e == "fail"], [1] * 8 if not rests else list(range(1, 9)))

    def test_all_skipped_ends(self):
        ctx = make_ctx()
        self.assertEqual(Engine(ctx, [Counting("bad", fail_times=99, max_failures=2)]).run(), "no tasks")

    def test_stop_mid_task_releases_keys(self):
        stop = threading.Event()
        ctx = make_ctx(stop)

        class Stopper(Task):
            name = "stopper"

            def run(self, ctx):
                ctx.controller.down("w", "d")
                stop.set()
                ctx.controller.wait(5)

        self.assertEqual(Engine(ctx, [Stopper()]).run(), "stopped")
        self.assertEqual(ctx.controller.held, set())
        ups = [k for _t, k, kind in ctx.controller.backend.events if kind == "up"]
        self.assertEqual(sorted(ups), ["d", "w"])


class Trouble(unittest.TestCase):
    """What goes wrong outside a task's own run doesn't end the run either."""

    def engine(self, tasks, **kw):
        self.ctx, self.events = make_ctx(), []
        now = self.ctx.controller.clock.now
        return Engine(self.ctx, tasks, log=lambda ev, **i: self.events.append((round(now()), ev, i)), **kw)

    def said(self, event):
        return [(t, i.get("task"), i.get("error")) for t, e, i in self.events if e == event]

    def test_recover_fails(self):
        def recover(ctx):
            ctx.controller.down("w")
            raise RuntimeError("couldn't get back into the game")
        task = Counting("quest", fail_times=6, max_failures=99)
        self.assertEqual(self.engine([task], recover=recover).run(max_tasks=7), "max tasks")
        at = [t for t, name, _e in self.said("fail") if name == "recover"]
        self.assertEqual([b - a for a, b in zip(at, at[1:])], [61, 121, 241, 301, 301])  # a pause and the task's second
        self.assertEqual(self.ctx.controller.held, set())

    def test_the_pauses_begin_anew_after_a_task_that_worked(self):
        task, broken = Counting("quest"), [True, True, False, True]

        def run(ctx):
            ctx.controller.wait(1)
            if broken.pop(0):
                raise TaskFailed("lost")
        task.run = run
        engine = self.engine([task], recover=mock.Mock(side_effect=TaskFailed("lost")))
        engine.run(max_tasks=4)
        self.assertEqual(round(self.ctx.controller.clock.now()), 4 + 60 + 120 + 60)

    def test_recover_is_stopped(self):
        engine = self.engine([Counting("quest", fail_times=9)], recover=mock.Mock(side_effect=StopRequested))
        self.assertEqual(engine.run(), "stopped")

    def test_a_death_between_two_tasks(self):
        task, recovered = Counting("quest"), []
        engine = self.engine([task], recover=recovered.append)
        raising = [None, Died("the character died"), None]
        self.ctx.controller.wait = lambda s: None
        self.ctx.controller.interrupt = lambda: self.raise_it(raising)
        self.assertEqual(engine.run(max_tasks=2), "max tasks")
        self.assertEqual((task.runs, len(recovered)), (2, 1))
        self.assertEqual(self.said("fail"), [(0, "between tasks", "Died: the character died")])

    @staticmethod
    def raise_it(errors):
        error = errors.pop(0) if errors else None
        if error:
            raise error

    def test_a_fault_that_stays_is_logged_with_its_place_and_not_in_a_quick_row(self):
        class Broken(Task):
            def ready(self, ctx):
                return {}["bag"]
        engine = self.engine([Broken()])
        self.ctx.deadline = 3600
        self.assertEqual(engine.run(), "stopped")
        self.assertAlmostEqual(self.ctx.controller.clock.now(), 3600)
        fails = self.said("fail")
        self.assertLess(len(fails), 20)
        self.assertRegex(fails[0][2], r"^KeyError: 'bag' \(test_engine.py, line \d+\)$")

    def test_windows_takes_no_key_ups(self):
        """On the lock screen: that error came out of the engine's own handling of the first."""
        task = Counting("quest", fail_times=1)
        engine = self.engine([task])
        self.ctx.controller.release_all = mock.Mock(side_effect=OSError("SendInput sent 0 events"))
        self.assertEqual(engine.run(max_tasks=2), "max tasks")
        self.assertEqual(task.runs, 2)

    def test_stop_and_end_during_a_pause(self):
        for how in ("stop", "end"):
            self.engine([])
            clock = self.ctx.controller.clock
            real = clock.sleep
            clock.sleep = lambda s: (real(s), how == "stop" and clock.now() > 70 and self.ctx.controller.stop.set())
            if how == "end":
                self.ctx.deadline = 70
            self.assertRaises(StopRequested, rest, self.ctx, 300)
            self.assertAlmostEqual(clock.now(), 70, delta=0.2)
            self.assertTrue(self.ctx.controller.stop.is_set())


class Fields(unittest.TestCase):
    def test_field_table(self):
        fields = load_fields()
        self.assertEqual(len(fields), 17)
        for name, info in fields.items():
            self.assertIn(info["colour"], ("white", "red", "blue", "mixed"), name)
            self.assertTrue(set(info["travel"]) <= {"walk", "cannon"}, name)


if __name__ == "__main__":
    unittest.main()
