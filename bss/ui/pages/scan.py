"""The Scan page: reading your inventory from the game, checking what was read, history, pictures.

The page starts with the scan key and the button; the same card shows what a running scan is doing. After a scan
Review opens: every number that was read next to the one you have, and the screenshot it came from.
"""

import math
import re
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from bss.core.hotkey import VK_KEYS
from bss.tracker.data import ITEMS, TARGETS
from bss.tracker.ocr_parse import ALIASES, _center, _key
from bss.tracker.planning import HISTORY_KEEP, ICON_NAMES, _tree, fmt, parse_number, scan_changes
from bss.ui import theme
from bss.ui.widgets import (
    B,
    BERRY,
    BG,
    Bar,
    Btn,
    CREAM,
    Card,
    Check,
    Choice,
    EDGE,
    Entry,
    FAINT,
    FIELD,
    G,
    GLYPH,
    H,
    HONEY,
    LEAF,
    MUTED,
    POLLEN,
    S,
    ScrollFrame,
    Segments,
    Stepper,
    Switch,
    WAX,
    WAX_HI,
    Words,
    counted,
    draw_badge,
    hint,
    mix,
    round_rect,
    set_bg,
    surface,
)

COUNTDOWN = re.compile(r"Scanning in (\d+)")
SHARE = re.compile(r"(\d+) of (\d+)")
SETTINGS_WIDE = 332  # the settings stand beside the main card when there is room for both


class KeyCap(tk.Canvas):
    """The scan key, drawn as a key. While a scan counts down it shows the seconds instead."""

    TALL = 62

    def __init__(self, parent):
        super().__init__(parent, height=self.TALL, bg=surface(parent), highlightthickness=0, bd=0)

    def show(self, key, works=True, seconds=None):
        self.delete("all")
        size = 19 if len(key) < 4 else 15
        w = max(self.TALL, theme.measure(self, key, H(size)) + 28)
        self.configure(width=w)
        if seconds:
            self.create_text(w / 2, self.TALL / 2, text=seconds, font=H(34), fill=CREAM)
            return
        bg = surface(self)
        edge, top = (mix(WAX_HI, CREAM, 0.22), WAX_HI) if works else (BERRY, bg)
        self.create_image(0, 0, image=round_rect(self, w, self.TALL, 10, mix(bg, edge, 0.55)), anchor="nw")
        self.create_image(0, 0, image=round_rect(self, w, self.TALL - 7, 10, top, edge), anchor="nw")
        self.create_text(w / 2, (self.TALL - 7) / 2, text=key, font=H(size), fill=CREAM if works else MUTED)


class ScanSteps(tk.Canvas):
    """What a scan does, one thing after the other: what is done, what it is at and what comes."""

    STEPS, TALL = ("Take the screenshots", "Read the numbers", "You check them"), 26

    def __init__(self, parent):
        super().__init__(parent, height=self.TALL * len(self.STEPS), bg=surface(parent), highlightthickness=0, bd=0)

    def show(self, at):
        self.delete("all")
        for i, text in enumerate(self.STEPS):
            y = (i + 0.5) * self.TALL
            self.create_text(10, y, text=GLYPH["check"] if i < at else i + 1, font=G(11) if i < at else H(11),
                             fill=LEAF if i < at else CREAM if i == at else FAINT)
            self.create_text(30, y, text=text, font=S(11) if i == at else B(11),
                             fill=MUTED if i < at else CREAM if i == at else FAINT, anchor="w")


class HistoryRow(tk.Canvas):
    """One saved scan: when it was, and what changed since the one before. A long list opens with a click."""

    LEFT, LINE, FEW = 150, 24, 6

    def __init__(self, parent, when, changes=(), plain=""):
        """changes: [(text such as "+12", item)], or plain: what to say instead."""
        super().__init__(parent, height=44, bg=surface(parent), highlightthickness=0, bd=0)
        self.when, self.changes, self.plain = when, list(changes), plain
        self.whole = self.focused = self.over = False
        self.bind("<Configure>", lambda e: self.draw())
        if len(self.changes) > self.FEW:
            self.configure(cursor="hand2", takefocus=1)
            for what in ("<Button-1>", "<Return>", "<space>"):
                self.bind(what, lambda e: self.show(whole=not self.whole))
            for what, change in (("<FocusIn>", {"focused": True}), ("<FocusOut>", {"focused": False}),
                                 ("<Enter>", {"over": True}), ("<Leave>", {"over": False})):
                self.bind(what, lambda e, c=change: self.show(**c))

    def show(self, **change):
        self.__dict__.update(change)
        self.draw()

    def draw(self):
        self.delete("all")
        width, y = self.winfo_width(), 22
        self.create_text(3, y, text=self.when, font=S(10), fill=CREAM, anchor="w")
        x = self.LEFT
        if self.plain:
            self.create_text(x, y, text=self.plain, font=B(10), fill=FAINT, anchor="w")
        parts = [(a, n, MUTED) for a, n in (self.changes if self.whole else self.changes[:self.FEW])]
        if len(self.changes) > self.FEW:
            text = "Show fewer" if self.whole else f"{len(self.changes) - self.FEW} more"
            parts.append(("", text, CREAM if self.over else POLLEN))
        for amount, name, color in parts:
            first = theme.measure(self, amount, H(10)) + 5 if amount else 0
            wide = first + theme.measure(self, name, B(10))
            if x + wide > width - 4 and x > self.LEFT:
                x, y = self.LEFT, y + self.LINE
            if not amount and self.focused:
                self.create_image(x - 6, y, image=round_rect(self, wide + 12, 24, 6, surface(self), POLLEN, 2),
                                  anchor="w")
            self.create_text(x, y, text=amount, font=H(10), fill=CREAM, anchor="w")
            self.create_text(x + first, y, text=name, font=B(10), fill=color, anchor="w")
            x += wide + 22
        tall = y + 22
        self.create_line(0, tall - 1, width, tall - 1, fill=EDGE)
        if tall != int(self["height"]):
            self.configure(height=tall)


