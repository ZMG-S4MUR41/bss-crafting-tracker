"""The Inventory page: how many you have of everything.

Each group of items is one canvas: pictures, names, notes and number boxes are drawn on it, and the one real text box
of the group stands where you are typing. Forty text boxes took a second to draw; this takes none, and scrolls as one
piece. The rows stand in one, two or three columns, as the window allows.
"""

import re
import tkinter as tk

from bss.tracker.data import RECIPES, TARGETS
from bss.tracker.planning import USED_IN, fmt, item_groups, parse_number, plan
from bss.ui.theme import measure, round_points, shapes
from bss.ui.widgets import (
    B, BERRY, BG, Btn, CREAM, EDGE, Entry, FAINT, FIELD, HONEY_DIM, LEAF, LINE, MUTED, PAGE_PAD, POLLEN, S,
    Segments, Words, draw_badge, later, mix, round_rect, tip_for,
)

INSET = 8           # rows reach this much past their text on both sides, for the colour behind them
WIDEST = 1600       # wider than other pages: a third column of numbers is worth it


# ---------------------------------------------------------------- drawing on a canvas (the Recipes page uses these too)

def draw_item(canvas, icons, name, size, x, y, tags=()):
    """An item's picture, centred on x, y."""
    img = icons.get(name, size)
    if img is not None:
        canvas.create_image(x, y, image=img, tags=tags)
    else:
        draw_badge(canvas, x, y, size / 2 - 1, name, tags)


def draw_recipe_mark(canvas, x, y, color, behind, tags=()):
    """The small page after the name of something that has a recipe. x is its left side."""
    pic = shapes(canvas, ("recipe mark", color, behind), 10, 12, [
        (round_points(0, 0, 10, 12, 2), color), (round_points(1.2, 1.2, 8.8, 10.8, 1), behind),
        ([3, 3.6, 7, 3.6, 7, 4.8, 3, 4.8], color), ([3, 6.2, 7, 6.2, 7, 7.4, 3, 7.4], color)])
    canvas.create_image(round(x), round(y), image=pic, anchor="w", tags=tags)


def draw_check(canvas, x, y, tags=()):
    """A tick for enough. x is its left side. (The glyph of the icon font changes its colour from place to place.)"""
    pic = shapes(canvas, ("tick",), 12, 10, [([0.6, 5.2, 2.0, 3.8, 5.0, 6.8, 3.6, 8.2], LEAF),
                                             ([3.6, 8.2, 2.8, 6.9, 9.8, 0.9, 11.0, 2.1], LEAF)])
    canvas.create_image(round(x), round(y), image=pic, anchor="w", tags=tags)


def cut(widget, text, font, room):
    """The text, or as much of its beginning as fits in room pixels."""
    if measure(widget, text, font) <= room:
        return text
    while text and measure(widget, text + "\u2026", font) > room:
        text = text[:-1]
    return text.rstrip() + "\u2026"


# ---------------------------------------------------------------- numbers

UNFINISHED = re.compile(r"\s*[\d,]*\.\d*\s*")  # 2.38 on its way to 2.38T


def what_to_type(text):
    """What is wrong with a number that can't be read, said so that you can put it right."""
    if UNFINISHED.fullmatch(text):
        return "Add K, M, B or T, like 2.38T"
    if text.strip().startswith("-"):
        return "Type 0 or more"
    return "Not a number. Type 1500 or 2.38T"


def names(some):
    return some[0] if len(some) == 1 else f"{', '.join(some[:-1])} and {some[-1]}"


def used_for(item, others="goals"):
    """What an item is good for, when no goal of yours asks for it."""
    recipes, goals = USED_IN.get(item, []), [g for g in TARGETS if item in TARGETS[g]]
    if recipes:
        return f"Used in {names(recipes) if len(recipes) < 3 else f'{len(recipes)} recipes'}"
    if goals:
        return f"For {names(goals) if len(goals) < 3 else f'{len(goals)} {others}'}"
    return "Spent in the ticket shops" if item == "Ticket" else "Not used in other recipes"


