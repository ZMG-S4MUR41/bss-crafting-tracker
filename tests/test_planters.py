"""Planters, against a made-up game: the item menu is our own two pictures of Grid View, with a name box drawn beside the
pointer, and the planters stand in fields as big as the macro thinks. The game fails the test when E goes down on anything
but a prompt that was just read, and notes whatever is dragged out of the menu."""

import copy
import math
import random
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import BrokenOff, Controller, FakeClock, Frame, RecordingBackend, StopRequested
from bss.core.png import load_png
from bss.macro import errands, live, planters
from bss.macro.crab import CrabWatch
from bss.macro.died import DeathWatch
from bss.macro.dryrun import route_names
from bss.macro.engine import TaskFailed, load_fields
from bss.macro.errands import INVENTORY_BUTTON, ErrandState
from bss.macro.movement import Walker
from bss.macro.planters import (LEAST_S, PlanterTask, Slot, asks_to_plant, beside, full_name, grow_hours, judge,
                                key_of, refusal, search_places, sort_out)
from bss.macro.rejoin import PromptText
from bss.macro.settings import DEFAULTS, field_half, field_middle, natro_field
from bss.macro.tasks import ConvertTask
from bss.macro.vicious import ViciousWatch, edges
from bss.tracker import inventory_grid as grid
from tests.test_leash import World

NOW = 1_800_000_000.0
W, H = 1000, 930
PINE, STUMP, ROSE = "Pine Tree", "Stump", "Rose"
CANDY, PLASTIC, FESTIVE = "Candy Planter", "Plastic Planter", "Festive Planter"
PAGES = [load_png(Path(__file__).parent / "pictures" / f"inventory_grid_{n}.png") for n in ("top", "middle")]
CELLS = [grid.cells(p) for p in PAGES]
KINDS = {box: grid.planter_in(PAGES[1], box) for box in CELLS[1]}
QUESTION = (300, 400, 400, 130)


def line(text, x, y, h=16):
    words = []
    for t in text.split():
        words.append({"t": t, "x": x, "y": y, "w": 9 * len(t), "h": h})
        x += 9 * len(t) + 7
    return {"text": text, "words": words}


def wall(picture=None):
    """The window, with the menu's picture at its left or without."""
    plain = bytes((70, 160, 90, 255))
    rows = [plain * W] * 150
    for r in range(H - 150):
        rows.append(plain * W if picture is None else picture.bgra[r * 1320:(r + 1) * 1320] + plain * (W - 330))
    return Frame(W, H, b"".join(rows))


CLOSED, OPEN = wall(), [wall(p) for p in PAGES]


class Game(World):
    """The keyboard and all that hangs on it."""

    def __init__(self, clock):
        super().__init__(clock, (0, 0), (0, 0), 0, random.Random(1))
        self.rng = mock.Mock(**{"choice.return_value": 1.0, "uniform.return_value": 9.0, "gauss.return_value": 1.0})
        self.keys, self.on_e = set(), None

    def key_down(self, key):
        super().key_down(key)
        self.keys.add(key)
        if key == "e":
            self.on_e()