class ScanPage:
    """Mixed into App."""

    _scan_told = ("", 0.0)     # the last thing show_progress said, and when
    _scan_shown = None         # what the main card shows now
    _scan_watch = None         # the job that keeps it right while the page is open
    _scan_picture = (None,)    # the shrunk screenshot of the last scan: reading a big one takes a moment
    scan_state = None

    def build_scan(self, page):
        wrap = self.page_area(page)
        top = tk.Frame(wrap, bg=BG)
        top.pack(fill="x", pady=(6, 0))
        main, settings = self._scan_main(top), self._scan_settings(top)
        shown = {}

        def arrange(width):
            wide = width >= 900
            if shown.get("wide") is wide:
                return
            shown["wide"] = wide
            top.columnconfigure(0, weight=1)
            top.columnconfigure(1, minsize=SETTINGS_WIDE + 40 if wide else 0)
            main.grid(row=0, column=0, sticky="nsew")
            settings.grid(row=0 if wide else 1, column=1 if wide else 0, sticky="new",
                          padx=(40, 0) if wide else 0, pady=0 if wide else (28, 0))
            for words in settings.words:
                words.most = SETTINGS_WIDE if wide else 700
                words.configure(wraplength=words.most)
        arrange(self.content.winfo_width() - 60)
        top.bind("<Configure>", lambda e: arrange(e.width))
        self.anchor("Scan", "Scan key", settings)

        self.anchor("Scan", "Last scan", self.section(wrap, "Last scan"))
        self._last_scan(wrap)
        self.history_block(wrap)

        have, want = self.icons.available(), len(ICON_NAMES)
        self.anchor("Scan", "Item pictures", self.section(
            wrap, "Item pictures", "Every item has one" if have >= want else f"{have} of {want} items have one"))
        Words(wrap, "Put PNG files named after items, such as Moon Charm.png, in a folder and import it. "
                    "Or right-click any item's picture to choose one for it.").pack(fill="x")
        Btn(wrap, "Import a folder of pictures\u2026", self.import_pictures).pack(anchor="w", pady=(12, 0))

    # ------------------------------------------------------------ the main card

    def _scan_main(self, parent):
        card = Card(parent, padx=24, pady=22)
        box = card.body
        box.columnconfigure(1, weight=1)
        box.rowconfigure(1, weight=1, minsize=22)
        self.scan_cap = KeyCap(box)
        self.scan_cap.grid(row=0, column=0, sticky="nw", padx=(0, 20), pady=(4, 0))

        self.scan_idle = idle = tk.Frame(box, bg=WAX)
        self.scan_head = Words(idle, "", H(22), CREAM)
        self.scan_head.pack(fill="x")
        self.scan_how = Words(idle, "", B(11), MUTED, most=560)
        self.scan_how.pack(fill="x", pady=(4, 18))
        row = tk.Frame(idle, bg=WAX)
        row.pack(anchor="w")
        Btn(row, "Scan my inventory", lambda: self.scan_countdown(5, whole=True), "primary").pack(side="left")
        Btn(row, "Scan one screen", lambda: self.scan_countdown(3)).pack(side="left", padx=8)
        Btn(row, "Read a file\u2026", self.scan_file,
            tip="A screenshot of your inventory that you saved").pack(side="left")
        Words(idle, "You get 5 seconds to switch to the game, 3 for one screen.", B(9), FAINT).pack(
            fill="x", pady=(10, 0))

        self.scan_busy = busy = tk.Frame(box, bg=WAX)
        self.scan_state = Words(busy, "", H(19), CREAM, most=560)
        self.scan_state.pack(fill="x", pady=(4, 0))
        self.scan_steps = ScanSteps(busy)
        self.scan_steps.pack(side="bottom", fill="x", pady=(16, 0))
        self.scan_bar = Bar(busy, 8)

        self.scan_foot = foot = tk.Frame(box, bg=WAX)
        foot.grid(row=2, column=0, columnspan=2, sticky="new")
        tk.Frame(foot, bg=EDGE, height=1).pack(fill="x", pady=(0, 14))
        self.scan_mark = tk.Label(foot, text=GLYPH["warning"], font=G(12), fg=MUTED, bg=WAX)
        self.scan_mark.pack(side="left", anchor="n", padx=(2, 12), pady=(1, 0))
        self.scan_hint = Words(foot, "", B(10), MUTED, most=620)
        self.scan_hint.pack(side="left", fill="x", expand=True)
        self._scan_shown = None
        self._show_scan()
        return card

    def _scan_doing(self):
        """What the running scan says it is doing; None when there is none."""
        text, when = self._scan_told
        counting = COUNTDOWN.match(text)
        if self.scanning:
            return text if text and not counting else "Reading the screenshot\u2026"
        if counting and time.monotonic() - when < 2:
            return text
        self._scan_told = ("", 0.0)
        return None

    def _show_scan(self):
        """Bring the main card up to date: the scan key, or the scan that is running."""
        if self.scan_state is None or not self.scan_state.winfo_exists():
            return
        doing, key, works = self._scan_doing(), self.hotkey_var.get(), self.hotkey_ok
        whole, macro = self.mode_var.get() == "whole", self.macro_running()
        if (doing, key, works, whole, macro) == self._scan_shown:
            return
        self._scan_shown = doing, key, works, whole, macro
        stop = f"Moving the mouse or pressing {key} again" if works else "Moving the mouse"
        stop += " stops the scan, and the screens taken so far are still read."
        glyph, tone, ink = "warning", MUTED, MUTED
        if doing is None:
            self.scan_busy.grid_remove()
            self.scan_idle.grid(row=0, column=1, sticky="new")
            self.scan_cap.show(key, works)
            self.scan_head.configure(text=f"Press {key} in the game" if works else f"{key} is taken by another app")
            how = ("It opens your inventory, scrolls through it and takes a screenshot of every screen."
                   if whole or not works else "It takes one screenshot and reads the items on it.")
            self.scan_how.configure(text=("" if works else "Choose another scan key, or start with the button. ")
                                    + how + " You check the numbers before anything changes.")
            hint = ("Hands off the mouse while it works: it moves the pointer and may click the inventory button. "
                    + stop + " Pause any macro first, or both will fight for the mouse.")
            if macro:
                hint, tone, ink = "The macro is running. Stop it first, or both will fight for the mouse.", BERRY, CREAM
        else:
            if self.scan_idle.winfo_ismapped():  # the card keeps its height
                self.scan_foot.master.rowconfigure(0, minsize=self.scan_idle.winfo_height())
                self.scan_foot.master.rowconfigure(2, minsize=self.scan_foot.winfo_height())
            self.scan_idle.grid_remove()
            self.scan_busy.grid(row=0, column=1, sticky="new")
            counting, share = COUNTDOWN.match(doing), SHARE.search(doing)
            self.scan_cap.show(key, works, counting and counting[1])
            self.scan_state.configure(text=doing)
            if share:
                self.scan_bar.pack(fill="x", pady=(16, 0))
                self.scan_bar.set(int(share[1]) / max(1, int(share[2])))
            else:
                self.scan_bar.pack_forget()
            reading = doing.startswith(("Reading", "Taking a closer look"))
            self.scan_steps.show(1 if reading else 0)
            if reading:
                hint, glyph = "The mouse is yours again. What it found opens when it's done.", "info"
            elif counting and "item list" not in doing:  # one screen: it doesn't touch the mouse
                hint, glyph = "Have your inventory open: it takes one screenshot of what is on your screen.", "info"
            else:
                hint, tone, ink = "Hands off the mouse while it works. " + stop, CREAM, CREAM
        self.scan_mark.configure(text=GLYPH[glyph], fg=tone)
        self.scan_hint.configure(text=hint, fg=ink)

    def arrive_scan(self, item):
        if self._scan_watch is None:
            self._watch_scan()

    def _watch_scan(self):
        """While the page is open: a scan started with the key, or one that failed, shows without being told."""
        self._scan_watch = None
        if self.current == "Scan":
            self._show_scan()
            self._scan_watch = self.root.after(300, self._watch_scan)

    def show_progress(self, text):
        self.set_status(text)
        self._scan_told = (text, time.monotonic())
        self._show_scan()

    # ------------------------------------------------------------ settings

    def _scan_settings(self, parent):
        box = tk.Frame(parent, bg=BG)

        def line():
            tk.Frame(box, bg=EDGE, height=1).pack(fill="x", pady=12)

        row = tk.Frame(box, bg=BG)
        row.pack(fill="x")
        self.label(row, "Scan key", H(15)).pack(side="left")
        self.scan_key = Choice(row, VK_KEYS, self.hotkey_var.get(), self._choose_key, width=8)
        self.scan_key.pack(side="right")
        if not self.hotkey_ok:
            self.scan_key.state(["invalid"])
        state = Words(box, "Works while the game is in front." if self.hotkey_ok else
                      "This key is taken by another app. Choose a different one.", B(10),
                      LEAF if self.hotkey_ok else BERRY)
        state.pack(fill="x", pady=(8, 0))
        self.scan_key_state = state
        which = Words(box, "Pick a key the game doesn't use. Roblox uses F9 and F11, so they aren't offered. "
                           "Natro Macro uses F1 to F4.",
                      B(9), FAINT)
        which.pack(fill="x", pady=(2, 0))
        box.words = state, which
        line()
        row = tk.Frame(box, bg=BG)
        row.pack(fill="x")
        self.label(row, "The key scans").pack(side="left")
        Segments(row, (("whole", "Everything"), ("one", "One screen")), self.mode_var.get(),
                 self._choose_mode).pack(side="right")
        line()
        row = tk.Frame(box, bg=BG)
        row.pack(fill="x")
        Stepper(row, self.scroll_steps(), self._choose_steps, 1, 10, 4).pack(side="right")
        words = tk.Frame(row, bg=BG)
        words.pack(side="left", fill="x", expand=True)
        self.label(words, "Wheel steps per screen").pack(anchor="w")
        self.label(words, "Lower it if items get skipped", B(9), FAINT).pack(anchor="w")
        line()
        Switch(box, "Hide the tracker while it scans", self.minimize_var, self.schedule_save).pack(anchor="w")
        return box

    def _choose_key(self, key):
        taken = self.key_taken(key, "scan")
        if taken:
            self.scan_key.var.set(self.hotkey_var.get())
            self.scan_key_state.configure(text=f"{key} already {taken}. Choose another key.", fg=BERRY)
            return
        self.hotkey_var.set(key)

        def apply():
            self.apply_hotkey()  # builds the page again
            if self.current == "Scan" and self.scan_key.winfo_exists():
                self.scan_key.focus_set()
        self.root.after_idle(apply)

    def _choose_mode(self, mode):
        self.mode_var.set(mode)
        self.on_mode()

    def _choose_steps(self, n):
        self.steps_var.set(str(n))
        self.schedule_save()

    def on_mode(self):
        self.schedule_save()
        self._show_scan()

    # ------------------------------------------------------------ the last scan

    def _last_scan(self, wrap):
        scan = self.last_scan
        if scan is None:
            Words(wrap, "Nothing scanned since you opened the tracker. The screenshots are kept in the bss_scans "
                        "folder next to this program.").pack(fill="x")
            return
        detections, pages = scan["detections"], scan["pages"]
        row = tk.Frame(wrap, bg=BG)
        row.pack(fill="x")
        self.scan_preview(row, pages[0][0], [d for d in detections if d.get("page", 0) == 0], 400).pack(
            side="left", anchor="n")
        side = tk.Frame(row, bg=BG)
        side.pack(side="left", padx=(24, 0), anchor="n", fill="x", expand=True)
        Words(side, found_text(scan), H(15), CREAM).pack(fill="x")
        note = scan.get("note") or Path(pages[0][0]).name
        Words(side, note.removeprefix(f"{len(pages)} screens. ")).pack(fill="x", pady=(2, 0))
        if detections:
            rows = self.scan_rows(detections)
            check, same = sum(r.check for r in rows), sum(r.value == r.now for r in rows)
            counts = (check, "to check"), (len(rows) - check - same, "changed"), (same, "the same as now")
            Words(side, ", ".join(f"{n} {what}" for n, what in counts if n)).pack(fill="x", pady=(2, 0))
        Btn(side, "Review and update" if detections else "Look at the screenshot",
            lambda: self.review(self.last_scan)).pack(anchor="w", pady=(16, 0))

        raw = tk.Text(wrap, height=12, bg=FIELD, fg=MUTED, font=B(9), relief="flat", bd=12, wrap="word",
                      highlightthickness=1, highlightbackground=EDGE, highlightcolor=POLLEN)
        raw.insert("1.0", scan["text"] or "(no text)")
        raw.configure(state="disabled")

        def fold():
            if raw.winfo_manager():
                raw.pack_forget()
            else:
                raw.pack(fill="x", pady=(16, 0), after=row)
            toggle.configure(text="Hide the text it read" if raw.winfo_manager() else "Show the text it read")
        toggle = Btn(side, "Show the text it read", fold, "quiet", padx=0)
        toggle.pack(anchor="w", pady=(10, 0))

    def scan_preview(self, parent, path, detections, width, max_height=560):
        """The screenshot, shrunk, with boxes around each name and count that were matched."""
        key = (str(path), width, max_height)
        if self._scan_picture[0] != key:
            try:
                img = tk.PhotoImage(master=self.root, file=str(path))
            except tk.TclError:
                return Words(parent, "The screenshot can't be shown here (only PNG and GIF previews are supported).",
                             B(9), FAINT, most=width)
            factor = max(1, math.ceil(img.width() / width), math.ceil(img.height() / max_height))
            self._scan_picture = key, img.subsample(factor), factor
        _, small, factor = self._scan_picture
        c = tk.Canvas(parent, width=small.width(), height=small.height(), bg=FIELD, highlightthickness=0, bd=0)
        c.create_image(0, 0, image=small, anchor="nw")
        c.image = small
        draw_boxes(c, detections, factor)
        return c

    # ------------------------------------------------------------ history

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
        self.anchor("Scan", "Scan history",
                    self.section(parent, "Scan history", "What changed between your saved scans"))
        if not self.history:
            Words(parent, "Each scan you update from is remembered here. After two scans a few hours apart, the Goals "
                          "and Craft plan pages estimate how long your goals will take.").pack(fill="x")
            return
        for k, h in list(enumerate(self.history))[-8:][::-1]:
            when = self.when_text(h["t"])
            if k == 0:
                HistoryRow(parent, when, plain=f"First scan saved: {counted(len(h['inv']), 'item')}").pack(fill="x")
                continue
            before = {}  # compare each item with the last scan that had it
            for older in self.history[:k]:
                before.update(older["inv"])
            changes = [(("+" if d > 0 else "\u2212") + fmt(i, abs(d)), i) for i, d in scan_changes(before, h["inv"])]
            HistoryRow(parent, when, changes, "" if changes else "No changes").pack(fill="x")
        if len(self.history) > 8:
            Words(parent, f"Showing the last 8 of {len(self.history)} scans.", B(9), FAINT).pack(fill="x", pady=(8, 0))

    # ------------------------------------------------------------ checking a scan

    def scan_rows(self, detections):
        """What was read, as rows to choose from: honey, then values to check, then changes, then what is the same.
        In each of them what your goals need comes first."""
        rows, goal_tree = [], set()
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
            rows.append(Found(d, now, tick, note, check, group, item not in goal_tree))
        order = {name: i for i, name in enumerate(ITEMS)}
        rows.sort(key=lambda r: (r.group, r.aside, order.get(r.item, 999)))
        return rows

    def review(self, scan):
        """Show what the scan found; the user picks which numbers to keep."""
        return Review(self, scan)

    def keep_scan(self, numbers, snapshot):
        """Take over the numbers ticked in the review, and remember the scan for the history."""
        before = {i: self.inv.get(i) for i, n in numbers.items() if self.inv.get(i) != n}
        self.inv.update({i: numbers[i] for i in before})
        entry = {"t": time.time(), "inv": snapshot}
        if snapshot:
            self.history.append(entry)
            self.history = self.history[-HISTORY_KEEP:]
        text = f"Updated {len(before)} item{'s' if len(before) != 1 else ''} from the scan."
        self._scan_kept(text)

        def undo():
            for item, n in before.items():
                if self.inv.get(item) == numbers[item]:  # not if you typed another number meanwhile
                    self.inv[item] = n or 0
            self.history = [h for h in self.history if h is not entry]
            self._scan_kept("Your numbers from before the scan are back.")
        if before:
            self.notify(text, "Undo", undo)

    def _scan_kept(self, text):
        self.refresh_sidebar()
        self.save()
        self.set_status(text)
        self.refresh_page()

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
        msg = f"Added pictures for {counted(len(added), 'item')}."
        if skipped:
            msg += f"\n\nThese files didn't match an item name: {', '.join(skipped[:12])}"
        messagebox.showinfo("Pictures imported", msg, parent=self.root)
        self.rebuild_all()


