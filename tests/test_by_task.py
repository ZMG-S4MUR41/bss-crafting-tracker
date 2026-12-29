"""The quests side by side: mobs that are back, then the easiest quest and in it pollen first (quest_order "tasks")."""

import unittest

from bss.macro import quests as q
from bss.macro import settings as st
from tests.test_easiest import errands, quest, settings as with_all

POPPERS = ("Polar Bear", "Ladybug Poppers", "Collect 220,000 Pollen from the Blue Flower Field. 0/220,000",
           "Defeat 30 Ladybugs. 18/30")  # 2026-12-28: it stood in Strawberry for the ladybugs, the pollen still to do
CLEAN_UP = ("Bucko Bee", "Clean-up", "Collect 46,000,000 Goo from the Bamboo Field. 0/46,000,000")
PICNIC = ("Bucko Bee", "Picnic", "Collect 180,000,000 Pollen from the Blue Flower Field. 46,223/180,000,000",
          "Collect 110 Blueberry Tokens. 5/110", "Defeat 95 Ants. 87/95")
PETALS = ("Bucko Bee", "Petals", "Catch 50 Blue Bloom Petals in the Clover Field. 46/50")
WREATH = ("", "Honey Bee's Honey Wreath?", "Catch 999 Yellow Bloom Petals. 990/999")
HOUSE = ("", "Mother Bear's Gingerbread House", "Collect 7,000,000,000 Pollen. 0/7,000,000,000")


def settings(**changes):
    return with_all(**{"quest_order": "tasks", "only_listed": True, "auto_quests": ["Bucko Bee", "Polar Bear"],
                      "ant_quests": True, **changes})


