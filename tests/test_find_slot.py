import types
import unittest
from unittest import mock

from bss.macro import live


class FindSlot(unittest.TestCase):
    """Starting away from the hive: the reset empties the bag, and an empty bag's pad shows the banner."""

    def find(self, prompts, banner_at=None):
        """prompts: the prompt on each tile from the ramp. Returns (slot or the error, keys pressed)."""
        at, pressed = {"tile": 0}, []

        class Walker:
            def walk(self, tiles, *keys):
                if keys == ("d",) and tiles == 1:
                    at["tile"] += 1
                elif tiles > 60:  # to the ramp
                    at["tile"] = 0
                elif keys == ("a",) and tiles == 1:
                    at["tile"] += 1

            def rotate(self, n):
                pass
        ctx = types.SimpleNamespace(
            walker=Walker(), state={}, log=lambda *a, **k: None, runner=types.SimpleNamespace(hive_slot=1),
            controller=types.SimpleNamespace(tap=lambda key, s: pressed.append((key, at["tile"])), wait=lambda s: None),
            detect=lambda name: name == "hive_banner" and at["tile"] == banner_at)
        drv = types.SimpleNamespace(game_frame=lambda: None)
        with mock.patch.object(live, "orient_at_hive"), mock.patch.object(live, "walk_home"), \
                mock.patch("bss.macro.rejoin.prompt_text", lambda ocr, frame: prompts.get(at["tile"], "")):
            try:
                return live.find_slot(ctx, None, drv, press=False), pressed
            except RuntimeError as e:
                return str(e), pressed

    def test_the_banner_is_your_hive_and_free_ones_before_it_are_passed_by(self):
        slot, pressed = self.find({3: "Claim Hive"}, banner_at=22)
        self.assertEqual((slot, pressed), (3, []))

    def test_make_honey_is_your_hive(self):
        self.assertEqual(self.find({3: "Claim Hive", 12: "Make Honey"}), (2, []))

    def test_without_a_hive_a_free_one_is_claimed(self):
        self.assertEqual(self.find({12: "Claim Hive"}), (2, [("e", 12)]))

    def test_no_hive_at_all_is_said(self):
        self.assertEqual(self.find({}), ("couldn't find or claim a hive", []))


if __name__ == "__main__":
    unittest.main()
