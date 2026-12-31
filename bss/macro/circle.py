"""Where the red cannon's circle lies, by looking: white, with a broad bright blue ring round it and a blue 25 on it.

The ways up there go by distances, and one trip in fifteen ended a step beside the circle, with it in full view (filmed on
2026-12-30: the character was held at the edge of the platform, then searched past it and walked home, 90 seconds). With this
it looks, walks there and looks again. Only for a camera that faces away from the hives."""

import math

from bss.macro.tokens import _oval, _patches

STEP = 6           # every so many pixels
ACROSS = 0.13, 0.7  # so broad it is, in widths of the picture: smaller, it is another one far off
EDGE = 0.05, 0.17   # the same of what sticks out from behind the list of quests
WHITE, BLUE = 0.3, 0.16  # so much of it is white, and so much blue, at least
WOOD = 0.18        # so much of what lies round it is the platform's brown wood, at least, and more than there is pale
                   # ground: that is where the hives' pads lie, some with blue rings too. Bees hide much of it
SLIM = 0.4         # its height for its width, with the camera as it is on the ways (Walker.level)
TIP = 0.23, 0.17   # it lies askew in the picture: its right end is so far under its upper edge and over its middle, in half lengths
CUT = 0.08, 0.4    # half as long it is, in widths of the picture, to be worked out from that
SIDE = 0.8         # so much of the left of the picture is the ramp's wood beside it, at least
RADIUS = 3.0       # tiles, about
FEET = 0.42        # the character's feet are so many of its half lengths under the middle of the picture
_CLASS = {}


def _class(r, g, b):
    """1: the ring's blue, 2: white, 0: neither. In the shade both are darker."""
    if b > 120 and r < 0.45 * b and 0.32 * b < g < 0.62 * b:
        return 1
    return 2 if min(r, g, b) > 165 and max(r, g, b) - min(r, g, b) < 26 else 0


_TABLE = bytes(_class(8 * r + 4, 8 * g + 4, 8 * b + 4) for r in range(32) for g in range(32) for b in range(32))


def _on_wood(frame, x, y, long, broad):
    """Whether the platform's brown wood lies round it, as far as nothing else is in front."""
    brown = pale = seen = 0
    for n in range(24):
        for out in (1.12, 1.25):
            px = int(x + out * long * math.cos(n * math.pi / 12))
            py = int(y + out * broad * math.sin(n * math.pi / 12))
            if 0.14 * frame.width < px < frame.width and 0.3 * frame.height < py < 0.86 * frame.height:
                at, seen = (py * frame.width + px) * 4, seen + 1
                b, g, r = frame.bgra[at:at + 3]
                brown += 60 < r < 200 and 1.2 * g < r < 1.9 * g and 1.15 * b < g < 2.2 * b
                pale += b > 150 and r > 0.6 * b and r <= g + 8 and b >= g - 4
    return seen > 5 and brown >= max(WOOD * seen, 1.5 * pale)


def _from_its_tip(rows, p):
    """The whole oval by its right end and its upper edge, for a circle whose left part doesn't show."""
    ends = []
    for y, row in rows:
        if p[8] <= y < p[9]:
            at = max((n for n in range(p[6], p[7]) if row[n]), default=-1)
            ends.append((at, y))
    right = max(ends)[0]
    tips = [y for at, y in ends if at >= right - 1]
    tip = sum(tips) / len(tips)
    long = max(1.0, tip - p[8]) / TIP[0]
    return right - long, tip + TIP[1] * long, long, SLIM * long


def circle_in(frame):
    """(right, ahead) in tiles from the character to the middle of the cannon's circle, about, or None when it doesn't show."""
    if frame is None:
        return None
    W, H, data = frame.width, frame.height, frame.bgra
    left, rows = int(0.14 * W), []  # beside the pinned quests
    for y in range(int(0.3 * H), int(0.86 * H), STEP):
        row = data[(y * W + left) * 4:(y + 1) * W * 4]
        rows.append((y // STEP, bytes([_TABLE[r >> 3 << 10 | g >> 3 << 5 | b >> 3] for b, g, r in
                                       zip(row[::4 * STEP], row[1::4 * STEP], row[2::4 * STEP])])))
    both, only_blue = bytes(v > 0 for v in range(256)), bytes(v == 1 for v in range(256))
    best, edge = None, False
    for p in _patches([(y, row.translate(both)) for y, row in rows], 1):
        if not (EDGE if p[6] == 0 else ACROSS)[0] * W <= (p[7] - p[6]) * STEP <= ACROSS[1] * W:
            continue
        x, y, long, broad, cos, _sin = _oval(p)
        blue = sum(row.translate(only_blue).count(1, p[6], p[7]) for at, row in rows if p[8] <= at < p[9])
        full = p[0] / (math.pi * long * broad)
        if p[6] == 0 and p[7] * STEP < EDGE[1] * W and blue > 0.2 * p[0] and full > 0.6 and y > 0.42 * H / STEP:
            edge = edge or _on_wood(frame, left + p[7] * STEP / 2, y * STEP, p[7] * STEP / 2, 1.2 * broad * STEP)
        if not (BLUE * p[0] <= blue <= (1 - WHITE) * p[0] and full > 0.55 and 0.25 < broad / long < 0.75 and abs(cos) > 0.8):
            if not (p[6] == 0 and 0.2 * p[0] < blue < (1 - WHITE) * p[0] and full > 0.6):
                continue
            x, y, long, broad = _from_its_tip(rows, p)  # its left part is behind the list of quests
            if not CUT[0] * W <= long * STEP <= CUT[1] * W:
                continue
        if (best is None or p[0] > best[0]) and _on_wood(frame, left + x * STEP, y * STEP, long * STEP, broad * STEP):
            best = p[0], left + x * STEP, y * STEP, long * STEP, broad * STEP
    if best is None:
        return (-1.7 * RADIUS, 0.0) if edge else None  # most of it is behind the list of quests
    _n, x, y, long, broad = best
    return RADIUS * (x - W / 2) / long, RADIUS * (H / 2 + FEET * long - y) / broad


def beside_ramp(frame):
    """Whether the side of the cannon's ramp fills the left of the picture: the character is on the ground beside it, on the
    hives' side (filmed on 2026-12-31). Left of the character and right of the pinned quests, brown wood in light and shade."""
    if frame is None:
        return False
    wood = seen = 0
    for i in range(18):
        for j in range(12):
            r, g, b = frame.pixel(int(frame.width * (0.155 + 0.0155 * j)), int(frame.height * (0.29 + 0.0286 * i)))
            seen += 1
            wood += 30 <= r <= 125 and 1.1 * g < r < 1.6 * g and 1.2 * b < g < 2 * b and r - b >= 15
    return wood >= SIDE * seen
