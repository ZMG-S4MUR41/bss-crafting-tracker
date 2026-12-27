"""The inventory's Grid View: real pictures of 2026-12-25 (the menu's column only, 330 pixels wide)."""

import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Frame
from bss.core.png import load_png
from bss.macro import errands
from bss.tracker import inventory_counts, inventory_grid as grid
from bss.tracker.data import ITEMS
from bss.tracker.inventory_scan import button_says, prepare_inventory
from bss.tracker.ocr_parse import add_count_reads, count_spots, merge_pages, parse_ocr

PICTURES = Path(__file__).parent / "pictures"
TOP = {"Ticket": 985, "Gumdrops": 719, "Coconut": 500, "Stinger": 270, "Honeysuckle": 2592, "Whirligig": 110,
       "Field Dice": 121, "Smooth Dice": 43, "Loaded Dice": 11, "Red Extract": 27, "Glue": 60, "Oil": 239,
       "Enzymes": 160, "Tropical Drink": 219, "Purple Potion": 114, "Super Smoothie": 52, "Magic Bean": 122}
MIDDLE = {"Sunflower Seed": 36500, "Strawberry": 5405, "Pineapple": 43106, "Blueberry": 29596, "Bitterberry": 10653,
          "Neonberry": 327, "Moon Charm": 1137, "Comforting Vial": 4, "Invigorating Vial": 2, "Soft Wax": 281,
          "Hard Wax": 53, "Caustic Wax": 14, "Swirled Wax": 28, "Turpentine": 2}


def picture(name):
    return load_png(PICTURES / f"inventory_grid_{name}.png")


