"""Telling from the honeycombs which way the camera looks: the eight views from two places at the edge of a hive pad
(December 2026; kept of them is only what has the combs' colour), hives drawn with the camera's own numbers, and what the
macro does with the answer."""

import functools
import math
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend
from bss.core.png import load_png
from bss.macro import facing, tasks
from bss.macro.camera import BACK, LENS, TILT, UP
from bss.macro.facing import HiveSight
from bss.macro.movement import Walker
from bss.macro.routes import RouteFailed

PICTURES = Path(__file__).parent / "pictures"
COMB, OTHER = (8, 184, 248), (60, 90, 60)  # blue, green, red
CLOSE = 0.5  # tiles before the camera from where on things are drawn


def picture(width, height, mask):
    """A frame that is comb-coloured where the mask isn't 0."""
    data = bytearray(b"\xff" * (4 * width * height))
    for plane, (comb, other) in enumerate(zip(COMB, OTHER)):
        data[plane::4] = bytes(mask).translate(bytes([other]) + bytes([comb]) * 255)
    return Frame(width, height, bytes(data))


@functools.lru_cache(None)
def pad(place):
    """The views 0 to 7 presses to the right of the routes' way. place: tiles from the ramp and from the hives' wall."""
    packed = load_png(PICTURES / f"pad_{place}.png")  # a bit of the red for each of them
    bits = packed.bgra[2::4]
    return [picture(packed.width, packed.height, bits.translate(bytes(v >> way & 1 for v in range(256))))
            for way in range(8)]


def draw(shapes, way, width=1280, height=672):
    """A picture of flat shapes, each four corners (right, ahead, up) in tiles from the character, seen `way` presses to
    the right of the routes' way. What reaches beside or behind the camera is cut off there."""
    turned, down = math.radians(45 * way), math.radians(TILT)
    sin, cos, mask = math.sin(down), math.cos(down), bytearray(width * height)
    for shape in shapes:
        seen, corners = [], []
        for x, y, z in shape:
            along = x * math.sin(turned) + y * math.cos(turned) + BACK * cos
            above = z - UP - BACK * sin
            seen.append((x * math.cos(turned) - y * math.sin(turned), along * sin + above * cos,
                         along * cos - above * sin))
        for a, b in zip(seen, seen[1:] + seen[:1]):
            if a[2] >= CLOSE:
                corners.append(a)
            if (a[2] >= CLOSE) != (b[2] >= CLOSE):
                part = (CLOSE - a[2]) / (b[2] - a[2])
                corners.append([v + part * (w - v) for v, w in zip(a, b)])
        if not corners:
            continue
        corners = [(width / 2 + height * LENS * across / far, height * (0.5 - LENS * up / far))
                   for across, up, far in corners]
        for row in range(max(0, math.ceil(min(y for _x, y in corners))),
                         min(height, math.floor(max(y for _x, y in corners)) + 1)):
            at = [x0 + (row - y0) * (x1 - x0) / (y1 - y0)
                  for (x0, y0), (x1, y1) in zip(corners, corners[1:] + corners[:1]) if min(y0, y1) <= row < max(y0, y1)]
            if at:
                left, right = max(0, round(min(at))), min(width, round(max(at)) + 1)
                if left < right:
                    mask[row * width + left:row * width + right] = b"\1" * (right - left)
    return picture(width, height, mask)


def hives(right, wall, taken=range(-2, 3), rows=10):
    """The eight views of the combs of some hives, 9.6 tiles apart, for a character `right` tiles right of the middle of
    hive 0 and `wall` tiles from the wall they hang on, which is behind it on the routes' way."""
    side, thick, shapes = 0.74, 0.15, []
    corners = [(side * math.cos(math.radians(60 * k)), side * math.sin(math.radians(60 * k))) for k in range(7)]
    for hive in taken:
        for column in range(5):
            for row in range(rows):
                x = 9.6 * hive - right + 1.5 * side * (column - 2)
                z = 2 + math.sqrt(3) * side * (row + column % 2 / 2)
                for (x0, z0), (x1, z1) in zip(corners, corners[1:]):
                    shapes.append([(x + dx * f, -wall, z + dz * f) for f in (1 - thick, 1 + thick)
                                   for dx, dz in ((x0, z0), (x1, z1))[::1 if f < 1 else -1]])
    # From behind the wall the game shows no combs: there the camera is inside the hives
    before = [BACK * math.cos(math.radians(TILT)) * math.cos(math.radians(45 * way)) < wall for way in range(8)]
    return [shapes if before[way] else [] for way in range(8)]


