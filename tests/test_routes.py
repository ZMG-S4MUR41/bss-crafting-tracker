import json
import math
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro.movement import Walker
from bss.macro.routes import (
    ROUTES_DIR,
    RouteError,
    RouteFailed,
    RouteRunner,
    all_route_names,
    load_route,
    resolve_tiles,
    validate,
)
from bss.macro.sim import SimBackend


def route(*steps, name="t", params=None):
    r = {"name": name, "measured": False, "lands": "center", "facing": "north", "steps": list(steps)}
    if params is not None:
        r["params"] = params
    return r


MEASURED_ROUTES = {"natro_cannon", "gtc_blueberry_cannon", "reset_to_hive", "respawn", "hive_to_ramp", "wf_sunflower", "ramp_to_hive", "ramp_to_hive_again", "wf_dandelion", "orient_at_hive", "gtf_pumpkin", "leave_alcove", "gtq_bee", "gtc_extreme_mm", "leave_cannon", "leave_platform", "cannon_try", "cannon_jump", "cannon_back", "cannon_quick", "hive_to_cannon"}  # checked in the game


class Detector:
    """Fake detector: answers from a dict of name -> list of answers (last one repeats)."""

    def __init__(self, **answers):
        self.answers = {k: list(v) for k, v in answers.items()}
        self.calls = {}

    def __call__(self, name):
        n = self.calls.get(name, 0)
        self.calls[name] = n + 1
        seq = self.answers.get(name, [True])
        return seq[min(n, len(seq) - 1)]


class Rig:
    """A runner over a temporary route folder, on a fake clock with a recording backend."""

    def __init__(self, routes, detect=None, hive_slot=1, speed=20.0, sim=False):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        for r in routes:
            (self.folder / f"{r['name']}.json").write_text(json.dumps(r), encoding="utf-8")
        self.clock = FakeClock()
        self.backend = SimBackend(self.clock, lambda: speed) if sim else RecordingBackend(self.clock)
        self.c = Controller(self.backend, self.clock)
        self.walker = Walker(self.c, lambda: speed)
        self.detect = detect or Detector()
        self.runner = RouteRunner(self.c, self.walker, self.detect, hive_slot, folder=self.folder)

    def run(self, name="t", *part):
        try:
            self.runner.run(name, *part)
        finally:
            self.tmp.cleanup()

    def downs(self):
        return [k for _t, k, e in self.backend.events if e == "down"]


class Validation(unittest.TestCase):
    def assertInvalid(self, r, text):
        with self.assertRaises(RouteError) as cm:
            validate(r)
        self.assertIn(text, str(cm.exception))

    def test_shipped_routes_valid_and_marked(self):
        files = sorted(ROUTES_DIR.glob("*.json"))
        self.assertGreaterEqual(len(files), 6)
        for f in files:
            with self.subTest(route=f.stem):
                r = load_route(f.stem)
                self.assertIs(r["measured"], f.stem in MEASURED_ROUTES)

    def test_shipped_includes_resolve(self):
        runner = RouteRunner(None, None, None)
        for f in ROUTES_DIR.glob("*.json"):
            runner.check(f.stem)

    def test_unknown_kind(self):
        self.assertInvalid(route({"soar": {"tiles": 2}}), "unknown step kind 'soar'")

    def test_missing_field(self):
        self.assertInvalid(route({"walk": {"keys": ["w"]}}), "step 1: walk is missing 'tiles'")

    def test_unknown_field(self):
        self.assertInvalid(route({"walk": {"tiles": 1, "keys": ["w"], "speed": 3}}), "unknown field 'speed'")

    def test_walk_that_stops_at_a_wall(self):
        self.good_walk = lambda **more: {"name": "x", "measured": False,
                                         "steps": [{"walk": {"tiles": 9, "keys": ["s"], **more}}]}
        validate(self.good_walk(stop_at_wall={"least": 4}))
        for bad in (True, {}, {"least": -1}, {"least": 4, "most": 9}):
            self.assertRaises(RouteError, validate, self.good_walk(stop_at_wall=bad))

    def test_to_pad(self):
        def way(**args):
            return {"name": "x", "measured": False, "params": ["hive_slot"], "steps": [{"to_pad": args}]}
        validate(way(from_ramp=23.2))
        validate(way(keys=["a"], tiles=40, fallback_route="row_to_pad"))
        for bad in ({}, {"keys": ["a"]}, {"tiles": 4}, {"from_ramp": 3, "keys": ["a"], "tiles": 4}, {"from_ramp": -1},
                    {"keys": ["q"], "tiles": 4}):
            self.assertRaises(RouteError, validate, way(**bad))

    def test_bad_key(self):
        self.assertInvalid(route({"walk": {"tiles": 1, "keys": ["q"]}}), "'q' is not a movement key")
        self.assertInvalid(route({"tap": {"key": "f13"}}), "unknown key 'f13'")
        self.assertInvalid(route({"walk": {"tiles": 1, "keys": ["w", "s"]}}), "cancel out")

    def test_missing_top_level(self):
        r = route()
        del r["measured"]
        self.assertInvalid(r, "missing 'measured'")

    def test_per_slot_needs_param(self):
        self.assertInvalid(route({"walk": {"tiles": {"per_slot": 2, "plus": 1}, "keys": ["d"]}}),
                           "hive_slot")
        validate(route({"walk": {"tiles": {"per_slot": 2, "plus": 1}, "keys": ["d"]}}, params=["hive_slot"]))

    def test_bad_on_fail(self):
        self.assertInvalid(route({"confirm": {"detector": "x", "timeout_s": 1, "on_fail": "panic"}}),
                           "on_fail must be one of")

    def test_short_forms(self):
        validate(route({"route": "other"}, {"rotate": -2}, {"wait": 100}, {"jump": {}},
                       {"confirm": {"detector": "x", "timeout_s": 1}}))
        self.assertInvalid(route({"walk": 3}), "needs an object")

    def test_load_missing(self):
        with self.assertRaises(RouteError):
            load_route("no_such_route")


