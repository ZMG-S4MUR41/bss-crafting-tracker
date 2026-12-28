"""The quests in the order of how long they still take (settings: quest_order "easiest"), and how that is learned."""

import json
import tempfile
import types
import unittest
from pathlib import Path

from bss.macro import easiest
from bss.macro import quests as q
from bss.macro import settings as st
from bss.macro.errands import ErrandState
from bss.macro.quests import Quest, parse_objective
from tests import test_questloop


def quest(giver, name, *texts):
    return Quest(giver, name, [parse_objective(t) for t in texts], len(texts))


def settings(**changes):
    s = {**json.loads(json.dumps(st.DEFAULTS)), "auto_quests": ["Black Bear", "Bucko Bee", "Polar Bear"],
         "field": "Pine Tree", "quest_order": "easiest"}
    s["beesmas"]["quests"] = True
    return {**s, **changes}


def errands(**left):
    """An ErrandState by the seconds that are left; what isn't named is ready."""
    return types.SimpleNamespace(due=lambda name, now: not left.get(name), wait_left=lambda name, now: left.get(name, 0))


BUCKO = ("Bucko Bee", "Petals", "Catch 50 Blue Bloom Petals in the Clover Field. 46/50")
POLAR = ("Polar Bear", "Exotic Salad", "Collect 90,000 Pollen from the Pumpkin Patch. 0/90,000",
         "Catch 100 White Bloom Petals. 0/100", "Catch 10 Cyan Bloom Petals. 0/10", "Defeat 1 Spider. 0/1")
BLACK = ("Black Bear", "Pepper", "Collect 150,000,000 Pollen from the Pepper Patch. 113,000,000/150,000,000")
WREATH = ("", "Honey Bee's Honey Wreath?", "Catch 999 Yellow Bloom Petals. 775/999")
SAMOVAR = ("", "Dapper Bear's Samovar", "Collect 200,000,000 Pollen from the Stump Field. 0/200,000,000",
           "Collect 500 Tokens from Planters. 173/500")
NYMPHS = ("", "Stick Bug's Nymph Hats", "Defeat 50 Tenacious Brambles. 0/50")
HOUSE = ("", "Mother Bear's Gingerbread House", "Collect 7,000,000,000 Pollen. 0/7,000,000,000",
         "Collect 1,000 Snowflakes. 200/1,000")


def titles(lefts):
    return [x.quest.name for x in lefts]


