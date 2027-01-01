import types
import unittest
import unittest.mock
from pathlib import Path

from bss.core.contracts import FakeClock, Frame, StopRequested
from bss.core.png import load_png
from bss.macro import rejoin as rj
from bss.macro.detect import Detect

PICTURES = Path(__file__).parent / "pictures"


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

    def minimized(self):
        return None

    def game_window(self):
        return (1, 0, 23, 1920, 1009)

    def game_frame(self):
        return frame()

    def focus(self, hwnd):
        pass

    def click(self, x, y):
        self.clicks.append((x, y))


class PromptBox(unittest.TestCase):
    def test_only_the_box_itself_is_read(self):
        """Measured at 1920x1009: x 780-1136, y 58-124. The "Shop" sign beside it (x 662-735) stays out."""
        seen = []

        class F(Frame):
            def crop(self, x, y, w, h):
                seen.append((x, y, w, h))
                return super().crop(x, y, w, h)
        for width in (1920, 1280, 300):
            f = F(width, 1009, Frame.solid(width, 1009, (0, 0, 0)).bgra)
            self.assertEqual(rj.prompt_box_text(lambda crop, masks: {"lines": [line("Talk to"), line("Brown Bear")] * 2}, f),
                             "Talk to | Brown Bear")
        x, y, w, h = seen[0]
        self.assertTrue(735 < x <= 780 and x + w >= 1136 and y <= 58 and y + h >= 124, seen[0])
        self.assertEqual(seen[1][0] + 192, 1280 // 2 - 2)  # as far from the middle in a smaller window
        self.assertTrue(seen[2][0] == 0 and seen[2][2] <= 300)

    def test_a_price_that_was_left_out_is_read_softer(self):
        """2026-12-30: "Spend 25,000,000 Honey to" without its number, 40 readings one after the other."""
        f, reads = Frame.solid(1920, 1009, self.KEY), []

        def ocr(crop, masks):
            reads.append(crop.width)
            return {"lines": [line("spend 25.OOO.OOO Honey to" if len(reads) > 1 else "spend Honey to"),
                              line("Play Extreme Memory Match")]}
        with unittest.mock.patch.object(rj, "prompt_signs", return_value=(False, True)):
            self.assertEqual(rj.prompt_box_text(ocr, f),
                             "spend Honey to | Play Extreme Memory Match | spend 25.OOO.OOO Honey to")
            self.assertEqual(reads, [384, 262])
            reads[:] = [0]
            self.assertIn("25", rj.prompt_box_text(ocr, f))  # read at once: no second look
            self.assertEqual(len(reads), 2)

    def test_softer(self):
        f = Frame.solid(5, 5, (0, 0, 0))
        b = bytearray(f.bgra)
        b[(2 * 5 + 2) * 4 + 2] = 160
        soft = rj.softer(Frame(5, 5, bytes(b)))
        self.assertEqual([soft.pixel(x, y)[0] for x, y in ((2, 2), (1, 2), (1, 1), (0, 2))], [40, 20, 10, 0])
        self.assertEqual(rj.only_red(Frame(5, 5, bytes(b))).pixel(2, 2), (160, 160, 160))

    RED, BLUE, KEY = (200, 80, 75), (95, 155, 255), (238, 238, 242)  # measured in the game

    def shown(self, colour, key=False, width=1920):
        f = Frame.solid(width, 1009, (60, 90, 40)).with_rect(width // 2 - 176, 62, 352, 58, colour)
        return f.with_rect(width // 2 - 178, 60, 70, 62, self.KEY) if key else f

    def test_the_colours_say_whether_e_does_something(self):
        for width in (1920, 1280):
            self.assertEqual(rj.prompt_signs(self.shown(self.RED, width=width)), (True, False))
            self.assertEqual(rj.prompt_signs(self.shown(self.BLUE, key=True, width=width)), (False, True))
            self.assertEqual(rj.prompt_signs(self.shown(self.BLUE, width=width)), (False, False))  # the hive's banner
        for behind in ((255, 255, 255), (194, 30, 20), (0, 0, 0)):  # no box: walls, sky
            red, key = rj.prompt_signs(Frame.solid(1920, 1009, behind))
            self.assertFalse(red and key)
        self.assertEqual(rj.prompt_signs(Frame.solid(100, 60, self.RED)), (False, False))

    def test_the_own_hives_r_key(self):
        """"View Hive", right of the own hive's prompt and of its banner; what is behind the box shows through the blue."""
        def own(f, blue=(42, 102, 198)):
            mid = f.width // 2
            return f.with_rect(mid + 185, 72, 40, 37, self.KEY).with_rect(mid + 225, 72, 170, 37, blue)
        for width in (1920, 1280):
            for blue in ((42, 102, 198), (95, 155, 255), (100, 165, 190)):  # over the dark, the white, a yellow hive
                self.assertTrue(rj.view_hive_key(own(self.shown(self.BLUE, key=True, width=width), blue)))
                self.assertTrue(rj.view_hive_key(own(self.shown(self.BLUE, width=width), blue)))
            self.assertFalse(rj.view_hive_key(self.shown(self.BLUE, key=True, width=width)))  # somebody else's hive
        for behind in ((255, 255, 255), (238, 238, 242), (42, 102, 198), (0, 0, 0)):
            self.assertFalse(rj.view_hive_key(Frame.solid(1920, 1009, behind)))
        self.assertFalse(rj.view_hive_key(Frame.solid(100, 60, self.KEY)))

    def test_make_honey_through_the_balloons_number(self):
        """2026-12-27: home at the pad, "71,337,785" from over the balloon showed through, and it read neither."""
        part = load_png(Path(__file__).parent / "pictures" / "make_honey_blessing.png")
        buf = bytearray(Frame.solid(1920, 1009, (60, 90, 40)).bgra)
        for row in range(part.height):
            at = ((55 + row) * 1920 + 770) * 4
            buf[at:at + part.width * 4] = part.bgra[row * part.width * 4:(row + 1) * part.width * 4]
        shown = Frame(1920, 1009, bytes(buf))
        self.assertTrue(rj.make_honey(shown) and rj.view_hive_key(shown))
        profile = types.SimpleNamespace(detectors=dict.fromkeys(("hive_prompt", "hive_banner", "hive_converting"),
                                                                types.SimpleNamespace(calibrated=True)))
        detect = Detect(profile, lambda: shown, FakeClock())  # nothing has to be read for it
        self.assertEqual([detect(n) for n in profile.detectors], [True, False, False])
        for other in (self.shown(self.BLUE, key=True), Frame.solid(1920, 1009, (255, 255, 255)), Frame.solid(100, 60, self.KEY)):
            self.assertFalse(rj.make_honey(other))

    def test_until_the_r_key_was_seen_once_any_prompt_may_be_the_own_hives(self):
        other = self.shown(self.BLUE, key=True)
        own = other.with_rect(960 + 185, 72, 40, 37, self.KEY).with_rect(960 + 225, 72, 170, 37, self.BLUE)
        shown = [other]
        detect = Detect(None, lambda: shown[0], FakeClock())
        self.assertIs(detect.own_hive_up(), True)
        shown[0] = own
        self.assertEqual(detect.own_hive_up(), "sure")
        shown[0] = other
        self.assertFalse(detect.own_hive_up())
        shown[0] = None
        self.assertFalse(detect.own_hive_up())

    def test_the_time_is_read_apart_when_it_was_passed_over(self):
        def ocr(crop, masks):
            if crop.width == 384:
                return {"lines": [line("Use the Blueberry Dispenser")]}
            return {"lines": [line("(3:59:56) y Dispenser")] if crop.width == 2 * 306 else []}
        text = rj.prompt_box_text(ocr, self.shown(self.RED))
        self.assertEqual((text, text.red, text.key), ("Use the Blueberry Dispenser | (3:59:56)", True, False))
        text = rj.prompt_box_text(ocr, self.shown(self.BLUE, key=True))  # nothing to wait for, no second look
        self.assertEqual((text, text.red, text.key), ("Use the Blueberry Dispenser", False, True))
        text = rj.prompt_box_text(lambda crop, masks: {"lines": [line("A challenge")]}, self.shown(self.RED))
        self.assertEqual(text, "A challenge")

    def test_an_error_is_no_prompt(self):
        def broken(crop, masks):
            raise OSError
        self.assertEqual(rj.prompt_box_text(broken, frame()), "")


class ServerLinks(unittest.TestCase):
    CODE = "0123456789abcdef0123456789abcdef"

    def test_both_kinds(self):
        joins, shares = f"{rj.JOIN_LINK}&linkCode={self.CODE}", f"roblox://navigation/share_links?code={self.CODE}&type=Server"
        for text, link in (
                (f"https://www.roblox.com/games/1537690962/Bee-Swarm-Simulator?privateServerLinkCode={self.CODE}", joins),
                (f" roblox.com/de/games/1537690962?a=b&privateServerLinkCode={self.CODE}\n", joins),
                (f"https://www.roblox.com/share?code={self.CODE}&type=Server", shares),
                (f"https://www.roblox.com/share-links?type=Server&code={self.CODE}", shares)):
            self.assertEqual(rj.server_link(text), link)

    def test_others(self):
        for text, why in (("", "isn't a private"), ("hello", "isn't a private"), (rj.JOIN_LINK, "isn't a private"),
                          ("https://www.roblox.com/games/1537690962/Bee-Swarm-Simulator", "isn't a private"),
                          (f"https://www.roblox.com/games/920587237/X?privateServerLinkCode={self.CODE}", "another game"),
                          (f"https://www.roblox.com/share?code={self.CODE}&type=ExperienceInvite", "doesn't lead"),
                          ('https://www.roblox.com/share?code=a"&calc&type=Server', "isn't a private")):
            with self.assertRaisesRegex(ValueError, why):
                rj.server_link(text)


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

    def test_minimising_the_game_stops_and_does_not_start_it_again(self):
        """2026-12-22: a minimised game was taken for a closed one."""
        drv, launched = Driver(), []
        drv.minimized, drv.game_window = lambda: 1, lambda: None
        with self.assertRaises(StopRequested):
            rj.rejoin(drv, FakeOcr(lambda box: []), log=lambda m: None, sleep=lambda s: None,
                      launch=launched.append, now=lambda: 0.0)
        self.assertEqual(launched, [])

    def test_starts_the_game_when_roblox_is_closed(self):
        drv, state, launched = Driver(), {"t": 0.0}, []
        drv.game_window = lambda: None if not launched else (1, 0, 23, 1920, 1009)
        ocr = FakeOcr(lambda box: [line("Honey 1"), line("Pollen 0/1")] if box == "HUD" else [])
        ok = rj.rejoin(drv, ocr, log=lambda m: None, sleep=lambda s: state.update(t=state["t"] + s),
                       launch=launched.append, now=lambda: state["t"])
        self.assertTrue(ok)
        self.assertEqual(launched, [rj.JOIN_LINK])

    def test_a_window_that_shows_no_game(self):
        """Roblox's own page, say. The first time it may still be loading; after that the link is opened, once."""
        for again, links in ((False, []), (True, [rj.JOIN_LINK])):
            state, launched = {"t": 0.0}, []
            ok = rj.rejoin(Driver(), FakeOcr(lambda box: []), log=lambda m: None, launch=launched.append, again=again,
                           sleep=lambda s: state.update(t=state["t"] + s), now=lambda: state["t"])
            self.assertEqual((ok, launched), (False, links))

    def test_roblox_shows_its_own_pages(self):
        """Its log tells, so there is nothing to wait for."""
        state, launched = {"t": 0.0}, []
        ocr = FakeOcr(lambda box: [line("Honey 1"), line("Pollen 0/1")] if box == "HUD" and launched else [])
        self.assertTrue(rj.rejoin(Driver(), ocr, log=lambda m: None, launch=launched.append, own_pages=lambda: True,
                                  sleep=lambda s: state.update(t=state["t"] + s), now=lambda: state["t"]))
        self.assertEqual(launched, [rj.JOIN_LINK])
        self.assertLess(state["t"], 30)

    def test_a_private_server_instead_of_reconnect(self):
        drv, state, launched, said = Driver(), {"t": 0.0}, [], []
        ocr = FakeOcr(lambda box: [line("Honey 1"), line("Pollen 0/1")] if box == "HUD" and launched
                      else DIALOG_LINES if box == "DIALOG" and not launched else [])
        self.assertTrue(rj.rejoin(drv, ocr, log=said.append, launch=launched.append, server="roblox://secret",
                                  sleep=lambda s: state.update(t=state["t"] + s), now=lambda: state["t"]))
        self.assertEqual((launched, drv.clicks), (["roblox://secret"], []))
        self.assertNotIn("secret", " ".join(said))

    def test_an_error_does_not_tell_the_link(self):
        drv, state = Driver(), {"t": 0.0}
        drv.game_window = lambda: None

        def launch(link):
            raise OSError(2, "not found", link)
        with self.assertRaises(RuntimeError) as e:
            rj.rejoin(drv, FakeOcr(lambda box: []), log=lambda m: None, launch=launch, server="roblox://secret",
                      sleep=lambda s: state.update(t=state["t"] + s), now=lambda: state["t"])
        self.assertNotIn("secret", str(e.exception))
        self.assertTrue(e.exception.__suppress_context__)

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

    def test_a_doubtful_distance_keeps_the_known_number(self):
        """2026-12-30: hive 2 came up at 17 tiles, was taken for the third, and every walk after that was too long."""
        for tiles, known, slot in ((17, 2, 2), (17, None, 3), (12, 2, 2), (22, 2, 3), (31, 2, 4)):
            self.assertEqual(self.sweep(tiles, "Make Honey", press=False, mine_only=True, known=known)[0], slot, (tiles, known))

    def test_mine_only_passes_free_hives(self):
        # looking for your own hive (walking home with the wrong slot): a free hive isn't yours
        slot, taps, _ = self.sweep(12, "Claim Hive", press=False, mine_only=True)
        self.assertEqual((slot, taps), (None, []))

    def test_your_own_hive_missed_is_looked_for_once_more_further_out(self):
        """2026-12-27: over its own pad too near the wall, no prompt, and a reset."""
        walker = Walker()
        outs = lambda: [t for k, t in walker.moves if k == ("s",)]
        steps = lambda: next(i for i, m in enumerate(reversed(walker.moves)) if m[0] == ("s",))
        slot = rj.claim_hive(walker, FakeOcr(lambda box: []), frame, None, press=False, log=lambda m: None,
                             mine_only=True, is_mine=lambda: outs()[-1] > 5 and steps() == 12)
        self.assertEqual(slot, 2)
        self.assertEqual(outs(), [3.6, 3.6, 3.6, 5.2])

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
        self.assertEqual(walker.moves[:5], [(("w",), 12), (("s",), 3.6), (("d",), 9.6 * 6 + 12), (("w",), 8),
                                            (("s",), 3.6)])  # squared up again after the ramp

    def test_own_hive_is_not_pressed(self):
        slot, taps, _ = self.sweep(31, "Make Honey")
        self.assertEqual((slot, taps), (4, []))

    def test_goes_on_to_the_middle_of_the_pad(self):
        for text in ("Make Honey", "Claim Hive"):
            for seen_at, middle, more in ((2, 4, (("a",), 2)), (3, 4, None), (5, 4, None), (6, 4, (("d",), 2)),
                                          (21, 23.2, (("a",), 2.2)), (50, 52, (("a",), 2))):
                slot, _taps, walker = self.sweep(seen_at, text)
                away = sum(t if k == ("a",) else -t for k, t in walker.moves[5:])
                self.assertAlmostEqual(away, middle, 5, (text, seen_at))
                if more:
                    self.assertEqual(walker.moves[-1], more)

    def test_a_walk_to_the_ramp_that_did_not_happen_is_done_again(self):
        """2026-12-23: just after a respawn the character stood still on its pad, so its hive was "0 tiles" away."""
        walker, looks = Walker(), []
        runs = lambda: sum(1 for k, t in walker.moves if k == ("d",) and t > 60)
        steps = lambda: sum(1 for k, t in walker.moves if k == ("a",) and t == 1)
        ocr = FakeOcr(lambda box: [line("Make Honey")] if box == "PROMPT" and (runs() < 2 or steps() >= 2) else [])
        slot = rj.claim_hive(walker, ocr, frame, lambda k, s: None, press=False, log=looks.append)
        self.assertEqual((slot, runs(), steps()), (1, 2, 2))
        self.assertIn("walking there again", looks[0])

    def test_steps_back_when_the_middle_was_not_there(self):
        walker = Walker()
        ocr = FakeOcr(lambda box: [line("Make Honey")] if box == "PROMPT" and walker.moves[-1] == (("a",), 1) and
                      sum(1 for k, t in walker.moves if k == ("a",)) == 2 else [])
        self.assertEqual(rj.claim_hive(walker, ocr, frame, lambda k, s: None, press=False, log=lambda m: None), 1)
        self.assertEqual(walker.moves[-2:], [(("a",), 2.0), (("d",), 2.0)])

    def test_trade_prompts_are_passed(self):
        slot, taps, _ = self.sweep(12, "Send Trade Request to Sigmaper41")
        self.assertEqual((slot, taps), (None, []))

    def test_read_only(self):
        slot, taps, _ = self.sweep(12, "Claim Hive", press=False)
        self.assertEqual((slot, taps), (2, []))


def hives(name):
    """The parts of a recorded picture from the spawn point that hive_wall and free_slots look at (of the pads only
    what is red), in a whole one."""
    part = load_png(PICTURES / f"hives_{name}.png")
    w, h, row = part.width, 1009, part.width * 4
    data = bytearray(Frame.solid(w, h, (70, 160, 80)).bgra)
    for i, y in enumerate([int(h * at) for at in rj.POST_ROWS] + list(range(*rj.PAD_Y))):
        data[y * row:(y + 1) * row] = part.bgra[i * row:(i + 1) * row]
    return Frame(w, h, bytes(data))


class Hives(unittest.TestCase):
    """After joining, the camera may face any way (2026-12-23: the fields, and the character's own brown bag was taken
    for a sign of a free hive behind it: the run walked into Sunflower and ended there)."""

    def test_the_free_ones_by_day_and_by_night_and_whatever_colours_the_others_have(self):
        for name, free in (("day", [1, 4]), ("night", [1, 4]), ("colours", [6]), ("snow", [3]),
                           ("haze", [2, 3])):
            frame = hives(name)
            self.assertEqual(rj.free_slots(frame, rj.hive_wall(frame)), free, name)

    def test_the_slots_are_counted_from_the_one_straight_ahead(self):
        self.assertAlmostEqual(rj.hive_wall(hives("night"))[3], 960, delta=10)

    def test_the_other_way_there_is_no_wall(self):
        self.assertIsNone(rj.hive_wall(hives("behind")))

    def look(self, faces):
        """face_hives with the camera `faces` turns away from the hives; None: they never show. Something behind the
        camera pushes it closer in every turn, and then they don't show either."""
        there, away, at, close = hives("day"), hives("behind"), [faces or 0], [True]

        def rotate(n):
            at[0], close[0] = (at[0] + n) % 8, True
        walker = types.SimpleNamespace(level=lambda: None, rotate=rotate, zoom_out=lambda: close.__setitem__(0, False))
        free = rj.face_hives(walker, lambda: there if at[0] == 0 and not close[0] and faces is not None else away,
                             log=lambda m: None, wait=lambda s: None)
        return free, at[0]

    def test_it_turns_until_it_sees_them(self):
        for faces in range(8):
            self.assertEqual(self.look(faces), ([1, 4], 0), faces)

    def test_something_behind_the_camera_that_zooming_cannot_pass(self):
        """Beesmas 2026: seen from the respawn the camera stops short of it, and after half a turn at once too, but not
        when it comes round in single steps from where it was all the way out."""
        for start in (0, 4):
            at, out = [start], [False]

            def zoom_out():
                out[0] = out[0] or at[0] != 0

            def rotate(n):
                at[0] = (at[0] + n) % 8
                out[0] = out[0] and (at[0] != 0 or n == 1)
            walker = types.SimpleNamespace(level=lambda: None, rotate=rotate, zoom_out=zoom_out)
            near, far = hives("behind"), hives("snow")
            self.assertEqual(rj.face_hives(walker, lambda: far if out[0] and not at[0] else near, wait=lambda s: None),
                             [3], start)

    def test_nowhere_in_sight(self):
        self.assertEqual(self.look(None), (None, 0))

    def test_a_picture_missing_for_a_moment(self):
        pictures = [None, hives("day")]
        walker = types.SimpleNamespace(level=lambda: None, zoom_out=lambda: None, rotate=self.fail)
        self.assertEqual(rj.face_hives(walker, lambda: pictures.pop(0), wait=lambda s: None), [1, 4])


class NatroClaim(unittest.TestCase):
    """Natro's paths from the spawn point to a free slot; claimed only on the prompt."""

    def claim(self, free, prompts=("Claim Hive",), prefer=None):
        prompts = list(prompts)
        self.walks, self.taps = [], []
        walker = types.SimpleNamespace(walk=lambda t, *k: self.walks.append((t, *k)))
        return rj.natro_claim(walker, lambda crop: {"lines": [{"text": prompts.pop(0) if prompts else ""}]}, frame,
                              lambda *a: self.taps.append(a[0]), free, prefer=prefer, log=lambda m: None,
                              wait=lambda s: None)

    def test_goes_to_the_first_free_slot(self):
        self.assertEqual(self.claim([3, 5]), 3)
        self.assertEqual(self.walks, [(20, "w"), (4, "s")])
        self.assertEqual(self.taps, ["e"])

    def test_prefers_the_old_slot(self):
        self.assertEqual(self.claim([3, 5], prefer=5), 5)

    def test_a_few_tiles_beside_the_pad(self):
        self.assertEqual(self.claim([3], ["", "", "Claim Hive"]), 3)
        self.assertEqual(self.walks[2:], [(3, "a"), (6, "d")])

    def test_presses_nothing_on_another_prompt(self):
        self.assertIsNone(self.claim([6], ["Send Trade Request to someone"] * 3))
        self.assertEqual(self.taps, [])
        self.assertEqual(self.walks[3:], [(3, "a"), (6, "d"), (3, "a")])  # back where the way ended

    def test_no_free_slot(self):
        self.assertIsNone(self.claim([]))
        self.assertEqual(self.walks, [])


if __name__ == "__main__":
    unittest.main()
