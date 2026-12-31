"""Tokens seen from straight above: parts of real pictures, what isn't one, and where it says they lie."""

import math
import unittest
from pathlib import Path

from bss.core.contracts import Frame
from bss.core.png import load_png
from bss.macro import tokens
from bss.macro.camera import OVERHEAD, view
from bss.macro.course import UNSURE
from bss.macro.faces import ICONS, SLABS
from bss.macro.tokens import ABOVE, ACROSS, GROUP, KINDS, SURE, Token, covered, find, place

W, H = 1920, 1009
GRASS = b"\x30\x60\x20\xff"
# Where these parts were in the pictures of 1920x1009 (Pine Tree Forest, 2026-12-23 and 24)
AT = {"token_honey": (340, 338), "token_honey_edge": (857, 692), "token_honey_night": (326, 712),
      "token_blueberry": (1287, 200), "token_frog": (1068, 208), "token_blue_boost": (1143, 206),
      "token_red_boost": (351, 332), "token_number": (945, 283), "above_planter": (1091, 343),
      "above_across": (693, 487), "above_turned": (1579, 241),
      # From here on 2026-12-27, in several fields
      "token_bomb": (1150, 265), "token_bomb_night": (907, 131), "token_link": (1072, 91),
      "token_link_night": (967, 168), "token_link_edge": (412, 699), "token_focus": (910, 176),
      "token_focus_night": (425, 110), "token_melody": (424, 232), "above_level": (972, 246), "above_mark": (248, 360),
      "token_balloon": (738, 144), "token_balloon_night": (1369, 466), "token_balloon_edge": (476, 281),
      "token_red_bomb": (1556, 425), "token_red_bomb_night": (475, 467), "token_paw": (1080, 88),
      # 2026-12-29 and 30, those known by their icons
      "token_inspire": (1380, 366), "token_inspire_front": (1369, 577), "token_glob": (972, 125),
      "token_blue_sync": (668, 96), "token_buzz_bomb": (1359, 824), "token_scratch": (714, 509),
      "token_baby_love": (448, 203),
      # 2026-12-30, by their whole face
      "above_party_hat": (567, 356),
      "above_honey_mark": (1065, 186),
      "above_honey_mark_level": (480, 103),
      "token_balloon_dark": (1359, 243),
      "token_glob_haze": (1048, 158),
      "token_blue_pulse": (1368, 237),
      "token_frog_front": (919, 86),
      "token_boost_flat": (796, 750),
      "token_boost_thin": (1023, 353),
      "token_blueberry_night": (1242, 510),
      "token_frog_haze": (419, 517),
      "token_red_boost_flat": (509, 475),
      "token_link_flat": (1115, 45),
      "token_target": (756, 233)}
SHOWS = {"token_honey": "honey", "token_honey_edge": "honey", "token_honey_night": "honey",
         "token_blueberry": "blueberry", "token_frog": "frog", "token_blue_boost": "blue_boost",
         "token_red_boost": "red_boost", "token_bomb": "blue_bomb", "token_bomb_night": "blue_bomb",
         "token_link": "link", "token_link_night": "link", "token_link_edge": "link",
         "token_focus": "focus", "token_focus_night": "focus",
         "token_balloon": "balloon", "token_balloon_night": "balloon", "token_balloon_edge": "balloon",
         "token_red_bomb": "red_bomb", "token_red_bomb_night": "red_bomb",
         "token_paw": "scratch", "token_scratch": "scratch", "token_inspire": "inspire", "token_inspire_front": "inspire",
         "token_glob": "glob", "token_blue_sync": "blue_sync", "token_buzz_bomb": "buzz_bomb", "token_melody": "melody",
         "token_boost_flat": "blue_boost", "token_boost_thin": "blue_boost",
         "token_blueberry_night": "blueberry", "token_frog_haze": "frog", "token_red_boost_flat": "red_boost",
         "token_link_flat": "link", "token_target": "target_practice", "token_balloon_dark": "balloon",
         "token_blue_pulse": "blue_pulse", "token_frog_front": "frog"}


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