class Camera:
    """What the game does with its turning keys: each press ends on one of the eight ways, a mouse may leave it between."""

    def __init__(self, views, at=0.0):
        self.views, self.at, self.pictures = views, at, 0

    def turn(self, presses):
        for _ in range(abs(presses)):
            self.at = round(self.at + (1 if presses > 0 else -1))

    def picture(self):
        self.pictures += 1
        return self.views[self.at % 8]


class Way(unittest.TestCase):
    def setUp(self):
        seen = functools.lru_cache(None)(facing.pieces)  # the same few pictures from every beginning
        patch = mock.patch.object(facing, "pieces", seen)
        patch.start()
        self.addCleanup(patch.stop)

    def told(self, views, at=0.0, near=True):
        """The answer, whether it is right, and how many pictures it took."""
        camera = Camera(views, at)
        way = HiveSight(camera.picture).way(camera.turn, near)
        return way, way == camera.at % 8, camera.pictures

    def test_from_the_edge_of_the_pad(self):
        """There nothing but the hives tells it: the camera isn't inside the hive any more, where it is dark."""
        for place in ("2_6", "4_6"):
            for at in range(8):
                for near in (True, False):
                    with self.subTest(place=place, at=at, near=near):
                        self.assertTrue(self.told(pad(place), at, near)[1])

    def test_no_more_pictures_than_needed(self):
        self.assertLessEqual(self.told(pad("4_6"), at=1)[2], 3)  # it turns toward the hives there

    def test_a_mouse_left_the_camera_between_two_ways(self):
        for at in (2.4, 6.6, 7.4):
            self.assertTrue(self.told(pad("4_6"), at)[1], at)

    def test_another_place_and_window(self):
        views = [draw(shapes, way) for way, shapes in enumerate(hives(2.4, 6))]
        for at in range(8):
            for near in (True, False):
                with self.subTest(at=at, near=near):
                    self.assertTrue(self.told(views, at, near)[1])

    def test_a_single_hive(self):
        """Hives nobody has taken show no comb, and then the edges are few, and short with the camera all the way out."""
        views = [draw(shapes, way, 1920, 1009) for way, shapes in enumerate(hives(0, 4.5, taken=[0], rows=5))]
        for at in range(8):
            with self.subTest(at=at):
                self.assertTrue(self.told(views, at)[1])

    def test_away_from_the_pad_one_view_is_not_enough(self):
        views = [draw([], 0)] * 8
        views[4] = draw(hives(0, 4)[4], 4)
        self.assertTrue(self.told(views)[1])
        self.assertIsNone(self.told(views, near=False)[0])

    def test_yellow_walls_are_no_hives(self):
        """Their edges run along the wall too, but on and on."""
        self.no_hives([[(-30, 8, z), (30, 8, z), (30, 8, z + 0.4), (-30, 8, z + 0.4)] for z in (1, 3, 5, 7)])

    def test_things_before_a_yellow_wall_make_no_hives_of_it(self):
        """They cut its foot into pieces as short as a comb's edges, but all of them lie on one line."""
        for ahead, things in ((8, (-17, -9, -6, -2, 3, 7, 11, 16)), (12.8, (-19, -14, -8, -3, 0, 5, 9, 13, 18))):
            ends = [-30, *(x for thing in things for x in (thing, thing + 1)), 30]
            foot = [[(a, ahead, -0.6), (b, ahead, -0.6), (b, ahead, 0.4), (a, ahead, 0.4)]
                    for a, b in zip(ends[::2], ends[1::2])]
            self.no_hives(foot + [[(-30, ahead, 0.3), (30, ahead, 0.3), (30, ahead, 8), (-30, ahead, 8)]])
        self.no_hives([[(-4, 8, -0.6), (4, 8, -0.6), (4, 8, 4), (-4, 8, 4)]])  # nor is a short one any

    def test_a_yellow_wall_that_leans_from_the_eight_ways(self):
        """One line of it fits the nearest way too, but at other heights all along. In one view the camera is behind it."""
        ends = [-30, *(x for thing in (-19, -14, -8, -3, 0, 5, 9, 13, 18) for x in (thing, thing + 1)), 30]
        wall = [[(a, 12.8, -0.6), (b, 12.8, -0.6), (b, 12.8, 0.4), (a, 12.8, 0.4)] for a, b in zip(ends[::2], ends[1::2])]
        wall.append([(-30, 12.8, 0.3), (30, 12.8, 0.3), (30, 12.8, 8), (-30, 12.8, 8)])
        for lean in (-7, 4, 10, 18):
            sin, cos = math.sin(math.radians(lean)), math.cos(math.radians(lean))
            self.no_hives([[(x * cos - y * sin, x * sin + y * cos, z) for x, y, z in part] for part in wall], 7)

    def no_hives(self, wall, seen=8):
        views = [draw(wall, way) for way in range(8)]
        shown = [facing._comb(view).count(1) > 2_000 for view in views]
        self.assertGreaterEqual(sum(shown), seen, shown)  # it is in the pictures
        for near in (True, False):
            for at in range(8):
                with self.subTest(near=near, at=at):
                    self.assertIsNone(self.told(views, at, near)[0])

    def test_edges_that_rise_and_that_fall(self):
        """An edge is found at its highest pixel, which is the right end of one that rises to the right."""
        for slope in (0.06, 0.2, 0.6):
            for sign in (-1, 1):
                mask = bytearray(1280 * 672)
                for x in range(120):
                    for y in range(400, 408):
                        mask[1280 * (y + round(sign * slope * x)) + 500 + x] = 1
                edges = facing.pieces(picture(1280, 672, mask))
                self.assertGreaterEqual(len(edges), 40, (sign, slope))  # the upper and the lower edge
                for x, y, seen in edges:
                    self.assertAlmostEqual(seen, sign * slope, delta=0.06)
                    from_start = x * 672 + 640 - 500
                    self.assertAlmostEqual(min(abs(y * 672 - edge - sign * slope * from_start) for edge in (400, 408)), 0,
                                           delta=3)

    def test_nothing_to_see(self):
        self.assertIsNone(self.told([None] * 8)[0])
        self.assertIsNone(self.told([Frame.solid(640, 336, (90, 60, 60))] * 8)[0])
        self.assertIsNone(self.told([Frame.solid(160, 2, COMB[::-1])] * 8)[0])  # a window made small

    def test_an_edge_from_the_first_pixel_on(self):
        """That one must not be followed for ever."""
        mask = bytearray(400 * 200)
        for row in (0, 1):
            mask[400 * row:400 * row + 40] = b"\1" * 40
        with mock.patch.object(facing, "COVERED", ()):
            self.assertEqual({slope for _x, _y, slope in facing.pieces(picture(400, 200, mask))}, {0.0})

    def test_what_the_game_shows_at_the_sides_is_left_out(self):
        """In windows of any shape: the buttons at the left edge, the messages at the right one."""
        for size in ((1920, 1009), (1400, 600), (900, 700)):
            comb, (w, h) = facing._comb(Frame.solid(*size, COMB[::-1])), size
            unit = h / 1009
            for x, y, seen in ((0, 5, 0), (300 * unit, 100 * unit, 0), (w - 1, h - 1, 0), (w - 300 * unit, h - 9, 0),
                               (w / 2, h - 9, 0), (w / 2, h / 2, 1), (0, h / 2, 1), (w - 1, h / 2, 1)):
                self.assertEqual(comb[round(y) * w + int(x)], seen, (size, x, y))
            self.assertEqual(facing.pieces(Frame.solid(*size, COMB[::-1])), [])  # its borders are no edges


