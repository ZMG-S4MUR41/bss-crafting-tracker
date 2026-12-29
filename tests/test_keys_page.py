"""The macro's keys in the tracker, starting and stopping, the autoclicker's side of it, and the quests the macro handed
in. No key, click, sound or macro is real, and none of the player's files are read or written."""

import json
import os
import queue
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
import uuid
from pathlib import Path
from unittest import mock

from bss.core.hotkey import VK_KEYS
from bss.macro import settings as macro_settings
from bss.macro import stopping
from bss.tracker import handed_in
from bss.tracker.data import QUESTLINES
from bss.ui.pages.quests import handed_in_as, quest_called
from bss.ui.theme import BERRY, LEAF
from bss.ui.widgets import walk


def defaults():
    return json.loads(json.dumps(macro_settings.DEFAULTS))


class FakeKey:
    """A HotKey. taken: the keys that another program has."""
    taken, all = set(), []

    def __init__(self, on_press):
        self.on_press, self.ok, self.key, self.tries = on_press, False, None, 0
        self.all.append(self)

    def start(self, key):
        self.tries += 1
        self.key, self.ok = key, key not in self.taken and not any(k.ok and k.key == key for k in self.all)
        return self.ok

    def stop(self):
        self.ok = False


class Process:
    """A run: it goes on until end() or kill()."""

    def __init__(self, *_args, **kw):
        self.env, self.returncode, self.over = kw.get("env"), None, queue.Queue()
        self.stdout = iter(self.over.get, None)

    def poll(self):
        return self.returncode

    def end(self, code=0):
        self.returncode = code
        self.over.put(None)

    def kill(self):
        self.end(1)

    def wait(self, timeout=None):
        until = time.monotonic() + (timeout or 10)
        while self.returncode is None:
            if time.monotonic() > until:
                raise subprocess.TimeoutExpired("run", timeout)
            time.sleep(0.002)
        return self.returncode


class Window(unittest.TestCase):
    """A tracker as it is opened, with its own files in a new folder."""

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest("no display")
        cls.root.geometry("1320x860+0+0")
        cls.addClassCleanup(cls.root.destroy)

    def setUp(self):
        from bss.ui import app, macro_page
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.progress = self.folder / "bss_progress.json"
        FakeKey.taken, FakeKey.all = set(), []
        self.settings, self.started = defaults(), []
        self.cues = mock.Mock()

        def popen(*args, **kw):
            self.started.append(Process(*args, **kw))
            return self.started[-1]
        for target, new in (("bss.ui.app.SAVE_FILE", self.progress), ("bss.ui.app.HotKey", FakeKey),
                            ("bss.ui.macro_page.HotKey", FakeKey), ("bss.ui.macro_page.cue", self.cues),
                            ("bss.macro.settings.load", lambda *_a: json.loads(json.dumps(self.settings))),
                            ("bss.macro.settings.save", mock.Mock()), ("bss.macro.stopping.let_go", mock.Mock()),
                            ("bss.macro.stopping.NAME", "Local\\bss_test_" + uuid.uuid4().hex),
                            ("bss.tracker.handed_in.FILE", self.folder / "done.jsonl"),
                            ("bss.ui.macro_page.past_runs", lambda: (0.0, None)),
                            ("subprocess.Popen", popen)):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(stopping.see_it_end, "__defaults__", (0.3,))
        p.start()
        self.addCleanup(p.stop)
        self.let_go, self.saved = stopping.let_go, macro_settings.save
        self.module, self.page_module = app, macro_page

    def open(self, **progress):
        if progress:
            self.progress.write_text(json.dumps(progress), encoding="utf-8")
        self.app = app = self.module.App(self.root)
        app.wait_for_quiet = lambda: None
        self.root.update()

        def close():
            for run in self.started:
                run.end()
            app.clicker.off()
            for job in self.root.tk.splitlist(self.root.tk.call("after", "info")):
                self.root.tk.call("after", "cancel", job)
            for w in self.root.winfo_children():
                w.destroy()
        self.addCleanup(close)
        return app

    def said_how(self):
        """What the overview says about starting and stopping. Its tab is built when it is asked for."""
        self.app.macro_tab_frame("Overview")
        return self.app.macro_how_label

    def until(self, true, seconds=5):
        end = time.monotonic() + seconds
        while not true():
            self.assertLess(time.monotonic(), end, "waited too long")
            self.root.update()
            time.sleep(0.002)
        self.root.update()

    def texts(self, top=None):
        return [str(w.cget("text")) for w in walk(top or self.root) if isinstance(w, tk.Label) and w.winfo_ismapped()]

    def drawn(self, top):
        return [w.itemcget(i, "text") for w in walk(top) if isinstance(w, tk.Canvas) for i in w.find_all()
                if w.type(i) == "text"]

    def press(self, name):
        self.app.macro_hotkeys[name].on_press()


