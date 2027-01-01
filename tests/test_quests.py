"""Reading the quest menu's text, choosing where to go, and the quest task."""

import threading
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend
from bss.core.png import load_png
from bss.macro import quests as q
from bss.macro.engine import TaskFailed
from bss.macro.routes import RouteError
from bss.macro.settings import DEFAULTS as SETTINGS
from bss.macro.tasks import QuestTask, turn, turn_back
from bss.macro.tokens import GROUP, KINDS

DEFAULTS = {**SETTINGS, "quest_order": "list"}  # by the player's list; the easiest first is test_easiest.py's

# OCR lines of the real menu (2026-12-21), as (top, text)
PAGE = [(18, "Polar Bear: Strawberry Skewers"), (56, "Collect 120.000 Pollen from the Strawberry"),
        (72, "Field. Complete!"), (156, "Defeat 8 Scorpions."), (218, "Bucko Bee: Booster"),
        (256, "Collect 1.150 Blue Boost Tokens."), (272, "Complete! Talk to Gifted Bucko Bee."),
        (368, "Brown Bear: Mush-Clove"), (456, "Collect 54.000.000 Pollen from the Mushroom"),
        (472, "Field. 2,594.407/54000.000"), (518, "Riley Bee: Extraction"),
        (600, "coii8R30.ooo.ooo Red Pollen from the"), (622, "Cactus Field. 3.954.207/30.OOO.OOO")]


# Two screens of it, one below the other (2026-12-21, read from saved pictures): the second starts with a box
# of Brown Bear's, though the first ends with a Spirit Bear quest
SCREENS = [
    [(18, "Bucko Bee: Abilities"), (56, "Collect 3.055 Blue Ability Tokens."), (72, "2.570/3.055"),
     (118, "Polar Bear: Strawberry Skewers"), (156, "Collect 120.000 Pollen from the Strawberry"),
     (172, "Field. Complete!"), (206, "Collect 90.000 Pollen from the Bamboo Field."), (222, "Complete!"),
     (256, "Defeat 8 Scorpions."), (318, "Brown Bear: Mush-Clove"), (356, "Collect 89.000.000 Pollen from the Clover"),
     (372, "Field. Complete!"), (400, "Coii8\u00e554.OOO.OOO Pollen from the Mushroom"),
     (422, "Field. 2.670.254/54.OOO.OOO"), (468, "Riley Bee: Extraction"),
     (506, "Collect 30.OOO.OOO Red Pollen from the"), (522, "Clover Field. Complete!"),
     (556, "Collect 30.000.000 Red Pollen from the"), (572, "Cactus Field. 15.804251/30.000.OOO"),
     (606, "Collect 30.000.000 Red Pollen from the"), (622, "Pumpkin Patch. Complete!"),
     (668, "The Sky Over The Stump"), (706, "Collect 1.300.OOO.OOO White Pollen.")],
    [(6, "Collect 54.000.000 Pollen from the Mushroom"), (22, "Field. 2.670.254/54.OOO.OOO"),
     (68, "Riley Bee: Extraction"), (106, "Collect 30.000.000 Red Pollen from the"), (122, "Clover Field. Complete!"),
     (156, "Collect 30.000.000 Red Pollen from the"), (172, "Cactus Field. 15.804251/30.000.OOO"),
     (206, "Collect 30.000.000 Red Pollen from the"), (222, "Pumpkin Patch. Complete!"),
     (268, "The Sky Over The Stump"), (306, "Collect 1.300.OOO.OOO White Pollen."), (322, "Complete!"),
     (350, "collecil.ooo.ooo.ooo Pollen from the Rose"), (372, "Field."),
     (406, "Collect 700.600.000 Pollen from the stump"), (422, "Field. 211,773.588/700.OOO.OOO"),
     (456, "Collect 200.000.000 Goo from White Flowers."), (472, "Complete!"), (506, "Collect 50 Gumdrops Tokens."),
     (522, "Complete!"), (556, "Collect 1 Glue Token."), (572, "Complete!"), (606, "Cloud Vials."),
     (656, "Donate 3 Cloud Vials to the Wind Shrine"), (672, "Complete!"), (718, "Honey Bee's Honey Hunt"),
     (756, "Collect 3.000 Honey Tokens."), (772, "Complete! Talk to Honey Bee.")]]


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


def shown(*quests, progress="0/50"):
    """Quests as the menu shows them (heading, then a box every 50 pixels), read again. Each: (heading, text, ...);
    None is a box the OCR missed, and a text that says "Complete" has its progress already."""
    lines, y = [], 18
    for heading, *texts in quests:
        lines.append((y, heading))
        for i, text in enumerate(texts):
            if text is not None:
                top = y + 38 + 50 * i
                lines += [(top, text)] + ([] if "Complete" in text or "/" in text else [(top + 16, progress)])
        y += 50 + 50 * len(texts)
    return q.merge([q.parse_page(lines)])


