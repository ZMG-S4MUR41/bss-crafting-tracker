"""The Goals page: how far each goal is and what it still needs, what to blend next, and choosing goals.

The honeycomb is the one bold thing in the app. A goal is a comb with a cell for everything it asks for: a cell fills
with dark honey while you collect, and is bright and full once you have enough, so the gaps are what is missing. With
many goals chosen each one becomes a single row of small cells, to compare them.
"""

import math
import tkinter as tk

from bss.tracker.data import ALL_GOALS, QUESTS, QUESTS_NEEDED, QUEST_CELLS, RECIPES, TARGETS
from bss.tracker.planning import (
    craft_order,
    gather_rates,
    goal_status,
    plan,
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
    CREAM,
    EDGE,
    FAINT,
    G,
    GLYPH,
    H,
    HONEY,
    HONEY_HI,
    INK,
    LEAF,
    LINE,
    MUTED,
    POLLEN,
    RADIUS,
    S,
    WAX,
    WAX_HI,
    Words,
    counted,
    draw_badge,
    hexagon,
    later,
    mix,
    on_click,
    shade,
    tip_for,
    walk,
)

FULL = shade(HONEY, -0.05)       # a full cell, inside its bright edge
AMBER = shade(HONEY, -0.5)       # honey in a cell that isn't full: dark enough for light text
WALL = mix(EDGE, LINE, 0.5)      # round a cell that isn't full
BEES = {"Bucko Bee": POLLEN, "Riley Bee": BERRY}  # quest givers as they are in the game: a blue and a red bee
DETAILED = 3                     # with more goals than this, each is one row
NEXT, PICK = "Next in the Blender", "What are you going for?"


