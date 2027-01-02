"""The tracker: your numbers, scanning them from the game, and saving them. The window is in shell.py, what is
on it in pages/.
"""

import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from bss.core.hotkey import HotKey, VK_KEYS
from bss.core.ocr import recheck_counts, run_ocr, run_ocr_many
from bss.paths import MAX_SCREENS, SAVE_FILE, SCAN_DIR
from bss.tracker import hive
from bss.tracker.data import (
    ALL_GOALS,
    COUNTERS,
    DEFAULT_GOALS,
    DEFAULT_INVENTORY,
    QUESTS,
    QUESTS_NEEDED,
    RJ_SHOP_CAP,
    RJ_SHOP_START,
    TARGETS,
)
from bss.tracker.inventory_scan import auto_scan
from bss.tracker.ocr_parse import merge_pages, parse_ocr
from bss.tracker.planning import HISTORY_KEEP
from bss.ui import theme
from bss.ui.macro_page import MacroPage
from bss.ui.pages.craft_plan import CraftPlanPage
from bss.ui.pages.goals import GoalsPage
from bss.ui.pages.hive_builder import HivePage
from bss.ui.pages.inventory import InventoryPage
from bss.ui.pages.quests import QuestsPage
from bss.ui.pages.recipes import RecipesPage
from bss.ui.pages.scan import ScanPage
from bss.ui.shell import Shell
from bss.ui.theme import BG
from bss.ui.widgets import Icons, tip_for

KEYS_AGAIN_MS = 10_000