class Slips(unittest.TestCase):
    """What the kinds of objectives look like, also with letters misread."""

    def kinds(self, wanted):
        for text, want in wanted.items():
            o = q.parse_objective(text)
            self.assertEqual((o.kind, o.colour, o.mob, o.field), want, text)

    def test_ants(self):
        self.kinds(dict.fromkeys((
            "Defeat 20 Ants. 0/20", "Defeat 1 Ant.", "Defeat 10 Army Ants. 3/10", "Defeat 25 Fire Ants.",
            "Defeat 30 Flying Ants.", "Defeat 10 Giant Ants. Complete!", "Collect 2,500,000 Pollen from the Ant Field.",
            "Get a Score of 50 in the Ant Challenge.", "Earn a Diamond Amulet in the Ant Challenge.",
            "Defeat 20 Anls. 0/20", "Defeat 2O Anfs.", "Defeai IO Army Ants. O/10", "Defeat 25 Flre Antz.",
            "Coii8R2.500.000 Pollen from the Anf Field. 12/2.500.000", "Collect 2,500,000 Pollen from the Ant Fleld",
            "Collect 2,500,000 Pollen from the Ant", "Get a Score of 50 in the Ant Chailenge."),
            ("ant", None, None, None)))

    def test_not_ants(self):
        self.kinds({
            "Defeat 4 Mantises.": ("mob", None, "mantis", None),
            "Use 3 Ant Passes.": ("other", None, None, None),
            "Complete the Robo Bear Challenge 1 Time.": ("other", None, None, None),
            "Collect 5,000 Pollen from the Plants.": ("pollen", None, None, None),
            "Collect 100 Pollen from the Coconut Field.": ("pollen", None, None, "Coconut")})
        # the lower half of a box that the menu's edge cut off
        got = shown(("Polar Bear: Pie", "Ant Field. 5/2.500.000", "Defeat 2 Spiders."))
        self.assertEqual([o.mob for o in got[0].objectives], ["spider"])

    def test_tokens(self):
        self.kinds({
            "Collect 3,055 Blue Ability Tokens.": ("tokens", "blue", None, None),
            "Collect 1.150 Biue Boosl Tokens. 3/1.150": ("tokens", "blue", None, None),
            "Collect 500 Red Abiiity Tokens.": ("tokens", "red", None, None),
            "Collect 3.000 Honey Tokens.": ("tokens", None, None, None),
            "Collect 905 8omb Tokens.": ("tokens", None, None, None),
            "Collect 512 Melody Tokens.": ("tokens", None, None, None),
            "Collect 90 Blueberry Tokens.": ("tokens", "blue", None, None),
            "Collect 90 Strawberries Tokens.": ("tokens", None, None, "Strawberry"),
            "Collect 512 Rage Tokens.": ("mob", None, q.ANY_MOB, None),
            "Collect 25 Tokens in the Mushroom Field. 0/25": ("tokens", None, None, "Mushroom"),
            "Collect 25 Tokens ln the Clover Field.": ("tokens", None, None, "Clover"),
            "Collect 25 Treats Tokens.": ("tokens", None, None, "Clover"),  # from farming there (wiki, Treat)
            # things, not something gathering brings
            "Collect 1 Glue Token.": ("other", None, None, None),
            "Collect 50 Gumdrops Tokens.": ("other", None, None, None),
            "Collect 100 Sprout Tokens.": ("other", None, None, None),
            "Collect 30 Tokens from Blue Clay Planters.": ("other", None, None, None),
            "Collect 100 Blueberries from Planters. 64/100": ("other", None, None, None),
            "Feed 25 Blueberries to your Bees.": ("feed", None, None, None)})

    def test_which_tokens_an_objective_needs(self):
        abilities = {"blue", "red", "white", "link", "balloon"}
        for text, want in {
                "Collect 1,355 Blue Ability Tokens. 12/1,355": {"blue"}, "Collect 500 Red Abiiity Tokens.": {"red"},
                "Collect 1.150 Biue Boosl Tokens. 3/1.150": {"blue"}, "Collect 650 Red Boost Tokens.": {"red"},
                "Collect 500 Ability Tokens.": abilities, "Collect 905 8omb Tokens.": {"blue", "red", "white"},
                "Collect 3.000 Honey Tokens.": {"honey"}, "Collect 90 Blueberry Tokens.": {"blueberry"},
                "Collect 100 Blueberries.": {"blueberry"}, "Collect 90 Strawberries Tokens.": {"strawberry"},
                "Collect 500 Sunflower Seeds.": {"sunflower_seed"}, "Collect 25 Treats Tokens.": {"treat"},
                "Collect 40 Pineapple Tokens. 3/40": {"pineapple"}, "Collect 40 Pineapples.": {"pineapple"},
                "Collect 5 Token Link Tokens.": {"link"}, "Collect 5 Token Links.": {"link"},
                "Collect 5 Haste Tokens.": {"haste"}, "Collect 512 Melody Tokens.": {"melody"},
                "Collect 5 Honey Mark Tokens.": {"honey_mark", "pollen_mark"}, "Collect 250 Stacks of Inspire.": {"inspire"},
                "Collect 5 Bear Morph Tokens.": {"morph"}, "Collect 100 Snowflake Tokens.": {"other"},
                "Collect 5 Snowflakes.": {"other"}, "Collect 512 Rage Tokens.": {"rage"},
                "Collect 25 Tokens in the Clover Field.": q.TOKEN_KINDS,
                "Collect 25 Tokens ln the Strawberry Field.": q.TOKEN_KINDS,  # not just strawberries
                "Collect 25 Tokens in the Pineapple Patch.": q.TOKEN_KINDS,
                "Collect 250 Blue Pollen.": {"blue"}, "Collect 30 Red Pollen from the Clover Field.": {"red"},
                "Collect 250 White Pollen.": {"white"}, "Collect 5,000 Pollen.": None,
                "Collect 5,000 Pollen from the Pineapple Patch.": None, "Make 1,000 Honey.": None,
                "Defeat 8 Scorpions.": None, "Catch 500 Blue Bloom Petals.": None,
                "Collect 2.500.000 Goo from Blue Flowers.": None, "Collect 1 Glue Token.": None,
                "Collect 30 Tokens from Blue Clay Planters.": None, "Collect 30 Pineapples from Planters.": None,
                "Use the Blue Field Booster 1 Time.": None, "Feed 25 Blueberries to your Bees.": None}.items():
            self.assertEqual(q.token_wish(q.parse_objective(text)), want, text)

    def test_the_kinds_are_those_the_eyes_know(self):
        for _name, kinds in q.NAMED_TOKENS:
            self.assertLessEqual(kinds, q.TOKEN_KINDS | set(KINDS) | {"honey_mark", "pollen_mark"})
        self.assertEqual({GROUP.get(kind, kind) for kind in KINDS} - q.TOKEN_KINDS, set())  # else "Tokens in the Clover Field" leaves some out

    def test_the_wish_for_a_stay(self):
        """What the quest asks for in the same field counts together, and what is done or grows elsewhere doesn't."""
        def wish(field, nth, *texts):
            objectives = [q.parse_objective(t) for t in texts]
            return q.stay_wish(q.Plan(field, "", q.Quest("Bucko Bee", "Scavenge", objectives), objectives[nth]))
        some = ("Collect 5 Pollen from the Bamboo Field.", "Collect 1,155 Blue Ability Tokens. 3/1,155",
                "Collect 155 Blueberry Tokens. 3/155", "Collect 55 Strawberry Tokens.", "Collect 5 Honey Tokens. Complete!")
        self.assertEqual(wish("Bamboo", 0, *some), {"blue", "blueberry"})
        self.assertEqual(wish("Strawberry", 3, *some), {"blue", "blueberry", "strawberry"})
        self.assertIsNone(wish("Bamboo", 0, some[0], "Collect 5 Red Pollen.", "Defeat 8 Spiders."))
        self.assertEqual(wish("Clover", 0, "Collect 5 Pollen from the Clover Field.",
                              "Collect 5 Red Pollen from the Clover Field."), {"red"})

    def test_goo_and_boosters(self):
        self.kinds({
            "Collect 200.000.000 Goo from White Flowers.": ("goo", "white", None, None),
            "Collect 2.500.000 G00 from Biue Flowers.": ("goo", "blue", None, None),
            "Collect 250.000 Goo from the Blue Flower Field.": ("goo", None, None, "Blue Flower"),
            "Collect 10,000 Goo.": ("goo", None, None, None),
            "Use the Blue Field Booster 1 Time.": ("booster", "blue", None, None),
            "Use the Red Fieid 8ooster 1 Time. O/1": ("booster", "red", None, None),
            "Use the Mountain Top Field Booster 1 Time.": ("booster", "mountain", None, None),
            "Use the Field Booster 1 Time.": ("booster", "mountain", None, None),
            "Use 3 Blue Extracts.": ("other", None, None, None)})

    def test_fields_mobs_and_colours(self):
        self.kinds({
            "Collect 5 Pollen from the Sirawberry Fieid.": ("pollen", None, None, "Strawberry"),
            "Collect 5 Pollen from the Pine Tree Foresl.": ("pollen", None, None, "Pine Tree"),
            "Collect 5 Pollen from the Strawberry": ("pollen", None, None, "Strawberry"),  # second line missing
            "Collect 5 Biue Polien from the Cioverfield": ("pollen", "blue", None, "Clover"),
            "Defeat 5 Rhino Beefles.": ("mob", None, "rhino beetle", None),
            "Defeat 2 Werewolfs.": ("mob", None, "werewolf", None),
            "Defeat 1 King Beetle.": ("other", None, None, None)})

    def test_givers(self):
        for name in ("Bucko Bee", "Gifted Bucko Bee", "8ucko 8ee", "BuckoBee", "Buck0 Bec", "Giffed Bvcko Bee"):
            self.assertEqual(q.giver_name(name), "Bucko Bee", name)
        self.assertIsNone(q.giver_name("Bubble Bee Man"))
        self.assertIsNone(q.giver_name("Stick Bug"))
        self.assertEqual(q.giver_of("The Sky 0ver The 5tump"), "Spirit Bear")

    def test_two_screens_of_the_real_menu(self):
        got = {x.title: x for x in q.merge([q.parse_page(p) for p in SCREENS])}
        self.assertEqual({t: (len(x.objectives), x.boxes) for t, x in got.items()}, {
            "Bucko Bee: Abilities": (1, 1), "Polar Bear: Strawberry Skewers": (3, 3), "Brown Bear: Mush-Clove": (2, 2),
            "Riley Bee: Extraction": (3, 3), "Spirit Bear: The Sky Over The Stump": (7, 8),
            "Honey Bee's Honey Hunt": (1, None)})
        self.assertEqual([x.title for x in got.values() if x.done], ["Honey Bee's Honey Hunt"])
        self.assertEqual([x.turn_in_to for x in got.values()], ["Bucko Bee", "Polar Bear", "Brown Bear", "Riley Bee",
                                                                "Spirit Bear", "Honey Bee"])

    # As the live menu showed them on 2026-12-24: both of these sent the macro to a giver with a quest not finished yet
    def test_a_box_alike_of_a_quest_further_down_is_not_taken_for_this_one(self):
        top = [("quest", "Bucko Bee", "Skirmish"), ("objective", "Defeat 10 Rhino Beetles. 1/10"),
               ("quest", "Science Bear", "Epistemological Endeavor"), ("objective", "Use 10 Glues. 0/10")]
        below = [("objective", "Use 10 Glues. 0/10"), ("objective", "Craft 101 Ingredients with the Blender. Complete!"),
                 ("objective", "Defeat 101 Rhino Beetles. Complete!"), ("quest", "", "Repairing Robo Bear"),
                 ("objective", "Obtain 1 Red Drive. 0/1")]
        middle = [("objective", "Use 10 Glues. 0/10"), ("objective", "Craft 101 Ingredients with the Blender. Complete!")]
        for pages in ([top, middle, below], [top, middle, middle, below], [top, middle, below, below]):
            bucko, science, _ = q.merge(pages)
            self.assertEqual([(o.have, o.need, o.done) for o in bucko.objectives], [(1, 10, False)])
            self.assertEqual((bucko.done, len(science.objectives)), (False, 3))

    def test_more_than_needed_is_a_digit_too_many(self):
        o = q.parse_objective("Collect 110,000.000 Pollen from the Pineapple Patch. 14.8309726/110,000.000")
        self.assertEqual((o.have, o.need, o.done), (None, 110000000, False))

    def test_red_in_the_bar_is_unfinished_whatever_was_read(self):
        lines = [(6, "Bucko Bee: Skirmish"), (45, "Collect 100 Pollen. Complete!"), (95, "Defeat 10 Rhino Beetles."),
                 (111, "Complete!")]
        for red, done in ((), True), ((87,), False):
            self.assertEqual(q.merge([q.parse_page(lines, red)])[0].done, done)

    def test_alike_boxes_of_one_quest_stay_apart(self):
        got = shown(("Bucko Bee: Petals", "Catch 570 Blue Bloom Petals.",
                     "Catch 40 Blue Bloom Petals in the Clover Field.",
                     "Catch 1 Blue Bloom Petal in the Pineapple Patch."))[0]
        self.assertEqual([(o.kind, o.field) for o in got.objectives],
                         [("petals", None), ("petals", "Clover"), ("petals", "Pineapple")])

    def test_a_letter_read_as_a_digit_finishes_nothing(self):
        self.assertFalse(q.parse_objective("Defeat 8 Ladybug5. 0/50").done)
        self.assertFalse(q.parse_objective("Collect 30.000.000 Red Pollen. 15.804251/30").done)  # the end is missing
        self.assertTrue(q.parse_objective("Defeat 8 Ladybugs. 8/8").done)

    def test_the_bee_menu_is_not_the_quest_menu(self):
        self.assertFalse(q.QuestMenu.is_open([(20, "Honey Bee Level 12"), (80, "Collects 10 pollen in 4 secs")]))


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
        self.assertEqual(self.go(self.one("Collect 50 Petals."), bloom_field="Clover", blocked={"Clover"}).field,
                         DEFAULTS["field"])

    def test_another_field_of_the_colour(self):
        for text, fields in (("Collect 9,000 Blue Pollen.", ["Pine Tree", "Stump", "Bamboo"]),
                             ("Collect 9,000 Goo from Red Flowers.", ["Rose", "Mushroom", "Strawberry"]),
                             ("Collect 9,000 White Pollen.", ["Pineapple", "Dandelion", "Coconut"]),
                             ("Collect 9,000 Pollen.", ["Sunflower", "Rose", "Pine Tree"]),
                             ("Collect 9,000 Pollen from the Rose Field.", ["Rose", None])):
            blocked = set()
            for field in fields:
                p = self.go(self.one(text), blocked=blocked, errands=due(), wall=0.0)
                self.assertEqual(p and p.field, field, text)
                blocked.add(field)

    def test_mobs_before_what_takes_long(self):
        quests = [q.Quest("Black Bear", "Test", [q.parse_objective(t) for t in (
            "Collect 9,000 Pollen from the Clover Field.", "Defeat 3 Mantises.", "Use the Blue Field Booster 1 Time.")])]
        seen, visited, waits = [], {}, []
        for _ in range(4):
            p = self.go(quests, errands=due(*waits), wall=0.0, visited=visited, now=60)
            seen.append(p.field or p.action)
            waits.append("booster:blue")
            visited[("mantis", p.field)] = 60
        self.assertEqual(seen, ["booster", "Pine Tree", "Pineapple", "Clover"])
        # and the player's order of the quests stays
        both = [*quests, *self.one("Defeat 3 Scorpions.")]
        self.assertEqual(self.go(both, errands=due(*waits), wall=0.0, visited=visited, now=60).field, "Clover")


