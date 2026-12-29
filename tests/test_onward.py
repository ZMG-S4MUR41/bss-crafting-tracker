"""From one field straight on to the next: the ways there, arriving, and when the character goes home instead."""

import json
import math
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro import live, onward, settings as st
from bss.macro.ahk import AhkPattern
from bss.macro.engine import TaskFailed
from bss.macro.errands import ErrandState
from bss.macro.middle import Found
from bss.macro.quests import Plan, Quest, parse_objective
from bss.macro.routes import RouteFailed, RouteRunner, load_route
from bss.macro.sprinkler import spin
from bss.macro.tasks import HOP, NIGHT, QuestTask, way_home
from tests import test_leash

LAP = "Loop 9 {\nnm_Walk(8, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nnm_Walk(6, BackKey)\n}"


class Ways(unittest.TestCase):
    def test_every_hop_leads_back_as_well(self):
        for (here, there), ((x, y), by) in onward.HOPS.items():
            back = onward.HOPS[there, here][0]
            self.assertLess(math.dist(back, (-x, -y)), 0.1, (here, there))
            self.assertLess(max(map(abs, onward.hop(here, there)["ends"])), 8)
            self.assertTrue(by)
        self.assertIsNone(onward.hop("Rose", "Clover"))

    def test_corner_after_corner(self):
        went = []
        ctx = types.SimpleNamespace(walker=types.SimpleNamespace(walk=lambda tiles, key: went.append((round(tiles, 1), key))))
        onward.walk(ctx, [(15, 0), (15, -20), (35, -20)], (1.5, -2))
        self.assertEqual(went, [(13.5, "d"), (2, "w"), (20, "s"), (20, "d")])

    def test_up_a_ledge(self):
        """The walk against it comes last, whichever way it is off to the other side, and one jump takes it up."""
        clock, went = FakeClock(), []
        c = Controller(RecordingBackend(clock), clock, threading.Event())
        walker = types.SimpleNamespace(walk=lambda tiles, key: went.append((round(tiles, 1), key)), refresh_speed=lambda: None,
                                       jump=lambda: went.append("jump"), cover=lambda tiles: went.append((tiles, sorted(c.held))))
        onward.walk(types.SimpleNamespace(walker=walker, controller=c), [(13, 0, "d"), (40, 0)], (1, 2))
        self.assertEqual(went, [(2, "s"), (15, "d"), "jump", (4, ["d"]), (23, "d")])
        self.assertFalse(c.held)

    def test_every_way_home_leads_to_the_row(self):
        for field in ("Cactus", "Spider", "Rose", "Pineapple", "Bamboo", "Blue Flower", "Clover", "Pine Tree", "Pumpkin",
                      "Strawberry", "Mushroom"):
            route = load_route(way_home(field))
            steps, tiles = onward.home_as_far_as_the_row(route)
            self.assertEqual(steps, len(route["steps"]) - 1, field)
            self.assertGreaterEqual(9.2 * onward.slot_for(tiles), tiles + 1, field)
        self.assertIsNone(onward.home_as_far_as_the_row({"steps": [{"walk": {"tiles": 1, "keys": ["w"]}}]}))

    def test_the_next_way_out_begins_there(self):
        """And only that one: after it the character stands at its own hive again. Between two hives it doesn't back up first:
        on 2026-12-29 it stood in the gap there and never got to the cannon."""
        ran = []
        with tempfile.TemporaryDirectory() as folder:
            for name, steps in (("natro_ramp", [{"walk": {"tiles": 10, "keys": ["s"]}},
                                                {"walk": {"tiles": {"per_slot": 9.2}, "keys": ["a"]}}]),
                                ("gtf_x", [{"route": "natro_ramp"}])):
                json_route = {"name": name, "lands": "field", "measured": False, "facing": "away_from_hive", "params": ["hive_slot"] * ("ramp" in name),
                              "steps": steps}
                (Path(folder) / f"{name}.json").write_text(json.dumps(json_route), encoding="utf-8")
            walker = types.SimpleNamespace(walk=lambda tiles, *keys, **_kw: ran.append(round(tiles, 1)))
            runner = RouteRunner(None, walker, lambda name: None, hive_slot=2, folder=Path(folder))
            runner.on_row = 5
            with mock.patch.object(RouteRunner, "check", lambda self, name: None):
                runner.run("gtf_x")
                runner.run("gtf_x")
        self.assertEqual((ran, runner.hive_slot, runner.on_row), ([46.0, 10, 18.4], 2, None))


