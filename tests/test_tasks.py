"""The gather/convert loop, the detector adapter and the dry run, all on the simulator."""
import json
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend, StopRequested
from bss.core.vision import DEFAULT_PROFILE, load_profile, profile_from_dict
from bss.macro import dryrun, errands, live
from bss.macro import settings as st
from bss.macro.detect import Detect
from bss.macro.died import DeathWatch, Died
from bss.macro.engine import Engine, TaskFailed
from bss.macro.errands import ErrandState
from bss.macro.routes import RouteFailed
from bss.macro.tasks import (ConvertTask, GatherTask, OneFieldTask, RotationTask, blessing_old, honey_first, orient_at_hive,
                             walk_home)


def bare_ctx(detect_value):
    clock = FakeClock()
    ctx = types.SimpleNamespace(state={"where": "hive"}, log=None)
    ctx.controller = Controller(RecordingBackend(clock), clock, threading.Event())
    ctx.detect = types.SimpleNamespace(value=detect_value, __call__=None)
    ctx.runner = types.SimpleNamespace(run=lambda name: None)
    return ctx


class DryRun(unittest.TestCase):
    def test_sunflower_loop_gathers_and_converts(self):
        ctx = dryrun.run(minutes=12, field="Sunflower")
        kinds = [e for _t, e, _i in ctx.events]
        self.assertGreaterEqual(kinds.count("converted"), 2)
        self.assertGreaterEqual(kinds.count("gathered"), 2)
        self.assertNotIn("fail", kinds)
        self.assertEqual(ctx.result, "stopped")
        self.assertEqual(ctx.controller.held, set())
        gathered = [i for _t, e, i in ctx.events if e == "gathered"]
        self.assertTrue(all(g["reason"] == "bag full" for g in gathered))

    def test_with_a_balloon_over_the_hive(self):
        ctx = dryrun.run(minutes=60, field="Sunflower", balloon_pct_s=1.0)
        balloons = [(t, i) for t, e, i in ctx.events if e == "balloon"]
        self.assertEqual([(i["how"], i["used_up"]) for _t, i in balloons], [("banner", True)] * 2)
        self.assertAlmostEqual(balloons[0][1]["seconds"], 24, delta=3)  # as much as in the bag: 95 at 4 a second
        self.assertGreaterEqual(balloons[1][0] - balloons[1][1]["seconds"] - balloons[0][0], 2400)
        self.assertNotIn("fail", [e for _t, e, _i in ctx.events])
        self.assertEqual((ctx.result, ctx.controller.held), ("stopped", set()))

    def test_no_hives_are_looked_for_inside_the_blue_hq(self):
        # Blue Flower's way home goes through a portal in there; the dry run never shows its prompt, so E isn't
        # pressed and the walk fails, after a second look for it. From there only a reset gets home.
        ctx = dryrun.run(minutes=4, field="Blue Flower", hive_slot=6)
        log = ctx.runner.log
        self.assertIn("route wf_blue_flower", log)
        i = log.index("route wf_blue_flower")
        self.assertEqual(log[i + 2:i + 4], ["route hq_to_portal", "route reset_to_hive"])
        self.assertNotIn("fail", [e for _t, e, _i in ctx.events])

    def test_every_route_file_is_valid(self):
        for name, status, _measured in dryrun.check_routes():
            self.assertEqual(status, "ok", name)

    def test_unknown_field(self):
        with self.assertRaises(ValueError):
            dryrun.build(field="Moon")


