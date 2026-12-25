"""The quest menu left open in a field: finding one quest in it, reading it at a glance, and leaving when it is done."""

import re
import threading
import types
import unittest

from bss.core.contracts import Frame, StopRequested
from bss.macro import quests as q
from bss.macro.crab import Crab

GREEN = (142, 222, 102)  # one of the colours a finished box goes through


def box(text, second="Complete!", filled=None):
    """A box of the menu: its two lines, and how far its bar is (None: finished)."""
    return text, second, filled


BUCKO = ("Bucko Bee: Goo", [
    box("Collect 36.000.000 Goo from Blue Flowers.", "9.000.000/36,000.000", 0.25),
    box("Collect 95 Blueberry Tokens."),
    box("Defeat 80 Ants.", "20/80", 0.25)])
RILEY = ("Riley Bee: Extraction", [
    box("Collect 32,000.000 Red Pollen from the", "Clover Field. 0/32.0009000", 0.0),
    box("Collect 32,000.000 Red Pollen from the", "Cactus Field. 16.000.000/32.000.000", 0.5),
    box("Collect 32,000.000 Red Pollen from the", "Pumpkin Patch. Complete!")])
POLAR = ("Polar Bear: Extreme Stir-Fry", [
    box("Collect 220.000 Pollen from the Cactus Field."), box("Collect 160.000 Pollen from the Bamboo Field.",
                                                               "0/160.000", 0.0),
    box("Collect 80.000 Pollen from the Dandelion", "Field. Complete!"), box("Defeat 2 Spiders.", "0/2", 0.0),
    box("Defeat 6 Scorpions.", "2/6", 1 / 3), box("Defeat 2 Werewolves.")])
TALL = ("Epistemological Endeavor", [box(f"Collect {n} Honey Tokens.", f"0/{n}", 0.0) for n in range(100, 118)] + [
    box("Defeat 10 Werewolves.", "0/10", 0.0)])
SOLO = ("Brown Bear: Solo", [box("Collect 150.000.000 Blue Pollen.", "0/150.000.000", 0.0)])


