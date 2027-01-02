"""Finding the sprinkler on screen, telling it from other players', and walking back by it."""

import math
import threading
import types
import unittest
from pathlib import Path

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend
from bss.core.png import load_png
from bss.macro.ahk import AhkPattern
from bss.macro.camera import BACK, OVERHEAD, view
from bss.macro.movement import Walker
from bss.macro.settings import FieldSetup
from bss.macro.sprinkler import (BODY, BODY_UP, DEPTH, DROP, HORIZON, SCALE, SprinklerSight, Track, behind_menu,
                                  find_blobs, find_lamps, find_overhead, pick, position)
from bss.macro.tasks import GatherTask, TaskFailed

W, H = 1920, 1009


def screen(*places, colour=(0, 216, 255), hide=(), back=BACK):
    """A frame with a Saturator body for each (x, y) place of the character seen from it. back: how far the camera is.
    The body is a box 1.62 tiles wide, 0.3 deep and 1.2 tall: as wide as the real ones, wherever they stand."""
    buf = bytearray(b"\x30\x60\x20\xff" * (W * H))
    bgr = bytes((colour[2], colour[1], colour[0], 255))
    for px, py in places:
        corners = []
        for up in (BODY_UP - 0.6, BODY_UP + 0.6):
            horizon, drop, scale, here = view(up, back=back)
            for x, y in ((-0.81, -0.15), (-0.81, 0.15), (0.81, -0.15), (0.81, 0.15)):
                away = here + y - py
                corners.append((W / 2 + (x - px) * scale * H / away, (horizon + drop / away) * H))
        (left, right), (top, bottom) = [(int(min(c)), int(max(c))) for c in zip(*corners)]
        a, b = max(0, left), min(W, right)
        for y in range(top, bottom):
            if a < b and 0 <= y < H:
                buf[(y * W + a) * 4:(y * W + b) * 4] = bgr * (b - a)
    return Frame(W, H, bytes(buf))


class Finding(unittest.TestCase):
    def test_position_comes_back(self):
        for place in ((0, 0), (-3.5, 2.2), (6, -4), (-5, 5)):
            f = screen(place)
            blobs = find_blobs(f)
            self.assertEqual(len(blobs), 1)
            got = position(blobs[0], W, H)
            self.assertAlmostEqual(got[0], place[0], delta=0.3)
            self.assertAlmostEqual(got[1], place[1], delta=0.3)

    def test_tinted_blue_is_not_the_sprinkler(self):
        self.assertEqual(find_blobs(screen((0, 0), colour=(60, 170, 230))), [])

    def test_wrong_size_for_its_distance(self):
        blob = types.SimpleNamespace(points=500, x=960, y=500, width=400, height=60)
        self.assertIsNone(position(blob, W, H))

    def test_nothing_above_the_horizon(self):
        blob = types.SimpleNamespace(points=50, x=960, y=150, width=80, height=60)
        self.assertIsNone(position(blob, W, H))


