"""Colours, fonts and the small Tkinter widgets the tracker's pages are built from.
"""

import hashlib
import math
import tkinter as tk
from tkinter import ttk

from bss.paths import ICON_DIR, ICON_SIZES
from bss.tracker.planning import ICON_NAMES, ITEM_COLORS


# ================================================================ look: the hive palette

COMB = "#21160b"        # sidebar, deepest comb
BG = "#2b1d10"          # page
WAX = "#3b2915"         # raised surfaces
WAX_HI = "#4b351b"      # hover
EDGE = "#5e4524"        # dividers (decorative)
LINE = "#9a7845"        # input borders and empty cell walls: 3:1 or more on every surface
FIELD = "#1a1108"       # text boxes
CREAM = "#fff1d6"       # text
MUTED = "#d0b88f"       # secondary text
FAINT = "#9c8560"       # hints
HONEY = "#ffb81c"
HONEY_HI = "#ffcf5c"
HONEY_DIM = "#5b400f"
POLLEN = "#7cc4ff"      # links and keyboard focus
BERRY = "#ff7a85"       # short
LEAF = "#93dc78"        # done
TONE = {"good": LEAF, "bad": BERRY, "muted": MUTED}

HEAD_FAMILY = "Segoe UI"
BODY_FAMILY = "Segoe UI"


def H(size, weight="bold"):
    return (HEAD_FAMILY, size, weight)


def B(size=10, weight="normal"):
    return (BODY_FAMILY, size, weight)


