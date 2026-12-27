import math
import unittest

from bss.core.contracts import Controller, FakeClock, RecordingBackend, StopRequested
from bss.macro.camera import OVERHEAD, TILT
from bss.macro.movement import Directions, SpeedModel, Walker
from bss.macro.sim import SimBackend


def recording(speed=20.0):
    clock = FakeClock()
    backend = RecordingBackend(clock)
    c = Controller(backend, clock)
    return c, backend, Walker(c, lambda: speed)


def simulated(speed=20.0, **kw):
    clock = FakeClock()
    sim = SimBackend(clock, lambda: speed, **kw)
    c = Controller(sim, clock)
    return c, sim, Walker(c, lambda: speed)


def held_time(events, key):
    downs = [t for t, k, e in events if k == key and e == "down"]
    ups = [t for t, k, e in events if k == key and e == "up"]
    return sum(u - d for d, u in zip(downs, ups))


class Speed(unittest.TestCase):
    def test_base_only(self):
        self.assertEqual(SpeedModel(base=28).speed(), 28)

    def test_buffs_multiply(self):
        m = SpeedModel(base=28, coconut_haste=1, bear_morph=True, hasty_guard=True, gifted_hasty=True,
                       haste_stacks=10, haste_plus=True, oil=True, smoothie=True)
        expected = (28 + 10 + 4) * 1.1 * 1.15 * 2.0 * 2 * 1.2 * 1.25
        self.assertAlmostEqual(m.speed(), expected)

    def test_infer_hasty(self):
        m = SpeedModel.from_entered_speed(30.8)
        self.assertEqual((m.base, m.hasty_guard, m.gifted_hasty, m.ambiguous), (28, True, False, False))

    def test_infer_gifted(self):
        m = SpeedModel.from_entered_speed(32.2)
        self.assertEqual((m.base, m.hasty_guard, m.gifted_hasty), (28, False, True))

    def test_infer_both(self):
        m = SpeedModel.from_entered_speed(35.42)
        self.assertEqual((m.base, m.hasty_guard, m.gifted_hasty), (28, True, True))

    def test_infer_rounded_entry(self):
        m = SpeedModel.from_entered_speed(35.4)  # 28 x 1.265 shown to one decimal
        self.assertTrue(m.hasty_guard and m.gifted_hasty)

    def test_whole_number_is_plain_but_flagged(self):
        m = SpeedModel.from_entered_speed(33)  # 33 plain, or 30 x 1.1
        self.assertEqual((m.base, m.hasty_guard, m.gifted_hasty, m.ambiguous), (33, False, False, True))

    def test_plain_whole_number(self):
        m = SpeedModel.from_entered_speed(29)
        self.assertEqual((m.base, m.hasty_guard, m.gifted_hasty, m.ambiguous), (29, False, False, False))

    def test_speed_matches_entry(self):
        for v in (28, 30.8, 32.2, 33, 35.42, 31.37):
            self.assertAlmostEqual(SpeedModel.from_entered_speed(v).speed(), v, delta=0.06)

    def test_nothing_fits(self):
        m = SpeedModel.from_entered_speed(31.37)
        self.assertEqual((m.base, m.hasty_guard, m.gifted_hasty), (31.37, False, False))

    def test_rejects_zero(self):
        with self.assertRaises(ValueError):
            SpeedModel.from_entered_speed(0)


class Walking(unittest.TestCase):
    def test_ten_tiles_at_20(self):
        c, backend, walker = recording(20)
        walker.walk(10, "w")
        self.assertAlmostEqual(held_time(backend.events, "w"), 2.0, delta=Controller.STEP)
        self.assertEqual(c.held, set())

    def test_odd_distance_is_exact(self):
        c, backend, walker = recording(29)
        walker.walk(3.3, "a")
        self.assertAlmostEqual(held_time(backend.events, "a"), 3.3 * 4 / 29, delta=Controller.STEP)

    def test_speed_change_mid_walk(self):
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock)
        walker = Walker(c, lambda: 20 if clock.now() < 1 else 40)
        walker.walk(15, "w")  # 20 studs in 1 s, then 40 studs at 40/s
        self.assertAlmostEqual(held_time(backend.events, "w"), 2.0, delta=2 * Controller.STEP)

    def test_diagonal_measured_along_diagonal(self):
        c, sim, walker = simulated(20)
        walker.walk(10, "w", "d")
        x, y = sim.position
        self.assertAlmostEqual(math.hypot(x, y), 10, places=6)
        self.assertAlmostEqual(x, y, places=6)

    def test_stop_mid_walk_releases_keys(self):
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock)

        def speed():
            if clock.now() >= 0.5:
                c.stop.set()
            return 20

        with self.assertRaises(StopRequested):
            Walker(c, speed).walk(10, "w", "d")
        self.assertEqual(c.held, set())
        ups = {k for _t, k, e in backend.events if e == "up"}
        self.assertEqual(ups, {"w", "d"})
        self.assertLess(clock.now(), 0.6)

    def test_zero_tiles_presses_nothing(self):
        c, backend, walker = recording()
        walker.walk(0, "w")
        self.assertEqual(backend.events, [])

    def test_bad_speed(self):
        c, backend, walker = recording(0)
        with self.assertRaises(ValueError):
            walker.walk(1, "w")
        self.assertEqual(c.held, set())


