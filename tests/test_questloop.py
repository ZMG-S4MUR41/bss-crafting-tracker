"""The loop round the quests: fields in turn, turning in and carrying on, and what goes into a run."""

import types
import unittest
from unittest import mock

from bss.core.contracts import FakeClock, StopRequested
from bss.macro.engine import TaskFailed
from bss.macro.quests import Objective, Plan, Quest
from bss.macro.tasks import GatherTask, QuestTask, RotationTask


def quest(giver, name, done=False, text="Collect 5 Pollen from the Rose Field."):
    return Quest(giver, name, [Objective(text, "pollen", "Rose", done=done)])


class Turns(unittest.TestCase):
    def ctx(self):
        self.events = []
        return types.SimpleNamespace(state={}, log=lambda e, **i: self.events.append((e, i)))

    def test_each_field_in_turn(self):
        went = []
        gathers = [types.SimpleNamespace(field=f, max_s=m * 60, run=lambda ctx, f=f: went.append(f))
                   for f, m in (("Pine Tree", 45), ("Rose", 10))]
        task, ctx = RotationTask(gathers), self.ctx()
        for _ in range(3):
            task.run(ctx)
        self.assertEqual(went, ["Pine Tree", "Rose", "Pine Tree"])
        self.assertEqual([i["minutes"] for _e, i in self.events], [45, 10, 45])

    def test_a_field_that_fails_does_not_hold_up_the_others(self):
        went = []

        def run(field):
            def go(ctx):
                went.append(field)
                if field == "Rose":
                    raise TaskFailed("no way in")
            return go
        task = RotationTask([types.SimpleNamespace(field=f, max_s=60, run=run(f)) for f in ("Rose", "Clover")])
        ctx = self.ctx()
        with self.assertRaises(TaskFailed):
            task.run(ctx)
        task.run(ctx)
        self.assertEqual(went, ["Rose", "Clover"])

    def test_waits_for_converting(self):
        ctx = self.ctx()
        ctx.state["need_convert"] = True
        self.assertFalse(RotationTask([]).ready(ctx))


class Staying(unittest.TestCase):
    """One field for the whole run stays out with a near-empty bag; with a turn or a quest its time is its time."""

    def test_who_stays(self):
        self.assertTrue(GatherTask("Rose", "gtf_rose").stay)
        self.assertFalse(GatherTask("Rose", "gtf_rose", stay=False).stay)
        self.assertFalse(GatherTask("Rose", "gtf_rose", check=lambda ctx: None).stay)
        self.assertTrue(GatherTask("Rose", "gtf_rose", check=lambda ctx: None, stay=True).stay)


class Trips(unittest.TestCase):
    """What QuestTask does with plans that aren't gathering."""

    def task(self, looks, plan, worked=True, stuck=None, auto=("Bucko Bee",)):
        self.events, self.trips, self.marks, self.gathered = [], [], [], []
        looks = iter(looks)
        self.ctx = types.SimpleNamespace(
            state={}, log=lambda e, **i: self.events.append((e, i)), now=lambda: 1000.0,
            errands=types.SimpleNamespace(mark=lambda name, now, wait=None: self.marks.append((name, wait))),
            controller=types.SimpleNamespace(clock=FakeClock()))

        def trip(ctx, p):
            self.trips.append((p.action, p.giver, p.colour))
            if isinstance(worked, Exception):
                raise worked
            return worked
        return QuestTask(lambda ctx, only=None: next(looks), lambda quests, ctx: plan,
                         lambda f, m, c: types.SimpleNamespace(run=lambda ctx: self.gathered.append((f, m))),
                         "Sunflower", minutes=None, trips=dict.fromkeys(("turn_in", "ant", "booster"), trip),
                         auto=auto, stuck=stuck)

    def test_turns_in_and_finds_the_new_quest(self):
        done, new = quest("Bucko Bee", "Goo", done=True), quest("Bucko Bee", "Picnic")
        t = self.task([[done], [new]], Plan(None, "", done, action="turn_in", giver="Bucko Bee"))
        t.run(self.ctx)
        self.assertEqual(self.trips, [("turn_in", "Bucko Bee", None)])
        self.assertEqual(self.gathered, [])
        self.assertEqual([i["new"] for _e, i in self.events if "new" in i], ["Bucko Bee: Picnic"])
        self.assertEqual(self.marks, [])

    def test_talked_but_nothing_new_waits_before_going_back(self):
        done = quest("Bucko Bee", "Goo", done=True)
        for after in ([done], []):
            t = self.task([[done], after], Plan(None, "", done, action="turn_in", giver="Bucko Bee"))
            t.run(self.ctx)
            self.assertEqual(self.marks, [("giver:Bucko Bee", 600)])

    def test_the_same_quest_again_is_a_new_one(self):
        done, again = quest("Bucko Bee", "Goo", done=True), quest("Bucko Bee", "Goo")
        t = self.task([[done], [again]], Plan(None, "", done, action="turn_in", giver="Bucko Bee"))
        t.run(self.ctx)
        self.assertEqual(self.marks, [])
        self.assertNotIn("Bucko Bee: Goo", t.told)  # told again when it is finished again

    def test_a_missed_trip_is_not_followed_up(self):
        done = quest("Bucko Bee", "Goo", done=True)
        t = self.task([[done]], Plan(None, "", done, action="turn_in", giver="Bucko Bee"), worked=False)
        t.run(self.ctx)
        self.assertEqual(self.marks, [])  # errands.py has set its own time to try again

    def test_ants_and_boosters(self):
        t = self.task([[]], Plan(None, "", None, action="booster", colour="blue"))
        t.run(self.ctx)
        self.assertEqual(self.trips, [("booster", None, "blue")])

    def test_a_stop_goes_through(self):
        t = self.task([[]], Plan(None, "", None, action="ant"), worked=StopRequested())
        with self.assertRaises(StopRequested):
            t.run(self.ctx)

    def test_only_the_others_are_left_to_the_player(self):
        quests = [quest("Bucko Bee", "Goo", done=True), quest("Polar Bear", "Pie", done=True)]
        t = self.task([quests], None)
        t.run(self.ctx)
        said = {i["done"]: i["message"] for _e, i in self.events if "done" in i}
        self.assertEqual(said, {"Bucko Bee: Goo": "finished", "Polar Bear: Pie": "finished: turn it in yourself"})

    def test_says_once_what_only_the_player_can_do(self):
        stuck = [("Bucko Bee: Picnic", "Feed 25 Blueberries to your Bees.")]
        t = self.task([[], []], None, stuck=lambda quests: stuck)
        t.run(self.ctx)
        t.run(self.ctx)
        self.assertEqual([i["needs_you"] for _e, i in self.events if "needs_you" in i], ["Bucko Bee: Picnic"])

    def test_gathers_for_the_fields_own_time(self):
        t = self.task([[]], Plan("Rose", "", quest("Bucko Bee", "Goo"), Objective("x", "pollen", "Rose")))
        t.run(self.ctx)
        self.assertEqual(self.gathered, [("Rose", None)])


