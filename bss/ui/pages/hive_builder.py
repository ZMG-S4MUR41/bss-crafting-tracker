"""The Hive builder: put your bees in the 50 slots, see what the hive is worth, and what to do next.

The comb is drawn as in the game: five columns, the 2nd and the 4th half a slot higher. You pick what a click does (put
a bee, gift it, give it a mutation, swap two, take one out) and click or drag over the slots; a right click takes a bee
out. Everything else follows from the hive and is drawn again a moment after the last click.
"""

import copy
import tkinter as tk

from bss.tracker import hive as hives
from bss.tracker.hive import BEES, COMBOS, MUTATIONS, SIZE
from bss.ui import theme
from bss.ui.pages.recipes import Flow, Rows
from bss.ui.widgets import (
    B, BG, Bar, Btn, CREAM, Card, Choice, EDGE, FAINT, G, GLYPH, H, HONEY, HONEY_HI, LEAF, LINE, MUTED, POLLEN, Pill, S,
    Segments, Stepper, Tiles, WAX, Words, elided, later, mix, round_rect, surface, tip_for,
)

WIDE, HIGH, SLANT = 94, 52, 20      # a slot, and how far its slanted sides reach in
STEP = WIDE - SLANT                 # from column to column
EDGE_ROOM = 4                       # round the comb
COMB_W = STEP * (hives.ACROSS - 1) + WIDE + 2 * EDGE_ROOM
COMB_H = HIGH * 10 + HIGH // 2 + 2 * EDGE_ROOM
FILL = {"blue": "#1d4f86", "red": "#86303c", "white": "#566166"}
EMPTY = mix(BG, EDGE, 0.45)
RIM = ("#ffd34d", "#ff8f6b", "#a5e887", "#7fd6ff", "#ff9de0", "#ffffff", "#c9a7ff", "#5fe0c0", "#ffb03b", "#e4f06a")
SHORT = {"Ability Rate": "Ability", "Convert Amount": "Convert", "Critical Chance": "Critical",
         "Gather Amount": "Gather", "Instant Conversion": "Instant", "Movespeed": "Speed"}
TOOLS = (("put", "Put a bee"), ("gift", "Gifted"), ("mutate", "Mutation"), ("swap", "Swap two"), ("out", "Take out"))
SAY = {"put": "Choose a bee, then click the slots it is in. You can drag over several.",
       "gift": "Click the bees that are gifted. Click again to undo it.",
       "mutate": "Choose a mutation and click the bees that have it.",
       "swap": "Click two slots and their bees change places.",
       "out": "Click a slot to empty it. A right click does the same at any time."}
NO_MUTATION = "No mutation"
AUTO = "Automatic"    # the colour is what the bees say
BASKET = (("Blue", "blue"), ("Red", "red"), ("Colourless", "white"), ("Event", None))
COLOR_NAMES = {"blue": "Blue", "red": "Red", "white": "White", "mixed": "Mixed"}
# What the guides agree on since Hive Combos came with Beesmas, December 25, 2026
NOW = {
    "blue": "Still the strongest for most players, from early on. Buoyant, Tadpole and Diamond Bees with Emboldening Song, "
            "Hyper Pop and Furry Friends; then Floating Wish or True Blue.",
    "red": "For level 20 and up with everything gifted: about as many Spicy, Precise and Vector Bees, and six or seven combos, "
           "first Red Faction and Mythic Trio.",
    "white": "The newest and the latest to pay off: 17 Vector and 7 Precise Bees, more Carpenter Bees than before, and seven "
             "combos round Fighter Jet.",
    "mixed": "The start for everyone: one gifted of every kind, four Baby and three or more Music Bees, and the cheap combos "
             "without mutations. With 50 bees it is time for one colour.",
}


def hex_points(x, y, inset=0.0):
    """A slot's outline, its left top corner at x, y."""
    a = inset * 1.1
    return [x + a, y + HIGH / 2, x + SLANT + a * 0.45, y + inset, x + WIDE - SLANT - a * 0.45, y + inset,
            x + WIDE - a, y + HIGH / 2, x + WIDE - SLANT - a * 0.45, y + HIGH - inset, x + SLANT + a * 0.45, y + HIGH - inset]


def corner(slot):
    x, y = hives.xy(slot)
    return EDGE_ROOM + x * STEP, EDGE_ROOM + y * HIGH // 2


def cell_picture(widget, fill, rim, line):
    return theme.shapes(widget, ("slot", fill, rim, line), WIDE, HIGH,
                        [(hex_points(0, 0, 1), rim), (hex_points(0, 0, 1 + line), fill)])


def short_name(bee):
    return BEES[bee]["name"].removesuffix(" Bee")