class Game:
    """The quest menu as the game draws it, what the reader makes of it, and the mouse. Only what is on the screen
    can be known from it."""
    SEASON = re.compile("'s ")

    def __init__(self, *quests, notch=80, opened=False, at=0):
        self.quests, self.notch, self.opened, self.at = list(quests), notch, opened, at
        self.clicks, self.wheels, self.misread, self.shift = [], [], {}, 0
        self.stuck = False  # the button does nothing
        self.window, self.title, self.lost = True, 0, 0  # title: how tall it is; lost: scrolls that do nothing

    def rows(self):
        """[(top, kind, what)] from the top of the menu's contents."""
        y, out = 10 + self.title, []
        for heading, boxes in self.quests:
            out.append((y, "head", heading))
            y += 40
            for b in boxes:
                out.append((y, "box", b))
                y += 50
            out.append((y, "end", None))
            y += 10
        self.length = y
        return out

    # the driver
    def game_window(self):
        return 1, 100, 50, 1920, 1009

    def game_frame(self):
        return types.SimpleNamespace(height=1009, crop=self.crop) if self.window else None

    def click(self, x, y):
        self.clicks.append((x - 100, y - 50))
        if not self.stuck:
            self.opened = not self.opened

    def wheel(self, _x, _y, notches):
        self.wheels.append(notches)
        self.rows()
        if self.lost:
            self.lost -= 1
        elif self.opened:
            self.at = max(0, min(self.length - 720, self.at - notches * self.notch))

    def crop(self, _x, _y, w, h):
        rows = [[(0, w, (20, 20, 30))] for _ in range(h)]  # what is painted in each, the last on top
        heading = None

        def paint(top, tall, x0, x1, colour):
            for y in range(max(0, top - self.at), min(h, top - self.at + tall)):
                rows[y].append((x0, x1, colour))
        if self.opened:
            for top, kind, what in self.rows():
                if kind == "head":
                    season = self.SEASON.search(what)
                    paint(top, 30, 0, w, q.SEASON_HEAD if season else q.HEAD_COLOUR)
                    heading = top + 30
                elif kind == "end":
                    paint(heading, top - heading, 0, w, q.SEASON_SIDE if season else q.SIDE_COLOUR)
                    for y, b in boxes:
                        seam = 297 if b[2] is None else 9 + round(288 * b[2])
                        paint(y, 40, 9, seam, GREEN if b[2] is None else q.FILL)
                        paint(y, 40, seam, 297, q.RED)
                    boxes = []
                if kind == "head":
                    boxes = []
                elif kind == "box":
                    boxes.append((top, what))
        made = {}
        for row in rows:
            if tuple(row) not in made:
                out = bytearray(w * 4)
                for x0, x1, (r, g, b) in row:
                    out[x0 * 4:x1 * 4] = bytes((b, g, r, 255)) * (x1 - x0)
                made[tuple(row)] = bytes(out)
        return Frame(w, h, b"".join(made[tuple(row)] for row in rows))

    def ocr(self, frame):
        if frame.width != 306 or not self.opened:
            return {"lines": []}
        lines = []
        for top, kind, what in self.rows():
            texts = [(top + 8, what)] if kind == "head" else [(top + 6, what[0]), (top + 22, what[1])] \
                if kind == "box" else []
            lines += [(y - self.at, self.misread.get(t, t)) for y, t in texts if -10 < y - self.at < 715]
        return {"width": 306, "lines": [{"text": t, "words": [{"x": 20, "y": y, "h": 14}]} for y, t in lines if t]}

    def menu(self, wait=lambda s: None):
        return q.QuestMenu(self, self.ocr, wait)


def objective(text):
    return q.parse_objective(text)


GOO = objective("Collect 36.000.000 Goo from Blue Flowers. 0/36.000.000")