class ItemGrid(tk.Canvas):
    """The rows of one group.

    With the keyboard: Tab and Enter go from box to box, the arrows up and down. Before the first box Tab stops once at
    the names that open a recipe; there the arrows go from one to the next.
    """

    TALL = 60       # a row
    GAP = 40        # between two columns
    COLUMN = 430    # a column is never narrower
    BOX = 150, 34   # the number boxes
    TEXT = 54       # where the names start

    def __init__(self, parent, app, items):
        super().__init__(parent, bg=BG, highlightthickness=0, bd=0, height=self.TALL * ((len(items) + 1) // 2),
                         takefocus=1)
        self.app, self.items, self.shown, self.columns = app, items, list(items), 1
        self.wide = 0        # the width it was drawn for
        self.notes = {}      # item -> (what counts, the rest of the sentence, its colour)
        self.wrong = {}      # item -> (what was typed, what to type instead)
        self.links = {}      # item -> where its name is, if it has a recipe
        self.over = None, None       # what the pointer is on: "link" or "box", item
        self.at = self.marked = None  # the link that has the keyboard; the row you came for
        self.editing, self.before = None, 0  # the item whose box is the real one, and its number before you typed
        self.editor = e = Entry(self, justify="right")
        e.configure(takefocus=0)     # Tab is seen to here
        self.window = self.create_window(0, 0, window=e, anchor="e", width=self.BOX[0], height=self.BOX[1],
                                         state="hidden")
        e.bind("<KeyRelease>", lambda ev: self.editing and app.on_entry(self.editing, e))
        e.bind("<FocusOut>", lambda ev: self.left())
        for key, how in (("<Return>", "next"), ("<Shift-Return>", "back"), ("<Down>", "down"), ("<Up>", "up"),
                         ("<<NextWindow>>", "tab"), ("<<PrevWindow>>", "shift tab")):
            e.bind(key, lambda ev, how=how: app.inv_step(self, how) or "break")
        e.bind("<Escape>", lambda ev: self.undo() or "break")

        self.bind("<Configure>", lambda ev: ev.width != self.wide and self.arrange())
        self.bind("<Motion>", lambda ev: self.point(*self.under(ev.x, ev.y)))
        self.bind("<Leave>", lambda ev: self.point(None, None))
        self.bind("<Button-1>", self.press)
        self.bind("<Button-3>", self.picture)
        self.bind("<FocusIn>", lambda ev: self.focus_lastfor() is self and self.arrive())
        self.bind("<FocusOut>", lambda ev: self.keyboard(None))
        self.bind("<<NextWindow>>", lambda ev: self.edit(self.shown[0]) or "break")
        self.bind("<<PrevWindow>>", lambda ev: app.inv_leave(self.tk_focusPrev()) or "break")
        for key, d in (("Left", -1), ("Up", -1), ("Right", 1), ("Down", 1)):
            self.bind(f"<{key}>", lambda ev, d=d: self.go(d) or "break")
        for key in ("Return", "space"):
            self.bind(f"<{key}>", lambda ev: self.at and self.open(self.at))
        self.tail = tk.Frame(parent, bg=BG, height=1, takefocus=1)  # going back with Shift+Tab: into the last box
        self.tail.bind("<FocusIn>", lambda ev: self.edit(self.shown[-1]))

    # ---- where things are

    def cell(self, k):
        """Left, top and width of the row at place k."""
        w = (self.wide - 2 * INSET - (self.columns - 1) * self.GAP) // self.columns
        return INSET + (k % self.columns) * (w + self.GAP), (k // self.columns) * self.TALL, w

    def item_at(self, x, y):
        for k, item in enumerate(self.shown):
            left, top, w = self.cell(k)
            if left - INSET <= x < left + w + INSET and top <= y < top + self.TALL:
                return item
        return None

    def under(self, x, y):
        """What is there: ("link" or "box", item)."""
        for item, (x0, y0, x1, y1) in self.links.items():
            if x0 <= x < x1 and y0 <= y < y1:
                return "link", item
        item = self.item_at(x, y)
        return ("box", item) if item else (None, None)

    # ---- drawing

    def show(self, items):
        """Only these rows."""
        if items != self.shown:
            self.shown = items
            if self.editing and self.editing not in items:
                self.close()
            self.arrange()

    def arrange(self):
        self.wide = self.winfo_width()
        if self.wide < 60:  # not on screen yet
            return
        self.columns = min(3, max(1, (self.wide - 2 * INSET + self.GAP) // (self.COLUMN + self.GAP)))
        self.delete("art")
        self.links.clear()
        for item in self.shown:
            self.draw(item)
        self.put_editor()
        self.configure(height=max(1, -(-len(self.shown) // self.columns) * self.TALL))

    def put_editor(self):
        if self.wide < 60:
            return
        if self.editing:
            left, top, w = self.cell(self.shown.index(self.editing))
            self.coords(self.window, left + w, top + self.TALL // 2)
            self.editor.restyle(HONEY_DIM if self.editing == self.marked else BG)
        self.itemconfigure(self.window, state="normal" if self.editing else "hidden")

    def draw(self, item):
        if self.wide < 60 or item not in self.shown:
            return
        k, tag = self.shown.index(item), f"row{self.items.index(item)}"
        self.delete(tag)
        tags = ("art", tag)
        left, top, w = self.cell(k)
        mid, x, right = top + self.TALL // 2, left + self.TEXT, left + w
        behind = HONEY_DIM if item == self.marked else BG
        if behind != BG:
            self.create_image(left - INSET, top + 1, anchor="nw", tags=tags,
                              image=round_rect(self, w + 2 * INSET, self.TALL - 1, 8, behind, ground=BG))
        if k >= self.columns:
            self.create_line(left, top, right, top, fill=EDGE, tags=tags)
        draw_item(self, self.app.icons, item, 40, left + 20, mid, tags)

        over = self.over[0] if self.over[1] == item else None
        if item in RECIPES:
            wide, lit = measure(self, item, S(11)), over == "link" or item == self.at
            self.links[item] = (x - 6, mid - 24, x + wide + 26, mid + 1)
            if item == self.at:
                self.create_image(x - 7, mid - 25, anchor="nw", tags=tags,
                                  image=round_rect(self, wide + 34, 26, 7, behind, POLLEN, 2, behind))
            draw_recipe_mark(self, x + wide + 9, mid - 11, POLLEN if lit else FAINT, behind, tags)
        self.create_text(x, mid - 11, text=item, anchor="w", tags=tags, fill=POLLEN if over == "link" else CREAM,
                         font=(*S(11)[:2], "underline") if over == "link" else S(11))
        self.draw_note(item, x, mid + 11, w - self.TEXT - self.BOX[0] - 14, tags)

        if item != self.editing:
            bad = item in self.wrong
            edge = BERRY if bad else LINE if over == "box" else mix(EDGE, LINE, 0.5)
            self.create_image(right, mid, anchor="e", tags=tags,
                              image=round_rect(self, *self.BOX, 7, FIELD, edge, 2 if bad else 1, behind))
            text = self.wrong[item][0] if bad else fmt(item, self.app.inv.get(item, 0))
            self.create_text(right - 10, mid, anchor="e", tags=tags, font=B(11), fill=CREAM,
                             text=cut(self, text, B(11), self.BOX[0] - 20))

    def draw_note(self, item, x, y, room, tags):
        lead, rest, color = self.notes.get(item, ("", "", MUTED))
        if item in self.wrong:
            lead, rest, color = self.wrong[item][1], "", BERRY
        if lead:
            if color == LEAF:
                draw_check(self, x, y + 1, tags)
                x, room = x + 16, room - 16
            lead = cut(self, lead, S(9), room)
            self.create_text(x, y, text=lead, font=S(9), fill=color, anchor="w", tags=tags)
            wide = measure(self, lead, S(9)) + (8 if color == LEAF else 4)
            x, room = x + wide, room - wide
        if rest and room > 30:
            self.create_text(x, y, text=cut(self, rest, B(9), room), font=B(9), fill=MUTED, anchor="w", tags=tags)

    def note(self, item, note):
        if self.notes.get(item) != note:
            self.notes[item] = note
            self.draw(item)

    def say_wrong(self, item, text, instead):
        """Red box, and under the name what to type instead (None: the number is fine)."""
        new = (text, instead) if instead else None
        if item == self.editing:
            self.editor.bad(bool(instead))
        if self.wrong.get(item) != new:
            self.wrong.pop(item, None)
            if new:
                self.wrong[item] = new
            self.draw(item)

    def mark(self, item):
        """Honey behind this row (None: no row)."""
        before, self.marked = self.marked, item
        for i in {before, item} - {None}:
            self.draw(i)
        self.put_editor()

    # ---- the box you type in

    def edit(self, item):
        """The real text box to this item, its number chosen, so that typing replaces it."""
        e = self.editor
        if item != self.editing:
            self.take(item)
        else:
            self.before = self.app.inv.get(item, 0)
        e.select_range(0, "end")
        e.icursor("end")
        self.app.inv_scroll.see(e)  # this also puts it on screen: before that it can't have the keyboard
        e.focus_set()

    def take(self, item):
        """The real text box in the place of the drawn one. It has the number in full, honey too: leaving it as it is
        changes nothing."""
        e = self.editor
        self.close()
        self.editing, self.before = item, self.app.inv.get(item, 0)
        e.delete(0, "end")
        e.insert(0, self.wrong[item][0] if item in self.wrong else f"{self.before:,}")
        e.bad(item in self.wrong)
        self.draw(item)
        self.put_editor()

    def finish(self):
        """What is typed counts, written out in full. False: it isn't a number."""
        self.app.on_entry(self.editing, self.editor)
        return self.app.reformat(self.editing, self.editor)

    def close(self):
        """The drawn box again."""
        if self.editing:
            self.finish()
            item, self.editing = self.editing, None
            self.draw(item)
            self.put_editor()

    def left(self):
        """The keyboard went somewhere else on the page, or to another program: then the box stays."""
        if self.editing and self.winfo_exists():
            if self.focus_lastfor() is self.editor:
                self.finish()
            else:
                self.close()

    def undo(self):
        """Escape: the number that was there when you came to this box."""
        e = self.editor
        e.delete(0, "end")
        e.insert(0, f"{self.before:,}")
        e.select_range(0, "end")
        self.app.on_entry(self.editing, e)

    # ---- pointer and keyboard

    def point(self, what, item):
        if (what, item) != self.over:
            before, self.over = self.over[1], (what, item)
            self.configure(cursor={"link": "hand2", "box": "xterm"}.get(what, ""))
            tip = tip_for(self)
            tip.hide()
            if what == "box" and self.in_full(item):
                tip.wait(self, lambda: self.in_full(item))
            for i in {before, item} - {None}:
                self.draw(i)

    def in_full(self, item):
        """The number, if its box shows it short."""
        text = f"{self.app.inv.get(item, 0):,}"
        return "" if item == self.editing or item in self.wrong or text == fmt(item, self.app.inv.get(item, 0)) else text

    def press(self, event):
        tip_for(self).hide()
        what, item = self.under(event.x, event.y)
        if what == "link":
            self.open(item)
        elif item:  # beside the box is as good as in it
            self.edit(item)

    def arrive(self):
        """Tab came here: to the first name that opens a recipe, or else to the first box."""
        if self.links:
            self.go(0)
        elif self.shown:
            self.edit(self.shown[0])

    def keyboard(self, item):
        before, self.at = self.at, item
        for i in {before, item} - {None}:
            self.draw(i)

    def go(self, d):
        """The keyboard to the next link, or the one before."""
        links = [i for i in self.shown if i in self.links]
        if links:
            k = links.index(self.at) + d if self.at in links else 0
            self.keyboard(links[min(len(links) - 1, max(0, k))])
            self.app.inv_scroll.see(self)

    def focus_part(self):
        """For ScrollFrame.see: the row the keyboard is in."""
        if self.at in self.shown:
            top = self.cell(self.shown.index(self.at))[1]
            return top, top + self.TALL
        return None

    def open(self, item):
        later(self, lambda: self.app.navigate("Recipes", item))

    def picture(self, event):
        item = self.item_at(event.x, event.y)
        if item:
            self.app.picture_menu(event, item)


class InventoryPage:
    """Mixed into App."""

    inv_query = ""          # what is typed in the filter
    inv_only_short = False
    inv_groups = ()         # (title, frame, heading, count, grid)

    def build_inventory(self, page):
        tools = self.page_tools(page)
        self.inv_choice = Segments(tools, ((False, "All items"), (True, "Still short")), self.inv_only_short,
                                   self.inv_set_short)
        self.inv_choice.pack(side="left", padx=(0, 8))
        self.search_inventory = box = self.search_box(tools, self.inv_filter, "Filter items", 15)
        box.pack(side="left")
        box.bind("<Return>", lambda e: self.inv_first() or "break")
        if self.inv_query:
            box.insert(0, self.inv_query)
        typing = next((g.editing for *_, g in self.inv_groups if g.winfo_exists() and g.editing), None)

        wrap = self.page_area(page)
        self.inv_scroll = page.scroll
        page.scroll.view.bind("<Configure>", lambda e: self.inv_width(wrap, e.width))
        top = tk.Frame(wrap, bg=BG)
        top.pack(fill="x", padx=INSET, pady=(0, 14))
        Btn(top, "Fill in with a scan", lambda: self.navigate("Scan"), "quiet").pack(side="right", anchor="n")
        Words(top, "Type how many you have. 25M or 2.38T works too, and it saves by itself.", B(11)).pack(
            side="left", fill="x", expand=True, padx=(0, 16))

        self.inv_empty = tk.Frame(wrap, bg=BG)
        self.inv_rows, self.inv_groups = {}, []
        goal_items, tree_items, other_items = item_groups(self.chosen)
        for title, note, items in (
                ("Goal materials", "What your goals ask for", goal_items),
                ("Ingredients", "What those are made from", tree_items),
                ("Other items", "Not needed for your goals", other_items) if self.chosen else
                ("All items", "Choose goals to see here what you still need", other_items)):
            if not items:
                continue
            group = tk.Frame(wrap, bg=BG)
            head = self.section(group, title, note)
            count = tk.Label(head, font=S(10), bg=BG)
            count.pack(side="right", pady=(4, 0))
            grid = ItemGrid(group, self, items)
            grid.pack(fill="x")
            grid.tail.pack(fill="x")
            self.inv_rows.update((item, grid) for item in items)
            self.inv_groups.append((title, group, head, count, grid))
            self.anchor("Inventory", title, group)
        self.inv_refresh_notes()
        self.inv_show()
        if typing in self.inv_rows and typing in self.inv_rows[typing].shown:
            self.inv_rows[typing].take(typing)  # built again while you type: the shell gives the keyboard back

    @staticmethod
    def inv_width(wrap, width):
        """page_area keeps to PAGE_WIDTH; this page may be wider."""
        wrap.pack_configure(padx=(PAGE_PAD - INSET, max(PAGE_PAD - 14, width - PAGE_PAD - WIDEST) - INSET))

    # ---- where each item stands

    def inv_note(self, item):
        """(what counts, the rest of the sentence, colour) for the line under an item's name."""
        have = self.inv.get(item, 0)
        goals = [g for g in self.chosen if item in TARGETS[g]]
        if goals:
            total = sum(TARGETS[g][item] for g in goals)  # each goal uses up its own
            if total > have:
                return (f"Need {fmt(item, total - have)} more",
                        f"for {goals[0] if len(goals) == 1 else f'{len(goals)} goals'}", BERRY)
            return "Enough", f"{fmt(item, total)} needed", LEAF
        if self.inv_missing.get(item):
            return f"Need {fmt(item, self.inv_missing[item])} more", "to craft the rest", BERRY
        return "", used_for(item, "other goals" if self.chosen else "goals"), MUTED

    def inv_refresh_notes(self):
        """All the lines: one number can change what is short of others."""
        self.inv_missing = plan(self.inv, self.chosen, {"Gumdrops"} if self.buy_gumdrops_var.get() else ())[1]
        for item, grid in self.inv_rows.items():
            grid.note(item, self.inv_note(item))
        for _title, _group, _head, count, grid in self.inv_groups:
            short = sum(1 for note in grid.notes.values() if note[2] == BERRY)
            text = f"{short} still short" if short else "" if grid is self.inv_groups[-1][-1] else "Enough of all"
            count.configure(text=text, fg=MUTED if short else LEAF)

    def update_row(self, item):
        grid = self.inv_rows.get(item)
        if grid is not None and grid.winfo_exists():
            self.inv_refresh_notes()

    def set_row_value(self, item):
        """The number changed somewhere else (a scan)."""
        grid = self.inv_rows.get(item)
        if grid is None or not grid.winfo_exists():
            return
        if item == grid.editing:
            grid.editor.delete(0, "end")
            grid.editor.insert(0, f"{self.inv.get(item, 0):,}")
            grid.before = self.inv.get(item, 0)
        grid.say_wrong(item, "", None)
        grid.draw(item)
        self.inv_refresh_notes()

    # ---- which rows show

    def inv_filter(self, text):
        if text != self.inv_query:
            self.inv_query = text
            self.inv_show()
            self.inv_scroll.jump(0)

    def inv_set_short(self, on):
        self.inv_only_short = on
        self.inv_show()
        self.inv_scroll.jump(0)

    def inv_show_all(self):
        self.inv_query, self.inv_only_short = "", False
        self.search_inventory.clear()
        self.inv_choice.pick(False, tell=False)
        self.inv_show()

    def inv_show(self):
        """The rows that fit the filter. Typing a number doesn't take its row away: only choosing here does."""
        for w in self.inv_empty.winfo_children():
            w.destroy()
        self.inv_empty.pack_forget()
        any_shown = False
        for _title, group, head, _count, grid in self.inv_groups:
            items = [i for i in grid.items if self.inv_query in i.lower()
                     and not (self.inv_only_short and grid.notes[i][2] != BERRY)]
            group.pack_forget()
            grid.show(items)
            if items:
                head.pack_configure(padx=INSET, pady=(34 if any_shown else 6, 12))
                group.pack(fill="x")
                any_shown = True
        if not any_shown:
            self.inv_nothing()

    def inv_nothing(self):
        label, command = "Show all items", self.inv_show_all
        if self.inv_query:
            what = "Nothing that is still short" if self.inv_only_short else "No item"
            text = f"{what} has \u201c{self.inv_query}\u201d in its name."
        elif self.chosen:
            text = "You have enough of everything your goals ask for."
        else:
            text, label, command = "Choose a goal first. Then this shows what you still need for it.", \
                "Choose goals", lambda: self.navigate("Goals")
        Words(self.inv_empty, text, B(11), CREAM).pack(fill="x", pady=(0, 12))
        Btn(self.inv_empty, label, command).pack(anchor="w")
        self.inv_empty.pack(fill="x", padx=INSET, pady=(12, 0))

    # ---- typing

    def on_entry(self, item, entry):
        """Something was typed: save it as soon as it is a number."""
        text, grid = entry.get(), self.inv_rows[item]
        try:
            value = parse_number(text)
        except (ValueError, OverflowError):
            grid.say_wrong(item, text, None if UNFINISHED.fullmatch(text) else what_to_type(text))
            value = grid.before  # not the half of it that was a number: what you had still counts
        else:
            grid.say_wrong(item, text, None)
        if self.inv.get(item) != value:
            self.inv[item] = value
            self.update_row(item)
            self.refresh_sidebar()
            self.schedule_save()

    def reformat(self, item, entry):
        """Done with this box: write the number out, or say what is wrong with it (then False)."""
        text = entry.get()
        try:
            value = parse_number(text)
        except (ValueError, OverflowError):
            self.inv_rows[item].say_wrong(item, text, what_to_type(text))
            return False
        entry.delete(0, "end")
        entry.insert(0, f"{value:,}")
        return True

    def inv_first(self):
        """Enter in the filter: to the first number it found."""
        grid = next((grid for *_, grid in self.inv_groups if grid.shown), None)
        if grid is not None:
            grid.edit(grid.shown[0])

    def inv_leave(self, widget):
        """Tab out of a group."""
        widget.focus_set()
        self.root.after_idle(self.see_focus)

    def inv_step(self, grid, how):
        """From the box you are in to the next one, the one before, or the one above or under it."""
        item = grid.editing
        if not grid.finish() and how in ("next", "down"):
            return
        grids = [g for *_, g in self.inv_groups if g.shown]
        k, n, g = grid.shown.index(item), grid.columns, grids.index(grid)
        to = k + {"next": 1, "tab": 1, "back": -1, "shift tab": -1, "down": n, "up": -n}[how]
        if 0 <= to < len(grid.shown):
            grid.edit(grid.shown[to])
        elif how == "tab":
            self.inv_leave(grid.tail.tk_focusNext())
        elif how == "shift tab":
            grid.focus_set()
        elif to < 0 and g:
            above = grids[g - 1].shown
            last = (len(above) - 1) // n * n + k % n if how == "up" else len(above) - 1
            grids[g - 1].edit(above[last if last < len(above) else max(0, last - n)])
        elif to > 0 and g + 1 < len(grids):
            below = grids[g + 1].shown
            grids[g + 1].edit(below[min(k % n, len(below) - 1) if how == "down" else 0])
        else:
            grid.edit(item)

    # ---- coming for one item

    def arrive_inventory(self, item):
        if item in self.inv_rows:
            self.highlight_row(item)
        elif any(item == title and not grid.shown for title, *_, grid in self.inv_groups):
            self.inv_show_all()

    def highlight_row(self, item):
        """Scroll to an item, choose its number and mark its row for a moment."""
        grid = self.inv_rows.get(item)
        if grid is None or not grid.winfo_exists():
            return
        if item not in grid.shown:
            self.inv_show_all()
        self.root.update_idletasks()
        sf = self.inv_scroll
        y, tall = sf.place_of(grid) + grid.cell(grid.shown.index(item))[1], sf.view.winfo_height()
        if not sf.at() + 16 <= y <= sf.at() + tall - grid.TALL - 16:
            sf.jump(y - tall * 0.3)
        grid.edit(item)
        grid.mark(item)

        def over():
            if grid.winfo_exists() and grid.marked == item:
                grid.mark(None)
        self.root.after_idle(lambda: self.root.after(1400, over))  # counted from when it is on screen