class ChosenGivers(unittest.TestCase):
    """2026-12-24: both quests on the list were handed in at midnight, and the macro then stood in the chosen field for
    ten hours, as the givers' next quests have other names."""

    LIST = ["Bucko Bee: Medley", "Polar Bear: Aromatic Pie"]
    ON = dict(quests=LIST, only_listed=True, auto_quests=["Bucko Bee", "Polar Bear"], field="Pine Tree")
    STORY = ("The Sky Over The Stump", "Collect 5 Pollen from the Stump Field.")
    POLAR = ("Polar Bear: Candied Beetles", "Collect 5 Pollen from the Strawberry Field.")
    BUCKO = ("Bucko Bee: Tour", "Collect 5 Pollen from the Bamboo Field.")
    BROWN = ("Brown Bear: Solo", "Collect 5 Pollen from the Clover Field.")

    def order(self, *quests, **changed):
        s = {**DEFAULTS, **self.ON, **changed}
        return [x.title for x in q.rank(shown(*quests), s["quests"], s["only_listed"], s["auto_quests"])]

    def test_last_night(self):
        found = shown(self.STORY, self.POLAR, self.BROWN, self.BUCKO)
        settings, went = {**DEFAULTS, **self.ON}, []
        while (p := q.choose(found, settings, errands=due(), wall=0.0)) is not None:
            went.append(p.field)
            p.objective.done = True
            if p.quest.done:
                found.remove(p.quest)
                settings["auto_quests"] = [g for g in settings["auto_quests"] if g != p.quest.giver]
        self.assertEqual(went, ["Bamboo", "Strawberry"])

    def test_the_place_on_the_list(self):
        bucko, polar, brown, story = (x[0] for x in (self.BUCKO, self.POLAR, self.BROWN, self.STORY))
        story = f"Spirit Bear: {story}"
        menu = self.STORY, self.BROWN, self.POLAR, self.BUCKO
        self.assertEqual(self.order(*menu), [bucko, polar])
        self.assertEqual(self.order(*menu, quests=[]), [polar, bucko])
        self.assertEqual(self.order(*menu, only_listed=False), [bucko, polar, story, brown])
        self.assertEqual(self.order(*menu, only_listed=False, quests=["Brown Bear"]), [brown, polar, bucko, story])
        self.assertEqual(self.order(*menu, quests=["polar bear", "Brown Bear: Solo"]), [polar, brown, bucko])
        # its own entry before the one about its giver
        self.assertEqual(self.order(*menu, quests=["Bucko Bee: Medley", "Polar Bear", bucko]), [polar, bucko])
        self.assertEqual(self.order(*menu, quests=["Bucko Bee: Medley", "Polar Bear", "Bucko Bee"]), [bucko, polar])
        # a giver who isn't switched on: only what is on the list
        self.assertEqual(self.order(*menu, auto_quests=["Bucko Bee"]), [bucko])
        self.assertEqual(self.order(*menu, auto_quests=[], quests=["Polar Bear"]), [polar])
        self.assertEqual(self.order(*menu, auto_quests=[], quests=[]), [])

    def test_a_slip_in_the_name(self):
        for entry, heading in (("Bucko Bee: Medley", "Bucko Bee: Med1ey"), ("Bucko Bee: Medley", "8ucko Bee: Medlcy"),
                               ("Brown Bear: Mush-Clove", "Brown Bear: Mvsh-Clove"),
                               ("Spirit Bear: The Sky Over The Stump", "The Sky Ovcr The Stvmp"),
                               ("Honey Bee's Honey Hunt", "Honey Bee's Honey Hvnt")):
            self.assertEqual(len(self.order((heading, "Use 1 Oil."), quests=[entry], auto_quests=[])), 1, heading)
        for entry in ("Brown Bear: Solo-Cact", "Brown Bear: Mush"):
            self.assertEqual(self.order(("Brown Bear: Solo-Coco", "Use 1 Oil."), quests=[entry], auto_quests=[]), [])

    def test_seasonal_quests_are_not_the_givers(self):
        snow = ("Bucko Bee's Snow Machine", "Collect 5 Pollen from the Rose Field.")
        self.assertEqual(self.order(snow, self.BUCKO), [self.BUCKO[0]])
        self.assertEqual(self.order(snow, self.BUCKO, quests=[]), [self.BUCKO[0]])
        self.assertIsNone(q.whose(snow[0]))
        self.assertEqual([q.whose(x) for x in ("Bucko Bee: Medley", "gifted bucko bee", "Honey Bee's Honey Hunt", "Medley")],
                         ["Bucko Bee", "Bucko Bee", "Honey Bee", None])

    def test_what_only_the_player_can_do_is_said_for_them_too(self):
        found = shown(("Bucko Bee: Picnic", "Feed 25 Blueberries to your Bees."), ("Brown Bear: X", "Use 1 Oil."))
        self.assertEqual([t for t, _text in q.stuck(found, {**DEFAULTS, **self.ON})], ["Bucko Bee: Picnic"])

    def test_why_there_is_nothing_to_do(self):
        found = shown(("Polar Bear: Candied Beetles", "Defeat 5 Mantises."), self.BROWN,
                      ("Bucko Bee: Picnic", "Defeat 5 Ants.", "Collect 5 Pollen from the Rose Field.",
                       "Use the Blue Field Booster 1 Time.", "Feed 25 Blueberries to your Bees."),
                      ("Riley Bee: Goo", "Collect 5 Pollen from the Rose Field. Complete! Talk to Riley Bee."))
        s = {**DEFAULTS, **self.ON, "ant_quests": True, "auto_quests": ["Bucko Bee", "Polar Bear", "Riley Bee", "Honey Bee"]}
        left = {"giver:Riley Bee": 300, "giver:Honey Bee": 60, "ant_challenge": 2400, "booster:blue": 600}
        how = dict(now=1000.0, visited={("mantis", "Pine Tree"): 520.0, ("mantis", "Pineapple"): 700.0}, blocked={"Rose"},
                   wall=0.0, errands=types.SimpleNamespace(due=lambda name, now: not left.get(name),
                                                           wait_left=lambda name, now: left.get(name, 0)))
        self.assertIsNone(q.choose(found, s, **how))
        waits = q.waiting(found, s, **how)
        self.assertEqual(q.in_words(waits), (
            "Riley Bee: Goo: finished, back to Riley Bee in 5 min; Honey Bee: no quest running, back to him in 1 min; "
            "Bucko Bee: Picnic: Ant Pass in 40 min, blue booster in 10 min, staying away from Rose, needs you: Feed 25 "
            "Blueberries to your Bees. 0/50; Polar Bear: Candied Beetles: Mantis back in 12 min; "
            "Brown Bear: Solo: not on your list"))
        self.assertEqual([left for _title, _what, left in waits], [300, 60, 2400, 600, None, None, 720, None])
        how["blocked"] = ()  # it would go there now, so it was set aside
        self.assertIn("Bucko Bee: Picnic: Ant Pass in 40 min, blue booster in 10 min, set aside",
                      q.in_words(q.waiting(found, s, **how)))
        how["errands"] = None
        self.assertIn("Riley Bee: Goo: too close to the end of the run", q.in_words(q.waiting(found, s, **how)))


def due(*waiting):
    """An ErrandState for which everything is possible now but these."""
    return types.SimpleNamespace(due=lambda name, now: name not in waiting)


class Trips(unittest.TestCase):
    """Turning in, getting a quest, ants and boosters."""

    FINISHED = "Collect 5 Goo from Blue Flowers. Complete! Talk to Gifted Bucko Bee."
    ROSE = ("Black Bear: Test", "Collect 5 Pollen from the Rose Field.")

    def go(self, found, *waiting, **settings):
        p = q.choose(found, dict(DEFAULTS, **settings), errands=due(*waiting), wall=1000.0)
        return p and (p.action, p.giver or p.colour or p.field)

    def test_turning_in_comes_first(self):
        self.assertEqual(self.go(menu(), auto_quests=["Bucko Bee"], quests=["Brown Bear"], only_listed=True),
                         ("turn_in", "Bucko Bee"))
        self.assertEqual(self.go(menu(), "giver:Bucko Bee", auto_quests=["Bucko Bee"]), ("gather", "Rose"))
        self.assertEqual(self.go(menu()), ("gather", "Rose"))  # nobody switched on
        p = q.choose(menu(), dict(DEFAULTS, auto_quests=["Bucko Bee"]), errands=due(), wall=0.0)
        self.assertEqual((p.quest.title, p.field), ("Bucko Bee: Booster", None))

    def test_a_giver_without_a_quest(self):
        self.assertEqual(self.go(menu(), auto_quests=["Honey Bee"]), ("turn_in", "Honey Bee"))
        self.assertEqual(self.go(menu(), auto_quests=["Honey Bee", "Bucko Bee"]), ("turn_in", "Bucko Bee"))
        self.assertEqual(self.go(menu(), "giver:Honey Bee", auto_quests=["Honey Bee"]), ("gather", "Rose"))
        self.assertEqual(self.go(menu(), auto_quests=["Polar Bear", "Riley Bee"]), ("gather", "Rose"))
        # a seasonal quest is not the one that keeps coming
        snow = shown(self.ROSE, ("Bucko Bee's Snow Machine", "Use 250 Snowflakes."))
        self.assertEqual(self.go(snow, auto_quests=["Bucko Bee"]), ("turn_in", "Bucko Bee"))

    def test_a_menu_that_was_not_read_well_sends_nobody(self):
        self.assertIsNone(self.go([], auto_quests=["Bucko Bee"]))
        self.assertIsNone(self.go(shown(("Some Seasonal Thing", "Use 3 Snowflakes.")), auto_quests=["Bucko Bee"]))
        self.assertIsNone(self.go(shown(("Riley Bee: Tour", None, "Use 3 Snowflakes."), ("Some Thing", "Use 1 Oil.")),
                                  auto_quests=["Bucko Bee"]))

    def test_a_misread_name_sends_nobody(self):
        for heading in ("8ucko Bee: Goo", "Bucko 8ee: Goo", "Gifted Bucko Bee: Goo", "BuckoBee: Goo", "Bucko Bee Goo",
                        "Buck0 Bee; Goo", "Bucko Bec: Goo", "Eucko Bee:Goo", "Bucko Bee.Goo", "Rucko Rce: Goo",
                        "8uc o Be Goo"):
            quests = shown(self.ROSE, (heading, "Collect 5 Goo from Blue Flowers."))
            self.assertEqual(self.go(quests, auto_quests=["Bucko Bee"])[0], "gather", heading)

    def test_finished_boxes_say_whose_they_are(self):
        for heading in ("Bucko Bee: Goo", "Rucko Rce: Goo", "~~~~ Goo"):
            self.assertEqual(self.go(shown(self.ROSE, (heading, self.FINISHED)), auto_quests=["Bucko Bee"]),
                             ("turn_in", "Bucko Bee"), heading)
        # no heading at all: the box is right below another giver's
        quests = q.merge([[("quest", "Black Bear", "Test"), ("objective", self.ROSE[1]),
                           ("objective", self.FINISHED)]])
        self.assertEqual([(x.turn_in_to, x.done) for x in quests], [("Black Bear", False), ("Bucko Bee", True)])

    def test_with_a_box_that_was_not_read_it_is_not_finished(self):
        quests = shown(("Bucko Bee: Tour", "Collect 5 Pollen from the Bamboo Field. Complete!", None), self.ROSE)
        self.assertEqual((quests[0].boxes, quests[0].unread, quests[0].done), (2, 1, False))
        self.assertEqual(self.go(quests, auto_quests=["Bucko Bee"]), ("gather", "Rose"))
        self.assertEqual([t for t, _text in q.stuck(quests, DEFAULTS)], ["Bucko Bee: Tour"])

    def test_what_is_set_aside_was_read(self):
        whole = shown(("Bucko Bee: Tour", "Collect 5 Pollen from the Bamboo Field. Complete!",
                       "Collect 9 Blue Goo. 0/9"))[0]
        less = replace(whole, objectives=whole.objectives[:1], boxes=2, aside=1)
        self.assertEqual((less.unread, less.done), (0, False))
        for quest in (whole, less, replace(less, objectives=[], aside=2)):
            self.assertTrue(q.lacks_quest([quest], "Polar Bear"))
        self.assertFalse(q.lacks_quest([replace(less, boxes=3)], "Polar Bear"))  # one that wasn't read either

    def test_ants(self):
        quests = shown(("Riley Bee: Picnic", "Collect 5 Pollen from the Mushroom Field.", "Defeat 5 Fire Ants."),
                       self.ROSE)
        self.assertEqual(self.go(quests, ant_quests=True), ("ant", None))
        self.assertEqual(self.go(quests, "ant_challenge", ant_quests=True), ("gather", "Mushroom"))
        self.assertEqual(self.go(quests, ant_quests=False), ("gather", "Mushroom"))
        quests[0].objectives[0].done = True
        self.assertEqual(self.go(quests), ("gather", "Rose"))
        self.assertEqual(q.stuck(quests, DEFAULTS), [("Riley Bee: Picnic", "Defeat 5 Fire Ants. 0/50")])
        self.assertEqual(q.stuck(quests, dict(DEFAULTS, ant_quests=True)), [])

    def test_feeding(self):
        food = "Feed 45 Blueberries to your Bees. 0/45"
        for text in (food, "Feed 45 Biueberries to your Bees. 0/45", "Feed 45 Blueberries to yourBees. 0/45"):
            self.assertEqual(q.parse_objective(text).kind, "feed", text)
        self.assertEqual([q.parse_objective(t).food for t in (food, "Feed 25 Strawberries to your Bees. 0/25", "Feed 25 5trawberries"
                                                             " to your Bees. 0/25")], ["Blueberry", "Strawberry", "Strawberry"])
        for text in ("Collect 45 Strawberries. 0/45", "Collect 45 Blueberries. 0/45", "Feed 5 Treats to your Bees. 0/5",
                     "Feed 45 Bitterberries to your Bees. 0/45", "Feed 45 Neonberries to your Bees. 0/45"):
            self.assertNotEqual(q.parse_objective(text).kind, "feed", text)
        for text, left in ((food, 45), ("Feed 45 Blueberries to your Bees. 40/45", 5), ("Feed 45 Blueberries to your Bees.", None),
                           ("Feed 45 Blueberries to your Bees. 0/46", None), ("Feed 4500 Blueberries to your Bees. 0/4500", None)):
            self.assertEqual(q.left_to_feed(q.parse_objective(text)), left, text)
        quests = shown(("Bucko Bee: Picnic", "Collect 5 Pollen from the Bamboo Field.", "Feed 45 Blueberries to your Bees."))
        on = dict(feed_berries=True)
        self.assertEqual(self.go(quests, **on), ("feed", None))
        self.assertEqual(self.go(quests, "feed:Blueberry", **on), ("gather", "Bamboo"))
        self.assertEqual(self.go(quests, "feed:Strawberry", **on), ("feed", None))  # the other berry has its own wait
        self.assertEqual(self.go(quests), ("gather", "Bamboo"))  # off until it is switched on
        riley = shown(("Riley Bee: Picnic", "Feed 25 Strawberries to your Bees."))
        self.assertEqual(self.go(riley, **on), ("feed", None))
        quests[0].objectives[0].done = True
        self.assertEqual([t for t, _text in q.stuck(quests, DEFAULTS)], ["Bucko Bee: Picnic"])
        self.assertEqual(q.stuck(quests, dict(DEFAULTS, **on)), [])
        others = shown(("Black Bear: Picnic", "Feed 45 Blueberries to your Bees."))  # only for the two bees
        self.assertIsNone(q.choose(others, dict(DEFAULTS, **on), errands=due(), wall=0.0))
        self.assertEqual([t for t, _text in q.stuck(others, dict(DEFAULTS, **on))], ["Black Bear: Picnic"])

    def test_boosters(self):
        quests = shown(("Bucko Bee: Booster", "Collect 5 Blue Boost Tokens.", "Use the Blue Field Booster 1 Time."))
        self.assertEqual(self.go(quests), ("booster", "blue"))
        self.assertEqual(self.go(quests, "booster:blue"), ("gather", "Pine Tree"))

    def test_what_it_cannot_do_does_not_block_the_rest(self):
        quests = shown(("Bucko Bee: Picnic", "Feed 25 Blueberries to your Bees."), self.ROSE)
        self.assertEqual(self.go(quests, quests=["Bucko Bee"]), ("gather", "Rose"))
        self.assertEqual(q.stuck(quests, DEFAULTS), [("Bucko Bee: Picnic", "Feed 25 Blueberries to your Bees. 0/50")])
        self.assertEqual(q.stuck(quests, dict(DEFAULTS, quests=["Black Bear"], only_listed=True)), [])

    def test_any_field_will_do_for_tokens(self):
        o = q.parse_objective("Collect 5 Blue Ability Tokens.")
        self.assertEqual(q.fields_for(o, dict(DEFAULTS, field="Clover"), q.load_data()), ["Pine Tree", "Clover"])

    def test_without_errands_nothing_new(self):
        s = dict(DEFAULTS, auto_quests=["Bucko Bee", "Honey Bee"], ant_quests=True)
        self.assertEqual(q.choose(menu(), s).field, "Rose")
        for text in ("Defeat 5 Ants.", "Use the Blue Field Booster 1 Time.", "Collect 5 Honey Tokens.",
                     "Collect 5 Goo.", "Collect 5 Rage Tokens."):
            self.assertIsNone(q.choose(shown(("Bucko Bee: Test", text)), s), text)


