"""The window round the pages: scrolling, going back and forward, keeping pages up to date, search, and the parts.

These tests need a window that is really on a screen, with the keyboard in it. So they run in a program of their own, on
a Windows desktop that is never shown: nothing appears over the game and no key of theirs reaches it. The pages are
simple stand-ins, so changing a page doesn't break these tests; the ones at the end open the real ones."""

import ctypes
import os
import random
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
import uuid
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from bss.tracker.data import DEFAULT_INVENTORY, RECIPES, TARGETS
from bss.ui import shell, theme, widgets
from bss.ui.shell import Shell
from bss.ui.theme import BG, CREAM, HONEY, HONEY_DIM, POLLEN, WAX, WAX_HI
from bss.ui.widgets import Bar, Btn, Card, Check, Choice, Entry, Icons, Radio, ScrollFrame, Stepper, Switch, Words
from bss.ui.widgets import clickable, hint, on_click, walk

HERE = Path(__file__).resolve().parent.parent
ALONE = "BSS_SHELL_TESTS_ALONE"
DESKTOP = []


class InAWindowNobodySees(unittest.TestCase):
    def test_everything_below(self):
        done = subprocess.run([sys.executable, "-m", "unittest", "tests.test_shell"], cwd=HERE, text=True,
                              env={**os.environ, ALONE: "1"}, capture_output=True, encoding="utf-8", errors="replace",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(done.returncode, 0, "\n" + done.stdout + done.stderr)


def load_tests(loader, tests, _pattern):
    if os.environ.get(ALONE):
        names = [n for n, x in globals().items() if isinstance(x, type) and issubclass(x, unittest.TestCase)
                 and x is not InAWindowNobodySees]
        return unittest.TestSuite(loader.loadTestsFromTestCase(globals()[n]) for n in names)
    return loader.loadTestsFromTestCase(InAWindowNobodySees)


def leave_the_desktop():
    """Go to a desktop that is never shown. Without one no test here opens a window: it would take the keyboard from
    whatever is in front."""
    if DESKTOP:
        return
    if os.name != "nt":
        raise unittest.SkipTest("needs Windows")
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.CreateDesktopW.restype = ctypes.c_void_p
    user.CreateDesktopW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
                                    ctypes.c_void_p]
    user.SetThreadDesktop.argtypes = [ctypes.c_void_p]
    desk = user.CreateDesktopW(f"bss_shell_tests_{os.getpid()}", None, None, 0, 0x10000000, None)
    if not desk or not user.SetThreadDesktop(desk):  # a window was opened here before
        raise unittest.SkipTest("run python -m unittest tests.test_shell by itself")
    DESKTOP.append(desk)


# ---------------------------------------------------------------- a window with stand-in pages

class Window(Shell):
    """The shell with pages of a few simple rows."""

    def __init__(self, root):
        self.root, self.inv = root, dict(DEFAULT_INVENTORY)
        self.icons = Icons(root)
        self.hotkey_var, self.hotkey_ok = tk.StringVar(master=root, value="F8"), True
        self.rows, self.tall = 24, 100
        self.fresh()
        root.configure(bg=BG)
        root.minsize(1020, 640)
        self.shell_init()
        self.build_shell()
        self.navigate("Goals", record=False)

    def wait_for_quiet(self):
        if self.ahead:
            super().wait_for_quiet()

    def fresh(self):
        self.ahead = False  # whether pages are built ahead by themselves; most tests say when
        self.chosen = ["Gummy Boots", "Tide Popper"]
        self.SECTIONS = {}
        self.numbers = {i: i for i in range(self.rows)}
        self.built, self.opened, self.arrived, self.saves, self.broken = [], [], [], 0, set()

    def start_again(self):
        """As if the program had just been opened."""
        self.fresh()
        if self.quiet_job:
            self.root.after_cancel(self.quiet_job)
            self.quiet_job = None
        self.palette.close()
        self.hide_toast()
        for page in list(self.pages):
            self.drop_page(page)
        self.state = self.current = self.wheel_on = None
        self.last_input = ScrollFrame.moved = 0.0
        for kept in (self.back_stack, self.fwd_stack, self.recent, self.stale, self.failed, self.anchors):
            kept.clear()
        self.set_status("")
        self.refresh_sidebar()
        self.navigate("Goals", record=False)

    def quests_done(self):
        return {}

    def save(self):
        self.saves += 1

    def row(self, parent, text):
        f = tk.Canvas(parent, bg=BG, height=self.tall, highlightthickness=0)
        f.create_text(4, 20, text=text, fill=CREAM, anchor="w")
        f.pack(fill="x")
        f.pack_propagate(False)
        return f

    def column(self, page, name, n):
        self.built.append(name)
        wrap = self.page_area(page)
        rows = []
        for i in range(n):
            if i == n // 2 and name in self.broken:
                raise RuntimeError(f"{name} is broken")
            rows.append(self.row(wrap, f"{name} {i}"))
        for i in range(0, n, 5):
            self.anchor(name, f"{name} {i}", rows[i])
        if rows:
            self.anchor(name, "last", rows[-1])
        return wrap, rows

    def build_goals(self, page):
        self.column(page, "Goals", self.rows)

    def build_inventory(self, page):
        """A number in every row, saved when its box is left."""
        tools = self.page_tools(page)
        self.search_inventory = self.search_box(tools, lambda text: self.filtered.append(text), "Filter items")
        self.filtered = []
        self.search_inventory.pack(side="left")
        _wrap, rows = self.column(page, "Inventory", self.rows)
        self.boxes = []
        for i, row in enumerate(rows):
            e = Entry(row, 10)
            e.insert(0, str(self.numbers[i]))
            e.bind("<FocusOut>", lambda ev, i=i, e=e: self.typed(i, e))
            e.pack(side="right")
            self.boxes.append(e)

    def typed(self, i, e):
        if e.get().isdigit() and int(e.get()) != self.numbers[i]:
            self.numbers[i] = int(e.get())
            self.touch()

    def build_quests(self, page):
        self.built.append("Quests")
        side, detail = self.page_split(page)
        self.givers = [Btn(side, f"Giver {i}", lambda i=i: self.navigate("Quests", f"Giver {i}")) for i in range(30)]
        for b in self.givers:
            b.pack(fill="x", pady=2)
        self.detail = [self.row(detail, f"Quest {i}") for i in range(15)]

    def build_craft_plan(self, page):
        """A page with a list that scrolls on its own, and all the numbers in one line."""
        wrap, rows = self.column(page, "Craft plan", self.rows)
        self.sum_label = tk.Label(rows[0], text=str(sum(self.numbers.values())), bg=BG)
        self.sum_label.pack()
        self.box = ScrollFrame(rows[2])
        rows[2].configure(height=200)
        self.box.pack(fill="both", expand=True)
        self.inner_rows = [self.row(self.box.inner, f"in {i}") for i in range(10)]

    def build_recipes(self, page):
        self.column(page, "Recipes", 12)

    def open_recipes(self, item, built):
        self.opened.append((item, built))

    def arrive_recipes(self, item):
        self.arrived.append(item)

    def build_scan(self, page):
        self.column(page, "Scan", 2)

    def build_hive_builder(self, page):
        self.column(page, "Hive builder", self.rows)

    def build_macro(self, page):
        _wrap, rows = self.column(page, "Macro", self.rows)
        self.picked = []
        self.choice = Choice(rows[1], ["Rose", "Clover", "Pepper"], "Clover", self.picked.append)
        self.choice.pack(side="right")
        self.spin = tk.Spinbox(rows[2], from_=1, to=9)
        self.spin.pack(side="right")
        self.log = tk.Text(rows[3], height=3)
        self.log.insert("1.0", "\n".join(map(str, range(12))))
        self.log.pack(side="right")


class Clock:
    """A time.perf_counter that stands still until it is told to go on."""

    def __init__(self):
        self.now = 1000.0

    def perf_counter(self):
        return self.now


class Case(unittest.TestCase):
    """One window for all tests of a class. It stands beside the screen, where drawing takes no time."""

    SIZE, PLACE = "1320x860", "+5000+0"
    root = app = None

    @classmethod
    def setUpClass(cls):
        leave_the_desktop()
        cls.errors = []
        cls.addClassCleanup(cls.close)

    @classmethod
    def close(cls):
        if cls.root is not None:
            for job in cls.root.tk.splitlist(cls.root.tk.call("after", "info")):
                cls.root.tk.call("after", "cancel", job)
            cls.root.destroy()
            cls.root = cls.app = None
        ScrollFrame._painting = None

    def setUp(self):
        self.errors.clear()
        if self.root is None:
            type(self).root = root = tk.Tk()
            theme.setup_fonts(root)
            root.report_callback_exception = lambda kind, e, trace: self.errors.append(e)
            root.tk.createcommand("told", lambda *words: self.errors.append(words))  # a timer of a widget that is gone
            root.tk.call("interp", "bgerror", "", "told")
        self.size(self.SIZE)
        self.start()
        self.root.deiconify()
        self.root.focus_force()
        self.root.update()

    def start(self):
        if self.app is None:
            type(self).app = Window(self.root)
        else:
            self.app.start_again()

    def tearDown(self):
        if self.root is not None:
            self.root.update()
        self.assertEqual(self.errors, [])

    def size(self, size):
        self.root.geometry(size + self.PLACE)
        self.root.update()

    # ---- doing things

    def wait(self, true, what="", seconds=20):
        end = time.perf_counter() + seconds
        while not true():
            self.root.update()
            time.sleep(0.002)
            self.assertLess(time.perf_counter(), end, f"waited too long {what}")
        self.root.update()

    def rest(self):
        """Until nothing glides any more."""
        def still():
            return not any(isinstance(w, ScrollFrame) and (w._anim or w._flush_job) for w in walk(self.root))
        self.root.update()
        self.wait(still, "for scrolling to end")

    def wheel(self, w, delta=-120):
        w.event_generate("<MouseWheel>", delta=delta, rootx=w.winfo_rootx() + 3, rooty=w.winfo_rooty() + 3)

    def key(self, name, w=None):
        (w or self.root).event_generate(name)

    def click(self, w, x=3, y=3):
        w.event_generate("<Button-1>", x=x, y=y)
        w.event_generate("<ButtonRelease-1>", x=x, y=y)
        self.root.update()

    def page(self, name=None):
        return self.app.pages[name or self.app.current]

    def offset(self, name=None):
        return self.page(name).scroll.offset

    def go(self, *to):
        self.app.navigate(*to)
        self.root.update()

    def clock(self):
        """Stops the time for the wheel's turns, so that a slow computer makes no difference."""
        clock = Clock()
        p = mock.patch.object(shell, "time", clock)
        p.start()
        self.addCleanup(p.stop)
        return clock

    def in_view(self, area, w):
        top = area.place_of(w) - area.offset
        return top >= 0 and top + w.winfo_height() <= area.view.winfo_height()