class WalkHome(unittest.TestCase):
    def ctx(self, fail=()):
        ran = []

        def run(name):
            ran.append(name)
            if name in fail:
                raise RouteFailed(name, 0, {"walk": {}}, "reset", "test")
        ctx = types.SimpleNamespace(state={"where": "unknown"}, log=None, runner=types.SimpleNamespace(run=run))
        ctx.detect = lambda name: False
        ctx.controller = Controller(RecordingBackend(FakeClock()), FakeClock(), threading.Event())
        return ctx, ran

    def test_lost_lines_up_on_the_hives_before_any_reset(self):
        ctx, ran = self.ctx()
        self.assertEqual(walk_home(ctx), "home_approach")
        self.assertEqual(ran, ["home_approach"])

    def test_after_the_cannon_first_out_of_the_lane_behind_the_ramp(self):
        """home_approach found nothing from there in 23 of 23 times (2026-12-27)."""
        for failed, first in (("cannon_back", "leave_cannon"), ("cannon_try", "leave_cannon"), ("wf_rose", "home_approach"), (None, "home_approach")):
            ctx, ran = self.ctx()
            ctx.runner.failed = failed
            self.assertEqual(walk_home(ctx), first)
            self.assertEqual(ran, [first])

    def test_what_has_just_failed_isnt_tried_again_first(self):
        ctx, ran = self.ctx()
        ctx.runner.failed, ctx.runner.tried = "row_to_pad", {"gtf_cactus_cannon", "home_approach", "row_to_pad"}
        self.assertEqual(walk_home(ctx), "leave_alcove")
        self.assertEqual(ran, ["leave_alcove"])

    def test_in_the_ticket_shops_tent_first_out_of_it(self):
        """2026-12-30: all the other ways begin backwards, deeper into it."""
        ctx, ran = self.ctx()
        ctx.detect = lambda name: name == "in_tent"
        self.assertEqual(walk_home(ctx), "leave_cannon")
        self.assertEqual(ran, ["leave_cannon"])
        ctx, ran = self.ctx(fail=("leave_cannon", "wf_pine_tree"))
        ctx.detect, ctx.state["field_here"] = lambda name: name == "in_tent", "Pine Tree"
        self.assertEqual(walk_home(ctx), "leave_alcove")
        self.assertEqual(ran, ["wf_pine_tree", "leave_cannon", "leave_alcove"])

    def test_at_the_cannon_first_down_from_there(self):
        """2026-12-31: home_approach from up there ran along behind the hives' posts, where no prompt shows."""
        for failed in (None, "row_to_pad", "cannon_try"):
            ctx, ran = self.ctx()
            ctx.runner.failed = failed
            ctx.detect = lambda name: name == "cannon_prompt"
            self.assertEqual(walk_home(ctx), "leave_cannon")
            self.assertEqual(ran, ["leave_cannon"])

    def test_a_way_home_that_had_to_search_tells_how(self):
        for lines, told in ((["x", "route wf_rose", "own hive not seen on the way; going on with y"], True), (["route wf_rose"], False)):
            ctx, _ran = self.ctx()
            ctx.state["field_here"], ctx.runner.log, said = "Rose", lines, []
            ctx.log = lambda event, **info: said.append((event, info))
            self.assertEqual(walk_home(ctx), "wf_rose")
            self.assertEqual(said[-1][1].get("ways"), lines[1:] if told else None)

    def test_the_tent_by_its_red_wall(self):
        from bss.core.png import load_png
        from bss.macro.detect import in_tent
        for name, there in (("tent_back", True), ("tent_corner", True), ("tent_not_cannon", False)):
            self.assertIs(in_tent(load_png(Path(__file__).parent / "pictures" / f"{name}.png")), there, name)

    def test_lost_and_home_approach_failed_resets(self):
        ctx, ran = self.ctx(fail=("home_approach", "leave_alcove"))
        with mock.patch("bss.macro.tasks.reset_to_hive") as reset:
            self.assertEqual(walk_home(ctx), "reset")
        reset.assert_called_once()
        self.assertEqual(ran, ["home_approach", "leave_alcove", "unstick", "home_approach"])

    def test_wedged_escapes_before_resetting(self):
        ctx, ran = self.ctx(fail=("wf_pine_tree", "leave_alcove"))
        ctx.state["field_here"] = "Pine Tree"
        with mock.patch("bss.macro.tasks.reset_to_hive") as reset:
            self.assertEqual(walk_home(ctx), "unstick")
        reset.assert_not_called()
        self.assertEqual(ran, ["wf_pine_tree", "leave_alcove", "unstick", "home_approach"])

    def test_known_field_uses_its_walk_home(self):
        ctx, ran = self.ctx()
        ctx.state["field_here"] = "Pine Tree"
        self.assertEqual(walk_home(ctx), "wf_pine_tree")
        self.assertEqual(ran, ["wf_pine_tree"])


class Orient(unittest.TestCase):
    def go(self, fails):
        did, tries = [], []
        self.did = did  # the steps and turns

        def run(name):
            tries.append(name)
            if len(tries) <= fails:
                raise RouteFailed(name, 2, {"orient": {}}, "retry", "best score 0.06, next 0.05: not clear")
        self.ctx = ctx = types.SimpleNamespace(
            state={"facing_unknown": False, "turned": 3}, runner=types.SimpleNamespace(run=run),
            controller=types.SimpleNamespace(wait=lambda s: None),
            walker=types.SimpleNamespace(walk=lambda t, k: did.append(k), level=lambda: None, rotate=did.append))
        orient_at_hive(ctx)

    def test_the_dark_view_tells(self):
        self.go(0)
        self.assertEqual(self.did, [])
        self.assertEqual((self.ctx.state["facing_unknown"], self.ctx.state["turned"]), (False, 0))

    def test_no_step_when_nothing_tells_and_the_camera_is_unknown_from_then_on(self):
        with self.assertRaises(RouteFailed):
            self.go(1)
        self.assertEqual(self.did, [])
        self.assertEqual((self.ctx.state["facing_unknown"], self.ctx.state["turned"]), (True, 0))


