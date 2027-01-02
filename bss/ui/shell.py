"""The window round the pages: sidebar, top bar, search, going back and forward, scrolling and keyboard.

A page is built once and kept. What it shows can go out of date (you typed a number on another page): touch() marks
every other page for that, and it is built again when you open it or when the window has been quiet for a moment.
So opening a page is quick, and it is where you left it.

What a page module gives (see pages/): build_<page>(frame), and if it needs them
    open_<page>(item, built)   before the page shows: item is what to open there (a recipe, a quest giver);
                               built: it is on screen or kept, so draw the parts that change
    arrive_<page>(item)        after it shows
An error in one of them is reported, and the window goes on: the page says that it couldn't be shown.

A number that is still being typed counts when another page opens: its box is told that the keyboard left it
(<FocusOut>). A page that is built anew keeps its place and the keyboard.
"""

import math
import sys
import time
import tkinter as tk
from tkinter import ttk

from bss.tracker.data import COUNTERS, ITEMS, QUESTLINES, RECIPES, TARGETS
from bss.tracker.planning import fmt, goal_parts, goal_status
from bss.ui import theme
from bss.ui.theme import (
    B, BERRY, BG, COMB, CREAM, EDGE, FAINT, G, GLYPH, H, HONEY, HONEY_DIM, HONEY_HI, INK, LEAF, LINE, MUTED, PAGE_PAD,
    PAGE_WIDTH, POLLEN, S, WAX, WAX_HI, hexagon, mix, round_rect,
)
from bss.ui.widgets import (
    Btn, Card, Entry, ScrollFrame, Words, _inside, draw_badge, hint, later, scrollers, surface, tip_for, walk,
)

SIDE = 236   # width of the sidebar
TURN = 0.25  # seconds: the wheel turned again within this is still the same turn
QUIET = 0.8  # seconds without a key, a click or the wheel before pages are built ahead
TYPED_IN = (tk.Entry, ttk.Entry, tk.Spinbox)


def slug(page):
    return page.lower().replace(" ", "_")


class NavRow(tk.Canvas):
    """One line of the sidebar: icon, name, and a small note at the end (a number, or "On")."""

    TALL = 38

    def __init__(self, parent, page, glyph, command):
        super().__init__(parent, height=self.TALL, bg=COMB, highlightthickness=0, bd=0, cursor="hand2", takefocus=1)
        self.page, self.glyph, self.command = page, glyph, command
        self.on = self.over = self.focused = False
        self.note, self.tone = "", MUTED
        for what in ("<Button-1>", "<Return>", "<space>"):
            self.bind(what, lambda e: later(self, self.command))
        for what, change in (("<Enter>", {"over": True}), ("<Leave>", {"over": False}),
                             ("<FocusIn>", {"focused": True}), ("<FocusOut>", {"focused": False})):
            self.bind(what, lambda e, c=change: self.show(**c))
        self.bind("<Configure>", lambda e: self.show())

    def show(self, **change):
        if any(getattr(self, k) != v for k, v in change.items()) or not change:
            self.__dict__.update(change)
            self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.TALL
        if w < 20:
            return
        fill = HONEY_DIM if self.on else WAX if self.over else None
        ring = POLLEN if self.focused else None
        if fill or ring:
            self.create_image(0, 0, image=round_rect(self, w, h, 8, fill or COMB, ring, 2), anchor="nw")
        color = HONEY_HI if self.on else CREAM if self.over else MUTED
        self.create_text(22, h / 2, text=GLYPH[self.glyph], font=G(12), fill=HONEY if self.on else color)
        self.create_text(42, h / 2, text=self.page, font=S(11) if self.on else B(11), fill=color, anchor="w")
        if self.note:
            self.create_text(w - 14, h / 2, text=self.note, font=H(10), fill=self.tone, anchor="e")


