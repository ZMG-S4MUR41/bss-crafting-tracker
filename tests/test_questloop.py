"""The loop round the quests: fields in turn, turning in and carrying on, and what goes into a run."""

import copy
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import BrokenOff, Controller, FakeClock, RecordingBackend, StopRequested
from bss.macro import errands, live
from bss.macro.engine import Engine, TaskFailed, load_fields
from bss.macro.errands import ErrandState
from bss.macro.fight import FightTask

from bss.macro.quests import NAME_LOST, Objective, Plan, Quest, load_data, parse_objective
from bss.macro.settings import DEFAULTS
from bss.macro.tasks import ConvertTask, GatherTask, QuestTask, RotationTask, beesmas_turn, took_its_turn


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


class TakingTurns(unittest.TestCase):
    """Beesmas quests and the givers' share the time in the fields."""

    def test_whose_turn(self):
        ctx, snow, tour = types.SimpleNamespace(state={}), quest("", "Bucko Bee's Snow Machine"), quest("Bucko Bee", "Tour")
        self.assertFalse(beesmas_turn(ctx))  # the givers' first
        for q, seconds, after in ((None, 900, False), (tour, 600, True), (snow, 300, True), (snow, 400, False),
                                  (tour, 9999, True)):
            took_its_turn(ctx, q, seconds)
            self.assertIs(beesmas_turn(ctx), after, (q and q.title, seconds))
        took_its_turn(ctx, quest("", "Brown Bear's Frost Forge"), 9999)  # not a known one, but choose() counts it as such
        self.assertFalse(beesmas_turn(ctx))
        ctx.state["turns"] = {True: 800.0, False: 3500.0}
        took_its_turn(ctx, snow, 2701)  # what it missed for hours isn't all made up for at once
        self.assertFalse(beesmas_turn(ctx))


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
                         lambda f, m, *_: types.SimpleNamespace(run=lambda ctx: self.gathered.append((f, m))),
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

    def test_a_beesmas_quest_handed_in(self):
        """It comes only once, and its giver may have no other: no reason to doubt it, or to wait before the next talk."""
        done, tour, more = quest("", "Beesmas Begins", done=True), quest("Bucko Bee", "Tour"), quest("", "Beesmas Goes On")
        for after, new in (([tour], None), ([tour, more], "Beesmas Goes On")):
            t = self.task([[done, tour], after], Plan(None, "", done, action="turn_in", giver="Bee Bear"))
            t.quests = [done, tour]
            t.run(self.ctx)
            self.assertEqual((self.marks, [i["new"] for _e, i in self.events if "new" in i]), ([], [new]))
        # the same talk brought his other quest once more: that one is told about again when it is finished
        snow = quest("", "Bucko Bee's Snow Machine", done=True)
        t = self.task([[snow, tour], [tour]], Plan(None, "", snow, action="turn_in", giver="Bucko Bee"))
        t.quests, t.told, t.doubted = [snow, tour], {tour.title}, {("x", "y")}
        t.run(self.ctx)
        self.assertEqual((tour.title in t.told, len(t.doubted)), (False, 0))
        t = self.task([[done, tour]] * 2, Plan(None, "", done, action="turn_in", giver="Bee Bear"))
        t.run(self.ctx)
        self.assertEqual(self.marks, [("giver:Bee Bear", 600)])  # still there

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

    def test_a_beesmas_quest_beside_the_one_that_keeps_coming(self):
        def snow(end):
            return menu_quest("", "Bucko Bee's Snow Machine", f"Collect 9 Snowflakes. {end}")
        done, goo = snow("Complete! Talk to Gifted Bucko Bee."), quest("Bucko Bee", "Goo", done=True)
        # Bucko took Goo and had no new one: his other quest, still to do, isn't taken for it
        t = self.task([[goo, snow("0/9")], [snow("0/9")]], Plan(None, "", goo, action="turn_in", giver="Bucko Bee"))
        t.run(self.ctx)
        self.assertEqual(self.marks, [("giver:Bucko Bee", 600)])
        # the finished ones: Bucko's is handed in, Panda's is told once and left to the player
        panda = menu_quest("", "Panda Bear's Snowbear", "Defeat 5 Spiders. Complete! Talk to Panda Bear.")
        t = self.task([[done, panda], [done, panda]], None)
        t.run(self.ctx)
        t.run(self.ctx)
        self.assertEqual([(i["done"], i["message"]) for _e, i in self.events if "done" in i], [
            ("Bucko Bee's Snow Machine", "finished"), ("Panda Bear's Snowbear", "finished: turn it in yourself")])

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
            controller=types.SimpleNamespace(clock=clock, wait=clock.sleep), handed_in=lambda *a: self.counted.append(a))

        def turn_in(ctx, plan):
            if talks:
                state.talked(plan.giver, plan.quest.name, self.wall)
            if isinstance(talks, Exception):
                raise talks
            return talks
        plans = [plan or Plan(None, "", GOO, action="turn_in", giver="Bucko Bee")]
        task = QuestTask(lambda ctx, only=None: looks.pop(0) if len(looks) > 1 else looks[0],
                         lambda quests, ctx: plans.pop() if plans else None,
                         lambda f, m, *_: types.SimpleNamespace(run=lambda ctx: None), "Sunflower",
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

    def test_a_beesmas_quest(self):
        """It counts when it is gone from the menu, whatever his other quest looks like, and only once."""
        name, tour = "Bucko Bee's Snow Machine", menu_quest("Bucko Bee", "Tour", "Collect 9 Blue Goo. 5/9")
        snow = menu_quest("", name, "Collect 9 Snowflakes. Complete! Talk to Gifted Bucko Bee.")
        plan = Plan(None, "", snow, action="turn_in", giver="Bucko Bee")
        for after, counted in ([tour, OTHER], [("Bucko Bee", name)]), ([tour, snow, OTHER], []):
            del self.counted[:]
            task, ctx = self.start([tour, snow, OTHER], after, plan=plan)
            for _ in range(3):
                task.run(ctx)
            self.assertEqual(self.counted, counted)

    def test_no_look_right_after(self):
        # each look that can't be read is taken three times
        task, ctx = self.start([GOO, OTHER], *[None] * 6, [], [PICNIC, OTHER])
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
        task, ctx = self.start([GOO, OTHER], None, None, None, [PICNIC, OTHER])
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
        ctx = types.SimpleNamespace(state={}, log=None, deadline=deadline,
                                    controller=types.SimpleNamespace(clock=clock, wait=clock.sleep))

        def look(ctx, only=None):
            reads.append(only)
            return list(read) if read is not None else None

        def gather(field, _minutes, check, _wish):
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

        def gather(field, minutes, check, _wish):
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
        self.assertEqual(tries, [0, 0, 10, 30, 70, 130, 190])  # and then every hour

    def test_an_errand_that_nobody_does_ends_one_stay_only(self):
        """The engine leaves the dispensers out after five failures, and they stay ready."""
        clock, stays, ready = FakeClock(), [], ["glue"]

        def gather(field, minutes, check, _wish):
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

    def test_an_errand_that_another_one_went_before(self):
        """The clock got ready on the way home and was collected first: the glue isn't one that nobody does."""
        clock, stays, collected = FakeClock(), [], ["wealth_clock", None, "glue"]

        def gather(field, minutes, check, _wish):
            def run(ctx):
                began, why = clock.now(), None
                while clock.now() - began < 45 * 60 and not why:
                    clock.sleep(60)
                    why = check(ctx)
                stays.append((why, (clock.now() - began) / 60))
            return types.SimpleNamespace(run=run, watch=None)
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=clock), deadline=None)
        task = QuestTask(lambda ctx, only=None: [OTHER], lambda quests, ctx: None, gather, "Pine Tree", minutes=None,
                         errand=lambda ctx: "glue")
        task.run(ctx)
        for name in collected:
            with mock.patch.object(errands.DispenserTask, "next", return_value=name), \
                    mock.patch.object(errands, "collect", return_value="collected"):
                errands.DispenserTask().run(ctx)
            task.run(ctx)
        self.assertEqual(stays, [("glue", 10), ("glue", 10), (None, 45), ("glue", 10)])

    def test_an_errand_that_fails_is_not_done(self):
        ctx = types.SimpleNamespace(state={}, log=None)
        with mock.patch.object(errands.DispenserTask, "next", return_value="glue"), \
                mock.patch.object(errands, "collect", side_effect=TaskFailed("no way home")):
            with self.assertRaises(TaskFailed):
                errands.DispenserTask().run(ctx)
        self.assertEqual(ctx.state, {})

    def test_nothing_new_stays(self):
        self.assertEqual(self.stay(lambda now, ctx: None), (None, 45 * 60, 1))

    def test_not_just_before_the_end(self):
        rose = Plan("Rose", "Rose", OTHER, OTHER.objectives[0])
        self.assertEqual(self.stay(lambda now, ctx: rose if now > 1000 else None, minutes=20, deadline=1300)[0], None)

    def test_a_menu_that_could_not_be_read(self):
        self.assertEqual(self.stay(lambda now, ctx: None, read=None), ("another look at the quest menu", 728, 3))

    def test_a_menu_that_can_be_read_the_second_time(self):
        for bad in (1, 2):
            looks = [None] * bad + [[OTHER]]
            rose = Plan("Rose", "Rose", OTHER, OTHER.objectives[0])
            clock, went = FakeClock(), []
            ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=clock, wait=clock.sleep))
            QuestTask(lambda ctx, only=None: looks.pop(0), lambda quests, ctx: rose if quests else None,
                      lambda f, m, *_: types.SimpleNamespace(run=lambda ctx: went.append(f)), "Pine Tree").run(ctx)
            self.assertEqual((went, looks, clock.now()), (["Rose"], [], 4 * bad))

    def test_a_stay_that_you_broke_off_in_a_pause_is_none(self):
        """Two of them mustn't set the objective aside for having brought nothing."""
        rose = Plan("Rose", "Rose", OTHER, parse_objective("Collect 9,000 Pollen from the Rose Field. 5/9,000"))
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=FakeClock()))

        def run(ctx):
            raise BrokenOff("you moved")
        task = QuestTask(lambda ctx, only=None: [OTHER], lambda quests, ctx: rose,
                         lambda f, m, *_: types.SimpleNamespace(run=run), "Pine Tree")
        for _ in range(4):
            self.assertRaises(BrokenOff, task.run, ctx)
        self.assertEqual((task.stays, task.field_failures), ({}, {}))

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
                         lambda f, m, *_: types.SimpleNamespace(run=run), "Pine Tree", errand=lambda ctx: "glue",
                         make_watch=lambda title, objective: watch)
        task.run(ctx)
        self.assertEqual((self.asked, watch.done, task.doubted), (None, "glue", set()))