class Tasks(unittest.TestCase):
    def test_pattern_too_big_for_field(self):
        task = GatherTask("Tiny", "gtf_x", pattern="snake", size="XL", reps=4,
                          field_info={"length": 4, "width": 4})
        self.assertFalse(task.check_fits())
        with self.assertRaises(TaskFailed):
            task.run(bare_ctx(lambda name: 0))

    def test_unmeasured_field_is_not_checked(self):
        self.assertIsNone(GatherTask("Sunflower", "gtf_sunflower", field_info={"length": None}).check_fits())

    def test_convert_without_bag_reading_waits_fixed_time(self):
        ctx = bare_ctx(lambda name: True if name == "hive_prompt" else None)
        ctx.state.update(where="hive", need_convert=True)
        ConvertTask(fallback_s=30).run(ctx)
        self.assertAlmostEqual(ctx.controller.clock.now(), 30.05, delta=1.1)
        self.assertFalse(ctx.state["need_convert"])
        self.assertFalse(ctx.state["converting"])

    def test_convert_ends_on_the_empty_bar(self):
        """2026-12-23: the bag was empty, but its text couldn't be read, and the pad went on saying "Stop Making
        Honey" while the hive's balloon was used up: 61 seconds of standing there."""
        answers = {"hive_prompt": True, "backpack_empty": True, "hive_banner": False}
        ctx = bare_ctx(answers.get)
        said = []
        ctx.log = lambda e, **i: said.append((e, i))
        ctx.state.update(where="hive", need_convert=True)
        ConvertTask().run(ctx)
        self.assertLess(ctx.controller.clock.now(), 10)
        self.assertEqual([i["how"] for e, i in said if e == "converted"], ["bar"])
        self.assertFalse(ctx.state["need_convert"])

    def test_a_bag_that_was_read_once_and_then_no_more(self):
        bags = iter([31.0])
        ctx = bare_ctx(lambda name: name == "hive_prompt" if name != "backpack_pct" else next(bags, None))
        ctx.state.update(where="hive", need_convert=True)
        ConvertTask(fallback_s=30).run(ctx)  # it waited 6 minutes, and then that was a failure
        self.assertLess(ctx.controller.clock.now(), 40)
        self.assertFalse(ctx.state["need_convert"])

    def test_convert_never_presses_e_off_the_pad(self):
        for prompt in (False, None):  # another prompt, or one that couldn't be read
            ctx = bare_ctx(lambda name: prompt if name == "hive_prompt" else 50.0)
            ctx.state.update(where="hive", need_convert=True)
            with self.assertRaisesRegex(TaskFailed, "E not pressed"):
                ConvertTask().run(ctx)
            self.assertNotIn("'e'", str(ctx.controller.backend.events))
            self.assertTrue(ctx.state["need_convert"])

    def test_convert_ends_on_the_empty_bag_banner(self):
        calls = []

        def answers(name):
            calls.append(name)
            if name == "hive_banner":
                return calls.count("hive_banner") >= 3  # shows up on the third look
            return None if name == "backpack_pct" else True
        ctx = bare_ctx(answers)
        ctx.state.update(where="hive", need_convert=True)
        ConvertTask().run(ctx)
        self.assertLess(ctx.controller.clock.now(), 5)
        self.assertFalse(ctx.state["need_convert"])

    def test_convert_skips_e_when_already_empty(self):
        ctx = bare_ctx(lambda name: {"hive_prompt": False, "hive_banner": True}.get(name))
        ctx.state.update(where="hive", need_convert=True)
        ConvertTask().run(ctx)
        self.assertFalse(ctx.state["need_convert"])

    def test_convert_waits_while_honey_is_being_made(self):
        bags = iter([31.0, 22.0, 11.0, 0.5])
        answers = {"hive_prompt": lambda: True, "backpack_pct": lambda: next(bags)}
        ctx = bare_ctx(lambda name: answers.get(name, lambda: False)())
        ctx.state.update(where="hive", need_convert=True)
        ConvertTask().run(ctx)
        self.assertGreaterEqual(ctx.controller.clock.now(), 4)
        self.assertEqual(str(ctx.controller.backend.events).count("'down'"), 1)

    def test_convert_already_running_is_not_stopped(self):
        answers = {"hive_converting": True, "backpack_pct": 0.0}
        ctx = bare_ctx(lambda name: answers.get(name, False))
        ctx.state.update(where="hive", need_convert=True)
        ConvertTask().run(ctx)
        self.assertEqual(ctx.controller.backend.events, [])  # E now would stop it
        self.assertFalse(ctx.state["need_convert"])

    def test_the_prompts_words_are_not_the_empty_bag_banner(self):
        data = load_profile_dict()
        words = data["detectors"]["hive_banner"]["strategies"][0]["keywords"]
        self.assertEqual(words, ["Collect Pollen", "Flower Fields"])

    def test_more_in_the_bag_than_fits_takes_a_while(self):
        bags = iter([100.0] * 40 + [92.0, 27.0, 0.0])
        ctx = bare_ctx(lambda name: name == "hive_prompt" if name != "backpack_pct" else next(bags))
        ctx.state.update(where="hive", need_convert=True)
        ConvertTask().run(ctx)
        self.assertFalse(ctx.state["need_convert"])

    def test_a_full_bag_that_stays_full_is_noticed(self):
        ctx = bare_ctx(lambda name: name == "hive_prompt" if name != "backpack_pct" else 100.0)
        ctx.state.update(where="hive", need_convert=True)
        with self.assertRaisesRegex(TaskFailed, "stopped emptying at 100%"):
            ConvertTask().run(ctx)

    def test_convert_stalls(self):
        ctx = bare_ctx(lambda name: True if name == "hive_prompt" else 50.0)
        ctx.state.update(where="hive", need_convert=True)
        with self.assertRaisesRegex(TaskFailed, "stopped emptying"):
            ConvertTask(stall_s=10).run(ctx)
        self.assertFalse(ctx.state["converting"])
        self.assertTrue(ctx.state["need_convert"])


class Rests(unittest.TestCase):
    def test_no_task_is_left_out_for_good(self):
        """Half an hour in which nothing worked cost the gathering, or the Wealth Clock, for the rest of the night."""
        gather = GatherTask("Rose", "gtf_rose")
        for task in (gather, RotationTask([gather]), OneFieldTask(gather, gather), errands.DispenserTask()):
            ctx, runs = bare_ctx(lambda name: None), []

            def run(ctx):
                runs.append(ctx.controller.clock.now())
                ctx.controller.wait(60)
                if len(runs) <= task.max_failures + 2:
                    raise TaskFailed("trouble")
                ctx.controller.stop.set()
            task.run, task.ready = run, lambda ctx: True
            engine = Engine(ctx, [task])
            self.assertEqual((engine.run(), engine.skipped), ("stopped", set()), task.name)
            self.assertEqual([round(b - a) for a, b in zip(runs, runs[1:])][-4:], [60, 660, 660, 660])


