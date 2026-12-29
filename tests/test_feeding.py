"""Feeding the bees, against a made-up game: the item menu of test_planters, a box that asks how many, and a quest that
counts what was fed. Digits that no text field gets fail the test, as does a click on Feed with another number."""

import types
import unittest
from unittest import mock

from bss.core import input as keyboard
from bss.core.contracts import StopRequested
from bss.macro import errands, feeding
from bss.macro.quests import Quest, parse_objective
from tests.test_planters import CELLS, H, PAGES, W, line, wall
from tests.test_planters import Rig as Menu
from bss.tracker import inventory_grid as grid

TITLE = "Bucko Bee: Picnic"
BERRY = next(b for b in CELLS[1] if grid.item_in(PAGES[1], b) == "Blueberry")
FEED, CANCEL = (W // 2 - 70, H // 2), (W // 2 - 70, H // 2 + 60)  # where the words stand in the window


class Rig(Menu):
    def __init__(self, need=45, have=0, on=True):
        super().__init__(slots=())
        self.need, self.have, self.fed, self.typed = need, have, [], []
        self.box, self.value, self.focus, self.takes_keys = False, "", False, True
        self.hits, self.start, self.counts, self.shows = 1, "", True, lambda text: text
        self.cancels = 0
        self.ctx.settings = {"feed_blueberries": on}
        self.ctx.type_digits = self.type_digits

    def name_of(self, box):
        return "Blueberry" if self.page and box == BERRY else super().name_of(box)

    def drag(self, x1, y1, x2, y2, sure=None):
        self.c.check_stop()
        if not sure():
            return False
        assert self.ctx.state["turned"] == 4, "the camera isn't on the hive"
        self.drags.append(self.name_of(self.cell_at(x1, y1)))
        if len(self.drags) >= self.hits:
            self.box, self.value = True, self.start
        return True

    def type_digits(self, digits, sure):
        self.c.check_stop()
        if not sure():
            return False
        self.typed.append(digits)
        if self.box and self.focus and self.takes_keys:
            self.value += digits
        else:
            assert digits == "0", f"{digits} typed where nothing takes it"
        return True

    def click(self, x, y):
        if self.box:
            self.c.check_stop()
            near = lambda at, dx=30, dy=12: abs(x - at[0]) <= dx and abs(y - at[1]) <= dy
            self.focus = near((FEED[0] + 110, FEED[1]))
            if near(FEED):
                self.fed.append(int(self.value))
                self.have += int(self.value) if self.counts else 0
                self.box = False
            elif near(CANCEL):
                self.cancels += 1
                self.box = False
            return
        super().click(x, y)

    def ocr(self, crop, masks=None):
        k = 2 if crop.width in (1280, 220) else 1
        if crop.width // k == 640:
            left, top = W // 2 - 320, H // 2 - 200
            lines = [line("How many Blueberries?", 150, 100)]
            for text, at in (("Feed", FEED), ("Cancel", CANCEL)):
                lines.append(line(text, at[0] - left - 9 * len(text) // 2, at[1] - top - 8))
            lines = [] if not self.box else [{**l, "words": [{**w, **{n: w[n] * k for n in "xywh"}} for w in l["words"]]}
                                             for l in lines]
            return {"lines": lines, "width": crop.width}
        if crop.width == 220:
            text = self.shows(self.value) if self.box else ""
            return {"lines": [line(text, 20, 10)] if text else [], "width": 220}
        return super().ocr(crop, masks)

    def read(self, ctx, title):
        assert not self.box and not self.menu, "the pinned quests are under it"
        n = min(self.have, self.need)
        text = f"Feed {self.need} Blueberries to your Bees. " + ("Complete!" if n == self.need else f"{n}/{self.need}")
        return [Quest("Bucko Bee", "Picnic", [parse_objective(text)], 1)]

    def go(self):
        self.worked = feeding.feed(self.ctx, TITLE, self.read)
        return self

    def left(self):
        return round(self.errands.wait_left("feed", self.ctx.now()))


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
        for need, have in ((45, 0), (40, 0), (45, 38), (100, 1)):
            rig = self.rig(need=need, have=have).go()
            self.assertTrue(rig.worked)
            self.assertEqual((rig.fed, rig.drags), ([need - have], ["Blueberry"]))
            self.assertEqual((rig.have, rig.menu, rig.ctx.state["turned"], rig.left()), (need, False, 0, 0))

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
        self.assertEqual((rig.typed, rig.cancels), (["0"], 1))

    def test_what_stood_in_the_box_before(self):
        rig = self.rig()
        rig.start = "1"  # and stays: 10, then 1045
        self.nothing_fed(rig.go())
        self.assertEqual((rig.typed, rig.cancels), (["0"], 1))

    def test_another_number_in_the_box_is_cancelled(self):
        for shows in (lambda t: "0" if t == "0" else t[:-1], lambda t: t.replace("45", "46"), lambda t: "?",
                      lambda t: "0" if t == "0" else ""):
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
        for name in ("Blueberry", "Blueberries", "B1ueberry", "Biueberry"):
            self.assertTrue(feeding.is_food(name), name)
        for name in ("Bitterberry", "Neonberry", "Strawberry", "Blue Extract", "", None):
            self.assertFalse(feeding.is_food(name), name)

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
        rig.worked = feeding.feed(rig.ctx, TITLE, read)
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


class Typing(unittest.TestCase):
    def test_digits_go_out_as_characters_not_as_keys(self):
        sent = []

        def send(n, events, _size):
            sent.append((events[0].ki.wVk, chr(events[0].ki.wScan), events[0].ki.dwFlags))
            return n
        keyboard.type_text("45", types.SimpleNamespace(SendInput=send), sleep=lambda s: None)
        self.assertEqual(sent, [(0, "4", 4), (0, "4", 6), (0, "5", 4), (0, "5", 6)])
        for text in ("4a", "", "-1", "²"):
            with self.assertRaises(ValueError):
                keyboard.type_text(text, types.SimpleNamespace(SendInput=send))


if __name__ == "__main__":
    unittest.main()
