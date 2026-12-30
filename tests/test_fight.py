"""Visits only for mobs: at most 45 seconds in the field, and nothing gathered there. When another quest wants something
from that field, it is an ordinary stay instead."""

import json
import math
import types
import unittest
from unittest import mock

from bss.core.contracts import FakeClock, StopRequested
from bss.macro import live
from bss.macro import quests as q
from bss.macro import settings as st
from bss.macro.ahk import AhkPattern
from bss.macro.engine import TaskFailed, load_fields
from bss.macro.fight import FIGHT_S, FightTask
from bss.macro.tasks import QuestTask
from tests import test_leash

DONE = "quest objective done"
LAP = "Loop 9 {\nnm_Walk(8, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nnm_Walk(6, BackKey)\n}"


class Watch:
    """progress(t): as quests.QuestWatch has it. at: when the objective is done."""

    def __init__(self, clock, progress=lambda t: None, at=None):
        self.clock, self.count, self.at, self.calls = clock, progress, at, []
        self.gave_up = self.lost = False

    done = property(lambda self: DONE if self.at is not None and self.clock.now() >= self.at else None)
    progress = property(lambda self: self.count(self.clock.now()))

    def open(self):
        self.calls.append("open")
        return True

    again = open

    def close(self):
        self.calls.append("close")

    def drop(self):
        self.calls.append("drop")


class Visit(unittest.TestCase):
    def visit(self, field="Rose", pattern=None, enough=None, prepare=None, **watch):
        """A whole visit in test_leash's pretend field, which really moves with the keys."""
        s = json.loads(json.dumps(st.DEFAULTS))
        s["move"] = "walk"
        if pattern:
            s["fields"][field] = {"pattern": pattern, "minutes": 10}
        self.pressed, self.home, self.places = [], None, []

        def ready(world, ctx):
            self.ctx, self.world = ctx, world
            world.task.watch = self.watch = Watch(world.clock, **watch)
            world.task.enough = enough
            down, run = world.key_down, ctx.runner.run

            def key_down(key):
                self.pressed.append(key)
                world.advance()
                self.places.append((world.x, world.y))
                down(key)
            world.key_down = key_down

            def route(name):
                world.advance()
                if not name.startswith("gtf"):
                    self.home = name, world.clock.now(), (world.x, world.y), set(world.held)
                else:
                    self.start = world.clock.now(), (world.x, world.y)
                run(name)
            ctx.runner.run = route
            if prepare:
                prepare(world, ctx)
        make = live.gather_task
        with mock.patch.object(test_leash, "gather_task", lambda *a, **kw: make(*a, **{**kw, "kind": FightTask})), \
                mock.patch.object(st, "load_pattern", lambda name, folder=None: AhkPattern(LAP) if pattern else None):
            world = test_leash.gather(s, field, 10, prepare=ready, home=True)
        self.fought = next((i for e, i in world.events if e == "fought"), None)
        return world

    def test_45_seconds_and_nothing_gathered(self):
        for field in ("Rose", "Bamboo", "Pine Tree", "Clover", "Pineapple", "Spider", "Strawberry"):
            for pattern in (None, "x"):
                with self.subTest(field=field, pattern=pattern):
                    w = self.visit(field, pattern)
                    self.assertIsNone(w.failed)
                    self.assertEqual(self.fought["reason"], "time")
                    stay = self.fought["seconds"]
                    self.assertLessEqual(stay, FIGHT_S)
                    self.assertGreater(stay, FIGHT_S - 5)
                    self.assertFalse({"1", "lmb"} & set(self.pressed))  # no sprinkler, no tool
                    self.assertEqual(self.watch.calls, ["open", "close"])
                    self.assertEqual(self.home[3], set())
                    self.assertFalse([e for e, _i in w.events if e in ("gathered", "sprinkler", "camera")])

    def test_it_stays_near_the_middle_and_the_way_home_starts_where_it_should(self):
        for pattern in (None, "x"):
            w = self.visit("Rose", pattern)
            late = self.places[-12:-3]
            self.assertLess(max(math.hypot(x, y) for x, y in late), 9, pattern)
            task = w.task
            want = task.leave_from if not pattern else tuple(
                s + a - m for s, a, m in zip(task.spot, test_leash.spin(task.leave_from, task.setup.turns),
                                             task.field_middle))
            self.assertLess(math.dist(self.home[2], want), 3, pattern)

    def test_it_leaves_when_the_part_is_done(self):
        self.visit(at=20)
        self.assertEqual(self.fought["reason"], DONE)
        self.assertLess(self.fought["seconds"], 24)

    def test_it_leaves_when_all_that_guard_the_field_are_beaten(self):
        def two(t):
            return 4 + (t > 15) + (t > 22), 12
        self.visit(enough=(4, 2), progress=two)
        self.assertEqual((self.fought["reason"], self.fought["more"]), ("all of them beaten", 2))
        self.assertLess(self.fought["seconds"], 26)
        self.visit(enough=(4, 2), progress=two, prepare=lambda world, ctx: setattr(world.task, "others", True))
        self.assertEqual(self.fought["reason"], "all of them beaten")  # a while for another kind that a quest asks for
        self.assertTrue(22 + 12 <= self.fought["seconds"] < 40, self.fought)
        self.visit(enough=(4, 2), progress=lambda t: (4 if t < 15 else 44, 120))  # misread
        self.assertEqual(self.fought["reason"], "time")
        self.visit(enough=(None, 2), progress=two)
        self.assertEqual((self.fought["reason"], self.fought["more"]), ("time", None))

    def test_another_field(self):
        def elsewhere(_world, ctx):
            ctx.fields_here = lambda: ["Clover"]
        w = self.visit(prepare=elsewhere)
        self.assertEqual(w.failed, "landed in Clover, not Rose")
        self.assertEqual(self.ctx.state["field_here"], "Clover")
        self.assertEqual(self.watch.calls[-1], "close")

    def test_the_feed_still_names_the_field_before(self):
        """2026-12-30: in Cactus, as the picture showed, and after 8 seconds "landed in Pine Tree"."""
        def before(world, ctx):
            ctx.fields_here = lambda: ["Clover"]

            def sure(*_a, **_kw):
                world.task.placed = True
                return True
            world.task.find_middle = sure
        w = self.visit(prepare=before)
        self.assertIsNone(w.failed)
        self.assertEqual(self.ctx.state.get("field_here"), "Rose")

    def test_no_connection(self):
        def lost(_world, ctx):
            ctx.detect = type("Detect", (), {"value": staticmethod(lambda n: 5),
                                             "__call__": lambda self, n: n == "disconnected"})()
        self.assertEqual(self.visit(prepare=lost).failed, "disconnected")

    def test_stopped(self):
        def stop(world, ctx):
            tend = world.task.tend_menu

            def tend_menu(ctx):
                tend(ctx)
                raise StopRequested
            world.task.tend_menu = tend_menu
        self.visit(prepare=stop)
        self.assertEqual(self.watch.calls[-1], "drop")
        self.assertIsNone(self.home)