class HivePad(RecordingBackend):
    """The player's pad with a bag and a balloon over the hive, both in seconds of making honey. E begins and ends it;
    down while it is being made fails the test."""

    def __init__(self, bag=2.0, balloon=30.0):
        super().__init__(FakeClock())
        self.bag, self.balloon, self.making, self.last = bag, balloon, False, 0.0
        self.honey, self.feed_until, self.presses, self.said = 10 ** 12, -1.0, [], []
        self.answers, self.asked, self.works, self.goes_on, self.tells = {}, [], True, True, True
        self.ctx = types.SimpleNamespace(state={"where": "hive", "need_convert": True}, blessed=self.blessed,
                                         log=lambda e, **i: self.said.append((e, i)))
        self.ctx.controller = Controller(self, self.clock, threading.Event())
        self.ctx.detect = types.SimpleNamespace(value=self.value)

    def advance(self):
        now = self.clock.now()
        dt, self.last = now - self.last, now
        if self.making and self.goes_on:
            made = min(dt, self.bag + self.balloon)
            self.honey += int(made * 10 ** 6)
            had, left = self.balloon, max(0.0, made - self.bag)
            self.bag, self.balloon = max(0.0, self.bag - made), self.balloon - left
            if not self.bag + self.balloon:
                self.making = False
                if had and self.tells:
                    self.feed_until = now + 8

    def value(self, name):
        self.advance()
        self.asked.append((round(self.clock.now(), 1), name))
        if name in self.answers:
            answer = self.answers[name]
            return answer() if callable(answer) else answer
        something = self.bag + self.balloon > 0
        return {"backpack_empty": self.bag <= 0, "hive_converting": self.making, "honey": self.honey,
                "hive_prompt": something,  # "Stop Making Honey" is near enough to "Make Honey"
                "hive_banner": not something, "disconnected": False}.get(name)

    def blessed(self):
        self.advance()
        self.asked.append((round(self.clock.now(), 1), "feed"))
        return self.clock.now() < self.feed_until

    def key_down(self, key):
        super().key_down(key)
        self.advance()
        if self.making:
            raise AssertionError("E pressed on Stop Making Honey")
        self.presses.append(round(self.clock.now()))
        self.making = self.works

    def convert(self, balloon=True):
        ConvertTask(balloon=balloon).run(self.ctx)
        return next((i for e, i in self.said if e == "balloon"), None)