class Order(unittest.TestCase):
    """The player's quests of 2026-12-27."""

    MENU = [HOUSE, NYMPHS, SAMOVAR, WREATH, POLAR, BUCKO, BLACK]

    def order(self, *menu, changes=(), **how):
        return easiest.order([quest(*x) for x in menu or self.MENU], settings(**dict(changes)), **how)

    def test_the_least_time_first_and_what_needs_the_player_last(self):
        lefts = self.order()
        self.assertEqual(titles(lefts), ["Pepper", "Petals", "Exotic Salad", "Honey Bee's Honey Wreath?",
                                         "Mother Bear's Gingerbread House", "Dapper Bear's Samovar",
                                         "Stick Bug's Nymph Hats"])
        self.assertEqual([(x.whole, x.doable) for x in lefts[-3:]], [(True, True), (False, True), (False, False)])
        self.assertLess(lefts[0].minutes, 8)
        self.assertLess(lefts[1].minutes, 15)
        self.assertLess(25, lefts[2].minutes)
        self.assertLess(lefts[2].minutes, 45)
        self.assertRegex(easiest.in_words(lefts), r"^Black Bear: Pepper about 5 min, Bucko Bee: Petals about 10 min, .*"
                                                  r"; not without you: Dapper Bear's Samovar about 4 min$")

    def test_choose_goes_by_it_whatever_the_list_says(self):
        found = [quest(*x) for x in self.MENU]
        how = settings(quests=["Polar Bear", "Bucko Bee"])
        self.assertEqual(q.choose(found, how).field, "Pepper")
        self.assertEqual(q.choose(found, how, beesmas_first=True).field, "Pepper")  # no turns
        self.assertEqual(q.choose(found, {**how, "quest_order": "list"}, errands=errands(), wall=0.0).field, "Spider")
        self.assertFalse(q.shared(how))
        self.assertTrue(q.shared({**how, "quest_order": "list"}))

    def test_a_finished_one_comes_before_all(self):
        done = quest("Polar Bear", "Pie", "Defeat 1 Spider. Complete! Talk to Polar Bear.")
        plan = q.choose([quest(*BUCKO), done], settings(), errands=errands(), wall=0.0)
        self.assertEqual((plan.action, plan.giver), ("turn_in", "Polar Bear"))

    def test_only_listed_still_restricts(self):
        only = dict(only_listed=True, auto_quests=["Bucko Bee"], beesmas={"quests": False}, quests=["Polar Bear"])
        self.assertEqual(titles(self.order(changes=only)), ["Petals", "Exotic Salad"])

    def test_beesmas_only_if_switched_on_or_on_the_list(self):
        off = dict(beesmas={"quests": False})
        self.assertEqual(titles(self.order(changes=off)), ["Pepper", "Petals", "Exotic Salad"])
        self.assertIn("Honey Bee's Honey Wreath?", titles(self.order(changes={**off, "quests": [WREATH[1]]})))
        self.assertIn("Honey Bee's Honey Wreath?: Beesmas quests are switched off",
                      q.in_words(q.waiting([quest(*WREATH)], settings(**off, auto_quests=[]), errands=errands(), wall=0.0)))

    def test_it_stays_with_the_quest_it_began(self):
        """18 minutes against 22 is no reason to change over, 9 against 22 is."""
        def first(other, current):
            begun = quest("Brown Bear", "Begun", "Catch 18 Blue Bloom Petals in the Rose Field. 0/18")
            new = quest("Riley Bee", "New", f"Catch {other} Blue Bloom Petals in the Clover Field. 0/{other}")
            return titles(easiest.order([begun, new], settings(), current=current))[0]
        self.assertEqual(first(15, None), "New")
        self.assertEqual(first(15, "Brown Bear: Begun"), "Begun")
        self.assertEqual(first(7, "Brown Bear: Begun"), "New")
        self.assertEqual(first(20, "Riley Bee: New"), "New")

    def test_a_stay_that_serves_two_quests_is_worth_more(self):
        alone = quest("Brown Bear", "Alone", "Collect 500,000,000 Pollen from the Clover Field. 0/500,000,000")
        both = quest("Black Bear", "Both", "Collect 550,000,000 Pollen from the Rose Field. 0/550,000,000")
        also = quest("Riley Bee", "Also", "Collect 540,000,000 Pollen from the Rose Field. 0/540,000,000",
                     "Catch 500 Red Bloom Petals. 0/500")
        s = settings()
        s["tokens"]["hive"] = "mixed"  # the same pace in both fields
        self.assertEqual(titles(easiest.order([both, alone], s)), ["Alone", "Both"])
        self.assertEqual(titles(easiest.order([both, alone, also], s))[0], "Both")

    def test_one_field_for_several_objectives(self):
        """The blue pollen in Blue Flower too, where the quest takes it anyway, and there the longest first."""
        found = quest("Brown Bear", "Blue-Bluf", "Collect 50,000,000 Blue Pollen. 0/50,000,000",
                      "Collect 90,000,000 Pollen from the Blue Flower Field. 0/90,000,000")
        (left,) = easiest.order([found], settings())
        self.assertEqual([(o.need, f) for o, f in left.parts], [(90_000_000, "Blue Flower"), (50_000_000, "Blue Flower")])
        self.assertLess(left.minutes, 4)
        self.assertEqual(q.choose([found], settings()).objective.need, 90_000_000)
        self.assertEqual(q.choose([found], settings(), blocked={"Blue Flower"}).field, "Pine Tree")

    def test_waits_count_but_not_on_top_of_the_work(self):
        spider = quest("Polar Bear", "Spiders", "Defeat 2 Spiders. 0/2")
        (left,) = easiest.order([spider], settings())
        self.assertAlmostEqual(left.minutes, 30 + 2 * 2.35)  # one now, and one when it is back
        (left,) = easiest.order([quest("Polar Bear", "Spiders", "Defeat 2 Spiders. 1/2")], settings(), now=600,
                                visited={("spider", "Spider"): 0.0})
        self.assertAlmostEqual(left.minutes, 20 + 2.35)
        gather = "Collect 1,000 Bomb Tokens. 620/1,000"
        (left,) = easiest.order([quest("Polar Bear", "Spiders", "Defeat 2 Spiders. 0/2", gather)], settings())
        self.assertAlmostEqual(left.minutes, 34.7)  # the 21.6 for the tokens go by meanwhile
        ants = quest("Bucko Bee", "Ants", "Defeat 10 Ants. 0/10")
        (left,) = easiest.order([ants], settings(ant_quests=True), errands=errands(ant_challenge=2400), wall=0.0)
        self.assertAlmostEqual(left.minutes, 43)
        self.assertFalse(easiest.order([ants], settings(ant_quests=False))[0].whole)

    def test_while_it_waits_it_does_the_next(self):
        found = [quest("Polar Bear", "Spiders", "Defeat 1 Spider. 0/1"), quest(*WREATH)]
        how = dict(now=1500.0, visited={("spider", "Spider"): 0.0}, errands=errands(), wall=0.0)
        self.assertEqual(titles(easiest.order(found, settings(), **how))[0], "Spiders")
        self.assertEqual(q.choose(found, settings(auto_quests=["Polar Bear"]), **how).field, "Sunflower")
        how["now"] = 1801.0
        self.assertEqual(q.choose(found, settings(auto_quests=["Polar Bear"]), **how).field, "Spider")

    def test_snowflakes_are_nobodys_turn(self):
        """1,000 of them take days and come in any field: the longest quest, and the last thing to go to a field for."""
        flakes = ("", "Mother Bear's Gingerbread House", "Collect 1,000 Snowflakes. 200/1,000")
        found, s = [quest(*flakes), quest(*SAMOVAR)], settings(auto_quests=[])
        self.assertEqual(q.choose(found, s, errands=errands(), wall=0.0).quest.name, SAMOVAR[1])
        self.assertEqual(q.choose(found[:1], s, errands=errands(), wall=0.0).quest.name, flakes[1])

    def test_what_is_not_read_does_not_come_first_for_ever(self):
        unread = quest("Riley Bee", "Unread", "Collect 90 Pollen from the Bamboo Field.")
        self.assertGreater(easiest.order([unread], settings())[0].minutes, 10)
        unread = quest("Riley Bee", "Unread", "Collect 90 Pollen from the Bamboo Field. 0/90")
        unread.boxes = 2
        self.assertEqual(easiest.order([unread], settings())[0].minutes, easiest.UNREAD_MIN)
        unread.boxes, unread.aside = 1, 1
        self.assertEqual(easiest.order([unread], settings())[0].minutes, easiest.ASIDE_MIN)

    def test_every_kind_has_a_time(self):
        for text in ("Collect 9,000 Goo.", "Make 1,000,000 Honey.", "Collect 25 Tokens in the Clover Field.",
                     "Collect 5 Stacks of Inspire.", "Defeat 5 Rhino Beetles.", "Use the Blue Field Booster 2 Times.",
                     "Collect 30 Rage Tokens.", "Complete 3 Ant Challenges.", "Defeat 1 Vicious Bee.",
                     "Collect 40 Strawberry Tokens.", "Collect 9,000,000 White Pollen."):
            s = settings(ant_quests=True)
            s["vicious"]["on"] = True
            (left,) = easiest.order([quest("Black Bear", "X", text)], s, errands=errands(), wall=0.0)
            self.assertTrue(left.whole and left.doable and 0 < left.minutes < 10_000, (text, left))


