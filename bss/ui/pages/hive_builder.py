"""The Hive builder: put your bees in the 50 slots, see what the hive is worth, and what to do next.

The comb is drawn as in the game: five columns, the 2nd and the 4th half a slot higher, each slot in the colour of its
bee's rarity with the bee's face on it, and a yellow line round a gifted one. Bees and beequips are dragged from their trays into the hive, from slot to slot, and out of it. You can also
choose one and click the slots; what a click does is chosen over the tray (a bee, a beequip, gifted, a mutation, take out),
and a right click takes out. Everything else follows from the hive and is drawn again a moment after the last change.
"""

import copy
import tkinter as tk

from bss.tracker import hive as hives
from bss.tracker.hive import BEEQUIPS, BEES, COMBOS, MUTATIONS, SIZE
from bss.ui import theme
from bss.ui.theme import COMB, INK
from bss.ui.pages.recipes import Flow, Rows
from bss.ui.widgets import (
    B, BERRY, BG, Bar, Btn, CREAM, Card, Choice, EDGE, FAINT, G, GLYPH, H, HONEY, HONEY_HI, LEAF, LINE, MUTED, POLLEN, Pill, S,
    Segments, Stepper, Tiles, WAX, Words, elided, later, mix, round_rect, surface, tip_for,
)

WIDE, HIGH, SLANT = 88, 62, 20      # a slot, and how far its slanted sides reach in
STEP = WIDE - SLANT                 # from column to column
EDGE_ROOM = 4                       # round the comb
COMB_W = STEP * (hives.ACROSS - 1) + WIDE + 2 * EDGE_ROOM
COMB_H = HIGH * 10 + HIGH // 2 + 2 * EDGE_ROOM
FILL = {"blue": "#1d4f86", "red": "#86303c", "white": "#566166"}
# A slot has the colour of its bee's rarity, as in the game
CELL = {"Common": "#b8783f", "Rare": "#e9edf0", "Epic": "#ecbf1c", "Legendary": "#5fdfe6", "Mythic": "#c4adf2", "Event": "#83cb6e"}
FRAME, GIFT = "#a86a0c", "#fff45c"  # the comb itself, and the line round a gifted bee
EMPTY = mix(BG, FRAME, 0.1)
# A combo's bees have a rim of its own colour: none that looks like the comb or a gifted bee
RIM = ("#ff7a9c", "#4fd67c", "#58a9ff", "#ffffff", "#c07bff", "#ff8f6b", "#2fd3c0", "#ff9de0", "#a5e887", "#9fb4ff")
SHORT = {"Ability Rate": "Ability", "Convert Amount": "Convert", "Critical Chance": "Critical",
         "Gather Amount": "Gather", "Instant Conversion": "Instant", "Movespeed": "Speed"}
