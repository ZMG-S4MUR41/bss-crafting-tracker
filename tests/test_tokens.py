"""Tokens seen from straight above: parts of real pictures, what isn't one, and where it says they lie."""

import math
import unittest
from pathlib import Path

from bss.core.contracts import Frame
from bss.core.png import load_png
from bss.macro import tokens
from bss.macro.camera import OVERHEAD, view
from bss.macro.tokens import ABOVE, ACROSS, KINDS, SURE, Token, covered, find, place

W, H = 1920, 1009
GRASS = b"\x30\x60\x20\xff"
# Where these parts were in the pictures of 1920x1009 (Pine Tree Forest, 2026-12-23 and 24)
AT = {"token_honey": (340, 338), "token_honey_edge": (857, 692), "token_honey_night": (326, 712),
      "token_blueberry": (1287, 200), "token_frog": (1068, 208), "token_blue_boost": (1143, 206),
      "token_red_boost": (351, 332), "token_number": (945, 283), "above_planter": (1091, 343),
      "above_across": (693, 487), "above_turned": (1579, 241),
      "token_bomb": (1150, 265), "token_bomb_night": (907, 131)}  # these two 2026-12-27, Dandelion and Bamboo
SHOWS = {"token_honey": "honey", "token_honey_edge": "honey", "token_honey_night": "honey",
         "token_blueberry": "blueberry", "token_frog": "blue", "token_blue_boost": "blue", "token_red_boost": "red",
         "token_bomb": "blue", "token_bomb_night": "blue"}


def picture(*names, at=None):
    """Grass with these parts of pictures on it, each where it was."""
    buf = bytearray(GRASS * (W * H))
    for name in names:
        part, (x, y) = load_png(Path(__file__).parent / "pictures" / f"{name}.png"), at or AT[name]
        for row in range(part.height):
            to = ((y + row) * W + x) * 4
            buf[to:to + part.width * 4] = part.bgra[row * part.width * 4:(row + 1) * part.width * 4]
    return Frame(W, H, bytes(buf))


def middle(name, at=None):
    """The place in tiles of the middle of a part, which is the token's."""
    x, y = at or AT[name]
    return place(x + 55, y + 55, W, H)


def drawn(x, y, turn=0.4, thin=0.6, size=1.0, bright=(230, 190, 40), face=(125, 100, 15)):
    """A honey token at that place in tiles: an oval with its bright side along one edge."""
    horizon, drop, scale, here = view(ABOVE, OVERHEAD)
    far = here + y
    px, py = W / 2 + x * scale * H / far, (horizon + drop / far) * H
    long = ACROSS * size * scale * H / far / 2
    buf = bytearray(GRASS * (W * H))
    for row in range(int(py - long), int(py + long) + 1):
        for col in range(int(px - long), int(px + long) + 1):
            along = (col - px) * math.cos(turn) + (row - py) * math.sin(turn)
            over = (row - py) * math.cos(turn) - (col - px) * math.sin(turn)
            if (along / long) ** 2 + (over / long / thin) ** 2 <= 1 and 0 <= row < H and 0 <= col < W:
                r, g, b = bright if over > 0.35 * long * thin else face
                buf[(row * W + col) * 4:(row * W + col) * 4 + 3] = bytes((b, g, r))
    return Frame(W, H, bytes(buf))


class Real(unittest.TestCase):
    def test_each_kind(self):
        for name, kind in SHOWS.items():
            with self.subTest(name):
                want = middle(name)
                got = [t for t in find(picture(name)) if t.sure >= SURE and math.dist((t.x, t.y), want) < 0.5]
                self.assertEqual([t.kind for t in got], [kind])

    def test_what_is_no_token(self):
        """Numbers, a planter, sprinklers. The gold beams between things are still taken for honey now and then."""
        for name in ("token_number", "above_planter", "above_across", "above_turned"):
            with self.subTest(name):
                self.assertEqual([t for t in find(picture(name)) if t.sure >= SURE], [])

    def test_the_messages_of_the_game_are_no_black_token(self):
        self.assertEqual([t for t in find(picture("token_bomb", at=(1500, 180))) if t.sure >= SURE], [])

    def test_several_the_surest_first(self):
        names = "token_blueberry", "token_red_boost", "token_honey_edge"
        got = find(picture(*names))
        self.assertEqual([t.sure for t in got], sorted((t.sure for t in got), reverse=True))
        for name in names:
            self.assertTrue(any(t.kind == SHOWS[name] and math.dist(t[1:3], middle(name)) < 0.5 for t in got), name)

    def test_nothing_on_plain_grass(self):
        self.assertEqual(find(picture()), [])

    def test_only_the_kinds_it_names(self):
        self.assertEqual({look.kind for look in tokens.LOOKS}, set(KINDS))


class Places(unittest.TestCase):
    def test_where_it_lies(self):
        for x, y in ((0, 2), (4, -2), (-5, 3), (8, 4), (-3, -3.5)):
            with self.subTest((x, y)):
                got = find(drawn(x, y))
                self.assertEqual(len(got), 1)
                self.assertIsInstance(got[0], Token)
                self.assertEqual(got[0].kind, "honey")
                self.assertGreaterEqual(got[0].sure, SURE)
                self.assertLess(math.dist(got[0][1:3], (x, y)), 0.25)

    def test_it_turns(self):
        for turn in range(0, 180, 20):
            with self.subTest(turn):
                got = find(drawn(3, 1, turn=math.radians(turn)))
                self.assertEqual([t.kind for t in got if t.sure >= SURE], ["honey"])

    def test_another_size_is_something_else(self):
        for size in (0.6, 1.8):
            self.assertEqual([t for t in find(drawn(3, 1, size=size)) if t.sure >= SURE], [])

    def test_one_colour_alone_is_something_else(self):
        gold = (230, 190, 40)
        self.assertEqual([t for t in find(drawn(3, 1, face=gold)) if t.sure >= SURE], [])

    def test_a_token_a_bit_higher_or_lower_is_less_than_a_tile_off(self):
        """Its height isn't known: between these two they all hang."""
        for up in (0.4, 1.3):
            horizon, drop, scale, here = view(up, OVERHEAD)
            for x, y in ((0, 0), (9, 4), (-9, -4), (10, 0)):
                far = here + y
                got = place(W / 2 + x * scale * H / far, (horizon + drop / far) * H, W, H)
                self.assertLess(math.dist(got, (x, y)), 1)


class Covered(unittest.TestCase):
    def test_the_games_own_buttons_are_left_out(self):
        for left, top, right, bottom in covered(W, H):
            x, y = (left + min(right, W)) // 2 - 55, (top + min(bottom, H)) // 2 - 55
            with self.subTest((x, y)):
                at = max(0, min(W - 110, x)), max(0, min(H - 110, y))
                self.assertEqual([t for t in find(picture("token_honey", at=at)) if t.sure >= SURE], [])

    def test_the_menu_only_while_it_is_open(self):
        frame = picture("token_honey", at=(120, 600))
        self.assertEqual(len([t for t in find(frame) if t.sure >= SURE]), 1)
        self.assertEqual(find(frame, menu_open=True), [])


if __name__ == "__main__":
    unittest.main()
