"""The loop round the quests: fields in turn, turning in and carrying on, and what goes into a run."""

import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import FakeClock, StopRequested
from bss.macro.engine import TaskFailed
from bss.macro.errands import ErrandState
from bss.macro.quests import NAME_LOST, Objective, Plan, Quest, parse_objective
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

    def test_later_each_time_a_talk_brings_nothing(self):
        done = quest("Bucko Bee", "Goo", done=True)
        t = self.task([[done]] * 6, Plan(None, "", done, action="turn_in", giver="Bucko Bee"))
        for _ in range(3):
            t.run(self.ctx)
        self.assertEqual(self.marks, [("giver:Bucko Bee", 600), ("giver:Bucko Bee", 1200), ("giver:Bucko Bee", 2400)])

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


def menu_quest(giver, name, *texts):
    return Quest(giver, name, [parse_objective(t) for t in texts], len(texts))


GOO = menu_quest("Bucko Bee", "Goo", "Collect 5 Blue Goo. Complete! Talk to Gifted Bucko Bee.")
PICNIC = menu_quest("Bucko Bee", "Picnic", "Defeat 20 Ants. 0/20")
OTHER = menu_quest("Polar Bear", "Pie", "Collect 90 Pollen from the Bamboo Field. 10/90")


class HandedIn(unittest.TestCase):
    """A quest counts as handed in once: when, after the talk, the menu doesn't show it as finished any more."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state.json"
        self.counted, self.events, self.wall = [], [], 1_000_000.0

    def start(self, *looks, talks=True, plan=None):
        """A run (another process: only the file is the same). looks: what the menu shows, one after the other; the
        last one stays. talks: whether there is a conversation."""
        looks, clock = list(looks), FakeClock()
        state = ErrandState(self.path)
        ctx = types.SimpleNamespace(
            state={}, log=lambda e, **i: self.events.append((e, i)), now=lambda: self.wall, errands=state,
            controller=types.SimpleNamespace(clock=clock), handed_in=lambda *a: self.counted.append(a))

        def turn_in(ctx, plan):
            if talks:
                state.talked(plan.giver, plan.quest.name, self.wall)
            if isinstance(talks, Exception):
                raise talks
            return talks
        plans = [plan or Plan(None, "", GOO, action="turn_in", giver="Bucko Bee")]
        task = QuestTask(lambda ctx, only=None: looks.pop(0) if len(looks) > 1 else looks[0],
                         lambda quests, ctx: plans.pop() if plans else None,
                         lambda f, m, c: types.SimpleNamespace(run=lambda ctx: None), "Sunflower",
                         trips={"turn_in": turn_in}, auto=("Bucko Bee",))
        task.plans = plans
        return task, ctx

    def warned(self):
        return [i["message"] for e, i in self.events if e == "warn"]

    def test_counted_once(self):
        task, ctx = self.start([GOO, OTHER], [PICNIC, OTHER])
        for _ in range(3):
            task.run(ctx)
        self.assertEqual(self.counted, [("Bucko Bee", "Goo")])
        self.assertEqual([i for e, i in self.events if e == "handed_in"], [{"giver": "Bucko Bee", "quest": "Goo"}])
        task, ctx = self.start([PICNIC, OTHER], plan=Plan("Rose", "", OTHER, OTHER.objectives[0]))  # the next run
        task.run(ctx)
        self.assertEqual(len(self.counted), 1)

    def test_no_look_right_after(self):
        task, ctx = self.start([GOO, OTHER], None, None, [], [PICNIC, OTHER])
        for left in (3, 2, 1):
            self.assertEqual(self.counted, [])
            task.run(ctx)
        self.assertEqual(self.counted, [("Bucko Bee", "Goo")])

    def test_the_same_quest_again(self):
        again = menu_quest("Bucko Bee", "Goo", "Collect 5,000 Blue Goo. 20/5,000", "Defeat 5 Ants. 0/5")
        task, ctx = self.start([GOO, OTHER], [again, OTHER])
        task.run(ctx)
        self.assertEqual(self.counted, [("Bucko Bee", "Goo")])

    def test_it_only_looked_finished(self):
        """Read as finished once by mistake, and the talk brought nothing: it isn't a new round of it."""
        goo = "Collect 5,000 Blue Goo. 4,100/5,000"
        part = ["Defeat 5 Ants. 0/5", "Defeat 9 Ladybugs. Complete!"]
        for name, texts in (("Goo", [goo]), (NAME_LOST, [goo]), ("Goo", part)):
            with self.subTest(name):
                task, ctx = self.start([GOO, OTHER], [menu_quest("Bucko Bee", name, *texts), OTHER], [PICNIC, OTHER])
                task.run(ctx)
                task.run(ctx)
                self.assertEqual((self.counted, ctx.errands.talks()), ([], {}))

    def test_the_same_name_without_its_numbers_waits_for_a_better_look(self):
        unclear = menu_quest("Bucko Bee", "Goo", "Collect 5 Blue Goo.")
        task, ctx = self.start([GOO, OTHER], [unclear, OTHER])
        task.run(ctx)
        self.assertEqual(self.counted, [])
        task.read = lambda ctx, only=None: [GOO, OTHER]
        task.run(ctx)
        self.assertEqual((self.counted, ctx.errands.talks()), ([], {}))

    def test_still_there_as_finished(self):
        for name in ("Goo", "G0o", "Qoo Pienic", NAME_LOST):  # however its heading is read this time
            with self.subTest(name):
                self.events.clear()
                left = Quest("Bucko Bee", name, GOO.objectives, 1)
                task, ctx = self.start([GOO, OTHER], [left, OTHER], [PICNIC, OTHER])
                task.run(ctx)
                self.assertIn("wasn't handed in", " ".join(self.warned()))
                task.run(ctx)  # gone later: the player's doing
                self.assertEqual(self.counted, [])

    def test_missing_in_one_look_only(self):
        """A look that ends too early shows neither the old quest nor a new one. Taken for handed in after that, it
        was counted a second time when it really was."""
        task, ctx = self.start([OTHER, GOO], [OTHER], [OTHER, GOO])
        task.run(ctx)
        self.assertEqual(self.counted, [])
        task, ctx = self.start([OTHER, GOO], [OTHER], [OTHER], [OTHER, GOO])  # the look after the talk, read twice
        task.run(ctx)
        task.run(ctx)
        self.assertEqual((self.counted, ctx.errands.talks()), ([], {}))
        self.wall += 600
        task, ctx = self.start([OTHER, GOO], [OTHER])  # gone in the next look too: he had no other one
        task.run(ctx)
        self.assertEqual(self.counted, [])
        task.run(ctx)
        task.run(ctx)
        self.assertEqual(self.counted, [("Bucko Bee", "Goo")])

    def test_no_talk_no_count(self):
        task, ctx = self.start([GOO, OTHER], [PICNIC, OTHER], talks=False)
        task.run(ctx)
        task.run(ctx)
        self.assertEqual(self.counted, [])

    def test_the_way_home_failed(self):
        task, ctx = self.start([GOO, OTHER], [PICNIC, OTHER], talks=TaskFailed("couldn't reset to the hive"))
        with self.assertRaises(TaskFailed):
            task.run(ctx)
        task.run(ctx)
        self.assertEqual(self.counted, [("Bucko Bee", "Goo")])

    def test_stopped_before_the_look(self):
        for later, counted in ((300, [("Bucko Bee", "Goo")]), (3600, []), (-3600, [])):
            with self.subTest(later):
                del self.counted[:]
                self.events.clear()
                task, ctx = self.start([GOO, OTHER], [PICNIC, OTHER], talks=StopRequested())
                with self.assertRaises(StopRequested):
                    task.run(ctx)
                self.assertEqual(self.counted, [])
                self.wall += later
                for _ in range(2):
                    task, ctx = self.start([PICNIC, OTHER])
                    task.plans.clear()
                    task.run(ctx)
                self.assertEqual(self.counted, counted)
                self.assertEqual("not counted" in " ".join(self.warned()), not counted)
                self.assertEqual(ErrandState(self.path).talks(), {})

    def test_nothing_is_counted_twice_when_the_file_cannot_be_written(self):
        task, ctx = self.start([GOO, OTHER], [PICNIC, OTHER])
        with mock.patch.object(ErrandState, "_replace", side_effect=PermissionError):
            task.run(ctx)  # it never got into the file, so nothing can come back from there
        self.assertEqual(len(self.counted), 1)
        task, ctx = self.start([GOO, OTHER], None, [PICNIC, OTHER])
        task.run(ctx)
        with mock.patch.object(ErrandState, "_replace", side_effect=PermissionError):
            task.run(ctx)
        self.assertEqual(len(self.counted), 1)
        self.assertIn("not counted", self.warned()[-1])

    def test_without_anyone_who_counts(self):
        task, ctx = self.start([GOO, OTHER], [PICNIC, OTHER])
        del ctx.handed_in
        task.run(ctx)
        self.assertEqual(sum(e == "handed_in" for e, _i in self.events), 1)

    def test_a_list_that_cannot_be_written_does_not_end_the_run(self):
        task, ctx = self.start([GOO, OTHER], [PICNIC, OTHER])
        ctx.handed_in = mock.Mock(side_effect=PermissionError("in use"))
        task.run(ctx)
        self.assertIn("can't be written", self.warned()[-1])

    def test_kept_beside_the_errands(self):
        state = ErrandState(self.path)
        state.mark("ant_pass", 100.0)
        state.talked("Bucko Bee", "Goo", 100.0)
        state.mark("blueberry", 100.0)
        self.assertEqual(ErrandState(self.path).talks(), {"Bucko Bee": ("Goo", 100.0, False)})
        self.assertEqual(set(json.loads(self.path.read_text(encoding="utf-8"))["errands"]), {"ant_pass", "blueberry"})
        self.path.write_text('{"talks": {"Bucko Bee": 5, "Riley Bee": {"quest": null, "t": 1}, "x": {"quest": "y"}}}',
                             encoding="utf-8")
        self.assertEqual(ErrandState(self.path).talks(), {})


