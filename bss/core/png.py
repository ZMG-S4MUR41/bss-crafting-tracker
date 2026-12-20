"""Read PNG files into Frames using only the standard library (the other half of capture.write_png).

Handles what screenshots use: 8-bit RGB or RGBA, not interlaced, any of the five row filters.
Everything else raises ValueError with the reason.
"""

import struct
import zlib
from pathlib import Path

from bss.core.contracts import Frame

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {2: 3, 6: 4}  # colour type -> bytes a pixel (8-bit)


def _chunks(data):
    i = len(SIGNATURE)
    while i + 8 <= len(data):
        length, tag = struct.unpack(">I4s", data[i:i + 8])
        body = data[i + 8:i + 8 + length]
        if len(body) != length:
            raise ValueError("PNG is cut short")
        yield tag, body
        if tag == b"IEND":
            return
        i += 12 + length


def _add_bytes(a, b, low, high):
    """Byte-by-byte (a + b) mod 256 of two whole rows packed into Python ints (SWAR)."""
    return ((a & low) + (b & low)) ^ ((a ^ b) & high)


def _unfilter(raw, width, height, bpp):
    """Undo the per-row filters; returns the plain pixel bytes, top row first."""
    stride = width * bpp
    if len(raw) < height * (stride + 1):
        raise ValueError("PNG pixel data is shorter than its size says")
    out = bytearray(height * stride)
    low = int.from_bytes(b"\x7f" * stride, "little")
    high = int.from_bytes(b"\x80" * stride, "little")
    full = (1 << (8 * stride)) - 1
    prev = bytes(stride)
    for r in range(height):
        start = r * (stride + 1)
        kind, line = raw[start], raw[start + 1:start + 1 + stride]
        if kind == 0:  # None
            row = line
        elif kind == 1:  # Sub: running sum along the row, done as a prefix scan over whole-row ints
            v, shift = int.from_bytes(line, "little"), 8 * bpp
            while shift < 8 * stride:
                v = _add_bytes(v, (v << shift) & full, low, high)
                shift *= 2
            row = v.to_bytes(stride, "little")
        elif kind == 2:  # Up
            row = _add_bytes(int.from_bytes(line, "little"), int.from_bytes(prev, "little"),
                             low, high).to_bytes(stride, "little")
        elif kind == 3:  # Average
            row = bytearray(line)
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 255
        elif kind == 4:  # Paeth (the slow one: a plain loop, ~11 s for a 1080p RGBA image of all-Paeth rows)
            row = bytearray(line)
            for i in range(bpp):
                row[i] = (row[i] + prev[i]) & 255  # no left neighbour: the predictor is the byte above
            for i in range(bpp, stride):
                a, b, c = row[i - bpp], prev[i], prev[i - bpp]
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else (b if pb <= pc else c))) & 255
        else:
            raise ValueError(f"unknown PNG row filter {kind}")
        out[r * stride:(r + 1) * stride] = row
        prev = row
    return out


def decode_png(data):
    """PNG bytes -> Frame (BGRA, top row first)."""
    if not data.startswith(SIGNATURE):
        raise ValueError("not a PNG file")
    header, idat = None, []
    for tag, body in _chunks(data):
        if tag == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif tag == b"IDAT":
            idat.append(body)
    if header is None:
        raise ValueError("PNG has no IHDR header")
    width, height, depth, colour, _compression, _filter, interlace = header
    if depth != 8 or colour not in CHANNELS:
        raise ValueError(f"unsupported PNG: bit depth {depth}, colour type {colour} (need 8-bit RGB or RGBA)")
    if interlace:
        raise ValueError("unsupported PNG: interlaced")
    if not idat:
        raise ValueError("PNG has no pixel data")
    try:
        raw = zlib.decompress(b"".join(idat))
    except zlib.error as e:
        raise ValueError(f"PNG pixel data is damaged: {e}") from None
    bpp = CHANNELS[colour]
    px = _unfilter(raw, width, height, bpp)
    n = width * height
    bgra = bytearray(n * 4)
    bgra[0::4], bgra[1::4], bgra[2::4] = px[2::bpp], px[1::bpp], px[0::bpp]
    bgra[3::4] = px[3::4] if bpp == 4 else b"\xff" * n
    return Frame(width, height, bytes(bgra))


def load_png(path):
    """Read a PNG file (such as a bss_scans screenshot) into a Frame."""
    return decode_png(Path(path).read_bytes())
