"""The tracker's Macro page: it builds in both modes, every switch lands in the right setting, and nothing is
switched on by itself."""

import json
import re
import tempfile
import threading
import time
import tkinter as tk
import unittest
import uuid
from pathlib import Path
from unittest import mock

from bss.core.contracts import FakeClock
from bss.macro import settings as macro_settings
from bss.macro import bot, chart, stopping
from bss.macro.engine import load_fields
from bss.macro.memory import GAMES, items_of
from bss.macro.quests import Quest, rank
from bss.macro.session import uptime
from bss.ui.macro_page import (BEESMAS, DISPENSERS, FIXED_TIME, GIVERS, LEAVE_ALONE, LOG_LINES, LOOK_AFTER, MEMORY, NECTAR_OF,
                               NEWS, OWN_TIME, PLANTERS, VICIOUS_LEVELS, board, by_zone, move_quest, newest_chart, summary, tidy, zone)
from bss.ui.widgets import B, BERRY, GLYPH, HONEY, LEAF, MUTED, Btn, Choice, Entry, Switch, walk

REAL_LOAD, REAL_PICTURE = macro_settings.load, chart.picture
ADDRESS = "https://discord.com/api/webhooks/123456789012345678/" + "t0ken" * 12
TOKEN = "MTIz.t0ken.of_the-bot"


def defaults(**changes):
    return {**json.loads(json.dumps(macro_settings.DEFAULTS)), **changes}


def hook(**changes):
    return {**defaults()["webhook"], **changes}


def memory(*games, blacklist=()):
    return {"memory_match": {"games": {**defaults()["memory_match"]["games"], **dict.fromkeys(games, True)},
                             "blacklist": list(blacklist)}}


def planters(*slots, **changes):
    """The planters' settings with these (planter, field, leave)."""
    s = {**defaults()["planters"], **changes}
    for slot, given in zip(s["slots"], slots):
        slot.update(zip(("planter", "field", "leave"), given))
    return s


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
                  {"mode": "fruit", "fruits": ["blueberry", "sunflower_seed"]},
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

    def test_planters_and_fields_it_does_not_know(self):
        s = self.tidy(planters=planters(("Candy Planter", "Nowhere"), ("Flower Pot", "Rose"),
                                        ("Festive Planter", "Stump", True)))
        self.assertEqual(s["planters"], planters(("Candy Planter", ""), ("", "Rose"),
                                                 ("Festive Planter", "Stump", True)))

    def test_no_messages_without_a_good_address(self):
        self.assertIs(self.tidy(webhook=hook(on=True, url="https://x"))["webhook"]["on"], False)
        self.assertIs(self.tidy(webhook=hook(on=True, url=ADDRESS))["webhook"]["on"], True)

    def test_no_bot_without_a_token(self):
        for token, on in (("", False), ("half.of it", False), (TOKEN, True)):
            s = self.tidy(bot={"on": True, "token": token, "user_id": ""})
            self.assertEqual(s["bot"], {"on": on, "token": token, "user_id": ""})


class Zones(unittest.TestCase):
    def test_every_field_stands_in_its_zone(self):
        got = {}
        for f in by_zone(["Nearest", *load_fields()]):
            got.setdefault(zone(f), []).append(f)
        self.assertEqual(list(got), [None, "Start, no gate", "5 bee zone", "10 bee zone", "15 bee zone", "25 bee zone",
                                     "35 bee zone"])
        self.assertEqual(got[None], ["Nearest"])
        self.assertEqual(set(got["Start, no gate"]), {"Sunflower", "Dandelion", "Mushroom", "Blue Flower", "Clover"})
        self.assertEqual(set(got["15 bee zone"]), {"Cactus", "Pumpkin", "Pine Tree", "Rose"})
        self.assertEqual(set(got["35 bee zone"]), {"Coconut", "Pepper"})


