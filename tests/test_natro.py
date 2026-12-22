import json
import sys
import threading
import types
import unittest
from pathlib import Path

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro.movement import Walker
from bss.macro.routes import ROUTES_DIR, RouteError, RouteFailed, RouteRunner, all_route_names, validate

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import natro_convert as nc  # noqa: E402

FIELDS = list(nc.FIELDS.values())


class Convert(unittest.TestCase):
    def run_text(self, text, heading=nc.START_HEADING):
        conv = nc.Converter(heading)
        for st in nc.flatten(nc.parse(nc.tokens(text))[0]):
            conv.statement(st)
        conv.flush()
        return conv.steps, conv.heading

    def test_natro_faces_the_hives_and_ours_faces_away(self):
        steps, _ = self.run_text('nm_Walk(9, FwdKey)\nnm_Walk(2, BackKey)\nnm_Walk(3, RightKey)\nnm_Walk(4, LeftKey)')
        self.assertEqual([s["walk"]["keys"] for s in steps], [["s"], ["w"], ["a"], ["d"]])

    def test_camera_turns_change_the_keys_not_our_camera(self):
        steps, heading = self.run_text('send "{" RotRight " 2}"\nnm_Walk(29, RightKey)\nnm_Walk(1, BackKey, LeftKey)')
        self.assertEqual(heading, 270)
        self.assertEqual(steps, [{"walk": {"tiles": 29.0, "keys": ["w"]}}, {"walk": {"tiles": 1.0, "keys": ["s", "d"]}}])

    def test_cannon_branch_skipped_and_hive_slot_default_taken(self):
        text = ('if (MoveMethod = "Cannon") {\n nm_gotoramp()\n nm_gotocannon()\n} else {\n nm_gotoramp()\n'
                ' nm_Walk(5, LeftKey)\n}\nswitch HiveSlot\n {\n case 3:\n nm_Walk(2.7, BackKey)\n default:\n'
                ' nm_Walk(1.5, BackKey)\n nm_Walk(35, RightKey)\n }')
        steps, _ = self.run_text(text)
        self.assertEqual(steps[0], {"route": "natro_ramp"})
        self.assertEqual([s["walk"]["tiles"] for s in steps[1:]], [5.0, 1.5, 35.0])

    def test_cannon_way_uses_natro_cannon_and_a_checked_e(self):
        text = ('if (MoveMethod = "Cannon") {\n nm_gotoramp()\n nm_gotocannon()\n send "{" RotRight " 3}"\n'
                ' send "{e down}{" FwdKey " down}"\n HyperSleep(100)\n send "{e up}"\n HyperSleep(967)\n'
                ' send "{space 2}{" FwdKey " up}"\n send "{" RotLeft " 3}"\n} else {\n nm_gotoramp()\n'
                ' nm_Walk(5, LeftKey)\n}')
        conv = nc.Converter(nc.START_HEADING, cannon=True)
        for st in nc.flatten(nc.parse(nc.tokens(text))[0], cannon=True):
            conv.statement(st)
        conv.flush()
        self.assertEqual(conv.steps[:3], [{"route": "natro_ramp"}, {"route": "natro_cannon"},
                                          {"interact": {"detector": "cannon_prompt", "wait_ms": 0}}])
        self.assertEqual(conv.steps[3]["keys"]["ops"][0], ["down", "w+a"])  # Fwd after 3 right turns
        self.assertEqual(conv.heading, nc.START_HEADING)

    def test_flights_keep_natros_times(self):
        """From E going down: Natro's Rose holds the key with E, two spaces at 680 ms, glides 3050 ms."""
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock, threading.Event())
        runner = RouteRunner(c, Walker(c, lambda: 27), lambda name: True, hive_slot=3)
        for name, first, last in (("rose", 680, 3730), ("bamboo", 1350, 3550)):
            steps, _ = nc.convert(nc.SRC / f"gtf-{name}.ahk", cannon=True)
            runner._cache["flight"] = validate({"name": "flight", "measured": False, "steps": steps[2:]})
            start = clock.now()
            log = []
            real = c.down
            c.down = lambda *keys: (log.append((round((clock.now() - start) * 1000), keys)), real(*keys))
            try:
                runner.run("flight")
            finally:
                c.down = real
            spaces = [t for t, k in log if "space" in k]
            self.assertAlmostEqual(spaces[0], first, delta=5)
            self.assertAlmostEqual(spaces[-1], last, delta=5)
            self.assertLess(spaces[1] - spaces[0], 60)
            self.assertEqual(c.held, set())

    def test_shipped_cannon_conversions_are_current(self):
        for natro, f in nc.FIELDS.items():
            steps, _ = nc.convert(nc.SRC / f"gtf-{natro}.ahk", cannon=True)
            path = ROUTES_DIR / "natro" / f"gtf_{f}_cannon.json"
            self.assertEqual(path.exists(), steps is not None, f)
            if steps is not None:
                shipped = json.loads(path.read_text(encoding="utf-8"))
                validate(shipped)
                self.assertEqual(shipped["steps"], steps, f"gtf_{f}_cannon: rerun tools/natro_convert.py")

    def test_raw_sequence_becomes_one_keys_step(self):
        steps, _ = self.run_text('Send "{space down}{" RightKey " down}"\nSleep 100\nSend "{space up}"\nWalk(2)\n'
                                 'send "{" RightKey " up}"')
        self.assertEqual(steps, [{"keys": {"ops": [["down", "space"], ["down", "a"], ["ms", 100], ["up", "space"],
                                                   ["tiles", 2.0], ["up", "a"]]}}])

    def test_turning_with_a_key_held_switches_the_key(self):
        steps, _ = self.run_text('send "{" FwdKey " down}"\nWalk(3)\nsend "{" RotLeft " 2}"\nWalk(1)\nsend "{" FwdKey " up}"')
        self.assertEqual(steps[0]["keys"]["ops"], [["down", "s"], ["tiles", 3.0], ["up", "s"], ["down", "d"],
                                                   ["tiles", 1.0], ["up", "d"]])

    def test_e_only_through_a_checked_prompt(self):
        steps, _ = self.run_text('send("{" SC_E " down}")\nSleep(50)\nsend("{" SC_E " up}")')
        self.assertEqual(steps[0], {"interact": {"detector": "portal_prompt", "wait_ms": 0}})

    def test_shipped_conversions_are_current_and_valid(self):
        for f in FIELDS:
            natro = next(k for k, v in nc.FIELDS.items() if v == f)
            gtf, heading = nc.convert(nc.SRC / f"gtf-{natro}.ahk")
            wf, _ = nc.convert(nc.SRC / f"wf-{natro}.ahk", heading)
            for name, steps in ((f"gtf_{f}", gtf), (f"wf_{f}", wf + [{"route": "hive_from_ramp"}])):
                shipped = json.loads((ROUTES_DIR / "natro" / f"{name}.json").read_text(encoding="utf-8"))
                validate(shipped)
                self.assertEqual(shipped["steps"], steps, f"{name}: rerun tools/natro_convert.py")

    def test_every_field_has_both_ways(self):
        names = all_route_names()
        for f in FIELDS:
            self.assertIn(f"gtf_{f}", names)
            self.assertIn(f"wf_{f}", names)
        runner = RouteRunner(None, None, lambda n: None, hive_slot=6)
        for f in FIELDS:
            runner.check(f"gtf_{f}")
            runner.check(f"wf_{f}")


