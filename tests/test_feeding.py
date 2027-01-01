"""Feeding the bees, against a made-up game: the item menu of test_planters, a box that asks how many and corrects what is
typed as the real one does, and a quest that counts what was fed. Digits that no text field gets fail the test."""

import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core import input as keyboard
from bss.core.contracts import StopRequested
from bss.core.png import load_png
from bss.macro import errands, feeding
from bss.macro.quests import Quest, parse_objective
from tests.test_planters import CELLS, H, PAGES, W, line, wall
from tests.test_planters import Rig as Menu
from bss.tracker import inventory_grid as grid

BERRY = {food: next(b for b in CELLS[1] if grid.item_in(PAGES[1], b) == food) for food in ("Blueberry", "Strawberry")}
GIVER = {"Blueberry": "Bucko Bee", "Strawberry": "Riley Bee"}
FEED, CANCEL = (W // 2 - 70, H // 2), (W // 2 - 70, H // 2 + 60)  # where the words stand in the window


class Rig(Menu):
    def __init__(self, need=45, have=0, on=True, food="Blueberry"):
        super().__init__(slots=())
        self.food, self.title = food, f"{GIVER[food]}: Picnic"
        self.need, self.have, self.fed, self.typed = need, have, [], []
        self.box, self.value, self.end, self.focus, self.takes_keys = False, "", False, False, True
        self.hits, self.most, self.counts, self.shows = 1, 23580, True, lambda text: text
        self.cancels = 0
        self.ctx.settings = {"feed_berries": on}
        self.ctx.type_digits = self.type_digits

    def name_of(self, box):
        return self.food if self.page and box == BERRY[self.food] else super().name_of(box)

    def drag(self, x1, y1, x2, y2, sure=None):
        self.c.check_stop()
        if not sure():
            return False
        assert self.ctx.state["turned"] == 4, "the camera isn't on the hive"
        self.drags.append(self.name_of(self.cell_at(x1, y1)))
        if len(self.drags) >= self.hits:
            self.box, self.value, self.end = True, "1", False  # the bar stands before the 1
        return True

    def type_digits(self, digits, sure):
        self.c.check_stop()
        if not sure():
            return False
        self.typed.append(digits)
        if self.box and self.focus and self.takes_keys:
            for char in digits:
                if char == "\b":
                    self.value = self.value[:-1] if self.end else self.value
                else:
                    self.value = (self.value + char if self.end else char + self.value).lstrip("0")
                    self.value = str(min(int(self.value or 0), self.most) or "")
                    self.end = True
        else:
            assert digits == "00", f"{digits!r} typed where nothing takes it"
        return True

    def number(self, _ctx, _box):
        return self.shows(self.value or "1") if self.box else ""  # with nothing in it a 1 is shown

    def click(self, x, y):
        if self.box:
            self.c.check_stop()
            near = lambda at, dx=30, dy=12: abs(x - at[0]) <= dx and abs(y - at[1]) <= dy
            self.focus = near((FEED[0] + 200, FEED[1] + 2))
            if near(FEED):
                self.fed.append(int(self.value or 1))
                self.have += self.fed[-1] if self.counts else 0
                self.box = False
            elif near(CANCEL):
                self.cancels += 1
                self.box = False
            return
        super().click(x, y)

    def ocr(self, crop, masks=None):
        k = 2 if crop.width == 1280 else 1
        if crop.width // k == 640:
            left, top = W // 2 - 320, H // 2 - 200
            lines = [line(f"How many {feeding.many(self.food).title()}?", 150, 100)]
            for text, at in (("Feed", FEED), ("Cancel", CANCEL)):
                lines.append(line(text, at[0] - left - 9 * len(text) // 2, at[1] - top - 8))
            lines = [] if not self.box else [{**l, "words": [{**w, **{n: w[n] * k for n in "xywh"}} for w in l["words"]]}
                                             for l in lines]
            return {"lines": lines, "width": crop.width}
        return super().ocr(crop, masks)

    def read(self, ctx, title):
        assert not self.box and not self.menu, "the pinned quests are under it"
        n = min(self.have, self.need)
        text = f"Feed {self.need} {feeding.many(self.food).title()} to your Bees. " + ("Complete!" if n == self.need else f"{n}/{self.need}")
        return [Quest(GIVER[self.food], "Picnic", [parse_objective(text)], 1)]

    def go(self):
        with mock.patch.object(feeding, "number_in", self.number):
            self.worked = feeding.feed(self.ctx, self.title, self.food, self.read)
        return self

    def left(self):
        return round(self.errands.wait_left(f"feed:{self.food}", self.ctx.now()))


class Feeding(unittest.TestCase):
    def rig(self, **kw):
        rig = Rig(**kw)
        self.addCleanup(rig.dir.cleanup)
        return rig

    def nothing_fed(self, rig):
        self.assertFalse(rig.worked)
        self.assertEqual((rig.fed, rig.box, rig.menu, rig.ctx.state.get("turned", 0)), ([], False, False, 0))
        self.assertGreater(rig.left(), 500)

    def test_exactly_what_is_missing(self):
        for need, have in ((45, 0), (40, 0), (45, 38), (100, 1), (45, 44)):
            rig = self.rig(need=need, have=have).go()
            self.assertTrue(rig.worked)
            self.assertEqual((rig.fed, rig.drags), ([need - have], ["Blueberry"]))
            self.assertEqual((rig.have, rig.menu, rig.ctx.state["turned"], rig.left()), (need, False, 0, 0))

    def test_strawberries_for_riley_bee(self):
        rig = self.rig(need=25, have=5, food="Strawberry").go()
        self.assertEqual((rig.worked, rig.fed, rig.drags), (True, [20], ["Strawberry"]))

    def test_off_until_it_is_switched_on(self):
        rig = self.rig(on=False).go()
        self.nothing_fed(rig)
        self.assertEqual((rig.drags, rig.clicks), ([], []))

    def test_nothing_left_to_feed(self):
        rig = self.rig(have=45).go()
        self.assertTrue(rig.worked)
        self.assertEqual((rig.fed, rig.drags), ([], []))

    def test_a_drag_past_the_bees_is_done_again_elsewhere(self):
        rig = self.rig()
        rig.hits = 3
        self.assertEqual((rig.go().fed, len(rig.drags)), ([45], 3))
        rig = self.rig()
        rig.hits = 99
        self.nothing_fed(rig.go())
        self.assertEqual(len(rig.drags), len(feeding.SPOTS))

    def test_no_digit_but_the_first_0_without_the_keyboard(self):
        rig = self.rig()
        rig.takes_keys = False
        self.nothing_fed(rig.go())
        self.assertEqual((rig.typed, rig.cancels), (["00"], 1))

    def test_the_bar_behind_the_1(self):
        rig, drag = self.rig(), Rig.drag

        def dropped(*a, **k):
            worked, rig.end = drag(rig, *a, **k), True  # 00 makes 100 of it then
            return worked
        rig.ctx.drag = dropped
        self.assertEqual((rig.go().fed, rig.typed), ([45], ["00", "\b\b\b\b", "45"]))

    def test_another_number_in_the_box_is_cancelled(self):
        for shows in (lambda t: t.replace("45", "4"), lambda t: t.replace("45", "46"), lambda t: "",
                      lambda t: t.replace("45", "145"), lambda t: "" if t == "45" else t, lambda t: "7"):
            rig = self.rig()
            rig.shows = shows
            self.nothing_fed(rig.go())
            self.assertEqual(rig.cancels, 1)

    def test_too_few(self):
        rig = self.rig()
        with mock.patch.object(feeding.inventory_counts, "read", return_value=(44, "x44")):
            self.nothing_fed(rig.go())
        self.assertEqual(rig.drags, [])
        self.assertIn("45 blueberries are asked for and you have 44", rig.said("fed")[0]["message"])

    def test_only_a_cell_with_the_name_and_the_picture(self):
        rig = self.rig()
        rig.names = lambda box, name: "Bitterberry" if name == "Blueberry" else name
        self.nothing_fed(rig.go())
        self.assertEqual(rig.drags, [])
        for food, names in (("Blueberry", ("Blueberry", "Blueberries", "B1ueberry", "Biueberry")),
                            ("Strawberry", ("Strawberry", "Strawberries", "5trawberry"))):
            for name in names:
                self.assertTrue(feeding.is_food(name, food), name)
            other = {"Blueberry": "Strawberry", "Strawberry": "Blueberry"}[food]
            for name in ("Bitterberry", "Neonberry", other, "Blue Extract", "", None):
                self.assertFalse(feeding.is_food(name, food), name)

    def test_a_quest_that_does_not_count_it_is_not_fed_at_once_again(self):
        rig = self.rig()
        rig.counts = False
        self.assertFalse(rig.go().worked)
        self.assertEqual(rig.fed, [45])
        first = rig.left()
        self.assertGreater(first, 500)
        rig.go()
        self.assertGreater(rig.left(), 1.9 * first)

    def test_a_count_that_is_read_differently_each_time(self):
        rig, n = self.rig(), iter(range(100))
        read = lambda ctx, title: [Quest("Bucko Bee", "Picnic", [parse_objective(
            f"Feed 45 Blueberries to your Bees. {next(n)}/45")], 1)]
        rig.worked = feeding.feed(rig.ctx, rig.title, rig.food, read)
        self.nothing_fed(rig)

    def test_stopped_with_the_box_open(self):
        rig = self.rig()
        rig.on_wait = lambda: rig.c.stop.set() if rig.box else None
        with self.assertRaises(StopRequested):
            rig.go()
        self.assertEqual((rig.fed, rig.cancels, rig.ctx.state["feed_open"]), ([], 0, True))
        rig.on_wait = lambda: None
        rig.c.stop.clear()
        errands.tidy(rig.ctx)  # on the way back into the run
        self.assertEqual((rig.box, rig.menu, rig.cancels, rig.ctx.state["feed_open"]), (False, False, 1, False))

    def test_somebody_elses_box_is_left_alone(self):
        rig = self.rig()
        rig.ctx.ocr = lambda crop, masks=None: {"width": crop.width, "lines": [line("Feed", 100, 100)]}
        self.assertIsNone(feeding.see_box(rig.ctx))


class Digits(unittest.TestCase):
    """What the game's own field shows, cut out of pictures of 2026-12-29."""

    def test_every_picture(self):
        pictures = sorted((Path(__file__).parent / "pictures").glob("feed_[0-9]*.png"))
        self.assertEqual(len(pictures), 7)
        for path in pictures:
            shapes = feeding.digit_shapes(load_png(path))
            self.assertEqual("".join(map(str, map(feeding.digit_of, shapes))), path.stem.split("_")[1], path.name)

    def test_anything_else_is_no_number(self):
        page = PAGES[1]
        self.assertIsNone(feeding.digit_shapes(page.crop(0, 0, 250, 36)))
        field = load_png(Path(__file__).parent / "pictures" / "feed_45.png")
        shape = feeding.digit_shapes(field)[0]
        self.assertEqual(feeding.digit_of(shape), "4")
        self.assertIsNone(feeding.digit_of([1 - v for v in shape]))


class Typing(unittest.TestCase):
    def test_digits_go_out_as_characters_not_as_keys(self):
        sent = []

        def send(n, events, _size):
            sent.append((events[0].ki.wVk, chr(events[0].ki.wScan), events[0].ki.dwFlags))
            return n
        keyboard.type_text("45", types.SimpleNamespace(SendInput=send), sleep=lambda s: None)
        self.assertEqual(sent, [(0, "4", 4), (0, "4", 6), (0, "5", 4), (0, "5", 6)])
        sent.clear()
        keyboard.type_text("\b", types.SimpleNamespace(SendInput=send), sleep=lambda s: None)
        self.assertEqual(sent, [(0, "\x0e", 8), (0, "\x0e", 10)])  # the Backspace key by its place
        for text in ("4a", "", "-1", "²"):
            with self.assertRaises(ValueError):
                keyboard.type_text(text, types.SimpleNamespace(SendInput=send))


if __name__ == "__main__":
    unittest.main()