class Keys(Window):
    def test_all_five_are_asked_for(self):
        app = self.open()
        self.assertEqual([k.key for k in (app.hotkey, *app.macro_hotkeys.values())], ["F8", "F6", "F7", "Pause", "F10"])
        self.assertTrue(all(k.ok for k in FakeKey.all))

    def test_the_scan_key_was_there_first(self):
        app = self.open(settings={"hotkey": "F6"})
        self.assertEqual((app.hotkey.key, app.hotkey.ok), ("F6", True))
        self.assertNotIn("F6", app.macro["keys"].values())
        self.assertTrue(all(k.ok for k in FakeKey.all))
        self.saved.assert_called_once()  # so that a run in a terminal has the same ones

    def test_a_key_that_is_taken(self):
        FakeKey.taken = {"F7"}
        app = self.open()
        app.navigate("Macro", "Keys")
        self.root.update()
        said = self.texts()
        self.assertEqual(sum("Another program has this key" in t for t in said), 1)
        self.assertEqual(said.count("Works while the game is in front."), 3)
        self.assertNotIn("F7", self.said_how().cget("text"))  # it doesn't promise what doesn't work
        FakeKey.taken = set()  # that program was closed
        tries = app.hotkey.tries
        app.retry_hotkeys()
        self.root.update()
        self.assertEqual(self.texts().count("Works while the game is in front."), 4)
        self.assertIn("press F7", self.said_how().cget("text"))
        self.assertEqual(app.hotkey.tries, tries)  # the ones that work are left alone

    def choose(self, box, key):
        box.var.set(key)
        box.event_generate("<<ComboboxSelected>>")
        self.root.update()

    def boxes(self):
        from bss.ui.widgets import Choice
        return [w for w in walk(self.app.macro_box) if isinstance(w, Choice) and w.winfo_ismapped()
                and list(w.cget("values")) == list(VK_KEYS)]

    def test_changing_a_key(self):
        app = self.open()
        app.navigate("Macro", "Keys")
        self.root.update()
        self.choose(self.boxes()[0], "F5")
        self.assertEqual((app.macro["keys"]["start"], app.macro_hotkeys["start"].key), ("F5", "F5"))
        self.until(lambda: self.saved.called)

    def test_two_never_have_the_same_key(self):
        app = self.open()
        app.navigate("Macro", "Keys")
        self.root.update()
        for key, does in (("F8", "scans your inventory"), ("F7", "stops the macro"),
                          ("F10", "switches the autoclicker"), ("Pause", "pauses the macro")):
            self.choose(self.boxes()[0], key)
            self.assertEqual((app.macro["keys"]["start"], self.boxes()[0].var.get()), ("F6", "F6"))
            self.assertIn(f"{key} already {does}. Choose another key.", self.texts())
        app.navigate("Scan")
        self.root.update()
        app._choose_key("F7")
        self.assertEqual((app.hotkey_var.get(), app.scan_key.var.get()), ("F8", "F8"))
        self.assertIn("F7 already stops the macro", app.scan_key_state.cget("text"))
        self.assertEqual(str(app.scan_key_state.cget("fg")), BERRY)

    def test_the_keys_to_choose_are_the_same_everywhere(self):
        app = self.open()
        app.navigate("Macro", "Keys")
        self.root.update()
        self.assertEqual([list(b.cget("values")) for b in self.boxes()], [list(VK_KEYS)] * 4)


