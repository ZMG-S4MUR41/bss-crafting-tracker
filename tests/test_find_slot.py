import types
import unittest
from unittest import mock

from bss.macro import live


class FindSlot(unittest.TestCase):
    """Starting away from the hive: the reset empties the bag, and an empty bag's pad shows the banner."""

    def find(self, prompts, banner_at=None, orient=None, dark=0.02):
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
                at["turned"] = at.get("turned", 0) + n

            def zoom_out(self):
                pass

            def level(self):
                pass
        detect = mock.Mock(side_effect=lambda name: name == "hive_banner" and at["tile"] == banner_at)
        detect.value = lambda name: dark
        self.at = at
        ctx = types.SimpleNamespace(
            walker=Walker(), state={}, log=lambda *a, **k: None, runner=types.SimpleNamespace(hive_slot=1),
            controller=types.SimpleNamespace(tap=lambda key, s: pressed.append((key, at["tile"])), wait=lambda s: None),
            detect=detect)
        drv = types.SimpleNamespace(game_frame=lambda: None)
        with mock.patch.object(live, "orient_at_hive", side_effect=orient) as self.orient, mock.patch.object(live, "walk_home"), \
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

    def test_a_camera_that_cannot_be_told_ends_in_a_reset_not_an_error(self):
        lost = live.RouteFailed("orient_at_hive", 3, {}, "retry", "not clear")
        with mock.patch.object(live, "reset_to_hive") as reset:
            self.assertEqual(self.find({12: "Make Honey"}, orient=lost), (2, []))
        reset.assert_called_once()

    def test_the_way_the_row_was_walked_tells_the_camera(self):
        self.assertEqual(self.find({2: "Make Honey"}, dark=0.6), (1, []))
        self.assertEqual(self.at["turned"], 8)  # to the hives and back: nothing to look for
        self.orient.assert_not_called()

    def test_no_hive_at_all_is_said(self):
        self.assertEqual(self.find({}), ("couldn't find or claim a hive", []))

    def test_lost_from_your_own_pad_a_reset_and_no_free_hive(self):
        calls = []

        def find(ctx, ocr, drv, press, claim=True):
            calls.append(claim)
            if len(calls) == 1:
                raise live.HiveNotFound("none")
            return 4
        ctx = types.SimpleNamespace(log=lambda *a, **k: None)
        with mock.patch.object(live, "find_slot", find), \
                mock.patch.object(live, "reset_to_hive", lambda ctx: calls.append("reset")):
            self.assertEqual(live.find_slot_at_start(ctx, None, None, True), 4)
        self.assertEqual(calls, [False, "reset", True])


if __name__ == "__main__":
    unittest.main()