class Balloon(unittest.TestCase):
    """2026-12-24: the bag was empty after a second and the macro left, so the balloon was never used up and there was no
    Balloon Blessing."""

    def ended(self, pad, how, used_up, after, delta=2.5):
        info = pad.convert()
        self.assertEqual((info["how"], info["used_up"]), (how, used_up))
        self.assertAlmostEqual(info["seconds"], after, delta=delta)
        self.assertEqual([e for e, _i in pad.said], ["converted", "balloon"])
        self.assertEqual((pad.ctx.state["need_convert"], pad.ctx.state["converting"]), (False, False))
        self.assertAlmostEqual(pad.ctx.state["balloon_at"], pad.clock.now(), delta=0.1)
        self.assertEqual(pad.ctx.controller.held, set())

    def test_stays_until_the_banner(self):
        pad = HivePad(balloon=100)
        self.ended(pad, "banner", True, 100)
        self.assertEqual(len(pad.presses), 1)
        self.assertEqual(dict(pad.said)["converted"]["how"], "bar")

    def test_off_it_leaves_with_the_empty_bag(self):
        pad = HivePad(balloon=100)
        self.assertIsNone(pad.convert(balloon=False))
        # and with the honey of what the bees took out of it: 8 seconds (2026-12-27: else the game gives it back)
        self.assertTrue(10 <= pad.clock.now() < 12, pad.clock.now())
        self.assertNotIn("balloon_at", pad.ctx.state)

    def test_no_second_stay_within_40_minutes(self):
        pad = HivePad(balloon=30)
        self.assertEqual(pad.convert()["how"], "banner")
        first = pad.ctx.state["balloon_at"]
        for minutes, stays in ((20, False), (19, False), (3, True)):
            pad.clock.sleep(minutes * 60)
            pad.bag, pad.balloon, pad.making, pad.said[:], pad.ctx.state["need_convert"] = 2.0, 30.0, False, [], True
            self.assertIs(pad.convert() is not None, stays, minutes)
            self.assertFalse(pad.ctx.state["need_convert"])
            if not stays:  # home for it 45 minutes after the last one, not after this
                self.assertEqual(pad.ctx.state["balloon_at"], first)

    def test_the_next_run_waits_too(self):
        with tempfile.TemporaryDirectory() as d:
            now, runs = [5e5], []
            for later in (0, 1800, 700):
                now[0] += later
                pad = HivePad(balloon=30)
                pad.ctx.errands, pad.ctx.now = ErrandState(Path(d) / "state.json"), lambda: now[0]
                runs.append(pad.convert() is not None)
        self.assertEqual(runs, [True, False, True])

    def test_one_left_for_an_errand_is_no_blessing(self):
        pad = HivePad(balloon=30)
        ConvertTask(balloon=True, errand=lambda ctx: True).run(pad.ctx)
        self.assertEqual(dict(pad.said)["balloon"]["how"], "errand")
        pad.bag, pad.said[:], pad.ctx.state["need_convert"] = 2.0, [], True
        self.assertTrue(pad.convert()["used_up"])

    def test_a_blessing_long_ago_comes_first(self):
        """The rule of live.make_tasks: a finished quest ends the stay only while the last blessing isn't 2.5 hours old."""
        with tempfile.TemporaryDirectory() as d:
            now, hows = [5e5], []
            for later in (0, 3000, 6100, 3000):  # never one; 50 minutes after it; 2 h 32 min after it; 50 minutes again
                now[0] += later
                pad = HivePad(balloon=30)
                pad.ctx.errands, pad.ctx.now = ErrandState(Path(d) / "state.json"), lambda: now[0]
                ConvertTask(balloon=True, errand=lambda ctx: not blessing_old(ctx)).run(pad.ctx)
                hows.append(dict(pad.said)["balloon"]["how"])
        self.assertEqual(hows, ["banner", "errand", "banner", "errand"])

    def test_nothing_in_the_balloon(self):
        for bag in (0, 3):
            pad = HivePad(bag=bag, balloon=0)
            pad.answers["backpack_empty"] = None  # the banner ends it
            self.assertIsNone(pad.convert())
            self.assertLess(pad.clock.now(), 6)
            self.assertIn("balloon_at", pad.ctx.state)

    def test_the_message_ends_it(self):
        pad = HivePad(balloon=60)
        pad.answers.update(hive_banner=False, hive_prompt=True, hive_converting=lambda: bool(pad.presses))
        self.ended(pad, "blessing", True, 60, delta=5)

    def test_an_old_message_does_not_count(self):
        pad = HivePad(balloon=60)
        pad.feed_until = 11
        self.ended(pad, "banner", True, 60)

    def test_no_prompt_any_more(self):
        pad = HivePad(balloon=60)
        pad.answers["hive_banner"], pad.tells = None, False
        self.ended(pad, "no prompt", True, 68, delta=3)

    def test_a_prompt_missed_now_and_then(self):
        pad = HivePad(balloon=60)
        seen = lambda: pad.making and pad.clock.now() % 10 > 6  # noqa: E731
        pad.answers.update(hive_converting=seen, hive_prompt=lambda: not pad.presses or seen())
        self.ended(pad, "banner", True, 60)

    def test_make_honey_is_pressed_again(self):
        pad = HivePad(balloon=60)
        stopped = []

        def making():
            if pad.clock.now() > 20 and not stopped:  # something broke it off
                stopped.append(1)
                pad.making = False
            return pad.making
        pad.answers["hive_converting"] = making
        self.ended(pad, "banner", True, 62, delta=4)
        self.assertEqual(len(pad.presses), 2)

    def test_not_on_one_reading_nor_on_none(self):
        """One look that lost the "Stop", or that couldn't be read, is no reason to press E."""
        pad = HivePad(balloon=60)
        looks = []

        def misread():
            looks.append(1)
            return pad.making and {0: False, 1: None, 2: None}.get(len(looks) % 5, True)
        pad.answers["hive_converting"] = misread
        self.ended(pad, "banner", True, 60)
        self.assertEqual(len(pad.presses), 1)

    def test_an_empty_look_just_before_the_prompt_was_read(self):
        """The look for "Stop Making" says False when it found no words, and the one for "Make Honey" takes that prompt
        for its own."""
        pad = HivePad(balloon=60)
        # Only the look right behind the prompt's finds any words
        pad.answers["hive_converting"] = lambda: pad.making and pad.asked[-2][1] == "hive_prompt"
        self.ended(pad, "banner", True, 60)
        self.assertEqual(len(pad.presses), 1)

    def test_nor_before_the_first_press(self):
        pad = HivePad(balloon=60)
        pad.making, looks = True, []  # already, from before
        pad.answers["hive_converting"] = lambda: looks.append(1) or pad.making and len(looks) != 2  # at_hive, then run's own
        pad.answers["hive_prompt"] = lambda: len(looks) > 1
        self.ended(pad, "banner", True, 60)
        self.assertEqual(pad.presses, [])

    def test_make_honey_is_pressed_at_once(self):
        pad = HivePad(balloon=60)
        self.ended(pad, "banner", True, 60)
        self.assertEqual((pad.presses, [n for _t, n in pad.asked].count("hive_converting") < 80), ([0], True))

    def test_the_stop_lost_for_good(self):
        """The prompt read through the real profile, and from 20 s on without its first word."""
        profile, frame = load_profile(), Frame.solid(320, 180, (90, 90, 90))
        for lost in ("Making Honey", "5t0p Maklng Honey"):
            pad = HivePad(balloon=60)

            def prompt(name):
                text = "Make Honey" if not pad.making else lost if pad.clock.now() > 20 else "Stop Making Honey"
                words = [{"t": t, "x": 0, "y": 0, "w": 9, "h": 9} for t in text.split()]
                return profile.run(name, frame, ocr=lambda crop: {"lines": [{"words": words}]}).value
            for name in ("hive_converting", "hive_prompt"):
                pad.answers[name] = lambda name=name: prompt(name) if pad.bag + pad.balloon else False
            self.ended(pad, "banner", True, 60)
            self.assertEqual(len(pad.presses), 1)

    def test_a_dispenser_near_the_runs_end(self):
        """The stay in the field was ended for it, and the balloon used up the time that was left for the trip."""
        for left, on, due, seconds, how in ((480, True, True, 270, "errand"), (480, True, False, 478, "run time"),
                                            (480, False, True, 478, "run time"), (840, True, True, 600, "time"),
                                            (170, True, True, 168, "run time")):  # that is too late for it anyway
            pad = HivePad(balloon=5000)
            settings = {**st.DEFAULTS, "balloon": True, "dispensers": {**st.DEFAULTS["dispensers"], "blueberry": on}}
            pad.ctx.settings, pad.ctx.deadline, pad.ctx.now = settings, left, pad.clock.now
            pad.ctx.errands = types.SimpleNamespace(
                due=lambda name, now: due and name == "blueberry", wait_left=lambda name, now: 0.0,
                mark=lambda name, now, wait=None: None)
            engine = Engine(pad.ctx, live.make_tasks(pad.ctx, settings, types.SimpleNamespace(
                name="gather", ready=lambda ctx: False, priority=0), (), {}, None))
            with mock.patch.object(errands, "collect", side_effect=lambda ctx, name: "collected") as collect:
                engine.run(max_tasks=1)
                info = next(i for e, i in pad.said if e == "balloon")
                self.assertEqual((info["how"], info["used_up"]), (how, False), (left, on, due))
                self.assertAlmostEqual(info["seconds"], seconds, delta=6)
                self.assertFalse(pad.ctx.state["need_convert"])
                if on and due and left > 180:
                    engine.run(max_tasks=1)
                    collect.assert_called_once_with(pad.ctx, "blueberry")

    def test_e_only_three_times(self):
        pad = HivePad(bag=0)
        pad.works = False
        self.ended(pad, "E didn't help", False, 8, delta=3)
        self.assertEqual(len(pad.presses), 1 + 3)

    def test_at_most_ten_minutes(self):
        self.ended(HivePad(balloon=5000), "time", False, 600)

    def test_no_more_honey(self):
        pad = HivePad(balloon=500)
        pad.answers["honey"] = lambda: 10 ** 12 + min(int(pad.clock.now()), 100)
        self.ended(pad, "no more honey", False, 145, delta=6)

    def test_honey_that_cannot_be_read_or_is_misread(self):
        def seldom():  # once at the beginning, not for a minute, and then first a digit short
            now = pad.clock.now()
            return pad.honey if now < 10 or now > 75 else pad.honey // 10 if now > 70 else None
        for honey in (None, seldom):
            pad = HivePad(balloon=200)
            pad.answers["honey"] = honey
            self.ended(pad, "banner", True, 200)

    def test_the_slow_looks_are_every_few_seconds(self):
        pad = HivePad(balloon=100)
        self.ended(pad, "banner", True, 100)
        for name in ("honey", "feed", "disconnected"):
            self.assertLessEqual(sum(n == name for _t, n in pad.asked), 28, name)

    def test_not_past_the_runs_end(self):
        pad = HivePad(balloon=100)
        pad.ctx.deadline = 40
        self.ended(pad, "run time", False, 38)
        self.assertLess(pad.clock.now(), 42)

    def test_a_lost_connection(self):
        pad = HivePad(balloon=300)
        pad.making = True
        pad.answers["disconnected"] = lambda: pad.clock.now() > 30
        for name in ("hive_converting", "hive_prompt", "hive_banner"):
            pad.answers[name] = lambda n=name: False if pad.clock.now() > 30 else n != "hive_banner"
        with self.assertRaisesRegex(TaskFailed, "^disconnected$"):
            pad.convert()
        self.assertLess(pad.clock.now(), 40)
        self.assertFalse(pad.ctx.state["converting"])

    def test_a_stop_and_a_death(self):
        pad = HivePad(balloon=300)
        pad.answers["honey"] = lambda: pad.ctx.controller.stop.set()
        with self.assertRaises(StopRequested):
            pad.convert()
        pad = HivePad(balloon=300)
        watch = DeathWatch(None, now=pad.clock.now)
        pad.ctx.controller.interrupt = watch.check
        pad.answers["honey"] = lambda: setattr(watch, "died", True)
        with self.assertRaises(Died):
            pad.convert()
        self.assertFalse(pad.ctx.state["converting"])

    def test_the_setting(self):
        for on in (True, False):
            settings = {**st.DEFAULTS, "balloon": on}
            self.assertIs(live.make_tasks(bare_ctx(None), settings, None, (), {}, None)[0].balloon, on)
        self.assertIs(ConvertTask().balloon, False)  # before a trip or a reset only the bag matters


