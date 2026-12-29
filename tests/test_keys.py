"""The hotkeys, the autoclicker and the stop signal. Windows is faked: no real hotkey, click or sound. The only real
things are events with a random name of their own, and a small Python program that is made to hang."""

import ctypes
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bss.core import clicker, hotkey
from bss.core.contracts import KEYS, Controller, RealClock, RecordingBackend, StopRequested
from bss.core.input import INPUT_MOUSE, KEYEVENTF_KEYUP, MOUSEEVENTF_LEFTUP
from bss.macro import settings as st
from bss.macro import stopping


def until(true, seconds=5):
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            raise AssertionError("waited too long")
        time.sleep(0.002)


# ---------------------------------------------------------------- hotkeys

class Keyboard:
    """user32 and kernel32 as far as HotKey uses them: who has which key, and a queue of messages for each thread."""

    def __init__(self, taken=()):
        self.taken = {hotkey.VK_KEYS[k]: "another program" for k in taken}
        self.queues, self.lock = {}, threading.Lock()

    def GetCurrentThreadId(self):
        return threading.get_ident()

    def RegisterHotKey(self, _window, _id, _how, vk):
        with self.lock:
            if vk in self.taken:
                return 0
            self.taken[vk] = threading.get_ident()
            self.queues[threading.get_ident()] = queue.Queue()
            return 1

    def UnregisterHotKey(self, _window, _id):
        with self.lock:
            self.taken = {vk: who for vk, who in self.taken.items() if who != threading.get_ident()}

    def GetMessageW(self, msg, _window, _first, _last):
        msg._obj.message = self.queues[threading.get_ident()].get(timeout=10)
        return msg._obj.message != hotkey.HotKey.WM_QUIT

    def PostThreadMessageW(self, thread, message, _w, _l):
        if thread in self.queues:
            self.queues[thread].put(message)

    def press(self, key):
        who = self.taken.get(hotkey.VK_KEYS[key])
        if who in self.queues:
            self.queues[who].put(hotkey.HotKey.WM_HOTKEY)


class HotKeys(unittest.TestCase):
    def keyboard(self, *taken):
        fake = Keyboard(taken)
        p = mock.patch.object(ctypes, "windll", SimpleNamespace(user32=fake, kernel32=fake))
        p.start()
        self.addCleanup(p.stop)
        return fake

    def key(self, command):
        k = hotkey.HotKey(command)
        self.addCleanup(k.stop)
        return k

    def test_works_until_it_is_stopped(self):
        board, pressed = self.keyboard(), queue.Queue()
        k = self.key(lambda: pressed.put(threading.current_thread()))
        self.assertTrue(k.start("F6") and k.ok)
        board.press("F6")
        self.assertIsNot(pressed.get(timeout=5), threading.main_thread())  # a busy window can't hold it up
        k.stop()
        self.assertFalse(k.ok or board.taken)

    def test_one_that_is_taken_leaves_the_others_working(self):
        board, pressed = self.keyboard("F7"), queue.Queue()
        a, b = self.key(lambda: pressed.put("a")), self.key(lambda: pressed.put("b"))
        self.assertFalse(a.start("F7") or a.ok)
        self.assertTrue(b.start("F6"))
        board.press("F6")
        self.assertEqual(pressed.get(timeout=5), "b")

    def test_an_error_does_not_end_the_key(self):
        board, pressed = self.keyboard(), queue.Queue()
        k = self.key(lambda: pressed.put(1) or 1 / 0)
        k.start("F6")
        with mock.patch("sys.excepthook") as told:
            for _ in range(2):
                board.press("F6")
                pressed.get(timeout=5)
            until(lambda: told.call_count == 2)

    def test_the_keys_to_choose_from(self):
        self.assertFalse({"F9", "F11", "F12"} & set(hotkey.VK_KEYS))
        self.assertFalse({"F1", "F2", "F3", "F4", "F8"} & {*st.DEFAULTS["keys"].values(), *st.SPARE_KEYS} - {"F8"})
        self.assertNotIn("F8", st.DEFAULTS["keys"].values())


