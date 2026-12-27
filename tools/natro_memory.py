"""Make bss/data/memory_pictures.json: what the tiles of a Memory Match show.

    python tools/natro_memory.py "...\\nm_image_assets\\memorymatch\\bitmaps.ahk"

From Natro Macro (GPL-3.0, NatroTeam/NatroMacro v1.1.2, the file named above) come two pictures of each item, 10 x 10
pixels out of the middle of an open tile (the game draws it half a pixel further on in a window with an odd size), and the
eight digits of the chances that are left. Its Coconut is the same picture as its Micro-Converter, so that one is left
out. From bss_icons come the whole items, for when none of Natro's is found: a tile shows the item 50 x 50 pixels big in
its middle (27 of Natro's pictures lie in ours at that size and place, 2026-12-27), here as 10 x 10 blocks on the
colour of an empty tile.
"""

import base64
import json
import re
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bss.core.png import SIGNATURE, _chunks, _unfilter  # noqa: E402

DATA = ROOT / "bss" / "data" / "memory_match.json"
OUT = ROOT / "bss" / "data" / "memory_pictures.json"
EMPTY = (159, 115, 56)  # an open tile with nothing on it
SIZE, BLOCKS = 50, 10
CHANNELS = {0: 1, 2: 3, 3: 1, 6: 4}


def pixels(data):
    """(width, height, [(r, g, b, a)]) of a PNG, also of one with a palette or in grey."""
    if not data.startswith(SIGNATURE):
        raise ValueError("not a PNG")
    chunks, body = {}, b""
    for tag, part in _chunks(data):
        if tag == b"IDAT":
            body += part
        else:
            chunks.setdefault(tag, part)
    width, height, depth, kind = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    if depth != 8 and kind not in (0, 3):
        raise ValueError(f"{depth} bits")
    raw, n = zlib.decompress(body), CHANNELS[kind]
    stride = (width * n * depth + 7) // 8
    rows = _unfilter(raw, stride, height, 1) if depth < 8 else _unfilter(raw, width, height, n)
    out = []
    for y in range(height):
        row = rows[y * stride:(y + 1) * stride]
        for x in range(width):
            if n == 1:
                v = row[x] if depth == 8 else row[x * depth // 8] >> (8 - depth - x * depth % 8) & (1 << depth) - 1
                if kind == 3:
                    out.append((*chunks[b"PLTE"][3 * v:3 * v + 3], 255))
                else:
                    grey = v * 255 // ((1 << depth) - 1)
                    out.append((grey, grey, grey, 255))
            else:
                p = tuple(row[n * x:n * x + n])
                out.append(p if n == 4 else (*p, 255))
    return width, height, out


def blocks(width, height, px):
    """An item's picture, as big as in a tile and in its middle, as the mean colours of BLOCKS x BLOCKS squares."""
    scale, out = max(width, height) / SIZE, bytearray()
    left, top = (width - SIZE * scale) / 2, (height - SIZE * scale) / 2
    side = SIZE * scale / BLOCKS
    for row in range(BLOCKS):
        for col in range(BLOCKS):
            total, n = [0.0] * 3, 0
            for y in range(int(top + row * side), int(top + (row + 1) * side)):
                for x in range(int(left + col * side), int(left + (col + 1) * side)):
                    inside = 0 <= x < width and 0 <= y < height
                    r, g, b, a = px[y * width + x] if inside else (0, 0, 0, 0)
                    total = [t + (c * a + e * (255 - a)) / 255 for t, c, e in zip(total, (r, g, b), EMPTY)]
                    n += 1
            out += bytes(round(t / n) for t in total)
    return bytes(out)


def packed(data):
    return base64.b64encode(data).decode("ascii")


def main(source):
    text = Path(source).read_text(encoding="utf-8-sig")
    found = {name: pixels(base64.b64decode(b)) for name, b in
             re.findall(r'bitmaps\["(\w+)"\]\s*:=\s*Gdip_BitmapFromBase64\("([^"]+)"\)', text)}

    def rgb(name):
        w, h, px = found[name]
        return [w, h, packed(b"".join(bytes(p[:3]) for p in px))]
    items = {}
    for key, item in json.loads(DATA.read_text(encoding="utf-8"))["items"].items():
        one = items[key] = {}
        if item["natro"]:
            one["parts"] = [rgb(f"MM{item['natro']}{i}") for i in (1, 2)]
        if item["icon"]:
            icon = ROOT / "bss_icons" / f"{item['icon'].replace(' ', '_')}_80.png"
            one["whole"] = packed(blocks(*pixels(icon.read_bytes())))
    digits = {}
    for n in range(1, 9):  # only the digit: a line of # and . for each row, without the gold round it
        w, h, px = found[f"Chances{n}"]
        dark = [[sum(px[y * w + x][:3]) < 330 for x in range(w)] for y in range(h)]
        ys = [y for y in range(h) if any(dark[y])]
        xs = [x for x in range(w) if any(row[x] for row in dark)]
        digits[n] = ["".join(".#"[dark[y][x]] for x in range(xs[0], xs[-1] + 1)) for y in range(ys[0], ys[-1] + 1)]
    lines = [f'  "{k}": {json.dumps(v)}' for k, v in items.items()]
    rows = [f'  "{k}": {json.dumps(v)}' for k, v in digits.items()]
    note = ("Made by tools/natro_memory.py. parts: [width, height, RGB] from Natro Macro (GPL-3.0, NatroTeam/NatroMacro v1.1.2); "
            "whole: 10 x 10 mean colours of the item in bss_icons; digits: Natro's, of the chances left.")
    OUT.write_text('{\n "note": ' + json.dumps(note) + ',\n "items": {\n' + ",\n".join(lines) + '\n },\n "digits": {\n'
                   + ",\n".join(rows) + "\n }\n}\n", encoding="utf-8")
    print(f"{len(items)} items, {sum('parts' in i for i in items.values())} by Natro's pictures, "
          f"{sum('whole' in i for i in items.values())} by ours; without any: "
          f"{', '.join(k for k, i in items.items() if not i) or 'none'}")


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