class Rig:
    """stands: {field: [(planter, (x, y) from its middle, grown at)]}. names: what the box beside the pointer says."""

    def __init__(self, stands=(), slots=((CANDY, PINE),), leave=(), collect=True, minutes=1.5, state=None, folder=None):
        self.clock, self.at = FakeClock(), "hive"
        self.world = Game(self.clock)
        self.world.on_e = self.pressed_e
        c = self.c = Controller(self.world, self.clock, threading.Event())
        c.STEP = 0.05
        self.stands = {f: [list(p) for p in ps] for f, ps in dict(stands).items()}
        self.events, self.trips, self.drags, self.clicks, self.gathered, self.presses = [], [], [], [], [], []
        self.menu, self.page, self.pointer, self.question, self.feed = False, 0, (0, 0), None, []
        self.names = lambda box, name: name           # what a name box says for a cell
        self.sticks = False                           # the first name stays, wherever the pointer goes
        self.shown, self.last_read = None, None
        self.asks = lambda planter: f"Are you sure you want to place your {planter} here?"
        self.not_grown = "This planter isn't fully grown yet! Harvest it anyway?"
        self.prompts = lambda planter, grown: f"Harvest {planter}"
        self.after_yes = lambda planter: None         # a refusal in the feed
        self.moves_before_drag = lambda: None
        self.buttons = True                           # Yes and No can be read
        self.gone = set()                             # planters that aren't in the menu
        self.on_wait = lambda: None
        self.box = None
        self.dir = folder or tempfile.TemporaryDirectory()
        self.errands = ErrandState(Path(self.dir.name) / "state.json")
        for f in self.stands.values():
            self.gone |= {p[0] for p in f if p[0] != FESTIVE}

        def detect(name):
            return self.at == "disconnected" if name == "disconnected" else \
                self.at == "hive" if name in ("hive_banner", "backpack_empty") else False
        self.ctx = types.SimpleNamespace(
            state={"where": "hive", **(state or {})}, controller=c, deadline=None, hunt=None, errands=self.errands,
            log=lambda e, **i: self.events.append((e, i)), walker=Walker(c, lambda: 27.0), settings={},
            runner=types.SimpleNamespace(run=self.run), aim_mouse=lambda: None, now=lambda: NOW + self.clock.now(),
            prompt=self.prompt, frame=self.frame, ocr=self.ocr, click=self.click, point=self.point, wheel=self.wheel,
            drag=self.drag)
        self.ctx.detect = type("Detect", (), {"value": staticmethod(detect), "__call__": lambda _s, n: detect(n)})()
        self.deaths = DeathWatch(None, log=self.ctx.log, now=self.clock.now)
        live.wire_watches(self.ctx, self.deaths, CrabWatch(None, now=self.clock.now), lambda: None, ViciousWatch(None))
        check = c.interrupt

        def interrupt():
            self.on_wait()
            check()
        c.interrupt = interrupt
        ways = {f: "gtf_" + f.lower().replace(" ", "_") for f in planters.data()["nectar"]}
        self.task = PlanterTask([Slot(*s) for s in slots], [Slot(*s) for s in leave], ways, self.make_gather, collect,
                                minutes)

    # -- the field
    def make_gather(self, field, minutes):
        def gather(ctx):
            assert not ctx.state.get("turned") and not self.menu and not self.question
            assert math.dist(self.place(), [-v for v in field_middle(field)]) < 1.5, "it begins where the way in ends"
            self.gathered.append((field, minutes))
            self.clock.sleep(minutes * 60)
            self.at = "hive"
            ctx.state.update(where="hive", need_convert=True)
        return types.SimpleNamespace(ahk=None, spot=(0, 0), field=field, name=f"gather {field}", field_info={},
                                     check_fits=lambda: None, gather=gather, watch_for_crab=lambda ctx: None,
                                     watch_no_more=lambda ctx: None, stop_looking=lambda ctx: None)

    def place(self):
        self.world.advance()
        return self.world.x, self.world.y

    def run(self, name, *_part):
        self.trips.append(name)
        self.c.wait(20)
        field = next((f for f, way in self.task.ways.items() if way == name), None)
        if field:
            self.at, middle = field, field_middle(field)
            self.world.advance()
            self.world.x, self.world.y, self.world.turn = -middle[0], -middle[1], -natro_field(field)[0]
        elif name.startswith("wf_"):
            assert not self.menu and not self.question, "something is still open"
            assert self.world.turn % 8 == -natro_field(self.at)[0] % 8, "the camera isn't turned back"
            self.at = "hive"

    def near(self):
        return next((p for p in self.stands.get(self.at, ()) if math.dist(p[1], self.place()) < 3), None)

    def prompt(self):
        p = self.near()
        text = self.prompts(p[0], self.clock.now() >= p[2]) if p and not self.question else ""
        self.last_read = text, self.clock.now(), p
        return text

    def pressed_e(self):
        text, when, p = self.last_read or ("", -1, None)
        assert text and when == self.clock.now(), f"E after reading {text!r}, {self.clock.now() - when} s ago"
        self.presses.append(p[0])
        if self.clock.now() >= p[2]:
            self.stands[self.at].remove(p)
            self.gone.discard(p[0])
        else:
            self.question = ("harvest", p, self.not_grown)

    # -- the menu
    def cell_at(self, x, y):
        return next((b for b in CELLS[self.page] if b[0] <= x < b[0] + b[2] and b[1] <= y - 150 < b[1] + b[3]), None)

    def name_of(self, box):
        kind = KINDS.get(box) if self.page else None
        return None if kind in self.gone else kind or f"Thing {'abcdefghijklmnopqrstuvwxyz'[box[1] // 40]}{'wxyz'[box[0] // 75]}"

    def point(self, x, y):
        self.c.check_stop()
        self.pointer = x, y
        box = self.cell_at(x, y) if self.menu else None
        if not (self.sticks and self.shown):
            name = box and self.name_of(box)
            self.shown = (x + 20, y - 26, self.names(box, name)) if name else None

    def wheel(self, _x, _y, notches):
        self.c.check_stop()
        self.page = 0 if notches > 0 else 1

    def frame(self):
        if self.at == "disconnected":
            return CLOSED
        f = OPEN[self.page] if self.menu else CLOSED
        for box, kind in KINDS.items():
            if self.menu and self.page and kind in self.gone:
                f = f.with_rect(box[0], box[1] + 150, box[2], box[3], grid.CELL)
        if self.menu and self.shown and self.shown[2]:
            x, y, text = self.shown
            f = f.with_rect(x, y, 9 * len(text) + 20, 20, (47, 48, 47))
        if self.question:
            x, y, w, h = QUESTION
            f = f.with_rect(x + 20, y + 80, 150, 40, errands.REPLACE_GREEN)
            f = f.with_rect(x + 230, y + 80, 150, 40, errands.KEEP_RED)
        return f

    def ocr(self, crop, masks=None):
        if crop.height == 20:
            lines = [line(self.shown[2], 5, 2)] if self.shown else []
        elif crop.width == 500:
            lines = []
            if self.question:
                lines = [line(self.question[2], 60, 120)]
                if self.buttons:
                    lines += [line("Yes", 130, 180), line("No", 340, 180)]
        elif crop.width == int(W * 0.236):
            lines = [line(t, 5, 20 * i) for i, t in enumerate(self.feed)]
        else:
            lines = []
        return {"lines": lines, "width": crop.width}

    def drag(self, x1, y1, x2, y2, sure=None):
        self.c.check_stop()
        self.moves_before_drag()
        self.pointer = x1, y1
        if sure and not sure():
            return False
        box = self.cell_at(x1, y1) if self.menu else None
        name = self.name_of(box) if box else None
        self.drags.append(name)
        assert (x2, y2) == (W // 2, H // 2)
        text = self.asks(name)
        if text:
            self.question = ("plant", name, text)
        return True

    def click(self, x, y):
        self.c.check_stop()
        self.clicks.append((x, y))
        if (x, y) == INVENTORY_BUTTON:
            self.menu = not self.menu
            self.shown = None
        elif self.question:
            left = x - QUESTION[0] < 200
            what, about, _text = self.question
            self.question = None
            if left:
                assert what == "plant", "Yes to harvesting a planter that isn't grown"
                said = self.after_yes(about)
                if said:
                    self.feed = [said]
                    return
                mx, my = self.place()
                self.stands.setdefault(self.at, []).append([about, (mx, my), self.clock.now() + 3600 * grow_hours(about, self.at)])
                self.gone.add(about)

    # -- what happened
    def go(self, slot=0):
        self.result = self.task.visit(self.ctx, self.task.slots[slot])
        return self

    def said(self, event, **having):
        return [i for e, i in self.events if e == event and all(i.get(k) == v for k, v in having.items())]

    def record(self, slot=0):
        return self.errands.planter(key_of(self.task.slots[slot]))

    def hours(self, slot=0):
        return round((self.record(slot)["next"] - self.ctx.now()) / 3600, 2)


class Names(unittest.TestCase):
    def test_only_the_whole_name(self):
        for name in planters.data()["planters"]:
            self.assertEqual(full_name(name), name)
            self.assertEqual(full_name(name.upper()), name)
        self.assertEqual(full_name("P1astic P|anter"), PLASTIC)
        self.assertEqual(full_name("Planter Of Plenty"), "The Planter of Plenty")
        for text in ("", None, "Planter", "Clay Planter", "Candy", "Candy Plant", "Candy Planters", "Cndy Planter", "Candy Planter x2",
                     "Red Blue Clay Planter", "Bed Clay Planter", "Candy Planter Red Balloon", "Gandy Planter", "Peta Planter",
                     "Ticket", "Treat", "My Candy Planter"):
            self.assertIsNone(full_name(text), text)

    def test_the_table(self):
        self.assertEqual((grow_hours(CANDY, PINE), grow_hours(CANDY, "Pineapple"), grow_hours("Blue Clay Planter", PINE)),
                         (4.0, 2.67, 4.96))
        self.assertEqual(grow_hours(FESTIVE, STUMP), planters.UNKNOWN_H)
        self.assertEqual(set(planters.data()["nectar"]), set(load_fields()))
        for name, kind in planters.data()["planters"].items():
            self.assertTrue(set(kind["fields"]) in (set(), set(load_fields())), name)

    def test_pictures(self):
        found = [k for k in KINDS.values() if k]
        self.assertEqual(found, ["Ticket Planter", FESTIVE, PLASTIC, CANDY, "Tacky Planter"])
        self.assertEqual([grid.planter_in(PAGES[0], b) for b in CELLS[0]], [None] * len(CELLS[0]))

    def test_the_name_box_of_the_real_pictures(self):
        """Both have one, and in the lower one it belongs to a cell that has scrolled away."""
        for picture, wide in zip(PAGES, (94, 50)):
            box, *others = grid.name_boxes(picture, (190, 430))
            self.assertLess(math.dist(box[:2], (205, 418)), 4)
            self.assertLess(abs(box[2] - wide), 5)
            self.assertLessEqual(len(others), 1)
            self.assertEqual(grid.name_boxes(picture, (40, 700)), [])


class Prompts(unittest.TestCase):
    SLOT = Slot(CANDY, PINE)

    def check(self, want, *texts, slot=None, **kw):
        for text in texts:
            self.assertEqual(judge(text, slot or self.SLOT, **kw), want, text)

    def test_this_planter(self):
        self.check("ready", "Harvest Candy Planter", "Collect Candy Planter", "Collect your Candy Planter!", "E Harvest Candy Planter",
                   "Harvest Candy Planter | Harvest Candy Planter", "HarvestCandyPlanter", "Harvest Candy Planter (100%)",
                   "Pick up the Candy Planter")
        self.check("ready", "Harvest Heat-Treated Planter", slot=Slot("Heat-Treated Planter", ROSE))
        self.check("ready", "Harvest The Planter Of Plenty", slot=Slot("The Planter of Plenty", ROSE))
        self.check("growing", "Harvest Candy Planter (45%)", "Harvest Candy Planter (1:20:00)", "Candy Planter growing, harvest in 45m",
                   "Harvest Candy Planter (not grown)")

    def test_as_the_game_words_it(self):
        """Pine Tree, 2026-12-27 02:51: two lines."""
        text = "Harvest the Blue Clay | Planter"
        self.check("ready", text, slot=Slot("Blue Clay Planter", PINE))
        self.check("growing", text + " (It's still growing)", text + " (Its still growing)",
                   slot=Slot("Blue Clay Planter", PINE))  # 2026-12-28 06:19
        self.check("another", text)
        self.check("leave", text, leave=[Slot("Blue Clay Planter", PINE)])
        self.check("leave", "Harvest the | Festive Planter")

    def test_anything_else(self):
        self.check("another", "Harvest Plastic Planter", "Harvest Tacky Planter", "Harvest Plast1c Planter", "Harvest Blue Clay Planter")
        self.check("another", "Harvest Blue Clay Planter", "Harvest Blu Clay Planter", slot=Slot("Red Clay Planter", ROSE))
        self.check("unnamed", "Harvest Planter", "Harvest your planter")
        self.check("ready", "Harvest Planter", ours=True)
        self.check("unnamed", "Harvest C ndy P anter", "Harvest Cundy Planter", "Harvest Some1's Candy Planter", "Buy Candy Planter",
                   "Candy Planter", "Trade Candy Planter", "Harvest Candy Planter for 5 Tickets", "Harvest Xyz Planter",
                   "Send Trade Request to CandyPlanter", "Harvest Candy Planter Robux", ours=True)
        self.check("other", "Make Honey", "Talk to Black Bear", "Open Shop", ours=True)
        self.check("unread", "", None, " | ", "a", ours=True)

    def test_the_players_own(self):
        """Not even when the macro thinks that it has placed one there itself."""
        own = [Slot(FESTIVE, STUMP), Slot("Tacky Planter", ROSE)]
        for ours in (False, True):
            for slot in (self.SLOT, Slot(CANDY, STUMP)):
                self.check("leave", "Harvest Festive Planter", "Harvest Festve Planter", "Harvest Fest1ve P1anter",
                           slot=slot, leave=own, ours=ours)
                self.check("leave", "Harvest Tacky Planter", slot=slot, leave=own, ours=ours)
            self.check("leave", "Harvest Festive Planter", leave=(), ours=ours)
            self.check("leave", "Harvest Planter", slot=Slot(CANDY, STUMP), leave=own, ours=ours)
        self.check("ready", "Harvest Candy Planter", slot=Slot(CANDY, STUMP), leave=own)
        self.check("ready", "Harvest Festive Planter", slot=Slot(FESTIVE, ROSE))

    def test_a_question_about_placing(self):
        for text in ("Place your Candy Planter here?", "Are you sure you want to plant this Candy Planter?", "Use this planter here?"):
            self.assertTrue(asks_to_plant(text, CANDY), text)
        self.assertTrue(asks_to_plant("Place your Ticket Planter here?", "Ticket Planter"))
        self.assertTrue(asks_to_plant("Place The Planter Of Plenty?", "The Planter of Plenty"))
        for text in ("", "Use this item?", "Place your Plastic Planter here?", "Place your Cundy Planter here?", "Buy a Candy Planter?",
                     "Harvest your Candy Planter?", "Place Candy Planter for 5 Tickets?", "Use a Red Balloon?",
                     "Replace the Candy Planter?", "Candy Planter or Plastic Planter?"):
            self.assertFalse(asks_to_plant(text, CANDY), text)

    def test_refusals(self):
        self.assertEqual(refusal(["You can only have", "3 Planters placed at once!"]), "three")
        self.assertEqual(refusal(["There is already a planter in this field!"]), "already")
        self.assertEqual(refusal(["You must be standing in a field to place a Planter."]), "field")
        self.assertIsNone(refusal(["You must be standing in a field to build a Sprinkler."]))
        self.assertIsNone(refusal(["+3 Honey", "+1 Treat (from Candy Planter)"]))


class Placing(unittest.TestCase):
    def after(self, rig, drags=1):
        self.assertFalse(rig.menu or rig.question, "something is still open")
        self.assertFalse(rig.ctx.state.get("items_open") or rig.ctx.state.get("question_open"))
        self.assertEqual(len(rig.drags), drags, rig.drags)
        self.assertEqual(rig.world.held, set())
        self.assertLessEqual(rig.world.keys, {"w", "a", "s", "d", "comma", "period", "pageup", "pagedown", "o", "e", "lmb"})
        self.assertIsNone(rig.ctx.vicious.steps)
        return rig

    def test_beside_the_sprinkler(self):
        rig = self.after(Rig().go())
        self.assertEqual((rig.result, rig.drags, rig.at), ("placed", [CANDY], "hive"))
        (planter, at, _grown), = rig.stands[PINE]
        self.assertEqual(planter, CANDY)
        self.assertAlmostEqual(math.hypot(*at), planters.BESIDE, delta=0.6)  # the sprinkler goes in the field's middle
        self.assertEqual((rig.record()["is"], rig.presses), ("standing", []))
        self.assertAlmostEqual(rig.hours(), 4, delta=0.05)
        self.assertEqual(rig.gathered, [])

    def test_each_kind_with_a_picture_and_no_other(self):
        for kind in (PLASTIC, "Tacky Planter", FESTIVE, "Ticket Planter"):
            with self.subTest(kind):
                self.assertEqual(self.after(Rig(slots=[(kind, ROSE)]).go()).drags, [kind])

    def test_a_kind_without_a_picture_is_found_by_its_name(self):
        rig = Rig(slots=[("Red Clay Planter", ROSE)])
        rig.names = lambda box, name: {(6, 692): "Blue Clay Planter", (81, 692): "Red Clay Planter"}.get(box[:2], name) \
            if rig.page else name
        rig.asks = lambda name: "Place your Red Clay Planter here?"
        rig.after_yes = lambda name: "+1"
        self.after(rig.go())
        x, y = 81, 692
        self.assertEqual(rig.result, "placed")
        at = rig.said("planter", step="drag")[0]["at"]
        self.assertTrue(x < at[0] < x + 69 and y + 150 < at[1] < y + 217)

    def test_not_in_the_menu(self):
        rig = Rig()
        rig.gone.add(CANDY)
        self.after(rig.go(), drags=0)
        self.assertEqual((rig.result, rig.hours() >= 0.4), ("none", True))

    def test_a_near_or_unread_name_is_never_dragged(self):
        for said in ("", "Cndy Planter", "Candy", "Tandy Planter", "Candy Planter Red", "Plastic Planter", "Planter", "Treat"):
            with self.subTest(said):
                rig = Rig()
                rig.names = lambda box, name: said if name == CANDY else name
                self.after(rig.go(), drags=0)
                self.assertIn(rig.result, ("none", "unsure"))

    def test_a_name_that_stays_is_never_believed(self):
        """As in our own picture: "Treat" stands over two balloons."""
        for name in (CANDY, None):  # left where the pointer was first, or under a cell beside the planters
            rig = Rig()
            rig.sticks = True
            rig.names = lambda box, own: name or own
            self.after(rig.go(), drags=0)
        for box in CELLS[1]:  # a name left over anywhere, and any cell under the pointer
            rig = Rig()
            rig.menu, rig.page, rig.sticks = True, 1, True
            x, y = planters.middle_of(box)
            rig.shown = x + 20, y - 26, CANDY
            page = planters.Shot(OPEN[1].crop(0, 150, 306, H), CELLS[1])
            self.assertFalse(planters.surely(rig.ctx, CANDY, box, page))
        rig = Rig()
        rig.names = lambda box, name: CANDY  # every cell says so
        self.after(rig.go(), drags=0)
        self.assertEqual(rig.result, "unsure")

    def test_a_name_read_only_once(self):
        rig, seen = Rig(), []

        def names(_box, name):
            if name == CANDY:
                seen.append(1)
                return name if len(seen) % 2 else "Red Balloon"
            return name
        rig.names = names
        self.after(rig.go(), drags=0)

    def test_never_an_item_we_know(self):
        """Whatever name shows: a strawberry stays where it is."""
        rig = Rig()
        berry = next(b for b in CELLS[1] if grid.item_in(PAGES[1], b) == "Strawberry")
        rig.gone.add(CANDY)
        rig.names = lambda box, name: CANDY if box == berry else name
        page = planters.Shot(OPEN[1].crop(0, 150, 306, H), CELLS[1])
        rig.menu, rig.page = True, 1
        rig.point(*planters.middle_of(berry))
        self.assertFalse(planters.surely(rig.ctx, CANDY, berry, page))

    def test_a_list_that_moved_before_the_drag(self):
        """The player scrolls it in a pause, after everything was read."""
        rig = Rig()

        def scroll():
            rig.page = 0
            rig.point(*rig.pointer)
        rig.moves_before_drag = scroll
        self.after(rig.go(), drags=0)
        self.assertEqual((rig.result, rig.record()["is"] == "doubt"), ("unsure", False))
        rig = Rig()
        rig.moves_before_drag = lambda: setattr(rig, "menu", False)
        rig.go()
        self.assertEqual(rig.drags, [])

    def test_yes_only_to_the_right_question(self):
        for text in ("Use this item?", "Place your Plastic Planter here?", "Buy a Candy Planter for 100 Tickets?", "x"):
            with self.subTest(text):
                rig = Rig()
                rig.asks = lambda _name: text
                self.after(rig.go())
                self.assertEqual((rig.result, rig.stands.get(PINE)), ("refused", None))
                self.assertEqual(rig.record()["is"], "free")
                self.assertGreater(rig.hours(), 3.9)

    def test_buttons_that_cannot_be_read(self):
        """Then the red one is clicked, which is No."""
        rig = Rig()
        rig.buttons = False
        self.after(rig.go())
        self.assertEqual((rig.result, rig.stands.get(PINE)), ("refused", None))

    def test_a_question_that_will_not_close_stays_for_the_player(self):
        rig = Rig()
        rig.asks, click = lambda _name: "Use this item?", rig.click
        rig.ctx.click = lambda x, y: click(x, y) if (x, y) == INVENTORY_BUTTON else rig.clicks.append((x, y))
        rig.go()
        self.assertIn("answer", rig.ctx.state["needs_you"])
        self.assertEqual((len(rig.drags), rig.at), (1, PINE))
        self.assertFalse(rig.task.ready(rig.ctx))

    def test_nobody_knows_what_came_of_a_drag(self):
        """Never another one: not in this visit, not in the next, not after a restart. Until one is seen there."""
        rig = Rig()
        rig.asks = lambda _name: None
        self.after(rig.go())
        self.assertEqual((rig.result, rig.record()["is"]), ("unknown", "doubt"))
        for _ in range(3):
            self.after(rig.go())
            self.assertEqual(rig.result, "missing")
        again = Rig(folder=rig.dir)
        self.after(again.go(), drags=0)
        again.stands[PINE] = [[CANDY, (3.0, 3.0), 0.0]]
        self.after(again.go())
        self.assertEqual((again.presses, again.drags), ([CANDY], [CANDY]))

    def test_broken_off_in_the_drag(self):
        """Stopped with the button down: the record says so already, and what is open is closed on the way back."""
        for stop in (BrokenOff("moved"), StopRequested()):
            rig = Rig()

            def stopped(_name):
                rig.question = ("plant", CANDY, "Place your Candy Planter here?")
                raise stop
            rig.asks = stopped
            self.assertRaises(StopRequested, rig.go)
            self.assertEqual((rig.record()["is"], len(rig.drags)), ("doubt", 1))
            clicks = len(rig.clicks)
            self.assertTrue(rig.menu and rig.ctx.state["items_open"] and rig.ctx.state["question_open"])
            errands.tidy(rig.ctx)
            self.assertFalse(rig.menu or rig.question)
            self.assertGreater(len(rig.clicks), clicks)
            self.assertNotIn(PINE, rig.stands)

    def test_tidy(self):
        rig = Rig()
        errands.tidy(rig.ctx)
        self.assertEqual(rig.clicks, [])  # nothing of ours is open
        rig = Rig(state={"items_open": True, "question_open": True})
        rig.at = "disconnected"
        errands.tidy(rig.ctx)
        self.assertEqual((rig.clicks, rig.ctx.state["items_open"], rig.ctx.state["question_open"]), ([], False, False))

    def test_a_question_that_never_reads_the_same_twice_gets_no_yes(self):
        rig, n = Rig(), []

        def read(crop, masks=None, plain=rig.ocr):
            if crop.width == 500 and rig.question:
                n.append(1)
                rig.question = ("plant", CANDY, f"Place your Candy Planter here {'abcdefgh'[len(n) % 8] * 4}?")
            return plain(crop, masks)
        rig.ctx.ocr = read
        self.after(rig.go())
        self.assertEqual((rig.result, rig.stands.get(PINE)), ("refused", None))

    def test_the_way_back_closes_what_is_open(self):
        rig, order = Rig(state={"items_open": True}), []
        with mock.patch.object(errands, "tidy", lambda ctx: order.append("tidy")), \
                mock.patch.object(live, "way_back", lambda *a: order.append("back")):
            live.bring_back(rig.ctx, None, None)
            rig.ctx.state.clear()
            live.bring_back(rig.ctx, None, None)
        self.assertEqual(order, ["tidy", "back", "back"])

    def test_the_game_says_no(self):
        for text, why in (("You can only have 3 Planters placed!", "three"), ("There is already a planter in this field!", "already"),
                          ("You must be standing in a field to place a planter", "field")):
            rig = Rig()
            rig.after_yes = lambda _planter: text
            self.after(rig.go())
            self.assertEqual((rig.result, rig.record()["is"]), (why, "free"))
            self.assertGreater(rig.hours(), 3.9)

    def test_a_death_with_the_menu_open(self):
        rig = Rig()

        def dies():
            if rig.menu and rig.page and not rig.deaths.died and rig.at == PINE:
                rig.deaths.look(lambda: True)
                rig.at = "hive"
        rig.on_wait = dies
        with mock.patch.object(planters, "walk_home", lambda ctx: ctx.state.update(where="hive")):
            rig.go()
        self.assertEqual((rig.result, rig.drags, rig.menu), ("died", [], False))

    def test_a_lost_connection(self):
        rig = Rig()
        rig.moves_before_drag = lambda: setattr(rig, "at", "disconnected")
        self.assertRaises(TaskFailed, rig.go)
        self.assertEqual(rig.drags, [])

    def test_the_drag_of_the_real_mouse(self):
        """wire_errands: sure() is asked after the last check that could wait, and a no moves nothing."""
        order, ctx = [], types.SimpleNamespace()
        ctx.controller = types.SimpleNamespace(check_stop=lambda: order.append("check"))
        drv = types.SimpleNamespace(game_window=lambda: (1, 10, 20, W, H), drag=lambda *a: order.append(a), game_frame=None)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(errands, "STATE_FILE", Path(d) / "s.json"):
            live.wire_errands(ctx, {}, drv, None)
        self.assertFalse(ctx.drag(1, 2, 3, 4, lambda: order.append("sure")))
        self.assertEqual(order, ["check", "check", "sure"])
        self.assertTrue(ctx.drag(1, 2, 3, 4, lambda: True))
        self.assertTrue(ctx.drag(1, 2, 3, 4))
        self.assertEqual(order[-1], (11, 22, 13, 24))


class Collecting(unittest.TestCase):
    after = Placing.after

    def test_collected_placed_again_and_gathered(self):
        for at in ((0, 0), (-7, 6), (6, -8)):  # wherever the player has put it
            with self.subTest(at):
                rig = self.after(Rig({PINE: [(CANDY, at, 0)]}).go())
                self.assertEqual((rig.result, rig.presses, rig.drags), ("collected, placed", [CANDY], [CANDY]))
                self.assertEqual((rig.gathered, rig.trips), ([(PINE, 1.5)], ["gtf_pine_tree"]))
                self.assertEqual((rig.at, len(rig.stands[PINE]), rig.record()["is"]), ("hive", 1, "standing"))
                self.assertTrue(rig.ctx.state["need_convert"])

    def test_the_search_stays_in_the_field_and_misses_nothing(self):
        for field in planters.data()["nectar"]:
            x0, y0, x1, y1 = edges(field, planters.INSIDE)
            (mx, my), (wide, long) = field_middle(field), field_half(field)
            first = beside(field, (mx, my))
            places = search_places(field, first)
            self.assertEqual(places[0], first)
            self.assertTrue(all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in places), field)
            self.assertGreaterEqual(abs(first[0] - mx), 4)
            for i in range(9):
                for j in range(9):
                    p = mx + wide * (i - 4) / 4.5, my + long * (j - 4) / 4.5
                    self.assertLess(min(math.dist(p, q) for q in places), 4.0, (field, p))

    def test_without_gathering(self):
        rig = self.after(Rig({PINE: [(CANDY, (0, 0), 0)]}, minutes=0).go())
        self.assertEqual((rig.result, rig.gathered, rig.trips), ("collected, placed", [], ["gtf_pine_tree", "wf_pine_tree"]))

    def test_no_gathering_when_it_is_night_or_the_run_ends(self):
        rig = Rig({PINE: [(CANDY, (0, 0), 0)]})
        rig.ctx.hunt = types.SimpleNamespace(due=lambda ctx: True)
        self.assertEqual(self.after(rig.go()).gathered, [])
        rig = Rig({PINE: [(CANDY, (0, 0), 0)]})
        rig.ctx.deadline = 150
        self.assertEqual(self.after(rig.go()).gathered, [])

    def test_not_grown(self):
        """No, and there again when it should be."""
        for text, hours in (("Harvest it anyway?", 0.4), ("It is only 25% grown. Harvest anyway?", 3.0),
                            ("Fully grown in 1h 30m. Harvest anyway?", 1.5), ("99% grown. Harvest anyway?", LEAST_S / 3600)):
            with self.subTest(text):
                rig = Rig({PINE: [(CANDY, (0, 0), 9e9)]})
                rig.not_grown = text
                self.after(rig.go(), drags=0)
                self.assertEqual((rig.result, rig.presses, len(rig.stands[PINE])), ("growing", [CANDY], 1))
                self.assertAlmostEqual(rig.hours(), hours, delta=0.03)
                self.assertFalse(rig.task.ready(rig.ctx))

    def test_a_prompt_that_says_it_is_not_grown_gets_no_e(self):
        rig = Rig({PINE: [(CANDY, (0, 0), 9e9)]})
        rig.prompts = lambda planter, grown: f"Harvest {planter} (2:00:00)"
        self.after(rig.go(), drags=0)
        self.assertEqual((rig.result, rig.presses), ("growing", []))
        self.assertAlmostEqual(rig.hours(), 2, delta=0.02)

    def test_a_red_prompt_or_one_without_its_key(self):
        for sign in ("red", "key"):
            rig = Rig({PINE: [(CANDY, (0, 0), 0)]})

            def prompt(rig=rig, sign=sign, plain=rig.prompt):
                text = PromptText(plain())
                text.red, text.key = sign == "red", sign != "key"
                return text
            rig.ctx.prompt = prompt
            rig.gone.add(CANDY)
            self.after(rig.go(), drags=0)
            self.assertEqual(rig.presses, [])

    def test_the_players_festive_planter_in_stump(self):
        """Never E: not standing on it, whatever slot sends the macro there, whatever it thinks it has placed itself."""
        stands = {STUMP: [(FESTIVE, (5.0, 0), 0), (FESTIVE, (0, 0), 0)]}
        for slot in ((CANDY, STUMP), (PLASTIC, STUMP)):
            for leave in ((), [(FESTIVE, STUMP)], [("", STUMP)]):
                for wording in ("Harvest {}", "Harvest Planter", "Collect your planter", "Harvest Fest ve Planter", "Harvest F st ve P anter"):
                    for ours in (False, True):
                        with self.subTest(slot=slot, leave=leave, wording=wording, ours=ours):
                            if ours and "{}" not in wording and "st ve" not in wording and not leave:
                                continue  # it has placed one there, and nothing says that this is another
                            rig = Rig(stands, slots=[slot], leave=leave)
                            rig.prompts = lambda planter, grown: wording.format(planter)
                            rig.after_yes = lambda _p: "There is already a planter in this field!"
                            if ours:
                                rig.task.keep(rig.ctx, rig.task.slots[0], 0, **{"is": "standing"}, placed=NOW, grown=NOW)
                            rig.go()
                            self.assertEqual((rig.presses, len(rig.stands[STUMP])), ([], 2))

    def test_another_planter_there(self):
        rig = self.after(Rig({PINE: [(PLASTIC, (0, 0), 0)]}).go(), drags=0)
        self.assertEqual((rig.result, rig.presses), ("another", []))
        self.assertGreater(rig.hours(), 3.9)

    def test_a_festive_planter_that_a_slot_asks_for(self):
        rig = self.after(Rig({ROSE: [(FESTIVE, (0, 0), 0)]}, slots=[(FESTIVE, ROSE)]).go())
        self.assertEqual((rig.result, rig.presses, rig.drags), ("collected, placed", [FESTIVE], [FESTIVE]))

    def test_one_that_is_used_up_is_not_placed_twice(self):
        """Placed by the macro, and its prompt isn't found: the menu has more of them, but that one may well stand."""
        rig = self.after(Rig(slots=[(FESTIVE, ROSE)]).go())
        rig.prompts = lambda planter, grown: ""
        for _ in range(2):
            self.after(rig.go())
            self.assertEqual(rig.result, "missing")

    def test_without_collecting(self):
        rig = self.after(Rig({PINE: [(CANDY, (0, 0), 0)]}, collect=False).go(), drags=0)
        self.assertEqual((rig.result, rig.presses, rig.gathered), ("standing", [], []))
        self.assertAlmostEqual(rig.hours(), 2, delta=0.02)
        rig.stands[PINE].clear()  # the player has collected it
        rig.gone.clear()
        self.assertEqual(self.after(rig.go()).result, "placed")

    def test_an_e_that_gets_lost(self):
        rig, lost = Rig({PINE: [(CANDY, (0, 0), 0)]}), [1]
        press = rig.world.on_e
        rig.world.on_e = lambda: lost.pop() if lost else press()
        self.assertEqual(self.after(rig.go()).result, "collected, placed")


