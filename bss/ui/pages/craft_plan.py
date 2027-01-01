"""The Craft plan page: what you can blend now, what is still to collect, all the steps, and buying it.

Each of these is a tab with one sentence at the top that answers it. The goal the plan is for is in the top bar.
"""

import math
import tkinter as tk
from types import SimpleNamespace

from bss.paths import CRAFT_MINUTES
from bss.tracker.data import ALL_GOALS, QUESTS, QUESTS_NEEDED, RECIPES, RJ_SHOP_CAP, RJ_SHOP_START
from bss.tracker.planning import (
    craft_order,
    craftable_now,
    fmt,
    gather_rates,
    parse_number,
    plan,
    shopping,
    short_days,
    short_honey,
    short_number,
    time_to_goal,
)
from bss.ui import theme
from bss.ui.widgets import (
    B,
    BERRY,
    BG,
    Btn,
    Card,
    Choice,
    CREAM,
    EDGE,
    Entry,
    FAINT,
    G,
    GLYPH,
    H,
    HONEY,
    HONEY_DIM,
    LEAF,
    MUTED,
    PAGE_PAD,
    PAGE_WIDTH,
    POLLEN,
    S,
    Segments,
    Switch,
    WAX,
    Words,
    counted,
    draw_badge,
    on_click,
    round_rect,
    surface,
)

NOW, COLLECT, STEPS, BUY = "Blend now", "Still to collect", "All steps", "Buy"
PLAN_TABS = (NOW, COLLECT, STEPS, BUY)
SETTINGS = 412  # width of the prices, where they are beside the shopping list:
BESIDE = 860    # in a column at least this wide


# ---------------------------------------------------------------- parts this page and the Quests page draw with

class DrawnRow(tk.Canvas):
    """A row of text and pictures on one canvas (a label for each would be a window each). paint(row, width) draws
    it and returns how tall it is. With a command all of it is a button: pointer, Tab, Enter, Space."""

    def __init__(self, parent, paint, command, width, over=WAX):
        super().__init__(parent, width=60, height=20, bg=surface(parent), highlightthickness=0, bd=0)
        self.paint, self.wide, self.over = paint, int(width), over
        self.on = self.hover = self.focus = False
        self.redraw()
        self.bind("<Configure>", self._fit)
        if command:
            on_click(self, command, self._state)

    def _fit(self, event):
        if event.width != self.wide:
            self.wide = event.width
            self.redraw()

    def _state(self, hover, focus):
        self.hover, self.focus = hover, focus
        self.redraw()

    def redraw(self):
        self.delete("all")
        tall = self.paint(self, self.wide)
        if int(self["height"]) != tall:
            self.configure(height=tall)
        fill = HONEY_DIM if self.on else self.over if self.hover else None
        if fill or self.focus:
            back = self.create_image(0, 0, anchor="nw", image=round_rect(
                self, self.wide, tall, 8, fill or surface(self), POLLEN if self.focus else None, 2))
            self.tag_lower(back)

    def bar(self, x0, x1, y, share, color=HONEY, tall=6):
        """Progress, from x0 to x1."""
        wide = int(x1 - x0)
        if wide < 2 * tall:
            return
        self.create_image(x0, y - tall / 2, anchor="nw", image=round_rect(self, wide, tall, tall / 2, EDGE))
        if share > 0:
            self.create_image(x0, y - tall / 2, anchor="nw", image=round_rect(
                self, max(tall, round(wide * min(1, share))), tall, tall / 2, color))


