"""Reads which buffs are on off the buff bar: how many stacks, and how much longer.

buffs.py reads Haste for the walking distance, and nothing in here changes that. This is for course.py, which chooses the
tokens by it. The bar is the row of 38-pixel icons that buffs.py describes. What 2,000 pictures of 2026-12-27 showed:

- Behind the drawing every icon has one flat colour, to the last bit the same in every picture. (Natro looks for the same
  colours: nm_image_assets/statmonitor/bitmaps.ahk, GPL-3.0.) As a buff runs out, that colour is taken away from the top
  down, one row after the other, and only the drawing stays. So the lowest row says which buffs are there, and the
  highest row with the colour how much time is left.
- The count is drawn over everything else. Its white and its black outline are the same on every icon.
- An icon that has just come or got one more stack is drawn smaller for a moment, and the ones to the right of one that
  ended slide over. Whatever doesn't fit to the pixel isn't read; the next picture will do.
- The bar was at the same height in all of them. Were it a few pixels off, a count could be read as 1.

Reading takes 2 ms (half of the pictures; 99 of 100 under 8, the longest 11; measured 2026-12-27 beside the game).
"""

import json
from pathlib import Path
from typing import NamedTuple

BAR_Y, ICON = 58, 38
SLOTS = 28      # icons looked at, from the left. 24 were the most in a picture
COUNTS = Path(__file__).resolve().parent.parent / "data" / "icons" / "buff_counts.json"
WRONG, NONE = 0.06, 0.4  # share of a count's pixels that may be wrong; and with so many wrong there is no count at all
NEW_S = 1.5     # a look says so much; older than that, what was read is reckoned on by the clock
KEEP_S = 6.0    # not read for that long, it isn't known any more
SURE_S = 0.25   # two pictures at least this far apart have to agree that a buff is gone


class Buff(NamedTuple):
    """stacks 0: it isn't on. left: seconds until it ends; None for one that lasts as long as one stands there."""
    stacks: int
    left: float | None


# Colour behind the drawing -> the buffs that have it
BEHIND = {0x90ff8e: ("blue_boost", "red_boost", "white_boost"), 0x22ff06: ("focus",), 0xf0f0f0: ("haste", "melody"),
          0x272727: ("bomb_combo",), 0x8de4f3: ("baby_love",), 0xf4ef14: ("inspire",), 0xfafd38: ("balloon_aura",),
          0x3d713b: ("honey_mark", "pollen_mark")}
INSET = {0x3d713b: 6}  # so many columns at either side of the lowest row belong to the drawing
GAP = 13               # and so many in the middle of it at most
# Seconds each lasts and its most stacks (wiki, "Buffs & Debuffs", 2026-12-27; the seconds measured as well, see
# tests/test_buffbar.py). None: as long as one stands there
LASTS = {"blue_boost": (15, 10), "red_boost": (15, 10), "white_boost": (15, 10), "focus": (20, 10), "haste": (20, 10),
         "melody": (30, 1), "bomb_combo": (5, 10), "baby_love": (30, 1), "inspire": (5, 50),
         "balloon_aura": (None, 10), "honey_mark": (None, 3), "pollen_mark": (None, 3)}
PETALS = {"blue_boost": (86, 164, 228), "red_boost": (228, 97, 86), "white_boost": (210, 221, 210)}


CELL = (10, 20, 29, 19)  # where the count can be: columns and rows from the icon's corner, and how many
_LIGHT, _DARK = bytes(v >= 200 for v in range(256)), bytes(v <= 75 for v in range(256))


def _load(path=COUNTS):
    """[(number, its white, its black)]: a bit for each pixel of CELL, eight apart, for every place it can be at."""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for t in d["templates"]:
        for sx, sy in ((0, 0), (1, 0), (1, 1), (0, 1)):  # it isn't always at the same pixel
            rows = [" " * CELL[2]] * sy + [(" " * sx + row).ljust(CELL[2]) for row in t["rows"]]
            text = "".join(rows + [" " * CELL[2]] * (CELL[3] - len(rows)))
            white, black = (int.from_bytes(bytes(c == ch for c in text), "big") for ch in "o#")
            number = 10 if t["digit"] == "0" else int(t["digit"])
            out.append((number, white, black, white.bit_count() + black.bit_count()))
    return out