class When(unittest.TestCase):
    def test_a_restart_keeps_the_times(self):
        rig = Rig().go()
        again = Rig(folder=rig.dir)
        again.clock.sleep(rig.clock.now())
        self.assertEqual(again.record(), rig.record())
        again.ctx.state["need_convert"] = False
        self.assertFalse(again.task.ready(again.ctx))
        again.clock.sleep(3.9 * 3600)
        self.assertFalse(again.task.ready(again.ctx))
        again.clock.sleep(0.2 * 3600)
        self.assertTrue(again.task.ready(again.ctx))

    def test_damaged_records_and_the_other_entries(self):
        rig = Rig()
        rig.errands.path.write_text('{"errands": {"glue": {"done": 1, "next": 5}}, "planters": {"a": 1, "b": {"is": "standing"}, '
                                    '"Candy Planter@Pine Tree": {"is": "standing", "seen": "x", "next": 1}}, "talks": {}}')
        self.assertIsNone(rig.record())
        self.assertTrue(rig.task.ready(rig.ctx))
        rig.task.keep(rig.ctx, rig.task.slots[0], 50, **{"is": "standing"})
        fresh = ErrandState(rig.errands.path)
        self.assertEqual(fresh.planter("Candy Planter@Pine Tree")["next"], NOW + 50)
        self.assertEqual(fresh._entries(fresh._load()), {"glue": (1, 5)})
        fresh.mark("glue", NOW)
        self.assertIsNotNone(fresh.planter("Candy Planter@Pine Tree"))

    def test_a_clock_set_back(self):
        rig = Rig()
        rig.errands.keep_planter(key_of(rig.task.slots[0]), {"is": "standing", "seen": NOW + 9e6, "next": NOW + 9e6, "placed": None,
                                                             "grown": None})
        self.assertTrue(rig.task.ready(rig.ctx))

    def test_only_from_the_hive_and_not_before_a_hunt_or_the_end(self):
        rig = Rig()
        self.assertTrue(rig.task.ready(rig.ctx))
        for change in ({"where": "field"}, {"need_convert": True}, {"needs_you": "x"}, {"facing_unknown": True}):
            state, rig.ctx.state = rig.ctx.state, {"where": "hive", **change}
            self.assertFalse(rig.task.ready(rig.ctx), change)
            rig.ctx.state = state
        rig.ctx.hunt = types.SimpleNamespace(due=lambda ctx: True)
        self.assertFalse(rig.task.ready(rig.ctx))
        rig.ctx.hunt, rig.ctx.deadline = None, 400
        self.assertFalse(rig.task.ready(rig.ctx))

    def test_a_stay_ends_only_after_a_while(self):
        rig = Rig()
        self.assertIsNone(rig.task.calls_home(rig.ctx))
        rig.task.keep(rig.ctx, rig.task.slots[0], 100, **{"is": "standing"})
        for wait, called in ((90, False), (60, False), (errands.PATIENCE_S, True)):
            rig.clock.sleep(wait)
            self.assertEqual(bool(rig.task.calls_home(rig.ctx)), called)
        rig.ctx.deadline = rig.clock.now() + 500
        self.assertIsNone(rig.task.calls_home(rig.ctx))

    def test_the_longest_waiting_first(self):
        rig = Rig(slots=[(CANDY, PINE), (PLASTIC, ROSE)])
        self.assertEqual(rig.task.due(rig.ctx), (CANDY, PINE))
        rig.task.keep(rig.ctx, rig.task.slots[1], 0, **{"is": "standing"})
        rig.clock.sleep(10)
        self.assertEqual(rig.task.due(rig.ctx), (PLASTIC, ROSE))

    def test_a_visit_that_fails_is_not_repeated_at_once(self):
        rig = Rig()
        rig.ctx.runner.run = mock.Mock(side_effect=TaskFailed("no cannon"))
        self.assertRaises(TaskFailed, rig.go)
        self.assertGreater(rig.hours(), 0.1)


