"""The parts the tracker's pages are built from. Colours, fonts and shapes come from theme.py.

    Btn        button: primary (one a page), secondary, danger, quiet (a link), ghost (an icon), tab
    Card       a surface with round corners; put things in .body; .clickable(command) makes all of it a button
    Tile       a card that is a switch, or one of several; Tiles puts them in as many columns as fit
    Entry      text box            Choice   drop-down            Stepper  a number with - and +
    Check, Switch, Radio           Segments one choice out of a few, side by side (also used as tabs)
    Pill       a small coloured note                Bar      progress
    Words      text that wraps to the space it has  ScrollFrame  a scrolling area; put things in .inner
    hint(widget, text)             a note when the pointer rests on something
    later(widget, command)         run what a click or key asks for, once that event is done with

For the wheel, the keys and Tab (see shell.py): a widget that stands beside the area it belongs to can say so with
widget.scrolls = that ScrollFrame, and one that draws many rows itself with focus_part() (see ScrollFrame.see).
"""

import hashlib
import math
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from bss.paths import EXTRA_SIZES, ICON_DIR, ICON_SIZES
from bss.tracker.planning import ICON_NAMES, ITEM_COLORS
from bss.ui import theme
from bss.ui.theme import (  # noqa: F401  (pages take these from here too)
    B, BERRY, BERRY_RED, BG, COMB, CREAM, EDGE, FAINT, FIELD, G, GLYPH, H, HONEY, HONEY_DIM, HONEY_HI, INK, LEAF, LINE, MUTED,
    PAGE_PAD, PAGE_WIDTH, POLLEN, RADIUS, S, TONE, WAX, WAX_HI, clip_below, hex_points, hexagon, mix, round_rect, shade,
)


def counted(n, what):
    """"1 item", "2 items"."""
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def item_color(name):
    if name in ITEM_COLORS:
        return ITEM_COLORS[name]
    palette = ["#60a5fa", "#f472b6", "#34d399", "#fbbf24", "#a78bfa", "#f87171"]
    return palette[int(hashlib.md5(name.encode()).hexdigest(), 16) % len(palette)]


def initials(name):
    words = name.split()
    return (words[0][0] + words[1][0]).upper() if len(words) > 1 else name[:2].title()