class FullBagOnly(unittest.TestCase):
    """2026-12-28: it made honey after every stay, with 0.02 to 0.3% in the bag."""

    def pad(self, percent, **state):
        pad = HivePad(bag=3.0)
        pad.answers["backpack_pct"] = percent
        pad.ctx.state.update(full_only=True, **state)
        return pad

    def test_not_full_no_key_and_on(self):
        for percent in (0.3, 60, 98, None):
            pad = self.pad(percent)
            self.assertIsNone(pad.convert())
            self.assertEqual((pad.presses, pad.ctx.state["need_convert"]), ([], False), percent)
            self.assertEqual([e for e, _i in pad.said], ["kept"])
            self.assertLess(pad.clock.now(), 2)

    def test_one_wrong_reading_makes_no_honey(self):
        """2026-12-28: three times honey of a bag that was 13 to 33 % full."""
        reads = iter([131.2])
        pad = self.pad(lambda: next(reads, 13.12))
        self.assertIsNone(pad.convert())
        self.assertEqual((pad.presses, [e for e, _i in pad.said]), ([], ["kept"]))

    def test_a_look_that_misses_the_pad_doesnt_skip_the_check(self):
        for missed in range(1, 6):
            pad, looks = self.pad(13), []

            def prompt():
                looks.append(1)
                return len(looks) != missed
            pad.answers.update(hive_prompt=prompt, hive_banner=False, hive_converting=False)
            pad.convert()
            self.assertEqual(pad.presses, [], missed)

    def test_full_with_the_balloon(self):
        for percent, state in ((100, {}), (99, {}), (594, {}), (80, {"bag_full": True}), (None, {"bag_full": True})):
            pad = self.pad(percent, **state)
            pad.answers["backpack_pct"] = lambda pad=pad, p=percent: p if pad.bag > 2.9 else None
            self.assertTrue(pad.convert()["used_up"], percent)
            self.assertEqual(len(pad.presses), 1)
            self.assertNotIn("bag_full", pad.ctx.state)

    def test_a_fifth_is_enough_before_a_reset(self):
        """2026-12-28: a reset on the way home from Bucko Bee threw 39 % away."""
        for percent, presses in ((0.3, 0), (19.9, 0), (None, 0), (20, 1), (40, 1)):
            pad = self.pad(percent)
            pad.answers["backpack_pct"] = lambda pad=pad, p=percent: p if pad.bag > 2.9 else None
            pad.ctx.detect = type("D", (), {"value": lambda s, n, pad=pad: pad.value(n), "__call__": lambda s, n: s.value(n)})()
            honey_first(pad.ctx)
            self.assertEqual(len(pad.presses), presses, percent)
            self.assertIs(pad.ctx.state["need_convert"], False)
        reads = iter([60])  # one wrong reading isn't enough here either
        pad = self.pad(lambda: next(reads, 6))
        pad.ctx.detect = type("D", (), {"value": lambda s, n: pad.value(n), "__call__": lambda s, n: pad.value(n)})()
        honey_first(pad.ctx)
        self.assertEqual(pad.presses, [])

    def test_somewhere_else_it_still_fails(self):
        pad = self.pad(40)
        pad.answers.update(hive_prompt=False, hive_banner=False, hive_converting=False)
        with self.assertRaises(TaskFailed):
            pad.convert()

    def stay(self, bag, watch=None, goes_on=False, full_only=True, **kw):
        """(minutes, why it ended) of a stay with 10 minutes to it, in a run of 200."""
        ctx = bare_ctx(None)
        clock = ctx.controller.clock
        ctx.detect = type("D", (), {"value": lambda s, n: bag(clock.now()) if n == "backpack_pct" else False,
                                    "__call__": lambda s, n: s.value(n)})()
        ctx.deadline = 200 * 60
        ctx.state.update(full_only=full_only, balloon_at=0)
        task = GatherTask("Rose", "gtf_rose", max_minutes=10, until_pct=99, **kw)
        task.goes_on, task.watch = goes_on, watch and watch(clock)
        with mock.patch.multiple(task, one_cycle=lambda ctx: clock.sleep(30), check_field=mock.DEFAULT,
                                 check_gathering=mock.DEFAULT, tend_menu=mock.DEFAULT):
            _cycles, reason, _bag = task.rounds(ctx)
        return round(clock.now() / 60), reason

    def test_in_one_field_until_it_is_full(self):
        self.assertEqual(self.stay(lambda t: t / 60), (99, "bag full"))
        self.assertEqual(self.stay(lambda t: 3), (200, "run time"))  # nor for the balloon
        self.assertEqual(self.stay(lambda t: None), (200, "run time"))
        self.assertEqual(self.stay(lambda t: 40, full_only=False), (10, "time"))

    def test_a_quest_goes_on_while_it_gets_on(self):
        def watch(until):
            return lambda clock: type("W", (), {"done": None, "pinned": True, "progress": property(
                lambda s: (int(min(clock.now(), until)), 9999))})()
        quest = {"check": lambda ctx: None, "goes_on": True}
        self.assertEqual(self.stay(lambda t: 3, watch(10 ** 6), **quest), (30, "time"))
        self.assertEqual(self.stay(lambda t: 3, watch(5 * 60), **quest), (20, "time"))
        self.assertEqual(self.stay(lambda t: 3, watch(10 ** 6), **quest, full_only=False), (10, "time"))
        self.assertEqual(self.stay(lambda t: 3, watch(10 ** 6), check=lambda ctx: None), (10, "time"))  # a mob's
        self.assertEqual(self.stay(lambda t: t / 15, watch(10 ** 6), **quest), (25, "bag full"))