class Camera(unittest.TestCase):
    def test_rotate_keys(self):
        c, backend, walker = recording()
        walker.rotate(2)
        walker.rotate(-1)
        downs = [k for _t, k, e in backend.events if e == "down"]
        self.assertEqual(downs, ["period", "period", "comma"])

    def test_zoom_tilt_jump(self):
        c, backend, walker = recording()
        walker.zoom(1)
        walker.zoom(-1)
        walker.tilt(1)
        walker.tilt(-1)
        walker.jump()
        walker.rotate(0)
        downs = [k for _t, k, e in backend.events if e == "down"]
        self.assertEqual(downs, ["o", "i", "pageup", "pagedown", "space"])

    def test_level_from_anywhere(self):
        """The game's steps of 15 degrees between looking straight down (80) and straight up (-80)."""
        for looks_down in (22.9, 20.0, -80, 80, 3, 47.5):
            c, backend, walker = recording()
            walker.level()
            for key in [k for _t, k, e in backend.events if e == "down"]:
                looks_down = max(-80, min(80, looks_down + {"pageup": 15, "pagedown": -15}[key]))
            self.assertEqual(looks_down, TILT)

    def test_overhead_from_anywhere(self):
        """And level() is the way back."""
        for looks_down in (22.9, 20.0, -80, 80, 3, TILT):
            c, backend, walker = recording()
            for look, there in ((walker.overhead, OVERHEAD), (walker.level, TILT)):
                backend.events.clear()
                look()
                for key in [k for _t, k, e in backend.events if e == "down"]:
                    looks_down = max(-80, min(80, looks_down + {"pageup": 15, "pagedown": -15}[key]))
                self.assertEqual(looks_down, there)

    def test_out_and_tilted_at_once(self):
        """look_down, look_level and level_out, from wherever the camera is zoomed to; a press each for a step, and one
        press up may get lost."""
        for zoomed in range(6):
            for lost in (None, 0, 3):
                c, backend, walker = recording()
                looks_down, near = TILT, zoomed
                for look, there in ((walker.look_down, OVERHEAD), (walker.look_level, TILT), (walker.level_out, TILT)):
                    if look == walker.level_out:
                        looks_down, near = -47.5, zoomed
                    backend.events.clear()
                    look()
                    downs = [k for _t, k, e in backend.events if e == "down"]
                    if lost is not None:
                        downs.pop(lost if downs[lost] != "pagedown" else 0)
                    for key in downs:
                        near = max(0, near - (key == "o"))
                        looks_down = max(-80, min(80, looks_down + {"pageup": 15, "pagedown": -15}.get(key, 0)))
                    self.assertEqual((looks_down, near), (there, 0), (look.__name__, zoomed, lost))
                    self.assertLess(backend.events[-1][0] - backend.events[0][0], 0.9)

    def test_level_however_slow_the_game_runs(self):
        """It adds up the presses of a frame before it holds the camera at the end of its way."""
        for frames in (8, 15, 24, 30, 45, 60, 144):
            for late in range(10):
                c, backend, walker = recording()
                walker.level()
                in_frame = {}
                for t, key, e in backend.events:
                    if e == "down":
                        n = int(t * frames + late / 10)
                        in_frame[n] = in_frame.get(n, 0) + {"pageup": 15, "pagedown": -15}[key]
                looks_down = 22.9
                for n in sorted(in_frame):
                    looks_down = max(-80, min(80, looks_down + in_frame[n]))
                self.assertEqual(looks_down, TILT, (frames, late))

    def test_sim_yaw_turns_walk(self):
        c, sim, walker = simulated(20)
        walker.rotate(2)  # 90 degrees right: forward is now +x
        self.assertEqual(sim.yaw, 90)
        walker.walk(5, "w")
        x, y = sim.position
        self.assertAlmostEqual(x, 5, places=6)
        self.assertAlmostEqual(y, 0, places=6)
        walker.rotate(-4)
        self.assertEqual(sim.yaw, 270)


class DirectionMap(unittest.TestCase):
    def test_default(self):
        d = Directions()
        self.assertEqual([d.key(n) for n in ("away_fb", "toward_fb", "away_lr", "toward_lr")],
                         ["w", "s", "d", "a"])

    def test_invert(self):
        d = Directions(invert_fb=True, invert_lr=True)
        self.assertEqual([d.key(n) for n in ("away_fb", "toward_fb", "away_lr", "toward_lr")],
                         ["s", "w", "a", "d"])
        self.assertEqual(d.keys(("forward", "right")), ("w", "d"))  # plain names never invert

    def test_invert_one_axis(self):
        d = Directions(invert_lr=True)
        self.assertEqual(d.keys(("away_fb", "away_lr")), ("w", "a"))

    def test_unknown(self):
        with self.assertRaises(ValueError):
            Directions().key("up")


if __name__ == "__main__":
    unittest.main()
