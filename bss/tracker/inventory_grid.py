"""The inventory in "Grid View": pictures with a count and no names (new in December 2026). Which item a cell shows is
told by comparing it with the tracker's own pictures, the count by the shapes of its digits (inventory_counts); where
that doesn't work, the OCR reads it like the counts of the list view.

Standard library only. Works on Frames, so also on saved screenshots.
"""

import re
from functools import lru_cache
from pathlib import Path

from bss.core.png import load_png
from bss.paths import ICON_DIR
from bss.tracker import inventory_counts
from bss.tracker.data import ITEMS

CELL = (234, 238, 237)  # the plain colour behind every picture, whatever is behind the menu
TOL = 5
COLUMNS = 4
N = 23  # a cell is compared as N x N averages
ROWS = 16  # of these the upper ones: the count is written over the lower part
SIZES = (0.78, 0.84, 0.90, 0.96)  # how much of the cell's width or height a picture takes
SHIFTS = [(dx / 2, dy / 2) for dx in (-2, -1, 0, 1, 2) for dy in (-2, -1, 0, 1, 2)]
# How far off a picture may be: all 38 measured on 2026-12-25 were 3 to 9 off in their own cell, and nothing else came
# below 14 (a rainbow vial, for a Satisfying Vial). Further off only with a clear lead: partly covered, as by a red OFF
SURE, LEAD = 11.0, 1.5
COVERED, COVERED_LEAD = 20.0, 2.0
PLANTERS = Path(__file__).resolve().parent.parent / "data" / "planters"  # cells cut out of our own picture of the grid
DARK = 52  # the box with a name is black, and lets a fifth of what is behind it through: 0.2 x 255 at most


# ------------------------------------------------------------------ the cells

def _plain(frame):
    """One byte a pixel: 1 where the picture has the cells' colour."""
    out = None
    for channel, want in zip((2, 1, 0), CELL):
        table = bytes(abs(v - want) <= TOL for v in range(256))
        got = int.from_bytes(frame.bgra[channel::4].translate(table), "little")
        out = got if out is None else out & got
    return out.to_bytes(frame.width * frame.height, "little")