class Running(unittest.TestCase):
    def test_per_slot_maths(self):
        tiles = {"per_slot": 9, "plus": -2}
        self.assertEqual([resolve_tiles(tiles, s) for s in range(1, 7)], [7, 16, 25, 34, 43, 52])
        for slot in range(1, 7):
            with self.subTest(slot=slot):
                rig = Rig([route({"walk": {"tiles": tiles, "keys": ["d"]}}, params=["hive_slot"])],
                          hive_slot=slot)
                rig.run()
                t = rig.clock.now()
                self.assertAlmostEqual(t, (9 * slot - 2) * 4 / 20, delta=Controller.STEP)

    def test_bad_slot(self):
        with self.assertRaises(ValueError):
            RouteRunner(None, None, None, hive_slot=7)

    def test_strafe_until_detector(self):
        det = Detector(cannon_prompt=[False] * 5 + [True])
        rig = Rig([route({"strafe_until": {"keys": ["d"], "detector": "cannon_prompt", "max_s": 3,
                                           "poll_ms": 50, "settle_ms": 100}})], detect=det)
        rig.run()
        downs = [t for t, k, e in rig.backend.events if k == "d" and e == "down"]
        ups = [t for t, k, e in rig.backend.events if k == "d" and e == "up"]
        self.assertAlmostEqual(ups[0] - downs[0], 0.25, delta=Controller.STEP)  # 5 polls of 50 ms
        self.assertEqual(det.calls["cannon_prompt"], 7)  # 6 while strafing, 1 after settling
        self.assertEqual(rig.downs(), ["d"])  # no step back

    def test_overshoot_correction(self):
        det = Detector(cannon_prompt=[False, False, True, False, True])
        rig = Rig([route({"strafe_until": {"keys": ["d"], "detector": "cannon_prompt", "max_s": 3,
                                           "overshoot_back_tiles": 0.5}})], detect=det, sim=True)
        rig.run()
        self.assertIn("a", [k for _t, k in rig.backend.presses])
        x, _y = rig.backend.position
        strafed = 2 * 0.05 * 20 / 4  # two 50 ms polls at 5 tiles/s
        self.assertAlmostEqual(x, strafed - 0.5, delta=0.01)
        self.assertTrue(any("stepping back" in line for line in rig.runner.log))

    def _past_prompts(self, shows, reads=0.4):
        """Prompts along the way: {(from, to) in tiles: whether it is the cannon's}. Reading one takes `reads` seconds,
        while the character walks on."""
        rig = Rig([route({"strafe_until": {"keys": ["d"], "detector": "cannon_prompt", "max_s": 3, "settle_ms": 500,
                                           "overshoot_back_tiles": 1.5, "back_tries": 9}})], sim=True)

        def at():
            x = rig.backend.position[0]
            return next((is_it for (a, b), is_it in shows.items() if a <= x <= b), None)

        class Eyes:
            def __call__(self, name):
                said = at()
                rig.c.wait(reads)
                return bool(said)

            def prompt_up(self):
                rig.c.wait(0.05)
                return at() is not None
        rig.runner.detect = Eyes()
        return rig

    def test_stops_for_a_prompt_before_it_is_read(self):
        rig = self._past_prompts({(5, 7): True})
        rig.run()
        self.assertTrue(5 <= rig.backend.position[0] <= 7)

    def test_runs_past_somebody_elses_prompt(self):
        rig = self._past_prompts({(2, 3): False, (6, 8): True})
        rig.run()
        self.assertTrue(6 <= rig.backend.position[0] <= 8)

    def test_no_prompt_at_all(self):
        with self.assertRaises(RouteFailed):
            self._past_prompts({(2, 3): False}).run()

    def test_overshoot_still_lost_fails(self):
        det = Detector(cannon_prompt=[True, False])
        rig = Rig([route({"strafe_until": {"keys": ["d"], "detector": "cannon_prompt", "max_s": 3,
                                           "on_fail": "retry"}})], detect=det)
        with self.assertRaises(RouteFailed) as cm:
            rig.run()
        self.assertEqual(cm.exception.on_fail, "retry")

    def test_strafe_times_out(self):
        rig = Rig([route({"strafe_until": {"keys": ["a"], "detector": "hive_prompt", "max_s": 2}})],
                  detect=Detector(hive_prompt=[False]))
        with self.assertRaises(RouteFailed) as cm:
            rig.run()
        self.assertEqual(cm.exception.on_fail, "reset")
        self.assertEqual(cm.exception.index, 0)
        self.assertAlmostEqual(rig.clock.now(), 2.0, delta=Controller.STEP)
        self.assertEqual(rig.c.held, set())

    def test_cannon_sequence(self):
        rig = Rig([route({"cannon": {"hold": ["a", "w"], "deploy_after_ms": 600, "glide_ms": 2000,
                                     "post_rotate": -2, "land_ms": 1000}})])
        rig.run()
        ev = rig.backend.events
        self.assertEqual([(k, e) for _t, k, e in ev], [
            ("e", "down"), ("e", "up"),
            ("a", "down"), ("w", "down"),
            ("space", "down"), ("space", "up"), ("space", "down"), ("space", "up"),
            ("space", "down"), ("space", "up"),
            ("a", "up"), ("w", "up"),
            ("comma", "down"), ("comma", "up"), ("comma", "down"), ("comma", "up"),
        ])
        t = [round(x, 3) for x, _k, _e in ev]
        self.assertAlmostEqual(t[1] - t[0], 0.1, places=3)     # E held ~100 ms
        self.assertEqual(t[2], t[1])                            # direction held straight after
        self.assertAlmostEqual(t[4] - t[2], 0.6, places=3)      # deploy_after_ms
        self.assertAlmostEqual(t[8] - t[7], 2.0, places=3)      # glide_ms after the second Space
        self.assertAlmostEqual(rig.clock.now() - t[-1], 1.0, places=3)  # land_ms

    def test_cannon_glide_in_sim(self):
        rig = Rig([route({"cannon": {"hold": ["w"], "deploy_after_ms": 500, "glide_ms": 2000,
                                     "post_rotate": 0, "land_ms": 0}})], sim=True)
        rig.backend.glide_speed = 10.0
        rig.run()
        _x, y = rig.backend.position
        # glide from the second Space down: its 50 ms hold + 2 s at 10 tiles/s; then walking
        # (5 tiles/s) while the closing Space is held 50 ms before the keys are let go
        self.assertAlmostEqual(y, 10.0 * 2.05 + 5.0 * 0.05, delta=0.01)
        self.assertEqual(rig.backend.state, "walk")

    def test_include_runs_and_cycle_detected(self):
        a = route({"route": "b"}, name="a")
        b = route({"walk": {"tiles": 1, "keys": ["w"]}}, name="b")
        rig = Rig([a, b])
        rig.run("a")
        self.assertEqual(rig.runner.log, ["route a", "route b"])

        a = route({"walk": {"tiles": 1, "keys": ["w"]}}, {"route": "b"}, name="a")
        b = route({"route": "c"}, name="b")
        c = route({"route": "a"}, name="c")
        rig = Rig([a, b, c])
        with self.assertRaises(RouteError) as cm:
            rig.run("a")
        self.assertIn("a -> b -> c -> a", str(cm.exception))
        self.assertEqual(rig.backend.events, [])  # caught before any key went down

    def test_only_some_of_its_steps(self):
        """The rest of a way home whose first steps were walked another way."""
        steps = [{"walk": {"tiles": 1, "keys": [key]}} for key in "wasd"]
        for part, walked in (((), "wasd"), ((2,), "sd"), ((1, 2), "a"), ((0, 1), "w"), ((4,), "")):
            rig = Rig([route(*steps)])
            rig.run("t", *part)
            self.assertEqual("".join(rig.downs()), walked)
        rig = Rig([route(*steps, {"strafe_until": {"keys": ["a"], "detector": "hive_prompt", "max_s": 2}})],
                  detect=Detector(hive_prompt=[False]))
        with self.assertRaises(RouteFailed) as cm:
            rig.run("t", 3)
        self.assertEqual(cm.exception.index, 4)  # counted from the route's first step all the same

    def test_confirm_fails_with_on_fail(self):
        rig = Rig([route({"wait": 100}, {"confirm": {"detector": "in_field", "timeout_s": 2,
                                                     "on_fail": "abort"}})],
                  detect=Detector(in_field=[False]))
        with self.assertRaises(RouteFailed) as cm:
            rig.run()
        e = cm.exception
        self.assertEqual((e.on_fail, e.index, e.route), ("abort", 1, "t"))
        self.assertEqual(e.step, {"confirm": {"detector": "in_field", "timeout_s": 2, "on_fail": "abort"}})
        self.assertAlmostEqual(rig.clock.now(), 2.1, delta=Controller.STEP)

    def test_confirm_passes_late(self):
        det = Detector(in_field=[False, False, True])
        rig = Rig([route({"confirm": {"detector": "in_field", "timeout_s": 2}})], detect=det)
        rig.run()
        self.assertAlmostEqual(rig.clock.now(), 0.1, delta=Controller.STEP)

    def test_confirm_unknown_detector_carries_on(self):
        rig = Rig([route({"confirm": {"detector": "in_field", "timeout_s": 2}})],
                  detect=Detector(in_field=[None]))
        rig.run()
        self.assertTrue(any("unchecked" in line for line in rig.runner.log))

    def test_taps_and_camera(self):
        rig = Rig([route({"tap": {"key": "esc", "ms": 50}}, {"tap": {"key": "r", "times": 2}},
                         {"rotate": 1}, {"zoom": -1}, {"tilt": 1}, {"jump": {}})])
        rig.run()
        self.assertEqual(rig.downs(), ["esc", "r", "r", "period", "i", "pageup", "space"])

    def test_shipped_cactus_goes_by_cannon(self):
        clock = FakeClock()
        sim = SimBackend(clock, lambda: 28)
        c = Controller(sim, clock)
        det = Detector(cannon_prompt=[True])
        runner = RouteRunner(c, Walker(c, lambda: 28), det, hive_slot=3)
        runner.run("gtf_cactus_cannon")
        self.assertEqual(runner.log[:3], ["route gtf_cactus_cannon", "route hive_to_cannon", "route cannon_quick"])
        self.assertEqual(c.held, set())
        keys = [k for _t, k in sim.presses]
        self.assertEqual(keys.count("e"), 1)  # once, on the confirmed cannon prompt
        self.assertNotIn("period", keys)       # Natro's camera turns only change which keys steer
        self.assertNotIn("comma", keys)

    def test_shipped_reset_dry_run(self):
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock)
        det = Detector(facing_away_from_hive=[0.0, 0.29, 1.0, 0.29])
        RouteRunner(c, Walker(c, lambda: 28), det).run("reset_to_hive")
        downs = [k for _t, k, e in backend.events if e == "down"]
        self.assertEqual(downs[:3], ["esc", "r", "enter"])
        # turned until the view went dark, and back from a look at the next way
        self.assertEqual((downs.count("comma"), downs.count("period")), (3, 1))
        self.assertEqual(det.calls, {"hive_prompt": 1, "facing_away_from_hive": 4})  # its pad first



