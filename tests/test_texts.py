"""Texts that count things: "1 item", "both goals"."""

import types
import unittest

from bss.macro.session import lasted
from bss.macro.settings import DEFAULTS
from bss.macro.webhook import about
from bss.ui.pages.goals import GoalsPage
from bss.ui.widgets import counted


class Counting(unittest.TestCase):
    def test_one_and_more(self):
        self.assertEqual([counted(n, "item") for n in (0, 1, 2, 1200)], ["0 items", "1 item", "2 items", "1,200 items"])

    def test_minutes(self):
        self.assertEqual([lasted(s) for s in (20, 60, 90, 3600)],
                         ["less than a minute", "1 minute", "2 minutes", "60 minutes"])
        self.assertTrue(about({**DEFAULTS, "minutes": 1}).endswith("Stops after 1 minute."))
        self.assertTrue(about(DEFAULTS).endswith("Runs until you stop it."))

    def test_goals(self):
        """"For all 2 goals" stood over what to blend next."""
        for goals, text in ((["Gummy Boots"], "Gummy Boots"), (["a", "b"], "both goals"),
                            (["a", "b", "c"], "all 3 goals")):
            page = types.SimpleNamespace(plan_targets=lambda goals=goals: goals)
            self.assertEqual(GoalsPage.plan_label(page), text)


if __name__ == "__main__":
    unittest.main()
