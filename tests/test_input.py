"""Tests for bss/core/input.py. Every Win32 call is faked; nothing reaches the real keyboard."""

import atexit
import ctypes
import gc
import threading
import types
import unittest
from unittest import mock

from bss.core import input as inp
from bss.core.contracts import KEYBOARD_KEYS, KEYS, Controller, FakeClock, StopRequested

EXPECTED_SIZE = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28


class FakeUser32:
    """Records every SendInput call as decoded (key event) tuples."""

    def __init__(self, result=None, foreground=0, roblox=0):
        self.calls = []  # (count, size, [(type, vk, scan, flags), ...])
        self.result = result
        self.foreground = foreground
        self.roblox = roblox

    def SendInput(self, count, events, size):
        decoded = [(events[i].type, events[i].ki.wVk, events[i].ki.wScan, events[i].ki.dwFlags)
                   for i in range(count)]
        self.calls.append((count, size, decoded))
        return count if self.result is None else self.result

    def GetForegroundWindow(self):
        return self.foreground

    def FindWindowW(self, cls, title):
        return self.roblox if title == "Roblox" else 0

    # helpers for assertions
    def events(self):
        return [e for _, _, evs in self.calls for e in evs]

    def keys(self):
        """[(key, "down"|"up")] decoded back from scancodes."""
        names = {v: k for k, v in inp.SCANCODES.items()}
        return [(names[scan], "up" if flags & inp.KEYEVENTF_KEYUP else "down")
                for _, _, scan, flags in self.events()]


class FakeWinmm:
    def __init__(self, begin_result=0):
        self.log = []
        self.begin_result = begin_result

    def timeBeginPeriod(self, ms):
        self.log.append(("begin", ms))
        return self.begin_result

    def timeEndPeriod(self, ms):
        self.log.append(("end", ms))
        return 0


def _no_real_dll():
    raise AssertionError("test tried to load a real Win32 DLL")


class InputTestCase(unittest.TestCase):
    def setUp(self):
        for name in ("_load_user32", "_load_winmm"):
            p = mock.patch.object(inp, name, side_effect=_no_real_dll)
            p.start()
            self.addCleanup(p.stop)

    def backend(self, user32=None, armed=True):
        b = inp.SendInputBackend(user32=user32 or FakeUser32())
        self.addCleanup(atexit.unregister, b._exit_hook)
        if armed:
            b.arm()
        return b


class StructTests(InputTestCase):
    def test_input_struct_size(self):
        self.assertEqual(ctypes.sizeof(inp.INPUT), EXPECTED_SIZE)

    def test_every_key_has_a_scancode(self):
        for k in KEYBOARD_KEYS:
            self.assertIn(k, inp.SCANCODES)

    def test_scancode_values(self):
        expect = {"w": 0x11, "a": 0x1E, "s": 0x1F, "d": 0x20, "space": 0x39, "e": 0x12, "r": 0x13,
                  "esc": 0x01, "enter": 0x1C, "shift": 0x2A, "tab": 0x0F, "comma": 0x33, "period": 0x34,
                  "i": 0x17, "o": 0x18, "pageup": 0x49, "pagedown": 0x51}
        expect.update({str(n): 0x01 + n for n in range(1, 8)})
        self.assertEqual(inp.SCANCODES, expect)