class SavedKeys(unittest.TestCase):
    def load(self, **saved):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(json.dumps(saved), encoding="utf-8")
            s = st.load(path)
            return s["keys"], s["click_ms"]

    def test_older_and_damaged_files_give_the_defaults(self):
        usual = {"start": "F6", "stop": "F7", "clicker": "F10", "pause": "Pause"}, 100
        for saved in ({}, {"keys": "F6", "click_ms": "fast"}, {"keys": None, "click_ms": 0}, {"click_ms": True},
                      {"keys": {"start": "F9", "stop": 7, "clicker": ["F1"], "scan": "F5"}, "click_ms": 1e9}):
            self.assertEqual(self.load(**saved), usual, saved)

    def test_what_was_chosen_stays(self):
        mine = {"start": "F1", "stop": "Pause", "clicker": "F6", "pause": "F2"}
        self.assertEqual(self.load(keys=mine, click_ms=50), (mine, 50))

    def test_a_file_from_before_there_was_a_pause_key(self):
        """The new key takes one that is left over, and never one that was chosen."""
        for mine in ({"start": "F1", "stop": "F3", "clicker": "F4"}, {"start": "Pause", "stop": "F7", "clicker": "F5"},
                     {"start": "F1", "stop": "Pause", "clicker": "F6"}):
            got = self.load(keys=mine)[0]
            self.assertEqual({k: got[k] for k in mine}, mine)
            self.assertNotIn(got["pause"], [*mine.values(), "F8", "F1", "F2", "F3", "F4"])
        self.assertEqual(self.load(keys={"start": "F1", "stop": "F3", "clicker": "F4"})[0]["pause"], "Pause")

    def test_never_two_the_same(self):
        self.assertEqual(self.load(keys={"start": "F7"})[0], {"start": "F7", "stop": "F6", "clicker": "F10",
                                                                     "pause": "Pause"})
        for keys in ({"start": "F5", "stop": "F5", "clicker": "F5"}, {"start": "F10", "stop": "F6"}, {}):
            for scan in hotkey.VK_KEYS:
                got = st.own_keys(keys, scan)
                self.assertEqual(len({scan, *got.values()}), 5, (keys, scan, got))

    def test_the_scan_key_was_there_first(self):
        self.assertEqual(st.own_keys(st.DEFAULTS["keys"], "F7"),
                         {"start": "F6", "stop": "F5", "clicker": "F10", "pause": "Pause"})
        self.assertEqual(st.own_keys({"start": "F1", "stop": "F3", "clicker": "F4", "pause": "F2"}, "F8"),
                         {"start": "F1", "stop": "F3", "clicker": "F4", "pause": "F2"})


# ---------------------------------------------------------------- the autoclicker

class Mouse:
    """A backend that counts. broken: what goes wrong."""

    def __init__(self, broken=()):
        self.broken, self.events, self.down = set(broken), [], False

    def arm(self):
        pass

    def key_down(self, key):
        if "down" in self.broken:
            raise OSError("no")
        self.events.append((time.perf_counter(), key, "down"))
        self.down = True

    def key_up(self, key):
        if "up" in self.broken:
            self.broken.discard("up")
            raise OSError("no")
        self.events.append((time.perf_counter(), key, "up"))
        self.down = False

    def close(self):
        if self.down:
            self.key_up("lmb")

    def clicks(self):
        return sum(1 for _t, _k, what in self.events if what == "down")


