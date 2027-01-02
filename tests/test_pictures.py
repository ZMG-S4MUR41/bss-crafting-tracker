"""The pictures in bss_icons/: there for everything the pages show, and as big as their frame."""

import struct
import unittest

from bss.macro.settings import GIVERS
from bss.paths import ICON_DIR, ICON_SIZES
from bss.tracker.data import COUNTERS, QUESTLINES
from bss.tracker.hive import BEEQUIPS, BEES
from bss.tracker.planning import ICON_NAMES


class PicturesTest(unittest.TestCase):
    def test_everything_shown_has_a_picture_in_every_size(self):
        givers = [g.removesuffix(" repeats") for g in [*QUESTLINES, *COUNTERS, *GIVERS]]
        for name in [*ICON_NAMES, *givers, "Ant Pass"]:
            for size in ICON_SIZES:
                self.assertTrue((ICON_DIR / f"{name.replace(' ', '_')}_{size}.png").exists(), f"{name} {size}")

    def test_the_hive_builder_has_all_bees_and_beequips(self):
        for names, sizes in (((f"Hive_{b}" for b in BEES), (32, 88)), ((f"Beequip_{q}" for q in BEEQUIPS), (24, 32))):
            for name in names:
                for size in sizes:
                    self.assertTrue((ICON_DIR / f"{name}_{size}.png").exists(), f"{name} {size}")

    def test_none_is_bigger_than_its_frame(self):
        """Tide Popper was 40 wide and 81 tall, and ran over what stood under it."""
        for path in ICON_DIR.glob("*.png"):
            size = int(path.stem.rsplit("_", 1)[1])
            width, height = struct.unpack(">II", path.read_bytes()[16:24])
            if size in ICON_SIZES:
                self.assertLessEqual(max(width, height), size, path.name)


if __name__ == "__main__":
    unittest.main()
