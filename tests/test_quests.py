"""Reading the quest menu's text, choosing where to go, and the quest task."""

import threading
import types
import unittest

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend
from bss.macro import quests as q
from bss.macro.engine import TaskFailed
from bss.macro.routes import RouteError
from bss.macro.settings import DEFAULTS
from bss.macro.tasks import QuestTask, turn, turn_back

# OCR lines of the real menu (2026-12-21), as (top, text)
PAGE = [(18, "Polar Bear: Strawberry Skewers"), (56, "Collect 120.000 Pollen from the Strawberry"),
        (72, "Field. Complete!"), (156, "Defeat 8 Scorpions."), (218, "Bucko Bee: Booster"),
        (256, "Collect 1.150 Blue Boost Tokens."), (272, "Complete! Talk to Gifted Bucko Bee."),
        (368, "Brown Bear: Mush-Clove"), (456, "Collect 54.000.000 Pollen from the Mushroom"),
        (472, "Field. 2,594.407/54000.000"), (518, "Riley Bee: Extraction"),
        (600, "coii8R30.ooo.ooo Red Pollen from the"), (622, "Cactus Field. 3.954.207/30.OOO.OOO")]


def menu():
    return q.merge([q.parse_page(PAGE)])


class Reading(unittest.TestCase):
    def test_the_real_menu(self):
        got = {x.title: x for x in menu()}
        self.assertEqual(list(got), ["Polar Bear: Strawberry Skewers", "Bucko Bee: Booster", "Brown Bear: Mush-Clove",
                                     "Riley Bee: Extraction"])
        self.assertTrue(got["Bucko Bee: Booster"].done)
        o = got["Brown Bear: Mush-Clove"].objectives[0]
        self.assertEqual((o.kind, o.field, o.have, o.need, o.done), ("pollen", "Mushroom", 2594407, 54000000, False))
        o = got["Riley Bee: Extraction"].objectives[0]
        self.assertEqual((o.field, o.colour, o.have, o.need), ("Cactus", "red", 3954207, 30000000))
        self.assertEqual(got["Polar Bear: Strawberry Skewers"].objectives[1].mob, "scorpion")

    def test_overlapping_screens(self):
        again = q.merge([q.parse_page(PAGE[:9]), q.parse_page(PAGE[7:])])
        self.assertEqual([len(x.objectives) for x in again], [len(x.objectives) for x in menu()])

    def test_story_quests_have_only_a_name(self):
        # The live menu, 2026-12-21: "Cloud Vials." is a box whose first words were misread, not a heading
        page = [(6, "Collect 30.000.000 Red Pollen from the"), (22, "Pumpkin Patch. Complete!"),
                (68, "The Sky Over The Stump"), (106, "Collect 1.300.OOO.OOO White Pollen."), (122, "Complete!"),
                (156, "Collect 1 Glue Token."), (172, "Complete!"), (206, "Cloud Vials."),
                (256, "Donate 10 Glues to the Wind Shrine"), (272, "0/10"), (318, "Keeping It Chromatic")]
        got = q.parse_page(page)
        self.assertEqual([i[2] for i in got if i[0] == "quest"], ["The Sky Over The Stump"])
        self.assertNotIn(("objective", "Keeping It Chromatic"), got)

    def test_giver_from_the_tracker(self):
        self.assertEqual(q.giver_of("Azure Adventure"), "Black Bear")
        self.assertEqual(q.giver_of("No Such Quest"), "")

    def test_kinds(self):
        for text, want in {
                "Collect 50 Petals. 3/50": ("petals", None, None, None),
                "Collect 20 Red Petals.": ("petals", "red", None, None),
                "Defeat 5 Rhino Beetles. 0/5": ("mob", None, "rhino beetle", None),
                "Defeat 2 Werewolves.": ("mob", None, "werewolf", None),
                "Defeat 3 Mantises.": ("mob", None, "mantis", None),
                "Defeat 2 Spiders.": ("mob", None, "spider", None),
                "Collect 500 Pollen from the Blue Flower Field. 1/500": ("pollen", None, None, "Blue Flower"),
                "Collect 9,000 Blue Pollen. 5/9,000": ("pollen", "blue", None, None),
                "Use 3 Snowflakes.": ("other", None, None, None)}.items():
            o = q.parse_objective(text)
            self.assertEqual((o.kind, o.colour, o.mob, o.field), want, text)


class Choosing(unittest.TestCase):
    def go(self, quests=None, **kw):
        settings = dict(DEFAULTS, **{k: kw.pop(k) for k in list(kw) if k in DEFAULTS})
        return q.choose(menu() if quests is None else quests, settings, **kw)

    def one(self, text):
        return [q.Quest("Black Bear", "Test", [q.parse_objective(text)])]

    def test_order_and_priority(self):
        self.assertEqual(self.go().field, "Rose")
        self.assertEqual(self.go(quests=None, **{"visited": {("scorpion", "Rose"): 0.0}, "now": 60}).field, "Mushroom")

    def test_picked_quests_go_first(self):
        s = dict(DEFAULTS, quests=["Riley Bee: Extraction", "Brown Bear"])
        self.assertEqual(q.choose(menu(), s).field, "Cactus")

    def test_only_the_listed_ones(self):
        s = dict(DEFAULTS, quests=["Bucko Bee"], only_listed=True)
        self.assertIsNone(q.choose(menu(), s))

    def test_mobs_go_round_their_fields_until_all_were_visited(self):
        beetles = self.one("Defeat 5 Rhino Beetles.")
        seen, visited = [], {}
        while (p := self.go(beetles, visited=visited, now=10)) is not None:
            seen.append(p.field)
            visited[("rhino beetle", p.field)] = 10
        self.assertEqual(sorted(seen), ["Bamboo", "Blue Flower", "Clover", "Pineapple"])
        self.assertIsNotNone(self.go(beetles, visited=visited, now=10 + 301))

    def test_petals(self):
        self.assertEqual(self.go(self.one("Collect 20 Blue Petals.")).field, "Pine Tree")
        self.assertEqual(self.go(self.one("Collect 50 Petals."), bloom_field="Clover").field, "Clover")

    def test_a_field_that_keeps_failing_is_left_out(self):
        self.assertEqual(self.go(self.one("Collect 20 Blue Petals."), blocked={"Pine Tree"}).field, "Stump")