class CameraCloser(unittest.TestCase):
    """A wall behind the camera pushes it closer to the character."""

    def test_the_place_is_right_all_the_same(self):
        for back in (13.0, 11.0, 9.0, 7.0, 5.0):
            for place in ((0, 0), (-4.0, 2.5), (3.5, -2.0), (1.5, 4.0)):
                place = tuple(v * back / BACK for v in place)  # nearer the camera less fits into the picture
                found = [position(b, W, H) for b in find_blobs(screen(place, back=back))]
                self.assertEqual(len(found), 1, (back, place))
                self.assertLess(math.dist(found[0], place), 0.3, (back, place))

    def test_beside_the_middle_it_looks_wider_anyway(self):
        """Its side shows there. That was taken for a camera pushed closer: in a picture of 2026-12-23, the camera all
        the way out, a character at (-8.3, 6.7) read (-6.7, 5.4)."""
        for place in ((-8.3, 6.7), (10.0, 6.0), (11.0, 0.0), (-9.0, -4.0)):
            blob, = find_blobs(screen(place))
            self.assertLess(math.dist(position(blob, W, H), place), 0.3, place)

    def test_all_the_way_out_a_pixel_more_or_less_changes_nothing(self):
        for width in (86, 90, 94):
            blob = types.SimpleNamespace(points=300, x=700, y=503, width=width, height=68)
            self.assertEqual(position(blob, W, H), position(types.SimpleNamespace(**{**vars(blob), "width": 80}), W, H))

    def test_two_side_by_side_are_not_one_close_up(self):
        blob = types.SimpleNamespace(points=600, x=960, y=500, width=180, height=68)
        self.assertIsNone(position(blob, W, H))

    def test_only_its_top_above_the_hotbar_tells_no_place(self):
        """Ant Field, 2026-12-23: far to the right and right in front of the camera."""
        blob = types.SimpleNamespace(points=1494, x=1692, y=804, width=344, height=112)
        self.assertIsNone(position(blob, W, H))

    def test_something_big_in_that_colour_is_no_sprinkler(self):
        buf = bytearray(b"\x30\x60\x20\xff" * (W * H))
        for y in range(300, 800):
            buf[(y * W + 500) * 4:(y * W + 1160) * 4] = b"\xff\xd8\x00\xff" * 660
        sight = SprinklerSight(lambda: Frame(W, H, bytes(buf)), lambda s: None)
        self.assertIsNone(sight.once((0, 0), 25))


class Tinted(unittest.TestCase):
    def test_known_by_its_lamp_behind_a_bubble(self):
        """Body and lamp both shifted by the same see-through blue: the plain colour is gone."""
        for place in ((0, 0), (0, -6)):
            away = DEPTH - place[1]
            x, y, body = W // 2, (HORIZON + DROP / away) * H, BODY * H / away
            lamp_y = int(y + body * (0.157 + 0.82 * (y / H - 0.466)))
            f = screen(place, colour=(24, 150, 255)).with_rect(x - 5, lamp_y - 5, 11, 11, (27, 206, 100))
            blobs = find_blobs(f)
            self.assertEqual(len(blobs), 1)
            self.assertLess(math.dist(position(blobs[0], W, H), place), 0.3, place)


class Picking(unittest.TestCase):
    def test_closest_to_the_expected_place(self):
        self.assertEqual(pick([(6, 6), (-3, 2)], (-3.5, 2.2)), (-3, 2))

    def test_far_off_is_somebody_elses(self):
        self.assertIsNone(pick([(8, -5)], (-3.5, 2.2)))

    def test_two_that_fit_about_as_well(self):
        self.assertIsNone(pick([(-5.5, 2.2), (-1, 2.2)], (-3.5, 2.2)))

    def test_two_halves_of_one(self):
        self.assertIsNotNone(pick([(2.1, 0.3), (3.1, -0.8)], (3, 0)))


class Sight(unittest.TestCase):
    def test_waits_for_a_clear_moment(self):
        frames = iter([screen(), None, screen((1, 1))] + [screen()] * 9)
        waits = []
        place = SprinklerSight(lambda: next(frames), waits.append, looks=5).look((0, 0))
        self.assertAlmostEqual(place[0], 1, delta=0.3)
        self.assertEqual(len(waits), 4)

    def test_none_when_never_seen(self):
        self.assertIsNone(SprinklerSight(lambda: screen(), lambda s: None, looks=3).look((0, 0)))


