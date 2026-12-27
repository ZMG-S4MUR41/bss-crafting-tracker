"""Has the character come to a stop at a wall? Pictures made up here; the real ones it was measured on are too many."""

import random
import unittest

from bss.core.contracts import Frame
from bss.macro import wall
from bss.macro.wall import Wall

WIDE, HIGH = 320, 34  # points and rows of a thinned picture at 1920x1009


class Film:
    """A field of flowers that goes by sideways, bees over a part of it, and a menu left open on the screen."""

    def __init__(self, bees=0.3, menu=False, plain=False):
        self.rng = random.Random(1)
        self.ground = [[self.rng.choice((60, 60, 120, 180)) if not plain else 90 for _ in range(4000)] for _ in range(HIGH)]
        self.menu = [[self.rng.choice((20, 230)) for _ in range(WIDE)] for _ in range(HIGH)] if menu else None
        self.bees = bees

    def picture(self, at):
        rows = [bytearray(row[int(at):int(at) + WIDE]) for row in self.ground]
        for y in range(0, HIGH, wall.BLOCK_ROWS):
            for x in range(0, WIDE, wall.BLOCK_X):
                if self.rng.random() < self.bees:
                    for r in rows[y:y + wall.BLOCK_ROWS]:
                        r[x:x + wall.BLOCK_X] = bytes(self.rng.randrange(256) for _ in r[x:x + wall.BLOCK_X])
        if self.menu:
            for y in range(4, HIGH):
                rows[y][60:230] = self.menu[y][60:230]
        rows[0][0] = self.rng.randrange(256)  # something always changes a little
        return [bytes(r) for r in rows]


def watch(film, wall_at, seconds=4.0, every=0.1, speed=60):
    """When the Wall first says that it stands, or None. wall_at: seconds after which the character is stopped."""
    w = Wall(None, None)
    for k in range(int(seconds / every)):
        t = k * every
        if w.stands(t, film.picture(speed * min(t, wall_at))):
            return t
    return None


class Stands(unittest.TestCase):
    def test_soon_after_it_was_stopped(self):
        for bees in (0, 0.05, 0.1):
            t = watch(Film(bees), 1.5)
            self.assertTrue(t and 1.5 + 0.15 < t < 1.5 + 0.8, (bees, t))

    def test_never_while_it_walks(self):
        for menu in (False, True):
            for speed in (5, 60, 300):  # points a second; sliding along a wall is slow
                self.assertIsNone(watch(Film(menu=menu), 99, seconds=8, speed=speed), (menu, speed))

    def test_a_menu_left_open_is_no_ground(self):
        t = watch(Film(0.05, menu=True), 1.5)
        self.assertTrue(t and 1.65 < t < 2.3, t)

    def test_nothing_to_see_is_no_wall(self):
        self.assertIsNone(watch(Film(0, plain=True), 1.0))

    def test_swarmed_by_bees_it_cannot_tell(self):
        self.assertIsNone(watch(Film(0.6), 1.0))

    def test_a_game_that_hangs_is_no_wall(self):
        film, w = Film(0), Wall(None, None)
        for k in range(10):
            self.assertFalse(w.stands(k / 10, film.picture(6 * k)))
        still = film.picture(60)
        for k in range(10, 40):
            self.assertFalse(w.stands(k / 10, still))

    def test_a_window_of_another_size(self):
        film, w = Film(0), Wall(None, None)
        w.stands(0, film.picture(0))
        self.assertFalse(w.stands(0.1, [row[:200] for row in film.picture(6)[:20]]))


class Pictures(unittest.TestCase):
    def test_thinned(self):
        frame = Frame.solid(1920, 1009, (10, 20, 30)).with_rect(960, 0, 960, 1009, (1, 200, 3))
        rows = wall.thinned(frame)
        self.assertEqual((len(rows), len(rows[0])), (HIGH, WIDE))
        self.assertEqual((rows[5][0], rows[5][319]), (20, 200))

    def test_the_screens_own_things_and_the_character_are_left_out(self):
        rng = random.Random(2)
        rows = [bytes(rng.randrange(256) for _ in range(WIDE)) for _ in range(HIGH)]
        blocks = wall.edges_of(rows)
        for edges in blocks.values():
            for y, x, _v in edges:
                px, py = x * wall.STEP, y * wall.ROWS + wall.ROWS // 2
                self.assertFalse(any(a <= px < b - wall.STEP and top <= py < bottom for a, top, b, bottom in wall.COVERED))
        self.assertGreater(len(blocks), 15)

    def test_no_more_pictures_than_needed(self):
        now, taken = [0.0], []
        w = Wall(lambda: taken.append(now[0]), lambda: now[0])
        for k in range(100):
            now[0] = k / 100
            self.assertFalse(w())
        self.assertLess(len(taken), 27)


if __name__ == "__main__":
    unittest.main()