# ---------------------------------------------------------------- scrolling

class Scrolling(Case):
    def test_notches_go_to_the_very_spot(self):
        sf = self.page().scroll
        for notches in (1, 3, 1):
            at = sf.at()
            for _ in range(notches):
                self.wheel(sf.inner)
            self.assertEqual(sf.at(), at + notches * sf.NOTCH)
            self.rest()
            self.assertEqual(sf.offset, at + notches * sf.NOTCH)
            self.assertEqual(sf.inner.winfo_y(), -sf.offset)

    def test_ends(self):
        sf = self.page().scroll
        self.wheel(sf.inner, 120)
        self.assertIsNone(sf._anim)
        self.wheel(sf.inner, -120 * 90)
        self.rest()
        self.assertEqual(sf.offset, sf.limit())
        self.assertGreater(sf.limit(), 500)
        self.wheel(sf.inner, -120)
        self.assertIsNone(sf._anim)

    def test_turning_back_goes_from_where_it_is(self):
        sf = self.page().scroll
        self.wheel(sf.inner, -120 * 12)
        self.root.update()
        here = sf.offset
        self.wheel(sf.inner, 120)
        self.assertLessEqual(sf.target, max(0, here - 99))
        self.rest()
        self.assertEqual(sf.offset, max(0, round(here - 100)))

    def test_trackpad(self):
        sf = self.page().scroll
        for delta in (-7, -30, -53, -30):
            self.wheel(sf.inner, delta)
        self.rest()
        self.assertAlmostEqual(sf.offset, 100, delta=1)
        self.wheel(sf.inner, -30)
        self.wheel(sf.inner, -120)  # among small amounts a round one is no notch: no gliding
        self.assertIsNone(sf._anim)
        self.rest()
        self.assertAlmostEqual(sf.offset, 225, delta=1)
        for _ in range(30):
            self.wheel(sf.inner, 45)
        self.rest()
        self.assertEqual(sf.offset, 0)
        for _ in range(400):
            self.wheel(sf.inner, -95)
        self.assertEqual(sf.at(), sf.limit())
        self.rest()
        self.assertEqual(sf.offset, sf.limit())

    def test_the_list_first_then_the_page_but_not_in_one_turn(self):
        clock = self.clock()
        self.go("Craft plan")
        box, page, row = self.app.box, self.page().scroll, self.app.inner_rows[0]
        self.wheel(row)
        self.rest()
        self.assertEqual((box.offset, page.offset), (100, 0))
        for _ in range(20):  # one long turn, far past the end of the list
            clock.now += 0.1
            self.wheel(row)
            self.rest()
        self.assertEqual((box.offset, page.offset), (box.limit(), 0))
        clock.now += 0.26
        self.wheel(row)
        self.rest()
        self.assertEqual((box.offset, page.offset), (box.limit(), 100))
        clock.now += 0.1
        self.wheel(row, 120)  # the turn belongs to the page now, also the other way
        self.rest()
        self.assertEqual((box.offset, page.offset), (box.limit(), 0))
        clock.now += 1
        self.wheel(row, 120)
        self.rest()
        self.assertEqual((box.offset, page.offset), (box.limit() - 100, 0))

    def test_a_trackpad_in_the_list(self):
        clock = self.clock()
        self.go("Craft plan")
        box, page, row = self.app.box, self.page().scroll, self.app.inner_rows[0]
        for _ in range(60):
            clock.now += 0.016
            self.wheel(row, -31)
        self.rest()
        self.assertEqual((box.offset, page.offset), (box.limit(), 0))
        clock.now += 0.3
        self.wheel(row, -31)
        self.rest()
        self.assertAlmostEqual(page.offset, 31 * 100 / 120, delta=1)

    def test_beside_the_page_it_scrolls_the_page(self):
        sf = self.page().scroll
        for w in (self.app.topbar, self.app.nav["Quests"], self.app.crumbs, self.app.status, self.app.side_box):
            self.wheel(w)
            self.rest()
            self.assertEqual(sf.offset, 100, w)
            sf.jump(0)

    def test_the_list_beside_the_page(self):
        self.go("Quests")
        side, page = self.page().side, self.page().scroll
        self.wheel(self.app.givers[2])
        self.rest()
        self.assertEqual((side.offset, page.offset), (100, 0))
        side.jump(0)
        self.wheel(side.master.master.back)  # the edge of the card it is on
        self.rest()
        self.assertEqual((side.offset, page.offset), (100, 0))
        for b in self.app.givers[4:]:
            b.destroy()
        self.root.update()
        self.assertEqual((side.limit(), side.offset), (0, 0))
        time.sleep(shell.TURN)
        self.wheel(self.app.givers[2])  # everything in the list shows: the page scrolls
        self.rest()
        self.assertEqual((side.offset, page.offset), (0, 100))

    def test_real_wheel_and_side_buttons(self):
        """As Windows sends them: to what is under the pointer, so the window has to be on the screen."""
        self.PLACE = "+0+0"
        self.size(self.SIZE)
        user = ctypes.WinDLL("user32")
        user.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        sf = self.page().scroll
        x, y = sf.inner.winfo_rootx() + 50, sf.inner.winfo_rooty() + 50
        user.SendMessageW(sf.inner.winfo_id(), 0x020A, (-240 & 0xffff) << 16, y << 16 | x)
        self.rest()
        self.assertEqual(sf.offset, 200)

        def side_button(which, key):
            state = (ctypes.c_ubyte * 256)()
            for message, down in ((0x020B, 0x80), (0x020C, 0)):
                user.GetKeyboardState(state)
                state[key] = down
                user.SetKeyboardState(state)
                user.SendMessageW(self.root.winfo_children()[1].winfo_id(), message, which << 16, 50 << 16 | 50)
            self.root.update()
        self.go("Scan")
        side_button(1, 5)
        self.assertEqual((self.app.state, self.offset()), (("Goals", None), 200))
        side_button(2, 6)
        self.assertEqual(self.app.state, ("Scan", None))

    def test_a_drop_down_never_changes(self):
        self.go("Macro")
        c, sf = self.app.choice, self.page().scroll
        c.focus_set()
        self.root.update()
        for delta in (-120, 120, -120):
            self.wheel(c, delta)
            self.rest()
        self.assertEqual((c.get(), self.app.picked, sf.offset), ("Clover", [], 100))
        sf.jump(0)
        c.open()
        self.root.update()
        self.assertTrue(self.app.grabbed())
        self.wheel(c)
        self.wheel(sf.inner)
        c.listing.canvas.event_generate("<MouseWheel>", delta=-120)
        self.rest()
        self.assertEqual((c.get(), self.app.picked, sf.offset), ("Clover", [], 0))
        c.close()
        self.root.update()
        self.assertFalse(self.app.grabbed())

    def test_a_text_scrolls_itself_first(self):
        clock = self.clock()
        self.go("Macro")
        log, sf = self.app.log, self.page().scroll
        self.wheel(log)
        self.rest()
        self.assertGreater(log.yview()[0], 0)
        for _ in range(5):
            clock.now += 0.1
            self.wheel(log)
        self.rest()
        self.assertEqual((log.yview()[1], sf.offset), (1, 0))
        clock.now += 1
        self.wheel(log)
        self.rest()
        self.assertEqual(sf.offset, 100)

    def test_a_dialog_keeps_the_wheel_and_the_keys(self):
        page = self.page().scroll
        d = tk.Toplevel(self.root, bg=BG)
        d.geometry("500x400+100+100")
        head = tk.Label(d, text="Head", bg=BG)
        head.pack()
        sf = ScrollFrame(d)
        sf.pack(fill="both", expand=True)
        for i in range(30):
            self.app.row(sf.inner, str(i))
        d.grab_set()
        d.focus_force()
        self.root.update()
        self.wheel(page.inner)
        self.rest()
        self.assertEqual((sf.offset, page.offset), (0, 0))
        self.wheel(sf.inner)
        self.rest()
        self.wheel(head)
        self.rest()
        self.assertEqual((sf.offset, page.offset), (200, 0))
        self.key("<End>", d)
        self.rest()
        self.assertEqual((sf.offset, page.offset), (sf.limit(), 0))
        before = self.app.state
        for keys in ("<Control-Key-2>", "<Control-k>", "<Alt-Left>", "<Control-f>"):
            self.key(keys, d)
        self.root.update()
        self.assertEqual((self.app.state, self.app.palette.is_open), (before, False))
        d.destroy()
        self.root.update()
        self.root.focus_force()
        self.key("<Control-Key-2>")
        self.root.update()
        self.assertEqual(self.app.current, "Inventory")

    def test_no_empty_space_below(self):
        sf = self.page().scroll
        sf.jump(10 ** 6)
        self.assertEqual(sf.offset, sf.limit())
        rows = sf.inner.winfo_children()[0].winfo_children()
        for w in rows[5:]:
            w.destroy()
        self.root.update()
        self.assertEqual((sf.offset, sf.limit(), sf.inner.winfo_y()), (0, 0, 0))

    def test_no_empty_space_when_the_window_grows(self):
        sf = self.page().scroll
        self.size("1100x650")
        self.root.update()
        sf.jump(10 ** 6)
        for size in ("1100x800", "1100x980", "1500x1000"):
            self.size(size)
            self.root.update()
            self.assertEqual(sf.offset, sf.limit(), size)
            self.assertEqual(sf.inner.winfo_y() + sf.inner.winfo_height(), sf.view.winfo_height())

    def test_a_page_can_watch_the_sizes_itself(self):
        """bind without add="+" on the parts of an area must not take its own watching away."""
        sf = self.page().scroll
        seen = []
        sf.view.bind("<Configure>", seen.append)
        sf.inner.bind("<Configure>", seen.append)
        sf.jump(10 ** 6)
        for w in sf.inner.winfo_children()[0].winfo_children()[15:]:
            w.destroy()
        self.root.update()
        self.assertTrue(seen)
        self.assertEqual(sf.offset, sf.limit())

    def test_shorter_while_it_glides(self):
        sf = self.page().scroll
        sf.to_end(1)
        self.root.update()
        for w in sf.inner.winfo_children()[0].winfo_children()[12:]:
            w.destroy()
        self.rest()
        self.assertEqual(sf.offset, sf.limit())

    # ---- the bar

    def test_bar(self):
        sf = self.page().scroll
        bar, tall = sf.bar, sf.view.winfo_height()
        top, end, _room = bar._thumb()
        self.assertEqual(top, 0)
        self.assertAlmostEqual(end - top, tall * tall / sf.inner.winfo_height(), delta=1)
        self.assertTrue(bar.find_all())
        bar.event_generate("<Button-1>", x=7, y=tall - 4)  # beside the thumb: a page
        self.rest()
        self.assertAlmostEqual(sf.offset, tall * 0.88, delta=1)
        bar.event_generate("<ButtonRelease-1>", x=7, y=tall - 4)
        top, end, room = bar._thumb()
        grab = (top + end) / 2
        bar.event_generate("<Button-1>", x=7, y=int(grab))
        for y in range(int(grab), int(grab) + 41, 8):
            bar.event_generate("<B1-Motion>", x=7, y=y)
        self.rest()
        self.assertAlmostEqual(bar._thumb()[0], top + 40, delta=2)
        self.assertAlmostEqual(sf.offset, (top + 40) / room * sf.limit(), delta=4)
        bar.event_generate("<B1-Motion>", x=7, y=5000)
        self.rest()
        self.assertEqual(sf.offset, sf.limit())
        bar.event_generate("<B1-Motion>", x=7, y=-5000)
        self.rest()
        self.assertEqual(sf.offset, 0)
        bar.event_generate("<ButtonRelease-1>", x=7, y=0)
        self.assertIsNone(bar.grab)

    def test_no_bar_when_everything_shows(self):
        self.go("Scan")
        sf = self.page().scroll
        self.assertEqual(sf.limit(), 0)
        self.assertFalse(sf.bar.find_all())
        sf.bar.event_generate("<Button-1>", x=7, y=300)
        sf.bar.event_generate("<B1-Motion>", x=7, y=400)
        self.wheel(sf.inner)
        self.key("<End>")
        self.rest()
        self.assertEqual(sf.offset, 0)

    def test_a_drag_stops_the_glide(self):
        sf = self.page().scroll
        sf.to_end(1)
        self.root.update()
        top = sf.bar._thumb()[0]
        sf.bar.event_generate("<Button-1>", x=7, y=int(top) + 5)
        sf.bar.event_generate("<B1-Motion>", x=7, y=5)
        self.rest()
        self.assertLess(sf.offset, 10)

    # ---- keys

    def test_keys_without_a_click_first(self):
        sf = self.page().scroll
        tall = sf.view.winfo_height()
        for key, offset in (("<Next>", tall * 0.88), ("<Prior>", 0), ("<Down>", 60), ("<Down>", 120), ("<Up>", 60),
                            ("<End>", sf.limit()), ("<Home>", 0), ("<Up>", 0)):
            self.key(key)
            self.rest()
            self.assertAlmostEqual(sf.offset, offset, delta=1, msg=key)

    def test_keys_after_using_the_window(self):
        """After a click in the sidebar, on a button, or next to a text box, the arrow keys still scroll."""
        self.click(self.app.nav["Inventory"])
        self.assertEqual(self.app.current, "Inventory")
        self.key("<Down>")
        self.rest()
        self.assertEqual(self.offset(), 60)
        self.click(self.app.boxes[3])
        self.assertIs(self.app.focused(), self.app.boxes[3])
        self.key("<Down>")
        self.key("<Home>")
        self.rest()
        self.assertEqual(self.offset(), 60)  # in a text box they are for the text
        self.key("<Next>")
        self.rest()
        self.assertGreater(self.offset(), 300)
        self.click(self.page().scroll.inner)
        self.key("<Home>")
        self.rest()
        self.assertEqual(self.offset(), 0)

    def test_keys_in_a_drop_down_and_a_spinbox(self):
        self.go("Macro")
        for w in (self.app.choice, self.app.spin):
            w.focus_set()
            self.root.update()
            self.key("<Up>")
            self.key("<End>")
            self.rest()
            if w is self.app.spin:  # there it goes to the end of the number
                self.assertEqual(self.offset(), 0, w)
            self.page().scroll.jump(0)
            self.key("<Next>")
            self.rest()
            self.assertGreater(self.offset(), 300, w)
            self.page().scroll.jump(0)

    def test_keys_in_a_list_scroll_the_list(self):
        self.go("Quests")
        self.app.givers[1].focus_set()
        self.root.update()
        self.key("<End>")
        self.rest()
        self.assertEqual((self.page().side.offset, self.offset()), (self.page().side.limit(), 0))

    def test_tab_brings_things_into_view(self):
        self.go("Inventory")
        sf, boxes = self.page().scroll, self.app.boxes
        boxes[0].focus_set()
        self.root.update()
        for i in range(1, 24):
            self.root.tk.call("event", "generate", self.root.focus_get(), "<<NextWindow>>")
            self.rest()
            self.assertIs(self.app.focused(), boxes[i])
            self.assertTrue(self.in_view(sf, boxes[i]), i)
        self.assertGreater(sf.offset, 1000)
        for i in range(22, -1, -1):
            self.root.tk.call("event", "generate", self.root.focus_get(), "<<PrevWindow>>")
            self.rest()
            self.assertIs(self.app.focused(), boxes[i])
            self.assertTrue(self.in_view(sf, boxes[i]), i)

    def test_tab_in_a_list_on_a_page(self):
        """Both the list and the page move, and end with the button in view in both."""
        self.go("Craft plan")
        b = Btn(self.app.inner_rows[8], "Here", lambda: None)
        b.pack(side="right")
        self.size("1100x640")
        self.root.update()
        sf, box = self.page().scroll, self.app.box
        sf.jump(sf.limit())
        b.focus_set()
        self.root.update()
        self.app.see_focus()
        self.rest()
        self.assertTrue(self.in_view(box, b))
        self.assertTrue(self.in_view(sf, b))

    def test_one_row_of_a_tall_drawing(self):
        self.go("Scan")
        sf = self.page().scroll
        c = tk.Canvas(sf.inner, height=4000, bg=BG)
        c.pack(fill="x")
        self.root.update()
        sf.jump(1500)
        sf.see(c)
        self.rest()
        self.assertEqual(sf.offset, 1500)  # part of it is in view already
        c.focus_part = lambda: (3000, 3040)
        sf.see(c)
        self.rest()
        at = sf.place_of(c) + 3000 - sf.offset
        self.assertTrue(0 < at < sf.view.winfo_height() - 40)

    # ---- things that happen while it glides

    def test_the_page_goes_away_while_it_glides(self):
        sf = self.page().scroll
        self.wheel(sf.inner, -120 * 10)
        self.root.update()
        self.assertTrue(sf._anim)
        self.app.navigate("Scan")
        self.assertIsNone(sf._anim)
        self.root.update()
        self.assertEqual(sf.offset, 1000)  # it is where it was going
        self.app.go_back()
        self.root.update()
        self.assertEqual(self.offset(), 1000)

    def test_the_page_is_built_anew_while_it_glides(self):
        sf = self.page().scroll
        for how in ("wheel", "trackpad", "drag"):
            sf = self.page().scroll
            sf.jump(0)
            if how == "wheel":
                self.wheel(sf.inner, -120 * 6)
            elif how == "trackpad":
                self.wheel(sf.inner, -719)
            else:
                sf._bar("moveto", 600 / sf.limit())
            self.app.refresh_page()
            self.assertIsNot(self.page().scroll, sf)
            self.rest()
            time.sleep(0.05)
            self.root.update()
            self.assertAlmostEqual(self.offset(), 600, delta=1, msg=how)

    def test_a_click_while_it_draws(self):
        """update() while a frame is drawn runs whatever is waiting: opening a page, closing the window."""
        sf = self.page().scroll
        self.wheel(sf.inner, -120 * 10)
        self.root.after(0, lambda: self.app.navigate("Quests", "Giver 3"))
        self.root.after(1, lambda: self.app.refresh_page())
        self.root.after(2, lambda: self.app.navigate("Goals", "Goals 15"))
        self.root.after(30, lambda: self.wheel(self.page().scroll.inner, 120))
        self.wait(lambda: self.app.state == ("Goals", "Goals 15"))
        self.rest()
        self.assertIsNone(ScrollFrame._painting)
        self.assertEqual([p for p, f in self.app.pages.items() if f.winfo_ismapped()], ["Goals"])
        self.wheel(self.page().scroll.inner, -120 * 10)
        root, type(self).root = self.root, None  # the next test opens a new window
        root.after(5, self.app.close_window)
        type(self).app = None
        for _ in range(60):
            root.update()
            time.sleep(0.002)
        self.assertRaises(tk.TclError, root.winfo_exists)
        self.assertIsNone(ScrollFrame._painting)

    def test_a_dialog_opened_while_it_draws(self):
        """It waits inside the drawing of a frame; what is in it scrolls all the same."""
        d = tk.Toplevel(self.root)
        sf = ScrollFrame(d)
        sf.pack(fill="both", expand=True)
        for i in range(30):
            self.app.row(sf.inner, str(i))
        self.root.update()
        done = tk.BooleanVar(self.root, False)

        def stuck():
            self.assertIsNotNone(ScrollFrame._painting)
            ScrollFrame._painting -= 2  # for a while
            sf.to_end(1)
            self.root.after(700, lambda: done.set(True))
            self.root.wait_variable(done)
        self.wheel(self.page().scroll.inner, -120 * 10)
        self.root.after(0, stuck)
        self.wait(done.get)
        self.rest()
        self.assertEqual(sf.offset, sf.limit())
        self.assertEqual(self.offset(), 1000)
        d.destroy()

    def test_a_hidden_window(self):
        """The macro page's tests never show theirs."""
        self.root.withdraw()
        self.root.update()
        sf = self.page().scroll
        sf.glide(300)
        self.rest()
        self.assertEqual(sf.offset, 300)