# Every objective of the Beesmas quests of 2026 with its kind and where to go for it (field or colour). The first ten
# quests were read in the game, the rest are from a guide. "other" is left to the player: it uses something up, or
# gathering doesn't bring it.
BEESMAS = {
    "Beesmas Begins": [
        ("Make 1,000 Honey.", "tokens", None), ("Collect 250 White Pollen.", "pollen", "white"),
        ("Collect 250 Red Pollen.", "pollen", "red"), ("Collect 5 Snowflakes.", "tokens", None)],
    "The Basics of Beesmas": [
        ("Collect 5,000 Pollen.", "pollen", None), ("Collect 25 Tokens in the Clover Field.", "tokens", "Clover"),
        ("Collect 25 Tokens in the Mushroom Field.", "tokens", "Mushroom"), ("Use a Royal Jelly.", "other", None),
        ("Feed any Treat to a Bee.", "other", None)],
    "Our First Delivery": [
        ("Collect 25,000 Red Pollen.", "pollen", "red"), ("Collect 50 Bloom Petals.", "petals", None),
        ("Collect 50 Snowflakes.", "tokens", None), ("Defeat 5 Ladybugs.", "mob", "ladybug"),
        ("Deliver a Present.", "other", None)],
    "Stick Bug's Nymph Hats": [
        ("Collect 5,000,000,000 Pollen from the Pineapple Patch.", "pollen", "Pineapple"),
        ("Collect 2,000,000,000 Pollen from the Bamboo Field.", "pollen", "Bamboo"),
        ("Collect 5,000 Tokens from Stick Bug.", "other", None),
        ("Collect 4,000 Tokens from Stick Bug Defense Totems.", "other", None),
        ("Defeat 50 Tenacious Brambles.", "other", None),
        ('"Donate" 50 Beequips to the Nymphs by discarding them.', "other", None),
        ("Defeat 10 Cogmowers.", "other", None),
        ("Obtain 1 Walking Stick Nymph Sticker to give to Stick Bug.", "other", None)],
    "Mother Bear's Gingerbread House": [
        ("Collect 10,000 Pollen from the Sunflower Field.", "pollen", "Sunflower"),
        ("Collect 100 Treat Tokens.", "tokens", "Clover"), ("Collect 100 Strawberries.", "tokens", "Strawberry"),
        ("Collect 100 Blueberries.", "tokens", "blue"), ("Collect 100 Gumdrops.", "other", None),
        ("Collect 10 Moon Charms.", "other", None)],
    "Bucko Bee's Snow Machine": [
        ("Collect 500,000,000 Pollen from the Bamboo Field.", "pollen", "Bamboo"),
        ("Collect 1,000 Snowflakes.", "tokens", None), ("Catch 500 Blue Bloom Petals.", "petals", "blue"),
        ("Catch 100 Cyan Bloom Petals.", "petals", "cyan"), ("Grow 50 Bamboo Shoots.", "other", None),
        ("Collect 10 Blue Extracts from Bamboo Shoots.", "other", None),
        ('Discover the "Explosively Cool" Hive Combo.', "other", None),
        ('Discover the "Blue Team Go!" Hive Combo.', "other", None)],
    "Brown Bear's Stockings": [
        ("Collect 1,000,000 Pollen from the Clover Field.", "pollen", "Clover"),
        ("Collect 500 Ability Tokens.", "tokens", None), ("Collect 250 Tokens from Sprouts.", "other", None),
        ("Collect 25 Bitterberries.", "other", None), ("Collect 5 Field Dice.", "other", None),
        ("Collect 5 Micro-Converters.", "other", None)],
    "Science Bear's Beesmas Lights": [
        ("Collect 400,000 Pollen with the Pulsar.", "other", None),
        ("Collect 150,000 Pollen with the Electro-Magnet.", "other", None),
        ("Level up the Sunflower Beams 10 times.", "other", None), ("Give a Bee a Mutation 5 times.", "other", None),
        ("Discover a Hive Combo.", "other", None), ("Chase 77 Fireflies.", "other", None),
        ("Obtain 1 Traffic Light Sticker to give to Science Bear.", "other", None)],
    "Dapper Bear's Samovar": [
        ("Collect 25,000,000 Blue Pollen.", "pollen", "blue"),
        ("Collect 8 Hours of Refreshing Nectar.", "other", None), ("Collect 8 Hours of Comforting Nectar.", "other", None),
        ("Collect 500 Tokens from Planters.", "other", None), ("Catch 50 Green Bloom Petals.", "petals", "green"),
        ('Discover the "Leafy Landmines" Hive Combo.', "other", None),
        ("Obtain 5 Lanceolate Leaf Stickers to give to Dapper Bear.", "other", None),
        ("Obtain 1 Flying Rad Bee Sticker to give to Dapper Bear.", "other", None),
        ("Obtain 1 Yellow Coffee Mug Sticker to give to Dapper Bear.", "other", None)],
    "Panda Bear's Snowbear": [
        ("Defeat 5 Spiders.", "mob", "spider"), ("Defeat 5 Vicious Bees.", "vicious", None),
        ("Collect 5 Gingerbread Bears.", "other", None), ("Collect 100 Snowflake Tokens.", "tokens", None),
        ("Earn 1 Battle Badge.", "other", None), ("Obtain 6 Blueberries to give to Panda Bear.", "other", None)],
    "Polar Bear's Beesmas Feast": [
        ("Collect 10,000,000 Pollen from the Pumpkin Patch.", "pollen", "Pumpkin"),
        ("Collect 2 Hours of Satisfying Nectar.", "other", None),
        ("Pop 10 Puffshrooms in the Pumpkin Patch.", "other", "Pumpkin"),
        ("Pop 10 Puffshrooms in the Strawberry Field.", "other", "Strawberry"),
        ("Pop 1 Rare Puffshroom.", "other", None), ("Collect 500 Sunflower Seeds.", "tokens", "Sunflower"),
        ("Collect 10 Gingerbread Bears.", "other", None)],
    "Riley Bee's Honeyday Candles": [
        ("Collect 500,000,000 Pollen from the Rose Field.", "pollen", "Rose"), ("Collect 100 Soft Waxes.", "other", None),
        ("Collect 1 Hour of Flame Heat.", "other", None), ("Defeat 10 Fire Ants.", "ant", None),
        ("Defeat 500 Brambles.", "other", None), ("Collect 10 Red Extracts from the Rosebud.", "other", None),
        ('Discover the "Mischief Maker" Hive Combo.', "other", None),
        ('Discover the "Red Team Go!" Hive Combo.', "other", None)],
    "Black Bear's Honey Wreath": [
        ("Make 5,000 Honey.", "tokens", None), ("Collect 2,500 Pollen from White Flowers.", "pollen", "white"),
        ("Catch 25 Bloom Petals.", "petals", None), ("Collect 25 Honey Tokens.", "tokens", None),
        ("Collect 10 Tokens from Leaves.", "other", None), ("Collect 10 Snowflakes.", "tokens", None)],
    "Onett's Yard Art on The Lid": [
        ("Collect 100,000,000 Pollen from the Mountain Top Field.", "pollen", "Mountain Top"),
        ("Collect 250 Stacks of Inspire.", "tokens", None), ("Catch 250 Lobs.", "other", None),
        ("Activate 25 Anomalies.", "other", None),
        ("Activate 1 Hive Combo in the Retro Swarm Challenge, then complete Round 10 or higher.", "other", None),
        ("Earn the Hive Combo Hotshot Badge.", "other", None),
        ("Obtain 1 Shining Star, Black Star or Cyan Star Sticker to give to Onett.", "other", None)],
    "Gummy Bear's Goo Years Beacon": [
        ("Collect 1,000,000,000,000 Goo from White Flowers.", "goo", "white"), ("Use 2,500 Gumdrops.", "other", None),
        ("Activate 1,000 Gummy Bee Abilities.", "other", None),
        ("Pop 1,000 Bubblegum Grenade Bubbles.", "other", None), ("Collect 5,000 Bomb Lobs.", "other", None),
        ("Level up the Sunflower Beams 250 times.", "other", None),
        ("Level up the Sunflower Beams to Level 13.", "other", None),
        ("Deal 2,500,000 Damage with the Rocket Launcher.", "other", None),
        ('Complete 10 "Collect Goo" quests in Robo Bear\'s Challenge.', "other", None),
        ("Use the Blue Cannon 25 times.", "other", None), ("Use the Yellow Cannon 25 times.", "other", None),
        ("Use the Red Cannon 25 times.", "other", None), ("Discover the Goo Unit Hive Combo.", "other", None)],
    "Spirit Bear's Galentine Shrine": [
        ("Collect 4,000,000,000 Pollen from White Flowers.", "pollen", "white"),
        ("Collect 40,000,000 Goo.", "goo", None), ("Catch 4,000 White Bloom Petals.", "petals", "white"),
        ("Collect 1,100 Tokens from Wild Windy Bee.", "other", None), ("Let Lobs bounce 400 times.", "other", None),
        ("Share 400 Jelly Beans.", "other", None), ("Match 80 pairs in Memory Match.", "other", None),
        ("Grow 1 Rosebud to Level 10.", "other", None), ("Donate 1 Star Jelly to the Wind Shrine.", "other", None),
        ("Give Spirit Bear one sticker: Shrugging Heart, Pale Heart, Petal Wand or Pink Chair.", "other", None)],
    "Honey Bee's Honey Wreath?": [
        ("Make 999,999,999 Honey.", "tokens", None), ("Complete 99,999 Honey Conversion Links.", "other", None),
        ("Collect 99,999 Honey Tokens.", "tokens", None), ("Collect 9,999 Tokens from Honeystorms.", "other", None),
        ("Catch 999 Yellow Bloom Petals.", "petals", "yellow"),
        ("Collect 999 Honey Tokens in the Hub Field.", "other", None), ("Collect 999 Honey Gift Lobs.", "other", None),
        ("Discover The Handsome Hive Combo.", "other", None), ("Give Honey Bee a Honey Bee Bear sticker.", "other", None)],
    "Robo Bear's Party Cake": [
        ("Collect 134,217,728 Goo.", "goo", None), ("Collect 512 Cogs.", "other", None),
        ("Complete 64 Rounds 5 or higher in Robo Bear's Challenge.", "other", None),
        ("Activate 32 Hive Combos in Robo Bear's Challenge.", "other", None),
        ("Defeat 8 Golden Cogmowers.", "other", None),
        ('Complete 4 "Make Honey" quests in Robo Bear\'s Challenge.', "other", None),
        ('Complete 2 "Collect Mountain Top Field Pollen" quests in Robo Bear\'s Challenge.', "other", None),
        ('Complete 2 "Convert Pollen" quests in Robo Bear\'s Challenge.', "other", None),
        ("Purchase the Autocomplete Upgrade in Robo Bear's Challenge.", "other", None),
        ("Purchase the DDoS Upgrade in Robo Bear's Challenge.", "other", None),
        ("Give Robo Bear a Barcode or Pink Cupcake sticker.", "other", None)]}


