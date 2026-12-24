import threading
import types
import unittest

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro.engine import Engine, Task, TaskFailed, load_fields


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


class Fields(unittest.TestCase):
    def test_field_table(self):
        fields = load_fields()
        self.assertEqual(len(fields), 17)
        for name, info in fields.items():
            self.assertIn(info["colour"], ("white", "red", "blue", "mixed"), name)
            self.assertTrue(set(info["travel"]) <= {"walk", "cannon"}, name)


if __name__ == "__main__":
    unittest.main()