class Keys(RecordingBackend):
    """A game with a camera: what its keys do to it."""

    def __init__(self, clock, at, down):
        super().__init__(clock)
        self.camera, self.down, self.zoomed = Camera(pad("4_6"), at), down, []

    def key_down(self, key):
        super().key_down(key)
        self.camera.turn({"period": 1, "comma": -1}.get(key, 0))
        self.down = max(-80, min(80, self.down + {"pageup": 15, "pagedown": -15}.get(key, 0)))
        if key == "o":
            self.zoomed.append(self.camera.at % 8)


class Use(unittest.TestCase):
    def setUp(self):
        self.clock, self.ran, self.events = FakeClock(), [], []

    def ctx(self, at=3, down=35, tells=True, on_pad=False, fails=()):
        """A character with the camera any way round. tells: the hives show. fails: routes that fail, once for each time
        they are named."""
        self.keys, fails = Keys(self.clock, at, down), list(fails)
        c = Controller(self.keys, self.clock, threading.Event())

        def run(name, *_done):
            self.ran.append(name)
            if name in fails:
                fails.remove(name)
                raise RouteFailed(name, 0, {}, "retry", "not clear")
        self.asked = []

        def way(turn, near):
            self.asked.append((near, self.keys.down))
            return HiveSight(self.keys.camera.picture).way(turn, near) if tells else None
        return types.SimpleNamespace(
            state={"facing_unknown": True, "field_here": None}, controller=c, walker=Walker(c, lambda: 27.0),
            hive_sight=types.SimpleNamespace(way=way), log=lambda event, **info: self.events.append((event, info)),
            detect=lambda name: on_pad and name == "hive_banner", field_here=lambda: self.ran.append("feed"),
            runner=types.SimpleNamespace(run=run))

    def faces_the_routes_way(self, ctx):
        self.assertEqual(self.keys.camera.at % 8, 0)
        self.assertEqual((ctx.state["facing_unknown"], ctx.state["turned"]), (False, 0))

    def test_on_the_pad(self):
        for at, down in ((3, 35), (0.4, -40), (7, 20)):
            ctx = self.ctx(at, down)
            tasks.orient_at_hive(ctx)
            self.faces_the_routes_way(ctx)
            self.assertEqual(self.asked, [(True, 20)])  # levelled before it looks: the numbers are for that
            self.assertEqual(self.keys.zoomed[-1], 0)   # and all the way out at the end
        self.assertEqual(self.ran, [])                  # the dark view wasn't needed

    def test_the_dark_view_when_the_hives_do_not_tell(self):
        ctx = self.ctx(tells=False)
        tasks.orient_at_hive(ctx)
        self.assertEqual((self.ran, self.keys.down), (["orient_at_hive"], 20))
        self.assertFalse(ctx.state["facing_unknown"])

    def test_started_beside_the_pad(self):
        """No reset, which would empty the bag, and no field's way home, whatever the messages still say."""
        ctx = self.ctx()
        self.assertEqual(tasks.walk_home(ctx), "home_approach")
        self.faces_the_routes_way(ctx)
        self.assertEqual((self.ran, self.asked), (["home_approach"], [(False, 20)]))

    def test_started_somewhere_else(self):
        ctx = self.ctx(tells=False)
        self.assertEqual(tasks.walk_home(ctx), "reset")
        self.assertEqual(self.ran, ["feed", "reset_to_hive"])

    def test_the_camera_is_known(self):
        ctx = self.ctx()
        ctx.state["facing_unknown"] = False
        self.assertEqual(tasks.walk_home(ctx), "home_approach")
        self.assertEqual(self.asked, [])

    def test_on_the_pad_is_not_home_until_the_camera_is_known(self):
        ctx = self.ctx(on_pad=True)
        self.assertEqual(tasks.walk_home(ctx), "already")
        self.faces_the_routes_way(ctx)
        self.assertEqual((self.ran, self.asked), ([], [(True, 20)]))
        self.assertEqual(tasks.walk_home(self.ctx(on_pad=True, tells=False)), "reset")

    def test_no_second_reset_when_the_dark_view_does_not_tell(self):
        ctx = self.ctx(on_pad=True, fails=["reset_to_hive"])
        tasks.reset_to_hive(ctx)
        self.faces_the_routes_way(ctx)
        self.assertEqual((self.ran, ctx.state["where"]), (["reset_to_hive"], "hive"))
        for on_pad, tells in ((False, True), (True, False)):  # it isn't back there, or that doesn't tell either
            self.ran.clear()
            tasks.reset_to_hive(self.ctx(on_pad=on_pad, tells=tells, fails=["reset_to_hive"]))
            self.assertEqual(self.ran, ["reset_to_hive"] * 2)


if __name__ == "__main__":
    unittest.main()