class Lasting(unittest.TestCase):
    def test_the_log_does_not_grow_for_days(self):
        rig = Rig([route({"wait": {"ms": 10}})])
        for _ in range(3 * rig.runner.MOST_LOG):
            rig.runner.run("t")
        self.assertGreater(len(rig.runner.log), 1000)
        self.assertLess(len(rig.runner.log), 2100)


class Orient(unittest.TestCase):
    def run_orient(self, scores, **args):
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock)
        runner = RouteRunner(c, Walker(c, lambda: 28), Detector(dark=scores))
        step = {"orient": dict({"detector": "dark"}, **args)}
        from bss.macro.routes import normalise_step
        kind, a = normalise_step(step)
        runner._do_orient("t", 0, step, a)
        downs = [k for _t, k, e in backend.events if e == "down"]
        return downs.count("period") - downs.count("comma"), runner

    def test_stops_on_first_good_direction(self):
        net, _ = self.run_orient([0.0, 0.0, 0.95, 0.0])
        self.assertEqual(net, 2)

    def test_the_best_of_several_good_directions(self):
        # At the hive, 2026-12-23: from one side of the pad the way beside the right one was dark too
        for ways, right in (({3: 0.92, 4: 1.0, 5: 0.4}, [4]), ({3: 1.0, 4: 1.0, 5: 0.95}, [3, 4]),
                            ({3: 1.0, 4: 1.0, 5: 1.0}, [4]), ({4: 1.0, 5: 0.93}, [4]), ({4: 1.0}, [4])):
            for start in range(8):
                for press in (1, -1):
                    at = [start]
                    walker = types.SimpleNamespace(zoom_out=lambda: None, rotate=lambda n: at.append(at[-1] + n))
                    controller = types.SimpleNamespace(wait=lambda s: None)
                    runner = RouteRunner(controller, walker, lambda name: ways.get(at[-1] % 8, 0.02))
                    runner._do_orient("t", 0, {}, {"detector": "dark", "presses": press, "max_turns": 8})
                    self.assertIn(at[-1] % 8, right, (ways, start, press))

    def test_goes_back_to_the_best_when_none_is_good(self):
        net, _ = self.run_orient([0.1, 0.7, 0.2, 0.1], max_turns=4)
        self.assertEqual(net, 1)  # three turns out, two back

    def test_fails_when_nothing_scores(self):
        from bss.macro.routes import RouteFailed
        with self.assertRaises(RouteFailed) as cm:
            self.run_orient([0.1] * 8)
        self.assertEqual(cm.exception.on_fail, "retry")

    def test_cannot_tell_leaves_camera_as_it_was(self):
        net, runner = self.run_orient([0.0, None])
        self.assertEqual(net, 0)
        self.assertIn("can't tell", runner.log[-1])

    def test_the_way_that_clearly_stands_out(self):
        # At the hive, 2026-12-22: 0.55 the right way (the honeycomb's yellow side fills the rest), 0.06 at most else
        net, _ = self.run_orient([0.01, 0.06, 0.0, 0.55, 0.0, 0.02, 0.0, 0.01], min_score=0.45, contrast=3)
        self.assertEqual(net % 8, 3)
        for scores in ([0.03, 0.06, 0.05, 0.06, 0.0, 0.02, 0.0, 0.01], [0.5, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]):
            with self.assertRaises(RouteFailed):
                self.run_orient(scores, min_score=0.45, contrast=3)

    def test_bad_orient_step(self):
        with self.assertRaises(RouteError):
            validate({"name": "x", "measured": False, "steps": [{"orient": {"detector": "d", "presses": 0}}]})


class CannonSafety(unittest.TestCase):
    def test_no_e_without_the_cannon_prompt(self):
        from bss.macro.routes import RouteFailed
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock)
        runner = RouteRunner(c, Walker(c, lambda: 28), Detector(cannon_prompt=[False]))
        step = {"cannon": {"hold": [], "deploy_after_ms": 1, "glide_ms": 1}}
        with self.assertRaises(RouteFailed):
            runner._do_cannon("t", 0, step, step["cannon"])
        self.assertNotIn("e", [k for _t, k, e in backend.events])


if __name__ == "__main__":
    unittest.main()