class SendInputBackendTests(InputTestCase):
    def test_left_mouse_is_held_and_released_like_a_key(self):
        u = FakeUser32()
        b = self.backend(u)
        b.key_down("lmb")
        self.assertIn("lmb", b.held)
        b.release_all()
        self.assertEqual(b.held, set())
        self.assertEqual(len(u.calls), 2)
        down, up = inp.key_input("lmb"), inp.key_input("lmb", up=True)
        self.assertEqual((down.type, down.mi.dwFlags), (inp.INPUT_MOUSE, inp.MOUSEEVENTF_LEFTDOWN))
        self.assertEqual((up.type, up.mi.dwFlags), (inp.INPUT_MOUSE, inp.MOUSEEVENTF_LEFTUP))

    def test_down_and_up_structs(self):
        u = FakeUser32()
        b = self.backend(u)
        b.key_down("w")
        b.key_up("w")
        self.assertEqual(len(u.calls), 2)
        for count, size, _ in u.calls:
            self.assertEqual((count, size), (1, EXPECTED_SIZE))
        (t1, vk1, scan1, f1), (t2, vk2, scan2, f2) = u.events()
        self.assertEqual((t1, vk1, scan1, f1), (inp.INPUT_KEYBOARD, 0, 0x11, inp.KEYEVENTF_SCANCODE))
        self.assertEqual((t2, vk2, scan2, f2),
                         (inp.INPUT_KEYBOARD, 0, 0x11, inp.KEYEVENTF_SCANCODE | inp.KEYEVENTF_KEYUP))

    def test_every_key_flags(self):
        u = FakeUser32()
        b = self.backend(u)
        for k in KEYBOARD_KEYS:
            b.key_down(k)
            b.key_up(k)
        evs = u.events()
        self.assertEqual(len(evs), 2 * len(KEYBOARD_KEYS))
        for i, k in enumerate(KEYBOARD_KEYS):
            down, up = evs[2 * i], evs[2 * i + 1]
            for _, vk, scan, flags in (down, up):
                self.assertEqual(scan, inp.SCANCODES[k])
                self.assertEqual(vk, 0)
                self.assertTrue(flags & inp.KEYEVENTF_SCANCODE, k)
                self.assertEqual(bool(flags & inp.KEYEVENTF_EXTENDEDKEY), k in ("pageup", "pagedown"), k)
            self.assertFalse(down[3] & inp.KEYEVENTF_KEYUP)
            self.assertTrue(up[3] & inp.KEYEVENTF_KEYUP)

    def test_disarmed_raises_and_sends_nothing(self):
        u = FakeUser32()
        b = self.backend(u, armed=False)
        with self.assertRaises(RuntimeError):
            b.key_down("w")
        self.assertEqual(u.calls, [])

    def test_disarm_releases_then_refuses(self):
        u = FakeUser32()
        b = self.backend(u)
        b.key_down("a")
        b.disarm()
        self.assertEqual(u.keys(), [("a", "down"), ("a", "up")])
        with self.assertRaises(RuntimeError):
            b.key_down("a")
        b.key_up("a")  # nothing held: harmless no-op
        self.assertEqual(len(u.calls), 2)

    def test_zero_sent_raises_oserror(self):
        u = FakeUser32(result=0)
        b = self.backend(u)
        with self.assertRaises(OSError):
            b.key_down("w")
        self.assertEqual(b.held, set())

    def test_release_all_only_held(self):
        u = FakeUser32()
        b = self.backend(u)
        b.key_down("w")
        b.key_down("d")
        b.key_down("space")
        b.key_up("space")
        u.calls.clear()
        b.release_all()
        self.assertEqual(sorted(u.keys()), [("d", "up"), ("w", "up")])
        self.assertEqual(b.held, set())
        u.calls.clear()
        b.release_all()
        self.assertEqual(u.calls, [])

    def test_exit_hook_releases_and_is_weak(self):
        u = FakeUser32()
        b = self.backend(u)
        b.key_down("shift")
        hook = b._exit_hook
        hook()
        self.assertEqual(u.keys(), [("shift", "down"), ("shift", "up")])
        b.key_down("e")
        del b
        gc.collect()
        hook()  # the backend is gone: does nothing, raises nothing
        self.assertEqual(u.keys()[-1], ("e", "down"))

    def test_construction_loads_nothing(self):
        b = inp.SendInputBackend()
        self.addCleanup(atexit.unregister, b._exit_hook)
        inp._load_user32.assert_not_called()
        with self.assertRaises(RuntimeError):
            b.key_down("w")  # disarmed check comes before loading user32
        inp._load_user32.assert_not_called()

    def test_controller_hold_sequence(self):
        u = FakeUser32()
        clock = FakeClock()
        ctrl = Controller(self.backend(u), clock)
        ctrl.hold(("w", "d"), 0.5)
        self.assertEqual(u.keys(), [("w", "down"), ("d", "down"), ("w", "up"), ("d", "up")])
        self.assertAlmostEqual(clock.now(), 0.5)
        self.assertEqual(ctrl.held, set())

    def test_controller_stop_releases(self):
        u = FakeUser32()
        stop = threading.Event()
        ctrl = Controller(self.backend(u), FakeClock(), stop)
        ctrl.down("w")
        stop.set()
        with self.assertRaises(StopRequested):
            ctrl.wait(1.0)
        self.assertEqual(u.keys(), [("w", "down"), ("w", "up")])


