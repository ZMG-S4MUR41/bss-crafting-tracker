"""The look: colours, type and smooth shapes. Everything on screen takes its colours and fonts from here.

The fields at night: an almost black page, honey as the only warm light on it, and the game's own pollen colours
where they mean something. Honey is for what you collected, what is chosen and the one main action on a page;
never for decoration. The honeycomb is the one bold thing, everything round it stays quiet.

Tk draws corners and slanted lines with jagged edges, so shapes are computed here with soft edges and handed over
as small pictures (PNG with transparency). They are kept, so each is made once.
"""

import ctypes
import math
import struct
import tkinter as tk
import tkinter.font as tkfont
import zlib

# ---------------------------------------------------------------- colours (contrast on BG and WAX is 4.5:1 or more)

COMB = "#070a0b"        # sidebar and top of the window
BG = "#0f1416"          # page
WAX = "#192023"         # cards, raised surfaces
WAX_HI = "#273135"      # hover, chosen row
EDGE = "#2b363a"        # dividers, empty bar
LINE = "#74898f"        # borders you can type or click in: 3:1 on every surface
FIELD = "#070a0b"       # text boxes
CREAM = "#f4f8f1"       # text
MUTED = "#b4c1c3"       # secondary text
FAINT = "#8b9a9d"       # hints
HONEY = "#ffc02e"
HONEY_HI = "#ffd468"
HONEY_DIM = "#3f3413"   # a surface with honey behind it: a chosen tab or chip
INK = "#14181a"         # text on honey
POLLEN = "#86ccff"      # links, keyboard focus, blue pollen
BERRY = "#ff9298"       # short, not enough, an error
BERRY_RED = "#f0616b"   # red pollen
LEAF = "#97e08c"        # done, enough
TONE = {"good": LEAF, "bad": BERRY, "muted": MUTED}

# ---------------------------------------------------------------- type

# The first of each that is installed (setup_fonts). Montserrat is what Roblox's own lettering looks like most; without
# it headings are in Bahnschrift, which every Windows 10 and 11 has
HEADS = ("Montserrat SemiBold", "Bahnschrift SemiBold", "Bahnschrift", "Segoe UI Semibold")
BODIES = ("Segoe UI Variable Text", "Segoe UI")
STRONGS = ("Segoe UI Variable Text Semibold", "Segoe UI Semibold")
HEAD_FAMILY = "Bahnschrift SemiBold"   # headings and every number that matters
BODY_FAMILY = "Segoe UI"
STRONG_FAMILY = "Segoe UI Semibold"
ICON_FAMILY = "Segoe Fluent Icons"
RADIUS = 10             # cards; buttons and boxes 7; pills are round
PAGE_PAD = 36           # left and right of a page
PAGE_WIDTH = 1180       # content gets no wider than this

# Glyphs of Segoe Fluent Icons (Windows 11) and Segoe MDL2 Assets (Windows 10)
GLYPH = {
    "goals": "\ue7c1", "inventory": "\ue7b8", "quests": "\ue73a", "plan": "\ue8fd", "recipes": "\ue82d",
    "scan": "\ue722", "macro": "\ue768", "hive": "\u2b22", "back": "\ue72b", "forward": "\ue72a", "search": "\ue721", "check": "\ue73e",
    "close": "\ue711", "add": "\ue710", "minus": "\ue738", "up": "\ue70e", "down": "\ue70d", "right": "\ue76c",
    "left": "\ue76b", "stop": "\ue71a", "play": "\ue768", "clock": "\ue823", "warning": "\ue7ba", "info": "\ue946",
    "edit": "\ue70f", "delete": "\ue74d", "settings": "\ue713", "folder": "\ue8b7", "picture": "\ueb9f",
    "refresh": "\ue72c", "more": "\ue712", "shop": "\ue7bf", "star": "\ue734", "lock": "\ue72e",
}


def H(size, weight="normal"):
    """Headings and numbers. The family is semi-bold already; "bold" makes it heavier."""
    return (HEAD_FAMILY, size, weight)


def B(size=10, weight="normal"):
    return (BODY_FAMILY, size, weight)


