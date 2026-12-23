"""The Recipes page: every Blender recipe in a list, and what making some of the chosen one takes.

The side of the chosen recipe is built once. Another recipe, or another number to make, only changes what its rows
show, so nothing flickers and the box you type in stays.
"""

import tkinter as tk

from bss.paths import CRAFT_MINUTES
from bss.tracker.data import RECIPES, TARGETS
from bss.tracker.planning import USED_IN, craft_order, fmt, item_groups, max_craftable, plan, plan_item
from bss.ui.pages.inventory import cut, draw_check, draw_item, draw_recipe_mark
from bss.ui.theme import measure
from bss.ui.widgets import (
    B, BERRY, BG, Btn, CREAM, EDGE, FAINT, H, HONEY_DIM, HONEY_HI, LEAF, MUTED, PAGE_PAD, POLLEN, Pill, S,
    Stepper, WAX, Words, later, round_rect, scrollers, surface,
)

INSET = 8       # rows reach this much past their text on both sides, for the colour behind them
WIDEST = 940    # the chosen recipe gets no wider: its numbers stay near its names


def blend_time(crafts):
    minutes = crafts * CRAFT_MINUTES
    for size, unit in ((365 * 1440, "years"), (1440, "days"), (60, "hours")):
        if minutes >= 2 * size:
            return f"{minutes / size:,.0f} {unit}"
    return f"{minutes} minutes"


def brief(n):
    """A long number in three digits, for where the whole of it doesn't fit."""
    for suffix, size in (("T", 10**12), ("B", 10**9), ("M", 10**6), ("K", 10**3)):
        if n >= size * 0.9995:
            v = n / size
            text = f"{v:.{0 if v >= 99.95 else 1 if v >= 9.995 else 2}f}"
            return (text.rstrip("0").rstrip(".") if "." in text else text) + suffix
    return f"{n:,}"