class Steps(unittest.TestCase):
    def runner(self, detect=lambda n: None):
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock, threading.Event())
        return RouteRunner(c, Walker(c, lambda: 27.0), detect, hive_slot=1), backend, clock

    def run_steps(self, runner, steps):
        route = {"name": "t", "measured": True, "steps": steps}
        runner._cache["t"] = validate(route)
        runner.run("t")

    def test_keys_step_holds_for_the_distance(self):
        r, backend, clock = self.runner()
        self.run_steps(r, [{"keys": {"ops": [["down", "w+a"], ["tiles", 6.75], ["up", "w+a"]]}}])
        self.assertAlmostEqual(clock.now(), 1.0, delta=0.05)  # 6.75 tiles at 27 studs/s

    def test_keys_step_lets_go_of_everything(self):
        r, backend, _ = self.runner()
        self.run_steps(r, [{"keys": {"ops": [["down", "w"], ["ms", 10]]}}])
        held = set()
        for _, key, what in backend.events:
            (held.add if what == "down" else held.discard)(key)
        self.assertEqual(held, set())

    def test_bad_ops_rejected(self):
        for ops in ([], [["hold", "w"]], [["down", "q"]], [["tiles", -1]], [["tap", "space", 0]]):
            with self.assertRaises(RouteError):
                validate({"name": "t", "measured": True, "steps": [{"keys": {"ops": ops}}]})

    def test_interact_never_presses_e_unconfirmed(self):
        for answer in (False, None):
            r, backend, _ = self.runner(lambda n, a=answer: a)
            with self.assertRaises(RouteFailed):
                self.run_steps(r, [{"interact": {"detector": "portal_prompt"}}])
            self.assertNotIn(("e", "down"), [(k, w) for _, k, w in backend.events])

    def test_interact_presses_e_when_confirmed(self):
        r, backend, _ = self.runner(lambda n: True)
        self.run_steps(r, [{"interact": {"detector": "portal_prompt", "wait_ms": 0}}])
        self.assertIn(("e", "down"), [(k, w) for _, k, w in backend.events])


if __name__ == "__main__":
    unittest.main()
