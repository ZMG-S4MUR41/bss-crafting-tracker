"""Read a grid cell's count ("x677", "110/100") by the shapes of its characters: the game writes them white with a black
outline, always in the same font and at the cell's lower right, which Windows OCR can't read when they are narrow
("x121", "110/100"). Standard library only.
"""

import json
from functools import lru_cache

from bss.paths import HERE

ACROSS, DOWN = 6, 9  # a character is compared as this many averages
SHAPES = HERE / "bss" / "data" / "count_shapes.json"
FAR = 0.11  # further off than this it is no character; two different ones are at least 0.13 apart


def _letters(frame, box):
    """The white shapes in a cell's lower part, left to right: [((x, y, w, h), brightness averages)]."""
    x0, y0, w, h = box
    top, wide, high = y0 + int(h * 0.68), w, h - int(h * 0.68)
    light = []
    for y in range(top, top + high):
        row = frame.bgra[(y * frame.width + x0) * 4:(y * frame.width + x0 + wide) * 4]
        light.append([min(p) if max(p) - min(p) < 40 else 0 for p in zip(row[0::4], row[1::4], row[2::4])])
    seen, out = set(), []
    for y in range(high):
        for x in range(wide):
            if (x, y) in seen or light[y][x] < 175:
                continue
            seen.add((x, y))
            todo, part = [(x, y)], []
            while todo:
                a, b = todo.pop()
                part.append((a, b))
                for c, d in ((a + i, b + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
                    if 0 <= c < wide and 0 <= d < high and (c, d) not in seen and light[d][c] >= 175:
                        seen.add((c, d))
                        todo.append((c, d))
            left, right = min(p[0] for p in part), max(p[0] for p in part) + 1
            up, down = min(p[1] for p in part), max(p[1] for p in part) + 1
            if left == 0 or right == wide or up == 0 or down == high:  # the plain cell round it, or its picture
                continue
            if not 0.07 * h <= down - up <= 0.27 * h or right - left > 0.2 * w:
                continue
            out.append(((left, up, right - left, down - up), _shape(light, left, up, right, down)))
    return sorted(out)


def _shape(light, left, up, right, down):
    out = []
    for j in range(DOWN):
        for i in range(ACROSS):
            total = 0
            for v in (1 / 6, 1 / 2, 5 / 6):
                for u in (1 / 6, 1 / 2, 5 / 6):
                    total += light[up + int((j + v) * (down - up) / DOWN)][left + int((i + u) * (right - left) / ACROSS)]
            out.append(round(total / 9 / 255, 2))
    return out + [(right - left) / (down - up)]


@lru_cache(maxsize=1)
def _known():
    return [(char, shape) for char, shapes in json.loads(SHAPES.read_text(encoding="utf-8")).items()
            for shape in shapes]


def _char(shape):
    """(how far off, character) of the most similar known one."""
    def off(other):
        return sum(abs(a - b) for a, b in zip(shape[:-1], other[:-1])) / (ACROSS * DOWN) + abs(shape[-1] - other[-1]) / 3
    return min((off(other), char) for char, other in _known())


def read(frame, box):
    """(count, text) of a cell, or None when it has none or a character isn't clear. "110/100" is 110 of at most 100
    in one stack: the count is the first number."""
    text, before, line = "", None, None
    for (x, y, w, h), shape in reversed(_letters(frame, box)):
        far, char = _char(shape)
        if before is None:
            if x + w < box[2] * 0.8:  # the count ends at the cell's right
                return None
        elif before[0] - (x + w) > 0.08 * box[2]:
            break  # a gap: what is further left belongs to the picture
        if far > FAR:
            break
        if char.isdigit():  # all on one line and equally high; a bright spot of the picture isn't
            if line and (abs(y - line[0]) > 1 + box[3] * 0.01 or abs(y + h - line[1]) > 1 + box[3] * 0.01):
                break
            line = line or (y, y + h)
        text, before = char + text, (x, y)
        if char == "x":
            break
    number = text[1:] if text[:1] == "x" else text.split("/")[0] if text.count("/") == 1 else ""
    if not number.isdigit() or text[:1] != "x" and not text.split("/")[1].isdigit():
        return None
    return int(number), text