class Learning(unittest.TestCase):
    PETALS = "Catch 50 Blue Bloom Petals in the Clover Field."

    def stay(self, paces, before, after, minutes=15, field="Clover"):
        paces.begin([quest("Bucko Bee", "Petals", f"{self.PETALS} {before}/50")])
        paces.end(field, minutes)
        paces.read([quest("Bucko Bee", "Petals", f"{self.PETALS} {after}/50")])

    def setUp(self):
        self.o = parse_objective(f"{self.PETALS} 0/50")
        self.paces = easiest.Paces(settings())

    def pace(self):
        return self.paces.of(self.o, "Clover")

    def test_what_comes_in_counts(self):
        self.assertEqual(self.pace(), easiest.PETALS_RARE)
        for _ in range(8):
            self.stay(self.paces, 0, 30)
        self.assertAlmostEqual(self.pace(), 2, delta=0.15)
        for _ in range(16):  # what was seen long ago is forgotten
            self.stay(self.paces, 10, 10)
        self.assertLess(self.pace(), 0.3)
        self.assertLessEqual(self.paces.seen["blue petals@Clover"][1], easiest.MEMORY_MIN)

    def test_a_misread_number_does_little(self):
        """In the log of 2026-12-27 it said 45/50 of 16."""
        self.stay(self.paces, 45, 16)
        self.assertEqual(self.paces.seen, {})
        big = parse_objective("Collect 900,000,000 Pollen from the Rose Field. 0/900,000,000")
        before = self.paces.of(big, "Rose")
        self.paces.saw(big, "Rose", 890_000_000, 10)
        self.assertLessEqual(self.paces.of(big, "Rose"), 3 * before)

    def test_only_what_the_field_serves(self):
        self.stay(self.paces, 10, 10, field="Rose")
        self.stay(self.paces, 10, 10, minutes=0.5)
        self.assertEqual(self.paces.seen, {})

    def test_the_objective_the_stay_ended_with(self):
        """It isn't on the pinned list any more."""
        found = quest("Bucko Bee", "Petals", f"{self.PETALS} 10/50")
        self.paces.begin([found])
        self.paces.end("Clover", 20, found.objectives[0])
        self.assertEqual(self.paces.seen, {"blue petals@Clover": (40, 20)})
        self.paces.read([])
        self.assertEqual(self.paces.seen, {"blue petals@Clover": (40, 20)})

    def test_a_stay_that_was_none(self):
        self.paces.begin([quest(*BUCKO)])
        self.paces.drop()
        self.paces.read([quest(*BUCKO)])
        self.assertEqual(self.paces.seen, {})

    def test_the_next_run_knows_it(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            state = ErrandState(path)
            state.mark("blueberry", 1000.0)
            self.stay(easiest.Paces(settings(), state), 0, 30)
            again = easiest.Paces(settings(), ErrandState(path))
            self.assertEqual(again.seen, {"blue petals@Clover": (30, 15)})
            self.assertGreater(ErrandState(path).wait_left("blueberry", 1000.0), 0)
            for damaged in ([], {"a@b": 5}, {"a@b": {"amount": -1, "minutes": 5}}, {"a@b": {"amount": True, "minutes": 5}},
                            {"a@b": {"amount": 1, "minutes": 0}}, {"a@b": {"amount": float("nan"), "minutes": 5}}):
                path.write_text(json.dumps({"paces": damaged}), encoding="utf-8")
                self.assertEqual(ErrandState(path).paces(), {}, damaged)
            self.assertTrue(ErrandState(path).keep_pace("x@y", 1, 2))
            self.assertEqual(ErrandState(path).paces(), {"x@y": (1, 2)})


class OwnSteps(unittest.TestCase):
    """2026-12-28: "farming pollen for bucko bee quests then pollen for polar bear quests"."""

    QUESTS = [quest("Polar Bear", "Pie", "Collect 60,000 Pollen from the Sunflower Field. 0/60,000",
                    "Defeat 8 Mantises. 2/8"),
              quest("Bucko Bee", "Blues", "Collect 9,000,000,000 Pollen from the Bamboo Field. 0/9,000,000,000",
                    "Catch 50 Blue Bloom Petals in the Clover Field. 0/50"),
              quest("", "Honey Bee's Honey Wreath?", "Catch 999 Yellow Bloom Petals. 775/999")]

    def fields(self, *steps, **more):
        s = settings(quest_steps=[list(x) for x in steps], quest_order=more.pop("order", "easiest"))
        out, blocked = [], set()
        while (plan := q.choose(self.QUESTS, s, blocked=blocked, **more)) and len(out) < 4:
            out.append(plan.field)
            blocked.add(plan.field)
        return out

    def test_giver_and_kind_in_turn(self):
        for order in ("easiest", "list"):
            self.assertEqual(self.fields(("Bucko Bee", "pollen"), ("Polar Bear", "pollen"), order=order)[:2],
                             ["Bamboo", "Sunflower"])
            self.assertEqual(self.fields(("Polar Bear", "pollen"), ("Bucko Bee", "petals"), order=order)[:2],
                             ["Sunflower", "Clover"])
            self.assertEqual(self.fields(("Bucko Bee", "petals"), ("Polar Bear", "mobs"), order=order)[:2],
                             ["Clover", "Pine Tree"])
            self.assertEqual(self.fields(("Beesmas", "petals"), order=order)[0], "Sunflower")
            self.assertEqual(self.fields(("Every giver", "mobs"), order=order)[0], "Pine Tree")

    def test_what_cant_be_done_now_gives_way(self):
        s = settings(quest_steps=[["Polar Bear", "mobs"], ["Bucko Bee", "pollen"]])
        visited = {("mantis", f): 100.0 for f in q.load_data()["mobs"]["mantis"]["fields"]}
        self.assertEqual(q.choose(self.QUESTS, s, now=160.0, visited=visited).field, "Bamboo")

    def test_a_talk_still_comes_first(self):
        done = quest("Black Bear", "Pepper", "Collect 100 Pollen from the Pepper Patch. 100/100")
        s = settings(quest_steps=[["Bucko Bee", "pollen"]])
        self.assertEqual(q.choose([*self.QUESTS, done], s, errands=errands(), wall=0.0).action, "turn_in")

    def test_damaged_settings(self):
        self.assertEqual(st.own_steps([["Bucko Bee", "pollen"], 5, ["x"], ["Nobody", "pollen"], ["Polar Bear", 3],
                                       ["Bucko Bee", "pollen"]]), [["Bucko Bee", "pollen"]])


class Night(test_questloop.Night):
    """The run of test_questloop.py, with its menu that goes on. Its tests run by time there and by the list here."""

    def play(self, hours, **changed):
        super().play(hours, **{"quest_order": "list", **changed})

    def orders(self):
        return [i["message"] for _t, e, i in self.events if e == "quest" and "quest order" in str(i.get("message"))]

    def test_it_says_the_order_and_the_time(self):
        self.menu = [test_questloop.menu_quest("Polar Bear", "Long", "Collect 90,000 Bomb Tokens. 5/90,000"),
                     test_questloop.menu_quest("Bucko Bee", "Short", "Collect 900 Pollen from the Rose Field. 5/900")]
        self.play(2, quests=["Polar Bear", "Bucko Bee"], quest_order="easiest")
        self.assertEqual(self.stays[0][0], "Rose")
        self.assertRegex(self.orders()[0], r"^quest order: Bucko Bee: Short about \d+ min, Polar Bear: Long about \d+ h$")
        stays = [i for _t, e, i in self.events if e == "quest" and i.get("objective") and "field" in i]
        self.assertRegex(stays[0]["left"], r"^about \d+ min$")
        self.assertLessEqual(len(self.orders()), len(stays))
        self.assertIn("bomb@Pine Tree", self.ctx.errands.paces())

    def test_by_the_list_nothing_is_said(self):
        self.play(1)
        self.assertEqual(self.orders(), [])
        self.assertFalse([i for _t, e, i in self.events if e == "quest" and "left" in i])


class SettingsAndCommands(unittest.TestCase):
    def test_the_setting(self):
        self.assertEqual(st.DEFAULTS["quest_order"], "tasks")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s.json"
            for saved, loaded in (("list", "list"), ("easiest", "easiest"), ("other", "tasks"), (5, "tasks")):
                path.write_text(json.dumps({"quest_order": saved}), encoding="utf-8")
                self.assertEqual(st.load(path)["quest_order"], loaded)

    def test_the_switch(self):
        run_with = test_questloop.CommandLine.run_with
        for args, order in (((), "tasks"), (("--quest-order", "list"), "list"), (("--quests", "Brown Bear"), "list"),
                            (("--quests", "Brown Bear", "--quest-order", "easiest"), "easiest")):
            self.assertEqual(run_with(self, *args)["quest_order"], order, args)


if __name__ == "__main__":
    unittest.main()