class Glance(unittest.TestCase):
    def look(self, title, *quests, at=0, **misread):
        self.game = Game(*(quests or (BUCKO, RILEY, POLAR)), opened=True, at=at)
        self.game.misread = misread.get("misread", {})
        return self.game.menu().glance(title)

    def test_the_quest_as_it_shows(self):
        quest = self.look("Bucko Bee: Goo")
        self.assertEqual((quest.title, quest.boxes, quest.done), ("Bucko Bee: Goo", 3, False))
        self.assertEqual([(o.kind, o.have, o.need, o.done, o.place) for o in quest.objectives],
                         [("goo", 9000000, 36000000, False, 0), ("tokens", None, None, True, 1),
                          ("ant", 20, 80, False, 2)])
        self.assertEqual((self.game.clicks, self.game.wheels), ([], []))

    def test_six_boxes(self):
        quest = self.look("Polar Bear: Extreme Stir-Fry", POLAR, BUCKO)
        self.assertEqual([o.done for o in quest.objectives], [True, False, True, False, False, True])

    def test_a_single_quest_leaves_most_of_the_menu_empty(self):
        self.assertEqual(self.look("Brown Bear: Solo", SOLO).objectives[0].need, 150000000)

    def test_not_on_the_screen(self):
        self.assertIsNone(self.look("Black Bear: Solo"))
        self.assertIsNone(self.look("Bucko Bee: Goo", at=30))  # its heading is over the edge: whose boxes are they?
        self.assertIsNotNone(self.look("Riley Bee: Extraction", at=30))

    def test_closed_or_no_game(self):
        game = Game(BUCKO)
        self.assertIsNone(game.menu().glance("Bucko Bee: Goo"))
        game.window = False
        self.assertIsNone(game.menu().glance("Bucko Bee: Goo"))
        game.menu().hide()
        self.assertFalse(game.menu().show("Bucko Bee: Goo"))
        self.assertEqual(game.clicks, [])  # nothing to click on

    def test_cut_off_below_it_is_never_finished(self):
        done = ("Black Bear: Long", [box(f"Collect {n} Honey Tokens.") for n in range(100, 118)])
        quest = self.look("Black Bear: Long", done)
        self.assertEqual((len(quest.objectives), quest.boxes, quest.done), (13, 14, False))

    def test_all_done(self):
        said = [box(t, "Complete! Talk to Gifted Bucko Bee.") for t, _s, _f in BUCKO[1]]
        self.assertTrue(self.look("Bucko Bee: Goo", ("Bucko Bee: Goo", said), RILEY).done)

    def test_a_round_number_with_a_digit_for_its_comma(self):
        self.assertEqual([(o.have, o.need) for o in self.look("Riley Bee: Extraction").objectives[:2]],
                         [(0, 32000000), (16000000, 32000000)])

    def test_red_in_the_box_means_unfinished_whatever_was_read(self):
        for slip in ("Complete!", "36.000.000/36,000.000", "90.000.000/36,000.000", "9.000.000/9,000.000"):
            o = self.look("Bucko Bee: Goo", misread={"9.000.000/36,000.000": slip}).objectives[0]
            self.assertEqual((o.done, o.have), (False, None), slip)

    def test_a_finished_box_whose_second_line_was_passed_over(self):
        self.assertTrue(self.look("Bucko Bee: Goo", misread={"Complete!": ""}).objectives[1].done)

    def test_green_all_over_can_still_lack_a_little(self):
        nearly = ("Bucko Bee: Goo", [box("Collect 36.000.000 Goo from Blue Flowers.", "35.990.000/36,000.000", 1.0)])
        o = self.look("Bucko Bee: Goo", nearly, RILEY, POLAR).objectives[0]
        self.assertEqual((o.have, o.done), (35990000, False))
        o = self.look("Bucko Bee: Goo", nearly, RILEY, POLAR, misread={"35.990.000/36,000.000": ""}).objectives[0]
        self.assertFalse(o.done)

    def test_an_unread_box_still_counts(self):
        quest = self.look("Bucko Bee: Goo", misread={BUCKO[1][0][0]: "", BUCKO[1][0][1]: ""})
        self.assertEqual((len(quest.objectives), quest.objectives[0].text, quest.objectives[0].done), (3, "", False))

    def test_headings_with_slips(self):
        for read in ("Bucko 8ee: Goo", "Bucko Bee Goo", "Bucko Bee: Gao"):
            self.assertIsNotNone(self.look("Bucko Bee: Goo", misread={"Bucko Bee: Goo": read}), read)
        self.assertIsNone(self.look("Riley Bee: Extraction", misread={"Riley Bee: Extraction": "xq"}))
        self.assertIsNotNone(self.look(f"Bucko Bee: {q.NAME_LOST}"))

    def test_nearly_alike_names_are_not_mixed_up(self):
        two = (("Bee Bear: Snow Job 1", SOLO[1]), ("Bee Bear: Snow Job 2", RILEY[1]))
        self.assertEqual(len(self.look("Bee Bear: Snow Job 2", *two, POLAR).objectives), 3)
        self.assertIsNone(self.look("Bee Bear: Snow Job 3", *two, POLAR))

    def test_the_same_quest_twice(self):
        """Then both count: "done" would be a guess with only one of them finished."""
        twin = (SOLO[0], [box("Collect 150.000.000 Blue Pollen.")])
        quest = self.look("Brown Bear: Solo", twin, RILEY, SOLO, POLAR)
        self.assertEqual(([o.done for o in quest.objectives], [o.place for o in quest.objectives], quest.boxes),
                         ([True, False], [0, 1], 2))

    def test_the_menu_sliding_in_is_not_open_yet(self):
        frame = Game(BUCKO, RILEY, POLAR, opened=True).crop(0, 0, 306, 720)
        moved = b"".join(frame.bgra[y * 306 * 4 + 32:(y + 1) * 306 * 4] + bytes(32) for y in range(720))
        self.assertEqual(q.blocks(Frame(306, 720, moved)), [])


