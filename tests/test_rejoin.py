import unittest

from bss.core.contracts import Frame
from bss.macro import rejoin as rj


def frame(w=1920, h=1009):
    return Frame.solid(w, h, (0, 0, 0))


class FakeOcr:
    """Answers by which screen box is read (DIALOG, PROMPT or HUD), from scripted states."""

    def __init__(self, script):
        self.script = script  # callable(box name) -> list of lines

    def __call__(self, crop):
        for name in ("DIALOG", "PROMPT", "HUD"):
            x, y, w, h = getattr(rj, name)
            if (crop.width, crop.height) == (int(1920 * w), int(1009 * h)):
                lines = self.script(name)
                return {"width": crop.width, "height": crop.height, "lines": lines}
        return {"lines": []}


def line(text, words=None):
    return {"text": text, "words": words or []}


DIALOG_LINES = [line("Disconnected"), line("You were disconnected for being idle 20 minutes"),
                line("Leave Reconnect", [{"t": "Leave", "x": 100, "y": 200, "w": 40, "h": 14},
                                         {"t": "Reconnect", "x": 360, "y": 205, "w": 80, "h": 14}])]


class Driver:
    def __init__(self):
        self.clicks = []

    def game_window(self):
        return (1, 0, 23, 1920, 1009)

    def game_frame(self):
        return frame()

    def focus(self, hwnd):
        pass

    def click(self, x, y):
        self.clicks.append((x, y))


class Rejoin(unittest.TestCase):
    def test_reads_the_dialog_and_finds_the_button(self):
        ocr = FakeOcr(lambda box: DIALOG_LINES if box == "DIALOG" else [])
        self.assertTrue(rj.disconnected(ocr, frame()))
        x, y = rj.reconnect_button(ocr, frame())
        self.assertEqual((x, y), (int(1920 * 0.35) + 400, int(1009 * 0.33) + 212))

    def test_clicks_reconnect_then_waits_for_the_game(self):
        drv, state = Driver(), {"t": 0.0}
        ocr = FakeOcr(lambda box: (DIALOG_LINES if box == "DIALOG" else []) if not drv.clicks
                      else ([line("Honey 4,285,996"), line("Pollen 0/107")] if box == "HUD" else []))

        def sleep(s):
            state["t"] += s
        launched = []
        ok = rj.rejoin(drv, ocr, log=lambda m: None, sleep=sleep, launch=launched.append,
                       now=lambda: state["t"])
        self.assertTrue(ok)
        self.assertEqual(len(drv.clicks), 1)
        self.assertEqual(drv.clicks[0][1], 23 + int(1009 * 0.33) + 212)  # window top added
        self.assertEqual(launched, [])

    def test_starts_the_game_when_roblox_is_closed(self):
        drv, state, launched = Driver(), {"t": 0.0}, []
        drv.game_window = lambda: None if not launched else (1, 0, 23, 1920, 1009)
        ocr = FakeOcr(lambda box: [line("Honey 1"), line("Pollen 0/1")] if box == "HUD" else [])
        ok = rj.rejoin(drv, ocr, log=lambda m: None, sleep=lambda s: state.update(t=state["t"] + s),
                       launch=launched.append, now=lambda: state["t"])
        self.assertTrue(ok)
        self.assertEqual(launched, [rj.JOIN_LINK])

    def test_gives_up(self):
        drv, state = Driver(), {"t": 0.0}
        ocr = FakeOcr(lambda box: [])
        ok = rj.rejoin(drv, ocr, log=lambda m: None, timeout_s=30,
                       sleep=lambda s: state.update(t=state["t"] + s), launch=lambda link: None,
                       now=lambda: state["t"])
        self.assertFalse(ok)


class Walker:
    def __init__(self):
        self.moves = []

    def walk(self, tiles, *keys):
        self.moves.append((keys, tiles))


class Claim(unittest.TestCase):
    def sweep(self, prompt_at, text, press=True, **kw):
        walker, taps = Walker(), []
        steps = lambda: sum(1 for k, t in walker.moves if k == ("a",) and t == 1)
        ocr = FakeOcr(lambda box: [line(text)] if box == "PROMPT" and steps() >= prompt_at else [])
        slot = rj.claim_hive(walker, ocr, frame, lambda k, s: taps.append(k), press=press, log=lambda m: None, **kw)
        return slot, taps, walker

    def test_mine_only_passes_free_hives(self):
        # looking for your own hive (walking home with the wrong slot): a free hive isn't yours
        slot, taps, _ = self.sweep(12, "Claim Hive", press=False, mine_only=True)
        self.assertEqual((slot, taps), (None, []))

    def test_banner_marks_your_own_pad(self):
        walker, taps = Walker(), []
        steps = lambda: sum(1 for k, t in walker.moves if k == ("a",) and t == 1)
        slot = rj.claim_hive(walker, FakeOcr(lambda box: []), frame, lambda k, s: taps.append(k), press=False,
                             log=lambda m: None, mine_only=True, is_mine=lambda: steps() >= 21)
        self.assertEqual((slot, taps), (3, []))  # 2026-12-21: slot 3 at 21 tiles

    def test_claims_first_free_hive_and_works_out_the_slot(self):
        slot, taps, walker = self.sweep(50, "Claim Hive")  # measured: slot 6 shows at 50 tiles
        self.assertEqual(slot, 6)
        self.assertEqual(taps, ["e"])
        self.assertEqual(walker.moves[:5], [(("w",), 12), (("s",), 3), (("d",), 9.6 * 6 + 12), (("w",), 8),
                                            (("s",), 3)])  # squared up again after the ramp

    def test_own_hive_is_not_pressed(self):
        slot, taps, _ = self.sweep(31, "Make Honey")
        self.assertEqual((slot, taps), (4, []))

    def test_trade_prompts_are_passed(self):
        slot, taps, _ = self.sweep(12, "Send Trade Request to Sigmaper41")
        self.assertEqual((slot, taps), (None, []))

    def test_read_only(self):
        slot, taps, _ = self.sweep(12, "Claim Hive", press=False)
        self.assertEqual((slot, taps), (2, []))


if __name__ == "__main__":
    unittest.main()
