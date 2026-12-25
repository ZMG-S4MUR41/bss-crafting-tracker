"""Telling from the ground where the character stands: a made-up field, seen the way the game's camera sees it."""

import functools
import math
import random
import unittest

from bss.core.contracts import Frame
from bss.macro import outline, settings as st
from bss.macro.camera import BACK, view
from bss.macro.engine import load_fields
from bss.macro.outline import (BLUE, END, FIELD, GRASS, GROUND, HALF, LAWN, OTHER, PLACES, RED, SIDE, UNKNOWN, WHITE,
                               FieldMap, Seen, crowded, distance, fits, kind)

W, H = 480, 252
GREEN, GRASS_GREEN, BLACK = (63, 155, 74), (72, 139, 43), (0, 0, 0)  # r, g, b
FLOWERS = [(200, 40, 40)] * 2 + [(60, 80, 230)] * 3 + [(220, 235, 215)] * 5


def there(x, y):
    """The made-up field, 18 tiles wide and 12 long, has a lawn to its left and one some way behind it."""
    if abs(x) <= 9 and abs(y) <= 6:
        return FIELD
    return LAWN if x < -9 or y > 10 else END


LINE = [k / 2 - HALF for k in range(SIDE)]
MAP = FieldMap(bytes({FIELD: 15 * 8, LAWN: 7, END: 0}[there(x, y)] for x in LINE for y in LINE), (18, 12), (0.2, 0.3, 0.5))


@functools.lru_cache(None)
def picture(place, way=0, closer=1.0, flowers=True, box=None, bees=0):
    """What the game shows from a place in it, the camera turned `way` presses to the right. box: something in front of
    the ground, (left, top, right, bottom) in shares of the picture. bees: how many of them are in front of it."""
    v, data, rng = view(back=BACK * closer), bytearray(4 * W * H), random.Random(way)
    hidden = set()
    for x, y in [(rng.randrange(W), rng.randrange(H)) for _ in range(bees)]:
        hidden.update((x + i, y + j) for i in range(-9, 10) for j in range(-9, 10))
    for py in range(int(v.horizon * H) + 1, H):
        far = v.drop / (py / H - v.horizon)
        for px in range(W if far < 60 else 0):
            right, ahead = (px - W / 2) * far / (v.scale * H), far - v.here
            x, y = {0: (right, ahead), 2: (ahead, -right), 4: (-right, -ahead), 6: (-ahead, right)}[way]
            x, y = place[0] + x, place[1] + y
            what, i, j = there(x, y), math.floor(x), math.floor(y)
            colour = {FIELD: GREEN, LAWN: GRASS_GREEN, END: BLACK}[what]
            if what == FIELD and flowers and math.hypot(x - i - 0.5, y - j - 0.5) < 0.33:
                colour = FLOWERS[(i * 7919 + j * 104729 + i * j * 31) % 10]
            if (px, py) in hidden or box and box[0] < px / W < box[2] and box[1] < py / H < box[3]:
                colour = BLACK
            n = 4 * (py * W + px)
            data[n:n + 4] = bytes((*colour[::-1], 255))
    return Frame(W, H, bytes(data))


class Reading(unittest.TestCase):
    def test_what_a_pixel_shows(self):
        # as in the game's pictures of December 2026, by day, at night and at dusk
        for ground in ((63, 155, 74), (83, 168, 93), (18, 72, 28), (47, 91, 54), (5, 24, 12)):
            self.assertEqual(kind(*ground), GROUND, ground)
        for lawn in ((72, 139, 43), (46, 95, 12), (26, 63, 5), (15, 41, 3)):
            self.assertEqual(kind(*lawn), GRASS, lawn)
        for (red, blue, white), other in zip(((c, (c[2], c[1], c[0]), (c[0],) * 3) for c in ((200, 40, 40), (90, 20, 25))),
                                             ((0, 0, 0), (120, 90, 40))):
            self.assertEqual([kind(*c) for c in (red, blue, white, other)], [RED, BLUE, WHITE, OTHER])

    def test_how_close_the_camera_is(self):
        self.assertEqual(distance(picture((3, -2))), 1.0)
        for closer in (0.8, 0.6, 0.45):
            self.assertAlmostEqual(distance(picture((3, -2), 4, closer)), closer, delta=0.015)

    def test_no_flowers_tell_nothing(self):
        self.assertIsNone(distance(picture((3, -2), flowers=False)))
        self.assertIsNone(distance(picture((-30, 0), 6)))  # a lawn
        self.assertIsNone(distance(Frame(W, H, bytes(4 * W * H))))

    def test_the_colours_near_by(self):
        colours = [sum(line) for line in zip(*(c for _x, _y, c in Seen(picture((3, -2))).flowers))]
        self.assertGreater(sum(colours), 500)
        for points, share in zip(colours, MAP.mix):
            self.assertAlmostEqual(points / sum(colours), share, delta=0.12)


