import unittest

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro.movement import Directions, Walker
from bss.macro.patterns import (
    PATTERNS,
    SIZES,
    bounding_box,
    displacement,
    fits_field,
    get_pattern,
    run_pattern,
    snake,
    stationary,
)
from bss.macro.sim import SimBackend


def sim_run(moves, invert_fb=False, invert_lr=False, speed=29.0):
    clock = FakeClock()
    sim = SimBackend(clock, lambda: speed)
    c = Controller(sim, clock)
    run_pattern(Walker(c, lambda: speed), Directions(invert_fb, invert_lr), moves)
    return sim


class Shapes(unittest.TestCase):
    def test_every_pattern_closes(self):
        for name in PATTERNS:
            for size in SIZES:
                for reps in (1, 2, 3, 4):
                    with self.subTest(pattern=name, size=size, reps=reps):
                        x, y = displacement(get_pattern(name, size, reps))
                        self.assertAlmostEqual(x, 0, places=9)
                        self.assertAlmostEqual(y, 0, places=9)

    def test_every_pattern_returns_in_simulator(self):
        for name in PATTERNS:
            for size in SIZES:
                for inv in ((False, False), (True, False), (False, True), (True, True)):
                    with self.subTest(pattern=name, size=size, invert=inv):
                        sim = sim_run(get_pattern(name, size, 3), *inv)
                        x, y = sim.position
                        self.assertAlmostEqual(x, 0, delta=0.01)
                        self.assertAlmostEqual(y, 0, delta=0.01)

    def test_simulator_matches_planned_path(self):
        moves = get_pattern("corner_x_snake", "M", 2)
        sim = sim_run(moves)
        x0, y0, x1, y1 = bounding_box(moves)
        xs = [p[0] for p in sim.path]
        ys = [p[1] for p in sim.path]
        self.assertAlmostEqual(min(xs), x0, delta=0.01)
        self.assertAlmostEqual(max(xs), x1, delta=0.01)
        self.assertAlmostEqual(min(ys), y0, delta=0.01)
        self.assertAlmostEqual(max(ys), y1, delta=0.01)

    def test_box_grows_with_size(self):
        for name in ("snake", "squares", "corner_x_snake"):
            areas = []
            for size in SIZES:
                x0, y0, x1, y1 = bounding_box(get_pattern(name, size, 3))
                areas.append((x1 - x0) * (y1 - y0))
            with self.subTest(pattern=name):
                self.assertEqual(areas, sorted(areas))
                self.assertEqual(len(set(areas)), len(areas))

    def test_reps_widen_snake(self):
        _x0, y0a, _x1, _y1 = bounding_box(snake("M", 2))
        _x0, y0b, _x1, _y1 = bounding_box(snake("M", 4))
        self.assertLess(y0b, y0a)

    def test_stationary(self):
        self.assertEqual(stationary("L", 3), [])
        self.assertEqual(bounding_box([]), (0, 0, 0, 0))

    def test_fits_field(self):
        moves = snake("M", 3)  # 7 wide (x 0..7), 4.5 deep (y -4.5..0)
        self.assertTrue(fits_field(moves, length=20, width=20))
        self.assertFalse(fits_field(moves, length=20, width=10))  # starts at centre, sweeps 7 right
        self.assertTrue(fits_field(moves, length=20, width=10, offset=(-0.3, 0)))
        self.assertFalse(fits_field(moves, length=20, width=20, margin=4))

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            get_pattern("spiral")
        with self.assertRaises(ValueError):
            snake("XXL")
        with self.assertRaises(ValueError):
            snake("M", 0)
        with self.assertRaises(ValueError):
            displacement([("up", 1)])
        with self.assertRaises(ValueError):
            displacement([(("away_fb", "toward_fb"), 1)])

    def test_run_pattern_keys(self):
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock)
        run_pattern(Walker(c, lambda: 20), Directions(invert_lr=True),
                    [("away_lr", 1), (("away_fb", "toward_lr"), 1)])
        downs = [k for _t, k, e in backend.events if e == "down"]
        self.assertEqual(downs, ["a", "w", "d"])
        self.assertEqual(c.held, set())


if __name__ == "__main__":
    unittest.main()