class Stalled(unittest.TestCase):
    """An objective that gets nowhere mustn't keep the others waiting for ever."""

    def go(self, runs, goo_goes_up=False, fail=False):
        from bss.macro import quests as q
        from bss.macro.settings import DEFAULTS
        clock, went, n = FakeClock(), [], [0]
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=clock))

        def read(ctx, only=None):
            have = n[0] * 1000 if goo_goes_up else 5
            return [Quest("Riley Bee", "Goo", [q.parse_objective(f"Collect 9,000,000 Red Pollen. {have}/9,000,000"),
                                               q.parse_objective("Collect 5 Pollen from the Clover Field. Complete!")]),
                    Quest("Polar Bear", "Mix", [q.parse_objective("Collect 90 Pollen from the Bamboo Field.")])]

        def gather(field, minutes, check):
            def run(ctx):
                n[0] += 1
                clock.sleep(600)
                went.append(field)
                if fail:
                    raise TaskFailed("no")
            return types.SimpleNamespace(run=run)
        t = QuestTask(read, lambda quests, ctx: q.choose(quests, DEFAULTS, clock.now()), gather, "Sunflower")
        for _ in range(runs):
            try:
                t.run(ctx)
            except TaskFailed:
                pass
        self.assertFalse(any(x.done for x in t.without_stalled(clock.now())))  # set aside isn't finished
        return went

    def test_set_aside_for_an_hour_after_two_stays(self):
        went = self.go(10)
        self.assertEqual(went[:2], ["Rose", "Rose"])
        self.assertNotIn("Rose", went[2:7])  # 10 minutes each
        self.assertIn("Rose", went[7:])

    def test_not_while_it_goes_up(self):
        self.assertEqual(set(self.go(6, goo_goes_up=True)), {"Rose"})


class CommandLine(unittest.TestCase):
    def run_with(self, *args):
        from bss.macro import __main__ as cli
        from bss.macro import settings as st
        seen = {}
        fake = types.SimpleNamespace(run=lambda settings, **kw: seen.update(settings) or types.SimpleNamespace())
        with mock.patch.object(st, "load", lambda path=None: st.json.loads(st.json.dumps(st.DEFAULTS))), \
                mock.patch.dict("sys.modules", {"bss.macro.live": fake}), mock.patch("bss.macro.live", fake, create=True), \
                mock.patch("builtins.print"):
            cli.main(["run", *args])
        return seen

    def test_fields_with_their_minutes(self):
        s = self.run_with("--fields", "Pine Tree:45, rose:10, Clover")
        self.assertEqual((s["field"], s["rotation"]), ("Pine Tree", ["Pine Tree", "Rose", "Clover"]))
        self.assertEqual((s["fields"]["Pine Tree"]["minutes"], s["fields"]["Rose"]["minutes"]), (45, 10))
        self.assertNotIn("Clover", s["fields"])

    def test_one_field_is_not_a_rotation(self):
        self.assertEqual(self.run_with("--fields", "Rose:20")["rotation"], [])

    def test_givers_and_dispensers(self):
        s = self.run_with("--auto-quests", "bucko bee, Riley Bee", "--dispensers", "blueberry, ant pass")
        self.assertEqual(s["auto_quests"], ["Bucko Bee", "Riley Bee"])
        self.assertEqual(s["dispensers"], {"blueberry": True, "strawberry": False, "glue": False, "ant_pass": True})

    def test_a_misspelled_name_stops_it(self):
        with self.assertRaises(SystemExit):
            self.run_with("--auto-quests", "Buko")

    def test_off_unless_asked_for(self):
        s = self.run_with()
        self.assertEqual((s["auto_quests"], s["ant_quests"], any(s["dispensers"].values())), ([], False, False))


if __name__ == "__main__":
    unittest.main()
