import threading
import types
import unittest

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro.engine import TaskFailed
from bss.macro.fieldcheck import blessing_in, field_in_line, lines_field
from bss.macro.tasks import GatherTask


class Reading(unittest.TestCase):
    def test_lines_as_ocr_reads_them(self):  # real OCR output from game frames
        self.assertEqual(field_in_line("+647 Honev (from Dandelion Field)"), "Dandelion")
        self.assertEqual(field_in_line("+602 Honey {trom Dandelion Field;"), None)  # 'trom': no 'from'
        self.assertEqual(field_in_line("+1 Sunflower Seed (from Sunflower Field)"), "Sunflower")
        self.assertEqual(field_in_line("+3 Honey (from Pine Tree Forest)"), "Pine Tree")
        self.assertEqual(field_in_line("+9 Honey (from Mountain Top Field)"), "Mountain Top")
        self.assertEqual(field_in_line("+990 Hone (from Token Link)"), None)

    def test_newest_line_wins(self):
        lines = ["+5 Honey (from Sunflower Field)", "+7 Honey (from Rose Field)", "+60 Honey (from Falling Coconut)"]
        self.assertEqual(lines_field(lines), "Rose")
        self.assertIsNone(lines_field(["Surprise Balloons from"]))


class FakeDetect:
    def __init__(self, bag):
        self.bag = bag

    def __call__(self, name):
        return None

    def value(self, name):
        return self.bag if name == "backpack_pct" else None


def ctx_for(field_here, bag):
    clock = FakeClock()
    ctx = types.SimpleNamespace(state={"where": "hive"}, log=None, events=[])
    ctx.log = lambda e, **i: ctx.events.append((e, i))
    ctx.controller = Controller(RecordingBackend(clock), clock, threading.Event())
    ctx.walker = types.SimpleNamespace(walk=lambda tiles, *keys: clock.sleep(tiles / 6))
    ctx.detect = FakeDetect(bag)
    ran = []
    ctx.runner = types.SimpleNamespace(run=ran.append)
    ctx.field_here = field_here
    return ctx, ran


class Gather(unittest.TestCase):
    def task(self, **kw):
        return GatherTask("Rose", "gtf_rose", "wf_rose", max_minutes=0.01, sprinkler_key=None, click=False, **kw)

    def test_wrong_field_fails_and_notes_where_it_is(self):
        ctx, _ = ctx_for(lambda: "Clover", bag=0)
        with self.assertRaises(TaskFailed):
            self.task().run(ctx)
        self.assertEqual(ctx.state["field_here"], "Clover")

    def test_nearly_empty_bag_still_walks_back(self):
        ctx, ran = ctx_for(lambda: "Rose", bag=1)
        self.task().run(ctx)
        self.assertIn("wf_rose", ran)
        self.assertNotIn("reset_to_hive", ran)

    def test_full_bag_walks_back(self):
        ctx, ran = ctx_for(lambda: None, bag=97)
        self.task().run(ctx)
        self.assertIn("wf_rose", ran)


class Refusals(unittest.TestCase):
    def test_the_games_own_words(self):
        from bss.macro.fieldcheck import sprinkler_refusal
        self.assertEqual(sprinkler_refusal(["You must be standing in a field to build a Sprinkler,"]), "field")
        self.assertEqual(sprinkler_refusal(["Cannot place sprinklers this close to eachother."]), "close")
        self.assertIsNone(sprinkler_refusal(["+553 Honey (from Mushroom Field)"]))


class Blessing(unittest.TestCase):
    def test_the_games_own_words_and_slips(self):
        for lines in (["+12 Honey", "The hive balloon granted you x4 of Balloon Blessing!"],
                      ["The hive balloon refreshed your Balloon Blessing!"],
                      ["The hive balloon granted you", "x12 of Balloon Blessing!"],
                      ["The hive ba11oon grant3d you xl of Ba1loon B1essing"],
                      ["he hive baloon refrcshed your Baloon Blesing!"]):
            self.assertTrue(blessing_in(lines), lines)

    def test_not_what_comes_meanwhile(self):
        for lines in ([], ["+1,234,567 Honey (from Hive Balloon)"], ["Your Balloon Blessing has run out"],
                      ["The hive balloon", "+553 Honey (from Mushroom Field)"], ["Granted you x2 of Cloud Blessing"]):
            self.assertFalse(blessing_in(lines), lines)


class NextDoor(unittest.TestCase):
    """Cactus and Pumpkin lie side by side: bees bring pollen from both."""

    def check(self, *rounds):
        rounds = iter(rounds)
        ctx = types.SimpleNamespace(state={}, log=None, fields_here=lambda: next(rounds))
        task = GatherTask("Cactus", "gtf_cactus")
        task.check_field(ctx)
        return task, ctx

    def test_this_field_anywhere_in_the_feed_is_fine(self):
        self.check(["Pumpkin", "Cactus"])

    def test_only_the_other_one_on_arrival_fails(self):
        with self.assertRaises(TaskFailed):
            self.check(["Pumpkin"])

    def test_later_it_takes_two_rounds(self):
        task, ctx = self.check(["Cactus"], ["Pumpkin"], ["Cactus"], ["Pumpkin"], ["Pumpkin"])
        for _ in range(3):
            task.check_field(ctx, quiet=True)
        with self.assertRaises(TaskFailed):
            task.check_field(ctx, quiet=True)
        self.assertEqual(ctx.state["field_here"], "Pumpkin")


if __name__ == "__main__":
    unittest.main()