def _rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def shade(color, amount):
    r, g, b = _rgb(color)
    if amount < 0:
        r, g, b = (int(v * (1 + amount)) for v in (r, g, b))
    else:
        r, g, b = (int(v + (255 - v) * amount) for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def item_color(name):
    if name in ITEM_COLORS:
        return ITEM_COLORS[name]
    palette = ["#60a5fa", "#f472b6", "#34d399", "#fbbf24", "#a78bfa", "#f87171"]
    return palette[int(hashlib.md5(name.encode()).hexdigest(), 16) % len(palette)]


def initials(name):
    words = name.split()
    return (words[0][0] + words[1][0]).upper() if len(words) > 1 else name[:2].title()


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


def draw_badge(canvas, cx, cy, r, name, tags=()):
    """Stand-in picture: a coloured hexagon with the item's initials."""
    color = item_color(name)
    canvas.create_polygon(hex_points(cx, cy, r), fill=color, outline=shade(color, -0.35),
                          width=max(1, int(r // 8)), tags=tags)
    red, green, blue = _rgb(color)
    ink = "#1a1a1a" if (0.299 * red + 0.587 * green + 0.114 * blue) > 150 else "#ffffff"
    canvas.create_text(cx, cy, text=initials(name), fill=ink, font=B(max(7, int(r * 0.62)), "bold"), tags=tags)


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def set_bg(widget, color):
    for w in walk(widget):
        if isinstance(w, (tk.Frame, tk.Label, tk.Canvas)) and not getattr(w, "keep_bg", False):
            w.configure(bg=color)


def _inside(widget, other):
    if other is None:
        return False
    a, b = str(widget), str(other)
    return b == a or b.startswith(a + ".")


def clickable(widget, command, normal, hover):
    """Make a whole row clickable, with a hover colour, and reachable with Tab + Enter."""
    top = widget.winfo_toplevel()
    for w in walk(widget):
        if isinstance(w, (tk.Entry, tk.Spinbox)):
            continue
        w.bind("<Button-1>", lambda e: top.after_idle(command))
        try:
            w.configure(cursor="hand2")
        except tk.TclError:
            pass

    def leave(_e):
        if widget.winfo_exists() and not _inside(widget, widget.winfo_containing(*widget.winfo_pointerxy())):
            set_bg(widget, normal)

    widget.configure(takefocus=1, highlightthickness=2, highlightbackground=normal, highlightcolor=POLLEN)
    widget.bind("<Enter>", lambda e: set_bg(widget, hover))
    widget.bind("<Leave>", leave)
    widget.bind("<Return>", lambda e: top.after_idle(command))
    widget.bind("<space>", lambda e: top.after_idle(command))
    widget.bind("<FocusIn>", lambda e: set_bg(widget, hover))
    widget.bind("<FocusOut>", lambda e: set_bg(widget, normal))


class Btn(tk.Label):
    """Flat button that can be reached with Tab and pressed with Enter or Space."""

    STYLES = {
        "primary": (HONEY, COMB, HONEY_HI),
        "secondary": (WAX, CREAM, WAX_HI),
        "quiet": (None, POLLEN, None),
    }

    def __init__(self, parent, text, command, kind="secondary", bg=BG, font=None, padx=16, pady=8):
        base, fg, hover = self.STYLES[kind]
        base = base or bg
        hover = hover or bg
        if kind == "quiet":
            padx, pady = 2, 2
        super().__init__(parent, text=text, bg=base, fg=fg, font=font or B(10, "bold"), padx=padx, pady=pady,
                         cursor="hand2", takefocus=1, highlightthickness=2, highlightbackground=bg,
                         highlightcolor=POLLEN)
        self.keep_bg = True
        self.base, self.hover, self.command, self.kind = base, hover, command, kind
        self.bind("<Button-1>", lambda e: self.invoke())
        self.bind("<Return>", lambda e: self.invoke())
        self.bind("<space>", lambda e: self.invoke())
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))

    def _hover(self, on):
        self.configure(bg=self.hover if on else self.base)
        if self.kind == "quiet":
            self.configure(font=B(10, "bold underline") if on else B(10, "bold"))

    def invoke(self):
        self.winfo_toplevel().after_idle(self.command)


class Bar(tk.Canvas):
    """Thin rounded progress bar that stretches with its container."""

    def __init__(self, parent, height=6, bg=BG, track=EDGE, width=120):
        super().__init__(parent, height=height, width=width, bg=bg, highlightthickness=0, bd=0)
        self.h, self.track, self.frac, self.color = height, track, 0.0, HONEY
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, frac, color):
        self.frac, self.color = max(0.0, min(1.0, frac)), color
        self.redraw()

    def redraw(self):
        self.delete("all")
        w = max(self.winfo_width(), int(self["width"]))
        r = self.h / 2
        self.create_line(r, r, w - r, r, fill=self.track, width=self.h, capstyle="round")
        if self.frac > 0:
            self.create_line(r, r, r + (w - 2 * r) * self.frac, r, fill=self.color, width=self.h, capstyle="round")


class ScrollFrame(tk.Frame):
    """Vertically scrolling area; put content in .inner.

    The content frame is moved as one piece (place) rather than drawn on a Canvas, so text and pictures
    don't smear while scrolling. Mouse-wheel notches glide; trackpad swipes scroll by the pixel.
    """

    NOTCH = 90  # pixels per mouse-wheel notch

    def __init__(self, parent, bg=BG):
        super().__init__(parent, bg=bg)
        self.view = tk.Frame(self, bg=bg)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self._scrollbar, style="Hive.Vertical.TScrollbar")
        self.inner = tk.Frame(self.view, bg=bg)
        self.inner.place(x=0, y=0, relwidth=1)
        self.view.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")
        self.offset, self.target, self._anim = 0.0, 0.0, None
        self._pending, self._flush_job = 0.0, None
        self.inner.bind("<Configure>", lambda e: self._move(self.offset))
        self.view.bind("<Configure>", lambda e: self._move(self.offset))

    def _limit(self):
        return max(0, self.inner.winfo_height() - self.view.winfo_height())

    def _move(self, offset):
        limit = self._limit()
        new = min(max(0.0, offset), limit)
        self.offset = new
        self.inner.place_configure(y=-round(self.offset))
        total = max(1, self.inner.winfo_height())
        self.vsb.set(self.offset / total, min(1.0, (self.offset + self.view.winfo_height()) / total))
        return limit

    _painting = False

    def _paint_now(self):
        """Finish drawing this frame before the next move.

        update_idletasks alone leaves Windows' repaint requests waiting, so the next move would copy a
        half-drawn picture (rows shown twice, stretched text). update() handles those too; the flag stops a
        scroll event that arrives meanwhile from starting a second, nested update.
        """
        if ScrollFrame._painting:
            return
        ScrollFrame._painting = True
        try:
            self.update()
        except tk.TclError:
            pass  # the window closed meanwhile
        finally:
            ScrollFrame._painting = False

    def _stop(self):
        if self._anim:
            self.after_cancel(self._anim)
            self._anim = None

    def _glide_to(self, target):
        """Ease towards target over a few frames (mouse-wheel notches, scrollbar arrows, Page keys)."""
        self.target = min(max(0.0, target), self._limit())
        if not self._anim:
            self._glide()

    def _glide(self):
        step = (self.target - self.offset) * 0.35
        if abs(self.target - self.offset) < 1.5:
            self._move(self.target)
            self._anim = None
            return
        self._move(self.offset + step)
        self._paint_now()
        self._anim = self.after(12, self._glide)

    def _scrollbar(self, action, amount, unit=None):
        total = max(1, self.inner.winfo_height())
        if action == "moveto":
            self._stop()
            self._move(float(amount) * total)
        elif action == "scroll":
            step = self.NOTCH / 2 if unit == "units" else self.view.winfo_height() * 0.9
            self._glide_to((self.target if self._anim else self.offset) + int(amount) * step)

    def scroll(self, event):
        if self._limit() <= 0:
            return
        delta = event.delta
        if delta and delta % 120 == 0:  # mouse wheel: whole notches
            self._glide_to((self.target if self._anim else self.offset) - delta / 120 * self.NOTCH)
        else:  # trackpad: many small amounts; gather them and move once per frame
            self._stop()
            self._pending -= delta * self.NOTCH / 120
            if not self._flush_job:
                self._flush_job = self.after(8, self._flush)

    def _flush(self):
        self._flush_job = None
        if self._pending:
            self._move(self.offset + self._pending)
            self._pending = 0.0
            self._paint_now()

    def yview_moveto(self, fraction):
        self._stop()
        self.update_idletasks()
        self._move(fraction * max(1, self.inner.winfo_height()))

    def scroll_to(self, widget):
        self.update_idletasks()
        y = widget.winfo_rooty() - self.inner.winfo_rooty()
        self._stop()
        self._move(y - 60)