def comb_rows(n, room, least=1):
    """How to put n cells in rows that fit into each other, at most `room` cells wide, in as few rows as possible (but
    not fewer than `least`): [(1 if the row starts half a cell in, how many cells)]."""
    for k in range(least, n + 1):
        for start in (0, 1):  # rows that differ by one: 4 and 3, or 2, 3 and 2
            short_rows = (k + start) // 2
            widest, rest = divmod(n + short_rows, k)
            if not rest and widest <= room and (widest > 1 or k == 1):
                return [((i + start) % 2, widest - (i + start) % 2) for i in range(k)]
        if n % k == 0 and n // k + 0.5 <= room:
            return [(i % 2, n // k) for i in range(k)]
    wide = max(1, int(room - 0.5))
    return [(i % 2, min(wide, n - i * wide)) for i in range(math.ceil(n / wide))]


def bee(widget, size, color):
    """A small bee, for a cell that asks for a quest giver's quests."""
    def oval(x, y, across, down, turn=0.0):
        points = []
        for k in range(24):
            a, t = math.radians(15 * k), math.radians(turn)
            px, py = across * math.cos(a), down * math.sin(a)
            points += [x + px * math.cos(t) - py * math.sin(t), y + px * math.sin(t) + py * math.cos(t)]
        return points

    def stripe(left, right):
        up = [(x, 10.5 * math.sqrt(1 - (x / 15.5) ** 2)) for x in (left, (left + right) / 2, right)]
        return [v for x, y in up for v in (20 + x, 25.5 - y)] + [v for x, y in reversed(up) for v in (20 + x, 25.5 + y)]
    dark = shade(color, -0.72)
    layers = [(oval(14.5, 10.5, 5.8, 10, -24), dark), (oval(25, 10.5, 5.8, 10, 24), dark),
              (oval(14.5, 10.8, 4.4, 8.5, -24), CREAM), (oval(25, 10.8, 4.4, 8.5, 24), mix(CREAM, color, 0.25)),
              (oval(20, 25.5, 17, 12), dark), (oval(20, 25.5, 15.5, 10.5), color),
              (stripe(-9.5, -5), dark), (stripe(-0.5, 4), dark), (oval(29.6, 23.5, 1.9, 2.5), dark)]
    return theme.shapes(widget, ("bee", color), size, size, [([v * size / 40 for v in p], c) for p, c in layers])


def plate(c, w, h, fill, outline=None, line=1):
    """A round rectangle all over a canvas."""
    size, pics = theme.corners(c, RADIUS, fill, outline, line)
    c.create_rectangle(size, 0, w - size, h, fill=fill, outline="")
    c.create_rectangle(0, size, w, h - size, fill=fill, outline="")
    if outline:
        for box in ((size, 0, w - size, line), (size, h - line, w - size, h),
                    (0, size, line, h - size), (w - line, size, w, h - size)):
            c.create_rectangle(*box, fill=outline, outline="")
    for pic, (x, y, anchor) in zip(pics, ((0, 0, "nw"), (w, 0, "ne"), (0, h, "sw"), (w, h, "se"))):
        c.create_image(x, y, image=pic, anchor=anchor)


class Tile(tk.Canvas):
    """A button drawn in one piece: look(tile, width, over, focused) paints it."""

    TALL = 64

    def __init__(self, parent, command, look):
        super().__init__(parent, width=60, height=self.TALL, bg=BG, highlightthickness=0, bd=0)
        self.look, self.state = look, (False, False)
        on_click(self, command, self.paint)
        self.bind("<Configure>", lambda e: self.paint(*self.state))

    def paint(self, over=False, focused=False):
        self.state = over, focused
        self.delete("all")
        if self.winfo_width() > 40:
            self.look(self, self.winfo_width(), over, focused)

    def picture(self, icons, name, x):
        img = icons.get(name, 40)
        if img is not None:
            self.create_image(x + 20, self.TALL / 2, image=img)
        else:
            draw_badge(self, x + 20, self.TALL / 2, 19, name)


def amount(item, n):
    """A number short enough for a cell: honey, and anything from a million, as 4.58T or 100B."""
    if item != "Honey" and n < 10**6:
        return f"{n:,}"
    text = short_number(n)
    return f"{float(text[:-1]):g}{text[-1]}" if text[-1].isalpha() else text


class Cell:
    """One thing a goal asks for."""

    def __init__(self, item, have, need, count, note, go):
        self.item, self.have, self.need, self.count, self.note, self.go = item, have, need, count, note, go
        self.level = min(have / need, 1.0)
        self.done = have >= need
        self.short = amount(item, max(0, need - have))
        self.x = self.y = 0


class GoalView(tk.Canvas):
    """One chosen goal, drawn in one piece: its name and numbers on the left, its honeycomb on the right.
    Left and Right go from cell to cell, Enter opens one."""

    def __init__(self, parent, app, name, compact, most, width=0):
        super().__init__(parent, bg=BG, highlightthickness=0, bd=0, takefocus=1, height=84 if compact else 220)
        self.app, self.name, self.compact, self.most = app, name, compact, most
        self.read()
        giver = QUESTS.get(name, ("", ""))[0]
        self.link = Btn(self, "Update on the Quests page", lambda: app.navigate("Quests", giver),
                        "quiet") if giver and not compact else None
        self.drawn, self.r, self.comb = 0, 60, None
        self.hot, self.at, self.focused = None, 0, False  # the cell under the pointer, the one the keyboard is on
        self.tip = tip_for(self)
        self.bind("<Configure>", lambda e: self.draw(e.width))
        for what in ("<Enter>", "<Motion>"):
            self.bind(what, lambda e: self.point(self.cell_at(e.x, e.y)))
        self.bind("<Leave>", lambda e: self.point(None))
        self.bind("<Destroy>", lambda e: self.tip.hide() if self.tip.on is self else None)
        self.bind("<Button-1>", self.press)
        self.bind("<Button-3>", self.menu)
        self.bind("<FocusIn>", lambda e: self.show(focused=True))
        self.bind("<FocusOut>", lambda e: self.show(focused=False))
        for key, d in (("<Left>", -1), ("<Right>", 1)):
            self.bind(key, lambda e, d=d: self.show(at=(self.at + d) % len(self.cells)))
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda e: later(self, self.cells[self.at].go))
        self.draw(width)

    def read(self):
        app, name = self.app, self.name
        self.cells = app.goal_cells(name)
        self.frac, self.met, self.total = goal_status(app.inv, name, app.quests_done())
        self.ready = self.met == self.total
        self.eta, _color = app.eta_text([name])  # None: nothing left to collect, so what is missing can be blended
        self.blend = self.eta is None and any(not c.done for c in self.cells if c.item not in QUEST_CELLS)

    def renew(self):
        """The numbers changed: draw it again where it is, with the keyboard and the pointer on the same cells."""
        self.read()
        w, self.drawn = self.drawn, 0
        self.draw(w)

    # -- drawing

    def draw(self, w):
        """Everything, for this width: it decides the shape of the comb and how tall the goal is."""
        if w == self.drawn or w < 200:
            return
        self.drawn = w
        self.delete("all")
        tall = self.draw_row(w) if self.compact else self.draw_block(w)
        if tall != int(self["height"]):
            self.configure(height=tall)

    def text(self, x, y, text, font, fill=CREAM, anchor="w", **kw):
        return self.create_text(x, y, text=text, font=font, fill=fill, anchor=anchor, **kw)

    def goal_picture(self, y, size):
        """The goal's own picture at the left edge, y its middle. Returns where it ends."""
        img = self.app.icons.get(self.name, size)
        if img is not None:
            self.create_image(size / 2, max(y, img.height() / 2), image=img, tags="goal")
        else:
            draw_badge(self, size / 2, y, size / 2 - 1, self.name, "goal")
        return self.bbox("goal")[3]

    def draw_block(self, w):
        """The large form. Returns how tall it is."""
        step = 108 if w < 1080 else 116
        words = max(theme.measure(self, t, f) for c in self.cells for t, f in ((c.item, B(9)), (c.count, H(11))))
        step = max(step, 2 * math.ceil((words + 12) / 2))
        room = (w - 300) / step
        shapes = [comb_rows(n, room, 2) for n in {len(self.cells), self.most}]
        left = round(w - max(max(n + s / 2 for s, n in rows) for rows in shapes) * step)
        self.r = step / math.sqrt(3)
        cells, tall = iter(self.cells), 0
        for k, (shift, n) in enumerate(comb_rows(len(self.cells), room, 2)):
            for j in range(n):
                cell = next(cells)
                cell.x, cell.y = left + step // 2 * (1 + shift) + j * step, round(self.r * (1 + 1.5 * k))
            tall = round(self.r * (2 + 1.5 * k)) + 1
        self.draw_comb(left, w, tall)

        wide = left - 32  # the words
        x = 100
        end = self.goal_picture(42, 80)
        size = next((s for s in (22, 19) if theme.measure(self, self.name, H(s)) <= wide - x), 15)
        self.text(x - 1, 18, self.name, H(size))
        color = LEAF if self.ready else HONEY
        self.text(x - 2, 62, f"{self.frac:.0%}", H(34), color)
        at = x + theme.measure(self, f"{self.frac:.0%}", H(34)) + 12
        self.text(at, 69, "Ready to craft" if self.ready else f"{self.met} of {self.total} ready",
                  S(11) if self.ready else B(11), LEAF if self.ready else MUTED)
        y = 100
        if wide < 460:
            x, y = 0, max(y, end + 10)
        if not self.ready:
            y = self.draw_needed(x, y, wide)
        if self.eta or self.blend:
            line = self.text(x, y, self.eta or "You can blend what's missing now.", B(10),
                             MUTED if self.eta else LEAF, "nw", width=wide - x)
            y = self.bbox(line)[3] + 8
        if self.link:
            giver = QUESTS[self.name][0]
            line = self.text(x, y + 12, f"{giver} quests: {self.app.quest_counts.get(giver, 0):,} of {QUESTS_NEEDED}",
                             S(10))
            end = self.bbox(line)[2] + 10
            if end + self.link.winfo_reqwidth() > wide:
                end, y = x - 4, y + 24
            self.create_window(end, y + 12, window=self.link, anchor="w")
            y += 26
        return max(tall, y)

    def draw_needed(self, x, y, wide):
        """What is missing: every number stands out from its name. Returns where it ends."""
        self.text(x, y, "Still needed", B(10), MUTED, "nw")
        at, y = x, y + 22
        giver = QUESTS.get(self.name, ("", ""))[0]
        for c in self.cells:
            if c.done:
                continue
            name = f"{giver} quests" if c.item in QUEST_CELLS else c.item
            number = theme.measure(self, c.short, H(11)) + 5
            total = number + theme.measure(self, name, B(10))
            if at > x and at + total > wide:
                at, y = x, y + 22
            self.text(at, y + 9, c.short, H(11), BERRY)
            self.text(at + number, y + 9, name, B(10))
            at += total + 18
        return y + 28

    def draw_row(self, w):
        """The small form, for many goals. Returns how tall it is."""
        side = 312 if w > 860 else 268
        step = max(44, min(60, (w - side - 28) // self.most // 2 * 2))
        self.r = step / math.sqrt(3)
        tall = round(2 * self.r) + 19
        middle = round(self.r)
        self.goal_picture(middle, 40)
        self.text(56, middle - 11, self.name, H(15))
        self.wait = "blend the rest now" if self.blend else self.app.wait_text(self.name) if self.eta else ""
        if w - side - 28 - self.most * step > 150:  # room for a column with the times
            self.text(w, middle, self.wait[:1].upper() + self.wait[1:], B(11), LEAF if self.blend else MUTED, "e")
            self.wait = ""
        self.text(56, middle + 12, "", B(10), LEAF if self.ready else MUTED, tags="line")
        self.line()
        self.text(side, middle - 11, f"{self.frac:.0%}", H(19), LEAF if self.ready else HONEY, "e")
        for i, c in enumerate(self.cells):
            c.x, c.y = side + 28 + step // 2 + i * step, middle
            if not c.done:
                self.text(c.x, 2 * self.r + 10, c.short, H(10), BERRY, "center")
        self.draw_comb(side + 28, side + 28 + len(self.cells) * step, 2 * middle + 1)
        return tall

    def line(self):
        """What the small line under the name says: where the goal is, or the cell that has the keyboard."""
        cell = self.cells[self.at]
        if self.focused:
            text = cell.item + (", enough" if cell.done else f", {cell.short} more")
        elif self.ready:
            text = "Ready to craft"
        else:
            text = f"{self.met} of {self.total} ready" + (f", {self.wait}" if self.wait else "")
        self.itemconfigure("line", text=text)

    def draw_comb(self, left, right, tall):
        """The cells: their shapes and pictures are put together in one picture without see-through parts, which
        Windows draws much faster than twenty with. The words go on top."""
        self.comb = tk.PhotoImage(master=self, width=right - left, height=tall)
        self.comb.put(BG, to=(0, 0, right - left, tall))
        for c in self.cells:
            for part, x, y in self.cell_parts(c):
                self.tk.call(self.comb, "copy", part, "-to", x - left, max(0, y), "-compositingrule", "overlay")
        self.create_image(left, 0, image=self.comb, anchor="nw", tags="comb")
        for c in self.cells:
            if c.item not in QUEST_CELLS and self.app.icons.get(c.item, self.icon_size()) is None:
                draw_badge(self, c.x, self.icon_middle(c), self.icon_size() / 2 - 2, c.item)
            if not self.compact:
                ink = INK if c.done else CREAM
                self.text(c.x, c.y + self.r * 0.2, c.count, H(11), ink, "center")
                self.text(c.x, c.y + self.r * 0.47, c.item, B(9), ink, "center")
        self.draw_rings()

    def draw_rings(self):
        """The cell under the pointer and the one with the keyboard once more, with a ring, between comb and words."""
        self.delete("ring")
        for i, color in ((self.hot, CREAM), (self.at if self.focused else None, POLLEN)):
            if i is not None and i >= 0:
                for part, x, y in self.cell_parts(self.cells[i], color):
                    self.create_image(x, y, image=part, anchor="nw", tags="ring")
        if self.find_withtag("ring"):
            self.tag_raise("ring", "comb")

    def cell_parts(self, c, ring=None):
        """The pictures a cell is made of, from the bottom up: [(picture, left, top)]."""
        out = []

        def put(picture, x, y):
            out.append((picture, round(x) - picture.width() // 2, round(y) - picture.height() // 2))
        if c.done:
            put(hexagon(self, self.r - 1.5, FULL, ring or HONEY_HI, 3 if ring else 2), c.x, c.y)
        else:
            put(hexagon(self, self.r - 1.5, WAX, ring or WALL, 3 if ring else 2, c.level, AMBER), c.x, c.y)
            for a, b, y in self.honey_top(c):
                line = [0, 0, b - a, 0, b - a, 2, 0, 2]
                out.append((theme.shapes(self, ("honey top",), b - a, 2, [(line, HONEY_HI)]), a, y))
        if c.item in QUEST_CELLS:
            giver = QUESTS[self.name][0]
            icon = self.app.icons.get(giver, self.icon_size()) or bee(self, self.icon_size(), BEES.get(giver, CREAM))
        else:
            icon = self.app.icons.get(c.item, self.icon_size())
        if icon is not None:
            put(icon, c.x, self.icon_middle(c))
        if c.done and not self.compact:
            put(theme.shapes(self, ("tick",), 17, 17, [
                (theme.round_points(0, 0, 17, 17, 8.5), INK), ([4.2, 8.9, 5.6, 7.4, 8.3, 10.3, 7.0, 11.7], LEAF),
                ([7.0, 11.7, 5.8, 10.4, 11.9, 4.8, 13.2, 6.2], LEAF)]), c.x + self.r * 0.56, c.y - self.r * 0.44)
        return out

    def honey_top(self, c):
        """The bright top of the honey, as (from x, to x, y), with a gap where it would run through words."""
        r = self.r - 1.5 - 2 * 1.1547
        y = r - c.level * 2 * r  # from the middle of the cell, down
        half = math.sqrt(3) / 2 * r * min(1.0, 2 - 2 * abs(y) / r) - 0.5
        if not c.level or half < 3:
            return []
        gap = 0
        if not self.compact:
            for at, text, font in ((0.2, c.count, H(11)), (0.47, c.item, B(9))):
                if abs(y - at * self.r) < theme.line_height(self, font) / 2 - 1:
                    gap = theme.measure(self, text, font) / 2 + 3
        parts = ((-half, half),) if not gap else ((-half, -gap), (gap, half))
        return [(round(c.x + a), round(c.x + b), round(c.y + y)) for a, b in parts if b - a > 2]

    def icon_size(self):
        return 24 if self.r < 30 else 40

    def icon_middle(self, c):
        return c.y if self.compact else c.y - self.r * 0.34

    # -- pointer and keyboard

    def show(self, **change):
        """Another cell under the pointer or with the keyboard."""
        if all(getattr(self, k) == v for k, v in change.items()):
            return
        self.__dict__.update(change)
        if not self.drawn:
            return
        self.draw_rings()
        hand = "hand2" if self.hot is not None and self.hot >= 0 else ""
        if hand != str(self["cursor"]):  # setting it draws the whole canvas again
            self.configure(cursor=hand)
        if self.compact:
            self.line()

    def cell_at(self, x, y):
        """The cell there; -1 for the goal's own words in the small form (they have a note too); else None."""
        for i, c in enumerate(self.cells):
            dx, dy = abs(x - c.x), abs(y - c.y)
            if dx <= self.r * math.sqrt(3) / 2 and dy <= self.r - dx / math.sqrt(3):
                return i
        return -1 if self.compact and self.eta and not self.cells[0].x <= x <= self.cells[-1].x + self.r else None

    def point(self, i):
        """The pointer is on this cell now: it gets a ring, and a note if the pointer rests there."""
        if i != self.hot and self.drawn:
            self.show(hot=i)
            if i is None:
                self.tip.hide()
            else:
                self.tip.wait(self, self.eta if i < 0 else self.cells[i].note)

    def press(self, event):
        self.tip.hide()
        i = self.cell_at(event.x, event.y)
        if i is not None and i >= 0:
            later(self, self.cells[i].go)

    def menu(self, event):
        """Right-click on a picture: choose another one."""
        i = self.cell_at(event.x, event.y)
        if i is not None and i >= 0:
            if self.cells[i].item not in QUEST_CELLS:
                self.app.picture_menu(event, self.cells[i].item)
        elif "goal" in self.gettags("current"):
            self.app.picture_menu(event, self.name)


class GoalsPage:
    """Mixed into App."""

    def build_goals(self, page):
        wrap = self.page_area(page)
        self.goals_change = Btn(self.page_tools(page), "Change goals", self.show_picker)
        self.goals_pick = tk.Frame(wrap, bg=BG)  # choosing: at the end, but first when there are no goals
        self.goals_pick.pack(fill="x")
        self.goals_place = {"before": self.goals_pick} if self.chosen else {"after": self.goals_pick, "pady": (24, 0)}
        self.goals_top = self.fill_goals(wrap)   # the chosen goals and what to blend for them
        self.place_goals(self.goals_top)
        self.goal_picker(self.goals_pick)

    def place_goals(self, top):
        top.pack(fill="x", **self.goals_place)
        if "before" in self.goals_place:
            top.lower(self.goals_pick)  # Tab goes the same way

    def fill_goals(self, wrap, width=0):
        """A new frame with the chosen goals and the Blender. With a width it is drawn before it shows."""
        top = tk.Frame(wrap, bg=BG, height=1)
        if not self.chosen:
            self.goals_change.pack_forget()
            return top
        self.goals_change.pack(side="left")
        compact = len(self.chosen) > DETAILED
        most = max(len(TARGETS[g]) + (g in QUESTS) for g in self.chosen)
        if compact:
            self.label(top, "The number under a cell is how many you still need.", B(9), FAINT, bd=0, padx=0).pack(
                anchor="w", pady=(0, 14))
        for i, name in enumerate(self.chosen):
            if i:
                gap = 10 if compact else 26
                tk.Frame(top, bg=EDGE, height=1).pack(fill="x", pady=(gap, gap + 2))
            view = GoalView(top, self, name, compact, most, width)
            view.pack(fill="x", pady=(0 if i or compact else 6, 0))
            self.anchor("Goals", name, view)
        self.next_block(top, width)
        return top

    def show_goal(self, name):
        """A goal's numbers changed while the page is open: only what shows them is drawn again."""
        for view in walk(self.goals_top):
            if isinstance(view, GoalView) and view.name == name:
                view.renew()
        tile = self.goal_tiles[name]
        tile.paint(*tile.state)

    # ------------------------------------------------------------ choosing

    def goal_picker(self, parent):
        head = self.section(parent, PICK, self.picked_note(), first=not self.chosen)
        self.goals_note = head.winfo_children()[-1]
        self.anchor("Goals", PICK, head)
        self.goals_help = Words(parent, "Pick one or more. This page then shows how far you are with each and what is "
                                        "still missing.", B(11), MUTED, bd=0, padx=0)
        self.goals_help.pack(fill="x", pady=(0, 16))
        if self.chosen:
            self.goals_help.pack_forget()
        grid = self.goals_grid = tk.Frame(parent, bg=BG)
        grid.pack(fill="x")
        self.goal_tiles = {}
        for name in TARGETS:
            self.goal_tiles[name] = tile = Tile(
                grid, lambda g=name: self.toggle_goal(g),
                lambda t, w, over, focus, g=name: self.draw_choice(t, w, over, focus, g))
            if name not in self.chosen:
                self.anchor("Goals", name, tile)
        self.flow(grid, list(self.goal_tiles.values()), (4, 3, 2), 226)

    def picked_note(self):
        return f"{len(self.chosen)} of {len(TARGETS)} chosen"

    def flow(self, grid, tiles, columns, least, show=0, width=0):
        """Tiles in as many columns as there is room for; not all of them, but whole rows with at least `show`."""
        def place(width):
            n = next((c for c in columns if (width - 12 * (c - 1)) / c >= least), columns[-1])
            if n != getattr(grid, "columns_now", 0):
                grid.columns_now = n
                for c in range(max(columns)):
                    grid.columnconfigure(c, weight=1 if c < n else 0, uniform="tile" if c < n else "")
                for k, t in enumerate(tiles):
                    if show and k >= math.ceil(show / n) * n:
                        t.grid_remove()
                        continue
                    c = k % n  # the gaps are shared out so that every tile gets the same width
                    t.grid(row=k // n, column=c, sticky="ew", padx=(12 * c // n, 12 - 12 * (c + 1) // n), pady=(0, 12))
        grid.bind("<Configure>", lambda e: place(e.width))
        if width:
            place(width)

    def draw_choice(self, tile, w, over, focused, name):
        on, tall = name in self.chosen, tile.TALL
        fill = WAX_HI if over else WAX if on else BG
        plate(tile, w, tall, fill, POLLEN if focused else HONEY if on else EDGE, 2 if focused else 1)
        tile.picture(self.icons, name, 12)
        frac = goal_status(self.inv, name, self.quests_done())[0]
        tile.create_text(64, tall / 2 - 9, text=name, font=S(11), fill=CREAM, anchor="w")
        tile.create_text(64, tall / 2 + 11, text=f"{short_honey(TARGETS[name]['Honey'])} honey, {frac:.0%} there",
                         font=B(9), fill=MUTED, anchor="w")
        tile.create_image(w - 24, tall / 2, image=hexagon(tile, 11, HONEY if on else fill, None if on else LINE, 2))
        if on:
            tile.create_text(w - 24, tall / 2, text=GLYPH["check"], font=G(9), fill=INK)

    def show_picker(self):
        """Go to choosing goals; with the keyboard, on to the first one."""
        by_key = self.root.focus_get() is self.goals_change
        self.pages["Goals"].scroll.scroll_to(self.goals_pick, glide=True)
        if by_key:
            next(iter(self.goal_tiles.values())).focus_set()

    def arrive_goals(self, item):
        """Came for a goal that isn't chosen: Enter chooses it."""
        if item in self.goal_tiles and item not in self.chosen:
            self.goal_tiles[item].focus_set()

    def toggle_goal(self, name, focus=None):
        """Choose a goal or drop it. focus: the craft plan's goal to go back to (undo)."""
        before = self.goal_var.get()
        if name in self.chosen:
            self.chosen.remove(name)
        else:
            self.chosen.append(name)
            self.chosen.sort(key=list(TARGETS).index)
        if focus in self.chosen:
            self.goal_var.set(focus)
        if self.goal_var.get() not in self.chosen:
            self.goal_var.set(ALL_GOALS)
        self.save()
        self.touch()
        self.refresh_sidebar()
        self.redraw_goals(name)
        if focus is None:
            on = name in self.chosen
            self.notify(f"{'Added' if on else 'Removed'} {name} {'to' if on else 'from'} your goals.", "Undo",
                        lambda: self.toggle_goal(name, before))

    def redraw_goals(self, name):
        """After choosing: the goals change, and what you clicked stays where it is on the screen. So the new part is
        made ready first, then put in place and scrolled to in one go."""
        area, tile, old = self.pages["Goals"].scroll, self.goal_tiles[name], self.goals_top
        at = area.place_of(tile) - area.offset
        new = self.goals_top = self.fill_goals(old.master, old.winfo_width())
        new.update_idletasks()
        old.pack_forget()
        self.place_goals(new)
        if "before" in self.goals_place:
            grown = new.winfo_reqheight() - old.winfo_height()
            area.inner.place_configure(y=-round(min(max(0, area.offset + grown), max(0, area.limit() + grown))))
        tile.paint(*tile.state)
        self.goals_note.configure(text=self.picked_note())
        if not self.chosen:
            self.goals_help.pack(fill="x", pady=(0, 16), before=self.goals_grid)
        if name not in self.chosen:
            self.anchor("Goals", name, tile)
        area.update_idletasks()
        area.jump(area.place_of(tile) - at)
        old.destroy()

    # ------------------------------------------------------------ the numbers

    def goal_cells(self, name):
        """What a goal asks for, as cells of its comb: the items, then its quests."""
        cells = []
        for item, need in TARGETS[name].items():
            have = self.inv.get(item, 0)
            count = f"{amount(item, have)} / {amount(item, need)}"
            note = f"{item}: {amount(item, have)} of {amount(item, need)}."
            note += " Enough." if have >= need else f" Need {amount(item, need - have)} more."
            note += "\nClick to open its recipe." if item in RECIPES else "\nClick to change how many you have."
            cells.append(Cell(item, have, need, count, note, lambda i=item: self.open_item(i)))
        if name in QUESTS:
            giver, label = QUESTS[name]
            have = self.quest_counts.get(giver, 0)
            cells.append(Cell(label, have, QUESTS_NEEDED, f"{min(have, QUESTS_NEEDED)} / {QUESTS_NEEDED}",
                              f"{giver} quests: {have:,} of {QUESTS_NEEDED}.\nClick to update them on the Quests page.",
                              lambda: self.navigate("Quests", giver)))
        return cells

    def plan_label(self):
        names = self.plan_targets()
        return names[0] if len(names) == 1 else "both goals" if len(names) == 2 else f"all {len(names)} goals"

    def next_block(self, parent, width=0):
        crafts, short = plan(self.inv, self.plan_targets(), self.plan_buys())
        steps = craft_order(crafts)
        head = self.section(parent, NEXT, f"For {self.plan_label()}")
        self.anchor("Goals", NEXT, head)
        Btn(head, "Open the craft plan", lambda: self.navigate("Craft plan"), "quiet").pack(side="right")
        if not steps:
            self.label(parent, "Nothing to blend. You already own every crafted material.", S(11), LEAF,
                       bd=0, padx=0).pack(anchor="w")
        else:
            grid = tk.Frame(parent, bg=BG)
            grid.pack(fill="x")
            self.flow(grid, [Tile(grid, lambda i=item: self.navigate("Recipes", i),
                                  lambda t, w, over, focus, i=item, n=n: self.draw_step(t, w, over, focus, i, n))
                             for item, n in steps[:6]], (5, 3), 150, 5, width)
        if short:
            blend = f"{counted(len(steps), 'item')} to blend and " if steps else ""
            self.label(parent, f"{blend}{counted(len(short), 'raw material')} still to collect.", B(10), MUTED, bd=0,
                       padx=0).pack(anchor="w")

    def draw_step(self, tile, w, over, focused, item, n):
        plate(tile, w, tile.TALL, WAX_HI if over else WAX, POLLEN if focused else None, 2 if focused else 1)
        tile.picture(self.icons, item, 12)
        tile.create_text(64, tile.TALL / 2 - 10, text=f"{n:,}", font=H(15), fill=CREAM, anchor="w")
        tile.create_text(64, tile.TALL / 2 + 12, text=item, font=B(10), fill=MUTED, anchor="w")

    def wait_text(self, name):
        """The time estimate in a few words, for the small form."""
        days, _slowest, unknown, _per = time_to_goal(self.inv, [name], gather_rates(self.history), self.plan_buys())
        if days is None:
            return ""
        return f"{short_days(days)} or more" if unknown else f"about {short_days(days)}"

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