class StepSearch(unittest.TestCase):
    """strafe_until with step_tiles: short steps with a look after each (the hive pad)."""

    def run_step(self, answers, routes=None, **args):
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock)
        runner = RouteRunner(c, Walker(c, lambda: 27), Detector(pad=answers))
        if routes:
            runner._cache = getattr(runner, "_cache", {})
            real = runner.route
            runner.route = lambda n: routes[n] if n in routes else real(n)
        step = {"strafe_until": dict({"keys": ["d"], "detector": "pad", "max_s": 1, "step_tiles": 1}, **args)}
        from bss.macro.routes import normalise_step
        kind, a = normalise_step(step)
        runner._do_strafe_until("t", 0, step, a)
        return [k for _t, k, e in backend.events if e == "down"], runner

    def test_stops_when_seen(self):
        downs, _ = self.run_step([False, False, True])
        self.assertEqual(downs, ["d", "d"])

    def test_both_ways_searches_back(self):
        # 1 s at 27 studs/s is about 7 one-tile steps right, then up to 14 left
        downs, _ = self.run_step([False] * 10 + [True], both_ways=True)
        self.assertEqual(downs.count("d"), 8)
        self.assertEqual(downs.count("a"), 2)

    def test_either_detector_counts(self):
        # "Make Honey" never shows with a near-empty bag; the hive's banner does (2026-12-21)
        clock = FakeClock()
        c = Controller(RecordingBackend(clock), clock)
        runner = RouteRunner(c, Walker(c, lambda: 27), Detector(prompt=[False], banner=[False, False, True]))
        self.assertTrue(runner._seen("prompt|banner") is False)
        self.assertTrue(runner._seen("prompt|banner") is False)
        self.assertTrue(runner._seen("prompt|banner") is True)
        none = RouteRunner(c, Walker(c, lambda: 27), Detector(a=[None], b=[None]))
        self.assertIsNone(none._seen("a|b"))

    def test_the_second_is_only_looked_at_when_the_first_says_no(self):
        clock = FakeClock()
        c, looked = Controller(RecordingBackend(clock), clock), []
        runner = RouteRunner(c, Walker(c, lambda: 27), lambda name: looked.append(name) or name == "prompt")
        self.assertIs(runner._seen("prompt|banner"), True)
        self.assertEqual(looked, ["prompt"])

    def test_row_to_pad_looks_for_the_banner_too(self):
        import json
        from bss.macro.routes import ROUTES_DIR
        steps = json.loads((ROUTES_DIR / "row_to_pad.json").read_text(encoding="utf-8"))["steps"]
        self.assertEqual(steps[-1]["strafe_until"]["detector"], "hive_prompt|hive_banner")

    def test_fails_without_both_ways(self):
        from bss.macro.routes import RouteFailed
        with self.assertRaises(RouteFailed):
            self.run_step([False])

    def test_fallback_route_runs_once(self):
        from bss.macro.routes import RouteFailed
        again = route({"walk": {"tiles": 2, "keys": ["a"]}},
                      {"strafe_until": {"keys": ["d"], "detector": "pad", "max_s": 1, "step_tiles": 1,
                                        "fallback_route": "again"}}, name="again")
        with self.assertRaises(RouteFailed):  # never found: the fallback runs once, not forever
            self.run_step([False], routes={"again": again}, fallback_route="again")
        downs, runner = self.run_step([False] * 9 + [True], routes={"again": again}, fallback_route="again")
        self.assertIn("route again", runner.log)

    def test_a_route_is_not_its_own_fallback(self):
        """home_approach ends with row_to_pad, whose fallback is home_approach: walked twice for nothing."""
        from bss.macro.routes import RouteFailed
        clock = FakeClock()
        c = Controller(RecordingBackend(clock), clock)
        runner = RouteRunner(c, Walker(c, lambda: 27), lambda name: False, hive_slot=5)
        for name, times in (("home_approach", 1), ("wf_pine_tree", 1)):
            del runner.log[:]
            with self.assertRaises(RouteFailed):
                runner.run(name)
            self.assertEqual(runner.log.count("route home_approach"), times, name)
            self.assertEqual(runner._running, [])

    def test_it_backs_up_in_the_middle_of_the_own_hive(self):
        """Not at the wall between two hives: a post stands out there, and beside it the character ended too near the
        hives for any prompt, so that the whole search was for nothing (2026-12-24)."""
        for slot in range(1, 7):
            clock = FakeClock()
            c = Controller(RecordingBackend(clock), clock)
            runner = RouteRunner(c, Walker(c, lambda: 27), lambda name: True, hive_slot=slot)
            walked, runner.walker.walk = [], lambda tiles, *keys: walked.append((round(tiles, 1), keys))
            runner.run("row_to_pad")
            self.assertEqual([keys for _tiles, keys in walked[:3]], [("s",), ("w",), ("a",)])  # first to the ramp's side
            self.assertEqual(walked[3:5], [(round(9.6 * slot - 5.6, 1), ("d",)), (8, ("s",))])
            tiles, keys = walked[5]
            self.assertEqual(keys, ("w",))
            self.assertTrue(3.4 < tiles < 4.5, tiles)  # the prompt shows from 3 on; the ramp's foot begins at 4.5

    def test_never_pushed_against_the_ramp_where_it_can_be_climbed(self):
        """The ramp's foot begins 4.5 tiles from the hives' wall. Pushed there, the character climbs it and ends in the
        lane behind it: ways home got lost by that now and then (2026-12-23)."""
        for name in ["home_approach", "leave_alcove", "hive_to_ramp", "natro_ramp"] + \
                [n for n in all_route_names() if n.startswith("wf_") and (ROUTES_DIR / "natro" / f"{n}.json").exists()]:
            for slot in (1, 3, 6):
                clock = FakeClock()
                c = Controller(RecordingBackend(clock), clock)
                runner = RouteRunner(c, Walker(c, lambda: 27), lambda name: "portal" in name, hive_slot=slot)
                walked, runner.walker.walk = [], lambda tiles, *keys, stop=None: walked.append((tiles, keys))
                self.assertRaises(RouteFailed, runner.run, name) if name.startswith(("wf_", "ho", "le")) else runner.run(name)
                last = max(i for i, (tiles, keys) in enumerate(walked) if keys == ("a",) and tiles >= 9)
                out = 0.0  # from the wall, once a walk back has ended against it
                for tiles, keys in walked[max(i for i in range(last) if walked[i][1] == ("s",) and walked[i][0] >= 8) + 1:last]:
                    out += tiles * ((keys == ("w",)) - (keys == ("s",)))
                self.assertLessEqual(out, 4, (name, slot))


class Ground(RecordingBackend):
    """A character that slides along walls. In tiles; x to the right, y away from the hives, both as the camera looks.
    walls: (left, right, near, far) of what stands there."""

    def __init__(self, x, y, walls, speed=27.0):
        clock = FakeClock()
        super().__init__(clock)
        self.x, self.y, self.walls, self.speed, self.held = x, y, walls, speed, set()
        real = clock.sleep

        def sleep(s):
            for _ in range(max(1, round(s / 0.02))):
                self.go_on(s / max(1, round(s / 0.02)))
            real(s)
        clock.sleep = sleep
        c = Controller(self, clock)
        self.runner = RouteRunner(c, Walker(c, lambda: 27.0), lambda name: self.sees(name))

    def key_down(self, key):
        super().key_down(key)
        self.held.add(key)

    def key_up(self, key):
        super().key_up(key)
        self.held.discard(key)

    def blocked(self, x, y):
        return any(left - 0.5 < x < right + 0.5 and near - 0.5 < y < far + 0.5 for left, right, near, far in self.walls)

    def go_on(self, s):
        across, out = ("d" in self.held) - ("a" in self.held), ("w" in self.held) - ("s" in self.held)
        if across or out:
            step = self.speed / 4 * s / math.hypot(across, out)
            if not self.blocked(self.x + step * across, self.y):
                self.x += step * across
            if not self.blocked(self.x, self.y + step * out):
                self.y += step * out


class HomeFromRose(unittest.TestCase):
    """From the foot of the red platform beside the Sunflower Field. The map is measured in the pictures of two walks
    that failed (2026-12-26 22:29 and 23:52); 0, 0 is the middle of the pad "3"."""

    PRESENT = (-7.0, -3.1, -2.5, 1.7)
    WALLS = [(-40, -7.0, -7.5, 4), (-40, -5.4, 4, 60),  # the dark wall behind Black Bear, the red one beside the field
             (3.8, 20, -0.2, 0.2), (20.2, 20.6, 0, 30), (14, 18, -4.5, -1),  # the white fence, the honey board
             (-40, 80, -40, -24), (-14, 5.6, -24, -15)]  # the hives; the cannon's platform and the ramp

    def walk(self, name, x, y, present=True, slot=2, speed=27.0):
        ground = Ground(x, y, self.WALLS + [self.PRESENT] * present, speed)
        ground.runner.hive_slot = slot
        ground.sees = lambda name: abs(ground.x - 9.6 * slot) < 2.5 and 3 < ground.y + 24 < 7.5
        try:
            ground.runner.run(name, 6)
        except RouteFailed:
            pass
        return ground

    def test_natros_ends_in_the_wrong_lane(self):
        real = RouteRunner.route
        natro = json.loads((ROUTES_DIR / "natro" / "wf_rose.json").read_text(encoding="utf-8"))
        with unittest.mock.patch.object(RouteRunner, "route", lambda r, n: natro if n == "wf_rose" else real(r, n)):
            ground = self.walk("wf_rose", -4.3, 4)
        self.assertFalse(ground.sees("hive_prompt"))

    def test_it_gets_home(self):
        """From a few tiles off, with the present and after Beesmas without it, a little faster or slower than counted."""
        for present in (True, False):
            for x, y in ((-4.3, 4), (-4.9, 2.5), (-2, 3), (0, 6), (2, 9), (-4.3, 9)):
                for speed in (25.5, 27.0, 28.5):
                    for slot in (1, 2, 6):
                        ground = self.walk("wf_rose", x, y, present, slot, speed)
                        self.assertTrue(ground.sees("hive_prompt"), (present, x, y, speed, slot, ground.x, ground.y))
                        self.assertNotIn("route home_approach", ground.runner.log)  # at the first go

    def test_it_begins_as_natros(self):
        natro = json.loads((ROUTES_DIR / "natro" / "wf_rose.json").read_text(encoding="utf-8"))["steps"]
        self.assertEqual(load_route("wf_rose")["steps"][:6], natro[:6])