def S(size=10):
    """Body text with more weight: names, buttons."""
    return (STRONG_FAMILY, size, "normal")


def G(size=11):
    """Icon glyphs: text=GLYPH["search"], font=G(11)."""
    return (ICON_FAMILY, size, "normal")


def setup_fonts(root):
    """Fall back where a family isn't installed. H, B, S and G read the names from this module."""
    global HEAD_FAMILY, BODY_FAMILY, STRONG_FAMILY, ICON_FAMILY
    families = set(tkfont.families(root))
    HEAD_FAMILY, BODY_FAMILY, STRONG_FAMILY = (next((f for f in some if f in families), "Segoe UI")
                                               for some in (HEADS, BODIES, STRONGS))
    ICON_FAMILY = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in families), "Segoe UI Symbol")


def measure(widget, text, font):
    """Width of a text in pixels."""
    return _font(widget, font).measure(text)


def line_height(widget, font):
    return _font(widget, font).metrics("linespace")


def _font(widget, font):
    root = widget._root()
    kept = root.__dict__.setdefault("_kept_fonts", {})
    if font not in kept:
        kept[font] = tkfont.Font(root=root, font=font)
    return kept[font]


# ---------------------------------------------------------------- colour helpers

def rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def shade(color, amount):
    """Darker (amount below 0) or lighter, up to black or white at -1 and 1."""
    if amount < 0:
        r, g, b = (int(v * (1 + amount)) for v in rgb(color))
    else:
        r, g, b = (int(v + (255 - v) * amount) for v in rgb(color))
    return f"#{r:02x}{g:02x}{b:02x}"


def mix(a, b, share):
    """a with a share (0 to 1) of b in it."""
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in zip(rgb(a), rgb(b)))


# ---------------------------------------------------------------- shapes with soft edges

def hex_points(cx, cy, r):
    pts = []
    for i in range(6):
        a = math.radians(60 * i - 90)  # pointy top, like a honeycomb row
        pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


