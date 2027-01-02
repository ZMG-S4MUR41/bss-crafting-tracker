"""The Quests page: questlines to tick off, and counts of quests that never run out.

The list on the left says where you are with everyone; what is finished is one quiet line. A tick or a number
changes what is on screen in place, so nothing moves under the pointer.
"""

import re
import time
import tkinter as tk
from collections import Counter
from difflib import SequenceMatcher
from types import SimpleNamespace

from bss.macro.quests import giver_name
from bss.tracker import handed_in
from bss.tracker.data import COUNTERS, QUESTLINES, QUESTS, QUESTS_NEEDED
from bss.tracker.planning import parse_number
from bss.ui.pages.craft_plan import Columns, DrawnRow, in_words, keep_in_place, shorten
from bss.ui.pages.inventory import draw_item
from bss.ui.widgets import (
    B,
    BERRY,
    BG,
    Bar,
    Btn,
    Card,
    Check,
    CREAM,
    EDGE,
    Entry,
    FAINT,
    G,
    GLYPH,
    H,
    HONEY,
    HONEY_HI,
    LEAF,
    LINE,
    MUTED,
    PAGE_PAD,
    S,
    WAX,
    Words,
    _inside,
    hexagon,
    hint,
)

LIST_WIDTH = 282     # rows of the list on the left
DETAIL_WIDTH = 960   # the right side gets no wider than this
LOOK_MS = 3000       # how often it looks whether the macro has handed in a quest
TYPING_S = 5         # so long after the last key a number counts as being typed


def goal_of(giver):
    """The goal that needs this giver's quests, if there is one."""
    return next((g for g, (who, _label) in QUESTS.items() if who == giver), None)


def handed_in_as(giver, quest):
    """What a quest that the macro handed in changes here: ("tick", its key) for one of a questline, ("count", giver) for
    a giver whose quests never run out, or None. The names are as the macro read them, so a slip is let through."""
    giver = giver_name(giver)

    def plain(text):
        return re.sub(r"[^a-z0-9]", "", text.lower())

    def digits(text):
        return re.sub(r"\D", "", text)
    want = plain(quest)
    names = [(line, q) for line, qs in QUESTLINES.get(giver, {}).items() for q in qs]
    found = [n for n in names if plain(n[1]) == want] or [
        n for n in names if digits(n[1]) == digits(quest) and SequenceMatcher(None, plain(n[1]), want).ratio() > 0.88]
    if len(found) == 1:
        return "tick", QuestsPage.quest_key(giver, *found[0])
    return next((("count", who) for who in (giver, f"{giver} repeats") if who in COUNTERS), None)


def quest_called(giver, quest):
    """"Bucko Bee's Picnic"; a name that couldn't be read is left out."""
    if not quest or quest.startswith("("):
        return f"a quest of {giver}"
    return quest if quest.startswith(giver) else f"{giver}'s {quest}"


COUNT_NOTE = ("Type the number the game shows, or add as you hand quests in. The ones the macro hands in are added by "
              "themselves.")