class Columns(tk.Frame):
    """Things of the same size in as many columns as there is room for. Make them with this as their parent, then
    call lay(width). down: read each column from top to bottom (else row by row)."""

    def __init__(self, parent, narrow, most, gap=24, down=False, fit=None):
        super().__init__(parent, bg=surface(parent))
        self.narrow, self.most, self.gap, self.down, self.fit = narrow, most, gap, down, fit
        self.shape = None
        self.bind("<Configure>", lambda e: self.lay(e.width))

    def count(self, width):
        return max(1, min(self.most, int((width + self.gap) // (self.narrow + self.gap))))

    def lay(self, width):
        n, things = self.count(width), self.winfo_children()
        if self.fit:
            self.fit((width - self.gap * (n - 1)) // n)
        if self.shape == (n, len(things)):
            return
        for c in range(self.most):
            self.columnconfigure(c, weight=1 if c < n else 0, uniform="same" if c < n else "")
        rows = max(1, -(-len(things) // n))
        for k, w in enumerate(things):
            row, col = (k % rows, k // rows) if self.down else (k // n, k % n)
            w.grid(row=row, column=col, sticky="ew", padx=(0 if col == 0 else self.gap / 2,
                                                          0 if col == n - 1 else self.gap / 2))
        self.shape = (n, len(things))


def shorten(widget, text, font, width):
    """The text, cut off with an ellipsis if it is wider than there is room for."""
    if theme.measure(widget, text, font) <= width:
        return text
    while text and theme.measure(widget, text + "\u2026", font) > width:
        text = text[:-1]
    return text.rstrip() + "\u2026"


def keep_in_place(sf, widget, change):
    """Make a change on a page without this widget moving on the screen."""
    before = widget.winfo_rooty()
    change()
    sf.update_idletasks()
    moved = widget.winfo_rooty() - before
    if moved:
        sf.jump(sf.offset + moved)


def blend_time(amount):
    """How long the Blender is busy with this many."""
    minutes = amount * CRAFT_MINUTES
    if minutes < 120:
        return f"{minutes} minutes"
    hours = minutes / 60
    if hours < 48:
        return f"{hours:.0f} hours"
    return f"{hours / 24:,.0f} days" if hours < 730 * 24 else f"{hours / 24 / 365:,.0f} years"


def in_words(names):
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def first_few(names, most=4):
    return names if len(names) <= most + 1 else names[:most] + [f"{len(names) - most} more"]


class CraftPlanPage:
    """Mixed into App."""

    plan_tab = NOW

    # ------------------------------------------------------------ what the page shows

    def plan_buys(self):
        return {"Gumdrops"} if self.buy_gumdrops_var.get() else set()

    def plan_facts(self):
        """Everything the tabs need, from the numbers as they are now."""
        names, buys = self.plan_targets(), self.plan_buys()
        crafts, short = plan(self.inv, names, buys)
        steps = craft_order(crafts)
        ready = {item: n for item, n, _useful in craftable_now(self.inv, names)}
        days, slowest, unknown, per_item = time_to_goal(self.inv, names, gather_rates(self.history), buys)
        quests = [(g, QUESTS[g][0], self.quest_counts.get(QUESTS[g][0], 0)) for g in names if g in QUESTS]
        return SimpleNamespace(
            names=names, crafts=crafts, short=short, steps=steps, ready=ready,
            now=[(item, need) for item, need in steps if item in ready],
            extra=[(item, n) for item, n in ready.items() if item not in crafts],
            days=days, slowest=slowest, unknown=unknown, per_item=per_item,
            quests=[q for q in quests if q[2] < QUESTS_NEEDED])

    def plan_width(self):
        """How wide the page's column is, or will be when it shows."""
        wide = self.content.winfo_width()
        return min(PAGE_WIDTH, (wide if wide > 300 else 1076) - 2 * PAGE_PAD)

    def build_craft_plan(self, page):
        self.plan_tabs = None
        tools = self.page_tools(page)
        if len(self.chosen) == 1:
            self.label(tools, f"Plan for {self.chosen[0]}", B(10), MUTED).pack(side="left")
        elif self.chosen:
            every = "Both goals" if len(self.chosen) == 2 else f"All {len(self.chosen)} goals"
            now = self.goal_var.get() if self.goal_var.get() in self.chosen else every
            Choice(tools, [every] + self.chosen, now, lambda v: self.set_goal(ALL_GOALS if v == every else v),
                   width=17, font=B(10), pictures=lambda v: self.icons.get(v, 24)).pack(side="left")
        head = None
        if self.chosen:
            top = tk.Frame(page, bg=BG)
            top.pack(fill="x", padx=(0, 14))  # as wide as the page without its scroll bar
            head = tk.Frame(top, bg=BG)
            head.pack(fill="x", pady=(0, 8))
            self.plan_tabs = Segments(head, [(t, t) for t in PLAN_TABS], self.plan_tab,
                                      lambda t: self.navigate("Craft plan", t))
        self.plan_box = self.page_area(page)
        self.plan_scroll = page.scroll
        if head:
            self._keep_width(page.scroll, head)
        self.render_plan()

    def open_craft_plan(self, item, built):
        """item: one of the tabs. Going back goes to the tab you came from."""
        changed = item in PLAN_TABS and item != self.plan_tab
        if changed:
            self.plan_tab = item
        self.state = ("Craft plan", self.plan_tab)
        if self.back_stack and self.back_stack[-1][:2] == self.state:
            self.back_stack.pop()  # the same place twice in a row
        if changed and built:
            self.render_plan()
            self.plan_scroll.jump(0)
        elif item is None and built and self.current == "Craft plan":  # the sidebar, on the page itself: to its top
            self.plan_scroll.to_end(-1)

    def render_plan(self):
        """Draw the open tab, and the numbers in the tabs."""
        box = self.plan_box
        for w in box.winfo_children():
            w.destroy()
        self.shop_box = None
        if not self.chosen:
            self.plan_no_goals(box)
            return
        p = self.plan_facts()
        if not p.steps and not p.short:
            self.plan_tabs.pack_forget()
            self.plan_all_done(box, p)
            return
        self.plan_tabs.pack(anchor="w")
        self.plan_tabs.pick(self.plan_tab, tell=False)
        self.show_plan_counts(p)
        {NOW: self.plan_now_tab, COLLECT: self.plan_collect_tab, STEPS: self.plan_steps_tab,
         BUY: self.plan_buy_tab}[self.plan_tab](box, p)

    def show_plan_counts(self, p):
        for tab, n in ((NOW, len(p.now)), (COLLECT, len(p.short) + len(p.quests)), (STEPS, len(p.steps))):
            self.plan_tabs.buttons[tab].configure(text=f"{tab}  {n}")

    def plan_changed(self):
        """Another goal, or what you buy: the numbers and the open tab again, from the top."""
        self.schedule_save()
        if self.current == "Craft plan":
            self.render_plan()
            self.plan_scroll.jump(0)

    def set_goal(self, option):
        self.goal_var.set(option)
        self.plan_changed()

    # ------------------------------------------------------------ parts

    def answer(self, box, text, note=None, color=CREAM):
        """The sentence a tab starts with, and what goes with it."""
        Words(box, text, H(22), color, most=PAGE_WIDTH).pack(fill="x", pady=(10, 0))
        if note:
            Words(box, note, B(11), MUTED).pack(fill="x", pady=(4, 0))
        tk.Frame(box, bg=BG, height=18).pack()

    def put_icon(self, c, x, y, item, size):
        img = self.icons.get(item, size)
        if img is not None:
            c.img = img
            c.create_image(x, y, image=img)
        else:
            draw_badge(c, x, y, size / 2 - 1, item)

    def item_row(self, parent, item, paint, command, width):
        """A row about an item; right-click changes its picture."""
        row = DrawnRow(parent, paint, command, width)
        row.bind("<Button-3>", lambda e: self.picture_menu(e, item))
        return row

    def table_head(self, box, names, width):
        """Small names over columns of numbers: (name, how far its right edge is from the right side)."""
        def paint(c, w):
            for name, x in names:
                c.create_text(w - x, 8, text=name, font=B(9), fill=FAINT, anchor="e")
            return 20
        DrawnRow(box, paint, None, width).pack(fill="x")

    def link_line(self, box, text, button, command, above=20):
        """A sentence with somewhere to go after it."""
        line = tk.Frame(box, bg=BG)
        line.pack(fill="x", pady=(above, 0))
        self.label(line, text, B(10), MUTED).pack(side="left")
        Btn(line, button, command, "quiet").pack(side="left", padx=(6, 0))

    # ------------------------------------------------------------ no goals, and nothing left

    def plan_no_goals(self, box):
        self.answer(box, "Choose what you're going for", "The plan then shows what to blend for it, what to collect "
                                                         "and how long that takes.")
        Btn(box, "Choose goals", lambda: self.navigate("Goals"), "primary").pack(anchor="w")
        ready = [(item, n) for item, n, _useful in craftable_now(self.inv, [])]
        self.plan_extra(box, ready, "You can blend these now", None)

    def plan_all_done(self, box, p):
        self.answer(box, "Nothing left to blend or collect", f"You have every material for the {in_words(p.names)}.",
                    LEAF)
        if p.quests:
            wide = self.plan_width()
            self.table_head(box, [("Still needed", 12)], wide)
            for quest in p.quests:
                self.quest_row(box, *quest, False, wide).pack(fill="x")
        else:
            Btn(box, "Open your goals", lambda: self.navigate("Goals")).pack(anchor="w")
        self.plan_extra(box, p.extra, "You can blend these now", "Your goals don't need them")

    # ------------------------------------------------------------ blend now

    def plan_now_tab(self, box, p):
        wide = self.plan_width()
        if p.now:
            some, waiting = len(p.now), len(p.steps) - len(p.now)
            notes = ["Each number is for making that one first, because they share ingredients."] if some > 1 else []
            if waiting:
                notes.append(f"{waiting} more item{' waits' if waiting == 1 else 's wait'} for ingredients.")
            self.answer(box, f"You can blend {some} items now" if some > 1 else f"You can blend {p.now[0][0]} now",
                        " ".join(notes))
            grid = Columns(box, 330, 2)
            grid.pack(fill="x")
            each = (wide - grid.gap * (grid.count(wide) - 1)) // grid.count(wide)
            for item, need in p.now:
                self.now_row(grid, item, need, p.ready[item], each)
            grid.lay(wide)
            self.link_line(box, "Blended something? Scan your inventory again, so the plan counts it.",
                           "Go to Scan", lambda: self.navigate("Scan"), 24)
        elif p.steps:
            self.answer(box, "Nothing to blend yet", "None of the items your plan needs has all its ingredients.")
            Btn(box, "See what to collect", lambda: self.navigate("Craft plan", COLLECT)).pack(anchor="w")
        else:
            self.answer(box, "Nothing left to blend", "You already own every crafted material.", LEAF)
            Btn(box, "See what to collect", lambda: self.navigate("Craft plan", COLLECT)).pack(anchor="w")
        self.plan_extra(box, p.extra, "You could also blend", "Not needed for this plan")

    def now_row(self, parent, item, need, most, width):
        enough = most >= need
        first_out = min(RECIPES[item], key=lambda i: self.inv.get(i, 0) // RECIPES[item][i])
        note = f"Up to {most:,}" if enough else f"Limited by {first_out}"

        def paint(c, w):
            self.put_icon(c, 30, 30, item, 40)
            c.create_text(w - 12, 20, text=f"{min(need, most):,}", font=H(15), fill=LEAF if enough else CREAM,
                          anchor="e")
            c.create_text(w - 12, 40, text="all you need" if enough else f"of {need:,} needed", font=B(9), fill=MUTED,
                          anchor="e")
            c.create_text(64, 20, text=item, font=S(11), fill=CREAM, anchor="w")
            c.create_text(64, 40, text=shorten(c, note, B(9), w - 180), font=B(9), fill=MUTED, anchor="w")
            return 60
        return self.item_row(parent, item, paint, lambda: self.navigate("Recipes", item), width)

    def plan_extra(self, box, items, title, note):
        """What else has all its ingredients, small: it isn't part of the plan."""
        if not items:
            return
        self.section(box, title, note)
        wide = self.plan_width()
        grid = Columns(box, 220, 4, 24)
        grid.pack(fill="x")
        n = grid.count(wide)
        for item, most in items:
            def paint(c, w, item=item, most=most):
                self.put_icon(c, 22, 20, item, 24)
                c.create_text(44, 20, text=item, font=B(10), fill=CREAM, anchor="w")
                c.create_text(w - 10, 20, text=f"up to {most:,}", font=B(9), fill=MUTED, anchor="e")
                return 40
            self.item_row(grid, item, paint, lambda i=item: self.navigate("Recipes", i), (wide - 24 * (n - 1)) // n)
        grid.lay(wide)

    # ------------------------------------------------------------ still to collect

    def plan_collect_tab(self, box, p):
        wide = self.plan_width()
        if not p.short:
            self.answer(box, "Nothing left to collect", "You have every raw material for the steps that are left.",
                        LEAF)
            Btn(box, "See all steps", lambda: self.navigate("Craft plan", STEPS)).pack(anchor="w")
        elif p.days is not None:
            note = f"At your current rate. {p.slowest} takes longest."
            if p.unknown:
                note += f" Not counted, because no gathering was seen yet: {in_words(first_few(p.unknown))}."
            self.answer(box, f"About {short_days(p.days)} of collecting", note)
        else:
            things = len(p.short) + len(p.quests)
            self.answer(box, f"{things} thing{'s' if things != 1 else ''} still to collect",
                        "No gathering of these seen yet, so there's no time estimate." if gather_rates(self.history)
                        else "For a time estimate, scan your inventory now and again in a few hours.")
        if p.short or p.quests:
            timed = p.days is not None  # else there is no column for it
            if not p.short:
                tk.Frame(box, bg=BG, height=24).pack()
            self.table_head(box, [("Still needed", 128), ("Time left", 12)] if timed else [("Still needed", 12)], wide)
            slowest_first = sorted(p.short.items(), key=lambda kv: (-p.per_item.get(kv[0], 0), -kv[1]))
            for item, amount in slowest_first:
                have = self.inv.get(item, 0)
                self.progress_row(box, item, item, f"{fmt(item, have)} of {fmt(item, have + amount)}",
                                  have / (have + amount), fmt(item, amount), timed and (
                                      short_days(p.per_item[item]) if item in p.per_item else "not known yet"),
                                  lambda i=item: self.navigate("Inventory", i), wide).pack(fill="x")
            for quest in p.quests:
                self.quest_row(box, *quest, timed, wide).pack(fill="x")
        for_sale = [r["item"] for r in shopping(p.short, 0, self.rj_price)[0]]
        if for_sale:
            self.link_line(box, f"{in_words(for_sale)} can be bought instead.", "See what it costs",
                           lambda: self.navigate("Craft plan", BUY), 24)

    def quest_row(self, parent, goal, giver, count, timed, width):
        return self.progress_row(parent, giver, f"{giver} quests", f"{count:,} of {QUESTS_NEEDED} for the {goal}",
                                 count / QUESTS_NEEDED, f"{QUESTS_NEEDED - count:,}", timed and "",
                                 lambda: self.navigate("Quests", giver), width)

    def progress_row(self, parent, item, name, note, share, left, time, command, width):
        """Something to collect: how far you are, how many are left, and how long that takes (False: no such column)."""
        def paint(c, w):
            end = w - (12 if time is False else 128)
            if item:
                self.put_icon(c, 30, 30, item, 40)
            else:
                c.create_text(30, 30, text=GLYPH["quests"], font=G(19), fill=MUTED)
            c.create_text(64, 21, text=name, font=S(11), fill=CREAM, anchor="w")
            c.create_text(64, 41, text=note, font=B(9), fill=MUTED, anchor="w")
            c.bar(270, end - 108, 30, share)
            c.create_text(end, 30, text=left, font=H(15), fill=CREAM, anchor="e")
            if time:
                known = time[0].isdigit()
                c.create_text(w - 12, 31, text=time, font=B(11) if known else B(10), fill=CREAM if known else FAINT,
                              anchor="e")
            return 60
        if item:
            return self.item_row(parent, item, paint, command, width)
        return DrawnRow(parent, paint, command, width)

    # ------------------------------------------------------------ all steps

    def plan_steps_tab(self, box, p):
        wide = self.plan_width()
        if not p.steps:
            self.answer(box, "Nothing left to blend", "You already own every crafted material.", LEAF)
            return
        total = sum(p.crafts.values())
        steps = f"{len(p.steps)} step{'s' if len(p.steps) != 1 else ''}"
        self.answer(box, f"{steps}, {blend_time(total)} in the Blender",
                    f"{total:,} crafts at {CRAFT_MINUTES} minutes each. Go from top to bottom: later steps use what "
                    "earlier ones make.")
        longest, most = max(p.steps, key=lambda kv: kv[1])
        if longest == "Gumdrops" and most * 2 > total:
            self.link_line(box, f"Gumdrops alone take {blend_time(most)}. Tickets can buy them instead.",
                           "See what it costs", lambda: self.navigate("Craft plan", BUY), 0)
            tk.Frame(box, bg=BG, height=20).pack()
        self.table_head(box, [("You can make now", 116), ("Blender time", 12)], wide)
        numbers = max(theme.measure(box, f"{amount:,}", H(15)) for _item, amount in p.steps)
        for n, (item, amount) in enumerate(p.steps, 1):
            self.step_row(box, n, item, amount, p.ready.get(item, 0), numbers, wide).pack(fill="x")
        notes = ["The Blender's honey fees aren't counted."]
        if len(p.names) > 1:
            notes.insert(0, f"Your stock goes to your goals in this order: {', '.join(p.names)}.")
        for k, note in enumerate(notes):
            Words(box, note, B(10), MUTED).pack(fill="x", pady=(20 if k == 0 else 4, 0))

    def step_row(self, parent, n, item, amount, now, numbers, width):
        uses = ", ".join(f"{per * amount:,} {ing}" for ing, per in RECIPES[item].items())
        now, color = ("all", LEAF) if now >= amount else (f"{now:,}", CREAM) if now else ("none yet", FAINT)

        def paint(c, w):
            x = 92 + numbers
            c.create_text(26, 32, text=n, font=H(11), fill=FAINT, anchor="e")
            self.put_icon(c, 58, 32, item, 40)
            c.create_text(x, 22, text=f"{amount:,}", font=H(15), fill=CREAM, anchor="e")
            c.create_text(x + 9, 22, text=item, font=S(11), fill=CREAM, anchor="w")
            text = c.create_text(x + 9, 35, text=uses, font=B(9), fill=MUTED, anchor="nw", width=max(120, w - x - 200))
            c.create_text(w - 116, 32, text=now, font=B(11), fill=color, anchor="e")
            c.create_text(w - 12, 32, text=blend_time(amount), font=B(11), fill=MUTED, anchor="e")
            if n > 1:
                c.create_rectangle(0, 0, w, 1, fill=EDGE, outline="")
            return max(64, c.bbox(text)[3] + 12)
        return self.item_row(parent, item, paint, lambda: self.navigate("Recipes", item), width)

    # ------------------------------------------------------------ buying it

    def plan_buy_tab(self, box, p):
        """The answer on the left, what it depends on (prices, Gumdrops) beside it, or under it in a small window."""
        self.shop_box = left = tk.Frame(box, bg=BG)
        right = Card(box, padx=20, pady=18)
        box.columnconfigure(0, weight=1)
        side_by_side = None

        def lay(width):
            nonlocal side_by_side
            now = width >= BESIDE
            if now != side_by_side:
                side_by_side = now
                left.grid(row=0, column=0, sticky="new", padx=(0, 40 if now else 0))
                right.grid(row=0 if now else 1, column=1 if now else 0, sticky="new", pady=(14 if now else 28, 0))
                box.columnconfigure(1, minsize=SETTINGS if now else 0)
        lay(self.plan_width())
        left.bind("<Configure>", lambda e: lay(box.winfo_width()))
        self.shop_settings(right.body)
        self.show_shopping(p)

    def shop_settings(self, box):
        self.shop_notes = {}
        for attr, name, note in (
                ("rj_price", "Royal Jelly Shop price now", "250K at first, 10K more each time, at most 1M"),
                ("ticket_price", "Ticket Shop price for one ticket", "Leave it at 0 if you don't buy tickets")):
            line = tk.Frame(box, bg=WAX)
            line.pack(fill="x", pady=(0 if attr == "rj_price" else 14, 0))
            e = Entry(line, 10, "right")
            e.insert(0, self.price_text(attr))
            e.pack(side="right", padx=(16, 0))
            words = tk.Frame(line, bg=WAX)
            words.pack(side="left", fill="x", expand=True)
            Words(words, name, B(10), CREAM, most=250).pack(fill="x")
            e.note = Words(words, note, B(9), FAINT, most=250)
            e.note.usual = note
            e.note.pack(fill="x")
            e.bind("<KeyRelease>", lambda ev, w=e: self.check_price(w))
            for what in ("<Return>", "<FocusOut>"):
                e.bind(what, lambda ev, a=attr, w=e: self.set_price(a, w))
        Words(box, "Prices in tickets: Royal Jelly 6, Stinger 10, Magic Bean 20, three Gumdrops 1.", B(9), FAINT,
              most=330).pack(fill="x", pady=(14, 0))
        tk.Frame(box, bg=EDGE, height=1).pack(fill="x", pady=16)
        Switch(box, "Buy Gumdrops with tickets", self.buy_gumdrops_var, self.on_shop_change).pack(anchor="w")
        self.gumdrops_note = Words(box, "", B(9), MUTED, most=330, height=3)  # one height, so nothing moves
        self.gumdrops_note.configure(anchor="nw")
        self.gumdrops_note.pack(fill="x", pady=(4, 0))

    def price_text(self, attr):
        return short_number(getattr(self, attr)) if getattr(self, attr) else "0"

    def show_shopping(self, p):
        """What to buy and what it costs, with the prices as they are now. Only this is drawn again when one changes."""
        box = self.shop_box
        for w in box.winfo_children():
            w.destroy()
        tickets = self.inv.get("Ticket", 0)
        rows, total = shopping(p.short, tickets, self.rj_price, self.ticket_price)
        if rows:
            price = [counted(total["tickets_needed"], "ticket")] if total["tickets_needed"] else []
            price += [f"{short_honey(total['honey'])} honey"] if total["honey"] else []
            sold = {r["item"] for r in rows} | {"Honey"}
            rest = [i for i, _n in sorted(p.short.items(), key=lambda kv: -kv[1]) if i not in sold]
            self.answer(box, in_words(price), "This is the cheapest way." + (
                f" Not for sale: {in_words(first_few(rest))}." if rest else ""))
            for r in rows:
                self.shop_row(box, r).pack(fill="x")
        else:
            self.answer(box, "Nothing to buy", "None of what's missing is sold for tickets."
                        if p.short else "You have every raw material already.")
        missing = total["tickets_to_buy"]
        line = tk.Frame(box, bg=BG)
        line.pack(fill="x", pady=(16, 0))
        text, color = f"You have {counted(tickets, 'ticket')}.", CREAM
        if rows and missing:
            text = f"You have {counted(tickets, 'ticket')}, so {missing:,} more to earn or buy."
        elif rows:
            text, color = f"You have {counted(tickets, 'ticket')}, which is enough.", LEAF
        self.label(line, text, B(11), color).pack(side="left")
        Btn(line, "Change", lambda: self.navigate("Inventory", "Ticket"), "quiet").pack(side="left", padx=(6, 0))
        if missing and not total["ticket_price_known"]:
            Words(box, "Fill in the Ticket Shop's price to count those tickets in the honey too.", B(10), MUTED).pack(
                fill="x", pady=(2, 0))

        blended = plan(self.inv, p.names)[0].get("Gumdrops", 0)
        if not blended:
            note = "Your plan needs no more Gumdrops."
        elif "Gumdrops" in self.plan_buys():
            note = f"You buy {blended:,}. Blending them would take {blend_time(blended)}."
        else:
            note = (f"Now you blend {blended:,}. That takes {blend_time(blended)} and {blended * 3:,} each of "
                    "Pineapple, Strawberry and Blueberry. In the Gumdrop Shop they cost "
                    f"{counted(math.ceil(blended / 3), 'ticket')}.")
        self.gumdrops_note.configure(text=note)

    def shop_row(self, parent, r):
        how = r["how"].split("; ")
        how = "\n".join(h[0].upper() + h[1:] for h in how)

        def paint(c, w):
            self.put_icon(c, 30, 32, r["item"], 40)
            c.create_text(64, 23, text=f"{r['need']:,} {r['item']}", font=S(11), fill=CREAM, anchor="w")
            text = c.create_text(64, 35, text=how, font=B(10), fill=MUTED, anchor="nw", width=max(120, w - 76))
            return max(64, c.bbox(text)[3] + 12)
        wide = self.plan_width()
        return self.item_row(parent, r["item"], paint, None, wide - SETTINGS - 40 if wide >= BESIDE else wide)

    def check_price(self, entry):
        """The number in a price box, or None: then the box and the line under its name say so."""
        try:
            value = parse_number(entry.get())
        except ValueError:
            entry.bad()
            entry.note.configure(text="That isn't a number. Try 750K.", fg=BERRY)
            return None
        entry.bad(False)
        entry.note.configure(text=entry.note.usual, fg=FAINT)
        return value

    def set_price(self, attr, entry):
        value = self.check_price(entry)
        if value is None or entry.get() == self.price_text(attr):  # what it shows is rounded: 1.23M
            return
        if attr == "rj_price":
            value = min(RJ_SHOP_CAP, max(RJ_SHOP_START, value))
        changed = getattr(self, attr) != value
        setattr(self, attr, value)
        if entry.get() != self.price_text(attr):
            entry.delete(0, "end")
            entry.insert(0, self.price_text(attr))
        if changed:
            self.schedule_save()
            self.shop_changed(entry)

    def on_shop_change(self):
        self.schedule_save()
        self.shop_changed(self.gumdrops_note)

    def shop_changed(self, widget):
        """Draw what follows from the prices again. The box or switch you just used stays where it is."""
        if self.shop_box is None or not self.shop_box.winfo_exists():
            return
        p = self.plan_facts()
        self.show_plan_counts(p)
        keep_in_place(self.plan_scroll, widget, lambda: self.show_shopping(p))
