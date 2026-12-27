"""The buff bar read whole (buffbar.py): pieces of it from the player's recordings of 2026-12-27, labelled by eye.

How it was measured, the pictures being too many to keep here: tuned on 908 pictures of three recordings, measured on 747
of four others. No wrong name or count was seen on their contact sheets (about 2,000 icons), one Haste of 1,126 Haste and
Melody icons of all of them was taken for Melody, and of 3,930 times that a buff had to be still on, one look alone said 6
times that it was gone (Buffs is there for that) and 4 in 100 that it can't be read. The seconds left went down as the
clock did: the durations of the wiki are right within 5 in 100."""

import unittest
from pathlib import Path

from bss.core.contracts import Frame
from bss.core.png import load_png
from bss.macro.buffbar import BAR_Y, ICON, KEEP_S, LASTS, NEW_S, Buff, BuffBar, Buffs

W, H = 1920, 1009
PICTURE = Path(__file__).parent / "pictures" / "buff_bars.png"
FIRST = 9  # the icon a piece begins with
# What is on in each piece, and what can't be read there: that icon is just drawn smaller
BARS = [({"blue_boost": 10, "melody": 1, "focus": 6, "haste": 3, "baby_love": 1, "balloon_aura": 2, "inspire": 1,
          "bomb_combo": 2}, set()),
        ({"blue_boost": 10, "melody": 1, "baby_love": 1, "bomb_combo": 5, "balloon_aura": 2, "pollen_mark": 1,
          "honey_mark": 1}, set()),
        ({"blue_boost": 10, "focus": 5, "haste": 2, "bomb_combo": 9, "red_boost": 1, "pollen_mark": 1}, set()),
        ({"blue_boost": 10, "focus": 4}, {"balloon_aura"}),
        ({"haste": 1}, set()),  # nearly over, at night: its own drawing over black
        ({"blue_boost": 10, "focus": 10, "haste": 1, "bomb_combo": 8, "melody": 1, "red_boost": 2}, set())]


def picture(bar=None):
    """A game picture with one of the pieces where the buff bar is."""
    buf = bytearray(bytes((60, 90, 40, 255)) * (W * H))
    if bar is not None:
        im = load_png(PICTURE)
        for y in range(ICON):
            o = ((BAR_Y + y) * W + FIRST * ICON) * 4
            buf[o:o + im.width * 4] = im.bgra[(bar * ICON + y) * im.width * 4:(bar * ICON + y + 1) * im.width * 4]
    return Frame(W, H, bytes(buf))


class Bar(unittest.TestCase):
    def test_what_is_on(self):
        reader = BuffBar()
        for n, (on, unknown) in enumerate(BARS):
            with self.subTest(bar=n):
                read = reader.read(picture(n))
                self.assertEqual({name: b.stacks for name, b in read.items() if b.stacks}, on)
                self.assertEqual(set(LASTS) - set(read), unknown)

    def test_the_time_left(self):
        read = BuffBar().read(picture(0))
        self.assertGreater(read["blue_boost"].left, 13)       # the colour goes up to the top
        self.assertAlmostEqual(read["melody"].left, 14, delta=2)  # and to about the middle
        self.assertIsNone(read["balloon_aura"].left)
        self.assertLess(BuffBar().read(picture(4))["haste"].left, 3)
        for n in range(len(BARS)):
            for name, buff in BuffBar().read(picture(n)).items():
                if buff.left is not None and LASTS[name][0]:
                    self.assertTrue(0 <= buff.left <= LASTS[name][0], (n, name, buff))

    def test_nothing_on(self):
        self.assertEqual(BuffBar().read(picture()), {name: Buff(0, 0.0) for name in LASTS})


class Known(unittest.TestCase):
    """Buffs: what is known between the pictures."""

    def test_reckoned_on_by_the_clock(self):
        b = Buffs()
        self.assertEqual(b.at(0.0), {})
        b.saw({"blue_boost": Buff(10, 5.0)}, 0.0)
        self.assertEqual(b.at(2.0), {"blue_boost": Buff(10, 3.0)})
        self.assertEqual(b.at(2.0, later=1.0), {"blue_boost": Buff(10, 2.0)})
        self.assertEqual(b.at(5.5), {"blue_boost": Buff(0, 0.0)})
        self.assertEqual(b.at(KEEP_S + 0.1), {})

    def test_one_look_doesnt_end_it(self):
        b = Buffs()
        b.saw({"focus": Buff(8, 15.0)}, 0.0)
        b.saw({"focus": Buff(0, 0.0)}, 0.4)
        self.assertEqual(b.at(0.4)["focus"].stacks, 8)
        b.saw({"focus": Buff(8, 14.2)}, 0.8)
        b.saw({"focus": Buff(0, 0.0)}, 1.2)
        self.assertEqual(b.at(1.2)["focus"].stacks, 8)
        b.saw({"focus": Buff(0, 0.0)}, 1.6)
        self.assertEqual(b.at(1.6)["focus"].stacks, 0)
        b.saw({"focus": Buff(1, 20.0)}, 2.0)  # one that shows is believed at once
        self.assertEqual(b.at(2.0)["focus"], Buff(1, 20.0))

    def test_at_its_end_one_look_will_do(self):
        b = Buffs()
        b.saw({"focus": Buff(8, 1.2)}, 0.0)
        b.saw({"focus": Buff(0, 0.0)}, 0.4)
        self.assertEqual(b.at(0.4)["focus"].stacks, 0)

    def test_what_isnt_read_isnt_gone(self):
        b = Buffs()
        b.saw({"focus": Buff(8, 15.0)}, 0.0)
        b.saw({}, 1.0)
        b.saw(None, 2.0)
        self.assertEqual(b.at(3.0)["focus"], Buff(8, 12.0))

    def test_an_aura_is_known_for_a_moment_only(self):
        b = Buffs()
        b.saw({"honey_mark": Buff(1, None)}, 0.0)
        self.assertEqual(b.at(1.0)["honey_mark"], Buff(1, None))
        self.assertNotIn("honey_mark", b.at(NEW_S + 0.1))


if __name__ == "__main__":
    unittest.main()