class Show(unittest.TestCase):
    def show(self, title, *quests, **kw):
        self.game = Game(*quests, **kw)
        self.menu = self.game.menu()
        return self.menu.show(title)

    def whole(self, title):
        """All of the quest is on the screen."""
        quest = self.menu.glance(title)
        return quest is not None and not quest.unread

    def test_opens_and_stays_open(self):
        self.assertTrue(self.show("Bucko Bee: Goo", BUCKO, RILEY, POLAR))
        self.assertEqual((self.game.clicks, self.game.wheels, self.game.opened), ([q.BUTTON], [], True))
        self.assertTrue(self.whole("Bucko Bee: Goo"))
        self.assertEqual(self.menu.shown.title, "Bucko Bee: Goo")

    def test_further_down(self):
        many = [(f"Black Bear: Number {'abcdefghij'[i]}", POLAR[1]) for i in range(8)]
        for notch in (40, 80, 120):
            self.assertTrue(self.show("Riley Bee: Extraction", BUCKO, *many, RILEY, SOLO, notch=notch), notch)
            self.assertTrue(self.whole("Riley Bee: Extraction"), notch)

    def test_further_up(self):
        many = [(f"Black Bear: Number {'abcdefghij'[i]}", POLAR[1]) for i in range(10)]
        self.assertTrue(self.show("Bucko Bee: Goo", BUCKO, *many, at=3000, opened=True))
        self.assertTrue(self.whole("Bucko Bee: Goo"))
        self.assertEqual(self.game.clicks, [])  # it was open

    def test_the_last_one(self):
        self.assertTrue(self.show("Polar Bear: Extreme Stir-Fry", TALL, BUCKO, RILEY, POLAR))
        self.assertTrue(self.whole("Polar Bear: Extreme Stir-Fry"))

    def test_taller_than_the_menu_from_its_heading_on(self):
        for notch in (40, 80, 130):
            self.assertTrue(self.show("Science Bear: Epistemological Endeavor", BUCKO, RILEY, TALL, POLAR, SOLO,
                                      notch=notch))
            quest = self.menu.glance("Science Bear: Epistemological Endeavor")
            self.assertGreaterEqual(len(quest.objectives), 10, notch)
            self.assertTrue(quest.unread)

    def test_not_there(self):
        self.assertFalse(self.show("Black Bear: Solo", BUCKO, TALL, RILEY, POLAR))
        self.assertTrue(self.menu.gone)
        self.assertFalse(self.game.opened)

    def test_a_heading_that_was_not_read_could_be_it(self):
        game = Game(BUCKO, TALL, RILEY, POLAR)
        game.misread = {"Riley Bee: Extraction": ""}
        menu = game.menu()
        self.assertFalse(menu.show("Riley Bee: Extraction"))
        self.assertFalse(menu.gone)

    def test_a_menu_that_does_not_open(self):
        game = Game(BUCKO)
        game.stuck = True
        menu = game.menu()
        self.assertFalse(menu.show("Bucko Bee: Goo"))
        self.assertEqual((len(game.clicks), menu.gone), (2, False))

    def test_nothing_is_sent_once_stopped(self):
        def stopped(_seconds):
            raise StopRequested()
        game = Game(BUCKO, TALL, RILEY)
        self.assertRaises(StopRequested, game.menu(stopped).show, "Bucko Bee: Goo")
        game.opened = True
        self.assertRaises(StopRequested, game.menu(stopped).hide)
        self.assertRaises(StopRequested, game.menu(stopped).show, "Riley Bee: Extraction")
        self.assertEqual((game.clicks, game.wheels), ([], []))

    def test_hide(self):
        game = Game(BUCKO, RILEY, opened=True)
        game.menu().hide()
        game.menu().hide()
        self.assertEqual((game.clicks, game.opened), ([q.BUTTON], False))

    def test_read_from_the_top_wherever_it_was_left(self):
        """2026-12-25: it opened in the middle, the one scroll up got lost, and Polar Bear's quest counted as gone."""
        for title in (0, 68):
            for lost in (0, 1, 2, 8):
                game = Game(BUCKO, RILEY, TALL, SOLO, POLAR, at=700)
                game.title, game.lost = title, lost
                got = game.menu().read()
                self.assertLess(len(game.wheels), 40)
                self.assertEqual([x.title for x in got], [BUCKO[0], RILEY[0], f"Science Bear: {TALL[0]}", SOLO[0], POLAR[0]], (title, lost))

    def test_hidden_where_no_heading_shows_it_goes_up_first(self):
        """The menu may open there again, and read() knows it by its headings."""
        game = Game(TALL, BUCKO, opened=True, at=100)
        game.menu().hide()
        self.assertEqual((sum(game.wheels), game.at, game.opened), (30, 0, False))


