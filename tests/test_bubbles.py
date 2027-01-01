"""bubbles.py: bubbles and golden bubbles in drawn pictures, beside what could be taken for them, and the Pop Star's icon."""

import json
import math
import types
import unittest
from unittest import mock

from bss.core.contracts import Frame
from bss.macro import bubbles as b
from bss.macro.buffbar import BAR_Y, ICON

W, H = 1920, 1009
GRASS, LIGHT = (38, 110, 52), (62, 150, 78)
TURQUOISE, YELLOW, ROYAL, BAR = (95, 195, 225), (215, 185, 45), (38, 62, 200), (14, 100, 31)


class Picture:
    """A field from straight above: squares of grass in two greens, and what is put on it. Places in tiles."""

    def __init__(self):
        self.px = bytearray(W * H * 4)
        rows = [b"".join(bytes((c[2], c[1], c[0], 255)) * 45 for c in pair * 22)[:W * 4]
                for pair in ((GRASS, LIGHT), (LIGHT, GRASS))]
        for y in range(H):
            self.px[y * W * 4:(y + 1) * W * 4] = rows[y // 45 % 2]

    def at(self, x, y):
        far = y + b.VIEW.here
        return W / 2 + x * b.VIEW.scale * H / far, (b.VIEW.horizon + b.VIEW.drop / far) * H

    def put(self, place, colour, wide=2.0, share=0.55, sides=None):
        """See-through: a ball, or something with so many sides."""
        cx, cy = self.at(*place)
        r = wide * b._tile(cy, H)
        for y in range(max(0, int(cy - r)), min(H, int(cy + r) + 1)):
            for x in range(max(0, int(cx - r)), min(W, int(cx + r) + 1)):
                far = math.hypot(x - cx, y - cy)
                if sides:
                    turn = math.atan2(y - cy, x - cx) % (math.tau / sides) - math.pi / sides
                    far *= math.cos(turn) / math.cos(math.pi / sides)
                if far <= r:
                    i = (y * W + x) * 4
                    for n in range(3):
                        self.px[i + n] = int(self.px[i + n] * (1 - share) + colour[2 - n] * share)
        return self

    def bar(self, place):
        cx, cy = (int(v) for v in self.at(*place))
        for y in range(cy - 7, cy + 7):
            self.px[(y * W + cx - 32) * 4:(y * W + cx + 32) * 4] = bytes((BAR[2], BAR[1], BAR[0], 255)) * 64
        return self

    def found(self, **kw):
        return b.find(Frame(W, H, bytes(self.px)), **kw)


class Find(unittest.TestCase):
    def one(self, found, kind, place):
        self.assertEqual([t.kind for t in found], [kind])
        self.assertLess(math.dist((found[0].x, found[0].y), place), 0.5)
        self.assertGreaterEqual(found[0].sure, b.ROUND)

    def test_a_bubble_wherever_it_is(self):
        for place in ((-4.0, 2.0), (5.0, -3.0), (0.5, 5.0)):
            self.one(Picture().put(place, TURQUOISE).found(), "bubble", place)

    def test_a_golden_one(self):
        self.one(Picture().put((4.0, 1.0), YELLOW).found(), "gold_bubble", (4.0, 1.0))

    def test_nothing_on_grass(self):
        self.assertEqual(Picture().found(), [])

    def test_balloons_are_none(self):
        self.assertEqual(Picture().put((-4, 1), ROYAL, 1.9, 0.9, 8).bar((-4, 1)).found(), [])
        golden = Picture().put((4, 1), YELLOW, 2.0, 0.8, 8)
        self.assertEqual([t.kind for t in golden.found()], ["gold_bubble"])  # it is the bar that tells
        self.assertEqual(golden.bar((4, 1)).found(), [])

    def test_a_bubble_beside_balloons(self):
        p = Picture().put((-5, 1), ROYAL, 1.9, 0.9, 8).bar((-5, 1)).put((5, 1), YELLOW, 2.0, 0.8, 8).bar((5, 1))
        self.one(p.put((0, 4), TURQUOISE).found(), "bubble", (0, 4))

    def test_neither_squares_of_that_colour_nor_the_stars_own_ring(self):
        self.assertEqual(Picture().put((3, 1), TURQUOISE, 3.0, 0.7, 4).found(), [])
        self.assertEqual(Picture().put((0, 0), TURQUOISE, 6.0, 0.5).found(), [])

    def test_not_under_the_quest_menu(self):
        p = Picture().put((-7.0, 1.0), TURQUOISE)
        self.assertEqual(len(p.found()), 1)
        with mock.patch.object(b, "covered", lambda w, h, menu: [(0, 0, 800, h)] if menu else []):
            self.assertEqual(p.found(menu_open=True), [])


class Star(unittest.TestCase):
    def frame(self, slot=None, less=1.0, height=120):
        px = bytearray(bytes((90, 120, 60, 255)) * (W * height))
        for i in range(0, len(px), 4 * 7):  # not one flat colour
            px[i + 1] = 150
        rows = json.loads(b.STAR.read_text(encoding="utf-8"))["rows"]
        for r, row in enumerate(rows if slot is not None else ()):
            for c, v in enumerate(row):
                for dy, dx in ((0, 0), (0, 1), (1, 0), (1, 1)):
                    px[((BAR_Y + 2 * r + dy) * W + slot * ICON + 2 * c + dx) * 4 + 1] = int(less * (255 if v < 0 else v))
        return Frame(W, height, bytes(px))

    def test_in_any_slot_and_by_night(self):
        for slot in (0, 9, 27):
            self.assertTrue(b.pop_star(self.frame(slot)))
        self.assertTrue(b.pop_star(self.frame(9, less=0.5)))

    def test_not_without_it(self):
        self.assertFalse(b.pop_star(self.frame()))
        self.assertFalse(b.pop_star(Frame(W, 120, bytes(W * 120 * 4))))
        self.assertFalse(b.pop_star(Frame(W, 50, bytes(W * 50 * 4))))


class Eyes(unittest.TestCase):
    """live.field_eyes looks for bubbles only while the star is on, and for the star only when it is asked to."""

    def look(self, stars, wanted=True, bar=None):
        from bss.macro import live
        sight = types.SimpleNamespace(places=lambda f: [], menu_open=False, overhead=True, bubbles=lambda: wanted)
        now = iter(range(0, 100, 2))
        with mock.patch.object(live, "ScreenDriver", lambda: types.SimpleNamespace(game_frame=lambda: "frame")), \
                mock.patch("bss.macro.tokens.find", lambda *a: ["token"]), \
                mock.patch.object(b, "pop_star", mock.Mock(side_effect=stars)) as star, \
                mock.patch.object(b, "find", lambda f, menu: ["bubble"]), \
                mock.patch.object(live.time, "perf_counter", lambda: next(now)):
            look = live.field_eyes(sight, types.SimpleNamespace(read=lambda f: (0, False)), bar)
            return [look()[2:] for _ in stars], star.call_count

    def test_while_it_is_on_and_a_moment_longer(self):
        seen, _n = self.look([False, True, False, False])
        self.assertEqual([tokens for tokens, _b in seen], [["token"], ["token", "bubble"], ["token", "bubble"], ["token"]])
        self.assertEqual([buffs["pop_star"] for _t, buffs in seen], [False, True, False, False])

    def test_beside_the_buffs(self):
        seen, _n = self.look([True], bar=types.SimpleNamespace(read=lambda f: {"focus": 1}))
        self.assertEqual(seen[0][1], {"focus": 1, "pop_star": True})

    def test_not_asked_not_looked_for(self):
        self.assertEqual(self.look([True, True], wanted=False), ([(["token"],)] * 2, 0))


if __name__ == "__main__":
    unittest.main()