TOOLS = (("put", "Bees"), ("wear", "Beequips"), ("gift", "Gifted"), ("mutate", "Mutation"), ("out", "Take out"))
SAY = {"put": "Drag a bee into the hive, onto another one to swap them, or out of the hive. Or choose one here and click its slots.",
       "wear": "Drag a beequip onto a bee. Bees that can't wear the chosen one are dimmed.",
       "gift": "Click the bees that are gifted. Click again to undo it.",
       "mutate": "Choose a mutation and click the bees that have it.",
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


def hex_points(x, y, inset=0.0, size=(WIDE, HIGH, SLANT)):
    """A slot's outline, its left top corner at x, y."""
    a, (w, h, slant) = inset * 1.1, size
    return [x + a, y + h / 2, x + slant + a * 0.45, y + inset, x + w - slant - a * 0.45, y + inset,
            x + w - a, y + h / 2, x + w - slant - a * 0.45, y + h - inset, x + slant + a * 0.45, y + h - inset]


def corner(slot):
    x, y = hives.xy(slot)
    return EDGE_ROOM + x * STEP, EDGE_ROOM + y * HIGH // 2


def cell_picture(widget, fill, rim, line, gifted=False, size=(WIDE, HIGH, SLANT)):
    """An empty slot. A rim of more than 3 pixels has a dark line on its inside, or it is lost on a slot of its colour."""
    layers, at = [(0.5, rim)], line + 0.5
    if line > 3:
        layers.append((line - 0.5, BG))
    if gifted:
        layers.append((at, GIFT))
        at += 2.5
    layers.append((at, fill))
    return theme.shapes(widget, ("slot", fill, rim, line, gifted), *size[:2],
                        [(hex_points(0, 0, inset, size), color) for inset, color in layers])


def slot_picture(widget, icons, bee):
    """A bee's slot with its face as one picture, for the pointer to take along."""
    def make(root):
        whole = tk.PhotoImage(master=root, width=WIDE, height=HIGH)
        root.tk.call(whole, "copy", cell_picture(widget, CELL[BEES[bee]["rarity"]], FRAME, 3))
        face = icons.get(f"Hive {bee}", 50)
        if face:
            root.tk.call(whole, "copy", face, "-to", (WIDE - face.width()) // 2, (HIGH - face.height()) // 2)
        return whole
    return theme.kept(widget, ("whole slot", bee), make)


def short_name(bee):
    return BEES[bee]["name"].removesuffix(" Bee")


class Ghost(tk.Toplevel):
    """The picture that follows the pointer while something is dragged. Clicks go through it."""

    CLEAR = "#0f1417"  # almost the page's colour, so that soft edges don't shine

    def __init__(self, parent, picture, x, y):
        super().__init__(parent, bg=self.CLEAR)
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True, "-transparentcolor", self.CLEAR)
        tk.Label(self, image=picture, bg=self.CLEAR, bd=0, highlightthickness=0).pack()
        self.half = picture.width() // 2, picture.height() // 2
        self.follow(x, y)
        self.deiconify()

    def follow(self, x, y):
        self.geometry(f"+{x - self.half[0]}+{y - self.half[1]}")


class Carry:
    """Dragging a bee or a beequip, out of a tray or from slot to slot. take() at the press, move() and let_go() say
    whether something is being dragged: a press that hardly moves stays a click.

    why_not(kind, what, source, slot): why it can't go there, or None.  drop(kind, what, source, slot): let go there;
    slot None is beside the comb. source is the slot it comes from, None from a tray."""

    FAR, EDGE = 6, 44   # pixels until it counts as dragging; from the page's edge in which the page scrolls along

    def __init__(self, comb, scroll, why_not, drop):
        self.comb, self.scroll, self.why_not, self.drop = comb, scroll, why_not, drop
        self.what = self.ghost = self.job = None
        comb.bind("<Destroy>", lambda e: self.cancel(), add="+")

    def take(self, event, kind, what, picture, source=None):
        self.cancel()
        self.what, self.picture, self.start = (kind, what, source), picture, (event.x_root, event.y_root)
        self.widget = event.widget

    def move(self, event):
        if not self.what:
            return False
        self.at = event.x_root, event.y_root
        if not self.ghost:
            if max(abs(a - b) for a, b in zip(self.at, self.start)) < self.FAR:
                return False
            self.comb.tip.hide()
            self.ghost = Ghost(self.comb, self.picture, *self.at)
            self.comb.carried(self.what)
            self.job = self.comb.after(30, self.along)
        self.ghost.follow(*self.at)
        self.aim()
        return True

    def slot(self):
        """The slot under the pointer, if that part of the comb is in view."""
        view, comb = self.scroll.view, self.comb
        if not 0 <= self.at[1] - view.winfo_rooty() < view.winfo_height():
            return None
        return comb.slot(self.at[0] - comb.winfo_rootx(), self.at[1] - comb.winfo_rooty())

    def aim(self):
        slot = self.slot()
        self.comb.aimed(slot, slot is not None and not self.why_not(*self.what, slot))

    def along(self):
        """Near the upper or lower edge the page moves along."""
        view = self.scroll.view
        y = self.at[1] - view.winfo_rooty()
        way = -14 if y < self.EDGE else 14 if y > view.winfo_height() - self.EDGE else 0
        if way and self.scroll.can(way):
            self.scroll.jump(self.scroll.offset + way)
            self.aim()
        self.job = self.comb.after(30, self.along)

    def let_go(self, event):
        if not self.ghost:
            self.what = None
            return False
        self.at = event.x_root, event.y_root
        what, slot = self.what, self.slot()
        self.cancel()
        self.drop(*what, slot)
        return True

    def cancel(self):
        """Nothing is dragged any more, and nothing has changed."""
        ghost, job = self.ghost, self.job
        self.what = self.ghost = self.job = None
        if job:
            self.comb.after_cancel(job)
        if ghost:
            ghost.destroy()
            if self.comb.winfo_exists():
                self.comb.carried(None)


class Comb(tk.Canvas):
    """The 50 slots, as in the game: the slot's colour is the bee's rarity. act(slot, first) for a click (first) and for
    every slot painted over; out(slot) for a right click. grab(slot) says what a drag from this slot takes along, as
    (kind, what, picture), or None: then the drag paints. With the keyboard: the arrows go from slot to slot, Enter does
    what a click does, Delete empties."""

    def __init__(self, parent, icons, hive, act, done, out, grab):
        super().__init__(parent, width=COMB_W, height=COMB_H, bg=surface(parent), highlightthickness=0, bd=0, takefocus=1,
                         cursor="hand2")
        self.icons, self.hive, self.act, self.done, self.out, self.grab = icons, hive, act, done, out, grab
        self.rims, self.color = {}, "blue"      # slot -> the colour of the combo it is in; what the hive is rated as
        self.over = self.at = None              # slots: under the pointer, with the keyboard
        self.target, self.fits = None, True     # where what is dragged would go, and whether it can
        self.away = None                        # what is being dragged: (kind, what, the slot it comes from)
        self.beequip = None                     # bees that can't wear this one are dimmed
        self.carry = self.last = self.pressed = None
        self.tip = tip_for(self)
        self.bind("<Motion>", lambda e: self.point(self.slot(e.x, e.y)))
        self.bind("<Leave>", lambda e: self.point(None))
        self.bind("<Button-1>", self.press)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Button-3>", lambda e: self.slot(e.x, e.y) is not None and self.out(self.slot(e.x, e.y)))
        self.bind("<FocusIn>", lambda e: self.go(self.at if self.at is not None else 0))
        self.bind("<FocusOut>", lambda e: self.show(focus=False))
        self.bind("<Destroy>", lambda e: self.tip.hide() if self.tip.on is self else None)
        for key, d in (("Up", (0, -2)), ("Down", (0, 2)), ("Left", (-1, 0)), ("Right", (1, 0))):
            self.bind(f"<{key}>", lambda e, d=d: self.step(*d) or "break")
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda e: self.enter() or "break")
        self.bind("<Delete>", lambda e: self.at is not None and self.out(self.at))
        self.bind("<Escape>", self.leave)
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
                self.tip.wait(self, self.about(slot), 350)

    def about(self, slot):
        s = self.hive["slots"][slot]
        b = BEES[s["bee"]]
        text = f"{'Gifted ' if s['gifted'] else ''}{b['name']}, {b['rarity'].lower()}"
        text += f"\nMutation: {s['mutation']}" if s["mutation"] else ""
        text += f"\nWears: {BEEQUIPS[s['beequip']]['name']}" if s["beequip"] else ""
        text += f"\nGifted bonus: {b['gifted']}"
        suits = hives.MUTATED[self.color]
        suits = suits.get(s["bee"], suits.get(None))
        return text + (f"\nGood mutation: {' or '.join(suits)}" if suits and not s["mutation"] else "")

    def press(self, event):
        self.focus_set()
        self.last, self.pressed = self.slot(event.x, event.y), None
        if self.last is None:
            return
        self.go(self.last)
        taken = self.grab(self.last)
        if taken:  # a click or the start of a drag: the next moves tell
            self.pressed = self.last
            self.carry.take(event, *taken, source=self.last)
        else:
            self.act(self.last, True)

    def leave(self, _event):
        """Escape: the drag ends where it began, and letting go of the button does nothing more."""
        self.carry.cancel()
        self.pressed = self.last = None

    def drag(self, event):
        if self.pressed is not None:
            self.carry.move(event)
            return
        slot = self.slot(event.x, event.y)
        if slot is not None and self.last is not None and slot != self.last:
            self.last = slot
            self.act(slot, False)

    def release(self, event):
        if self.pressed is not None:
            slot, self.pressed = self.pressed, None
            if not self.carry.let_go(event) and slot == self.slot(event.x, event.y):
                self.act(slot, True)
        self.last = None
        self.done()

    # ---- what a drag shows

    def carried(self, what):
        """This is being dragged now, as (kind, what, source); None: nothing any more."""
        before, self.away = self.away, what
        self.aimed(None, True)
        if "beequip" in (before and before[0], what and what[0]):
            self.draw_all()
        elif before or what:
            slot = (before or what)[2]
            if slot is not None:
                self.draw(slot)

    def aimed(self, slot, fits):
        if (slot, fits) != (self.target, self.fits):
            before, self.target, self.fits = self.target, slot, fits
            for k in {before, slot} - {None}:
                self.draw(k)

    def can_wear(self, beequip):
        """Dim the bees that can't wear this one; None: none."""
        if beequip != self.beequip:
            self.beequip = beequip
            self.draw_all()

    def draw_all(self):
        for k in range(SIZE):
            self.draw(k)

    def draw(self, k):
        tag, s = f"s{k}", self.hive["slots"][k]
        x, y = corner(k)
        self.delete(tag)
        kind, what, source = self.away or (None, None, None)
        if kind == "bee" and source == k:
            s = None  # it is at the pointer
        beequip = what if kind == "beequip" else self.beequip
        fill = CELL[BEES[s["bee"]]["rarity"]] if s else EMPTY
        rim, line = self.rims.get(k), 4
        if k == self.over and not kind:
            fill = mix(fill, CREAM, 0.16)
            rim, line = rim or mix(FRAME, CREAM, 0.6), line if rim else 3
        if k == self.at and self.focus_on and not kind:
            rim, line = POLLEN, 4
        if k == self.target:
            rim, line = (LEAF if self.fits else BERRY), 5
        self.create_image(x, y, anchor="nw", tags=tag,
                          image=cell_picture(self, fill, rim or (FRAME if s else mix(BG, FRAME, 0.4)), line if rim else 3,
                                             bool(s and s["gifted"])))
        mid, center = y + HIGH // 2, x + WIDE // 2
        if not s:
            self.create_text(center, mid, text=GLYPH["add"], font=G(10), fill=mix(EMPTY, FRAME, 0.55), tags=tag)
            return
        picture = self.icons.get(f"Hive {s['bee']}", 50)
        if picture:
            self.create_image(center, mid, image=picture, tags=tag)
        else:
            self.create_text(center, mid, text=short_name(s["bee"]), font=S(9), fill=INK, tags=tag)
        if s["mutation"]:
            text = SHORT.get(s["mutation"], s["mutation"])
            wide = theme.measure(self, text, S(8)) + 12
            self.create_image(center, y + HIGH - 9, tags=tag, image=round_rect(self, wide, 14, 7, COMB))
            self.create_text(center, y + HIGH - 9, text=text, font=S(8), fill=CREAM, tags=tag)
        if s["beequip"] and not (kind == "beequip" and source == k):
            shown = self.icons.get(f"Beequip {s['beequip']}", 24)
            at = x + WIDE - 15, mid
            self.create_image(*at, image=round_rect(self, 28, 28, 14, mix(WAX, LINE, 0.55), COMB, 2), tags=tag)
            if shown:
                self.create_image(*at, image=shown, tags=tag)
        if beequip and k != self.target and not hives.can_wear(s, beequip):
            self.create_image(x, y, anchor="nw", tags=tag, image=theme.veil(
                self, ("slot veil",), WIDE, HIGH, hex_points(0, 0, 1), BG, 0.72))


