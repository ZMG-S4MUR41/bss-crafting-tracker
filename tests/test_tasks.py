"""The gather/convert loop, the detector adapter and the dry run, all on the simulator."""
import json
import threading
import types
import unittest
from unittest import mock

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend
from bss.core.vision import DEFAULT_PROFILE, profile_from_dict
from bss.macro import dryrun
from bss.macro.detect import Detect
from bss.macro.engine import TaskFailed
from bss.macro.routes import RouteFailed
from bss.macro.tasks import ConvertTask, GatherTask, orient_at_hive, walk_home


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

    def test_walk_home_that_fails_escapes_instead_of_resetting(self):
        # Blue Flower's way home goes through a portal; the dry run never shows its prompt, so E isn't
        # pressed and the walk fails. Lining up on the hive walls again gets home: no reset.
        ctx = dryrun.run(minutes=4, field="Blue Flower", hive_slot=6)
        log = ctx.runner.log
        self.assertIn("route wf_blue_flower", log)
        i = log.index("route wf_blue_flower")
        self.assertEqual(log[i + 1:i + 3], ["route leave_alcove", "route home_approach"])
        self.assertNotIn("route reset_to_hive", log)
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

        def run(name):
            tries.append(name)
            if len(tries) <= fails:
                raise RouteFailed(name, 2, {"orient": {}}, "retry", "best score 0.06, next 0.05: not clear")
        ctx = types.SimpleNamespace(state={"facing_unknown": True}, runner=types.SimpleNamespace(run=run),
                                    controller=types.SimpleNamespace(wait=lambda s: None),
                                    walker=types.SimpleNamespace(walk=lambda t, k: did.append(k), level=lambda: None,
                                                                 rotate=lambda n: did.append(n)))
        orient_at_hive(ctx)
        self.assertFalse(ctx.state["facing_unknown"])
        return did

    def test_steps_up_to_the_wall_from_the_edge_of_the_pad(self):
        self.assertEqual(self.go(0), [])
        self.assertEqual(self.go(1), ["s"])
        self.assertEqual(self.go(2), ["s", "w", 2, "s"])

    def test_gives_up_after_all_four_directions(self):
        with self.assertRaises(RouteFailed):
            self.go(5)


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
        self.assertLess(ctx.controller.clock.now(), 2)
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

    def run_gather(self, bag, deadline, max_minutes=1, **kw):
        ctx = bare_ctx(lambda name: bag if name == "backpack_pct" else None)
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
        task.go_home = lambda ctx, bag=None: homes.append(bag)
        with mock.patch("bss.macro.tasks.run_pattern", lambda *a: clock.sleep(10)), \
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

    def test_without_a_run_end_the_time_limit_still_sends_it_home(self):
        _ctx, _events, homes = self.run_gather(bag=3.0, deadline=None)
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
