"""The tracker window: its pages, scanning, and saving your numbers.
"""

import json
import math
import os
import queue
import re
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from bss.core.hotkey import HotKey, VK_KEYS
from bss.core.ocr import recheck_counts, run_ocr, run_ocr_many
from bss.paths import CRAFT_MINUTES, MAX_SCREENS, SAVE_FILE, SCAN_DIR
from bss.tracker.data import (
    ALL_GOALS,
    COUNTERS,
    DEFAULT_GOALS,
    DEFAULT_INVENTORY,
    ITEMS,
    QUESTLINES,
    QUESTS,
    QUESTS_NEEDED,
    QUEST_CELLS,
    RECIPES,
    RJ_SHOP_CAP,
    RJ_SHOP_START,
    TARGETS,
)
from bss.tracker.inventory_scan import auto_scan
from bss.tracker.ocr_parse import ALIASES, _center, _key, merge_pages, parse_ocr
from bss.tracker.planning import (
    HISTORY_KEEP,
    ICON_NAMES,
    USED_IN,
    _tree,
    craft_order,
    craftable_now,
    fmt,
    gather_rates,
    goal_parts,
    goal_status,
    item_groups,
    item_note,
    max_craftable,
    parse_number,
    plan,
    plan_item,
    scan_changes,
    shopping,
    short_days,
    short_honey,
    short_number,
    time_to_goal,
)
from bss.ui import widgets
from bss.ui.macro_page import MacroPage
from bss.ui.widgets import (
    B,
    BERRY,
    BG,
    Bar,
    Btn,
    COMB,
    CREAM,
    EDGE,
    FAINT,
    FIELD,
    H,
    HONEY,
    HONEY_DIM,
    Icons,
    LEAF,
    LINE,
    MUTED,
    POLLEN,
    ScrollFrame,
    TONE,
    Tip,
    WAX,
    WAX_HI,
    clickable,
    clip_below,
    draw_badge,
    hex_points,
    set_bg,
    walk,
)


# ================================================================ app


