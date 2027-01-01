"""The fruit farm: which fields, which tokens first, and that every pattern goes for them."""
import json
import unittest
from unittest import mock

from bss.macro import fruit, settings as macro_settings
from bss.macro.engine import load_fields
from bss.macro.patterns import PATTERNS
from bss.macro.tokens import KINDS
from tests import test_course, test_walking_looks as looks


def chosen(**changes):
    return {**json.loads(json.dumps(macro_settings.DEFAULTS)), **changes}


class Fields(unittest.TestCase):
    def test_the_names_are_those_of_the_others(self):
        self.assertEqual(fruit.FIELDS.keys(), fruit.FRUITS.keys())
        self.assertLessEqual(fruit.FRUITS.keys(), KINDS.keys())
        for fields in fruit.FIELDS.values():
            self.assertLessEqual(fields.keys(), load_fields().keys())

    def test_the_best_field(self):
        self.assertEqual({f: fruit.best_field(f) for f in fruit.FRUITS},
                         {"blueberry": "Pine Tree", "strawberry": "Strawberry", "pineapple": "Pineapple",
                          "sunflower_seed": "Sunflower"})

    def test_what_a_run_goes_by(self):
        mine = chosen(mode="fruit", fruits=["pineapple"], overhead=False, rotation=["Rose", "Clover"])
        mine["tokens"]["on"] = False
        s = fruit.settled(mine)
        self.assertEqual((s["field"], s["rotation"], s["overhead"], s["tokens"]["on"]), ("Pineapple", [], True, True))
        self.assertEqual((mine["rotation"], mine["tokens"]["on"]), (["Rose", "Clover"], False))  # yours stay as they are
        s = fruit.settled(chosen(mode="fruit", fruits=["sunflower_seed", "blueberry"]))
        self.assertEqual((s["field"], s["rotation"]), ("Pine Tree", ["Pine Tree", "Sunflower"]))
        for mode in ("field", "quests"):
            self.assertEqual(fruit.settled(chosen(mode=mode)), chosen(mode=mode))

    def test_only_what_drops_there_comes_first(self):
        both = ["blueberry", "pineapple"]
        self.assertEqual(fruit.wish(both, "Pineapple"), {"pineapple"})
        self.assertEqual(fruit.wish(both, "Cactus"), {"blueberry"})
        self.assertIsNone(fruit.wish(both, "Rose"))

    def test_one_fruit_at_least(self):
        for fruits in ([], ["apple"]):
            self.assertEqual(fruit.chosen(fruits), ["blueberry"])
        self.assertEqual(fruit.names(chosen(fruits=["pineapple", "blueberry"])), "blueberries and pineapples")
        self.assertEqual(fruit.names(chosen(fruits=["pineapple"])), "pineapples")


class Orchard(test_course.Meadow):
    KINDS, gap = ("honey", "honey", "blue", "white", "pineapple", "pineapple"), 2.0


class EveryPattern(unittest.TestCase):
    """Until 2027-01-01 a pattern that stands still got 1 in 100 of the tokens. Measured then over 10 minutes each: the 4
    built-in patterns and 26 of Natro's and from elsewhere got 65 to 91 of 100 fruits, 43 to 61 of the other tokens."""
    STANDING = "Sleep 10000"
    LAPS = {"lap": test_course.Stay.LAP, "stands": STANDING,
            "stands between": "nm_Walk(5, FwdKey)\nSleep 4000\nnm_Walk(5, BackKey)\nSleep 4000"}

    def share(self, pattern, text=None):
        settings = chosen(move="walk", overhead=True, mode="fruit", fruits=["pineapple"])
        if text:
            settings = test_course.Stay().settings("Pineapple", text)
        else:
            settings["fields"]["Pineapple"] = {"pattern": pattern}

        def ready(world, ctx):
            world.sight, world.ctx = ctx.sprinkler, ctx
            world.sight.overhead = False
            world.task.overhead, world.task.tokens = True, {"hive": "blue", "wish": {"pineapple"}}
        with mock.patch.object(looks, "Filmed", Orchard):
            w = looks.filmed(settings, "Pineapple", 5, None, prepare=ready, seed=1)
        self.assertIsNone(w.failed)
        self.assertLess(w.out, 0.5)
        of = [[t for t in tokens if t[0] == "pineapple"] for tokens in (w.got, w.came)]
        return len(of[0]) / len(of[1])

    def test_fruits_are_fetched_with_all_of_them(self):
        for name in PATTERNS:
            with self.subTest(name):
                self.assertGreater(self.share(name), 0.55)
        for name, text in self.LAPS.items():
            with self.subTest(name):
                self.assertGreater(self.share(name, text), 0.55)


if __name__ == "__main__":
    unittest.main()
