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
from bss.macro.tasks import ConvertTask, GatherTask, walk_home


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
        # pressed and the walk fails. Escape moves and lining up on the hive walls get home: no reset.
        ctx = dryrun.run(minutes=4, field="Blue Flower", hive_slot=6)
        log = ctx.runner.log
        self.assertIn("route wf_blue_flower", log)
        i = log.index("route wf_blue_flower")
        self.assertEqual(log[i + 1:i + 3], ["route unstick", "route home_approach"])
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
        ctx, ran = self.ctx(fail=("home_approach",))
        with mock.patch("bss.macro.tasks.reset_to_hive") as reset:
            self.assertEqual(walk_home(ctx), "reset")
        reset.assert_called_once()
        self.assertEqual(ran, ["home_approach", "unstick", "home_approach"])

    def test_wedged_escapes_before_resetting(self):
        ctx, ran = self.ctx(fail=("wf_pine_tree",))
        ctx.state["field_here"] = "Pine Tree"
        with mock.patch("bss.macro.tasks.reset_to_hive") as reset:
            self.assertEqual(walk_home(ctx), "unstick")
        reset.assert_not_called()
        self.assertEqual(ran, ["wf_pine_tree", "unstick", "home_approach"])

    def test_known_field_uses_its_walk_home(self):
        ctx, ran = self.ctx()
        ctx.state["field_here"] = "Pine Tree"
        self.assertEqual(walk_home(ctx), "wf_pine_tree")
        self.assertEqual(ran, ["wf_pine_tree"])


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
        ctx = bare_ctx(lambda name: None)
        ctx.state.update(where="hive", need_convert=True)
        ConvertTask(fallback_s=30).run(ctx)
        self.assertAlmostEqual(ctx.controller.clock.now(), 30.05, delta=1.1)
        self.assertFalse(ctx.state["need_convert"])
        self.assertFalse(ctx.state["converting"])

    def test_convert_never_presses_e_off_the_pad(self):
        ctx = bare_ctx(lambda name: False if name == "hive_prompt" else 50.0)
        ctx.state.update(where="hive", need_convert=True)
        with self.assertRaisesRegex(TaskFailed, "E not pressed"):
            ConvertTask().run(ctx)
        self.assertNotIn("e", [k for k, *_ in getattr(ctx.controller.backend, "presses", [])])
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

    def test_convert_stalls(self):
        ctx = bare_ctx(lambda name: 50.0)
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