def slab(x, y, rays, turn=0.4, thin=0.6, face=(126, 126, 126)):
    """A slab at that place in tiles with black rays at these angles in degrees, turned with it."""
    horizon, drop, scale, here = view(ABOVE, OVERHEAD)
    far = here + y
    px, py = W / 2 + x * scale * H / far, (horizon + drop / far) * H
    long = ACROSS * scale * H / far / 2
    buf = bytearray(GRASS * (W * H))
    for row in range(int(py - long), int(py + long) + 1):
        for col in range(int(px - long), int(px + long) + 1):
            a = ((col - px) * math.cos(turn) + (row - py) * math.sin(turn)) / long
            b = ((row - py) * math.cos(turn) - (col - px) * math.sin(turn)) / long / thin
            out = math.hypot(a, b)
            if out <= 1:
                black = 0.4 < out < 0.88 and any(
                    abs((math.degrees(math.atan2(b, a)) - ray + 180) % 360 - 180) < 9 for ray in rays)
                r, g, b = (8, 8, 8) if black else face
                buf[(row * W + col) * 4:(row * W + col) * 4 + 3] = bytes((b, g, r))
    return Frame(W, H, bytes(buf))


class Real(unittest.TestCase):
    def test_each_kind(self):
        for name, kind in SHOWS.items():
            with self.subTest(name):
                want = middle(name)
                got = [t for t in find(picture(name)) if t.sure >= SURE and math.dist((t.x, t.y), want) < 0.5]
                self.assertEqual([t.kind for t in got], [kind])

    def test_all_of_one_colour(self):
        """2026-12-31, in the glare: a face that is white all over can't be compared, and the whole look was lost over it."""
        from bss.macro import faces
        hit, white = 0, b"\xff\xff\xff\xff"
        for down in range(-20, 21, 5):  # one speck on it, which it is moved off
            buf = bytearray(white * (W * H))
            for y in range(300 + down, 302 + down):
                buf[(y * W + 905) * 4:(y * W + 907) * 4] = GRASS * 2
            settled = faces._settle(Frame(W, H, bytes(buf)), 900, 300, 0, "white")
            hit += settled is not None
        self.assertGreater(hit, 0)
        self.assertEqual(find(Frame(W, H, white * (W * H))), [])

    def test_gold_without_blue_in_the_middle_is_no_surprise_party(self):
        """2026-12-31: honey, hats and the sprinkler's own top were taken for one, which is worth a long way."""
        for name, no in (("token_honey", True), ("token_honey_night", True), ("token_balloon", False)):
            with self.subTest(name):
                frame, (right, ahead) = picture(name), middle(name)
                token = min(find(frame), key=lambda t: math.dist((t.x, t.y), (right, ahead)))
                far = token.y + tokens.VIEW.here
                x, y = W / 2 + token.x * tokens.VIEW.scale * H / far, (tokens.VIEW.drop / far + tokens.VIEW.horizon) * H
                self.assertIs(bool(tokens._looks_only_like(frame, "surprise_party", x, y)), no)

    def test_what_is_no_token(self):
        """Numbers, a planter, sprinklers. The gold beams between things are still taken for honey now and then."""
        for name in ("token_number", "above_planter", "above_across", "above_turned"):
            with self.subTest(name):
                self.assertEqual([t for t in find(picture(name)) if t.sure >= SURE], [])

    def test_what_is_grey_and_black_but_no_token_link(self):
        """A bee's level, and a Pollen Mark, which isn't a token at all."""
        for name in ("above_level", "above_mark"):
            with self.subTest(name):
                self.assertEqual([t for t in find(picture(name)) if t.kind == "link" or t.sure >= UNSURE], [])

    def test_a_party_hat_and_the_signs_of_marks_are_neither_balloon_nor_honey(self):
        for name in ("above_party_hat", "above_honey_mark", "above_honey_mark_level", "above_mark"):
            for turn in (None, *range(tokens.TURNS)):
                with self.subTest(name, turn=turn):
                    self.assertEqual([t for t in find(picture(name), turn=turn) if t.sure >= UNSURE], [])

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
        known = {look.kind for look in tokens.LOOKS} | set(tokens.WHITES) | {kind for kinds in SLABS.values() for kind in kinds}
        self.assertEqual(known - set(tokens.MARKS), set(KINDS))
        self.assertEqual({kind for kinds in SLABS.values() for kind in kinds} - set(ICONS), set())
        self.assertLessEqual(set(tokens.SIGNS), set(KINDS))
        self.assertLessEqual({"frog", "blue_bomb", "blue_boost", "red_boost", "red_bomb", "focus"}, set(GROUP) & set(KINDS))