class Arriving(unittest.TestCase):
    """The sprinkler ends in the middle of the next field, and the way home begins where it should."""

    def arrive(self, here, there, pattern, **more):
        s = json.loads(json.dumps(st.DEFAULTS))
        s["move"] = "walk"
        if pattern:
            s["fields"][there] = {"pattern": pattern, "minutes": 10}
        self.routes, view = [], st.natro_field(there)[0] if pattern else 0

        def ready(world, ctx):
            hop, start = onward.hop(here, there), (2.0, -1.5)
            x, y = onward.HOPS[here, there][0]
            world.x, world.y = spin((start[0] - x, start[1] - y), -view)
            world.start = world.x, world.y
            ctx.state["way_on"] = {**hop, "to": there, "from": here, "start": start}
            run = ctx.runner.run
            ctx.runner.run = lambda name: self.routes.append((name, (world.x, world.y))) or run(name)
            for name, value in more.items():
                setattr(ctx, name, value)
            self.ctx = ctx
        with mock.patch.object(st, "load_pattern", lambda name, folder=None: AhkPattern(LAP) if pattern else None):
            return test_leash.gather(s, there, 3, prepare=ready, home=True)

    def test_in_the_middle(self):
        for here, there in onward.HOPS:
            for pattern in (None, "x"):
                with self.subTest(here=here, there=there, pattern=pattern):
                    w = self.arrive(here, there, pattern)
                    self.assertIsNone(w.failed)
                    self.assertLess(math.hypot(*w.sprinkler), 5)  # up to 50 tiles, each step off by 3 %
                    self.assertEqual([name for name, _at in self.routes], [way_home(there)])
                    self.assertNotIn("way_on", self.ctx.state)

    def test_when_it_is_not_seen_to_be_there(self):
        sight = types.SimpleNamespace(look=lambda *a, **kw: None)
        lost = self.arrive("Cactus", "Pumpkin", "x", field_sight=sight, fields_here=lambda: ["Cactus"])
        self.assertIn("not seen to be in Pumpkin", lost.failed)
        self.assertEqual(self.ctx.state["field_here"], "Cactus")  # the way home from there
        self.arrive("Cactus", "Pumpkin", "x", field_sight=sight, fields_here=list)
        self.assertEqual(self.ctx.state["field_here"], "Cactus")  # nothing said of any field: where it came from
        self.assertIsNone(self.arrive("Cactus", "Pumpkin", "x", field_sight=sight, fields_here=lambda: ["Pumpkin"]).failed)
        for why, stays in (("more than one place fits", True), ("other flowers", False)):  # its own flowers, so it is there
            sight = types.SimpleNamespace(look=lambda *a, why=why, **kw: Found((0.0, 0.0), why))
            there = self.arrive("Cactus", "Pumpkin", "x", field_sight=sight, fields_here=lambda: ["Cactus"])
            self.assertEqual("not seen to be in Pumpkin" not in there.failed, stays, why)  # what the game says ends it later


def quest(giver, name, *objectives):
    return Quest(giver, name, [parse_objective(o) for o in objectives], len(objectives))