def _columns(row, key):
    """Where in a row of pixels that colour is."""
    at, i = [], row.find(key)
    while i >= 0:
        if i % 4 == 0:
            at.append(i // 4)
            i = row.find(key, i + 4)
        else:
            i = row.find(key, i + 1)
    return at


class BuffBar:
    """read(frame) -> {name: Buff} for all names it is sure of. A name that is missing isn't known in this picture."""

    def __init__(self, counts=None):
        self.counts = counts if counts is not None else _load()
        self.keys = {colour.to_bytes(3, "little"): colour for colour in BEHIND}  # as the picture has it: blue first

    def read(self, frame):
        width = min(frame.width, SLOTS * ICON)
        if frame.height < BAR_Y + ICON + 2 or width < ICON:
            return {}
        row, *higher = (frame.bgra[(BAR_Y + dy) * frame.width * 4:((BAR_Y + dy) * frame.width + width) * 4]
                        for dy in (ICON - 1, ICON - 2, ICON - 3, ICON - 5, ICON - 9))
        found, smaller = {}, set()
        for key, colour in self.keys.items():
            found[colour] = self._icons(row, key, INSET.get(colour, 0))
            inside = {x + dx for x in found[colour] or () for dx in range(ICON)}
            if any(len(set(_columns(r, key)) - inside) >= 8 for r in higher):
                smaller.add(colour)
        out = {}
        for colour, places in found.items():
            if places is None:  # there is something of that colour, but not whole icons
                continue
            seen, unsure = {}, colour in smaller
            for x in places:
                name, buff = self._look(frame, x, colour)
                if name is None:
                    unsure = True
                elif name not in seen:  # the second running figure is Coconut Haste (buffs.py)
                    seen[name] = buff
            for name in BEHIND[colour]:
                if name in seen:
                    if seen[name]:
                        out[name] = seen[name]
                elif not unsure:
                    out[name] = Buff(0, 0.0)
        return out

    @staticmethod
    def _icons(row, key, inset):
        """The left edges of the icons with that colour in their lowest row; None when they don't fit to the pixel."""
        at = _columns(row, key)
        if not at:
            return []
        out, first = [], 0
        for n in range(1, len(at) + 1):
            if n < len(at) and at[n] - at[n - 1] <= GAP:
                continue
            wide = at[n - 1] - at[first] + 1 + 2 * inset
            if n - first < 8 and wide < ICON - 2:  # specks: a flower or a wall that happens to have it
                first = n
                continue
            if wide % ICON:
                return None
            out += range(at[first] - inset, at[n - 1] + 1 + inset, ICON)
            first = n
        return out if all(x >= 0 for x in out) else None

    def _look(self, frame, x, colour):
        """(which buff the icon at x is, the Buff or None if its count or time isn't sure), or (None, None)."""
        w, b = frame.width, frame.bgra

        def pixel(dx, dy):
            i = ((BAR_Y + dy) * w + x + dx) * 4
            return b[i + 2], b[i + 1], b[i]

        name = self._name(pixel, colour)
        if not name:
            return None, None
        lasts, most = LASTS[name]
        left = None
        if lasts:
            whole = (colour >> 16, colour >> 8 & 255, colour & 255), PETALS.get(name)
            # In no row is the drawing at the edges and in the middle as well; and a boost's petals are flat, too
            top = next((dy for dy in range(ICON) if any(pixel(dx, dy) in whole for dx in (0, 1, 36, 37, 19, 8))),
                       ICON - 1)
            left = lasts * (ICON - top) / ICON
        stacks = 1 if most == 1 else self._count(frame, x)
        return name, stacks and Buff(min(stacks, most), left)

    @staticmethod
    def _name(pixel, colour):
        if colour == 0x90ff8e:
            petals = [pixel(dx, dy) for dx, dy in ((18, 4), (20, 6), (18, 8), (6, 17), (31, 17))]
            red, _green, blue = (sum(p[part] for p in petals) / len(petals) for part in range(3))
            return "blue_boost" if blue > red + 60 else "red_boost" if red > blue + 60 else \
                "white_boost" if abs(red - blue) < 25 and red > 150 else None
        if colour == 0xf0f0f0:
            def grey(columns, rows):
                return sum(sum(pixel(dx, dy)) for dx in columns for dy in rows) / 3 / len(columns) / len(rows)
            head, body = grey((7, 8, 9, 10), (30, 31)), grey((20, 21, 22, 23), (15, 19))
            if head > 90:
                return "haste"
            # A dark note, or it is dark behind a Haste that runs out: then the runner's body is what stands out
            if grey((0, 1), (30, 31)) - head > 40 or not 90 < body < 170 or abs(grey((0, 1), (15, 19)) - body) < 25:
                return "melody"
            return "haste"
        if colour == 0x3d713b:
            middle = sum(pixel(19, 19))
            return "honey_mark" if 250 < middle < 420 else "pollen_mark" if middle < 120 else None
        # The others have a colour of their own. One place of the drawing makes sure that it is the icon
        (dx, dy), (low, high) = {0x22ff06: ((8, 18), (0, 260)), 0x272727: ((18, 9), (600, 765)),
                                 0x8de4f3: ((18, 12), (450, 765)), 0xf4ef14: ((19, 20), (600, 765)),
                                 0xfafd38: ((19, 12), (150, 500))}[colour]
        return BEHIND[colour][0] if low <= sum(pixel(dx, dy)) <= high else None

    def _count(self, frame, x):
        """The number in the icon's corner, 1 without one, None when it can't be told."""
        w, b = frame.width, frame.bgra
        rows = [b[(y * w + x + CELL[0]) * 4:(y * w + x + CELL[0] + CELL[2]) * 4]
                for y in range(BAR_Y + CELL[1], BAR_Y + CELL[1] + CELL[3])]
        cell = b"".join(rows)
        blue, green, red = cell[0::4], cell[1::4], cell[2::4]

        def isnt(table):
            """The pixels that don't fit, a bit for each."""
            return ~(int.from_bytes(blue.translate(table), "big") & int.from_bytes(green.translate(table), "big")
                     & int.from_bytes(red.translate(table), "big"))
        light, dark = isnt(_LIGHT), isnt(_DARK)
        fits = [((white & light).bit_count() + (black & dark).bit_count()) / size
                for _n, white, black, size in self.counts]
        # All that stays the same in a 3 is in an 8 as well: of those that fit, the one with the most to it
        right = [(size, n) for wrong, (n, _w, _b, size) in zip(fits, self.counts) if wrong <= WRONG]
        return max(right)[1] if right else 1 if min(fits) > NONE else None


class Buffs:
    """What is known of the buffs over the pictures of a stay. One look can miss a buff behind an effect, so it is only
    gone when two agree, or when its time was over anyway; one that shows is believed at once: nothing else looks so."""

    def __init__(self):
        self._seen = {}  # name -> (Buff, when)
        self._gone = {}  # name -> since when it isn't there

    def saw(self, read, t):
        """What BuffBar.read said of a picture of time t. None: that picture wasn't read for it."""
        for name, buff in (read or {}).items():
            if buff.stacks:
                self._gone.pop(name, None)
                self._seen[name] = buff, t
                continue
            since = self._gone.setdefault(name, t)
            old = self.at(t).get(name)
            if t - since >= SURE_S or old is None or not old.stacks or old.left is not None and old.left <= 1.0:
                self._seen[name] = buff, t

    def at(self, t, later=0.0):
        """{name: Buff} as it is at time t, by the clock from when each was read last. Missing: not known. later: as it
        will be so many seconds after t if nothing is collected."""
        out = {}
        for name, (buff, when) in self._seen.items():
            if t - when > KEEP_S:
                continue
            if buff.stacks and buff.left is not None:
                left = buff.left - max(0.0, t - when) - later
                buff = Buff(buff.stacks, left) if left > 0 else Buff(0, 0.0)
            elif buff.stacks and t - when > NEW_S:
                continue  # an aura ends where one walks out of it
            out[name] = buff
        return out
