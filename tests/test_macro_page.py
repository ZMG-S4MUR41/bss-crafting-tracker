"""The tracker's Macro page: it builds in both modes, every switch lands in the right setting, and nothing is
switched on by itself."""

import json
import re
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from unittest import mock

from bss.macro import settings as macro_settings
from bss.macro.engine import load_fields
from bss.ui.macro_page import DISPENSERS, FIXED_TIME, GIVERS, OWN_TIME, is_set_up, move_quest, tidy

REAL_LOAD = macro_settings.load


def defaults(**changes):
    return {**json.loads(json.dumps(macro_settings.DEFAULTS)), **changes}


class Order(unittest.TestCase):
    def test_moves_and_stops_at_the_ends(self):
        self.assertEqual(move_quest(["a", "b", "c"], "c", -1), ["a", "c", "b"])
        self.assertEqual(move_quest(["a", "b"], "a", -1), ["a", "b"])
        self.assertEqual(move_quest(["a", "b"], "a", 1), ["b", "a"])


class Tidy(unittest.TestCase):
    def tidy(self, **changes):
        return tidy(defaults(**changes), load_fields())

    def test_good_settings_stay_as_they_are(self):
        for s in ({}, {"field": "Rose"}, {"field": "Rose", "rotation": ["Rose", "Clover"], "mode": "quests"},
                  {"auto_quests": ["Bucko Bee", "Riley Bee"], "quest_minutes": 12, "ant_quests": True}):
            self.assertEqual(self.tidy(**s), defaults(**s))

    def test_the_field_is_the_first_of_the_rotation(self):
        s = self.tidy(field="Rose", rotation=["Clover", "Nowhere", "Clover", "Pepper"])
        self.assertEqual((s["field"], s["rotation"]), ("Clover", ["Clover", "Pepper"]))
        s = self.tidy(field="Rose", rotation=["Clover"])
        self.assertEqual((s["field"], s["rotation"]), ("Rose", []))
        s = self.tidy(field="Nowhere", rotation=["Clover", "Clover"])
        self.assertEqual((s["field"], s["rotation"]), ("Clover", []))

    def test_unknown_names_are_dropped(self):
        s = self.tidy(field="Nowhere", mode="x", move="fly", bloom_field="", auto_quests=["Mother Bear", "Riley Bee"])
        self.assertEqual(s, defaults(auto_quests=["Riley Bee"]))


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest("no display")
        cls.root.withdraw()
        cls.addClassCleanup(cls.root.destroy)
        started = {}
        for target, kw in (("bss.ui.app.App.save", {}), ("bss.macro.settings.save", {}),
                           ("bss.ui.app.App.apply_hotkey", {}),
                           ("bss.macro.settings.load", {"side_effect": defaults})):
            p = mock.patch(target, **kw)
            started[target] = p.start()
            cls.addClassCleanup(p.stop)
        cls.saved = started["bss.macro.settings.save"]
        from bss.ui.app import App
        cls.app = App(cls.root)
        cls.addClassCleanup(cls.app.hotkey.stop)

    def setUp(self):
        self.app.macro_init()
        self.app.navigate("Goals")
        self.saved.reset_mock()

    # ---- finding things the way a person does: by the words on them

    def open(self, **changes):
        """The page with these settings."""
        self.app.macro.update(changes)
        if self.app.current == "Macro":
            self.app.refresh_page()
        else:
            self.app.navigate("Macro")

    def widgets(self, w=None):
        for c in (w or self.app.pages["Macro"]).winfo_children():
            yield c
            yield from self.widgets(c)

    def texts(self):
        out = []
        for w in self.widgets():
            try:
                out.append(str(w.cget("text")))
            except tk.TclError:
                pass
        return out

    def named(self, text, kind=tk.Widget):
        found = [w for w in self.widgets() if isinstance(w, kind) and "text" in w.keys() and w.cget("text") == text]
        self.assertTrue(found, f"nothing says {text!r}")
        return found

    def after(self, text, kind, nth=0):
        """The box right after the label with this text."""
        label = self.named(text, tk.Label)[nth]
        row = label.master.winfo_children()
        return next(w for w in row[row.index(label) + 1:] if type(w) is kind)  # a Combobox is an Entry too

    def redrawn(self):
        """Changes that redraw the page do so a moment later."""
        done = tk.BooleanVar(value=False)
        self.root.after(30, lambda: done.set(True))
        self.root.wait_variable(done)

    def press(self, text, nth=0):
        self.named(text, tk.Label)[nth].command()
        self.redrawn()

    def pick(self, box, value):
        self.assertIn(value, box.cget("values"))
        box.set(value)
        box.event_generate("<<ComboboxSelected>>")
        self.redrawn()

    def leave(self, box):
        box.winfo_id()  # a window that was never shown gets no events before this
        box.event_generate("<FocusOut>")

    def type(self, box, text):
        box.delete(0, "end")
        box.insert(0, text)
        self.leave(box)

    def press_key(self, box):
        """What a key does in the box. Tk sends keys only to a window in front, and this one stays hidden."""
        self.root.tk.call(re.search(r"\[(\S+)", box.bind("<KeyRelease>"))[1], "")

    # ---- the page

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

    def test_quest_choices_show_only_when_working_on_quests(self):
        for mode, there in (("field", False), ("quests", True)):
            self.open(mode=mode)
            for text in ("Quest givers", "Bucko Bee", "Ants", "Longest stay for a quest"):
                self.assertEqual(text in self.texts(), there, (mode, text))
            for text in ("Collect on the way", "Gather patterns", "Bees in your hive"):
                self.assertIn(text, self.texts(), mode)
            self.assertEqual("Add a field" in self.texts(), not there)

    def test_everything_new_is_off_and_looking_changes_nothing(self):
        for mode in ("field", "quests"):
            self.open(mode=mode)
            for w in self.widgets():
                if isinstance(w, tk.Checkbutton):
                    self.assertFalse(w.var.get(), w.cget("text"))
                elif type(w) is tk.Entry:
                    self.leave(w)  # tabbed through, not changed
            self.assertEqual(self.app.macro, defaults(mode=mode))
        self.saved.assert_not_called()

    def test_every_switch_writes_its_own_setting(self):
        switches = [(g, {"auto_quests": [g]}) for g in GIVERS]
        off = macro_settings.DEFAULTS["dispensers"]
        self.assertEqual([d[0] for d in DISPENSERS], list(off))
        switches += [(text, {"dispensers": {**off, key: True}}) for key, text, _note in DISPENSERS]
        switches += [("Use an Ant Pass for quests that need ants", {"ant_quests": True}),
                     ("Leave every other quest alone", {"only_listed": True})]
        self.open(mode="quests")
        for text, change in switches:
            box = self.named(text, tk.Checkbutton)[0]
            box.invoke()
            self.assertEqual(self.app.macro, defaults(mode="quests", **change), text)
            self.assertEqual(self.saved.call_args.args[0], self.app.macro)
            box.invoke()
            self.assertEqual(self.app.macro, defaults(mode="quests"), text)

    def test_givers_add_up(self):
        self.open(mode="quests")
        for giver in ("Riley Bee", "Bucko Bee"):
            self.named(giver, tk.Checkbutton)[0].invoke()
        self.assertEqual(self.app.macro["auto_quests"], ["Bucko Bee", "Riley Bee"])

    def test_the_intro_is_true_for_the_switches(self):
        def intro():
            return self.app.macro_intro_label.cget("text")
        self.open(mode="quests")
        self.assertIn("never spends anything, and never accepts or turns in quests", intro())
        self.named("Riley Bee", tk.Checkbutton)[0].invoke()
        self.assertIn("never spends anything. It turns in and accepts quests only for", intro())
        self.named("Glue", tk.Checkbutton)[0].invoke()
        self.assertNotIn("anything", intro())
        self.assertIn("only where a switch below says so", intro())
        self.app.macro_set("mode", "field")  # quest givers don't count there, the Gumdrop does
        self.assertIn("never accepts or turns in quests", intro())
        self.assertIn("only where a switch below says so", intro())
        self.app.macro_set("dispensers", dict(macro_settings.DEFAULTS["dispensers"], blueberry=True))
        self.assertIn("never spends anything, and never accepts", intro())

    def test_says_what_is_used_up_and_what_cannot_be_undone(self):
        self.open(mode="quests")
        said = " ".join(self.texts())
        for words in ("Uses up one Gumdrop", "Uses up one Ant Pass each time", "always keeps the one you have",
                      "Taking a quest can't be undone", "feeding or crafting stay for you"):
            self.assertIn(words, said)

    def test_a_finished_quest_says_who_turns_it_in(self):
        self.open(mode="quests")
        self.app.macro_event("macro_quests", [("Bucko Bee: Bee Dance", True), ("Brown Bear: Mush-Clove", False)])
        self.assertIn("finished: turn it in yourself", self.texts())
        self.named("Bucko Bee", tk.Checkbutton)[0].invoke()
        self.redrawn()
        self.assertIn("finished: it goes there to turn it in", self.texts())
        self.assertNotIn("finished: turn it in yourself", self.texts())

    # ---- fields and times

    def test_fields_in_turn(self):
        def now():
            self.assertEqual(self.app.macro["field"], self.app.macro_fields()[0])
            return self.app.macro["rotation"]
        self.open()
        self.assertEqual(now(), [])
        self.assertNotIn("Remove", self.texts())
        self.pick(self.after("Add a field", ttk.Combobox), "Rose")
        self.assertEqual(now(), ["Sunflower", "Rose"])
        self.assertEqual(self.app.macro_setup_field, "Rose")
        self.pick(self.after("Add a field", ttk.Combobox), "Pepper")
        self.assertNotIn("Rose", self.after("Add a field", ttk.Combobox).cget("values"))
        self.press("\u2191", 2)
        self.assertEqual(now(), ["Sunflower", "Pepper", "Rose"])
        self.press("\u2193", 0)
        self.assertEqual(now(), ["Pepper", "Sunflower", "Rose"])
        self.pick(self.after("1", ttk.Combobox), "Clover")
        self.assertEqual(now(), ["Clover", "Sunflower", "Rose"])
        self.assertNotIn("Rose", self.after("1", ttk.Combobox).cget("values"))
        self.press("Remove", 0)
        self.assertEqual(now(), ["Sunflower", "Rose"])
        self.press("Remove", 0)
        self.assertEqual((now(), self.app.macro["field"]), ([], "Rose"))
        self.assertNotIn("Remove", self.texts())
        self.pick(self.after("Field", ttk.Combobox), "Clover")
        self.assertEqual((now(), self.app.macro["field"]), ([], "Clover"))

    def test_all_fields_can_be_chosen(self):
        self.open(field=list(load_fields())[0], rotation=list(load_fields()))
        self.assertEqual(self.texts().count("Remove"), len(load_fields()))
        self.assertNotIn("Add a field", self.texts())

    def test_the_field_between_quests_keeps_the_others(self):
        self.open(mode="quests", field="Rose", rotation=["Rose", "Clover", "Pepper"])
        self.pick(self.after("Field in between", ttk.Combobox), "Pepper")
        self.assertEqual((self.app.macro["field"], self.app.macro["rotation"]),
                         ("Pepper", ["Pepper", "Rose", "Clover"]))
        self.pick(self.after("Field in between", ttk.Combobox), "Stump")
        self.assertEqual((self.app.macro["field"], self.app.macro["rotation"]), ("Stump", ["Stump", "Rose", "Clover"]))
        self.open(rotation=[], field="Rose")
        self.pick(self.after("Field in between", ttk.Combobox), "Stump")
        self.assertEqual((self.app.macro["field"], self.app.macro["rotation"]), ("Stump", []))

    def test_minutes_stay_in_step(self):
        own = {"pattern": "squares", "size": "L", "reps": 2, "turns": 4, "sprinkler": "Left", "distance": 3,
               "minutes": 45}
        self.open(field="Rose", rotation=["Rose", "Clover"], fields={"Rose": own})
        self.app.macro_setup_field = "Rose"
        self.app.refresh_page()
        above, below = self.after("for", tk.Entry), self.after("Minutes", tk.Entry)
        self.assertEqual((above.get(), below.get()), ("45", "45"))
        self.type(above, "12.5")
        self.assertEqual(below.get(), "12.5")
        self.assertEqual(self.app.macro["fields"]["Rose"]["minutes"], 12.5)
        self.type(below, "30")
        self.assertEqual(above.get(), "30")
        self.type(above, "")  # nothing typed: the number that counts comes back
        self.assertEqual((above.get(), below.get()), ("30", "30"))
        self.type(self.after("Repeats", tk.Entry), "5")  # and changing something else keeps it
        self.assertEqual(macro_settings.setup_for(self.app.macro, "Rose"),
                         macro_settings.FieldSetup(**{**own, "minutes": 30, "reps": 5}))
        self.assertEqual(self.after("for", tk.Entry, 1).get(), "15")  # Clover has its own
        self.assertNotIn("Clover", self.app.macro["fields"])

    def test_typing_counts_before_leaving_the_box(self):
        self.open()
        box = self.after("for", tk.Entry)
        for text, minutes in (("", None), ("0", None), ("0.", None), ("x", None), ("3", 3), ("35", 35), ("", 35)):
            box.delete(0, "end")
            box.insert(0, text)
            self.press_key(box)
            self.assertEqual(self.app.macro["fields"].get("Sunflower", {}).get("minutes"), minutes, text)
            self.assertEqual(box.get(), text)  # never changed under your hands

    def test_minutes_alone_dont_change_how_a_field_is_gathered(self):
        self.open(field="Pepper")
        self.type(self.after("for", tk.Entry), "25")
        self.assertEqual(macro_settings.setup_for(self.app.macro, "Pepper"), macro_settings.FieldSetup(minutes=25))
        self.assertFalse(is_set_up(self.app.macro, "Pepper"))
        self.app.refresh_page()
        self.assertIn(f"0 of {len(load_fields())} fields set up", self.texts())
        self.app.macro_setup_set("Pepper", "pattern", "squares")
        self.assertTrue(is_set_up(self.app.macro, "Pepper"))

    def test_longest_stay_for_a_quest(self):
        self.open(mode="quests")
        self.pick(self.after("Longest stay for a quest", ttk.Combobox), FIXED_TIME)
        self.assertEqual(self.app.macro["quest_minutes"], 10)
        self.type(self.after("Longest stay for a quest", tk.Entry), "7")
        self.assertEqual(self.app.macro["quest_minutes"], 7)
        self.pick(self.after("Longest stay for a quest", ttk.Combobox), OWN_TIME)
        self.assertIsNone(self.app.macro["quest_minutes"])

    def test_numbers_and_travel(self):
        self.open()
        self.type(self.after("Bees in your hive", tk.Entry), "37.6")
        self.assertEqual(self.app.macro["hive_bees"], 37)
        self.type(self.after("Bees in your hive", tk.Entry), "500")
        self.assertEqual((self.app.macro["hive_bees"], self.after("Bees in your hive", tk.Entry).get()), (50, "50"))
        self.type(self.after("Movespeed", tk.Entry), "31.5")
        self.assertEqual(self.app.macro["speed"], 31.5)
        self.type(self.after("Stop after", tk.Entry), "90")
        self.assertEqual(self.app.macro["minutes"], 90)
        self.pick(self.after("Travel", ttk.Combobox), "Walking")
        self.assertEqual(self.app.macro["move"], "walk")

    def test_scrolling_past_a_choice_does_not_change_it(self):
        self.open()
        for w in list(self.widgets()):
            if isinstance(w, ttk.Combobox):
                w.winfo_id()
                w.event_generate("<MouseWheel>", delta=-120)
        self.redrawn()
        self.assertEqual(self.app.macro, defaults())

    # ---- the settings file

    def test_damaged_and_older_files_still_build_the_page(self):
        older = {"mode": "quests", "field": "Rose", "quests": ["Brown Bear"], "minutes": 60, "speed": 27.0,
                 "fields": {"Rose": {"pattern": "squares", "minutes": 20.0, "drift": False}}}
        damaged = {"mode": "sideways", "field": "Atlantis", "move": "swim", "bloom_field": "Atlantis",
                   "rotation": ["Atlantis", 7, "Rose", "Rose", "Clover"],
                   "auto_quests": ["Mother Bear", None, "Bucko Bee"], "dispensers": {"glue": "yes", "robux": True},
                   "quest_minutes": "long", "hive_bees": "many", "ant_quests": 1, "speed": None, "minutes": [],
                   "fields": {"Rose": {"minutes": "x"}, "Clover": 5, "Pepper": {"size": "XXL"}, "Stump": {"reps": [1]}}}
        for name, text in (("older", json.dumps(older)), ("damaged", json.dumps(damaged)), ("not json", "{oops"),
                           ("a list", "[1, 2]")):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "settings.json"
                path.write_text(text, encoding="utf-8")
                with mock.patch("bss.macro.settings.load", lambda: REAL_LOAD(path)):
                    self.app.macro_init()
                for mode in ("field", "quests"):
                    for field in ("Rose", "Clover", "Pepper", "Stump"):
                        self.app.macro_setup_field = field
                        self.open(mode=mode)
                        self.assertIn("Start the macro", self.texts())
                self.assertEqual(self.app.macro["dispensers"], macro_settings.DEFAULTS["dispensers"])
                self.assertIs(self.app.macro["ant_quests"], False)
                self.assertIsNone(self.app.macro["quest_minutes"])
                self.assertEqual(self.app.macro["auto_quests"], ["Bucko Bee"] if name == "damaged" else [])
                self.assertEqual(self.app.macro_fields(), {"older": ["Rose"], "damaged": ["Rose", "Clover"]}.get(
                    name, ["Sunflower"]))
        # a damaged entry is replaced by one that works as soon as its time is set
        self.app.macro["fields"] = {"Pepper": {"size": "XXL"}}
        self.app.macro_setup_set("Pepper", "minutes", 9)
        self.assertEqual(macro_settings.setup_for(self.app.macro, "Pepper"), macro_settings.FieldSetup(minutes=9))

    # ---- a run

    def test_does_not_start_when_the_settings_are_not_saved(self):
        self.app.navigate("Macro")
        with mock.patch("bss.macro.settings.save", side_effect=PermissionError("in use")), \
                mock.patch("subprocess.Popen") as started:
            self.app.macro_start()
        started.assert_not_called()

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
        self.assertEqual(self.app.macro_log_label.winfo_manager(), "")
        self.app.macro_event("macro_line", "   2.7s  start     task=quests")
        self.assertIn("task=quests", self.app.macro_log_label.cget("text"))
        self.assertEqual(self.app.macro_log_label.winfo_manager(), "pack")


if __name__ == "__main__":
    unittest.main()
