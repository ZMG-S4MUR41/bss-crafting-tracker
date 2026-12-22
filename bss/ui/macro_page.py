"""The tracker's Macro page: start, fields and their times, quests, what to collect, gather patterns.

The macro itself runs as its own program (python -m bss.macro run) with the settings saved here, so a busy
window never upsets its timing. Bringing any window in front of Roblox, this one included, ends a run.
"""

import subprocess
import sys
import threading
import time
import tkinter as tk
from dataclasses import asdict, replace
from tkinter import filedialog, messagebox, ttk

from bss.macro import settings as macro_settings
from bss.macro.ahk import SIZES
from bss.macro.engine import load_fields
from bss.paths import HERE
from bss.ui.widgets import B, BG, CREAM, EDGE, FAINT, FIELD, H, HONEY, LEAF, MUTED, POLLEN, WAX, WAX_HI
from bss.ui.widgets import Btn, ScrollFrame, clickable

LOG_LINES = 12
MOVES = {"cannon": "Cannon and parachute", "walk": "Walking"}
GIVERS = macro_settings.GIVERS
DISPENSERS = (("blueberry", "Blueberries", "Every 4 hours."), ("strawberry", "Strawberries", "Every 4 hours."),
              ("glue", "Glue", "Every 22 hours. Uses up one Gumdrop from your inventory each time."),
              ("ant_pass", "Ant Pass", "Every 2 hours."))
OWN_TIME, FIXED_TIME = "The field's own time", "A fixed time"
QUEST_MINUTES = 10  # what a fixed time starts at


def move_quest(order, title, step):
    """The priority list with one entry moved up (-1) or down (+1)."""
    order = list(order)
    i = order.index(title)
    j = min(len(order) - 1, max(0, i + step))
    order.insert(j, order.pop(i))
    return order


def tidy(s, fields):
    """Settings the page can show. Names it doesn't know (a damaged file, or one from another version) are
    dropped, because what runs should be what you see. "field" is always the first of the rotation."""
    defaults = macro_settings.DEFAULTS
    turns = [f for f in dict.fromkeys(s["rotation"]) if f in fields]
    if len(turns) < 2:
        turns = [s["field"] if s["field"] in fields else (turns + [defaults["field"]])[0]]
    s["field"], s["rotation"] = turns[0], turns if len(turns) > 1 else []
    for key, known in (("mode", ("field", "quests")), ("move", MOVES), ("bloom_field", fields)):
        if s[key] not in known:
            s[key] = defaults[key]
    s["auto_quests"] = [g for g in GIVERS if g in s["auto_quests"]]
    return s


def read_setup(settings, field):
    """The field's setup, or the built-in one when it has none or its entry is damaged."""
    setup = macro_settings.setup_for(settings, field)
    if setup and all(isinstance(getattr(setup, k), (int, float)) for k in ("reps", "turns", "distance", "minutes")):
        return setup
    return macro_settings.FieldSetup()


def is_set_up(settings, field):
    """Whether the field has a way of gathering of its own; only another gather time doesn't count."""
    plain = macro_settings.FieldSetup()
    return replace(read_setup(settings, field), minutes=plain.minutes) != plain


def number_var(value):
    """The text of a number box. kept is the last number that counted, whatever is being typed."""
    var = tk.StringVar(value=f"{value:g}")
    var.kept = value
    return var