class App(MacroPage):
    PAGES = ("Goals", "Inventory", "Recipes", "Craft plan", "Quests", "Scan", "Macro")

    def __init__(self, root):
        self.root = root
        root.title("Crafting Tracker for Bee Swarm Simulator")
        root.geometry("1320x860")
        root.minsize(1120, 700)
        root.configure(bg=BG)
        self.setup_fonts()
        self.setup_style()

        self.icons = Icons(root)
        self.tip = Tip(root)
        self.inv, self.chosen, quests, goal, settings = self.load()
        self.quest_counts = quests["counts"]  # repeatable quest giver -> quests completed
        self.quest_ticks = quests["done"]  # set of "giver|questline|quest" ticked off
        self.history = settings.pop("_history", [])  # [{"t": epoch seconds, "inv": {item: count}}], oldest first
        self.quest_giver = "Black Bear"
        self.buy_gumdrops_var = tk.BooleanVar(value=settings.get("buy_gumdrops", False))
        self.rj_price = settings.get("rj_price", RJ_SHOP_CAP)  # what the Royal Jelly Shop charges you now
        self.ticket_price = settings.get("ticket_price", 0)  # honey per ticket at the Ticket Shop, 0 = unknown
        self.goal_var = tk.StringVar(value=goal)
        self.hotkey_var = tk.StringVar(value=settings.get("hotkey", "F8"))
        self.minimize_var = tk.BooleanVar(value=settings.get("minimize", True))
        self.mode_var = tk.StringVar(value=settings.get("mode", "whole"))  # what the scan key does
        self.steps_var = tk.StringVar(value=str(settings.get("steps", 3)))  # wheel notches per screen
        self.save_job = None
        self.events = queue.Queue()
        self.scanning = False
        self.stop_scan = threading.Event()
        self.last_scan = None  # {"pages": [(image path, ocr json)], "detections": [...], "text": str, "note": str}
        self.hotkey_ok = False

        self.macro_init()

        self.recipe_item = "Glue"
        self.recipe_qty = 1
        self.recipe_query = ""
        self.back_stack, self.fwd_stack = [], []
        self.state = None
        self.pages = {}
        self.current = None
        self.inv_rows = {}

        self.build_sidebar()
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        self.build_topbar(main)
        self.content = tk.Frame(main, bg=BG)
        self.content.pack(fill="both", expand=True)

        root.bind_all("<MouseWheel>", self.on_wheel)
        for i, page in enumerate(self.PAGES, 1):
            root.bind_all(f"<Control-Key-{i}>", lambda e, p=page: self.navigate(p))
        root.bind_all("<Control-s>", lambda e: self.save())
        root.bind_all("<Control-k>", lambda e: self.open_jump())
        root.bind_all("<Control-f>", lambda e: self.focus_search())
        root.bind_all("<Alt-Left>", lambda e: self.go_back())
        root.bind_all("<Alt-Right>", lambda e: self.go_forward())
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.hotkey = HotKey(lambda: self.events.put(("hotkey", None)))
        self.apply_hotkey(quiet=True)
        self.refresh_sidebar()
        self.root.after(150, self.poll_events)
        self.navigate("Goals", record=False)

    # ------------------------------------------------------------ setup

    def setup_fonts(self):
        families = set(tkfont.families(self.root))
        if "Bahnschrift" in families:
            widgets.HEAD_FAMILY = "Bahnschrift"  # H() reads it from the widgets module

    def setup_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Hive.Vertical.TScrollbar", troughcolor=BG, background=WAX, bordercolor=BG,
                        arrowcolor=FAINT, lightcolor=WAX, darkcolor=WAX, gripcount=0, arrowsize=12)
        style.map("Hive.Vertical.TScrollbar", background=[("active", WAX_HI)])
        style.configure("Hive.TCombobox", fieldbackground=FIELD, background=WAX, foreground=CREAM,
                        arrowcolor=CREAM, bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD,
                        selectbackground=FIELD, selectforeground=CREAM, padding=6)
        style.map("Hive.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", CREAM)])
        self.root.option_add("*TCombobox*Listbox.background", WAX)
        self.root.option_add("*TCombobox*Listbox.foreground", CREAM)
        self.root.option_add("*TCombobox*Listbox.selectBackground", HONEY)
        self.root.option_add("*TCombobox*Listbox.selectForeground", COMB)

    # ------------------------------------------------------------ small builders

    def entry(self, parent, width=14, justify="right", font=None):
        return tk.Entry(parent, width=width, bg=FIELD, fg=CREAM, insertbackground=CREAM, relief="flat", bd=7,
                        font=font or B(11), highlightthickness=2, highlightbackground=LINE,
                        highlightcolor=HONEY, justify=justify, selectbackground=HONEY_DIM, selectforeground=CREAM)

    def icon(self, parent, name, size, bg):
        c = tk.Canvas(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        img = self.icons.get(name, size)
        if img is not None:
            c.create_image(size // 2, size // 2, image=img)
            c.image = img
        else:
            draw_badge(c, size / 2, size / 2, size / 2 - 1, name)
        c.bind("<Button-3>", lambda e: self.picture_menu(e, name))
        return c

    def picture_menu(self, event, name):
        menu = tk.Menu(self.root, tearoff=0, bg=WAX, fg=CREAM, activebackground=HONEY, activeforeground=COMB,
                       font=B(10), bd=0)
        menu.add_command(label=f"Choose a picture for {name}\u2026", command=lambda: self.choose_picture(name))
        menu.tk_popup(event.x_root, event.y_root)

    def label(self, parent, text, font=None, fg=CREAM, bg=BG, **kw):
        return tk.Label(parent, text=text, font=font or B(10), fg=fg, bg=bg, **kw)

    def section(self, parent, title, note=None, bg=BG):
        box = tk.Frame(parent, bg=bg)
        box.pack(fill="x", pady=(34, 12))
        self.label(box, title, H(15), bg=bg).pack(side="left")
        if note:
            self.label(box, note, B(10), MUTED, bg).pack(side="left", padx=(14, 0), pady=(4, 0))
        return box

    def page_title(self, page, title, intro, pad_bottom=8):
        head = tk.Frame(page, bg=BG)
        head.pack(fill="x", padx=44, pady=(18, pad_bottom))
        left = tk.Frame(head, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        self.label(left, title, H(26)).pack(anchor="w")
        self.label(left, intro, B(11), MUTED, justify="left", wraplength=720).pack(anchor="w", pady=(4, 0))
        head.left = left  # a search box goes here, under the intro, so it never covers the text
        return head

    def search_box(self, parent, on_change, hint, bg=BG):
        box = tk.Frame(parent, bg=bg)
        e = self.entry(box, width=24, justify="left", font=B(10))
        e.pack(side="left")
        self.placeholder(e, hint)
        e.bind("<KeyRelease>", lambda ev: on_change(self.entry_text(e).lower()))
        e.bind("<Escape>", lambda ev: (e.delete(0, "end"), on_change("")))
        return box, e

    def placeholder(self, e, hint):
        e.hint = hint

        def show_hint(_=None):
            if not e.get():
                e.insert(0, hint)
                e.configure(fg=FAINT)
                e.showing_hint = True

        def clear_hint(_=None):
            if getattr(e, "showing_hint", False):
                e.delete(0, "end")
                e.configure(fg=CREAM)
                e.showing_hint = False

        e.bind("<FocusIn>", clear_hint, add="+")
        e.bind("<FocusOut>", show_hint, add="+")
        show_hint()

    @staticmethod
    def entry_text(e):
        return "" if getattr(e, "showing_hint", False) else e.get().strip()

    # ------------------------------------------------------------ sidebar

    def build_sidebar(self):
        side = tk.Frame(self.root, bg=COMB, width=250)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        brand = tk.Frame(side, bg=COMB)
        brand.pack(fill="x", padx=24, pady=(26, 30))
        logo = tk.Canvas(brand, width=40, height=44, bg=COMB, highlightthickness=0)
        for dx, dy in ((12, 12), (28, 12), (20, 26)):
            logo.create_polygon(hex_points(dx, dy + 4, 9), fill=HONEY, outline=COMB, width=2)
        logo.pack(side="left")
        names = tk.Frame(brand, bg=COMB)
        names.pack(side="left", padx=12)
        self.label(names, "Crafting Tracker", H(14), bg=COMB).pack(anchor="w")
        self.label(names, "Bee Swarm Simulator", B(9), MUTED, COMB).pack(anchor="w")

        self.nav = {}
        for i, page in enumerate(self.PAGES, 1):
            row = tk.Frame(side, bg=COMB, cursor="hand2", takefocus=1, highlightthickness=2,
                           highlightbackground=COMB, highlightcolor=POLLEN)
            row.pack(fill="x", padx=14, pady=2)
            mark = tk.Canvas(row, width=14, height=16, bg=COMB, highlightthickness=0)
            mark.pack(side="left", padx=(12, 8))
            label = self.label(row, page, B(11), CREAM, COMB, anchor="w")
            label.pack(side="left", fill="x", expand=True, pady=10)
            hint = self.label(row, f"Ctrl {i}", B(8), FAINT, COMB)
            hint.pack(side="right", padx=12)
            self.nav[page] = (row, mark, label, hint)
            for w in (row, mark, label, hint):
                w.bind("<Button-1>", lambda e, p=page: self.navigate(p))
            row.bind("<Return>", lambda e, p=page: self.navigate(p))
            row.bind("<Enter>", lambda e, p=page: self.nav_paint(p, hover=True))
            row.bind("<Leave>", lambda e, p=page: self.nav_paint(p))

        self.label(side, "Progress", H(11), MUTED, COMB).pack(anchor="w", padx=28, pady=(30, 6))
        self.side_box = tk.Frame(side, bg=COMB)
        self.side_box.pack(fill="x")
        self.side_goals = {}

        bottom = tk.Frame(side, bg=COMB)
        bottom.pack(side="bottom", fill="x", padx=24, pady=22)
        self.status = self.label(bottom, "", B(9), MUTED, COMB, anchor="w", justify="left", wraplength=200)
        self.status.pack(fill="x", side="bottom", pady=(10, 0))
        Btn(bottom, "Save now", self.save, "secondary", COMB).pack(fill="x", side="bottom")
        self.hotkey_note = self.label(bottom, "", B(9), FAINT, COMB, anchor="w", justify="left", wraplength=200)
        self.hotkey_note.pack(fill="x", side="bottom", pady=(0, 12))
        self.refresh_sidebar()

    def nav_paint(self, page, hover=False):
        row, mark, label, hint = self.nav[page]
        on = page == self.current
        bg = WAX if on else (WAX_HI if hover else COMB)
        for w in (row, mark, label, hint):
            w.configure(bg=bg)
        row.configure(highlightbackground=bg)
        mark.delete("all")
        if on:
            mark.create_polygon(hex_points(7, 8, 6), fill=HONEY, outline="")
        label.configure(font=B(11, "bold") if on else B(11), fg=CREAM if on else MUTED if not hover else CREAM)

    def quests_done(self):
        """Quest counts per giver, used for goals that need 250 quests."""
        return self.quest_counts

    def plan_targets(self):
        """Goals the craft plan covers: one chosen goal, or all of them."""
        goal = self.goal_var.get()
        return [goal] if goal in self.chosen else list(self.chosen)

    def rebuild_side_goals(self):
        for w in self.side_box.winfo_children():
            w.destroy()
        self.side_goals = {}
        if not self.chosen:
            note = self.label(self.side_box, "No goals chosen yet. Pick some on the Goals page.", B(9), FAINT, COMB,
                              justify="left", wraplength=190, cursor="hand2")
            note.pack(anchor="w", padx=28)
            note.bind("<Button-1>", lambda e: self.navigate("Goals"))
        compact = len(self.chosen) > 4  # keep eight goals on screen without scrolling
        for name in self.chosen:
            box = tk.Frame(self.side_box, bg=COMB, cursor="hand2")
            box.pack(fill="x", padx=28, pady=(2, 6 if compact else 12))
            top = tk.Frame(box, bg=COMB)
            top.pack(fill="x")
            self.label(top, name, B(9 if compact else 10), CREAM, COMB).pack(side="left")
            pct = self.label(top, "", H(9 if compact else 10), HONEY, COMB)
            pct.pack(side="right")
            comb = tk.Canvas(box, height=16 if compact else 24, width=190, bg=COMB, highlightthickness=0)
            comb.pack(fill="x", pady=(4, 0))
            self.side_goals[name] = (pct, comb, 8 if compact else 11)
            for w in walk(box):
                w.bind("<Button-1>", lambda e: self.navigate("Goals"))

    def refresh_sidebar(self):
        if getattr(self, "_side_for", None) != self.chosen:
            self._side_for = list(self.chosen)
            self.rebuild_side_goals()
        for name, (pct, comb, r) in self.side_goals.items():
            frac, met, total = goal_status(self.inv, name, self.quests_done())
            pct.configure(text=f"{frac:.0%}", fg=LEAF if met == total else HONEY)
            comb.delete("all")
            fracs = goal_parts(self.inv, name, self.quests_done())
            step = math.sqrt(3) * r
            for k, f in enumerate(fracs):
                cx, cy = r + k * step, r + 1
                pts = hex_points(cx, cy, r - 1)
                comb.create_polygon(pts, fill=WAX, outline=LINE)
                if f > 0:
                    clip = clip_below(pts, cy + (r - 1) - f * 2 * (r - 1))
                    if len(clip) >= 6:
                        comb.create_polygon(clip, fill=HONEY if f < 1 else LEAF, outline="")
        self.hotkey_note.configure(text=f"Press {self.hotkey_var.get()} in the game to scan your inventory."
                                   if self.hotkey_ok else "Scan key is off. Choose one on the Scan page.")

    def set_status(self, text):
        self.status.configure(text=text)

    # ------------------------------------------------------------ top bar: history, breadcrumb, jump

    def build_topbar(self, parent):
        bar = tk.Frame(parent, bg=BG)
        bar.pack(fill="x", padx=36, pady=(16, 0))
        self.back_btn = Btn(bar, "\u2190", self.go_back, "secondary", BG, H(12), padx=12, pady=4)
        self.back_btn.pack(side="left")
        self.fwd_btn = Btn(bar, "\u2192", self.go_forward, "secondary", BG, H(12), padx=12, pady=4)
        self.fwd_btn.pack(side="left", padx=(6, 16))
        self.crumbs = tk.Frame(bar, bg=BG)
        self.crumbs.pack(side="left")
        jump = tk.Frame(bar, bg=BG)
        jump.pack(side="right")
        self.jump = self.entry(jump, width=30, justify="left", font=B(10))
        self.jump.pack(side="left")
        self.placeholder(self.jump, "Jump to an item or page   Ctrl+K")
        self.jump.bind("<KeyRelease>", self.on_jump_key)
        self.jump.bind("<FocusOut>", lambda e: self.root.after(150, self.hide_jump), add="+")
        self.jump_list = tk.Listbox(self.root, bg=WAX, fg=CREAM, selectbackground=HONEY, selectforeground=COMB,
                                    font=B(10), relief="flat", highlightthickness=1, highlightbackground=EDGE,
                                    activestyle="none", height=9, bd=6)
        self.jump_list.bind("<Return>", lambda e: self.choose_jump())
        self.jump_list.bind("<Double-Button-1>", lambda e: self.choose_jump())
        self.jump_list.bind("<ButtonRelease-1>", lambda e: self.choose_jump())
        self.jump_list.bind("<Escape>", lambda e: self.hide_jump())
        self.jump_choices = []

    def update_topbar(self):
        page, item = self.state
        for w in self.crumbs.winfo_children():
            w.destroy()
        parts = [page] + ([item] if item and page in ("Recipes", "Inventory", "Quests") else [])
        for k, part in enumerate(parts):
            last = k == len(parts) - 1
            if k:
                self.label(self.crumbs, "/", B(10), FAINT).pack(side="left", padx=8)
            if last:
                self.label(self.crumbs, part, B(10, "bold"), CREAM).pack(side="left")
            else:
                Btn(self.crumbs, part, lambda p=part: self.navigate(p), "quiet", BG).pack(side="left")
        self.back_btn.configure(fg=CREAM if self.back_stack else FAINT)
        self.fwd_btn.configure(fg=CREAM if self.fwd_stack else FAINT)

    def open_jump(self):
        self.jump.focus_set()
        self.jump.select_range(0, "end")

    def on_jump_key(self, event):
        if event.keysym in ("Down", "Tab") and self.jump_choices:
            self.jump_list.focus_set()
            self.jump_list.selection_clear(0, "end")
            self.jump_list.selection_set(0)
            self.jump_list.activate(0)
            return
        if event.keysym == "Escape":
            self.hide_jump()
            self.root.focus_set()
            return
        if event.keysym == "Return" and self.jump_choices:
            self.jump_list.selection_clear(0, "end")
            self.jump_list.selection_set(0)
            self.choose_jump()
            return
        text = self.entry_text(self.jump).lower()
        if not text:
            self.hide_jump()
            return
        choices = [(p, "page") for p in self.PAGES if text in p.lower()]
        choices += [(g, "goal") for g in TARGETS if text in g.lower()]
        choices += [(g, "quests") for g in list(QUESTLINES) + list(COUNTERS) if text in g.lower()]
        choices += [(i, "recipe" if i in RECIPES else "item") for i in ITEMS if text in i.lower()]
        choices.sort(key=lambda c: (not c[0].lower().startswith(text), c[0]))
        self.jump_choices = choices[:9]
        self.jump_list.delete(0, "end")
        for name, kind in self.jump_choices:
            self.jump_list.insert("end", f"  {name}      {kind}")
        if not self.jump_choices:
            self.hide_jump()
            return
        self.root.update_idletasks()
        x = self.jump.winfo_rootx() - self.root.winfo_rootx()
        y = self.jump.winfo_rooty() - self.root.winfo_rooty() + self.jump.winfo_height() + 4
        self.jump_list.configure(height=len(self.jump_choices))
        self.jump_list.place(x=x, y=y, width=self.jump.winfo_width())
        self.jump_list.lift()

    def hide_jump(self):
        if self.root.focus_get() is self.jump_list:
            return
        self.jump_list.place_forget()

    def choose_jump(self):
        sel = self.jump_list.curselection()
        if not sel:
            return
        name, kind = self.jump_choices[sel[0]]
        self.jump_list.place_forget()
        self.jump.delete(0, "end")
        self.root.focus_set()
        self.jump.event_generate("<FocusOut>")
        if kind == "page":
            self.navigate(name)
        elif kind == "goal":
            self.navigate("Goals")
        elif kind == "quests":
            self.navigate("Quests", name)
        else:
            self.open_item(name)

    # ------------------------------------------------------------ navigation

    def navigate(self, page, item=None, record=True):
        new = (page, item)
        if record and self.state and self.state != new:
            self.back_stack.append(self.state)
            self.fwd_stack.clear()
        self.apply_state(new)

    def go_back(self):
        if self.back_stack:
            self.fwd_stack.append(self.state)
            self.apply_state(self.back_stack.pop())

    def go_forward(self):
        if self.fwd_stack:
            self.back_stack.append(self.state)
            self.apply_state(self.fwd_stack.pop())

    def apply_state(self, state):
        page, item = state
        self.state = state
        if page == "Recipes" and item:
            if item != self.recipe_item:
                self.recipe_qty = 1
            self.recipe_item = item
        if page == "Quests" and (item in QUESTLINES or item in COUNTERS):
            self.quest_giver = item
        if page == "Recipes" and self.current == "Recipes":
            self.render_recipe_list()
            self.render_recipe_detail()
        elif page == "Quests" and self.current == "Quests":
            self.render_quest_list()
            self.render_quest_detail()
        else:
            self.show(page)
        if page == "Inventory" and item:
            self.highlight_row(item)
        self.update_topbar()

    def show(self, page):
        self.tip.hide()
        if self.current and self.current in self.pages:
            self.pages[self.current].pack_forget()
            if self.current != "Inventory":
                self.pages.pop(self.current).destroy()
        self.current = page
        for name in self.nav:
            self.nav_paint(name)
        if page not in self.pages:
            frame = tk.Frame(self.content, bg=BG)
            self.pages[page] = frame
            {"Goals": self.build_goals, "Inventory": self.build_inventory, "Recipes": self.build_recipes,
             "Craft plan": self.build_plan, "Quests": self.build_quests, "Scan": self.build_scan,
             "Macro": self.build_macro}[page](frame)
        self.pages[page].pack(fill="both", expand=True)

    def refresh_page(self):
        """Rebuild the visible page (Inventory keeps its boxes and updates their notes)."""
        if self.current == "Inventory":
            for item in self.inv_rows:
                self.update_row(item)
            return
        page = self.current
        self.pages.pop(page).destroy()
        self.current = None
        self.show(page)

    def rebuild_all(self):
        for page in list(self.pages):
            if page != self.current:
                self.pages.pop(page).destroy()
        page = self.current
        if page in self.pages:
            self.pages.pop(page).destroy()
        self.current = None
        self.show(page)
        self.update_topbar()

    def on_wheel(self, event):
        w = self.root.winfo_containing(event.x_root, event.y_root)
        while w is not None:
            if isinstance(w, ScrollFrame):
                w.scroll(event)
                return
            if isinstance(w, tk.Listbox):
                return
            w = w.master

    def focus_search(self):
        e = getattr(self, f"search_{self.current.replace(' ', '_')}", None)
        if e is not None and e.winfo_exists():
            e.focus_set()
            e.select_range(0, "end")
        else:
            self.open_jump()

    def open_item(self, item):
        if item in RECIPES:
            self.navigate("Recipes", item)
        else:
            self.navigate("Inventory", item)

    # ------------------------------------------------------------ goals page

    def build_goals(self, page):
        self.page_title(page, "Goals", "Pick the items you're going for. Each cell below is one thing a goal asks for "
                                       "and fills with honey as you collect it. Click a cell to see its recipe or "
                                       "change how many you have.")
        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))
        self.goal_picker(wrap)
        if not self.chosen:
            self.label(wrap, "No goals chosen. Pick one or more items above to see what they need.",
                       B(11), MUTED).pack(anchor="w", pady=(30, 0))
            return
        for name in self.chosen:
            self.goal_block(wrap, name)
        self.next_block(wrap)

    def goal_picker(self, parent):
        n = len(self.chosen)
        self.section(parent, "What are you going for?",
                     f"{n} of {len(TARGETS)} chosen" if n else "Click items to choose them")
        grid = tk.Frame(parent, bg=BG)
        grid.pack(fill="x")
        for c in range(4):
            grid.columnconfigure(c, weight=1, uniform="pick")
        for k, name in enumerate(TARGETS):
            on = name in self.chosen
            ring = tk.Frame(grid, bg=HONEY if on else BG, padx=2, pady=2)
            ring.keep_bg = True
            ring.grid(row=k // 4, column=k % 4, sticky="nsew", padx=(0, 12), pady=(0, 12))
            base = WAX if on else BG
            card = tk.Frame(ring, bg=base, padx=12, pady=10, highlightthickness=1,
                            highlightbackground=base if on else EDGE)
            card.pack(fill="both", expand=True)
            self.icon(card, name, 40, base).pack(side="left")
            txt = tk.Frame(card, bg=base)
            txt.pack(side="left", padx=(12, 0), fill="x", expand=True)
            self.label(txt, name, B(10, "bold"), CREAM, base, anchor="w").pack(anchor="w")
            frac, met, total = goal_status(self.inv, name, self.quests_done())
            sub = f"{short_honey(TARGETS[name]['Honey'])} honey, {frac:.0%} there"
            self.label(txt, sub, B(9), MUTED, base, anchor="w").pack(anchor="w")
            mark = tk.Canvas(card, width=22, height=24, bg=base, highlightthickness=0)
            mark.pack(side="right")
            mark.create_polygon(hex_points(11, 12, 10), fill=HONEY if on else "", outline=HONEY if on else LINE,
                                width=2)
            if on:
                mark.create_text(11, 12, text="\u2713", fill=COMB, font=B(9, "bold"))
            clickable(card, lambda g=name: self.toggle_goal(g), base, WAX_HI)

    def toggle_goal(self, name):
        if name in self.chosen:
            self.chosen.remove(name)
        else:
            self.chosen.append(name)
            self.chosen.sort(key=list(TARGETS).index)
        if self.goal_var.get() not in self.chosen:
            self.goal_var.set(ALL_GOALS)
        self.save()
        self.set_status(f"{'Added' if name in self.chosen else 'Removed'} {name} "
                        f"{'to' if name in self.chosen else 'from'} your goals.")
        self.refresh_sidebar()
        self.root.after(10, self.rebuild_all)

    def goal_block(self, parent, name):
        giver = QUESTS.get(name, ("", ""))[0]
        quests = self.quest_counts.get(giver, 0) if giver else 0
        done = quests >= QUESTS_NEEDED
        frac, met, total = goal_status(self.inv, name, self.quests_done())
        ready = met == total
        block = tk.Frame(parent, bg=BG)
        block.pack(fill="x", pady=(26, 8))
        head = tk.Frame(block, bg=BG)
        head.pack(fill="x")
        self.icon(head, name, 80, BG).pack(side="left")
        titles = tk.Frame(head, bg=BG)
        titles.pack(side="left", padx=18)
        self.label(titles, name, H(22)).pack(anchor="w")
        status = "Ready to craft" if ready else f"{met} of {total} requirements met"
        self.label(titles, status, B(11, "bold" if ready else "normal"), LEAF if ready else MUTED).pack(anchor="w")
        self.label(head, f"{frac:.0%}", H(36), LEAF if ready else HONEY).pack(side="right", padx=(0, 6))

        self.goal_comb(block, name).pack(anchor="w", pady=(18, 4))

        short = [(i, a - self.inv.get(i, 0)) for i, a in TARGETS[name].items() if self.inv.get(i, 0) < a]
        line = tk.Frame(block, bg=BG)
        line.pack(fill="x", pady=(6, 0))
        left = QUESTS_NEEDED - quests
        if short:
            text = "Still needed: " + ", ".join(f"{fmt(i, n)} {i}" for i, n in short)
            if giver and not done:
                text += f", and {left} more {giver} quests"
            self.label(line, text, B(10), BERRY, justify="left", wraplength=820).pack(side="left")
        elif giver and not done:
            self.label(line, f"Only {left} more {giver} quests are left.", B(10), BERRY).pack(side="left")
        eta, color = self.eta_text([name])
        if eta:
            self.label(block, eta, B(10), color, justify="left", wraplength=820).pack(anchor="w", pady=(6, 0))
        if giver:
            qrow = tk.Frame(block, bg=BG)
            qrow.pack(anchor="w", pady=(10, 0))
            self.label(qrow, f"{giver} quests: {quests:,} of {QUESTS_NEEDED}", B(10, "bold"),
                       LEAF if done else CREAM).pack(side="left")
            Btn(qrow, "Update on the Quests page", lambda g=giver: self.navigate("Quests", g), "quiet",
                BG).pack(side="left", padx=(14, 0))
        tk.Frame(parent, bg=EDGE, height=1).pack(fill="x", pady=(26, 0))

    def goal_comb(self, parent, name, r=46):
        """The honeycomb: one hexagon per requirement, filled with honey by progress."""
        reqs = list(TARGETS[name].items())
        if name in QUESTS:
            reqs.append((QUESTS[name][1], QUESTS_NEEDED))
        step = math.sqrt(3) * r
        top = 4
        width = int(step * len(reqs) + 8)
        height = int(2 * r + top + 62)
        c = tk.Canvas(parent, width=width, height=height, bg=BG, highlightthickness=0, takefocus=1)
        c.images = []
        c.focus_index = 0
        cells = []
        for k, (item, amount) in enumerate(reqs):
            cx, cy = 4 + step / 2 + k * step, top + r
            if item in QUEST_CELLS:
                giver = QUESTS[name][0]
                have = self.quest_counts.get(giver, 0)
                count = f"{min(have, amount)} / {amount}"
                tip = f"{giver} quests: {have:,} of {amount}.\nClick to update them on the Quests page."
            else:
                have = self.inv.get(item, 0)
                count = f"{fmt(item, have)} / {fmt(item, amount)}"
                tip = f"{item}: {fmt(item, have)} of {fmt(item, amount)}."
                tip += " Enough." if have >= amount else f" Need {fmt(item, amount - have)} more."
                tip += "\nClick to open its recipe." if item in RECIPES else "\nClick to change how many you have."
            frac = min(have / amount, 1.0)
            tag = f"cell{k}"
            pts = hex_points(cx, cy, r - 3)
            c.create_polygon(pts, fill=WAX, outline="", tags=tag)
            if frac > 0:
                clip = clip_below(pts, cy + (r - 3) - frac * 2 * (r - 3))
                if len(clip) >= 6:
                    c.create_polygon(clip, fill=HONEY_DIM if frac < 1 else "#6a5114", outline="", tags=tag)
                    level = clip[1::2]
                    if frac < 1:
                        y = min(level)
                        xs = [clip[i] for i in range(0, len(clip), 2) if abs(clip[i + 1] - y) < 0.5]
                        if len(xs) >= 2:
                            c.create_line(min(xs), y, max(xs), y, fill=HONEY, width=3, tags=tag)
            c.create_polygon(pts, fill="", outline=HONEY if frac >= 1 else LINE, width=3, tags=tag)
            if item in QUEST_CELLS:
                c.create_text(cx, cy - 6, text="250", fill=CREAM, font=H(15), tags=tag)
                c.create_text(cx, cy + 14, text="quests", fill=MUTED, font=B(8), tags=tag)
            else:
                img = self.icons.get(item, 40)
                if img is not None:
                    c.create_image(cx, cy, image=img, tags=tag)
                    c.images.append(img)
                else:
                    draw_badge(c, cx, cy, 18, item, tags=(tag,))
            if frac >= 1:
                c.create_text(cx + r * 0.52, cy - r * 0.56, text="\u2713", fill=LEAF, font=B(12, "bold"), tags=tag)
            c.create_text(cx, top + 2 * r + 10, text=count, fill=CREAM if frac >= 1 else BERRY,
                          font=H(10), anchor="n", tags=tag)
            c.create_text(cx, top + 2 * r + 28, text=item, fill=MUTED, font=B(9), anchor="n",
                          width=step - 8, justify="center", tags=tag)
            target = ((lambda: self.navigate("Quests", QUESTS[name][0])) if item in QUEST_CELLS
                      else (lambda i=item: self.open_item(i)))
            cells.append((pts, target))
            c.tag_bind(tag, "<Enter>", lambda e, t=tip: (c.configure(cursor="hand2"), self.tip.show(t)))
            c.tag_bind(tag, "<Leave>", lambda e: (c.configure(cursor=""), self.tip.hide()))
            c.tag_bind(tag, "<Button-1>", lambda e, t=target: (self.tip.hide(), self.root.after_idle(t)))

        def draw_focus():
            c.delete("focus")
            if self.root.focus_get() is c:
                c.create_polygon(cells[c.focus_index][0], fill="", outline=POLLEN, width=3, tags="focus")

        def move(d):
            c.focus_index = (c.focus_index + d) % len(cells)
            draw_focus()

        c.bind("<FocusIn>", lambda e: draw_focus())
        c.bind("<FocusOut>", lambda e: c.delete("focus"))
        c.bind("<Left>", lambda e: move(-1))
        c.bind("<Right>", lambda e: move(1))
        c.bind("<Return>", lambda e: self.root.after_idle(cells[c.focus_index][1]))
        return c

    def plan_label(self):
        names = self.plan_targets()
        return names[0] if len(names) == 1 else f"all {len(names)} goals"

    def next_block(self, parent):
        crafts, short = plan(self.inv, self.plan_targets(), self.plan_buys())
        steps = craft_order(crafts)
        self.section(parent, "Next in the Blender", f"For {self.plan_label()}")
        body = tk.Frame(parent, bg=BG)
        body.pack(fill="x")
        if not steps:
            self.label(body, "Nothing to blend. You already own every crafted material.", B(11, "bold"), LEAF).pack(anchor="w")
        for col, (item, n) in enumerate(steps[:5]):
            chip = tk.Frame(body, bg=WAX, padx=14, pady=12)
            chip.grid(row=0, column=col, padx=(0, 12), sticky="w")
            self.icon(chip, item, 40, WAX).pack(side="left")
            txt = tk.Frame(chip, bg=WAX)
            txt.pack(side="left", padx=(12, 4))
            self.label(txt, f"{n:,}", H(14), HONEY, WAX).pack(anchor="w")
            self.label(txt, item, B(9), CREAM, WAX).pack(anchor="w")
            clickable(chip, lambda i=item: self.navigate("Recipes", i), WAX, WAX_HI)
        foot = tk.Frame(parent, bg=BG)
        foot.pack(fill="x", pady=(18, 0))
        if short:
            self.label(foot, f"{len(steps)} items to blend and {len(short)} raw materials still to collect.",
                       B(10), MUTED).pack(side="left")
        Btn(foot, "Open the craft plan", lambda: self.navigate("Craft plan"), "secondary", BG).pack(side="right")

    def on_quest(self):
        """Quest counts or ticks changed: save and redraw what depends on them."""
        self.schedule_save()
        self.refresh_sidebar()
        self.root.after(10, self.refresh_page)

    # ------------------------------------------------------------ inventory page

    def build_inventory(self, page):
        head = self.page_title(page, "Inventory", "Type how many of each item you have. Shorthand like 2.38T works, "
                                                  "and changes save on their own. The Scan page can fill these in from a screenshot.")
        box, self.search_Inventory = self.search_box(head.left, self.inv_filter, "Filter items   Ctrl+F")
        box.pack(anchor="w", pady=(12, 0))
        self.inv_scroll = sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))
        self.inv_sections = []
        self.inv_rows = {}
        goal_items, tree_items, other_items = item_groups(self.chosen)
        groups = [
            ("Goal materials", "What your chosen goals ask for", goal_items),
            ("Ingredients", "Used somewhere in those recipes", tree_items),
            ("Other items", "Not needed for your goals" if self.chosen else "Choose goals to sort these",
             other_items),
        ]
        for title, note, items in groups:
            head = tk.Frame(wrap, bg=BG)
            self.label(head, title, H(15)).pack(side="left")
            self.label(head, note, B(10), MUTED).pack(side="left", padx=(14, 0), pady=(4, 0))
            grid = tk.Frame(wrap, bg=BG)
            grid.columnconfigure(0, weight=1, uniform="inv")
            grid.columnconfigure(1, weight=1, uniform="inv")
            rows = [(item, self.inv_row(grid, item)) for item in items]
            self.inv_sections.append((head, grid, rows))
        self.inv_filter("")

    def inv_row(self, parent, item):
        row = tk.Frame(parent, bg=BG, highlightthickness=0)
        inner = tk.Frame(row, bg=BG, padx=8, pady=12)
        inner.pack(fill="x")
        e = self.entry(inner, width=15)
        e.pack(side="right")
        self.icon(inner, item, 40, BG).pack(side="left")
        txt = tk.Frame(inner, bg=BG)
        txt.pack(side="left", fill="x", expand=True, padx=14)
        name = self.label(txt, item, B(11, "bold"), CREAM, anchor="w")
        name.pack(anchor="w")
        note = self.label(txt, "", B(9), MUTED, anchor="w")
        note.pack(anchor="w", pady=(2, 0))
        if item in RECIPES:
            name.configure(cursor="hand2")
            name.bind("<Button-1>", lambda ev: self.navigate("Recipes", item))
            name.bind("<Enter>", lambda ev: name.configure(fg=POLLEN, font=B(11, "bold underline")))
            name.bind("<Leave>", lambda ev: name.configure(fg=CREAM, font=B(11, "bold")))
        tk.Frame(row, bg=EDGE, height=1).pack(fill="x")
        e.insert(0, f"{self.inv.get(item, 0):,}")
        e.bind("<KeyRelease>", lambda ev: self.on_entry(item, e))
        e.bind("<FocusOut>", lambda ev: self.reformat(item, e))
        e.bind("<Return>", lambda ev: self.reformat(item, e))
        self.inv_rows[item] = (row, inner, e, note)
        self.update_row(item)
        return row

    def update_row(self, item):
        _row, _inner, e, note = self.inv_rows[item]
        text, tone = item_note(self.inv, item, self.chosen)
        note.configure(text=text, fg=TONE[tone])

    def set_row_value(self, item):
        _row, _inner, e, _note = self.inv_rows[item]
        e.delete(0, "end")
        e.insert(0, f"{self.inv.get(item, 0):,}")
        self.update_row(item)

    def inv_filter(self, text):
        for head, grid, rows in self.inv_sections:
            head.pack_forget()
            grid.pack_forget()
            shown = [(i, r) for i, r in rows if text in i.lower()]
            for _i, r in rows:
                r.grid_forget()
            if not shown:
                continue
            head.pack(fill="x", pady=(30, 6))
            grid.pack(fill="x")
            for n, (_i, r) in enumerate(shown):
                r.grid(row=n // 2, column=n % 2, sticky="nsew", padx=(0, 36) if n % 2 == 0 else (0, 0))

    def highlight_row(self, item):
        if item not in self.inv_rows:
            return
        if self.entry_text(self.search_Inventory):
            self.search_Inventory.delete(0, "end")
            self.search_Inventory.event_generate("<FocusOut>")
            self.inv_filter("")
        row, inner, e, _note = self.inv_rows[item]
        self.inv_scroll.scroll_to(row)
        e.focus_set()
        e.select_range(0, "end")
        set_bg(inner, HONEY_DIM)
        self.root.after(1200, lambda: inner.winfo_exists() and set_bg(inner, BG))

    def on_entry(self, item, entry):
        try:
            value = parse_number(entry.get())
        except ValueError:
            entry.configure(highlightbackground=BERRY, highlightcolor=BERRY)
            self.set_status(f"{item}: \u201c{entry.get()}\u201d isn't a number. Use digits, or shorthand like 25M.")
            return
        entry.configure(highlightbackground=LINE, highlightcolor=HONEY)
        if self.inv.get(item) != value:
            self.inv[item] = value
            self.update_row(item)
            self.refresh_sidebar()
            self.schedule_save()

    def reformat(self, item, entry):
        try:
            value = parse_number(entry.get())
        except ValueError:
            return
        entry.delete(0, "end")
        entry.insert(0, f"{value:,}")

    # ------------------------------------------------------------ recipes page

    def build_recipes(self, page):
        head = self.page_title(page, "Recipes", f"All {len(RECIPES)} Blender recipes. Click an ingredient to open its "
                                                "recipe; the arrows at the top take you back.")
        box, self.search_Recipes = self.search_box(head.left, self.recipe_filter, "Filter recipes   Ctrl+F")
        box.pack(anchor="w", pady=(12, 0))
        body = tk.Frame(page, bg=BG)
        body.pack(fill="both", expand=True, padx=(44, 0), pady=(12, 0))
        left = tk.Frame(body, bg=COMB, width=290)
        left.pack(side="left", fill="y", pady=(0, 28))
        left.pack_propagate(False)
        self.recipe_list = ScrollFrame(left, bg=COMB)
        self.recipe_list.pack(fill="both", expand=True, pady=10)
        self.recipe_detail = ScrollFrame(body)
        self.recipe_detail.pack(side="left", fill="both", expand=True, padx=(36, 0))
        self.render_recipe_list()
        self.render_recipe_detail()

    def recipe_filter(self, text):
        self.recipe_query = text
        self.render_recipe_list()

    def render_recipe_list(self):
        inner = self.recipe_list.inner
        for w in inner.winfo_children():
            w.destroy()
        for item in RECIPES:
            if self.recipe_query and self.recipe_query not in item.lower():
                continue
            on = item == self.recipe_item
            bg = WAX if on else COMB
            row = tk.Frame(inner, bg=bg, padx=14, pady=8)
            row.pack(fill="x", padx=10, pady=1)
            self.icon(row, item, 40, bg).pack(side="left")
            txt = tk.Frame(row, bg=bg)
            txt.pack(side="left", padx=12, fill="x", expand=True)
            self.label(txt, item, B(10, "bold"), HONEY if on else CREAM, bg, anchor="w").pack(anchor="w")
            self.label(txt, f"You have {self.inv.get(item, 0):,}", B(9), MUTED, bg, anchor="w").pack(anchor="w")
            if not on:
                clickable(row, lambda i=item: self.navigate("Recipes", i), COMB, WAX_HI)

    def render_recipe_detail(self):
        inner = self.recipe_detail.inner
        for w in inner.winfo_children():
            w.destroy()
        self.recipe_detail.yview_moveto(0)
        item = self.recipe_item
        wrap = tk.Frame(inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=(0, 44), pady=(0, 40))

        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        self.icon(head, item, 80, BG).pack(side="left")
        t = tk.Frame(head, bg=BG)
        t.pack(side="left", padx=20, fill="x", expand=True)
        self.label(t, item, H(26)).pack(anchor="w")
        self.label(t, f"Made in the Blender, {CRAFT_MINUTES} minutes each", B(10), MUTED).pack(anchor="w")
        goals = [g for g in self.chosen if item in TARGETS[g]]
        if goals:
            tags = tk.Frame(t, bg=BG)
            tags.pack(anchor="w", pady=(8, 0))
            for g in goals:
                self.label(tags, f"{g} needs {TARGETS[g][item]:,}", B(9, "bold"), HONEY, padx=10, pady=3,
                           bg=HONEY_DIM).pack(side="left", padx=(0, 8))
        stock = tk.Frame(head, bg=BG)
        stock.pack(side="right")
        self.label(stock, f"{self.inv.get(item, 0):,}", H(30)).pack(anchor="e")
        self.label(stock, "in your inventory", B(9), MUTED).pack(anchor="e")

        qrow = tk.Frame(wrap, bg=BG)
        qrow.pack(fill="x", pady=(30, 0))
        self.label(qrow, "How many to make", B(11, "bold")).pack(side="left")
        self.qty_var = tk.StringVar(value=str(self.recipe_qty))
        spin = tk.Spinbox(qrow, from_=1, to=1_000_000, textvariable=self.qty_var, width=9, font=B(11),
                          bg=FIELD, fg=CREAM, insertbackground=CREAM, relief="flat", bd=6, buttonbackground=WAX,
                          highlightthickness=2, highlightbackground=LINE, highlightcolor=HONEY,
                          command=self.on_qty, justify="right")
        spin.pack(side="left", padx=14)
        spin.bind("<KeyRelease>", lambda e: self.on_qty())
        can = max_craftable(self.inv, item)
        if can > 0:
            Btn(qrow, f"As many as I can ({can:,})", lambda: self.set_qty(can), "secondary", BG, B(9, "bold"),
                padx=12, pady=6).pack(side="left")
        for g in goals:
            short = TARGETS[g][item] - self.inv.get(item, 0)
            if short > 0:
                Btn(qrow, f"What {g} still needs ({short:,})", lambda s=short: self.set_qty(s), "secondary", BG,
                    B(9, "bold"), padx=12, pady=6).pack(side="left", padx=(8, 0))

        self.ing_box = tk.Frame(wrap, bg=BG)
        self.ing_box.pack(fill="x")
        self.break_box = tk.Frame(wrap, bg=BG)
        self.break_box.pack(fill="x")
        self.render_ingredients()

        used = USED_IN.get(item, [])
        self.section(wrap, "Used in")
        chips = tk.Frame(wrap, bg=BG)
        chips.pack(fill="x")
        entries = [(r, f"{RECIPES[r][item]} per craft", lambda r=r: self.navigate("Recipes", r)) for r in used]
        entries += [(g, f"needs {TARGETS[g][item]:,}", lambda: self.navigate("Goals")) for g in goals]
        if not entries:
            self.label(chips, "No other recipe uses it.", B(10), MUTED).pack(anchor="w")
        for n, (name, sub, cmd) in enumerate(entries):
            chip = tk.Frame(chips, bg=WAX, padx=12, pady=8)
            chip.grid(row=n // 4, column=n % 4, padx=(0, 12), pady=(0, 12), sticky="w")
            self.icon(chip, name, 24, WAX).pack(side="left")
            txt = tk.Frame(chip, bg=WAX)
            txt.pack(side="left", padx=10)
            self.label(txt, name, B(9, "bold"), CREAM, WAX).pack(anchor="w")
            self.label(txt, sub, B(8), MUTED, WAX).pack(anchor="w")
            clickable(chip, cmd, WAX, WAX_HI)

    def set_qty(self, n):
        self.qty_var.set(str(n))
        self.on_qty()

    def on_qty(self):
        try:
            q = int(self.qty_var.get().replace(",", ""))
        except ValueError:
            return
        if q < 1 or q == self.recipe_qty:
            return
        self.recipe_qty = q
        self.render_ingredients()

    def render_ingredients(self):
        item, qty = self.recipe_item, self.recipe_qty
        box = self.ing_box
        for w in box.winfo_children():
            w.destroy()
        self.section(box, "Ingredients", f"For {qty:,} {item}")
        table = tk.Frame(box, bg=BG)
        table.pack(fill="x")
        table.columnconfigure(1, weight=1)
        heads = ["", "", "Each", "Needed", "You have", ""]
        for c, text in enumerate(heads):
            self.label(table, text, B(9), FAINT).grid(row=0, column=c, sticky="w" if c < 2 else "e",
                                                       padx=(0 if c == 0 else 18, 0), pady=(0, 6))
        r = 1
        for ing, per in RECIPES[item].items():
            tk.Frame(table, bg=EDGE, height=1).grid(row=r, column=0, columnspan=6, sticky="ew")
            r += 1
            need, have = per * qty, self.inv.get(ing, 0)
            ok = have >= need
            ic = self.icon(table, ing, 40, BG)
            ic.grid(row=r, column=0, pady=10)
            link = ing in RECIPES
            name = self.label(table, ing, B(11, "bold"), POLLEN if link else CREAM, anchor="w")
            name.grid(row=r, column=1, sticky="w", padx=18)
            self.label(table, f"{per:,}", B(10), MUTED).grid(row=r, column=2, sticky="e", padx=(18, 0))
            self.label(table, f"{need:,}", H(12), CREAM).grid(row=r, column=3, sticky="e", padx=(18, 0))
            self.label(table, f"{have:,}", B(10), MUTED).grid(row=r, column=4, sticky="e", padx=(18, 0))
            self.label(table, "Enough" if ok else f"Short {need - have:,}", B(10, "bold"), LEAF if ok else BERRY,
                       width=14, anchor="e").grid(row=r, column=5, sticky="e", padx=(18, 0))
            for w in (ic, name):
                w.configure(cursor="hand2")
                w.bind("<Button-1>", lambda e, i=ing: self.open_item(i))
            name.configure(takefocus=1, highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN)
            name.bind("<Return>", lambda e, i=ing: self.root.after_idle(lambda: self.open_item(i)))
            if link:
                name.bind("<Enter>", lambda e, w=name: w.configure(font=B(11, "bold underline")))
                name.bind("<Leave>", lambda e, w=name: w.configure(font=B(11, "bold")))
            r += 1
        self.render_breakdown()

    def render_breakdown(self):
        item, qty = self.recipe_item, self.recipe_qty
        box = self.break_box
        for w in box.winfo_children():
            w.destroy()
        crafts, short = plan_item(self.inv, item, qty)
        self.section(box, "Making them from what you own", "Your stock is used first")
        cols = tk.Frame(box, bg=BG)
        cols.pack(fill="x")
        cols.columnconfigure(0, weight=1, uniform="b")
        cols.columnconfigure(1, weight=1, uniform="b")
        left = tk.Frame(cols, bg=BG)
        left.grid(row=0, column=0, sticky="nw")
        right = tk.Frame(cols, bg=BG)
        right.grid(row=0, column=1, sticky="nw")
        self.label(left, "Blend in this order", B(10, "bold"), MUTED).pack(anchor="w", pady=(0, 6))
        for n, (c, amount) in enumerate(craft_order(crafts), 1):
            self.mini_row(left, c, f"{n}.  {amount:,} {c}", CREAM, lambda c=c: self.navigate("Recipes", c))
        self.label(right, "Still to collect", B(10, "bold"), MUTED).pack(anchor="w", pady=(0, 6))
        if not short:
            self.label(right, "Nothing. You have everything for this.", B(10, "bold"), LEAF).pack(anchor="w")
        for s, amount in sorted(short.items(), key=lambda kv: -kv[1]):
            self.mini_row(right, s, f"{fmt(s, amount)} {s}", BERRY, lambda s=s: self.navigate("Inventory", s))

    def mini_row(self, parent, item, text, color, command):
        row = tk.Frame(parent, bg=BG, padx=6, pady=4)
        row.pack(fill="x", anchor="w")
        self.icon(row, item, 24, BG).pack(side="left")
        self.label(row, text, B(10), color).pack(side="left", padx=10)
        clickable(row, command, BG, WAX)

    # ------------------------------------------------------------ craft plan page

    def build_plan(self, page):
        head = self.page_title(page, "Craft plan", "Everything left to blend, in an order that works, and the raw "
                                                   "materials the Blender can't make.")
        if not self.chosen:
            box = tk.Frame(page, bg=BG)
            box.pack(fill="x", padx=44, pady=30)
            self.label(box, "No goals chosen yet. Pick the items you're going for, and the plan shows what to "
                            "blend for them.", B(11), MUTED).pack(anchor="w")
            Btn(box, "Choose goals", lambda: self.navigate("Goals"), "primary", BG).pack(anchor="w", pady=(14, 0))
            self.craft_now_block(box)
            return
        # Which goals the plan covers: all chosen ones, or just one of them
        seg = tk.Frame(page, bg=BG)
        seg.pack(fill="x", padx=44, pady=(6, 0))
        options = ([ALL_GOALS] if len(self.chosen) > 1 else []) + self.chosen
        current = self.goal_var.get() if self.goal_var.get() in self.chosen else ALL_GOALS
        for k, option in enumerate(options):
            on = option == current or (len(self.chosen) == 1)
            text = f"All {len(self.chosen)} goals" if option == ALL_GOALS else option
            Btn(seg, text, lambda o=option: self.set_goal(o), "primary" if on else "secondary", BG, B(9, "bold"),
                padx=12, pady=6).grid(row=k // 5, column=k % 5, sticky="w", padx=(0, 8), pady=(0, 8))

        names = self.plan_targets()
        crafts, short = plan(self.inv, names, self.plan_buys())
        steps = craft_order(crafts)
        total = sum(crafts.values())

        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))

        hours = total * CRAFT_MINUTES / 60
        when = f"about {hours:,.0f} hours" if hours >= 2 else f"about {total * CRAFT_MINUTES} minutes"
        summary = tk.Frame(wrap, bg=BG)
        summary.pack(fill="x", pady=(10, 0))
        if steps:
            self.label(summary, f"{total:,} crafts", H(30), HONEY).pack(side="left")
            self.label(summary, f"across {len(steps)} items, {when} in the Blender", B(12), MUTED).pack(
                side="left", padx=(14, 0), pady=(12, 0))
        else:
            self.label(summary, "Nothing to blend", H(30), LEAF).pack(side="left")
        eta, color = self.eta_text(names)
        if eta:
            self.label(wrap, eta, B(11), color, justify="left", wraplength=900).pack(anchor="w", pady=(6, 0))
        per_item = time_to_goal(self.inv, names, gather_rates(self.history), self.plan_buys())[3]

        cols = tk.Frame(wrap, bg=BG)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=3, uniform="c")
        cols.columnconfigure(1, weight=2, uniform="c")
        left = tk.Frame(cols, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 40))
        right = tk.Frame(cols, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")

        self.craft_now_block(left)

        self.section(left, "Blender steps", "Top to bottom")
        if not steps:
            self.label(left, "You already own every crafted material.", B(11, "bold"), LEAF).pack(anchor="w")
        for n, (item, amount) in enumerate(steps, 1):
            row = tk.Frame(left, bg=BG, padx=8, pady=10)
            row.pack(fill="x")
            self.label(row, f"{n}", H(14), FAINT, width=3, anchor="w").pack(side="left")
            self.icon(row, item, 40, BG).pack(side="left")
            txt = tk.Frame(row, bg=BG)
            txt.pack(side="left", padx=14, fill="x", expand=True)
            self.label(txt, f"Make {amount:,} {item}", B(11, "bold"), CREAM, anchor="w").pack(anchor="w")
            uses = ", ".join(f"{per * amount:,} {ing}" for ing, per in RECIPES[item].items())
            self.label(txt, "Uses " + uses, B(9), MUTED, anchor="w", justify="left", wraplength=520).pack(anchor="w")
            clickable(row, lambda i=item: self.navigate("Recipes", i), BG, WAX)
            tk.Frame(left, bg=EDGE, height=1).pack(fill="x")

        self.section(right, "Still to collect")
        if not short:
            self.label(right, "Nothing missing. You can craft it now.", B(11, "bold"), LEAF).pack(anchor="w")
        for item, amount in sorted(short.items(), key=lambda kv: -kv[1]):
            row = tk.Frame(right, bg=BG, padx=8, pady=8)
            row.pack(fill="x")
            self.icon(row, item, 40, BG).pack(side="left")
            self.label(row, item, B(11, "bold")).pack(side="left", padx=14)
            self.label(row, fmt(item, amount), H(14), BERRY).pack(side="right")
            if item in per_item:
                self.label(row, short_days(per_item[item]), B(9), MUTED).pack(side="right", padx=(0, 12))
            clickable(row, lambda i=item: self.navigate("Inventory", i), BG, WAX)

        self.shopping_block(right, names, short)

        self.section(right, "Good to know")
        notes = []
        if len(names) > 1:
            notes.append("Your stock goes to goals in this order: " + ", ".join(names) + ".")
        for g in names:
            if g in QUESTS and self.quest_counts.get(QUESTS[g][0], 0) < QUESTS_NEEDED:
                giver = QUESTS[g][0]
                notes.append(f"The {g} also needs {QUESTS_NEEDED} {giver} quests; you've done "
                             f"{self.quest_counts.get(giver, 0):,}. Update them on the Quests page.")
        notes.append("Blender honey fees aren't counted.")
        notes.append("Click a step to see its recipe, or a missing item to change how many you have.")
        for note in notes:
            self.label(right, note, B(10), MUTED, anchor="w", justify="left", wraplength=360).pack(anchor="w", pady=4)

    def craft_now_block(self, parent):
        """Every recipe you could blend right now with what you own."""
        ready = craftable_now(self.inv, self.chosen)
        self.section(parent, "Craft right now", "You have every ingredient for these")
        if not ready:
            self.label(parent, "Nothing yet: no recipe has all its ingredients in your inventory.", B(10),
                       MUTED).pack(anchor="w")
            return
        grid = tk.Frame(parent, bg=BG)
        grid.pack(fill="x")
        cols = 2
        for c in range(cols):
            grid.columnconfigure(c, weight=1, uniform="now")
        shown = ready[:10]
        for k, (item, n, useful) in enumerate(shown):
            cell = tk.Frame(grid, bg=BG, padx=8, pady=8)
            cell.grid(row=k // cols, column=k % cols, sticky="ew")
            self.icon(cell, item, 40, BG).pack(side="left")
            txt = tk.Frame(cell, bg=BG)
            txt.pack(side="left", padx=12, fill="x", expand=True)
            self.label(txt, item, B(11, "bold"), anchor="w").pack(anchor="w")
            sub = f"Up to {n:,}" + (", for your goals" if useful else "")
            self.label(txt, sub, B(9), LEAF if useful else MUTED, anchor="w").pack(anchor="w")
            clickable(cell, lambda i=item: self.navigate("Recipes", i), BG, WAX)
        if len(ready) > len(shown):
            rest = ", ".join(i for i, _n, _u in ready[len(shown):])
            self.label(parent, f"Also: {rest}", B(9), MUTED, justify="left", wraplength=560).pack(anchor="w", pady=(6, 0))

    def plan_buys(self):
        return {"Gumdrops"} if self.buy_gumdrops_var.get() else set()

    def shopping_block(self, parent, names, short):
        """Cheapest way to buy what's missing with tickets and honey."""
        self.section(parent, "Buy instead of farming", "Cheapest way first")
        tickets = self.inv.get("Ticket", 0)
        rows, total = shopping(short, tickets, self.rj_price, self.ticket_price)
        if not rows:
            self.label(parent, "Nothing on your list can be bought with tickets.", B(10), MUTED).pack(anchor="w")
        for r in rows:
            row = tk.Frame(parent, bg=BG, padx=8, pady=6)
            row.pack(fill="x")
            self.icon(row, r["item"], 24, BG).pack(side="left", anchor="n", pady=2)
            txt = tk.Frame(row, bg=BG)
            txt.pack(side="left", padx=12, fill="x", expand=True)
            self.label(txt, f"{r['need']:,} {r['item']}", B(10, "bold"), anchor="w").pack(anchor="w")
            self.label(txt, r["how"], B(9), MUTED, anchor="w", justify="left", wraplength=300).pack(anchor="w")
        if rows:
            box = tk.Frame(parent, bg=WAX, padx=14, pady=12)
            box.pack(fill="x", pady=(10, 0))
            have_enough = total["tickets_to_buy"] == 0
            self.label(box, f"{total['tickets_needed']:,} tickets in all", H(13), HONEY, WAX).pack(anchor="w")
            line = (f"You have {tickets:,}, enough." if have_enough else
                    f"You have {tickets:,}, so {total['tickets_to_buy']:,} more to earn or buy.")
            self.label(box, line, B(9), LEAF if have_enough else CREAM, WAX, justify="left",
                       wraplength=320).pack(anchor="w", pady=(2, 0))
            if total["honey"]:
                extra = "" if total["ticket_price_known"] or have_enough else " Add a Ticket Shop price to count tickets too."
                self.label(box, f"Honey for this shopping: {short_number(total['honey'])}.{extra}", B(9), CREAM,
                           WAX, justify="left", wraplength=320).pack(anchor="w", pady=(4, 0))

        # Gumdrops: blending them costs fruit; tickets buy them outright
        if "Gumdrops" not in self.plan_buys():
            crafts, _short = plan(self.inv, names)
            g = crafts.get("Gumdrops", 0)
            note = (f"You'd blend {g:,} Gumdrops ({g * 3:,} each of Pineapple, Strawberry and Blueberry). "
                    f"The Gumdrop Shop sells them for {math.ceil(g / 3):,} tickets." if g else "")
        else:
            note = "Gumdrops are bought with tickets instead of blended."
        tk.Checkbutton(parent, text="Buy Gumdrops with tickets instead of blending them",
                       variable=self.buy_gumdrops_var, command=self.on_shop_change, bg=BG, fg=CREAM,
                       selectcolor=FIELD, activebackground=BG, activeforeground=CREAM, font=B(10), bd=0,
                       highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN,
                       takefocus=1).pack(anchor="w", pady=(14, 0))
        if note:
            self.label(parent, note, B(9), MUTED, justify="left", wraplength=340).pack(anchor="w", padx=(24, 0))

        prices = tk.Frame(parent, bg=BG)
        prices.pack(fill="x", pady=(14, 0))
        prices.columnconfigure(0, weight=1)
        for r, (label, attr, hint) in enumerate((
                ("Royal Jelly Shop price now", "rj_price", "250K at first, +10K each, at most 1M"),
                ("Ticket Shop price per ticket", "ticket_price", "Leave at 0 if you don't buy tickets"))):
            self.label(prices, label, B(10), anchor="w").grid(row=r * 2, column=0, sticky="w", pady=(6, 0))
            e = self.entry(prices, width=11, font=B(10))
            e.insert(0, short_number(getattr(self, attr)) if getattr(self, attr) else "0")
            e.grid(row=r * 2, column=1, sticky="e", pady=(6, 0))
            e.bind("<Return>", lambda ev, a=attr, w=e: self.set_price(a, w))
            e.bind("<FocusOut>", lambda ev, a=attr, w=e: self.set_price(a, w))
            self.label(prices, hint, B(8), FAINT, anchor="w").grid(row=r * 2 + 1, column=0, columnspan=2, sticky="w")
        self.label(parent, "Ticket prices: Royal Jelly 6, Stinger 10, Magic Bean 20, 3 Gumdrops for 1. "
                           "Keep your Ticket count up to date on the Inventory page.", B(9), FAINT,
                   justify="left", wraplength=340).pack(anchor="w", pady=(10, 0))

    def set_price(self, attr, entry):
        try:
            value = parse_number(entry.get())
        except ValueError:
            entry.configure(highlightbackground=BERRY)
            self.set_status(f"\u201c{entry.get()}\u201d isn't a number. Use digits, or shorthand like 750K.")
            return
        if attr == "rj_price":
            value = min(RJ_SHOP_CAP, max(RJ_SHOP_START, value))
        if getattr(self, attr) != value:
            setattr(self, attr, value)
            self.schedule_save()
            self.root.after(10, self.refresh_page)

    def on_shop_change(self):
        self.schedule_save()
        self.root.after(10, self.refresh_page)

    def set_goal(self, option):
        self.goal_var.set(option)
        self.schedule_save()
        self.root.after(10, self.refresh_page)

    # ------------------------------------------------------------ quests page

    @staticmethod
    def quest_key(giver, line, quest):
        return f"{giver}|{line}|{quest}"

    def questline_progress(self, giver):
        quests = [(line, q) for line, qs in QUESTLINES[giver].items() for q in qs]
        done = sum(1 for line, q in quests if self.quest_key(giver, line, q) in self.quest_ticks)
        nxt = next(((line, q) for line, q in quests if self.quest_key(giver, line, q) not in self.quest_ticks), None)
        return done, len(quests), nxt

    def build_quests(self, page):
        self.page_title(page, "Quests", "Tick off questlines as you finish them, and keep count of quest givers "
                                        "that never run out. Bucko Bee and Riley Bee counts feed the Tide Popper "
                                        "and Dark Scythe goals.")
        body = tk.Frame(page, bg=BG)
        body.pack(fill="both", expand=True, padx=(44, 0), pady=(12, 0))
        left = tk.Frame(body, bg=COMB, width=290)
        left.pack(side="left", fill="y", pady=(0, 28))
        left.pack_propagate(False)
        self.quest_list = ScrollFrame(left, bg=COMB)
        self.quest_list.pack(fill="both", expand=True, pady=10)
        self.quest_detail = ScrollFrame(body)
        self.quest_detail.pack(side="left", fill="both", expand=True, padx=(36, 0))
        self.render_quest_list()
        self.render_quest_detail()

    def render_quest_list(self):
        inner = self.quest_list.inner
        for w in inner.winfo_children():
            w.destroy()
        for title, givers in (("Questlines", list(QUESTLINES)), ("Repeating quests", list(COUNTERS))):
            self.label(inner, title, B(9, "bold"), FAINT, COMB, anchor="w").pack(fill="x", padx=24, pady=(12, 4))
            for giver in givers:
                on = giver == self.quest_giver
                bg = WAX if on else COMB
                row = tk.Frame(inner, bg=bg, padx=14, pady=8)
                row.pack(fill="x", padx=10, pady=1)
                self.label(row, giver, B(10, "bold"), HONEY if on else CREAM, bg, anchor="w").pack(anchor="w")
                if giver in QUESTLINES:
                    done, total, _nxt = self.questline_progress(giver)
                    sub, tone = f"{done} of {total} done", LEAF if done == total else MUTED
                else:
                    n = self.quest_counts.get(giver, 0)
                    goal = next((g for g, (gv, _l) in QUESTS.items() if gv == giver), None)
                    sub = f"{n:,} quests" + (f" of {QUESTS_NEEDED} for the {goal}" if goal and n < QUESTS_NEEDED else "")
                    tone = LEAF if goal and n >= QUESTS_NEEDED else MUTED
                self.label(row, sub, B(9), tone, bg, anchor="w").pack(anchor="w")
                if not on:
                    clickable(row, lambda g=giver: self.navigate("Quests", g), COMB, WAX_HI)

    def render_quest_detail(self):
        inner = self.quest_detail.inner
        for w in inner.winfo_children():
            w.destroy()
        self.quest_detail.yview_moveto(0)
        wrap = tk.Frame(inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=(0, 44), pady=(0, 40))
        if self.quest_giver in QUESTLINES:
            self.questline_detail(wrap, self.quest_giver)
        else:
            self.counter_detail(wrap, self.quest_giver)

    def questline_detail(self, wrap, giver):
        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        self.label(head, giver, H(26)).pack(anchor="w")
        self.quest_summary = self.label(head, "", B(11), MUTED)
        self.quest_summary.pack(anchor="w", pady=(2, 8))
        self.quest_bar = Bar(head, height=8, width=520)
        self.quest_bar.pack(anchor="w", fill="x")

        nextbox = tk.Frame(wrap, bg=WAX, padx=18, pady=14)
        nextbox.pack(fill="x", pady=(22, 0))
        self.quest_next = self.label(nextbox, "", B(12, "bold"), CREAM, WAX, anchor="w", justify="left")
        self.quest_next.pack(side="left", fill="x", expand=True)
        Btn(nextbox, "Undo last", lambda: self.quest_step(giver, -1), "secondary", WAX, B(9, "bold"),
            padx=12, pady=6).pack(side="right", padx=(8, 0))
        self.quest_next_btn = Btn(nextbox, "Mark done", lambda: self.quest_step(giver, 1), "primary", WAX,
                                  B(10, "bold"), padx=14, pady=6)
        self.quest_next_btn.pack(side="right")

        self.quest_vars = {}
        self.quest_line_notes = {}
        for line, quests in QUESTLINES[giver].items():
            box = self.section(wrap, line)
            note = self.label(box, "", B(10), MUTED)
            note.pack(side="left", padx=(14, 0), pady=(4, 0))
            self.quest_line_notes[line] = note
            Btn(box, "Clear", lambda l=line: self.quest_line_set(giver, l, False), "quiet", BG).pack(side="right")
            Btn(box, "Tick all", lambda l=line: self.quest_line_set(giver, l, True), "quiet", BG).pack(
                side="right", padx=(0, 14))
            grid = tk.Frame(wrap, bg=BG)
            grid.pack(fill="x")
            grid.columnconfigure(0, weight=1, uniform="q")
            grid.columnconfigure(1, weight=1, uniform="q")
            for n, quest in enumerate(quests):
                key = self.quest_key(giver, line, quest)
                var = tk.BooleanVar(value=key in self.quest_ticks)
                self.quest_vars[key] = var
                tk.Checkbutton(grid, text=f"{n + 1}.  {quest}", variable=var, anchor="w",
                               command=lambda k=key: self.quest_toggle(giver, k), bg=BG, fg=CREAM, selectcolor=FIELD,
                               activebackground=BG, activeforeground=CREAM, font=B(10), bd=0, highlightthickness=2,
                               highlightbackground=BG, highlightcolor=POLLEN, takefocus=1, cursor="hand2").grid(
                    row=n // 2, column=n % 2, sticky="w", pady=3, padx=(0, 18))
        self.update_quest_header(giver)

    def update_quest_header(self, giver):
        done, total, nxt = self.questline_progress(giver)
        self.quest_summary.configure(text=f"{done} of {total} quests done", fg=LEAF if done == total else MUTED)
        self.quest_bar.set(done / max(1, total), LEAF if done == total else HONEY)
        if nxt:
            self.quest_next.configure(text=f"Next up: {nxt[1]}\n{nxt[0]}", fg=CREAM)
        else:
            self.quest_next.configure(text=f"Every {giver} questline is done.", fg=LEAF)
        for line, quests in QUESTLINES[giver].items():
            k = sum(1 for q in quests if self.quest_key(giver, line, q) in self.quest_ticks)
            self.quest_line_notes[line].configure(text=f"{k} of {len(quests)}", fg=LEAF if k == len(quests) else MUTED)
        for key, var in self.quest_vars.items():
            var.set(key in self.quest_ticks)

    def quest_toggle(self, giver, key):
        if self.quest_vars[key].get():
            self.quest_ticks.add(key)
        else:
            self.quest_ticks.discard(key)
        self.quest_changed(giver)

    def quest_step(self, giver, direction):
        """Mark the next quest done, or untick the last one done."""
        order = [self.quest_key(giver, line, q) for line, qs in QUESTLINES[giver].items() for q in qs]
        if direction > 0:
            key = next((k for k in order if k not in self.quest_ticks), None)
            if key:
                self.quest_ticks.add(key)
        else:
            key = next((k for k in reversed(order) if k in self.quest_ticks), None)
            if key:
                self.quest_ticks.discard(key)
        self.quest_changed(giver)

    def quest_line_set(self, giver, line, value):
        for q in QUESTLINES[giver][line]:
            key = self.quest_key(giver, line, q)
            (self.quest_ticks.add if value else self.quest_ticks.discard)(key)
        self.quest_changed(giver)

    def quest_changed(self, giver):
        self.update_quest_header(giver)
        self.render_quest_list()
        self.schedule_save()

    def counter_detail(self, wrap, giver):
        where, milestones = COUNTERS[giver]
        n = self.quest_counts.get(giver, 0)
        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        self.label(head, giver, H(26)).pack(anchor="w")
        self.label(head, where, B(11), MUTED).pack(anchor="w", pady=(2, 0))

        self.section(wrap, "Quests completed")
        row = tk.Frame(wrap, bg=BG)
        row.pack(fill="x")
        e = self.entry(row, width=10, font=H(18))
        e.insert(0, f"{n:,}")
        e.pack(side="left")
        e.bind("<Return>", lambda ev: self.set_count(giver, e.get()))
        e.bind("<FocusOut>", lambda ev: self.set_count(giver, e.get()))
        # Keep each number as it is typed: clicking another giver or closing the window doesn't fire FocusOut
        e.bind("<KeyRelease>", lambda ev: self.set_count(giver, e.get(), typing=True))
        for step in (1, 10):
            Btn(row, f"+{step}", lambda s=step: self.set_count(giver, self.quest_counts.get(giver, 0) + s),
                "secondary", BG, H(12), padx=14, pady=6).pack(side="left", padx=(12, 0))
        self.label(wrap, "Type the number from the game, or add as you hand quests in.", B(9), FAINT).pack(
            anchor="w", pady=(8, 0))

        goal = next((g for g, (gv, _l) in QUESTS.items() if gv == giver), None)
        if goal:
            box = tk.Frame(wrap, bg=WAX, padx=18, pady=14)
            box.pack(fill="x", pady=(22, 0))
            left = QUESTS_NEEDED - n
            text = (f"Done: you can craft the {goal} once its materials are ready." if left <= 0 else
                    f"{left} more quests until you can craft the {goal}.")
            self.label(box, text, B(11, "bold"), LEAF if left <= 0 else CREAM, WAX).pack(anchor="w")
            bar = Bar(box, height=8, bg=WAX, track=BG, width=480)
            bar.pack(fill="x", pady=(10, 0))
            bar.set(n / QUESTS_NEEDED, LEAF if left <= 0 else HONEY)

        if milestones:
            self.section(wrap, "Milestones", "Rewards at these quest counts")
            nxt = next((m for m in sorted(milestones) if m > n), None)
            for m in sorted(milestones):
                reached = n >= m
                line = tk.Frame(wrap, bg=BG, pady=5)
                line.pack(fill="x")
                mark = tk.Canvas(line, width=22, height=24, bg=BG, highlightthickness=0)
                mark.pack(side="left")
                mark.create_polygon(hex_points(11, 12, 9), fill=LEAF if reached else "",
                                    outline=LEAF if reached else (HONEY if m == nxt else LINE), width=2)
                self.label(line, f"{m:,}", H(12), CREAM if reached else MUTED, width=6, anchor="w").pack(
                    side="left", padx=(10, 0))
                self.label(line, milestones[m], B(10, "bold" if m == nxt else "normal"),
                           CREAM if reached or m == nxt else MUTED).pack(side="left")
                if m == nxt:
                    self.label(line, f"{m - n:,} to go", B(9, "bold"), HONEY).pack(side="left", padx=(12, 0))

    def set_count(self, giver, value, typing=False):
        """Store a giver's completed-quest count. typing=True: saved while the box is still being typed in,
        so the page isn't redrawn under the cursor and a half-typed number is left alone."""
        if typing and not str(value).strip():
            return  # cleared to type a new number: keep the old one until something is typed
        try:
            value = value if isinstance(value, int) else parse_number(str(value))
        except ValueError:
            if not typing:
                self.set_status(f"\u201c{value}\u201d isn't a number of quests.")
            return
        value = max(0, int(value))
        if self.quest_counts.get(giver, 0) == value:
            return
        self.quest_counts[giver] = value
        self.schedule_save()
        self.refresh_sidebar()
        if typing:
            return
        self.root.after(10, lambda: (self.render_quest_list(), self.render_quest_detail())
                        if self.current == "Quests" else None)

    # ------------------------------------------------------------ scan page

    def build_scan(self, page):
        key = self.hotkey_var.get()
        self.page_title(page, "Scan your inventory",
                        "The tracker scrolls through your inventory in the game, takes a screenshot of every screen, "
                        "and reads the item names and counts with Windows' built-in text recognition. You see what "
                        "it found before anything changes.")
        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))

        self.section(wrap, "Scan your whole inventory", "It scrolls the item list for you")
        how = tk.Frame(wrap, bg=BG)
        how.pack(fill="x")
        steps = ["Have Bee Swarm Simulator open.",
                 f"Press {key}. The tracker opens your inventory if it's closed, puts the pointer on the item "
                 "list, scrolls to the top, then goes down one screen at a time, taking a screenshot of each.",
                 "Check what it found and update."]
        for n, text in enumerate(steps, 1):
            row = tk.Frame(how, bg=BG)
            row.pack(fill="x", pady=3)
            self.label(row, str(n), H(13), HONEY, width=2, anchor="w").pack(side="left")
            self.label(row, text, B(11), CREAM, anchor="w", justify="left", wraplength=760).pack(side="left")
        self.label(wrap, f"Keep your hands off the mouse while it works: the tracker moves the pointer and may "
                         f"click the inventory button. Moving the mouse or pressing {key} again stops the scan, "
                         "and the screens taken so far are still read. Pause any macro first, or it will fight "
                         "the tracker for the mouse.",
                   B(10), MUTED, justify="left", wraplength=800).pack(anchor="w", pady=(10, 0))

        tune = tk.Frame(wrap, bg=BG)
        tune.pack(fill="x", pady=(16, 0))
        self.label(tune, "Scroll", B(11)).pack(side="left")
        spin = tk.Spinbox(tune, from_=1, to=10, textvariable=self.steps_var, width=4, font=B(11), bg=FIELD,
                          fg=CREAM, insertbackground=CREAM, relief="flat", bd=6, buttonbackground=WAX,
                          highlightthickness=2, highlightbackground=LINE, highlightcolor=HONEY,
                          command=self.schedule_save, justify="right")
        spin.pack(side="left", padx=10)
        spin.bind("<KeyRelease>", lambda e: self.schedule_save())
        self.label(tune, "mouse-wheel steps per screen", B(11)).pack(side="left")
        self.label(tune, "Lower it if items get skipped between screens.", B(9), FAINT).pack(side="left", padx=(18, 0))

        actions = tk.Frame(wrap, bg=BG)
        actions.pack(fill="x", pady=(18, 0))
        Btn(actions, "Scan whole inventory in 5 seconds", lambda: self.scan_countdown(5, whole=True),
            "primary", BG).pack(side="left")
        Btn(actions, "Scan one screen in 3 seconds", lambda: self.scan_countdown(3), "secondary",
            BG).pack(side="left", padx=12)
        Btn(actions, "Read a screenshot file\u2026", self.scan_file, "secondary", BG).pack(side="left")

        self.section(wrap, "Scan key", "Works while the game is in front")
        keyrow = tk.Frame(wrap, bg=BG)
        keyrow.pack(fill="x")
        self.label(keyrow, "Press", B(11)).pack(side="left")
        combo = ttk.Combobox(keyrow, textvariable=self.hotkey_var, values=list(VK_KEYS), state="readonly",
                             width=8, style="Hive.TCombobox", font=B(11))
        combo.pack(side="left", padx=10)
        combo.bind("<<ComboboxSelected>>", lambda e: self.apply_hotkey())
        combo.bind("<MouseWheel>", lambda e: self.on_wheel(e) or "break")  # scroll the page, not the choice
        self.label(keyrow, "to", B(11)).pack(side="left")
        for value, text in (("whole", "scan my whole inventory"), ("one", "scan one screen")):
            tk.Radiobutton(keyrow, text=text, value=value, variable=self.mode_var, command=self.on_mode, bg=BG,
                           fg=CREAM, selectcolor=FIELD, activebackground=BG, activeforeground=CREAM, font=B(11),
                           bd=0, highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN,
                           takefocus=1).pack(side="left", padx=(10, 0))
        state = "Ready" if self.hotkey_ok else "This key is taken by another app. Choose a different one."
        self.label(wrap, state, B(10, "bold"), LEAF if self.hotkey_ok else BERRY).pack(anchor="w", pady=(10, 0))
        self.label(wrap, "Pick a key the game doesn't use. Roblox uses F9 and F11, so they aren't offered.",
                   B(9), FAINT).pack(anchor="w", pady=(4, 0))
        tk.Checkbutton(wrap, text="Hide the tracker while it takes screenshots", variable=self.minimize_var,
                       command=self.schedule_save, bg=BG, fg=CREAM, selectcolor=FIELD, activebackground=BG,
                       activeforeground=CREAM, font=B(10), bd=0, highlightthickness=2, highlightbackground=BG,
                       highlightcolor=POLLEN, takefocus=1).pack(anchor="w", pady=(14, 0))
        self.scan_state = self.label(wrap, "", B(10, "bold"), HONEY)
        self.scan_state.pack(anchor="w", pady=(10, 0))

        self.section(wrap, "Last scan")
        if self.last_scan is None:
            self.label(wrap, "No scan yet. Screenshots are saved in the bss_scans folder next to this program.",
                       B(10), MUTED).pack(anchor="w")
        else:
            scan = self.last_scan
            detections, text, pages = scan["detections"], scan["text"], scan["pages"]
            row = tk.Frame(wrap, bg=BG)
            row.pack(fill="x")
            self.scan_preview(row, pages[0][0], [d for d in detections if d.get("page", 0) == 0],
                              520).pack(side="left", anchor="n")
            side = tk.Frame(row, bg=BG)
            side.pack(side="left", padx=28, anchor="n", fill="x", expand=True)
            found = f"Found {len(detections)} item{'s' if len(detections) != 1 else ''}"
            if len(pages) > 1:
                found += f" on {len(pages)} screens"
            self.label(side, found, H(16)).pack(anchor="w")
            self.label(side, scan.get("note") or Path(pages[0][0]).name, B(9), FAINT, justify="left",
                       wraplength=360).pack(anchor="w", pady=(2, 12))
            Btn(side, "Review and update", lambda: self.review(self.last_scan), "primary", BG).pack(anchor="w")
            self.label(side, "Text the scan read", B(10, "bold"), MUTED).pack(anchor="w", pady=(18, 4))
            raw = tk.Text(side, height=12, width=40, bg=FIELD, fg=MUTED, font=B(9), relief="flat", bd=8,
                          wrap="word", highlightthickness=0)
            raw.insert("1.0", text or "(no text)")
            raw.configure(state="disabled")
            raw.pack(anchor="w", fill="x")

        self.history_block(wrap)

        self.section(wrap, "Item pictures", f"{self.icons.available()} of {len(ICON_NAMES)} items have one")
        self.label(wrap, "Put PNG files named after items (for example Moon Charm.png) in a folder and import it, "
                         "or right-click any picture to choose one for that item.", B(10), MUTED,
                   justify="left", wraplength=760).pack(anchor="w")
        Btn(wrap, "Import a folder of pictures\u2026", self.import_pictures, "secondary", BG).pack(anchor="w", pady=(12, 0))

    @staticmethod
    def when_text(t):
        day = time.localtime(t)
        today = time.localtime()
        if day.tm_yday == today.tm_yday and day.tm_year == today.tm_year:
            return "Today " + time.strftime("%H:%M", day)
        yday = time.localtime(time.time() - 86400)
        if (day.tm_year, day.tm_yday) == (yday.tm_year, yday.tm_yday):
            return "Yesterday " + time.strftime("%H:%M", day)
        return time.strftime("%d %b %H:%M", day)

    def history_block(self, parent):
        """The last few scans you saved, with what changed since the one before."""
        self.section(parent, "Scan history", "What changed between your saved scans")
        if not self.history:
            self.label(parent, "Each scan you update from is remembered here. After two scans a few hours apart, "
                               "the Goals and Craft plan pages estimate how long your goals will take.",
                       B(10), MUTED, justify="left", wraplength=760).pack(anchor="w")
            return
        recent = list(enumerate(self.history))[-8:][::-1]
        for k, h in recent:
            row = tk.Frame(parent, bg=BG, pady=8)
            row.pack(fill="x")
            self.label(row, self.when_text(h["t"]), B(10, "bold"), CREAM, width=16, anchor="w").pack(
                side="left", anchor="n")
            if k == 0:
                text, color = f"First scan saved: {len(h['inv'])} items", MUTED
            else:
                # compare each item with the last scan that had it
                before = {}
                for older in self.history[:k]:
                    before.update(older["inv"])
                ch = scan_changes(before, h["inv"])
                if not ch:
                    text, color = "No changes", FAINT
                else:
                    parts = [("+" if d > 0 else "\u2212") + f"{fmt(i, abs(d))} {i}" for i, d in ch[:6]]
                    more = f", and {len(ch) - 6} more" if len(ch) > 6 else ""
                    text, color = ", ".join(parts) + more, CREAM
            self.label(row, text, B(10), color, anchor="w", justify="left", wraplength=640).pack(
                side="left", fill="x")
            tk.Frame(parent, bg=EDGE, height=1).pack(fill="x")
        if len(self.history) > 8:
            self.label(parent, f"Showing the last 8 of {len(self.history)} scans.", B(9), FAINT).pack(
                anchor="w", pady=(6, 0))

    def eta_text(self, names):
        """One sentence: how long the goals' missing materials take at your gathering rate."""
        rates = gather_rates(self.history)
        days, slowest, unknown, _per = time_to_goal(self.inv, names, rates, self.plan_buys())
        _c, short = plan(self.inv, names, self.plan_buys())
        if not short:
            return None, LEAF
        if not rates:
            return ("Scan again in a few hours, then again later, to see how long this will take at your "
                    "gathering rate."), FAINT
        if days is None:
            return "No gathering seen yet for what's missing, so there's no time estimate.", FAINT
        text = f"About {short_days(days)} at your current rate, waiting longest on {slowest}."
        if unknown:
            text += " Not counted (no gathering seen yet): " + ", ".join(unknown[:4]) + (
                "\u2026" if len(unknown) > 4 else "") + "."
        return text, CREAM

    def apply_hotkey(self, quiet=False):
        self.hotkey_ok = self.hotkey.start(self.hotkey_var.get())
        if not quiet:
            self.schedule_save()
            self.refresh_sidebar()
            if self.current == "Scan":
                self.refresh_page()
        return self.hotkey_ok

    def on_mode(self):
        self.schedule_save()

    def show_progress(self, text):
        self.set_status(text)
        if self.current == "Scan" and getattr(self, "scan_state", None) is not None and self.scan_state.winfo_exists():
            self.scan_state.configure(text=text)

    def scan_countdown(self, seconds=3, whole=False):
        if self.scanning:
            return
        if self.minimize_var.get():
            self.root.iconify()
        self._countdown(seconds, whole)

    def _countdown(self, n, whole=False):
        if n > 0:
            where = " and rest the pointer on your item list" if whole else ""
            self.show_progress(f"Scanning in {n}\u2026 Switch to the game{where}.")
            self.root.after(1000, lambda: self._countdown(n - 1, whole))
        elif whole:
            self.start_whole_scan()
        else:
            self.start_scan(capture=True)

    def start_whole_scan(self):
        """Scroll through the inventory under the pointer, screenshot each screen, then read them all."""
        if self.scanning:
            return
        if os.name != "nt":
            messagebox.showerror("Scan didn't start", "The whole-inventory scan only works on Windows.",
                                 parent=self.root)
            return
        self.scanning = True
        self.stop_scan.clear()
        delay = 10
        if self.minimize_var.get() and self.root.state() != "iconic":
            self.root.iconify()
            delay = 400

        def report(text):
            self.events.put(("progress", text))

        def work():
            try:
                paths, reason = auto_scan(self.scroll_steps(), MAX_SCREENS, self.stop_scan, report)
                if not paths:
                    raise RuntimeError(reason + " No screenshots were taken.")
                report(f"Reading {len(paths)} screens\u2026")
                ocrs = run_ocr_many(paths, lambda done, total, stage=None: report(
                    "Reading the item counts\u2026" if stage else f"Reading screen {done} of {total}\u2026"))
                per_page = [parse_ocr(o) for o in ocrs]
                text = "\n\n".join(f"Screen {i + 1}\n{t}" for i, (_d, t) in enumerate(per_page))
                pages = [(o.get("image") or str(p), o) for o, p in zip(ocrs, paths)]
                note = f"{len(paths)} screen{'s' if len(paths) != 1 else ''}. {reason}"
                dets = [d for d, _t in per_page]
                merged = merge_pages(dets)
                if any(d["confidence"] != "high" and d["item"] != "Honey" for d in merged):
                    report("Taking a closer look at the counts it wasn't sure about\u2026")
                    recheck_counts(merged, ocrs, dets)
                self.events.put(("scan", {"pages": pages, "detections": merged, "text": text, "note": note}))
            except Exception as err:  # shown to the user
                self.events.put(("scan_error", str(err)))

        self.root.after(delay, lambda: threading.Thread(target=work, daemon=True).start())

    def scan_file(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a screenshot of your inventory",
                                          filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        if path:
            self.start_scan(image=path)

    def start_scan(self, capture=False, image=None):
        if self.scanning:
            return
        self.scanning = True
        if capture and self.minimize_var.get() and self.root.state() != "iconic":
            self.root.iconify()
            self.root.after(400, lambda: self._scan_thread(capture, image))
        else:
            self._scan_thread(capture, image)

    def _scan_thread(self, capture, image):
        self.set_status("Reading the screenshot\u2026")
        target = None
        if capture:
            SCAN_DIR.mkdir(exist_ok=True)
            target = SCAN_DIR / f"scan_{time.strftime('%Y%m%d_%H%M%S')}.png"

        def work():
            try:
                ocr = run_ocr(image=image, capture=target)
                detections, text = parse_ocr(ocr)
                if any(d["confidence"] != "high" and d["item"] != "Honey" for d in detections):
                    self.events.put(("progress", "Taking a closer look at the counts it wasn't sure about\u2026"))
                    recheck_counts(detections, [ocr], [detections])
                path = ocr.get("image") or str(target or image)
                self.events.put(("scan", {"pages": [(path, ocr)], "text": text, "note": Path(path).name,
                                          "detections": [dict(d, page=0) for d in detections]}))
            except Exception as err:  # OCR failures are shown to the user
                self.events.put(("scan_error", str(err)))

        threading.Thread(target=work, daemon=True).start()

    def poll_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "hotkey":
                    if self.scanning:
                        self.stop_scan.set()  # second press stops a whole-inventory scan
                    elif self.mode_var.get() == "whole":
                        self.root.bell()
                        self.start_whole_scan()
                    else:
                        self.root.bell()
                        self.start_scan(capture=True)
                elif kind.startswith("macro_"):
                    self.macro_event(kind, value)
                elif kind == "progress":
                    self.show_progress(value)
                elif kind == "scan":
                    self.scanning = False
                    self.last_scan = value
                    self.bring_to_front()
                    self.set_status(f"Scan finished: found {len(value['detections'])} items.")
                    if self.current == "Scan":
                        self.refresh_page()
                    self.review(value)
                elif kind == "scan_error":
                    self.scanning = False
                    self.bring_to_front()
                    self.set_status("The scan didn't work.")
                    messagebox.showerror("Scan didn't work", "Windows couldn't read text from the screenshot. Open your "
                                         "inventory so the item names show, then scan again, or read a saved "
                                         f"screenshot file instead.\n\nDetails: {value}",
                                         parent=self.root)
        except queue.Empty:
            pass
        self.root.after(150, self.poll_events)

    def bring_to_front(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def scan_preview(self, parent, path, detections, width, max_height=560):
        """The screenshot, shrunk, with boxes around each name and count that were matched."""
        holder = tk.Frame(parent, bg=FIELD, padx=6, pady=6)
        try:
            img = tk.PhotoImage(master=self.root, file=str(path))
        except tk.TclError:
            self.label(holder, "The screenshot can't be shown here (only PNG and GIF previews are supported).",
                       B(9), MUTED, FIELD, wraplength=width).pack()
            return holder
        factor = max(1, math.ceil(img.width() / width), math.ceil(img.height() / max_height))
        small = img.subsample(factor)
        c = tk.Canvas(holder, width=small.width(), height=small.height(), bg=FIELD, highlightthickness=0)
        c.pack()
        c.create_image(0, 0, image=small, anchor="nw")
        c.image = small
        for d in detections:
            for box, color in ((d["name_box"], HONEY), (d["num_box"], POLLEN)):
                if box:
                    c.create_rectangle(box["x"] / factor - 2, box["y"] / factor - 2,
                                       (box["x"] + box["w"]) / factor + 2, (box["y"] + box["h"]) / factor + 2,
                                       outline=color, width=2)
            if d["name_box"] and d["num_box"]:
                a, b = _center(d["name_box"]), _center(d["num_box"])
                c.create_line(a[0] / factor, a[1] / factor, b[0] / factor, b[1] / factor, fill=HONEY, dash=(3, 2))
        return holder

    def review(self, scan):
        """Show what the scan found; the user picks which numbers to keep."""
        pages, detections = scan["pages"], scan["detections"]
        win = tk.Toplevel(self.root, bg=BG)
        win.title("Review the scan")
        win.geometry("1180x800")
        win.transient(self.root)
        win.grab_set()
        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=36, pady=(26, 10))
        title = "Review the scan" if len(pages) == 1 else f"Review the scan: {len(detections)} items on {len(pages)} screens"
        self.label(head, title, H(22)).pack(anchor="w")
        self.label(head, "Tick the numbers you want to keep. You can correct any value before updating. "
                         "Gold boxes on the screenshot are item names, blue boxes are the counts matched to them."
                         + (" Click an item to see the screen it was found on." if len(pages) > 1 else ""),
                   B(10), MUTED, justify="left", wraplength=1080).pack(anchor="w", pady=(4, 0))
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=36)
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", anchor="n")
        holder = tk.Frame(left, bg=BG)
        holder.pack()
        nav = tk.Frame(left, bg=BG)
        shown = {"page": 0}
        page_label = self.label(nav, "", B(10, "bold"), CREAM)

        def show_page(p):
            shown["page"] = p % len(pages)
            for w in holder.winfo_children():
                w.destroy()
            self.scan_preview(holder, pages[shown["page"]][0],
                              [d for d in detections if d.get("page", 0) == shown["page"]], 480).pack()
            page_label.configure(text=f"Screen {shown['page'] + 1} of {len(pages)}")

        if len(pages) > 1:
            nav.pack(fill="x", pady=(10, 0))
            Btn(nav, "Previous screen", lambda: show_page(shown["page"] - 1), "secondary", BG, B(9, "bold"),
                padx=12, pady=6).pack(side="left")
            page_label.pack(side="left", padx=14)
            Btn(nav, "Next screen", lambda: show_page(shown["page"] + 1), "secondary", BG, B(9, "bold"),
                padx=12, pady=6).pack(side="left")
        show_page(0)
        right = ScrollFrame(body)
        right.pack(side="left", fill="both", expand=True, padx=(28, 0))
        table = right.inner
        table.columnconfigure(2, weight=1)
        for c, t in enumerate(["", "", "Item", "Now", "From scan", ""]):
            self.label(table, t, B(9), FAINT).grid(row=0, column=c, sticky="w", padx=(0, 14), pady=(0, 6))
        rows = []
        if not detections:
            self.label(table, "No item names were recognised. Make sure the inventory is open and the item names "
                              "are visible, then scan again.", B(10), BERRY, wraplength=480, justify="left").grid(
                row=1, column=0, columnspan=6, sticky="w")
        # Work out each row first, then show them by priority: honey, then values to check, then changes
        entries = []
        goal_tree = set()
        for g in self.chosen:
            for i in TARGETS[g]:
                goal_tree |= {i} | _tree(i, set())
        for d in detections:
            item, value = d["item"], d["value"]
            now = self.inv.get(item, 0)
            tick = d["confidence"] != "guess" and value != now
            note = {"high": "", "medium": "Check this value", "guess": "Check this value"}[d["confidence"]]
            if item == "Honey":
                note = ("Read from the honey counter" if d["confidence"] == "high" else
                        "Big number at the top of the screen. Check it")
            if d.get("conflict"):
                note = "Screens disagree. Check it"
            if d.get("sure_after_recheck") and value != now:
                note = "Confirmed on a closer look"
            check = bool(note) and "Check" in note
            if value == now:
                note, check = "Same as now", False
            elif now and value < now * 0.5:
                tick = False  # a big drop is usually a misread digit
                note, check = "Much lower than now. Check it", True
            group = 0 if item == "Honey" else 1 if check else 2 if value != now else 3
            entries.append((group, item not in goal_tree, d, now, tick, note))
        order = {name: i for i, name in enumerate(ITEMS)}
        entries.sort(key=lambda e: (e[0], e[1], order.get(e[2]["item"], 999)))
        headings = {1: "Check these", 2: "Changed", 3: "Same as now"}
        r, last_group = 1, None
        for group, _other, d, now, tick, note in entries:
            if group != last_group and group in headings:
                count = sum(1 for e in entries if e[0] == group)
                self.label(table, f"{headings[group]} ({count})", B(10, "bold"),
                           HONEY if group == 1 else MUTED).grid(row=r, column=0, columnspan=6, sticky="w",
                                                                pady=(16 if r > 1 else 0, 4))
                r += 1
            last_group = group
            item, value = d["item"], d["value"]
            var = tk.BooleanVar(value=tick)
            box = tk.Checkbutton(table, variable=var, bg=BG, fg=CREAM, activebackground=BG, activeforeground=CREAM,
                                 selectcolor=FIELD, bd=0,
                                 highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN,
                                 takefocus=1)
            box.grid(row=r, column=0, padx=(0, 6), pady=6)
            if not rows:
                box.focus_set()
            self.icon(table, item, 24, BG).grid(row=r, column=1, padx=(0, 12))
            name = self.label(table, item, B(10, "bold"), anchor="w")
            name.grid(row=r, column=2, sticky="w")
            if len(pages) > 1:
                name.configure(cursor="hand2")
                name.bind("<Button-1>", lambda e, p=d.get("page", 0): show_page(p))
            self.label(table, fmt(item, now), B(10), MUTED).grid(row=r, column=3, sticky="e", padx=(0, 14))
            e = self.entry(table, width=16, font=B(10))
            e.insert(0, f"{value:,}")
            e.grid(row=r, column=4, padx=(0, 14))
            color = HONEY if group <= 1 else LEAF if note else FAINT
            self.label(table, "" if group == 3 else note, B(9), color).grid(row=r, column=5, sticky="w")
            rows.append((item, var, e, now))
            r += 1

        foot = tk.Frame(win, bg=BG)
        foot.pack(fill="x", padx=36, pady=22)

        def apply():
            changed, snapshot = [], {}
            for item, var, e, now in rows:
                if not var.get():
                    if e.get().replace(",", "").strip() == str(now):
                        snapshot[item] = now  # unticked but the same as now: still a real count for history
                    continue
                try:
                    v = parse_number(e.get())
                except ValueError:
                    messagebox.showerror("Check the numbers", f"{item}: \u201c{e.get()}\u201d isn't a number.",
                                         parent=win)
                    return
                snapshot[item] = v
                if self.inv.get(item) != v:
                    self.inv[item] = v
                    changed.append(item)
            win.destroy()
            if snapshot:
                self.history.append({"t": time.time(), "inv": snapshot})
                self.history = self.history[-HISTORY_KEEP:]
            for item in changed:
                if item in self.inv_rows:
                    self.set_row_value(item)
            self.refresh_sidebar()
            self.save()
            self.set_status(f"Updated {len(changed)} item{'s' if len(changed) != 1 else ''} from the scan.")
            self.refresh_page()

        Btn(foot, "Update ticked items", apply, "primary", BG).pack(side="right")
        Btn(foot, "Cancel", win.destroy, "secondary", BG).pack(side="right", padx=12)
        win.bind("<Escape>", lambda e: win.destroy())

    # ------------------------------------------------------------ pictures

    def choose_picture(self, name):
        path = filedialog.askopenfilename(parent=self.root, title=f"Choose a picture for {name}",
                                          filetypes=[("PNG or GIF", "*.png *.gif")])
        if not path:
            return
        try:
            self.icons.save_picture(name, path)
        except tk.TclError as err:
            messagebox.showerror("Picture not added", f"That file couldn't be opened as a picture.\n\n{err}",
                                 parent=self.root)
            return
        self.set_status(f"New picture saved for {name}.")
        self.rebuild_all()

    def import_pictures(self):
        folder = filedialog.askdirectory(parent=self.root, title="Choose a folder of item pictures")
        if not folder:
            return
        added, skipped = [], []
        for f in sorted(Path(folder).iterdir()):
            if f.suffix.lower() not in (".png", ".gif"):
                continue
            stem = re.sub(r"[_ ]?\d+$", "", f.stem)  # Moon_Charm_80 -> Moon_Charm
            name = ALIASES.get(_key(stem)) or (stem if stem in TARGETS else None)
            if name is None:
                name = next((g for g in TARGETS if _key(g) == _key(stem)), None)
            if name is None or name in added:
                skipped.append(f.name) if name is None else None
                continue
            try:
                self.icons.save_picture(name, f)
                added.append(name)
            except tk.TclError:
                skipped.append(f.name)
        msg = f"Added pictures for {len(added)} items."
        if skipped:
            msg += f"\n\nThese files didn't match an item name: {', '.join(skipped[:12])}"
        messagebox.showinfo("Pictures imported", msg, parent=self.root)
        self.rebuild_all()

    # ------------------------------------------------------------ save / load

    def load(self):
        inv = dict(DEFAULT_INVENTORY)
        chosen, goal, settings = list(DEFAULT_GOALS), ALL_GOALS, {}
        quests = {"counts": {}, "done": set()}
        if SAVE_FILE.exists():
            try:
                saved = json.loads(SAVE_FILE.read_text(encoding="utf-8"))
                for k, v in saved.get("inventory", {}).items():
                    if k in inv:
                        inv[k] = int(v)
                if isinstance(saved.get("goals"), list):
                    chosen = [g for g in TARGETS if g in saved["goals"]]
                q = saved.get("quests") or {}
                quests["counts"] = {g: max(0, int(v)) for g, v in (q.get("counts") or {}).items() if g in COUNTERS}
                quests["done"] = {t for t in (q.get("done") or []) if isinstance(t, str)}
                # older save files only had a tick for the 250 quests
                old = dict(saved.get("quests_done") or {})
                if saved.get("bucko_done"):
                    old.setdefault("Tide Popper", True)
                for g, ticked in old.items():
                    if ticked and g in QUESTS:
                        quests["counts"].setdefault(QUESTS[g][0], QUESTS_NEEDED)
                if saved.get("goal") in TARGETS:
                    goal = saved["goal"]
                settings = saved.get("settings", {}) or {}
                history = []
                for h in saved.get("history") or []:
                    try:
                        history.append({"t": float(h["t"]),
                                        "inv": {k: int(v) for k, v in h["inv"].items() if k in inv}})
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue  # skip a damaged entry, keep the rest
                settings["_history"] = history[-HISTORY_KEEP:]
                if settings.get("hotkey") not in VK_KEYS:
                    settings.pop("hotkey", None)
                if settings.get("mode") not in ("whole", "one"):
                    settings.pop("mode", None)
                try:
                    settings["steps"] = min(10, max(1, int(settings.get("steps", 3))))
                except (TypeError, ValueError):
                    settings["steps"] = 3
                for key, low, high, default in (("rj_price", RJ_SHOP_START, RJ_SHOP_CAP, RJ_SHOP_CAP),
                                                ("ticket_price", 0, 10**15, 0)):
                    try:
                        settings[key] = min(high, max(low, int(settings.get(key, default))))
                    except (TypeError, ValueError):
                        settings[key] = default
            except (json.JSONDecodeError, OSError, ValueError, TypeError, AttributeError):
                messagebox.showwarning("Saved numbers not loaded",
                                       "bss_progress.json couldn't be read, so the starting numbers are shown.")
        return inv, chosen, quests, goal, settings

    def scroll_steps(self):
        try:
            return min(10, max(1, int(self.steps_var.get())))
        except ValueError:
            return 3

    def schedule_save(self):
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.set_status("Saving\u2026")
        self.save_job = self.root.after(800, self.save)

    def save(self):
        if self.save_job:
            self.root.after_cancel(self.save_job)
            self.save_job = None
        data = {"inventory": self.inv, "goals": self.chosen,
                "quests": {"counts": self.quest_counts, "done": sorted(self.quest_ticks)},
                "goal": self.goal_var.get(), "history": self.history[-HISTORY_KEEP:],
                "settings": {"hotkey": self.hotkey_var.get(), "minimize": self.minimize_var.get(),
                             "mode": self.mode_var.get(), "steps": self.scroll_steps(),
                             "buy_gumdrops": self.buy_gumdrops_var.get(), "rj_price": self.rj_price,
                             "ticket_price": self.ticket_price}}
        try:
            SAVE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as err:
            self.set_status(f"Couldn't save: {err}")
            return
        self.set_status(f"Saved at {time.strftime('%H:%M')}")

    def on_close(self):
        try:
            focused = self.root.focus_get()
            if focused is not None:
                focused.event_generate("<FocusOut>")  # a number still being typed counts
        except (tk.TclError, KeyError):
            pass
        if self.save_job:
            self.save()
        self.hotkey.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()