# ---------------------------------------------------------------- going places

class GoingPlaces(Case):
    def test_back_and_forward_bring_you_to_the_same_spot(self):
        self.page().scroll.jump(700)
        self.go("Inventory")
        self.page().scroll.jump(900)
        self.go("Recipes", "Glue")
        self.page().scroll.jump(40)
        self.go("Recipes", "Honey")
        self.assertEqual(self.app.arrived, ["Glue", "Honey"])
        for state, offset in ((("Recipes", "Glue"), 40), (("Inventory", None), 900), (("Goals", None), 700)):
            self.key("<Alt-Left>")
            self.root.update()
            self.assertEqual((self.app.state, self.offset()), (state, offset))
        self.assertFalse(self.app.back_btn.enabled)
        self.key("<Alt-Left>")
        for state, offset in ((("Inventory", None), 900), (("Recipes", "Glue"), 40), (("Recipes", "Honey"), 40)):
            self.key("<Alt-Right>")
            self.root.update()
            self.assertEqual((self.app.state, self.offset()), (state, offset))
        self.assertFalse(self.app.fwd_btn.enabled)
        self.app.go_back()
        self.go("Scan")
        self.assertEqual(self.app.fwd_stack, [])

    def test_the_same_place_again_is_no_step(self):
        for _ in range(3):
            self.go("Inventory")
        self.assertEqual(len(self.app.back_stack), 1)

    def test_not_more_steps_than_anyone_needs(self):
        with mock.patch.object(self.app, "_open", return_value=None):
            for i in range(200):
                self.app.navigate("Recipes", str(i))
        self.assertEqual(len(self.app.back_stack), 60)

    def test_back_to_a_page_that_was_built_anew(self):
        """Also ahead of time, while it was hidden and had no size; and back may lead to another spot than the last."""
        app = self.app
        self.page().scroll.jump(500)
        self.go("Scan")
        self.go("Goals")
        self.assertEqual(self.offset(), 500)  # where you left it
        self.page().scroll.jump(1200)
        self.go("Scan")
        for ahead in (False, True):
            app.touch()
            old = self.page("Goals")
            if ahead:
                self.build_ahead()
                self.assertIsNot(self.page("Goals"), old)
                self.assertFalse(app.stale)
            app.go_back()
            self.root.update()
            self.assertEqual((app.current, self.offset()), ("Goals", 1200))
            app.go_back()  # Scan
            app.touch("Goals")
            if ahead:
                self.build_ahead()
            app.go_back()
            self.root.update()
            time.sleep(0.05)
            self.root.update()
            self.assertEqual(self.offset(), 500, f"built ahead: {ahead}")
            app.go_forward()
            app.go_forward()
            app.go_forward()
            self.root.update()
            self.assertEqual(app.current, "Scan")

    def build_ahead(self):
        """What happens when nothing happens for a while."""
        for _ in range(20):
            if self.app.quiet_job:
                self.root.after_cancel(self.app.quiet_job)
            self.app.last_input = ScrollFrame.moved = 0
            self.app._when_quiet()
            if not self.app.quiet_job:
                break
        self.assertIsNone(self.app.quiet_job)

    def test_a_page_built_ahead_shows_where_it_was_only_once(self):
        self.page().scroll.jump(800)
        self.go("Scan")
        self.app.touch()
        self.build_ahead()
        self.app.touch()  # out of date again before anyone saw it
        self.build_ahead()
        self.go("Goals")
        self.assertEqual(self.offset(), 800)
        self.page().scroll.jump(100)
        self.go("Scan")
        self.go("Goals")
        self.assertEqual(self.offset(), 100)

    def test_the_list_beside_the_page_stays_too(self):
        self.go("Quests")
        self.page().side.jump(300)
        self.page().scroll.jump(200)
        self.app.refresh_page()
        self.root.update()
        self.assertEqual((self.page().side.offset, self.offset()), (300, 200))

    def test_sections(self):
        """Whether the page is there, not built yet, built ahead or out of date; also one near the bottom."""
        app = self.app

        def check(section):
            self.go("Inventory", section)
            self.root.update()
            sf, w = self.page().scroll, app.anchors["Inventory"][section]
            top = sf.place_of(w) - sf.offset
            if section == "last":
                self.assertEqual(sf.offset, sf.limit())
            else:
                self.assertAlmostEqual(top, 20, delta=1)
            self.assertTrue(self.in_view(sf, w))
        check("Inventory 15")
        check("last")
        check("Inventory 10")
        app.navigate("Scan")
        app.touch()
        check("Inventory 15")
        app.navigate("Scan")
        app.touch()
        self.build_ahead()
        check("Inventory 10")
        self.go("Inventory", "no such section")
        self.assertEqual(app.state, ("Inventory", "no such section"))

    def test_numbers_are_never_old(self):
        """Type a number on one page, open another: it counts, although the box was never left."""
        app = self.app
        self.go("Craft plan")
        before = int(app.sum_label["text"])
        self.go("Inventory")
        self.click(app.boxes[2])
        app.boxes[2].delete(0, "end")
        app.boxes[2].insert(0, "102")
        self.click(app.nav["Craft plan"])
        self.assertEqual(int(app.sum_label["text"]), before + 100)
        self.go("Inventory")
        self.click(app.boxes[2])
        app.boxes[2].insert("end", "0")
        self.key("<Control-Key-4>", app.boxes[2])
        self.root.update()
        self.assertEqual(int(app.sum_label["text"]), before + 1018)

    def test_no_typing_on_a_hidden_page(self):
        app = self.app
        self.go("Inventory")
        app.boxes[2].focus_set()
        self.root.update()
        self.go("Scan")
        self.assertIs(app.focused(), self.root)
        self.root.event_generate("<Key-7>")
        self.root.update()
        self.assertEqual(app.numbers[2], 2)

    def test_only_what_changed_is_built_again(self):
        app = self.app
        self.go("Inventory")
        self.go("Goals")
        self.go("Inventory")
        self.assertEqual(app.built, ["Goals", "Inventory"])
        app.touch("Goals")
        self.go("Goals")
        self.go("Inventory")
        self.assertEqual(app.built, ["Goals", "Inventory", "Goals"])

    def test_the_page_you_are_on_goes_to_its_top(self):
        self.page().scroll.jump(500)
        self.click(self.app.nav["Goals"])
        self.rest()
        self.assertEqual((self.offset(), self.app.back_stack), (0, []))

    def test_a_page_asked_for_while_another_opens(self):
        """Laying a page out runs what is waiting; two pages must never be on screen at once."""
        app = self.app
        self.page().scroll.jump(300)
        app.touch("Goals")
        self.root.after_idle(lambda: app.navigate("Recipes", "Glue"))
        self.root.after_idle(lambda: app.refresh_page())
        app.navigate("Quests")
        app.navigate("Goals")
        self.root.after_idle(lambda: app.navigate("Scan"))
        app.refresh_page()
        self.root.update()
        self.assertEqual([p for p, f in app.pages.items() if f.winfo_ismapped()], [app.current])
        self.assertEqual(app.state[0], app.current)
        self.assertEqual(app.current, "Scan")
        self.assertFalse(app.going)

    # ---- the keyboard stays where it was

    def test_a_page_built_anew_keeps_the_keyboard(self):
        app = self.app
        self.go("Inventory")
        box = app.boxes[4]
        box.focus_set()
        box.delete(0, "end")
        box.insert(0, "123")
        box.icursor(1)
        self.root.update()
        app.refresh_page()
        self.root.update()
        self.assertIsNot(app.boxes[4], box)
        self.assertIs(app.focused(), app.boxes[4])
        self.assertEqual((app.boxes[4].get(), app.boxes[4].index("insert")), ("123", 1))
        app.search_inventory.focus_set()
        self.root.update()
        app.search_inventory.insert(0, "Wax")
        app.refresh_page()
        self.root.update()
        self.assertIs(app.focused(), app.search_inventory)
        self.assertEqual((app.search_inventory.text(), app.filtered), ("Wax", ["wax"]))

    def test_ctrl_f(self):
        self.go("Inventory")
        self.key("<Control-f>")
        self.root.update()
        self.assertIs(self.app.focused(), self.app.search_inventory)
        self.go("Scan")
        self.key("<Control-f>")
        self.root.update()
        self.assertTrue(self.app.palette.is_open)

    def test_ctrl_s_counts_what_is_typed(self):
        self.go("Inventory")
        self.app.boxes[1].focus_set()
        self.root.update()
        self.app.boxes[1].insert("end", "5")
        self.key("<Control-s>")
        self.assertEqual((self.app.numbers[1], self.app.saves), (15, 1))
        self.assertIs(self.app.focused(), self.app.boxes[1])
        self.key("<Control-S>")
        self.assertEqual(self.app.saves, 2)

    # ---- things going wrong

    def test_a_page_that_cannot_be_built(self):
        app = self.app
        app.broken = {"Inventory"}
        with self.assertRaisesRegex(RuntimeError, "Inventory is broken"):
            app.navigate("Inventory")
        self.root.update()
        self.assertEqual([p for p, f in app.pages.items() if f.winfo_ismapped()], ["Inventory"])
        words = [str(w["text"]) for w in walk(self.page()) if "text" in w.keys()]
        self.assertIn("Try again", words)
        self.assertFalse([w for w in words if w.startswith("Inventory 1")])  # not half a page
        self.assertEqual(app.toolbar.winfo_children(), [])
        self.assertEqual(len(app.content.winfo_children()), 2)
        self.go("Scan")
        app.broken = set()
        self.key("<Alt-Left>")
        self.root.update()
        self.assertEqual(len(app.boxes), 24)
        app.broken = {"Inventory"}
        self.assertRaises(RuntimeError, app.refresh_page)
        self.root.update()
        app.broken = set()
        again = next(w for w in walk(self.page()) if isinstance(w, Btn) and w["text"] == "Try again")
        self.click(again)
        self.assertEqual(len([w for w in walk(self.page()) if isinstance(w, Entry)]), 24)

    def test_errors_in_the_steps_round_a_page(self):
        app = self.app
        for name in ("open_recipes", "arrive_recipes"):
            with mock.patch.object(app, name, side_effect=ValueError(name)):
                with self.assertRaisesRegex(ValueError, name):
                    app.navigate("Recipes", "Glue")
            self.root.update()
            self.assertEqual((app.current, app.state), ("Recipes", ("Recipes", "Glue")))
            self.assertTrue(self.page().winfo_ismapped())
            self.go("Goals")

    def test_an_error_ahead_of_time_does_not_stop_the_rest(self):
        app = self.app
        app.broken = {"Inventory"}
        self.build_ahead()
        self.assertEqual([str(e) for e in self.errors], ["Inventory is broken"])
        self.errors.clear()
        self.assertEqual(set(app.pages), set(app.PAGES) - {"Inventory"})
        self.assertEqual(len(app.content.winfo_children()), len(app.pages))
        app.broken = set()
        app.touch()
        self.build_ahead()
        self.assertEqual(set(app.pages), set(app.PAGES))

    # ---- building ahead

    def test_builds_the_rest_when_nothing_happens(self):
        self.app.ahead = True
        self.app.touch()
        self.wait(lambda: len(self.app.pages) == len(self.app.PAGES) and not self.app.quiet_job, "for the pages", 60)
        self.assertEqual(self.app.current, "Goals")

    def test_not_while_you_are_doing_something(self):
        app = self.app
        app.ahead = True

        def tried():
            if app.quiet_job:
                self.root.after_cancel(app.quiet_job)
            n = len(app.built)
            app._when_quiet()
            return len(app.built) > n
        app.last_input = ScrollFrame.moved = 0
        self.assertTrue(tried())
        self.key("<Key-a>")
        self.assertFalse(tried())
        app.last_input = 0
        self.click(self.page().scroll.inner)
        self.assertFalse(tried())
        app.last_input = 0
        self.wheel(self.page().scroll.inner)
        app.last_input = 0
        self.root.update()
        self.assertFalse(tried())  # it glides
        self.rest()
        ScrollFrame.moved = 0
        d = tk.Toplevel(self.root)
        self.root.update()
        d.grab_set()
        self.assertFalse(tried())
        self.assertTrue(app.quiet_job)  # it tries again later
        d.destroy()
        self.root.update()
        app.open_search()
        app.last_input = 0
        self.assertFalse(tried())
        app.palette.close()
        self.root.iconify()
        self.root.update()
        self.assertFalse(tried())
        self.assertIsNone(app.quiet_job)
        self.root.deiconify()
        self.root.update()
        self.assertTrue(app.quiet_job)  # back again
        app.last_input = ScrollFrame.moved = 0
        self.assertTrue(tried())

    def test_building_ahead_leaves_the_keyboard_alone(self):
        app = self.app
        self.go("Scan")
        e = Entry(self.page())
        e.pack()
        e.focus_set()
        self.root.update()
        with mock.patch.object(app, "build_goals", lambda page: Entry(page).focus_force()):
            app.touch("Goals")
            self.build_ahead()
        self.root.update()
        self.assertIs(app.focused(), e)


