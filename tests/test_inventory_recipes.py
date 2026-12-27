"""The Inventory and Recipes pages: typing numbers with the keyboard and the mouse, filters, going to an item, and what
changes when you make more of something. Like test_shell, it runs in a program of its own on a desktop nobody sees."""

import os
import subprocess
import tempfile
import tkinter as tk
import unittest
import uuid
import sys
from pathlib import Path
from unittest import mock

from bss.tracker.data import DEFAULT_INVENTORY, ITEMS, RECIPES
from tests.test_shell import HERE, leave_the_desktop

ALONE = "BSS_INVENTORY_TESTS_ALONE"


class InAWindowNobodySees(unittest.TestCase):
    def test_everything_below(self):
        done = subprocess.run([sys.executable, "-m", "unittest", "tests.test_inventory_recipes"], cwd=HERE, text=True,
                              env={**os.environ, ALONE: "1"}, capture_output=True, encoding="utf-8", errors="replace",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(done.returncode, 0, "\n" + done.stdout + done.stderr)


def load_tests(loader, tests, _pattern):
    return loader.loadTestsFromTestCase(Pages if os.environ.get(ALONE) else InAWindowNobodySees)


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        leave_the_desktop()
        cls.root = tk.Tk()
        cls.addClassCleanup(cls.root.destroy)
        for target in ("bss.ui.app.App.save", "bss.ui.app.App.apply_hotkey", "bss.macro.settings.save",
                       "bss.macro.bot.ensure"):
            p = mock.patch(target)
            p.start()
            cls.addClassCleanup(p.stop)
        p = mock.patch("bss.tracker.handed_in.FILE", Path(tempfile.gettempdir()) / uuid.uuid4().hex)
        p.start()
        cls.addClassCleanup(p.stop)
        from bss.ui.app import App
        cls.app = App(cls.root)
        cls.addClassCleanup(cls.app.hotkey.stop)
        cls.app.wait_for_quiet = lambda: None
        cls.root.geometry("1320x860+0+0")

    def setUp(self):
        app = self.app
        app.inv.clear()
        app.inv.update({i: DEFAULT_INVENTORY.get(i, 0) for i in ITEMS}, **{"Glue": 547, "Glitter": 133, "Honey": 10**13})
        app.chosen[:] = ["Gummy Boots", "Tide Popper"]
        app.inv_query, app.inv_only_short, app.recipe_query, app.recipe_item, app.recipe_qty = "", False, "", "Glue", 1
        app.back_stack.clear()
        self.root.geometry("1320x860")
        app.navigate("Goals")
        app.touch()
        self.errors = []
        self.root.report_callback_exception = lambda kind, e, tb: self.errors.append(e)
        self.root.focus_force()
        self.wait()

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def wait(self, ms=20):
        done = tk.BooleanVar(self.root, False)
        self.root.after(ms, lambda: done.set(True))
        self.root.wait_variable(done)
        self.root.update()

    def until(self, what):
        for _ in range(100):
            if what():
                return
            self.wait()
        self.fail("it didn't happen")

    def key(self, name, widget=None, **kw):
        w = widget or self.root.focus_lastfor()
        w.event_generate(f"<KeyPress-{name}>", **kw)
        w.event_generate(f"<KeyRelease-{name}>", **kw)
        self.wait()

    def type(self, text):
        for ch in text:
            self.key({".": "period", ",": "comma", "-": "minus"}.get(ch, ch))

    def go(self, page, item=None):
        self.app.navigate(page, item)
        self.wait()

    def grid(self, item):
        return self.app.inv_rows[item]

    def editing(self):
        """The item whose box has the keyboard."""
        w = self.root.focus_lastfor()
        return next((g.editing for *_, g in self.app.inv_groups if g.editor is w), None)

    def shown(self):
        return [i for *_, g in self.app.inv_groups for i in g.shown]

    def click(self, item, dx=-20, dy=30):
        g = self.grid(item)
        left, top, w = g.cell(g.shown.index(item))
        g.event_generate("<Button-1>", x=int(left + (w + dx if dx < 0 else dx)), y=int(top + dy))
        self.wait()

    # ---- Inventory

    def test_honey_is_short_and_stays_exact(self):
        exact = 5_130_123_456_789
        self.app.inv["Honey"] = exact
        self.go("Inventory")
        g = self.grid("Honey")

        def drawn():
            return [g.itemcget(i, "text") for i in g.find_withtag(f"row{g.items.index('Honey')}") if g.type(i) == "text"]
        self.assertIn("5.13T", drawn())
        self.assertEqual((g.in_full("Honey"), g.in_full("Glue")), (f"{exact:,}", ""))
        with mock.patch.object(self.app, "schedule_save") as save:
            self.click("Honey")  # looked at, and left again
            self.assertEqual((g.editor.get(), g.in_full("Honey")), (f"{exact:,}", ""))
            self.key("Return")
            self.assertFalse(save.called)
        self.assertEqual(self.app.inv["Honey"], exact)
        self.assertIn("5.13T", drawn())
        for typed, n in (("5.2t", 52 * 10**11), ("150b", 15 * 10**10), ("1,500", 1500)):
            self.click("Honey")
            self.type(typed)
            self.key("Return")
            self.assertEqual(self.app.inv["Honey"], n)
        self.assertIn("1,500", drawn())

    def test_honey_in_the_review_of_a_scan(self):
        read = 5_140_987_654_321
        self.app.inv["Honey"] = 5_130_123_456_789
        found = [{"item": i, "value": n, "confidence": "high", "score": 0, "name_box": None, "num_box": None, "page": 0}
                 for i, n in (("Honey", read), ("Glue", 700))]
        review = self.app.review({"detections": found, "pages": [("none.png", 0)]})
        self.addCleanup(lambda: review.win.winfo_exists() and review.win.destroy())
        self.wait()
        honey = next(r for r in review.rows if r.item == "Honey")
        box = honey.line.entry
        self.assertEqual((box.get(), honey.number()), ("5.14T", read))
        honey.line.in_full()  # the keyboard comes, and goes
        self.assertEqual((box.get(), honey.number()), (f"{read:,}", read))
        honey.line.rest()
        self.assertEqual((box.get(), honey.number()), ("5.14T", read))
        honey.line.in_full()
        box.delete(0, "end")
        honey.line.rest()
        self.assertEqual(box.get(), "")
        box.insert(0, "5.2T")
        honey.line.rest()
        self.assertEqual(honey.number(), 52 * 10**11)
        box.delete(0, "end")
        box.insert(0, f"{read:,}")
        honey.line.rest()
        with mock.patch.object(self.app, "keep_scan") as keep:
            review.apply()
        self.assertEqual(keep.call_args.args[0]["Honey"], read)

    def test_typing_saves_and_enter_goes_on(self):
        self.go("Inventory")
        self.click("Glue")
        self.assertEqual(self.editing(), "Glue")
        with mock.patch.object(self.app, "schedule_save") as save:
            self.type("2.5")
            self.assertEqual(self.app.inv["Glue"], 547)  # 2.5 is no number yet, so what you had still counts
            self.type("k")
            self.assertTrue(save.called)
        self.assertEqual(self.app.inv["Glue"], 2500)
        self.key("Return")
        self.assertEqual((self.editing(), self.grid("Glue").editor.get()), ("Glitter", "133"))
        self.type("7")  # the number was chosen: typing replaces it
        self.assertEqual(self.app.inv["Glitter"], 7)
        self.key("Escape")
        self.assertEqual(self.app.inv["Glitter"], 133)

    def test_wrong_input_is_said_at_the_box(self):
        self.go("Inventory")
        self.click("Glitter")
        self.type("12x")
        g = self.grid("Glitter")
        self.assertIn("Not a number", g.wrong["Glitter"][1])
        self.key("Return")
        self.assertEqual(self.editing(), "Glitter")  # stays, so that you can put it right
        self.key("Tab")
        self.assertEqual(self.editing(), "Red Extract")
        self.assertIn("Glitter", g.wrong)
        self.assertEqual(self.app.inv["Glitter"], 133)
        self.click("Glitter")
        self.assertEqual(g.editor.get(), "12x")
        self.type("9")
        self.assertEqual((self.app.inv["Glitter"], g.wrong), (9, {}))
        self.type(".5")
        self.key("Tab")
        self.assertIn("K, M, B or T", g.wrong["Glitter"][1])

    def test_through_the_groups_with_the_keyboard(self):
        self.go("Inventory")
        first, second = self.app.inv_groups[0][-1], self.app.inv_groups[1][-1]
        first.edit(first.shown[-1])
        self.wait()
        self.key("Tab")
        self.assertIs(self.root.focus_lastfor(), second)  # the links to the recipes: one stop
        link = second.at
        self.key("Right")
        self.assertNotEqual(second.at, link)
        self.key("Tab")
        self.assertEqual(self.editing(), second.shown[0])
        self.key("Up")
        self.assertIn(self.editing(), first.shown)
        self.key("Down")
        self.assertEqual(self.editing(), second.shown[0])
        self.key("Tab", state=1)
        self.key("Tab", state=1)
        self.assertEqual(self.editing(), first.shown[-1])
        self.key("Down")
        self.assertEqual(self.editing(), second.shown[1])  # it was in the second column
        self.key("Return", state=1)
        self.key("Return", state=1)
        self.assertEqual(self.editing(), first.shown[-1])
        second.focus_force()
        self.wait()
        self.key("Return")
        self.assertEqual(self.app.state, ("Recipes", link))

    def test_every_box_once_with_enter(self):
        self.go("Inventory")
        self.app.search_inventory.focus_force()
        self.wait()
        self.key("Return")
        seen = []
        while self.editing() not in seen:
            seen.append(self.editing())
            self.key("Return")
        self.assertEqual(seen, self.shown())
        self.assertEqual(sorted(seen), sorted(ITEMS))

    def test_filters(self):
        self.go("Inventory")
        box = self.app.search_inventory
        box.focus_force()
        self.wait()
        self.type("wax")
        self.assertEqual(sorted(self.shown()), ["Caustic Wax", "Hard Wax", "Soft Wax", "Swirled Wax"])
        self.type("q")
        self.assertEqual(self.shown(), [])
        self.assertTrue(self.app.inv_empty.winfo_ismapped())
        self.key("Escape")
        self.assertEqual(len(self.shown()), len(ITEMS))
        self.app.inv_choice.pick(True)
        self.assertIn("Glitter", self.shown())
        self.assertNotIn("Glue", self.shown())
        self.click("Glitter")
        self.type("9999")
        self.assertIn("Glitter", self.shown())  # it doesn't go away under the cursor
        self.go("Inventory", "Glue")
        self.assertEqual((self.editing(), len(self.shown())), ("Glue", len(ITEMS)))
        self.assertFalse(self.app.inv_only_short)

    def test_coming_for_an_item(self):
        self.go("Recipes", "Glue")
        self.app.navigate("Inventory", "Ticket")
        self.root.update()
        g, sf = self.grid("Ticket"), self.app.inv_scroll
        self.assertEqual((self.editing(), g.marked), ("Ticket", "Ticket"))
        y = sf.place_of(g.editor) - sf.at()
        self.assertTrue(0 <= y <= sf.view.winfo_height() - 34, y)
        self.type("5")
        self.assertEqual(self.app.inv["Ticket"], 5)
        self.until(lambda: g.marked is None)

    def test_a_scan_without_or_with_the_page(self):
        self.app.set_row_value("Glue")
        self.app.drop_page("Inventory")
        self.app.inv_rows = {}
        for f in (self.app.set_row_value, self.app.update_row, self.app.highlight_row):
            f("Glue")
        self.go("Inventory", "Glue")
        self.app.inv["Glue"] = 12345
        self.app.set_row_value("Glue")
        self.assertEqual(self.grid("Glue").editor.get(), "12,345")
        self.app.refresh_page()  # while the keyboard is in it
        self.wait()
        self.assertEqual((self.editing(), self.grid("Glue").editor.get()), ("Glue", "12,345"))

    def test_columns_follow_the_window(self):
        self.go("Inventory", "Glue")
        for size, columns in (("1020x640", 1), ("1900x1000", 3), ("1320x860", 2)):
            self.root.geometry(size)
            self.until(lambda: self.grid("Glue").columns == columns)
            g = self.grid("Glue")
            self.wait()
            self.assertEqual(g.winfo_height(), -(-len(g.shown) // columns) * g.TALL)
            left, top, w = g.cell(g.shown.index("Glue"))
            self.assertAlmostEqual(g.editor.winfo_x() + g.editor.winfo_width(), left + w, delta=1)
            self.assertEqual(self.editing(), "Glue")

    def test_clicking_beside_ends_typing_and_names_open_recipes(self):
        self.go("Inventory")
        self.click("Glue")
        self.app.inv_groups[0][2].event_generate("<Button-1>", x=300, y=5)
        self.wait(150)
        self.click("Glue", dx=60, dy=20)
        self.assertEqual(self.app.state, ("Recipes", "Glue"))

    # ---- Recipes

    def steps(self):
        return [thing[0] for thing, _command in self.app.recipe_steps.lines.things]

    def recipe_shown(self):
        return [thing for *_, rows in self.app.recipe_groups for thing, _command in rows.things]

    def test_opening_recipes_and_back(self):
        self.go("Recipes")
        self.go("Recipes", "Turpentine")
        app, page = self.app, self.app.recipe_page
        rows = app.recipe_chosen_rows()
        self.assertEqual(rows.things[rows.chosen][0], "Turpentine")
        self.until(lambda: 0 <= page.side.place_of(rows) + rows.cell(rows.chosen)[1] - page.side.offset
                   <= page.side.view.winfo_height() - 50)
        app.set_qty(3)
        page.scroll.jump(90)
        self.go("Recipes", "Super Smoothie")
        self.assertEqual((app.recipe_qty, page.scroll.at(), app.recipe_name.cget("text")), (1, 0, "Super Smoothie"))
        app.go_back()
        self.wait()
        self.assertEqual((app.recipe_item, page.scroll.at()), ("Turpentine", 90))
        app.go_back()
        self.wait()
        self.assertEqual(app.recipe_item, "Glue")  # what you saw when you came
        app.go_back()
        self.assertEqual(app.current, "Goals")

    def test_how_many(self):
        self.go("Recipes", "Loaded Dice")
        app, box = self.app, self.app.recipe_stepper.entry
        box.focus_force()
        box.select_range(0, "end")
        self.wait()
        self.type("25")
        self.assertEqual(app.recipe_qty, 25)
        self.assertIs(self.root.focus_lastfor(), box)
        self.assertEqual(app.recipe_for.cget("text"), "For 25 Loaded Dice")
        self.assertEqual(self.steps()[-1], "Loaded Dice")
        self.key("Up")
        self.assertEqual(app.recipe_qty, 26)
        app.inv.update(dict.fromkeys(RECIPES["Loaded Dice"], 10**6))
        app.refresh_page()
        self.wait()
        self.assertEqual(self.steps(), ["Loaded Dice"])
        self.assertTrue(app.recipe_nothing.winfo_ismapped())

    def test_recipe_list(self):
        self.go("Recipes", "Turpentine")
        app = self.app
        app.search_recipes.focus_force()
        self.wait()
        self.type("dice")
        self.assertEqual(self.recipe_shown(), ["Field Dice", "Smooth Dice", "Loaded Dice"])
        self.key("Return")
        self.assertEqual(app.state, ("Recipes", "Field Dice"))
        self.key("Down")
        self.key("Down")
        self.key("Return")
        self.wait()
        self.assertEqual(app.state, ("Recipes", "Smooth Dice"))
        app.recipe_show_all()
        first, second = (g[2] for g in app.recipe_groups)
        self.key("Up")
        self.key("Up")
        self.key("Up")
        self.assertIs(self.root.focus_lastfor(), first)  # past the end of a group: into the other
        self.assertEqual(first.at, len(first.things) - 1)
        self.key("Down")
        self.assertIs(self.root.focus_lastfor(), second)
        self.assertEqual(second.at, 0)
        self.go("Recipes", "Glue")
        self.assertEqual((app.recipe_query, len(self.recipe_shown())), ("", len(RECIPES)))
        app.recipe_table.focus_force()
        self.wait()
        self.key("Return")
        self.wait()
        self.assertEqual(app.state, ("Inventory", "Royal Jelly"))

    def test_every_recipe_draws(self):
        for size in ("1020x640",):
            self.root.geometry(size)
            for goals in ([], ["Gummy Boots"], ["Gummyballer", "Coconut Belt", "Planter of Plenty", "Demon Mask"]):
                self.app.chosen[:] = goals
                self.app.touch()
                self.go("Goals")
                for item in ("Glue", "Turpentine") if len(goals) < 2 else RECIPES:
                    self.go("Recipes", item)
                    for w in self.app.recipe_amounts.winfo_children():
                        self.assertLessEqual(w.winfo_x() + w.winfo_reqwidth(), self.app.recipe_amounts.winfo_width())


if __name__ == "__main__":
    unittest.main()