class Menu(unittest.TestCase):
    def read(self, open_after, **kw):
        frame = Frame(1, 1, bytes(4))
        clicks = []
        driver = types.SimpleNamespace(game_frame=lambda: types.SimpleNamespace(height=1009, crop=lambda *a: frame),
                                       game_window=lambda: (1, 100, 50, 1920, 1009),
                                       click=lambda *a: clicks.append(a), wheel=lambda *a: None)

        def ocr(_crop):
            if len(clicks) < open_after:
                return {"width": 306, "lines": []}
            return {"width": 306, "lines": [{"text": t, "words": [{"x": 0, "y": y, "h": 14}]} for y, t in PAGE]}
        return q.QuestMenu(driver, ocr, lambda s: None, **kw).read(), clicks

    def test_opens_reads_and_closes(self):
        quests, clicks = self.read(1)
        self.assertEqual(len(quests), 4)
        self.assertEqual(clicks, [(183, 180), (183, 180)])  # only the menu's own button

    def test_left_open_if_it_was_open(self):
        quests, clicks = self.read(0)
        self.assertEqual((len(quests), clicks), (4, []))

    def test_closed_for_a_run_even_if_it_was_open(self):
        self.assertEqual(len(self.read(0, always_close=True)[1]), 1)

    def test_gives_up(self):
        self.assertIsNone(self.read(99)[0])


class Working(unittest.TestCase):
    def task(self, quests, fail=False):
        clock = FakeClock()
        self.ctx = types.SimpleNamespace(state={}, log=lambda e, **i: self.events.append((e, i)),
                                         controller=types.SimpleNamespace(clock=clock))
        self.events, self.went = [], []

        def make(field, minutes, check):
            def run(ctx):
                self.went.append((field, minutes, check(ctx)))
                if fail:
                    raise fail if isinstance(fail, Exception) else TaskFailed("no")
            return types.SimpleNamespace(run=run)
        s = dict(DEFAULTS)
        return QuestTask(lambda ctx, only=None: quests(), lambda qs, ctx: q.choose(
            qs, s, clock.now(), ctx.state.get("mob_visits"), blocked=ctx.state.get("quest_blocked", ())), make,
            "Sunflower")

    def test_fights_then_moves_on(self):
        t = self.task(menu)
        t.run(self.ctx)
        t.run(self.ctx)
        self.assertEqual([w[0] for w in self.went], ["Rose", "Mushroom"])
        self.assertEqual(self.went[0][1], t.mob_minutes)
        self.assertEqual([i["done"] for e, i in self.events if "done" in i], ["Bucko Bee: Booster"])  # told once

    def test_leaves_when_the_objective_is_done(self):
        after = menu()
        after[0].objectives[1].done = True
        looks = iter([menu(), after])
        t = self.task(lambda: next(looks))
        t.run(self.ctx)
        self.assertEqual(self.went[0][2], "quest objective done")

    def test_nothing_to_do_gathers_in_the_chosen_field(self):
        t = self.task(lambda: [])
        t.run(self.ctx)
        self.assertEqual(self.went, [("Sunflower", t.minutes, None)])

    def test_gives_a_failing_field_up(self):
        t = self.task(menu, fail=True)
        for _ in range(3):
            with self.assertRaises(TaskFailed):
                t.run(self.ctx)
        self.assertEqual([w[0] for w in self.went], ["Rose", "Rose", "Mushroom"])

    def test_a_failing_route_counts_too_and_is_forgiven_later(self):
        t = self.task(menu, fail=RouteError("no way"))
        for _ in range(3):
            with self.assertRaises(RouteError):
                t.run(self.ctx)
        self.assertEqual(self.went[-1][0], "Mushroom")
        self.ctx.controller.clock.sleep(t.FORGIVE_S + 1)
        with self.assertRaises(RouteError):
            t.run(self.ctx)
        self.assertEqual(self.went[-1][0], "Rose")


class Camera(unittest.TestCase):
    def test_turns_are_undone_the_short_way(self):
        clock = FakeClock()
        turns = []
        ctx = types.SimpleNamespace(state={}, walker=types.SimpleNamespace(rotate=turns.append),
                                    controller=Controller(RecordingBackend(clock), clock, threading.Event()))
        turn(ctx, 6)
        turn(ctx, 4)
        turn_back(ctx)
        self.assertEqual(turns, [-2, 4, -2])
        turn_back(ctx)
        self.assertEqual(len(turns), 3)


if __name__ == "__main__":
    unittest.main()
