"""What was picked up, counted from the lines of the game's message feed (drops.py)."""

import threading
import types
import unittest
from unittest import mock

from bss.macro import live
from bss.macro.drops import MOST_ROWS, Drops, FeedWatch, one_look, parse_gain
from bss.macro.fieldcheck import feed_lines, feed_rows
from tests.test_died import screen

# What the reader made of tests/pictures/feed_honey.png, plain and with two masks
HONEY_AND_TREAT = [(228, "+1,354 Hone (from Pum kin Patch)"), (258, "+1 Treat (from Cactus Field)"),
                   (228, "+1.354 Honey (from Pumpkin Patch)"), (258, "+1 Treat (from Cactus Field}"),
                   (228, "+1.354 Hone (from Pum kin Patch}"), (258, "+1 Treat (from Cactus Field)")]


def rows(*texts):
    return [(31 * i, text) for i, text in enumerate(texts)]


def after_e(*looks, words=("stockings",), before=(), **kw):
    """Drops with those looks after E, each a list of lines, and one from before it."""
    drops = Drops(words, **kw)
    drops.add(1, rows(*before))
    drops.press(2)
    for i, texts in enumerate(looks):
        drops.add(3 + i, rows(*texts))
    return drops


def names_in(code):
    """The names a function uses, with those of the functions in it."""
    return {*code.co_names, *code.co_freevars}.union(*(names_in(c) for c in code.co_consts if hasattr(c, "co_names")))


class Lines(unittest.TestCase):
    def test_gains(self):
        for text, gain in (("+1 Treat (from Cactus Field)", (1, "Treat", "Cactus Field")),
                           ("+29 Blueberries", (29, "Blueberry", None)), ("+1 Ant Pass", (1, "Ant Pass", None)),
                           ("+1 Treat (from Cactus Field}", (1, "Treat", "Cactus Field")),
                           ("+1 Gumdro s (trom Stockin s)", (1, "Gumdrops", "Stockin s")),
                           ("+l Treat", (1, "Treat", None)), ("+| Oil", (1, "Oil", None)), ("+1Oil", (1, "Oil", None)),
                           ("+1O Tickets", (10, "Ticket", None)), ("+1,354 Treat", (1354, "Treat", None)),
                           ("1 Treat (from Stockings)", (1, "Treat", "Stockings")),
                           ("+1 Treat (Stockings)", (1, "Treat", "Stockings")),
                           ("+1 Treat from Cactus Field)", (1, "Treat", "Cactus Field")),
                           ("+1 Treat (from", (1, "Treat", "")), ("+1 Treat us Field)", (1, "Treat us Field", "")),
                           ("+3 Soft Wax (from Honeyday Candles)", (3, "Soft Wax", "Honeyday Candles")),
                           ("+2 Honeysuckle", (2, "Honeysuckle", None))):
            self.assertEqual(parse_gain(text), gain, text)

    def test_what_is_no_item(self):
        for text in ("+1,354 Honey (from Pumpkin Patch)", "+1,354 Hone (from Pum kin Patch)", "+1 Haste", "+5 Bond",
                     "+60 White Pollen (from Stockings)", "+1 Comforting Nectar", "+4 Balloon Blessing", "+1 Red Boost",
                     "noam1127 has planted a Sprout in the Clover Field!", "5 players have found a Treat", "", "+", "+1",
                     "You died! Your bees must recover at the hive.", "+1 (from Stockings)", "I have planted a Sprout"):
            self.assertIsNone(parse_gain(text), text)

    def test_the_readings_of_one_line(self):
        self.assertEqual([line[:3] for line in one_look(HONEY_AND_TREAT)], [(0, None, None), (1, "Treat", "Cactus Field")])
        look = one_look([(100, "+1 Treat"), (103, "+1 Trea (from Stockings)"), (98, "1 reat"), (131, "x"), (131, "y"), (131, "y")])
        self.assertEqual(look, [(1, "Trea", "Stockings", "+1 Trea (from Stockings)"), (0, None, None, "x")])

    def test_rows_of_the_feed(self):
        frame = screen("feed_honey")
        lines = [{"text": t, "words": [{"t": t, "x": 5, "y": y}]} for y, t in HONEY_AND_TREAT] + [{"text": "odd"}]
        self.assertEqual(feed_rows(frame, lambda crop, masks: {"lines": lines}), [*HONEY_AND_TREAT, (0, "odd")])
        self.assertEqual(feed_lines(frame, lambda crop: {"lines": lines})[-2:], ["+1 Treat (from Cactus Field)", "odd"])
        for nothing, found in ((None, None), ({}, [])):  # the reader failed, or there was nothing to read
            self.assertEqual(feed_rows(frame, lambda crop, masks, r=nothing: r), found)
            self.assertEqual(feed_lines(frame, lambda crop, masks, r=nothing: r), [])