class Comb(tk.Canvas):
    """The 50 slots. act(slot, first) for a click (first) and for every slot dragged over; out(slot) for a right
    click. With the keyboard: the arrows go from slot to slot, Enter does what a click does, Delete empties."""

    def __init__(self, parent, hive, act, done, out):
        super().__init__(parent, width=COMB_W, height=COMB_H, bg=surface(parent), highlightthickness=0, bd=0, takefocus=1,
                         cursor="hand2")
        self.hive, self.act, self.done, self.out = hive, act, done, out
        self.rims = {}          # slot -> the colour of the combo it is in
        self.over = self.at = self.held = None  # slots: under the pointer, with the keyboard, chosen for a swap
        self.last = None
        self.tip = tip_for(self)
        self.bind("<Motion>", lambda e: self.point(self.slot(e.x, e.y)))
        self.bind("<Leave>", lambda e: self.point(None))
        self.bind("<Button-1>", self.press)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", lambda e: self.release())
        self.bind("<Button-3>", lambda e: self.slot(e.x, e.y) is not None and self.out(self.slot(e.x, e.y)))
        self.bind("<FocusIn>", lambda e: self.go(self.at if self.at is not None else 0))
        self.bind("<FocusOut>", lambda e: self.show(focus=False))
        self.bind("<Destroy>", lambda e: self.tip.hide() if self.tip.on is self else None)
        for key, d in (("Up", (0, -2)), ("Down", (0, 2)), ("Left", (-1, 0)), ("Right", (1, 0))):
            self.bind(f"<{key}>", lambda e, d=d: self.step(*d) or "break")
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda e: self.enter() or "break")
        self.bind("<Delete>", lambda e: self.at is not None and self.out(self.at))
        self.focus_on = False
        for k in range(SIZE):
            self.draw(k)

    @staticmethod
    def slot(px, py):
        """The slot at this point, None beside the comb. The slanted sides count as they look."""
        for k in range(SIZE):
            x, y = corner(k)
            dx, dy = px - x, abs(py - y - HIGH / 2)
            if dy < HIGH / 2 and SLANT * dy / (HIGH / 2) <= dx <= WIDE - SLANT * dy / (HIGH / 2):
                return k
        return None

    def show(self, focus):
        self.focus_on = focus
        if self.at is not None:
            self.draw(self.at)

    def go(self, slot):
        before, self.at, self.focus_on = self.at, slot, True
        for k in {before, slot} - {None}:
            self.draw(k)

    def step(self, dx, dy):
        k = self.at or 0
        x, y = hives.xy(k)
        slot = hives.slot_at(x, y + dy) if dy else k + dx if 0 <= x + dx < hives.ACROSS else None
        if slot is not None:
            self.go(slot)

    def enter(self):
        if self.at is not None:
            self.act(self.at, True)
            self.done()

    def point(self, slot):
        if slot != self.over:
            before, self.over = self.over, slot
            for k in {before, slot} - {None}:
                self.draw(k)
            self.tip.hide()
            if slot is not None and self.hive["slots"][slot]:
                self.tip.wait(self, self.about(slot), 600)

    def about(self, slot):
        s = self.hive["slots"][slot]
        b = BEES[s["bee"]]
        text = f"{'Gifted ' if s['gifted'] else ''}{b['name']}, {b['rarity'].lower()}"
        text += f"\nMutation: {s['mutation']}" if s["mutation"] else ""
        return text + f"\nGifted bonus: {b['gifted']}"

    def press(self, event):
        self.focus_set()
        self.last = slot = self.slot(event.x, event.y)
        if slot is not None:
            self.go(slot)
            self.act(slot, True)

    def drag(self, event):
        slot = self.slot(event.x, event.y)
        if slot is not None and self.last is not None and slot != self.last:
            self.last = slot
            self.act(slot, False)

    def release(self):
        self.last = None
        self.done()

    def draw(self, k):
        tag, s = f"s{k}", self.hive["slots"][k]
        x, y = corner(k)
        self.delete(tag)
        fill = FILL[BEES[s["bee"]]["color"]] if s else EMPTY
        if k == self.over:
            fill = mix(fill, CREAM, 0.14)
        rim = self.rims.get(k)
        line = 3 if rim else 1
        if k == self.held:
            rim, line = CREAM, 3
        if k == self.at and self.focus_on:
            rim, line = POLLEN, 3
        self.create_image(x, y, anchor="nw", image=cell_picture(self, fill, rim or mix(BG, LINE, 0.35), line), tags=tag)
        mid = y + HIGH / 2
        if not s:
            self.create_text(x + WIDE / 2, mid, text=GLYPH["add"], font=G(9), fill=LINE, tags=tag)
            return
        small = SHORT.get(s["mutation"], s["mutation"])
        parts = [("\u2605", B(7), HONEY, 9)] * s["gifted"] + [(short_name(s["bee"]), S(9), CREAM, 15)]
        parts += [(small, B(8), mix(fill, CREAM, 0.8), 12)] if small else []
        top = mid - sum(p[3] for p in parts) / 2
        for text, font, color, tall in parts:
            self.create_text(x + WIDE / 2, top + tall / 2, text=text, font=font, fill=color, tags=tag)
            top += tall