def clip_below(pts, level):
    """Part of a convex polygon below a horizontal line (screen y >= level)."""
    p = [(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
    out = []
    for i, a in enumerate(p):
        b = p[(i + 1) % len(p)]
        a_in, b_in = a[1] >= level, b[1] >= level
        if a_in:
            out.append(a)
        if a_in != b_in:
            t = (level - a[1]) / (b[1] - a[1])
            out.append((a[0] + t * (b[0] - a[0]), level))
    return [c for xy in out for c in xy]


def round_points(x0, y0, x1, y1, r):
    """A rectangle with round corners, as a polygon."""
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    if r < 0.5:
        return [x0, y0, x1, y0, x1, y1, x0, y1]
    pts, n = [], max(3, int(r))
    for cx, cy, start in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        for k in range(n + 1):
            a = math.radians(start + 90 * k / n)
            pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


def _cover(pts, w, h, fine=4):
    """How much of each pixel a convex polygon covers. For every row (a, b, [(x, share)]): the pixels from a up to b
    are covered whole, the listed ones partly."""
    p = [(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
    edges = [(a, b) if a[1] < b[1] else (b, a) for a, b in zip(p, p[1:] + p[:1]) if a[1] != b[1]]
    rows = []
    for y in range(h):
        spans = []
        for s in range(fine):
            at = y + (s + 0.5) / fine
            xs = [a[0] + (at - a[1]) / (b[1] - a[1]) * (b[0] - a[0]) for a, b in edges if a[1] <= at < b[1]]
            if len(xs) > 1:
                x0, x1 = max(0.0, min(xs)), min(float(w), max(xs))
                if x1 > x0:
                    spans.append((x0, x1))
        if not spans:
            rows.append((0, 0, ()))
            continue
        first, last = int(min(x0 for x0, _ in spans)), min(w, math.ceil(max(x1 for _, x1 in spans)))
        a, b = math.ceil(max(x0 for x0, _ in spans)), int(min(x1 for _, x1 in spans))
        if len(spans) < fine or b <= a:
            a = b = last
        some = [(x, sum(max(0.0, min(x1, x + 1) - max(x0, x)) for x0, x1 in spans) / fine)
                for x in (*range(first, min(a, last)), *range(b, last))]
        rows.append((a, b, some))
    return rows


def _picture(root, w, h, rows):
    """A PhotoImage from rows of RGBA bytes."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows), 1)) + chunk(b"IEND", b""))
    return tk.PhotoImage(master=root, data=png)


def _paint(w, h, layers):
    """RGBA rows of polygons on top of each other: layers are (points, colour)."""
    colour = [[(0.0, 0.0, 0.0)] * w for _ in range(h)]
    alpha = [[0.0] * w for _ in range(h)]
    for pts, fill in layers:
        full = r, g, b = tuple(float(v) for v in rgb(fill))
        for (i, j, some), crow, arow in zip(_cover(pts, w, h), colour, alpha):
            crow[i:j] = [full] * (j - i)
            arow[i:j] = [1.0] * (j - i)
            for x, c in some:
                if c <= 0:
                    continue
                a = c + arow[x] * (1 - c)
                old, keep = crow[x], arow[x] * (1 - c) / a
                crow[x] = (r + (old[0] - r) * keep, g + (old[1] - g) * keep, b + (old[2] - b) * keep)
                arow[x] = a
    out = []
    for crow, arow in zip(colour, alpha):
        row = bytearray()
        for (r, g, b), a in zip(crow, arow):
            row += bytes((int(r + .5), int(g + .5), int(b + .5), int(a * 255 + .5)))
        out.append(bytes(row))
    return out


KEEP = 12_000_000  # bytes of pictures kept for later: about 70 buttons as wide as the page, or thousands of small ones


def kept(widget, key, make):
    """A picture made once for each window: make(root) the first time this key is asked for. The ones no widget
    shows any more go when there are too many (a button as wide as the page has one for every width)."""
    root = widget._root()
    pictures = root.__dict__.setdefault("_kept_shapes", {})
    if key in pictures:
        pictures[key] = pictures.pop(key)  # the ones asked for last stay at the end
        return pictures[key]
    pictures[key] = made = make(root)
    sizes = root.__dict__.setdefault("_kept_sizes", {})
    sizes[key] = sum(p.width() * p.height() * 4 + 1000 for p in (made if isinstance(made, tuple) else (made,)))
    root._kept_total = root.__dict__.get("_kept_total", 0) + sizes[key]
    if root._kept_total > root.__dict__.get("_kept_most", KEEP):
        _drop_unused(root, pictures, sizes)
    return made


def _drop_unused(root, pictures, sizes):
    """Forget the pictures that no widget shows, the oldest first, until half of the room is free. One that is on
    screen, or on a page that is hidden now, stays: Tk would leave an empty spot in its place."""
    for key in list(pictures)[:-1]:
        if root._kept_total <= KEEP // 2:
            break
        made = pictures[key]
        if not any(root.tk.getboolean(root.tk.call("image", "inuse", str(p)))
                   for p in (made if isinstance(made, tuple) else (made,))):
            root._kept_total -= sizes.pop(key)
            del pictures[key]
    root._kept_most = max(KEEP, root._kept_total * 3 // 2)  # most are in use: look again when there is more to find


def shapes(widget, key, w, h, layers):
    """A PhotoImage of convex polygons on top of each other: layers are ([x, y, x, y...], colour). key names it."""
    return kept(widget, (*key, w, h), lambda root: _picture(root, w, h, _paint(w, h, layers)))


def veil(widget, key, w, h, points, color, share):
    """A PhotoImage that covers a polygon so far (0 to 1) with a colour: what is under it looks dimmed."""
    return kept(widget, (*key, w, h, share), lambda root: _picture(root, w, h, [
        b"".join(row[x:x + 3] + bytes((round(row[x + 3] * share),)) for x in range(0, 4 * w, 4))
        for row in _paint(w, h, [(points, color)])]))


def round_rect(widget, w, h, radius=RADIUS, fill=WAX, outline=None, line=1, ground=None):
    """A PhotoImage of a rectangle with round corners, see-through outside. If what is behind it has one colour, say
    so (ground): it is painted into the corners, and Tk draws a picture without see-through parts much faster."""
    w, h = max(2, int(w)), max(2, int(h))
    radius = min(radius, w / 2, h / 2)
    if ground and not (ground[0] == "#" and len(ground) == 7):
        ground = None  # a name such as SystemButtonFace, in a window without colours of ours

    def make(root):
        e = min(math.ceil(radius) + 2, w // 2, h // 2)  # corner size; everything between repeats
        small_w, small_h = min(w, 2 * e + 1), min(h, 2 * e + 1)
        layers = [(round_points(0, 0, small_w, small_h, radius), outline or fill)]
        if ground:
            layers.insert(0, (round_points(0, 0, small_w, small_h, 0), ground))
        if outline:
            layers.append((round_points(line, line, small_w - line, small_h - line, max(0, radius - line)), fill))
        rows = _paint(small_w, small_h, layers)
        if small_w < w:
            rows = [r[:e * 4] + r[e * 4:e * 4 + 4] * (w - 2 * e) + r[(e + 1) * 4:] for r in rows]
        if small_h < h:
            rows = rows[:e] + [rows[e]] * (h - 2 * e) + rows[e + 1:]
        return _picture(root, w, h, rows)
    return kept(widget, ("round", w, h, radius, fill, outline, line, ground), make)


def corners(widget, radius, fill, outline=None, line=1):
    """The four corners (nw, ne, sw, se) of a round rectangle, for surfaces that stretch."""
    size = math.ceil(radius) + 1

    def make(root):
        whole = 2 * size
        layers = [(round_points(0, 0, whole, whole, radius), outline or fill)]
        if outline:
            layers.append((round_points(line, line, whole - line, whole - line, max(0, radius - line)), fill))
        rows = _paint(whole, whole, layers)
        return tuple(_picture(root, size, size, [r[a * 4:(a + size) * 4] for r in rows[b:b + size]])
                     for b in (0, size) for a in (0, size))
    return size, kept(widget, ("corners", radius, fill, outline, line), make)


def hexagon(widget, r, fill=WAX, outline=None, line=2, level=0.0, liquid=HONEY, surface=None):
    """A PhotoImage of a pointy hexagon of radius r (2r high, about 1.73r wide), filled up to level (0 to 1) with
    liquid; surface is the colour of a thin bright line on top of it."""
    level = round(max(0.0, min(1.0, level)), 2)

    def make(root):
        w, h = math.ceil(math.sqrt(3) * r) + 1, math.ceil(2 * r) + 1
        cx, cy = w / 2, h / 2
        inside = r - line * 1.1547 if outline else r
        layers = [(hex_points(cx, cy, r), outline or fill)]
        if outline:
            layers.append((hex_points(cx, cy, inside), fill))
        if level > 0:
            top = cy + inside - level * 2 * inside
            body = clip_below(hex_points(cx, cy, inside), top)
            if len(body) >= 6:
                layers.append((body, liquid))
                if surface and level < 1:
                    band = clip_below([v if k % 2 == 0 else -v for k, v in enumerate(body)], -(top + max(1.5, r / 22)))
                    if len(band) >= 6:
                        layers.append(([v if k % 2 == 0 else -v for k, v in enumerate(band)], surface))
        return _picture(root, w, h, _paint(w, h, layers))
    return kept(widget, ("hex", r, fill, outline, line, level, liquid, surface), make)


def round_window(window, line):
    """Windows 11: round corners and a border of this colour for a window without a title bar."""
    try:
        r, g, b = rgb(line)
        for what, value in ((33, 2), (34, r | g << 8 | b << 16)):
            v = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(window.wm_frame(), 16)), what, ctypes.byref(v), 4)
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError, tk.TclError):
        pass  # not Windows, or an older one: square ones


def tint_title_bar(root):
    """Windows 11: the window's own title bar in the sidebar's colour, so the window is one piece. Works for a
    dialog (Toplevel) too. Call it when the window is filled: it puts it on the screen."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        r, g, b = rgb(COMB)
        for what, value in ((20, 1), (35, r | g << 8 | b << 16), (36, 0x00F1F8F4)):  # dark mode, caption, its text
            v = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), what, ctypes.byref(v), 4)
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError, tk.TclError):
        pass  # not Windows, or an older one: the usual title bar