def signed(kind, x, y, turn=0.4, thin=0.6, spin=1.0, other=None):
    """A token drawn from what is known of its icon, the drawing turned by spin. other: with the drawing of another kind."""
    horizon, drop, scale, here = view(ABOVE, OVERHEAD)
    far = here + y
    px, py = W / 2 + x * scale * H / far, (horizon + drop / far) * H
    long = ACROSS * scale * H / far / 2
    of = tokens.SIGNS[kind]
    n = tokens.SPOTS * len(tokens.SIGN_RINGS)
    where = f"{int(tokens.SIGNS[other or kind]['where'], 16):0{n}b}"
    # As in the game: the more of a colour the icon has, the more there is of it. Here the first one stands for all
    ink = of["drawn"][0] if of["drawn"] else (60, 60, 60)
    buf = bytearray(GRASS * (W * H))
    for row in range(int(py - long), int(py + 1.3 * long) + 1):
        for col in range(int(px - long), int(px + long) + 1):
            def spot(down):
                a = ((col - px) * math.cos(turn) + (row - py - down) * math.sin(turn)) / long
                return a, ((row - py - down) * math.cos(turn) - (col - px) * math.sin(turn)) / long / thin
            a, b = spot(0)
            out = math.hypot(a, b)
            if out <= 1:
                ring = min(range(len(tokens.SIGN_RINGS)), key=lambda i: abs(tokens.SIGN_RINGS[i] - out))
                at = round((math.atan2(b, a) - spin) / 2 / math.pi * tokens.SPOTS) % tokens.SPOTS
                colour = [0.5 * v for v in (ink if where[ring * tokens.SPOTS + at] == "1" else of["slab"])]
            elif any(math.hypot(*spot(down)) <= 1 for down in (3, 6, 9)):
                colour = of["slab"]
            else:
                continue
            r, g, b = (int(v) for v in colour)
            buf[(row * W + col) * 4:(row * W + col) * 4 + 3] = bytes((b, g, r))
    return Frame(W, H, bytes(buf))


class Icons(unittest.TestCase):
    # Those not in here have finer lines or more colours than signed() draws. Of them, real pictures show Inspire, Scratch,
    # Blue Bomb Sync and Melody. (2026-12-30: the icons themselves, put into 50 real pictures, were found 4 to 10 times out
    # of 10 in one look, but Fuzz Bombs, Pollen Haze and Puppy Love less often.)
    DRAWN = ("baby_love", "blue_pulse", "buzz_bomb", "cheer", "festive_blessing", "festive_gift", "flame_fuel", "glitch",
             "glob", "gumdrop_barrage", "impale", "inferno", "map_corruption", "red_pulse", "smiley", "surprise_party",
             "tabby_love", "target_practice", "white_boost")

    def test_each_drawing_is_known_however_it_is_turned(self):
        for kind in self.DRAWN:
            for spin in (0.3, 2.5):
                with self.subTest(kind, spin=spin):
                    got = [t for t in find(signed(kind, 3, 1, spin=spin)) if t.sure >= SURE]
                    self.assertEqual([t.kind for t in got], [kind])
                    self.assertLess(math.dist(got[0][1:3], (3, 1)), 0.4)

    def test_the_right_colours_with_another_drawing_are_no_token(self):
        for kind, other in (("glob", "impale"), ("inspire", "blue_sync"), ("red_pulse", "blue_sync"), ("map_corruption", "impale")):
            with self.subTest(kind):
                self.assertNotIn(kind, [t.kind for t in find(signed(kind, 3, 1, other=other)) if t.sure >= SURE])

    def test_every_kind_has_its_turn(self):
        """Each picture is looked at in one of the ways, and all of the turns together see what one long look sees."""
        for name in ("token_honey", "token_buzz_bomb", "token_melody", "token_inspire", "token_boost_thin", "token_target"):
            with self.subTest(name):
                seen = [t.kind for turn in range(tokens.TURNS) for t in find(picture(name), turn=turn) if t.sure >= SURE]
                self.assertIn(SHOWS[name], seen)
        slabs = [slab for turn in range(tokens.WAYS) for slab in tokens.FACES.get(turn, ())]
        self.assertEqual(sorted(slabs), sorted(SLABS))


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

    def test_the_rays_of_a_token_link_whichever_way_they_point(self):
        for ahead in range(0, 180, 20):
            with self.subTest(ahead):
                got = find(slab(3, 1, [ahead + side + ray for side in (0, 180) for ray in (-32, 0, 32)]))
                self.assertEqual([t.kind for t in got if t.sure >= SURE], ["link"])
                self.assertLess(math.dist(got[0][1:3], (3, 1)), 0.25)

    def test_a_slab_without_its_rays_or_of_another_colour_is_no_token_link(self):
        rays = [side + ray for side in (0, 180) for ray in (-32, 0, 32)]
        self.assertEqual(find(slab(3, 1, [])), [])
        self.assertEqual(find(slab(3, 1, [0, 180])), [])
        self.assertEqual(find(slab(3, 1, rays, face=(150, 126, 100))), [])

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
