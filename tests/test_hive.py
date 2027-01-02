"""The Hive builder: the bees and combos in its data, which combos work, moving bees, the rating, and the page."""

import copy
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
import uuid
from collections import Counter
from pathlib import Path
from unittest import mock

from bss.tracker import hive as H
from tests.test_shell import HERE, leave_the_desktop

ALONE = "BSS_HIVE_TESTS_ALONE"


class InAWindowNobodySees(unittest.TestCase):
    def test_the_page(self):
        done = subprocess.run([sys.executable, "-m", "unittest", "tests.test_hive"], cwd=HERE, text=True,
                              env={**os.environ, ALONE: "1"}, capture_output=True, encoding="utf-8", errors="replace",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(done.returncode, 0, "\n" + done.stdout + done.stderr)


def load_tests(loader, tests, _pattern):
    cases = (Page,) if os.environ.get(ALONE) else (Data, Beequips, Combos, Moving, Rating, InAWindowNobodySees)
    return unittest.TestSuite(loader.loadTestsFromTestCase(c) for c in cases)


def hive(bees, level=10, aim="auto"):
    """bees: {slot: "tadpole", "tadpole*" (gifted) or ("tadpole*", mutation)}."""
    h = dict(H.new_hive(), level=level, aim=aim)
    for k, b in bees.items():
        name, mutation = b if isinstance(b, tuple) else (b, None)
        h["slots"][k] = H.bee(name.rstrip("*"), name.endswith("*"), mutation)
    return h


def some_hive(rng):
    h = H.new_hive()
    for k in rng.sample(range(H.SIZE), rng.randint(5, H.SIZE)):
        h["slots"][k] = H.bee(rng.choice(list(H.BEES)), rng.random() < 0.6, rng.choice((None, None, *H.MUTATIONS)))
    h["level"] = rng.randint(1, 25)
    return h


class Data(unittest.TestCase):
    def test_bees_and_combos(self):
        self.assertEqual(len(H.BEES), 46)
        self.assertEqual(len(H.COMBOS), 204)
        for name, c in H.COMBOS.items():
            self.assertIn(c.get("mutation"), (None, *H.MUTATIONS), name)
            self.assertIn(c["kind"], H.BY_KIND)
            self.assertTrue(c["effects"])
            self.assertEqual(len({(x, y) for x, y, *_ in c["bees"]}), len(c["bees"]), name)
            for x, y, b, *_g in c["bees"]:
                self.assertIn(b, H.BEES)
            self.assertTrue(H.places(name), name)

    def test_every_bee_of_a_combo_touches_another(self):
        for name, c in H.COMBOS.items():
            spots = [(x, y) for x, y, *_ in c["bees"]]
            reached, todo = {spots[0]}, [spots[0]]
            while todo:
                x, y = todo.pop()
                for dx, dy in ((0, 2), (0, -2), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                    if (x + dx, y + dy) in spots and (x + dx, y + dy) not in reached:
                        reached.add((x + dx, y + dy))
                        todo.append((x + dx, y + dy))
            self.assertEqual(len(reached), len(spots), name)

    def test_names_used_here_exist(self):
        for color in H.COLORS:
            self.assertLessEqual(set(H.WORTH[color]), set(H.COMBOS))
            self.assertLessEqual(set(H.SINGLES[color][0]), set(H.BEES))
            self.assertEqual(sum(p for *_x, p, _w in H.CORE[color]), H.MOST["core"] if color != "mixed" else 25)
        self.assertEqual(sum(H.MOST.values()), 100)

    def test_slots(self):
        self.assertEqual([H.slot_at(*H.xy(k)) for k in range(H.SIZE)], list(range(H.SIZE)))
        self.assertEqual([H.xy(0), H.xy(1), H.xy(5)], [(0, 1), (1, 0), (0, 3)])  # the 2nd column is higher
        self.assertIsNone(H.slot_at(0, 0))
        self.assertIsNone(H.slot_at(-1, 1))
        self.assertIsNone(H.slot_at(1, 20))

    def test_guide_hives_have_the_combos_they_are_named_for(self):
        """The charts were read by eye: a bee in the wrong slot would break its combo."""
        for g in H.GUIDES:
            h = H.guide(g["name"])
            self.assertEqual(set(H.active(h)), set(g["combos"]), g["name"])
            self.assertEqual(H.color_of(h), g["color"], g["name"])


class Beequips(unittest.TestCase):
    def test_data(self):
        self.assertEqual(len(H.BEEQUIPS), 41)
        for q, x in H.BEEQUIPS.items():
            self.assertTrue(1 <= x["limit"] <= 3 and 1 <= x["level"] <= 25, q)
            self.assertLessEqual(set(x.get("bees", ())), set(H.BEES))
            self.assertLessEqual(set(x.get("rarity", ())), set(H.RARITIES))
            self.assertIn(x.get("mutation"), (None, *H.MUTATIONS))
            self.assertTrue(H.who_wears(q))
        for color in H.COLORS:
            for q, many, value, bees, _look in H.WEAR[color]:
                self.assertLessEqual(many, H.BEEQUIPS[q]["limit"], q)
                for b in bees:
                    mutation = H.BEEQUIPS[q].get("mutation") or "Attack"
                    self.assertTrue(H.can_wear(H.bee(b, True, mutation), q), (color, q, b))
            self.assertGreaterEqual(sum(w[1] * w[2] for w in H.WEAR[color]), H.DRESSED[color])
            self.assertLessEqual(set(H.MUTATED[color]) - {None}, set(H.BEES))

    def test_who_can_wear_what(self):
        self.assertTrue(H.can_wear(H.bee("bear"), "pinecone"))
        self.assertFalse(H.can_wear(H.bee("tadpole"), "pinecone"))
        self.assertFalse(H.can_wear(H.bee("basic"), "pink-shades"))
        self.assertTrue(H.can_wear(H.bee("basic", True), "pink-shades"))
        self.assertTrue(H.can_wear(H.bee("looker"), "paperclip"))
        self.assertFalse(H.can_wear(H.bee("music"), "paperclip"))
        self.assertFalse(H.can_wear(H.bee("music", False, "Attack"), "bubble-light"))
        self.assertTrue(H.can_wear(H.bee("music", False, "Energy"), "bubble-light"))
        self.assertEqual(H.who_wears("thimble"), "any bee")
        self.assertEqual(H.who_wears("demon-talisman"), "mutated Demon Bee")
        self.assertEqual(H.who_wears("paperclip"), "rare or epic bees")
        self.assertEqual(H.who_wears("bang-snap"), "common, rare or epic bees")

    def test_limits(self):
        h = hive({k: "diamond*" for k in range(20)})
        for k in (0, 1):
            self.assertIsNone(H.why_not(h, k, "elf-cap"))
            h["slots"][k]["beequip"] = "elf-cap"
        self.assertIn("2 Elf Caps at most", H.why_not(h, 2, "elf-cap"))
        self.assertIsNone(H.why_not(h, 2, "elf-cap", moving=True))
        self.assertIn("empty", H.why_not(h, 30, "elf-cap"))
        for k in range(2, 15):
            h["slots"][k]["beequip"] = "thimble"
        self.assertIn("15 beequips at most", H.why_not(h, 16, "beret"))
        self.assertIsNone(H.why_not(h, 1, "beret"))  # in place of the one it wears

    def test_dressing_and_advice(self):
        rng = random.Random(4)
        for h in [H.guide(g["name"]) for g in H.GUIDES] + [some_hive(rng) for _ in range(15)]:
            bare = dict(h, slots=[s and dict(s, beequip=None) for s in h["slots"]])
            for color in H.COLORS:
                new = H.dress(bare, color)
                self.assertLessEqual(len(new), H.PLACES)
                on = copy.deepcopy(bare)
                for k, q in new.items():
                    self.assertIsNone(H.why_not(on, k, q))
                    self.assertLessEqual(H.BEEQUIPS[q]["level"], h["level"])
                    on["slots"][k]["beequip"] = q
                self.assertGreaterEqual(H.rate(on, color)["exact"], H.rate(bare, color)["exact"])
        h = H.guide("Blue, four combos")
        bare = dict(h, slots=[s and dict(s, beequip=None) for s in h["slots"]])
        tip = next(t for t in H.advice(bare) if t["text"].startswith("Beequips to get first"))
        self.assertIn("Pinecone for your Bear Bee and Bumble Bee", tip["text"])
        k = next(k for k, s in enumerate(bare["slots"]) if s["bee"] == "buoyant")
        bare["slots"][k]["beequip"] = "elf-cap"
        self.assertIn("Move the Elf Cap from your Buoyant Bee to a Diamond Bee.", [t["text"] for t in H.advice(bare)])

    def test_it_goes_where_its_bee_goes(self):
        h = copy.deepcopy(H.guide("Blue, four combos"))
        h["slots"][0], h["slots"][49] = h["slots"][49], h["slots"][0]
        new, _combos, _swaps = H.arrange(h)
        wears = [sorted((s["bee"], s["beequip"]) for s in x["slots"] if s["beequip"]) for x in (h, new)]
        self.assertEqual(*wears)
        on = hive({1: "bumble", 6: "buoyant", 7: "music"})
        on["slots"][1]["beequip"] = "pinecone"
        self.assertEqual(H.put_combo(on, "Emboldening Song")[0]["slots"][1]["beequip"], "pinecone")


class Combos(unittest.TestCase):
    def test_shape_gift_and_mutation(self):
        h = hive({1: "bumble", 6: "buoyant", 7: "music"})
        self.assertEqual(H.active(h), {"Emboldening Song": (1, 6, 7)})
        self.assertEqual(H.active(hive({1: "bumble", 6: "buoyant", 5: "music"})), {})  # mirrored
        ready = {k: (b + "*", "Energy") for k, b in {5: "stubborn", 10: "tadpole", 16: "music"}.items()}
        self.assertEqual(list(H.active(hive(ready))), ["Hyper Pop"])
        for spoiled in ("music", ("music*", None), ("music", "Energy"), ("music*", "Attack")):
            self.assertEqual(H.active(hive({**ready, 16: spoiled})), {})
        self.assertEqual([n for n, _s in H.standing(hive({**ready, 16: "music"}), ready=False)], ["Hyper Pop"])

    def test_a_bee_counts_once_and_a_combo_too(self):
        one = {1: "bumble", 6: "buoyant", 7: "music"}
        two = {16: "bumble", 21: "buoyant", 22: "music"}
        self.assertEqual(len(H.active(hive({**one, **two}))), 1)
        rng = random.Random(3)
        for _ in range(60):
            slots = [k for ks in H.active(some_hive(rng)).values() for k in ks]
            self.assertEqual(len(slots), len(set(slots)))

    def test_many_of_one_kind_is_quick(self):
        for b in ("honey", "lion", "basic", "music"):
            h = hive({k: b + "*" for k in range(50)})
            self.assertLessEqual(len(H.active(h)), 3)
            H.advice(h)

    def test_put_a_combo_in(self):
        rng = random.Random(5)
        for name in H.COMBOS:
            new, slots = H.put_combo(some_hive(rng), name)
            self.assertIn(name, [n for n, _s in H.standing(new)], name)
            self.assertEqual(len(slots), len(H.COMBOS[name]["bees"]))
        h = H.guide("Blue, four combos")
        new, _slots = H.put_combo(h, "Floating Wish")
        self.assertEqual(set(H.active(new)), {*H.active(h), "Floating Wish"})  # none of the others is broken


class Moving(unittest.TestCase):
    def check(self, h):
        before = copy.deepcopy(h)
        better = H.arrange(h)
        self.assertEqual(h, before)
        if better is None:
            return False
        new, combos, swaps = better
        kinds = [Counter((s["bee"], s["gifted"], s["mutation"]) for s in x["slots"] if s) for x in (h, new)]
        self.assertEqual(*kinds)
        self.assertEqual(H.filled(h), H.filled(new))
        color = H.color_of(h)
        self.assertEqual(combos, H.active(new, color))
        self.assertGreater(sum(H.worth(c, color) for c in combos), sum(H.worth(c, color) for c in H.active(h, color)))
        slots = list(h["slots"])
        for a, b in swaps:  # doing what it says leads there
            slots[a], slots[b] = slots[b], slots[a]
        self.assertEqual(slots, new["slots"])
        self.assertLess(len(swaps), len(H.filled(h)))
        return True

    def test_bees_only_change_places(self):
        rng = random.Random(8)
        self.assertGreater(sum(self.check(some_hive(rng)) for _ in range(40)), 15)

    def test_two_swapped_bees_go_back(self):
        h = copy.deepcopy(H.guide("Blue, four combos"))
        s = h["slots"]
        s[0], s[49] = s[49], s[0]
        self.assertNotIn("Hyper Pop", H.active(h))
        new, combos, swaps = H.arrange(h)
        self.assertEqual(set(combos), set(H.active(H.guide("Blue, four combos"))))
        self.assertLessEqual(len(swaps), 2)

    def test_nothing_to_move(self):
        self.assertIsNone(H.arrange(H.new_hive()))
        self.assertIsNone(H.arrange(H.guide("Red, seven combos")))


class Rating(unittest.TestCase):
    def test_bounds(self):
        empty = H.rate(H.new_hive())
        self.assertEqual(empty["total"], 0)
        rng = random.Random(1)
        for _ in range(60):
            h = some_hive(rng)
            for color in H.COLORS:
                r = H.rate(h, color)
                self.assertTrue(0 <= r["total"] <= 100)
                for key, points in r["parts"].items():
                    self.assertTrue(-1e-9 <= points <= H.MOST[key] + 1e-9, (key, points))

    def test_guide_hives_get_better_with_the_game(self):
        total = {g["name"]: H.rate(H.guide(g["name"]))["total"] for g in H.GUIDES}
        for way in (("Early blue, 35 bees", "Blue before the mythics", "Blue, level 15", "Blue, middle of the game",
                     "Blue, level 18 to 20", "Blue, four combos"),
                    ("Early red, 45 bees", "First full red hive", "Red, six combos"),
                    ("Mixed, 25 bees", "Mixed, 35 bees", "Mixed, 45 bees")):
            scores = [total[n] for n in way]
            self.assertEqual(scores, sorted(set(scores)), way)
        for best in ("Blue, four combos", "Red, six combos", "Red, seven combos", "White, seven combos"):
            self.assertGreaterEqual(total[best], 98)

    def test_every_hive_can_be_rated_as_every_colour(self):
        blue = H.guide("Blue, four combos")
        self.assertLess(H.rate(blue, "red")["total"], H.rate(blue, "blue")["total"] - 20)
        for aim in H.COLORS:
            self.assertEqual(H.rate(dict(blue, aim=aim))["color"], aim)

    def test_better_bees_never_cost_points(self):
        for g in H.GUIDES:
            h = H.guide(g["name"])
            now = H.rate(h)["exact"]
            self.assertGreaterEqual(H.rate(dict(h, level=h["level"] + 1))["exact"], now)
            k = next((k for k in H.filled(h) if not h["slots"][k]["gifted"]), None)
            if k is not None:
                self.assertGreater(H.rate(H._with(h, {k: dict(h["slots"][k], gifted=True)}), g["color"])["exact"], now)

    def test_advice(self):
        rng = random.Random(2)
        for h in [H.guide(g["name"]) for g in H.GUIDES] + [some_hive(rng) for _ in range(25)]:
            for color in H.COLORS:
                tips = H.advice(h, color)
                gains = [t["gain"] for t in tips if t["gain"]]
                self.assertEqual(gains, sorted(gains, reverse=True))
                self.assertTrue(tips)
                for t in tips:
                    self.assertGreaterEqual(t["gain"], 0)
                    self.assertEqual(t["text"][-1], ".")
                    self.assertNotIn("  ", t["text"])
        self.assertIn("Put your bees in the hive", H.advice(H.new_hive())[0]["text"])

    def test_advice_names_what_is_missing(self):
        h = copy.deepcopy(H.guide("Blue, four combos"))
        for k, s in enumerate(h["slots"]):
            if s["bee"] == "tadpole" and k != 5:
                h["slots"][k] = H.bee("bomber")
        text = " ".join(t["text"] for t in H.advice(h))
        self.assertIn("5 more Tadpole Bees", text)
        self.assertIn("Replace 5 Bomber Bees", text)
        h = H.guide("Blue, level 15")
        self.assertIn("Emboldening Song", next(t for t in H.advice(h) if t["do"] == "arrange")["text"])

    def test_a_bee_is_offered_once_and_not_if_a_combo_needs_it(self):
        bees = ["buoyant*"] * 8 + ["tadpole"] * 4 + ["bubble"] * 6 + ["diamond"] * 4 + ["music*"] * 4 + ["baby"] * 4
        bees += ["bumble*", "cool*", "bucko*", "frosty", "demon"] * 2 + ["ninja", "stubborn", "looker", "commander", "shocked"]
        bees += ["bear*", "tabby", "puppy", "festive", "vicious"]
        h = hive(dict(enumerate(bees)), 14)
        tips = [t["text"] for t in H.advice(h)]
        self.assertIn("True Blue", tips[0])
        offered = " ".join(t.split("Replace ")[1] for t in tips if "Replace " in t)
        self.assertIn("6 more Buoyant Bees", " ".join(tips))
        self.assertEqual(offered.count("Frosty"), 1, offered)
        self.assertIn("1 Frosty Bee", offered)  # the other one is for True Blue

    def test_arranging_brings_what_it_says(self):
        h = H.guide("Blue, level 15")
        tip = next(t for t in H.advice(h) if t["do"] == "arrange")
        self.assertAlmostEqual(H.rate(H.arrange(h)[0])["exact"] - H.rate(h)["exact"], tip["gain"], delta=0.06)

    def test_saved(self):
        h = H.guide("Red, six combos")
        self.assertEqual(sum(map(len, H.worn(h).values())), 13)
        again = H.checked(json.loads(json.dumps(h)))
        self.assertEqual(again["slots"], h["slots"])
        self.assertEqual(again["level"], h["level"])
        for broken in (None, [], 5, {"slots": 3}, {"slots": [1, None, {"bee": "nobody"}, {"bee": ["x"]}], "level": "9"},
                       {"level": True, "aim": []}):
            self.assertEqual(H.checked(broken), H.new_hive())
        old = json.loads(json.dumps(h))  # a file from before beequips
        for s in old["slots"]:
            del s["beequip"]
        self.assertEqual(H.checked(old)["slots"], [dict(s, beequip=None) for s in h["slots"]])
        wrong = H.checked({"slots": [{"bee": "shy", "beequip": q} for q in ("pinecone", ["x"], "nothing", *["thimble"] * 5)]})
        self.assertEqual([s["beequip"] for s in wrong["slots"] if s], [None] * 3 + ["thimble"] * 3 + [None] * 2)
        odd = H.checked({"slots": [{"bee": "shy", "gifted": 1, "mutation": "Tall"}] * 70, "level": 99, "aim": "red"})
        self.assertEqual(odd["slots"], [H.bee("shy")] * 50)
        self.assertEqual((odd["level"], odd["aim"]), (25, "red"))


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        leave_the_desktop()
        cls.folder = Path(tempfile.mkdtemp())
        cls.root = tk.Tk()
        cls.addClassCleanup(cls.root.destroy)
        for target in ("bss.ui.app.App.apply_hotkey", "bss.macro.settings.save", "bss.macro.bot.ensure"):
            p = mock.patch(target)
            p.start()
            cls.addClassCleanup(p.stop)
        for target, value in (("bss.tracker.handed_in.FILE", cls.folder / uuid.uuid4().hex),
                              ("bss.ui.app.SAVE_FILE", cls.folder / "progress.json")):
            p = mock.patch(target, value)
            p.start()
            cls.addClassCleanup(p.stop)
        from bss.ui.app import App
        cls.app = App(cls.root)
        cls.addClassCleanup(cls.app.hotkey.stop)
        cls.app.wait_for_quiet = lambda: None

    def setUp(self):
        app = self.app
        self.errors = []
        self.root.report_callback_exception = lambda kind, e, tb: self.errors.append(e)
        self.root.geometry("1320x860+0+0")
        app.hive.update(H.new_hive())
        app.hive_past, app.hive_tool, app.hive_bee, app.hive_query, app.hive_all = [], "put", "basic", "", False
        app.hive_moves, app.hive_note = (), ""
        app.stale.add("Hive builder")
        app.navigate("Goals")
        app.navigate("Hive builder")
        self.root.update()

    def tearDown(self):
        self.root.update()
        self.assertEqual(self.errors, [])

    def carry(self, widget, x, y, slot, beside=False):
        """Drag what is at x, y in a widget to the middle of a slot, or to beside the comb."""
        from bss.ui.pages.hive_builder import HIGH, WIDE, corner
        comb = self.app.hive_comb
        to_x, to_y = (-40, 200) if beside else (v + d // 2 for v, d in zip(corner(slot), (WIDE, HIGH)))
        to_x += comb.winfo_rootx() - widget.winfo_rootx()
        to_y += comb.winfo_rooty() - widget.winfo_rooty()
        widget.event_generate("<Button-1>", x=x, y=y)
        self.root.update()
        for x, y in (((x + to_x) // 2 + 20, (y + to_y) // 2), (to_x, to_y)):
            widget.event_generate("<B1-Motion>", x=x, y=y)
        self.assertIsNotNone(self.app.hive_carry.ghost)
        return lambda: (widget.event_generate("<ButtonRelease-1>", x=to_x, y=to_y), self.root.update(),
                        self.assertIsNone(self.app.hive_carry.ghost))

    def from_slot(self, slot, to, beside=False):
        from bss.ui.pages.hive_builder import HIGH, WIDE, corner
        x, y = corner(slot)
        return self.carry(self.app.hive_comb, x + WIDE // 2, y + HIGH // 2, to, beside)

    def from_tray(self, tray, thing, to):
        x, y, _w = tray.boxes[thing]
        return self.carry(tray, x + 15, y + 15, to)

    def click(self, *slots, button=1):
        """Press on the first slot, drag over the others, let go."""
        from bss.ui.pages.hive_builder import HIGH, WIDE, corner
        comb = self.app.hive_comb
        for i, k in enumerate(slots):
            x, y = corner(k)
            comb.event_generate(f"<Button-{button}>" if i == 0 else f"<B{button}-Motion>", x=x + WIDE // 2, y=y + HIGH // 2)
        comb.event_generate(f"<ButtonRelease-{button}>", x=x + WIDE // 2, y=y + HIGH // 2)
        self.root.update()

    def bees(self):
        return {k: s["bee"] for k, s in enumerate(self.app.hive["slots"]) if s}

    def words(self, box):
        from bss.ui.widgets import walk
        return " | ".join(str(w["text"]) for w in walk(box) if "text" in w.keys())

    def test_dragging_bees(self):
        app, slots = self.app, self.app.hive["slots"]
        self.from_tray(app.hive_basket, "tadpole", 12)()
        self.from_tray(app.hive_basket, "music", 13)()
        self.assertEqual(self.bees(), {12: "tadpole", 13: "music"})
        self.assertEqual(app.hive_bee, "music")
        slots[12].update(gifted=True, mutation="Energy")
        self.from_slot(12, 13)()  # onto another bee: they change places
        self.assertEqual(slots[13], H.bee("tadpole", True, "Energy"))
        self.assertEqual(slots[12], H.bee("music"))
        self.from_slot(12, 30)()
        self.assertEqual(self.bees(), {13: "tadpole", 30: "music"})
        self.from_slot(30, 30)()  # back where it came from
        self.assertEqual(self.bees(), {13: "tadpole", 30: "music"})
        self.from_slot(30, None, beside=True)()
        self.assertEqual(self.bees(), {13: "tadpole"})
        app.hive_back()
        self.assertEqual(self.bees(), {13: "tadpole", 30: "music"})
        end = self.from_slot(30, 31)
        app.hive_comb.event_generate("<Escape>")
        end()
        self.assertEqual(self.bees(), {13: "tadpole", 30: "music"})
        self.root.update()

    def test_the_trays_name_what_the_pointer_is_on(self):
        app, tray = self.app, self.app.hive_basket

        def said(tray):
            return " ".join(tray.itemcget(i, "text") for i in tray.find_withtag("name"))
        self.assertIn("Basic Bee, common", said(tray))
        x, y, _w = tray.boxes["tadpole"]
        tray.event_generate("<Motion>", x=x + 36, y=y + 25)
        self.assertIn("Tadpole Bee, mythic", said(tray))
        self.assertIsNone(tray.thing_at(x + 1, y + 1))  # the corner beside the slanted side is not its own
        tray.event_generate("<Leave>")
        self.assertIn("Basic Bee, common", said(tray))
        self.assertEqual(set(tray.boxes), set(H.BEES))
        for b, (x, y, _w) in tray.boxes.items():  # they fit into each other, and none lies on another
            self.assertEqual(tray.thing_at(x + 36, y + 25), b)
            self.assertLessEqual(x + tray.W, tray.winfo_width())
        self.from_tray(tray, "tadpole", 3)()
        app.hive_refresh()
        self.assertIn("1 in your hive", said(tray))
        app.hive_set_tool("wear")
        self.root.update()
        app.hive_beequips.choose("pinecone")
        self.assertIn("at most 2 in a hive", said(app.hive_beequips))

    def test_dragging_beequips(self):
        app, slots = self.app, self.app.hive["slots"]
        app.hive_set_tool("wear")
        slots[6], slots[7], slots[8] = H.bee("bear"), H.bee("buoyant", True), H.bee("frosty", True)
        app.hive_refresh()
        self.root.update()
        self.assertEqual(app.hive_beequips.groups[0][0], "Good for a blue hive")
        self.from_tray(app.hive_beequips, "pinecone", 6)()
        self.assertEqual(slots[6]["beequip"], "pinecone")
        self.from_tray(app.hive_beequips, "pinecone", 7)()
        self.assertIsNone(slots[7]["beequip"])
        self.assertIn("Pinecone is for Bumble, Stubborn", app.hive_say["text"])
        self.from_tray(app.hive_beequips, "elf-cap", 8)()
        self.from_slot(6, 8)()  # both can wear the other's
        self.assertEqual([slots[k]["beequip"] for k in (6, 8)], ["elf-cap", "pinecone"])
        self.from_slot(6, 7)()
        self.assertEqual([slots[k]["beequip"] for k in (6, 7)], [None, "elf-cap"])
        self.from_slot(8, None, beside=True)()
        self.assertEqual(H.worn(app.hive), {"elf-cap": [7]})
        self.assertEqual(len(self.bees()), 3)
        app.hive_choose_beequip("beret")
        self.click(7)
        self.assertEqual(slots[7]["beequip"], "beret")
        self.click(7)
        self.assertIsNone(slots[7]["beequip"])
        app.hive_choose_beequip("smiley-sticker")
        self.click(7)
        app.hive_set_tool("gift")
        self.click(7)  # not gifted any more: it can't wear that
        self.assertEqual(slots[7], H.bee("buoyant"))
        self.assertIn("came off", app.hive_say["text"])

    def test_put_gift_mutate_and_take_out(self):
        app = self.app
        app.hive_choose("tadpole")
        self.click(1, 6, 11)
        self.assertEqual(self.bees(), {1: "tadpole", 6: "tadpole", 11: "tadpole"})
        app.hive_tools.pick("gift")
        self.click(1, 6)
        self.assertEqual([app.hive["slots"][k]["gifted"] for k in (1, 6, 11)], [True, True, False])
        self.click(6)
        self.assertFalse(app.hive["slots"][6]["gifted"])
        app.hive_tools.pick("mutate")
        app.hive_set_mutation("Energy")
        self.click(1)
        self.click(0)  # an empty slot stays empty
        self.assertEqual(app.hive["slots"][1]["mutation"], "Energy")
        app.hive_tools.pick("out")
        self.click(1)
        self.assertEqual(self.bees(), {6: "tadpole", 11: "tadpole"})
        app.hive_tools.pick("put")
        self.click(6, button=3)
        self.assertEqual(self.bees(), {11: "tadpole"})

    def test_undo(self):
        app = self.app
        app.hive_choose("honey")
        self.click(3, 8, 13)
        self.click(20)
        app.hive_back()
        self.assertEqual(list(self.bees()), [3, 8, 13])
        app.hive_back()
        self.assertEqual(self.bees(), {})
        app.hive_back()  # nothing left: nothing happens
        app.hive_open_guide("White, seven combos")
        app.hive_refresh()
        self.assertEqual(app.hive_total["text"], "100")
        app.hive_back()
        self.assertEqual(self.bees(), {})
        self.assertEqual(app.hive["level"], 1)

    def test_keyboard(self):
        comb = self.app.hive_comb
        comb.focus_force()
        self.root.update()
        for key in ("<Right>", "<Down>", "<Return>", "<Left>", "<Return>"):
            comb.event_generate(key)
        self.assertEqual(len(self.bees()), 2)
        self.assertEqual(self.bees()[6], "basic")
        comb.event_generate("<Delete>")
        self.assertEqual(list(self.bees()), [6])

    def test_rating_advice_and_moving(self):
        app = self.app
        app.hive_open_guide("Blue, level 15")
        app.hive_refresh()
        self.assertEqual(app.hive_total["text"], "72")
        self.assertIn("Move them", self.words(app.hive_advice))
        app.hive_arrange()
        app.hive_refresh()
        self.assertGreater(int(app.hive_total["text"]), 76)
        self.assertIn("Swap these in the game", self.words(app.hive_advice))
        self.assertTrue(app.hive_comb.rims)
        app.hive_set_aim("red")
        app.hive_refresh()
        self.assertIn("Red hive", app.hive_kind["text"])

    def test_combos_list(self):
        app = self.app
        app.hive_show_all()
        rows = app.hive_combos
        self.assertEqual(len(rows.things), 204)
        self.assertFalse(rows.find_withtag("row203"))  # the page doesn't wait for the last ones
        end = time.monotonic() + 20
        while rows.later and time.monotonic() < end:
            self.root.update()
        self.assertTrue(all(rows.find_withtag(f"row{k}") for k in range(204)))
        app.hive_filter("critical chance")
        self.assertTrue(0 < len(app.hive_combos.things) < 30)
        app.hive_filter("nothing has this")
        self.assertTrue(app.hive_none.winfo_manager())
        app.hive_filter("")
        app.hive_put_combo("True Blue")
        app.hive_refresh()
        self.assertEqual(list(app.hive_found["combos"]), ["True Blue"])

    def test_is_saved_with_the_progress(self):
        app = self.app
        app.hive_open_guide("Mixed, 45 bees")
        self.assertTrue(app.save())
        again = app.load()[-1]["_hive"]
        self.assertEqual(H.checked(again)["slots"], H.guide("Mixed, 45 bees")["slots"])
        text = json.loads((self.folder / "progress.json").read_text(encoding="utf-8"))
        del text["hive"]
        (self.folder / "progress.json").write_text(json.dumps(text), encoding="utf-8")
        self.assertEqual(H.checked(app.load()[-1].get("_hive")), H.new_hive())  # a file from before

    def test_nothing_sticks_out(self):
        from bss.ui.widgets import walk
        app = self.app
        app.hive_open_guide("Blue before the mythics")
        for size in ("1020x640", "1320x860", "1900x1000"):
            self.root.geometry(size)
            self.root.update()
            app.hive_arrange()
            app.hive_set_tool("wear" if size == "1020x640" else "put")
            app.hive_refresh()
            for _ in range(3):
                self.root.update()
            view = app.hive_page.scroll.view
            right = view.winfo_rootx() + view.winfo_width()
            for w in walk(app.hive_page):
                if w.winfo_ismapped() and isinstance(w, tk.Label):
                    self.assertGreaterEqual(w.winfo_width() + 1, w.winfo_reqwidth(), (size, w["text"]))
                    self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), right + 14, (size, w["text"]))
            app.hive_back()


if __name__ == "__main__":
    unittest.main()