# ---------------------------------------------------------------- the review window

def found_text(scan):
    n, screens = len(scan["detections"]), len(scan["pages"])
    return (f"Found {n} item{'s' if n != 1 else ''}" if n else "No items found") + (
        f" on {screens} screens" if screens > 1 else "")


def draw_boxes(canvas, detections, factor=1, chosen=None):
    """Mark on a screenshot which names and counts were read, and the chosen one in honey."""
    for d in sorted(detections, key=lambda d: d is chosen):
        color, line = (HONEY, 3) if d is chosen else (POLLEN, 1)
        for box in (d["name_box"], d["num_box"]):
            if box:
                x, y, room = box["x"], box["y"], 4
                canvas.create_rectangle((x - room) / factor, (y - room) / factor, (x + box["w"] + room) / factor,
                                        (y + box["h"] + room) / factor, outline=color, width=line, tags="box")
        if d is chosen and d["name_box"] and d["num_box"]:
            ends = [v / factor for v in (*_center(d["name_box"]), *_center(d["num_box"]))]
            canvas.tag_lower(canvas.create_line(ends, fill=color, dash=(3, 2), tags="box"), "box")


class Found:
    """A number the scan read, and whether to keep it."""

    def __init__(self, d, now, tick, note, check, group, aside):
        self.d, self.item, self.value, self.page = d, d["item"], d["value"], d.get("page", 0)
        self.now, self.tick, self.note, self.check, self.group, self.aside = now, tick, note, check, group, aside
        self.var = self.line = None  # in the review: its tick, and its FoundLine once that is on screen

    def text(self):
        return self.line.text() if self.line is not None else f"{self.value:,}"

    def number(self):
        """What is in the box, as a number; None if it isn't one."""
        try:
            return parse_number(self.text())
        except (ValueError, OverflowError):
            return None

    def as_now(self):
        return self.text().replace(",", "").strip() == str(self.now)