class Counting(unittest.TestCase):
    def test_three_things(self):
        for source in ("Stockings", "Brown Bear's Stockings", "Stockinqs", "5tockings", "Stock ings", "Stckings"):
            look = [f"+1 Elf Cap (from {source})", f"+1 Treat (from {source})", f"+1 Oil (from {source})"]
            self.assertEqual(after_e(look).items(), [("Oil", 1)])  # the only one in the tracker's list
            drops = after_e(look, look)
            self.assertEqual((drops.count(), drops.looks), (3, 2), source)
            self.assertEqual(drops.items(), [("Elf Cap", 1), ("Treat", 1), ("Oil", 1)])

    def test_a_misread_name_is_no_other_item(self):
        """One wrong letter in a short name made a third item of two, and the last one was left lying there."""
        treat, oil = "+1 Treat (from Stockings)", "+1 Oil (from Stockings)"
        for wrong in ("Oll", "OiI", "0il", "Ojl"):
            drops = after_e([treat, oil], [treat, f"+1 {wrong} (from Stockings)"], [treat, oil])
            self.assertEqual((drops.count(), drops.items()), (2, [("Treat", 1), ("Oil", 1)]), wrong)

    def test_a_beequip_said_twice_over(self):
        look = ["+1 Treat (from Stockings)", "+1 Elf Cap (from Stockings)", "You found a Beequip!"]
        self.assertEqual(after_e(look, look).count(), 2)
        for first, second in (("Glue", "Oil"), ("Treat", "Oil")):  # the Treat isn't in the list, but it is no Beequip
            look = [f"+1 {first} (from Stockings)", f"+1 {second} (from Stockings)", "You found a Beequip!"]
            self.assertEqual(after_e(look, look).count(), 3)
            slip = [look[0], "+1 Ojl (from Stockings)", look[2]]
            self.assertEqual(after_e(["+1 Trea (from Stockings)"] if first == "Treat" else [], look, slip, look).count(), 3)

    def test_the_real_stockings(self):
        """What the reader made of the feed on 26 December 2026, a second between two looks."""
        mitten, converter, ticket = ("+1 Single Mitten (from Stocking) (Sent To Beequip Inbox)",
                                     "+1 Micro-Converter (from Stocking)", "+1 Ticket (from Stocking)")
        looks = [[], [(258, mitten), (258, "+1 -Slnqle Mitten :frorr: Stock;ng) :sent To Beeql.:lp Inbox:")],
                 [(262, mitten), (262, "+E Sgngle Mitten (from Stocking} (Sent To Beequip inbox)")],
                 [(232, mitten), (258, converter), (232, "+1 S\u00e5nqle Mitten ifrom Stockinq.t (Sent To Bee quip (nbox)")],
                 [(232, mitten), (258, "+1 Micro-Converter (from Stockin )"), (258, converter)],
                 [(204, mitten), (230, converter), (258, ticket), (204, "+: b:nq19 Mitten %tocklnq: 1139nt Tc"),
                  (204, "+1 Sing(e Mitten (from Stocking) (Sent To Beequip Inbox)")],
                 [(200, "+1 Single Mitten (from SteekinqjiSent To Beequip Inbox)"), (228, "+1 Micro-Converter (from Stock\\nq)"),
                  (258, ticket), (202, "o Beequip Inbox)"), (228, "+1 Micro\u2022Converter (from Stockin )")],
                 [(229, converter), (258, ticket), (260, "+1 Ticket (from Stockin")]]
        for seen, count in ((looks, 3), (looks[:5], 2)):  # the Ticket came last
            drops = Drops(("stockings",))
            drops.press(1)
            for i, look in enumerate(seen):
                drops.add(2 + i, look)
            self.assertEqual((drops.count(), drops.new_rows), (count, [mitten, converter, ticket][:count]))
            self.assertEqual(drops.items(), [("Single Mitten", 1), ("Micro-Converter", 1), ("Ticket", 1)][:count])

    def test_the_same_line_many_times(self):
        looks = [["+1 Treat (from Stockings)"]] * 5 + [["+1 Trea (from Stockings)"], [], ["+1 Treat (from Stockings)"]] * 3
        drops = after_e(*looks)
        self.assertEqual((drops.count(), drops.looks, drops.items()), (1, 14, [("Treat", 1)]))

    def test_things_from_elsewhere(self):
        drops = after_e(*[["+1 Treat (from Clover Field)", "+1 Oil (from Token Link)", "+1,354 Honey (from Clover Field)",
                           "+1 Glue (from", "+1 Gumdrops (from Brown Bear)", "+1 Treat"]] * 3)
        self.assertEqual((drops.count(), drops.items()), (0, []))  # that Treat's line was cut off, for all we know

    def test_what_was_there_before(self):
        drops = after_e(*[["+29 Blueberries", "+1 Oil (from Stockings)", "A new Beequip!"]] * 3,
                        before=["+29 Blueberries", "+1 Oil (from Stockings)", "A new Beequip!"])
        self.assertEqual((drops.count(), drops.new_rows), (0, []))

    def test_a_picture_from_before_e_that_was_read_after_it(self):
        drops = Drops(["stockings"])
        drops.press(5)
        drops.add(4.9, rows("+1 Oil"))
        for t in (6, 7):
            drops.add(t, rows("+1 Oil"))
        self.assertEqual((drops.count(), drops.looks), (0, 2))

    def test_lines_without_a_source(self):
        """Believed when they were read twice."""
        self.assertEqual(after_e(["+1 Treat"]).count(), 0)
        drops = after_e(*[["+1 Treat", "somebody123 found a Beequip!"]] * 2)
        self.assertEqual((drops.count(), drops.items()), (2, [("Treat", 1), ("Beequip", 1)]))  # and nobody's name

    def test_more_than_one_of_a_thing(self):
        def one(text):
            return [[text]] * 2
        self.assertEqual(after_e(["+1 Gumdrops (from Stockings)"] * 2).items(), [("Gumdrops", 2)])
        counts_up = after_e(*one("+1 Gumdrops (from Stockings)"), *one("+2 Gumdrops (from Stockings)"))
        self.assertEqual((counts_up.count(), counts_up.items()), (2, [("Gumdrops", 2)]))
        at_once = after_e(*one("+5 Gumdrops (from Stockings)"))
        self.assertEqual((at_once.count(), at_once.items()), (1, [("Gumdrops", 5)]))
        slip = after_e(*one("+1 Gumdrops (from Stockings)"), ["+7 Gumdrops (from Stockings)"])
        self.assertEqual((slip.count(), slip.items()), (1, [("Gumdrops", 1)]))

    def test_waxes_by_amount(self):
        def candles(*looks):
            return after_e(*looks, words=["candles"], by="amount", only="wax").count()
        three = ["+3 Soft Wax (from Honeyday Candles)", "+5 Treat (from Honeyday Candles)"]
        self.assertEqual((candles(three), candles(three, three)), (1, 3))
        self.assertEqual(candles(["+1 Hard Wax (from Candles)"] * 3), 3)
        self.assertEqual(candles(*[[f"+{n} Hard Wax (from Candles)"] for n in (1, 1, 2, 2)]), 2)

    def test_new_rows_for_the_log(self):
        drops = after_e(*[["+1 Treat (from Clover Field)", "+1,354 Honey (from Clover Field)", "Somebody gave you a thing"]] * 4,
                        ["+1 Trea (from Clover Field)", "+2 Treat (from Clover Field)",
                         "+1 Oil (from Clover Field)"])
        self.assertEqual(drops.new_rows, ["+1 Treat (from Clover Field)", "Somebody gave you a thing",
                                          "+2 Treat (from Clover Field)", "+1 Oil (from Clover Field)"])
        many = after_e([f"+{n} Treat" for n in range(1, 40)])
        self.assertEqual(len(many.new_rows), MOST_ROWS)