class Row(Ground):
    """The hive row: the ramp's side at x 0, the hives' walls at y 0. Every pad has a prompt, 2 tiles to each side of its
    middle and 3 to 7.5 out from the wall; the own one shows Make Honey, or with an empty bag the banner."""

    def __init__(self, x, slot, speed=27.0, y=0.0, sign=True, taken=True):
        super().__init__(x, y, [(-20, -0.5, -5, 30), (-20, 80, -5, -0.5)], speed)
        self.runner.hive_slot, self.taken, self.reads = slot, taken, 0
        outer = self

        class Detect:
            def __call__(self, name):
                outer.reads += 1
                return outer.at == slot and name == "hive_prompt"

            def own_hive_up(self):
                outer.clock.sleep(0.05)  # a picture takes that long, the keys stay down
                return (outer.at == slot and "sure") if sign else bool(outer.at)
        self.runner.detect = Detect()

    @property
    def at(self):
        """The number of the pad whose prompt shows, or None."""
        n = round((self.x + 5.6) / 9.6)
        shows = 1 <= n <= 6 and abs(self.x - 9.6 * n + 5.6) < 2 and 3 <= self.y <= 7.5
        return n if shows and (self.taken or n == self.runner.hive_slot) else None


class ToPad(unittest.TestCase):
    """The end of a way home: from against the hives to the own pad without going to the ramp first."""

    def end(self, field, off, slot, **kw):
        steps = load_route(f"wf_{field}")["steps"]
        ground = Row(max(0, steps[-1]["to_pad"]["from_ramp"] + off), slot, **kw)
        ground.runner.run(f"wf_{field}", len(steps) - 2)
        self.assertEqual(ground.at, slot, (field, off, slot, kw, ground.x, ground.y))
        self.assertNotIn(("e", "down"), [(k, w) for _, k, w in ground.events])
        self.assertEqual(ground.held, set())
        return ground

    def test_from_every_field_to_every_slot(self):
        for field in ("pine_tree", "blue_flower", "sunflower", "pepper", "strawberry"):
            for slot in range(1, 7):
                for off in (-4, 0, 4):
                    for speed in (25.5, 28.5):
                        ground = self.end(field, off, slot, speed=speed)
                        self.assertNotIn("route home_approach", ground.runner.log)

    def test_short_of_it_it_goes_on(self):
        """2026-12-31: the Haste had run out on the way from Pine Tree, and the count ended a hive before the own one."""
        for slot in (4, 5):  # behind the sixth there is nothing to go on to
            for off in (-8, -12):
                ground = self.end("pine_tree", off, slot)
                self.assertNotIn("route hive_from_ramp", ground.runner.log)

    def test_never_behind_the_last_hive(self):
        for slot in range(1, 7):
            for name in ("wf_pine_tree", "wf_sunflower"):
                args = load_route(name)["steps"][-1]["to_pad"]
                ground = Row(args["from_ramp"], slot)
                for keys, tiles in ground.runner._pad_legs(args):
                    if keys == ("d",):
                        self.assertLessEqual(args["from_ramp"] + tiles, 9.6 * 6 - 5.6 + 5.1)
                    break

    def test_a_prompt_only_slid_past_is_gone_back_to(self):
        """2026-12-31: seen while it still slid, gone a moment later, and the way home was taken for done."""
        ground = Row(9.6 * 5 - 5.6 + 2.6, 5, y=4)  # just past the rim of the own one
        real, looks = type(ground.runner.detect).__call__, []
        ground.runner.detect.__class__.__call__ = lambda me, name: not looks.append(name) and (len(looks) == 1 or real(me, name))
        ground.runner._step_until("x", 0, {}, {"step_tiles": 1, "max_s": 1.5, "both_ways": True}, ("d",), "hive_prompt", "reset")
        self.assertEqual(ground.at, 5)

    def test_the_last_search_begins_at_the_ramp_wherever_it_is(self):
        """2026-12-31: from the far end of the row it counted on to the right and ended wedged behind the last hive."""
        for slot in range(1, 7):
            for x in (0, 20, 52):
                ground = Row(x, slot, y=3.2)
                ground.runner.run("row_to_pad")
                self.assertEqual(ground.at, slot, (slot, x, ground.x))
                self.assertNotIn("route home_approach", ground.runner.log)

    def test_straight_there(self):
        """Pine Tree to slot 2, 9.6 tiles: 13 s before that at 27 (88 tiles), and the search."""
        ground = self.end("pine_tree", 0, 2)
        self.assertLess(ground.clock.now(), 2.6)
        self.assertNotIn("route hive_from_ramp", ground.runner.log)
        self.assertEqual(ground.reads, 0)  # the R key says it is the own one; everybody else's prompt is run past

    def test_it_comes_up_with_the_last_step(self):
        """Sunflower on 2026-12-27: it stood at the prompt and went back to the wall to look for it."""
        ground = Row(13.6 - 1.95 - 8, 2, y=4)
        found = ground.runner._along_to_pad(("d",), 8, lambda: not ground.held and ground.at == 2 and "sure")
        self.assertTrue(found)

    def test_without_the_r_key_every_prompt_is_read(self):
        for slot in (1, 2, 6):
            ground = self.end("pine_tree", 0, slot, sign=False)
            self.assertGreater(ground.reads, 1)
            self.assertNotIn("route hive_from_ramp", ground.runner.log)

    def test_much_further_off_it_goes_by_the_ramp(self):
        self.assertIn("route hive_from_ramp", self.end("blue_flower", 25, 2).runner.log)  # it looks to the right first

    def test_never_seen_it_fails_like_before(self):
        ground = Row(23.2, 2)
        ground.runner.detect.own_hive_up = lambda: False
        ground.runner.detect.__class__.__call__ = lambda self, name: False
        with self.assertRaises(RouteFailed):
            ground.runner.run("wf_pine_tree", len(load_route("wf_pine_tree")["steps"]) - 2)
        self.assertEqual(ground.runner.log.count("route home_approach"), 1)
        self.assertEqual(ground.runner.failed, "row_to_pad")  # after a second try, by home_approach
        self.assertEqual(ground.held, set())