class Realign(unittest.TestCase):
    """The character really walks: its place follows the keys, seen through a fake sight."""

    def realign(self, start, seen=True, on_pad=False, route=None, **kw):
        clock = FakeClock()
        c = Controller(RecordingBackend(clock), clock, threading.Event())
        walker = Walker(c, lambda: 27.0)
        at = list(start)
        real = walker.walk

        def walk(tiles, *keys):
            for k in keys:
                at[0 if k in "ad" else 1] += tiles * (1 if k in "dw" else -1)
            return real(tiles, *keys)
        walker.walk = walk
        events, ran = [], []
        ctx = types.SimpleNamespace(controller=c, walker=walker, state={}, detect=lambda n: on_pad,
                                    log=lambda e, **i: events.append((e, i)),
                                    runner=types.SimpleNamespace(run=ran.append),
                                    sprinkler=types.SimpleNamespace(look=lambda goal, max_drift=8: tuple(at) if seen else None))
        task = GatherTask("Rose", "gtf_rose", realign_route=route, **kw)
        try:
            task.realign(ctx)
        finally:
            self.events, self.ran, self.state = events, ran, ctx.state
        return task, at

    def test_walks_back_to_the_start(self):
        for kw in ({}, {"invert_lr": True}, {"invert_fb": True, "invert_lr": True}):
            task, at = self.realign((2.0, -3.0), **kw)
            sx, sy = (-1 if kw.get("invert_lr") else 1), (-1 if kw.get("invert_fb") else 1)
            self.assertAlmostEqual(at[0], -task.middle[0] * sx, places=5)
            self.assertAlmostEqual(at[1], -task.middle[1] * sy, places=5)
            self.assertEqual(self.events[-1][1]["on"], "sprinkler")

    def test_close_enough_stays_put(self):
        _task, at = self.realign((-3.2, 2.0))
        self.assertEqual(at, [-3.2, 2.0])

    def test_unseen_uses_the_fences_if_there_is_a_route(self):
        self.realign((0, 0), seen=False, route="realign_sunflower")
        self.assertEqual(self.ran, ["realign_sunflower"])

    def test_unseen_without_a_route_carries_on(self):
        self.realign((0, 0), seen=False)
        self.assertEqual(self.events[-1][0], "warn")

    def test_back_at_the_hive_fails_the_task(self):
        with self.assertRaises(TaskFailed):
            self.realign((0, 0), seen=False, on_pad=True)
        self.assertEqual(self.ran, ["orient_at_hive"])
        self.assertEqual(self.state["where"], "hive")


class BehindTheMenu(unittest.TestCase):
    """The quest menu stays open over the left of the field while gathering for a quest."""

    @staticmethod
    def at(x):
        """The place whose sprinkler has its middle at this pixel across."""
        return (W / 2 - x) * DEPTH / (SCALE * H), 0.0

    @staticmethod
    def menu(frame, colour=(150, 195, 222)):
        return frame.with_rect(0, 168, 322, 724, colour)

    def sight(self, frame, menu_open=True):
        sight = SprinklerSight(lambda: frame, lambda s: None, looks=2)
        sight.menu_open = menu_open
        return sight

    def test_nothing_in_the_menu_is_a_sprinkler(self):
        place = self.at(150)
        f = screen(place)  # a picture in the menu in just the right colour and size
        self.assertIsNotNone(self.sight(f, False).once(place))
        self.assertIsNone(self.sight(f).once(place))
        self.assertIsNone(self.sight(f).look(place))

    def test_nor_its_green_a_lamp(self):
        x, y, body = 200, int((HORIZON + DROP / DEPTH) * H), BODY * H / DEPTH
        f = screen(self.at(x), colour=(24, 150, 255)).with_rect(x + 8, y + 18, 11, 11, (27, 206, 100))
        self.assertTrue(find_lamps(f))
        self.assertLess(body, 100)
        self.assertEqual(find_blobs(f, covered=behind_menu(f)), [])

    def test_beside_it_everything_is_as_before(self):
        for x in (420, 960, 1500):
            f = self.menu(screen(self.at(x)))
            self.assertAlmostEqual(self.sight(f).once(self.at(x))[0], self.at(x)[0], delta=0.3)

    def test_half_behind_it_is_not_seen_rather_than_in_the_wrong_place(self):
        for x in (300, 330, 350):
            f = self.menu(screen(self.at(x)))
            self.assertIsNone(self.sight(f).once(self.at(x)))
        cut = position(find_blobs(self.menu(screen(self.at(330))))[0], W, H)
        self.assertGreater(abs(cut[0] - self.at(330)[0]), 0.3)  # what it would have been taken for

    def test_the_picture_itself_is_left_alone(self):
        f = screen(self.at(150))
        before = f.bgra
        find_blobs(f, covered=behind_menu(f))
        self.assertEqual(f.bgra, before)

    def test_a_small_window(self):
        f = Frame.solid(300, 200, (0, 0, 0))
        self.assertEqual(find_blobs(f, covered=behind_menu(f)), [])