class Runs(Window):
    def test_the_start_key_is_the_start_button(self):
        app = self.open()
        self.press("start")
        self.until(lambda: self.started)
        self.assertEqual(self.started[0].env[stopping.BY_TRACKER], str(os.getpid()))
        self.saved.assert_called()
        self.cues.assert_called_once_with("start")
        self.assertEqual(app.current, "Goals")  # you are in the game: the page stays, and opens on the log later
        app.navigate("Macro")
        self.assertEqual(app.macro_tab, "Log")
        self.press("start")
        time.sleep(0.2)
        self.root.update()
        self.assertEqual(len(self.started), 1)

    def test_nothing_while_a_scan_is_on(self):
        app = self.open()
        app.scanning = True
        app.macro_start_key(time.monotonic())
        self.assertFalse(app.macro_start() or self.started)

    def test_a_start_from_before_the_stop_is_forgotten(self):
        app = self.open()
        pressed = time.monotonic()
        self.press("stop")
        app.macro_start_key(pressed)
        self.assertEqual(self.started, [])

    def test_a_stop_while_the_start_is_on_its_way(self):
        app = self.open()
        with mock.patch.object(app, "macro_save", side_effect=lambda: self.press("stop") or True):
            app.macro_start_key(time.monotonic())
        self.assertTrue(app.macro_stopping() and stopping.stop_run())

    def test_not_beside_a_run_in_a_terminal(self):
        app = self.open()
        other = stopping.Signal()
        self.addCleanup(other.close)
        self.assertFalse(app.macro_start() or self.started)
        self.assertIn("another window", app.status.cget("text"))
        self.press("stop")  # but the stop key and signal are for that one too
        self.assertTrue(other.wait(0))

    def test_the_stop_key_with_a_busy_window(self):
        app = self.open()
        app.macro_start()
        run = self.started[0]
        with mock.patch.object(app.root, "tk", None):  # nothing of the window may be needed for it
            self.press("stop")
        self.assertTrue(stopping.stop_run())
        self.cues.assert_called_with("stop")
        run.end()
        self.until(lambda: app.macro_ran.startswith("The macro stopped at"))
        self.assertEqual(self.cues.call_args_list, [mock.call("start"), mock.call("stop")])  # said once
        self.assertFalse(stopping.run_is_on())
        app.macro_turned = 0
        self.assertTrue(app.macro_start())  # nothing of the stop is left for the next one
        self.assertIsNone(self.started[1].poll())

    def test_a_run_that_does_not_end_is_ended(self):
        app = self.open()
        app.macro_start()
        self.press("stop")
        self.until(lambda: "didn't end by itself" in app.macro_ran)
        self.let_go.assert_called()
        self.assertNotIn("error", app.macro_ran)

    def test_keys_that_windows_does_not_let_go_yet(self):
        app = self.open()
        self.let_go.side_effect = [False, False, True]  # the lock screen is in front
        with mock.patch.object(self.page_module.time, "sleep"):
            app.macro_start()
            self.started[0].end(1)
            self.until(lambda: self.let_go.call_count == 3 and app.macro_ran.startswith("The macro ended"))
        self.assertFalse(stopping.run_is_on())

    def test_the_stop_key_is_there_when_a_run_starts(self):
        FakeKey.taken = {"F7"}
        app = self.open()
        FakeKey.taken = set()  # a run in a terminal had it, and has ended
        app.macro_start()
        self.assertTrue(app.macro_hotkeys["stop"].ok)

    def test_a_start_that_comes_too_early_says_so(self):
        app = self.open()
        app.macro_start()
        self.press("stop")
        app.macro_start_key(time.monotonic() + 0.01)
        self.cues.assert_called_with("no")
        self.assertEqual(len(self.started), 1)

    def test_no_scan_beside_the_macro(self):
        app = self.open()
        app.macro_start()
        with mock.patch.object(app, "start_whole_scan") as whole, mock.patch.object(app, "start_scan") as one:
            for mode in ("whole", "one"):  # the scan key is beside the stop key
                app.mode_var.set(mode)
                app.on_event("hotkey", None)
                app._countdown(0, mode == "whole")
            whole.assert_not_called()
            one.assert_not_called()
            self.assertIn("The macro is running", app.status.cget("text"))
            self.started[0].end()
            self.until(lambda: not stopping.run_is_on())
            app.on_event("hotkey", None)
            one.assert_called_once()

    def test_quests_are_not_read_beside_a_run_in_a_terminal(self):
        app = self.open()
        other = stopping.Signal()
        self.addCleanup(other.close)
        with mock.patch.object(self.page_module.threading, "Thread") as thread:
            app.macro_read_quests()
        thread.assert_not_called()
        self.assertFalse(app.macro_busy)

    def test_the_button_stops_it_too(self):
        app = self.open()
        app.navigate("Macro")
        self.root.update()
        app.macro_turned = 0
        app.macro_press()
        self.assertEqual(app.macro_button.cget("text"), "Stop the macro")
        app.macro_press()  # a double click starts it, and no more
        self.assertFalse(app.macro_stopping())
        app.macro_turned = 0
        app.macro_press()
        self.until(lambda: app.macro_button.cget("text") == "Stopping\u2026")
        self.started[0].end()
        self.until(lambda: app.macro_button.cget("text") == "Start the macro")
        app.macro_press()  # it was meant to stop the run that ended just now
        self.assertEqual(len(self.started), 1)

    def test_pausing_with_the_key(self):
        app = self.open()
        app.navigate("Macro")
        app.macro_start()
        button = app.macro_pause_button
        self.assertEqual((button.cget("text"), button.enabled), ("Pause", True))
        self.assertIn("Pause pauses it, and so does any other window", self.said_how().cget("text"))
        with mock.patch.object(app.root, "tk", None):  # as with the stop key: the window may be busy
            self.press("pause")
        self.cues.assert_called_with("pause")
        self.assertTrue(stopping.is_paused())
        self.until(lambda: button.cget("text") == "Continue")
        self.assertEqual(app.nav["Macro"].note, "Paused")
        self.assertIn("It is paused", self.said_how().cget("text"))
        self.assertTrue(app.macro_uptime.still)
        self.assertIsNone(self.started[0].poll())
        self.press("pause")
        self.cues.assert_called_with("go on")
        self.until(lambda: not app.macro_uptime.still)
        self.until(lambda: button.cget("text") == "Pause")
        self.assertFalse(stopping.is_paused())

    def test_pausing_with_the_button(self):
        app = self.open()
        app.navigate("Macro")
        self.root.update()
        button = app.macro_pause_button
        self.assertFalse(button.enabled)  # nothing runs
        app.macro_start()
        button.invoke()
        button.invoke()  # a double click is one
        self.until(lambda: button.cget("text") == "Continue")
        self.root.update()
        self.assertTrue(stopping.is_paused())
        app.macro_pressed_pause = 0
        button.invoke()
        self.until(lambda: button.cget("text") == "Pause")
        self.assertFalse(stopping.is_paused())

    def test_stopping_while_it_is_paused(self):
        app = self.open()
        app.navigate("Macro")
        app.macro_start()
        self.press("pause")
        self.press("stop")
        self.assertTrue(stopping.stop_run())
        self.press("pause")  # too late for that
        self.cues.assert_called_with("no")
        self.until(lambda: app.macro_button.cget("text") == "Stopping\u2026")
        self.assertEqual((app.macro_pause_button.enabled, app.macro_paused()), (False, False))
        self.assertIn("stopping", app.status.cget("text").lower())
        self.assertTrue(app.macro_uptime.still)  # its clock does until it has ended
        self.started[0].end()
        self.until(lambda: app.macro_button.cget("text") == "Start the macro")
        self.assertFalse(app.macro_pause_button.enabled)
        app.macro_turned = 0
        self.assertTrue(app.macro_start())
        self.assertFalse(stopping.is_paused())  # nothing of it is left for the next run

    def test_the_pause_key_without_a_run(self):
        app = self.open()
        self.press("pause")
        self.cues.assert_called_once_with("no")
        self.until(lambda: "no macro running" in app.status.cget("text"))

    def test_the_run_says_that_it_stays_paused(self):
        """A shop is open, say: the run itself has set the event again."""
        app = self.open()
        app.navigate("Macro")
        app.macro_start()
        self.press("pause")
        self.press("pause")
        self.until(lambda: app.macro_pause_button.cget("text") == "Pause")
        with mock.patch.object(stopping, "cue"):
            stopping.toggle_pause()
        self.started[0].over.put("     12.3s  paused    message=still paused: a shop is open. Leave it first\n")
        self.until(lambda: app.macro_pause_button.cget("text") == "Continue")
        self.assertTrue(app.macro_uptime.still)
        with mock.patch.object(stopping, "cue"):
            stopping.toggle_pause()
        self.started[0].over.put(" 123456.7s  continued paused_for=5 s\n")
        self.until(lambda: app.macro_pause_button.cget("text") == "Pause")

    def test_a_pause_puts_the_time_limit_off(self):
        self.settings["minutes"] = 600
        app = self.open()
        app.navigate("Macro")
        clock = mock.Mock(wraps=time, time=mock.Mock(return_value=1.8e9))
        with mock.patch.object(self.page_module, "time", clock):
            app.macro_start()
            until = lambda seconds: f", until about {time.strftime('%H:%M', time.localtime(1.8e9 + seconds))}. To stop it"
            self.assertIn(until(36000), self.said_how().cget("text"))
            self.press("pause")
            self.until(lambda: app.macro_paused() and app.macro_uptime.still)
            clock.time.return_value += 1800
            self.press("pause")
            self.until(lambda: not app.macro_uptime.still)
            self.assertIn(until(37800), self.said_how().cget("text"))

    def test_a_run_in_a_terminal_can_be_paused_from_here(self):
        app = self.open()
        other, pause = stopping.Signal(), stopping.pause_signal()
        self.addCleanup(other.close)
        self.addCleanup(pause.close)
        self.press("pause")
        self.assertTrue(pause.wait(0) and not other.wait(0))

    def test_closing_the_tracker_ends_its_run(self):
        app = self.open()
        app.macro_start()
        asked = []
        real = stopping.see_it_end

        def see_it_end(process, seconds=0.3):
            asked.append(stopping.stop_run())
            process.end()
            return real(process, seconds)
        with mock.patch.object(stopping, "see_it_end", see_it_end), mock.patch.object(app, "close_window") as closed:
            app.on_close()
        self.assertTrue(asked and all(asked))
        closed.assert_called_once()
        self.assertFalse(any(k.ok for k in FakeKey.all) or stopping.run_is_on())
        self.let_go.assert_not_called()

    def test_closing_leaves_a_run_in_a_terminal_alone(self):
        app = self.open()
        other = stopping.Signal()
        self.addCleanup(other.close)
        with mock.patch.object(app, "close_window"):
            app.on_close()
        self.assertFalse(other.wait(0))