class StopAtWall(unittest.TestCase):
    """walk's stop_at_wall: the watch says when, the route how early at most."""

    def walk(self, stands_at, least=5, tiles=40, wall=True):
        clock = FakeClock()
        c = Controller(RecordingBackend(clock), clock)
        runner = RouteRunner(c, Walker(c, lambda: 27), lambda name: True)
        runner._cache["x"] = {"name": "x", "measured": False, "steps": [
            {"walk": {"tiles": tiles, "keys": ["s"], "stop_at_wall": {"least": least}}}]}
        if wall:
            runner.wall = lambda: lambda: clock.now() * 27 / 4 >= stands_at
        runner.run("x")
        self.assertEqual(c.held, set())
        return clock.now() * 27 / 4

    def test_it_lets_go(self):
        self.assertAlmostEqual(self.walk(10), 10, delta=0.2)

    def test_not_before_the_least(self):
        self.assertAlmostEqual(self.walk(2, least=15), 15, delta=0.2)

    def test_never_more_than_the_tiles(self):
        self.assertAlmostEqual(self.walk(99), 40, delta=0.1)
        self.assertAlmostEqual(self.walk(1, wall=False), 40, delta=0.1)  # no pictures: as ever

    def test_not_asked_at_the_very_end(self):
        self.assertAlmostEqual(self.walk(39.5), 40, delta=0.05)


class ToTheRamp(unittest.TestCase):
    """2026-12-30: a hive that stands out stopped the walk along the row 9 tiles before the ramp."""

    def go(self, x, y, slot, out, hives=range(1, 7), speed=27.0, prompts=True):
        fronts = [(9.6 * n - 5.6 - 3.6, 9.6 * n - 5.6 + 3.6, -5, out - 0.5) for n in hives]
        ground = Ground(x, max(y, out + 0.1), [(-20, -0.5, -5, 30), (-20, 80, -5, -0.5)] + fronts, speed)

        class Detect:  # every pad has a prompt
            def prompt_up(self):
                ground.clock.sleep(0.05)
                n = round((ground.x + 5.6) / 9.6)
                return prompts and 1 <= n <= 6 and abs(ground.x - 9.6 * n + 5.6) < 2 and 3 <= ground.y <= 7.5
        ground.runner.detect = Detect()
        near = []  # how far out it is where it could climb the ramp
        go_on = ground.go_on
        ground.go_on = lambda s: (go_on(s), ground.x < 0.2 and "a" in ground.held and near.append(ground.y))
        ground.runner.hive_slot = slot
        ground.runner.run("natro_ramp")
        self.assertLess(ground.x, 0.3, (x, y, slot, out))
        self.assertLess(ground.y, out + 0.3)
        self.assertLess(max(near), 4.5)

    def test_from_every_pad(self):
        for slot in range(1, 7):
            for off in (-2, 0, 2):
                for y in (3.2, 7):
                    for out in (0, 1.5, 3):
                        for speed in (25.5, 28.5):
                            others = [n for n in range(1, 7) if n != slot]
                            self.go(9.6 * slot - 5.6 + off, y, slot, out, hives=others, speed=speed)
                            self.go(9.6 * slot - 5.6 + off, y, slot, out, hives=(1,), speed=speed)

    def test_without_any_prompt_by_the_count_alone(self):
        for slot in range(1, 7):
            self.go(9.6 * slot - 5.6, 5, slot, 3, prompts=False)

    def test_from_where_a_way_home_comes_out(self):
        from bss.macro import onward
        for tiles, y in ((23.2, 3.2), (31, 3.2), (1, 3.2), (onward.AT_WALL, 0.5), (onward.AT_WALL, 4)):
            for off in (-4, 0, 4):
                for out in (0, 1.5, 3):
                    self.go(max(0.1, tiles + off), y, onward.slot_for(tiles), out, hives=(1,))


class UntilPrompt(unittest.TestCase):
    def walked(self, ups, least=2, tiles=10):
        clock = FakeClock()
        at = lambda: clock.now() * 27 / 4
        detect = types.SimpleNamespace(prompt_up=lambda: any(a <= at() < b for a, b in ups))
        c = Controller(RecordingBackend(clock), clock)
        runner = RouteRunner(c, Walker(c, lambda: 27), detect)
        runner._cache["x"] = {"name": "x", "measured": False, "steps": [
            {"walk": {"tiles": tiles, "keys": ["a"], "until_prompt": {"least": least}}}]}
        runner.run("x")
        return at()

    def test_it_ends_where_the_next_one_comes_up(self):
        self.assertAlmostEqual(self.walked([(0, 1), (6, 9)]), 6, delta=0.2)
        self.assertAlmostEqual(self.walked([(0, 4), (6, 9)]), 6, delta=0.2)  # still the one it began at
        self.assertAlmostEqual(self.walked([(0, 1), (3, 5), (7, 9)], least=4), 7, delta=0.2)  # the one before it
        self.assertAlmostEqual(self.walked([(0, 1)]), 10, delta=0.05)

    def test_what_a_route_may_say(self):
        for bad in (5, {}, {"least": -1}, {"least": 1, "most": 2}, {"least": {"plus": 2}}):
            with self.assertRaises(RouteError):
                validate({"name": "x", "measured": False, "steps": [
                    {"walk": {"tiles": 3, "keys": ["a"], "until_prompt": bad}}]})


class Standing:
    """wall.Wall for a Ground: it knows where the character is."""

    def __init__(self, ground):
        self.ground, self.at, self.since, self.moved = ground, None, 0, False

    def picture(self):
        return self.ground.x, self.ground.y

    def __call__(self):
        now = self.ground.clock.now()
        if self.at is None or math.dist(self.picture(), self.at) > 0.15:
            self.moved = self.at is not None
            self.at, self.since = self.picture(), now
        return self.moved and now - self.since > 0.2

    def same(self, before, after):
        return math.dist(before, after) < 0.3


class RampAndCannon(Ground):
    """As measured on 2026-12-27. The ramp's side at x 0, its foot 4.5 tiles from the hives' wall (y 0). It rises toward the
    wall and on beyond it: a jump gets up its side only 2.5 tiles out from the wall or more (2026-12-30: from 2 it did 2
    times of 6, from 3 all 11), and it is as high as the cannon's platform, which begins at x -2, from y -2.5. short: so
    many jumps fall short all the same. against: it ends up beside the cannon, whose circle is behind it (2026-12-30).
    boxed: it gets up too far from the wall and can't go back along the ramp, nor left but with a jump (2026-12-30)."""

    AGAINST = -4.0

    def __init__(self, short=0, against=False, boxed=False):
        super().__init__(13.6, 5.0, [])
        self.runner.wall, self.told = lambda: Standing(self), []
        self.runner.tell = lambda kind, **what: self.told.append((kind, what))
        self.runner.hive_slot, self.against, self.boxed, self.hopped = 2, against, boxed, -9.0
        self.short, self.jumped, self.jumps = short, -9.0, 0

    def key_down(self, key):
        if key == "space" and self.x > 0:
            self.jumps += 1
            if self.jumps > self.short and self.y >= 2.4:
                self.jumped = self.clock.now()
        elif key == "space":
            self.hopped = self.clock.now()
        if key == "e":
            raise AssertionError("E")
        super().key_down(key)

    def blocked(self, x, y):
        if self.boxed and -2 <= self.x < 0.5:
            return y < 1 or x < -2 and self.clock.now() - self.hopped > 0.5
        if self.x >= 0.5:  # on the ground: the hives behind, the ramp's side to the left but for a jump
            return y < 0 or x < 0.5 and self.clock.now() - self.jumped > 0.5
        if self.against and -12 < x < -3 and y > self.AGAINST:
            return True  # the cannon
        return x < -24 or x < -2 and y < -5.5 or x < -2 <= self.x and y > -2.5  # the tent's front; the grey wall; on the ramp, below the platform's edge

    def go_on(self, s):
        super().go_on(s)
        if self.x < 0.5 and "a" in self.held and self.x > -0.5:
            self.x = -0.5  # up
        if self.x >= 0.5:
            self.y = max(self.y, 0)  # down again, before the hives

    def sees(self, name):
        if "hive" in name:
            return abs(self.x - 13.6) < 2.5 and 3 < self.y < 7.5
        return self.x < -2 and math.hypot(self.x + 7, self.y - (self.AGAINST - 0.5 if self.against else 0)) < 3.5