class Grid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.top, cls.middle = picture("top"), picture("middle")
        cls.items = {"top": grid.items_in(cls.top), "middle": grid.items_in(cls.middle)}

    def test_items_and_counts(self):
        for name, want in (("top", TOP), ("middle", MIDDLE)):
            self.assertEqual({i["item"]: i["count"] for i in self.items[name]}, want)

    def test_what_is_none_of_the_trackers(self):
        """A rainbow vial isn't a Satisfying Vial, nor the Blue Extract under a name's box anything else."""
        found = {i["item"] for i in self.items["top"] + self.items["middle"]}
        self.assertFalse(found & {"Satisfying Vial", "Motivating Vial", "Refreshing Vial", "Blue Extract", "Glitter"})

    def test_every_item_has_a_picture(self):
        for item in ITEMS:
            self.assertIsNotNone(grid._picture(item), item)

    def test_no_grid(self):
        self.assertEqual(grid.items_in(Frame.solid(400, 300, (90, 160, 70))), [])
        self.assertEqual(grid.items_in(Frame.solid(400, 300, grid.CELL)), [])

    def test_counts_with_a_limit(self):
        said = {i["item"]: inventory_counts.read(self.top, i["box"])[1] for i in self.items["top"]}
        self.assertEqual((said["Whirligig"], said["Coconut"], said["Ticket"]), ("110/100", "500/500", "x985"))

    def test_a_covered_count_is_none(self):
        """Better not read than read as fewer digits."""
        for i in self.items["top"]:
            x, y, w, h = i["box"]
            covered = self.top.with_rect(x + w - 14, y + h - 22, 14, 22, (20, 20, 20))
            self.assertIsNone(inventory_counts.read(covered, i["box"]), i["item"])

    def ocr(self, name):
        return {"width": 330, "height": 780, "lines": [], "grid": [dict(i) for i in self.items[name]]}

    def test_a_scan_of_two_screens(self):
        pages = [parse_ocr(self.ocr(n))[0] for n in ("top", "middle")]
        merged = merge_pages(pages)
        self.assertEqual({d["item"]: d["value"] for d in merged}, {**TOP, **MIDDLE})
        self.assertEqual({d["confidence"] for d in merged}, {"high"})

    def test_the_ocr_reads_what_the_shapes_do_not_tell(self):
        ocr = self.ocr("top")
        for i in ocr["grid"]:
            if i["item"] == "Glue":
                i["count"] = None
                spot = i["spot"]
        self.assertEqual(count_spots(ocr), [spot])
        found = {d["item"]: d for d in parse_ocr(add_count_reads(ocr, [spot], [["x60", "x60"]]))[0]}
        self.assertEqual((found["Glue"]["value"], found["Glue"]["confidence"]), (60, "medium"))
        self.assertEqual(found["Oil"]["confidence"], "high")

    def test_a_picture_that_can_not_be_opened(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.jpg"
            path.write_bytes(b"\xff\xd8\xff")
            self.assertNotIn("grid", grid.add_grid({"image": str(path), "lines": []}))

    def test_the_pointer_rests_between_two_columns(self):
        moves, frame = [], self.middle  # scrolled down: neither the title nor the buttons above the list show

        class Screen:
            def __getattr__(self, name):
                return lambda *a: None

            def game_window(self):
                return 1, 100, 50, frame.width, frame.height

            def grab(self, *_a):
                return frame.bgra

            def move(self, *at):
                moves.append(at)

        at = prepare_inventory(Screen(), lambda _t: None)
        self.assertEqual(moves, [at])
        for x, _y, w, _h in grid.cells(frame):
            self.assertFalse(x <= at[0] - 100 < x + w)


class Button(unittest.TestCase):
    """The egg above the list, white while the inventory is open. 2026-12-27: with it closed the pinned quests were taken
    for the list, and no planter was put down any more."""

    def window(self, i):
        eggs, buf = load_png(PICTURES / "menu_eggs.png"), bytearray(b"\x18\x0e\x10\xff" * (400 * 300))
        for y in range(56):
            at = (56 * i + y) * 320 * 4
            buf[(100 + y) * 400 * 4:((100 + y) * 400 + 320) * 4] = eggs.bgra[at:at + 320 * 4]
        return Frame(400, 300, bytes(buf))

    def test_open_closed_and_not_there(self):
        self.assertIs(button_says(self.window(0)), True)
        self.assertIs(button_says(self.window(1)), False)
        self.assertIsNone(button_says(Frame.solid(400, 300, (16, 14, 24))))
        self.assertIs(button_says(Frame.solid(400, 300, (224, 236, 243))), False)  # by day: the sky through the button
        self.assertIsNone(button_says(Frame.solid(400, 300, (255, 255, 255))))     # snow behind them all
        self.assertIsNone(button_says(Frame.solid(400, 300, (255, 255, 255)).crop(0, 0, 40, 40)))

    def test_pinned_quests_are_not_the_menu(self):
        with mock.patch.object(errands, "item_rows", lambda ctx: {"Blueberries": 90}):
            for i, menu in ((0, {"Blueberries"}), (1, None)):
                got = errands.item_pictures(types.SimpleNamespace(frame=lambda: self.window(i)))
                self.assertEqual(got and set(got), menu)


class Gumdrop(unittest.TestCase):
    def test_dragged_from_its_picture(self):
        top, closed = picture("top"), Frame.solid(1000, 930, (90, 160, 70))
        rows = [closed.bgra[r * 4000:(r + 1) * 4000] for r in range(930)]
        for r in range(780):
            rows[150 + r] = top.bgra[r * 1320:(r + 1) * 1320] + rows[150 + r][1320:]
        opened = Frame(1000, 930, b"".join(rows))
        drags, clicks = [], []

        class Any:
            def __getattr__(self, _name):
                return lambda *a, **k: None

        class Ctx:
            controller, errands, log = Any(), Any(), staticmethod(lambda *a, **k: None)
            ocr = staticmethod(lambda *a, **k: {"lines": [], "width": 1})
            now = staticmethod(lambda: 0)
            wheel = staticmethod(lambda *a: None)
            state = {}

            def frame(self):
                return opened if len(clicks) == 1 else closed

            def click(self, *at):
                clicks.append(at)

            def drag(self, *a):
                drags.append(a)

        self.assertEqual(errands.use_gumdrop(Ctx()), "used")
        self.assertEqual(len(drags), 1)
        x, y, to_x, to_y = drags[0]
        box, = [i["box"] for i in grid.items_in(top) if i["item"] == "Gumdrops"]
        self.assertTrue(box[0] < x < box[0] + box[2] and box[1] < y - 150 < box[1] + box[3])
        self.assertEqual((to_x, to_y), (500, 465))
        self.assertEqual(len(clicks), 2)  # opened and closed again


if __name__ == "__main__":
    unittest.main()