class Beesmas(unittest.TestCase):
    """The quests of Beesmas: one more beside the one a giver always has."""

    ON = dict(DEFAULTS, quests=[], only_listed=True, auto_quests=["Bucko Bee", "Polar Bear"], beesmas={"quests": True})
    BUCKO = ("Bucko Bee: Tour", "Collect 5 Pollen from the Pine Tree Forest.")
    POLAR = ("Polar Bear: Trail Mix", "Collect 5 Pollen from the Sunflower Field.")
    SNOW = ("Bucko Bee's Snow Machine", "Collect 5 Pollen from the Bamboo Field.", "Collect 1,000 Snowflakes.")
    SNOW_DONE = (SNOW[0], "Collect 5 Pollen from the Bamboo Field. Complete! Talk to Gifted Bucko Bee.",
                 "Collect 1,000 Snowflakes. Complete! Talk to Gifted Bucko Bee.")
    TOUR_DONE = (BUCKO[0], "Collect 5 Pollen from the Pine Tree Forest. Complete! Talk to Gifted Bucko Bee.")

    def go(self, *menu, waits=(), **changed):
        p = q.choose(shown(*menu), {**self.ON, **changed}, errands=due(*waits), wall=0.0)
        return p and (p.quest and p.quest.title, p.giver or p.field)

    def test_every_objective(self):
        for name, wanted in BEESMAS.items():
            quest = shown((name, *(t for t, _kind, _where in wanted)), ("Mother Bear: Test", "Use 1 Oil."))[0]
            self.assertEqual((quest.title, len(quest.objectives), quest.unread), (name, len(wanted), 0))
            for text, kind, where in wanted:
                need = int(q.re.sub(r"\D", "", (q.re.search(r"\d[\d,]*", text) or ["1"])[0]))
                o = q.parse_objective(f"{text} 0/{need:,}".replace(",", "."))
                with self.subTest(name, text=text):
                    self.assertEqual((o.kind, o.field or o.colour or o.mob, o.need, o.done), (kind, where, need, False))
                    fields = q.fields_for(o, self.ON, q.load_data())
                    self.assertEqual(bool(fields), kind not in ("other", "ant", "vicious"))
                    if where in q.GAME_NAMES.values() and fields:
                        self.assertEqual(fields, [where])

    def test_the_name_however_it_is_written(self):
        self.assertEqual(set(q.BEESMAS), set(BEESMAS))
        for name in BEESMAS:
            for heading in (name, name.replace("'s ", ": ", 1), name.replace("'", ""), name.replace("e", "c", 1),
                            f"e {name}", f"\u00a9 {name}", f"8 {name}", f"Oo {name.replace(chr(39) + 's ', ': ', 1)}"):
                self.assertEqual([x.title for x in shown((heading, "Collect 5 Snowflakes."))], [name], heading)
        self.assertIsNone(q.heading("Use Bucko Bee's Snow Machine 3 Times. 0/3"))
        self.assertIsNone(q.heading("Bucko Bee's Snow Machine. 0/3"))
        lists = [x for lines in q.QUESTLINES.values()
                 for x in (lines.values() if isinstance(lines, dict) else [lines])]
        others = [x for quests in lists for x in quests] + [h for _g, h, _b in natro_quests()]
        self.assertEqual([x for x in others if q.beesmas_name(x)], [])

    def test_a_letter_from_the_picture_before_the_name(self):
        for face in ("e", "8", "Oo", "\u00a9", "(\u2022", "@)"):
            for heading, title in (("Bucko Bee: Tour", "Bucko Bee: Tour"), ("Honey Bee's Honey Hunt",) * 2,
                                   ("The Sky Over The Stump", "Spirit Bear: The Sky Over The Stump"),
                                   ("A Breath Of Blue", "Spirit Bear: A Breath Of Blue")):
                got = shown((f"{face} {heading}", "Collect 5 Snowflakes."))
                self.assertEqual([x.title for x in got], [title], face)
        for name in ("A Breath Of Blue", "A Breath 0f Blue", "One Stop On The Tip Top", "QR Quest", "Is It Known"):
            self.assertEqual(q._without_face(name), name)

    def test_after_the_givers_and_before_the_chosen_field(self):
        menu = self.SNOW, self.POLAR, ("Panda Bear's Snowbear", "Collect 5 Pollen from the Rose Field."), self.BUCKO, \
            ("Brown Bear: Solo", "Collect 5 Pollen from the Clover Field.")
        found, seen = shown(*menu), []
        while (p := q.choose(found, self.ON, errands=due(), wall=0.0)) is not None:
            seen.append((p.quest.title, p.field))
            p.objective.done = True
            found = [x for x in found if not x.done]
            if p.quest.done and not q.of_beesmas(p.quest):  # the giver's next quest
                found.append(q.Quest(p.quest.giver, "Next", [q.parse_objective("Feed 5 Treats to your Bees. 0/5")], 1))
        self.assertEqual(seen, [
            ("Polar Bear: Trail Mix", "Sunflower"), ("Bucko Bee: Tour", "Pine Tree"), (self.SNOW[0], "Bamboo"),
            ("Panda Bear's Snowbear", "Rose"), (self.SNOW[0], "Sunflower")])  # the snowflakes last: they come anywhere
        # the shortest first, but for one the player lists; what is collected already counts
        long = ("Stick Bug's Nymph Hats", "Collect 5,000,000,000 Pollen from the Pineapple Patch. 7/5,000,000,000",
                "Collect 2,000,000,000 Pollen from the Bamboo Field. 0/2,000,000,000")
        near = ("Dapper Bear's Samovar", "Collect 6,000,000,000 Pollen from the Rose Field. 5,999,999,000/6,000,000,000")
        short = ("Mother Bear's Gingerbread House", "Collect 10,000 Pollen from the Sunflower Field. 0/10,000")
        for wanted, order in (([], [near, short, long]), ([long[0]], [long, near, short])):
            self.assertEqual([x.title for x in q.rank(shown(long, short, near), wanted, beesmas=True)],
                             [x[0] for x in order])
        # off: left alone, but for one the player lists
        off = dict(beesmas={"quests": False})
        self.assertIsNone(self.go(self.SNOW, ("Bucko Bee: Picnic", "Feed 5 Treats to your Bees."),
                                  auto_quests=["Bucko Bee"], **off))
        for entry in (self.SNOW[0], "Bucko Bee: Snow Machine", "bucko bee's snow machinc"):
            self.assertEqual(self.go(self.SNOW, self.BUCKO, quests=[entry], auto_quests=["Bucko Bee"], **off),
                             (self.SNOW[0], "Bamboo"))
            self.assertIsNone(q.whose(entry))
        without = {k: v for k, v in self.ON.items() if k != "beesmas"}  # settings from before
        self.assertIsNone(q.choose(shown(self.SNOW), dict(without, auto_quests=[]), errands=due(), wall=0.0))

    def test_why_not(self):
        found = shown(self.SNOW, self.BUCKO, ("Stick Bug's Nymph Hats", "Defeat 10 Cogmowers."),
                      ("Panda Bear's Snowbear", "Defeat 5 Spiders. Complete! Talk to Panda Bear."))
        how = dict(errands=types.SimpleNamespace(due=lambda name, now: True, wait_left=lambda name, now: 0), wall=0.0)
        said = q.in_words(q.waiting(found, self.ON, **how))
        self.assertIn("Stick Bug's Nymph Hats: needs you: Defeat 10 Cogmowers.", said)
        self.assertIn("Panda Bear's Snowbear: turn it in yourself", said)
        self.assertEqual([t for t, _text in q.stuck(found, self.ON)], ["Stick Bug's Nymph Hats"])
        said = q.in_words(q.waiting(found, dict(self.ON, beesmas={"quests": False}), **how))
        self.assertIn("Bucko Bee's Snow Machine: Beesmas quests are switched off", said)
        self.assertEqual(q.stuck(found, dict(self.ON, beesmas={"quests": False})), [])

    def test_both_of_one_giver_in_the_menu(self):
        for heading in (self.SNOW[0], "Bucko Bee: Snow Machine"):
            snow, snow_done = (heading, *self.SNOW[1:]), (heading, *self.SNOW_DONE[1:])
            bucko, title = ["Bucko Bee"], self.SNOW[0]
            with self.subTest(heading):
                # his Beesmas quest isn't the one that keeps coming: he is asked for that one
                self.assertEqual(self.go(snow, self.POLAR, auto_quests=bucko), (None, "Bucko Bee"))
                self.assertEqual(self.go(snow, self.POLAR, auto_quests=bucko, waits=["giver:Bucko Bee"]), (title, "Bamboo"))
                self.assertEqual(self.go(snow, self.BUCKO, auto_quests=bucko), (self.BUCKO[0], "Pine Tree"))
                # either one is turned in when it is finished, the one that keeps coming first
                self.assertEqual(self.go(snow, self.TOUR_DONE, auto_quests=bucko), (self.BUCKO[0], "Bucko Bee"))
                self.assertEqual(self.go(snow_done, self.BUCKO, auto_quests=bucko), (title, "Bucko Bee"))
                self.assertEqual(self.go(snow_done, self.TOUR_DONE, auto_quests=bucko), (self.BUCKO[0], "Bucko Bee"))
                self.assertEqual(self.go(snow_done, self.BUCKO, auto_quests=bucko, waits=["giver:Bucko Bee"]),
                                 (self.BUCKO[0], "Pine Tree"))
                # finished without a word about whom to talk to; and with the Beesmas quests off nobody goes to one who
                # isn't switched on
                bare = heading, self.SNOW[1] + " Complete!", self.SNOW[2] + " Complete!"
                self.assertEqual(shown(bare)[0].turn_in_to, "Bucko Bee")
                self.assertEqual(self.go(snow_done, auto_quests=[]), (title, "Bucko Bee"))
                self.assertIsNone(self.go(snow_done, auto_quests=[], beesmas={"quests": False}))

    def test_a_finished_one_is_handed_in_wherever_there_is_a_way(self):
        begins = ("Beesmas Begins", "Make 1,000 Honey. Complete! Talk to Bee Bear.")
        candles = ("Riley Bee's Honeyday Candles", "Collect 5 Pollen from the Rose Field. Complete! Talk to Riley Bee.")
        skirmish = ("Riley Bee: Skirmish", "Collect 5 Pollen from the Rose Field. Complete! Talk to Riley Bee.")
        for quest, giver in ((begins, "Bee Bear"), (candles, "Riley Bee")):
            self.assertEqual(self.go(quest, self.BUCKO, auto_quests=["Bucko Bee"]), (quest[0], giver))
            self.assertEqual(self.go(quest, self.BUCKO, auto_quests=["Bucko Bee"], waits=[f"giver:{giver}"]),
                             (self.BUCKO[0], "Pine Tree"))
            self.assertEqual(self.go(quest, self.BUCKO, auto_quests=["Bucko Bee"], beesmas={"quests": False}),
                             (self.BUCKO[0], "Pine Tree"))
        # only that one: Riley Bee isn't switched on, and nobody has a way to Panda Bear
        for quest in (skirmish, ("Panda Bear's Snowbear", "Defeat 5 Spiders. Complete! Talk to Panda Bear.")):
            self.assertEqual(self.go(quest, self.BUCKO, auto_quests=["Bucko Bee"]), (self.BUCKO[0], "Pine Tree"))

    def test_one_that_may_cost_something_isn_t_handed_in_even_if_that_box_was_missed(self):
        """Last in the menu nothing says how many boxes it has. Only the ones known to be free are handed in."""
        wreath = ("Honey Bee's Honey Wreath?", "Make 5 Honey. Complete! Talk to Honey Bee.")
        forge = ("Brown Bear's Frost Forge", "Make 5 Honey. Complete! Talk to Brown Bear.")  # nobody knows what it takes
        for quest, giver in ((wreath, "Honey Bee"), (forge, "Brown Bear")):
            for menu in ((quest, self.BUCKO), (self.BUCKO, quest)):
                found = shown(*menu)
                self.assertEqual(self.go(*menu, auto_quests=["Bucko Bee"]), (self.BUCKO[0], "Pine Tree"))
                self.assertIn(f"{quest[0]}: turn it in yourself", q.in_words(q.waiting(
                    found, dict(self.ON, auto_quests=["Bucko Bee"]), errands=due(), wall=0.0)))
                self.assertNotEqual(self.go(*menu, auto_quests=["Bucko Bee", giver])[1], giver)
        self.assertLess(q.FREE, set(q.BEESMAS))
        for name, objectives in BEESMAS.items():
            costs = any("give to" in t or t.startswith("Give ") and "Mutation" not in t for t, _kind, _where in objectives)
            self.assertFalse(costs and name in q.FREE, name)

    def test_nobody_is_talked_to_who_might_take_a_sticker(self):
        """Honey Bee is switched on, and what is read of his Honey Wreath isn't its name."""
        boxes = ("Make 999,999,999 Honey. Complete! Talk to Honey Bee.",
                 "Give Honey Bee a Honey Bee Bear sticker. Complete! Talk to Honey Bee.")
        hunt = ("Honey Bee's Honey Hunt", "Collect 3,000 Honey Tokens. Complete! Talk to Honey Bee.")
        for heading in ("Honey Bee's Honey Wreath?", "Honcy Bcc's Honcy Wrcath?", "Homcv Bee's Honcy Wrcath?", "Honey Bee: Wrcaht?"):
            for own in (boxes, boxes[:1]):
                for menu in ((heading, *own), hunt, self.BUCKO), (self.BUCKO, hunt, (heading, *own)), ((heading, *own), self.BUCKO):
                    self.assertEqual(self.go(*menu, auto_quests=["Honey Bee", "Bucko Bee"]), (self.BUCKO[0], "Pine Tree"),
                                     (heading, menu))
        for own in (boxes, boxes[:1]):  # the heading showed and wasn't read; one of its boxes is like one of the Hunt's
            page = [("quest", "", q.NAME_LOST), *(("objective", t) for t in own), ("objective", hunt[1]),
                    ("quest", "Honey Bee", q.HONEY_HUNT), ("objective", hunt[1])]
            self.assertIn("Honey Bee", q.held_back(q.merge([page])))
        self.assertEqual(q.held_back(shown(hunt, self.TOUR_DONE, self.SNOW_DONE)), {})
        self.assertEqual(self.go(hunt, self.BUCKO, auto_quests=["Honey Bee", "Bucko Bee"]), (hunt[0], "Honey Bee"))

    def test_a_free_one_is_handed_in_though_a_box_wasn_t_read(self):
        found = shown(self.SNOW_DONE[:2], self.TOUR_DONE)
        found[0].boxes = 2
        self.assertEqual((found[0].unread, found[0].takes, q.held_back(found)), (1, False, {}))

    def test_what_comes_along_anywhere_needs_no_turn(self):
        """1,000 snowflakes take days, and come while it gathers for Bucko Bee as well."""
        found = shown((self.SNOW[0], "Collect 1,000 Snowflakes."), self.BUCKO)
        p = q.choose(found, self.ON, errands=due("giver:Polar Bear"), wall=0.0, beesmas_first=True)
        self.assertEqual(p.quest.title, "Bucko Bee: Tour")
        p = q.choose(found[:1], self.ON, errands=due("giver:Polar Bear", "giver:Bucko Bee"), wall=0.0, beesmas_first=True)
        self.assertEqual(p.quest.title, self.SNOW[0])

    def test_taking_turns(self):
        found = shown(self.SNOW, self.POLAR, self.BUCKO)
        def go(first, **settings):
            p = q.choose(found, dict(self.ON, **settings), errands=due(), wall=0.0, beesmas_first=first)
            return p and p.quest.title
        self.assertEqual((go(False), go(True)), ("Polar Bear: Trail Mix", self.SNOW[0]))
        self.assertEqual(go(True, beesmas={"quests": False}), "Polar Bear: Trail Mix")
        stuck = ("Stick Bug's Nymph Hats", "Defeat 10 Cogmowers.")  # nothing to do in theirs: no turn
        p = q.choose(shown(stuck, self.POLAR, self.BUCKO), self.ON, errands=due(), wall=0.0, beesmas_first=True)
        self.assertEqual(p.quest.title, "Polar Bear: Trail Mix")
        done = q.choose(shown(self.SNOW, self.TOUR_DONE), self.ON, errands=due(), wall=0.0, beesmas_first=True)
        self.assertEqual(done.action, "turn_in")  # that comes before any gathering

    def test_handed_in(self):
        tour, snow, snow_done = shown(self.BUCKO), shown(self.SNOW), shown(self.SNOW_DONE)
        polar, name, his = shown(self.POLAR), self.SNOW[0], "Bucko Bee"
        self.assertTrue(q.handed_in(tour + polar, his, name))
        self.assertTrue(q.handed_in(polar, his, name))
        self.assertIsNone(q.handed_in([], his, name))
        self.assertFalse(q.handed_in(tour + snow_done, his, name))
        self.assertFalse(q.handed_in(tour + snow, his, name))  # it only looked finished
        # a finished one of his whose heading wasn't made out may be this one
        begins = ("Make 1,000 Honey. Complete! Talk to Bee Bear.",)
        for heading in ("Bccsmas Bcglns", "Beesmas Bcgms"):
            self.assertIsNot(q.handed_in(shown((heading, *begins)) + polar, "Bee Bear", "Beesmas Begins"), True, heading)
        lost = q.Quest("Bee Bear", q.NAME_LOST, [q.parse_objective(begins[0])])
        self.assertIsNone(q.handed_in([lost] + polar, "Bee Bear", "Beesmas Begins"))
        self.assertIsNot(q.handed_in(shown(("Bucko Bee's Snwo Mcahnie", *self.SNOW_DONE[1:])) + polar, his, name), True)
        for heading in ("Bucko Bee: Snwo Mcahnle", "Bucko Bee Snwo Mcahnle"):
            self.assertIsNot(q.handed_in(shown((heading, *self.SNOW_DONE[1:])) + polar, his, name), True, heading)
        self.assertTrue(q.handed_in(shown(self.TOUR_DONE) + polar, his, name))  # that one is another
        page = [("quest", "", q.NAME_LOST), *(("objective", t) for t in self.SNOW_DONE[1:]), ("quest", "Polar Bear", "Pie"),
                ("objective", self.SNOW[1])]
        self.assertIsNot(q.handed_in(q.merge([page]), his, name), True)
        basics = shown(("The Basics of Beesmas", "Collect 5,000 Pollen. 7/5,000"), self.SNOW)
        self.assertTrue(q.handed_in(basics, "Bee Bear", "Beesmas Begins"))  # no other quest in the menu
        # and the other one doesn't count for his quest that keeps coming
        self.assertTrue(q.handed_in(tour + snow_done, his, "Medley"))
        self.assertTrue(q.handed_in(polar + snow, his, "Medley"))
        self.assertFalse(q.handed_in(shown(self.TOUR_DONE) + snow, his, "Tour"))

    def test_what_costs_something_is_left_to_the_player(self):
        wreath = ("Honey Bee's Honey Wreath?", "Make 5 Honey. Complete! Talk to Honey Bee.",
                  "Give Honey Bee a Honey Bee Bear sticker. Complete! Talk to Honey Bee.")
        hunt = ("Honey Bee's Honey Hunt", "Collect 3,000 Honey Tokens. Complete! Talk to Honey Bee.")
        for menu in ((wreath, self.POLAR), (wreath, hunt, self.POLAR)):
            self.assertEqual(self.go(*menu, auto_quests=["Honey Bee", "Polar Bear"]), (self.POLAR[0], "Sunflower"))
        found = shown(wreath, hunt)
        self.assertEqual([x.turn_in_to for x in found], [None, "Honey Bee"])
        unread = q.Quest(found[0].giver, found[0].name, found[0].objectives[:1], 2)  # the box that says so wasn't read
        self.assertEqual((unread.done, unread.takes, unread.turn_in_to), (True, True, None))
        self.assertIn("Honey Bee: not going", q.in_words(q.waiting(
            found, dict(self.ON, auto_quests=["Honey Bee"]), errands=due(), wall=0.0)))
        self.assertEqual(self.go(hunt, self.POLAR, auto_quests=["Honey Bee"]), (hunt[0], "Honey Bee"))