class FoundLine(tk.Canvas):
    """One number on screen: its tick, the item, the number you have and the box with the one from the scan."""

    TALL, PAD, BOX = 48, 10, 176  # BOX: from the right edge to the end of the number you have

    def __init__(self, parent, review, found):
        super().__init__(parent, height=self.TALL, bg=surface(parent), highlightthickness=0, bd=0, cursor="hand2")
        self.review, self.found = review, found
        self.over = self.chosen = False
        self.said = None  # what is wrong with what was typed
        found.line = self
        self.box = Check(self, "", found.var, review.count)
        self.entry = Entry(self, 16, "right", B(10))
        self.entry.insert(0, f"{found.value:,}")
        self.rested = None  # the short text in the box, and the number it stands for
        self.create_window(self.PAD, self.TALL / 2, window=self.box, anchor="w")
        self.create_window(0, self.TALL / 2, window=self.entry, anchor="e", tags="entry")
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Button-1>", lambda e: review.choose(found))
        self.bind("<Button-3>", lambda e: review.app.picture_menu(e, found.item))
        self.bind("<Enter>", lambda e: self.show(over=True))
        self.bind("<Leave>", lambda e: self.show(over=False))
        for w in (self.box, self.entry):
            w.bind("<FocusIn>", lambda e: review.choose(found), add="+")
        if fmt(found.item, found.value) != f"{found.value:,}" or fmt(found.item, found.now) != f"{found.now:,}":
            self.entry.bind("<FocusIn>", lambda e: self.in_full(), add="+")
            self.entry.bind("<FocusOut>", lambda e: self.rest(), add="+")
            hint(self, lambda: f"Now: {found.now:,}\nFrom the scan: {found.text()}")
            self.rest()
        self.entry.bind("<KeyRelease>", lambda e: (self.typed(), review.count()))
        for key, d in (("<Return>", 1), ("<Down>", 1), ("<Up>", -1)):
            self.entry.bind(key, lambda e, d=d: review.step(found, d) or "break")

    def show(self, **change):
        if any(getattr(self, k) != v for k, v in change.items()):
            self.__dict__.update(change)
            self.draw()

    def text(self):
        """What is in the box, with a number that is shown short written out."""
        text = self.entry.get()
        return f"{self.rested[1]:,}" if self.rested and text == self.rested[0] else text

    def rest(self):
        """Nobody types in it: honey is short."""
        number = self.found.number()
        if number is not None and self.entry.get().strip():
            self.rested = fmt(self.found.item, number), number
            self.entry.delete(0, "end")
            self.entry.insert(0, self.rested[0])

    def in_full(self):
        """Every digit, to compare with the screenshot and to put right."""
        text, self.rested = self.text(), None
        if text != self.entry.get():
            self.entry.delete(0, "end")
            self.entry.insert(0, text)
            self.entry.select_range(0, "end")

    def typed(self):
        """Say it at once if this isn't a number, or if it won't be kept."""
        number, found = self.found.number(), self.found
        self.entry.bad(number is None)
        if number is None:
            said = f"\u201c{found.text()}\u201d isn't a number"
        elif number not in (found.value, found.now) and not found.var.get():
            said = "Tick it to keep this number"
        else:
            said = None
        self.show(said=said)

    def fill(self):
        normal = str(self.cget("bg"))
        return WAX_HI if self.chosen else mix(normal, WAX_HI, 0.5) if self.over else normal

    def draw(self):
        w, found, mid = self.winfo_width(), self.found, self.TALL / 2
        if w < 60:
            return
        self.delete("paint")
        if self.chosen or self.over:  # up to the box: that can't change its colour quickly
            self.create_image(0, 0, image=round_rect(self, w - self.BOX + 14, self.TALL, 8, self.fill()), anchor="nw",
                              tags="paint")
        if surface(self.box) != self.fill():
            set_bg(self.box, self.fill())
        x = self.PAD + 34
        icon = self.review.app.icons.get(found.item, 24)
        if icon is not None:
            self.create_image(x + 12, mid, image=icon, tags="paint")
        else:
            draw_badge(self, x + 12, mid, 11, found.item, "paint")
        note = self.said or ("" if found.group == 3 else found.note)
        tone = BERRY if self.said or found.check else LEAF if found.d.get("sure_after_recheck") else FAINT
        x, y = x + 36, mid - (9 if note else 0)
        self.create_text(x, y, text=found.item, font=S(10), fill=MUTED if found.value == found.now else CREAM,
                         anchor="w", tags="paint")
        self.create_text(w - self.BOX, y, text=fmt(found.item, found.now), font=B(10), fill=MUTED, anchor="e", tags="paint")
        self.create_text(x, mid + 10, text=note, font=B(9), fill=tone, anchor="w", tags="paint")
        self.coords("entry", w - self.PAD, mid)