class PartByPart(unittest.TestCase):
    """The new order: a stay ends when something that comes first can be done."""

    PETALS = Quest("Bucko Bee", "Petals", [parse_objective("Catch 50 Blue Bloom Petals in the Clover Field. 4/50")], 1)
    POLAR = Quest("Polar Bear", "Poppers", [parse_objective("Defeat 30 Ladybugs. 18/30")], 1)

    def setUp(self):
        self.clock, self.stays, self.back = FakeClock(), [], lambda ctx: False
        self.ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=self.clock))
        self.petals = Plan("Clover", "petals", self.PETALS, self.PETALS.objectives[0], stage=2)
        self.mob = Plan("Strawberry", "ladybugs", self.POLAR, self.POLAR.objectives[0], stage=1)

        def gather(field, minutes, check, _wish):
            def run(ctx):
                began, stay.left_for = self.clock.now(), None
                while self.clock.now() - began < (minutes or 45) * 60 and not stay.left_for:
                    self.clock.sleep(30)
                    stay.left_for = stay.watch.call()
                stay.watch.called = bool(stay.left_for)
                self.stays.append((field, self.clock.now() - began))
            stay = types.SimpleNamespace(field=field, run=run, watch=None)
            return stay
        self.task = QuestTask(lambda ctx, only=None: [self.PETALS, self.POLAR],
                              lambda quests, ctx: self.mob if self.back(ctx) else self.petals, gather, "Pine Tree",
                              minutes=None, upcoming=lambda quests, ctx: [self.petals],
                              make_watch=lambda title, objective: types.SimpleNamespace(done=None, called=False, progress=None))

    def test_a_mob_is_back(self):
        self.back = lambda ctx: self.clock.now() > 1000 and not ctx.state.get("mob_visits", {}).get(("ladybug", "Strawberry"))
        for _ in range(3):
            self.task.run(self.ctx)
        self.assertEqual(self.stays, [("Clover", 1020), ("Strawberry", 180), ("Clover", 2700)])
        self.assertEqual(self.task.no_use, {})

    def test_what_never_comes_up_at_the_hive_ends_one_stay_only(self):
        """No home and out again for ever: once for it, and not again for a quarter of an hour."""
        self.back = lambda ctx: ctx is not self.ctx
        for _ in range(3):
            self.task.run(self.ctx)
        self.assertEqual(self.stays, [("Clover", 120), ("Clover", 900), ("Clover", 900)])
        self.task.time_passed(100)
        self.assertEqual(list(self.task.no_use.values()), [self.clock.now() - 900 + 900 - 100])

    def test_looking_ahead_changes_nothing(self):
        self.ctx.state.update(mob_visits={("ladybug", "Strawberry"): 5.0})
        before = dict(self.ctx.state)
        self.back = lambda ctx: ctx.state["mob_visits"][("ladybug", "Clover")] == 200  # that guards this field: fought here
        self.clock.sleep(200)
        self.assertEqual(self.task.comes_first(self.ctx, 0, self.petals, "Clover"), "back to the quests: ladybugs")
        self.assertEqual(self.ctx.state, before)
        self.assertIsNone(self.task.comes_first(self.ctx, 100, self.petals, "Clover"))  # just there
        self.assertIsNone(self.task.comes_first(self.ctx, 0, self.mob, "Clover"))
        self.task.upcoming = None  # another order
        self.assertIsNone(self.task.comes_first(self.ctx, 0, self.petals, "Clover"))

    def test_it_goes_on_only_for_what_would_come_next_again(self):
        watch, asked = types.SimpleNamespace(progress=(30, 50)), []
        self.task.quests = [self.PETALS, self.POLAR]
        self.task.plan = lambda quests, ctx: asked.append(quests[0].objectives[0].have) or self.petals
        self.assertTrue(self.task.still_best(self.ctx, self.petals, "Clover", watch))
        self.assertEqual((asked, self.PETALS.objectives[0].have), ([30], 4))
        self.task.plan = lambda quests, ctx: self.mob
        self.assertFalse(self.task.still_best(self.ctx, self.petals, "Clover", watch))

    def test_another_quest_is_finished(self):
        over = Quest("Polar Bear", "Poppers", [parse_objective("Complete! Talk to Polar Bear.")], 1)
        self.task.quests, self.task.auto = [self.PETALS, self.POLAR], {"Polar Bear"}
        self.assertEqual(self.task.finished_beside(self.ctx, self.petals, [self.PETALS, over]), "Polar Bear: Poppers")
        self.assertIsNone(self.task.finished_beside(self.ctx, self.petals, [self.PETALS, self.POLAR]))
        self.assertIsNone(self.task.finished_beside(self.ctx, self.mob, [over]))  # the watch tells that of its own
        self.assertFalse(self.POLAR.done or self.task.hand_in_waits(self.ctx))
        self.task.is_over("Polar Bear: Poppers", self.petals)
        self.assertTrue(self.task.hand_in_waits(self.ctx))
        self.task.was_it_so(self.petals, self.clock.now())  # the menu says it isn't: that ends no other stay for now
        self.task.quests = [self.PETALS, self.POLAR]
        self.assertEqual(self.task.no_use, {})
        self.task.is_over("Polar Bear: Poppers", self.petals)
        self.task.quests = [self.PETALS, self.POLAR]
        self.task.was_it_so(self.petals, self.clock.now())
        self.assertIsNone(self.task.finished_beside(self.ctx, self.petals, [over]))
        self.task.auto = set()
        self.task.no_use.clear()
        self.assertIsNone(self.task.finished_beside(self.ctx, self.petals, [over]))  # yours to hand in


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

        def gather(field, minutes, check, _wish):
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

    def test_a_trip_that_got_possible_is_not_its_extra_stay(self):
        clock, goo = FakeClock(), menu_quest("Bucko Bee", "Goo", "Collect 900 Goo from Blue Flowers. 0/900")
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=clock))
        trip = Plan(None, "", action="turn_in", giver="Polar Bear")
        t = QuestTask(lambda ctx, only=None: [goo], lambda quests, ctx: trip, None, "Sunflower")
        key = t._key(goo, goo.objectives[0])
        t.quests, t.stays[key] = [goo], [0, 0, 3600.0]
        self.assertIs(t.set_aside_longest(ctx), trip)
        self.assertEqual((t.stays[key], t.once_more), ([0, 0, 3600.0], set()))

    def test_not_while_it_goes_up(self):
        self.assertEqual(set(self.go(6, goo_goes_up=True)), {"Rose"})


