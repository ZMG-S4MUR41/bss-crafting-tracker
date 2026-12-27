import json
import sys
import threading
import types
import unittest
from pathlib import Path

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro.movement import Walker
from bss.macro.routes import ROUTES_DIR, RouteError, RouteFailed, RouteRunner, all_route_names, load_route, validate
from bss.macro.sim import SimBackend

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import natro_convert as nc  # noqa: E402

FIELDS = list(nc.FIELDS.values())
CANNON = ("gtq_brown", "gtq_bucko", "gtq_honey", "gtq_polar", "gtc_blueberry", "gtc_glue", "gtc_clock", "gtc_stockings",
          "gtc_feast", "gtc_snow_machine", "gtc_samovar", "gtc_lid_art",
          "gtc_normal_mm", "gtc_mega_mm", "gtc_night_mm", "gtc_winter_mm",
          "gtb_blue", "gtb_red", "gtb_mountain")  # the other trips Natro has a way for "Cannon" for
OTHERS = sorted([name for name, _lands in nc.OTHERS.values() if name != "gtc_gummy_beacon"]
                + ["gtc_strawberry_short", "gtc_gummy_beacon_cannon"]  # there is no way on foot to the beacon
                + [f"{name}_cannon" for name in CANNON])
BY_HAND = ["ant_stand", "ant_to_challenge", "glue_inside"]
AFTER = sorted(nc.AFTER)  # the walks over what the machines of Beesmas drop, and home from the wreath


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
        self.assertEqual(steps[2], {"interact": {"detector": "portal_prompt", "wait_ms": 0}})

    def test_the_portal_is_looked_for_beside_the_shop(self):
        """The Blue HQ's shop prompt begins right in front of the portal's (2026-12-24: 5 tiles too far, way home lost)."""
        steps, _ = self.run_text('send("{" SC_E " down}")\nSleep(50)\nsend("{" SC_E " up}")')
        for ahead, there in ((0, True), (5, True), (-4, True), (9, True), (5, False)):
            clock, at = FakeClock(), [ahead]
            c = Controller(RecordingBackend(clock), clock)
            r = RouteRunner(c, Walker(c, lambda: 29), lambda name: there and abs(at[0]) < 1.5)
            r.walker.walk = lambda tiles, *keys: at.__setitem__(  # the counter 9 tiles in front of it, a wall 8 behind
                0, min(9, max(-8, at[0] + tiles * {"w": 1, "s": -1}.get(keys[0], 0))))
            r._cache["x"] = {"name": "x", "measured": False, "steps": steps}
            if there:
                r.run("x")
            else:
                self.assertRaises(RouteFailed, r.run, "x")
            self.assertEqual(("e", "down") in [(k, w) for _, k, w in c.backend.events], there, ahead)

    def test_shipped_conversions_are_current_and_valid(self):
        for f in FIELDS:
            natro = next(k for k, v in nc.FIELDS.items() if v == f)
            gtf, heading = nc.convert(nc.SRC / f"gtf-{natro}.ahk", tight=True)
            wf, _ = nc.convert(nc.SRC / f"wf-{natro}.ahk", heading, tight=True)
            for name, steps in ((f"gtf_{f}", gtf), (f"wf_{f}", nc.home_end(natro, wf))):
                shipped = json.loads((ROUTES_DIR / "natro" / f"{name}.json").read_text(encoding="utf-8"))
                validate(shipped)
                self.assertEqual(shipped["steps"], steps, f"{name}: rerun tools/natro_convert.py")

    def test_the_ends_of_the_ways_home(self):
        """All look for the own pad along the row, but Coconut's; what is before it is Natro's."""
        for natro, f in nc.FIELDS.items():
            _, heading = nc.convert(nc.SRC / f"gtf-{natro}.ahk", tight=True)
            theirs, _ = nc.convert(nc.SRC / f"wf-{natro}.ahk", heading, tight=True)
            ours = nc.home_end(natro, theirs)
            if natro == "coconut":
                self.assertEqual(ours, theirs + [{"route": "hive_from_ramp"}])
                continue
            self.assertEqual(ours[-2], {"walk": {"tiles": 3.2, "keys": ["w"]}}, f)  # from 4.5 the ramp can be climbed
            self.assertEqual(ours[-3]["walk"]["keys"] if "walk" in ours[-3] else ours[-3]["keys"]["ops"][-1][1],
                             ["s"] if "walk" in ours[-3] else "s", f)  # against the hives
            self.assertEqual(ours[-1]["to_pad"]["fallback_route"], "hive_from_ramp")
            left = [s["walk"].get("stop_at_wall") for s in ours[:-3] if "walk" in s]
            plain = [{"walk": {k: v for k, v in s["walk"].items() if k != "stop_at_wall"}} if "walk" in s else s
                     for s in ours[:-3]]
            self.assertEqual(plain, theirs[:len(plain)], f)
            for s, wall in zip([s for s in ours if "walk" in s], left):
                self.assertTrue(wall is None or 0 < wall["least"] < s["walk"]["tiles"], f)

    def test_strawberrys_own_way_home(self):
        """Natro's, but for the way back along the platform beside the field: a walk that comes out shorter or longer
        than it should must still end past the platform (14.5 tiles) and before the big strawberry behind it (22)."""
        natro = json.loads((ROUTES_DIR / "natro" / "wf_strawberry.json").read_text(encoding="utf-8"))["steps"]
        own = load_route("wf_strawberry")["steps"]
        self.assertEqual([k for k, (a, b) in enumerate(zip(own, natro, strict=True)) if a != b], [3])
        self.assertEqual(own[3]["walk"]["keys"], ["s"])
        for off in (0.85, 1.2):
            self.assertTrue(14.5 < off * own[3]["walk"]["tiles"] < 22, off)

    def test_every_field_has_both_ways(self):
        names = all_route_names()
        for f in FIELDS:
            self.assertIn(f"gtf_{f}", names)
            self.assertIn(f"wf_{f}", names)
        runner = RouteRunner(None, None, lambda n: None, hive_slot=6)
        for f in FIELDS:
            runner.check(f"gtf_{f}")
            runner.check(f"wf_{f}")