# Every repeating quest of the six, as in Natro's tables (natro_macro.ahk, PolarBear ... RileyBee), in the order of
# their bars. A field, a colour or "Any": collect there. Mobs: kill. Ant, Boost: get. Feed: feed.
NATRO = {
    "Polar Bear": {
        "Aromatic Pie": "Rose, Pine Tree, Mantis, Ladybugs",
        "Beetle Brew": "Pineapple, Dandelion, Ladybugs, RhinoBeetles",
        "Candied Beetles": "Strawberry, Blue Flower, RhinoBeetles", "Exotic Salad": "Cactus, Rose, Blue Flower, Clover",
        "Extreme Stir-Fry": "Cactus, Bamboo, Dandelion, Spiders, Scorpions, Werewolf",
        "High Protein": "Sunflower, Mantis, Scorpions, Spiders", "Ladybug Poppers": "Blue Flower, Ladybugs",
        "Mantis Meatballs": "Pine Tree, Mantis", "Prickly Pears": "Cactus", "Pumpkin Pie": "Pumpkin, Sunflower, Mantis",
        "Scorpion Salad": "Rose, Scorpions", "Spiced Kebab": "Clover, Bamboo, Werewolf",
        "Spider Pot-Pie": "Mushroom, Spiders", "Spooky Stew": "Spider, Mushroom, Spiders, Werewolf",
        "Strawberry Skewers": "Strawberry, Bamboo, Scorpions", "Teriyaki Jerky": "Pineapple, Spider, Werewolf",
        "Thick Smoothie": "Strawberry, Pumpkin", "Trail Mix": "Sunflower, Pineapple",
        "Petal Tabbouleh": "Pineapple, Strawberry, RhinoBeetles", "Mashed Blooms": "Pumpkin, Spider, Bamboo, Spiders"},
    "Black Bear": {
        "Just White": "White", "Just Red": "Red", "Just Blue": "Blue", "A Bit Of Both": "Red, Blue",
        "Any Pollen": "Any", "The Whole Lot": "Red, Blue, White", "Between The Bamboo": "Blue, Bamboo",
        "Play In The Pumpkins": "White, Pumpkin",
        "Plundering Pineapples": "Any, Pineapple", "Stroll In The Strawberries": "Red, Strawberry",
        "Mid-Level Mission": "Spider, Strawberry, Bamboo", "Blue Flower Bliss": "Blue Flower",
        "Delve Into Dandelions": "Dandelion", "Fun In The Sunflowers": "Sunflower", "Mission For Mushrooms": "Mushroom",
        "Leisurely Lowlands": "Sunflower, Dandelion, Mushroom, Blue Flower",
        "Triple Trek": "Mountain Top, Pepper, Coconut", "Pepper Patrol": "Pepper"},
    "Bucko Bee": {
        "Abilities": "Any", "Bamboo": "Bamboo", "Bombard": "Any, RhinoBeetles, Ant, Ant", "Booster": "Any, BlueBoost",
        "Clean-Up": "Blue Flower, Bamboo, Pine Tree", "Extraction": "Clover, Cactus, Pumpkin",
        "Flowers": "Blue Flower",
        "Goo": "Blue", "Medley": "Any, Bamboo, Pine Tree", "Picnic": "Blue Flower, Blue, Feed, Ant, Ant",
        "Pine Trees": "Pine Tree", "Pollen": "Blue", "Scavenge": "Blue, Any, Blue",
        "Skirmish": "Blue Flower, RhinoBeetles",
        "Tango": "Blue, Any, Mantis", "Tour": "Blue Flower, Bamboo, Pine Tree, RhinoBeetles, Mantis",
        "Petals": "Pine Tree, Clover, Pineapple"},
    "Riley Bee": {
        "Abilities": "Any", "Booster": "Any, RedBoost", "Clean-Up": "Mushroom, Strawberry, Rose",
        "Extraction": "Clover, Cactus, Pumpkin", "Goo": "Red", "Medley": "Any, Strawberry, Rose",
        "Mushrooms": "Mushroom",
        "Picnic": "Mushroom, Strawberry, Feed, Ant", "Pollen": "Red", "Rampage": "All, Ladybugs, Ant", "Roses": "Rose",
        "Scavenge": "Red, Any, Strawberry", "Skirmish": "Mushroom, Ladybugs", "Strawberries": "Strawberry",
        "Tango": "Red, Any, Scorpions", "Tour": "Mushroom, Strawberry, Rose, Ladybugs, Scorpions",
        "Petals": "Strawberry, Clover, Spider"},
    # Brown Bear's are put together from fields and colours, and named after them (the wiki lists these 41)
    "Brown Bear": dict.fromkeys((
        "Sun-Dand Mush-Clove Bluf-Clove White-Mush White-Bluf Solo-Clove Straw-Spide Bamb-Spide White-Bamb-Mush "
        "Red-Straw-Sun Blue-Clove-Spide Solo-Spide Solo-Straw Solo-Bamb Blue-Pinap-Clove Red-Pinap-Dand Pinap-Bamb "
        "Pinap-Straw Solo-Cact White-Cact-Sun Blue-Pump-Bluf Red-Cact-Rose Blue-Pine-Mush White-Pine-Straw "
        "White-Rose-Bamb Red-Pump-Dand Red-Mount-Mush Blue-Mount-Bluf Solo-Mount Mount-Spide-Rose-Pinap "
        "Mount-Bamb-Pump-Sun Blue-Coco-Bluf Red-Coco-Mush White-Pepp-Pinap White-Pepp-Bamb Coco-Pepp-Clove-Pine "
        "Coco-Mount-Cact-Rose Solo-Coco Solo-Stump Red-Stump-Mush Blue-Stump-Rose").split())}