class App(Shell, GoalsPage, InventoryPage, CraftPlanPage, RecipesPage, QuestsPage, ScanPage, MacroPage,
          HivePage):
    """The window. What is on screen is in shell.py and in the page modules; here are your numbers, scanning,
    saving, and what comes in from other threads (events)."""

    def __init__(self, root):
        self.root = root
        root.title("Crafting Tracker for Bee Swarm Simulator")
        room = root.winfo_screenwidth() - 40, root.winfo_screenheight() - 90  # beside the taskbar and the title bar
        root.geometry(f"{max(1020, min(1320, room[0]))}x{max(640, min(860, room[1]))}")
        root.minsize(1020, 640)
        root.configure(bg=BG)
        theme.setup_fonts(root)

        self.icons = Icons(root)
        self.tip = tip_for(root)
        self.inv, self.chosen, quests, goal, settings = self.load()
        self.quest_counts = quests["counts"]  # repeatable quest giver -> quests completed
        self.quest_ticks = quests["done"]  # set of "giver|questline|quest" ticked off
        self.quest_mark = quests["mark"]  # the last of the macro's quests that is in these numbers (handed_in.py)
        self.history = settings.pop("_history", [])  # [{"t": epoch seconds, "inv": {item: count}}], oldest first
        self.hive = hive.checked(settings.pop("_hive", None))  # the hive on the Hive builder page
        self.quest_giver = "Black Bear"
        self.buy_gumdrops_var = tk.BooleanVar(value=settings.get("buy_gumdrops", False))
        self.rj_price = settings.get("rj_price", RJ_SHOP_CAP)  # what the Royal Jelly Shop charges you now
        self.ticket_price = settings.get("ticket_price", 0)  # honey per ticket at the Ticket Shop, 0 = unknown
        self.goal_var = tk.StringVar(value=goal)
        self.hotkey_var = tk.StringVar(value=settings.get("hotkey", "F8"))
        self.minimize_var = tk.BooleanVar(value=settings.get("minimize", True))
        self.mode_var = tk.StringVar(value=settings.get("mode", "whole"))  # what the scan key does
        self.steps_var = tk.StringVar(value=str(settings.get("steps", 3)))  # wheel notches per screen
        self.save_job = None
        self.saved = None  # what was written last
        self.unsaved = False  # writing it went wrong
        self.events = queue.Queue()
        self.scanning = False
        self.stop_scan = threading.Event()
        self.last_scan = None  # {"pages": [(image path, ocr json)], "detections": [...], "text": str, "note": str}
        self.hotkey_ok = False
        self.recipe_item = "Glue"
        self.recipe_qty = 1
        self.recipe_query = ""
        self.inv_rows = {}

        self.macro_init()
        self.shell_init()
        self.build_shell()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.hotkey = HotKey(lambda: self.events.put(("hotkey", None)))
        self.apply_hotkey(quiet=True)
        self.refresh_sidebar()
        self.root.after(150, self.poll_events)
        self.root.after(KEYS_AGAIN_MS, self.retry_hotkeys)
        self.navigate("Goals", record=False)
        self.watch_handed_in()
        theme.tint_title_bar(root)  # this shows the window, so it comes last

    def quests_done(self):
        """Quest counts per giver, used for goals that need 250 quests."""
        return self.quest_counts

    def plan_targets(self):
        """Goals the craft plan covers: one chosen goal, or all of them."""
        goal = self.goal_var.get()
        return [goal] if goal in self.chosen else list(self.chosen)

    def apply_hotkey(self, quiet=False, again=False):
        """Ask Windows for the scan key and the macro's keys. One that another program has leaves the others working.
        again: only for those that didn't work."""
        keys = {self.hotkey: self.hotkey_var.get(),
                **{hotkey: self.macro["keys"][name] for name, hotkey in self.macro_hotkeys.items()}}
        wanted = [hotkey for hotkey in keys if not (again and hotkey.ok)]
        for hotkey in wanted:  # all of them first: two may have changed places
            hotkey.stop()
        for hotkey in wanted:
            hotkey.start(keys[hotkey])
        self.hotkey_ok = self.hotkey.ok
        if not quiet:
            self.schedule_save()
            self.show_hotkey()
        return self.hotkey_ok

    def show_hotkey(self):
        self.refresh_sidebar()
        self.touch("Scan")
        if self.current == "Scan":
            self.refresh_page()

    def retry_hotkeys(self):
        """A key that another program had works as soon as that one is closed."""
        works = self.hotkey_ok
        try:
            if not all(hotkey.ok for hotkey in (self.hotkey, *self.macro_hotkeys.values())):
                self.apply_hotkey(quiet=True, again=True)
                self.macro_refresh()
                if self.hotkey_ok != works:
                    self.show_hotkey()
        finally:
            self.root.after(KEYS_AGAIN_MS, self.retry_hotkeys)

    def scan_countdown(self, seconds=3, whole=False):
        if self.scanning:
            return
        if self.minimize_var.get():
            self.root.iconify()
        self._countdown(seconds, whole)

    def _countdown(self, n, whole=False):
        if n > 0:
            where = " and rest the pointer on your item list" if whole else ""
            self.show_progress(f"Scanning in {n}\u2026 Switch to the game{where}.")
            self.root.after(1000, lambda: self._countdown(n - 1, whole))
        elif self.macro_no_scan():  # started while this counted down
            pass
        elif whole:
            self.start_whole_scan()
        else:
            self.start_scan(capture=True)

    def start_whole_scan(self):
        """Scroll through the inventory under the pointer, screenshot each screen, then read them all."""
        if self.scanning:
            return
        if os.name != "nt":
            messagebox.showerror("Scan didn't start", "The whole-inventory scan only works on Windows.",
                                 parent=self.root)
            return
        self.scanning = True
        self.stop_scan.clear()
        delay = 10
        if self.minimize_var.get() and self.root.state() != "iconic":
            self.root.iconify()
            delay = 400

        def report(text):
            self.events.put(("progress", text))

        def work():
            try:
                paths, reason = auto_scan(self.scroll_steps(), MAX_SCREENS, self.stop_scan, report)
                if not paths:
                    raise RuntimeError(reason + " No screenshots were taken.")
                report(f"Reading {len(paths)} screens\u2026")
                ocrs = run_ocr_many(paths, lambda done, total, stage=None: report(
                    "Reading the item counts\u2026" if stage else f"Reading screen {done} of {total}\u2026"))
                per_page = [parse_ocr(o) for o in ocrs]
                text = "\n\n".join(f"Screen {i + 1}\n{t}" for i, (_d, t) in enumerate(per_page))
                pages = [(o.get("image") or str(p), o) for o, p in zip(ocrs, paths)]
                note = f"{len(paths)} screen{'s' if len(paths) != 1 else ''}. {reason}"
                dets = [d for d, _t in per_page]
                merged = merge_pages(dets)
                if any(d["confidence"] != "high" and d["item"] != "Honey" for d in merged):
                    report("Taking a closer look at the counts it wasn't sure about\u2026")
                    recheck_counts(merged, ocrs, dets)
                self.events.put(("scan", {"pages": pages, "detections": merged, "text": text, "note": note}))
            except Exception as err:  # shown to the user
                self.events.put(("scan_error", str(err)))

        self.root.after(delay, lambda: threading.Thread(target=work, daemon=True).start())

    def scan_file(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a screenshot of your inventory",
                                          filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        if path:
            self.start_scan(image=path)

    def start_scan(self, capture=False, image=None):
        if self.scanning:
            return
        self.scanning = True
        if capture and self.minimize_var.get() and self.root.state() != "iconic":
            self.root.iconify()
            self.root.after(400, lambda: self._scan_thread(capture, image))
        else:
            self._scan_thread(capture, image)

    def _scan_thread(self, capture, image):
        self.set_status("Reading the screenshot\u2026")
        target = None
        if capture:
            SCAN_DIR.mkdir(exist_ok=True)
            target = SCAN_DIR / f"scan_{time.strftime('%Y%m%d_%H%M%S')}.png"

        def work():
            try:
                ocr = run_ocr(image=image, capture=target)
                detections, text = parse_ocr(ocr)
                if any(d["confidence"] != "high" and d["item"] != "Honey" for d in detections):
                    self.events.put(("progress", "Taking a closer look at the counts it wasn't sure about\u2026"))
                    recheck_counts(detections, [ocr], [detections])
                path = ocr.get("image") or str(target or image)
                self.events.put(("scan", {"pages": [(path, ocr)], "text": text, "note": Path(path).name,
                                          "detections": [dict(d, page=0) for d in detections]}))
            except Exception as err:  # OCR failures are shown to the user
                self.events.put(("scan_error", str(err)))

        threading.Thread(target=work, daemon=True).start()

    def poll_events(self):
        """What other threads have to say. An error in one event must not end the listening: the scan key and the
        macro's messages come this way too."""
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                self.on_event(kind, value)
            except Exception:
                self.root.report_callback_exception(*sys.exc_info())
        try:
            self.root.after(150, self.poll_events)
        except tk.TclError:
            pass  # the window was closed while it waited in a message

    def on_event(self, kind, value):
        if kind == "hotkey":
            if self.scanning:
                self.stop_scan.set()  # second press stops a whole-inventory scan
            elif self.macro_no_scan():
                pass
            elif self.mode_var.get() == "whole":
                self.root.bell()
                self.start_whole_scan()
            else:
                self.root.bell()
                self.start_scan(capture=True)
        elif kind.startswith("macro_"):
            self.macro_event(kind, value)
        elif kind == "progress":
            self.show_progress(value)
        elif kind == "scan":
            self.scanning = False
            self.last_scan = value
            self.bring_to_front()
            self.set_status(f"Scan finished: found {len(value['detections'])} "
                            f"item{'s' if len(value['detections']) != 1 else ''}.")
            self.touch("Scan")
            if self.current == "Scan":
                self.refresh_page()
            self.review(value)
        elif kind == "scan_error":
            self.scanning = False
            self.bring_to_front()
            self.set_status("The scan didn't work.")
            messagebox.showerror("Scan didn't work", "Windows couldn't read text from the screenshot. Open your "
                                 "inventory so the item names show, then scan again, or read a saved "
                                 f"screenshot file instead.\n\nDetails: {value}",
                                 parent=self.root)

    def bring_to_front(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def load(self):
        inv = dict(DEFAULT_INVENTORY)
        chosen, goal, settings = list(DEFAULT_GOALS), ALL_GOALS, {}
        quests = {"counts": {}, "done": set(), "mark": None}
        if SAVE_FILE.exists():
            try:
                saved = json.loads(SAVE_FILE.read_text(encoding="utf-8"))
                for k, v in saved.get("inventory", {}).items():
                    if k in inv:
                        inv[k] = int(v)
                if isinstance(saved.get("goals"), list):
                    chosen = [g for g in TARGETS if g in saved["goals"]]
                q = saved.get("quests") or {}
                quests["counts"] = {g: max(0, int(v)) for g, v in (q.get("counts") or {}).items() if g in COUNTERS}
                quests["done"] = {t for t in (q.get("done") or []) if isinstance(t, str)}
                mark = q.get("mark") if isinstance(q.get("mark"), dict) else {}
                if isinstance(mark.get("id"), str) and isinstance(mark.get("t"), (int, float)):
                    quests["mark"] = mark
                # older save files only had a tick for the 250 quests
                old = dict(saved.get("quests_done") or {})
                if saved.get("bucko_done"):
                    old.setdefault("Tide Popper", True)
                for g, ticked in old.items():
                    if ticked and g in QUESTS:
                        quests["counts"].setdefault(QUESTS[g][0], QUESTS_NEEDED)
                if saved.get("goal") in TARGETS:
                    goal = saved["goal"]
                settings = saved.get("settings", {}) or {}
                history = []
                for h in saved.get("history") or []:
                    try:
                        history.append({"t": float(h["t"]),
                                        "inv": {k: int(v) for k, v in h["inv"].items() if k in inv}})
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue  # skip a damaged entry, keep the rest
                settings["_history"] = history[-HISTORY_KEEP:]
                settings["_hive"] = saved.get("hive")
                if settings.get("hotkey") not in VK_KEYS:
                    settings.pop("hotkey", None)
                if settings.get("mode") not in ("whole", "one"):
                    settings.pop("mode", None)
                try:
                    settings["steps"] = min(10, max(1, int(settings.get("steps", 3))))
                except (TypeError, ValueError):
                    settings["steps"] = 3
                for key, low, high, default in (("rj_price", RJ_SHOP_START, RJ_SHOP_CAP, RJ_SHOP_CAP),
                                                ("ticket_price", 0, 10**15, 0)):
                    try:
                        settings[key] = min(high, max(low, int(settings.get(key, default))))
                    except (TypeError, ValueError):
                        settings[key] = default
            except (json.JSONDecodeError, OSError, ValueError, TypeError, AttributeError):
                kept = SAVE_FILE.with_name(f"bss_progress.damaged_{time.strftime('%Y%m%d_%H%M%S')}.json")
                try:  # the next save writes over the file: keep what is in it
                    kept.write_bytes(SAVE_FILE.read_bytes())
                    note = f" The old file is kept as {kept.name}."
                except OSError:
                    note = ""
                messagebox.showwarning("Saved numbers not loaded", "bss_progress.json couldn't be read, so the "
                                       f"starting numbers are shown.{note}")
        return inv, chosen, quests, goal, settings

    def scroll_steps(self):
        try:
            return min(10, max(1, int(self.steps_var.get())))
        except ValueError:
            return 3

    def schedule_save(self):
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.set_status("Saving\u2026")
        self.touch()
        self.save_job = self.root.after(800, self.save)

    def save(self):
        if self.save_job:
            self.root.after_cancel(self.save_job)
            self.save_job = None
        data = {"inventory": self.inv, "goals": self.chosen,
                "quests": {"counts": self.quest_counts, "done": sorted(self.quest_ticks), "mark": self.quest_mark},
                "goal": self.goal_var.get(), "history": self.history[-HISTORY_KEEP:], "hive": self.hive,
                "settings": {"hotkey": self.hotkey_var.get(), "minimize": self.minimize_var.get(),
                             "mode": self.mode_var.get(), "steps": self.scroll_steps(),
                             "buy_gumdrops": self.buy_gumdrops_var.get(), "rj_price": self.rj_price,
                             "ticket_price": self.ticket_price}}
        text = json.dumps(data, indent=2)
        if text != self.saved:  # Ctrl+S with nothing new is no reason to build every page again
            self.touch()
        try:
            SAVE_FILE.write_text(text, encoding="utf-8")
        except OSError as err:
            self.set_status(f"Couldn't save: {err}")
            self.unsaved = True
            return False
        self.saved, self.unsaved = text, False
        self.set_status(f"Saved at {time.strftime('%H:%M')}")
        return True

    def on_close(self):
        try:
            focused = self.focused()
            if focused is not None:
                focused.event_generate("<FocusOut>")  # a number still being typed counts
        except tk.TclError:
            pass
        if (self.save_job or self.unsaved) and self.save() is False and not messagebox.askokcancel(
                "Your last changes aren't saved", "bss_progress.json couldn't be written. If you close the tracker "
                "now, your last changes are lost.", icon="warning", parent=self.root):
            return
        self.macro_close()
        for hotkey in (self.hotkey, *self.macro_hotkeys.values()):
            hotkey.stop()
        self.close_window()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()