def nights_menu():
    """2026-12-24, after both quests on the list were handed in: the next ones have other names."""
    return [menu_quest("Bucko Bee", "Tour", "Collect 900 Blue Pollen. 5/900", "Defeat 6 Mantises. 0/6"),
            menu_quest("Polar Bear", "Scorpion Salad", "Collect 900 Pollen from the Rose Field. 5/900",
                       "Defeat 4 Scorpions. 0/4"),
            menu_quest("Spirit Bear", "The Sky Over The Stump", "Collect 900 Pollen from the Stump Field. 5/900")]


NIGHT = {"mode": "quests", "quests": ["Bucko Bee: Medley", "Polar Bear: Aromatic Pie"], "only_listed": True,
         "auto_quests": ["Bucko Bee", "Polar Bear"], "field": "Pine Tree"}


class Night(unittest.TestCase):
    """A run as it is wired, with a menu that goes on like the game's. Only walking, talking and gathering are fakes."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.clock, self.events, self.stays, self.handed = FakeClock(), [], [], []
        self.ctx = types.SimpleNamespace(
            state={}, log=lambda e, **i: self.events.append((self.clock.now(), e, i)), now=lambda: 1e6 + self.clock.now(),
            controller=Controller(RecordingBackend(self.clock), self.clock),
            errands=ErrandState(Path(folder.name) / "state.json"))
        self.menu, self.fails, self.fought, self.wishes = nights_menu(), set(), {}, []
        self.rates = {}  # kind -> what three minutes bring, where it isn't 300

    def gather_task(self, settings, field, _names, _fields, minutes=None, check=None, wish=None, kind=None, **_kw):
        self.wishes.append((field, wish))

        def run(ctx):
            if field in self.fails:
                self.clock.sleep(60)
                raise TaskFailed(f"no way to {field}")
            began, why = self.clock.now(), None
            if kind is FightTask:
                self.clock.sleep(45)
                self.gathered(field)
                why = "time"
            while kind is not FightTask and self.clock.now() - began < (minutes or 45) * 60 and why is None:
                self.clock.sleep(180)
                self.gathered(field)
                why = check(ctx)
            self.stays.append((field, began, self.clock.now(), why))
        return types.SimpleNamespace(field=field, name=f"gather {field}", run=run, watch=None)

    def gathered(self, field):
        """Three minutes in a field: 300 pollen from there, and two of the mobs that guard it."""
        there = {m for m, d in load_data()["mobs"].items() if field in d["fields"]
                 and self.clock.now() - self.fought.get((m, field), -9e9) >= 60 * d["respawn"]}
        self.fought.update({(m, field): self.clock.now() for m in there})
        for q in self.menu:
            for i, o in enumerate(q.objectives):
                hit = o.mob in there if o.mob else o.field == field or o.colour == "blue" and field == "Pine Tree"
                if hit and not o.done:
                    have = min(o.need, o.have + (2 if o.mob else self.rates.get(o.kind, 300)))
                    q.objectives[i] = parse_objective(o.text.rpartition(" ")[0] + (
                        " Complete!" if have >= o.need else f" {have}/{o.need}"))

    def turn_in(self, ctx, plan):
        self.clock.sleep(120)
        self.handed.append(plan.quest.title)
        i = next(i for i, q in enumerate(self.menu) if q.title == plan.quest.title)
        self.menu[i] = next(q for q in nights_menu() if q.giver == plan.giver)
        self.menu[i].name = "Tour" if len(self.handed) % 5 else "Goo"  # mostly the same one again
        ctx.errands.talked(plan.giver, plan.quest.name, ctx.now())
        ctx.errands.mark(f"giver:{plan.giver}", ctx.now())
        return True

    def play(self, hours, **changed):
        settings = json.loads(json.dumps({**DEFAULTS, **NIGHT, **changed}))
        with mock.patch.object(live, "gather_task", self.gather_task), \
                mock.patch.object(live, "trips_for", lambda ctx, read=None: {"turn_in": self.turn_in}):
            self.engine = Engine(self.ctx, live.make_tasks(self.ctx, settings, None, (), load_fields(),
                                                           lambda only=None: copy.deepcopy(self.menu)),
                                 log=self.ctx.log)
            pick, stop = self.engine.pick, self.ctx.controller.stop
            self.engine.pick = lambda: pick() if self.clock.now() < hours * 3600 else stop.set()
            self.engine.run()
            stop.clear()

    def idle(self):
        return [(i["field"], i["why"]) for _t, e, i in self.events if e == "quest" and "nothing" in str(i.get("message"))]

    def test_the_next_quests_have_other_names(self):
        self.play(13)
        givers = [title.split(":")[0] for title in self.handed]
        self.assertGreater(min(givers.count("Bucko Bee"), givers.count("Polar Bear")), 10)
        self.assertNotIn("Stump", [field for field, *_rest in self.stays])  # the story quest stays alone
        self.assertTrue(self.idle())
        for field, why in self.idle():  # only while a mob is away or a giver was just talked to
            self.assertEqual(field, "Pine Tree")
            self.assertRegex(why, r" in \d+ min")
            self.assertIn("Spirit Bear: The Sky Over The Stump: not on your list", why)

    def test_the_tokens_the_quest_needs(self):
        """Only a stay for a quest has a wish, not the one in between or one for a planter."""
        self.menu = self.menu[1:]
        self.menu[0].objectives[0] = parse_objective("Collect 900 Red Pollen from the Rose Field. 5/900")
        self.play(1, auto_quests=["Polar Bear"])
        self.assertIn(("Rose", {"red"}), self.wishes)
        self.assertEqual({str(wish) for field, wish in self.wishes if field == "Pine Tree"}, {"None"})

    def test_the_stay_ends_when_the_mob_is_back(self):
        self.menu = self.menu[1:]
        self.play(0.5, auto_quests=["Polar Bear"], quest_order="tasks")
        self.assertEqual([field for field, *_rest in self.stays][:3], ["Rose", "Pine Tree", "Rose"])
        self.assertIn("Polar Bear: Scorpion Salad: Scorpion back in ", self.idle()[0][1])
        (_f, fought, _ended, _why), (_f, _began, ended, why), *_rest = self.stays  # beaten along with the pollen
        self.assertIn("back to the quests: Polar Bear: Scorpion Salad - Defeat 4 Scorpions", why)
        self.assertLessEqual(ended - fought, 1200 + 45 + 180)  # until it is back, and a look every 3 minutes

    def test_goo_that_never_comes(self):
        """Two stays, one more as there is nothing else, and then one an hour."""
        self.menu = [menu_quest("Bucko Bee", "Goo", "Collect 900 Goo from Blue Flowers. 0/900")]
        with mock.patch.object(self, "gathered"):
            self.play(10, auto_quests=["Bucko Bee"], colour_fields={**DEFAULTS["colour_fields"], "blue": "Bamboo"})
        hours = [began / 3600 for field, began, _end, _why in self.stays if field == "Bamboo"]
        self.assertEqual([round(h, 2) for h in hours[:3]], [0, 0.75, 1.5])
        self.assertTrue(all(1 <= b - a <= 2 for a, b in zip(hours[2:], hours[3:])), hours)
        self.assertGreater(len(hours), 6)
        self.assertEqual({why for _field, why in self.idle()}, {"Bucko Bee: Goo: set aside, as it got no further"})

    def test_a_giver_without_a_quest_while_the_only_other_one_is_set_aside(self):
        """What is set aside was read all the same, so the menu does show that he has none."""
        self.menu, went = [menu_quest("Bucko Bee", "Goo", "Collect 900 Goo from Blue Flowers. 0/900")], []
        self.ctx.errands.mark("giver:Polar Bear", self.ctx.now(), wait=6000)

        def turn_in(ctx, plan):
            went.append((plan.giver, round(self.clock.now() / 60)))
            ctx.errands.mark(f"giver:{plan.giver}", ctx.now(), wait=36000)
        with mock.patch.object(self, "gathered"), mock.patch.object(self, "turn_in", turn_in):
            self.play(4, colour_fields={**DEFAULTS["colour_fields"], "blue": "Bamboo"})
        self.assertEqual([giver for giver, _when in went], ["Polar Bear"])
        self.assertLessEqual(went[0][1], 100 + 3)  # due at minute 100, and a look every 3 minutes
        self.assertEqual([i for _t, e, i in self.events if e == "fail"], [])

    def beaten(self, hours, **changed):
        """[(field, why it went there, how many times a mob was beaten there)] for each stay."""
        out, gathered = [], self.gathered

        def count(field):
            before = dict(self.fought)
            gathered(field)
            out[-1][2] += self.fought != before
        task = self.gather_task

        def gather_task(settings, field, *args, **kw):
            stay = task(settings, field, *args, **kw)
            run = stay.run

            def noted(ctx):
                info = [i for _t, e, i in self.events if e == "quest" and "field" in i][-1]
                out.append([field, info.get("objective") or info["message"], 0])
                run(ctx)
            stay.run = noted
            return stay
        with mock.patch.object(self, "gathered", count), mock.patch.object(self, "gather_task", gather_task):
            self.play(hours, auto_quests=["Polar Bear"], **changed)
        return out

    def test_a_mob_beaten_while_it_waited_there(self):
        """In Pine Tree for want of anything else, the mantis came back and was beaten: not home and here for it."""
        self.menu = [menu_quest("Polar Bear", "X", "Defeat 400 Mantises. 0/400")]
        stays = self.beaten(8)
        self.assertEqual([s for s in stays if s[1].startswith("Defeat") and not s[2]], [])
        self.assertGreater(sum(n for *_what, n in stays), 30)
        self.assertIn("Pineapple", [field for field, *_rest in stays[3:]])  # there it does go when one is back

    def test_the_chosen_field_is_the_mobs_only_one(self):
        self.menu = [menu_quest("Polar Bear", "X", "Defeat 400 Scorpions. 0/400")]
        stays = self.beaten(8, field="Rose")
        self.assertEqual([s[1].startswith("Defeat") for s in stays].count(True), 1)
        self.assertGreater(sum(n for *_what, n in stays), 20)
        self.assertTrue(all(ended - began == 45 * 60 for _f, began, ended, _why in self.stays[1:]), self.stays)

    def test_a_quest_that_is_finished_by_the_mob_that_came_back(self):
        """It waits in the scorpions' own field: handed in when they are beaten, not when the 45 minutes are over."""
        self.menu = [menu_quest("Polar Bear", "Scorpion Salad", "Defeat 4 Scorpions. 0/4")]
        self.play(1, auto_quests=["Polar Bear"], field="Rose")
        self.assertEqual(self.handed[:1], ["Polar Bear: Scorpion Salad"])
        (_f, _began, first, _why), (field, began, ended, why), *_rest = self.stays
        self.assertEqual((field, why), ("Rose", "back to the quests: Polar Bear: Scorpion Salad - finished"))
        self.assertLessEqual(ended - first, (20 + 3 + 3) * 60)  # back, beaten, and a look every 3 minutes

    def test_too_short_a_stay_to_beat_a_mob(self):
        """The pollen was there after a minute. The scorpions of the next quest may well be alive."""
        clock = FakeClock()
        ctx = types.SimpleNamespace(state={}, log=None, controller=types.SimpleNamespace(clock=clock))
        plan = Plan("Rose", "Rose", OTHER, OTHER.objectives[0])
        for minutes, noted in ((2, None), (10, 2 + 3)):
            stay = types.SimpleNamespace(run=lambda ctx: clock.sleep(minutes * 60), watch=None)
            QuestTask(lambda ctx, only=None: [OTHER], lambda quests, ctx: plan, lambda *_args: stay, "Pine Tree").run(ctx)
            self.assertEqual(ctx.state.get("mob_visits", {}).get(("scorpion", "Rose")), noted and noted * 60)

    def test_a_mob_beaten_during_another_objective(self):
        self.menu = [menu_quest("Polar Bear", "X", "Collect 9,000 Pollen from the Rose Field. 5/9,000",
                                "Defeat 400 Scorpions. 0/400")]
        stays = self.beaten(1.2, quest_order="tasks")
        self.assertEqual([s[2] for s in stays[:2]], [3, 3])
        self.assertTrue(all(s[1].startswith("Collect") for s in stays[:2]), stays)  # never there only for them

    def test_what_gets_no_further_waits_while_a_mob_is_away(self):
        self.menu = [menu_quest("Polar Bear", "X", "Defeat 6 Mantises. 0/6", "Collect 900 Pollen from the Rose Field. 5/900")]
        with mock.patch.object(self, "gathered"):
            self.play(2.6, auto_quests=["Polar Bear"], quest_order="tasks")
        self.assertEqual([f for f, *_rest in self.stays][:5], ["Pine Tree", "Pineapple", "Rose", "Pine Tree", "Pineapple"])
        self.assertLessEqual([f for f, *_rest in self.stays].count("Rose"), 4)  # two of them broken off for the mobs
        self.assertIn("Mantis back in", self.idle()[0][1])

    def test_the_quests_side_by_side(self):
        """Asked for on 2026-12-28 and 29: the mobs each time they are back, and in between the easiest quest, pollen first.
        (Ladybugs are away for 5 minutes at a time, the scorpions of Polar Bear's next quest for 20.)"""
        self.rates = {"pollen": 60000, "petals": 40}
        self.menu = [
            menu_quest("Bucko Bee", "Petals", "Catch 5,000 Blue Bloom Petals in the Clover Field. 46/5,000",
                       "Collect 1,500 Goo from the Bamboo Field. 0/1,500"),
            menu_quest("Polar Bear", "Ladybug Poppers", "Collect 220,000 Pollen from the Blue Flower Field. 0/220,000",
                       "Defeat 30 Ladybugs. 18/30")]
        ended = []

        def turn_in(ctx, plan):
            ended.append((plan.quest.title, self.clock.now(), self.stays[-1]))
            return Night.turn_in(self, ctx, plan)
        with mock.patch.object(self, "turn_in", turn_in):
            self.play(4, quest_order="tasks")
        self.assertIn(self.stays[0][0], load_data()["mobs"]["ladybug"]["fields"])
        self.assertIn("Blue Flower", [s[0] for s in self.stays[:5]])  # as soon as the ladybugs are away
        title, when, (field, _began, last, _why) = ended[0]
        self.assertEqual((title, when), ("Polar Bear: Ladybug Poppers", last))  # not one stay later
        poppers = self.stays.index(ended[0][2]) + 1
        self.assertTrue({s[0] for s in self.stays[:poppers]} <= {*load_data()["mobs"]["ladybug"]["fields"], "Blue Flower"})
        self.assertEqual(self.stays[poppers][0], "Rose")  # its pollen, at once
        between = [s for s in self.stays[poppers:] if s[0] != "Rose"]
        self.assertEqual({s[0] for s in between}, {"Clover", "Bamboo"})
        cut = [s for s in between if s[3] and "back to the quests: Polar Bear: Tour - Defeat 4 Scorpions" in s[3]]
        self.assertGreater(len(cut), 6)
        for (_f, _began, back, _why), after in zip(cut, (self.stays[self.stays.index(s) + 1] for s in cut)):
            self.assertEqual(after[:2], ("Rose", back))  # straight there, and not home and out again for nothing
        self.assertGreaterEqual(min(s[2] - s[1] for s in cut), QuestTask.LEAST_S)
        for title, when, stay in ended:
            self.assertEqual(when, stay[2], title)
        self.assertEqual(self.idle(), [])
        self.assertEqual([i for _t, e, i in self.events if e == "fail"], [])
        said = [i["message"] for _t, e, i in self.events if str(i.get("message")).startswith("next: ")]
        self.assertTrue(said[0].startswith("next: Polar Bear: Ladybug Poppers: Defeat 30 Ladybugs in Clover, then Polar Bear: "
                                           "Ladybug Poppers: Collect 220,000 Pollen from the Blue Flower Field in Blue"), said)

    def test_one_that_another_stay_finishes_is_handed_in_at_once(self):
        """Both want pollen from Rose. The longer one's stay ends when the other quest is finished."""
        for order in ("tasks", "list"):
            with self.subTest(order):
                del self.stays[:], self.handed[:]
                self.ctx.errands.mark("giver:Bucko Bee", self.ctx.now(), wait=0)
                self.menu = [menu_quest("Bucko Bee", "A", "Collect 9,000 Pollen from the Rose Field. 0/9,000"),
                             menu_quest("Polar Bear", "B", "Collect 900 Pollen from the Rose Field. 0/900")]
                self.play(self.clock.now() / 3600 + 0.25, quest_order=order, quests=["Bucko Bee: A"])
                self.assertEqual((self.stays[0][0], self.stays[0][2] - self.stays[0][1]), ("Rose", 540))
                self.assertEqual(self.handed[0], "Polar Bear: B")

    def test_a_finished_quest_goes_before_the_dispensers(self):
        """And before the balloon, but a talk that fails lets them have their turn."""
        went, works = [], [False, True]

        def turn_in(ctx, plan):
            went.append("talk")
            if not works.pop(0):
                raise TaskFailed("no way to him")
            return Night.turn_in(self, ctx, plan)

        def collect(ctx, name):
            went.append(name)
            ctx.errands.mark(name, ctx.now(), wait=9e4)
            return "collected"
        self.menu = [menu_quest("Polar Bear", "B", "Collect 900 Pollen from the Rose Field. 0/900")]
        self.rates = {"pollen": 900}
        self.ctx.errands.mark("ant_pass", self.ctx.now(), wait=100)  # ready while it gathers
        self.ctx.state["where"] = "hive"
        self.ctx.settings = {**DEFAULTS, "dispensers": {**DEFAULTS["dispensers"], "ant_pass": True}}
        with mock.patch.object(self, "turn_in", turn_in), mock.patch.object(errands, "collect", collect):
            self.play(0.6, auto_quests=["Polar Bear"], quest_order="tasks",
                      dispensers=self.ctx.settings["dispensers"])
        self.assertEqual(went[:3], ["talk", "ant_pass", "talk"])
        quests = self.engine.tasks[-1]
        convert = next(t for t in self.engine.tasks if t.name == "convert")
        quests.quests, quests.not_first = [quest("Polar Bear", "C", done=True)], 0.0
        self.ctx.errands.mark("giver:Polar Bear", self.ctx.now(), wait=600)
        self.assertFalse(convert.errand(self.ctx))  # he was just talked to
        self.ctx.errands.mark("giver:Polar Bear", self.ctx.now(), wait=0)
        self.assertFalse(convert.errand(self.ctx))  # no blessing for 2.5 hours, as far as is known: the balloon first
        self.ctx.errands.mark("blessing", self.ctx.now(), wait=9000)
        self.assertTrue(convert.errand(self.ctx))
        self.assertTrue(quests.ready(self.ctx) and quests.priority > errands.DispenserTask.priority)

    def test_the_chosen_field_cannot_be_reached(self):
        self.menu, self.fails = [], {"Pine Tree"}
        for rotation, instead in (([], "Pumpkin"), (["Pine Tree", "Clover"], "Clover")):
            del self.stays[:]
            self.play(self.clock.now() / 3600 + 3, rotation=rotation)
            self.assertEqual({f for f, *_rest in self.stays}, {instead})
            self.assertEqual(self.engine.skipped, set())

    def test_nothing_can_be_reached_for_a_while(self):
        """Left out for good after twelve failures, the macro stood on the pad for the rest of the run."""
        self.fails = set(load_fields())
        self.play(2)
        self.assertIn("rest", [e for _t, e, _i in self.events])
        self.fails = set()
        self.play(4)
        self.assertEqual(self.engine.skipped, set())
        self.assertGreater(len(self.handed), 2)

    def test_a_giver_whose_heading_is_not_read_is_looked_for_soon(self):
        self.menu = [Quest("", "8uc o Be Goo", [parse_objective("Use 1 Oil. 0/1")], 1)]
        self.play(0.1, quests=[], auto_quests=["Bucko Bee"])
        (_field, began, ended, why), *_rest = self.stays
        self.assertEqual((ended - began, why), (720, "another look at the quest menu"))
        self.assertIn("Bucko Bee: no quest of his could be read", self.idle()[0][1])

    def test_converting_is_tried_again_too(self):
        """Nothing else is ready before the bag is empty, so three failures were the end of the quests as well."""
        fails = [1] * 4

        def run(task, ctx):
            if fails:
                fails.pop()
                raise TaskFailed("not on the hive pad")
            ctx.state["need_convert"] = False
        self.ctx.state["need_convert"] = True
        with mock.patch.object(ConvertTask, "run", run):
            self.play(1)
        self.assertEqual(self.stays[0][1], 2 * ConvertTask.rest_s)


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

    def test_beesmas(self):
        s = self.run_with("--beesmas", "quests, Snow Machine, wreath")["beesmas"]
        self.assertEqual({k for k, on in s.items() if on}, {"quests", "snow_machine", "wreath"})
        self.assertFalse(any(self.run_with()["beesmas"].values()))
        with self.assertRaises(SystemExit):
            self.run_with("--beesmas", "wind shrine")

    def test_camera_and_tokens(self):
        s = self.run_with()
        self.assertEqual((s["overhead"], s["tokens"]), (True, {"on": True, "hive": "blue", "buffs": True,
                                                                 "coconuts": True}))
        s = self.run_with("--level-camera", "--no-tokens", "--no-buffs", "--no-coconuts", "--hive", "red")
        self.assertEqual((s["overhead"], s["tokens"]), (False, {"on": False, "hive": "red", "buffs": False,
                                                                  "coconuts": False}))

    def test_a_misspelled_name_stops_it(self):
        with self.assertRaises(SystemExit):
            self.run_with("--auto-quests", "Buko")

    def test_off_unless_asked_for(self):
        s = self.run_with()
        self.assertEqual((s["auto_quests"], s["ant_quests"], any(s["dispensers"].values())), ([], False, False))


if __name__ == "__main__":
    unittest.main()