class Messages(Case):
    def test_undo(self):
        self.PLACE = "+0+0"
        self.size(self.SIZE)
        done = []
        self.app.notify("Removed Gummy Boots from your goals.", "Undo", lambda: done.append(1))
        self.root.update()
        undo = next(w for w in walk(self.app.toast_box) if isinstance(w, Btn))
        self.app.refresh_page()  # what it is about often redraws the page: it stays, on top
        self.root.update()
        x, y = undo.winfo_rootx() + 5, undo.winfo_rooty() + 5
        self.assertIs(self.root.winfo_containing(x, y), undo)
        undo.event_generate("<Button-1>")
        undo.event_generate("<Button-1>")
        self.root.update()
        self.assertEqual((done, self.app.toast_box), ([1], None))

    def test_goes_with_the_page(self):
        self.app.notify("One")
        self.app.notify("Two")
        self.assertEqual(sum(isinstance(w, Card) for w in self.app.content.winfo_children()), 1)
        self.go("Scan")
        self.assertIsNone(self.app.toast_box)

    def test_long_ones_fit(self):
        self.size("1020x640")
        self.app.notify("Words that go on " * 12, "Undo", lambda: None)
        self.root.update()
        self.assertLess(self.app.toast_box.winfo_width(), self.app.content.winfo_width())