class Mouse:
    def __init__(self):
        self.clicks, self.down = 0, False

    def arm(self):
        pass

    def key_down(self, _key):
        self.clicks, self.down = self.clicks + 1, True

    def key_up(self, _key):
        self.down = False

    close = arm


class Clicking(Window):
    def open(self):
        app = super().open()
        self.mouse, self.why = Mouse(), ""
        app.clicker.make = lambda: self.mouse
        p = mock.patch.object(self.page_module, "not_over_the_game", lambda: self.why)
        p.start()
        self.addCleanup(p.stop)
        app.navigate("Macro", "Keys")
        self.root.update()
        return app

    def test_its_key(self):
        app = self.open()
        self.press("clicker")
        self.until(lambda: self.mouse.clicks and "It is on. F10 switches it off." in self.texts())
        self.press("clicker")
        self.until(lambda: "It is off. F10 switches it on in the game." in self.texts())
        self.assertEqual([c.args[0] for c in self.cues.call_args_list], ["on", "off"])
        self.assertFalse(self.mouse.down or app.clicker.on)

    def test_goes_off_with_the_game(self):
        app = self.open()
        self.press("clicker")
        self.until(lambda: self.mouse.clicks)
        self.why = "Roblox isn't in front"
        self.until(lambda: any("It is off, because Roblox isn't in front." in t for t in self.texts()))
        self.why = ""
        time.sleep(0.2)
        self.assertFalse(app.clicker.on)

    def test_never_beside_the_macro(self):
        app = self.open()
        self.press("clicker")
        self.assertTrue(app.clicker.on)
        app.macro_start()
        self.assertFalse(app.clicker.on or self.mouse.down)
        clicks = self.mouse.clicks
        self.press("clicker")
        self.assertFalse(app.clicker.on)
        self.until(lambda: "the macro is running" in app.macro_click_said)
        self.cues.assert_called_with("no")
        self.assertEqual(self.mouse.clicks, clicks)

    def test_while_the_macro_is_paused(self):
        """Its key works then, and it is off before the macro goes on."""
        app = self.open()
        app.macro_start()
        self.press("pause")
        self.press("clicker")
        self.until(lambda: self.mouse.clicks)
        real, seen = stopping.toggle_pause, []
        with mock.patch.object(stopping, "toggle_pause", lambda: seen.append(app.clicker.on or self.mouse.down) or real()):
            self.press("pause")
        self.assertEqual((seen, app.clicker.on), ([False], False))
        self.press("clicker")
        self.assertFalse(app.clicker.on)
        # A pause that is over by some other way, the run's own say
        self.press("pause")
        self.press("clicker")
        self.assertTrue(app.clicker.on)
        with mock.patch.object(stopping, "cue"):
            stopping.press_pause()
        self.until(lambda: not app.clicker.on)

    def test_not_while_the_quests_are_read(self):
        app = self.open()
        app.macro_busy = True  # that clicks in the game too
        self.press("clicker")
        self.assertFalse(app.clicker.on)
        self.until(lambda: "quests are being read" in app.macro_click_said)

    def test_the_stop_key_and_closing_switch_it_off(self):
        app = self.open()
        self.press("clicker")
        self.press("stop")
        self.assertFalse(app.clicker.on)
        self.press("clicker")
        with mock.patch.object(app, "close_window"):
            app.on_close()
        self.assertFalse(app.clicker.on or self.mouse.down)

    def test_the_pace(self):
        app = self.open()
        self.assertEqual(app.clicker.pace(), 0.1)
        app.macro["click_ms"] = 50
        self.assertEqual(app.clicker.pace(), 0.05)
        self.assertIn("It clicks wherever your pointer is, shop buttons included.", self.texts())