class OtherSyntax(unittest.TestCase):
    """What the paths to quest givers, dispensers and boosters use that the field paths don't."""

    def run_text(self, text, cannon=False, short=False, tight=True):
        conv = nc.Converter(nc.START_HEADING, cannon, tight)
        for st in nc.flatten(nc.parse(nc.tokens(text))[0], cannon, short):
            conv.statement(st)
        conv.flush()
        return nc.fix_launch(conv.steps)

    def test_several_statements_on_a_line(self):
        self.assertEqual(nc.tokens('send("{" SC_Space " up}"),HyperSleep(100), nm_Walk(2, FwdKey, LeftKey) ; x\n'
                                   'send "{" FwdKey " down}{space down}"'),
                         ['send("{" SC_Space " up}")', "HyperSleep(100)", "nm_Walk(2, FwdKey, LeftKey)",
                          'send "{" FwdKey " down}{space down}"'])

    def test_else_of_walk_is_the_cannon_way(self):
        text = 'if (MoveMethod = "walk"){\nnm_Walk(1, FwdKey)\n}else{\nnm_Walk(2, FwdKey)\n}\nnm_Walk(3, FwdKey)'
        self.assertTrue(nc.has_cannon(nc.parse(nc.tokens(text))[0]))
        for cannon, tiles in ((False, [1, 3]), (True, [2, 3])):
            self.assertEqual([s["walk"]["tiles"] for s in self.run_text(text, cannon)], tiles)

    def test_many_bees_take_the_short_way(self):
        text = "if (HiveBees > 25) {\n nm_Walk(1, FwdKey)\n}\nelse {\n nm_Walk(2, FwdKey)\n}"
        self.assertEqual(self.run_text(text), [{"walk": {"tiles": 2.0, "keys": ["s"]}}])
        self.assertEqual(self.run_text(text, short=True), [{"walk": {"tiles": 1.0, "keys": ["s"]}}])

    def test_name_inside_the_quotes_presses_nothing(self):
        steps = self.run_text('send "{FwdKey down}{space down}"\nHyperSleep(300)\nsend "{space up}"')
        self.assertEqual(steps, [{"keys": {"ops": [["down", "space"], ["ms", 300], ["up", "space"]]}}])

    def test_walk_while_a_key_is_held(self):
        steps = self.run_text('send "{" FwdKey " down}{space down}"\nHyperSleep(300)\nsend "{space up}"\n'
                              'nm_Walk(5, RightKey)\nsend "{" FwdKey " up}"')
        self.assertEqual(steps, [{"keys": {"ops": [["down", "s"], ["down", "space"], ["ms", 300], ["up", "space"],
                                                   ["down", "a"], ["tiles", 5.0], ["up", "a"], ["up", "s"]]}}])

    def test_the_jumps_to_the_moon(self):
        """Natro's Jump() is one sequence, so nothing is looked at in the air, and lasts as long as one does."""
        conv = nc.Converter(nc.START_HEADING)
        conv.statement("Jump([3, FwdKey], [2, RightKey])")
        ops, = [s["keys"]["ops"] for s in conv.steps]
        self.assertEqual([o[0] for o in ops], ["down", "ms", "up", "down", "tiles", "up", "down", "tiles", "up", "ms"])
        self.assertEqual((ops[0][1], [o[1] for o in ops if o[0] == "tiles"]), ("space", [3.0, 2.0]))
        self.assertEqual(ops[-1][1], round((nc.AIR_S - 0.1 - 5 * 4 / nc.AIR_SPEED) * 1000))
        self.assertRaises(nc.ConvertError, conv.jump, [])
        jumps = [s for s in load_route("gtc_night_mm")["steps"] if ["down", "space"] in s.get("keys", {}).get("ops", ())]
        self.assertEqual(len(jumps), 11)

    def test_walk_out_of_a_jump_stays_in_the_sequence(self):
        text = 'send "{space down}"\nHyperSleep(300)\nsend "{space up}"\nnm_Walk(6, FwdKey)\nnm_Walk(2, LeftKey)'
        self.assertEqual([next(iter(s)) for s in self.run_text(text)], ["keys", "walk"])
        self.assertEqual([next(iter(s)) for s in self.run_text(text, tight=False)], ["keys", "walk", "walk"])

    def test_key_let_go_with_a_tap_goes_first(self):
        text = 'send "{" FwdKey " down}"\nHyperSleep(9)\nsend "{space 2}{" FwdKey " up}"'
        self.assertEqual(self.run_text(text)[0]["keys"]["ops"][-2:], [["up", "s"], ["tap", "space", 2]])

    def test_camera_turned_before_firing(self):
        steps = self.run_text('nm_gotoramp()\nnm_gotocannon()\nsend "{" RotLeft " 4}"\nsleep 100\nsend "{e down}"\n'
                              'HyperSleep(100)\nsend "{e up}{" FwdKey " down}"\nHyperSleep(800)\n'
                              'send "{" FwdKey " up}{space 2}"', cannon=True)
        self.assertEqual(steps[2:], [{"wait": 100}, {"interact": {"detector": "cannon_prompt", "wait_ms": 0}},
                                     {"keys": {"ops": [["down", "w"], ["ms", 800], ["up", "w"], ["tap", "space", 2]]}}])

    def test_space_left_down_is_an_error(self):
        with self.assertRaises(nc.ConvertError):
            self.run_text('send "{space down}"\nHyperSleep(300)')