BROWN = {"Sun": "Sunflower", "Dand": "Dandelion", "Mush": "Mushroom", "Clove": "Clover", "Bluf": "Blue Flower",
         "Straw": "Strawberry", "Spide": "Spider", "Bamb": "Bamboo", "Pinap": "Pineapple", "Cact": "Cactus",
         "Pump": "Pumpkin", "Mount": "Mountain Top", "Coco": "Coconut", "Pepp": "Pepper", "Pine": "Pine Tree"}
MOBS = {"Mantis": "Mantises", "Ladybugs": "Ladybugs", "RhinoBeetles": "Rhino Beetles", "Spiders": "Spiders",
        "Scorpions": "Scorpions", "Werewolf": "Werewolves"}
# Where the game asks for something else than pollen or mobs: its words (wiki, December 2026); None: as usual
WORDS = {
    ("Polar Bear", "Petal Tabbouleh"): ["Catch 50 Green Bloom Petals.", "Catch 10 Pink Bloom Petals.", None],
    ("Polar Bear", "Mashed Blooms"): [None, "Catch 100 White Bloom Petals.", "Catch 10 Cyan Bloom Petals.", None],
    ("Bucko Bee", "Abilities"): ["Collect 3,055 Blue Ability Tokens."],
    ("Bucko Bee", "Bombard"): ["Collect 1,055 Bomb Tokens.", None, "Defeat 45 Ants.", "Defeat 35 Army Ants."],
    ("Bucko Bee", "Booster"): ["Collect 1,150 Blue Boost Tokens.", "Use the Blue Field Booster 1 Time."],
    ("Bucko Bee", "Clean-Up"): [f"Collect 33,000,000 Goo from the {f}." for f in (
        "Blue Flower Field", "Bamboo Field", "Pine Tree Forest")],
    ("Bucko Bee", "Extraction"): [f"Collect 132,000,000 Blue Pollen from the {f}." for f in (
        "Clover Field", "Cactus Field", "Pumpkin Patch")],
    ("Bucko Bee", "Goo"): ["Collect 330,000,000 Goo from Blue Flowers."],
    ("Bucko Bee", "Medley"): ["Collect 905 Blue Ability Tokens.", "Collect 66,000,000 Goo from the Bamboo Field.",
                              None],
    ("Bucko Bee", "Picnic"): [None, "Collect 90 Blueberry Tokens.", "Feed 35 Blueberries to your Bees.",
                              "Defeat 75 Ants.", "Defeat 70 Army Ants."],
    ("Bucko Bee", "Scavenge"): [None, "Collect 1,155 Blue Ability Tokens.", "Collect 155 Blueberry Tokens."],
    ("Bucko Bee", "Tango"): [None, "Collect 1,155 Blue Ability Tokens.", None],
    ("Bucko Bee", "Petals"): ["Catch 570 Blue Bloom Petals.", "Catch 40 Blue Bloom Petals in the Clover Field.",
                              "Catch 1 Blue Bloom Petal in the Pineapple Patch."],
    ("Riley Bee", "Abilities"): ["Collect 1,450 Red Ability Tokens."],
    ("Riley Bee", "Booster"): ["Collect 650 Red Boost Tokens.", "Use the Red Field Booster 1 Time."],
    ("Riley Bee", "Clean-Up"): [f"Collect 7,500,000 Goo from the {f} Field." for f in (
        "Mushroom", "Strawberry", "Rose")],
    ("Riley Bee", "Extraction"): [f"Collect 30,000,000 Red Pollen from the {f}." for f in (
        "Clover Field", "Cactus Field", "Pumpkin Patch")],
    ("Riley Bee", "Goo"): ["Collect 75,000,000 Goo from Red Flowers."],
    ("Riley Bee", "Medley"): ["Collect 400 Red Ability Tokens.", "Collect 15,000,000 Goo from the Strawberry Field.",
                              None],
    ("Riley Bee", "Picnic"): [None, "Collect 40 Strawberry Tokens.", "Feed 25 Strawberries to your Bees.",
                              "Defeat 35 Fire Ants."],
    ("Riley Bee", "Rampage"): ["Collect 55 Rage Tokens.", None, "Defeat 30 Fire Ants."],
    ("Riley Bee", "Scavenge"): [None, "Collect 650 Red Ability Tokens.", "Collect 55 Strawberry Tokens."],
    ("Riley Bee", "Tango"): [None, "Collect 650 Red Ability Tokens.", None],
    ("Riley Bee", "Petals"): ["Catch 320 Red Bloom Petals.", "Catch 15 Red Bloom Petals in the Clover Field.",
                              "Catch 10 Red Bloom Petals in the Spider Field."]}
# For petals of a colour Natro has one fixed field (marked "TODO: PETALDETECT"); here it is the field where blooms
# have that colour most often, by the wiki's chart
PETALS_IN = {"Green": "Clover", "Pink": "Strawberry", "White": "Dandelion", "Cyan": "Pineapple", "Red": "Rose",
             "Blue": "Pine Tree"}


def natro_quests():
    """(giver, heading, [(the menu's text, what Natro does)])"""
    names = {v: k for k, v in q.GAME_NAMES.items()}
    for giver, quests in NATRO.items():
        for quest, bars in quests.items():
            if giver == "Brown Bear":
                bars = ", ".join(BROWN.get(x, x) for x in quest.split("-") if x != "Solo")
            bars = bars.split(", ")
            words = WORDS.get((giver, quest)) or [None] * len(bars)
            yield giver, f"{giver}: {quest}", [(text or (
                f"Defeat 8 {MOBS[what]}." if what in MOBS else
                "Collect 250,000,000 Pollen." if what == "Any" else
                f"Collect 75,000,000 {what} Pollen." if what in ("Red", "Blue", "White") else
                f"Collect 75,000,000 Pollen from the {names[what]}."), what)
                for text, what in zip(words, bars, strict=True)]
    yield "Honey Bee", "Honey Bee's Honey Hunt", [("Collect 3,000 Honey Tokens.", "Any")]


class AsNatro(unittest.TestCase):
    """Every repeating quest: the same place as Natro's, objective by objective, until only feeding is left."""

    SETTINGS = dict(DEFAULTS, field="Coconut", ant_quests=True)  # Coconut: in none of them for "any"

    def play(self, heading, texts):
        """(the quest as read, {number of the objective: its Plan}), ticking off what was planned"""
        got = shown((heading, *texts), ("Mother Bear: Test", "Use 1 Oil."))[0]
        plans = {}
        while (p := q.choose([got], self.SETTINGS, errands=due(), wall=0.0)) is not None:
            plans[got.objectives.index(p.objective)] = p
            p.objective.done = True
        return got, plans

    def test_every_quest(self):
        mobs, seen = q.load_data()["mobs"], 0
        for giver, heading, bars in natro_quests():
            got, plans = self.play(heading, [text for text, _what in bars])
            self.assertEqual((got.turn_in_to, got.title, len(got.objectives), got.unread),
                             (giver, heading, len(bars), 0))
            for i, (text, what) in enumerate(bars):
                with self.subTest(heading, text=text):
                    seen += 1
                    p, o = plans.get(i), got.objectives[i]
                    colour = self.SETTINGS["colour_fields"].get(what.lower() if what != "Any" else next(
                        (c for c in ("red", "blue") if f" {c} " in text.lower()), None))
                    if what == "Feed":
                        self.assertEqual((p, o.kind), (None, "feed"))
                    elif what == "Ant":
                        self.assertEqual((p.action, o.kind), ("ant", "ant"))
                    elif what.endswith("Boost"):
                        self.assertEqual((p.action, p.colour), ("booster", what[:-5].lower()))
                    elif what in MOBS:
                        self.assertEqual((o.kind, p.field), ("mob", mobs[o.mob]["fields"][0]))
                        self.assertIn(o.mob.replace(" ", ""), what.lower())
                    elif what == "All":  # Rage tokens: anything that fights back
                        self.assertIn(p.field, {f for m in mobs.values() for f in m["fields"]})
                    elif "Bloom" in text and " in the " not in text:
                        self.assertEqual(p.field, PETALS_IN[text.split()[2]])
                    elif what == "Any":  # wherever it gathers; here the best field of a colour that's named
                        self.assertEqual(p.field, colour or "Coconut")
                    else:
                        self.assertEqual(p.field, colour or what)
            self.assertEqual(q.stuck([got], self.SETTINGS),
                             [(heading, f"{text} 0/50") for text, what in bars if what == "Feed"])
        self.assertEqual(seen, 278)

    def test_finished_ones_are_turned_in(self):
        for giver, heading, bars in natro_quests():
            to = giver if giver not in ("Bucko Bee", "Riley Bee") else f"Gifted {giver}"
            quests = shown((heading, *(f"{text} Complete! Talk to {to}." for text, _what in bars)))
            p = q.choose(quests, dict(DEFAULTS, auto_quests=[giver]), errands=due(), wall=0.0)
            self.assertEqual((p.action, p.giver, p.quest), ("turn_in", giver, quests[0]), heading)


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

    def scroll(self, late=0, lost=0):
        """Three screens. late: looks after the first scroll that still show the old one; lost: scrolls that do nothing."""
        pages = [[(10, f"Mother Bear: Test {'ABC'[i]}"), (46, f"Use {i + 1} Oil."), (62, "0/9")] for i in range(3)]
        frame, at = Frame(1, 1, bytes(4)), {"page": 0, "late": late, "lost": lost, "moved": False}

        def wheel(_x, _y, notches):
            if notches > 0:
                at["page"] = 0
            elif at["lost"]:
                at["lost"] -= 1
            else:
                at["page"], at["moved"] = min(2, at["page"] + 1), True
        driver = types.SimpleNamespace(game_frame=lambda: types.SimpleNamespace(height=1009, crop=lambda *a: frame),
                                       game_window=lambda: (1, 100, 50, 1920, 1009), click=lambda *a: None, wheel=wheel)

        def ocr(_crop):
            page = at["page"]
            if at["moved"] and at["late"]:
                at["late"] -= 1
                page = 0
            return {"width": 306, "lines": [{"text": t, "words": [{"x": 0, "y": y, "h": 14}]} for y, t in pages[page]]}
        with mock.patch.object(q.QuestMenu, "_second_lines", lambda *a: []):
            return [x.title for x in q.QuestMenu(driver, ocr, lambda s: None).read()]

    def test_a_slow_or_lost_scroll_is_not_the_end_of_the_menu(self):
        whole = [f"Mother Bear: Test {x}" for x in "ABC"]
        for hitch in ({}, {"late": 1}, {"lost": 1}):
            with self.subTest(hitch):
                self.assertEqual(self.scroll(**hitch), whole)


