"""The shop guard stops the run when a shop opens; a fresh start never walks blind."""
import threading
import time
import types
import unittest
from unittest import mock

from bss.core.contracts import Controller, FakeClock, RecordingBackend, RealClock, StopRequested
from bss.macro.guard import ShopGuard, shop_open
from bss.macro.live import on_pad
from bss.macro.movement import Walker
from bss.macro.tasks import walk_home


class ShopText(unittest.TestCase):
    def test_leave_shop_trips(self):
        for text in ("Leave Shop", "E | Leave Shop", "Leave  Sh0p".replace("0", "o"), "LEAVE SHOP"):
            self.assertTrue(shop_open(text), text)

    def test_other_prompts_do_not(self):
        for text in ("Make Honey", "Fire the Red Cannon", "Open Shop", "Send Trade Request to bee", "", None):
            self.assertFalse(shop_open(text), text)


class Guard(unittest.TestCase):
    def test_check_sets_stop_and_logs(self):
        stop, logged = threading.Event(), []
        g = ShopGuard(lambda: "Leave Shop", stop, log=lambda e, **i: logged.append(e))
        self.assertTrue(g.check())
        self.assertTrue(stop.is_set())
        self.assertEqual(logged, ["shop"])

    def test_background_thread_stops_a_held_walk(self):
        stop = threading.Event()
        reads = iter(["Make Honey", "", "Leave Shop"])
        clock = RealClock()
        ctrl = Controller(RecordingBackend(clock), clock, stop)
        with ShopGuard(lambda: next(reads, "Leave Shop"), stop, interval=0.01):
            ctrl.down("w")
            with self.assertRaises(StopRequested):
                for _ in range(500):
                    ctrl.wait(0.01)
        self.assertEqual(ctrl.held, set())  # every key let go
        self.assertEqual(ctrl.backend.events[-1][1:], ("w", "up"))

    def test_a_failing_look_is_skipped(self):
        stop = threading.Event()
        def boom():
            raise OSError("no frame")
        with ShopGuard(boom, stop, interval=0.01):
            time.sleep(0.05)
        self.assertFalse(stop.is_set())


def ctx_with(detect, state=None):
    ran = []
    ctx = types.SimpleNamespace(state=dict(state or {"where": "unknown"}), log=None,
                                runner=types.SimpleNamespace(run=ran.append))
    ctx.detect = detect
    ctx.keys = RecordingBackend(FakeClock())
    ctx.controller = Controller(ctx.keys, FakeClock(), threading.Event())
    ctx.walker = Walker(ctx.controller, lambda: 27.0)
    return ctx, ran


def walked(ctx):
    return [key for _t, key, what in ctx.keys.events if what == "down" and key in "wasd"]


class FreshStart(unittest.TestCase):
    def test_banner_counts_as_on_the_pad(self):
        ctx, _ = ctx_with(lambda name: name == "hive_banner")
        self.assertTrue(on_pad(ctx))
        ctx, _ = ctx_with(lambda name: False)
        self.assertFalse(on_pad(ctx))

    def test_unknown_camera_resets_instead_of_walking_blind(self):
        looked = []
        blind = types.SimpleNamespace(way=lambda turn, near: looked.append(near))  # looked round at no hives: None
        for sight in (None, blind):
            ctx, ran = ctx_with(lambda name: False, {"where": "unknown", "facing_unknown": True})
            ctx.hive_sight = sight
            with mock.patch("bss.macro.tasks.reset_to_hive") as reset:
                self.assertEqual(walk_home(ctx), "reset")
            reset.assert_called_once()
            self.assertEqual((ran, walked(ctx)), ([], []))  # no home_approach, no unstick
        self.assertEqual(looked, [False])  # and the pad wasn't taken for seen

    def test_unknown_camera_does_not_walk_home_from_a_field_either(self):
        """2026-12-22: started in Sunflower, it wandered round Dandelion before resetting all the same."""
        for unknown, ways in ((True, []), (False, ["wf_sunflower"])):
            ctx, ran = ctx_with(lambda name: False, {"where": "unknown", "facing_unknown": unknown})
            ctx.field_here = lambda: "Sunflower"
            with mock.patch("bss.macro.tasks.reset_to_hive"):
                self.assertEqual(walk_home(ctx), "reset" if unknown else "wf_sunflower")
            self.assertEqual(ran, ways)

    def test_banner_means_already_home(self):
        ctx, ran = ctx_with(lambda name: name == "hive_banner")
        self.assertEqual(walk_home(ctx), "already")
        self.assertEqual(ran, [])


if __name__ == "__main__":
    unittest.main()