class FocusGuardTests(InputTestCase):
    def test_focus_lost_mid_hold(self):
        u = FakeUser32()
        clock = FakeClock()
        ok = lambda: clock.now() < 1.0  # the game loses focus 1 s in
        guard = inp.FocusGuard(self.backend(u), ok)
        ctrl = Controller(guard, clock)
        ctrl.down("w")
        with self.assertRaises(inp.FocusLost) as cm:
            ctrl.wait(1.5)  # Controller.check_stop runs FocusGuard.check during the wait
        self.assertIsInstance(cm.exception, StopRequested)
        self.assertAlmostEqual(clock.now(), 1.0, delta=0.02)  # noticed within one step, not at the next press
        self.assertEqual(u.keys(), [("w", "down"), ("w", "up")])
        self.assertEqual(guard.held, set())
        self.assertEqual(ctrl.held, set())

    def test_a_stop_stays_a_stop_when_windows_takes_no_key_ups(self):
        for how in ("focus", "stop"):
            u, focused = FakeUser32(), [True]
            inner = self.backend(u)
            ctrl = Controller(inp.FocusGuard(inner, lambda: focused[0]), FakeClock())
            ctrl.down("w")
            u.result = 0
            if how == "focus":
                focused[0] = False
            else:
                ctrl.stop.set()
            with self.assertRaises(StopRequested):
                ctrl.check_stop()
            ctrl.release_all()  # the end of a run: nothing more to raise
            self.assertEqual(inner.held, {"w"})
            u.result = None
            inner.release_all()  # its exit hook
            self.assertEqual(u.keys()[-1], ("w", "up"))

    def test_focus_lost_on_press_clears_controller_keys(self):
        u = FakeUser32()
        clock = FakeClock()
        focused = [True]
        guard = inp.FocusGuard(self.backend(u), lambda: focused[0])
        ctrl = Controller(guard, clock)
        ctrl.down("w")
        focused[0] = False
        with self.assertRaises(inp.FocusLost):
            ctrl.down("d")
        self.assertEqual(ctrl.held, set())
        self.assertEqual(u.keys(), [("w", "down"), ("w", "up")])

    def test_focus_ok_passes_through(self):
        u = FakeUser32()
        ctrl = Controller(inp.FocusGuard(self.backend(u), lambda: True), FakeClock())
        ctrl.tap("e", times=2)
        self.assertEqual(u.keys(), [("e", "down"), ("e", "up"), ("e", "down"), ("e", "up")])

    def test_key_up_always_passes(self):
        u = FakeUser32()
        state = {"ok": True}
        guard = inp.FocusGuard(self.backend(u), lambda: state["ok"])
        guard.key_down("a")
        state["ok"] = False
        guard.key_up("a")
        self.assertEqual(u.keys(), [("a", "down"), ("a", "up")])

    def test_check(self):
        u = FakeUser32()
        state = {"ok": True}
        guard = inp.FocusGuard(self.backend(u), lambda: state["ok"])
        guard.key_down("s")
        guard.check()
        state["ok"] = False
        with self.assertRaises(inp.FocusLost):
            guard.check()
        self.assertEqual(u.keys(), [("s", "down"), ("s", "up")])


class WindowTests(InputTestCase):
    def test_roblox_window_ok_with_provider(self):
        u = FakeUser32(foreground=111)
        ok = inp.roblox_window_ok(hwnd_provider=lambda: 111, user32=u)
        self.assertTrue(ok())
        u.foreground = 222
        self.assertFalse(ok())

    def test_roblox_window_ok_finds_window(self):
        u = FakeUser32(foreground=5, roblox=5)
        ok = inp.roblox_window_ok(user32=u)
        self.assertTrue(ok())
        u.roblox = 0  # Roblox closed
        self.assertFalse(ok())
        u.foreground, u.roblox = 0, 0
        self.assertFalse(ok())

    def test_a_message_box_of_the_same_name_is_not_the_game(self):
        """2026-12-23: Roblox's "Failed to download ..." box lay over the game and was taken for it."""
        windows = {"#32770": 8, "WINDOWSCLIENT": 5}  # the box is on top, so it's the first of that name

        def find(cls, title):
            return next((h for c, h in windows.items() if cls in (None, c)), None)
        user32 = types.SimpleNamespace(FindWindowW=find)
        self.assertEqual(inp.find_game(user32), 5)
        del windows["#32770"], windows["WINDOWSCLIENT"]
        self.assertIsNone(inp.find_game(user32))
        windows["ApplicationFrameWindow"] = 9  # the Microsoft Store's Roblox
        self.assertEqual(inp.find_game(user32), 9)

    def test_factory_loads_nothing(self):
        inp.roblox_window_ok()
        inp._load_user32.assert_not_called()


class TimerTests(InputTestCase):
    def test_begin_end(self):
        mm = FakeWinmm()
        with inp.high_resolution_timer(mm):
            self.assertEqual(mm.log, [("begin", 1)])
        self.assertEqual(mm.log, [("begin", 1), ("end", 1)])

    def test_end_runs_when_body_raises(self):
        mm = FakeWinmm()
        with self.assertRaises(ValueError):
            with inp.high_resolution_timer(mm):
                raise ValueError("boom")
        self.assertEqual(mm.log, [("begin", 1), ("end", 1)])

    def test_no_end_when_begin_fails(self):
        mm = FakeWinmm(begin_result=97)  # TIMERR_NOCANDO
        with inp.high_resolution_timer(mm):
            pass
        self.assertEqual(mm.log, [("begin", 1)])

    def test_noop_without_winmm(self):
        with mock.patch.object(inp, "_load_winmm", return_value=None):
            with inp.high_resolution_timer():
                pass


class MakeControllerTests(InputTestCase):
    def test_builds_without_sending(self):
        ctrl = inp.make_controller()
        sender = ctrl.backend.inner
        self.addCleanup(atexit.unregister, sender._exit_hook)
        self.assertIsInstance(ctrl.backend, inp.FocusGuard)
        self.assertIsInstance(sender, inp.SendInputBackend)
        self.assertFalse(sender.armed)
        inp._load_user32.assert_not_called()

    def test_armed_with_fakes(self):
        u = FakeUser32()
        stop = threading.Event()
        ctrl = inp.make_controller(stop=stop, window_ok=lambda: True, armed=True, user32=u)
        self.addCleanup(atexit.unregister, ctrl.backend.inner._exit_hook)
        self.assertIs(ctrl.stop, stop)
        self.assertEqual(u.calls, [])
        ctrl.down("d")
        ctrl.release_all()
        self.assertEqual(u.keys(), [("d", "down"), ("d", "up")])


if __name__ == "__main__":
    unittest.main()
