import unittest

from bss.tracker.data import DEFAULT_INVENTORY, RECIPES
from bss.tracker.planning import (
    craft_order, fmt, max_craftable, parse_number, plan, short_honey, short_number, three_digits,
)


class Numbers(unittest.TestCase):
    def test_parse_shorthand(self):
        self.assertEqual(parse_number("2.38T"), 2_380_000_000_000)
        self.assertEqual(parse_number("150B"), 150_000_000_000)
        self.assertEqual(parse_number("25M"), 25_000_000)
        self.assertEqual(parse_number("1.5k"), 1500)
        self.assertEqual(parse_number("2,378,764,222,550"), 2_378_764_222_550)
        self.assertEqual(parse_number("12"), 12)

    def test_parse_rejects_words(self):
        with self.assertRaises(ValueError):
            parse_number("abc")

    def test_short(self):
        self.assertEqual([short_number(n) for n in (0, 999, 1500, 2.5e6, 3e9, 2.38e12)],
                         ["0", "999", "1,500", "2.50M", "3.00B", "2.38T"])

    def test_short_honey(self):
        self.assertEqual([short_honey(n) for n in (0, 999_999, 804 * 10**6, 5_130_123_456_789, 10**13, 25 * 10**11)],
                         ["0", "999,999", "804M", "5.13T", "10T", "2.5T"])
        self.assertEqual((fmt("Honey", 5_130_123_456_789), fmt("Glue", 1_234_567)), ("5.13T", "1,234,567"))

    def test_rounding_never_makes_a_thousand_of_a_unit(self):
        n = 999_996 * 10**6
        self.assertEqual((short_number(n), short_honey(n), three_digits(n)), ("1.00T", "1T", "1T"))
        self.assertEqual((short_number(999_990 * 10**6), short_honey(999_990 * 10**6)), ("999.99B", "999.99B"))
        self.assertEqual(short_number(999_999, "K"), "1.00M")
        self.assertEqual(short_number(-33_420_000_000, "K"), "-33.42B")
        self.assertEqual(short_honey(5 * 10**18), "5000Q")  # there is no larger one


class Planning(unittest.TestCase):
    def setUp(self):
        self.empty = {k: 0 for k in DEFAULT_INVENTORY}

    def test_empty_inventory_needs_crafts_and_raw_items(self):
        crafts, raw = plan(self.empty, ["Gummy Boots"])
        self.assertIn("Glue", crafts)
        self.assertIn("Honey", raw)
        self.assertTrue(all(v > 0 for v in raw.values()))

    def test_rich_inventory_needs_no_raw_items(self):
        rich = {k: 10 ** 15 for k in DEFAULT_INVENTORY}
        _crafts, raw = plan(rich, ["Gummy Boots"])
        self.assertEqual(raw, {})

    def test_cannot_craft_from_nothing(self):
        self.assertEqual(max_craftable(self.empty, "Red Extract"), 0)

    def test_craft_order_puts_ingredients_first(self):
        crafts, _raw = plan(self.empty, ["Gummy Boots"])
        order = [name for name, _qty in craft_order(crafts)]
        self.assertEqual(sorted(order), sorted(crafts))
        for item in order:
            for ingredient in RECIPES.get(item, {}):
                if ingredient in order:
                    self.assertLess(order.index(ingredient), order.index(item), f"{ingredient} before {item}")


if __name__ == "__main__":
    unittest.main()