# ---------------------------------------------------------------- search

class Search(Case):
    def names(self):
        return [t[0] for t in self.app.palette.found]

    def look(self, text):
        p = self.app.palette
        p.open()
        p.entry.delete(0, "end")
        p.entry.insert(0, text)
        return self.names()

    def test_finds_what_you_mean(self):
        self.app.SECTIONS = {"Scan": ("Scan key", "Scan history"), "Macro": ("Quest givers",)}
        gum = self.look("gum")
        self.assertEqual(gum[0], "Gummy Boots")  # your goal first
        self.assertLess(gum.index("Gummy Mask"), gum.index("Gumdrops"))
        self.assertEqual(len([n for n in gum if "gum" in n.lower()]), len(gum))
        blue = self.look("blue")
        self.assertEqual(blue[:2], ["Blue Extract", "Blueberry"])
        self.assertEqual(set(self.look("bear")), {"Black Bear", "Mother Bear", "Panda Bear", "Science Bear",
                                                  "Spirit Bear", "Brown Bear", "Polar Bear", "Black Bear repeats"})
        self.assertEqual(self.look("scan"), ["Scan", "Scan key", "Scan history"])
        self.assertEqual(self.look("gb")[0], "Gummy Boots")
        self.assertEqual(self.look("rj")[0], "Royal Jelly")
        self.assertEqual(self.look("Glue "), ["Glue"])
        self.assertEqual(self.look("ext red"), ["Red Extract"])
        self.assertEqual(self.look("swrl wx"), ["Swirled Wax"])  # letters left out
        self.assertEqual(self.look("honey")[0], "Honey")
        self.assertEqual(self.look("qqq"), [])
        self.assertEqual(self.look(""), list(self.app.PAGES))

    def test_keys(self):
        app, p = self.app, self.app.palette
        self.key("<Control-k>")
        self.root.update()
        self.assertTrue(p.box.winfo_ismapped())
        self.assertIs(app.focused(), p.entry)
        for ch in "scan":
            p.entry.event_generate(f"<Key-{ch}>")
        self.assertEqual(p.entry.get(), "scan")
        p.entry.event_generate("<Return>")  # at once, before any key is let go
        self.root.update()
        self.assertEqual((app.current, p.is_open, p.box.winfo_ismapped()), ("Scan", False, 0))
        self.assertIs(app.focused(), self.root)
        self.go("Goals")
        self.key("<Control-K>")
        self.root.update()
        self.assertEqual(p.entry.get(), "")
        self.assertEqual(self.names()[0], "Scan")  # opened from here before
        self.assertEqual(p.at, 0)
        for key, at in (("<Down>", 1), ("<Tab>", 2), ("<Up>", 1), ("<Shift-Tab>", 0), ("<Up>", len(app.PAGES) - 1), ("<Down>", 0)):
            p.entry.event_generate(key)
            self.assertEqual(p.at, at, key)
            self.assertIs(app.focused(), p.entry)
        p.entry.event_generate("<Escape>")
        self.root.update()
        self.assertEqual((app.current, p.is_open), ("Goals", False))
        self.key("<Down>")
        self.rest()
        self.assertEqual(self.offset(), 60)  # the arrow keys scroll again

    def test_again_at_once(self):
        """Typed at once, it goes into the search and not where the keyboard was. And the end of the search before
        doesn't close this one."""
        app, p = self.app, self.app.palette
        self.go("Inventory")
        app.boxes[0].focus_set()
        self.root.update()
        for _ in range(3):
            self.key("<Control-k>", app.focused())
            self.assertIs(app.focused(), p.entry)
            p.entry.event_generate("<Key-g>")
            self.assertEqual((p.entry.get(), app.boxes[0].get()), ("g", "0"))
            time.sleep(0.15)
            self.root.update()
            self.assertTrue(p.is_open)
            p.entry.event_generate("<Escape>")
            self.assertIs(app.focused(), app.boxes[0])

    def test_leaves_what_you_were_typing_alone(self):
        """In Tk, Ctrl+K deletes the rest of a text box."""
        app = self.app
        self.go("Inventory")
        for kind, box in (("ttk", app.boxes[3]), ("tk", tk.Entry(self.page()))):
            if kind == "tk":
                box.place(x=0, y=0)
            box.focus_set()
            self.root.update()
            box.delete(0, "end")
            box.insert(0, "4500")
            box.icursor(1)
            box.event_generate("<Control-k>")
            self.root.update()
            self.assertEqual((box.get(), app.palette.is_open), ("4500", True), kind)
            app.palette.entry.event_generate("<Escape>")
            self.root.update()
            self.assertIs(app.focused(), box)

    def test_twice(self):
        p = self.app.palette
        self.look("glue")
        self.root.update()
        p.entry.event_generate("<Control-k>")
        self.root.update()
        self.assertTrue(p.is_open)
        p.entry.event_generate("<Key-b>")
        self.assertEqual(p.entry.get(), "b")

    def test_long_lists(self):
        p = self.app.palette
        found = self.look("e")
        self.root.update()
        self.assertGreater(len(found), p.ROWS)
        self.assertEqual(p.list.winfo_height(), p.ROWS * p.TALL)
        self.assertLess(p.box.winfo_y() + p.box.winfo_height(), 640)
        for _ in range(p.ROWS):
            p._step(1)
        self.assertEqual((p.at, p.top), (p.ROWS, 1))
        p._step(-1)
        self.assertEqual((p.at, p.top), (p.ROWS - 1, 1))
        for _ in range(p.ROWS):
            p._step(-1)
        self.assertEqual((p.at, p.top), (len(found) - 1, len(found) - p.ROWS))
        p._step(1)
        self.assertEqual((p.at, p.top), (0, 0))
        page = self.offset()
        self.wheel(p.list)
        self.assertEqual((p.top, self.offset()), (3, page))
        for _ in range(50):
            self.wheel(p.list)
        self.rest()
        self.assertEqual((p.top, self.offset()), (p.limit(), page))
        for _ in range(8):
            self.wheel(p.list, 15)
        self.assertEqual(p.top, p.limit() - 3)

    def test_mouse(self):
        app, p = self.app, self.app.palette
        self.look("wax")
        self.root.update()
        with mock.patch.object(self.root, "winfo_pointerxy", return_value=(500, 200)):
            p._look()
            p.text = None
            p._look()
            x, y = 500 - p.list.winfo_rootx(), 2 * p.TALL + 5
            p.pointer = (500, 200)
            p._point(y, (500, 200))  # the list came up under a pointer that lies still
            self.assertEqual(p.at, 0)
            p._point(y, (501, 200))
            self.assertEqual(p.at, 2)
        name = self.names()[1]
        self.click(p.list, max(5, x), p.TALL + 5)
        self.assertEqual(app.state, ("Recipes" if name in RECIPES else "Inventory", name))
        self.assertFalse(p.is_open)

    def test_a_click_elsewhere_closes_it(self):
        p = self.app.palette
        for w in (self.page().scroll.inner, self.app.topbar, self.app.side_box):
            p.open()
            self.root.update()
            self.click(p.entry)
            self.click(p.box.back)
            time.sleep(0.16)
            self.root.update()
            self.assertTrue(p.is_open)
            self.click(w)
            self.assertFalse(p.is_open)
            self.assertIs(self.app.focused(), self.root)
        self.go("Inventory")
        p.open()
        self.root.update()
        self.click(self.app.boxes[1])  # and what you clicked has the keyboard
        self.assertFalse(p.is_open)
        self.assertIs(self.app.focused(), self.app.boxes[1])

    def test_nothing_found(self):
        p = self.app.palette
        self.look("zzzz")
        for key in ("<Down>", "<Next>", "<Return>"):
            p.entry.event_generate(key)
        self.root.update()
        self.assertTrue(p.is_open)
        self.assertEqual(self.app.state, ("Goals", None))

    def test_opens_a_section(self):
        self.app.SECTIONS = {"Inventory": ("Inventory 15",)}
        self.look("inventory 15")
        self.app.palette.choose()
        self.root.update()
        self.assertAlmostEqual(self.page().scroll.place_of(self.app.anchors["Inventory"]["Inventory 15"])
                               - self.offset(), 20, delta=1)