class Basket(tk.Canvas):
    """All 46 bees to choose from, by colour; the number beside a name is how many are in the hive."""

    TALL, GAP, LEAST = 28, 4, 94

    def __init__(self, parent, chosen, command):
        super().__init__(parent, width=200, height=300, bg=surface(parent), highlightthickness=0, bd=0, takefocus=1,
                         cursor="hand2")
        self.chosen, self.command, self.count, self.over, self.boxes, self.wide = chosen, command, {}, None, {}, 0
        self.focused = False
        self.tip = tip_for(self)
        self.groups = []
        for title, color in BASKET:
            self.groups.append((title, [b for b, x in BEES.items() if (x["rarity"] == "Event") == (color is None)
                                        and color in (None, x["color"])]))
        self.order = [b for _t, bees in self.groups for b in bees]
        self.bind("<Configure>", lambda e: e.width != self.wide and self.arrange(e.width))
        self.bind("<Motion>", lambda e: self.point(self.bee_at(e.x, e.y)))
        self.bind("<Leave>", lambda e: self.point(None))
        self.bind("<Button-1>", lambda e: self.bee_at(e.x, e.y) and self.choose(self.bee_at(e.x, e.y)))
        for what, on in (("<FocusIn>", True), ("<FocusOut>", False)):
            self.bind(what, lambda e, on=on: (setattr(self, "focused", on), self.draw(self.chosen)))
        for key, d in (("Left", -1), ("Right", 1), ("Up", 0), ("Down", 0)):
            self.bind(f"<{key}>", lambda e, d=d, key=key: self.step(d, key) or "break")
        self.bind("<Destroy>", lambda e: self.tip.hide() if self.tip.on is self else None)

    def arrange(self, width):
        self.wide = width
        if width < 100:
            return
        self.delete("all")
        n = max(2, (width + self.GAP) // (self.LEAST + self.GAP))
        w, y = (width + self.GAP) // n - self.GAP, 0
        for title, bees in self.groups:
            self.create_text(0, y + 8, text=title, font=B(9), fill=FAINT, anchor="w")
            y += 20
            for i, b in enumerate(bees):
                self.boxes[b] = (i % n * (w + self.GAP), y + i // n * (self.TALL + self.GAP), w)
                self.draw(b)
            y += -(-len(bees) // n) * (self.TALL + self.GAP) + 8
        self.configure(height=y)

    def draw(self, b):
        if b not in self.boxes:
            return
        x, y, w = self.boxes[b]
        self.delete(b)
        base = FILL[BEES[b]["color"]]
        on = b == self.chosen
        fill = base if on else mix(WAX, base, 0.6 if b == self.over else 0.32)
        rim = POLLEN if on and self.focused else HONEY if on else None
        self.create_image(x, y, anchor="nw", tags=b, image=round_rect(self, w, self.TALL, 7, fill, rim, 2, str(self["bg"])))
        n = self.count.get(b, 0)
        room = w - 16 - (theme.measure(self, str(n), H(9)) + 6 if n else 0)
        self.create_text(x + 8, y + self.TALL / 2, text=elided(self, short_name(b), S(9), room), font=S(9), fill=CREAM,
                         anchor="w", tags=b)
        if n:
            self.create_text(x + w - 8, y + self.TALL / 2, text=str(n), font=H(9), fill=HONEY_HI, anchor="e", tags=b)

    def counted(self, count):
        before, self.count = self.count, count
        for b in self.order:
            if before.get(b, 0) != count.get(b, 0):
                self.draw(b)

    def bee_at(self, px, py):
        return next((b for b, (x, y, w) in self.boxes.items() if x <= px < x + w and y <= py < y + self.TALL), None)

    def point(self, b):
        if b != self.over:
            before, self.over = self.over, b
            for k in {before, b} - {None}:
                self.draw(k)
            self.tip.hide()
            if b:
                x = BEES[b]
                self.tip.wait(self, f"{x['name']}, {x['rarity'].lower()}\nGifted bonus: {x['gifted']}", 600)

    def choose(self, b):
        before, self.chosen = self.chosen, b
        for k in (before, b):
            self.draw(k)
        later(self, lambda: self.command(b))

    def step(self, d, key):
        if d:
            return self.choose(self.order[(self.order.index(self.chosen) + d) % len(self.order)])
        x, y, _w = self.boxes[self.chosen]
        way = 1 if key == "Down" else -1
        rows = [b for b, (bx, by, _bw) in self.boxes.items() if (by - y) * way > 0]
        if rows:
            self.choose(min(rows, key=lambda b: (abs(self.boxes[b][1] - y), abs(self.boxes[b][0] - x))))


class Tools(Segments):
    """Segments that go on in another line where there is no room."""

    gap, between, arrange = 4, 4, Flow.arrange

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        for b in self.buttons.values():
            b.pack_forget()
        self.configure(height=1)
        self.bind("<Configure>", lambda e: self.arrange())


class ManyRows(Rows):
    """Rows for a long list: the first ones at once, the others a few at a time, so that nothing waits for them."""

    AT_ONCE = 12
    later = looks = None

    def arrange(self):
        if self.later:
            self.after_cancel(self.later)
            self.later = None
        self.left = self.AT_ONCE  # how many of them may be drawn: super().arrange() asks for all
        super().arrange()
        self.left = len(self.things)
        self.go_on(self.AT_ONCE)

    def draw(self, k):
        if k < self.left:
            super().draw(k)

    def go_on(self, k):
        self.later = None
        for row in range(k, min(k + 6, len(self.things))):
            self.draw(row)
        if k + 6 < len(self.things):
            self.later = self.after(8, self.go_on, k + 6)

    def destroy(self):
        if self.later:
            self.after_cancel(self.later)
            self.later = None
        super().destroy()


def draw_shape(c, name, x, y, rim=None, size=11):
    """A combo's shape, small, its left top corner at x, y on a Rows canvas."""
    w, h = round(size * 1.55), size
    for dx, dy, b, *g in COMBOS[name]["bees"]:
        pts = [(v * w if k % 2 == 0 else v * h) for k, v in enumerate((0, .5, .25, 0, .75, 0, 1, .5, .75, 1, .25, 1))]
        inner = [(1.4 if k % 2 == 0 else 1.2) + v * (1 - 2.6 / (w if k % 2 == 0 else h)) for k, v in enumerate(pts)]
        pic = theme.shapes(c, ("mini", BEES[b]["color"], bool(g), size), w + 1, h + 1,
                           [(pts, HONEY if g else CREAM), (inner, mix(FILL[BEES[b]["color"]], CREAM, 0.12))])
        c.create_image(c.origin[0] + x + dx * round(w * .78), c.origin[1] + y + dy * (h + 1) // 2, image=pic, anchor="nw",
                       tags=c.tag)


class HivePage:
    """Mixed into App. Uses hive (see tracker/hive.py), schedule_save() and the shell."""

    hive_tool, hive_bee, hive_mutation, hive_gift = "put", "basic", MUTATIONS[0], False
    hive_all = False        # every combo is listed, not only the best ones
    hive_query = ""
    hive_moves = ()         # the swaps to do in the game after "Move them"
    hive_note = ""
    hive_job = None

    def build_hive_builder(self, page):
        self.hive_page = page
        self.__dict__.setdefault("hive_past", [])
        tools = self.page_tools(page)
        self.hive_undo = Btn(tools, "Undo", self.hive_back, tip="Takes back the last change to the hive")
        self.hive_undo.pack(side="left", padx=(0, 8))
        Btn(tools, "Empty the hive", self.hive_empty, "ghost").pack(side="left")
        wrap = self.page_area(page)

        top = tk.Frame(wrap, bg=BG)
        top.pack(fill="x", pady=(4, 0))
        self.hive_comb = Comb(top, self.hive, self.hive_act, self.hive_done, self.hive_take_out)
        self.hive_comb.pack(side="left", anchor="n")
        side = tk.Frame(top, bg=BG)
        side.pack(side="left", fill="both", expand=True, padx=(24, 0))
        self.build_hive_score(side)
        self.build_hive_tools(side)

        below = tk.Frame(wrap, bg=BG)
        below.pack(fill="x")
        left, right = tk.Frame(below, bg=BG), tk.Frame(below, bg=BG)
        self.anchor("Hive builder", "What to improve", self.section(left, "What to improve", "most points first"))
        self.hive_advice = tk.Frame(left, bg=BG)
        self.hive_advice.pack(fill="x")
        self.anchor("Hive builder", "Hive rating", self.section(right, "Where the points come from"))
        self.build_hive_parts(right)
        self.hive_columns(below, left, right, 900)
        below.bind("<Configure>", lambda e: self.hive_columns(below, left, right, e.width))

        head = self.section(wrap, "Hive Combos")
        self.hive_combo_note = tk.Label(head, font=B(10), fg=FAINT, bg=BG)
        self.hive_combo_note.pack(side="left", padx=(12, 0), pady=(4, 0))
        self.anchor("Hive builder", "Hive Combos", head)
        self.hive_more = Btn(head, "Show all 204", self.hive_show_all, "quiet")
        self.hive_more.pack(side="right")
        self.hive_search = self.search_box(head, self.hive_filter, "Filter: name, bee or effect", 24)
        self.hive_search.pack(side="right", padx=(0, 12))
        if self.hive_query:
            self.hive_search.insert(0, self.hive_query)
        Words(wrap, "Put the bees of a combo in exactly this shape, anywhere in the hive: it can't be turned or mirrored. A gold "
              "rim means that bee has to be gifted. Each bee counts for one combo only. Click one to put it in the hive.",
              B(10), MUTED, most=900).pack(fill="x", pady=(0, 10))
        self.hive_combos = ManyRows(wrap, 74, self.paint_hive_combo, columns=2, narrowest=430, between=2)
        self.hive_combos.pack(fill="x")
        self.hive_none = tk.Label(wrap, text="No combo has that in it.", font=B(10), fg=MUTED, bg=BG, anchor="w")

        self.build_hive_guides(wrap)
        self.hive_refresh()

    @staticmethod
    def hive_columns(below, left, right, width):
        """The advice and the points side by side, or under each other."""
        n = 2 if width >= 820 else 1
        if getattr(below, "now", 0) != n:
            below.now = n
            below.columnconfigure(0, weight=1)
            below.columnconfigure(1, weight=0, minsize=300 if n == 2 else 0)
            left.grid(row=0, column=0, sticky="new")
            right.grid(row=0 if n == 2 else 1, column=1 if n == 2 else 0, sticky="new", padx=(36 if n == 2 else 0, 0))

    # ---- the parts

    def build_hive_score(self, side):
        card = Card(side, padx=18, pady=12)
        card.pack(fill="x")
        row = tk.Frame(card.body, bg=WAX)
        row.pack(fill="x")
        self.hive_total = tk.Label(row, font=H(34), fg=HONEY, bg=WAX, bd=0, padx=0, pady=0)
        self.hive_total.pack(side="left")
        tk.Label(row, text="of 100", font=B(11), fg=MUTED, bg=WAX).pack(side="left", padx=(8, 0), pady=(14, 0))
        words = tk.Frame(card.body, bg=WAX)
        row.bind("<Configure>", lambda e: self.hive_beside(words, row, e.width))
        self.hive_kind = tk.Label(words, font=S(11), fg=CREAM, bg=WAX, anchor="w")
        self.hive_kind.pack(fill="x")
        self.hive_near = Words(words, "", B(9), MUTED)
        self.hive_near.pack(fill="x")
        self.hive_bar = Bar(card.body, 6)
        self.hive_bar.pack(fill="x", pady=(8, 0))
        self.hive_beside(words, row, 600)

    def hive_beside(self, words, row, width):
        """What kind of hive it is: beside the number, or under it."""
        beside = width >= 400
        if getattr(words, "beside", None) != beside:
            words.beside = beside
            words.pack_forget()
            if beside:
                words.pack(in_=row, side="left", fill="x", expand=True, padx=(18, 0))
            else:
                words.pack(fill="x", before=self.hive_bar)
            words.lift()

    def build_hive_tools(self, side):
        row = Flow(side, 18, 8)
        row.pack(fill="x", pady=(14, 0))
        level = tk.Frame(row, bg=BG)
        tk.Label(level, text="Average level", font=B(10), fg=MUTED, bg=BG).pack(side="left", padx=(0, 4))
        self.hive_level = Stepper(level, self.hive["level"], self.hive_set_level, 1, hives.TOP_LEVEL, 4)
        self.hive_level.pack(side="left")
        aim = tk.Frame(row, bg=BG)
        tk.Label(aim, text="Rate it as", font=B(10), fg=MUTED, bg=BG).pack(side="left", padx=(0, 8))
        names = {AUTO: "auto", **{v: k for k, v in COLOR_NAMES.items()}}
        self.hive_aim = Choice(aim, tuple(names), next(n for n, v in names.items() if v == self.hive["aim"]),
                               lambda n: self.hive_set_aim(names[n]), 11)
        self.hive_aim.pack(side="left")

        self.hive_tools = Tools(side, TOOLS, self.hive_tool, self.hive_set_tool, font=S(9))
        self.hive_tools.pack(fill="x", pady=(14, 0))
        self.hive_say = Words(side, "", B(9), FAINT)
        self.hive_say.pack(fill="x", pady=(6, 8))
        self.hive_mutations = tk.Frame(side, bg=BG)
        Choice(self.hive_mutations, (*MUTATIONS, NO_MUTATION), self.hive_mutation or NO_MUTATION, self.hive_set_mutation,
               20).pack(side="left")
        self.hive_basket = Basket(side, self.hive_bee, self.hive_choose)
        self.hive_basket.pack(fill="x")
        self.hive_show_tool()

    def build_hive_parts(self, box):
        self.hive_parts = {}
        for key, name, most in hives.PARTS:
            line = tk.Frame(box, bg=BG)
            line.pack(fill="x", pady=(0, 10))
            tk.Label(line, text=name, font=B(10), fg=CREAM, bg=BG).pack(side="left")
            number = tk.Label(line, font=H(10), fg=MUTED, bg=BG)
            number.pack(side="right")
            bar = Bar(box, 5)
            bar.pack(fill="x", pady=(0, 12))
            self.hive_parts[key] = number, bar
        Words(box, "100 is the best hive the guides know for this colour. Beequips, amulets and gear aren't in it, and the meta "
              "with Hive Combos is new: these numbers are an estimate.", B(9), FAINT).pack(fill="x", pady=(2, 0))

    def build_hive_guides(self, wrap):
        self.anchor("Hive builder", "Guide hives",
                    self.section(wrap, "Guide hives", "since Hive Combos came, December 25, 2026"))
        Words(wrap, "Open one to compare or to start from. It takes the place of the hive above; Undo brings yours back.",
              B(10), MUTED, most=900).pack(fill="x", pady=(0, 4))
        for color, name in COLOR_NAMES.items():
            tk.Label(wrap, text=name, font=S(12), fg=CREAM, bg=BG, anchor="w").pack(fill="x", pady=(14, 2))
            Words(wrap, NOW[color], B(10), MUTED, most=900).pack(fill="x", pady=(0, 10))
            tiles = Tiles(wrap, 3, 270)
            tiles.pack(fill="x")
            for g in hives.GUIDES:
                if g["color"] == color:
                    self.hive_guide_card(tiles, g)
            tiles.lay()
        Words(wrap, "Where the bees stand and what the combos do is from bssmeta.org, cixgaming.com and the Bee Swarm Simulator Wiki.",
              B(9), FAINT, most=900).pack(fill="x", pady=(10, 0))

    def hive_guide_card(self, tiles, g):
        card = Card(tiles, outline=EDGE, padx=14, pady=10)
        head = tk.Frame(card.body, bg=WAX)
        head.pack(fill="x")
        tk.Label(head, text=g["name"], font=S(11), fg=CREAM, bg=WAX).pack(side="left")
        total = hives.rate(hives.guide(g["name"]), g["color"])["total"]
        tk.Label(head, text=str(total), font=H(12), fg=HONEY, bg=WAX).pack(side="right")
        n = len(g["combos"])
        Words(card.body, f"Level {g['level']}" + (f", {n} combos" if n else ""), B(9), FAINT).pack(fill="x")
        Words(card.body, g["note"], B(9), MUTED).pack(fill="x", pady=(4, 0))
        card.clickable(lambda: self.hive_open_guide(g["name"]))

    # ---- what a click does

    def hive_set_tool(self, tool):
        self.hive_tool = tool
        self.hive_hold(None)
        self.hive_show_tool()

    def hive_show_tool(self):
        self.hive_tools.pick(self.hive_tool, tell=False)
        self.hive_say.configure(text=SAY[self.hive_tool])
        self.hive_mutations.pack_forget()
        if self.hive_tool == "mutate":
            self.hive_mutations.pack(fill="x", pady=(0, 10), before=self.hive_basket)

    def hive_choose(self, b):
        self.hive_bee = b
        self.hive_set_tool("put")

    def hive_set_mutation(self, name):
        self.hive_mutation = None if name == NO_MUTATION else name

    def hive_hold(self, slot):
        before, self.hive_comb.held = self.hive_comb.held, slot
        for k in {before, slot} - {None}:
            self.hive_comb.draw(k)

    def hive_remember(self):
        """Before a change: Undo comes back to this."""
        self.hive_past.append(copy.deepcopy(self.hive))
        del self.hive_past[:-50]
        self.hive_moves, self.hive_note = (), ""

    def hive_act(self, slot, first):
        """A click on a slot, or dragging over it."""
        slots, tool = self.hive["slots"], self.hive_tool
        s = slots[slot]
        if tool == "swap":
            held = self.hive_comb.held
            if held is None:
                self.hive_hold(slot)
            elif first or held != slot:
                self.hive_hold(None)
                if held != slot:
                    self.hive_remember()
                    slots[held], slots[slot] = slots[slot], slots[held]
                    self.hive_changed(held, slot)
            return
        if first and tool == "gift":
            self.hive_gift = not (s and s["gifted"])
        if tool == "put":
            new = s if s and s["bee"] == self.hive_bee else hives.bee(self.hive_bee)
        elif tool == "gift":
            new = s and dict(s, gifted=self.hive_gift)
        elif tool == "mutate":
            new = s and dict(s, mutation=self.hive_mutation)
        else:
            new = None
        if first:
            self.hive_stroke = False
        if new != s:
            if first or not self.hive_stroke:  # one drag is one step for Undo
                self.hive_remember()
                self.hive_stroke = True
            slots[slot] = new
            self.hive_changed(slot)

    hive_stroke = False

    def hive_done(self):
        """The mouse button was let go."""
        self.hive_stroke = False

    def hive_take_out(self, slot):
        if self.hive["slots"][slot]:
            self.hive_remember()
            self.hive["slots"][slot] = None
            self.hive_changed(slot)

    def hive_set_level(self, level):
        if level != self.hive["level"]:
            self.hive_remember()
            self.hive["level"] = level
            self.hive_changed()

    def hive_set_aim(self, aim):
        if aim != self.hive["aim"]:
            self.hive_remember()
            self.hive["aim"] = aim
            self.hive_changed()

    def hive_take(self, new, note="", moves=()):
        """Another hive in place of this one. The comb keeps the same object."""
        self.hive.update({k: copy.deepcopy(new[k]) for k in ("slots", "level", "aim")})
        self.hive_note, self.hive_moves = note, moves
        self.hive_level.set(self.hive["level"])
        self.hive_aim.set(AUTO if self.hive["aim"] == "auto" else COLOR_NAMES[self.hive["aim"]])
        self.hive_hold(None)
        self.hive_changed(*range(SIZE))

    def hive_back(self):
        if self.hive_past:
            self.hive_take(self.hive_past.pop())

    def hive_empty(self):
        if any(self.hive["slots"]):
            self.hive_remember()
            self.hive_take(dict(self.hive, slots=[None] * SIZE))

    def hive_open_guide(self, name):
        self.hive_remember()
        self.hive_take(hives.guide(name), f"This is the guide hive \u201c{name}\u201d. Undo brings yours back.")
        self.hive_page.scroll.glide(0)

    def hive_put_combo(self, name):
        self.hive_remember()
        new, _slots = hives.put_combo(self.hive, name)
        self.hive_take(new, f"{name} is in the hive now.")
        self.hive_page.scroll.glide(0)

    def hive_arrange(self):
        better = hives.arrange(self.hive)
        if better:
            self.hive_remember()
            before = [s and s["bee"] for s in self.hive["slots"]]
            moves = []
            for a, b in better[2]:
                moves.append(f"{BEES[before[a]]['name']} ({hives.where_is(a)}) with {BEES[before[b]]['name']} ({hives.where_is(b)})")
                before[a], before[b] = before[b], before[a]
            self.hive_take(better[0], "", tuple(moves))

    # ---- what follows from the hive

    def hive_changed(self, *slots):
        for k in slots:
            self.hive_comb.draw(k)
        self.schedule_save()
        if self.hive_job:
            self.root.after_cancel(self.hive_job)
        self.hive_job = self.root.after(90, self.hive_refresh)

    def hive_refresh(self):
        """Rating, outlines, advice and combos for the hive as it is."""
        if self.hive_job:
            self.root.after_cancel(self.hive_job)
            self.hive_job = None
        if not self.hive_comb.winfo_exists():
            return
        found = hives.rate(self.hive)
        color, n = found["color"], len(hives.filled(self.hive))
        self.hive_found = found
        self.hive_total.configure(text=str(found["total"]))
        self.hive_bar.set(found["total"] / 100, HONEY)
        self.hive_kind.configure(text=f"{COLOR_NAMES[color]} hive, {n} bee{'' if n == 1 else 's'}" if n else "An empty hive")
        near = hives.benchmark(color, n, self.hive["level"]) if n else None
        self.hive_near.configure(text=f"The guide hive nearest to it, \u201c{near[0]}\u201d, has {near[1]}." if near else
                                 "Put in the bees you have, or open a guide hive at the bottom of the page.")
        for key, _name, most in hives.PARTS:
            number, bar = self.hive_parts[key]
            number.configure(text=f"{found['parts'][key]:.0f} of {most}")
            bar.set(found["parts"][key] / most, LEAF if found["parts"][key] > most - 0.5 else HONEY)
        self.hive_undo.enable(bool(self.hive_past))

        self.hive_rims = {name: RIM[i % len(RIM)] for i, name in enumerate(found["combos"])}
        rims = {k: self.hive_rims[name] for name, slots in found["combos"].items() for k in slots}
        before, self.hive_comb.rims = self.hive_comb.rims, rims
        for k in range(SIZE):
            if before.get(k) != rims.get(k):
                self.hive_comb.draw(k)
        count = {}
        for s in self.hive["slots"]:
            if s:
                count[s["bee"]] = count.get(s["bee"], 0) + 1
        self.hive_basket.counted(count)
        self.render_hive_advice(color)
        self.render_hive_combos()

    def render_hive_advice(self, color):
        box = self.hive_advice
        for w in box.winfo_children():
            w.destroy()
        if self.hive_note:
            Words(box, self.hive_note, B(10), HONEY_HI).pack(fill="x", pady=(0, 10))
        if self.hive_moves:
            Words(box, "Swap these in the game with Slot-Swappers, in this order:", S(10), CREAM).pack(fill="x", pady=(0, 4))
            for i, text in enumerate(self.hive_moves, 1):
                self.hive_bullet(box, text, f"{i}.")
            tk.Frame(box, bg=EDGE, height=1).pack(fill="x", pady=(8, 12))
        tips = hives.advice(self.hive, color)
        for tip in tips[:9]:
            self.hive_bullet(box, tip["text"], gain=tip["gain"], move=tip["do"] == "arrange")

    def hive_bullet(self, box, text, mark="\u2022", gain=0, move=False):
        line = tk.Frame(box, bg=BG)
        line.pack(fill="x", pady=(0, 9))
        tk.Label(line, text=mark, font=S(11), fg=HONEY, bg=BG, width=2, anchor="nw", bd=0, padx=0, pady=0).pack(side="left", anchor="n")
        if gain:
            Pill(line, f"+{gain:g}", "good").pack(side="right", anchor="n", padx=(14, 0))
        if move:
            Btn(line, "Move them", self.hive_arrange, padx=12, pady=5).pack(side="right", anchor="n", padx=(14, 0))
        Words(line, text, B(10), CREAM, most=720, pady=0).pack(side="left", fill="x", expand=True, anchor="n")

    def hive_show_all(self):
        self.hive_all = not self.hive_all
        self.render_hive_combos()

    def hive_filter(self, text):
        if text != self.hive_query:
            self.hive_query = text
            self.render_hive_combos()

    def render_hive_combos(self):
        """The ones in the hive first, then the best for its colour; or all of them, or those that fit the filter."""
        color, on = self.hive_found["color"], list(self.hive_found["combos"])
        rest = sorted((c for c in COMBOS if c not in on), key=lambda c: (-hives.worth(c, color), len(COMBOS[c]["bees"]), c))
        names = on + rest
        if self.hive_query:
            names = [c for c in names if self.hive_query in " ".join(
                (c, *COMBOS[c]["effects"], COMBOS[c].get("mutation") or "", *(BEES[b[2]]["name"] for b in COMBOS[c]["bees"]))).lower()]
        elif not self.hive_all:
            names = on + [c for c in rest if hives.worth(c, color) >= 5][:10]
        self.hive_more.configure(text="Show fewer" if self.hive_all else f"Show all {len(COMBOS)}")
        self.hive_combo_note.configure(text=f"{len(on)} in your hive" if on else "none in your hive yet")
        looks = (names, self.hive_rims, color)
        if self.hive_combos.looks != looks:  # a long list isn't drawn again for nothing
            self.hive_combos.looks = looks
            self.hive_combos.show([(c, lambda c=c: self.hive_put_combo(c)) for c in names])
        if names:
            self.hive_none.pack_forget()
        else:
            self.hive_none.pack(fill="x", after=self.hive_combos)

    def paint_hive_combo(self, c, w, _behind):
        name = c.thing
        combo, rim = COMBOS[name], self.hive_rims.get(name)
        across = max(b[0] for b in combo["bees"])
        down = max(b[1] for b in combo["bees"]) + 2
        size = min(17, int(64 / (down / 2 + 0.5)), int(66 / (across * 1.21 + 1.55)))
        wide = across * round(round(size * 1.55) * .78) + size * 1.55
        draw_shape(c, name, 8 + (70 - wide) / 2, (c.tall - down * (size + 1) / 2) / 2, size=size)
        x, room = 92, w - 92 - 10
        value = hives.worth(name, self.hive_found["color"])
        c.text(x, 16, name, S(11), rim or CREAM)
        if rim:
            at = x + theme.measure(c, name, S(11)) + 10
            c.text(at, 16, "in your hive", B(9), rim)
        elif value >= 5:
            c.text(w - 10, 16, f"good for {self.hive_found['color']}", B(9), LEAF, "e")
        c.text(x, 36, elided(c, "; ".join(combo["effects"]), B(9), room), B(9), MUTED)
        count = {}
        for b in combo["bees"]:
            count[b[2]] = count.get(b[2], 0) + 1
        need = ", ".join((f"{n} " if n > 1 else "") + short_name(b) for b, n in count.items())
        gifted = sum(len(b) > 3 for b in combo["bees"])
        need += "; all gifted" if gifted == len(combo["bees"]) else f"; {gifted} gifted" if gifted else ""
        need += f"; mutation {combo['mutation']}" if combo.get("mutation") else ""
        c.text(x, 55, elided(c, need, B(9), room), B(9), FAINT)

    def open_hive_builder(self, _item, built):
        if built:
            self.hive_refresh()
