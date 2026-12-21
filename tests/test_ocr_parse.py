import unittest

from bss.tracker.ocr_parse import ALIASES, _ocr_count, _ocr_number, read_honey

HONEY_WORDS = [{"t": "Honey", "x": 900, "y": 20, "w": 60, "h": 18},
               {"t": "2,378,764,222,550", "x": 970, "y": 20, "w": 150, "h": 18},
               {"t": "(+1.2B)", "x": 1130, "y": 20, "w": 60, "h": 18}]


def ocr(lines=(), top=()):
    return {"width": 1920, "height": 1080, "lines": list(lines), "top": list(top)}


class Honey(unittest.TestCase):
    def test_reads_counter_from_zoomed_top_strip(self):
        got = read_honey(ocr(top=[{"text": "Honey 2,378,764,222,550 (+1.2B)", "words": HONEY_WORDS}]))
        self.assertEqual(got["value"], 2_378_764_222_550)
        self.assertEqual(got["source"], "top")

    def test_falls_back_to_whole_screen_lines(self):
        got = read_honey(ocr(lines=[{"text": "Honey 2,378,764,222,550 (+1.2B)", "words": HONEY_WORDS}]))
        self.assertEqual(got["value"], 2_378_764_222_550)
        self.assertEqual(got["source"], "lines")

    def test_commas_read_as_semicolon_and_apostrophes(self):
        # How Windows OCR read the counter on 21 December: the whole-screen pass missed it entirely
        words = [dict(HONEY_WORDS[0]), dict(HONEY_WORDS[1], t="4;304'698'956'963")]
        got = read_honey(ocr(top=[{"text": "Honey 4;304'698'956'963", "words": words}]))
        self.assertEqual(got["value"], 4_304_698_956_963)
        self.assertEqual(got["confidence"], "high")
        self.assertEqual(_ocr_number("4`304,698"), 4_304_698)


class Counts(unittest.TestCase):
    def test_count_fixes(self):
        self.assertEqual(_ocr_count("k523"), (523, True))
        self.assertEqual(_ocr_count("269/500"), (269, True))
        self.assertEqual(_ocr_count("1,234"), (1234, False))

    def test_numbers(self):
        self.assertEqual(_ocr_number("1,234"), 1234)
        self.assertEqual(_ocr_number("O0"), 0)
        self.assertIsNone(_ocr_number("12a"))

    def test_item_aliases(self):
        self.assertEqual(ALIASES.get("blueberries"), "Blueberry")
        self.assertEqual(ALIASES.get("blueberry"), "Blueberry")


if __name__ == "__main__":
    unittest.main()