# ---------------------------------------------------------------- quests the macro handed in

class Names(unittest.TestCase):
    def test_what_a_quest_changes(self):
        line, quests = next(iter(QUESTLINES["Black Bear"].items()))
        self.assertEqual(handed_in_as("Black Bear", quests[0]), ("tick", f"Black Bear|{line}|{quests[0]}"))
        self.assertEqual(handed_in_as("Black Bear", "Something new"), ("count", "Black Bear repeats"))
        self.assertEqual(handed_in_as("Bucko Bee", "Picnic"), ("count", "Bucko Bee"))
        self.assertEqual(handed_in_as("Polar Bear", "(couldn't be read)"), ("count", "Polar Bear"))
        self.assertIsNone(handed_in_as("Nobody", "Picnic"))
        self.assertIsNone(handed_in_as("Mother Bear", "Not one of hers"))

    def test_every_quest_finds_itself(self):
        for giver, lines in QUESTLINES.items():
            for line, quests in lines.items():
                for quest in quests:
                    if sum(q == quest for qs in lines.values() for q in qs) == 1:
                        self.assertEqual(handed_in_as(giver, quest), ("tick", f"{giver}|{line}|{quest}"))

    def test_names_as_read_from_the_screen(self):
        quest = next(q for qs in QUESTLINES["Black Bear"].values() for q in qs if len(q) > 12 and q.isascii())
        slip = quest.replace("e", "c", 1).upper()
        self.assertEqual(handed_in_as("Black Bear", slip)[1].split("|")[-1], quest)

    def test_how_it_is_called(self):
        self.assertEqual(quest_called("Bucko Bee", "Picnic"), "Bucko Bee's Picnic")
        self.assertEqual(quest_called("Bucko Bee", ""), "a quest of Bucko Bee")
        self.assertEqual(quest_called("Honey Bee", "Honey Bee's Honey Hunt"), "Honey Bee's Honey Hunt")