class HomeForTheBalloon(unittest.TestCase):
    def stay(self, balloon_at, minutes=100, **kw):
        """When a stay of the whole run, with a near-empty bag, ended and why."""
        ctx = bare_ctx(None)
        clock = ctx.controller.clock
        ctx.detect = type("D", (), {"value": lambda s, n: 3.0 if n == "backpack_pct" else False,
                                    "__call__": lambda s, n: s.value(n)})()
        ctx.deadline = minutes * 60
        if balloon_at is not None:
            ctx.state["balloon_at"] = balloon_at
        task = GatherTask("Rose", "gtf_rose", max_minutes=15, **kw)
        with mock.patch.multiple(task, one_cycle=lambda ctx: clock.sleep(30), check_field=mock.DEFAULT,
                                 check_gathering=mock.DEFAULT):
            _cycles, reason, _bag = task.rounds(ctx)
        return round(clock.now() / 60), reason

    def test_after_45_minutes(self):
        self.assertEqual(self.stay(0), (45, "time to convert the hive balloon"))
        self.assertEqual(self.stay(600), (60, "time to convert the hive balloon"))  # at the end of a period

    def test_only_with_a_time_to_go_by(self):
        self.assertEqual(self.stay(None), (100, "run time"))
        self.assertEqual(self.stay(0, minutes=40), (40, "run time"))