def draw_badge(canvas, cx, cy, r, name, tags=()):
    """Stand-in picture: a coloured hexagon with the item's initials."""
    color = item_color(name)
    canvas.create_image(cx, cy, image=hexagon(canvas, r, color, shade(color, -0.35), max(1, int(r // 8))), tags=tags)
    red, green, blue = theme.rgb(color)
    ink = "#1a1a1a" if (0.299 * red + 0.587 * green + 0.114 * blue) > 150 else "#ffffff"
    canvas.create_text(cx, cy, text=initials(name), fill=ink, font=B(max(7, int(r * 0.62)), "bold"), tags=tags)


# ---------------------------------------------------------------- walking the widget tree

def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def set_bg(widget, color):
    """Give a surface and what stands on it another colour. A Card on it keeps its own; only what shows round its
    corners changes. A widget with keep_bg = True is left alone, with everything in it."""
    if getattr(widget, "keep_bg", False):
        return
    if isinstance(widget, Card):
        widget.configure(bg=color)
        return
    if isinstance(widget, ttk.Widget):
        if hasattr(widget, "restyle"):
            widget.restyle(color)
        return
    if isinstance(widget, (tk.Checkbutton, tk.Radiobutton)):
        widget.configure(bg=color, activebackground=color, selectcolor=color, highlightbackground=color)
    elif isinstance(widget, (tk.Frame, tk.Label, tk.Canvas)):
        if str(widget.cget("highlightbackground")) == str(widget.cget("bg")):  # room for a focus ring, not showing
            widget.configure(highlightbackground=color)
        widget.configure(bg=color)
    for child in widget.winfo_children():
        set_bg(child, color)


def surface(widget):
    """The colour behind what is put in a widget."""
    try:
        return str(widget.cget("bg"))
    except tk.TclError:
        return BG


def _inside(widget, other):
    if other is None:
        return False
    a, b = str(widget), str(other)
    return b == a or b.startswith(a + ".")


def later(widget, command):
    """Run a command as soon as the event that asked for it is done with (it may destroy the widget), unless the
    window it is in has closed meanwhile: a second click on Close comes too late. A timer rather than after_idle:
    a page that is being laid out runs what is idle, and nothing should click in the middle of that."""
    top = widget.winfo_toplevel()
    widget._root().after(0, lambda: command() if top.winfo_exists() else None)


def _own_clicks(w):
    """Things in a clickable row that do something of their own."""
    return hasattr(w, "command") or "_click" in w.__dict__ or isinstance(
        w, (tk.Entry, tk.Spinbox, tk.Checkbutton, tk.Radiobutton, tk.Listbox, ttk.Widget))


def _parts(widget):
    """The widget and what is in it, except things with clicks of their own."""
    yield widget
    for child in widget.winfo_children():
        if not _own_clicks(child):
            yield from _parts(child)


def on_click(widget, command, paint):
    """Make all of a widget one button: hand pointer, Tab, Enter and Space. paint(hover, focus) shows its state.
    Call it when everything is in the widget; call it again after adding things, or for another command. Rows inside
    it that were made clickable before keep their own command."""
    state = widget.__dict__.get("_click")
    again = state is not None
    if not again:
        state = widget.__dict__["_click"] = {"hover": False, "focus": False}
    state.update(command=command, paint=paint)

    def press(_e=None):
        later(widget, lambda: state["command"]())
        return "break"

    def show(**change):
        if any(state[k] != v for k, v in change.items()):
            state.update(change)
            if widget.winfo_exists():
                state["paint"](state["hover"], state["focus"])

    def leave(_e):
        try:
            over = widget.winfo_containing(*widget.winfo_pointerxy())
        except KeyError:  # a drop-down's list
            over = None
        if widget.winfo_exists() and not _inside(widget, over):
            show(hover=False)
    for w in _parts(widget):
        w.bind("<Button-1>", lambda e: later(widget, lambda: state["command"]()))
        try:
            w.configure(cursor="hand2")
        except tk.TclError:
            pass
    widget.configure(takefocus=1)
    for key in ("<Return>", "<space>"):
        widget.bind(key, press)
    if not again:  # added to what is there, such as a hint()
        widget.bind("<Enter>", lambda e: show(hover=True), add="+")
        widget.bind("<Leave>", leave, add="+")
        widget.bind("<FocusIn>", lambda e: show(focus=True), add="+")
        widget.bind("<FocusOut>", lambda e: show(focus=False), add="+")


def clickable(widget, command, normal, hover):
    """Make a plain row clickable, with a hover colour, and reachable with Tab and Enter."""
    widget.configure(highlightthickness=2, highlightbackground=normal, highlightcolor=POLLEN)
    plain = normal == surface(widget.master)  # it has no colour of its own: what is round it may change colour too

    def paint(over, focus):
        color = hover if over or focus else surface(widget.master) if plain else normal
        set_bg(widget, color)
        widget.configure(highlightbackground=color)
    on_click(widget, command, paint)


# ---------------------------------------------------------------- surfaces

class Card(tk.Frame):
    """A surface with round corners. Put things in .body, then call .clickable(command) if it is one big button."""

    def __init__(self, parent, fill=WAX, outline=None, radius=RADIUS, padx=18, pady=14, hover=None, line=1):
        bg = surface(parent)
        self.back = None
        super().__init__(parent, bg=bg)
        self.fill, self.outline, self.radius, self.line = fill, outline, radius, line
        self.hovers = {fill: hover} if hover else {}  # the colour under the pointer, where it isn't the usual one
        self.hover = self._hover_of(fill)
        self.shown = (fill, outline, line)
        self.at = (False, False)  # the pointer is on it, it has the keyboard
        self.back = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, width=1, height=1)
        self.back.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=fill)
        self.body.pack(fill="both", expand=True, padx=max(padx, 4), pady=max(pady, 4))
        self.back.bind("<Configure>", lambda e: self._draw())

    def _draw(self):
        fill, outline, line = self.shown
        c, w, h = self.back, self.back.winfo_width(), self.back.winfo_height()
        if w < 4 or h < 4:
            return
        size, pics = theme.corners(self, self.radius, fill, outline, line)
        c.delete("all")
        c.create_rectangle(size, 0, w - size, h, fill=fill, outline="")
        c.create_rectangle(0, size, w, h - size, fill=fill, outline="")
        if outline:
            for x0, y0, x1, y1 in ((size, 0, w - size, line), (size, h - line, w - size, h),
                                   (0, size, line, h - size), (w - line, size, w, h - size)):
                c.create_rectangle(x0, y0, x1, y1, fill=outline, outline="")
        for pic, (x, y, anchor) in zip(pics, ((0, 0, "nw"), (w, 0, "ne"), (0, h, "sw"), (w, h, "se"))):
            c.create_image(x, y, image=pic, anchor=anchor)

    def _show(self, fill, outline, line):
        if (fill, outline, line) != self.shown:
            new_fill = fill != self.shown[0]
            self.shown = (fill, outline, line)
            self._draw()
            if new_fill:
                set_bg(self.body, fill)

    def _hover_of(self, fill):
        return self.hovers.get(fill) or (WAX_HI if fill == WAX else mix(fill, WAX_HI, 0.6))

    def _look(self):
        hover, focus = self.at
        self._show(self.hover if hover else self.fill, POLLEN if focus else self.outline, 2 if focus else self.line)

    def paint(self, fill=None, outline=None):
        """Another look for good (chosen, not chosen). No outline given: none. The pointer and the keyboard still
        show on it."""
        self.fill, self.outline = fill or self.fill, outline
        self.hover = self._hover_of(self.fill)
        self._look()

    def configure(self, cnf=None, **kw):
        out = super().configure(cnf, **kw)
        bg = kw.get("bg") or (cnf.get("bg") if isinstance(cnf, dict) else None)
        if bg and self.back is not None:  # its surroundings changed colour: that shows at the corners
            self.back.configure(bg=bg)
        return out

    config = configure

    def clickable(self, command):
        def paint(hover, focus):
            self.at = (hover, focus)
            self._look()
        on_click(self, command, paint)
        return self


class Words(tk.Label):
    """Text that wraps to the width it gets, at most `most` pixels. Pack it with fill="x"."""

    def __init__(self, parent, text="", font=None, fg=MUTED, bg=None, most=760, **kw):
        super().__init__(parent, text=text, font=font or B(10), fg=fg, bg=bg or surface(parent), justify="left",
                         anchor="w", wraplength=most, **kw)
        self.most = most
        self.turns, self.turned, self.wider = 0, 0.0, False
        self.bind("<Configure>", self._wrap)

    def _wrap(self, event):
        beside = 2 * sum(int(str(self.cget(k))) for k in ("bd", "highlightthickness", "padx"))
        now, width = int(str(self.cget("wraplength"))), max(80, min(self.most, event.width - beside))
        if width == now:
            return
        # Beside another text that wraps, the two can hand the same few pixels to and fro for ever. After a few
        # times wider and narrower in a row it may only get narrower, and that comes to an end.
        at = time.perf_counter()
        if at - self.turned > 0.3:
            self.turns = 0
        self.turns += (width > now) != self.wider
        self.turned, self.wider = at, width > now
        if self.turns < 12 or width < now:
            self.configure(wraplength=width)


class Pill(tk.Label):
    """A small coloured note: "Ready", "12 left". tone: good, bad, honey, blue or muted."""

    TONES = {"good": LEAF, "bad": BERRY, "honey": HONEY, "blue": POLLEN, "muted": MUTED}

    def __init__(self, parent, text, tone="muted", bg=None, font=None):
        color, font = self.TONES[tone], font or S(9)
        w, h = theme.measure(parent, text, font) + 20, theme.line_height(parent, font) + 6
        super().__init__(parent, text=text, fg=color, bg=bg or surface(parent), font=font, compound="center", bd=0,
                         padx=0, pady=0, image=round_rect(parent, w, h, h / 2, mix(WAX, color, 0.16)))


class Bar(tk.Canvas):
    """Progress bar with round ends that stretches with its container."""

    def __init__(self, parent, height=6, bg=None, track=EDGE, width=120):
        super().__init__(parent, height=height, width=width, bg=bg or surface(parent), highlightthickness=0, bd=0)
        self.h, self.track, self.frac, self.color = height, track, 0.0, HONEY
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, frac, color=HONEY):
        self.frac, self.color = max(0.0, min(1.0, frac)), color
        self.redraw()

    def redraw(self):
        self.delete("all")
        w = self.winfo_width() if self.winfo_width() > 1 else int(self["width"])  # 1: not laid out yet
        self.create_image(0, 0, image=round_rect(self, w, self.h, self.h / 2, self.track), anchor="nw")
        if self.frac > 0:
            filled = min(w, max(self.h, round(w * self.frac)))
            self.create_image(0, 0, image=round_rect(self, filled, self.h, self.h / 2, self.color), anchor="nw")


# ---------------------------------------------------------------- buttons

class Btn(tk.Label):
    """Button that can be reached with Tab and pressed with Enter or Space. A ghost button with a GLYPH and
    font=G() is an icon button; give it a tip."""

    #        fill, text, fill under the pointer, text under the pointer
    STYLES = {
        "primary": (HONEY, INK, HONEY_HI, INK),
        "secondary": (WAX_HI, CREAM, mix(WAX_HI, CREAM, 0.14), CREAM),
        "danger": (mix(WAX, BERRY, 0.18), BERRY, mix(WAX, BERRY, 0.3), BERRY),
        "quiet": (None, POLLEN, None, mix(POLLEN, "#ffffff", 0.45)),
        "ghost": (None, MUTED, WAX_HI, CREAM),
        "tab": (None, MUTED, WAX_HI, CREAM),
        "tab on": (HONEY_DIM, HONEY_HI, HONEY_DIM, HONEY_HI),
    }
    PADS = {"quiet": (4, 3), "ghost": (9, 7), "tab": (14, 6), "tab on": (14, 6)}

    def __init__(self, parent, text, command, kind="secondary", bg=None, font=None, padx=None, pady=None, tip=None,
                 radius=7):
        wide, high = self.PADS.get(kind, (16, 8))
        self.pads = (wide if padx is None else padx, high if pady is None else pady)
        self.kind, self.command, self.radius = kind, command, radius
        self.over = self.focused = False
        self.enabled, self.given, self.natural = True, 0, 0
        super().__init__(parent, text=text, bg=bg or surface(parent), font=font or S(10), cursor="hand2", takefocus=1,
                         compound="center", bd=0, padx=0, pady=0, highlightthickness=0)
        self._render()
        self.bind("<Button-1>", lambda e: self.invoke())
        self.bind("<Return>", lambda e: self.invoke())
        self.bind("<space>", lambda e: self.invoke())
        self.bind("<Enter>", lambda e: self._state(over=True))
        self.bind("<Leave>", lambda e: self._state(over=False))
        self.bind("<FocusIn>", lambda e: self._state(focused=True))
        self.bind("<FocusOut>", lambda e: self._state(focused=False))
        self.bind("<Configure>", self._stretch)
        if tip:
            hint(self, tip)

    def _state(self, **change):
        self.__dict__.update(change)
        self._render()

    def _stretch(self, event):
        """Packed with fill="x": the picture is as wide as the space it got. It never asks for more than its words
        need, so it gets narrower again with the window."""
        if event.width != self.given:
            self.given = event.width
            self._render()

    def _render(self):
        fill, fg, fill_over, fg_over = self.STYLES[self.kind]
        if self.over and self.enabled:
            fill, fg = fill_over, fg_over
        if not self.enabled:
            fill, fg = (WAX if fill else None), FAINT
        font = self._font_key()
        natural = theme.measure(self, str(self.cget("text")), font) + 2 * self.pads[0]
        if self.given == self.natural:  # not stretched: it will be as wide as its words need
            self.given = natural
        self.natural = natural
        w, h = max(2, self.given or natural), theme.line_height(self, font) + 2 * self.pads[1]
        ring = POLLEN if self.focused else None
        if fill or ring:
            behind = surface(self)
            pic = round_rect(self, w, h, self.radius, fill or behind, ring, 2, behind)
        else:
            pic = theme.kept(self, ("nothing", w, h), lambda root: tk.PhotoImage(master=root, width=w, height=h))
        super().configure(image=pic, fg=fg, width=natural)

    def _font_key(self):
        font = str(self.cget("font"))
        keys = self._root().__dict__.setdefault("_kept_font_keys", {})
        if font not in keys:
            f = tkfont.Font(root=self, font=font)
            keys[font] = (f.cget("family"), f.cget("size"), f.cget("weight"))
        return keys[font]

    def configure(self, cnf=None, **kw):
        out = super().configure(cnf, **kw)
        if {*kw, *(cnf if isinstance(cnf, dict) else ())} & {"text", "font", "bg", "background"}:
            self._render()
        return out

    config = configure

    def set_kind(self, kind):
        if kind != self.kind:
            self.kind = kind
            self._render()

    def enable(self, on=True):
        if on != self.enabled:
            self.enabled = on
            super().configure(cursor="hand2" if on else "", takefocus=1 if on else 0)
            self._render()

    def invoke(self):
        if self.enabled:
            later(self, lambda: self.command())


class Segments(tk.Frame):
    """One choice out of a few, side by side: options are (value, text). command(value) when another is picked.
    Left and Right move between them."""

    def __init__(self, parent, options, value, command, bg=None, font=None):
        super().__init__(parent, bg=bg or surface(parent))
        self.value, self.tell, self.buttons = value, command, {}
        for v, text in options:
            b = Btn(self, text, lambda v=v: self.pick(v), "tab on" if v == value else "tab", font=font)
            b.pack(side="left", padx=(0, 4))
            b.bind("<Left>", lambda e: self._step(-1))
            b.bind("<Right>", lambda e: self._step(1))
            self.buttons[v] = b

    def pick(self, value, tell=True):
        if value == self.value:
            return
        self.value = value
        for v, b in self.buttons.items() if self.winfo_exists() else ():  # its page can be built anew after the click
            b.set_kind("tab on" if v == value else "tab")
        if tell:
            self.tell(value)

    def _step(self, d):
        values = list(self.buttons)
        v = values[(values.index(self.value) + d) % len(values)]
        self.buttons[v].focus_set()
        self.pick(v)


# ---------------------------------------------------------------- things to fill in

def _field_style(widget, kind, bg):
    """The ttk style of a round text box on this colour, made the first time it is needed. The border
    is a picture that ttk stretches from its middle, with the colour behind it in its corners: see-through ones take
    twice as long to draw."""
    root = widget._root()
    base = f"{bg[1:]}.Hive"
    name = f"{base}.{kind}"
    done = root.__dict__.setdefault("_kept_styles", set())
    if name in done:
        return name
    style = ttk.Style(root)
    if "elements" not in done:
        done.add("elements")
        style.theme_use("clam")
    if base not in done:
        done.add(base)
        # Large enough to need no repeating: ttk fills the middle with copies of it, and many small ones are slow
        pics = {k: round_rect(widget, 640, 56, 7, FIELD, c, w, bg) for k, c, w in (
            ("plain", mix(EDGE, LINE, 0.5), 1), ("over", LINE, 1), ("focus", HONEY, 2), ("bad", BERRY, 2))}
        style.element_create(f"{base}.field", "image", pics["plain"], ("invalid", pics["bad"]),
                             ("focus", pics["focus"]), ("active", pics["over"]), border=9, padding=0, width=20,
                             height=20, sticky="nsew")
    inside = [("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]
    for style_name, fg in ((name, CREAM), (f"Hint.{name}", FAINT)):
        style.layout(style_name, [(f"{base}.field", {"sticky": "nsew", "children": inside})])
        style.configure(style_name, background=bg, foreground=fg, insertcolor=HONEY, insertwidth=2, padding=(10, 7),
                        selectbackground=HONEY_DIM, selectforeground=CREAM, borderwidth=0, relief="flat")
        style.map(style_name, foreground=[("disabled", FAINT)], background=[])
    done.add(name)
    return name


class Entry(ttk.Entry):
    """Text box. .bad(True) shows that what is typed can't be right; .hint(text) shows a grey hint while empty.
    .text() and .get() are what was typed, never the hint."""

    asked = 0.0  # when the program put the keyboard in it

    def __init__(self, parent, width=14, justify="left", font=None, bg=None, **kw):
        self.on = bg or surface(parent)
        super().__init__(parent, width=width, justify=justify, font=font or B(11),
                         style=_field_style(parent, "TEntry", self.on), **kw)
        self.showing_hint, self.hint_text = False, None

    def restyle(self, bg):
        self.on = bg
        name = _field_style(self, "TEntry", bg)
        self.configure(style=f"Hint.{name}" if self.showing_hint else name)

    def bad(self, on=True):
        self.state(["invalid" if on else "!invalid"])

    def hint(self, text):
        if self.hint_text is None:
            self.bind("<FocusIn>", lambda e: self._hide_hint(), add="+")
            self.bind("<FocusOut>", lambda e: self._show_hint(), add="+")
        self._hide_hint()
        self.hint_text = text
        self._show_hint()

    def _show_hint(self):
        if self.hint_text and not self.showing_hint and not super().get():
            super().insert(0, self.hint_text)
            self.showing_hint = True
            self.restyle(self.on)

    def _hide_hint(self):
        if self.showing_hint:
            super().delete(0, "end")
            self.showing_hint = False
            self.restyle(self.on)

    def get(self):
        return "" if self.showing_hint else super().get()

    def insert(self, index, string):
        self._hide_hint()
        super().insert(index, string)

    def delete(self, first, last=None):
        if not self.showing_hint:
            super().delete(first, last)

    def text(self):
        return self.get().strip()

    def clear(self):
        self.delete(0, "end")
        try:
            focused = self.focus_get() is self
        except KeyError:  # the focus is in a drop-down's list
            focused = False
        if not focused:
            self._show_hint()

    def focus_set(self):
        self.asked = time.perf_counter()
        super().focus_set()

    focus = focus_set


def elided(widget, text, font, most):
    """The text, cut short with an ellipsis where it is wider than this."""
    if theme.measure(widget, text, font) <= most:
        return text
    while text and theme.measure(widget, text + "\u2026", font) > most:
        text = text[:-1]
    return text.rstrip() + "\u2026"


class Choice(tk.Canvas):
    """Drop-down with fixed choices. command(value) when one is picked. pictures(value): a picture of 20 pixels to show
    beside it, or None. group(value): the heading it stands under in the list, or None; the values have to be in that
    order. The wheel scrolls the page, it never changes the choice."""

    HIGH, SIDE, ARROW = 36, 12, 30
    PICTURE = 30  # the room of a picture, with the space behind it

    def __init__(self, parent, values, value, command, width=16, bg=None, font=None, pictures=None, group=None):
        self.values, self.command, self.words, self.pictures = list(values), command, font or B(11), pictures
        self.group = group or (lambda _value: None)
        self.pictured = bool(pictures) and any(pictures(v) for v in self.values)
        self.wide = (width * theme.measure(parent, "0", self.words) + self.SIDE + self.ARROW
                     + (self.PICTURE if self.pictured else 0))
        self.over = self.focused = self.wrong = False
        self.listing = None
        super().__init__(parent, width=self.wide, height=self.HIGH, bg=bg or surface(parent), highlightthickness=0, bd=0,
                         takefocus=1, cursor="hand2")
        self.var = tk.StringVar(master=parent, value=value)
        self.var.trace_add("write", lambda *_: self.winfo_exists() and self._draw())
        self.bind("<Button-1>", lambda e: self.open())
        for key in ("<Return>", "<space>", "<Down>"):
            self.bind(key, lambda e: (self.open(), "break")[1])
        self.bind("<Enter>", lambda e: self._state(over=True))
        self.bind("<Leave>", lambda e: self._state(over=False))
        self.bind("<FocusIn>", lambda e: self._state(focused=True))
        self.bind("<FocusOut>", lambda e: self._state(focused=False))
        self.bind("<<Chosen>>", lambda e: self.command(self.get()))
        self._draw()

    def get(self):
        return self.var.get()

    def set(self, value):
        self.var.set(value)

    def cget(self, key):
        return tuple(self.values) if key == "values" else super().cget(key)

    def bad(self, on=True):
        """Show that this choice can't work."""
        self._state(wrong=on)

    def _state(self, **change):
        self.__dict__.update(change)
        self._draw()

    def _draw(self):
        is_open = self.listing is not None
        line = (BERRY if self.wrong else HONEY if is_open else POLLEN if self.focused else LINE if self.over
                else mix(EDGE, LINE, 0.35))
        fill = WAX_HI if self.over or is_open else WAX
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=round_rect(
            self, self.wide, self.HIGH, 8, fill, line, 2 if self.wrong or is_open or self.focused else 1))
        x, middle = self.SIDE, self.HIGH // 2
        if self.pictured:
            picture = self.pictures(self.get())
            if picture:  # "Choose one" has none, and no gap for it
                self.create_image(x + 10, middle, image=picture)
                x += self.PICTURE
        self.create_text(x, middle, anchor="w", fill=CREAM, font=self.words,
                         text=elided(self, self.get(), self.words, self.wide - x - self.ARROW))
        down = [([1, 1.8, 2.4, 0.6, 7.7, 5.4, 6.3, 6.8]), ([13, 1.8, 11.6, 0.6, 6.3, 5.4, 7.7, 6.8])]
        up = [[v if i % 2 == 0 else 7.4 - v for i, v in enumerate(p)] for p in down]
        color = HONEY if self.over or is_open else MUTED
        self.create_image(self.wide - 18, middle, image=theme.shapes(
            self, ("chevron", is_open, color), 14, 8, [(p, color) for p in (up if is_open else down)]))

    def open(self):
        if self.listing is None and self.values:
            self.focus_set()
            self.listing = Listing(self)
            self._draw()

    def close(self, value=None):
        """Put the list away. value: that one was picked."""
        if self.listing is not None:
            listing, self.listing = self.listing, None
            listing.destroy()
            if self.winfo_exists():
                self.focus_force()
                self._draw()
        if value is not None:
            self.set(value)
            later(self, lambda: self.winfo_exists() and self.event_generate("<<Chosen>>"))


class Listing(tk.Toplevel):
    """The open list of a Choice, a window of its own in front of everything. The pointer or Up and Down go through it,
    letters jump to what begins with them, Enter or a click picks, Escape or a click elsewhere leaves it as it was.

    lines are what stands in it from top to bottom: the number of a value, or the text of a heading."""

    ROW, PAD, MOST = 34, 6, 10  # pixels; rows shown at a time

    def __init__(self, choice):
        super().__init__(choice, bg=WAX, highlightthickness=1, highlightbackground=LINE)
        self.choice, self.values = choice, choice.values
        self.lines, last = [], None
        for i, value in enumerate(self.values):
            heading = choice.group(value)
            if heading and heading != last:
                self.lines.append(heading)
            last = heading
            self.lines.append(i)
        self.headed = len(self.lines) > len(self.values)
        self.shown = min(self.MOST + 3 * self.headed, len(self.lines))
        self.at = self.values.index(choice.get()) if choice.get() in self.values else 0
        self.first = max(0, min(self.lines.index(self.at) - self.shown // 2, len(self.lines) - self.shown))
        self.typed, self.typed_at = "", 0.0
        longest = max(theme.measure(self, v, choice.words) for v in self.values)
        self.wide = max(choice.wide - 2, min(460, longest + 62 + (choice.PICTURE if choice.pictured else 0)))
        self.high = self.shown * self.ROW + 2 * self.PAD
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        c = self.canvas = tk.Canvas(self, width=self.wide, height=self.high, bg=WAX, highlightthickness=0, bd=0,
                                    cursor="hand2")
        c.pack()
        x, y = choice.winfo_rootx(), choice.winfo_rooty() + choice.HIGH + 4
        if y + self.high > self.winfo_vrooty() + self.winfo_vrootheight() - 50:  # no room under it, with the taskbar
            y = choice.winfo_rooty() - self.high - 6
        self.geometry(f"+{x}+{y}")
        self._draw()
        self.update_idletasks()
        theme.round_window(self, LINE)
        self.deiconify()
        self.lift()
        c.bind("<Motion>", lambda e: self._go(self._row(e.y), False))
        c.bind("<ButtonRelease-1>", self._click)
        c.bind("<MouseWheel>", self._wheel)
        self.bind("<Button-1>", self._outside)
        self.bind("<FocusOut>", lambda e: self.after(60, self._left))
        for key, step in (("Up", -1), ("Down", 1), ("Prior", 1 - self.shown), ("Next", self.shown - 1),
                          ("Home", -len(self.values)), ("End", len(self.values))):
            c.bind(f"<{key}>", lambda e, step=step: self._go(self.at + step))
        for key in ("<Return>", "<space>"):
            c.bind(key, lambda e: (choice.close(self.values[self.at]), "break")[1])
        for key in ("<Escape>", "<Tab>"):
            c.bind(key, lambda e: (choice.close(), "break")[1])
        c.bind("<Key>", self._letter)
        self.pressed = False  # the click that opened it may be let go over it
        c.bind("<Button-1>", lambda e: setattr(self, "pressed", True))
        try:
            self.grab_set()
        except tk.TclError:  # another program has it
            pass
        c.focus_force()

    def _row(self, y):
        """The value at this height, None on a heading."""
        line = self.lines[self.first + max(0, min(self.shown - 1, (y - self.PAD) // self.ROW))]
        return line if isinstance(line, int) else None

    def _draw(self):
        c, choice = self.canvas, self.choice
        c.delete("all")
        now = choice.get()
        bar = len(self.lines) > self.shown
        for n, i in enumerate(self.lines[self.first:self.first + self.shown]):
            y = self.PAD + n * self.ROW
            if not isinstance(i, int):
                c.create_text(self.PAD + 9, y + self.ROW - 7, anchor="sw", font=S(9), fill=FAINT, text=i)
                continue
            value = self.values[i]
            if i == self.at:
                c.create_image(self.PAD, y, anchor="nw", image=round_rect(
                    c, self.wide - 2 * self.PAD - (8 if bar else 0), self.ROW, 6, HONEY_DIM if value == now else WAX_HI))
            x, middle = self.PAD + 9, y + self.ROW // 2
            if choice.pictured:
                picture = choice.pictures(value)
                if picture:
                    c.create_image(x + 10, middle, image=picture)
                x += choice.PICTURE
            c.create_text(x, middle, anchor="w", font=choice.words, fill=HONEY_HI if value == now else CREAM,
                          text=elided(c, value, choice.words, self.wide - x - 40))
            if value == now:
                c.create_text(self.wide - self.PAD - (26 if bar else 18), middle, text=GLYPH["check"], font=G(10), fill=HONEY)
        if bar:
            whole = self.high - 2 * self.PAD
            size = max(24, whole * self.shown // len(self.lines))
            y = self.PAD + (whole - size) * self.first // (len(self.lines) - self.shown)
            c.create_image(self.wide - 9, y, anchor="nw", image=round_rect(c, 4, size, 2, LINE))

    def _go(self, row, follow=True):
        """To this value. follow: the list moves along, so that it shows, with its heading."""
        if row is None:
            return "break"
        row = max(0, min(len(self.values) - 1, row))
        first = self.first
        if follow:
            line = self.lines.index(row)
            first = max(line - self.shown + 1, min(first, line - (line > 0 and not isinstance(self.lines[line - 1], int))))
        if (row, first) != (self.at, self.first):
            self.at, self.first = row, first
            self._draw()
        return "break"

    def _wheel(self, event):
        self.first = max(0, min(len(self.lines) - self.shown, self.first + (-3 if event.delta > 0 else 3)))
        row = self._row(event.y)
        self.at = self.at if row is None else row
        self._draw()
        return "break"

    def _letter(self, event):
        if not event.char or not event.char.isprintable():
            return None
        now = time.perf_counter()
        self.typed = (self.typed if now - self.typed_at < 1 else "") + event.char.lower()
        self.typed_at = now
        found = next((i for i, v in enumerate(self.values) if v.lower().startswith(self.typed)), None)
        if found is not None:
            self._go(found)
        return "break"

    def _inside(self, event):
        x, y = event.x_root - self.winfo_rootx(), event.y_root - self.winfo_rooty()
        return 0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()

    def _click(self, event):
        if self.pressed and self._inside(event) and self._row(event.y) is not None:
            self.choice.close(self.values[self._row(event.y)])
        return "break"

    def _outside(self, event):
        if not self._inside(event):
            self.choice.close()

    def _left(self):
        """Another program is in front now."""
        if self.winfo_exists() and not str(self.tk.call("focus")):
            self.choice.close()


class Stepper(tk.Frame):
    """A whole number with - and +. command(number) at every change that makes sense; .entry is the box."""

    def __init__(self, parent, value, command, low=1, high=10**6, width=6, bg=None, step=1):
        super().__init__(parent, bg=bg or surface(parent))
        self.low, self.high, self.step, self.tell, self.value = low, high, step, command, value
        Btn(self, GLYPH["minus"], lambda: self.move(-1), "ghost", font=G(9), tip="Less").pack(side="left")
        self.entry = Entry(self, width, "center")
        self.entry.insert(0, f"{value:,}")
        self.entry.pack(side="left", padx=2)
        Btn(self, GLYPH["add"], lambda: self.move(1), "ghost", font=G(9), tip="More").pack(side="left")
        self.entry.bind("<KeyRelease>", lambda e: self._typed())
        for done in ("<FocusOut>", "<Return>"):
            self.entry.bind(done, lambda e: self._done())
        self.entry.bind("<Up>", lambda e: self.move(1) or "break")
        self.entry.bind("<Down>", lambda e: self.move(-1) or "break")

    def set(self, value, tell=False):
        self.value = min(self.high, max(self.low, value))
        self.entry.delete(0, "end")
        self.entry.insert(0, f"{self.value:,}")
        self.entry.bad(False)
        if tell:
            self.tell(self.value)

    def move(self, d):
        old = self.value
        self.set(old + d * self.step, tell=False)
        if self.value != old:
            self.tell(self.value)

    def _number(self):
        """The whole number in the box, or None."""
        try:
            return int(self.entry.get().replace(",", "").replace(" ", ""))
        except ValueError:
            return None

    def _done(self):
        """Left, or Enter: a number that is too large or too small becomes the nearest that is possible, anything
        else goes back to the last number."""
        old, n = self.value, self._number()
        self.set(old if n is None else n)
        if self.value != old:
            self.tell(self.value)

    def _typed(self):
        n = self._number()
        if n is None:
            self.entry.bad(bool(self.entry.get().strip()))
            return
        fits = self.low <= n <= self.high
        self.entry.bad(not fits)
        if fits and n != self.value:
            self.value = n
            self.tell(n)


def _mark(widget, kind, on, over=False):
    """The picture of a check box, a switch or a radio button, with the space before its text."""
    rp, hx = theme.round_points, hex_points
    edge, honey = CREAM if over else LINE, HONEY_HI if over else HONEY
    if kind == "check":
        size = (27, 18)
        if on:
            layers = [(rp(0, 0, 18, 18, 5), honey), ([4.0, 9.3, 5.6, 7.7, 8.9, 11.0, 7.4, 12.7], INK),
                      ([7.4, 12.7, 6.1, 11.2, 12.7, 4.6, 14.2, 6.0], INK)]
        else:
            layers = [(rp(0, 0, 18, 18, 5), edge), (rp(1.5, 1.5, 16.5, 16.5, 3.5), FIELD)]
    elif kind == "none":  # a tile shows it in its own way
        return theme.shapes(widget, ("mark", "none"), 1, 1, [])
    elif kind == "cell":
        size = (22, 22)
        layers = [(hx(11, 11, 10.8), honey if on else edge)]
        if on:
            layers += [([6.2, 11.6, 7.7, 10.1, 10.5, 12.9, 9.0, 14.5], INK), ([9.0, 14.5, 7.7, 13.0, 14.4, 6.9, 15.8, 8.3], INK)]
        else:
            layers.append((hx(11, 11, 9.0), WAX))
    elif kind == "switch":
        size, cx = (47, 20), 26 if on else 10
        layers = [(rp(0, 0, 36, 20, 10), honey if on else edge)]
        if not on:
            layers.append((rp(1.5, 1.5, 34.5, 18.5, 8.5), FIELD))
        layers.append((rp(cx - 6, 4, cx + 6, 16, 6), INK if on else edge))
    else:
        size = (28, 20)
        layers = [(hx(10, 10, 9.8), honey if on else edge), (hx(10, 10, 7.9), FIELD)]
        if on:
            layers.append((hx(10, 10, 5.2), honey))
    return theme.shapes(widget, ("mark", kind, on, over), *size, layers)


class _Marked:
    """What Check, Switch and Radio share: Tk's own button with our pictures, so keys and variables work as ever."""

    KIND = "check"

    def __init__(self, parent, text, variable, command=None, bg=None, font=None, **kw):
        bg = bg or surface(parent)
        super().__init__(parent, text=text, variable=variable, command=command or "", bg=bg, fg=CREAM,
                         activebackground=bg, activeforeground=CREAM, selectcolor=bg, font=font or B(10), bd=0,
                         indicatoron=False, relief="flat", offrelief="flat", overrelief="flat", compound="left",
                         image=_mark(parent, self.KIND, False), selectimage=_mark(parent, self.KIND, True),
                         anchor="w", highlightthickness=2, highlightbackground=bg, highlightcolor=POLLEN, takefocus=1,
                         cursor="hand2", padx=3, pady=3, justify="left", **kw)
        self.var = variable  # keep it alive with the box
        self.bind("<Return>", lambda e: (self.invoke(), "break")[1])  # Tk itself has only the space bar for this
        self.bind("<Enter>", lambda e: self._over(True), add="+")
        self.bind("<Leave>", lambda e: self._over(False), add="+")

    def _over(self, on):
        self.configure(image=_mark(self, self.KIND, False, on), selectimage=_mark(self, self.KIND, True, on))


class Check(_Marked, tk.Checkbutton):
    """Tick things off a list."""


class Switch(_Marked, tk.Checkbutton):
    """Turn something on or off, at once."""
    KIND = "switch"


class Radio(_Marked, tk.Radiobutton):
    """One of several, each with a sentence (value=...). For short ones use Segments."""
    KIND = "radio"


class _TileSwitch(Switch):
    KIND = "none"


class _TileRadio(Radio):
    KIND = "none"


class Tile(Card):
    """A card that is a switch, or with value= one of several: a picture, its name, a few words about it, and a cell of the
    honeycomb that is filled while it is chosen. picture(parent) makes the widget with the picture."""

    CHOSEN = mix(WAX, HONEY_DIM, 0.55)

    def __init__(self, parent, text, variable, command=None, picture=None, note="", value=None, font=None, pady=10):
        super().__init__(parent, outline=EDGE, padx=12, pady=pady)
        self.var, self.value = variable, value
        if picture:
            picture(self.body).pack(side="left", padx=(2, 10))
        self.cell = tk.Label(self.body, bg=WAX, bd=0, padx=0, pady=0)
        self.cell.pack(side="right", padx=(8, 0))
        words = tk.Frame(self.body, bg=WAX)
        words.pack(side="left", fill="x", expand=True)
        make, more = (_TileSwitch, {}) if value is None else (_TileRadio, {"value": value})
        self.button = make(words, text, variable, command, font=font or S(11), **more)
        self.button.configure(takefocus=0, pady=0)  # Tab stops at the card
        self.button.pack(anchor="w")
        words.bind("<Configure>", lambda e: self.button.configure(wraplength=max(60, e.width - 12)))
        self.note = None
        if note:
            self.note = Words(words, note, B(9))
            self.note.pack(fill="x", padx=(7, 0))  # under the name's first letter
        variable.trace_add("write", lambda *_: self.winfo_exists() and self.show())
        self.show()
        self.clickable(self.button.invoke)

    def show(self):
        on = bool(self.var.get()) if self.value is None else self.var.get() == self.value
        self.paint(self.CHOSEN if on else WAX, HONEY if on else EDGE)
        self.cell.configure(image=_mark(self, "cell", on))


class Tiles(tk.Frame):
    """Cards side by side, all as wide as each other: up to `most` in a row, fewer where one would get narrower than
    `least`. Call lay() when they are in it."""

    def __init__(self, parent, most=3, least=220, gap=10, bg=None):
        super().__init__(parent, bg=bg or surface(parent))
        self.most, self.least, self.gap, self.columns = most, least, gap, 0
        self.bind("<Configure>", lambda e: self.lay(e.width))

    def lay(self, width=0):
        n = max(1, min(self.most, (width + self.gap) // (self.least + self.gap))) if width > 1 else self.most
        n = 2 if (n, len(self.winfo_children())) == (3, 4) else n  # not three and one
        if n == self.columns:
            return
        for c in range(max(n, self.columns)):
            self.columnconfigure(c, weight=int(c < n), uniform="tiles" if c < n else "")
        self.columns = n
        for i, tile in enumerate(self.winfo_children()):
            c = i % n
            tile.grid(row=i // n, column=c, sticky="nsew", pady=(0, self.gap),
                      padx=(round(self.gap * c / n), round(self.gap * (n - 1 - c) / n)))


def pollen_cell(widget, shares, size=20):
    """A cell of the honeycomb filled with the colours of a field's flowers: shares of red, blue and white. None given (a
    field without flowers of ours): an earthen one."""
    if not shares:
        return theme.shapes(widget, ("pollen", None, size), size, size, [(hex_points(size / 2, size / 2, size / 2), "#8f7350")])
    parts = sorted(zip(shares, (BERRY_RED, POLLEN, CREAM)))  # the most of it at the bottom
    whole = hex_points(size / 2, size / 2, size / 2)
    layers, level = [(whole, parts[0][1])], 0.0
    for (share, _color), (_next, color) in zip(parts, parts[1:]):
        level += share / sum(shares)
        below = clip_below(whole, size * level)
        if len(below) >= 6:
            layers.append((below, color))
    return theme.shapes(widget, ("pollen", tuple(shares), size), size, size, layers)


# ---------------------------------------------------------------- scrolling

class ThinBar(tk.Canvas):
    """Scroll bar: a slim line that gets wider under the pointer, and isn't there when everything fits."""

    WIDTH = 14

    def __init__(self, parent, command, bg):
        super().__init__(parent, width=self.WIDTH, bg=bg, highlightthickness=0, bd=0)
        self.command, self.first, self.last = command, 0.0, 1.0
        self.over, self.grab = False, None
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self._over(True))
        self.bind("<Leave>", lambda e: self._over(False))
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)

    def _over(self, on):
        self.over = on
        self.draw()

    def set(self, first, last):
        if (first, last) != (self.first, self.last):
            self.first, self.last = first, last
            self.draw()

    def _thumb(self):
        h = self.winfo_height()
        tall = max(36, (self.last - self.first) * h)
        room = 1 - (self.last - self.first)
        top = (h - tall) * (self.first / room if room > 0 else 0)
        return top, top + tall, h - tall

    def draw(self):
        self.delete("all")
        if self.last - self.first >= 0.999 or self.winfo_height() < 40:
            return
        top, end, _ = self._thumb()
        held = self.over or self.grab is not None
        wide, x = 8 if held else 5, self.WIDTH / 2
        self.create_line(x, top + wide, x, end - wide, width=wide, capstyle="round",
                         fill=LINE if held else mix(EDGE, LINE, 0.35))

    def _press(self, e):
        if self.last - self.first >= 0.999:
            return
        top, end, _ = self._thumb()
        if top <= e.y <= end:
            self.grab = e.y - top
        else:  # beside the thumb: a page that way
            self.command("page", -1 if e.y < top else 1)

    def _drag(self, e):
        if self.grab is not None:
            room = self._thumb()[2]
            self.command("moveto", max(0.0, min(1.0, (e.y - self.grab) / room if room else 0)))

    def _release(self, _e):
        self.grab = None
        self.draw()


class ScrollFrame(tk.Frame):
    """Vertically scrolling area; put content in .inner.

    The content frame is moved as one piece (place) rather than drawn on a Canvas, so text and pictures
    don't smear while scrolling. Mouse-wheel notches and keys glide; trackpad swipes and the bar move it by the pixel.

    jump(y), scroll_to(widget): there at once.  glide(y), by(pixels), page(d), to_end(d): there in a moment.
    see(widget): as far as it takes to have it in view.  at(): where it is, or is going to be.
    """

    NOTCH = 100     # pixels per mouse-wheel notch
    GLIDE = 0.055   # seconds in which two thirds of the way to the target are done
    moved = 0.0     # when any of them last moved: the window isn't quiet then

    def __init__(self, parent, bg=None):
        bg = bg or surface(parent)
        super().__init__(parent, bg=bg)
        self.view = tk.Frame(self, bg=bg)
        self.bar = ThinBar(self, self._bar, bg)
        self.inner = tk.Frame(self.view, bg=bg)
        self.inner.place(x=0, y=0, relwidth=1)
        self.bar.pack(side="right", fill="y")
        self.view.pack(side="left", fill="both", expand=True)
        self.offset, self.target, self._anim, self._then = 0.0, 0.0, None, 0.0
        self._want, self._flush_job, self._swiped = None, None, 0.0
        # When the content gets shorter or the window taller, no empty space stays below. With a tag of our own, so
        # that a page can bind <Configure> on these for itself
        for part in (self.view, self.inner):
            part.area = self
            part.bindtags((*part.bindtags(), "HiveScroll"))
        if not self.bind_class("HiveScroll", "<Configure>"):  # once for each window
            self.bind_class("HiveScroll", "<Configure>", lambda e: e.widget.area._move(e.widget.area.offset))
        self.bind("<Destroy>", lambda e: self._halt())

    # -- where it is

    def limit(self):
        return max(0, self.inner.winfo_height() - self.view.winfo_height())

    def at(self):
        """Where it is, or where it is going."""
        if self._want is not None:
            return min(self._want, self.limit())
        return self.target if self._anim else self.offset

    def can(self, direction):
        """Whether there is more that way (-1 up, 1 down)."""
        return self.at() > 0.5 if direction < 0 else self.at() < self.limit() - 0.5

    def _move(self, offset):
        new = min(max(0.0, offset), self.limit())
        self.offset = new
        self.inner.place_configure(y=-round(new))
        total = max(1, self.inner.winfo_height())
        self.bar.set(new / total, min(1.0, (new + self.view.winfo_height()) / total))

    def jump(self, offset):
        """There at once."""
        self._halt()
        self.update_idletasks()
        self._move(offset)

    def settle(self):
        """End what is moving, where it was going: nobody is looking any more."""
        if self._anim or self._want is not None:
            offset = self.at()
            self._halt()
            self._move(offset)

    def _stop(self):
        """No more gliding."""
        if self._anim and self._anim != "busy":
            self.after_cancel(self._anim)
        self._anim = None

    def _halt(self):
        """Nothing moves any more, and nothing is left waiting."""
        self._stop()
        self._want = None
        if self._flush_job:
            self.after_cancel(self._flush_job)
            self._flush_job = None

    # -- drawing and gliding

    _painting = None  # since when a frame is being drawn

    def _paint_now(self):
        """Finish drawing this frame before the next move.

        update_idletasks alone leaves Windows' repaint requests waiting, so the next move would copy a
        half-drawn picture (rows shown twice, stretched text). update() handles those too, and with them anything
        else that is waiting: a click may open another page or a dialog in the middle of it. So this is only called
        by a timer, as the last thing it does, and never twice at a time (unless the first is stuck in a dialog).
        """
        now = ScrollFrame.moved = time.perf_counter()
        if ScrollFrame._painting is not None and now - ScrollFrame._painting < 1:
            return
        ScrollFrame._painting = now
        try:
            self.update()
        except tk.TclError:
            pass  # the window closed meanwhile
        finally:
            ScrollFrame._painting = None

    def glide(self, target):
        """There over a few frames: wheel notches, keys, going to a section."""
        if self._flush_job:
            self.after_cancel(self._flush_job)
            self._flush_job = None
        self._want = None
        self.target = min(max(0.0, round(target)), self.limit())
        if not self._anim and abs(self.target - self.offset) > 0.5:
            self._then = time.perf_counter() - 0.012
            self._anim = self.after(0, self._glide)

    def _glide(self):
        self._anim = None
        try:
            now = time.perf_counter()
            share = 1 - math.exp(-min(0.05, now - self._then) / self.GLIDE)  # the same speed on a slow computer
            self._then = now
            self.target = min(self.target, self.limit())
            left = self.target - self.offset
            if abs(left) < 1.0 or not self.winfo_viewable():  # there, or on a page nobody sees any more
                self._move(self.target)
                return
            self._anim = "busy"  # what arrives while drawing only moves the target
            self._move(self.offset + left * share)
            self._paint_now()
            if self._anim == "busy":  # nobody stopped it meanwhile
                self._anim = self.after(8, self._glide)
        except tk.TclError:
            self._anim = None  # the window closed meanwhile

    def _go(self, offset):
        """There with the next frame: whatever else comes before that only changes where."""
        self._stop()
        self._want = min(max(0.0, offset), self.limit())
        if not self._flush_job:
            self._flush_job = self.after(8, self._flush)

    def _flush(self):
        self._flush_job = None
        want, self._want = self._want, None
        if want is not None:
            self._move(want)
            self._paint_now()

    def _bar(self, what, amount):
        if what == "moveto":
            self._go(amount * self.limit())
        else:
            self.page(amount)

    # -- what moves it

    def scroll(self, event):
        """The wheel. False if there is nothing more that way, so that what is round it can scroll instead."""
        delta, now = event.delta, time.perf_counter()
        d = -1 if delta > 0 else 1
        if not delta or not self.can(d):
            return False
        way = -delta / 120 * self.NOTCH
        if delta % 120:
            self._swiped = now
        if now - self._swiped < 0.3:  # trackpad: many small amounts, now and then a round one
            self._go((self.offset if self._want is None else self._want) + way)
        else:  # mouse wheel: whole notches. Turned back while it still glides: from here, not from where it was going
            self.glide((self.at() if (self.at() - self.offset) * d >= 0 else self.offset) + way)
        return True

    def by(self, pixels):
        self.glide(self.at() + pixels)

    def page(self, direction):
        self.by(direction * self.view.winfo_height() * 0.88)

    def to_end(self, direction):
        self.glide(0 if direction < 0 else self.limit())

    def yview_moveto(self, fraction):
        self.jump(fraction * max(1, self.inner.winfo_height()))

    def place_of(self, widget):
        return widget.winfo_rooty() - self.inner.winfo_rooty()

    def scroll_to(self, widget, above=20, glide=False):
        """Bring a widget to the top of the view."""
        self.update_idletasks()
        y = self.place_of(widget) - above
        self.glide(y) if glide else self.jump(y)

    def see(self, widget, margin=24, moving=0):
        """Scroll just enough to have all of a widget in view (the one that got the keyboard). A widget that draws
        many rows itself can have a method focus_part() that gives the (top, bottom) in it that matters now. Returns
        how far things in here are still going to move, for the area round this one (its moving)."""
        self.update_idletasks()
        part = widget.focus_part() if hasattr(widget, "focus_part") else None
        first, last = part or (0, widget.winfo_height())
        y, at, tall = self.place_of(widget) + moving, self.at(), self.view.winfo_height()
        top, end = y + first - margin, y + last + margin
        if last - first >= tall and y + first < at + tall and y + last > at:
            pass  # larger than the view, and part of it is there already
        elif top < at or end - top > tall:
            self.glide(top)
        elif end > at + tall:
            self.glide(end - tall)
        return self.offset - self.at()


def scrollers(widget):
    """The scrolling areas a widget is in, the nearest first."""
    while widget is not None:
        if isinstance(widget, ScrollFrame):
            yield widget
        widget = getattr(widget, "master", None)


# ---------------------------------------------------------------- hover notes

class Tip:
    """Small hover note; one for the whole window (tip_for). It is a window of its own in front of everything, so it
    looks for itself whether the pointer is still on its widget and goes when it isn't: Windows doesn't always tell,
    when a page changes, something scrolls away under the pointer, or another program comes in front."""

    def __init__(self, root):
        self.root, self.win, self.job, self.on = root, None, None, None

    def wait(self, widget, text, ms=450):
        """Show it when the pointer has rested on the widget for a moment. text may be a function."""
        self.hide()
        self.on = widget

        def ripe():
            self.job = None
            words = (text() if callable(text) else text) if self._wanted() else None
            if words:
                self.show(words, widget)
        self.job = self.root.after(ms, ripe)

    def _under_pointer(self):
        try:
            return self.root.winfo_containing(*self.root.winfo_pointerxy())
        except (KeyError, tk.TclError):  # a drop-down's list
            return None

    def _wanted(self):
        """The pointer is still on the widget, and this program is the one in front."""
        try:
            return bool(self.on is not None and self.on.winfo_exists() and str(self.root.tk.call("focus"))
                        and _inside(self.on, self._under_pointer()))
        except tk.TclError:
            return False

    def _watch(self):
        self.job = self.root.after(200, self._watch) if self._wanted() else None
        if self.job is None:
            self.hide()

    def show(self, text, widget=None):
        """Show it now, at the pointer."""
        self.hide()
        root = self.root
        x, y = root.winfo_pointerxy()
        self.on = widget or self._under_pointer()
        self.win = w = tk.Toplevel(root, bg=LINE)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        tk.Label(w, text=text, bg=WAX_HI, fg=CREAM, font=B(9), padx=10, pady=6, justify="left", wraplength=360).pack(
            padx=1, pady=1)
        w.update_idletasks()
        wide, high = w.winfo_reqwidth(), w.winfo_reqheight()
        x = max(root.winfo_vrootx(), min(x + 14, root.winfo_vrootx() + root.winfo_vrootwidth() - wide - 4))
        below = y + 20 + high <= root.winfo_vrooty() + root.winfo_vrootheight()
        w.geometry(f"+{x}+{y + 20 if below else y - high - 8}")
        self.job = root.after(200, self._watch)

    def hide(self):
        self.on = None
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        if self.win is not None:
            win, self.win = self.win, None
            win.destroy()


def tip_for(widget):
    """The window's hover note."""
    root = widget._root()
    if "_kept_tip" not in root.__dict__:
        root._kept_tip = Tip(root)
    return root._kept_tip


def hint(widget, text):
    """A hover note for a widget, after the pointer has rested on it for a moment. text may be a function."""
    tip = tip_for(widget)
    widget.bind("<Enter>", lambda e: tip.wait(widget, text), add="+")
    for what in ("<Leave>", "<Button-1>"):
        widget.bind(what, lambda e: tip.hide(), add="+")
    widget.bind("<Destroy>", lambda e: tip.hide() if tip.on is widget else None, add="+")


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
            files = [s for s in (*ICON_SIZES, *EXTRA_SIZES) if self.path(name, s).exists()]
            if files:  # the biggest that fits whole: a 40 pixel picture in a frame of 28 lost its edges
                pick = max((s for s in files if s <= size), default=min(files))
                try:
                    img = tk.PhotoImage(master=self.root, file=str(self.path(name, pick)))
                    biggest = max(img.width(), img.height())
                    if biggest > size:
                        img = img.subsample(math.ceil(biggest / size))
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
        for s in (*ICON_SIZES, *(s for s in EXTRA_SIZES if self.path(name, s).exists())):
            if biggest > s:
                img = src.subsample(math.ceil(biggest / s))
            elif biggest < s:
                img = src.zoom(max(1, s // biggest))
            else:
                img = src
            img.write(str(self.path(name, s)), format="png")
        self.cache.clear()
