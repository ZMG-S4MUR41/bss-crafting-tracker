"""Quest counts typed on the Quests page are kept and saved, even when the box never loses focus."""
import unittest
from types import SimpleNamespace
from unittest import mock

from bss.ui.app import App


def fake_app(counts=None):
    return SimpleNamespace(quest_news=(), toast_box=None, quest_toast=None, quest_counts=dict(counts or {}), schedule_save=mock.Mock(), refresh_sidebar=mock.Mock(),
                           set_status=mock.Mock(), root=mock.Mock(), current="Quests")


class SetCount(unittest.TestCase):
    def test_typing_saves_without_redrawing_the_page(self):
        app = fake_app({"Polar Bear": 27})
        App.set_count(app, "Polar Bear", "278", typing=True)
        self.assertEqual(app.quest_counts["Polar Bear"], 278)
        app.schedule_save.assert_called_once()
        app.root.after.assert_not_called()  # a redraw would rebuild the box being typed in

    def test_emptied_box_while_typing_keeps_the_old_count(self):
        app = fake_app({"Polar Bear": 278})
        App.set_count(app, "Polar Bear", "", typing=True)
        App.set_count(app, "Polar Bear", "27x", typing=True)
        self.assertEqual(app.quest_counts["Polar Bear"], 278)
        app.schedule_save.assert_not_called()
        app.set_status.assert_not_called()

    def test_enter_saves_and_redraws(self):
        app = fake_app()
        App.set_count(app, "Bucko Bee", "130")
        self.assertEqual(app.quest_counts["Bucko Bee"], 130)
        app.schedule_save.assert_called_once()
        app.root.after.assert_called_once()

    def test_bad_number_on_enter_is_reported(self):
        app = fake_app({"Bucko Bee": 5})
        App.set_count(app, "Bucko Bee", "lots")
        self.assertEqual(app.quest_counts["Bucko Bee"], 5)
        app.set_status.assert_called_once()


if __name__ == "__main__":
    unittest.main()