def above(*places, colour=(0, 216, 255), dial=(250, 240, 90), wide=1.65, deep=0.65, back=BACK, cut=0.0):
    """A frame from straight above with a Saturator for each place of the character seen from it: a bar with its dial
    on it. cut: how much of the bar, in tiles, the dial hides over its whole depth."""
    buf = bytearray(b"\x30\x60\x20\xff" * (W * H))
    horizon, drop, scale, here = view(BODY_UP, OVERHEAD, back)

    def box(x, y, wide, deep, rgb):
        top, bottom = (int((horizon + drop / (here + y + d)) * H) for d in (deep / 2, -deep / 2))
        for row in range(max(0, top), min(H, bottom)):
            far = drop / (row / H - horizon)
            a, b = (max(0, min(W, int(W / 2 + (x + d) * scale * H / far))) for d in (-wide / 2, wide / 2))
            buf[(row * W + a) * 4:(row * W + b) * 4] = bytes((rgb[2], rgb[1], rgb[0], 255)) * (b - a)

    for px, py in places:
        box(-px, -py, wide, deep, colour)
        box(-px, -py, cut or 0.5, deep if cut else 0.5, dial)
    return Frame(W, H, bytes(buf))


class FromAbove(unittest.TestCase):
    """The camera looks straight down."""

    # Parts of real pictures (Pine Tree Forest, 2026-12-23 and 24), where they were in them
    AT = {"above_across": (693, 487), "above_whole": (979, 375), "above_blue": (749, 309), "above_turned": (1579, 241),
          "above_planter": (1091, 343), "above_hazed": (824, 755)}

    def setUp(self):
        self.sight = SprinklerSight(None, None)
        self.sight.overhead = True

    def picture(self, name):
        part, (x, y) = load_png(Path(__file__).parent / "pictures" / f"{name}.png"), self.AT[name]
        buf = bytearray(b"\x30\x60\x20\xff" * (W * H))
        for row in range(part.height):
            at = ((y + row) * W + x) * 4
            buf[at:at + part.width * 4] = part.bgra[row * part.width * 4:(row + 1) * part.width * 4]
        return Frame(W, H, bytes(buf))

    def near(self, got, place, delta=0.2):
        self.assertEqual(len(got), 1, got)
        self.assertLess(math.dist(got[0], place), delta)

    def test_position_comes_back(self):
        for place in ((0, 0), (-3.5, 2.2), (6, -4), (-5, 4.5), (9, 1)):
            with self.subTest(place):
                self.near(self.sight.places(above(place)), place)

    def test_with_the_camera_level_nothing_changes(self):
        self.assertFalse(SprinklerSight(None, None).overhead)
        self.sight.overhead = False
        self.near(self.sight.places(screen((2, 1))), (2, 1), 0.3)

    def test_everyones(self):
        self.assertEqual(len(self.sight.places(above((3, 2), (-6, -1)))), 2)

    def test_the_dial_hides_its_middle(self):
        self.near(self.sight.places(above((3, 2), cut=0.6)), (3, 2))

    def test_half_of_it_hidden(self):
        """The middle of what shows: a third of a tile off at the most."""
        self.near(self.sight.places(above((3, 2), wide=1.1)), (3, 2), 0.35)
        self.assertEqual(self.sight.places(above((3, 2), wide=0.8)), [])

    def test_behind_something_blue(self):
        self.near(self.sight.places(above((3, 2), colour=(15, 140, 255))), (3, 2))

    def test_blue_without_the_dial_is_something_else(self):
        blue = (15, 140, 255)
        self.assertEqual(self.sight.places(above((3, 2), colour=blue, dial=blue)), [])

    def test_camera_pushed_closer(self):
        self.near(self.sight.places(above((3, 2), wide=1.75, back=0.5 * BACK)), (3, 2), 0.5)

    def test_real_ones(self):
        for name, place in (("above_across", (3.9, 1.2)), ("above_whole", (-2, -1.2)), ("above_blue", (3, -2.8))):
            with self.subTest(name):
                self.near(self.sight.places(self.picture(name)), place, 0.4)
        self.assertEqual(len(self.sight.places(self.picture("above_turned"))), 1)

    def test_in_a_snow_storm(self):
        """2026-12-27, Sunflower: not seen for half a minute, and then the camera went level for three."""
        self.near(self.sight.places(self.picture("above_hazed")), (1.3, 6.2), 0.4)

    def test_a_planter_is_none(self):
        self.assertEqual(find_overhead(self.picture("above_planter")), [])

    def test_beside_and_behind_the_menu(self):
        self.sight.menu_open = True
        self.near(self.sight.places(above((3, 2))), (3, 2))
        self.assertEqual(self.sight.places(above((13.5, 0))), [])