# ---------------------------------------------------------------- the parts

class Parts(Case):
    def start(self):
        for w in self.root.winfo_children():
            w.destroy()
        self.f = tk.Frame(self.root, bg=BG)
        self.f.pack(fill="both", expand=True)

    def focus(self, w):
        w.focus_set()
        self.root.update()

    def picture(self, w):
        return self.root.tk.call("image", "width", w["image"])

    def test_a_button_as_wide_as_its_space(self):
        b = Btn(self.f, "Update my inventory", lambda: None)
        b.pack(fill="x")
        self.root.update()
        natural = b.winfo_reqwidth()
        for wide in (1320, 700, 1100, 640):
            self.size(f"{wide}x500")
            self.root.update()
            self.assertEqual((b.winfo_width(), self.picture(b), b.winfo_reqwidth()), (wide, wide, natural))
        b.configure(text="Update")
        self.root.update()
        self.assertEqual((b.winfo_width(), self.picture(b)), (640, 640))
        self.assertLess(b.winfo_reqwidth(), natural)
        b.pack(fill="none", expand=False)
        self.root.update()
        self.assertEqual(self.picture(b), b.winfo_reqwidth())
        b["text"] = "Update all of them"
        self.root.update()
        self.assertEqual(self.picture(b), b.winfo_width())
        self.assertGreater(b.winfo_width(), b.pads[0] * 2 + 60)

    def test_two_stretched_buttons_share_a_smaller_window(self):
        for text in ("One", "Another"):
            Btn(self.f, text, lambda: None).pack(side="left", fill="x", expand=True)
        for wide in (1200, 500, 400):
            self.size(f"{wide}x300")
            self.root.update()
            a, b = self.f.winfo_children()
            self.assertEqual(a.winfo_width() + b.winfo_width(), wide)
            self.assertGreater(b.winfo_width(), wide / 3)

    def test_a_button_and_the_keyboard(self):
        done = []
        b = Btn(self.f, "Go", lambda: done.append(1))
        b.pack()
        self.root.update()
        plain = b["image"]
        self.focus(b)
        self.assertNotEqual(b["image"], plain)
        for key in ("<Return>", "<space>"):
            b.event_generate(key)
            self.root.update()
        self.assertEqual(len(done), 2)
        b.enable(False)
        b.event_generate("<Return>")
        self.click(b)
        self.assertEqual((len(done), b["takefocus"], str(b["cursor"])), (2, 0, ""))
        b.enable()
        self.click(b)
        self.assertEqual(len(done), 3)

    def test_a_button_in_a_dialog_that_closes(self):
        d = tk.Toplevel(self.root)
        done = []
        b = Btn(d, "Close", lambda: (done.append(1), d.destroy()))
        b.pack()
        self.root.update()
        b.event_generate("<Button-1>")
        b.event_generate("<Button-1>")
        self.root.update()
        self.assertEqual(done, [1])

    def test_cards(self):
        done = []
        outer = Card(self.f, WAX, None)
        outer.pack()
        tk.Label(outer.body, text="Outer", bg=WAX).pack()
        inner = Card(outer.body, HONEY_DIM, HONEY)
        inner.pack()
        name = tk.Label(inner.body, text="Inner", bg=HONEY_DIM)
        name.pack()
        inner.clickable(lambda: done.append("inner"))
        b = Btn(outer.body, "Button", lambda: done.append("button"))
        b.pack()
        outer.clickable(lambda: done.append("outer"))
        self.root.update()
        for w, says in ((name, "inner"), (inner.back, "inner"), (b, "button"),
                        (outer.body.winfo_children()[0], "outer"), (outer.back, "outer")):
            self.click(w)
            self.assertEqual(done.pop(), says)
            self.assertEqual(done, [])
        # hovering: the inner card keeps its colour, and what shows at its corners goes along
        outer._click["paint"](True, False)
        self.assertEqual(outer.body["bg"], WAX_HI)
        self.assertEqual((inner["bg"], inner.back["bg"], inner.body["bg"]), (WAX_HI, WAX_HI, HONEY_DIM))
        outer._click["paint"](False, False)
        self.assertEqual((outer.body["bg"], inner["bg"]), (WAX, WAX))

    def test_a_card_chosen_with_the_keyboard_keeps_its_ring(self):
        c = Card(self.f, WAX, hover=WAX_HI)
        c.pack()
        c.clickable(lambda: c.paint(HONEY_DIM, HONEY))
        self.focus(c)
        self.assertEqual(c.shown, (WAX, POLLEN, 2))
        c.event_generate("<Return>")
        self.root.update()
        self.assertEqual(c.shown, (HONEY_DIM, POLLEN, 2))
        self.focus(self.root)
        self.assertEqual(c.shown, (HONEY_DIM, HONEY, 1))
        c.paint(WAX)
        self.assertEqual((c.shown, c.hover), ((WAX, None, 1), WAX_HI))
        c["bg"] = WAX_HI
        self.assertEqual(c.back["bg"], WAX_HI)

    def test_rows_in_rows(self):
        done = []
        outer = tk.Frame(self.f, bg=BG)
        outer.pack()
        inner = tk.Frame(outer, bg=BG)
        inner.pack()
        name = tk.Label(inner, text="Inner", bg=BG)
        name.pack()
        clickable(inner, lambda: done.append("inner"), BG, WAX_HI)
        clickable(outer, lambda: done.append("outer"), BG, WAX)
        self.root.update()
        self.click(name)
        self.assertEqual(done, ["inner"])
        outer._click["paint"](True, False)
        self.assertEqual((inner["bg"], inner["highlightbackground"]), (WAX, WAX))
        inner._click["paint"](True, False)
        inner._click["paint"](False, False)
        self.assertEqual(name["bg"], WAX)  # not a hole in the colour of the page

    def test_on_click_again_and_with_a_hint(self):
        done, shown = [], []
        w = tk.Label(self.f, text="Here")
        w.pack()
        hint(w, "A note")
        on_click(w, lambda: done.append("old"), lambda *s: shown.append(s))
        on_click(w, lambda: done.append("new"), lambda *s: shown.append(s))
        self.root.update()
        w.event_generate("<Button-1>")
        self.focus(w)
        w.event_generate("<Return>")
        self.root.update()
        self.assertEqual(done, ["new", "new"])
        self.assertEqual(shown, [(False, True)])
        w.event_generate("<Enter>")
        self.assertEqual(shown, [(False, True), (True, True)])
        self.assertIsNotNone(widgets.tip_for(w).job)  # the note comes too

    def test_text_boxes(self):
        e = Entry(self.f)
        e.hint("Filter items")
        e.pack()
        self.root.update()
        raw = lambda: self.root.tk.call(e._w, "get")
        self.assertEqual((raw(), e.text(), e.get()), ("Filter items", "", ""))
        e.insert(0, "glue")  # by the program, without the keyboard in it
        self.assertEqual((raw(), e.text(), e.showing_hint), ("glue", "glue", False))
        e.clear()
        self.assertEqual((raw(), e.text()), ("Filter items", ""))
        self.focus(e)
        self.assertEqual(raw(), "")
        for ch in "ab":
            e.event_generate(f"<Key-{ch}>")
        self.assertEqual(e.text(), "ab")
        e.clear()
        self.assertEqual(raw(), "")
        self.focus(self.root)
        self.assertEqual((raw(), e.text()), ("Filter items", ""))
        e.bad()
        self.assertTrue(e.instate(["invalid"]))
        e.bad(False)
        self.assertFalse(e.instate(["invalid"]))

    def test_drop_down_keys(self):
        picked = []
        c = Choice(self.f, ["Rose", "Clover"], "Rose", picked.append)
        c.pack()
        self.focus(c)
        c.event_generate("<Down>")  # opens the list
        self.root.update()
        for key in ("<Down>", "<Return>"):
            c.listing.canvas.event_generate(key)
        self.root.update()
        self.assertEqual((c.get(), picked, c.listing), ("Clover", ["Clover"], None))
        c.open()
        self.root.update()
        c.listing.canvas.event_generate("<Key-r>")  # to what begins with it
        c.listing.canvas.event_generate("<Escape>")
        self.root.update()
        self.assertEqual((c.get(), picked, c.listing), ("Clover", ["Clover"], None))

    def test_drop_down_with_headings(self):
        picked, zone = [], dict(Any=None, Rose="First", Clover="First", Spider="Second", Stump="Second", Cactus="Third")
        names = list(zone) + [f"Field {n}" for n in range(15)]
        c = Choice(self.f, names, "Clover", picked.append, group=lambda v: zone.get(v, "Last"))
        c.pack()
        self.root.update()
        c.open()
        self.root.update()
        box = c.listing
        self.assertEqual(box.lines[:9], [0, "First", 1, 2, "Second", 3, 4, "Third", 5])
        self.assertEqual(sum(isinstance(x, int) for x in box.lines), len(names))
        text = [box.canvas.itemcget(i, "text") for i in box.canvas.find_all() if box.canvas.type(i) == "text"]
        self.assertLess(text.index("First"), text.index("Rose"))

        def y(line):
            return box.PAD + (line - box.first) * box.ROW + box.ROW // 2

        def click(line):
            for event in ("<Button-1>", "<ButtonRelease-1>"):
                box.canvas.event_generate(event, x=30, y=y(line))
            self.root.update()
        click(4)  # a heading can't be chosen
        self.assertEqual((c.get(), picked, c.listing), ("Clover", [], box))
        for key in ("<Down>", "<Down>"):  # the keys go over the headings
            box.canvas.event_generate(key)
        self.assertEqual(box.at, 4)
        box.canvas.event_generate("<End>")
        self.assertEqual((box.at, box.first + box.shown), (len(names) - 1, len(box.lines)))
        box.canvas.event_generate("<Home>")
        self.assertEqual((box.at, box.first), (0, 0))
        click(5)
        self.assertEqual((c.get(), picked, c.listing), ("Spider", ["Spider"], None))

    def test_stepper(self):
        told = []
        s = Stepper(self.f, 5, told.append, low=1, high=1000)
        s.pack()
        self.root.update()
        less, more = [w for w in s.winfo_children() if isinstance(w, Btn)]

        def typed(text, leave=True):
            self.focus(s.entry)
            s.entry.delete(0, "end")
            for ch in text:
                s.entry.event_generate(f"<Key-{ch}>")
                s.entry.event_generate(f"<KeyRelease-{ch}>")
            bad = s.entry.instate(["invalid"])
            if leave:
                self.focus(self.root)
                self.assertFalse(s.entry.instate(["invalid"]))
            return bad, s.value, s.entry.get()
        self.click(more)
        self.assertEqual((s.value, told), (6, [6]))
        self.assertEqual(typed("250"), (False, 250, "250"))
        self.assertEqual(typed("5000"), (True, 1000, "1,000"))  # the nearest that is possible
        self.assertEqual(told[-1], 1000)
        self.assertEqual(typed("0"), (True, 1, "1"))
        n = len(told)
        self.click(less)
        self.assertEqual((s.value, len(told)), (1, n))  # nothing changed: nobody is told
        self.assertEqual(typed("x"), (True, 1, "1"))
        self.assertEqual(typed(""), (False, 1, "1"))
        self.focus(s.entry)
        for key, value in (("<Up>", 2), ("<Up>", 3), ("<Down>", 2)):
            s.entry.event_generate(key)
            self.assertEqual((s.value, told[-1]), (value, value))

    def test_ticks_with_the_keyboard(self):
        told = []
        on = tk.BooleanVar(self.root, False)
        which = tk.StringVar(self.root, "a")
        for kind in (Check, Switch):
            on.set(False)
            w = kind(self.f, "Bucko Bee", on, lambda: told.append(on.get()))
            w.pack()
            self.focus(w)
            for key, now in (("<space>", True), ("<Return>", False)):
                w.event_generate(key)
                self.root.update()
                self.assertEqual((on.get(), told[-1]), (now, now), (kind, key))
        r = Radio(self.f, "Quests", which, value="b")
        r.pack()
        self.focus(r)
        r.event_generate("<Return>")
        self.assertEqual(which.get(), "b")

    def test_words_wrap_and_come_to_rest(self):
        text = "Everything left to blend, in an order that works, and what the Blender can't make. " * 3
        w = Words(self.f, text)
        w.pack(fill="x")
        loose = Words(self.f, "Not packed with fill, but it must not get narrower and narrower by itself.")
        loose.pack(anchor="w")
        for wide in (1200, 500, 260, 900):
            self.size(f"{wide}x700")
            self.root.update()
            self.assertLessEqual(w.winfo_reqwidth(), wide)
            self.assertGreater(w.winfo_reqwidth(), min(wide, 760) - 90)
        self.assertLess(loose.winfo_reqheight(), 60)
        w.configure(text="Short")
        self.root.update()
        w.configure(text=text)
        self.root.update()
        self.assertLessEqual(w.winfo_reqwidth(), 900)
        self.assertGreater(w.winfo_reqwidth(), 670)

    def test_words_beside_words(self):
        """Columns that get their widths from what is in them: the texts may not push each other for ever."""
        turns = []
        for c in range(3):
            self.f.columnconfigure(c, weight=c + 1)
            w = Words(self.f, "Some words that take more than one line here, whatever happens. " * (c + 1), most=700)
            w.grid(row=0, column=c, sticky="ew")
            w.bind("<Configure>", lambda e: turns.append(1), add="+")
        for wide in range(1300, 500, -37):
            turns.clear()
            self.size(f"{wide}x700")
            self.root.update()
            self.assertLess(len(turns), 120, wide)

    def test_bar(self):
        self.f.pack_propagate(False)
        self.f.pack(fill="none", expand=False)
        b = Bar(self.f, 6, width=120)
        b.pack(fill="x")
        b.set(0.5)
        for wide in (900, 90):
            self.f.configure(width=wide, height=20)
            self.root.update()
            images = [self.root.tk.call("image", "width", b.itemcget(i, "image")) for i in b.find_all()]
            self.assertEqual(images, [wide, round(wide / 2)])
        for frac, n in ((0, 1), (0.0001, 2), (1, 2), (7, 2)):
            b.set(frac)
            self.assertEqual(len(b.find_all()), n, frac)

    # ---- notes

    def test_notes_never_stay_behind(self):
        tip = widgets.tip_for(self.root)
        b = Btn(self.f, "Rest here", lambda: None, tip="A note")
        b.pack(pady=50)
        self.root.update()
        over = {"at": b}
        with mock.patch.object(tip, "_under_pointer", lambda: over["at"]):
            def show():
                over["at"] = b
                b.event_generate("<Enter>")
                self.wait(lambda: tip.win is not None, "for the note")
            show()
            b.event_generate("<Leave>")
            self.assertIsNone(tip.win)
            show()
            b.event_generate("<Button-1>")
            self.assertIsNone(tip.win)
            show()
            over["at"] = self.f  # it scrolled away, and Windows said nothing
            self.wait(lambda: tip.win is None, "for the note to go")
            self.assertIsNone(tip.job)
            show()
            with mock.patch.object(tip, "_wanted", lambda: False):  # another program is in front
                self.wait(lambda: tip.win is None, "for the note to go")
            b.event_generate("<Enter>")
            over["at"] = None  # gone before it showed
            time.sleep(0.5)
            self.root.update()
            self.assertIsNone(tip.win)
            show()
            b.destroy()
            self.assertIsNone(tip.win)
            self.root.update()
        self.assertEqual([w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)], [])

    def test_a_note_is_on_the_screen(self):
        tip = widgets.tip_for(self.root)
        wide, high = self.root.winfo_vrootwidth(), self.root.winfo_vrootheight()
        for at in ((wide - 2, high - 2), (0, 0)):
            with mock.patch.object(self.root, "winfo_pointerxy", return_value=at):
                tip.show("Words that go on for a while " * 6, self.f)
                self.root.update()
                w = tip.win
                self.assertGreaterEqual(w.winfo_rootx(), 0)
                self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), wide)
                self.assertLessEqual(w.winfo_rooty() + w.winfo_height(), high)
                tip.hide()

    # ---- pictures

    def test_pictures_do_not_pile_up(self):
        for i in range(3):
            Btn(self.f, f"Button {i}", lambda: None).pack(fill="x", pady=4)
        Bar(self.f, 8).pack(fill="x")
        kept = Btn(self.f, "Always here", lambda: None, "primary")
        kept.pack()
        card = Card(self.f, outline=HONEY)
        card.pack(fill="x")
        entry = Entry(self.f)
        entry.pack()
        ticks = Check(self.f, "Tick", tk.BooleanVar(self.root))
        ticks.pack()
        self.root.update()
        with mock.patch.object(theme, "KEEP", 2_000_000):
            for wide in [*range(1040, 1900, 17), *range(1900, 1040, -23)]:
                self.size(f"{wide}x500")
                self.root.update()
            total = self.root._kept_total
        self.assertLess(total, 3_100_000)
        self.assertEqual(total, sum(self.root._kept_sizes.values()))
        self.assertEqual(self.root._kept_sizes.keys(), self.root._kept_shapes.keys())
        there = {str(n) for n in self.root.tk.splitlist(self.root.tk.call("image", "names"))}
        for w in walk(self.f):
            shown = [str(w["image"])] if "image" in w.keys() else []
            if isinstance(w, tk.Checkbutton):
                shown.append(str(w["selectimage"]))
            if isinstance(w, tk.Canvas):
                shown += [w.itemcget(i, "image") for i in w.find_all() if w.type(i) == "image"]
            self.assertLessEqual({s for s in shown if s}, there, w)
        self.assertTrue(self.root.tk.getboolean(self.root.tk.call("image", "inuse", kept["image"])))

    def test_pictures_all_in_use(self):
        """Nothing can go then; it must not search through all of them for every new one."""
        with mock.patch.object(theme, "KEEP", 200_000), mock.patch.object(
                theme, "_drop_unused", side_effect=theme._drop_unused) as drop:
            for i in range(120):
                tk.Label(self.f, image=theme.round_rect(self.f, 60 + i, 31)).place(x=i, y=i)
        self.assertEqual(sum(key[:1] + key[2:3] == ("round", 31) for key in self.root._kept_shapes), 120)
        self.assertLess(drop.call_count, 12)

    def test_the_title_bar_is_no_reason_to_fail(self):
        for error in (AttributeError, OSError, ctypes.ArgumentError):
            with mock.patch.object(theme.ctypes, "windll", create=True) as dll:
                dll.user32.GetParent.return_value = 1
                dll.dwmapi.DwmSetWindowAttribute.side_effect = error
                theme.tint_title_bar(self.root)

    def test_a_picture_is_never_bigger_than_its_frame(self):
        icons = Icons(self.root)
        for size in (20, 24, 28, 32, 40, 64, 80):
            for name in ("Tide Popper", "Glue", "Ant Pass", "Bucko Bee"):
                img = icons.get(name, size)
                self.assertLessEqual(max(img.width(), img.height()), size, f"{name} {size}")