class Tip:
    """Small hover note."""

    def __init__(self, root):
        self.root, self.win = root, None

    def show(self, text):
        self.hide()
        x, y = self.root.winfo_pointerxy()
        self.win = w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        tk.Label(w, text=text, bg=CREAM, fg=COMB, font=B(9), padx=10, pady=6, justify="left").pack()
        w.geometry(f"+{x + 14}+{y + 18}")

    def hide(self):
        if self.win is not None:
            self.win.destroy()
            self.win = None


class Icons:
    """Item pictures from bss_icons/, loaded once per size."""

    def __init__(self, root):
        self.root, self.cache = root, {}

    @staticmethod
    def path(name, size):
        return ICON_DIR / f"{name.replace(' ', '_')}_{size}.png"

    def get(self, name, size):
        key = (name, size)
        if key not in self.cache:
            img = None
            files = [s for s in ICON_SIZES if self.path(name, s).exists()]
            if files:
                pick = min((s for s in files if s >= size), default=max(files))
                try:
                    img = tk.PhotoImage(master=self.root, file=str(self.path(name, pick)))
                    biggest = max(img.width(), img.height())
                    if biggest > size * 1.25:
                        img = img.subsample(max(1, round(biggest / size)))
                except tk.TclError:
                    img = None
            self.cache[key] = img
        return self.cache[key]

    def available(self):
        return sum(1 for n in ICON_NAMES if any(self.path(n, s).exists() for s in ICON_SIZES))

    def save_picture(self, name, source):
        """Store a PNG/GIF the user picked as this item's picture, in all sizes."""
        src = tk.PhotoImage(master=self.root, file=str(source))
        biggest = max(src.width(), src.height())
        ICON_DIR.mkdir(exist_ok=True)
        for s in ICON_SIZES:
            if biggest > s:
                img = src.subsample(math.ceil(biggest / s))
            elif biggest < s:
                img = src.zoom(max(1, s // biggest))
            else:
                img = src
            img.write(str(self.path(name, s)), format="png")
        self.cache.clear()