class QuestsPage:
    """Mixed into App."""

    quest_marked = ()  # what was marked done with the button, the latest last: (giver, key)
    quest_open = None  # questlines you opened or folded yourself: {(giver, line): open}
    quest_ui = None  # the parts of the right side
    quest_list_seen = None  # the macro's list when it was read last: (size, when it changed)
    quest_news = ()  # what came from it and wasn't told yet: (giver, quest, "count" or "tick", what changed)
    quest_toast = None  # the message about it, with its Undo

    @staticmethod
    def quest_key(giver, line, quest):
        return f"{giver}|{line}|{quest}"

    def questline_progress(self, giver):
        quests = [(line, q) for line, qs in QUESTLINES[giver].items() for q in qs]
        done = sum(1 for line, q in quests if self.quest_key(giver, line, q) in self.quest_ticks)
        nxt = next(((line, q) for line, q in quests if self.quest_key(giver, line, q) not in self.quest_ticks), None)
        return done, len(quests), nxt

    def line_done(self, giver, line):
        return sum(1 for q in QUESTLINES[giver][line] if self.quest_key(giver, line, q) in self.quest_ticks)

    def build_quests(self, page):
        if self.quest_open is None:
            self.quest_open = {}
        side, self.quest_detail = self.page_split(page)
        self.quest_side, self.quest_scroll = page.side, page.scroll
        detail = self.quest_detail

        def fit(e):  # in a very wide window: no wider than is easy to read
            right = max(PAGE_PAD - 14, e.width - 16 - DETAIL_WIDTH)
            if right != getattr(detail, "right_now", PAGE_PAD - 14):
                detail.right_now = right
                detail.pack_configure(padx=(16, right))
        page.scroll.view.bind("<Configure>", fit, add="+")
        self.render_quest_list(side)
        self.render_quest_detail()

    def open_quests(self, item, built):
        changed = item != self.quest_giver and (item in QUESTLINES or item in COUNTERS)
        before = self.quest_giver
        if changed:
            self.quest_giver = item
        self.state = ("Quests", self.quest_giver)  # so that the top bar says whose quests these are
        if self.back_stack and self.back_stack[-1][:2] == self.state:
            self.back_stack.pop()  # the same place twice in a row
        if changed and built:
            for giver in (before, item):
                self.show_giver(giver)
            self.render_quest_detail()
            self.quest_scroll.jump(0)
        elif item is None and built and self.current == "Quests":  # the sidebar, on the page itself: to its top
            self.quest_scroll.to_end(-1)

    def arrive_quests(self, _item):
        self.root.update_idletasks()
        self.quest_side.see(self.quest_rows[self.quest_giver], 40)

    # ------------------------------------------------------------ the list

    def render_quest_list(self, side):
        self.quest_rows = {}
        for title, givers in (("Questlines", QUESTLINES), ("Repeating quests", COUNTERS)):
            self.label(side, title, B(9), FAINT, anchor="w").pack(
                fill="x", padx=12, pady=(4 if givers is QUESTLINES else 18, 4))
            for giver in givers:
                row = DrawnRow(side, lambda c, w, g=giver: self.draw_giver(c, w, g),
                               lambda g=giver: self.navigate("Quests", g), LIST_WIDTH)
                row.pack(fill="x", pady=1)
                self.quest_rows[giver] = row
                self.show_giver(giver)

    def show_giver(self, giver):
        row = self.quest_rows[giver]
        row.on = giver == self.quest_giver
        row.redraw()

    def draw_giver(self, c, w, giver):
        """A giver's name and count; under it, while there is something to do, what comes next or what it is for."""
        note, share = None, 0
        if giver in QUESTLINES:
            done, total, nxt = self.questline_progress(giver)
            finished, count, share = nxt is None, f"{done} of {total}", done / total
            note = f"Next: {nxt[1]}" if nxt else None
        else:
            n, goal = self.quest_counts.get(giver, 0), goal_of(giver)
            finished, count = bool(goal) and n >= QUESTS_NEEDED, f"{n:,}"
            if goal and not finished:
                count, note, share = f"{n:,} of {QUESTS_NEEDED}", f"For the {goal}", n / QUESTS_NEEDED
        name = HONEY_HI if c.on else MUTED if finished else CREAM
        draw_item(c, self.icons, giver.removesuffix(" repeats"), 32, 26, 18 if not note else 30)
        c.create_text(52, 18, text=giver, font=S(11) if note or c.on else B(11), fill=name, anchor="w")
        if finished:
            c.create_text(w - 18, 18, text=GLYPH["check"], font=G(10), fill=LEAF)
        else:
            c.create_text(w - 12, 18, text=count, font=H(10), fill=CREAM if c.on or note else MUTED, anchor="e")
        if not note:
            return 36
        c.create_text(52, 37, text=shorten(c, note, B(9), w - 64), font=B(9), fill=MUTED, anchor="w")
        c.bar(12, w - 12, 53, share, tall=4)
        return 64

    # ------------------------------------------------------------ the right side

    def quest_width(self):
        """How wide the right side is, or will be when it shows."""
        wide = self.content.winfo_width()
        return max(340, min(DETAIL_WIDTH, (wide if wide > 300 else 1076) - PAGE_PAD - 364))

    def render_quest_detail(self):
        box = self.quest_detail
        for w in box.winfo_children():
            w.destroy()
        self.quest_ui = SimpleNamespace(giver=self.quest_giver, card=None)
        if self.quest_giver in QUESTLINES:
            self.questline_detail(box, self.quest_giver)
        else:
            self.counter_detail(box, self.quest_giver)

    def shows_giver(self, giver):
        return self.quest_ui.giver == giver and self.quest_detail.winfo_exists()

    # ------------------------------------------------------------ questlines

    def questline_detail(self, box, giver):
        ui = self.quest_ui
        head = tk.Frame(box, bg=BG)
        head.pack(fill="x", pady=(6, 0))
        ui.count = self.label(head, "", H(22), CREAM)
        ui.count.pack(side="left")
        ui.bar = Bar(box, height=8)
        ui.bar.pack(fill="x", pady=(10, 24))
        if self.questline_progress(giver)[2]:
            self.next_quest_card(box, giver)
        else:
            ui.undo = Btn(head, "Undo last", lambda: self.quest_step(giver, -1), "quiet")
            ui.undo.pack(side="right")
        ui.lines = {}
        for line in QUESTLINES[giver]:
            self.questline_block(box, giver, line)
        hint(ui.undo, lambda: "Untick " + self.quest_to_undo(giver).split("|")[-1] if ui.undo.enabled else None)
        self.update_quest_header(giver)

    def next_quest_card(self, box, giver):
        """The quest to do now, and the one main button of the page."""
        ui = self.quest_ui
        ui.card = card = Card(box, padx=22, pady=18)
        card.pack(fill="x", pady=(0, 24))
        words = tk.Frame(card.body, bg=WAX)
        ui.where = Words(words, "", B(10), MUTED)
        ui.where.pack(fill="x")
        ui.next = Words(words, "", H(19), CREAM)
        ui.next.pack(fill="x", pady=(2, 0))
        buttons = tk.Frame(card.body, bg=WAX)
        ui.mark = Btn(buttons, "Mark done", lambda: self.quest_step(giver, 1), "primary")
        ui.mark.pack(side="left")
        ui.undo = Btn(buttons, "Undo", lambda: self.quest_step(giver, -1), "secondary")
        ui.undo.pack(side="left", padx=(8, 0))
        card.body.columnconfigure(0, weight=1)
        beside = None

        def lay(width):
            nonlocal beside
            if (width >= 500) != beside:
                beside = width >= 500
                words.grid(row=0, column=0, sticky="ew")
                buttons.grid(row=0 if beside else 1, column=1 if beside else 0, sticky="e" if beside else "w",
                             padx=(20 if beside else 0, 0), pady=(0 if beside else 14, 0))
        lay(self.quest_width() - 44)
        card.body.bind("<Configure>", lambda e: lay(e.width))

    def questline_block(self, box, giver, line):
        """A questline: one line that opens, and under it its quests to tick."""
        block = tk.Frame(box, bg=BG)
        block.pack(fill="x")
        tk.Frame(block, bg=EDGE, height=1).pack(fill="x")
        head = tk.Frame(block, bg=BG)
        head.pack(fill="x")
        head.columnconfigure(0, weight=1)
        part = SimpleNamespace(block=block, body=None, checks={})
        self.quest_ui.lines[line] = part
        k, total = self.line_done(giver, line), len(QUESTLINES[giver][line])
        nxt = self.questline_progress(giver)[2]
        part.open = self.quest_open.get((giver, line), k < total and (k > 0 or nxt[0] == line))

        def paint(c, w):
            k = self.line_done(giver, line)
            done = k == total
            c.create_text(12, 26, text=GLYPH["down" if part.open else "right"], font=G(9), fill=MUTED)
            t = c.create_text(28, 26, text=line, font=H(15), anchor="w",
                              fill=MUTED if done and not part.open else CREAM)
            x = c.bbox(t)[2] + 14
            if done:
                c.create_text(x + 6, 27, text=GLYPH["check"], font=G(10), fill=LEAF)
                x += 20
            c.create_text(x, 27, text=f"{total} done" if done else f"{k} of {total}", font=B(10), fill=MUTED,
                          anchor="w")
            return 52
        part.fold = DrawnRow(head, paint, lambda: self.fold_questline(giver, line), self.quest_width())
        part.fold.grid(row=0, column=0, sticky="ew")
        part.tick = Btn(head, "Tick all", lambda: self.quest_line_set(giver, line, True), "quiet")
        part.clear = Btn(head, "Clear", lambda: self.quest_line_set(giver, line, False), "quiet")
        part.tick.grid(row=0, column=1, padx=(8, 0))
        part.clear.grid(row=0, column=2, padx=(8, 0))
        if part.open:
            self.fill_questline(giver, line)

    def fill_questline(self, giver, line):
        """The quests of an open questline, in columns from top to bottom."""
        part = self.quest_ui.lines[line]

        def fit(width):
            for box, _var in part.checks.values():
                box.configure(wraplength=max(120, width - 40))
        part.body = Columns(part.block, 240, 3, 16, down=True, fit=fit)
        for n, quest in enumerate(QUESTLINES[giver][line], 1):
            key = self.quest_key(giver, line, quest)
            var = tk.BooleanVar(master=self.root, value=key in self.quest_ticks)
            box = Check(part.body, f"{n}.  {quest}", var, lambda k=key: self.quest_toggle(giver, k))
            box.look = None
            part.checks[key] = box, var
        part.body.lay(self.quest_width() - 24)
        part.body.pack(fill="x", padx=(24, 0), pady=(0, 20))

    def fold_questline(self, giver, line, open_it=None):
        part = self.quest_ui.lines[line]
        part.open = not part.open if open_it is None else open_it
        if open_it is None:
            self.quest_open[giver, line] = part.open
        if part.open and part.body is None:
            self.fill_questline(giver, line)
        elif part.open:
            part.body.pack(fill="x", padx=(24, 0), pady=(0, 20))
        elif part.body is not None:
            part.body.pack_forget()
        self.update_quest_header(giver)

    def update_quest_header(self, giver):
        """Everything on the right that depends on the ticks, in place."""
        ui = self.quest_ui
        done, total, nxt = self.questline_progress(giver)
        ui.count.configure(text=f"{done} of {total} quests done" if nxt else f"All {total} quests done",
                           fg=CREAM if nxt else LEAF)
        ui.bar.set(done / max(1, total), HONEY if nxt else LEAF)
        ui.undo.enable(done > 0)
        if ui.card:
            ui.mark.enable(bool(nxt))
            if nxt:
                line, quest = nxt
                n = QUESTLINES[giver][line].index(quest) + 1
                ui.where.configure(text=f"Next is number {n} of {line}" if len(QUESTLINES[giver]) > 1 else
                                   f"Next is number {n}")
                ui.next.configure(text=quest, fg=CREAM)
            else:
                ui.where.configure(text="That was the last one")
                ui.next.configure(text="Every quest is done", fg=LEAF)
        next_key = self.quest_key(giver, *nxt) if nxt else None
        for line, part in ui.lines.items():
            k, total = self.line_done(giver, line), len(QUESTLINES[giver][line])
            part.fold.redraw()
            part.tick.grid() if k < total else part.tick.grid_remove()
            part.clear.grid() if k and part.open else part.clear.grid_remove()
            for key, (box, var) in part.checks.items():
                ticked, now = key in self.quest_ticks, key == next_key
                if var.get() != ticked:
                    var.set(ticked)
                if box.look != (ticked, now):
                    box.look = ticked, now
                    box.configure(fg=MUTED if ticked else CREAM, font=S(10) if now else B(10))

    def quest_toggle(self, giver, key):
        line = key.split("|")[1]
        if self.quest_ui.lines[line].checks[key][1].get():
            self.quest_ticks.add(key)
        else:
            self.quest_ticks.discard(key)
        self.quest_changed(giver, self.quest_ui.lines[line].checks[key][0])

    def quest_step(self, giver, direction):
        """Mark the next quest done, or untick the last one."""
        if direction > 0:
            nxt = self.questline_progress(giver)[2]
            if nxt:
                key = self.quest_key(giver, *nxt)
                self.quest_ticks.add(key)
                self.quest_marked += ((giver, key),)
        else:
            key = self.quest_to_undo(giver)
            if key:
                self.quest_ticks.discard(key)
                self.quest_marked = tuple(m for m in self.quest_marked if m != (giver, key))
        self.quest_changed(giver, self.quest_ui.undo)
        if self.shows_giver(giver) and not self.quest_ui.card:  # it was finished, now there is something to do again
            self.render_quest_detail()

    def quest_to_undo(self, giver):
        """What Undo unticks: the quest the button marked last, or else the last one with a tick."""
        marked = [k for who, k in self.quest_marked if who == giver and k in self.quest_ticks]
        order = [self.quest_key(giver, line, q) for line, qs in QUESTLINES[giver].items() for q in qs]
        return marked[-1] if marked else next((k for k in reversed(order) if k in self.quest_ticks), None)

    def quest_line_set(self, giver, line, value):
        """Tick or clear a whole questline, with a way back."""
        keys = {self.quest_key(giver, line, q) for q in QUESTLINES[giver][line]}
        before = keys & self.quest_ticks

        def back():
            self.quest_ticks.difference_update(keys)
            self.quest_ticks.update(before)
            changed()

        def changed():
            self.quest_changed(giver, self.quest_ui.lines[line].fold if self.shows_giver(giver) else None)
        self.quest_ticks.difference_update(keys)
        if value:
            self.quest_ticks.update(keys)
        changed()
        what = line if len(QUESTLINES[giver]) > 1 else f"all {len(keys)} quests"
        self.notify(f"{'Ticked' if value else 'Cleared'} {what} of {giver}.", "Undo", back)

    def quest_changed(self, giver, used):
        """Ticks changed: the numbers, the bars and the list show it, nothing is built again. What you used for it
        stays where it is on the screen."""
        self.schedule_save()
        self.show_giver(giver)
        if not self.shows_giver(giver):
            return

        def change():
            nxt = self.questline_progress(giver)[2]
            self.update_quest_header(giver)
            if nxt and not self.quest_ui.lines[nxt[0]].open and (giver, nxt[0]) not in self.quest_open:
                self.fold_questline(giver, nxt[0], True)
        keep_in_place(self.quest_scroll, used, change)

    # ------------------------------------------------------------ quests without end

    def counter_detail(self, box, giver):
        where, milestones = COUNTERS[giver]
        ui, goal = self.quest_ui, goal_of(giver)
        ui.count = self.label(box, "", H(22), CREAM, anchor="w")
        ui.count.pack(fill="x", pady=(6, 0))
        ui.bar = None
        if goal:
            ui.bar = Bar(box, height=8)
            ui.bar.pack(fill="x", pady=(10, 0))
            line = tk.Frame(box, bg=BG)
            line.pack(fill="x", pady=(10, 0))
            Btn(line, f"Open {goal}", lambda: self.navigate("Goals", goal), "quiet").pack(side="right", anchor="n")
            ui.goal = Words(line, "", B(11), CREAM)
            ui.goal.pack(side="left", fill="x", expand=True)
        else:
            Words(box, f"{where}.", B(11), MUTED).pack(fill="x", pady=(4, 0))

        card = Card(box, padx=22, pady=18)
        card.pack(fill="x", pady=(24, 0))
        Words(card.body, f"Quests handed in at the {where}" if goal else "Quests handed in", B(10), MUTED).pack(
            fill="x")
        row = tk.Frame(card.body, bg=WAX)
        row.pack(fill="x", pady=(8, 10))
        e = ui.entry = Entry(row, 6, "center", H(19))
        e.insert(0, f"{self.quest_counts.get(giver, 0):,}")
        e.pack(side="left", padx=(0, 10))
        e.typed_at = 0.0
        # Keep each number as it is typed: clicking another giver or closing the window doesn't fire FocusOut
        e.bind("<KeyRelease>", lambda ev: self.count_typed(giver, e))
        for what in ("<Return>", "<FocusOut>"):
            e.bind(what, lambda ev: self.count_entered(giver, e))
        for text, step, kind in (("Add 1", 1, "primary"), ("Add 10", 10, "secondary"), ("Take 1 off", -1, "quiet")):
            Btn(row, text, lambda s=step: self.set_count(giver, self.quest_counts.get(giver, 0) + s), kind).pack(
                side="left", padx=(0, 6))
        e.note = Words(card.body, COUNT_NOTE, B(9), FAINT)
        e.note.pack(fill="x")

        ui.milestones = None
        if milestones and not (goal and list(milestones) == [QUESTS_NEEDED]):  # that one is the goal itself
            self.section(box, "Milestones")
            ui.milestones = DrawnRow(box, lambda c, w: self.draw_milestones(c, giver, milestones), None,
                                     self.quest_width())
            ui.milestones.pack(fill="x")
        self.show_count(giver)

    def draw_milestones(self, c, giver, milestones):
        n = self.quest_counts.get(giver, 0)
        nxt = next((m for m in sorted(milestones) if m > n), None)
        for k, m in enumerate(sorted(milestones)):
            y, reached = 18 + k * 36, n >= m
            if k:
                c.create_rectangle(0, y - 18, c.wide, y - 17, fill=EDGE, outline="")
            if reached:
                c.create_text(12, y, text=GLYPH["check"], font=G(10), fill=LEAF)
            else:
                c.create_image(12, y, image=hexagon(c, 7, BG, HONEY if m == nxt else LINE, 2))
            c.create_text(74, y, text=f"{m:,}", font=H(11), fill=CREAM if m == nxt else MUTED, anchor="e")
            t = c.create_text(92, y, text=milestones[m], font=S(10) if m == nxt else B(10),
                              fill=CREAM if m == nxt else MUTED, anchor="w")
            if m == nxt:
                c.create_text(c.bbox(t)[2] + 14, y, text=f"{m - n:,} to go", font=B(10), fill=MUTED, anchor="w")
        return 36 * len(milestones)

    def show_count(self, giver, typing=False):
        """Everything that depends on a giver's count, in place."""
        self.show_giver(giver)
        if not self.shows_giver(giver):
            return
        ui, n = self.quest_ui, self.quest_counts.get(giver, 0)
        goal, left = goal_of(giver), QUESTS_NEEDED - n
        many = f"{n:,} quest{'s' if n != 1 else ''} done"
        ui.count.configure(text=f"{n:,} of {QUESTS_NEEDED} quests done" if goal and left > 0 else many,
                           fg=LEAF if goal and left <= 0 else CREAM)
        if goal:
            ui.bar.set(n / QUESTS_NEEDED, HONEY if left > 0 else LEAF)
            ui.goal.configure(text=f"{left:,} more until you can craft the {goal}." if left > 0 else
                              f"Enough for the {goal}. You can craft it once its materials are ready.")
        if ui.milestones:
            ui.milestones.redraw()
        if not typing and ui.entry.get() != f"{n:,}":
            ui.entry.delete(0, "end")
            ui.entry.insert(0, f"{n:,}")

    def count_typed(self, giver, entry):
        """Each key in the box: kept at once if it is a number, and the box says so if it isn't one."""
        entry.typed_at = time.monotonic()
        self.count_fits(entry)
        self.set_count(giver, entry.get(), typing=True)
        self.show_count(giver, typing=True)

    def count_entered(self, giver, entry):
        """Enter, or the box is left. Emptied: the number it had comes back."""
        entry.typed_at = 0.0
        if self.count_fits(entry) and entry.get().strip():
            self.set_count(giver, entry.get())
        if self.count_fits(entry):
            self.show_count(giver)

    @staticmethod
    def count_fits(entry):
        try:
            parse_number(entry.get())
        except ValueError:
            entry.bad()
            entry.note.configure(text="That isn't a number of quests. Use digits, like 130.", fg=BERRY)
            return False
        entry.bad(False)
        entry.note.configure(text=COUNT_NOTE, fg=FAINT)
        return True

    def set_count(self, giver, value, typing=False):
        """Store a giver's completed-quest count. typing=True: saved while the box is still being typed in,
        so the box isn't changed under the cursor and a half-typed number is left alone."""
        if typing and not str(value).strip():
            return  # cleared to type a new number: keep the old one until something is typed
        typed = isinstance(value, str)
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
        if typed:  # your own number: nothing is left in it that an Undo could take off again
            self.quest_news = tuple(n for n in self.quest_news if n[3] != giver)
            if self.toast_box is not None and self.toast_box is self.quest_toast:
                self.hide_toast()
        self.schedule_save()
        self.refresh_sidebar()
        if typing:
            return
        self.root.after(10, lambda: self.show_count(giver) if self.current == "Quests" else None)

    # ------------------------------------------------------------ quests the macro handed in

    def watch_handed_in(self):
        """Now and every few seconds, as long as the tracker is open."""
        try:
            self.count_handed_in()
            self.tell_handed_in()
        finally:
            self.root.after(LOOK_MS, self.watch_handed_in)

    def count_handed_in(self):
        """Add what the macro has handed in since the last look (bss/tracker/handed_in.py). The numbers and the mark of
        what is in them go into the same write, so each quest counts once, whenever the tracker is closed."""
        try:
            stat = handed_in.FILE.stat()
        except OSError:
            return  # it has handed in none yet
        seen = stat.st_size, stat.st_mtime_ns
        if seen == self.quest_list_seen or time.monotonic() - getattr(
                getattr(self.quest_ui, "entry", None), "typed_at", 0) < TYPING_S:
            return  # typed now, a number would go over the one that is added: it waits until the box is left
        found, mark = handed_in.new_since(self.quest_mark)
        self.quest_list_seen = seen
        if mark == self.quest_mark:
            return
        self.quest_mark = mark
        before, news = dict(self.quest_counts), []
        for e in found:
            what, which = handed_in_as(e["giver"], e["quest"]) or (None, None)
            if what == "count":
                self.quest_counts[which] = self.quest_counts.get(which, 0) + 1
            elif what is None or which in self.quest_ticks:
                continue
            else:
                self.quest_ticks.add(which)
            news.append((giver_name(e["giver"]), e["quest"], what, which))
        self.save()
        if news:
            self.quest_news += tuple(news)
            self.show_handed_in(before, news)

    def show_handed_in(self, before, news):
        """New numbers from the macro: what is on the screen shows them where it is. Whoever is at the tracker did
        nothing for it, so nothing moves under the pointer and the keyboard stays where it is."""
        givers = {which if what == "count" else which.split("|")[0] for _g, _q, what, which in news}
        self.refresh_sidebar()
        if self.current in self.stale:
            return  # it couldn't be shown, or is about to be built again
        if self.current == "Quests":
            for giver in givers:
                self.in_place(self.quest_scroll, lambda g=giver: self.show_added(g, before.get(g, 0)))
        goals = [goal for goal in map(goal_of, givers) if goal]
        if self.current == "Goals":
            for goal in goals:
                self.in_place(self.pages["Goals"].scroll, lambda g=goal: self.show_goal(g))
        elif self.current == "Craft plan" and set(goals) & set(self.chosen):
            self.refresh_page()

    def in_place(self, area, change):
        """Make a change without what is under the pointer moving."""
        try:
            under = self.root.winfo_containing(*self.root.winfo_pointerxy())
        except KeyError:  # a drop-down's list
            under = None
        if under is not None and _inside(area.inner, under):
            keep_in_place(area, under, change)
        else:
            change()

    def show_added(self, giver, before):
        ui = self.quest_ui
        if giver in QUESTLINES:
            self.show_giver(giver)
            if self.shows_giver(giver):
                if ui.card or not self.questline_progress(giver)[2]:
                    self.update_quest_header(giver)
                else:  # it was finished, and Undo gives it something to do again
                    self.render_quest_detail()
            return
        box = ui.entry if self.shows_giver(giver) else None
        try:
            edited = box is not None and parse_number(box.get()) != before
        except ValueError:
            edited = True  # left half typed: it stays, and so does what is said about it
        at = box.index("insert") if box is not None else 0
        self.show_count(giver, typing=edited)
        if box is not None:
            box.icursor(at)

    def tell_handed_in(self):
        """Say what the macro handed in: once you are at the tracker, and not over a message that shows already."""
        if not self.quest_news or self.toast_box is not None or self.focused() is None:
            return
        news, self.quest_news = self.quest_news, ()

        def back():
            before = dict(self.quest_counts)
            for _giver, _quest, what, which in news:
                if what == "count":
                    self.quest_counts[which] = max(0, self.quest_counts.get(which, 0) - 1)
                else:
                    self.quest_ticks.discard(which)
            self.save()
            self.show_handed_in(before, news)
        self.notify(self.handed_in_words(news), "Undo", back)
        self.quest_toast = self.toast_box

    def handed_in_words(self, news):
        if len(news) == 1:
            giver, quest, what, which = news[0]
            n = self.quest_counts.get(which, 0)
            return f"The macro handed in {quest_called(giver, quest)}" + (
                f": {n:,} quest{'' if n == 1 else 's'}." if what == "count" else ", so it is ticked.")
        each = Counter(giver for giver, *_rest in news)
        if len(each) == 1:
            return f"The macro handed in {len(news)} quests of {next(iter(each))}."
        return f"The macro handed in {len(news)} quests: {in_words(f'{n} of {giver}' for giver, n in each.items())}."

    def on_quest(self):
        """Quest counts or ticks changed: save and redraw what depends on them."""
        self.schedule_save()
        self.refresh_sidebar()
        self.root.after(10, self.refresh_page)