def _columns(plain, width, height):
    """([left edge of each column], cell width), from the empty strip above the pictures; None without a grid."""
    seen = {}
    least = max(24, height // 40)
    runs = re.compile(rb"\x01{%d,}" % least)
    for y in range(height // 12, height):
        found = [(m.start(), m.end()) for m in runs.finditer(plain, y * width, (y + 1) * width)]
        if len(found) < COLUMNS:
            continue
        found = [(a - y * width, b - y * width) for a, b in found]
        for i in range(len(found) - COLUMNS + 1):
            four = found[i:i + COLUMNS]
            size = four[0][1] - four[0][0]
            steps = [four[k + 1][0] - four[k][0] for k in range(COLUMNS - 1)]
            if (size < steps[0] < size * 1.25 and max(steps) - min(steps) <= 2
                    and max(abs(b - a - size) for a, b in four) <= 2):
                key = four[0][0], size, steps[0]
                seen[key] = seen.get(key, 0) + 1
    if not seen:
        return None
    # The widest that shows on several lines: above it the corners are still rounded
    most = max(size for (_x, size, _s), n in seen.items() if n >= 2 or len(seen) < 3)
    x, size, step = max((k for k in seen if k[1] >= most - 1), key=seen.get)
    return [x + k * step for k in range(COLUMNS)], size


def cells(frame):
    """[(x, y, w, h)] of every cell that is in view whole, row by row; [] when this isn't the grid."""
    plain = _plain(frame)
    grid = _columns(plain, frame.width, frame.height)
    if not grid:
        return []
    lefts, size = grid
    run = re.compile(rb"\x01{%d,%d}" % (int(size * 0.93), int(size * 1.07) + 1))
    out = []
    for x in lefts:
        edges = [int.from_bytes(plain[at::frame.width], "little") for at in (x + 3, x + size - 4)]
        down = (edges[0] | edges[1]).to_bytes(frame.height, "little")
        for m in re.finditer(rb"\x01+", down):
            if run.fullmatch(m.group()):
                out.append((x, m.start(), size, m.end() - m.start()))
    return sorted(out, key=lambda c: (c[1] // max(1, size // 2), c[0]))


# ------------------------------------------------------------------ which item

def _averages(frame, box):
    """The upper ROWS x N averages of a cell, as one flat list of r, g, b."""
    x, y, w, h = box
    out = []
    xs = [x + round(i * w / N) for i in range(N + 1)]
    for j in range(ROWS):
        y0, y1 = y + round(j * h / N), y + round((j + 1) * h / N)
        lines = [frame.bgra[r * frame.width * 4:(r + 1) * frame.width * 4] for r in range(y0, max(y1, y0 + 1))]
        for i in range(N):
            a, b = xs[i] * 4, max(xs[i + 1], xs[i] + 1) * 4
            n = len(lines) * ((b - a) // 4)
            for channel in (2, 1, 0):
                out.append(sum(sum(line[a + channel:b:4]) for line in lines) / n)
    return out


@lru_cache(maxsize=None)
def _picture(item):
    """(width, height, [(r, g, b, share)]) of an item's own picture without its empty border, laid on CELL."""
    try:
        icon = load_png(ICON_DIR / f"{item.replace(' ', '_')}_80.png")
    except (OSError, ValueError):
        return None
    w, h, px = icon.width, icon.height, icon.bgra
    solid = [i for i in range(w * h) if px[i * 4 + 3] > 24]
    if not solid:
        return None
    x0, x1 = min(i % w for i in solid), max(i % w for i in solid) + 1
    y0, y1 = solid[0] // w, solid[-1] // w + 1
    rows = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            b, g, r, a = px[(y * w + x) * 4:(y * w + x) * 4 + 4]
            rows.append(tuple((c * a + p * (255 - a)) / 255 for c, p in zip((r, g, b), CELL)))
    return x1 - x0, y1 - y0, rows


@lru_cache(maxsize=None)
def _template(item, size, dx, dy):
    """What _averages would give for this item, drawn this large and this many averages off the middle."""
    w, h, rows = _picture(item)
    k = max(w, h) / (size * N)  # picture pixels per average
    left, top = (N - w / k) / 2 + dx, (N - h / k) / 2 + dy
    out = []
    points = (1 / 6, 1 / 2, 5 / 6)
    for j in range(ROWS):
        ys = [int((j + p - top) * k) if j + p >= top else -1 for p in points]
        for i in range(N):
            total = [0.0, 0.0, 0.0]
            for y in ys:
                for p in points:
                    x = int((i + p - left) * k) if i + p >= left else -1
                    colour = rows[y * w + x] if 0 <= x < w and 0 <= y < h else CELL
                    for c in range(3):
                        total[c] += colour[c]
            out += [t / 9 for t in total]
    return out


def _off(a, b):
    return sum(map(abs, map(float.__sub__, a, b))) / len(a)


def scores(frame, box):
    """[(how far off, item)], the best first: 0 is the same picture."""
    return _scores(tuple(_averages(frame, box)))


@lru_cache(maxsize=512)
def _scores(cell):  # kept: the screens of a scan overlap
    rough = []
    for item in ITEMS:
        if item != "Honey" and _picture(item):
            rough.append(min((_off(cell, _template(item, s, 0, 0)), item, s) for s in SIZES))
    rough.sort()
    fine = [(min(_off(cell, _template(item, s, dx, dy)) for dx, dy in SHIFTS), item) for _o, item, s in rough[:3]]
    return sorted(fine + [(o, item) for o, item, _s in rough[3:]])


def item_in(frame, box):
    """The item in this cell, or None: most things in the inventory are none of the tracker's."""
    (best, item), (second, _other) = scores(frame, box)[:2]
    if best <= SURE and second >= best * LEAD or best <= COVERED and second >= best * COVERED_LEAD:
        return item
    return None


def look_of(frame, box):
    """What a cell looks like, the count aside, for alike()."""
    return _averages(frame, box)


def alike(look, other, most=4.0):
    return _off(look, other) <= most


@lru_cache(maxsize=None)
def _planters():
    """{planter: its cell} of those there is a picture of."""
    out = {}
    for path in sorted(PLANTERS.glob("*.png")):
        cell = load_png(path)
        out[path.stem.replace("_", " ")] = _averages(cell, (0, 0, cell.width, cell.height))
    return out


def planter_in(frame, box):
    """The planter this cell looks like, or None. Only a help to look there first: which one it is, its name tells. In
    the picture of 2026-12-25 everything else is 28 or more off."""
    cell = _averages(frame, box)
    off, planter = min(((_off(cell, own), name) for name, own in _planters().items()), default=(99.0, None))
    return planter if off <= SURE else None


def name_boxes(frame, at, reach=130):
    """[(x, y, w, h)] of the dark boxes in which the game may show the name of what the pointer rests on, the nearest to
    the pointer (at) first. It has a dark line of the same length above the name and below it, and dark ends."""
    x0, y0 = max(0, at[0] - 2 * reach), max(0, at[1] - reach)
    crop = frame.crop(x0, y0, 4 * reach, 2 * reach)
    table, dark = bytes(v <= DARK for v in range(256)), None
    for channel in range(3):
        got = int.from_bytes(crop.bgra[channel::4].translate(table), "little")
        dark = got if dark is None else dark & got
    dark, run = dark.to_bytes(crop.width * crop.height, "little"), re.compile(rb"\x01{30,}")
    lines, out = {}, []  # lines: left edge -> [(y, right edge)]
    for y in range(crop.height):
        for m in run.finditer(dark, y * crop.width, (y + 1) * crop.width):
            lines.setdefault(m.start() - y * crop.width, []).append((y, m.end() - y * crop.width))
    for x, found in lines.items():
        ys = [y for y, _right in found]
        near = [(y, right) for left, others in lines.items() if abs(left - x) <= 2 for y, right in others]
        top = min(ys)
        for bottom, right in sorted(near, reverse=True):
            tall = bottom - top + 1
            if 14 <= tall <= 40 and all(dark[y * crop.width + x + 3] for y in range(top, bottom + 1)):
                wide = min(right, max(r for y, r in found if y == top)) - x
                out.append((x0 + x, y0 + top, wide, tall))
                break

    def away(box):
        x, y, w, h = box
        return max(x - at[0], at[0] - x - w, 0) + max(y - at[1], at[1] - y - h, 0)
    whole = []  # its round corners make one box several, each a line shorter and narrower
    for x, y, w, h in sorted(out, key=lambda b: -b[2] * b[3]):
        if not any(a <= x + w // 2 <= a + c and b <= y + h // 2 <= b + d for a, b, c, d in whole):
            whole.append((x, y, w, h))
    return sorted((b for b in whole if away(b) <= reach), key=away)


def count_spot(box):
    """Where a cell's count is written: along its lower edge."""
    x, y, w, h = box
    return x, y + int(h * 0.70), w, h - int(h * 0.70)


def between_columns(found):
    """(x, y) in the grid's middle but over no cell, where the pointer brings up no name that covers others."""
    lefts = sorted({x for x, _y, _w, _h in found})
    middle = len(lefts) // 2
    return ((lefts[middle - 1] + found[0][2] + lefts[middle]) // 2,
            (min(c[1] for c in found) + max(c[1] + c[3] for c in found)) // 2)


def add_grid(ocr):
    """Look for the grid in an OCR result's picture; its items go into ocr["grid"] for ocr_parse."""
    try:
        found = items_in(load_png(ocr["image"]))
    except (KeyError, OSError, ValueError):  # not a PNG: only the list view can be read there
        return ocr
    if found:
        ocr["grid"] = found
    return ocr


def items_in(frame):
    """[{"item", "box", "spot", "count"}] of the tracker's items in the grid; [] when the grid isn't shown. count is
    None where it can't be read, as under a name that the pointer brought up."""
    out = []
    for box in cells(frame):
        item = item_in(frame, box)
        if item:
            read = inventory_counts.read(frame, box)
            out.append({"item": item, "box": box, "spot": count_spot(box), "count": read[0] if read else None})
    return out