class Shell:
    """Mixed into App. Uses its inv, chosen, quests_done(), hotkey_var, hotkey_ok and save()."""

    GROUPS = (("Track", ("Goals", "Inventory", "Quests")),
              ("Craft", ("Craft plan", "Recipes")),
              ("In the game", ("Scan", "Macro", "Hive builder")))
    PAGES = tuple(p for _name, pages in GROUPS for p in pages)
    ICONS = {"Goals": "goals", "Inventory": "inventory", "Quests": "quests", "Craft plan": "plan",
             "Recipes": "recipes", "Scan": "scan", "Macro": "macro", "Hive builder": "hive"}
    # Parts of long pages you can search for and jump to. A page says where they are with anchor()
    SECTIONS = {
        "Goals": ("Next in the Blender", "What are you going for?"),
        "Craft plan": ("Blend now", "Still to collect", "All steps", "Buy"),
        "Scan": ("Scan key", "Last scan", "Scan history", "Item pictures"),
        "Macro": ("Overview", "Honey per hour", "Which quests first", "What to do first", "Quest givers", "Ants", "Feeding",
                  "Gathering", "Where it gathers", "Gather patterns", "Camera and tokens", "Import patterns", "Collect", "Dispensers",
                  "Planters", "Vicious Bee", "Stump Snail", "Beesmas", "Memory Match", "Discord", "Commands from Discord", "Settings",
                  "Getting around", "Private server", "Hive balloon", "Time limit", "Keys", "Autoclicker", "Log"),
        "Hive builder": ("Hive rating", "What to improve", "Hive Combos", "Guide hives"),
    }

    def shell_init(self):
        self.back_stack, self.fwd_stack = [], []  # (page, item, how far down it was)
        self.state = None
        self.pages, self.current = {}, None
        self.stale = set()    # built, but out of date
        self.failed = set()   # couldn't be built ahead: not tried again until something changes or you open it
        self.anchors = {}     # page -> {section: widget}
        self.recent = []      # what was opened from the search, newest first
        self.quiet_job = None
        self.wheel_on = None  # (scrolling area, when): the one the wheel is turning
        self.last_input = 0.0   # when the last key, click or wheel turn was
        self.typing_in = None   # the text box with the keyboard
        self.going = False      # a page is being opened
        self.going_next = None  # (state, offset): asked for meanwhile
        self.toast_box = None

    def build_shell(self):
        root = self.root
        self.build_sidebar()
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        self.build_topbar(main)
        self.content = tk.Frame(main, bg=BG)
        self.content.pack(fill="both", expand=True)
        self.palette = Palette(self)

        root.bind_all("<MouseWheel>", self.on_wheel)
        root.unbind_class("TSpinbox", "<MouseWheel>")  # it would change the number while you only scroll past it
        for kind in ("TEntry", "TSpinbox", "Entry", "Spinbox", "Text"):
            root.unbind_class(kind, "<Control-k>")  # Tk deletes the rest of the number with it; here it is the search
        for i, page in enumerate(self.PAGES, 1):
            root.bind_all(f"<Control-Key-{i}>", self.shortcut(lambda p=page: self.go_to(p)))
        for keys, command in ((("<Control-s>", "<Control-S>"), self.save_now),  # S: with Caps Lock on
                              (("<Control-k>", "<Control-K>"), self.open_search),
                              (("<Control-f>", "<Control-F>"), self.focus_search),
                              (("<Alt-Left>",), self.go_back), (("<Alt-Right>",), self.go_forward)):
            for key in keys:
                root.bind_all(key, self.shortcut(command))
        for button, command in ((4, self.go_back), (5, self.go_forward)):  # the side buttons of a mouse
            try:
                root.bind_all(f"<Button-{button}>", self.shortcut(command))
            except tk.TclError:
                pass  # a Tk that doesn't know them
        for key in ("Prior", "Next", "Home", "End", "Up", "Down"):
            root.bind_all(f"<{key}>", self.on_scroll_key)
        for tab in ("<<NextWindow>>", "<<PrevWindow>>"):
            root.bind_all(tab, lambda e: root.after_idle(self.see_focus), add="+")
        root.bind_all("<KeyPress>", lambda e: self.busy(), add="+")
        root.bind_all("<Button-1>", self.on_any_click, add="+")
        root.bind_all("<FocusIn>", self.on_any_focus, add="+")
        root.bind_class("Tk", "<Map>", lambda e: self.wait_for_quiet(), add="+")  # back after being minimised

    # ------------------------------------------------------------ keyboard and mouse, wherever they are

    def busy(self):
        """You are doing something: pages aren't built ahead just now."""
        self.last_input = time.perf_counter()

    def grabbed(self, widget=None):
        """Whether a dialog or an open drop-down has the window's attention, so that this widget (none given: anything
        behind it) shouldn't react."""
        grab = str(self.root.tk.call("grab", "current", self.root))
        if not grab or grab == str(self.root):
            return False
        return widget is None or str(widget) != grab and not str(widget).startswith(grab + ".")

    def shortcut(self, command):
        def run(_event):
            self.busy()
            self.hide_tip()
            if not self.grabbed():
                command()
            return "break"
        return run

    def focused(self):
        """The widget with the keyboard; None if that is another program or a drop-down's list."""
        try:
            return self.root.focus_get()
        except KeyError:
            return None

    def on_any_focus(self, event):
        w = event.widget
        self.typing_in = w if isinstance(w, TYPED_IN) and w is not self.palette.entry else None

    def on_any_click(self, event):
        """A click next to a text box ends typing in it, so its number counts and the arrow keys scroll again; a click
        next to the search closes it."""
        self.busy()
        self.hide_tip()
        w, box = event.widget, self.typing_in
        if isinstance(w, str) or self.grabbed(w):
            return
        if self.palette.is_open and not _inside(self.palette.box, w):
            self.palette.close()
        if box is None or w is box or not box.winfo_exists() or self.focused() is not box:
            return
        if time.perf_counter() - getattr(box, "asked", 0) > 0.1:  # else the click has just put the keyboard there
            box.winfo_toplevel().focus_set()

    def commit(self):
        """A number still being typed counts, before its box goes away or its page is hidden."""
        w = self.focused()
        if isinstance(w, TYPED_IN) and w is not self.palette.entry and not getattr(w, "is_filter", False):
            w.event_generate("<FocusOut>")
            if w.winfo_exists():
                w.event_generate("<FocusIn>")

    def close_window(self):
        """The end. Closed in the middle of drawing (see ScrollFrame), what is waiting would still come after it."""
        call = self.root.tk.call
        for job in self.root.tk.splitlist(call("after", "info")):
            call("after", "cancel", job)  # after_cancel() takes a widget's command from it, and then destroy() trips
        self.root.destroy()

    def save_now(self):
        """Ctrl+S."""
        self.commit()
        self.save()

    # ------------------------------------------------------------ sidebar

    def build_sidebar(self):
        side = tk.Frame(self.root, bg=COMB, width=SIDE)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        brand = tk.Canvas(side, height=78, bg=COMB, highlightthickness=0, bd=0)
        brand.pack(fill="x")
        for x, y, level in ((30, 30, 1), (47, 30, 1), (38.5, 45, 0.55)):
            brand.create_image(x, y, image=hexagon(brand, 9, mix(COMB, HONEY, 0.28), COMB, 1, level))
        brand.create_text(66, 29, text="Crafting Tracker", font=H(13), fill=CREAM, anchor="w")
        brand.create_text(66, 48, text="Bee Swarm Simulator", font=B(9), fill=FAINT, anchor="w")

        self.nav = {}
        for group, pages in self.GROUPS:
            tk.Label(side, text=group, bg=COMB, fg=FAINT, font=B(9), anchor="w").pack(fill="x", padx=26, pady=(6, 2))
            for page in pages:
                row = NavRow(side, page, self.ICONS[page], lambda p=page: self.go_to(p))
                row.pack(fill="x", padx=12, pady=1)
                hint(row, f"Ctrl+{self.PAGES.index(page) + 1}")
                self.nav[page] = row

        foot = tk.Frame(side, bg=COMB)
        foot.pack(side="bottom", fill="x", padx=26, pady=(8, 16))
        self.hotkey_note = Words(foot, "", B(9), FAINT, most=SIDE - 52)
        self.hotkey_note.pack(fill="x", pady=(0, 6))
        self.status = Words(foot, "", B(9), MUTED, most=SIDE - 52)
        self.status.pack(fill="x")

        tk.Frame(side, bg=WAX, height=1).pack(fill="x", padx=26, pady=(14, 12))
        self.side_scroll = ScrollFrame(side, bg=COMB)
        self.side_scroll.pack(fill="both", expand=True)
        self.side_box = self.side_scroll.inner
        self.side_goals = {}
        self._side_for = None
        side.bind("<Configure>", lambda e: self._fit_sidebar(e.height))
        self.refresh_sidebar()

    def _fit_sidebar(self, high):
        """In a low window the page links stand closer together, so that there is room for some goals below them."""
        tall = NavRow.TALL if high >= 740 else NavRow.TALL - 5
        for row in self.nav.values():
            if row.TALL != tall:
                row.TALL = tall
                row.configure(height=tall)

    def nav_note(self, page, text="", tone=MUTED):
        """The small note at the end of a page's line in the sidebar."""
        self.nav[page].show(note=text, tone=tone)

    def rebuild_side_goals(self):
        for w in self.side_box.winfo_children():
            w.destroy()
        self.side_goals = {}
        if not self.chosen:
            note = Words(self.side_box, "No goals yet. Choose what you're going for on the Goals page.", B(9), FAINT,
                         most=SIDE - 52, cursor="hand2")
            note.pack(fill="x", padx=(26, 12))
            note.bind("<Button-1>", lambda e: self.navigate("Goals"))
            return
        for name in self.chosen:
            c = tk.Canvas(self.side_box, height=46, bg=COMB, highlightthickness=0, bd=0, cursor="hand2", takefocus=1)
            c.pack(fill="x", padx=(12, 0), pady=1)
            c.over = c.has_keys = False
            for what in ("<Button-1>", "<Return>", "<space>"):
                c.bind(what, lambda e, c=c, n=name: later(c, lambda: self.navigate("Goals", n)))
            for what, on in (("<Enter>", True), ("<Leave>", False)):
                c.bind(what, lambda e, n=name, on=on: self.draw_side_goal(n, on))
            for what, on in (("<FocusIn>", True), ("<FocusOut>", False)):
                c.bind(what, lambda e, n=name, on=on: self.draw_side_goal(n, keys=on))
            c.bind("<Configure>", lambda e, n=name: self.draw_side_goal(n))
            self.side_goals[name] = c

    def draw_side_goal(self, name, over=None, keys=None):
        c = self.side_goals.get(name)
        if c is None or not c.winfo_exists():
            return
        if over is not None:
            c.over = over
        if keys is not None:
            c.has_keys = keys
        w = c.winfo_width()
        if w < 40:
            return
        frac, met, total = goal_status(self.inv, name, self.quests_done())
        c.delete("all")
        if c.over or c.has_keys:
            c.create_image(0, 0, anchor="nw", image=round_rect(
                c, w, 46, 8, WAX if c.over else COMB, POLLEN if c.has_keys else None, 2))
        c.create_text(14, 14, text=name, font=B(10), fill=CREAM if c.over else MUTED, anchor="w")
        c.create_text(w - 4, 14, text=f"{frac:.0%}", font=H(10), fill=LEAF if met == total else HONEY, anchor="e")
        parts = goal_parts(self.inv, name, self.quests_done())
        r = min(7.5, (w - 20) / math.sqrt(3) / max(1, len(parts)))
        for k, f in enumerate(parts):
            c.create_image(14 + r * 0.87 + k * math.sqrt(3) * r, 33, image=hexagon(
                c, r - 0.6, mix(COMB, LINE, 0.35), None, 1, f, HONEY if f >= 1 else mix(COMB, HONEY, 0.6)))

    def refresh_sidebar(self):
        if self._side_for != self.chosen:
            self._side_for = list(self.chosen)
            self.rebuild_side_goals()
        for name in self.side_goals:
            self.draw_side_goal(name)
        self.hotkey_note.configure(text=f"{self.hotkey_var.get()} in the game scans your inventory."
                                   if self.hotkey_ok else "The scan key is off. Choose one on the Scan page.")

    def set_status(self, text):
        """The quiet line at the foot of the sidebar."""
        self.status.configure(text=text)

    def notify(self, text, action=None, command=None):
        """A short message at the bottom of the page about something you just did, with one thing to do about it
        (such as Undo). It goes by itself, but not while the pointer is on it, and when you open another page."""
        self.hide_toast()
        self.toast_box = box = Card(self.content, WAX_HI, LINE, 9, 16, 9)
        tk.Label(box.body, text=text, bg=WAX_HI, fg=CREAM, font=B(10), justify="left", wraplength=560).pack(side="left")

        def act():
            if self.toast_box is box:  # pressed twice: once is enough
                self.hide_toast()
                command()

        def tired():
            try:
                held = _inside(box, self.root.winfo_containing(*self.root.winfo_pointerxy()))
            except KeyError:  # a drop-down's list
                held = False
            if held:
                box.job = self.root.after(1200, tired)
            else:
                self.hide_toast()
        if action:
            Btn(box.body, action, act, "quiet").pack(side="left", padx=(12, 0))
        box.place(relx=0.5, rely=1.0, y=-20, anchor="s")
        box.lift()
        box.job = self.root.after(6000 if action else 3200, tired)

    def hide_toast(self):
        if self.toast_box is not None:
            box, self.toast_box = self.toast_box, None
            self.root.after_cancel(box.job)
            box.destroy()

    # ------------------------------------------------------------ top bar

    def build_topbar(self, parent):
        bar = tk.Frame(parent, bg=BG, height=66)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        self.topbar = bar
        self.back_btn = Btn(bar, GLYPH["back"], self.go_back, "ghost", font=G(11), tip="Back   Alt+Left")
        self.back_btn.pack(side="left", padx=(PAGE_PAD - 12, 0))
        self.fwd_btn = Btn(bar, GLYPH["forward"], self.go_forward, "ghost", font=G(11), tip="Forward   Alt+Right")
        self.fwd_btn.pack(side="left", padx=(0, 10))
        self.crumbs = tk.Frame(bar, bg=BG)
        self.crumbs.pack(side="left")
        find = Card(bar, theme.FIELD, mix(EDGE, LINE, 0.5), 8, 12, 7, hover=WAX)
        find.pack(side="right", padx=(12, PAGE_PAD))
        tk.Label(find.body, text=GLYPH["search"], font=G(10), fg=MUTED, bg=theme.FIELD).pack(side="left")
        tk.Label(find.body, text="Search", font=B(10), fg=MUTED, bg=theme.FIELD, width=16, anchor="w").pack(
            side="left", padx=(8, 0))
        tk.Label(find.body, text="Ctrl+K", font=B(9), fg=FAINT, bg=theme.FIELD).pack(side="left")
        words = find.body.winfo_children()[1]
        bar.bind("<Configure>", lambda e: words.configure(width=16 if e.width > 900 else 7))  # more for the page's
        find.clickable(self.open_search)
        self.toolbar = tk.Frame(bar, bg=BG)  # what belongs to the page: its filter, its main button
        self.toolbar.pack(side="right")

    def update_topbar(self):
        page, item = self.state
        if page != self.current:
            return
        for w in self.crumbs.winfo_children():
            w.destroy()
        inside = item if item and page in ("Recipes", "Quests") else None
        if inside:
            Btn(self.crumbs, page, lambda: self.navigate(page), "quiet", font=B(11)).pack(side="left")
            tk.Label(self.crumbs, text=GLYPH["right"], font=G(8), fg=FAINT, bg=BG).pack(side="left", padx=(4, 8))
        tk.Label(self.crumbs, text=inside or page, font=H(19), fg=CREAM, bg=BG).pack(side="left")
        self.back_btn.enable(bool(self.back_stack))
        self.fwd_btn.enable(bool(self.fwd_stack))
        for name, frame in self.pages.items():
            tools = getattr(frame, "tools", None)
            if tools is not None:
                tools.pack(side="right") if name == page else tools.pack_forget()

    # ------------------------------------------------------------ for the pages

    def page_tools(self, page):
        """A place in the top bar that shows with this page: it stays when the page scrolls."""
        page.tools = tk.Frame(self.toolbar, bg=BG)
        return page.tools

    def page_area(self, page, intro=None):
        """The usual page: one scrolling column, no wider than is easy to read. Returns the frame to fill."""
        sf = page.scroll = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=PAGE_PAD, pady=(4, 48))
        self._keep_width(sf, wrap)
        if intro:
            Words(wrap, intro, B(11), MUTED, most=780).pack(fill="x", pady=(0, 14))
        return wrap

    def page_split(self, page, width=296):
        """A list on the left, what is chosen in it on the right, each scrolling on its own. Returns the frames to
        fill: (list, detail); their scrolling areas are page.side and page.scroll."""
        box = tk.Frame(page, bg=BG)
        box.pack(fill="both", expand=True, padx=(PAGE_PAD - 12, 0))
        left = Card(box, COMB, None, 12, 8, 8)
        left.pack(side="left", fill="y", pady=(0, 20))
        page.side = ScrollFrame(left.body)
        page.side.configure(width=width)
        page.side.pack_propagate(False)
        page.side.pack(fill="both", expand=True)
        left.scrolls = page.side  # the wheel over the card's edge
        page.scroll = ScrollFrame(box)
        page.scroll.pack(side="left", fill="both", expand=True, padx=(12, 0))
        detail = tk.Frame(page.scroll.inner, bg=BG)
        detail.pack(fill="both", expand=True, padx=(16, PAGE_PAD - 14), pady=(4, 48))
        return page.side.inner, detail

    @staticmethod
    def _keep_width(sf, wrap):
        def fit(e):
            right = max(PAGE_PAD - 14, e.width - PAGE_PAD - PAGE_WIDTH)
            if right != getattr(wrap, "right_now", PAGE_PAD - 14):
                wrap.right_now = right
                wrap.pack_configure(padx=(PAGE_PAD, right))
        wrap.pack_configure(padx=(PAGE_PAD, PAGE_PAD - 14))
        sf.view.bind("<Configure>", fit, add="+")

    def section(self, parent, title, note=None, first=False):
        """A heading with room above it. Returns its line, to put a button on the right."""
        box = tk.Frame(parent, bg=surface(parent))
        box.pack(fill="x", pady=(6 if first else 34, 12))
        tk.Label(box, text=title, font=H(15), fg=CREAM, bg=box["bg"], bd=0, padx=0).pack(side="left")
        if note:
            tk.Label(box, text=note, font=B(10), fg=FAINT, bg=box["bg"]).pack(side="left", padx=(12, 0), pady=(4, 0))
        return box

    def anchor(self, page, name, widget):
        """This widget is where a section of a page (or a goal on it) begins: navigate(page, name) goes there."""
        self.anchors.setdefault(page, {})[name] = widget

    def label(self, parent, text, font=None, fg=CREAM, bg=None, **kw):
        return tk.Label(parent, text=text, font=font or B(10), fg=fg, bg=bg or surface(parent), **kw)

    def search_box(self, parent, on_change, hint_text, width=24):
        """A filter box: on_change(what is typed, in small letters) at every change; Escape empties it."""
        e = Entry(parent, width, font=B(10))
        e.hint(hint_text)
        e.is_filter = True  # not a number: opening something else has nothing to save here
        e.tell = lambda: on_change(e.text().lower())
        e.bind("<KeyRelease>", lambda ev: e.tell())
        e.bind("<Escape>", lambda ev: (e.clear(), on_change("")))
        return e

    def icon(self, parent, name, size, bg=None):
        """An item's picture (right-click: choose another one)."""
        bg = bg or surface(parent)
        img = self.icons.get(name, size)
        if img is not None:
            c = tk.Label(parent, image=img, width=size, height=size, bg=bg, bd=0, padx=0, pady=0)
            c.image = img
        else:
            c = tk.Canvas(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
            draw_badge(c, size / 2, size / 2, size / 2 - 1, name)
        c.bind("<Button-3>", lambda e: self.picture_menu(e, name))
        return c

    def picture_menu(self, event, name):
        menu = tk.Menu(self.root, tearoff=0, bg=WAX_HI, fg=CREAM, activebackground=HONEY, activeforeground=INK,
                       font=B(10), bd=0)
        menu.add_command(label=f"Choose a picture for {name}\u2026", command=lambda: self.choose_picture(name))
        menu.tk_popup(event.x_root, event.y_root)

    # ------------------------------------------------------------ going places

    def scroll_offset(self):
        return self._where(self.pages.get(self.current))[0]

    def go_to(self, page):
        """The sidebar and Ctrl+1 to 7: opens a page where you left it. The one you are on goes to its top."""
        again = self.state == (page, None)
        self.navigate(page)
        sf = getattr(self.pages.get(page), "scroll", None)
        if again and sf is not None:
            sf.to_end(-1)

    def navigate(self, page, item=None, record=True):
        """Open a page, and on it an item: a recipe, a quest giver, an item's row, a goal or a section."""
        new = (page, item)
        if record and self.state and self.state != new:
            self.back_stack.append((*self.state, self.scroll_offset()))
            del self.back_stack[:-60]
            self.fwd_stack.clear()
        self.apply_state(new)

    def go_back(self):
        if self.back_stack:
            self.fwd_stack.append((*self.state, self.scroll_offset()))
            *state, offset = self.back_stack.pop()
            self.apply_state(tuple(state), offset)

    def go_forward(self):
        if self.fwd_stack:
            self.back_stack.append((*self.state, self.scroll_offset()))
            *state, offset = self.fwd_stack.pop()
            self.apply_state(tuple(state), offset)

    def apply_state(self, state, offset=None):
        """Go there."""
        self.state = state
        if self.going:
            self.going_next = state, offset
        else:
            self._one_at_a_time(lambda: self._open(state, offset))

    def _one_at_a_time(self, change):
        """Laying a page out runs whatever is waiting to be done, and that can open yet another page: that one comes
        after this one, never in the middle of it. An error is raised when everything is in its place again."""
        self.going = True
        try:
            error = change()
            while self.going_next:
                (state, offset), self.going_next = self.going_next, None
                error = self._open(state, offset) or error
        finally:
            self.going, self.going_next = False, None
        if error:
            raise error

    def _open(self, state, offset):
        """Open a page. Returns what went wrong, if anything: you get there all the same."""
        page, item = state
        error = None
        self.commit()
        self.palette.close()
        try:
            opener = getattr(self, f"open_{slug(page)}", None)
            if opener:
                opener(item, page in self.pages and page not in self.stale)
        except Exception as e:  # what is on the page may be half changed: build it anew
            error = e
            self.stale.add(page)
        error = self.show(page) or error
        self.update_topbar()
        try:
            arrive = getattr(self, f"arrive_{slug(page)}", None)
            if arrive and page not in self.stale:
                arrive(item)
        except Exception as e:
            error = error or e
        sf = getattr(self.pages.get(page), "scroll", None)
        target = self.anchors.get(page, {}).get(item)
        if sf is not None and offset is not None:
            sf.jump(offset)
        elif sf is not None and target is not None and target.winfo_exists() and _inside(sf.inner, target):
            sf.scroll_to(target)
        w = self.focused()
        if w is not None and not w.winfo_viewable() and self.root.winfo_viewable():
            self.root.focus_set()  # not in a box on the page that is hidden now: typing would change a number unseen
        return error

    def build_page(self, page):
        """A new frame with the page in it; it isn't shown yet."""
        frame = tk.Frame(self.content, bg=BG)
        self.anchors.pop(page, None)
        keys = self.focused()
        try:
            getattr(self, f"build_{slug(page)}")(frame)
        except Exception:
            self._destroy(frame)  # not half a page
            self.anchors.pop(page, None)
            raise
        if keys is not None and keys.winfo_exists() and self.focused() is not keys:
            keys.focus_set()  # the page took the keyboard, and nobody sees it yet
        self.stale.discard(page)
        self.failed.discard(page)
        return frame

    def error_page(self, page, error):
        """In place of a page that can't be drawn."""
        frame = tk.Frame(self.content, bg=BG)
        wrap = self.page_area(frame)
        Words(wrap, f"The {page} page couldn't be shown. Your numbers are safe.", B(11), CREAM).pack(fill="x")
        Words(wrap, f"{type(error).__name__}: {error}", B(10), MUTED).pack(fill="x", pady=(8, 16))
        Btn(wrap, "Try again", self.refresh_page).pack(anchor="w")
        return frame

    @staticmethod
    def _destroy(frame):
        if getattr(frame, "tools", None) is not None:
            frame.tools.destroy()
        frame.destroy()

    def drop_page(self, page):
        frame = self.pages.pop(page, None)
        if frame is not None:
            self._destroy(frame)

    @staticmethod
    def _where(frame):
        """How far down the scrolling areas of a page are, or will be when it shows: (page, list beside it)."""
        return getattr(frame, "keep_at", None) or tuple(
            sf.at() if sf is not None else 0 for sf in (getattr(frame, "scroll", None), getattr(frame, "side", None)))

    def show(self, page):
        """Bring a page on screen, built anew if it is out of date, where it was scrolled to. Returns the error if it
        couldn't be built; the page says so then."""
        self.hide_tip()
        before, self.current = self.current, page
        if before != page:
            self.hide_toast()
        for name, row in self.nav.items():
            row.show(on=name == page)
        error = keys = None
        old = self.pages.get(page)
        if old is None or page in self.stale:
            where = self._where(old)
            if before == page and old is not None:
                keys = self._keyboard_in(old)
            try:
                frame = self.build_page(page)
            except Exception as e:
                error, frame = e, self.error_page(page, e)
                self.stale.add(page)  # tried again when you come back
            self.drop_page(page)
            self.pages[page] = frame
            frame.keep_at = where
        if before != page and before in self.pages:
            leaving = self.pages[before]
            for sf in (getattr(leaving, "scroll", None), getattr(leaving, "side", None)):
                if sf is not None:
                    sf.settle()
            leaving.pack_forget()
        self.pages[page].pack(fill="both", expand=True)
        self._keep_place(self.pages[page])
        if keys:
            self._keyboard_back(self.pages[page], keys)
        if self.toast_box is not None:
            self.toast_box.lift()
        self.wait_for_quiet()
        return error

    def _keep_place(self, frame):
        """Scroll a page that was built anew to where the one before it was. It has no size until it shows."""
        where, frame.keep_at = getattr(frame, "keep_at", None), None
        if where and any(where):
            self.root.update_idletasks()
            for name, offset in zip(("scroll", "side"), where):
                sf = getattr(frame, name, None)
                if offset and sf is not None and frame.winfo_exists():
                    sf.jump(offset)

    @staticmethod
    def _looks(w):
        """What a widget has in common with its stand-in on the page built anew."""
        return type(w), str(w.cget("text")) if not isinstance(w, TYPED_IN) and "text" in w.keys() else ""

    def _keyboard_in(self, frame):
        """Which widget of a page has the keyboard, and what is typed in it. None: none of them."""
        w = self.focused()
        for part in ("", "tools"):
            top = getattr(frame, part, None) if part else frame
            if w is not None and top is not None and _inside(top, w):
                typed = (w.get(), w.index("insert")) if isinstance(w, TYPED_IN) else None
                return part, str(w)[len(str(top)):], self._looks(w), typed
        return None

    def _keyboard_back(self, frame, keys):
        """The keyboard to the same widget of the page built anew: Tab goes on from there, and so does typing."""
        part, path, looks, typed = keys
        top = getattr(frame, part, None) if part else frame
        try:
            w = self.root.nametowidget(str(top) + path) if top is not None else None
        except KeyError:
            return
        if w is None or self._looks(w) != looks:
            return
        self.root.update_idletasks()  # what isn't on screen can't have the keyboard
        if not w.winfo_exists():
            return
        w.focus_set()
        if typed:
            if w.get() != typed[0]:
                w.delete(0, "end")
                w.insert(0, typed[0])
                if hasattr(w, "tell"):
                    w.tell()
            w.icursor(typed[1])

    def hide_tip(self):
        tip_for(self.root).hide()

    def touch(self, *pages):
        """What these pages show has changed (none named: every page but the one you are on)."""
        self.stale |= (set(pages) or set(self.pages) - {self.current}) & set(self.pages)
        self.failed -= set(pages) or set(self.PAGES)
        self.wait_for_quiet()

    def refresh_page(self):
        """Build the visible page again, where it was scrolled to and with the keyboard where it was."""
        def again():
            self.stale.add(self.current)
            error = self.show(self.current)
            self.update_topbar()
            return error
        if not self.going:
            self._one_at_a_time(again)
        else:  # while it is being opened
            error = again()
            if error:
                raise error

    def rebuild_all(self):
        self.touch()
        self.refresh_page()

    def wait_for_quiet(self):
        """Build what is missing or out of date once nothing has happened for a moment."""
        if self.quiet_job:
            self.root.after_cancel(self.quiet_job)
        self.quiet_job = self.root.after(900, self._when_quiet)

    def _when_quiet(self):
        self.quiet_job = None
        page = next((p for p in self.PAGES if p != self.current and p not in self.failed
                     and (p not in self.pages or p in self.stale)), None)
        if page is None or not self.root.winfo_viewable():  # minimised: this starts again when the window is back
            return
        now = time.perf_counter()
        if (self.going or self.palette.is_open or self.grabbed() or now - self.last_input < QUIET
                or now - ScrollFrame.moved < QUIET):
            self.quiet_job = self.root.after(500, self._when_quiet)
            return
        try:
            where = self._where(self.pages.get(page))
            frame = self.build_page(page)
            self.drop_page(page)
            self.pages[page] = frame
            frame.keep_at = where  # it isn't laid out while it is hidden: show() scrolls it
        except Exception:
            self.failed.add(page)
            self.root.report_callback_exception(*sys.exc_info())
        self.quiet_job = self.root.after(120, self._when_quiet)

    def open_item(self, item):
        self.navigate("Recipes" if item in RECIPES else "Inventory", item)

    # ------------------------------------------------------------ scrolling

    def on_wheel(self, event):
        """The area under the pointer scrolls; at its end the one round it does. Over the sidebar's pages or the top
        bar it is the page. One turn of the wheel stays with one area, so a list's end doesn't move the page."""
        self.busy()
        self.hide_tip()
        w = event.widget  # Windows gives the wheel to what is under the pointer
        if isinstance(w, str) or self.grabbed(w):  # a drop-down's list scrolls itself, and nothing behind a dialog does
            return
        now = time.perf_counter()
        last = self.wheel_on[0] if self.wheel_on and now - self.wheel_on[1] < TURN else None
        if isinstance(w, (tk.Listbox, tk.Text)):  # Tk has scrolled it already, if there was more that way
            first, end = w.yview()
            if last is w or (first > 0 if event.delta > 0 else end < 1):
                self.wheel_on = w, now
                return
        areas = self.wheel_areas(w)
        if last in areas:
            last.scroll(event)
            self.wheel_on = last, now
            return
        for area in areas:
            if area.scroll(event):
                self.wheel_on = area, now
                return

    def wheel_areas(self, w):
        """What the wheel and the keys can scroll from this widget, the first choice first: the areas it is in and,
        if everything in those shows already, the page (in a dialog its largest area)."""
        if self.palette.is_open and _inside(self.palette.box, w):
            return [self.palette]
        areas, outer = list(scrollers(w)), w
        while not areas and outer is not None:
            areas = [a for a in (outer.__dict__.get("scrolls"),) if a is not None]
            outer = outer.master
        if any(area.limit() > 0 for area in areas):
            return areas
        window = w.winfo_toplevel()
        if window is self.root:
            main = getattr(self.pages.get(self.current), "scroll", None)
        else:
            main = max((x for x in walk(window) if isinstance(x, ScrollFrame) and x.winfo_viewable()),
                       key=lambda x: x.winfo_width() * x.winfo_height(), default=None)
        return areas if main is None or main in areas else areas + [main]

    def on_scroll_key(self, event):
        self.busy()
        self.hide_tip()
        w = event.widget
        if isinstance(w, (str, tk.Listbox, tk.Text)) or self.palette.is_open or self.grabbed(w):
            return
        if isinstance(w, TYPED_IN) and event.keysym not in ("Prior", "Next"):
            return
        area = next((a for a in self.wheel_areas(w) if a.limit() > 0), None)
        if area is None:
            return
        d = -1 if event.keysym in ("Prior", "Home", "Up") else 1
        if event.keysym in ("Prior", "Next"):
            area.page(d)
        elif event.keysym in ("Home", "End"):
            area.to_end(d)
        else:
            area.by(d * 60)

    def see_focus(self):
        """After Tab: what has the keyboard now is in view."""
        w, moving = self.focused(), 0
        for area in scrollers(w):
            moving += area.see(w, moving=moving)

    def focus_search(self):
        """Ctrl+F: the page's own filter, or the search."""
        e = getattr(self, f"search_{slug(self.current)}", None)
        if e is not None and e.winfo_exists():
            self.palette.close()
            e.focus_set()
            e.select_range(0, "end")
        else:
            self.open_search()

    def open_search(self):
        self.palette.open()


class Palette:
    """Search over everything: pages, parts of pages, goals, quest givers and items. Type, arrows, Enter."""

    ROWS, TALL = 9, 44

    def __init__(self, app):
        self.app, self.is_open = app, False
        self.found, self.at, self.top = [], 0, 0  # what fits, the chosen one, the first one in view
        self.turned = 0.0  # what the wheel has turned, less than a row
        self.before = None  # what had the keyboard
        self.pointer = None  # where the pointer was: only moving it chooses, not a list that opens under it
        self.box = Card(app.root, WAX, LINE, 12, 10, 10)
        top = tk.Frame(self.box.body, bg=WAX)
        top.pack(fill="x", pady=(0, 6))
        self.typed = tk.StringVar(master=app.root)
        self.entry = Entry(top, 48, font=B(12), textvariable=self.typed)
        self.entry.pack(fill="x")
        self.list = tk.Canvas(self.box.body, width=540, height=self.TALL, bg=WAX, highlightthickness=0, bd=0,
                              cursor="hand2")
        self.list.pack(fill="x")
        self.typed.trace_add("write", lambda *_: self.is_open and self._look())
        for key, d in (("<Down>", 1), ("<Up>", -1), ("<Tab>", 1), ("<Shift-Tab>", -1), ("<Next>", self.ROWS),
                       ("<Prior>", -self.ROWS)):
            self.entry.bind(key, lambda e, d=d: self._step(d))
        self.entry.bind("<Return>", lambda e: self.choose() or "break")
        self.entry.bind("<Escape>", lambda e: self.close(back=True) or "break")
        self.entry.bind("<FocusOut>", lambda e: app.root.after(140, self._left))
        self.list.bind("<Motion>", lambda e: self._point(e.y, (e.x_root, e.y_root)))
        self.list.bind("<Button-1>", lambda e: (self._point(e.y), later(self.list, self.choose)))
        self.text = None

    def open(self):
        """Opened again while it is open: what is typed is chosen, so that typing replaces it."""
        if not self.is_open:
            self.is_open, self.text = True, None
            self.before = self.app.focused()
            self.pointer = self.app.root.winfo_pointerxy()
            self.entry.delete(0, "end")
            self.box.place(relx=0.5, y=74, anchor="n", x=SIDE // 2)
            self.box.lift()
            self._look()
            self.box.update_idletasks()  # Tk gives the keyboard only to what is on screen, the rest has to wait for it
        self.entry.focus_set()
        self.entry.select_range(0, "end")

    def close(self, back=False):
        """The keyboard goes back to what had it (Escape), or to the page, so that the arrow keys scroll it."""
        if not self.is_open:
            return
        self.is_open = False
        before, self.before = self.before, None
        there = back and before is not None and before.winfo_exists() and before.winfo_viewable()
        if there or self.app.focused() in (self.entry, None):
            (before if there else self.app.root).focus_set()
        self.box.place_forget()

    def _left(self):
        """Clicked somewhere else, or another program is in front."""
        if self.is_open and self.app.focused() is not self.entry:
            self.close()

    def everything(self):
        """(name, what it is, icon or None, item picture or None, where it goes)"""
        app = self.app
        for page in app.PAGES:
            yield page, "Page", app.ICONS[page], None, (page, None)
        for page, names in app.SECTIONS.items():
            for name in names:
                yield name, page, app.ICONS[page], None, (page, name)
        for name in sorted(TARGETS, key=lambda n: n not in app.chosen):
            yield name, "Your goal" if name in app.chosen else "Goal", None, name, ("Goals", name)
        for name in [*QUESTLINES, *COUNTERS]:
            yield name, "Quest giver", None, name.removesuffix(" repeats"), ("Quests", name)
        for name in ITEMS:
            made = name in RECIPES
            yield name, f"{'Recipe' if made else 'Item'}, you have {fmt(name, app.inv.get(name, 0))}", None, name, \
                ("Recipes" if made else "Inventory", name)

    @staticmethod
    def match(text, name):
        """How well a name fits what is typed (smaller is better), or None. A whole word is better than the start of
        one: for "blue", Blue Extract comes before Blueberry."""
        low = name.lower()
        words = low.split()
        if not text or low == text:
            return 0
        if low.startswith(text):
            return 1 if low.startswith(text + " ") else 2
        if (" " + low).find(" " + text) >= 0:
            return 3 if (" " + low + " ").find(" " + text + " ") >= 0 else 4
        if len(text) > 1 and "".join(word[0] for word in words).startswith(text):  # gb: Gummy Boots
            return 5
        if all(any(word.startswith(part) for word in words) for part in text.split()):
            return 6
        if text in low:
            return 7
        letters = iter(low)
        return 8 if len(text) > 2 and all(ch in letters for ch in text if ch != " ") else None

    def _look(self):
        text = " ".join(self.entry.get().lower().split())
        if text == self.text:
            return
        self.text, self.at, self.top = text, 0, 0
        self.pointer = self.app.root.winfo_pointerxy()
        things = list(self.everything())
        if text:
            fits = [(self.match(text, t[0]), i, t) for i, t in enumerate(things)]
            fits = sorted((f for f in fits if f[0] is not None), key=lambda f: f[:2])
            if fits and fits[0][0] < 8:  # letters far apart only count when nothing else fits
                fits = [f for f in fits if f[0] < 8]
            self.found = [t for _m, _i, t in fits]
        else:
            seen = [t for r in self.app.recent for t in things if t[4] == r]
            self.found = seen[:3] + [t for t in things if t[1] == "Page" and t not in seen[:3]]
            self.found = self.found[:self.ROWS]
        self._draw()

    def _draw(self):
        c, tall, n = self.list, self.TALL, len(self.found)
        c.delete("all")
        w = max(540, c.winfo_width())
        c.configure(height=tall * max(1, min(n, self.ROWS)))
        if not self.found:
            c.create_text(12, tall / 2, text="Nothing here is called that.", font=B(10), fill=MUTED, anchor="w")
        if n > self.ROWS:  # there is more: a thumb like the one beside a page
            high = tall * self.ROWS
            y, end = high * self.top / n, high * (self.top + self.ROWS) / n
            c.create_line(w - 3, y + 5, w - 3, end - 5, width=5, capstyle="round", fill=mix(EDGE, LINE, 0.35))
            w -= 12
        for i, (name, what, glyph, picture, _go) in enumerate(self.found[self.top:self.top + self.ROWS]):
            y = i * tall
            on = i + self.top == self.at
            if on:
                c.create_image(0, y + 1, image=round_rect(c, w, tall - 2, 8, HONEY_DIM), anchor="nw")
            img = self.app.icons.get(picture, 24) if picture else None
            if img is not None:
                c.create_image(26, y + tall / 2, image=img)
            elif picture:
                draw_badge(c, 26, y + tall / 2, 12, picture)
            else:
                c.create_text(26, y + tall / 2, text=GLYPH[glyph], font=G(12), fill=HONEY if on else MUTED)
            c.create_text(52, y + tall / 2, text=name, font=S(11), fill=HONEY_HI if on else CREAM, anchor="w")
            c.create_text(w - 14, y + tall / 2, text=what, font=B(9), fill=MUTED if on else FAINT, anchor="e")

    def _step(self, d):
        """The next or the one before; past the end it starts again at the other. A page of them stops at the ends."""
        n = len(self.found)
        if n:
            self.at = (self.at + d) % n if abs(d) == 1 else min(n - 1, max(0, self.at + d))
            self.top = min(self.at, max(self.top, self.at - self.ROWS + 1))
            self._draw()
        return "break"

    def _point(self, y, pointer=None):
        """The pointer moved to y in the list, or was clicked there."""
        if pointer is not None and pointer == self.pointer:
            return
        self.pointer = pointer
        i = self.top + int(y // self.TALL)
        if 0 <= i < len(self.found) and i != self.at:
            self.at = i
            self._draw()

    # What the wheel over it needs (see Shell.on_wheel)

    def limit(self):
        return max(0, len(self.found) - self.ROWS)

    def scroll(self, event):
        """Three rows a notch; the small amounts of a trackpad add up."""
        self.turned += event.delta / 40
        rows = int(self.turned)
        self.turned -= rows
        top = min(self.limit(), max(0, self.top - rows))
        if top == self.top:
            return False
        self.at, self.top = self.at + top - self.top, top  # the one under the pointer stays chosen
        self._draw()
        return True

    def choose(self):
        if not self.is_open or not self.found:
            return
        go = self.found[self.at][4]
        self.app.recent = [go] + [r for r in self.app.recent if r != go][:5]
        self.close()
        self.app.navigate(*go)


__all__ = ["Shell", "Palette", "NavRow", "slug", "BERRY"]