class Where(unittest.TestCase):
    def best(self, place, *ways, closer=1.0, fits=fits, **kw):
        """The places that fit best, by the pictures of these ways together."""
        points = [sum(line) for line in zip(*(fits(Seen(picture(place, way, closer, **kw), closer), MAP, way)
                                              for way in ways))]
        self.assertEqual(len(points), len(PLACES))
        return [at for at, p in zip(PLACES, points) if p > max(points) - 15]

    def near(self, place, *ways, tiles=1.0, **kw):
        found = self.best(place, *ways, **kw)
        self.assertLessEqual(max(max(abs(a - b) for a, b in zip(at, place)) for at in found), tiles, (place, ways, found))

    def test_whichever_way_the_camera_looks(self):
        for way in (0, 2, 4, 6):
            self.near((3, -2), way)
            self.near((-5.4, 3.3), way)

    def test_with_the_camera_pushed_closer(self):
        self.near((-5.4, 3.3), 4, closer=0.6)

    def test_from_beside_the_field(self):
        self.near((3, -14), 0, 4, tiles=3)

    def test_what_stands_in_front_of_the_field_says_nothing(self):
        self.near((3, -2), 4, box=(0.0, 0.55, 1.0, 1.0), tiles=2)  # the field goes on behind it

    def test_with_one_side_hidden(self):
        """Bees, a tree or a planter at the edge: the rest still tells, only less sharply."""
        self.near((3, -2), 0, 4, box=(0.6, 0.0, 1.0, 1.0), tiles=2)

    def test_in_a_crowd(self):
        """So many bees in front of the ground that it looks like what is far outside the field."""
        place = (3, -2)
        self.assertGreater(min(math.dist(at, place) for at in self.best(place, 0, 4, bees=400)), 5)
        self.near(place, 0, 4, bees=400, fits=crowded, tiles=2)
        self.near(place, 0, 4, fits=crowded)  # and with nothing in front


class Maps(unittest.TestCase):
    def test_a_field_beside_another(self):
        """Pumpkin's flowers show from the edge of Pine Tree and from the strip between them."""
        for field, there in (("Pine Tree", (26, 0)), ("Pumpkin", (-26, 0)), ("Pumpkin", (0, -20)), ("Cactus", (0, -20))):
            x, y = (2 * (v + HALF) for v in there)
            self.assertGreater(outline.field_map(field).codes[x * SIDE + y] >> 3, 7, (field, there))

    def test_every_field_has_one(self):
        for field, info in load_fields().items():
            with self.subTest(field):
                m = outline.field_map(field)
                (wide, long), (half_wide, half_long) = m.size, st.field_half(field)
                self.assertEqual((len(m.codes), max(m.codes) < 128), (SIDE * SIDE, True))
                self.assertAlmostEqual(sum(m.mix), 1, delta=0.02)
                self.assertTrue(half_wide <= wide / 2 and half_long <= long / 2)
                if info["length"]:  # that is in our own way of facing
                    self.assertEqual(sorted(m.size), sorted((info["length"], info["width"])))

                grows = {True: [], False: []}  # inside the field, and round it: mostly field, and mostly not
                for x, y in PLACES:
                    if abs(x) < half_wide - 1 and abs(y) < half_long - 1 or abs(x) > wide / 2 + 1 or abs(y) > long / 2 + 1:
                        code = m.codes[2 * (x + HALF) * SIDE + 2 * (y + HALF)]
                        grows[abs(x) < half_wide - 1 and abs(y) < half_long - 1].append(code >> 3 > 7 and code != UNKNOWN)
                self.assertGreater(sum(grows[True]) / len(grows[True]), 0.75)
                self.assertLess(sum(grows[False]) / len(grows[False]), 0.3)


if __name__ == "__main__":
    unittest.main()