class DetectAdapter(unittest.TestCase):
    def profile(self, calibrated):
        data = load_profile_dict()
        data["detectors"]["backpack_pct"] = {"calibrated": calibrated, "strategies": [
            {"type": "bar_fill", "region": {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}, "fill": "pollen_fill",
             "empty": "pollen_empty", "axis": "x", "line": 0.5, "samples": 60, "min_seen": 0.3}]}
        return profile_from_dict(data)

    def frame(self, filled):
        f = Frame.solid(100, 10, (60, 60, 60))  # empty-bar colour
        return f.with_rect(0, 0, int(100 * filled), 10, (255, 200, 40))  # fill colour

    def test_uncalibrated_detector_answers_none(self):
        d = Detect(self.profile(False), lambda: self.frame(0.5), FakeClock())
        self.assertIsNone(d.value("backpack_pct"))
        self.assertIsNone(d("backpack_pct"))

    def test_backpack_reported_in_percent(self):
        d = Detect(self.profile(True), lambda: self.frame(0.5), FakeClock())
        self.assertAlmostEqual(d.value("backpack_pct"), 50, delta=3)

    def test_in_field_needs_bag_rising(self):
        clock, fill = FakeClock(), [0.10]
        d = Detect(self.profile(True), lambda: self.frame(fill[0]), clock)
        self.assertFalse(d("in_field"))  # first call records the level
        clock.sleep(0.5)
        self.assertFalse(d("in_field"))  # not risen yet
        fill[0] = 0.15
        clock.sleep(0.5)
        self.assertTrue(d("in_field"))

    def test_no_frame_is_none(self):
        d = Detect(self.profile(True), lambda: None, FakeClock())
        self.assertIsNone(d("backpack_pct"))


def load_profile_dict():
    return json.loads(DEFAULT_PROFILE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()


class LowBag(unittest.TestCase):
    """A tool that makes honey as it gathers keeps the bag near empty: don't walk home for nothing."""

    def run_gather(self, bag, deadline, max_minutes=1, balloon_at=None, **kw):
        ctx = bare_ctx(lambda name: bag if name == "backpack_pct" else None)
        ctx.state["balloon_at"] = balloon_at
        detect_value = ctx.detect.value
        ctx.detect = lambda name: None  # never disconnected
        ctx.detect.value = detect_value
        ctx.walker = None
        clock = ctx.controller.clock
        ctx.deadline = None if deadline is None else clock.now() + deadline
        events = []
        ctx.log = lambda e, **i: events.append((e, i))
        task = GatherTask("Sunflower", "gtf_sunflower", sprinkler_key=None, max_minutes=max_minutes, click=False, **kw)
        ran = ctx.runner.ran = []
        ctx.runner.run = ran.append
        homes = []
        with mock.patch("bss.macro.tasks.run_pattern", lambda *a: clock.sleep(10)), \
                mock.patch("bss.macro.tasks.walk_home", lambda ctx, bag=None: homes.append(bag)), \
                mock.patch.object(GatherTask, "check_field", lambda self, ctx: None):
            task.run(ctx)
        return ctx, events, homes

    def test_low_bag_stays_until_the_run_ends(self):
        ctx, events, homes = self.run_gather(bag=3.0, deadline=200)
        gathered = [i for e, i in events if e == "gathered"][0]
        self.assertEqual(gathered["reason"], "run time")
        self.assertGreaterEqual(gathered["seconds"], 200)
        self.assertEqual(homes, [])  # stayed in the field
        self.assertIn("gathering", [e for e, _ in events])
        self.assertFalse(ctx.state.get("need_convert"))

    def test_fuller_bag_goes_home_at_the_time_limit(self):
        ctx, events, homes = self.run_gather(bag=40.0, deadline=1000)
        self.assertEqual([i for e, i in events if e == "gathered"][0]["reason"], "time")
        self.assertEqual(homes, [40.0])
        self.assertTrue(ctx.state["need_convert"])

    def test_a_run_without_an_end_stays_too(self):
        """Until something else calls it home: here the balloon, after 45 minutes."""
        ctx, events, homes = self.run_gather(bag=3.0, deadline=None, balloon_at=0.0)
        gathered = [i for e, i in events if e == "gathered"][0]
        self.assertIn("balloon", gathered["reason"])
        self.assertGreaterEqual(gathered["seconds"], 2700)
        self.assertEqual(homes, [3.0])

    def test_realigns_on_the_fences_every_few_minutes(self):
        ctx, events, _homes = self.run_gather(bag=3.0, deadline=610, realign_route="realign_sunflower",
                                              realign_minutes=2)
        # 10 s cycles for about 610 s: a realign after each 2 minutes
        self.assertEqual(ctx.runner.ran.count("realign_sunflower"), 5)
        self.assertEqual(ctx.runner.ran[0], "gtf_sunflower")
        self.assertIn("realign", [e for e, _ in events])


class WrongSlot(unittest.TestCase):
    def test_walk_home_rescans_the_row_before_escape_moves(self):
        ran = []

        def run(name):
            ran.append(name)
            if name in ("wf_sunflower", "leave_alcove"):  # the wrong slot is wrong from anywhere
                raise RouteFailed(name, 0, {"walk": {}}, "reset", "no Make Honey at slot 6")
        ctx = types.SimpleNamespace(state={"where": "field", "field_here": "Sunflower"}, log=None,
                                    runner=types.SimpleNamespace(run=run))
        ctx.detect = lambda name: False
        ctx.controller = Controller(RecordingBackend(FakeClock()), FakeClock(), threading.Event())
        ctx.rescan_slot = lambda: ran.append("rescan") or True
        with mock.patch("bss.macro.tasks.reset_to_hive") as reset:
            self.assertEqual(walk_home(ctx), "rescan")
        reset.assert_not_called()
        self.assertEqual(ran, ["wf_sunflower", "leave_alcove", "rescan"])
