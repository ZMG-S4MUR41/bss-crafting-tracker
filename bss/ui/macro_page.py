"""The tracker's Macro page: what the macro should do, quest order, gather patterns, start.

The macro itself runs as its own program (python -m bss.macro run) with the settings saved here, so a busy
window never upsets its timing. Bringing any window in front of Roblox, this one included, ends a run.
"""

import subprocess
import sys
import threading
import time
import tkinter as tk
from dataclasses import asdict
from tkinter import filedialog, messagebox, ttk

from bss.macro import settings as macro_settings
from bss.macro.ahk import SIZES
from bss.macro.engine import load_fields
from bss.paths import HERE
from bss.ui.widgets import B, BG, CREAM, EDGE, FAINT, FIELD, H, HONEY, LEAF, MUTED, POLLEN, WAX, WAX_HI
from bss.ui.widgets import Btn, ScrollFrame, clickable

LOG_LINES = 12


def move_quest(order, title, step):
    """The priority list with one entry moved up (-1) or down (+1)."""
    order = list(order)
    i = order.index(title)
    j = min(len(order) - 1, max(0, i + step))
    order.insert(j, order.pop(i))
    return order


class MacroPage:
    """Mixed into App. Uses its label, section, page_title, events, set_status and refresh_page."""

    def macro_init(self):
        self.macro = macro_settings.load()
        self.macro_process = None
        self.macro_log = []
        self.macro_quests = []  # [(title, finished)] from the last look at the quest menu
        self.macro_busy = False
        self.macro_setup_field = self.macro["field"]

    def macro_save(self):
        try:
            macro_settings.save(self.macro)
        except OSError as e:
            self.set_status(f"Couldn't save the macro settings: {e}")

    def macro_set(self, key, value, redraw=False):
        self.macro[key] = value
        self.macro_save()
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

    # ---- the page

    def build_macro(self, page):
        self.page_title(page, "Macro", "Plays for you: it walks to a field, gathers with your pattern, and comes back "
                                       "to make honey. It never spends anything, and never accepts or turns in quests.")
        sf = self.macro_scroll = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))
        fields = list(load_fields())

        self.section(wrap, "What should it do?")
        mode = tk.StringVar(value=self.macro["mode"])
        for value, text in (("field", "Gather in one field"),
                            ("quests", "Work on quests first, and gather in the field below when there's nothing to do")):
            self.macro_radio(wrap, text, value, mode, lambda: self.macro_set("mode", mode.get(), True))
        row = self.macro_row(wrap)
        self.macro_choice(row, "Field", self.macro["field"], fields, lambda v: self.macro_set("field", v))
        move = {"cannon": "Cannon and parachute", "walk": "Walking"}
        self.macro_choice(row, "Travel", move[self.macro["move"]], list(move.values()),
                          lambda v: self.macro_set("move", next(k for k, t in move.items() if t == v)), 22)

        if self.macro["mode"] == "quests":
            self.macro_quest_block(wrap, fields)
        self.macro_pattern_block(wrap, fields)

        self.section(wrap, "Start", "Works with Roblox in front")
        row = self.macro_row(wrap)
        self.macro_number(row, "Minutes", self.macro["minutes"], lambda v: self.macro_set("minutes", v))
        self.macro_number(row, "Movespeed", self.macro["speed"], lambda v: self.macro_set("speed", v))
        running = self.macro_running()
        Btn(wrap, "The macro is running" if running else "Start the macro", self.macro_start,
            "secondary" if running else "primary", BG).pack(anchor="w", pady=(14, 0))
        self.label(wrap, "To stop it, click any other window, such as this one: it lets go of every key and ends. "
                         "Close Natro or pause it first, or the two will fight over your character.",
                   B(10), MUTED, justify="left", wraplength=760).pack(anchor="w", pady=(10, 0))
        self.macro_log_label = self.label(wrap, "\n".join(self.macro_log[-LOG_LINES:]), B(9), FAINT, justify="left",
                                          anchor="w", wraplength=820)
        self.macro_log_label.pack(anchor="w", pady=(12, 0))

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
            note = "finished: turn it in yourself" if known.get(title) else "" if title in known or not known else \
                "not in your quest menu now"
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
        only = tk.BooleanVar(value=self.macro["only_listed"])
        self.macro_check(row, "Leave every other quest alone", only,
                         lambda: self.macro_set("only_listed", only.get())).pack(side="left", padx=18)
        self.label(wrap, "Mob quests go to a field that mob guards, and move on until it respawns. Quests for petals of "
                         "one colour go to the field where blooms have that colour most often.",
                   B(10), MUTED, justify="left", wraplength=760).pack(anchor="w", pady=(12, 0))
        row = self.macro_row(wrap)
        self.macro_choice(row, "Any petals: go to", self.macro["bloom_field"], fields,
                          lambda v: self.macro_set("bloom_field", v))
        self.label(row, "Nobody has published which field spawns most blooms, so this one is your pick.",
                   B(9), FAINT).pack(side="left", padx=12)

    def macro_pattern_block(self, wrap, fields):
        field = self.macro_setup_field
        self.section(wrap, "Gather patterns", f"{len(self.macro['fields'])} of {len(fields)} fields set up")
        row = self.macro_row(wrap)
        Btn(row, "Import patterns\u2026", self.macro_import, "secondary", BG).pack(side="left")
        Btn(row, "Import everything from Natro\u2026", self.macro_import_natro, "secondary", BG).pack(side="left", padx=12)
        self.label(wrap, "Natro patterns (.ahk) work as they are. Each one is checked first: it may only move, jump, turn "
                         "the camera and place the sprinkler.", B(10), MUTED, justify="left",
                   wraplength=760).pack(anchor="w", pady=(10, 0))
        setup = macro_settings.setup_for(self.macro, field) or macro_settings.FieldSetup()

        def change(key, value):
            d = asdict(setup)
            d[key] = value
            setattr(setup, key, value)
            self.macro["fields"][field] = d
            self.macro_save()
            self.set_status(f"{field}: {key.replace('_', ' ')} is now {value}.")

        def pick(value):
            self.macro_setup_field = value
            self.root.after(10, self.macro_redraw)
        row = self.macro_row(wrap)
        self.macro_choice(row, "In", field, fields, pick)
        self.macro_choice(row, "use", setup.pattern, macro_settings.pattern_names(), lambda v: change("pattern", v), 30)
        row = self.macro_row(wrap)
        self.macro_choice(row, "Size", setup.size, list(SIZES), lambda v: change("size", v), 5)
        self.macro_number(row, "Repeats", setup.reps, lambda v: change("reps", int(v)))
        self.macro_number(row, "Minutes", setup.minutes, lambda v: change("minutes", v))
        row = self.macro_row(wrap)
        self.macro_choice(row, "Sprinkler", setup.sprinkler, list(macro_settings.SPOTS),
                          lambda v: change("sprinkler", v), 12)
        self.macro_number(row, "Distance (0-10)", setup.distance, lambda v: change("distance", min(10, int(v))))
        self.macro_choice(row, "Camera turns", f"{setup.turns:+d}", [f"{n:+d}" for n in range(-4, 5)],
                          lambda v: change("turns", int(v)), 5)
        self.label(wrap, "After each round the macro checks where your sprinkler is and walks back if the pattern "
                         "drifted. That needs a Supreme Saturator.", B(10), MUTED, justify="left",
                   wraplength=760).pack(anchor="w", pady=(12, 0))

    # ---- small builders

    def macro_row(self, parent):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(12, 0))
        return row

    def macro_choice(self, parent, text, value, values, command, width=16):
        self.label(parent, text, B(11)).pack(side="left")
        var = tk.StringVar(value=value)
        box = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", width=width,
                           style="Hive.TCombobox", font=B(11))
        box.var = var  # keep it alive with the box
        box.pack(side="left", padx=(10, 24))
        box.bind("<<ComboboxSelected>>", lambda e: command(var.get()))

    def macro_number(self, parent, text, value, command):
        self.label(parent, text, B(11)).pack(side="left")
        e = self.entry(parent, 7)
        e.insert(0, f"{value:g}")
        e.pack(side="left", padx=(10, 24))

        def changed(_=None):
            try:
                n = float(e.get().replace(",", ""))
            except ValueError:
                return
            if 0 <= n <= 100000:
                command(n)
        e.bind("<KeyRelease>", changed)
        e.bind("<FocusOut>", changed)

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
        if self.macro_running():
            return
        self.macro_save()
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
                self.macro_log_label.configure(text="\n".join(self.macro_log[-LOG_LINES:]))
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