def quest(giver, name, *objectives):
    return q.Quest(giver, name, [q.parse_objective(o) for o in objectives], len(objectives))


class WhichStay(unittest.TestCase):
    def setUp(self):
        self.clock, self.went = FakeClock(), []
        self.ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=self.clock))
        self.settings = {**st.DEFAULTS, "quest_order": "tasks", "auto_quests": ["Polar Bear", "Bucko Bee"]}

    def task(self, *quests, more=None):
        def ask(which):
            return lambda qs, ctx: which(qs, self.settings, self.clock.now(), ctx.state.get("mob_visits"),
                                         blocked=ctx.state.get("quest_blocked", ()))

        def made(kind, field, minutes=None):
            def run(ctx):
                self.went.append((kind, field, minutes, getattr(stay, "enough", None)))
                self.clock.sleep(45 if kind == "fight" else 300)
                stay.counted_up = more
            stay = types.SimpleNamespace(run=run, watch=None)
            return stay
        return QuestTask(lambda ctx, only=None: list(quests), ask(q.choose),
                         lambda f, mins, check, wish: made("gather", f, mins), "Sunflower",
                         make_fight=lambda f, check: made("fight", f), parts=ask(q.upcoming), upcoming=ask(q.upcoming))

    def test_only_for_the_mobs(self):
        self.task(quest("Polar Bear", "A", "Defeat 6 Scorpions. 2/6")).run(self.ctx)
        self.assertEqual(self.went, [("fight", "Rose", None, (2, 2))])
        self.assertEqual(self.ctx.state["mob_visits"], {("scorpion", "Rose"): 45})

    def test_another_quest_gathers_there_anyway(self):
        t = self.task(quest("Polar Bear", "A", "Defeat 6 Scorpions. 2/6"),
                      quest("Bucko Bee", "B", "Collect 90 Blue Bloom Petals in the Rose Field. 0/90"))
        t.run(self.ctx)
        self.assertEqual(self.went, [("gather", "Rose", 10, None)])
        self.assertEqual(self.ctx.state["mob_visits"][("scorpion", "Rose")], 45)  # beaten on the way

    def test_another_quest_gathers_elsewhere(self):
        t = self.task(quest("Polar Bear", "A", "Defeat 6 Scorpions. 2/6"),
                      quest("Bucko Bee", "B", "Collect 90 Blue Bloom Petals in the Clover Field. 0/90"))
        t.run(self.ctx)
        t.run(self.ctx)
        self.assertEqual([w[:2] for w in self.went], [("fight", "Rose"), ("gather", "Clover")])

    def test_rage_tokens_have_to_be_picked_up(self):
        any_mob = next((o for o in ("Collect 5 Rage Tokens. 0/5", "Defeat 5 Mobs. 0/5")
                        if q.parse_objective(o).mob == q.ANY_MOB), None)
        if any_mob is None:
            self.skipTest("no such wording")
        self.task(quest("Polar Bear", "A", any_mob)).run(self.ctx)
        self.assertEqual(self.went[0][0], "gather")

    def test_two_kinds_in_one_field(self):
        t = self.task(quest("Polar Bear", "A", "Defeat 6 Ladybugs. 2/6", "Defeat 6 Rhino Beetles. 1/6"))
        t.quests = [quest("Polar Bear", "A", "Defeat 6 Ladybugs. 2/6", "Defeat 6 Rhino Beetles. 1/6")]
        self.assertEqual([t.others_too(*x) for x in (("ladybug", "Clover"), ("ladybug", "Strawberry"))], [True, False])
        self.assertEqual((t.guards("ladybug", "Strawberry"), t.guards("rhino beetle", "Bamboo")), (2, 2))

    def test_one_that_was_not_beaten(self):
        """Once more after ten minutes, then after its usual time. A mob that is back in five minutes anyway isn't."""
        t = self.task(quest("Polar Bear", "A", "Defeat 6 Scorpions. 2/6"), more=0)
        t.run(self.ctx)
        self.assertEqual(self.ctx.state["mob_visits"][("scorpion", "Rose")], 45 - (20 - 10) * 60)
        t.run(self.ctx)  # nothing to do yet: the chosen field
        self.assertEqual(self.went[-1][:2], ("gather", "Sunflower"))
        self.clock.sleep(600)
        t.run(self.ctx)
        self.assertEqual(self.went[-1][:2], ("fight", "Rose"))
        self.assertEqual(self.ctx.state["mob_visits"][("scorpion", "Rose")], self.clock.now())
        self.assertEqual(t.sooner("ladybug", "Clover", 0), 0)
        self.assertEqual((t.sooner("spider", "Spider", None), t.sooner("spider", "Spider", 1)), (0, 0))


class Wired(unittest.TestCase):
    def test_the_runs_quest_task_has_it(self):
        from tests import test_questloop
        night = test_questloop.Night("test_goo_that_never_comes")
        night.setUp()
        self.addCleanup(night.doCleanups)
        night.menu, kinds, make = [quest("Polar Bear", "A", "Defeat 40 Scorpions. 2/40")], [], night.gather_task

        def gather_task(settings, field, *args, **kw):
            kinds.append((field, kw.get("kind")))
            return make(settings, field, *args, **kw)
        with mock.patch.object(night, "gather_task", gather_task):
            night.play(0.5, auto_quests=["Polar Bear"])
        self.assertEqual(kinds[0], ("Rose", FightTask))
        self.assertIn(("Pine Tree", None), kinds)
        self.assertEqual(night.stays[0][2] - night.stays[0][1], 45)


if __name__ == "__main__":
    unittest.main()