class Tracking(unittest.TestCase):
    """Steps are counted; a glimpse of the sprinkler corrects the count."""

    def track(self, *seen, **kw):
        seen = iter(seen)
        return Track(types.SimpleNamespace(once=lambda expected, drift: next(seen, None)), **kw)

    def test_counts_steps_and_turns(self):
        t = self.track()
        t.moved(["w"], 3)
        t.turned(2)
        t.moved(["w"], 4)  # forward now means right
        self.assertAlmostEqual(t.x, 4)
        self.assertAlmostEqual(t.y, 3)

    def test_a_glimpse_corrects_the_count(self):
        t = self.track((9.0, 1.0))
        t.moved(["d"], 10)
        self.assertTrue(t.glance(0))
        self.assertEqual(t.place, (9.0, 1.0))
        self.assertFalse(t.glance(0.5))  # too soon to look again

    def test_a_glimpse_with_the_camera_turned(self):
        t = self.track((0.0, 5.0))
        t.moved(["d"], 5)
        t.turned(2)  # looking right: the sprinkler, 5 to the left, is now 5 behind
        self.assertTrue(t.glance(0))
        self.assertAlmostEqual(t.x, 5)
        self.assertAlmostEqual(t.y, 0)

    def test_believes_further_off_the_longer_it_is_unseen(self):
        for far, unseen, believed in ((7, 1, True), (11, 1, False), (11, 30, True), (20, 30, False), (20, 80, True)):
            t = self.track((far, 0.0), (far, 0.0))
            t.last_seen = 0
            t.glance(unseen)
            self.assertEqual(t.glance(unseen + 1), believed, (far, unseen))
            # either way the other place is reckoned with: the count may be wrong, or it is another player's
            self.assertEqual(t.maybe(unseen + 2), (-far, 0.0) if believed else (far, 0.0))
            self.assertIsNone(t.maybe(unseen + 9999))

    def test_no_look_with_the_camera_tilted(self):
        t = self.track((13.0, 0.0))
        t.tilt = 4
        self.assertFalse(t.glance(0, force=True))
        t.tilt = 0
        self.assertTrue(t.lost(100) is False)  # nothing looked for yet

    def test_a_far_one_is_believed_the_second_time(self):
        t = self.track((6.0, 0.0), (8.0, 0.0))
        self.assertFalse(t.glance(0))
        t.moved(["d"], 2)
        self.assertTrue(t.glance(1))
        self.assertEqual(t.place, (8.0, 0.0))