class Wired(unittest.TestCase):
    def settings(self, *slots, **changed):
        s = copy.deepcopy(DEFAULTS)
        s["planters"].update(on=True, **changed)
        for mine, (planter, field, leave) in zip(s["planters"]["slots"], slots):
            mine.update(planter=planter, field=field, leave=leave)
        return s

    def make(self, s, **state):
        self.events, clock = [], FakeClock()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ctx = types.SimpleNamespace(state=state, log=lambda e, **i: self.events.append((e, i)), now=lambda: NOW + clock.now(),
                                    deadline=None, controller=Controller(RecordingBackend(clock), clock),
                                    errands=ErrandState(Path(folder.name) / "s.json"))
        fields, names = load_fields(), route_names()
        gather = live.gather_task(s, s["field"], names, fields)
        return ctx, live.make_tasks(ctx, s, gather, names, fields, lambda only=None: [])

    def test_the_slots(self):
        ways = dict.fromkeys(load_fields(), "x")
        s = self.settings((CANDY, PINE, False), (FESTIVE, STUMP, True), ("", "", False))
        self.assertEqual(sort_out(s, ways), ([(CANDY, PINE)], [(FESTIVE, STUMP)], []))
        for second in ((PLASTIC, PINE, False), (CANDY, ROSE, False), ("Clay Planter", ROSE, False), (PLASTIC, "Nowhere", False)):
            mine, leave, wrong = sort_out(self.settings((CANDY, PINE, False), second), ways)
            self.assertEqual((mine, leave, len(wrong)), ([(CANDY, PINE)], [], 1), second)
        for own in (FESTIVE, "", "whatever"):  # before or after it
            for slots in (((CANDY, STUMP, False), (own, STUMP, True)), ((own, STUMP, True), (CANDY, STUMP, False))):
                mine, _leave, wrong = sort_out(self.settings(*slots), ways)
                self.assertEqual((mine, len(wrong)), ([], 1))

    def test_off_or_nothing_to_do(self):
        off = self.settings((CANDY, PINE, False))
        off["planters"]["on"] = False
        for s in (copy.deepcopy(DEFAULTS), self.settings(), self.settings((FESTIVE, STUMP, True)), off):
            self.assertNotIn("planters", [t.name for t in self.make(s)[1]])

    def test_among_the_tasks(self):
        s = self.settings((CANDY, PINE, False), (FESTIVE, STUMP, True), gather_minutes=2)
        s["dispensers"]["wealth_clock"] = s["vicious"]["on"] = True
        s["hive_bees"] = 50
        for mode in ("field", "quests"):
            s["mode"] = mode
            ctx, tasks = self.make(s)
            order = [t.name for t in sorted(tasks, key=lambda t: -t.priority)]
            self.assertEqual(order[:4], ["convert", "vicious bee", "dispensers", "planters"])
            task = next(t for t in tasks if t.name == "planters")
            self.assertEqual((task.slots, task.leave, task.collect, task.gather_minutes),
                             ([(CANDY, PINE)], [(FESTIVE, STUMP)], True, 2))
            gather = task.make_gather(PINE, 2)
            self.assertEqual((gather.field, gather.max_s, gather.stay, gather.check), (PINE, 120, False, None))
            self.assertTrue(task.rest_s)

    def test_a_long_stay_hears_of_them(self):
        s = self.settings((CANDY, PINE, False))
        ctx, tasks = self.make(s)
        gather, task = tasks[-1], next(t for t in tasks if t.name == "planters")
        self.assertIsNone(gather.check(ctx))
        self.assertTrue(gather.stay)
        task.keep(ctx, task.slots[0], 0, **{"is": "standing"})
        ctx.controller.clock.sleep(errands.PATIENCE_S + 1)
        self.assertIn(CANDY, gather.check(ctx))
        s["mode"] = "quests"
        ctx, tasks = self.make(s)
        self.assertIsNotNone(tasks[-1].errand)

    def test_the_commands(self):
        ways = live.planter_ways(DEFAULTS, route_names())
        s = self.settings((CANDY, PINE, False), (FESTIVE, STUMP, True))
        for what, planter, field in (("collect", None, STUMP), ("place", CANDY, STUMP), ("collect", None, ROSE),
                                     ("place", "Clay Planter", ROSE), ("place", CANDY, "Nowhere")):
            self.assertRaises(ValueError, planters.one_visit(what, planter, field), None, s, ways, None)
        task = planters.one_visit("collect", None, PINE)(None, s, ways, None)
        self.assertEqual((task.slots, task.leave, task.collect, task.may_place), ([(CANDY, PINE)], [(FESTIVE, STUMP)], True, False))
        task = planters.one_visit("place", "plastic planter", ROSE)(None, s, ways, None)
        self.assertEqual((task.slots, task.collect, task.may_place), ([(PLASTIC, ROSE)], False, True))

    def test_a_refused_trial_touches_nothing(self):
        s = self.settings((FESTIVE, STUMP, True))
        with mock.patch.object(live, "ScreenDriver", side_effect=AssertionError("the game was touched")):
            self.assertRaises(ValueError, live.run.__wrapped__, s, trial=planters.one_visit("collect", None, STUMP))

    def test_look_drags_nothing(self):
        for everything in (False, True):
            rig, out = Rig(), []
            self.assertEqual(planters.show_names(rig.ctx, everything, out.append), 0)
            self.assertEqual((rig.drags, rig.menu, rig.question), ([], False, None))
            self.assertEqual(any(CANDY in text for text in out), not everything)

    def test_convert_is_not_held_up(self):
        ctx, tasks = self.make(self.settings((CANDY, PINE, False)))
        self.assertIsNone(next(t for t in tasks if isinstance(t, ConvertTask)).errand)


if __name__ == "__main__":
    unittest.main()