# ---------------------------------------------------------------- the sidebar

class Sidebar(Case):
    SIZE = "1020x640"

    def test_room_for_goals(self):
        app = self.app
        for n in (0, 2, 8):
            app.chosen = list(TARGETS)[:n]
            app.refresh_sidebar()
            self.root.update()
            side = app.side_scroll
            self.assertEqual(len(app.side_goals), n)
            foot = app.hotkey_note.master
            self.assertGreaterEqual(side.winfo_height(), 60)
            self.assertLessEqual(side.winfo_y() + side.winfo_height(), foot.winfo_y())
            self.assertLessEqual(foot.winfo_y() + foot.winfo_height(), 640)
            for row in app.nav.values():
                self.assertEqual(row.winfo_height(), row.TALL)
                self.assertLess(row.winfo_y() + row.winfo_height(), side.winfo_y())
        last = list(app.side_goals.values())[-1]
        self.wheel(last, -120 * 9)
        self.rest()
        self.assertTrue(self.in_view(side, last))
        self.assertEqual(self.offset(), 0)
        last.focus_set()
        self.root.update()
        last.event_generate("<Return>")
        self.root.update()
        self.assertEqual(app.state, ("Goals", list(TARGETS)[7]))

    def test_long_words_at_the_foot(self):
        self.app.set_status("Couldn't save: " + "a long reason why that did not work " * 4)
        self.root.update()
        foot = self.app.status.master
        self.assertLessEqual(foot.winfo_y() + foot.winfo_height(), 640)
        self.assertLessEqual(self.app.status.winfo_reqwidth(), shell.SIDE - 52)