class HandedIn(Window):
    def open(self, done=(), **quests):
        return super().open(goals=["Tide Popper"], quests={"counts": {"Bucko Bee": 146}, "done": list(done), **quests})

    def saved_quests(self):
        return json.loads(self.progress.read_text(encoding="utf-8"))["quests"]

    def look(self):
        self.app.count_handed_in()
        self.root.update()

    def test_what_happened_while_it_was_closed(self):
        handed_in.record("Bucko Bee", "Picnic")
        handed_in.record("Bucko Bee", "Tour")
        app = self.open()  # a file from before there was a mark
        self.assertEqual(app.quest_counts["Bucko Bee"], 148)
        saved = self.saved_quests()
        self.assertEqual((saved["counts"]["Bucko Bee"], saved["mark"]["id"]), (148, app.quest_mark["id"]))

    def test_each_counts_once(self):
        handed_in.record("Bucko Bee", "Picnic")
        self.open()
        for _ in range(3):
            self.look()
        self.assertEqual(self.app.quest_counts["Bucko Bee"], 147)
        again = self.module.App.load(self.app)  # opened anew: whatever load returns has the same mark
        self.assertTrue(any(isinstance(part, dict) and part.get("mark") == self.app.quest_mark for part in again))
        handed_in.record("Bucko Bee", "Tour")
        self.look()
        self.assertEqual(self.saved_quests()["counts"]["Bucko Bee"], 148)

    def test_the_numbers_and_the_mark_go_in_one_write(self):
        self.open()
        with mock.patch.object(Path, "write_text", autospec=True, side_effect=Path.write_text) as wrote:
            handed_in.record("Bucko Bee", "Picnic")
            self.look()
        texts = [json.loads(c.args[1])["quests"] for c in wrote.call_args_list if c.args[0] == self.progress]
        self.assertEqual([(q["counts"]["Bucko Bee"], q["mark"] is not None) for q in texts], [(147, True)])

    def test_a_quest_of_a_questline_is_ticked(self):
        quest = next(iter(QUESTLINES["Black Bear"].values()))[0]
        app = self.open()
        app.navigate("Quests", "Black Bear")
        self.root.update()
        before = app.quest_ui.count.cget("text")
        handed_in.record("Black Bear", quest)
        handed_in.record("Black Bear", quest)
        handed_in.record("Black Bear", "Leaf Collection")
        self.look()
        self.assertEqual(sum(k.startswith("Black Bear|") for k in app.quest_ticks), 1)
        self.assertEqual(app.quest_counts["Black Bear repeats"], 1)
        self.assertNotEqual(app.quest_ui.count.cget("text"), before)

    def test_unknown_ones_and_damage_change_nothing(self):
        app = self.open()
        handed_in.record("Nobody", "Nothing")
        with open(handed_in.FILE, "a", encoding="utf-8") as f:
            f.write("{\"id\": 3\nnot json\n")
        self.look()
        self.assertEqual((app.quest_counts, app.quest_ticks), ({"Bucko Bee": 146}, set()))
        self.assertEqual(app.quest_news, ())

    def test_the_page_shows_it_without_being_built_again(self):
        app = self.open()
        app.navigate("Quests", "Bucko Bee")
        self.root.update()
        box = app.quest_ui.entry
        box.focus_force()
        self.root.update()
        handed_in.record("Bucko Bee", "Picnic")
        self.look()
        self.assertIs(app.quest_ui.entry, box)
        self.assertEqual((box.get(), app.quest_ui.count.cget("text")[:3]), ("147", "147"))
        self.assertIs(self.root.focus_get(), box)

    def test_not_while_a_number_is_typed(self):
        app = self.open()
        app.navigate("Quests", "Bucko Bee")
        self.root.update()
        box = app.quest_ui.entry
        box.delete(0, "end")
        box.insert(0, "20")  # on the way to 200
        app.count_typed("Bucko Bee", box)
        handed_in.record("Bucko Bee", "Picnic")
        self.look()
        self.assertEqual((box.get(), app.quest_counts["Bucko Bee"]), ("20", 20))
        box.insert("end", "0")
        app.count_entered("Bucko Bee", box)
        self.look()
        self.assertEqual((box.get(), app.quest_counts["Bucko Bee"]), ("201", 201))

    def test_goals_show_it(self):
        app = self.open()
        self.assertEqual(app.current, "Goals")
        built = list(app.pages["Goals"].winfo_children())
        with mock.patch.object(app, "show_goal", side_effect=app.show_goal) as shown:
            handed_in.record("Bucko Bee", "Picnic")
            self.look()
        shown.assert_called_once_with("Tide Popper")
        self.assertEqual(app.pages["Goals"].winfo_children(), built)
        self.assertTrue(any("147" in text for text in self.drawn(app.pages["Goals"])))

    def test_the_message_and_undo(self):
        app = self.open()
        handed_in.record("Bucko Bee", "Picnic")
        self.look()
        with mock.patch.object(app, "focused", return_value=None):
            app.tell_handed_in()  # you are in the game
        self.assertIsNone(app.toast_box)
        with mock.patch.object(app, "focused", return_value=self.root), mock.patch.object(app, "notify") as told:
            app.tell_handed_in()
            app.tell_handed_in()
        told.assert_called_once()
        text, action, undo = told.call_args.args
        self.assertEqual((text, action), ("The macro handed in Bucko Bee's Picnic: 147 quests.", "Undo"))
        undo()
        self.look()
        self.assertEqual((app.quest_counts["Bucko Bee"], self.saved_quests()["counts"]["Bucko Bee"]), (146, 146))

    def test_a_number_typed_after_it_is_not_undone(self):
        app = self.open()
        app.navigate("Quests", "Bucko Bee")
        self.root.update()
        box = app.quest_ui.entry

        def typed(text):
            box.delete(0, "end")
            box.insert(0, text)
            app.count_typed("Bucko Bee", box)
            app.count_entered("Bucko Bee", box)
            self.root.update()
        with mock.patch.object(app, "focused", return_value=self.root):
            for number in ("200", "300"):
                handed_in.record("Bucko Bee", "Picnic")
                self.look()
                if number == "300":  # before the message shows
                    typed(number)
                app.tell_handed_in()
                if number == "200":
                    self.assertIsNotNone(app.toast_box)
                    app.count_entered("Bucko Bee", box)  # the box is only left: the message stays
                    self.assertIsNotNone(app.toast_box)
                    typed(number)
                self.assertIsNone(app.toast_box)
                self.assertEqual(app.quest_counts["Bucko Bee"], int(number))

    def test_what_it_says(self):
        app = self.open()
        app.quest_counts["Polar Bear"] = 1
        bucko, polar = ("Bucko Bee", "Tour", "count", "Bucko Bee"), ("Polar Bear", "", "count", "Polar Bear")
        self.assertEqual(app.handed_in_words([polar]), "The macro handed in a quest of Polar Bear: 1 quest.")
        self.assertEqual(app.handed_in_words([("Black Bear", "Egg Hunt", "tick", "x")]),
                         "The macro handed in Black Bear's Egg Hunt, so it is ticked.")
        self.assertEqual(app.handed_in_words([bucko, bucko]), "The macro handed in 2 quests of Bucko Bee.")
        self.assertEqual(app.handed_in_words([bucko, bucko, polar]),
                         "The macro handed in 3 quests: 2 of Bucko Bee and 1 of Polar Bear.")

    def test_it_only_reads_when_the_list_changed(self):
        self.open()
        handed_in.record("Bucko Bee", "Picnic")
        self.look()
        with mock.patch.object(handed_in, "new_since") as read:
            self.look()
            read.assert_not_called()

    def test_it_goes_on_looking_after_an_error(self):
        app = self.open()
        with mock.patch.object(app, "count_handed_in", side_effect=ValueError), \
                mock.patch.object(app.root, "after") as after:
            self.assertRaises(ValueError, app.watch_handed_in)
        after.assert_called_once()


if __name__ == "__main__":
    unittest.main()
