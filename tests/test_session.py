"""Honey per hour for a macro run: which readings count, the rate, and the saved summary."""
import json
import tempfile
import types
import unittest

from bss.core.vision import _NUMBER, _int
from bss.macro.live import run_summary, summary_text
from bss.macro.session import HoneyMeter, believable, read_honey, save_run, short


class Believable(unittest.TestCase):
    def test_first_reading_and_small_rises_count(self):
        self.assertTrue(believable(None, 4_300_000_000_000))
        self.assertTrue(believable(4_300_000_000_000, 4_300_000_000_000))
        self.assertTrue(believable(4_300_000_000_000, 4_310_000_000_000))

    def test_drops_and_extra_digits_are_misreads(self):
        last = 4_300_000_000_000
        self.assertFalse(believable(last, 430_000_000_000))      # a digit dropped
        self.assertFalse(believable(last, 43_000_000_000_000))   # a digit doubled
        self.assertFalse(believable(last, None))
        self.assertFalse(believable(None, 0))


class Meter(unittest.TestCase):
    def test_rate_from_good_readings_only(self):
        m = HoneyMeter()
        m.add(0, 1_000_000_000)
        m.add(600, 10_000_000)          # misread: ignored
        m.add(1800, 1_500_000_000)
        self.assertEqual(m.gained, 500_000_000)
        self.assertEqual(m.rate, 1_000_000_000)  # 0.5B in half an hour
        self.assertEqual(m.ignored, 1)
        self.assertEqual(m.summary()["honey_per_hour"], 1_000_000_000)

    def test_one_reading_has_no_rate(self):
        m = HoneyMeter()
        m.add(0, 5_000_000)
        self.assertEqual((m.gained, m.seconds, m.rate), (0, 0, 0))

    def test_read_takes_the_middle_of_three(self):
        reads = iter([4_349_063_705_146, 434_906_370_514, 4_349_063_705_146])
        waits = []
        self.assertEqual(read_honey(lambda: next(reads), waits.append), 4_349_063_705_146)
        self.assertEqual(waits, [0.3, 0.3])
        self.assertIsNone(read_honey(lambda: None, lambda s: None))


class Summary(unittest.TestCase):
    def test_summary_counts_events_and_saves(self):
        ctx = types.SimpleNamespace(result="stopped", events=[
            (1, "gathered", {}), (2, "converted", {}), (3, "home", {"how": "wf_sunflower"}),
            (4, "gathered", {}), (5, "home", {"how": "reset"}), (6, "converted", {}),
            (7, "balloon", {"seconds": 80.0, "how": "banner"})])
        m = HoneyMeter()
        m.add(0, 2_000_000_000_000)
        m.add(3600, 2_008_000_000_000)
        s = run_summary(ctx, m, "Sunflower", 3700)
        self.assertEqual(s["events"]["gathered"], 2)
        self.assertEqual((s["events"]["home_reset"], s["events"]["balloon"]), (1, 1))
        text = summary_text(s)
        self.assertIn("2 gather cycles", text)
        self.assertIn("8.00B per hour", text)
        with tempfile.TemporaryDirectory() as d:
            saved = json.loads(save_run(s, d).read_text(encoding="utf-8"))
        self.assertEqual(saved["honey_per_hour"], 8_000_000_000)

    def test_short(self):
        self.assertEqual(short(8_000_000_000), "8.00B")
        self.assertEqual(short(950), "950")


class CounterNumber(unittest.TestCase):
    def test_commas_read_as_other_marks(self):
        for text in ("4,349,063,705,146", "4;349'063`705,146", "4349063705146"):
            self.assertEqual(max((_int(m) for m in _NUMBER.findall(text))), 4_349_063_705_146, text)


if __name__ == "__main__":
    unittest.main()