class MacroPage:
    """Mixed into App. Uses its label, section, page_title, events, set_status and refresh_page."""

    def macro_init(self):
        self.macro = tidy(macro_settings.load(), load_fields())
        self.macro_process = None
        self.macro_log = []
        self.macro_quests = []  # [(title, finished)] from the last look at the quest menu
        self.macro_busy = False
        self.macro_setup_field = self.macro["field"]
        self.macro_minute_vars = {}  # field -> the number its boxes on the page share

    def macro_save(self):
        """True if the settings are on the disk, where a run reads them."""
        try:
            macro_settings.save(self.macro)
        except OSError as e:
            self.set_status(f"Couldn't save the macro settings: {e}")
            return False
        return True

    def macro_set(self, key, value, redraw=False):
        self.macro[key] = value
        self.macro_save()
        if self.current == "Macro":
            self.macro_intro_label.configure(text=self.macro_intro())
        if redraw:
            self.root.after(10, self.macro_redraw)

    def macro_redraw(self):
        """Rebuild the page where it was scrolled to."""
        if self.current != "Macro":
            return
        at = self.macro_scroll.offset
        self.refresh_page()
        self.root.update_idletasks()
        self.macro_scroll._move(at)

    # ---- what is chosen

    def macro_intro(self):
        """What it does, and what it may spend and accept with the switches as they are."""
        quests = self.macro["mode"] == "quests"
        uses_items = self.macro["dispensers"]["glue"] or quests and self.macro["ant_quests"]
        takes_quests = quests and self.macro["auto_quests"]
        text = "Plays for you: it walks to a field, gathers with your pattern, and comes back to make honey. "
        text += ("It never spends honey or tickets, and uses up items only where a switch below says so"
                 if uses_items else "It never spends anything")
        return text + (". It turns in and accepts quests only for the quest givers you switched on." if takes_quests
                       else ". It never accepts or turns in quests." if uses_items
                       else ", and never accepts or turns in quests.")

    def macro_fields(self):
        """The fields to gather in, in turn."""
        return list(self.macro["rotation"]) or [self.macro["field"]]

    def macro_set_fields(self, fields, redraw=True):
        self.macro["field"] = fields[0]
        self.macro_set("rotation", fields if len(fields) > 1 else [], redraw)

    def macro_first_field(self, field):
        """Gather there first: it moves up if it is one of the fields in turn, else it takes the first's place."""
        fields = self.macro_fields()
        self.macro_set_fields([field] + [f for f in fields if f != field] if field in fields
                              else [field] + fields[1:], False)

    def macro_setup_set(self, field, key, value):
        """Change one thing about how a field is gathered; the rest stays as saved, or as built in."""
        setup = read_setup(self.macro, field)
        setattr(setup, key, value)
        self.macro["fields"][field] = asdict(setup)
        self.macro_save()
        self.set_status(f"{field}: gathers for {value:g} minutes now." if key == "minutes" else
                        f"{field}: {key.replace('_', ' ')} is now {value}.")

    # ---- the page

    def build_macro(self, page):
        head = self.page_title(page, "Macro", self.macro_intro())
        self.macro_intro_label = head.left.winfo_children()[-1]
        sf = self.macro_scroll = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))
        fields = list(load_fields())
        self.macro_minute_vars = {}

        self.macro_start_block(wrap)
        self.section(wrap, "What should it do?")
        mode = tk.StringVar(value=self.macro["mode"])
        for value, text in (("field", "Gather in one field, or in several in turn"),
                            ("quests", "Work on quests first, and gather in a field when there's nothing to do")):
            self.macro_radio(wrap, text, value, mode, lambda: self.macro_set("mode", mode.get(), True))
        if self.macro["mode"] == "quests":
            self.macro_between_block(wrap, fields)
            self.macro_quest_block(wrap, fields)
            self.macro_giver_block(wrap)
        else:
            self.macro_field_block(wrap, fields)
        self.macro_dispenser_block(wrap)
        self.macro_pattern_block(wrap, fields)
        self.macro_travel_block(wrap)

    def macro_start_block(self, wrap):
        box = tk.Frame(wrap, bg=BG)  # the log joins at its end once there is one
        box.pack(fill="x")
        self.section(box, "Start", "Works with Roblox in front")
        row = tk.Frame(box, bg=BG)
        row.pack(fill="x")
        running = self.macro_running()
        Btn(row, "The macro is running" if running else "Start the macro", self.macro_start,
            "secondary" if running else "primary", BG).pack(side="left", padx=(0, 24))
        self.macro_number(row, "Stop after", self.macro["minutes"], lambda v: self.macro_set("minutes", v), "minutes",
                          low=1)
        self.macro_note(box, "To stop it sooner, click any other window, such as this one: it lets go of every key "
                             "and ends. Close Natro or pause it first, or the two will fight over your character.")
        self.macro_log_label = self.label(box, "", B(9), FAINT, justify="left", anchor="w", wraplength=760)
        self.macro_show_log()

    def macro_show_log(self):
        if self.macro_log:
            self.macro_log_label.configure(text="\n".join(self.macro_log[-LOG_LINES:]))
            self.macro_log_label.pack(anchor="w", pady=(12, 0))

    def macro_field_block(self, wrap, fields):
        """The fields to gather in, in turn, each with its own time."""
        chosen = self.macro_fields()
        several = len(chosen) > 1

        def swap(old, new):
            self.macro_set_fields([new if f == old else f for f in chosen])

        def add(field):
            self.macro_setup_field = field  # its pattern is the next thing to look at
            self.macro_set_fields(chosen + [field])
        for i, field in enumerate(chosen, 1):
            row = self.macro_row(wrap)
            self.macro_choice(row, str(i) if several else "Field", field,
                              [f for f in fields if f == field or f not in chosen], lambda v, f=field: swap(f, v))
            self.macro_minutes(row, "for", field, "minutes")
            if several:
                for text, step in (("\u2191", -1), ("\u2193", 1)):
                    Btn(row, text, lambda f=field, s=step: self.macro_set_fields(move_quest(chosen, f, s)),
                        "secondary", BG, padx=9, pady=3).pack(side="left", padx=2)
                Btn(row, "Remove", lambda f=field: self.macro_set_fields([x for x in chosen if x != f]),
                    "secondary", BG, padx=9, pady=3).pack(side="left", padx=2)
        rest = [f for f in fields if f not in chosen]
        if rest:
            self.macro_choice(self.macro_row(wrap), "Add a field", "", rest, add)
        self.macro_note(wrap, "It goes to each in turn: there, home to make honey when the time is up or the bag is "
                              "full, and on to the next." if several else
                              "It stays in this field, and comes home to make honey when the time is up or the bag is "
                              "full. If the bag is still almost empty by then, it stays out.")

    def macro_between_block(self, wrap, fields):
        """Working on quests: where to gather in between, and how long a quest may keep it in a field."""
        self.macro_choice(self.macro_row(wrap), "Field in between", self.macro["field"], fields,
                          self.macro_first_field)
        row = self.macro_row(wrap)
        minutes = self.macro["quest_minutes"]

        def pick(value):
            if (value == OWN_TIME) != (minutes is None):
                self.macro_set("quest_minutes", None if value == OWN_TIME else QUEST_MINUTES, True)
        self.macro_choice(row, "Longest stay for a quest", OWN_TIME if minutes is None else FIXED_TIME,
                          [OWN_TIME, FIXED_TIME], pick, 20)
        if minutes is None:
            self.label(row, "Each field's time is under Gather patterns.", B(9), FAINT).pack(side="left")
        else:
            self.macro_number(row, "", minutes, lambda v: self.macro_set("quest_minutes", v), "minutes", low=1)

    def macro_quest_block(self, wrap, fields):
        order = self.macro["quests"]
        self.section(wrap, "Which quests first?", "Click a quest to put it on the list")
        known = {t: done for t, done in self.macro_quests}
        for title in order + [t for t in known if t not in order]:
            on = title in order
            base = WAX if on else BG
            row = tk.Frame(wrap, bg=base, padx=14, pady=7, highlightthickness=1, highlightbackground=EDGE)
            row.pack(fill="x", pady=2)
            self.label(row, str(order.index(title) + 1) if on else "", H(12), HONEY, base, width=3,
                       anchor="w").pack(side="left")
            self.label(row, title, B(11, "bold" if on else "normal"), CREAM, base, anchor="w").pack(side="left")
            note = "" if title in known or not known else "not in your quest menu now"
            if known.get(title):
                note = "finished: it goes there to turn it in" if title.split(": ")[0] in self.macro["auto_quests"] \
                    else "finished: turn it in yourself"
            self.label(row, note, B(9), LEAF if known.get(title) else FAINT, base).pack(side="left", padx=12)
            clickable(row, lambda t=title: self.macro_toggle_quest(t), base, WAX_HI)
            if on:
                for text, step in (("\u2193", 1), ("\u2191", -1)):
                    Btn(row, text, lambda t=title, s=step: self.macro_set("quests", move_quest(
                        self.macro["quests"], t, s), True), "secondary", base, padx=9, pady=3).pack(side="right", padx=2)
        if not known:
            self.label(wrap, "Read your quests to see them here. With nothing on the list, the macro takes them in the "
                             "game's own order.", B(10), MUTED).pack(anchor="w", pady=(4, 0))
        row = self.macro_row(wrap)
        Btn(row, "Reading\u2026" if self.macro_busy else "Read my quests from the game", self.macro_read_quests,
            "secondary", BG).pack(side="left")
        self.macro_switch(row, "Leave every other quest alone", self.macro["only_listed"],
                          lambda on: self.macro_set("only_listed", on)).pack(side="left", padx=18)
        self.macro_note(wrap, "Mob quests go to a field that mob guards, and move on until it respawns. Quests for "
                              "petals of one colour go to the field where blooms have that colour most often.")
        row = self.macro_row(wrap)
        self.macro_choice(row, "Any petals: go to", self.macro["bloom_field"], fields,
                          lambda v: self.macro_set("bloom_field", v))
        self.label(row, "Nobody has published which field spawns most blooms, so this one is your pick.",
                   B(9), FAINT).pack(side="left", padx=12)

    def macro_giver_block(self, wrap):
        self.section(wrap, "Quest givers", "Off: you talk to them yourself")

        def give(giver, on):
            chosen = [g for g in GIVERS if (on if g == giver else g in self.macro["auto_quests"])]
            # only a finished quest on the list says who turns it in
            self.macro_set("auto_quests", chosen, any(done for _title, done in self.macro_quests))
        grid = tk.Frame(wrap, bg=BG)
        grid.pack(anchor="w")
        for i, giver in enumerate(GIVERS):
            self.macro_switch(grid, giver, giver in self.macro["auto_quests"], lambda on, g=giver: give(g, on)).grid(
                row=i // 3, column=i % 3, sticky="w", padx=(0, 40), pady=2)
        self.macro_note(wrap, "When a quest from a giver you switch on is done, it walks there, turns it in and takes "
                              "the next one. Taking a quest can't be undone in the game. Quests that need feeding or "
                              "crafting stay for you.")
        self.section(wrap, "Ants")
        self.macro_switch(wrap, "Use an Ant Pass for quests that need ants", self.macro["ant_quests"],
                          lambda on: self.macro_set("ant_quests", on)).pack(anchor="w")
        self.macro_note(wrap, "Uses up one Ant Pass each time. If you are offered a new amulet, it always keeps the "
                              "one you have.")

    def macro_dispenser_block(self, wrap):
        self.section(wrap, "Collect on the way", "Before it goes to the next field")
        grid = tk.Frame(wrap, bg=BG)
        grid.pack(anchor="w")
        for i, (key, text, note) in enumerate(DISPENSERS):
            self.macro_switch(grid, text, self.macro["dispensers"][key], lambda on, k=key: self.macro_set(
                "dispensers", {**self.macro["dispensers"], k: on})).grid(row=i, column=0, sticky="w", pady=2)
            self.label(grid, note, B(10), MUTED).grid(row=i, column=1, sticky="w", padx=(18, 0))

    def macro_travel_block(self, wrap):
        self.section(wrap, "Getting around")
        row = tk.Frame(wrap, bg=BG)
        row.pack(fill="x")
        self.macro_choice(row, "Travel", MOVES[self.macro["move"]], list(MOVES.values()),
                          lambda v: self.macro_set("move", next(k for k, t in MOVES.items() if t == v)), 22)
        self.macro_number(row, "Movespeed", self.macro["speed"], lambda v: self.macro_set("speed", v), low=1)
        self.macro_number(row, "Bees in your hive", self.macro["hive_bees"], lambda v: self.macro_set("hive_bees", v),
                          low=1, high=50, whole=True)
        self.macro_note(wrap, "With more than 25 bees it takes a shorter way to some places.")

    def macro_pattern_block(self, wrap, fields):
        field = self.macro_setup_field
        ready = sum(is_set_up(self.macro, f) for f in fields)
        self.section(wrap, "Gather patterns", f"{ready} of {len(fields)} fields set up")
        row = tk.Frame(wrap, bg=BG)
        row.pack(fill="x")
        Btn(row, "Import patterns\u2026", self.macro_import, "secondary", BG).pack(side="left")
        Btn(row, "Import everything from Natro\u2026", self.macro_import_natro, "secondary",
            BG).pack(side="left", padx=12)
        self.macro_note(wrap, "Natro patterns (.ahk) work as they are. Each one is checked first: it may only move, "
                              "jump, turn the camera and place the sprinkler.")
        setup = read_setup(self.macro, field)

        def change(key, value):
            self.macro_setup_set(field, key, value)

        def pick(value):
            self.macro_setup_field = value
            self.root.after(10, self.macro_redraw)
        row = self.macro_row(wrap)
        self.macro_choice(row, "In", field, fields, pick)
        self.macro_choice(row, "use", setup.pattern, macro_settings.pattern_names(), lambda v: change("pattern", v), 30)
        row = self.macro_row(wrap)
        self.macro_choice(row, "Size", setup.size, list(SIZES), lambda v: change("size", v), 5)
        self.macro_number(row, "Repeats", setup.reps, lambda v: change("reps", v), low=1, whole=True)
        self.macro_minutes(row, "Minutes", field)
        row = self.macro_row(wrap)
        self.macro_choice(row, "Sprinkler", setup.sprinkler, list(macro_settings.SPOTS),
                          lambda v: change("sprinkler", v), 12)
        self.macro_number(row, "Distance (0-10)", setup.distance, lambda v: change("distance", v), high=10, whole=True)
        self.macro_choice(row, "Camera turns", f"{int(setup.turns):+d}", [f"{n:+d}" for n in range(-4, 5)],
                          lambda v: change("turns", int(v)), 5)
        self.macro_note(wrap, "After each round the macro checks where your sprinkler is and walks back if the pattern "
                              "drifted. That needs a Supreme Saturator.")

    # ---- small builders

    def macro_row(self, parent):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(12, 0))
        return row

    def macro_note(self, parent, text):
        self.label(parent, text, B(10), MUTED, justify="left", wraplength=760).pack(anchor="w", pady=(12, 0))

    def macro_choice(self, parent, text, value, values, command, width=16):
        self.label(parent, text, B(11)).pack(side="left")
        var = tk.StringVar(value=value)
        box = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", width=width,
                           style="Hive.TCombobox", font=B(11))
        box.var = var  # keep it alive with the box
        box.pack(side="left", padx=(10, 24))
        box.bind("<<ComboboxSelected>>", lambda e: command(var.get()))
        # The wheel would change the choice while you only scroll past it: scroll the page instead
        box.bind("<MouseWheel>", lambda e: self.on_wheel(e) or "break")

    def macro_number(self, parent, text, value, command, after="", low=0, high=100000, whole=False, var=None):
        """A box for a number from low to high. Boxes with the same var always show the same number."""
        var = var or number_var(value)
        if text:
            self.label(parent, text, B(11)).pack(side="left", padx=(0, 10))
        e = self.entry(parent, 7)
        e.configure(textvariable=var)
        e.var = var
        e.pack(side="left", padx=(0, 8 if after else 24))
        if after:
            self.label(parent, after, B(11)).pack(side="left", padx=(0, 24))

        def changed(_=None):
            try:
                n = float(var.get().replace(",", ""))
            except ValueError:
                return
            if not n >= low:
                return
            n = int(min(n, high)) if whole else min(n, high)
            if n != var.kept:
                var.kept = n
                command(n)

        def left(_=None):
            changed()
            var.set(f"{var.kept:g}")  # an empty or impossible number: show the one that counts
        e.bind("<KeyRelease>", changed)
        e.bind("<FocusOut>", left)

    def macro_minutes(self, parent, text, field, after=""):
        """A field's gather time. It can be on the page twice; both boxes are the same number."""
        minutes = read_setup(self.macro, field).minutes
        var = self.macro_minute_vars.setdefault(field, number_var(minutes))
        self.macro_number(parent, text, minutes, lambda v: self.macro_setup_set(field, "minutes", v), after, low=1,
                          var=var)

    def macro_radio(self, parent, text, value, var, command):
        r = tk.Radiobutton(parent, text=text, value=value, variable=var, command=command, bg=BG, fg=CREAM,
                           selectcolor=FIELD, activebackground=BG, activeforeground=CREAM, font=B(11), bd=0,
                           highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN, takefocus=1)
        r.var = var
        r.pack(anchor="w", pady=2)

    def macro_check(self, parent, text, var, command):
        c = tk.Checkbutton(parent, text=text, variable=var, command=command, bg=BG, fg=CREAM, selectcolor=FIELD,
                           activebackground=BG, activeforeground=CREAM, font=B(10), bd=0, highlightthickness=2,
                           highlightbackground=BG, highlightcolor=POLLEN, takefocus=1)
        c.var = var
        return c

    def macro_switch(self, parent, text, on, command):
        var = tk.BooleanVar(value=on)
        return self.macro_check(parent, text, var, lambda: command(var.get()))

    # ---- actions

    def macro_toggle_quest(self, title):
        order = self.macro["quests"]
        self.macro_set("quests", [t for t in order if t != title] if title in order else order + [title], True)

    def macro_read_quests(self):
        if self.macro_busy or self.macro_running():
            return
        self.macro_busy = True
        self.macro_redraw()

        def work():
            try:
                from bss.core.capture import ScreenDriver
                from bss.core.ocr_service import OcrService
                from bss.macro.live import focus_game
                from bss.macro.quests import QuestMenu
                drv = ScreenDriver()
                if not focus_game(drv):
                    raise RuntimeError("Roblox isn't open.")
                with OcrService() as ocr:
                    found = QuestMenu(drv, ocr, time.sleep).read()
                if found is None:
                    raise RuntimeError("The quest menu didn't open.")
                self.events.put(("macro_quests", [(q.title, q.done) for q in found]))
            except Exception as e:
                self.events.put(("macro_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def macro_import(self):
        paths = filedialog.askopenfilenames(parent=self.root, title="Choose gather patterns",
                                            filetypes=[("Natro patterns", "*.ahk")])
        if not paths:
            return
        results = macro_settings.import_patterns(paths)
        for name, why in results:
            hint = macro_settings.suggested_setup(name) if why is None else None
            if hint and hint[0] in load_fields() and messagebox.askyesno(
                    "Use its own setup?", f"{name} comes with a setup for {hint[0]}. Use it there?", parent=self.root):
                self.macro["fields"][hint[0]] = asdict(hint[1])
                self.macro_setup_field = hint[0]
        self.macro_save()
        self.macro_told(results, "")

    def macro_import_natro(self):
        folder = filedialog.askdirectory(parent=self.root, title="Choose your Natro Macro folder")
        if not folder:
            return
        try:
            results, done = macro_settings.import_natro(folder, self.macro)
        except OSError:
            messagebox.showerror("Not a Natro folder", "That folder has no settings/field_config.ini. Choose the "
                                 "folder that holds Natro's patterns and settings folders.", parent=self.root)
            return
        self.macro_save()
        self.macro_told(results, f" and the setups of {len(done)} fields")

    def macro_told(self, results, more):
        bad = [f"{n}: {why}" for n, why in results if why]
        self.set_status(f"Imported {len(results) - len(bad)} patterns{more}.")
        if bad:
            messagebox.showwarning("Some patterns weren't imported", "\n".join(bad), parent=self.root)
        self.macro_redraw()

    def macro_running(self):
        return self.macro_process is not None and self.macro_process.poll() is None

    def macro_start(self):
        if self.macro_running() or not self.macro_save():
            return  # not saved: it would run with other switches than the page shows
        self.macro_log = []
        self.macro_process = subprocess.Popen(
            [sys.executable, "-u", "-m", "bss.macro", "run"], cwd=HERE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        def follow(process):
            for line in process.stdout:
                if "  haste " not in line and process is self.macro_process:
                    self.events.put(("macro_line", line.rstrip()))
            process.wait()
            self.events.put(("macro_end", process))
        threading.Thread(target=follow, args=(self.macro_process,), daemon=True).start()
        self.set_status("The macro is running.")
        self.macro_redraw()

    def macro_event(self, kind, value):
        """Called by the app's event loop for macro_* events."""
        if kind == "macro_line":
            self.macro_log.append(value)
            if self.current == "Macro" and self.macro_log_label.winfo_exists():
                self.macro_show_log()
            return
        if kind == "macro_quests":
            self.macro_quests, self.macro_busy = value, False
            self.set_status(f"Found {len(value)} quests.")
        elif kind == "macro_error":
            self.macro_busy = False
            self.set_status(f"Couldn't read your quests: {value}")
        elif kind == "macro_end":
            if value is not self.macro_process:
                return  # an earlier run's end, told late
            self.set_status("The macro has stopped." if value.returncode == 0 else "The macro ended with an error; see its page.")
        self.macro_redraw()