class GoingOn(unittest.TestCase):
    """QuestTask with stays that end right in the field."""

    WOLF = quest("Polar Bear", "Kebab", "Defeat 2 Werewolves. 1/2")
    BEETLES = quest("Bucko Bee", "Tour", "Defeat 9 Rhino Beetles. 1/9")

    def setUp(self):
        self.clock, self.did, self.events, self.plans = FakeClock(), [], [], []
        self.home, self.finished, self.fail, self.route_fails = None, [], None, False

        def run(name, first=0, end=None):
            self.did.append((name, end))
            if self.route_fails:
                raise RouteFailed(name, 0, {}, "reset", "wall")
        self.runner = types.SimpleNamespace(run=run, route=load_route, on_row=None)
        self.ctx = types.SimpleNamespace(
            state={"full_only": True}, controller=types.SimpleNamespace(clock=self.clock, wait=self.clock.sleep),
            log=lambda e, **i: self.events.append((e, i)), runner=self.runner, detect=lambda name: False)
        patch = mock.patch("bss.macro.tasks.walk_home", lambda ctx, bag=None, done=0: self.did.append(("home", bag)))
        patch.start()
        self.addCleanup(patch.stop)

    def plan(self, field, which=None, kind="mob"):
        which = which or self.BEETLES
        return Plan(field, "why", which, which.objectives[0], stage=1)

    def task(self, *plans, **more):
        self.plans = list(plans)

        def fight(field, check):
            def run(ctx):
                way = ctx.state.pop("way_on", None)
                self.did.append((field, "hop" if way and way["by"] else None))
                self.clock.sleep(45)
                if self.fail:
                    raise self.fail
                stay.left_for, stay.counted_up = "all of them beaten", 1
                if stay.may_go_on(ctx, stay.left_for, 5.0):
                    stay.out = {"bag": 5.0, "start": (1, 1)}
                else:
                    self.did.append(("home", 5.0))
            stay = types.SimpleNamespace(run=run, watch=None, field=field, out=None, left_for=None)
            return stay
        return QuestTask(lambda ctx, only=None: [self.WOLF, self.BEETLES],
                         lambda quests, ctx: self.plans.pop(0) if self.plans else None, None, "Pine Tree",
                         make_fight=fight, upcoming=lambda quests, ctx: list(self.plans), ways=True,
                         calls_home=lambda ctx: self.home, to_hand_in=lambda quests, ctx: self.finished, **more)

    def test_beside_it_on_foot_and_else_by_the_hives(self):
        self.task(self.plan("Cactus"), self.plan("Pumpkin"), self.plan("Rose")).run(self.ctx)
        ends = {f: len(load_route(way_home(f))["steps"]) - 1 for f in ("Pumpkin",)}
        self.assertEqual(self.did, [("Cactus", None), ("Pumpkin", "hop"), ("wf_pumpkin", ends["Pumpkin"]), ("Rose", None),
                                    ("home", 5.0)])
        self.assertEqual([i["how"] for e, i in self.events if e == "onward"], ["on foot", "by the hives"])
        self.assertTrue(self.ctx.state["need_convert"])
        self.assertIsNotNone(self.runner.on_row)

    def test_of_the_next_mobs_those_beside_it_first(self):
        t = self.task(self.plan("Spider"), self.plan("Clover"), self.plan("Bamboo"))
        t.run(self.ctx)
        self.assertEqual(self.did[:2], [("Spider", None), ("Bamboo", "hop")])

    def test_what_calls_it_home(self):
        for home, finished in (("a dispenser is ready", []), (None, [self.WOLF])):
            self.did, self.home, self.finished = [], home, finished
            self.task(self.plan("Cactus"), self.plan("Pumpkin")).run(self.ctx)
            self.assertEqual(self.did, [("Cactus", None), ("home", 5.0)])
        self.did, self.home, self.finished = [], None, []
        trip = Plan(None, "", self.WOLF, action="turn_in", giver="Polar Bear")
        self.task(self.plan("Cactus"), trip).run(self.ctx)
        self.assertEqual(self.did, [("Cactus", None), ("home", 5.0)])

    def test_which_stays_end_in_the_field(self):
        t = self.task()
        self.assertTrue(t.stays_out(self.ctx, "time", 40))
        self.assertFalse(t.stays_out(self.ctx, "time", None))
        self.assertFalse(t.stays_out(self.ctx, "time", 99.5))
        for why in ("bag full", "run time", NIGHT, HOP):
            self.assertFalse(t.stays_out(self.ctx, why, 5))
        self.ctx.deadline = self.clock.now() + 100
        self.assertFalse(t.stays_out(self.ctx, "time", 40))
        self.ctx.deadline, self.ctx.state["full_only"] = None, False  # honey is made after every stay
        self.assertFalse(t.stays_out(self.ctx, "time", 40))

    def test_not_for_ever(self):
        t = self.task(*[self.plan(f) for f in ("Cactus", "Pumpkin") * 9])
        t.run(self.ctx)
        self.assertEqual(len([d for d in self.did if d[0] in ("Cactus", "Pumpkin")]), t.ON_MOST)
        self.assertEqual(self.did[-1], ("home", 5.0))

    def test_a_way_that_fails(self):
        self.route_fails = True
        self.task(self.plan("Cactus"), self.plan("Rose")).run(self.ctx)
        self.assertEqual(self.did[-1], ("home", 5.0))
        self.assertEqual(self.did[-2][0], "wf_cactus")

    def test_a_hop_that_ends_elsewhere_is_taken_twice_at_most(self):
        t = self.task()
        for _ in range(3):
            self.fail, self.did, self.plans = None, [], [self.plan("Cactus"), self.plan("Pumpkin")]
            real = t.make_fight

            def fight(field, check, real=real):
                self.fail = onward.Astray("no") if field == "Pumpkin" and "way_on" in self.ctx.state else None
                return real(field, check)
            t.make_fight = fight
            if self.did_hop(t):
                continue
        self.assertEqual(t.astray, {("Cactus", "Pumpkin"): 2})
        self.assertEqual(t.field_failures, {})  # no fault of the field's
        self.assertIn("wf_cactus", [d[0] for d in self.did])

    def did_hop(self, t):
        try:
            t.run(self.ctx)
        except TaskFailed:
            return True

    def test_the_one_werewolf(self):
        self.task(self.plan("Cactus", self.WOLF)).run(self.ctx)
        self.assertEqual({f for (mob, f) in self.ctx.state["mob_visits"] if mob == "werewolf"},
                         {"Cactus", "Pumpkin", "Pine Tree"})

    def test_mobs_wait_until_a_stay_was_worth_it(self):
        t = self.task()
        self.assertTrue(t.can_wait(self.plan("Rose"), 200))
        self.assertFalse(t.can_wait(self.plan("Rose"), t.WAIT_S))
        self.assertFalse(t.can_wait(Plan(None, "", self.WOLF, action="turn_in"), 5))
        t.ways = False
        self.assertFalse(t.can_wait(self.plan("Rose"), 200))

    def test_what_a_stay_has_shown(self):
        told = []
        t = self.task(knows=lambda *a: told.append(a))
        t.quests = [self.WOLF, self.BEETLES]
        plan = self.plan("Bamboo")
        stay = types.SimpleNamespace(watch=types.SimpleNamespace(progress=(3, 9), done=None), left_for="time")
        t.learn(self.ctx, plan, stay)
        self.assertEqual((t.quests[1].objectives[0].have, told[-1][2]), (3, None))
        stay.watch.done, stay.left_for = "quest objective done", "quest objective done"
        t.learn(self.ctx, plan, stay)
        self.assertTrue(t.quests[1].done)
        self.assertEqual(told[-1][1:], ("Bucko Bee: Tour", plan.objective))
        self.assertFalse(self.BEETLES.done)


class MobTimes(unittest.TestCase):
    def test_kept_for_the_next_run(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            ErrandState(path).mark("wealth_clock", 1000.0, wait=5)
            self.assertTrue(ErrandState(path).keep_mobs({("spider", "Spider"): 1000.0, ("mantis", "Pine Tree"): 5000.0}))
            self.assertEqual(ErrandState(path).mobs(5100.0), {("mantis", "Pine Tree"): 5000.0})  # an hour is enough for all
            self.assertFalse(ErrandState(path).due("wealth_clock", 1001.0))
            clock = FakeClock()
            clock.sleep(30)
            ctx = types.SimpleNamespace(state={}, now=lambda: 5100.0, errands=ErrandState(path),
                                        controller=types.SimpleNamespace(clock=clock))
            live.mobs_from_before(ctx)
            self.assertEqual(ctx.state["mob_visits"], {("mantis", "Pine Tree"): clock.now() - 100})
            path.write_text('{"mobs": {"x": 1, "a@b": "c", "d@e": true}}', encoding="utf-8")
            self.assertEqual(ErrandState(path).mobs(2.0), {})


if __name__ == "__main__":
    unittest.main()