class Rows(tk.Canvas):
    """Rows drawn on one canvas, each of them a button, in more columns when there is room. For Tab they are one stop:
    the arrows go from row to row, Enter opens. show() puts other things in them.

    paint(rows, width, behind) draws one: rows.thing is what is in it, rows.lit whether the pointer or the keyboard is
    on it, and text(), picture(), tick(), page_mark() and line() draw from its left top corner.
    """

    def __init__(self, parent, tall, paint, columns=1, narrowest=230, between=0, top=0, paint_top=None):
        super().__init__(parent, height=1, width=80, bg=surface(parent), highlightthickness=0, bd=0, takefocus=1)
        self.tall, self.paint, self.most, self.narrowest = tall, paint, columns, narrowest
        self.between, self.top, self.paint_top = between, top, paint_top  # between rows; a heading above them
        self.things, self.columns, self.wide = [], 1, 0
        self.over = self.at = self.chosen = None  # which row: under the pointer, with the keyboard, always lit
        self.menu = self.past_end = None          # menu(event, thing) for a right click; past_end(-1 or 1)
        self.bind("<Configure>", lambda e: e.width != self.wide and self.arrange())
        self.bind("<Motion>", lambda e: self.light(over=self.row_at(e.x, e.y)))
        self.bind("<Leave>", lambda e: self.light(over=None))
        self.bind("<Button-1>", lambda e: self.press(self.row_at(e.x, e.y)))
        self.bind("<Button-3>", self.ask)
        self.coming = None                        # the row the keyboard was sent to
        self.bind("<FocusIn>", lambda e: self.enter())
        self.bind("<FocusOut>", lambda e: self.light(at=None))
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda e: self.press(self.at) or "break")
        for key, d in (("Up", -1), ("Down", 1), ("Left", -1), ("Right", 1)):
            self.bind(f"<{key}>", lambda e, d=d, down=key in ("Up", "Down"): self.step(d, down) or "break")

    # ---- what is in them

    def show(self, things, chosen=None):
        """things: (what paint gets as rows.thing, command) for each row."""
        if self.at is not None:  # the keyboard stays with what it was on, or about where it was
            had, now = self.things[self.at][0], [thing for thing, _command in things]
            self.at = now.index(had) if had in now else min(self.at, len(now) - 1) if now else None
        if self.over is not None and self.over >= len(things):
            self.over = None
        self.things, self.chosen = things, chosen
        self.arrange()

    def choose(self, k):
        self.light(chosen=k)

    def light(self, **which):
        """Another row has the pointer, the keyboard, or is the chosen one."""
        for name, k in which.items():
            before = getattr(self, name)
            if before != k:
                setattr(self, name, k)
                for row in {before, k} - {None}:
                    self.draw(row)
        if "over" in which:
            self.configure(cursor="" if self.over is None else "hand2")

    # ---- drawing

    def arrange(self):
        self.wide = self.winfo_width()
        if self.wide < 60:  # not on screen yet
            return
        self.columns = max(1, min(self.most, self.wide // self.narrowest))
        self.delete("all")
        lines = -(-len(self.things) // self.columns)
        self.configure(height=max(1, self.top + lines * (self.tall + self.between)))
        if self.paint_top:
            self.origin, self.tag = (0, 0), "top"
            self.paint_top(self, self.wide)
        for k in range(len(self.things)):
            self.draw(k)

    def cell(self, k):
        w = (self.wide - 12 * (self.columns - 1)) // self.columns
        return k % self.columns * (w + 12), self.top + k // self.columns * (self.tall + self.between), w

    def row_at(self, x, y):
        for k in range(len(self.things)):
            left, top, w = self.cell(k)
            if left <= x < left + w and top <= y < top + self.tall + self.between:
                return k
        return None

    def draw(self, k):
        if self.wide < 60 or k >= len(self.things):
            return
        x, y, w = self.cell(k)
        self.origin, self.tag, self.thing = (x, y), f"row{k}", self.things[k][0]
        self.on, self.lit = k == self.chosen, k in (self.over, self.at)
        self.delete(self.tag)
        ground = str(self["bg"])
        behind = HONEY_DIM if self.on else WAX if k == self.over else ground
        if self.on or self.lit:
            self.create_image(x, y, anchor="nw", tags=self.tag, image=round_rect(
                self, w, self.tall, 8, behind, POLLEN if k == self.at else None, 2, ground))
        self.paint(self, w, behind)

    def text(self, x, y, text, font, fill, anchor="w"):
        self.create_text(self.origin[0] + x, self.origin[1] + y, text=text, font=font, fill=fill, anchor=anchor,
                         tags=self.tag)

    def line(self, x0, x1, y):
        x, top = self.origin
        self.create_line(x + x0, top + y, x + x1, top + y, fill=EDGE, tags=self.tag)

    def picture(self, icons, name, size, x, y):
        draw_item(self, icons, name, size, self.origin[0] + x, self.origin[1] + y, self.tag)

    def tick(self, x, y):
        draw_check(self, self.origin[0] + x, self.origin[1] + y, self.tag)

    def page_mark(self, x, y, color, behind):
        draw_recipe_mark(self, self.origin[0] + x, self.origin[1] + y, color, behind, self.tag)

    # ---- pointer and keyboard

    def press(self, k):
        if k is not None and k < len(self.things):
            later(self, self.things[k][1])

    def ask(self, event):
        k = self.row_at(event.x, event.y)
        if self.menu and k is not None:
            self.menu(event, self.things[k][0])

    def enter(self):
        """The keyboard came: to the row it was sent to, else the chosen one, else the first."""
        k, self.coming = self.coming, None
        if self.things:
            self.go(min(k if k is not None else self.chosen or 0, len(self.things) - 1))

    def take_keyboard(self, k):
        self.coming = k
        self.focus_set()

    def go(self, k):
        """The keyboard to this row."""
        self.light(at=k)
        area = next(scrollers(self), None)
        if area is not None:
            area.see(self, 8)

    def step(self, d, down):
        k = (self.at or 0) + d * (self.columns if down else 1)
        if 0 <= k < len(self.things):
            self.go(k)
        elif self.past_end:
            self.past_end(d)

    def focus_part(self):
        """For ScrollFrame.see: the row that matters now."""
        k = self.chosen if self.at is None else self.at
        if k is None or k >= len(self.things):
            return None
        top = self.cell(k)[1]
        return top, top + self.tall


class Flow(tk.Frame):
    """Things side by side, going on under each other where there is no more room."""

    def __init__(self, parent, gap=8, between=10):
        super().__init__(parent, bg=surface(parent), height=1)
        self.gap, self.between = gap, between
        self.bind("<Configure>", lambda e: self.arrange())

    def arrange(self):
        width, lines, x = self.winfo_width(), [[]], 0
        if width < 60:
            return
        for w in self.winfo_children():
            if x and x + w.winfo_reqwidth() > width:
                lines.append([])
                x = 0
            lines[-1].append((w, x))
            x += w.winfo_reqwidth() + self.gap
        y = 0
        for line in lines:
            tall = max((w.winfo_reqheight() for w, _x in line), default=1)
            for w, x in line:
                w.place(x=x, y=y + (tall - w.winfo_reqheight()) // 2)
            y += tall + self.between
        self.configure(height=max(1, y - self.between))


class RecipesPage:
    """Mixed into App. recipe_item, recipe_qty and recipe_query are what is chosen, how many, and the filter."""

    recipe_moved = False    # another recipe was opened: its side starts at the top
    recipe_here = False     # the page was on screen already: the list glides to the recipe
    recipe_again = False    # Recipes was pressed while you were there: back to the top

    def build_recipes(self, page):
        self.recipe_page = page
        tools = self.page_tools(page)
        self.search_recipes = box = self.search_box(tools, self.recipe_filter, "Filter recipes", 15)
        box.pack(side="left")
        box.bind("<Return>", lambda e: self.recipe_first() or "break")
        box.bind("<Down>", lambda e: self.recipe_next_group(0, 1) or "break")
        if self.recipe_query:
            box.insert(0, self.recipe_query)
        side, detail = self.page_split(page)
        page.bind("<Configure>", lambda e: page.side.configure(width=296 if e.width > 900 else 244))
        page.scroll.view.bind("<Configure>", lambda e: self.recipe_width(detail, e.width), add="+")
        self.build_recipe_list(side)
        self.build_recipe_detail(detail)
        self.render_recipe_detail()

    @staticmethod
    def recipe_width(detail, width):
        detail.pack_configure(padx=(16 - INSET, max(PAGE_PAD - 14 - INSET, width - WIDEST)))

    # ---- the list

    def build_recipe_list(self, side):
        """The recipes your goals need first, with how many are still to make."""
        goal_items, tree_items, _other = item_groups(self.chosen)
        needed = [r for r in RECIPES if r in goal_items or r in tree_items]
        rest = [r for r in RECIPES if r not in needed]
        self.recipe_crafts = plan(self.inv, self.chosen, {"Gumdrops"} if self.buy_gumdrops_var.get() else ())[0]
        self.recipe_groups = []  # (heading or None, all its recipes, their rows)
        for title, items in (("For your goals", needed), ("Other recipes" if needed else None, rest)):
            if not items:
                continue
            head = tk.Label(side, text=title, font=B(9), fg=FAINT, bg=surface(side), anchor="w") if title else None
            rows = Rows(side, 50, self.paint_recipe_row, between=2)
            rows.menu, rows.needed = self.picture_menu, items is needed
            rows.past_end = lambda d, k=len(self.recipe_groups): self.recipe_next_group(k + d, d)
            self.recipe_groups.append((head, items, rows))
        self.recipe_none = tk.Frame(side, bg=surface(side))
        self.recipe_none.words = Words(self.recipe_none, "", B(10), MUTED)
        self.recipe_none.words.pack(fill="x", pady=(0, 6))
        Btn(self.recipe_none, "Show all recipes", self.recipe_show_all, "quiet").pack(anchor="w")
        self.render_recipe_list()

    def paint_recipe_row(self, c, w, _behind):
        item, mid = c.thing, c.tall // 2
        c.picture(self.icons, item, 40, 28, mid)
        c.text(58, mid - 9, item, S(11) if c.on else B(11), HONEY_HI if c.on else CREAM)
        make = self.recipe_crafts.get(item, 0)
        have, make_text = f"{self.inv.get(item, 0):,}", f"make {make:,}" if make else ""
        room = w - 58 - 10 - measure(c, make_text, S(9)) - 8
        c.text(58, mid + 10, f"You have {have}" if measure(c, f"You have {have}", B(9)) <= room else have, B(9), MUTED)
        if make:
            c.text(w - 10, mid + 10, make_text, S(9), CREAM, "e")
        elif c.needed:
            c.tick(w - 21, mid + 10)

    def recipe_found(self, items):
        return [i for i in items if self.recipe_query in i.lower()]

    def render_recipe_list(self):
        """The recipes that fit the filter, the chosen one lit."""
        any_shown = False
        self.recipe_none.pack_forget()
        for head, items, rows in self.recipe_groups:
            shown = self.recipe_found(items)
            for w in (head, rows):
                if w is not None:
                    w.pack_forget()
            rows.show([(i, lambda i=i: self.navigate("Recipes", i)) for i in shown],
                      shown.index(self.recipe_item) if self.recipe_item in shown else None)
            if shown:
                if head:
                    head.pack(fill="x", padx=10, pady=(14 if any_shown else 6, 4))
                rows.pack(fill="x")
                any_shown = True
        if not any_shown:
            self.recipe_none.words.configure(text=f"No recipe has \u201c{self.recipe_query}\u201d in its name.")
            self.recipe_none.pack(fill="x", padx=10, pady=10)

    def recipe_filter(self, text):
        if text != self.recipe_query:
            self.recipe_query = text
            self.render_recipe_list()
            self.recipe_page.side.jump(0)

    def recipe_show_all(self):
        self.recipe_query = ""
        self.search_recipes.clear()
        self.render_recipe_list()

    def recipe_first(self):
        """Enter in the filter: open the first one it found."""
        shown = [i for _head, items, _rows in self.recipe_groups for i in self.recipe_found(items)]
        if shown:
            self.navigate("Recipes", shown[0])

    def recipe_next_group(self, k, d):
        """Down in the filter, or past the end of a group with the arrows: to the nearest row that way."""
        while 0 <= k < len(self.recipe_groups):
            rows = self.recipe_groups[k][2]
            if rows.things:
                rows.take_keyboard(0 if d > 0 else len(rows.things) - 1)
                return
            k += d

    def recipe_chosen_rows(self):
        return next((rows for _h, _i, rows in self.recipe_groups if rows.chosen is not None), None)

    def recipe_see(self, glide=False):
        """The chosen recipe's row in view."""
        self.root.update_idletasks()
        side, rows = self.recipe_page.side, self.recipe_chosen_rows()
        if rows is not None and rows.winfo_ismapped():
            side.see(rows)
            if not glide:
                side.jump(side.at())

    # ---- opening one

    def open_recipes(self, item, built):
        self.recipe_here = built and self.current == "Recipes"
        self.recipe_again = self.recipe_here and item is None
        if item is None:  # the page as it was: remember which recipe that is, so that Back finds it again
            self.state = ("Recipes", self.recipe_item)
            if self.back_stack and self.back_stack[-1][:2] == self.state:
                self.back_stack.pop()
        if item in RECIPES and item != self.recipe_item:
            self.recipe_item, self.recipe_qty, self.recipe_moved = item, 1, True
        if item in RECIPES and self.recipe_query not in item.lower():
            self.recipe_query = ""
            if built:
                self.recipe_show_all()
        if built and self.recipe_page.shown != self.recipe_item:
            for _head, items, rows in self.recipe_groups:
                shown = self.recipe_found(items)
                rows.choose(shown.index(self.recipe_item) if self.recipe_item in shown else None)
            focus, rows = self.root.focus_lastfor(), self.recipe_chosen_rows()
            self.render_recipe_detail()
            if self.current == "Recipes" and rows is not None and isinstance(focus, Rows):
                rows.focus_set()  # the row you pressed Enter on shows something else now: go on in the list

    def arrive_recipes(self, _item):
        if self.recipe_moved:
            self.recipe_moved = False
            self.recipe_page.scroll.jump(0)
        elif self.recipe_again:
            self.recipe_page.scroll.to_end(-1)
        self.recipe_see(glide=self.recipe_here)

    # ---- the chosen one

    def build_recipe_detail(self, detail):
        """Its side, still empty."""
        head = tk.Frame(detail, bg=BG)
        head.pack(fill="x", padx=INSET, pady=(6, 0))
        self.recipe_picture = pic = tk.Canvas(head, width=80, height=80, bg=BG, highlightthickness=0, bd=0)
        pic.pack(side="left", anchor="n")
        pic.bind("<Button-3>", lambda e: self.picture_menu(e, self.recipe_item))
        have = tk.Frame(head, bg=BG)
        have.pack(side="right", anchor="n")
        self.recipe_count = tk.Label(have, font=H(22), fg=CREAM, bg=BG, bd=0, padx=0)
        self.recipe_count.pack(anchor="e")
        Btn(have, "in your inventory", lambda: self.navigate("Inventory", self.recipe_item), "quiet", font=B(10),
            padx=0).pack(anchor="e")
        text = tk.Frame(head, bg=BG)
        text.pack(side="left", padx=(18, 12), fill="x", expand=True)
        self.recipe_name = tk.Label(text, font=H(22), fg=CREAM, bg=BG)
        self.recipe_name.pack(anchor="w")
        Words(text, f"{CRAFT_MINUTES} minutes each in the Blender", B(10), MUTED).pack(fill="x")
        self.recipe_goals = Flow(text, 6, 4)

        tk.Label(detail, text="How many to make", font=S(11), fg=CREAM, bg=BG).pack(
            anchor="w", padx=INSET, pady=(22, 8))
        self.recipe_amounts = Flow(detail)
        self.recipe_amounts.pack(fill="x", padx=INSET)
        self.recipe_stepper = Stepper(self.recipe_amounts, self.recipe_qty, self.on_qty, width=8)

        box = self.section(detail, "Ingredients")
        box.pack_configure(padx=INSET)
        self.recipe_for = tk.Label(box, font=B(10), fg=FAINT, bg=BG)
        self.recipe_for.pack(side="left", padx=(12, 0), pady=(4, 0))
        self.recipe_table = Rows(detail, 58, self.paint_ingredient, top=22, paint_top=self.paint_table_head)
        self.recipe_table.pack(fill="x")

        self.section(detail, "Making them from what you own").pack_configure(padx=INSET)
        two = tk.Frame(detail, bg=BG)
        two.pack(fill="x")
        sides = []
        for title in ("Blend in this order", "Still to collect"):
            side = tk.Frame(two, bg=BG)
            head = tk.Frame(side, bg=BG)
            head.pack(fill="x", padx=INSET, pady=(0, 6))
            tk.Label(head, text=title, font=S(10), fg=MUTED, bg=BG).pack(side="left")
            side.note = tk.Label(head, font=B(9), fg=FAINT, bg=BG)
            side.note.pack(side="left", padx=(10, 0))
            side.lines = Rows(side, 34, self.paint_step)
            side.lines.pack(fill="x")
            sides.append(side)
        self.recipe_steps, self.recipe_short = sides
        self.recipe_nothing = tk.Label(sides[1], text="Nothing. You have everything for this.", font=B(10), fg=LEAF,
                                       bg=BG, anchor="w")
        self.recipe_columns(two, sides, 700)
        two.bind("<Configure>", lambda e: self.recipe_columns(two, sides, e.width))

        self.section(detail, "Used in").pack_configure(padx=INSET)
        self.recipe_uses = Rows(detail, 48, self.paint_use, 3)
        self.recipe_uses.pack(fill="x")
        self.recipe_unused = tk.Label(detail, text="No other recipe or goal of yours uses it.", font=B(10), fg=MUTED,
                                      bg=BG)

    def render_recipe_detail(self):
        """The chosen recipe in it."""
        item, have = self.recipe_item, self.inv.get(self.recipe_item, 0)
        self.recipe_page.shown = item
        goals = {g: TARGETS[g][item] for g in self.chosen if item in TARGETS[g]}
        self.recipe_picture.delete("all")
        draw_item(self.recipe_picture, self.icons, item, 80, 40, 40)
        self.recipe_name.configure(text=item)
        self.recipe_count.configure(text=f"{have:,}")
        self.recipe_goals.pack_forget()
        for w in (*self.recipe_goals.winfo_children(), *self.recipe_amounts.winfo_children()[1:]):
            w.destroy()
        for g, n in goals.items():
            Pill(self.recipe_goals, f"{g} needs {n:,}", "good" if have >= n else "bad")
        if goals:
            self.recipe_goals.pack(fill="x", pady=(6, 0))
        self.recipe_goals.arrange()

        can = max_craftable(self.inv, item)
        self.recipe_stepper.high = max(10**6, can)
        self.recipe_stepper.set(self.recipe_qty)
        amounts = {f"For {g}": n - have for g, n in goals.items() if n > have}
        in_all = self.recipe_crafts.get(item, 0)  # also what goes into other things on the way
        if in_all and self.chosen and list(amounts.values()) != [in_all]:
            every = "For both goals" if len(self.chosen) == 2 else "For all goals"
            amounts[every if len(self.chosen) > 1 else f"For {self.chosen[0]}"] = in_all
        for text, n in (*([("As many as I can", can)] if can else ()), *amounts.items()):
            Btn(self.recipe_amounts, f"{text} ({n:,})", lambda n=n: self.set_qty(n), padx=12, pady=6)
        self.recipe_amounts.arrange()

        self.recipe_table.show([((item, i), lambda i=i: self.open_item(i)) for i in RECIPES[item]])
        used = [((r, f"{RECIPES[r][item]:,} for each"), lambda r=r: self.navigate("Recipes", r))
                for r in USED_IN.get(item, [])]
        used += [((g, f"{n:,} for your goal"), lambda g=g: self.navigate("Goals", g)) for g, n in goals.items()]
        self.recipe_uses.show(used)
        if used:
            self.recipe_unused.pack_forget()
        else:
            self.recipe_unused.pack(anchor="w", padx=INSET)
        self.render_ingredients()

    @staticmethod
    def recipe_columns(two, sides, width):
        n = 2 if width >= 520 else 1
        if getattr(two, "now", 0) != n:
            two.now = n
            for c in range(2):
                two.columnconfigure(c, weight=1 if c < n else 0, uniform="half" if c < n else "")
            for k, side in enumerate(sides):
                side.grid(row=k // n, column=k % n, sticky="new", padx=(0, 24 if k < n - 1 else 0),
                          pady=(18 if k // n else 0, 0))

    # ---- the numbers

    def set_qty(self, n):
        self.recipe_stepper.set(n, tell=True)

    def on_qty(self, n):
        if n != self.recipe_qty:
            self.recipe_qty = n
            self.render_ingredients()

    def render_ingredients(self):
        """Everything that depends on how many you make; the box you type in stays as it is."""
        item, qty = self.recipe_item, self.recipe_qty
        self.recipe_for.configure(text=f"For {qty:,} {item}")
        self.recipe_table.arrange()
        self.render_breakdown()

    def render_breakdown(self):
        item, qty = self.recipe_item, self.recipe_qty
        crafts, short = plan_item(self.inv, item, qty)
        steps = [(c, n, f"{amount:,}", CREAM) for n, (c, amount) in enumerate(craft_order(crafts), 1)]
        missing = [(s, 0, fmt(s, amount), BERRY) for s, amount in sorted(short.items(), key=lambda kv: -kv[1])]
        for side, things, text in ((self.recipe_steps, steps, f"about {blend_time(sum(crafts.values()))}"),
                                   (self.recipe_short, missing, "")):
            side.lines.amounts = max((measure(side, t[2], H(11)) for t in things), default=0)
            side.lines.show([(t, lambda i=t[0]: self.recipe_go(i)) for t in things])
            side.note.configure(text=text)
        if short:
            self.recipe_nothing.pack_forget()
        else:
            self.recipe_nothing.pack(fill="x", padx=INSET, pady=(6, 0))

    def recipe_go(self, item):
        if item != self.recipe_item:
            self.open_item(item)

    # ---- drawing the rows

    @staticmethod
    def recipe_places(w):
        """Right edges of needed, you have, and enough or not."""
        right = w - INSET
        have = right - (150 if w > 560 else 124)
        return have - min(130, max(70, (w - 420) // 3)), have, right

    def paint_table_head(self, c, w):
        need, have, _right = self.recipe_places(w)
        c.text(need, 9, "Needed", B(9), FAINT, "e")
        c.text(have, 9, "You have", B(9), FAINT, "e")

    def paint_ingredient(self, c, w, behind):
        recipe, ing = c.thing
        per, have = RECIPES[recipe][ing], self.inv.get(ing, 0)
        need, mid = per * self.recipe_qty, c.tall // 2
        if not c.lit:
            c.line(INSET, w - INSET, 0)
        c.picture(self.icons, ing, 40, INSET + 20, mid)
        x_need, x_have, right = self.recipe_places(w)
        c.text(INSET + 54, mid - 10, ing, S(11), CREAM)
        if ing in RECIPES:
            c.page_mark(INSET + 54 + measure(c, ing, S(11)) + 9, mid - 10, POLLEN if c.lit else FAINT, behind)
        c.text(INSET + 54, mid + 11, f"{per:,} for each", B(9), MUTED)
        widest = max(measure(c, f"{n * self.recipe_qty:,}", H(11)) for n in RECIPES[recipe].values())
        room = x_need - INSET - 54 - max(measure(c, i, S(11)) for i in RECIPES[recipe]) - 30
        c.text(x_need, mid, f"{need:,}" if widest <= room else brief(need), H(11), CREAM, "e")
        full = f"{have:,}"
        c.text(x_have, mid, full if measure(c, full, B(11)) <= x_have - x_need - 10 else brief(have), B(11), MUTED, "e")
        if have >= need:
            c.text(right, mid, "Enough", S(10), LEAF, "e")
            c.tick(right - measure(c, "Enough", S(10)) - 18, mid)
        else:
            full = f"Need {need - have:,} more"
            fits = measure(c, full, S(10)) <= right - x_have - 14
            c.text(right, mid, full if fits else f"Need {brief(need - have)} more", S(10), BERRY, "e")

    def paint_step(self, c, w, _behind):
        item, n, amount, color = c.thing
        x, mid = INSET, c.tall // 2
        if n:
            c.text(x + 14, mid, str(n), B(9), FAINT, "e")
            x += 22
        c.picture(self.icons, item, 24, x + 12, mid)
        x += 34 + c.amounts
        c.text(x, mid, amount, H(11), color, "e")
        c.text(x + 8, mid, cut(c, item, B(10), w - x - 12), B(10), CREAM)

    def paint_use(self, c, w, _behind):
        name, note = c.thing
        mid = c.tall // 2
        c.picture(self.icons, name, 40, INSET + 20, mid)
        c.text(INSET + 54, mid - 9, cut(c, name, S(10), w - 66), S(10), CREAM)
        c.text(INSET + 54, mid + 9, cut(c, note, B(9), w - 66), B(9), MUTED)