class FakeMenu:
    """show/hide for the main thread. shows: what each show() answers (then True)."""

    def __init__(self, *shows, gone=False, shown=None):
        self.shows, self.gone, self.shown, self.calls = list(shows), gone, shown, []

    def show(self, title):
        self.calls.append("show")
        answer = self.shows.pop(0) if self.shows else True
        if isinstance(answer, Exception):
            raise answer
        return answer

    def hide(self):
        self.calls.append("hide")


def read(*seconds, first="Collect 36.000.000 Goo from Blue Flowers."):
    """Bucko's quest with these second lines, as glance() gives it."""
    texts = [f"{first} {seconds[0]}"] + [f"Defeat 80 Ants. {s}" for s in seconds[1:]]
    quest = q.Quest("Bucko Bee", "Goo", [objective(t) for t in texts], len(texts))
    for i, o in enumerate(quest.objectives):
        o.place = i
    return quest


class Quiet(q.QuestWatch):
    """Without the thread: the test takes the looks itself, with saw()."""
    started = 0

    def _start(self):
        self.started += 1


class Looks(unittest.TestCase):
    def watch(self, *shows, objective=GOO, **kw):
        self.menu = FakeMenu(*shows, **kw)
        self.said = []
        return Quiet(self.menu, None, "Bucko Bee: Goo", objective, log=lambda e, **info: self.said.append((e, info)))

    def test_two_in_a_row_say_done(self):
        w = self.watch()
        self.assertTrue(w.open())
        w.saw(read("9.000.000/36.000.000", "0/80"))
        self.assertEqual((w.done, w.progress), (None, (9000000, 36000000)))
        w.saw(read("Complete!", "0/80"))
        self.assertIsNone(w.done)
        w.saw(read("9.500.000/36.000.000", "0/80"))  # that was a misread
        w.saw(read("Complete!", "0/80"))
        w.saw(None)
        w.saw(read("Complete!", "0/80"))
        self.assertIsNone(w.done)
        w.saw(read("Complete!", "0/80"))
        self.assertEqual((w.done, w.progress), ("quest objective done", (36000000, 36000000)))

    def test_the_other_boxes_do_not_matter(self):
        w = self.watch()
        w.open()
        for _ in range(3):
            w.saw(read("1.000/36.000.000", "Complete!"))
        self.assertIsNone(w.done)

    def test_several_that_ask_for_the_same_must_all_be_done(self):
        w = self.watch(objective=objective("Defeat 75 Army Ants. 0/75"))  # any ants will do, as in the check at the hive
        w.open()
        for _ in range(3):
            w.saw(read("0/36.000.000", "Complete!", "20/80"))
        self.assertEqual((w.done, w.progress), (None, (20, 80)))
        for _ in range(2):
            w.saw(read("0/36.000.000", "Complete!", "Complete!"))
        self.assertTrue(w.done)

    def test_a_misread_word_does_not_hide_the_box(self):
        w = self.watch()
        w.open()
        w.saw(read("9.000.000/36.000.000", "0/80"))
        for _ in range(4):
            w.saw(read("9.000.000/36.000.000", "0/80", first="Collect 36.000.000 Xqzv from Blue Flowers."))
        self.assertEqual((w.lost, w.progress), (False, (9000000, 36000000)))
        for _ in range(2):
            w.saw(read("Complete!", "0/80", first=""))
        self.assertTrue(w.done)

    def test_one_of_two_misread_is_not_the_other_done(self):
        w = self.watch(objective=objective("Defeat 75 Army Ants. 0/75"))
        w.open()
        w.saw(read("0/36.000.000", "Complete!", "20/80"))
        one = read("0/36.000.000", "Complete!", "20/80")
        one.objectives[2] = q.Objective("Dfxxt 8O Aqqs. 2O/8O", place=2)
        w.saw(one)
        w.saw(one)
        self.assertIsNone(w.done)

    def test_the_whole_quest_finished(self):
        w = self.watch()
        w.open()
        over = q.Quest("Bucko Bee", "Goo", [objective("Dxxqt 80 Zzz. Complete! Talk to Gifted Bucko Bee.")], 2)
        w.saw(over)
        w.saw(over)
        self.assertEqual(w.done, "quest objective done")

    def test_lost_and_shown_again(self):
        w = self.watch()
        w.open()
        w.saw(read("9.000.000/36.000.000"))
        w.saw(None)
        w.saw(None)
        self.assertFalse(w.lost)
        w.saw(None)
        self.assertTrue(w.lost)
        self.assertEqual(w.progress, (9000000, 36000000))
        self.assertTrue(w.again())
        self.assertFalse(w.lost)
        self.assertEqual(self.menu.calls, ["show", "show"])

    def test_seen_again_by_itself(self):
        w = self.watch()
        w.open()
        for _ in range(4):
            w.saw(None)
        w.saw(read("9.000.000/36.000.000"))
        self.assertFalse(w.lost)

    def test_a_quest_without_the_objective_is_a_miss(self):
        w = self.watch(objective=objective("Defeat 10 Werewolves. 0/10"))
        w.open()
        for _ in range(3):
            w.saw(read("9.000.000/36.000.000"))
        self.assertTrue(w.lost)

    def test_gives_up_after_three_failures(self):
        w = self.watch(False, False, RuntimeError("no"))
        self.assertFalse(w.open())
        self.assertTrue(w.lost)
        self.assertFalse(w.again())
        self.assertFalse(w.gave_up)
        self.assertFalse(w.again())
        self.assertEqual((w.gave_up, w.lost, w.done), (True, False, None))
        self.assertFalse(w.again())
        w.close()
        self.assertEqual(self.menu.calls, ["show"] * 3 + ["hide"])

    def test_a_failure_then_it_works(self):
        w = self.watch(False)
        self.assertFalse(w.open())
        self.assertTrue(w.again())
        self.assertEqual(w.started, 1)
        w.close()
        self.assertEqual(self.menu.calls, ["show", "show", "hide"])

    def test_shown_every_time_but_never_seen(self):
        w = self.watch()
        for show in (w.open, w.again, w.again):
            self.assertTrue(show())
            for _ in range(3):
                w.saw(None)
            self.assertTrue(w.lost)
        self.assertFalse(w.again())
        self.assertTrue(w.gave_up)
        self.assertEqual(self.menu.calls, ["show"] * 3 + ["hide"])

    def test_a_good_look_in_between_starts_the_count_again(self):
        w = self.watch()
        clock = [0.0]
        w.now = lambda: clock[0]
        w.open()
        for _ in range(6):
            clock[0] += 90
            w.saw(read("1.000/36.000.000"))
            self.assertTrue(w.again())

    def test_a_list_that_never_stays_put(self):
        w = self.watch()
        clock = [0.0]
        w.now = lambda: clock[0]
        w.open()
        for _ in range(3):
            clock[0] += 13
            w.saw(read("1.000/36.000.000"))
            self.assertTrue(w.again())
        clock[0] += 13
        w.saw(read("1.000/36.000.000"))
        self.assertFalse(w.again())
        self.assertEqual((w.gave_up, self.menu.calls), (True, ["show"] * 4 + ["hide"]))

    def test_trouble_while_showing_still_closes_it(self):
        w = self.watch(OSError("no reader"))
        self.assertFalse(w.open())
        w.close()
        self.assertEqual(self.menu.calls, ["show", "hide"])

    def test_below_the_edge_of_a_quest_taller_than_the_menu(self):
        shown = read("0/36.000.000", "0/80")
        shown.boxes = 3
        w = self.watch(objective=objective("Defeat 10 Werewolves. 0/10"), shown=shown)
        self.assertFalse(w.open())
        self.assertEqual((w.gave_up, self.menu.calls), (True, ["show", "hide"]))

    def test_not_in_the_menu_any_more(self):
        w = self.watch(True, False, False)
        w.open()
        self.menu.gone = True
        self.assertFalse(w.again())
        self.assertIsNone(w.done)  # once can be a misread
        self.assertFalse(w.again())
        self.assertEqual(w.done, "quest not in the menu any more")
        self.assertFalse(w.again())
        self.assertEqual(self.menu.calls, ["show"] * 3)  # there is nothing left to show

    def test_a_look_from_before_the_scrolling_does_not_count(self):
        w = self.watch()
        w.open()
        turn = w._turn
        w.saw(read("Complete!"), turn)
        w.again()
        w.saw(read("Complete!"), turn)
        self.assertIsNone(w.done)
        w.saw(read("Complete!"), w._turn)
        self.assertIsNone(w.done)

    def test_close_and_drop(self):
        w = self.watch()
        w.close()
        self.assertEqual(self.menu.calls, [])  # never opened
        w.open()
        w.close()
        w.close()
        self.assertEqual(self.menu.calls, ["show", "hide"])
        w.open()
        w.drop()
        w.close()
        self.assertEqual(self.menu.calls, ["show", "hide", "show"])  # no input after a drop

    def test_opened_anew_it_starts_over(self):
        w = self.watch()
        w.open()
        w.saw(read("Complete!"))
        w.saw(read("Complete!"))
        w.close()
        self.assertTrue(w.done)
        w.open()
        self.assertEqual((w.done, w.progress, w.started), (None, None, 2))

    def test_a_stop_goes_through(self):
        w = self.watch(StopRequested())
        self.assertRaises(StopRequested, w.open)
        w.close()
        self.assertEqual(self.menu.calls, ["show"])

    def test_so_does_the_coconut_crab_but_then_the_menu_is_closed(self):
        w = self.watch(Crab())
        self.assertRaises(Crab, w.open)
        w.close()
        self.assertEqual((self.menu.calls, self.said), (["show", "hide"], []))