class Tent(Ground):
    """The Ticket Shop's tent as measured on 2026-12-30: x 0 is the middle of its door, y 0 against the red cannon."""

    def __init__(self, x, y):
        super().__init__(x, y, [(-20, -2.2, -10.5, -10), (2.2, 20, -10.5, -10), (-20, -6, -40, -10), (6, 20, -40, -10),
                                (-20, 20, -40, -37), (-20, 20, 0.5, 5),
                                (-4, -2, -18, -16), (2, 4, -18, -16), (-4, -2, -26, -24), (2, 4, -26, -24)])  # for sale
        outer = self

        class Detect:
            def __call__(self, name):
                return outer.sees(name)

            def prompt_up(self):
                outer.clock.sleep(0.05)
                return outer.sees("cannon_prompt") or outer.y < -12 and not (outer.y > -14 and abs(outer.x) > 4)
        self.runner.detect = Detect()

    def sees(self, name):
        return -6 <= self.y <= -3 and abs(self.x) < 4 if name == "cannon_prompt" else name == "in_tent" and self.y < -12


class OutOfTheTent(unittest.TestCase):
    """2026-12-30: a miss at the cannon ended in there, and every way home only went deeper into it."""

    def test_from_anywhere_in_it_to_the_cannon(self):
        for x in (-5, -3, 0, 1.5, 4, 5.4):
            for y in (-35, -21, -13):
                with self.subTest(x=x, y=y):
                    tent = Tent(x, y)
                    tent.runner._do_out_of_tent("leave_cannon", 0, {}, {})
                    self.assertTrue(tent.sees("cannon_prompt"), (tent.x, tent.y))
                    self.assertEqual(tent.held, set())
                    self.assertLess(tent.clock.now(), 32)

    def test_from_its_doorway(self):
        """Not recognised from there: the first steps of the way home led into it, and the rest went on in there."""
        tent = Tent(0, -11.5)
        with self.assertRaises(RouteFailed):  # there are no hives in this world
            tent.runner.run("leave_cannon")
        log = tent.runner.log
        self.assertEqual(log.count("in the Ticket Shop's tent; out through its door"), 1)
        self.assertEqual(log.count("route leave_platform"), 2)

    def test_out_of_the_gap_beside_it(self):
        """Its end is half closed by a post: straight ahead it was caught on that for 30 tiles (2026-12-30)."""
        gap = Tent(8.4, -34)
        gap.walls = [(-20, 6.5, -40, -10), (9, 20, -40, -8), (8, 20, -10, -8), (-20, 20, 0.5, 5)]
        gap.sees = lambda name: name == "cannon_prompt" and -6 <= gap.y <= -1 and abs(gap.x) < 7
        gap.runner.detect.__class__.prompt_up = lambda _self: (gap.clock.sleep(0.05), gap.sees("cannon_prompt"))[1]
        with self.assertRaises(RouteFailed):  # there are no hives in this world
            gap.runner.run("leave_alcove")
        self.assertIn("out of the gap beside the Ticket Shop's tent", gap.runner.log)
        self.assertEqual(gap.runner.log[1], "out of the gap beside the Ticket Shop's tent", gap.runner.log[:4])

    def test_not_in_the_gap_the_same_way_back(self):
        field = Tent(40, 40)
        field.walls = []
        self.assertIsNone(field.runner._do_out_of_gap("leave_alcove", 2, {}, {"then": "leave_cannon"}))
        self.assertLess(math.dist((field.x, field.y), (40, 40)), 0.5)

    def test_nothing_is_done_outside(self):
        tent = Tent(0, -5)
        tent.runner._do_out_of_tent("leave_cannon", 0, {}, {})
        self.assertEqual(tent.events, [])

    def test_a_miss_doesnt_run_into_it(self):
        """Back and left, with Haste too: the way is counted in tiles."""
        for speed in (27, 40):
            tent = Tent(9, -4)  # beside the circle, so its prompt never comes
            tent.runner.walker.speed_fn, tent.speed = (lambda s=speed: s), speed
            tent.sees, furthest, go_on = lambda name: False, [], tent.go_on
            tent.go_on = lambda s: (go_on(s), furthest.append(tent.y))
            with self.assertRaises(RouteFailed):
                tent.runner.run("cannon_back")
            self.assertGreater(min(furthest), -9)