class Tray(tk.Canvas):
    """Pictures to choose from or to drag into the hive, in groups, without names: what the pointer is on, or else the
    chosen one, is named above them. The number on a picture is how many are in the hive.
    groups: [(title, [things])].  look(thing) -> (picture, colour).  about(thing): its name, and lines about it.
    grab(thing) -> what a drag takes along, for Carry.take()."""

    W, TALL, GAP, TITLE = 44, 44, 5, 20

    def __init__(self, parent, groups, look, about, chosen, command, carry, grab):
        super().__init__(parent, width=200, height=300, bg=surface(parent), highlightthickness=0, bd=0, takefocus=1,
                         cursor="hand2")
        self.look, self.about, self.chosen, self.command, self.carry, self.grab = look, about, chosen, command, carry, grab
        self.count, self.over, self.boxes, self.wide, self.focused = {}, None, {}, 0, False
        self.groups = groups
        self.bind("<Configure>", lambda e: e.width != self.wide and self.arrange(e.width))
        self.bind("<Motion>", lambda e: self.point(self.thing_at(e.x, e.y)))
        self.bind("<Leave>", lambda e: self.point(None))
        self.bind("<Button-1>", self.press)
        self.bind("<B1-Motion>", lambda e: self.carry.move(e))
        self.bind("<ButtonRelease-1>", lambda e: self.carry.let_go(e))
        self.bind("<Escape>", lambda e: self.carry.cancel())
        for what, on in (("<FocusIn>", True), ("<FocusOut>", False)):
            self.bind(what, lambda e, on=on: (setattr(self, "focused", on), self.draw(self.chosen)))
        for key, d in (("Left", -1), ("Right", 1), ("Up", 0), ("Down", 0)):
            self.bind(f"<{key}>", lambda e, d=d, key=key: self.step(d, key) or "break")

    def regroup(self, groups):
        if groups != self.groups:
            self.groups = groups
            self.arrange(self.wide)

    def spot(self, i, width):
        """Where the i-th of a group stands, from the group's left top corner."""
        n = max(1, (width + self.GAP) // (self.W + self.GAP))
        return i % n * (self.W + self.GAP), i // n * (self.TALL + self.GAP)

    def arrange(self, width):
        self.wide = width
        if width < 100:
            return
        self.delete("all")
        self.boxes = {}
        y = 58 if width >= 480 else 90  # the words above them
        for title, things in self.groups:
            self.create_text(0, y + 7, text=title, font=B(9), fill=FAINT, anchor="w")
            y += self.TITLE
            spots = [self.spot(i, width) for i in range(len(things))]
            for b, (dx, dy) in zip(things, spots):
                self.boxes[b] = (dx, y + dy, self.W)
                self.draw(b)
            y += max((dy for _, dy in spots), default=0) + self.TALL + 10
        self.configure(height=y)
        self.name()

    def name(self):
        """Say what the pointer is on, or what is chosen."""
        b = self.over or self.chosen
        self.delete("name")
        if b not in self.boxes:
            return
        name, *lines = self.about(b).split("\n")
        n = self.count.get(b, 0)
        many = f"{n} in your hive" if n else ""
        self.create_text(self.wide, 9, text=many, font=S(9), fill=HONEY_HI, anchor="e", tags="name")
        room = self.wide - (theme.measure(self, many, S(9)) + 12 if many else 0)
        self.create_text(0, 9, text=elided(self, name, S(11), room), font=S(11), fill=CREAM, anchor="w", tags="name")
        self.create_text(0, 20, text=". ".join(lines), font=B(9), fill=MUTED, anchor="nw", width=self.wide, tags="name")

    def tile(self, b, color, rim):
        """The picture of an empty place of this colour; rim: the colour of its edge, or None."""
        return round_rect(self, self.W, self.TALL, 8, mix(WAX, color, 0.45 if b in (self.over, self.chosen) else 0.2), rim, 2,
                          str(self["bg"]))

    def badge(self, x, y):
        """Where the number of a thing at x, y stands."""
        return x + self.W - 9, y + self.TALL - 9

    def draw(self, b):
        if b not in self.boxes:
            return
        x, y, _w = self.boxes[b]
        self.delete(b)
        picture, color = self.look(b)
        rim = None if b != self.chosen else POLLEN if self.focused else CREAM
        self.create_image(x, y, anchor="nw", tags=b, image=self.tile(b, color, rim))
        if picture:
            self.create_image(x + self.W // 2, y + self.TALL // 2, image=picture, tags=b)
        n = self.count.get(b, 0)
        if n:
            at, wide = self.badge(x, y), max(16, theme.measure(self, str(n), H(8)) + 9)
            self.create_image(*at, image=round_rect(self, wide, 16, 8, COMB), tags=b)
            self.create_text(*at, text=str(n), font=H(8), fill=HONEY_HI, tags=b)

    def counted(self, count):
        before, self.count = self.count, count
        for b in self.boxes:
            if before.get(b, 0) != count.get(b, 0):
                self.draw(b)
        self.name()

    def inside(self, dx, dy):
        """Whether a point this far from a thing's left top corner is on it."""
        return 0 <= dx < self.W and 0 <= dy < self.TALL

    def thing_at(self, px, py):
        return next((b for b, (x, y, _w) in self.boxes.items() if self.inside(px - x, py - y)), None)

    def point(self, b):
        if b != self.over:
            before, self.over = self.over, b
            for k in {before, b} - {None}:
                self.draw(k)
            self.name()

    def press(self, event):
        b = self.thing_at(event.x, event.y)
        if b:
            self.carry.take(event, *self.grab(b))
            self.choose(b)

    def choose(self, b):
        before, self.chosen = self.chosen, b
        for k in {before, b}:
            self.draw(k)
        self.name()
        later(self, lambda: self.command(b))

    def step(self, d, key):
        order = list(self.boxes)
        if self.chosen not in order:
            return self.choose(order[0]) if order else None
        if d:
            return self.choose(order[(order.index(self.chosen) + d) % len(order)])
        x, y, _w = self.boxes[self.chosen]
        way = 1 if key == "Down" else -1
        rows = [b for b, (_bx, by, _bw) in self.boxes.items() if (by - y) * way > self.TALL // 2]
        if rows:
            self.choose(min(rows, key=lambda b: (abs(self.boxes[b][1] - y) + abs(self.boxes[b][0] - x), self.boxes[b][0])))


class BeeTray(Tray):
    """The bees in small slots that fit into each other, as in the hive."""

    W, TALL, SLANT = SMALL = 72, 50, 16

    def spot(self, i, width):
        step = self.W - self.SLANT
        n = max(1, (width - self.SLANT) // step)
        return i % n * step, i // n * self.TALL + i % n % 2 * self.TALL // 2

    def tile(self, b, color, rim):
        return cell_picture(self, mix(color, CREAM, 0.25) if b == self.over else color, rim or FRAME, 3 if rim else 2, size=self.SMALL)

    def badge(self, x, y):
        return x + self.W - self.SLANT - 2, y + self.TALL - 10

    def inside(self, dx, dy):
        side = self.SLANT * abs(dy - self.TALL / 2) / (self.TALL / 2)
        return 0 <= dy < self.TALL and side <= dx <= self.W - side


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
    hive_beequip = "pinecone"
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
        self.hive_comb = Comb(top, self.icons, self.hive, self.hive_act, self.hive_done, self.hive_take_out, self.hive_grab)
        self.hive_carry = self.hive_comb.carry = Carry(self.hive_comb, page.scroll, self.hive_why_not, self.hive_drop)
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
        self.hive_basket = BeeTray(
            side, [(title, [b for b, x in BEES.items() if (x["rarity"] == "Event") == (color is None) and color in (None, x["color"])])
                   for title, color in BASKET],
            lambda b: (self.icons.get(f"Hive {b}", 40), CELL[BEES[b]["rarity"]]),
            lambda b: f"{BEES[b]['name']}, {BEES[b]['rarity'].lower()}\nGifted bonus: {BEES[b]['gifted']}",
            self.hive_bee, self.hive_choose, self.hive_carry, lambda b: ("bee", b, slot_picture(self.root, self.icons, b)))
        self.hive_beequips = Tray(
            side, self.hive_beequip_groups(hives.color_of(self.hive)),
            lambda q: (self.icons.get(f"Beequip {q}", 32), LINE), self.hive_about_beequip,
            self.hive_beequip, self.hive_choose_beequip, self.hive_carry,
            lambda q: ("beequip", q, self.icons.get(f"Beequip {q}", 32)))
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
        Words(box, "100 is the best hive the guides know for this colour. Of beequips it counts which ones you have and who wears "
              "them, not their stats; amulets and gear aren't in it. The meta with Hive Combos is new: these numbers are an estimate.", B(9), FAINT,
              most=300).pack(fill="x", pady=(2, 0))  # wider than the column, it and the advice would push each other about

    def build_hive_guides(self, wrap):
        self.anchor("Hive builder", "Guide hives",
                    self.section(wrap, "Guide hives", "since Hive Combos came, December 25, 2026"))
        Words(wrap, "Open one to compare or to start from. It takes the place of the hive above; Undo brings yours back. All are "
              "rated for honey, so the ones for Robo Bear's Challenge come out lower.",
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
        Words(wrap, "Where the bees stand and what the combos do is from bssmeta.org, cixgaming.com, the guides they link to and the Bee Swarm Simulator Wiki.",
              B(9), FAINT, most=900).pack(fill="x", pady=(10, 0))

    def hive_guide_card(self, tiles, g):
        card = Card(tiles, outline=EDGE, padx=14, pady=10)
        head = tk.Frame(card.body, bg=WAX)
        head.pack(fill="x")
        tk.Label(head, text=g["name"], font=S(11), fg=CREAM, bg=WAX).pack(side="left")
        total = hives.rate(hives.guide(g["name"]), g["color"])["total"]
        tk.Label(head, text=str(total), font=H(12), fg=HONEY, bg=WAX).pack(side="right")
        n = len(g["combos"])
        Words(card.body, f"Level {g['level']}" + (f", {n} combo{'s' * (n > 1)}" if n else ""), B(9), FAINT).pack(fill="x")
        Words(card.body, g["note"], B(9), MUTED).pack(fill="x", pady=(4, 0))
        card.clickable(lambda: self.hive_open_guide(g["name"]))

    # ---- what a click does

    def hive_set_tool(self, tool):
        self.hive_tool = tool
        self.hive_show_tool()

    def hive_show_tool(self):
        self.hive_tools.pick(self.hive_tool, tell=False)
        self.hive_say.configure(text=SAY[self.hive_tool], fg=FAINT)
        wear = self.hive_tool == "wear"
        self.hive_comb.can_wear(self.hive_beequip if wear else None)
        shown, hidden = (self.hive_beequips, self.hive_basket)[::1 if wear else -1]
        hidden.pack_forget()
        shown.pack(fill="x")
        self.hive_mutations.pack_forget()
        if self.hive_tool == "mutate":
            self.hive_mutations.pack(fill="x", pady=(0, 10), before=self.hive_basket)

    def hive_choose(self, b):
        self.hive_bee = b
        self.hive_set_tool("put")

    def hive_set_mutation(self, name):
        self.hive_mutation = None if name == NO_MUTATION else name

    def hive_choose_beequip(self, q):
        self.hive_beequip = q
        self.hive_set_tool("wear")

    @staticmethod
    def hive_beequip_groups(color):
        """The ones the guides give a place in a hive of this colour first."""
        good = [w[0] for w in hives.WEAR[color]]
        return [(f"Good for a {color} hive", good), ("Others", [q for q in BEEQUIPS if q not in good])]

    def hive_about_beequip(self, q):
        x, color = BEEQUIPS[q], hives.color_of(self.hive)
        text = (f"{x['name']}, from level {x['level']}\nFor {hives.who_wears(q)}, at most {x['limit']} in a hive")
        good = next((w for w in hives.WEAR[color] if w[0] == q), None)
        if good:
            text += f"\nBest on {hives.listed(short_name(b) for b in good[3])} Bee, for {good[4]}"
        return text

    def hive_tell(self, text, bad=False):
        """A word about what just happened, where the help for the tool stands."""
        self.hive_say.configure(text=text, fg=BERRY if bad else CREAM)

    # ---- dragging

    def hive_grab(self, slot):
        """What a drag from this slot takes along: its bee, or with the beequips open its beequip."""
        s = self.hive["slots"][slot]
        if not s or self.hive_tool not in ("put", "wear"):
            return None
        if self.hive_tool == "wear" and s["beequip"]:
            return "beequip", s["beequip"], self.icons.get(f"Beequip {s['beequip']}", 32)
        return "bee", s["bee"], slot_picture(self.root, self.icons, s["bee"])

    def hive_why_not(self, kind, what, source, slot):
        if kind == "bee" or slot == source:
            return None
        return hives.why_not(self.hive, slot, what, moving=source is not None)

    def hive_drop(self, kind, what, source, slot):
        """Let go over a slot, or beside the comb (None)."""
        slots = self.hive["slots"]
        if slot == source:
            return
        if slot is None:  # out of the hive
            if kind == "bee":
                self.hive_take_out(source)
            else:
                self.hive_take_off(source)
            return
        no = self.hive_why_not(kind, what, source, slot)
        if no:
            self.hive_tell(no, bad=True)
            return
        here = slots[slot]
        if kind == "beequip":
            other = here["beequip"]
            if source is None and other == what:
                return
            self.hive_remember()
            slots[slot] = dict(here, beequip=what)
            if source is not None:  # two that are both worn change places, if that works
                giver = slots[source]
                slots[source] = dict(giver, beequip=other if other and hives.can_wear(giver, other) else None)
            self.hive_tell(f"{BEES[here['bee']]['name']} wears {BEEQUIPS[what]['name']} now.")
        elif source is None:
            if here and here["bee"] == what:
                return
            self.hive_remember()
            slots[slot] = hives.bee(what)
        else:
            self.hive_remember()
            slots[source], slots[slot] = here, slots[source]
        self.hive_changed(slot, *(() if source is None else (source,)))

    def hive_take_off(self, slot):
        s = self.hive["slots"][slot]
        if s and s["beequip"]:
            self.hive_remember()
            self.hive["slots"][slot] = dict(s, beequip=None)
            self.hive_changed(slot)
            self.hive_tell(f"{BEEQUIPS[s['beequip']]['name']} taken off.")

    def hive_remember(self):
        """Before a change: Undo comes back to this."""
        self.hive_past.append(copy.deepcopy(self.hive))
        del self.hive_past[:-50]
        self.hive_moves, self.hive_note = (), ""

    def hive_act(self, slot, first):
        """A click on a slot, or painting over it."""
        slots, tool = self.hive["slots"], self.hive_tool
        s = slots[slot]
        if first and tool == "gift":
            self.hive_gift = not (s and s["gifted"])
        if tool == "put":
            new = s if s and (not first or s["bee"] == self.hive_bee) else hives.bee(self.hive_bee)
        elif tool == "wear":
            if s and s["beequip"] == self.hive_beequip:
                return self.hive_take_off(slot) if first else None
            no = hives.why_not(self.hive, slot, self.hive_beequip)
            if no:
                return self.hive_tell(no, bad=True) if first else None
            new = dict(s, beequip=self.hive_beequip)
        elif tool == "gift":
            new = hives.undressed(s and dict(s, gifted=self.hive_gift))
        elif tool == "mutate":
            new = hives.undressed(s and dict(s, mutation=self.hive_mutation))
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
            if new and s and s["beequip"] and not new["beequip"] and tool != "put":
                self.hive_tell(f"{BEEQUIPS[s['beequip']]['name']} came off: it is for {hives.who_wears(s['beequip'])}.")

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
        before, self.hive_comb.rims, self.hive_comb.color = self.hive_comb.rims, rims, color
        for k in range(SIZE):
            if before.get(k) != rims.get(k):
                self.hive_comb.draw(k)
        count = {}
        for s in self.hive["slots"]:
            if s:
                count[s["bee"]] = count.get(s["bee"], 0) + 1
        self.hive_basket.counted(count)
        self.hive_beequips.regroup(self.hive_beequip_groups(color))
        self.hive_beequips.counted({q: len(ks) for q, ks in hives.worn(self.hive).items()})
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