# ---------------------------------------------------------------- anything, in any order

class AnythingGoes(Case):
    def test_some_hundred_steps(self):
        app, dice = self.app, random.Random(int(os.environ.get("BSS_SHELL_SEED", 7)))
        app.ahead = True
        sizes = ("1020x640", "1320x860", "1900x1000", "1111x777")

        def anything():
            return dice.choice([w for w in walk(self.root) if w.winfo_exists()])

        def scrolled():
            return getattr(self.page(), "scroll")
        steps = (
            (6, lambda: self.wheel(anything(), dice.choice((-120, 120, -360, 720, -17, 23, -240)))),
            (4, lambda: self.wheel(scrolled().inner, dice.choice((-120, -120, 120, -600, 41)))),
            (3, lambda: app.navigate(dice.choice(app.PAGES), dice.choice((None, "Goals 15", "Inventory 10", "x")))),
            (2, lambda: app.go_back()),
            (2, lambda: app.go_forward()),
            (1, lambda: self.size(dice.choice(sizes))),
            (2, lambda: self.key(dice.choice(("<Next>", "<Prior>", "<Home>", "<End>", "<Down>", "<Up>")))),
            (2, lambda: self.root.tk.call("event", "generate", str(self.root.focus_get() or "."),
                                          dice.choice(("<<NextWindow>>", "<<PrevWindow>>")))),
            (1, lambda: app.refresh_page()),
            (1, lambda: app.touch()),
            (1, lambda: self.root.after_idle(lambda: app.navigate(dice.choice(app.PAGES)))),
            (1, lambda: self.root.after(dice.randrange(20), lambda: app.go_back())),
            (1, lambda: app.palette.open()),
            (1, lambda: app.palette.close(dice.random() < 0.5)),
            (1, lambda: app.palette.entry.insert(0, dice.choice("abegs"))),
            (1, lambda: app.palette.choose()),
            (1, lambda: app.notify("Something happened.", "Undo", lambda: app.navigate("Scan"))),
            (1, lambda: scrolled()._bar("moveto", dice.random())),
            (1, lambda: app.__dict__.update(last_input=0)),
            (1, lambda: (setattr(app, "chosen", dice.sample(list(TARGETS), dice.randrange(9))), app.refresh_sidebar())),
        )
        for n in range(int(os.environ.get("BSS_SHELL_STEPS", 300))):
            step = dice.choices([s for _w, s in steps], [w for w, _s in steps])[0]
            step()
            if dice.random() < 0.7:
                self.root.update()
            self.assertEqual(self.errors, [], n)
            if not app.going:
                self.assertEqual(app.state[0], app.current, n)
        self.rest()
        self.assertEqual([p for p, f in app.pages.items() if f.winfo_ismapped()], [app.current])
        for w in walk(self.page()):
            if isinstance(w, ScrollFrame):
                self.assertTrue(0 <= w.offset <= w.limit())
        self.assertIsNone(ScrollFrame._painting)


# ---------------------------------------------------------------- the real program

class TheApp(Case):
    """bss.ui.app with its real pages. Nothing is written."""

    @classmethod
    def setUpClass(cls):
        from bss.macro import settings as macro_settings
        from bss.ui import app as module
        super().setUpClass()
        cls.module, cls.file = module, mock.Mock()
        for p in (mock.patch.object(module, "SAVE_FILE", cls.file), mock.patch.object(macro_settings, "save"),
                  mock.patch("bss.tracker.handed_in.FILE", Path(tempfile.gettempdir()) / uuid.uuid4().hex),
                  mock.patch("bss.macro.stopping.NAME", "Local\\bss_test_" + uuid.uuid4().hex),
                  mock.patch("bss.macro.bot.ensure", lambda _settings: False),
                  mock.patch("bss.ui.macro_page.cue"),
                  mock.patch("bss.ui.macro_page.past_runs", lambda: (0.0, None)),
                  mock.patch.object(module.App, "apply_hotkey"),
                  mock.patch.object(module.App, "bring_to_front"), mock.patch.object(module.App, "review")):
            p.start()
            cls.addClassCleanup(p.stop)

    def start(self):
        self.file.reset_mock(side_effect=True)
        self.file.exists.return_value = False
        self.module.App.review.reset_mock()
        if self.app is None:
            type(self).app = self.module.App(self.root)
        else:
            self.app.navigate("Goals")

    def test_events_while_another_page_is_open(self):
        app = self.app
        scan = {"pages": [("no such picture.png", {})], "detections": [], "text": "", "note": ""}
        self.addCleanup(setattr, app, "last_scan", None)
        for page in ("Goals", "Scan", "Macro"):
            self.go(page)
            for event in (("progress", "Reading screen 1 of 3\u2026"), ("scan", scan), ("macro_line", "Walking"),
                          ("macro_quests", [("Bucko Bee: Bee Dance", True)]), ("macro_error", "no"),
                          ("macro_end", SimpleNamespace(returncode=0))):
                app.events.put(event)
            self.wait(app.events.empty, "for the events")
            self.assertFalse(app.scanning)
        self.assertEqual(app.review.call_count, 3)

    def test_an_error_in_an_event_does_not_end_the_listening(self):
        app = self.app
        with mock.patch.object(app, "show_progress", side_effect=ValueError("oh")):
            app.events.put(("progress", "one"))
            app.events.put(("progress", "two"))
            self.wait(app.events.empty, "for the events")
        self.assertEqual([str(e) for e in self.errors], ["oh", "oh"])
        self.errors.clear()
        app.events.put(("progress", "three"))
        self.wait(app.events.empty, "for the events")
        self.assertEqual(app.status["text"], "three")

    def test_closing_with_a_number_half_typed(self):
        app = self.app
        e = Entry(self.page())
        e.bind("<FocusOut>", lambda ev: (app.inv.update(Glue=int(e.get())), app.schedule_save()))
        e.pack()
        e.focus_set()
        self.root.update()
        e.insert(0, "777")
        app.on_close()
        self.assertIn('"Glue": 777', self.file.write_text.call_args.args[0])
        self.assertRaises(tk.TclError, self.root.winfo_exists)
        type(self).root = type(self).app = None

    def test_closing_when_it_cannot_be_saved(self):
        app = self.app
        self.file.write_text.side_effect = PermissionError("in use")
        app.schedule_save()
        with mock.patch.object(self.module.messagebox, "askokcancel", return_value=False) as ask:
            app.on_close()
            self.assertEqual(ask.call_count, 1)
            self.root.update()  # still there
            app.on_close()
            self.assertEqual(ask.call_count, 2)

    def test_ctrl_s_without_changes_builds_nothing(self):
        app = self.app
        self.go("Scan")
        self.go("Goals")
        self.key("<Control-s>")
        app.stale.clear()
        self.key("<Control-s>")
        self.assertFalse(app.stale)
        self.assertEqual(self.file.write_text.call_count, 2)
        app.inv["Glue"] += 1
        app.schedule_save()
        self.assertIn("Scan", app.stale)
        self.key("<Control-s>")
        self.assertIsNone(app.save_job)
        self.assertIn("Scan", app.stale)

    def test_every_page_opens_and_scrolls(self):
        for size in ("1020x640", "1320x860"):
            self.size(size)
            for page in self.app.PAGES:
                with self.subTest(page=page, size=size):
                    self.go(page)
                    self.key("<End>")
                    self.rest()
                    sf = self.page().scroll
                    self.assertAlmostEqual(sf.offset, sf.limit(), delta=1)
                    self.key("<Home>")
                    self.rest()
                    self.assertEqual(sf.offset, 0)


if __name__ == "__main__":
    unittest.main()