class ScreenView(tk.Canvas):
    """A screenshot in its real size, moved to what is being checked: the game's own number can be read next to the
    one in the box. Drag it, or turn the wheel over it, to see the rest."""

    def __init__(self, parent, width, height):
        super().__init__(parent, width=width, height=height, bg=FIELD, highlightthickness=0, bd=0, cursor="fleur",
                         xscrollincrement=1, yscrollincrement=1)
        self.now = None  # what it shows: path, detections, the chosen one
        self.loaded, self.picture = None, None
        self.bind("<Configure>", lambda e: self.now and self.show(*self.now))
        self.bind("<Button-1>", lambda e: self.scan_mark(e.x, e.y))
        self.bind("<B1-Motion>", lambda e: self.scan_dragto(e.x, e.y, 1))
        self.bind("<MouseWheel>", lambda e: self.yview_scroll(round(-e.delta * 0.7), "units") or "break")

    def show(self, path, detections, chosen=None):
        """This screenshot with its boxes, at the chosen one."""
        self.now = path, detections, chosen
        width, height = self.winfo_width(), self.winfo_height()
        if width < 50:
            return  # not on screen yet: <Configure> comes back here
        # A game with very large letters: small enough that an item's name and count fit side by side
        wide = max([around(d)[2] for d in detections if around(d)], default=0)
        factor = max(1, math.ceil(wide / width))
        if (path, factor) != self.loaded:
            self._load(path, factor)
        if self.picture is None:
            return
        self.delete("box")
        draw_boxes(self, detections, factor, chosen)
        self.tag_raise("box")
        if chosen and around(chosen):
            x, y, w, h = (v / factor for v in around(chosen))
            self.xview_moveto(max(0, x + w / 2 - width / 2) / self.picture.width())
            self.yview_moveto(max(0, y + h / 2 - height / 2) / self.picture.height())

    def _load(self, path, factor):
        self.loaded, self.picture = (path, factor), None
        self.delete("all")
        self.xview_moveto(0)
        self.yview_moveto(0)
        try:
            picture = tk.PhotoImage(master=self, file=str(path))
        except tk.TclError:
            self.configure(scrollregion=(0, 0, 1, 1))
            self.create_text(20, 20, text="The screenshot can't be shown here (only PNG and GIF previews are "
                                          "supported).", font=B(10), fill=MUTED, anchor="nw", width=260)
            return
        self.picture = picture.subsample(factor) if factor > 1 else picture
        self.configure(scrollregion=(0, 0, self.picture.width(), self.picture.height()))
        self.create_image(0, 0, image=self.picture, anchor="nw")