class ByTask(unittest.TestCase):
    def coming(self, *menu, how=None, **more):
        more = {"errands": errands(), "wall": 0.0, **more}
        found = q.upcoming([quest(*x) for x in menu], settings(**(how or {})), **more)
        return [(p.stage, p.quest.name, p.objective.kind, p.field) for p in found if p.objective]

    def test_mobs_then_the_easiest_quest_with_its_pollen_first(self):
        parts = self.coming(HOUSE, WREATH, POPPERS, PICNIC)
        self.assertEqual([p[:3] for p in parts], [
            (0, "Ladybug Poppers", "mob"), (0, "Picnic", "ant"), (1, "Honey Bee's Honey Wreath?", "petals"),
            (1, "Ladybug Poppers", "pollen"), (1, "Picnic", "pollen"), (1, "Picnic", "tokens"),
            (1, "Mother Bear's Gingerbread House", "pollen")])
        self.assertLess([p[1] for p in parts].index("Honey Bee's Honey Wreath?"),  # nine petals before seven billion
                        [p[1] for p in parts].index("Mother Bear's Gingerbread House"))

    def test_of_two_that_take_as_long_the_one_with_pollen(self):
        """Asked for on 2026-12-29: "combine the easiest quests and pollen firsts". """
        petals = ("Bucko Bee", "Short", "Catch 50 Blue Bloom Petals in the Pine Tree Forest. 0/50")  # 10 minutes

        def first(pollen):
            return self.coming(petals, ("Polar Bear", "Pollen", f"Collect {pollen} Pollen from the Pine Tree Forest. 0/{pollen}"))[0][1]
        self.assertEqual(first("900,000,000"), "Pollen")  # 9
        self.assertEqual(first("1,300,000,000"), "Pollen")  # 13, a little longer
        self.assertEqual(first("4,000,000,000"), "Short")  # 40

    def test_what_only_the_player_can_finish_comes_after_the_others(self):
        parts = self.coming(("Bucko Bee", "Feed", "Collect 900 Pollen from the Rose Field. 0/900", "Feed 25 Blueberries. 0/25"),
                            PETALS, CLEAN_UP)
        self.assertEqual([p[1] for p in parts], ["Petals", "Clean-up", "Feed"])

    def test_waits_do_not_make_a_quest_harder(self):
        """Its spider is away for half an hour, but the pollen is a minute's work: first, and the rest runs meanwhile."""
        parts = self.coming(("Polar Bear", "Pie", "Defeat 5 Spiders. 2/5", "Collect 90,000 Pollen from the Spider Field. 0/90,000"),
                            ("Bucko Bee", "Goo", "Collect 20,000,000 Goo from the Bamboo Field. 0/20,000,000"),
                            now=10.0, visited={("spider", "Spider"): 0.0})
        self.assertEqual([p[1:3] for p in parts], [("Pie", "pollen"), ("Goo", "goo")])

    def test_the_players_own_quests_of_that_evening(self):
        self.assertEqual([p[:3] for p in self.coming(CLEAN_UP, POPPERS, WREATH)][:2],
                         [(0, "Ladybug Poppers", "mob"), (1, "Honey Bee's Honey Wreath?", "petals")])

    def test_while_the_mobs_are_away_the_others_get_their_turn(self):
        fought = ("Polar Bear", "Ladybug Poppers", "Collect 220,000 Pollen from the Blue Flower Field. Complete!",
                  "Defeat 30 Ladybugs. 18/30")
        ladybug = q.load_data()["mobs"]["ladybug"]
        visited = {("ladybug", f): 1000.0 for f in ladybug["fields"]}
        now = self.coming(PETALS, fought, now=1010.0, visited=visited)
        self.assertEqual([p[:3] for p in now], [(1, "Petals", "petals")])
        later = self.coming(PETALS, fought, now=1000.0 + 60 * ladybug["respawn"], visited=visited)
        self.assertEqual([p[:3] for p in later], [(0, "Ladybug Poppers", "mob"), (1, "Petals", "petals")])

    def test_a_field_that_serves_two_quests_comes_first(self):
        parts = self.coming(("Polar Bear", "A", "Collect 100,000,000 Pollen from the Blue Flower Field. 0/100,000,000"),
                            ("Bucko Bee", "B", "Collect 90,000,000 Pollen from the Blue Flower Field. 0/90,000,000",
                             "Collect 80,000,000 Pollen from the Pine Tree Forest. 0/80,000,000"))
        self.assertEqual([p[3] for p in parts], ["Blue Flower", "Blue Flower", "Pine Tree"])
        self.assertEqual(parts[0][1], "A")  # the stay goes on until the longer one is done

    def test_pollen_that_names_no_field_goes_along(self):
        parts = self.coming(("Polar Bear", "A", "Collect 100,000,000 Pollen from the Bamboo Field. 0/100,000,000"),
                            ("Bucko Bee", "B", "Collect 50,000,000 Blue Pollen. 0/50,000,000"))
        self.assertEqual([p[3] for p in parts], ["Bamboo", "Bamboo"])

    def test_a_finished_one_first_of_all(self):
        menu = [quest(*PICNIC), quest("Polar Bear", "Pie", "Defeat 1 Spider. Complete! Talk to Polar Bear.")]
        plan = q.choose(menu, settings(), errands=errands(), wall=0.0)
        self.assertEqual((plan.action, plan.giver, plan.stage), ("turn_in", "Polar Bear", q.HAND_IN))
        self.assertEqual([x.name for x in q.ready_to_hand_in(menu, settings())], ["Pie"])
        self.assertEqual(q.ready_to_hand_in(menu, settings(auto_quests=["Bucko Bee"])), [])

    def test_the_players_own_steps_before_it(self):
        steps = {"quest_steps": [["Bucko Bee", "petals"], ["Polar Bear", "mobs"]]}
        parts = self.coming(PETALS, POPPERS, how=steps)
        self.assertEqual([p[:3] for p in parts], [(-2, "Petals", "petals"), (-1, "Ladybug Poppers", "mob"),
                                                  (1, "Ladybug Poppers", "pollen")])

    def test_what_doesnt_count_is_left_alone(self):
        black = ("Black Bear", "Pepper", "Collect 150,000,000 Pollen from the Pepper Patch. 0/150,000,000")
        self.assertEqual(self.coming(black), [])
        self.assertEqual([p[0] for p in self.coming(black, how={"only_listed": False})], [1])
        self.assertEqual([p[0] for p in self.coming(black, how={"quests": ["Black Bear: Pepper"]})], [1])
        off = {"beesmas": {**st.DEFAULTS["beesmas"], "quests": False}}
        self.assertEqual(self.coming(WREATH, how={**off, "only_listed": False}), [])

    def test_a_field_to_be_left_alone_and_why_nothing_is_done(self):
        self.assertEqual(self.coming(POPPERS, blocked={"Blue Flower"}), [(0, "Ladybug Poppers", "mob", "Strawberry")])
        waits = q.waiting([quest(*POPPERS)], settings(), blocked={"Blue Flower", "Strawberry", "Clover", "Mushroom"},
                          errands=errands(), wall=0.0)
        self.assertIn("staying away from Blue Flower", " ".join(w[1] for w in waits))


if __name__ == "__main__":
    unittest.main()
