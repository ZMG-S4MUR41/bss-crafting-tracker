"""The tracker's Macro page: it builds in both modes, and quest order and settings are kept."""

import tkinter as tk
import unittest
from unittest import mock

from bss.macro import settings as macro_settings
from bss.ui.macro_page import move_quest


class Order(unittest.TestCase):
    def test_moves_and_stops_at_the_ends(self):
        self.assertEqual(move_quest(["a", "b", "c"], "c", -1), ["a", "c", "b"])
        self.assertEqual(move_quest(["a", "b"], "a", -1), ["a", "b"])
        self.assertEqual(move_quest(["a", "b"], "a", 1), ["b", "a"])


class Page(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        self.root.withdraw()
        for target, kw in (("bss.ui.app.App.save", {}), ("bss.macro.settings.save", {}),
                           ("bss.ui.app.App.apply_hotkey", {}),
                           ("bss.macro.settings.load", {"side_effect": lambda: macro_settings.json.loads(
                               macro_settings.json.dumps(macro_settings.DEFAULTS))})):
            p = mock.patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)
        from bss.ui.app import App
        self.app = App(self.root)
        self.addCleanup(self.root.destroy)

    def texts(self, w=None):
        out = []
        for c in (w or self.app.pages["Macro"]).winfo_children():
            try:
                out.append(str(c.cget("text")))
            except tk.TclError:
                pass
            out += self.texts(c)
        return out

    def test_builds_in_both_modes(self):
        self.app.navigate("Macro")
        self.assertIn("Start the macro", self.texts())
        self.assertNotIn("Read my quests from the game", self.texts())
        self.app.macro_event("macro_quests", [("Brown Bear: Mush-Clove", False), ("Honey Bee's Honey Hunt", True)])
        self.app.macro["mode"] = "quests"
        self.app.macro_toggle_quest("Brown Bear: Mush-Clove")
        self.app.refresh_page()
        self.assertIn("Read my quests from the game", self.texts())
        self.assertIn("Honey Bee's Honey Hunt", self.texts())
        self.assertEqual(self.app.macro["quests"], ["Brown Bear: Mush-Clove"])
        self.app.macro_toggle_quest("Brown Bear: Mush-Clove")
        self.assertEqual(self.app.macro["quests"], [])

    def test_an_earlier_runs_end_is_ignored(self):
        self.app.navigate("Macro")
        new, old = mock.Mock(returncode=0), mock.Mock(returncode=0)
        new.poll.return_value = None
        self.app.macro_process = new
        with mock.patch.object(self.app, "set_status") as said:
            self.app.macro_event("macro_end", old)
            said.assert_not_called()
            self.app.macro_event("macro_end", new)
            said.assert_called_once()

    def test_the_log_shows(self):
        self.app.navigate("Macro")
        self.app.macro_event("macro_line", "   2.7s  start     task=quests")
        self.assertIn("task=quests", self.app.macro_log_label.cget("text"))


if __name__ == "__main__":
    unittest.main()
