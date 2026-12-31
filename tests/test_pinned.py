import json
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Frame
from bss.core.png import load_png
from bss.macro import covered, pinned as p, quests as q

PICTURES = Path(__file__).parent / "pictures"


def lines(*texts):
    """(x, y, right, text) as they stand in the game: a heading at the left, a bar's text in the middle."""
    out, y = [], None
    for text in texts:
        head = text.startswith("#")
        second = text.startswith("+")
        text = text.lstrip("#+")
        y = 14 if y is None else y + (27 if head else 13 if second else 22)
        half = min(119, len(text) * 5 // 2)
        out.append((30, y, 30 + len(text) * 6, text) if head else (128 - half, y, 128 + half, text))
        if head:
            out.append((242, y + 2, 248, "x"))
    return out


NOW = lines("#Polar Bear. Spiced Kebab", "Defeat 2 Werewolves- 1/2", "#Bucko Bee: Petals",
            "Catch 50 Blue Bloom Petals in the Clover Field.", "+4/50", "Catch a Blue Bloom Petal in the Pineapple", "+Patch. 0/1")


def quests_of(found):
    return [p.quest_of(card) for card in p.cards(found)]


def screen(name):
    """A saved picture where it was in the game's window."""
    got = load_png(PICTURES / f"{name}.png")
    row, out = got.width * 4, bytearray(1920 * 4 * 1009)
    for y in range(got.height):
        out[(y + 92) * 1920 * 4:(y + 92) * 1920 * 4 + row] = got.bgra[y * row:(y + 1) * row]
    return Frame(1920, 1009, bytes(out))


def quest(giver, name, *texts):
    return q.Quest(giver, name, [q.parse_objective(t) for t in texts], len(texts))


def menu():
    return [quest("Honey Bee", q.HONEY_HUNT, "Collect 4,000 Honey Tokens. 3,933/4,000"),
            quest("Polar Bear", "Spiced Kebab", "Collect 50,000 Pollen from the Clover Field. Complete!", "Defeat 2 Werewolves. 1/2"),
            quest("Bucko Bee", "Petals", "Catch 690 Blue Bloom Petals. Complete!", "Catch 50 Blue Bloom Petals in the Clover Field. 1/50",
                  "Catch a Blue Bloom Petal in the Pineapple Patch. 0/1")]


class Cards(unittest.TestCase):
    def test_two_quests(self):
        polar, bucko = quests_of(NOW)
        self.assertEqual((polar.title, polar.unread, polar.done), ("Polar Bear: Spiced Kebab", 0, False))
        self.assertEqual([(o.kind, o.have, o.need) for o in polar.objectives], [("mob", 1, 2)])
        self.assertEqual((bucko.title, bucko.unread), ("Bucko Bee: Petals", 0))
        self.assertEqual([(o.field, o.have, o.need) for o in bucko.objectives], [("Clover", 4, 50), ("Pineapple", 0, 1)])

    def test_a_finished_one(self):
        polar = quests_of(lines("#Polar Bear: Spiced Kebab", "Complete! Talk to Polar Bear."))[0]
        self.assertTrue(polar.done)
        self.assertEqual(polar.turn_in_to, "Polar Bear")

    def test_a_bar_that_was_passed_over_is_known_to_be_missing(self):
        short = [line for line in NOW if "Clover" not in line[3] and line[3] != "4/50"]
        self.assertGreater(quests_of(short)[1].unread, 0)
        no_head = [line for line in NOW if "Bucko" not in line[3]]  # its bars must not count as Polar Bear's
        self.assertGreater(quests_of(no_head)[0].unread, 0)

    def test_a_beesmas_quest_and_one_with_only_a_name(self):
        found = quests_of(lines("#Bucko Bee's Snow Machine", "Grow 50 Bamboo Shoots. 10/50", "#Pollenpalooza",
                                "Share 250 Jelly Bean Tokens. 40/250"))
        self.assertEqual([x.title for x in found][0], quest("", q.beesmas_name("Bucko Bee's Snow Machine")).title)
        self.assertEqual(len(found), 2)


class Read(unittest.TestCase):
    def setUp(self):
        self.addCleanup(covered.pins_seen, 0)

    @staticmethod
    def ocr(found):
        """Of the whole list; in a strip of it that is looked at once more there is nothing."""
        return lambda frame, masks=None: {"width": frame.width, "lines": [
            {"text": t, "words": [{"x": x, "y": y, "w": right - x, "h": 10}]} for x, y, right, t in found
            if frame.width == p.WIDTH]}

    @staticmethod
    def strips(found, all_of_it):
        """What stands in the game is all_of_it, and the look at the whole list finds only found."""
        def ocr(f):
            if f.width == p.WIDTH:
                return Read.ocr(found)(f)
            top = max(y for _x, y, _r, _t in found if y < 250) + 9
            for _ in range(ocr.looks):
                top = max([y for _x, y, _r, _t in all_of_it if top <= y < top + 34], default=top) + 9
            ocr.looks += 1
            return {"width": f.width, "lines": [
                {"text": t, "words": [{"x": 2 * x, "y": 2 * (y - top), "w": 2 * (right - x), "h": 20}]}
                for x, y, right, t in all_of_it if top <= y < top + 34]}
        ocr.looks = 0
        return ocr

    def test_the_list_beside_the_closed_menu(self):
        frame = Frame(1920, 1009, b"\0" * (1920 * 4 * 1009))
        self.assertEqual([x.title for x in p.read(frame, self.ocr(NOW))], ["Polar Bear: Spiced Kebab", "Bucko Bee: Petals"])
        self.assertEqual(covered.pins_end(0), p.TOP + NOW[-1][1] + 24)
        self.assertEqual(covered.pins_end(), covered.SHORT)
        self.assertEqual(p.read(frame, self.ocr([])), [])
        self.assertEqual(covered.pins_end(0), 0)
        self.assertIsNone(p.read(None, self.ocr(NOW)))
        self.assertIsNone(p.read(frame, lambda f: None))
        self.assertIsNone(p.read(frame, self.ocr([(90, 14, 200, "Loading the menu")])))

    def test_a_dropped_line_never_makes_the_rest_look_done(self):
        """Read by the whole way, with each line passed over in turn, and each bar: nothing unfinished may count as done."""
        frame = Frame(1920, 1009, b"\0" * (1920 * 4 * 1009))
        whole = lines("#Bucko Bee: Petals", "Collect 200 Blueberries. 10/200", "Catch 50 Blue Bloom Petals in the Clover Field.",
                      "+4/50", "Catch a Blue Bloom Petal in the Pineapple", "+Patch. 0/1",
                      "#Polar Bear: Spiced Kebab", "Complete! Talk to Polar Bear.")
        state = [quest("Bucko Bee", "Petals", "Collect 200 Blueberries. 10/200",
                       "Catch 50 Blue Bloom Petals in the Clover Field. 4/50",
                       "Catch a Blue Bloom Petal in the Pineapple Patch. 0/1"), quest("Polar Bear", "Spiced Kebab",
                                                                                      "Defeat 2 Werewolves. 1/2")]
        texts = [i for i, line in enumerate(whole) if line[3] != "x"]
        for lost in [{i} for i in texts] + [set(pair) for pair in zip(texts, texts[1:])]:
            found = p.read(frame, self.ocr([line for i, line in enumerate(whole) if i not in lost]))
            new = p.update(state, found) if found else None
            if new is not None:
                self.assertFalse(any(o.done for o in new[0].objectives) or new[0].done, [whole[i][3] for i in lost])
            mine = p.named(found, "Bucko Bee: Petals")
            self.assertFalse(mine and mine.done, [whole[i][3] for i in lost])

    def test_a_bar_passed_over_at_the_end_is_looked_for_once_more(self):
        frame = Frame(1920, 1009, b"\0" * (1920 * 4 * 1009))
        for lost in (1, 2, 4):  # its second line, the last bar, the last two
            found = p.read(frame, self.strips(NOW[:-lost], NOW))
            self.assertEqual([(x.unread, [(o.have, o.need) for o in x.objectives]) for x in found],
                             [(0, [(1, 2)]), (0, [(4, 50), (0, 1)])], lost)

    def test_words_of_the_game_further_down_are_not_the_lists(self):
        frame = Frame(1920, 1009, b"\0" * (1920 * 4 * 1009))
        found = p.read(frame, self.ocr(NOW + [(100, 300, 160, "+11.6k")]))
        self.assertEqual([x.unread for x in found], [0, 0])

    def test_progress_that_was_misread_is_looked_at_larger(self):
        frame = Frame(1920, 1009, b"\0" * (1920 * 4 * 1009))
        bad = NOW[:-1] + [(105, NOW[-1][1], 156, "Patch- on")]

        def ocr(f):
            if f.width == p.WIDTH or f.height > 70:
                return self.ocr(bad)(f)
            return {"lines": [{"text": "Patch. 0/1" if f.width == 3 * p.CROSS_X else "Patch- on", "words": []}]}
        self.assertEqual(p.read(frame, ocr)[1].objectives[1].need, 1)


class Update(unittest.TestCase):
    def test_progress(self):
        new = p.update(menu(), quests_of(NOW))
        self.assertEqual([o.have for o in new[2].objectives[1:]], [4, 0])
        self.assertEqual([x.done for x in new], [False, False, False])
        self.assertEqual(new[0], menu()[0])

    def test_what_is_not_shown_any_more_is_done(self):
        found = quests_of([line for line in NOW if "Clover" not in line[3] and line[3] != "4/50"][:5] + [
            (20, 85, 238, "Catch a Blue Bloom Petal in the Pineapple"), (105, 98, 156, "Patch. 0/1")])
        self.assertEqual(found[1].unread, 0)
        new = p.update(menu(), found)
        self.assertEqual([o.done for o in new[2].objectives], [True, True, False])
        self.assertFalse(new[2].done)

    def test_two_that_ask_for_the_same_are_told_apart_by_the_amount(self):
        both = [quest("Bucko Bee", "Scavenge", "Collect 1,155 Blue Ability Tokens. 3/1,155", "Collect 155 Blueberry Tokens. 3/155")]
        one = quests_of(lines("#Bucko Bee: Scavenge", "Collect 155 Blueberry Tokens. 9/155"))
        new = p.update(both, one)
        self.assertEqual([(o.done, o.have) for o in new[0].objectives], [(True, 1155), (False, 9)])
        self.assertEqual(p.update(new, one), new)  # and the next look needs no menu either

    def test_a_word_that_came_out_wrong(self):
        state = [quest("Polar Bear", "Mashed Blooms", "Collect 90,000 Pollen from the Pumpkin Patch. 0/90,000",
                       "Catch 100 White Bloom Petals. 0/100", "Catch 10 Cyan Bloom Petals. 0/10", "Defeat 1 Spider. 0/1")]
        for bad in ("Catch 10 cm Bloom Peta. 3/10", "Defeat 1 spidg. 0/1", "Catch 100 Whe Bloom Petals. 5/100"):
            good = [o.text for o in state[0].objectives]
            i = next(i for i, text in enumerate(good) if text.split()[1] == bad.split()[1])
            new = p.update(state, [quest("Polar Bear", "Mashed Blooms", *good[:i], bad, *good[i + 1:])])
            self.assertEqual(new and [o.done for o in new[0].objectives], [False] * 4, bad)

    def test_a_number_that_was_not_read_is_not_the_old_one(self):
        one = quests_of(lines("#Polar Bear: Spiced Kebab", "Defeat 2 Werewolves."))
        self.assertIsNone(p.update(menu(), one)[1].objectives[1].have)

    def test_a_finished_quest_says_whom_to_talk_to(self):
        done = quests_of(lines("#Polar Bear: Spiced Kebab", "Complete! Talk to Polar Bear."))
        new = p.update(menu(), done)
        self.assertTrue(new[1].done)
        self.assertEqual((new[1].turn_in_to, new[1].takes), ("Polar Bear", False))
        self.assertEqual(p.update(new, done), new)

    def test_only_the_menu_can_tell(self):
        a_new_one = quests_of(lines("#Polar Bear: Ladybug Poppers", "Defeat 30 Ladybugs. 0/30"))
        self.assertIsNone(p.update(menu(), a_new_one))
        less = quests_of(lines("#Honey Bee's Honey Hunt", "Collect 4,000 Honey Tokens. 12/4,000"))
        self.assertIsNone(p.update(menu(), less))  # the same one, begun anew
        half = quests_of([line for line in NOW if line[3] != "4/50" and "Clover" not in line[3]])
        self.assertIsNone(p.update(menu(), half))

    def test_a_gift_it_asks_for_is_still_known_when_it_is_done(self):
        costs = [quest("", "Onett's Yard Art on The Lid", "Catch 250 Lobs. 1/250",
                       "Obtain a Shining Star Sticker to give to Onett. Complete!")]
        done = [q.Quest("", costs[0].name, [q.parse_objective("Complete! Talk to Onett.")], 1)]
        new = p.update(costs, done)
        self.assertTrue(new[0].done and new[0].asks_a_gift)


class FakeMenu:
    def __init__(self, screen):
        self.screen, self.asked, self.works = screen, [], True

    def pin(self, titles):
        self.asked.append(titles)
        if self.works:
            self.screen.extend(x for x in menu() if x.title in titles)
        return titles


class Tracking(unittest.TestCase):
    def tracker(self, shown):
        self.shown, self.opened, self.time = shown, [], 0.0
        self.list, self.fake = menu(), FakeMenu(shown)

        def read(only=None):
            self.opened.append(only)
            return self.list

        def wait(seconds):
            self.time += seconds
        self.addCleanup(covered.pins_seen, 0)
        return p.Tracker(self.fake, read, lambda: self.shown and list(self.shown), lambda: self.time, wait)

    def test_the_menu_is_opened_once(self):
        t = self.tracker(quests_of(NOW))
        self.assertEqual(t.look()[1], True)
        for _ in range(5):
            quests, opened = t.look()
            self.assertFalse(opened)
        self.assertEqual(quests[2].objectives[1].have, 4)
        self.time += t.OFTEN_S
        self.assertTrue(t.look()[1])
        t.stale()
        self.assertTrue(t.look()[1])
        self.assertEqual(self.opened, [None] * 3)

    def test_the_menu_when_the_last_stay_was_for_one_that_is_not_pinned(self):
        t = self.tracker(quests_of(NOW))
        t.look()
        t.working = q.HONEY_HUNT
        self.assertTrue(t.look()[1])
        t.working = "Bucko Bee: Petals"
        self.assertFalse(t.look()[1])

    def test_nothing_pinned_or_nothing_seen(self):
        for shown in ([], None):
            t = self.tracker(shown)
            t.look()
            self.assertTrue(t.look()[1])

    def test_a_quest_missing_in_the_menu_is_looked_for_in_the_menu_again(self):
        t = self.tracker(quests_of(NOW))
        t.look()
        t.stale()
        self.list = menu()[1:]
        t.look()
        self.assertTrue(t.look()[1])
        self.assertFalse(t.look()[1])

    def test_that_something_is_done_the_menu_confirms_once(self):
        t = self.tracker(quests_of(NOW))
        t.look()
        left = self.shown[1]
        self.shown[1] = q.Quest(left.giver, left.name, left.objectives[1:], 1)
        self.assertTrue(t.look()[1])
        self.list = p.update(menu(), self.shown[1:2])
        self.assertTrue(t.look()[1])
        quests, opened = t.look()
        self.assertEqual((opened, [o.done for o in quests[2].objectives[-2:]]), (False, [True, False]))

    def test_a_quest_that_says_it_is_finished_needs_no_menu(self):
        """Two pictures in a row have to say so: 24 s sooner on the way to its giver."""
        t, over = self.tracker(quests_of(NOW)), quests_of(lines("#Polar Bear: Spiced Kebab", "Complete! Talk to Polar Bear."))[0]
        t.look()
        polar, self.shown[0] = self.shown[0], over
        quests, opened = t.look()
        self.assertEqual((opened, quests[1].done, t.look()[1]), (False, True, False))
        t = self.tracker(quests_of(NOW))
        t.look()
        now, then = [over, *self.shown[1:]], [polar, *self.shown[1:]]
        pictures = [now, then]
        t.looks = lambda: pictures.pop(0)
        quests, opened = t.look()
        self.assertEqual((opened, quests[1].done), (False, False))

    def test_a_look_that_went_wrong_is_taken_again_before_the_menu_is_opened(self):
        t = self.tracker(quests_of(NOW))
        t.look()
        half = quests_of([line for line in NOW if line[3] != "4/50" and "Clover" not in line[3]])
        pictures = [half, half, quests_of(NOW)]
        t.looks = lambda: pictures.pop(0)
        self.assertFalse(t.look()[1])

    def test_what_a_stay_has_shown_to_be_done_needs_no_menu(self):
        t = self.tracker(quests_of(NOW))
        t.look()
        left, done = self.shown[1], t.quests[2].objectives[-2]
        self.shown[1] = q.Quest(left.giver, left.name, left.objectives[1:], 1)
        self.assertIsNone(t.glance())  # its bar is gone: maybe it was only passed over
        t.knows(t.quests, "Bucko Bee: Petals", done)
        self.assertEqual([o.done for o in t.glance()[2].objectives[-2:]], [True, False])
        self.assertEqual((t.look()[1], self.opened), (False, [None]))

    def test_a_list_that_can_not_be_read_soon_after_the_menu(self):
        t = self.tracker(quests_of(NOW))
        t.look()
        t.working = "Bucko Bee: Petals"
        self.shown[1] = q.Quest(self.shown[1].giver, self.shown[1].name, self.shown[1].objectives, 9)
        self.assertIsNone(t.glance())
        self.assertFalse(t.look()[1])
        self.time += t.ROUGHLY_S
        self.assertTrue(t.look()[1])

    def test_a_pinned_quest_that_is_gone_was_handed_in_by_you(self):
        t = self.tracker(quests_of(NOW))
        t.look()
        t.working = "Bucko Bee: Petals"
        t.look()
        polar = self.shown.pop(0)
        self.assertTrue(t.look()[1])
        self.assertFalse(t.look()[1])
        self.shown.insert(0, polar)
        t.look()
        pictures = [self.shown[1:], list(self.shown)]  # its heading was passed over, that's all
        t.looks = lambda: pictures.pop(0)
        self.assertFalse(t.look()[1])

    def test_pins_what_is_not_pinned_and_leaves_the_others(self):
        t = self.tracker([menu()[1]])
        self.assertEqual(t.pin(menu()[1:]), ["Polar Bear: Spiced Kebab", "Bucko Bee: Petals"])
        self.assertEqual(self.fake.asked, [["Bucko Bee: Petals"]])
        t.pin(menu()[1:])
        self.assertEqual(len(self.fake.asked), 1)

    def test_gives_up_on_one_that_does_not_get_pinned(self):
        t = self.tracker([])
        self.fake.works = False
        for _ in range(5):
            t.pin(menu()[1:2])
        self.assertEqual(len(self.fake.asked), t.TRIES)

    def test_one_whose_box_can_not_be_clicked_is_not_looked_for_before_every_stay(self):
        t = self.tracker([])
        self.fake.pin = lambda titles: self.fake.asked.append(titles) or []
        for _ in range(5):
            t.pin(menu()[1:2])
        self.assertEqual(len(self.fake.asked), t.TRIES)
        self.time += t.OFTEN_S
        t.pin(menu()[1:2])
        self.assertEqual(len(self.fake.asked), t.TRIES + 1)

    def test_no_pinning_without_seeing_the_list_nor_over_the_field(self):
        t = self.tracker(None)
        self.assertEqual((t.pin(menu()), self.fake.asked), ([], []))
        t = self.tracker([])
        covered.pins_seen(p.ROOM - 40)
        self.assertEqual((t.pin(menu()), self.fake.asked), ([], []))


class Driver:
    """The open menu as blocks: [title, ticked]. Clicks on a box turn its tick, as in the game."""

    def __init__(self, *own):
        self.own, self.clicks = [list(x) for x in own], []

        self.at = 0

    def game_window(self):
        return 1, 0, self.at, 1920, 1009

    def click(self, x, y, sure=None):
        if sure and not sure():
            return False
        self.clicks.append((x, y))
        i = (y - q.PANEL[1] - q.TICK[1]) // 100
        self.own[i][1] = not self.own[i][1]
        return True


class Pin(unittest.TestCase):
    def menu(self, *own):
        d = Driver(*own)
        m = q.QuestMenu(d, None, lambda s: None)
        blocks = lambda: [q.Block(100 * i, 100 * i + 90, True, False, [], q.Quest(*t.split(": ")))
                          for i, (t, _on) in enumerate(d.own)]
        m._open, m._blocks = lambda: True, blocks
        m._screen = lambda: (blocks(), [])
        m._ticked = lambda b: d.own[b.top // 100][1]
        m._search = lambda title: m._find(blocks(), title)
        self.hidden = []
        m.hide = lambda: self.hidden.append(1)
        return m, d

    def test_clicks_the_empty_box_once(self):
        m, d = self.menu(["Polar Bear: Spiced Kebab", True], ["Bucko Bee: Petals", False])
        self.assertEqual(m.pin(["Bucko Bee: Petals"]), ["Bucko Bee: Petals"])
        self.assertEqual([x[1] for x in d.own], [True, True])
        self.assertEqual((len(d.clicks), len(self.hidden)), (1, 1))

    def test_never_a_ticked_one_nor_one_that_can_not_be_told(self):
        for state in (True, None):
            m, d = self.menu(["Bucko Bee: Petals", state])
            self.assertEqual((m.pin(["Bucko Bee: Petals"]), d.clicks), ([], []))

    def test_you_ticked_it_during_a_pause_right_before_the_click(self):
        m, d = self.menu(["Bucko Bee: Petals", False])
        click = d.click

        def paused(x, y, sure=None):
            d.own[0][1] = True
            return click(x, y, sure)
        d.click = paused
        self.assertEqual((m.pin(["Bucko Bee: Petals"]), d.clicks, d.own[0][1]), ([], [], True))

    def test_the_window_was_moved_during_a_pause_right_before_the_click(self):
        """100 lower, the box of the quest above is where the click would go."""
        m, d = self.menu(["Polar Bear: Spiced Kebab", True], ["Bucko Bee: Petals", False])
        click = d.click

        def paused(x, y, sure=None):
            d.at = 100
            return click(x, y, sure)
        d.click = paused
        self.assertEqual((m.pin(["Bucko Bee: Petals"]), d.clicks), ([], []))
        self.assertEqual([x[1] for x in d.own], [True, False])

    def test_the_menu_is_closed_even_when_it_did_not_open_well(self):
        m, d = self.menu(["Bucko Bee: Petals", False])
        m._open = mock.Mock(side_effect=OSError)
        with self.assertRaises(OSError):
            m.pin(["Bucko Bee: Petals"])
        self.assertEqual((d.clicks, len(self.hidden)), ([], 1))

    def test_the_boxes_in_the_game(self):
        for name, want in (("menu_beesmas", [False] * 3), ("menu_ticked", [True, False])):
            panel = q.QuestMenu._panel(screen(name))[0]
            self.assertEqual([q.ticked(panel, b) for b in q.blocks(panel) if b.head], want, name)

    def test_ticked(self):
        grey, white = bytes((127, 119, 106, 255)), b"\xff" * 4
        def panel(colour, tick=0):
            rows = [[colour] * 306 for _ in range(60)]
            for i in range(tick):
                rows[10 + q.TICK[1] - 5 + i % 11][q.TICK[0] - 5 + i // 11] = white
            return Frame(306, 60, b"".join(b"".join(row) for row in rows))
        block = q.Block(10, 50, True, False, [])
        self.assertIs(q.ticked(panel(grey), block), False)
        self.assertIs(q.ticked(panel(grey, 19), block), True)
        self.assertIsNone(q.ticked(panel(grey, 3), block))
        self.assertIsNone(q.ticked(panel(white), block))
        self.assertIsNone(q.ticked(panel(grey), q.Block(50, 60, True, False, [])))


class Watch(unittest.TestCase):
    def watch(self, seen):
        self.menu = types.SimpleNamespace(show=lambda t: self.opened.append(t) or True, hide=lambda: True, shown=None)
        self.opened, self.seen = [], seen
        w = q.QuestWatch(self.menu, None, "Bucko Bee: Petals", menu()[2].objectives[1], pins=lambda t: self.seen)
        w._start = lambda: None
        return w

    def test_pinned_the_menu_stays_closed(self):
        w = self.watch(quests_of(NOW)[1])
        self.assertFalse(w.open())
        self.assertTrue(w.pinned and not w.lost and not w.gave_up)
        w.saw(quests_of(NOW)[1])
        self.assertEqual((w.progress, w.done), ((4, 50), None))
        self.assertEqual(self.opened, [])

    def test_done_before_the_first_look(self):
        """On the way there: its line isn't in the list any more, or all of the quest is done. The menu stays closed."""
        petals = menu()[2].objectives[1]
        before = quests_of(NOW)[1]
        rest = [o for o in before.objectives if not q._same(o.text, petals.text)]
        self.assertTrue(rest)
        gone = q.replace(before, objectives=rest, boxes=len(rest))
        w = self.watch(gone)
        self.assertFalse(w.begin())  # not known how many there were: it may be another quest's list
        w.parts = len(before.objectives)
        self.assertTrue(w.begin())
        for done in (None, None, "quest objective done"):
            w.saw(gone)
            self.assertEqual(w.done, done)
        whole = quests_of(lines("#Bucko Bee: Petals", "Complete! Talk to Bucko Bee."))[0]
        w = self.watch(whole)
        self.assertFalse(w.open())
        w.saw(whole), w.saw(whole)
        self.assertEqual((w.done, w.over, self.opened), ("quest objective done", "Bucko Bee: Petals", []))

    def test_it_looks_more_often_when_it_is_about_to_be_done(self):
        def pollen(have, need=36_000_000):
            return q.Quest("Bucko Bee", "Petals", [q.parse_objective(f"Collect {need:,} Pollen from the Rose Field. {have:,}/{need:,}")], 1)
        for need, haves, soon in ((90_000, (), True), (36_000_000, (), False), (36_000_000, (1_000_000, 5_000_000), False),
                                  (36_000_000, (28_000_000, 32_000_000), True), (36_000_000, (35_500_000,), True)):
            now = [0.0]
            w = self.watch(pollen(0, need))
            w.objective, w.now = pollen(0, need).objectives[0], lambda: now[0]
            w.open()
            for have in haves:
                now[0] += 4
                w.saw(pollen(have, need))
            self.assertEqual(w._soon(), soon, (need, haves))

    def test_another_pinned_quest_is_finished(self):
        """The bamboo for one served the other as well. Two looks in a row, and only what may be handed in."""
        w, listed = self.watch(quests_of(NOW)[1]), quests_of(NOW)
        listed[0] = quests_of(lines("#Polar Bear: Spiced Kebab", "Complete! Talk to Polar Bear."))[0]
        w.beside = lambda seen: next((x.title for x in seen if x.done), None)
        w.open()
        for seen in (listed, quests_of(NOW), listed, None, listed):
            w.saw_beside(seen)
            self.assertIsNone(w.done)
        w.saw_beside(listed, turn=-1)  # begun before the menu was opened
        self.assertIsNone(w.done)
        w.saw_beside(listed)
        self.assertEqual((w.done, w.called, w.over),
                         ("Polar Bear: Spiced Kebab is finished", True, "Polar Bear: Spiced Kebab"))
        w.open()
        w.beside = lambda seen: 1 / 0
        w.saw_beside(listed)
        self.assertEqual((w.done, w.over, w.error), (None, None, "ZeroDivisionError: division by zero"))

    def test_the_thread_reads_the_list_once_for_both(self):
        looks, listed = [], quests_of(lines("#Polar Bear: Spiced Kebab", "Complete! Talk to Polar Bear.")) + quests_of(NOW)[1:]
        eyes = types.SimpleNamespace(pinned_list=lambda: looks.append(1) or listed)
        w = q.QuestWatch(None, lambda: eyes, "Bucko Bee: Petals", menu()[2].objectives[1], pins=lambda t: quests_of(NOW)[1])
        w.CONFIRM, w.beside = 0.01, lambda seen: next((x.title for x in seen if x.done), None)
        w.open()
        w._thread.join(5)
        self.assertEqual((w.done, w.progress, len(looks)), ("Polar Bear: Spiced Kebab is finished", (4, 50), 2))

    def test_another_line_that_asks_for_as_much_is_not_the_finished_one(self):
        """2026-12-28: the petals were done and gone from the list, and the next 999 was taken for them for 8 minutes."""
        petals, *others = [q.parse_objective(t) for t in (
            "Catch 999 Yellow Bloom Petals. 997/999", "Collect 999 Honey Tokens in the Hub Field. 0/999",
            "Collect 999 Honey Gift Lobs. 0/999", 'Discover "The Handsome" Hive Combo. 0/1')]
        misread = q.parse_objective("Cxtqh 999 Yelqxw Blxxm Pxtajs. 998/999")

        def wreath(*lines):
            return q.Quest("", "Honey Bee's Honey Wreath?", list(lines), len(lines))
        w = self.watch(wreath(petals, *others))
        w.title, w.objective = "Honey Bee's Honey Wreath?", petals
        w.open()
        w.saw(wreath(misread, *others))  # over a field some letters come out wrong: still the one
        self.assertEqual((w.progress, w.done), ((998, 999), None))
        for _ in range(3):
            self.assertIsNone(w.done)
            w.saw(wreath(*others))
        self.assertEqual((w.progress, w.done), ((999, 999), "quest objective done"))

    def test_progress_never_goes_back(self):
        w = self.watch(quests_of(NOW)[1])
        w.open()
        for text, want in (("14/50", (14, 50)), ("4/50", (14, 50)), ("15/50", (15, 50))):
            w.saw(q.Quest("Bucko Bee", "Petals", [
                q.parse_objective(f"Catch 50 Blue Bloom Petals in the Clover Field. {text}")], 1))
            self.assertEqual(w.progress, want)

    def test_its_bar_gone_means_done_when_the_others_are_there(self):
        w = self.watch(quests_of(NOW)[1])
        w.open()
        left = q.Quest("Bucko Bee", "Petals", [q.parse_objective("Catch a Blue Bloom Petal in the Pineapple Patch. 0/1")], 1)
        for _ in range(2):
            w.saw(left)
        self.assertIsNone(w.done)
        w.saw(left)
        self.assertEqual(w.done, "quest objective done")

    def test_not_when_it_is_there_with_a_word_misread(self):
        w = self.watch(quests_of(NOW)[1])
        w.open()
        for _ in range(4):
            w.saw(q.Quest("Bucko Bee", "Petals", [q.parse_objective("Catch 50 Blue Bloom Petals in the over Fiel 8/50")], 1))
        self.assertEqual((w.done, w.progress), (None, (8, 50)))

    def test_not_when_a_bar_was_passed_over(self):
        w = self.watch(quests_of(NOW)[1])
        w.open()
        left = q.Quest("Bucko Bee", "Petals", [q.parse_objective("Catch a Blue Bloom Petal in the Pineapple Patch. 0/1")], 2)
        for _ in range(5):
            w.saw(left)
        self.assertEqual((w.done, w.lost), (None, True))
        self.assertFalse(w.again())  # it shows again
        self.assertTrue(w.pinned and not w.lost)
        self.seen = None
        w.saw(None), w.saw(None), w.saw(None)
        self.assertTrue(w.again())  # not any more: the menu, as before
        self.assertEqual((w.pinned, self.opened), (False, ["Bucko Bee: Petals"]))

    def test_all_done(self):
        w = self.watch(quests_of(NOW)[1])
        w.open()
        for _ in range(2):
            w.saw(quests_of(lines("#Bucko Bee: Petals", "Complete! Talk to Bucko Bee."))[0])
        self.assertEqual(w.done, "quest objective done")

    def test_not_pinned_it_opens_the_menu(self):
        w = self.watch(None)
        self.assertTrue(w.open())
        self.assertEqual((w.pinned, self.opened), (False, ["Bucko Bee: Petals"]))


class InTheRun(unittest.TestCase):
    """live.make_tasks with a pinned.Tracker."""

    def setUp(self):
        from bss.macro import live, settings as st
        self.live = live
        self.talks = {}
        self.ctx = types.SimpleNamespace(state={}, live=mock.Mock(), log=mock.Mock(),
                                         errands=types.SimpleNamespace(talks=lambda: self.talks))
        self.pins = mock.Mock()
        self.pins.look.return_value = (menu(), False)
        settings = {**json.loads(json.dumps(st.DEFAULTS)), "mode": "quests", "auto_quests": ["Bucko Bee"]}
        self.menu_read = mock.Mock()
        self.task = live.make_tasks(self.ctx, settings, None, (), {}, self.menu_read, pins=self.pins)[-1]

    def test_only_a_look_at_the_menu_tells_which_machines_are_unlocked(self):
        with mock.patch("bss.macro.errands.menu_seen") as seen:
            self.assertEqual(self.task.read(self.ctx), menu())
            seen.assert_not_called()
            self.pins.look.return_value = (menu(), True)
            self.task.read(self.ctx)
            seen.assert_called_once()
        self.menu_read.assert_not_called()
        self.assertEqual(self.ctx.live.quests.call_count, 2)
        self.pins.stale.assert_not_called()

    def test_after_a_talk_the_menu_is_asked(self):
        self.talks = {"Bucko Bee": ("Petals", 1.0, True)}
        with mock.patch("bss.macro.errands.menu_seen"):
            self.task.read(self.ctx)
        self.pins.stale.assert_called_once()

    def test_after_a_trip_too_however_it_went(self):
        with mock.patch.object(self.live, "trips_for", return_value={"turn_in": mock.Mock(side_effect=OSError)}):
            from bss.macro import settings as st
            settings = {**json.loads(json.dumps(st.DEFAULTS)), "mode": "quests"}
            task = self.live.make_tasks(self.ctx, settings, None, (), {}, self.menu_read, pins=self.pins)[-1]
        with self.assertRaises(OSError):
            task.trips["turn_in"](self.ctx, None)
        self.pins.stale.assert_called_once()

    def test_what_gets_pinned(self):
        """The one it goes for first, then those of the givers it works for; no others and none that is done."""
        quests = menu() + [quest("Bucko Bee", "Picnic", "Collect 5 Pollen from the Clover Field. Complete!")]
        self.task.pin(quests, types.SimpleNamespace(quest=quests[1]))
        self.assertEqual([x.title for x in self.pins.pin.call_args.args[0]], ["Polar Bear: Spiced Kebab", "Bucko Bee: Petals"])
        self.assertEqual(self.pins.working, "Polar Bear: Spiced Kebab")

    def test_trouble_with_it_ends_nothing_but_a_stop_does(self):
        self.pins.pin.side_effect = ValueError("x")
        self.task.pin(menu(), None)
        self.assertEqual(self.ctx.log.call_args.args[0], "warn")
        self.pins.pin.side_effect = self.live.StopRequested
        with self.assertRaises(self.live.StopRequested):
            self.task.pin(menu(), None)


if __name__ == "__main__":
    unittest.main()