class Watching(unittest.TestCase):
    def watch(self, *looks, paused=lambda: False):
        """Entered, with these looks (an exception is raised, a function called), and the last one from then on."""
        looks, self.asked, self.enough = list(looks), 0, threading.Event()

        def look():
            self.asked += 1
            if self.asked > len(looks) + 1:
                self.enough.set()
            now = looks[min(self.asked, len(looks)) - 1]
            if isinstance(now, Exception):
                raise now
            return now
        drops = Drops(["stockings"])
        drops.press(0)
        clock = iter(range(1, 10 ** 6))
        return FeedWatch(lambda: look, drops, lambda: next(clock), paused)

    def setUp(self):
        patch = mock.patch("bss.macro.drops.EVERY", 0.001)
        patch.start()
        self.addCleanup(patch.stop)

    def test_looks_until_it_is_left(self):
        with self.watch(RuntimeError("x"), None, rows("+1 Oil (from Stockings)")) as watch:
            self.assertTrue(self.enough.wait(5))
        self.assertFalse(watch._thread.is_alive())
        self.assertEqual(watch.drops.count(), 1)
        self.assertIn(watch.drops.looks, (self.asked - 2, self.asked - 3))  # not the two that saw nothing
        asked = self.asked
        threading.Event().wait(0.05)
        self.assertEqual(self.asked, asked)

    def test_nothing_is_read_while_paused(self):
        asked = threading.Event()

        def paused():
            asked.set()
            return True
        with self.watch(rows("+1 Oil (from Stockings)"), paused=paused) as watch:
            self.assertTrue(asked.wait(5))
        self.assertEqual((self.asked, watch.drops.looks), (0, 0))

    def test_a_maker_that_fails_is_asked_again(self):
        made, done = [], threading.Event()

        def make():
            made.append(1)
            if len(made) > 2:
                done.set()
            raise OSError("no window")
        with FeedWatch(make, Drops(["stockings"])) as watch:
            self.assertTrue(done.wait(5))
        self.assertEqual(watch.drops.looks, 0)

    def test_settled(self):
        now, waits = [0.0], []

        def wait(s):
            now[0] += s
            waits.append(s)
            if len(waits) == 3:
                drops.add(now[0], rows("+1 Oil (from Stockings)"))
        drops = Drops(["stockings"])
        watch = FeedWatch(None, drops, lambda: now[0])
        watch.press()
        watch.settled(1, wait)
        self.assertEqual(len(waits), 3)
        watch.settled(1, wait)
        self.assertEqual(len(waits), 3)  # there already
        watch.settled(2, wait)
        self.assertAlmostEqual(now[0], 0.6 + 1.5, delta=0.25)  # and never longer than that

    def test_the_run_has_one(self):
        self.assertLessEqual({"FeedWatch", "feed_look", "feed_watch"}, names_in(live.run.__wrapped__.__code__))

    def test_the_look_at_the_game(self):
        """Its own ScreenDriver, and a picture or a reading that fails is no look."""
        frames = [None, screen("feed_honey"), screen("feed_honey")]
        reads = [None, {"lines": [{"text": "+1 Oil", "words": [{"t": "+1", "x": 1, "y": 9}]}]}]
        with mock.patch.object(live, "ScreenDriver", lambda: types.SimpleNamespace(game_frame=lambda: frames.pop(0))):
            look = live.feed_look(lambda crop, masks: reads.pop(0))
            self.assertEqual([look(), look(), look()], [None, None, [(9, "+1 Oil")]])


if __name__ == "__main__":
    unittest.main()