class Rounds(unittest.TestCase):
    """Imported patterns: the sprinkler is placed and seen standing, rounds go round it, and every one begins
    where the first did."""

    LAP = "nm_Walk(8, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nnm_Walk(6, BackKey)"

    def start(self, looks=((0.0, 0.0),), once=(), text=LAP, here="Mushroom", refused=()):
        """looks: what each look after placing sees, as a miss (None) or how far the sprinkler stands from
        where it was meant to."""
        self.at, self.taps, self.zooms, self.events = [0.0, 0.0], [], [], []
        looks, once, refused = iter(looks), iter(once), list(refused)

        def walk(tiles, key):
            self.at[0 if key in "ad" else 1] += tiles * (1 if key in "dw" else -1)

        def look(goal, max_drift=8):
            off = next(looks, None)
            return off and (goal[0] - off[0], goal[1] - off[1])
        ctx = types.SimpleNamespace(
            state={}, log=lambda e, **i: self.events.append((e, i)), field_here=lambda: here,
            # what the game says after each press
            sprinkler_refused=lambda: refused[len(self.taps) - 1] if 0 < len(self.taps) <= len(refused) else None,
            detect=type("Detect", (), {"value": lambda self, n: 0.0, "__call__": lambda self, n: False})(),
            controller=types.SimpleNamespace(tap=lambda k, s: self.taps.append(k), wait=lambda s: None,
                                             clock=FakeClock()),
            walker=types.SimpleNamespace(walk=walk, rotate=lambda n: None, level=lambda: None,
                                         level_out=lambda: self.zooms.append("out"),
                                         zoom_out=lambda: self.zooms.append("out")),
            sprinkler=types.SimpleNamespace(look=look, once=lambda expected, drift: next(once, None)))
        t = GatherTask("Mushroom", "gtf_mushroom", setup=FieldSetup(pattern="x"), ahk=AhkPattern(text))
        t.natro_start(ctx)
        return t, ctx

    def test_rounds_go_round_the_sprinkler(self):
        self.start()
        self.assertEqual(self.taps, ["1"])
        self.assertAlmostEqual(self.at[0], -4)
        self.assertAlmostEqual(self.at[1], -3)

    def test_an_earlier_sprinkler_is_the_landmark(self):
        self.start(looks=[(3.0, 1.0)])  # standing 3 right and 1 ahead of here: go round that one
        self.assertAlmostEqual(self.at[0], -1)
        self.assertAlmostEqual(self.at[1], -2)

    def test_not_seen_it_is_pressed_once_more_and_never_again(self):
        self.start(looks=[], refused=[None, "close"])
        self.assertEqual(self.taps, ["1", "1"])  # a Supreme Saturator is one sprinkler
        self.assertIn(("sprinkler", {"key": "1", "second_press": "close"}), self.events)
        self.assertEqual(self.sure(), "not seen, but the game says it stands here")

    def test_the_second_press_is_at_the_same_place(self):
        t, ctx = self.start()
        at, tap = [], ctx.controller.tap
        ctx.controller.tap = lambda k, s: (at.append(tuple(self.at)), tap(k, s))
        ctx.sprinkler.look = lambda goal, max_drift=8: None if len(at) < 2 else goal
        t.place_and_see(ctx, ctx.sprinkler)
        self.assertEqual(len(at), 2)
        self.assertAlmostEqual(math.dist(*at), 0)
        self.assertEqual(self.sure(), "placed at the second press")

    def test_seen_from_another_place_needs_no_second_press(self):
        for misses in range(1, 6):
            self.start(looks=[None] * misses + [(0.0, 0.0)])
            self.assertEqual(self.taps, ["1"], misses)
            self.assertEqual(self.sure(), "seen")
            self.assertAlmostEqual(self.at[0], -4)  # and the rounds begin where they always do
            self.assertAlmostEqual(self.at[1], -3)

    def test_the_last_looks_are_with_the_camera_on_the_other_side(self):
        t, ctx = self.start()
        turned, looked = [], []
        ctx.walker.rotate = turned.append
        ctx.sprinkler.look = lambda goal, max_drift=8: looked.append((goal, sum(turned) % 8)) or \
            ((goal[0] + 1, goal[1]) if sum(turned) % 8 else None)
        here, place = t.look_round(ctx, ctx.sprinkler)
        self.assertEqual(looked[-1], ((4.0, -4.0), 4))
        self.assertEqual((here, place), ((-4.0, 4.0), (-5.0, 4.0)))  # as seen with the camera back where it was
        self.assertEqual(sum(turned) % 8, 0)

    def test_no_second_press_when_the_game_cannot_be_read(self):
        t, ctx = self.start()
        del self.taps[:]
        ctx.sprinkler_refused, ctx.sprinkler.look = None, lambda goal, max_drift=8: None
        t.place_and_see(ctx, ctx.sprinkler)
        self.assertEqual(self.taps, ["1"])
        self.assertEqual(self.sure(), "no: it wasn't seen")

    def sure(self):
        return next(i["sure"] for e, i in reversed(self.events) if "sure" in i)

    def test_one_already_standing_there_is_fine(self):
        self.start(refused=["close"])
        self.assertEqual(self.taps, ["1"])
        self.start(refused=["close"], looks=[])  # nor is it pressed again when that one can't be seen
        self.assertEqual(self.taps, ["1"])

    def test_walks_back_by_the_count_alone(self):
        t, ctx = self.start()
        before = list(self.at)
        t.track.moved(["d"], 8)
        t.hold_place(ctx)
        self.assertAlmostEqual(self.at[0], before[0] - 8)

    def test_zooms_out_again_when_the_sprinkler_is_lost(self):
        t, ctx = self.start()
        t.track.last_seen, t.round_began = 5.0, 4.0
        del self.zooms[:]
        t.hold_place(ctx)  # seen during the round
        self.assertEqual(self.zooms, [])
        t.round_began = 6.0
        t.hold_place(ctx)
        self.assertEqual(self.zooms, ["out"])

    def test_puts_right_what_it_sees_after_walking_back(self):
        t, ctx = self.start(once=[None, (-1.5, -3.0)])
        before = list(self.at)
        t.track.moved(["d"], 8)
        t.hold_place(ctx)
        self.assertAlmostEqual(self.at[0], before[0] - 8 - 2.5)

    def test_goes_by_the_last_round_seen_when_a_tree_is_in_the_way(self):
        # A round should end 6 ahead; a palm lets it get only 1 ahead, and the first round is seen there
        t, ctx = self.start(text="nm_Walk(8, FwdKey)\nnm_Walk(2, BackKey)", once=[(0.0, -2.2)])
        t.track.x, t.track.y = t.home[0], t.home[1] + 6
        t.track.last_seen, t.track.y = 0.0, t.home[1] + 1  # a glimpse late in the round put the count right
        t.hold_place(ctx)
        before = list(self.at)
        ctx.controller.clock.sleep(30)
        t.round_began = 20.0
        t.track.x, t.track.y = t.home[0], t.home[1] + 6  # the bare count of a round nobody saw
        t.hold_place(ctx)
        self.assertGreater(self.at[1], before[1] - 2.5)  # not 6 back, over the edge

    def test_a_small_step_error_is_no_tree(self):
        """Made up again every unseen round, it would walk further and further off."""
        t, ctx = self.start(once=[(-4.0, -1.0)])  # the round ended 2 short of where it began
        t.hold_place(ctx)
        self.assertIsNone(t.left_short(0))
        t.held_back = [(0.5, -6.0)]
        self.assertEqual(t.left_short(10), (0.5, -6.0))
        self.assertIsNone(t.left_short(100))  # one round alone isn't trusted for long
        t.held_back = [(0.5, -6.0), (-0.5, -8.0)]
        self.assertEqual(t.left_short(100), (0.0, -7.0))

    def test_leaves_from_the_setups_own_spot(self):
        t, ctx = self.start()  # the sprinkler stands at (0, 0), where the start put it
        t.leave_from = (1.5, 0.0)
        t.to_leaving_spot(ctx)
        self.assertAlmostEqual(self.at[0], 1.5)
        self.assertAlmostEqual(self.at[1], 0)

    def test_leaves_from_there_too_when_the_sprinkler_was_moved(self):
        t, ctx = self.start(refused=["field"])  # refused at (0, 0), placed 8 nearer
        self.assertEqual(self.taps, ["1", "1"])
        t.to_leaving_spot(ctx)
        self.assertAlmostEqual(self.at[1], 0)

    def test_an_accepted_sprinkler_counts_as_a_glimpse(self):
        t, _ctx = self.start(looks=[])
        self.assertTrue(t.arrived)
        self.assertIsNotNone(t.track.last_seen)

    def test_a_pattern_that_needs_its_wall_is_left_to_it(self):
        t, ctx = self.start(text="nm_Walk(40, RightKey)\nnm_Walk(4, LeftKey)")
        self.assertFalse(t.centred)
        before = list(self.at)
        ctx.controller.clock.sleep(60)
        t.track.moved(["d"], 36)
        t.hold_place(ctx)  # not seen: the wall is trusted
        self.assertEqual(self.at, before)
        self.assertAlmostEqual(t.track.x, 0)