def recorded(name):
    """A game picture with the left side as recorded on 2026-12-25, the first day of Beesmas."""
    part = load_png(Path(__file__).parent / "pictures" / f"{name}.png")  # from (0, 100) on
    w, h = 1920, 1009
    data = bytearray(Frame.solid(w, h, (190, 220, 238)).bgra)
    for r in range(part.height):
        at = (100 + r) * w * 4
        data[at:at + part.width * 4] = part.bgra[r * part.width * 4:(r + 1) * part.width * 4]
    return Frame(w, h, bytes(data))


class NewMenu(unittest.TestCase):
    """Beesmas 2026: seasonal quests have a green heading over red, the boxes moved a little, and pinned quests show
    on the screen while the menu is closed."""
    TEXTS = {136: "Panda Bear's Snowbear", 174: "Defeat 5 Spiders.", 190: "1/5", 484: "Honey Bee's Honey Hunt",
             524: "Collect 3,500 Honey Tokens.", 540: "734/3,500", 586: "Polar Bear's Beesmas Feast",
             624: "Collect 10,000,000 Pollen from the", 640: "Pumpkin Patch. 46,580/10,000,000"}

    def menu(self, name, texts=None):
        self.crops = []

        def ocr(crop):
            self.crops.append(crop)
            return {"width": 306, "lines": [{"text": t, "words": [{"x": 50, "y": y, "h": 14}]} for y, t in
                                            (self.TEXTS if texts is None else texts).items()] if crop.width == 306 else []}
        frame = recorded(name)
        return q.QuestMenu(types.SimpleNamespace(game_frame=lambda: frame), ocr, None)

    def test_its_quests_by_their_colours(self):
        found = self.menu("menu_beesmas")._blocks()
        self.assertEqual([(b.top, b.head, b.season, b.cut, len(b.boxes)) for b in found],
                         [(0, False, True, False, 2), (128, True, True, False, 6), (478, True, False, False, 1),
                          (578, True, True, True, 2)])
        self.assertEqual([(round(b.filled, 1), b.finished) for b in found[1].boxes],
                         [(0.2, False), (0, False), (0.8, False), (0.3, False), (1, True), (1, True)])

    def test_each_box_belongs_to_the_heading_above_it(self):
        menu = self.menu("menu_beesmas")
        quests = q.merge([q.parse_page(menu.lines(), menu.red, menu.heads)])
        self.assertEqual([(x.name, len(x.objectives)) for x in quests],
                         [("Panda Bear's Snowbear", 1), ("Honey Bee's Honey Hunt", 1), ("Polar Bear's Beesmas Feast", 1)])
        self.assertEqual(quests[1].giver, "Honey Bee")

    def test_a_heading_that_was_not_read_does_not_lend_its_boxes_to_the_quest_above(self):
        """Stick Bug's boxes went to Polar Bear's quest, which then would never have been finished."""
        texts = {y: t for y, t in self.TEXTS.items() if y != 586}
        menu = self.menu("menu_beesmas", texts)
        page = q.parse_page(menu.lines(), menu.red, menu.heads)
        quests = q.merge([page])
        self.assertEqual([len(x.objectives) for x in quests], [1, 1, 1])
        self.assertEqual(quests[2].name, q.NAME_LOST)
        menu = self.menu("menu_beesmas")  # read on the next screen: then it is there once
        self.assertEqual(len(q.merge([page, q.parse_page(menu.lines(), menu.red, menu.heads)])), 3)

    def test_a_heading_cut_off_by_the_edge_of_the_menu(self):
        """The last three of Science Bear's seven were only on that screen, and were lost (2026-12-26)."""
        lights = ["Collect 400.000 Pollen with the Pulsar. 0/400.000", "Level up the Sunflower Beams 10 times. 0/10",
                  "Chase 77 Fireflies. 18/77", "Obtain 1 Traffic Light Sticker to give to Science Bear. 0/1"]

        def boxes(texts):
            return [("objective", t, "red") for t in texts]
        machine = [("quest", "", "Bucko Bee's Snow Machine"), *boxes(["Grow 50 Bamboo Shoots. 0/50"]), ("boxes", 1)]
        above = [*machine, ("quest", "", "Science Bear's Beesmas Lights"), *boxes(lights[:2])]
        below = [("quest", "", q.NAME_LOST), *boxes(["0/400.000", *lights[1:]]), ("boxes", 4),
                 ("quest", "", "Dapper Bear's Samovar"), *boxes(["Collect 500 Tokens from Planters. 0/500"])]
        quests = q.merge([above, below])
        self.assertEqual([(x.name, len(x.objectives), x.boxes) for x in quests],
                         [("Bucko Bee's Snow Machine", 1, 1), ("Science Bear's Beesmas Lights", 4, 4),
                          ("Dapper Bear's Samovar", 1, None)])
        self.assertTrue(quests[1].asks_a_gift)
        # Another quest that shares a box with the one above it, and has more than would fit
        other = [("quest", "", q.NAME_LOST), *boxes([lights[1], "Chase 77 Fireflies. 18/77"]), ("boxes", 2)]
        self.assertEqual(len(q.merge([above, other])[1].objectives), 2)

    def test_a_short_quest_cut_off_is_not_the_one_below_it(self):
        """With both on the screen before, and a box of the lower one never read, that one would count as finished."""
        def boxes(*texts):
            return [("objective", t) if t.endswith("Complete!") else ("objective", t, "red") for t in texts]
        bluff = boxes("Collect 160.000.000 Blue Pollen. Complete!", "Collect 140.000.000 Pollen from the Mountain Top "
                      "Field. Complete!", "Collect 81.000.000 Pollen from the Blue Flower Field. Complete!")
        treck = [("quest", "Black Bear", "Triple Treck"), *boxes(
            "Collect 150.000.000 Pollen from the Mountain Top Field. Complete!",
            "Collect 150.000.000 Pollen from the Coconut Field. Complete!")]
        quests = q.merge([[("quest", "Brown Bear", "Blue-Mount-Bluf"), *bluff, ("boxes", 3), *treck],
                          [("quest", "", q.NAME_LOST), *bluff[1:], ("boxes", 3), *treck, ("boxes", 3)]])
        self.assertEqual([(x.name, len(x.objectives), x.unread, x.done) for x in quests],
                         [("Blue-Mount-Bluf", 3, 0, True), ("Triple Treck", 2, 1, False)])

    def test_white_letters_on_green_are_dark_on_white_for_the_reader(self):
        self.menu("menu_beesmas").lines()
        crop = self.crops[0]
        row = [max(crop.pixel(x, 143)) for x in range(306)]
        self.assertTrue(all(v == 255 for v in row[:q.FACE] + row[q.PIN:]))  # neither the face nor the box to pin it
        self.assertLess(min(row), 60)
        self.assertGreater(sorted(row)[len(row) // 2], 180)

    def test_pinned_quests_are_not_the_open_menu(self):
        menu = self.menu("menu_pinned", {22: "Polar Bear: Ladybug Poppers", 58: "Defeat 30 Ladybugs. 0/30"})
        self.assertEqual((menu.lines(), menu.heads, self.crops), ([], None, []))


class Working(unittest.TestCase):
    def task(self, quests, fail=False):
        clock = FakeClock()
        self.ctx = types.SimpleNamespace(state={}, log=lambda e, **i: self.events.append((e, i)),
                                         controller=types.SimpleNamespace(clock=clock))
        self.events, self.went = [], []

        def make(field, minutes, check, _wish):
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

    def test_a_quest_that_went_missing_is_looked_for_again(self):
        looks = iter([menu(), menu(), menu()[1:], menu(), menu()])
        t = self.task(lambda: next(looks))
        t.run(self.ctx)
        t.look(self.ctx)
        self.assertEqual([x.title for x in t.quests], [x.title for x in menu()])
        gone = [menu()[1:], menu()[1:]]  # twice: it really is gone
        t.read = lambda ctx, only=None: gone.pop(0)
        t.look(self.ctx)
        self.assertEqual((len(t.quests), gone), (len(menu()) - 1, []))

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


class SeamInTheBar(unittest.TestCase):
    """2026-12-22, Bucko's Goo quest: the green part of the box ended in the middle of the number."""

    def test_the_seam_goes_the_letters_stay(self):
        green, red, dark = (110, 255, 100), (245, 110, 90), (27, 42, 53)
        f = Frame.solid(100, 40, green).with_rect(50, 0, 50, 40, red).with_rect(45, 10, 10, 10, dark)
        g = q.without_colours(f)
        self.assertEqual((g.width, g.height, len(g.bgra)), (100, 40, len(f.bgra)))
        self.assertTrue(min(g.pixel(10, 5)) > 240 and min(g.pixel(90, 5)) > 240)
        self.assertLess(max(g.pixel(47, 15)), 60)
        self.assertLess(max(g.pixel(53, 15)), 60)

    def test_a_progress_line_that_was_passed_over_is_looked_at_again(self):
        """Bucko's next quest: "0/1,410,000,000" was only read on its own and larger."""
        heads = {"lines": [{"text": t, "words": [{"t": t, "x": 20, "y": y, "w": 90, "h": 12}]} for y, t in (
            (18, "Bucko Bee: Pollen"), (56, "Collect 1.410.OOO.OOO Blue Pollen."),
            (118, "Brown Bear: Solo"), (156, "Collect 150.000.000 Blue Pollen."), (172, "Complete!"))]}
        looks = []

        def ocr(crop):
            if crop.width == 306:
                return {**heads, "width": 306}
            looks.append(crop.width // 288)
            return {"lines": [{"text": "0/1.410.OOO.OOO"}] if crop.width == 2 * 288 else []}
        driver = types.SimpleNamespace(game_frame=lambda: Frame.solid(1920, 1009, (200, 220, 240)).with_rect(
            60, 104, 48, 48, (255, 255, 255)))  # the menu's button: open
        lines = q.QuestMenu(driver, ocr, None).lines()
        self.assertEqual(looks, [1, 2])  # once small, once larger; the finished one wasn't looked at again
        quests = q.merge([q.parse_page(lines)])
        self.assertEqual([(x.title, x.objectives[0].have, x.objectives[0].done) for x in quests],
                         [("Bucko Bee: Pollen", 0, False), ("Brown Bear: Solo", None, True)])

    def test_a_digit_too_many_is_not_a_finished_quest(self):
        o = q.parse_objective("Collect 350.000.000 Goo from Blue Flowers. 1384309117/350.OOO.OOO")
        self.assertEqual((o.kind, o.have, o.done), ("goo", None, False))
        o = q.parse_objective("Collect 350,000.000 Goo from Blue Flowers. 138.430.117/350.000.000")
        self.assertEqual((o.have, o.need, o.done), (138430117, 350000000, False))


if __name__ == "__main__":
    unittest.main()