class LooksAgain(unittest.TestCase):
    """A long stay ends when there is something to do for a quest again, or an errand; the menu isn't read for it."""

    def stay(self, plan, read=(OTHER,), minutes=45, errand=None, deadline=None, make_watch=None, step=180):
        """One stay, with a check every 3 minutes: (why it ended, after how long, how often the menu was read)."""
        clock, reads, out = FakeClock(), [], []
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=clock), deadline=deadline)

        def look(ctx, only=None):
            reads.append(only)
            return list(read) if read is not None else None

        def gather(field, _minutes, check):
            stay = types.SimpleNamespace(field=field, watch=None)

            def run(ctx):
                while clock.now() < minutes * 60:
                    clock.sleep(step)
                    why = check(ctx)
                    if why:
                        return out.append((why, clock.now(), len(reads)))
                out.append((None, clock.now(), len(reads)))
            stay.run = run
            return stay
        self.task = QuestTask(look, lambda quests, ctx: plan(clock.now(), ctx), gather, "Pine Tree", minutes=None,
                              errand=errand, make_watch=make_watch)
        self.task.run(ctx)
        return out[0]

    def test_a_mob_is_back(self):
        mob = Plan("Rose", "Bucko Bee: Picnic - Defeat 3 Scorpions.", OTHER, OTHER.objectives[0])
        self.assertEqual(self.stay(lambda now, ctx: mob if now > 1000 else None),
                         (f"back to the quests: {mob.why}", 1080, 1))

    def test_a_field_that_was_left_alone(self):
        rose = Plan("Rose", "Rose", OTHER, OTHER.objectives[0])

        def plan(now, ctx):
            return None if "Rose" in ctx.state["quest_blocked"] else rose
        with mock.patch.object(QuestTask, "look", lambda self, ctx: self.field_failures.update(Rose=[2, 0.0]) or True):
            self.assertEqual(self.stay(plan)[1], QuestTask.FORGIVE_S + 180 - QuestTask.FORGIVE_S % 180)

    def test_a_field_that_cannot_be_reached_is_tried_less_and_less(self):
        """Each try ends the stay in the chosen field: every 10 minutes home and off again (simulated 2026-12-23)."""
        rose, tries = Plan("Rose", "Rose", OTHER, OTHER.objectives[0]), []

        def gather(field, minutes, check):
            def run(ctx):
                began = clock.now()
                if field == "Rose":
                    tries.append(clock.now() / 60)
                    raise TaskFailed("landed in Mushroom, not Rose")
                while clock.now() - began < 45 * 60 and not check(ctx):
                    clock.sleep(60)
            return types.SimpleNamespace(run=run, watch=None)
        clock = FakeClock()
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=clock), deadline=None)
        task = QuestTask(lambda ctx, only=None: [OTHER], lambda quests, ctx:
                         None if "Rose" in ctx.state["quest_blocked"] else rose, gather, "Pine Tree", minutes=None)
        while clock.now() < 4 * 3600:
            try:
                task.run(ctx)
            except TaskFailed:
                pass
        self.assertEqual(tries, [0, 0, 10, 30, 70, 150])

    def test_an_errand_that_nobody_does_ends_one_stay_only(self):
        """The engine leaves the dispensers out after five failures, and they stay ready."""
        clock, stays, ready = FakeClock(), [], ["glue"]

        def gather(field, minutes, check):
            def run(ctx):
                began, why = clock.now(), None
                while clock.now() - began < 45 * 60 and not why:
                    clock.sleep(60)
                    why = check(ctx)
                stays.append((why, (clock.now() - began) / 60))
            return types.SimpleNamespace(run=run, watch=None)
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=clock), deadline=None)
        task = QuestTask(lambda ctx, only=None: [OTHER], lambda quests, ctx: None, gather, "Pine Tree", minutes=None,
                         errand=lambda ctx: ready[0])
        for ready[0] in ("glue", "glue", "glue", "ant pass", None, "ant pass"):
            task.run(ctx)
        self.assertEqual(stays, [("glue", 10), (None, 45), (None, 45), ("ant pass", 10), (None, 45), ("ant pass", 10)])

    def test_nothing_new_stays(self):
        self.assertEqual(self.stay(lambda now, ctx: None), (None, 45 * 60, 1))

    def test_not_just_before_the_end(self):
        rose = Plan("Rose", "Rose", OTHER, OTHER.objectives[0])
        self.assertEqual(self.stay(lambda now, ctx: rose if now > 1000 else None, minutes=20, deadline=1300)[0], None)

    def test_a_menu_that_could_not_be_read(self):
        self.assertEqual(self.stay(lambda now, ctx: None, read=None), ("another look at the quest menu", 720, 1))

    def test_a_dispenser_is_ready(self):
        for plan in (None, Plan("Rose", "Rose", OTHER, OTHER.objectives[0])):
            why, after, _reads = self.stay(lambda now, ctx: plan, errand=lambda ctx: "ant pass dispenser is ready")
            self.assertEqual((why, after), ("ant pass dispenser is ready", 720))  # 10 minutes in the field at least

    def test_a_dispenser_while_the_menu_is_open(self):
        """check isn't asked then, so the watch asks; and being called away isn't the objective being done."""
        watch = types.SimpleNamespace(done=None, called=False)
        rose = Plan("Rose", "Rose", OTHER, OTHER.objectives[0])

        def run(ctx):
            self.asked = watch.call()
            ctx.controller.clock.sleep(700)
            watch.done, watch.called = watch.call(), True
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=FakeClock()))
        task = QuestTask(lambda ctx, only=None: [OTHER], lambda quests, ctx: rose,
                         lambda f, m, c: types.SimpleNamespace(run=run), "Pine Tree", errand=lambda ctx: "glue",
                         make_watch=lambda title, objective: watch)
        task.run(ctx)
        self.assertEqual((self.asked, watch.done, task.doubted), (None, "glue", set()))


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
        self.assertEqual(s["dispensers"], {"blueberry": True, "strawberry": False, "glue": False, "ant_pass": True,
                                            "wealth_clock": False})
        self.assertTrue(self.run_with("--dispensers", "Wealth Clock")["dispensers"]["wealth_clock"])

    def test_a_misspelled_name_stops_it(self):
        with self.assertRaises(SystemExit):
            self.run_with("--auto-quests", "Buko")

    def test_off_unless_asked_for(self):
        s = self.run_with()
        self.assertEqual((s["auto_quests"], s["ant_quests"], any(s["dispensers"].values())), ([], False, False))


if __name__ == "__main__":
    unittest.main()