class PlaceOnce(unittest.TestCase):
    """The game says so when a sprinkler can't stand where you are; only then move over and press again."""

    def place(self, answers, sure=False):
        """answers: what the game says after each press (None: placed). sure: the picture showed the field."""
        at, taps, said = [0.0, 0.0], [], []

        def tap(key, s):
            taps.append(tuple(at))
            said[:] = [answers[len(taps) - 1]]
        ctx = types.SimpleNamespace(
            state={}, log=None, sprinkler_refused=lambda: said[0] if said else None, detect=lambda name: False,
            controller=types.SimpleNamespace(tap=tap, wait=lambda s: said.clear() if s == 1.0 else None),
            walker=types.SimpleNamespace(walk=lambda t, k: at.__setitem__(
                0 if k in "ad" else 1, at[0 if k in "ad" else 1] + t * (1 if k in "dw" else -1))))
        task = GatherTask("Cactus", "gtf_cactus")
        task.placed = sure
        task.place_once(ctx)
        return taps

    def test_once(self):
        self.assertEqual(self.place([None]), [(0, 0)])

    def test_moves_off_the_grass(self):
        self.assertEqual(self.place(["field", "field", None]), [(0, 0), (0, -8), (0, 8)])

    def test_nowhere_near_a_field(self):
        with self.assertRaises(TaskFailed):
            self.place(["field"] * 5)
        with self.assertRaises(TaskFailed):
            self.place(["field"] * 13, sure=True)

    def test_further_out_when_not_close_by(self):
        taps = self.place(["field"] * 6 + [None], sure=True)
        self.assertEqual(len(taps), 7)
        for x, y in taps[5:]:  # in a circle, slantwise too
            self.assertAlmostEqual(math.hypot(x, y), 11, delta=0.3)


class NotInAField(unittest.TestCase):
    def check(self, bag=0.0, seen=None, here=None):
        bags = iter(bag) if isinstance(bag, list) else None
        ctx = types.SimpleNamespace(sprinkler=types.SimpleNamespace(look=lambda goal, max_drift=8: seen),
                                    field_here=lambda: here, state={"field_here": "x"}, log=None,
                                    controller=types.SimpleNamespace(wait=lambda s: None),
                                    detect=types.SimpleNamespace(
                                        value=lambda n: next(bags) if bags else bag))
        task = GatherTask("Sunflower", "gtf_sunflower")
        task.arrived = False
        task.check_gathering(ctx)

    def test_nothing_shows_a_field(self):
        with self.assertRaises(TaskFailed):
            self.check()

    def test_any_sign_of_the_field_is_enough(self):
        for kw in ({"bag": 0.4}, {"bag": None}, {"bag": [0.0, 0.0, 0.3]}, {"seen": (0, 0)}, {"here": "Sunflower"}):
            self.check(**kw)


if __name__ == "__main__":
    unittest.main()