class Others(unittest.TestCase):
    """The shipped routes to quest givers, dispensers and boosters, and the three written by hand."""

    def rig(self, slot=3, speed=27.0, sim=False, detect=lambda name: True):
        clock = FakeClock()
        backend = SimBackend(clock, lambda: speed) if sim else RecordingBackend(clock)
        c = Controller(backend, clock, threading.Event())
        return RouteRunner(c, Walker(c, lambda: speed), detect, hive_slot=slot), backend, c

    def test_shipped_conversions_are_current(self):
        made = {}
        for natro in nc.OTHERS:
            made.update({r["name"]: r for r, _heading in nc.convert_other(natro)})
        self.assertEqual(sorted(made), OTHERS)
        for name, r in made.items():
            shipped = json.loads((ROUTES_DIR / "natro" / f"{name}.json").read_text(encoding="utf-8"))
            self.assertEqual(shipped, r, f"{name}: rerun tools/natro_convert.py")
        for name in AFTER:
            shipped = json.loads((ROUTES_DIR / "natro" / f"{name}.json").read_text(encoding="utf-8"))
            self.assertEqual(shipped, nc.convert_after(name), f"{name}: rerun tools/natro_convert.py")

    def test_by_hand_ones_go_natros_way(self):
        """nm_Ant and nm_GlueDis, from the camera heading the path before them ends with."""
        texts = {"ant_to_challenge": ("gtc-antpass", "nm_Walk(12, FwdKey, RightKey)\nnm_Walk(4, FwdKey)\nSleep 500"),
                 "ant_stand": ("gtc-antpass", "nm_Walk(9, BackKey)\nnm_Walk(3, RightKey, FwdKey)\nnm_Walk(1, FwdKey)"),
                 "glue_inside": ("gtc-gluedis", "nm_Walk(6, FwdKey)\nSleep 500")}
        self.assertEqual(sorted(texts), BY_HAND)
        for name, (before, text) in texts.items():
            for r, heading in nc.convert_other(before):  # walking and by cannon
                conv = nc.Converter(heading)
                for st in nc.tokens(text):
                    conv.statement(st)
                self.assertEqual(load_route(name)["steps"], conv.steps, f"{name} after {r['name']}")

    def test_every_route_runs_and_lets_go_of_every_key(self):
        for name in OTHERS + BY_HAND + AFTER:
            for step in load_route(name)["steps"]:  # the runner lets go at the end of a sequence whatever happens
                held = set()
                for op in step.get("keys", {}).get("ops", ()):
                    if op[0] == "down":
                        self.assertNotIn(op[1], held, name)
                        held.add(op[1])
                    elif op[0] == "up":
                        held.remove(op[1])
                self.assertEqual(held, set(), name)
            for slot in (1, 3, 6):
                with self.subTest(route=name, slot=slot):
                    runner, backend, c = self.rig(slot, sim=True)
                    runner.run(name)
                    self.assertEqual((c.held, backend.held), (set(), set()))
                    self.assertGreater(len(backend.path), 1)
                    # Natro gives a path 120 s; to the Moon on foot isn't used (memory.switched_on)
                self.assertLess(c.clock.now(), 125 if name == "gtc_night_mm" else 120)

    def test_e_only_to_fire_the_cannon_and_only_when_it_is_seen(self):
        for name in OTHERS + BY_HAND + AFTER:
            runner, backend, _c = self.rig()
            runner.run(name)
            presses = [k for _t, k, what in backend.events if what == "down" and k not in ("w", "a", "s", "d", "space")]
            fires = name.endswith("_cannon") and name != "gtb_red_cannon"  # Red's goes past the cannon on foot
            self.assertEqual(presses, ["e"] if fires else [], name)
            self.assertEqual(load_route(name)["method"], "cannon" if fires else "walk", name)
            if fires:
                asked = []
                runner, backend, _c = self.rig(detect=lambda n: asked.append(n) or len(asked) < 3)
                with self.assertRaises(RouteFailed):  # there on arrival, gone when it's time to fire
                    runner.run(name)
                self.assertNotIn("e", [k for _t, k, _what in backend.events], name)

    # ms from E going down, read off Natro's files: when each Space goes down after firing, and when the
    # first key that steers goes down and up again
    FLIGHTS = {"gtq_brown_cannon": ([1600], (100, 9600)), "gtq_bucko_cannon": ([800, 5250], (100, 5250)),
               "gtq_honey_cannon": ([1250], (100, 6300)), "gtq_polar_cannon": ([900, 3000], (100, 900)),
               "gtc_glue_cannon": ([1270], (100, 1270)), "gtc_blueberry_cannon": ([800, 5250], (100, 5250)),
               "gtc_clock_cannon": ([1600], (100, 9600)), "gtc_stockings_cannon": ([1280, 6230], (100, 6230)),
               "gtc_feast_cannon": ([860, 3060], (100, 3060)), "gtc_snow_machine_cannon": ([1350, 6200], (100, 6200)),
               "gtc_samovar_cannon": ([2100, 7450], (100, 6800)), "gtc_lid_art_cannon": ([1500, 3250], (100, 2600)),
               "gtc_gummy_beacon_cannon": ([1170, 5570], (100, 3370)),
               "gtc_normal_mm_cannon": ([], (2600, 7044)), "gtc_mega_mm_cannon": ([1025, 5325], (100, 5325)),
               "gtc_night_mm_cannon": ([1500, 3250], (100, 2600)), "gtc_winter_mm_cannon": ([1250], (100, 6300)),
               "gtb_blue_cannon": ([800, 5250], (100, 5250)), "gtb_mountain_cannon": ([], (3100, 9100))}

    def test_flights_keep_natros_times(self):
        self.assertEqual(sorted(self.FLIGHTS), sorted(
            [f"{n}_cannon" for n in CANNON if n != "gtb_red"] + ["gtc_gummy_beacon_cannon"]))
        for name, (spaces, steer) in self.FLIGHTS.items():
            runner, backend, _c = self.rig()
            runner.run(name)
            t0 = next(t for t, k, _w in backend.events if k == "e")
            after = [((t - t0) * 1000, k, what) for t, k, what in backend.events if t >= t0 and k != "e"]
            downs = [t for t, k, what in after if k == "space" and what == "down"]
            opens = [t for i, t in enumerate(downs) if not i or t - downs[i - 1] > 60]  # a double tap counts once
            self.assertGreaterEqual(len(opens), len(spaces), name)
            for got, natro in zip(opens, spaces):  # Bucko and the like jump again later on
                self.assertAlmostEqual(got, natro, delta=5, msg=name)
            first = next((t, k) for t, k, what in after if k != "space")
            self.assertAlmostEqual(first[0], steer[0], delta=5, msg=name)
            gone = next(t for t, k, what in after if (k, what) == (first[1], "up"))
            self.assertAlmostEqual(gone, steer[1], delta=5, msg=name)

    def test_the_clocks_walk_after_its_camera_turn(self):
        """Read off gtc-clock.ahk by hand: up the second ladder, then with the camera turned left twice."""
        walks = [(s["walk"]["tiles"], "".join(s["walk"]["keys"])) for s in load_route("gtc_clock")["steps"] if "walk" in s]
        self.assertEqual(walks[-7:], [(22.5, "d"), (40, "d"), (1, "a"), (20, "s"), (5, "d"), (16, "w"), (15, "d")])

    def test_nothing_looks_at_the_screen_in_flight(self):
        """The Haste look before walking takes a moment: not between E and landing, and not in a jump."""
        for name in OTHERS:
            steps = load_route(name)["steps"]
            for before, step in zip(steps, steps[1:]):
                if "interact" in before:
                    self.assertNotIn("tiles", [op[0] for op in step.get("keys", {}).get("ops", ())], name)
                if "keys" in before:
                    self.assertNotEqual(before["keys"]["ops"][-1], ["up", "space"], name)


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