class Summary(unittest.TestCase):
    """The sentence on the overview and its board: true for the settings, whatever they are."""

    def says(self, **changes):
        return summary(defaults(**changes))

    def does(self, part, **changes):
        return board(defaults(**changes))[part]

    def test_gathering(self):
        self.assertEqual(self.says(), "Gathers in Sunflower for 15 minutes at a time.")
        self.assertEqual(self.says(fields={"Sunflower": {"minutes": 1}}), "Gathers in Sunflower for 1 minute at a time.")
        two = {"field": "Rose", "rotation": ["Rose", "Clover"], "fields": {"Rose": {"minutes": 12.5}}}
        self.assertEqual(self.says(**two), "Gathers in Rose for 12.5 minutes and Clover for 15, in turn.")
        self.assertIn("Gathers in 17 fields in turn", self.says(field="Sunflower", rotation=list(load_fields())))
        # what only counts for quests isn't said
        self.assertEqual(self.says(quests=["Brown Bear"], only_listed=True, ant_quests=True, auto_quests=["Bucko Bee"]),
                         "Gathers in Sunflower for 15 minutes at a time.")

    def test_the_fastest_quests_first(self):
        self.its_order("tasks", "the fastest first,")
        self.assertIn("the fastest first, Bucko Bee: petals before everything else, and gathers in",
                      self.says(mode="quests", quest_order="tasks", quest_steps=[["Bucko Bee", "petals"]]))

    def its_order(self, order, first):
        only = dict(mode="quests", only_listed=True, quest_order=order)
        self.assertEqual(self.says(mode="quests", quest_order=order, quests=["Brown Bear"]),
                         f"Works on your quests, {first} and gathers in Sunflower in between.")
        self.assertIn(f"only on the 2 quests on your list, {first}", self.says(**only, quests=["a", "b"]))
        self.assertIn(f"only on the quests from Bucko Bee, {first}", self.says(**only, auto_quests=["Bucko Bee"]))
        self.assertNotIn("first", self.says(**only, quests=["Brown Bear"]) + self.says(**only))  # one, and none

    def test_quests(self):
        says = self.says
        self.says = lambda **changes: says(**{"quest_order": "list", **changes})
        self.assertEqual(self.says(mode="quests", field="Rose", rotation=["Rose", "Clover"]),
                         "Works on your quests, and gathers in Rose in between.")
        self.assertIn("the ones on your list first", self.says(mode="quests", quests=["Brown Bear"]))
        self.assertIn("Works only on Brown Bear,", self.says(mode="quests", quests=["Brown Bear"], only_listed=True))
        self.assertIn("only on the 2 quests on your list", self.says(mode="quests", quests=["a", "b"], only_listed=True))
        self.assertIn("on no quests, because your list is empty and no quest giver is switched on, and gathers in "
                      "Sunflower.", self.says(mode="quests", only_listed=True))
        on = dict(mode="quests", only_listed=True, auto_quests=["Bucko Bee", "Polar Bear"])
        self.assertEqual(self.says(**on), "Works only on the quests from Bucko Bee and Polar Bear, and gathers in "
                                          "Sunflower in between.")
        self.assertIn("only on the 2 quests on your list and the quests from Bucko Bee and Polar Bear,",
                      self.says(**on, quests=["a", "b"]))
        self.assertIn("the quests from the 6 givers you switched on,", self.says(**{**on, "auto_quests": list(GIVERS)}))

    def test_the_board(self):
        self.assertEqual(set(board(defaults(mode="quests")).values()), {""})  # nothing is on by itself
        self.assertEqual(self.does("Stump Snail", replace_snail_amulet=True), "Takes the new amulet")
        off = macro_settings.DEFAULTS["dispensers"]
        self.assertEqual(self.does("Dispensers", dispensers={d: True for d in off}),
                         "Blueberries, Strawberries, Glue, Ant Pass, Wealth Clock")
        off = macro_settings.DEFAULTS["beesmas"]
        self.assertEqual(self.does("Beesmas", beesmas={**off, "feast": True, "stockings": True}), "Stockings, Beesmas Feast")
        self.assertEqual(self.does("Beesmas", mode="quests", beesmas=dict.fromkeys(off, True)), "Quests, 9 machines")
        self.assertEqual(self.does("Beesmas", beesmas={**off, "quests": True}), "")  # it doesn't work on quests
        self.assertEqual(self.does("Memory Match", **memory("normal", "mega")), "Normal, Mega")
        off = macro_settings.DEFAULTS["vicious"]
        self.assertEqual(self.does("Vicious Bee", vicious={**off, "on": True, "every_minutes": 60}),
                         "At night, at most every 60 minutes")
        self.assertEqual(self.does("Vicious Bee", vicious={**off, "on": True, "fields": dict.fromkeys(off["fields"], False)}),
                         "No field is chosen")
        self.assertEqual(self.does("Discord", webhook=hook(on=True)), "Sends messages")
        self.assertEqual(self.does("Discord", webhook=hook(on=True), bot={**defaults()["bot"], "on": True}),
                         "Sends messages, Answers commands")

    def test_planters(self):
        mine = ("Festive Planter", "Stump", True)
        two = planters(("Candy Planter", "Pine Tree"), mine, ("Petal Planter", "Rose"), on=True)
        self.assertEqual(self.does("Planters", planters=two), "Candy Planter and Petal Planter, collected when grown")
        one = planters(("Candy Planter", "Pine Tree"), mine, ("Petal Planter", ""), on=True)
        self.assertEqual(self.does("Planters", planters={**one, "collect": False}), "Candy Planter")
        for none in ({**two, "on": False}, planters(mine, on=True)):
            self.assertEqual(self.does("Planters", planters=none), "")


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
                           ("bss.ui.app.App.apply_hotkey", {}), ("bss.ui.macro_page.cue", {}),
                           ("bss.macro.stopping.NAME", {"new": "Local\\bss_test_" + uuid.uuid4().hex}),
                           ("bss.macro.bot.ensure", {"return_value": False}), ("bss.macro.bot.stop", {}),
                           ("bss.macro.stopping.let_go", {}), ("bss.ui.macro_page.past_runs", {}),
                           ("bss.ui.macro_page.newest_run", {}),
                           ("bss.tracker.handed_in.FILE", {"new": Path(tempfile.gettempdir()) / uuid.uuid4().hex}),
                           ("bss.macro.settings.load", {"side_effect": defaults})):
            p = mock.patch(target, **kw)
            started[target] = p.start()
            cls.addClassCleanup(p.stop)
        cls.saved = started["bss.macro.settings.save"]
        cls.let_go = started["bss.macro.stopping.let_go"]
        cls.past = started["bss.ui.macro_page.past_runs"]
        cls.ensure, cls.bot_stop = started["bss.macro.bot.ensure"], started["bss.macro.bot.stop"]
        cls.past.return_value = (0.0, None)
        cls.newest = started["bss.ui.macro_page.newest_run"]
        from bss.ui.app import App
        cls.app = App(cls.root)
        cls.addClassCleanup(cls.app.hotkey.stop)

    def setUp(self):
        self.addCleanup(self.stop_ticking)
        for thread in threading.enumerate():
            if thread.name in ("past runs", "newest run"):
                thread.join(5)
        while not self.app.events.empty():
            self.app.events.get()
        self.past.return_value = (0.0, None)
        self.newest.return_value = None
        self.app.macro_init()
        self.app.navigate("Goals")
        self.app.touch("Macro")  # it was built with the settings of the test before
        self.app.macro_show_state()
        for m in (self.saved, self.ensure, self.bot_stop):
            m.reset_mock()

    def stop_ticking(self):
        if self.app.macro_tick_job is not None:
            self.root.after_cancel(self.app.macro_tick_job)
        if self.app.macro_chart_job is not None:
            self.root.after_cancel(self.app.macro_chart_job)
            self.app.macro_chart_job = None
        for job in filter(None, (self.app.macro_bot_start, self.app.macro_bot_job)):
            self.root.after_cancel(job)

    def tick(self):
        """As when its time has come: only one is ever waiting."""
        self.stop_ticking()
        self.app.macro_uptime_tick()

    # ---- finding things the way a person does: by the words on them

    def open(self, **changes):
        """The page with these settings."""
        self.app.macro.update(changes)
        if self.app.current == "Macro":
            self.app.refresh_page()
        else:
            self.app.navigate("Macro")

    def widgets(self, w=None):
        """Everything on the page: what is in the top bar with it, and every tab, open or not."""
        if w is None:
            for tab in self.app.macro_tabs():
                self.app.macro_tab_frame(tab)
            page = self.app.pages["Macro"]
            yield from self.widgets(page.tools)
            w = page
        for c in w.winfo_children():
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

    def said_how(self):
        """What the overview says about starting and stopping. Its tab is built when it is asked for."""
        self.app.macro_tab_frame("Overview")
        return self.app.macro_how_label

    def helps(self):
        """What the small marks say when the pointer rests on them."""
        return [w.macro_help for w in self.widgets() if hasattr(w, "macro_help")]

    def named(self, text, kind=tk.Widget):
        found = [w for w in self.widgets() if isinstance(w, kind) and "text" in w.keys() and w.cget("text") == text]
        self.assertTrue(found, f"nothing says {text!r}")
        return found

    def keyed(self, key):
        return next(w for w in self.widgets() if getattr(w, "macro_key", None) == key)

    def after(self, text, kind, nth=0):
        """The box right after the label with this text."""
        label = self.named(text, tk.Label)[nth]
        row = label.master.winfo_children()
        return next(w for w in row[row.index(label) + 1:] if isinstance(w, kind))

    def redrawn(self):
        """Changes that redraw the page do so a moment later."""
        for _ in range(2):  # a click first asks for the change, which then asks for the page: on a busy computer that is late
            done = tk.BooleanVar(value=False)
            self.root.after(30, lambda done=done: done.set(True))
            self.root.wait_variable(done)

    def press(self, text, nth=0):
        self.named(text, tk.Label)[nth].command()
        self.redrawn()

    def pick(self, box, value):
        self.assertIn(value, box.cget("values"))
        box.winfo_id()  # a window that was never shown gets no events before this
        box.set(value)
        box.event_generate("<<Chosen>>")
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
            for text in ("Quest givers", "Bucko Bee", "Ants and feeding", "Longest stay for a quest"):
                self.assertEqual(text in self.texts(), there, (mode, text))
            for text in ("Collect", "Planters", "How it gathers in a field", "Bees in your hive"):
                self.assertIn(text, self.texts(), mode)
            self.assertEqual("Add a field" in self.texts(), not there)

    def test_everything_new_is_off_and_looking_changes_nothing(self):
        for mode in ("field", "quests"):
            self.open(mode=mode)
            for w in self.widgets():
                if isinstance(w, tk.Checkbutton):
                    if w.cget("text") not in [name for _key, name, _text in NEWS]:  # they do nothing while it is off
                        on = w.cget("text") in ("Sprinkler in the middle of the field",  # they use nothing up
                                                "Camera looks down on the field", "Go for tokens first", "Tokens first",
                                                "Make honey only with a full backpack",
                                                "Choose by the buffs that are on", "Catch falling coconuts",
                                                "Convert the hive balloon too", "Add the chart to honey reports",
                                                "Collect them when they are grown", "Pin quests to the screen",
                                                ) or w.cget("text") in VICIOUS_LEVELS
                        self.assertEqual(w.var.get(), on, w.cget("text"))
                elif isinstance(w, Entry):
                    self.leave(w)  # tabbed through, not changed
            self.assertEqual(self.app.macro, defaults(mode=mode))
        self.saved.assert_not_called()

    def test_the_private_server(self):
        self.open()
        box = self.after("Private server link", Entry)
        self.assertEqual(str(box.cget("show")), "\u2022")
        self.assertIn("Empty: it joins a public server.", self.texts())
        link = "https://www.roblox.com/share?code=0123456789abcdef0123456789abcdef&type=Server"
        self.type(box, link)
        self.assertEqual(self.app.macro["private_server"], link)
        self.assertIn("It joins your private server.", self.texts())
        self.type(box, "https://www.roblox.com/games/1")  # not one: none is saved
        self.assertEqual(self.app.macro["private_server"], "")
        self.assertTrue(any("isn't a private server link" in t for t in self.texts()))

    def test_every_switch_writes_its_own_setting(self):
        switches = [(g, {"auto_quests": [g]}) for g in GIVERS]
        off = macro_settings.DEFAULTS["dispensers"]
        self.assertEqual([d[0] for d in DISPENSERS], list(off))
        switches += [(text, {"dispensers": {**off, key: True}}) for key, text, _note in DISPENSERS]
        off = macro_settings.DEFAULTS["beesmas"]
        self.assertEqual(["quests", *(b[0] for b in BEESMAS)], list(off))
        switches += [(text, {"beesmas": {**off, key: True}})
                     for key, text in [("quests", "Beesmas quests"), *(b[:2] for b in BEESMAS)]]
        switches += [("Use an Ant Pass for quests that need ants", {"ant_quests": True}),
                     ("Feed berries for Bucko Bee and Riley Bee", {"feed_berries": True}),
                     ("Replace the old snail amulet with the new one", {"replace_snail_amulet": True}),
                     ("Leave every other quest alone", {"only_listed": True})]
        self.open(mode="quests")
        pins = self.named("Pin quests to the screen", tk.Checkbutton)[0]
        pins.invoke()
        self.assertEqual(self.app.macro, defaults(mode="quests", pin_quests=False))
        self.assertIn("It opens the quest menu each time to read your quests.", self.texts())
        self.named("Pin quests to the screen", tk.Checkbutton)[0].invoke()
        self.assertEqual(self.app.macro, defaults(mode="quests"))
        for text, change in switches:
            box = self.named(text, tk.Checkbutton)[0]
            box.invoke()
            self.assertEqual(self.app.macro, defaults(mode="quests", **change), text)
            self.assertEqual(self.saved.call_args.args[0], self.app.macro)
            box.invoke()
            self.assertEqual(self.app.macro, defaults(mode="quests"), text)

    def test_the_hunt_for_the_vicious_bee(self):
        off = macro_settings.DEFAULTS["vicious"]
        self.open(hive_bees=25)
        self.assertTrue(any("can die in the fight" in t and "only time and the pollen in the bag" in t
                            for t in self.texts()))
        self.assertIn("With 25 bees in your hive (Settings) it leaves out Mountain Top and Pepper.", self.texts())
        for text, change in (("Hunt at night", {"on": True}),
                             ("Break off work on other quests for it", {"during_quests": True}),
                             ("Rose", {"fields": {**off["fields"], "Rose": False}})):
            box = self.named(text, tk.Checkbutton)[0]
            box.invoke()
            self.assertEqual(self.app.macro["vicious"], {**off, **change}, text)
            self.assertEqual(self.saved.call_args.args[0]["vicious"], {**off, **change}, text)
            box.invoke()
            self.assertEqual(self.app.macro["vicious"], off, text)
        self.assertEqual(macro_settings.DEFAULTS["vicious"], off)
        self.app.navigate("Macro", "Vicious Bee")
        self.assertIn("Hunt at night", self.texts())

    def planter_box(self, i, key):
        return next(w for w in self.widgets() if getattr(w, "macro_key", None) == ("planters", i, key))

    def test_planters(self):
        self.open()
        self.assertEqual(set(NECTAR_OF), set(load_fields()))
        self.named("Place planters by itself", tk.Checkbutton)[0].invoke()
        self.assertTrue([t for t in self.texts() if t.startswith("Choose a planter and a field below")])
        self.pick(self.planter_box(0, "planter"), "Candy Planter")
        self.assertIn("Choose a field, or it isn't placed.", self.texts())
        self.pick(self.planter_box(0, "field"), "Pine Tree")
        self.assertIn("Gives Comforting Nectar.", self.texts())
        self.pick(self.planter_box(1, "planter"), "Festive Planter")
        self.pick(self.planter_box(1, "leave"), LEAVE_ALONE)
        self.assertIn("Choose the field it stands in, so that the macro knows which one to leave alone.", self.texts())
        self.pick(self.planter_box(1, "field"), "Stump")
        self.named("Collect them when they are grown", tk.Checkbutton)[0].invoke()
        want = planters(("Candy Planter", "Pine Tree"), ("Festive Planter", "Stump", True), on=True, collect=False)
        self.assertEqual(self.app.macro["planters"], want)
        self.assertEqual(self.saved.call_args.args[0]["planters"], want)
        self.pick(self.planter_box(0, "planter"), "None")  # not used any more; its field stays for the next
        self.assertEqual(self.app.macro["planters"]["slots"][0], {"planter": "", "field": "Pine Tree", "leave": False})
        self.assertEqual(macro_settings.DEFAULTS["planters"], planters())

    def test_minutes_for_the_drops(self):
        self.open()
        box = self.after("Gather there for", Entry)
        self.assertEqual(box.get(), "1.5")
        for text, minutes in (("2.5", 2.5), ("0", 0), ("99", 30)):
            self.type(box, text)
            self.assertEqual(self.app.macro["planters"]["gather_minutes"], minutes)
        self.type(box, "-1")
        self.assertEqual((box.get(), self.app.macro["planters"]["gather_minutes"]), ("30", 30))

    def test_two_planters_in_one_field(self):
        def warned():
            return [t for t in self.texts() if "one planter per field" in t]
        self.open(planters=planters(("Candy Planter", "Rose"), ("Festive Planter", "Rose", True), ("", "Rose")))
        self.assertEqual(len(warned()), 1)
        self.pick(self.planter_box(0, "field"), "Clover")
        self.assertFalse(warned())

    def test_planters_that_are_used_up(self):
        def intro():
            return self.app.macro_intro_label.cget("text")
        self.open(planters=planters(("Candy Planter", "Rose"), ("Festive Planter", "Stump", True), on=True))
        self.assertIn("never spends anything", intro())
        self.pick(self.planter_box(1, "leave"), LOOK_AFTER)
        self.assertIn("only where you switched it on: a Festive Planter each time it places one", intro())
        self.assertIn("Gives Motivating Nectar. Used up by planting: it doesn't come back.", self.texts())
        self.assertEqual(len(PLANTERS), 13)

    def test_the_hive_balloon(self):
        for changes, comes_home in (({"mode": "field"}, False), ({"mode": "field", "full_bag": False}, True),
                                    ({"rotation": ["Sunflower", "Rose"]}, False),
                                    ({"mode": "quests", "rotation": []}, False)):
            self.open(**changes)
            box, = self.named("Convert the hive balloon too", tk.Checkbutton)
            self.assertTrue(box.var.get())
            said = next(t for t in self.helps() if "brings the Balloon Blessing" in t)
            self.assertEqual("over 45 minutes ago" in said, comes_home, changes)
            box.invoke()
            self.assertIs(self.app.macro["balloon"], False)
            self.assertIs(self.saved.call_args.args[0]["balloon"], False)
            box.invoke()
            self.assertIs(self.app.macro["balloon"], True)
        self.assertEqual({*self.app.MACRO_TABS, *self.app.MACRO_PARTS} - set(self.app.SECTIONS["Macro"]),
                         {"Quests"})  # so the search finds them; a page has that name already

    def test_the_players_own_order_of_work(self):
        self.open(mode="quests", quest_steps=[["Bucko Bee", "pollen"], ["Polar Bear", "mobs"]])
        self.assertTrue({"Bucko Bee: pollen", "Polar Bear: mobs"} <= {*self.texts()})
        self.pick(self.keyed(("step", "giver")), "Polar Bear")
        self.pick(self.keyed(("step", "kind")), "petals")
        self.press("Add", 0)
        self.assertEqual(self.app.macro["quest_steps"][2:], [["Polar Bear", "petals"]])
        self.keyed(("up", "Polar Bear: mobs")).command()
        self.redrawn()
        self.assertEqual(self.app.macro["quest_steps"][0], ["Polar Bear", "mobs"])
        self.assertEqual(self.saved.call_args.args[0]["quest_steps"], self.app.macro["quest_steps"])

    def test_a_full_backpack(self):
        self.open(mode="quests")
        box, = self.named("Make honey only with a full backpack", tk.Checkbutton)
        self.assertTrue(box.var.get())
        box.invoke()
        self.assertIs(self.saved.call_args.args[0]["full_bag"], False)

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
        self.assertIn("only where you switched it on", intro())
        self.app.macro_set("mode", "field")  # quest givers don't count there, the Gumdrop does
        self.assertIn("never accepts or turns in quests", intro())
        self.assertIn("only where you switched it on", intro())
        self.app.macro_set("dispensers", dict(macro_settings.DEFAULTS["dispensers"], blueberry=True))
        self.assertIn("never spends anything, and never accepts", intro())

    def test_says_what_is_used_up_and_what_cannot_be_undone(self):
        self.open(mode="quests")
        said = " ".join(self.texts() + self.helps())
        for words in ("Uses up one Gumdrop", "Uses up one Ant Pass each time", "it keeps the one you have",
                      "Taking a quest can't be undone", "feeding or crafting stay for you"):
            self.assertIn(words, said)

    def test_fastest_first(self):
        title = "Brown Bear: Solo"
        self.open(mode="quests", quests=[title], quest_order="list")
        self.named("Fastest first")[0].invoke()
        self.redrawn()
        self.assertEqual((self.app.macro["quest_order"], self.app.macro["quests"]), ("tasks", [title]))
        said = " ".join(self.texts())
        for words in ("Mobs as soon as they are back", "In between the easiest quest, pollen before petals",
                      "Your list doesn't count now", "No exceptions"):
            self.assertIn(words, said)
        self.assertIn("wait until you turn them in yourself or switch their giver on", " ".join(self.helps()))
        self.open(only_listed=True)
        self.assertTrue(any("Only what is on your list counts now, not its order." in t for t in self.texts()))

    def test_fastest_first_or_by_the_list(self):
        title, note = "Brown Bear: Solo", "Your list doesn't count now. It is kept for when you go by it again."
        self.open(mode="quests", quests=[title], quest_order="tasks")
        self.assertIn(note, self.texts())
        dimmed = self.named(title, tk.Label)[0].cget("fg")
        self.named("By my list")[0].invoke()
        self.redrawn()
        self.assertEqual(self.app.macro["quest_order"], "list")
        self.assertNotIn(note, self.texts())
        self.assertNotEqual(self.named(title, tk.Label)[0].cget("fg"), dimmed)
        self.named("Fastest first")[0].invoke()
        self.redrawn()
        self.assertEqual((self.app.macro["quest_order"], self.app.macro["quests"]), ("tasks", [title]))
        self.open(only_listed=True)
        self.assertTrue(any("Only what is on your list counts now" in t for t in self.texts()))

    def test_a_finished_quest_says_who_turns_it_in(self):
        self.open(mode="quests")
        self.app.macro_event("macro_quests", [("Bucko Bee: Bee Dance", True), ("Brown Bear: Mush-Clove", False)])
        self.assertIn("finished: turn it in yourself", self.texts())
        self.named("Bucko Bee", tk.Checkbutton)[0].invoke()
        self.redrawn()
        self.assertIn("finished: it goes there to turn it in", self.texts())
        self.assertNotIn("finished: turn it in yourself", self.texts())

    def test_what_is_done_for_a_quest_that_is_gone(self):
        """2026-12-24: the list named two quests that were handed in, and "not in your quest menu now" said nothing."""
        gone, instead = "not in your quest menu now", "the next one takes its place"
        self.open(mode="quests", quests=["Bucko Bee: Medley", "Brown Bear: Solo"], only_listed=True)
        self.assertNotIn(gone, self.texts())  # the menu wasn't read yet
        self.app.macro_event("macro_quests", [("Bucko Bee: Tour", False)])
        self.assertEqual((self.texts().count(gone), instead in self.texts()), (2, False))
        self.named("Bucko Bee", tk.Checkbutton)[0].invoke()
        self.assertEqual((self.texts().count(gone), instead in self.texts()), (1, True))

    def test_a_giver_with_two_entries(self):
        """His quest has one place on the list: the page names the one that rank gives it."""
        gone, instead = "not in your quest menu now", "the next one takes its place"
        order = ["Bucko Bee: Medley", "Brown Bear: Solo", "Bucko Bee: Bee Dance"]
        for name, said, ranked in (("Bee Dance", [gone, "", ""], ["Brown Bear: Solo", "Bucko Bee: Bee Dance"]),
                                   ("Tour", [instead, "", gone], ["Bucko Bee: Tour", "Brown Bear: Solo"])):
            menu = [Quest("Bucko Bee", name), Quest("Brown Bear", "Solo")]
            self.assertEqual([q.title for q in rank(menu, order, True, ["Bucko Bee"])], ranked)
            self.app.macro_event("macro_quests", [(q.title, False) for q in menu])
            self.open(mode="quests", quests=order, auto_quests=["Bucko Bee"], only_listed=True)
            self.assertEqual([self.after(t, tk.Label).cget("text") for t in order], said, name)

    def quests_tab(self, wide, build=None, high=1400):
        """The Quests tab (or another), laid out as wide as it gets in a window that is 308 wider. Nothing of it is shown."""
        page = tk.Frame(self.root)
        self.addCleanup(page.destroy)
        page.place(x=0, y=0, width=wide, height=high)
        self.app.macro_open = set(self.app.MACRO_PARTS)  # what is folded in has no width
        (build or self.app.macro_quests_tab)(page)
        for _ in range(3):
            for w in walk(page):
                w.winfo_id()  # a window that was never shown gets no events before this
            self.root.update()
        self.assertEqual(page.winfo_width(), wide)
        return page

    def test_the_other_tabs_fit_their_window(self):
        """With every part unfolded, and the most that can be said beside its name."""
        on = lambda key: dict.fromkeys(macro_settings.DEFAULTS[key], True)  # noqa: E731
        self.app.macro.update(mode="quests", beesmas=on("beesmas"), dispensers=on("dispensers"), **memory(*GAMES),
                              planters=planters(("The Planter of Plenty", "Mountain Top"), ("Heat-Treated Planter", "Rose"),
                                                on=True))
        for build in (self.app.macro_overview_tab, self.app.macro_gather_tab, self.app.macro_settings_tab):
            for window in (1020, 1170, 1400):
                self.assertEqual(self.cut(self.quests_tab(window - 308, build, 3000)), [], (build.__name__, window))

    def cut(self, page):
        """The words that aren't wholly to be seen, because they or a frame they are in got too little room."""
        out = []
        for w in walk(page):
            if isinstance(w, (tk.Label, tk.Checkbutton)):
                right, room, frame = w.winfo_rootx() + w.winfo_reqwidth(), w.winfo_rootx() + w.winfo_width(), w
                while frame is not page:
                    frame = frame.master
                    room = min(room, frame.winfo_rootx() + frame.winfo_width())
                if right > room or w.winfo_reqheight() > w.winfo_height():
                    out.append(str(w.cget("text")))
        return out

    def test_the_quests_tab_fits_its_window(self):
        """From the smallest window to beyond the first size, with the longest names there are."""
        self.app.macro_quests = [("Black Bear: Bamboo Boogie 2: Bamboo Boogaloo", True), ("Brown Bear: Solo", True)]
        self.app.macro.update(mode="quests", quests=[
            "Polar Bear: Strawberry Skewers", "Polar Bear: Exceptional Appetizers", "Honey Bee: Honey Hunting",
            "Science Bear: Mushroom Measurement Monotony", "Black Bear: Bamboo Boogie 2: Bamboo Boogaloo",
            "Spirit Bear: The Ways Of The Winds / The Wind And Its Way"])
        for givers in ([], ["Black Bear", "Honey Bee", "Polar Bear"]):
            self.app.macro["auto_quests"] = givers
            for window in (1020, 1166, 1170, 1200, 1250, 1300, 1315, 1316, 1320, 1400):
                self.assertEqual(self.cut(self.quests_tab(window - 308)), [], (window, givers))

    def test_memory_match(self):
        """Its switches, what they cost, and only what the chosen games can give to pick from for the blacklist."""
        self.open()
        said = " ".join(self.texts())
        for words in ("Costs 25,000 Honey.", "Costs 500,000 Honey.", "Costs 5,000,000 Honey.", "Costs 25,000,000 Honey.",
                      "Costs 100 Snowflakes.", "Every game costs what it says here, each time."):
            self.assertIn(words, said)
        self.assertNotIn("What not to match for", said)
        self.assertEqual([key for key, *_ in MEMORY if key not in GAMES], [])
        self.named("Normal", tk.Checkbutton)[0].invoke()
        self.redrawn()
        self.assertEqual(self.app.macro, defaults(**memory("normal")))
        self.assertIn("What not to match for", self.texts())
        self.assertEqual(len([w for w in self.widgets() if getattr(w, "macro_key", ("",))[0] == "leave"]),
                         len(items_of("normal")))
        intro = self.app.macro_intro_label.cget("text")
        self.assertIn("on: 25,000 Honey for each Memory Match", intro)
        self.assertNotIn("never spends honey", intro)
        for name in ("Treats", "Tickets"):
            self.named(name, tk.Checkbutton)[0].invoke()
        self.assertEqual(self.app.macro["memory_match"], memory("normal", blacklist=["ticket", "treat"])["memory_match"])
        self.assertEqual(self.saved.call_args.args[0]["memory_match"], self.app.macro["memory_match"])
        self.named("Tickets", tk.Checkbutton)[0].invoke()
        self.assertEqual(self.app.macro["memory_match"]["blacklist"], ["treat"])
        self.assertFalse([t for t in self.texts() if "Nothing is left to match for" in t])
        self.open(**memory("normal", blacklist=items_of("normal")))
        self.assertTrue([t for t in self.texts() if "Nothing is left to match for in Memory Match," in t])
        self.assertEqual(macro_settings.DEFAULTS["memory_match"]["blacklist"], [])

    def test_what_to_collect_fits_its_window(self):
        self.app.macro.update(memory(*GAMES))
        for window in (1020, 1170, 1400):
            self.assertEqual(self.cut(self.quests_tab(window - 308, self.app.macro_collect_tab, 3000)), [], window)

    def test_planters_fit_their_window(self):
        self.app.macro["planters"] = planters(
            ("The Planter of Plenty", "Mountain Top"), ("Heat-Treated Planter", "Mountain Top", True),
            ("Ticket Planter", "Blue Flower"))
        for window in (1020, 1170, 1400):
            self.assertEqual(self.cut(self.quests_tab(window - 308, self.app.macro_planters_block)), [], window)

    def test_a_note_goes_under_a_long_name(self):
        """And back behind it when it says something shorter."""
        look = {"text": "not in your quest menu now"}
        page = tk.Frame(self.root)
        self.addCleanup(page.destroy)
        page.place(x=0, y=0, width=420, height=100)
        self.app.macro_quest_name(page, "Polar Bear: Exceptional Appetizers", B(11), lambda: look)
        box, = page.winfo_children()
        name, note = box.winfo_children()

        def places():
            for _ in range(3):
                for w in walk(page):
                    w.winfo_id()
                self.root.update()
            return note.winfo_y() >= name.winfo_y() + name.winfo_height()
        self.assertIs(places(), False)
        page.place_configure(width=300)
        self.assertIs(places(), True)
        look["text"] = ""
        self.app.macro_refresh()
        self.assertIs(places(), False)
        look["text"] = "finished: turn it in yourself"
        self.app.macro_refresh()
        self.assertIs(places(), True)

    def test_leaving_the_others_alone(self):
        none = "Your list is empty and no quest giver is switched on, so it works on none."
        always = "Quests from the givers you switch on always count."
        self.open(mode="quests")
        self.assertIn(always, self.texts())
        self.named("Leave every other quest alone", tk.Checkbutton)[0].invoke()
        self.assertEqual(self.named(none)[0].cget("fg"), BERRY)
        self.named("Polar Bear", tk.Checkbutton)[0].invoke()
        self.assertNotIn(none, self.texts())
        self.assertEqual(self.named(always)[0].cget("fg"), MUTED)

    # ---- Discord

    def hook_box(self):
        return self.after("Webhook address", Entry)

    def test_discord_needs_an_address(self):
        self.open()
        switch, box = self.named("Send messages to Discord", tk.Checkbutton)[0], self.hook_box()
        switch.invoke()
        self.assertFalse(switch.var.get())
        self.assertIn("Paste the webhook address first.", self.texts())
        self.type(box, "https://example.com/hook")
        self.assertTrue(box.instate(["invalid"]))
        switch.invoke()
        self.assertFalse(switch.var.get())
        self.assertTrue(any(t.startswith("That isn't a webhook address.") for t in self.texts()))
        self.saved.assert_not_called()
        self.type(box, f" {ADDRESS} ")
        self.assertFalse(box.instate(["invalid"]))
        self.assertEqual(self.app.macro["webhook"], hook(url=ADDRESS))
        switch.invoke()
        self.assertEqual(self.app.macro["webhook"], hook(url=ADDRESS, on=True))
        self.assertEqual(self.app.macro_state("Discord")["text"], "Sends messages")
        self.type(box, ADDRESS[:60])  # half of it: none is saved, and the messages are off
        self.assertEqual(self.app.macro["webhook"], hook())
        self.assertFalse(switch.var.get())
        self.assertEqual(self.saved.call_args.args[0]["webhook"], hook())
        self.type(box, ADDRESS)  # right again: on again, as the player had it
        self.assertEqual(self.app.macro["webhook"], hook(url=ADDRESS, on=True))
        self.assertTrue(switch.var.get())

    def test_the_address_is_hidden_until_you_ask(self):
        self.open(webhook=hook(url=ADDRESS))
        box = self.hook_box()
        self.assertTrue(str(box.cget("show")))
        self.assertFalse([t for t in self.texts() if ADDRESS[-20:] in t])
        self.press("Show")
        self.assertEqual(str(box.cget("show")), "")
        self.press("Hide")
        self.assertTrue(str(box.cget("show")))
        self.saved.assert_not_called()

    def test_a_damaged_address_shows_what_is_wrong(self):
        self.app.macro.update(tidy(defaults(webhook=hook(on=True, url="https://x")), load_fields()))
        self.open()
        self.assertFalse(self.named("Send messages to Discord", tk.Checkbutton)[0].var.get())
        self.assertTrue(self.hook_box().instate(["invalid"]))
        self.saved.assert_not_called()

    def test_discord_choices(self):
        self.open()
        groups = defaults()["webhook"]["groups"]
        self.assertEqual([key for key, _name, _text in NEWS], list(groups))
        for key, name, _text in NEWS:
            # "Quests" and the like are also said elsewhere on the page
            box = next(w for w in self.named(name) if isinstance(w, tk.Checkbutton))
            box.invoke()
            self.assertEqual(self.app.macro["webhook"], hook(groups={**groups, key: not groups[key]}), name)
            box.invoke()
        self.named("Add a picture of the game", tk.Checkbutton)[0].invoke()
        self.assertTrue(any("show your name and the chat" in t for t in self.texts()))
        box = self.named("Add the chart to honey reports", tk.Checkbutton)[0]
        box.invoke()
        self.assertEqual(self.app.macro["webhook"], hook(pictures=True, chart=False))
        box.invoke()
        minutes = next(w for w in self.widgets() if getattr(w, "macro_key", None) == ("number", "report"))
        self.type(minutes, "3")  # fewer than 5: the last good one stays
        self.assertEqual(minutes.get(), "30")
        self.type(minutes, "45")
        self.assertEqual(self.app.macro["webhook"], hook(pictures=True, every_minutes=45))
        user = self.after("Your user ID", Entry)
        self.type(user, "123456789012345678")
        self.assertEqual(self.app.macro["webhook"]["ping_id"], "123456789012345678")
        self.type(user, "bee")
        self.assertTrue(user.instate(["invalid"]))
        self.assertEqual(self.app.macro["webhook"]["ping_id"], "")

    def test_the_test_message(self):
        self.open()
        with mock.patch("bss.macro.webhook.send_test") as send:
            self.press("Send a test message")
            send.assert_not_called()  # no address yet
        self.type(self.hook_box(), ADDRESS)
        threads, answer = [], threading.Event()

        def send(*_):
            threads.append(threading.current_thread())
            answer.wait(5)
            return said
        for said, colour in (("Sent. Check your channel.", LEAF), ("Couldn't reach Discord.", BERRY)):
            with mock.patch("bss.macro.webhook.send_test", side_effect=send) as sent:
                self.press("Send a test message")
                self.assertIn("Sending\u2026", self.texts())
                self.assertFalse(self.app.macro_hook_button.enabled)
                answer.set()
                for _ in range(100):  # the app's own event loop shows it
                    if self.app.macro_hook_busy:
                        self.redrawn()
                sent.assert_called_once_with(ADDRESS, "")
                answer.clear()
            self.assertEqual(self.named(said)[0].cget("fg"), colour)
            self.assertTrue(self.app.macro_hook_button.enabled)
        self.assertNotIn(threading.main_thread(), threads)
        self.app.navigate("Goals")  # the answer can come while you look at something else
        self.app.touch("Macro")
        self.app.macro_event("macro_webhook", "Sent. Check your channel.")
        self.app.navigate("Macro", "Discord")
        self.assertIn("Sent. Check your channel.", self.texts())

    # ---- the Discord bot

    def bot_box(self):
        return self.after("Bot token", Entry)

    def bot_switch(self):
        return self.named("Answer commands in Discord", tk.Checkbutton)[0]

    def test_the_bot_is_off_and_looking_changes_nothing(self):
        self.open()
        self.app.navigate("Macro", "Discord")
        self.assertFalse(self.bot_switch().var.get())
        self.leave(self.bot_box())
        self.leave(self.after("Your user ID", Entry, 1))
        self.app.macro_bot_begin()
        self.saved.assert_not_called()
        self.bot_stop.assert_not_called()
        self.assertIsNone(self.app.macro_asked)
        self.assertEqual(self.app.macro["bot"], defaults()["bot"])

    def test_the_bot_needs_a_token(self):
        self.open()
        switch, box = self.bot_switch(), self.bot_box()
        switch.invoke()
        self.assertFalse(switch.var.get())
        self.assertIn("Paste the bot's token first.", self.texts())
        self.type(box, "abc")
        self.assertTrue(box.instate(["invalid"]))
        self.saved.assert_not_called()
        self.type(box, f" Bot {TOKEN} ")
        self.assertEqual(self.app.macro["bot"], {"on": False, "token": TOKEN, "user_id": ""})
        switch.invoke()
        self.assertEqual(self.app.macro["bot"], {"on": True, "token": TOKEN, "user_id": ""})
        self.type(box, TOKEN[:8])  # half of it: none is saved, and the bot is off
        self.assertEqual(self.app.macro["bot"], defaults()["bot"])
        self.assertFalse(switch.var.get())
        self.type(box, TOKEN)  # right again: on again
        self.assertEqual(self.saved.call_args.args[0]["bot"], {"on": True, "token": TOKEN, "user_id": ""})
        self.assertEqual(self.app.macro["webhook"], hook())  # the other secret is another one

    def test_every_change_begins_the_bot_anew(self):
        with mock.patch("bss.ui.macro_page.BOT_MS", 10), mock.patch.object(self.app, "macro_bot_begin") as begin:
            self.open(bot={"on": True, "token": TOKEN, "user_id": ""})
            self.type(self.after("Your user ID", Entry, 1), "123456789012345678")
            self.assertEqual(self.app.macro["bot"]["user_id"], "123456789012345678")
            self.bot_stop.assert_called_once_with()
            self.bot_switch().invoke()
            self.redrawn()
        self.assertEqual(self.bot_stop.call_count, 2)
        begin.assert_called_once_with()  # once for both
        self.type(self.after("Your user ID", Entry, 1), "bee")
        self.assertTrue(any("Only the bot's owner can use" in t for t in self.texts()))
        self.assertEqual(self.app.macro["bot"], {"on": False, "token": TOKEN, "user_id": ""})

    def test_the_token_is_hidden(self):
        self.open(bot={"on": True, "token": TOKEN, "user_id": ""})
        box = self.bot_box()
        self.assertTrue(str(box.cget("show")))
        self.assertFalse([t for t in self.texts() if "t0ken" in t])
        self.press("Show", 1)
        self.assertEqual((str(box.cget("show")), bool(str(self.hook_box().cget("show")))), ("", True))
        self.press("Hide")
        self.assertTrue(str(box.cget("show")))
        self.saved.assert_not_called()

    def test_a_change_just_before_the_tracker_closes(self):
        """The bot had ended for it, and nothing began it again."""
        self.app.navigate("Macro", "Discord")
        self.addCleanup(self.app.macro_closing.clear)
        with mock.patch.object(self.app, "clicker"):
            self.app.macro_close()
            self.ensure.assert_not_called()
            self.app.macro_bot_set(user_id="123456789012345678")
            self.app.macro_close()
            self.ensure.assert_called_once_with(self.app.macro)
        self.app.macro_bot_ended = False

    def test_the_test_of_the_bot(self):
        link = "https://discord.com/oauth2/authorize?client_id=1"
        self.open()
        with mock.patch("bss.macro.bot.check") as check, mock.patch("webbrowser.open") as browser:
            self.press("Test the bot")
            check.assert_not_called()
            self.type(self.bot_box(), TOKEN)
            for button, said, there, colour in (("Test the bot", "It works. Now add it to your server.", link, LEAF),
                                                ("Add to your server", "It works, and it is in your server.", link,
                                                 LEAF),
                                                ("Add to your server", "Couldn't reach Discord.", None, BERRY)):
                answer = threading.Event()
                check.side_effect = lambda _token: (answer.wait(5), (said, there))[1]
                self.press(button)
                self.assertIn("Asking Discord\u2026", self.texts())
                self.assertFalse(any(b.enabled for b in self.app.macro_bot_buttons))
                answer.set()
                for _ in range(100):
                    if self.app.macro_bot_busy:
                        self.redrawn()
                check.assert_called_with(TOKEN)
                self.assertEqual(self.named(said)[0].cget("fg"), colour)
            browser.assert_called_once_with(link)
            check.side_effect = RuntimeError(TOKEN)
            self.press("Test the bot")
            for _ in range(100):
                if self.app.macro_bot_busy:
                    self.redrawn()
            self.assertIn("The bot couldn't be tested.", self.texts())
            self.assertFalse([t for t in self.texts() if TOKEN in t])

    def test_how_the_bot_is_doing(self):
        with mock.patch("bss.macro.bot.in_words") as words, mock.patch("bss.ui.macro_page.BOT_LOOK_MS", 5):
            words.return_value = ("Online as Bee.", True)
            self.open()
            self.app.navigate("Macro", "Discord")
            self.redrawn()
            words.assert_not_called()  # it is off
            self.app.macro["bot"]["on"] = True
            self.redrawn()
            self.assertEqual(self.named("Online as Bee.")[0].cget("fg"), LEAF)
            words.return_value = ("Discord doesn't accept the token.", False)
            self.redrawn()
            self.assertEqual(self.named("Discord doesn't accept the token.")[0].cget("fg"), BERRY)
            self.app.navigate("Macro", "Log")
            self.redrawn()
            self.assertIsNone(self.app.macro_bot_job)

    def test_the_bot_asks_for_a_start(self):
        """That is the start key's press, with all that belongs to it. Closing the tracker ends the asking, not
        the bot."""
        app = self.app
        self.ensure.return_value = True
        self.addCleanup(setattr, self.ensure, "return_value", False)
        app.macro_bot_begin()
        listener = app.macro_asking
        app.macro_bot_begin()
        self.assertIs(app.macro_asking, listener)  # one is enough
        self.assertTrue(stopping.stop_run(stopping.tracker_name()))
        kind, when = app.events.get(timeout=5)
        self.assertEqual((kind, type(when)), ("macro_key", float))
        self.assertFalse(stopping.is_set(stopping.tracker_name()))
        with mock.patch("subprocess.Popen", return_value=mock.Mock(stdout=iter(()), returncode=0)) as started, \
                mock.patch.object(app, "busy", False):
            app.macro_event(kind, when)
            started.assert_called_once()
            self.happen("macro_end")
        app.macro_closing.set()
        listener.join(5)
        self.assertFalse(stopping.run_is_on(stopping.tracker_name()))
        app.macro_asked = app.macro_asking = None
        self.bot_stop.assert_not_called()

    def test_every_command_is_named(self):
        self.open()
        for name, _text in bot.COMMANDS:
            self.assertTrue(any(f"/{name}" in t for t in self.texts()), name)

    # ---- fields and times

    def test_fields_in_turn(self):
        def now():
            self.assertEqual(self.app.macro["field"], self.app.macro_fields()[0])
            return self.app.macro["rotation"]
        self.open()
        self.assertEqual(now(), [])
        self.assertNotIn("Remove", self.texts())
        self.pick(self.after("Add a field", Choice), "Rose")
        self.assertEqual(now(), ["Sunflower", "Rose"])
        self.assertEqual(self.app.macro_setup_field, "Rose")
        self.pick(self.after("Add a field", Choice), "Pepper")
        self.assertNotIn("Rose", self.after("Add a field", Choice).cget("values"))
        self.press(GLYPH["up"], 2)
        self.assertEqual(now(), ["Sunflower", "Pepper", "Rose"])
        self.press(GLYPH["down"], 0)
        self.assertEqual(now(), ["Pepper", "Sunflower", "Rose"])
        self.pick(self.after("1", Choice), "Clover")
        self.assertEqual(now(), ["Clover", "Sunflower", "Rose"])
        self.assertNotIn("Rose", self.after("1", Choice).cget("values"))
        self.press("Remove", 0)
        self.assertEqual(now(), ["Sunflower", "Rose"])
        self.press("Remove", 0)
        self.assertEqual((now(), self.app.macro["field"]), ([], "Rose"))
        self.assertNotIn("Remove", self.texts())
        self.pick(self.after("Field", Choice), "Clover")
        self.assertEqual((now(), self.app.macro["field"]), ([], "Clover"))

    def test_all_fields_can_be_chosen(self):
        self.open(field=list(load_fields())[0], rotation=list(load_fields()))
        self.assertEqual(self.texts().count("Remove"), len(load_fields()))
        self.assertNotIn("Add a field", self.texts())

    def test_says_when_it_gathers_in_the_field_in_between(self):
        said = "While there is nothing to do for a quest."
        self.open(mode="field")
        self.assertNotIn(said, self.texts())
        self.open(mode="quests")
        self.assertIn(said, self.texts())

    def test_the_field_between_quests_keeps_the_others(self):
        self.open(mode="quests", field="Rose", rotation=["Rose", "Clover", "Pepper"])
        self.pick(self.after("Field in between", Choice), "Pepper")
        self.assertEqual((self.app.macro["field"], self.app.macro["rotation"]),
                         ("Pepper", ["Pepper", "Rose", "Clover"]))
        self.pick(self.after("Field in between", Choice), "Stump")
        self.assertEqual((self.app.macro["field"], self.app.macro["rotation"]), ("Stump", ["Stump", "Rose", "Clover"]))
        self.open(rotation=[], field="Rose")
        self.pick(self.after("Field in between", Choice), "Stump")
        self.assertEqual((self.app.macro["field"], self.app.macro["rotation"]), ("Stump", []))

    def test_minutes_stay_in_step(self):
        own = {"pattern": "squares", "size": "L", "reps": 2, "turns": 4, "sprinkler": "Left", "distance": 3,
               "minutes": 45}
        self.open(field="Rose", rotation=["Rose", "Clover"], fields={"Rose": own})
        self.app.macro_setup_field = "Rose"
        self.app.refresh_page()
        above, below = self.after("for", Entry), self.after("Minutes", Entry)
        self.assertEqual((above.get(), below.get()), ("45", "45"))
        self.type(above, "12.5")
        self.assertEqual(below.get(), "12.5")
        self.assertEqual(self.app.macro["fields"]["Rose"]["minutes"], 12.5)
        self.type(below, "30")
        self.assertEqual(above.get(), "30")
        self.type(above, "")  # nothing typed: the number that counts comes back
        self.assertEqual((above.get(), below.get()), ("30", "30"))
        self.type(self.after("Repeats", Entry), "5")  # and changing something else keeps it
        self.assertEqual(macro_settings.setup_for(self.app.macro, "Rose"),
                         macro_settings.FieldSetup(**{**own, "minutes": 30, "reps": 5}))
        self.assertEqual(self.after("for", tk.Entry, 1).get(), "15")  # Clover has its own
        self.assertNotIn("Clover", self.app.macro["fields"])

    def test_sprinkler_in_the_middle(self):
        own = {"pattern": "squares", "sprinkler": "Left", "distance": 3}
        self.open(field="Rose", fields={"Rose": own})
        self.app.macro_setup_field = "Rose"
        self.app.refresh_page()
        said = "Sprinkler in the middle of the field"
        switch = lambda: next(w for w in self.widgets() if getattr(w, "macro_key", None) == ("switch", said))  # noqa: E731
        self.assertTrue(switch().var.get())
        self.assertNotIn("Distance (0-10)", self.texts())  # the field's own spot doesn't count now
        switch().invoke()
        self.redrawn()
        self.assertIs(self.app.macro["sprinkler_middle"], False)
        self.assertEqual((self.after("Sprinkler", Choice).get(), self.after("Distance (0-10)", Entry).get()), ("Left", "3"))
        switch().invoke()
        self.redrawn()
        self.assertNotIn("Distance (0-10)", self.texts())
        self.assertEqual(self.app.macro["fields"]["Rose"], own)  # kept for when it is switched off again

    def test_your_sprinkler(self):
        self.open(field="Rose")
        box = self.after("Your sprinkler", Choice)
        self.assertEqual((box.get(), len(box.cget("values"))), ("Supreme Saturator", 6))
        for name, kind in (("Golden Gushers", "golden"), ("None", "none"), ("Basic Sprinkler", "basic")):
            self.pick(self.after("Your sprinkler", Choice), name)
            self.assertEqual(self.after("Your sprinkler", Choice).get(), name)
            self.assertEqual(macro_settings.sprinkler_of(self.app.macro)[1], kind)

    def test_camera_and_tokens(self):
        self.open()
        switch = lambda text: self.named(text, tk.Checkbutton)[0]  # noqa: E731
        said = lambda words: any(words in t for t in self.texts())  # noqa: E731
        self.assertEqual(self.after("Your hive's colour", Choice).get(), "Blue")
        self.pick(self.after("Your hive's colour", Choice), "Mixed")
        chosen = {"on": True, "hive": "mixed", "buffs": True, "coconuts": True}
        self.assertEqual(self.app.macro["tokens"], chosen)
        self.assertEqual(self.saved.call_args.args[0]["tokens"], chosen)
        switch("Choose by the buffs that are on").invoke()
        self.assertEqual(self.saved.call_args.args[0]["tokens"], {**chosen, "buffs": False})
        switch("Catch falling coconuts").invoke()
        chosen = {**chosen, "buffs": False, "coconuts": False}
        self.assertEqual(self.saved.call_args.args[0]["tokens"], chosen)
        switch("Go for tokens first").invoke()
        self.redrawn()
        self.assertEqual(self.app.macro["tokens"], {**chosen, "on": False})
        self.assertNotIn("Your hive's colour", self.texts())
        self.assertNotIn("Choose by the buffs that are on", self.texts())
        self.assertNotIn("Catch falling coconuts", self.texts())
        switch("Go for tokens first").invoke()
        self.redrawn()
        self.assertFalse(said("can't see tokens"))
        switch("Camera looks down on the field").invoke()
        self.redrawn()
        self.assertIs(self.app.macro["overhead"], False)
        self.assertTrue(said("can't see tokens"))
        self.assertNotIn("Go for tokens first", self.texts())
        switch("Camera looks down on the field").invoke()
        self.redrawn()
        self.assertEqual(self.app.macro, defaults(tokens=chosen))  # kept for then
        self.assertEqual(macro_settings.DEFAULTS["tokens"],
                         {"on": True, "hive": "blue", "buffs": True, "coconuts": True})

    def test_typing_counts_before_leaving_the_box(self):
        self.open()
        box = self.after("for", Entry)
        for text, minutes in (("", None), ("0", None), ("0.", None), ("x", None), ("3", 3), ("35", 35), ("", 35)):
            box.delete(0, "end")
            box.insert(0, text)
            self.press_key(box)
            self.assertEqual(self.app.macro["fields"].get("Sunflower", {}).get("minutes"), minutes, text)
            self.assertEqual(box.get(), text)  # never changed under your hands

    def test_minutes_alone_dont_change_how_a_field_is_gathered(self):
        self.open(field="Pepper")
        self.type(self.after("for", Entry), "25")
        self.assertEqual(macro_settings.setup_for(self.app.macro, "Pepper"), macro_settings.FieldSetup(minutes=25))

    def test_longest_stay_for_a_quest(self):
        self.open(mode="quests")
        self.pick(self.after("Longest stay for a quest", Choice), FIXED_TIME)
        self.assertEqual(self.app.macro["quest_minutes"], 10)
        self.type(self.after("Longest stay for a quest", Entry), "7")
        self.assertEqual(self.app.macro["quest_minutes"], 7)
        self.pick(self.after("Longest stay for a quest", Choice), OWN_TIME)
        self.assertIsNone(self.app.macro["quest_minutes"])

    def test_numbers_and_travel(self):
        self.open()
        self.type(self.after("Bees in your hive", Entry), "37.6")
        self.assertEqual(self.app.macro["hive_bees"], 37)
        self.type(self.after("Bees in your hive", Entry), "500")
        self.assertEqual((self.app.macro["hive_bees"], self.after("Bees in your hive", Entry).get()), (50, "50"))
        self.type(self.after("Movespeed", Entry), "31.5")
        self.assertEqual(self.app.macro["speed"], 31.5)
        self.pick(self.after("Travel", Choice), "Walking")
        self.assertEqual(self.app.macro["move"], "walk")

    def limit_box(self):
        found = [w for w in self.widgets() if getattr(w, "macro_key", None) == ("number", "limit")]
        return found[0] if found else None

    def test_it_runs_until_you_stop_it_unless_there_is_a_time_limit(self):
        self.open()
        switch = lambda: self.named("Stop by itself after a time", tk.Checkbutton)[0]  # noqa: E731
        how = lambda: self.said_how().cget("text")  # noqa: E731
        self.assertIsNone(self.app.macro["minutes"])
        self.assertIsNone(self.limit_box())
        self.assertIn("It runs until you stop it: ", how())
        switch().invoke()
        self.redrawn()
        self.assertEqual((self.app.macro["minutes"], self.limit_box().get()), (60, "60"))
        self.type(self.limit_box(), "90")
        self.assertEqual(self.app.macro["minutes"], 90)
        self.assertIn("It stops after 90 minutes. To stop it sooner, ", how())
        switch().invoke()
        self.redrawn()
        self.assertEqual((self.app.macro["minutes"], self.limit_box()), (None, None))
        switch().invoke()
        self.redrawn()
        self.assertEqual(self.app.macro["minutes"], 90)  # as it was

    def test_scrolling_past_a_choice_does_not_change_it(self):
        self.open()
        for w in list(self.widgets()):
            if isinstance(w, Choice):
                w.winfo_id()
                w.event_generate("<MouseWheel>", delta=-120)
        self.redrawn()
        self.assertEqual(self.app.macro, defaults())

    # ---- tabs, and what changes without building the page again

    def shown(self):
        """The tab on the page."""
        frame, = self.app.macro_box.pack_slaves()
        return next(tab for tab, f in self.app.macro_frames.items() if f is frame)

    def test_a_section_opens_its_tab(self):
        self.open(mode="quests")
        for item in (*self.app.MACRO_TABS, *self.app.MACRO_PARTS):
            self.app.navigate("Goals")
            self.app.navigate("Macro", item)
            self.assertEqual(self.shown(), self.app.MACRO_PARTS.get(item, item))
            if item in self.app.MACRO_PARTS:
                self.assertTrue(self.app.anchors["Macro"][item].winfo_exists(), item)
        self.app.macro_pick_tab("Settings")  # and it is still open when you come back
        self.app.navigate("Goals")
        self.app.navigate("Macro")
        self.assertEqual(self.shown(), "Settings")
        self.app.refresh_page()
        self.assertEqual(self.shown(), "Settings")
        self.saved.assert_not_called()

    def test_quest_sections_need_quest_mode(self):
        self.app.navigate("Macro", "Quest givers")
        self.assertEqual(self.shown(), "Overview")
        self.assertEqual(self.app.macro, defaults())  # looking for it doesn't choose it
        self.app.macro_set("mode", "quests", True)
        self.redrawn()
        self.assertIn("Quests", self.app.macro_segments.buttons)
        self.app.macro_pick_tab("Quests")
        self.app.macro_set("mode", "field", True)  # its tab goes away
        self.redrawn()
        self.assertEqual(self.shown(), "Overview")
        self.assertNotIn("Quests", self.app.macro_segments.buttons)

    def test_back_returns_to_the_tab(self):
        self.app.navigate("Macro")
        self.app.macro_show_pattern("Rose")
        self.assertEqual((self.shown(), self.after("Field", Choice, -1).get()), ("Gathering", "Rose"))
        self.app.go_back()
        self.assertEqual(self.shown(), "Overview")
        self.app.macro_pick_tab("Collect")
        self.app.navigate("Goals")
        self.app.go_back()
        self.assertEqual(self.shown(), "Collect")

    def test_the_fruit_farm(self):
        self.open(mode="fruit", rotation=["Rose", "Clover"], field="Rose")
        self.assertIn("Farms blueberries in Pine Tree.", self.texts())
        self.named("Pineapples", Switch)[0].invoke()
        self.redrawn()
        self.assertEqual(self.app.macro["fruits"], ["blueberry", "pineapple"])
        self.assertIn("Farms blueberries in Pine Tree and pineapples in Pineapple, in turn.", self.texts())
        self.assertIn("in Pineapple", self.texts())  # the Gathering tab
        self.assertNotIn("Add a field", self.texts())
        self.assertEqual((self.app.macro["field"], self.app.macro["rotation"]), ("Rose", ["Rose", "Clover"]))
        for name in ("Blueberries", "Pineapples"):  # the last one stays
            self.named(name, Switch)[0].invoke()
            self.redrawn()
        self.assertEqual(self.app.macro["fruits"], ["pineapple"])
        self.assertTrue(self.named("Pineapples", Switch)[0].var.get())

    def test_tokens_first_in_every_way_of_working(self):
        for mode, first in (("field", "The best for a blue hive"), ("quests", "What the quest needs, then the best for a"),
                            ("fruit", "Blueberries, then the best for a blue hive")):
            with self.subTest(mode):
                self.open(mode=mode, overhead=True, tokens={**defaults()["tokens"], "on": True})
                self.app.macro_tab_frame("Overview")
                self.assertTrue([t for t in self.texts() if t.startswith(first)])
                self.assertTrue([h for h in self.helps() if h.startswith("With every pattern.")])
        self.open(mode="field", overhead=False)
        switch = self.named("Tokens first", Switch)[0]
        self.assertFalse(switch.var.get())  # with a level camera it sees none
        switch.invoke()
        self.redrawn()
        self.assertTrue(self.app.macro["overhead"] and self.app.macro["tokens"]["on"])

    def test_choosing_the_mode_with_the_cards(self):
        self.open()
        for text, mode in (("Work on quests", "quests"), ("Only gather", "field"), ("Farm fruit", "fruit"),
                           ("Only gather", "field")):
            self.named(text, tk.Radiobutton)[0].invoke()
            self.redrawn()
            self.assertEqual(self.app.macro, defaults(mode=mode))
            self.assertEqual("Quest givers" in self.texts(), mode == "quests")

    def test_the_summary_follows_without_a_redraw(self):
        self.open(mode="quests", rotation=["Rose", "Clover"], field="Rose")
        said, page = self.app.macro_summary_label, self.app.pages["Macro"]
        frames = [self.app.macro_tab_frame(t) for t in self.app.macro_tabs()]
        intro = self.app.macro_intro_label
        self.named("Leave every other quest alone", tk.Checkbutton)[0].invoke()
        self.assertIn("Works on no quests", said.cget("text"))
        self.assertIn("Your list is empty and no quest giver is switched on, so it works on none.", self.texts())
        for name in ("Blueberries", "Glue", "Bucko Bee", "Use an Ant Pass for quests that need ants"):
            self.named(name, tk.Checkbutton)[0].invoke()
        said_there = [w.cget("text") for w in self.widgets(self.keyed(("board", "Dispensers"))) if isinstance(w, tk.Label)]
        self.assertEqual(said_there[-2:], ["Dispensers", "Blueberries, Glue"])
        for words in ("one Gumdrop each time", "one Ant Pass each time", "only for the quest givers you switched on: Bucko Bee."):
            self.assertIn(words, intro.cget("text"))
        self.pick(self.after("Field in between", Choice), "Clover")
        self.assertIn("gathers in Clover", said.cget("text"))
        self.assertIs(self.app.pages["Macro"], page)
        self.assertEqual([self.app.macro_tab_frame(t) for t in self.app.macro_tabs()], frames)

        self.open(mode="field")
        said = self.app.macro_summary_label
        self.type(self.after("for", Entry), "7")
        self.assertIn("Clover for 7 minutes", said.cget("text"))
        self.app.macro_setup_set("Clover", "pattern", "squares")
        self.assertIn("squares", [w.cget("text") for w in self.widgets() if isinstance(w, Btn)])

    def test_impossible_numbers_show_and_go(self):
        self.open(minutes=60)
        box = self.limit_box()
        for text, bad in (("0", True), ("x", True), ("", False), ("12", False)):
            box.delete(0, "end")
            box.insert(0, text)
            self.press_key(box)
            self.assertEqual(box.instate(["invalid"]), bad, text)
        box.insert(0, "x")
        self.leave(box)
        self.assertEqual((box.get(), box.instate(["invalid"]), self.app.macro["minutes"]), ("12", False, 12))

    def test_quests_read_while_another_page_is_open(self):
        self.open(mode="quests")
        self.app.navigate("Goals")
        self.app.macro_event("macro_quests", [("Brown Bear: Mush-Clove", False)])
        self.app.navigate("Macro", "Quests")
        self.assertIn("Brown Bear: Mush-Clove", self.texts())

    # ---- the settings file

    def test_damaged_and_older_files_still_build_the_page(self):
        older = {"mode": "quests", "field": "Rose", "quests": ["Brown Bear"], "minutes": 60, "speed": 27.0,
                 "fields": {"Rose": {"pattern": "squares", "minutes": 20.0, "drift": False}}}
        damaged = {"mode": "sideways", "field": "Atlantis", "move": "swim", "bloom_field": "Atlantis",
                   "rotation": ["Atlantis", 7, "Rose", "Rose", "Clover"],
                   "auto_quests": ["Mother Bear", None, "Bucko Bee"], "dispensers": {"glue": "yes", "robux": True},
                   "beesmas": {"feast": "yes", "robux": True},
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
                for group in ("dispensers", "beesmas"):
                    self.assertEqual(self.app.macro[group], macro_settings.DEFAULTS[group])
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

    def test_a_run_shows_and_ends(self):
        def shows(running):
            self.assertEqual(self.app.nav["Macro"].note, "On" if running else "")
            self.assertEqual(self.app.macro_button.cget("text"), "Stop the macro" if running else "Start the macro")
            how = self.said_how().cget("text")
            self.assertIn("minimise Roblox", how)
            self.assertEqual("Close Natro or pause it first" in how, not running)
        for code, end in ((0, "The macro stopped at"), (1, "The macro ended with an error at")):
            with self.subTest(code):
                self.app.navigate("Macro", "Overview")
                shows(False)
                process = mock.Mock(stdout=iter(["  1.0s  start     task=x\n", "  1.1s  haste stacks=2\n"]),
                                    returncode=code)
                process.poll.return_value = None
                with mock.patch("subprocess.Popen", return_value=process) as started:
                    self.app.macro_start()
                    self.app.macro_start()  # it runs already
                    started.assert_called_once()
                    self.assertEqual(started.call_args.args[0][1:], ["-u", "-m", "bss.macro", "run"])
                self.saved.assert_called()
                self.assertEqual(self.shown(), "Log")
                shows(True)
                self.assertEqual(self.app.nav["Macro"].tone, HONEY)
                self.app.navigate("Goals")  # the rest of it happens while you look at something else
                process.poll.return_value = code
                told = []
                while not told or told[-1][0] != "macro_end":
                    told += [t for t in [self.app.events.get(timeout=5)] if t[0] not in ("macro_uptime", "macro_chart")]
                self.assertEqual([kind for kind, _value in told], ["macro_line", "macro_end"])  # haste isn't shown
                self.assertFalse(stopping.run_is_on())
                self.assertEqual(self.let_go.called, code != 0)  # it broke off: it may have left keys down
                for kind, value in told:
                    self.app.macro_event(kind, value)
                self.app.navigate("Macro")
                self.assertEqual(self.shown(), "Log")
                shows(False)
                self.assertEqual(self.app.macro_log_label.cget("text"), "  1.0s  start     task=x")
                self.assertIn(end, self.app.macro_log_state.cget("text"))

    def start_run(self, *lines):
        process = mock.Mock(stdout=iter(lines), returncode=0)
        process.poll.return_value = None
        with mock.patch("subprocess.Popen", return_value=process):
            self.app.macro_start()
        return process

    def happen(self, *kinds):
        """Until these have come from the other threads."""
        for kind in kinds:
            told = None
            while told != kind:
                told, value = self.app.events.get(timeout=5)
                self.app.macro_event(told, value)

    def test_how_long_it_says_it_runs(self):
        for limit, said, sooner in ((None, r"Since \w+day, \d\d:\d\d\. To stop it, ", False),
                                    (90, r"Since \d\d:\d\d, until about \d\d:\d\d\. To stop it sooner, ", True),
                                    (2880, r"Since \w+day, \d\d:\d\d, until about \w+day, \d\d:\d\d\. ", True)):
            self.open(minutes=limit)
            process = self.start_run()
            self.assertRegex(self.said_how().cget("text"), "^" + said)
            process.poll.return_value = 0
            self.happen("macro_end")

    def uptimes(self):
        """What stands over the log, or None when nothing does."""
        if not self.app.macro_uptime_row.winfo_manager():
            return None
        return [w.cget("text") for w in self.app.macro_uptime_words]

    def test_the_uptime_over_the_log(self):
        app, clock = self.app, FakeClock(50)
        app.macro_uptime.now = clock.now
        self.past.return_value = (95400.0, 1800.0)
        self.open()
        self.assertIsNone(self.uptimes())  # only over the log
        app.macro_pick_tab("Log")
        self.happen("macro_uptime")
        self.assertEqual(self.uptimes(), ["Total uptime", "1d 2h 30m", "Last session", "30m"])
        self.past.reset_mock()
        process = self.start_run("      0.0s  uptime    total=1d 2h 31m, session=0m\n")
        self.assertEqual(self.uptimes(), ["Total uptime", "1d 2h 30m", "This session", "0m"])
        self.assertIsNotNone(app.macro_tick_job)
        self.happen("macro_line")
        for seconds, total, session in ((59, "1d 2h 31m", "0m"), (1, "1d 2h 32m", "1m"), (7200, "1d 4h 32m", "2h 1m")):
            clock.sleep(seconds)
            self.tick()
            self.assertEqual(self.uptimes(), ["Total uptime", total, "This session", session])
        app.macro_uptime_still()
        clock.sleep(6000)
        self.tick()
        self.assertEqual(self.uptimes()[3], "2h 1m")
        app.macro_uptime_still(False)
        app.macro_event("macro_line", "   7260.0s  uptime    total=1d 4h 33m, session=2h 2m")
        self.assertEqual(self.uptimes(), ["Total uptime", "1d 4h 33m", "This session", "2h 2m"])
        self.past.assert_not_called()  # no file is read while it runs
        app.macro_pick_tab("Settings")
        self.assertIsNone(self.uptimes())
        app.macro_pick_tab("Log")
        self.past.return_value = (102780.0, 7320.0)
        process.poll.return_value = 0
        self.happen("macro_end", "macro_uptime")
        self.assertEqual(self.uptimes(), ["Total uptime", "1d 4h 33m", "Last session", "2h 2m"])
        self.tick()
        self.assertIsNone(app.macro_tick_job)  # nothing ticks any more

    def test_the_total_when_it_starts_with_the_key(self):
        """Before the page was ever open: nothing has read the files yet."""
        self.past.return_value = (7200.0, 60.0)
        process = self.start_run()
        self.happen("macro_uptime")
        self.assertEqual(uptime(self.app.macro_uptime.read()[0]), "2h 0m")
        process.poll.return_value = 0
        self.happen("macro_end")

    def test_no_runs_yet(self):
        self.app.navigate("Macro", "Log")
        self.happen("macro_uptime")
        self.assertIsNone(self.uptimes())

    # ---- the honey chart

    def ran(self, began, result="stopped", honey=6 * 10 ** 9, **more):
        """A run's file, of two hours."""
        return {"began": began, "marks": [[0.0, began]], "result": result, "events": {"handed_in": 1},
                "handed_in": [[began + 60, "Bucko Bee", "Petals"]], "honey_gained": honey, "honey_per_hour": honey // 2,
                "measured_seconds": 7200.0, "readings": [[0.0, 10 ** 12], [7200.0, 10 ** 12 + honey]], **more}, 0

    def drawn(self):
        """What is written on the chart, laid out as wide as in the smallest window."""
        with mock.patch("bss.macro.chart.picture", side_effect=lambda *a: seen.extend(chart.layout(*a)) or REAL_PICTURE(*a)), \
                mock.patch.object(self.app.macro_chart, "winfo_width", return_value=664):
            seen = []
            self.app.macro_chart_draw()
        return [op[3] for op in seen if op[0] == "text"]

    def test_the_honey_of_the_last_session(self):
        hour = 1_800_000_000 // 3600 * 3600
        self.newest.return_value = self.ran(hour, "running")  # it was broken off: no run is on
        self.app.navigate("Macro", "Overview")
        self.happen("macro_chart")
        words = self.drawn()
        for text in ("Last session", "6.00B", "3.00B", "Quests", "Vicious", "Honey per hour"):
            self.assertIn(text, words)
        self.assertNotIn("This session", words)
        with mock.patch.object(self.app.macro_chart, "winfo_width", return_value=664):
            self.app.macro_chart_point(120)
            said = self.app.macro_chart_words.cget("text")
            self.assertRegex(said, r"^\d\d:00 to \d\d:00: 3\.00B\. Turned in: Bucko Bee: Petals$")
            self.app.macro_chart_point(3)
        self.assertIn("Point at the line", self.app.macro_chart_words.cget("text"))

    def test_the_honey_chart_reads_only_while_it_is_on_the_screen(self):
        app = self.app
        self.newest.reset_mock()
        app.navigate("Macro", "Keys")
        app.macro_tab_frame("Overview")
        self.newest.assert_not_called()
        app.macro_pick_tab("Overview")
        app.macro_chart_look()  # one at a time
        self.happen("macro_chart")
        self.newest.assert_called_once()
        self.assertIn("Nothing was counted.", self.drawn())
        self.assertIsNotNone(app.macro_chart_job)
        app.navigate("Goals")
        app.macro_chart_look()  # as when its time has come
        self.assertIsNone(app.macro_chart_job)
        self.newest.assert_called_once()
        app.navigate("Macro")  # back on the tab it was on
        self.happen("macro_chart")
        self.assertEqual(self.newest.call_count, 2)
        app.macro_event("macro_chart", None)  # its file couldn't be read just then
        self.assertIn("Nothing was counted.", self.drawn())

    def test_which_run_the_chart_shows(self):
        now = time.time()
        with mock.patch("bss.ui.macro_page.stopping.run_is_on", return_value=False) as on:
            self.newest.return_value = self.ran(now - 7200, "running")
            self.assertFalse(newest_chart()["running"])
            on.return_value = True  # in a terminal
            self.assertTrue(newest_chart()["running"])
            d = newest_chart(now)  # the tracker's own has no file yet: that one is of the run before
            self.assertEqual((d["running"], d["session"], d["quests"]), (True, None, 0))
            self.newest.return_value = self.ran(now + 1, "running")
            self.assertEqual(newest_chart(now)["session"], 6 * 10 ** 9)
            self.newest.return_value = self.ran(now - 7200)
            self.assertFalse(newest_chart()["running"])
            self.newest.return_value = None
            self.assertIsNone(newest_chart(now))

    def test_the_uptime_shows_over_the_chart_too(self):
        self.past.return_value = (95400.0, 1800.0)
        self.app.navigate("Macro", "Overview")
        self.happen("macro_uptime")
        self.assertEqual(self.uptimes(), ["Total uptime", "1d 2h 30m", "Last session", "30m"])

    def test_the_uptime_of_a_run_that_was_started_elsewhere(self):
        """The chart said this session, and the line over it the last one, with a time that stood still."""
        self.past.return_value = (95400.0, 1800.0)
        self.newest.return_value = self.ran(time.time() - 7200, "running", minutes=30)
        with mock.patch("bss.ui.macro_page.stopping.run_is_on", return_value=True):
            self.app.navigate("Macro", "Overview")
            self.happen("macro_chart")
            self.happen("macro_uptime")
            self.assertEqual(self.uptimes()[2:], ["This session", "30m"])
            self.past.return_value = (95700.0, 2100.0)
            self.newest.return_value[0]["minutes"] += 5
            self.app.macro_chart_look()
            self.happen("macro_chart")
            self.happen("macro_uptime")
            self.assertEqual(self.uptimes()[2:], ["This session", "35m"])

    def test_all_tabs_fit_in_the_smallest_window(self):
        self.open(mode="quests")
        self.assertEqual(len(self.app.macro_segments.buttons), 7)
        self.root.update_idletasks()
        self.assertLessEqual(self.app.macro_segments.winfo_reqwidth(), 1020 - 308)

    def test_parts_fold(self):
        self.open()
        self.app.navigate("Macro", "Collect")
        inside = self.named("Place planters by itself", tk.Checkbutton)[0]
        folded = lambda: not inside.master.master.winfo_manager()  # noqa: E731
        self.assertTrue(folded())
        click = lambda: self.keyed(("fold", "Planters"))._click["command"]()  # noqa: E731
        click()
        self.assertFalse(folded())
        self.app.macro_redraw()  # it stays open
        inside = self.named("Place planters by itself", tk.Checkbutton)[0]
        self.assertFalse(folded())
        click()
        self.assertTrue(folded())
        self.app.navigate("Macro", "Planters")  # the search and the overview open it
        self.assertFalse(folded())

    def test_days_of_log(self):
        self.app.navigate("Macro", "Goals")
        for i in range(LOG_LINES + 200):
            self.app.macro_event("macro_line", f"{i}")
        self.assertEqual((len(self.app.macro_log), self.app.macro_log[-1]), (LOG_LINES, str(LOG_LINES + 199)))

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
        self.app.navigate("Macro", "Log")
        self.assertEqual(self.app.macro_log_label.winfo_manager(), "")
        self.app.macro_event("macro_line", "   2.7s  start     task=quests")
        self.assertIn("task=quests", self.app.macro_log_label.cget("text"))
        self.assertEqual(self.app.macro_log_label.winfo_manager(), "pack")


if __name__ == "__main__":
    unittest.main()