def around(d):
    """(x, y, width, height) of what was read for an item, with some room round it."""
    boxes = [b for b in (d["name_box"], d["num_box"]) if b]
    if not boxes:
        return None
    x, y = min(b["x"] for b in boxes) - 24, min(b["y"] for b in boxes) - 16
    return x, y, max(b["x"] + b["w"] for b in boxes) + 24 - x, max(b["y"] + b["h"] for b in boxes) + 16 - y


class Review:
    """The window that opens after a scan: check what was read, then update your numbers."""

    def __init__(self, app, scan):
        self.app, self.pages, self.detections = app, scan["pages"], scan["detections"]
        self.rows, self.chosen, self.page = app.scan_rows(self.detections), None, 0
        self.same, self.same_box = [r for r in self.rows if r.group == 3], None
        self.win = win = tk.Toplevel(app.root, bg=BG)
        win.attributes("-alpha", 0.0)  # shown in one piece, when it is ready
        win.title("Review the scan")
        wide = self._place(1180, 800)
        win.transient(app.root)
        win.grab_set()
        for r in self.rows:
            r.var = tk.BooleanVar(master=win, value=r.tick)

        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=28, pady=(18, 14))
        Words(head, found_text(scan), H(19), CREAM).pack(fill="x")
        Words(head, "Ticked numbers replace yours when you update. Correct any that are wrong, and click an item to "
                    "see it on the screenshot." if self.rows else
              "Open your inventory in the game so that the item names show, then scan again. Your numbers stay as "
              "they are.", most=900).pack(fill="x", pady=(2, 0))
        self._foot()
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=(28, 14))
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=not self.rows, padx=(0, 0 if self.rows else 14))
        self._screens(left, round(wide * 0.36))
        if self.rows:
            self._numbers(body)

        for key in ("Prior", "Next", "Home", "End", "Up", "Down"):
            win.bind(f"<{key}>", self._key)
        for keys in ("<Control-k>", "<Control-f>", "<Alt-Left>", "<Alt-Right>", "<Button-4>", "<Button-5>",
                     *(f"<Control-Key-{i + 1}>" for i in range(len(app.PAGES)))):
            win.bind(keys, lambda e: "break")  # those change the page behind this window
        win.bind("<Escape>", lambda e: self.close())
        win.protocol("WM_DELETE_WINDOW", self.close)
        theme.tint_title_bar(win)
        win.update_idletasks()
        self.turn(0)
        self.count()
        lines = self.shown()
        first = next((r for r in lines if r.check), lines[0] if lines else None)
        (first.line.box if first else self.done).focus_set()
        win.attributes("-alpha", 1.0)

    def _place(self, w, h):
        """Over the tracker, and never bigger than the screen."""
        root, win = self.app.root, self.win
        w, h = min(w, root.winfo_screenwidth() - 32), min(h, root.winfo_screenheight() - 104)
        left, top = root.winfo_vrootx(), root.winfo_vrooty()
        x = min(root.winfo_rootx() + (root.winfo_width() - w) // 2, left + root.winfo_vrootwidth() - w - 24)
        y = min(root.winfo_rooty() + (root.winfo_height() - h) // 2 - 12, top + root.winfo_vrootheight() - h - 88)
        win.geometry(f"{w}x{h}+{max(left + 8, x)}+{max(top + 8, y)}")
        win.minsize(min(w, 860), min(h, 460))
        return w

    # -- the screenshots

    def _screens(self, parent, width):
        nav = tk.Frame(parent, bg=BG)
        nav.pack(side="bottom", fill="x", pady=(8, 0))
        self.view = ScreenView(parent, width, 200)
        self.view.pack(fill="both", expand=True)
        self.where = self.app.label(nav, "", S(10))
        if len(self.pages) > 1:
            Btn(nav, GLYPH["left"], lambda: self.turn(self.page - 1), "ghost", font=G(10),
                tip="Previous screen").pack(side="left")
            self.where.pack(side="left", padx=4)
            Btn(nav, GLYPH["right"], lambda: self.turn(self.page + 1), "ghost", font=G(10),
                tip="Next screen").pack(side="left")
        self.app.label(nav, "Drag the picture to move it", B(9), FAINT).pack(side="right", pady=6)

    def turn(self, page):
        """Show a screen for itself."""
        self.choose(None)
        self.page = page % len(self.pages)
        self._look()

    def _look(self):
        self.where.configure(text=f"Screen {self.page + 1} of {len(self.pages)}")
        self.view.show(self.pages[self.page][0], [d for d in self.detections if d.get("page", 0) == self.page],
                       self.chosen.d if self.chosen else None)

    def choose(self, found):
        """Show where a number was read."""
        if found is self.chosen:
            return
        before, self.chosen = self.chosen, found
        if before is not None:
            before.line.show(chosen=False)
        if found is not None:
            found.line.show(chosen=True)
            self.page = found.page
            self._look()

    # -- the numbers

    def _numbers(self, parent):
        side = tk.Frame(parent, bg=BG)
        side.pack(side="left", fill="both", expand=True, padx=(24, 0))
        titles = tk.Canvas(side, height=22, bg=BG, highlightthickness=0, bd=0)
        titles.pack(fill="x", padx=(4, 18))

        def name(e):
            titles.delete("all")
            for x, text in ((e.width - FoundLine.BOX, "Now"), (e.width - FoundLine.PAD - 10, "From the scan")):
                titles.create_text(x, 9, text=text, font=B(9), fill=FAINT, anchor="e")
        titles.bind("<Configure>", name)
        self.list = ScrollFrame(side)
        self.list.pack(fill="both", expand=True)
        box = self.list.inner
        honey = [r for r in self.rows if r.group == 0 and not r.check]
        check = [r for r in self.rows if r.check]
        changed = [r for r in self.rows if r.group == 2]
        self._lines(box, honey)
        if check:
            card = Card(box, WAX, BERRY, padx=0, pady=12)
            card.pack(fill="x", pady=(10 if honey else 0, 0))
            row = tk.Frame(card.body, bg=WAX)
            row.pack(fill="x", padx=FoundLine.PAD, pady=(0, 6))
            tk.Label(row, text=GLYPH["warning"], font=G(12), fg=BERRY, bg=WAX).pack(side="left", padx=(0, 10))
            self.app.label(row, f"Check these ({len(check)})", H(15)).pack(side="left")
            self.app.label(row, "Compare them with the screenshot", B(9), FAINT).pack(
                side="left", padx=(12, 0), pady=(3, 0))
            self._lines(card.body, check, 0)
        if changed:
            self.app.label(box, f"Changed ({len(changed)})", H(15)).pack(
                anchor="w", padx=FoundLine.PAD + 4, pady=(20 if honey or check else 0, 6))
            self._lines(box, changed)
        if self.same:
            self.fold = Btn(box, "", self._fold, "quiet")
            self.fold.pack(anchor="w", padx=FoundLine.PAD, pady=(14, 6))
            self._name_fold()
        tk.Frame(box, bg=BG, height=16).pack(side="bottom")

    def _lines(self, parent, rows, inset=4):
        """inset: as far as the rows in the card stand from its edge, so that the columns are one line."""
        for r in rows:
            FoundLine(parent, self, r).pack(fill="x", padx=inset)

    def _open(self):
        """Whether the numbers that are the same as now are on screen."""
        return self.same_box is not None and bool(self.same_box.winfo_manager())

    def _fold(self):
        """Show or hide them. They are drawn when first asked for."""
        if self.same_box is None:
            self.same_box = tk.Frame(self.list.inner, bg=BG)
            self._lines(self.same_box, self.same)
        if self._open():
            self.same_box.pack_forget()
        else:
            self.same_box.pack(fill="x", after=self.fold)
        self._name_fold()

    def _name_fold(self):
        self.fold.configure(text=f"{'Hide' if self._open() else 'Show'} the {len(self.same)} that "
                                 f"{'are' if len(self.same) != 1 else 'is'} the same as now")

    def shown(self):
        """The rows on screen, from top to bottom."""
        return sorted((r for r in self.rows if r.line is not None and (r.group < 3 or self._open())),
                      key=lambda r: (r.check or r.group > 0, not r.check, r.group))

    def step(self, found, d):
        """Enter, Up and Down in a box: to the next one, and from the last to the button."""
        rows = self.shown()
        i = rows.index(found) + d
        if i >= len(rows):
            self.done.focus_set()
        elif i >= 0:
            self._go(rows[i])

    def _go(self, found):
        entry = found.line.entry
        entry.focus_set()
        entry.select_range(0, "end")
        entry.icursor("end")
        self.list.see(found.line)

    def _key(self, event):
        """Scrolling keys belong to the list here, not to the page behind this window."""
        in_box = isinstance(event.widget, tk.Entry) and event.keysym not in ("Prior", "Next")
        if self.rows and not in_box:
            d = -1 if event.keysym in ("Prior", "Home", "Up") else 1
            if event.keysym in ("Prior", "Next"):
                self.list.page(d)
            elif event.keysym in ("Home", "End"):
                self.list.to_end(d)
            else:
                self.list.by(d * 60)
        return "break"

    # -- done

    def _foot(self):
        foot = tk.Frame(self.win, bg=BG)
        foot.pack(side="bottom", fill="x", padx=28, pady=(14, 18))
        self.done = Btn(foot, "Close", self.apply if self.rows else self.close,
                        "primary" if self.rows else "secondary")
        self.done.pack(side="right")
        if self.rows:
            Btn(foot, "Cancel", self.close).pack(side="right", padx=8)
        self.wrong = Words(foot, "", B(10), BERRY)
        self.wrong.pack(side="left", fill="x", expand=True)

    def count(self):
        """The main button says what it will do."""
        for r in self.rows:
            if r.line is not None and r.line.said:
                r.line.typed()
        if self.rows:
            n = sum(1 for r in self.rows if r.var.get())
            keeps = n or any(r.as_now() for r in self.rows)
            self.done.configure(text=f"Update {n} item{'s' if n != 1 else ''}" if n else
                                "Save to the scan history" if keeps else "Nothing is ticked")
            self.done.enable(bool(keeps))
            if not any(r.var.get() and r.number() is None for r in self.rows):
                self.wrong.configure(text="")

    def close(self):
        self.win.destroy()
        self.app.wait_for_quiet()

    def apply(self):
        """Nothing changes unless every ticked box holds a number."""
        ticked = [r for r in self.rows if r.var.get()]
        numbers = {r.item: r.number() for r in ticked}
        wrong = [r for r in ticked if numbers[r.item] is None]
        if wrong:
            for r in wrong:
                r.line.typed()
            if wrong[0].group == 3 and not self._open():
                self._fold()
            self._go(wrong[0])
            self.wrong.configure(text=f"{wrong[0].item}: \u201c{wrong[0].text()}\u201d isn't a number."
                                 if len(wrong) == 1 else f"{len(wrong)} ticked boxes don't hold a number.")
            return
        snapshot = {}
        for r in self.rows:
            if r.item in numbers:
                snapshot[r.item] = numbers[r.item]
            elif r.as_now():
                snapshot[r.item] = r.now  # unticked but the same as now: still a real count for history
        self.win.destroy()
        self.app.keep_scan(numbers, snapshot)