class Thread(unittest.TestCase):
    """The real thread, one look at a time: the menu it looks with waits until the test lets it."""

    def setUp(self):
        self.go, self.looked = threading.Semaphore(0), threading.Semaphore(0)
        self.sees, self.built = [], []
        self.time = 0.0

    def build(self):
        self.built.append(threading.current_thread())
        if len(self.built) == 1 and self.fail_first:
            raise OSError("no picture")
        return self

    def glance(self, title):
        self.assertEqual(title, "Bucko Bee: Goo")
        self.go.acquire(timeout=5)
        see = self.sees.pop(0)
        self.looked.release()
        if isinstance(see, Exception):
            raise see
        return see

    def start(self, *sees, fail_first=False, call=None):
        self.sees, self.fail_first = list(sees), fail_first
        self.waits = []
        self.said = []
        w = q.QuestWatch(FakeMenu(), self.build, "Bucko Bee: Goo", GOO, log=lambda e, **i: self.said.append((e, i)),
                         now=lambda: self.time)
        w.call = call  # before it opens, as in a run: the thread asks at its first look already

        class Stop(threading.Event):
            def wait(stop, timeout=None):  # no waiting between the looks
                if timeout is None:  # Thread.start() waits for its own event
                    return super().wait()
                self.waits.append(timeout)
                return stop.is_set()
        event, q.threading.Event = threading.Event, Stop
        try:
            self.assertTrue(w.open())
        finally:
            q.threading.Event = event
        self.addCleanup(w.drop)
        return w

    def let(self, n):
        for _ in range(n):
            self.go.release()
            self.assertTrue(self.looked.acquire(timeout=5))

    def test_looks_until_it_is_done(self):
        w = self.start(read("1.000/36.000.000"), ValueError("bad"), read("Complete!"), read("Complete!"))
        thread = w._thread
        self.let(4)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual((w.done, self.waits[:3]), ("quest objective done", [4.0, 4.0, 1.0]))
        self.assertEqual(self.built, [thread])  # built once, by the thread that uses it
        self.assertEqual(w.error, "ValueError: bad")
        w.close()
        self.assertEqual((w.menu.calls, self.said[0][0]), (["show", "hide"], "warn"))

    def test_called_away(self):
        """A dispenser is ready: it leaves for that, and the objective isn't taken to be done."""
        asked = []
        w = self.start(*[read("1.000/36.000.000")] * 6, call=lambda: asked.append(self.time) or (
            "glue dispenser is ready" if self.time >= 100 else None))
        thread = w._thread
        self.let(1)
        for self.time in (10.0, 31.0, 45.0):
            self.let(1)
        self.time = 100.0  # 30 s after the last time it can have asked, whenever the thread looked at the clock
        self.go.release(2)
        thread.join(5)
        self.assertEqual((w.done, w.called), ("glue dispenser is ready", True))
        self.assertLessEqual(len(asked), 4)  # it reads a file: not with every look
        w.call = None
        w.open()
        self.assertEqual((w.done, w.called), (None, False))

    def test_trouble_building_the_menu(self):
        w = self.start(read("Complete!"), read("Complete!"), fail_first=True)
        thread = w._thread
        self.let(2)
        thread.join(5)
        self.assertEqual((w.done, len(self.built)), ("quest objective done", 2))

    def test_close_ends_the_thread(self):
        w = self.start(read("Complete!"), read("Complete!"))
        thread = w._thread
        self.let(1)
        self.go.release()  # the second is on its way when it is closed
        w.close()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(w.menu.calls, ["show", "hide"])


class Together(unittest.TestCase):
    def test_a_quest_from_start_to_finish(self):
        game = Game(POLAR, BUCKO, RILEY, SOLO)
        w = Quiet(game.menu(), None, "Bucko Bee: Goo", GOO)
        self.assertTrue(w.open())
        eyes = game.menu()

        def look():
            w.saw(eyes.glance(w.title))
        look()
        self.assertEqual(w.progress, (9000000, 36000000))
        game.at = 600  # the game went somewhere else by itself
        for _ in range(3):
            look()
        self.assertTrue(w.lost)
        self.assertTrue(w.again())
        game.quests[1] = (BUCKO[0], [box(BUCKO[1][0][0]), *BUCKO[1][1:]])
        look()
        look()
        self.assertEqual(w.done, "quest objective done")
        w.close()
        self.assertFalse(game.opened)
        self.assertEqual(set(game.clicks), {q.BUTTON})


if __name__ == "__main__":
    unittest.main()