class Clicker(unittest.TestCase):
    def make(self, broken=(), pace=0.02):
        self.mouse, self.why, self.said = Mouse(broken), "", queue.Queue()
        c = clicker.AutoClicker(lambda: pace, lambda: self.why, self.said.put, make=lambda: self.mouse)
        self.addCleanup(c.off)
        return c

    def test_its_key_switches_it_on_and_off(self):
        c = self.make()
        self.assertEqual((c.on, c.toggle(), c.on), (False, "", True))
        until(lambda: self.mouse.clicks() >= 3)
        self.assertEqual((c.toggle(), c.on, self.mouse.down), ("", False, False))
        n = len(self.mouse.events)
        time.sleep(0.06)
        self.assertEqual(len(self.mouse.events), n)
        self.assertEqual([(k, what) for _t, k, what in self.mouse.events], [("lmb", "down"), ("lmb", "up")] * (n // 2))
        self.assertTrue(self.said.empty())  # you did it: nothing to say

    def test_off_for_good_when_the_game_is_not_in_front(self):
        c = self.make()
        c.toggle()
        until(self.mouse.clicks)
        self.why = "Roblox isn't in front"
        self.assertEqual(self.said.get(timeout=5), self.why)
        n, self.why = self.mouse.clicks(), ""
        time.sleep(0.06)
        self.assertEqual((c.on, self.mouse.clicks(), self.mouse.down), (False, n, False))

    def test_does_not_go_on_where_it_may_not_click(self):
        c = self.make()
        self.why = "a scan is on"
        self.assertEqual((c.toggle(), c.on, self.mouse.events), ("a scan is on", False, []))

    def test_off_in_the_middle_of_a_long_wait(self):
        c = self.make(pace=10)
        c.toggle()
        until(lambda: self.mouse.clicks() and not self.mouse.down)
        began = time.monotonic()
        c.off()
        self.assertLess(time.monotonic() - began, 0.5)
        self.assertFalse(c.on)

    def test_away_and_back_between_two_clicks(self):
        c = self.make(pace=5)
        c.toggle()
        until(lambda: self.mouse.clicks() and not self.mouse.down)
        self.why = "Roblox isn't in front"
        self.assertEqual(self.said.get(timeout=1), self.why)  # long before the next click
        self.assertEqual((c.on, self.mouse.clicks()), (False, 1))

    def test_the_pace_is_kept(self):
        c = self.make(pace=0.15)  # longer than it waits at once
        c.toggle()
        until(lambda: self.mouse.clicks() >= 4)
        c.off()
        at = [t for t, _k, what in self.mouse.events if what == "down"]
        self.assertAlmostEqual((at[3] - at[0]) / 3, 0.15, delta=0.03)

    def test_the_button_never_stays_down(self):
        c = self.make({"up"})  # letting go fails once
        c.toggle()
        self.assertIn("couldn't click", self.said.get(timeout=5))
        self.assertEqual((c.on, self.mouse.down), (False, False))
        c = self.make({"down"})
        c.toggle()
        self.assertIn("couldn't click", self.said.get(timeout=5))
        self.assertEqual((c.on, self.mouse.down), (False, False))

    def test_where_a_click_would_land(self):
        def why(front=5, under=5, there=5):
            fake = mock.Mock()
            fake.FindWindowW.return_value, fake.GetForegroundWindow.return_value = there, front
            fake.GetAncestor.return_value = under
            return clicker.not_over_the_game(fake)
        self.assertEqual(why(), "")
        self.assertEqual(why(front=6), "Roblox isn't in front")
        self.assertEqual(why(there=None, front=None, under=None), "Roblox isn't in front")
        self.assertEqual(why(under=6), "the pointer isn't over the game")


# ---------------------------------------------------------------- the stop signal

@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class Stopping(unittest.TestCase):
    def setUp(self):
        self.name = "Local\\bss_test_" + uuid.uuid4().hex
        self.let_go, self.cue = mock.Mock(), mock.Mock()
        self.keys = mock.Mock()
        self.keys.return_value.ok = False
        for target, new in (("NAME", self.name), ("let_go", self.let_go), ("cue", self.cue), ("HotKey", self.keys),
                            ("stop_key", lambda: "F7"), ("pause_key", lambda: "Pause")):
            p = mock.patch.object(stopping, target, new)
            p.start()
            self.addCleanup(p.stop)

    def start(self, run, **env):
        """run(stop) as live.run is called, on a thread. Returns (thread, what came of it)."""
        out = {}

        def work():
            try:
                out["result"] = stopping.stoppable(lambda stop: run(stop))()
            except Exception as e:
                out["error"] = e
        with mock.patch.dict("os.environ", env):
            thread = threading.Thread(target=work, daemon=True)
            thread.start()
            until(lambda: stopping.run_is_on() or not thread.is_alive())
        return thread, out

    def test_nothing_to_stop(self):
        self.assertEqual((stopping.run_is_on(), stopping.stop_run()), (False, False))

    def test_lets_go_of_the_keys_at_once(self):
        backend, times = None, {}

        def run(stop):
            nonlocal backend
            clock = SimpleNamespace(now=time.perf_counter, sleep=time.sleep)
            backend = RecordingBackend(clock)
            controller = Controller(backend, clock, stop)
            try:
                controller.hold(("w", "lmb"), 30)
            except StopRequested:
                times["up"] = time.perf_counter()
                return "stopped"
        thread, out = self.start(run)
        until(lambda: backend and len(backend.events) == 2)
        asked = time.perf_counter()
        self.assertTrue(stopping.stop_run())
        thread.join(5)
        self.assertEqual(out["result"], "stopped")
        self.assertEqual([(k, what) for _t, k, what in backend.events[2:]], [("lmb", "up"), ("w", "up")])
        self.assertLess(times["up"] - asked, 0.2)
        self.assertFalse(stopping.run_is_on())  # nothing is left for the next run
        thread, out = self.start(lambda stop: stop.wait(0.3))
        thread.join(5)
        self.assertIs(out["result"], False)
        self.let_go.assert_not_called()

    def test_a_pause_that_ends_by_itself(self):
        pause = stopping.pause_signal()
        self.addCleanup(pause.close)
        pause.ask()
        self.assertTrue(stopping.is_paused())
        pause.clear()
        self.assertFalse(stopping.is_paused())

    def test_a_stop_before_the_run_has_loaded(self):
        tracker = stopping.Signal()  # as the tracker does before it starts the program
        self.addCleanup(tracker.close)
        self.assertFalse(tracker.there_before)
        self.assertTrue(stopping.stop_run())
        run = mock.Mock()
        with mock.patch.dict("os.environ", {stopping.BY_TRACKER: str(os.getpid())}):
            self.assertEqual(stopping.stoppable(run)().result, "stopped")
        run.assert_not_called()
        tracker.close()
        self.assertFalse(stopping.run_is_on())

    def test_only_one_run_at_a_time(self):
        go = threading.Event()
        thread, _out = self.start(lambda stop: go.wait(5))
        with self.assertRaisesRegex(RuntimeError, "running already"):
            stopping.stoppable(mock.Mock())()
        self.assertTrue(stopping.run_is_on())
        go.set()
        thread.join(5)

    def test_who_has_the_stop_key(self):
        hotkeys = self.keys.return_value
        go = threading.Event()
        thread, _out = self.start(lambda stop: go.wait(5))  # in a terminal
        until(lambda: hotkeys.start.called)
        until(lambda: hotkeys.start.call_count >= 2)
        self.assertEqual([c.args[0] for c in hotkeys.start.call_args_list[:2]], ["F7", "Pause"])
        stop, pause = (c.args[0] for c in self.keys.call_args_list)
        pause()  # pressed
        self.cue.assert_called_with("pause")
        self.assertTrue(stopping.is_paused())
        pause()
        self.cue.assert_called_with("go on")
        self.assertFalse(stopping.is_paused())
        stop()
        self.cue.assert_called_with("stop")
        pause()  # too late
        self.cue.assert_called_with("no")
        self.assertFalse(stopping.is_paused())
        go.set()
        thread.join(5)
        hotkeys.stop.assert_called()
        hotkeys.start.reset_mock()
        go.clear()
        me = {stopping.BY_TRACKER: str(os.getpid())}
        with mock.patch.dict("os.environ", me):
            thread, _out = self.start(lambda stop: go.wait(0.4), **me)
            thread.join(5)
        hotkeys.start.assert_not_called()

    def test_a_key_that_is_taken_is_tried_again(self):
        with mock.patch.object(stopping, "RETRY_S", 0.05):
            thread, _out = self.start(lambda stop: stop.wait(5))
            until(lambda: self.keys.return_value.start.call_count >= 3)  # the tracker had it, and closed
            stopping.stop_run()
            thread.join(5)

    def test_a_pause_from_outside(self):
        """It is the player's own, until they end it."""
        def hold():
            return stopping.is_set(stopping.hold_name())
        self.assertIsNone(stopping.set_pause(True))
        go = threading.Event()
        thread, _out = self.start(lambda stop: go.wait(5))
        until(lambda: stopping.run_is_on(stopping.hold_name()))
        self.assertEqual((stopping.set_pause(False), hold()), ("already", False))
        self.assertEqual((stopping.set_pause(True), stopping.is_paused(), hold()), ("pause", True, True))
        self.assertEqual((stopping.set_pause(True), hold()), ("already", True))
        self.assertEqual((stopping.set_pause(False), stopping.is_paused(), hold()), ("go on", False, False))
        stopping.set_pause(True)
        self.assertEqual((stopping.toggle_pause(), stopping.is_paused(), hold()), ("go on", False, False))
        stopping.stop_run()
        self.assertIsNone(stopping.set_pause(True))
        self.assertFalse(stopping.is_paused() or hold())
        go.set()
        thread.join(5)
        self.assertFalse(stopping.run_is_on(stopping.hold_name()))

    def test_another_server_is_asked_for_from_outside(self):
        self.assertIsNone(stopping.ask_hop())
        go, heard = threading.Event(), []
        thread, _out = self.start(lambda stop: (heard.append(stop.hop), go.wait(5)))
        until(lambda: stopping.run_is_on(stopping.hop_name()) and heard)
        self.assertFalse(heard[0].wait(0))
        self.assertEqual((stopping.ask_hop(), stopping.ask_hop(), heard[0].wait(0)), (True, False, True))
        heard[0].clear()  # it has gone there
        self.assertIs(stopping.ask_hop(), True)
        stopping.stop_run()
        self.assertIsNone(stopping.ask_hop())
        go.set()
        thread.join(5)
        self.assertFalse(stopping.run_is_on(stopping.hop_name()))

    def test_every_event_has_its_own_name(self):
        names = {stopping.NAME, *(name() for name in (stopping.pause_name, stopping.hold_name, stopping.bot_name,
                                                      stopping.tracker_name, stopping.hop_name))}
        self.assertEqual(len(names), 6)
        self.assertTrue(all(name.startswith(self.name) for name in names))

    def test_nothing_to_pause(self):
        self.assertEqual((stopping.toggle_pause(), stopping.is_paused()), (None, False))
        self.assertIsNone(stopping.press_pause())
        self.cue.assert_called_once_with("no")

    def test_a_pause_before_the_run_has_loaded(self):
        tracker, pause = stopping.Signal(), stopping.pause_signal()
        self.addCleanup(tracker.close)
        self.addCleanup(pause.close)
        for how in ("go on", "stop"):
            self.assertEqual(stopping.toggle_pause(), "pause")
            begun, said = threading.Event(), []
            work = stopping.stoppable(lambda stop, print_fn: begun.set())
            thread = threading.Thread(target=work, kwargs={"print_fn": said.append}, daemon=True)
            with mock.patch.dict("os.environ", {stopping.BY_TRACKER: str(os.getpid())}):
                thread.start()
                until(lambda: said)
                self.assertFalse(begun.wait(0.15))
                self.assertIn("Paused before it began", said[0])
                stopping.toggle_pause() if how == "go on" else stopping.stop_run()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(begun.is_set(), how == "go on")

    def test_a_run_is_paused_and_goes_on(self):
        """With the real events, clock and controller: the rest of the walk is as long as it would have been."""
        done = {}

        def run(stop):
            clock = RealClock()
            done["keys"] = backend = RecordingBackend(SimpleNamespace(now=time.perf_counter))
            controller = Controller(backend, clock, stop)
            controller.pausing, stop.pause.clock = stop.pause, clock
            began = clock.now()
            controller.hold(("w", "lmb"), 0.6)
            done["took"] = clock.now() - began
        thread, out = self.start(run)
        until(lambda: done.get("keys") and len(done["keys"].events) == 2)
        time.sleep(0.2)
        self.assertEqual(stopping.toggle_pause(), "pause")
        until(lambda: len(done["keys"].events) == 4)
        time.sleep(0.5)
        self.assertEqual(len(done["keys"].events), 4)
        self.assertEqual(stopping.toggle_pause(), "go on")
        thread.join(5)
        self.assertNotIn("error", out)
        at = [t for t, k, _what in done["keys"].events if k == "w"]
        self.assertEqual([what for _t, k, what in done["keys"].events if k == "w"], ["down", "up"] * 2)
        self.assertAlmostEqual(at[1] - at[0] + at[3] - at[2], 0.6, delta=0.08)
        self.assertAlmostEqual(done["took"], 0.6, delta=0.05)
        self.assertGreater(at[2] - at[1], 0.45)

    def test_a_pause_while_the_run_is_busy(self):
        """It reads a picture with a key down, say, and doesn't look up."""
        busy, over = threading.Event(), threading.Event()
        self.addCleanup(over.set)

        def run(stop):
            stop.pause.clock = RealClock()
            busy.set()
            over.wait(10)
        thread, _out = self.start(run)
        busy.wait(5)
        stopping.toggle_pause()
        until(lambda: self.let_go.called)
        over.set()
        thread.join(5)
        self.let_go.assert_called_once()

    def test_a_stop_while_it_is_paused(self):
        done = {}

        def run(stop):
            controller = Controller(RecordingBackend(RealClock()), RealClock(), stop)
            controller.pausing, stop.pause.clock = stop.pause, controller.clock
            done["controller"] = controller
            try:
                controller.hold("w", 30)
            except StopRequested as e:
                done["ended"] = type(e)
        thread, _out = self.start(run)
        until(lambda: done.get("controller") and done["controller"].held)
        stopping.toggle_pause()
        until(lambda: not done["controller"].held)
        stopping.stop_run()
        thread.join(5)
        self.assertEqual(done["ended"], StopRequested)
        self.assertEqual(len(done["controller"].backend.events), 2)  # nothing was pressed again

    def test_a_run_that_hangs(self):
        for looks in (False, True):
            with self.subTest(looks=looks), mock.patch.multiple(stopping, NOTICE_S=0.05, END_S=0.3):
                self.let_go.reset_mock()
                ended, go, begun = queue.Queue(), threading.Event(), threading.Event()

                def run(stop):
                    begun.set()
                    if looks:  # it let go of its keys, and is only slow to end
                        until(stop.is_set)
                    go.wait(5)
                with mock.patch.object(stopping.Ear.__init__, "__defaults__", (None, ended.put)):
                    thread, _out = self.start(run)
                    self.assertTrue(begun.wait(5))
                stopping.stop_run()
                if not looks:
                    until(lambda: self.let_go.called)
                    self.assertTrue(ended.empty())
                self.assertEqual(ended.get(timeout=5), 1)
                self.assertEqual(self.let_go.call_count, 1 if looks else 2)
                go.set()
                thread.join(5)

    def test_a_tracker_that_breaks_off(self):
        """It had the stop key, and nobody reads what the run says any more."""
        tracker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(tracker.kill)
        with mock.patch.dict("os.environ", {stopping.BY_TRACKER: str(tracker.pid)}):
            stop = stopping.StopFlag()
            with stopping.Ear(stop):
                self.assertFalse(stop.wait(0.3))
                tracker.kill()
                self.assertTrue(stop.wait(2))

    def test_a_tracker_that_was_gone_before_its_run_had_loaded(self):
        tracker = subprocess.Popen([sys.executable, "-c", "pass"], creationflags=subprocess.CREATE_NO_WINDOW)
        tracker.wait(10)
        tracker._handle.Close()  # as long as somebody has it open, Windows still knows it
        with mock.patch.dict("os.environ", {stopping.BY_TRACKER: str(tracker.pid)}):
            stop = stopping.StopFlag()
            with stopping.Ear(stop):
                self.assertTrue(stop.wait(2))

    def test_the_tracker_ends_a_process_that_does_not_end(self):
        for code, itself in (("import time; time.sleep(60)", False), ("pass", True)):
            process = subprocess.Popen([sys.executable, "-c", code], creationflags=subprocess.CREATE_NO_WINDOW)
            self.addCleanup(process.kill)
            self.let_go.reset_mock()
            self.assertIs(stopping.see_it_end(process, 10 if itself else 0.2), itself)
            self.assertIsNotNone(process.poll())
            self.assertEqual(self.let_go.called, not itself)


class LetGo(unittest.TestCase):
    def test_a_key_up_for_everything_the_macro_can_hold(self):
        sent = []

        def send(_n, events, _size):
            e = events[0]
            sent.append((e.type, e.mi.dwFlags if e.type == INPUT_MOUSE else e.ki.dwFlags & KEYEVENTF_KEYUP))
            return len(sent) != 3
        self.assertFalse(stopping.let_go(SimpleNamespace(SendInput=send)))  # one of them wasn't taken
        self.assertTrue(stopping.let_go(SimpleNamespace(SendInput=lambda *_a: 1)))
        self.assertEqual(len(sent), len(KEYS))
        for kind, up in sent:
            self.assertEqual(up, MOUSEEVENTF_LEFTUP if kind == INPUT_MOUSE else KEYEVENTF_KEYUP)


class InTheGame(unittest.TestCase):
    def focus(self, front):
        from bss.macro import live
        user32 = mock.Mock()
        user32.GetForegroundWindow.return_value = front
        with mock.patch.object(ctypes, "windll", SimpleNamespace(user32=user32), create=True), \
                mock.patch("bss.core.input._load_user32", return_value=user32), mock.patch("time.sleep"):
            self.assertTrue(live.focus_game(SimpleNamespace(unminimize=mock.Mock(), game_window=lambda: (7, 0, 0, 9, 9))))
        return user32

    def test_a_run_started_in_the_game_sends_it_nothing(self):
        user32 = self.focus(front=7)
        user32.keybd_event.assert_not_called()
        user32.SetForegroundWindow.assert_not_called()

    def test_else_the_game_is_brought_to_the_front(self):
        self.focus(front=8).SetForegroundWindow.assert_called_once()


class Rejoining(unittest.TestCase):
    def test_a_stop_ends_the_wait_for_the_game(self):
        """It used to wait up to 20 s at a time, and go on to click Reconnect after the stop."""
        from bss.macro import live
        stop = threading.Event()
        ctx = SimpleNamespace(log=mock.Mock(), state={}, controller=SimpleNamespace(stop=stop, clock=RealClock()))

        def rejoin(_drv, _ocr, log, sleep, again, **_kw):
            sleep(0.01)
            stop.set()
            sleep(20)
        with mock.patch.object(live, "rejoin", rejoin):
            self.assertRaises(StopRequested, live.back_in_game, ctx, None, None)

    def back(self, finds):
        """back_in_game where find_slot does this each time: a slot, or None for no hive found."""
        from bss.macro import live
        finds, self.did = list(finds), []

        def find(ctx, ocr, drv, press):
            self.did.append("look")
            slot = finds.pop(0)
            if slot is None:
                raise live.HiveNotFound("none")
            return slot
        ctx = SimpleNamespace(log=lambda event, **info: self.did.append(event), state={},
                              controller=SimpleNamespace(stop=threading.Event(), wait=lambda s: None,
                                                         clock=RealClock()),
                              runner=SimpleNamespace(run=self.did.append))
        with mock.patch.object(live, "rejoin", lambda *a, **k: True), mock.patch.object(live, "focus_game"), \
                mock.patch.object(live, "find_slot", find):
            live.back_in_game(ctx, None, None)

    def test_no_hive_found_is_not_the_end(self):
        """2026-12-23: the whole run ended when the way to a hive led somewhere else."""
        from bss.macro import live
        self.back([None, 4])
        self.assertEqual(self.did, ["disconnected", "look", "warn", "respawn", "look", "hive"])
        self.assertRaises(live.HiveNotFound, self.back, [None, None, None])
        self.assertEqual(self.did.count("respawn"), 2)

    def test_every_run_listens(self):
        from bss.macro import live
        self.assertEqual(live.run.__wrapped__.__name__, "run")


if __name__ == "__main__":
    unittest.main()