class ToTheCannon(unittest.TestCase):
    def go(self, **world):
        ground = RampAndCannon(**world)
        ground.runner.run("natro_ramp")
        ground.runner.run("natro_cannon")
        self.assertTrue(ground.sees("cannon_prompt"))
        return ground.runner.log.count("route leave_cannon"), ground

    def test_the_first_try_is_enough_as_a_rule(self):
        again, ground = self.go()
        self.assertEqual((again, ground.told), (0, []))

    def test_natros_jump_at_the_wall_falls_back(self):
        """2026-12-27: 20 trips in an hour and a half ended beside the ramp."""
        ground = RampAndCannon()
        ground.runner.run("natro_ramp")
        with self.assertRaises(RouteFailed):
            ground.runner.run("cannon_try", 1)  # without the steps out from the wall
        self.assertEqual(ground.jumps, 2)  # cannon_jump tries one more

    def test_a_jump_that_fell_short(self):
        again, ground = self.go(short=1)
        self.assertEqual((again, ground.jumps), (1, 3))
        self.assertLess(ground.clock.now(), 40)

    def test_on_the_ramp_against_the_platforms_edge(self):
        """2026-12-30: 17 trips failed so, one after the other."""
        again, ground = self.go(boxed=True)
        self.assertEqual((again, ground.jumps, ground.runner.log.count("route cannon_jump")), (0, 1, 1))
        self.assertLess(ground.clock.now(), 17)

    def test_beside_the_cannon_with_its_circle_behind(self):
        """2026-12-30: it stood pushed against the cannon for 3 s, and then went to look for it along the hives."""
        again, ground = self.go(against=True)
        self.assertEqual((again, ground.jumps, ground.runner.log.count("route cannon_back")), (0, 1, 1))
        self.assertLess(ground.clock.now(), 18)

    def test_it_gives_up(self):
        with self.assertRaises(RouteFailed) as failed:
            self.go(short=99)
        self.assertEqual((failed.exception.on_fail, failed.exception.route), ("reset", "cannon_back"))

    def test_it_never_runs_off_past_it(self):
        """2026-12-30, seen by the player: with its prompt missed it ran on by time, 14 tiles and with Haste over 20."""
        for speed in (27, 40):
            ground = RampAndCannon()
            ground.speed, ground.runner.walker.speed_fn = speed, lambda s=speed: s
            ground.runner.run("natro_ramp")
            sees, left, go_on = ground.sees, [], ground.go_on
            ground.sees = lambda name: "hive" in name and sees(name)
            ground.go_on = lambda s: (go_on(s), left.append(ground.x))
            with self.assertRaises(RouteFailed):
                ground.runner.run("cannon_try")
            self.assertGreater(min(left), -18.5)  # its circle is at -7, the Beesmas tree's at -15; from there right again

    def test_from_anywhere_on_its_platform(self):
        for x in (-3, -7, -11, -13, -14):
            for y in (-5, -3, 0, 4, 5):
                if (x, y) == (-7, 5):
                    continue  # the cannon itself stands there
                with self.subTest(x=x, y=y):
                    ground = RampAndCannon()
                    ground.x, ground.y = x, y
                    ground.runner.run("cannon_back")
                    self.assertTrue(ground.sees("cannon_prompt"))

    def test_fallen_back_to_the_ground_it_looks_no_further(self):
        """It walked along the hives then, and the way home began anywhere."""
        ground = RampAndCannon(short=99)
        ground.runner.run("natro_ramp")
        began = ground.clock.now()
        with self.assertRaises(RouteFailed):
            ground.runner.run("cannon_try")
        self.assertLess(ground.x, 1)
        self.assertLess(ground.clock.now() - began, 11)

    def test_the_quick_way(self):
        """The user's wish of 2026-12-30: from the own hive to the cannon in under 10 seconds."""
        for slot, most in ((1, 6), (2, 7), (3, 8.5)):
            for y in (3, 4.4, 6):  # where on the pad it stands
                with self.subTest(slot=slot, y=y):
                    ground = RampAndCannon()
                    ground.runner.hive_slot, ground.x, ground.y = slot, 9.6 * slot - 5.6, y
                    ground.runner.run("hive_to_cannon")
                    self.assertTrue(ground.sees("cannon_prompt"))
                    self.assertEqual((ground.jumps, ground.told), (1, []))
                    self.assertLess(ground.clock.now(), most)

    def test_the_quick_way_missed_it_goes_the_careful_one(self):
        ground = RampAndCannon(short=2)  # cannon_jump tries once more before it gives up
        ground.runner.run("hive_to_cannon")
        self.assertTrue(ground.sees("cannon_prompt"))
        self.assertEqual([ground.runner.log.count(f"route {n}") for n in ("cannon_quick", "natro_ramp", "cannon_try")], [1, 1, 1])

    def test_the_two_steps_are_one_from_the_own_pad(self):
        both = [{"route": "natro_ramp"}, {"route": "natro_cannon"}]
        names = [dict(route({"wait": {"ms": 1}}), name=n) for n in ("natro_ramp", "natro_cannon", "hive_to_cannon")]
        for on_row, part, ran in ((None, (), ["hive_to_cannon"]), (3, (), ["natro_ramp", "natro_cannon"]), (None, (0, 1), ["natro_ramp"])):
            rig = Rig([route(*both, {"wait": {"ms": 1}})] + names)
            rig.runner.on_row = on_row
            rig.run("t", *part)
            self.assertEqual(rig.runner.log, ["route t"] + [f"route {n}" for n in ran])

    def test_from_the_wreath_it_knows_the_way(self):
        """2026-12-30: its prompt stopped every way of the search, which ended beside it."""
        for x in (-17, -15, -13):
            for y in (-2, 0, 2):
                with self.subTest(x=x, y=y):
                    ground = RampAndCannon()
                    ground.x, ground.y = x, y

                    def wreath(_name=None):
                        return math.hypot(ground.x + 15, ground.y) < 3.5
                    ground.runner.detect = Prompts(ground, lambda name: ground.sees(name) or wreath())
                    ground.runner.read = lambda: "Admire the Honey | Wreath" if wreath() else ""
                    ground.runner.run("cannon_back")
                    self.assertTrue(ground.sees("cannon_prompt"))
                    self.assertLess(ground.clock.now(), 5)

    def test_lost_on_the_way_back_it_takes_the_other_one(self):
        """2026-12-30: from the gap beside the tent leave_cannon ended nowhere, and the whole trip with it."""
        seen = []

        def run(name):
            seen.append(name)
            if name in ("up", "back") and seen.count("up") < 3:
                raise RouteFailed(name, 0, {}, "reset", "not there")
        rig = Rig([route({"tries": {"route": "up", "back": ["back", "ramp"], "lost_route": "lane", "times": 4}})])
        step = rig.runner.route("t")["steps"][0]
        rig.runner._run = run
        rig.runner._do_tries("t", 0, step, step["tries"])
        self.assertEqual(seen, ["up", "back", "lane", "ramp"] * 2 + ["up"])

    def test_somebody_on_its_circle(self):
        """There "Send Trade Request" is up instead. Once that player has gone it finds it."""
        ground = RampAndCannon()
        real = ground.sees
        ground.sees = lambda name: real(name) and ("hive" in name or ground.clock.now() > 30)
        ground.runner.detect = Prompts(ground, real)
        ground.runner.run("natro_ramp")
        ground.runner.run("natro_cannon")
        self.assertTrue(ground.sees("cannon_prompt"))
        self.assertEqual(ground.told[-1][0], "way")
        self.assertGreater(ground.told[-1][1]["tries"], 1)


class Prompts:
    """A detector that also sees that some prompt is up, whatever it says."""

    def __init__(self, ground, anything):
        self.ground, self.anything = ground, anything

    def __call__(self, name):
        return self.ground.sees(name)

    def prompt_up(self):
        self.ground.clock.sleep(0.02)
        return self.anything("cannon_prompt") or self.anything("hive_prompt")


class Shot(unittest.TestCase):
    """E on the cannon, until its prompt is gone."""

    def shoot(self, lost, gone_after=0.15, steps=None):
        """lost: so many E get lost. Returns the backend's events after the first E, and the rig."""
        det = Detector(cannon_prompt=[True])
        rig = Rig([route(*(steps or ({"interact": {"detector": "cannon_prompt", "wait_ms": 0}},
                                     {"keys": {"ops": [["down", "w"], ["ms", 760], ["tap", "space", 2]]}})))], detect=det)

        def presses():
            return [t for t, k, e in rig.backend.events if (k, e) == ("e", "up")]
        det.prompt_up = lambda: len(presses()) <= lost or rig.clock.now() - presses()[lost] < gone_after
        return rig, presses

    def test_the_flight_keeps_its_time(self):
        rig, presses = self.shoot(0)
        rig.run()
        at = next(t for t, k, e in rig.backend.events if k == "space")
        self.assertEqual(len(presses()), 1)
        self.assertAlmostEqual(at - presses()[0], 0.76, delta=0.03)

    def test_a_lost_e_is_pressed_again(self):
        rig, presses = self.shoot(1)
        rig.run()
        at = next(t for t, k, e in rig.backend.events if k == "space")
        self.assertEqual(len(presses()), 2)
        self.assertAlmostEqual(at - presses()[1], 0.76, delta=0.03)

    def test_it_doesnt_walk_off_when_it_never_fires(self):
        rig, presses = self.shoot(9)
        with self.assertRaises(RouteFailed):
            rig.run()
        self.assertEqual(len(presses()), 3)
        self.assertNotIn("w", [k for _t, k, _e in rig.backend.events])


class Fly(unittest.TestCase):
    def test_flight_replays_the_measured_timings(self):
        rig = Rig([route({"fly": {"actions": [["space", 0.5, 0], ["w+a", 0.6, 2]], "land_ms": 1000}})])
        rig.run()
        ev = [(round(t, 2), k, e) for t, k, e in rig.backend.events]
        self.assertEqual([(k, e) for _t, k, e in ev][:2], [("e", "down"), ("e", "up")])
        fired = ev[1][0]
        times = {(k, e): t - fired for t, k, e in ev[2:]}
        self.assertAlmostEqual(times[("space", "down")], 0.5, places=2)
        self.assertAlmostEqual(times[("w", "down")], 0.6, places=2)
        self.assertAlmostEqual(times[("a", "up")], 2.6, places=2)
        self.assertEqual(rig.c.held, set())

    def test_no_e_without_the_cannon_prompt(self):
        from bss.macro.routes import RouteFailed
        rig = Rig([route({"fly": {"actions": [["space", 0.5, 0]]}})], detect=Detector(cannon_prompt=[False]))
        with self.assertRaises(RouteFailed):
            rig.run()
        self.assertNotIn("e", rig.downs())

    def test_bad_action(self):
        with self.assertRaises(RouteError):
            validate(route({"fly": {"actions": [["jump", 0.5, 0]]}}))
