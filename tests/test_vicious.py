"""The hunt for the Vicious Bee: what it reads of the game (in words and colours as in pictures of December 2026, with
made-up players), when it goes, and whole nights of a pretend character in pretend fields."""

import copy
import math
import random
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend, StopRequested
from bss.core.png import load_png
from bss.macro import live, lookout, quests, vicious
from bss.macro.crab import CrabWatch, Steps
from bss.macro.died import DeathWatch
from bss.macro.dryrun import route_names
from bss.macro.engine import TaskFailed, load_fields
from bss.macro.errands import ErrandState
from bss.macro.middle import Found
from bss.macro.movement import Walker
from bss.macro.session import Tally, hunted
from bss.macro.settings import DEFAULTS, field_half, field_middle, natro_field
from bss.macro.tasks import HOP, NIGHT, ConvertTask, GatherTask, QuestTask
from bss.macro.vicious import FIELDS, HuntTask, ViciousWatch, edges, heard, night_in, search_way
from tests.test_died import PICTURES
from tests.test_leash import World

NAMES = {"Clover": "Clover Field", "Spider": "Spider Field", "Cactus": "Cactus Field", "Rose": "Rose Field",
         "Mountain Top": "Mountain Top Field", "Pepper": "Pepper Patch"}


def attack(field, gifted=""):
    """As the reader gives it: the long message in two lines."""
    return [f"A {gifted}Vicious Bee is attacking Some Body (xx_Some_", f"Body_xx) in the {NAMES[field]}!"]


class Night(unittest.TestCase):
    def test_real_pictures(self):
        """Of fields in December 2026, as few pixels of them as it looks at: with the sky and the ground to be seen, amid
        bubbles and numbers, in the night the macro missed, and by day behind a dark tree."""
        for name in ("night_open", "night_effects", "night_missed", "day_effects"):
            part = load_png(PICTURES / f"{name}.png")
            data = bytearray(Frame.solid(160, 84, (255, 255, 255)).bgra)  # what is outside doesn't count
            for r in range(part.height):
                at = ((11 + r) * 160 + 28) * 4
                data[at:at + part.width * 4] = part.bgra[r * part.width * 4:(r + 1) * part.width * 4]
            self.assertIs(night_in(Frame(160, 84, bytes(data))), name != "day_effects", name)

    def test_the_same_in_any_window(self):
        for w, h in ((960, 504), (1920, 1009), (2560, 1400)):
            sky = Frame.solid(w, h, (90, 92, 110)).with_rect(0, 0, w, h // 2, (5, 5, 12))
            self.assertFalse(night_in(sky), "no green in it")
            for green in ((17, 71, 29), (23, 72, 31)):
                self.assertTrue(night_in(sky.with_rect(0, h // 2, w, h // 4, green)))

    def test_what_is_only_dark(self):
        self.assertIsNone(night_in(Frame.solid(960, 504, (16, 12, 25))), "the hive's wall")
        self.assertFalse(night_in(Frame.solid(960, 504, (20, 70, 30)).with_rect(0, 0, 960, 252, (90, 170, 230))),
                         "a tree by day")
        self.assertIsNone(night_in(Frame.solid(960, 504, (5, 5, 5)).with_rect(0, 252, 960, 80, (20, 70, 30))), "nearly all black")

    def test_no_picture_to_speak_of(self):
        self.assertIsNone(night_in(Frame(0, 0, b"")))


class Feed(unittest.TestCase):
    def test_an_attack(self):
        for field in FIELDS:
            self.assertEqual(heard(attack(field)), [("attacking", field, False)])
            self.assertEqual(heard(attack(field, "Gifted ")), [("attacking", field, True)])

    def test_slips_of_the_reader(self):
        for name in ("Viclous Bee", "Vlcious 8ee", "Vicous Bee", "ViciousBee", "Vicious Bce"):
            self.assertEqual(heard([f"{name} is attacklng Some Body in the Rose Fie1d!"]),
                             [("attacking", "Rose", False)], name)

    def test_the_end(self):
        self.assertEqual(heard(["Vicious Bee has been defeated!"]), [("defeated", None, False)])
        self.assertEqual(heard(["Gifted Vicious Bee has been defeated!"]), [("defeated", None, True)])
        self.assertEqual(heard(["The Vicious Bee has left."]), [("left", None, False)])
        self.assertEqual(heard(["Defeated Vicious Bee! (+1 Battle Point)"]), [("own", None, False)])

    def test_one_after_the_other(self):
        self.assertEqual([h.kind for h in heard(attack("Pepper") + ["Vicious Bee has been defeated!"])],
                         ["attacking", "defeated"])

    def test_nothing_of_it(self):
        for lines in ([], [""], ["Defeated Rhino Beetle! (+1 Battle Point)"],
                      ["Ladybug is attacking Some Body in the Rose Field"],
                      ["+1,234 Honey (Rose Field)"], ["Some Body: is the vicious one here"]):
            self.assertEqual(heard(lines), [], lines)

    def test_a_field_that_is_not_read_yet(self):
        self.assertEqual(heard(attack("Rose")[:1]), [])


class Ways(unittest.TestCase):
    def test_no_leg_leaves_the_field(self):
        """Both ends of every straight leg inside: then all of it is."""
        for field, (_bees, (rounds, _wide, _apart)) in FIELDS.items():
            x0, y0, x1, y1 = edges(field)
            way = [(0.0, 0.0), *search_way(field), (0.0, 0.0)]
            for (ax, ay), (bx, by) in zip(way, way[1:]):
                for x, y in ((ax, ay), (bx, ay), (bx, by)):  # go() walks to the side first
                    self.assertTrue(x0 - 1e-6 <= x <= x1 + 1e-6 and y0 - 1e-6 <= y <= y1 + 1e-6, (field, x, y))
            self.assertEqual(len(way), 3 + 2 * (2 * rounds + 1))

    def test_it_comes_near_every_place(self):
        """At most 6 tiles, away from the edges."""
        for field in FIELDS:
            way, (x0, y0, x1, y1) = search_way(field), edges(field)
            on = [(a[0] + (b[0] - a[0]) * i / 40, a[1] + (b[1] - a[1]) * i / 40) for a, b in zip(way, way[1:])
                  for i in range(41)]
            x, y = field_middle(field)
            for at in ((x, y), ((x0 + x) / 2, (y0 + y) / 2), ((x1 + x) / 2, (y1 + y) / 2)):
                self.assertLess(min(math.dist(at, p) for p in on), 6, (field, at))


class Watch(unittest.TestCase):
    def test_reads_only_during_a_hunt_and_outlives_a_failed_look(self):
        reads, began = [], threading.Event()

        def read():
            reads.append(1)
            if len(reads) == 1:
                raise OSError("no picture")
            began.set()
            return attack("Spider")
        with mock.patch.object(ViciousWatch, "EVERY", 0.01), ViciousWatch(lambda: read) as watch:
            self.assertFalse(began.wait(0.1))
            self.assertEqual(reads, [])
            watch.begin()
            self.assertTrue(began.wait(5))
            for _ in range(500):
                if watch.where:
                    break
                threading.Event().wait(0.01)
            self.assertEqual(watch.where, "Spider")
        self.assertFalse(watch._thread.is_alive())

    def test_not_in_a_pause(self):
        reads = []
        with mock.patch.object(ViciousWatch, "EVERY", 0.01), \
                ViciousWatch(lambda: lambda: reads.append(1), paused=lambda: True) as watch:
            watch.begin()
            threading.Event().wait(0.1)
        self.assertEqual(reads, [])

    def test_a_new_hunt_forgets_the_last(self):
        watch = ViciousWatch(None)
        watch.hear(attack("Rose"))
        self.assertIsNone(watch.where)  # no hunt
        watch.begin()
        watch.hear(attack("Rose", "Gifted ") + ["Defeated Gifted Vicious Bee!"])
        self.assertEqual((watch.where, watch.over, watch.gifted, watch.own), ("Rose", "defeated", True, True))
        watch.begin()
        self.assertEqual((watch.where, watch.over, watch.gifted, watch.own), (None, None, False, False))


HALF = {field: field_half(field) for field in FIELDS}


def ways(*fields):
    return {f: f"gtf_{f.lower().replace(' ', '_')}" for f in fields or FIELDS}


class Rig:
    """A pretend character that is walked by the keys, fields as big as the macro thinks, and a feed read once a second.
    bee: the field it hides in, and where, from the field's middle. feed(rig, now) may say more."""

    def __init__(self, hunt, bee=("Rose", (3, 3)), lasts=60, kills=0, ends="Vicious Bee has been defeated!"):
        self.clock, self.hunt, self.bee, self.lasts, self.kills, self.ends = FakeClock(), hunt, bee, lasts, kills, ends
        self.world = World(self.clock, (0, 0), (0, 0), 0, random.Random(1))
        self.world.rng = mock.Mock(
            **{"choice.return_value": 1.0, "uniform.return_value": 9.0, "gauss.return_value": 1.0})
        self.at, self.trips, self.events, self.hit, self.lines, self.beyond = "hive", [], [], None, [], -99.0
        self.lmb, self.deaths_seen, self.next_look = [], 0, 0.0
        c = self.c = Controller(self.world, self.clock, threading.Event())
        c.STEP = 0.05
        self.watch = ViciousWatch(None)

        def detect(name):
            return self.at == "hive" if name in ("hive_banner", "backpack_empty") else False
        self.ctx = types.SimpleNamespace(
            state={"where": "hive"}, controller=c, deadline=None, hunt=hunt,
            log=lambda e, **i: self.events.append((e, i)), walker=Walker(c, lambda: 27.0),
            runner=types.SimpleNamespace(run=self.run), aim_mouse=lambda: None)
        self.ctx.detect = type("Detect", (), {"value": staticmethod(detect), "__call__": lambda _self, n: detect(n)})()
        self.deaths = DeathWatch(None, log=self.ctx.log, now=self.clock.now)
        live.wire_watches(self.ctx, self.deaths, CrabWatch(None, now=self.clock.now), lambda: None, self.watch)
        check = c.interrupt

        def interrupt():
            self.play()
            check()
        c.interrupt = interrupt

    def place(self):
        """In tiles from the field's middle, on its arrival view."""
        self.world.advance()
        return self.world.x, self.world.y

    def play(self):
        now = self.clock.now()
        if self.at in FIELDS and self.watch.steps:
            self.beyond = max(self.beyond, self.world_beyond())
            if self.hit is None and self.at == self.bee[0] and math.dist(self.place(), self.bee[1]) < 6:
                self.hit, self.lines = now, attack(self.at)
            elif self.hit is not None and self.kills and now - self.hit > 5:
                self.kills, self.hit, self.lines = self.kills - 1, None, []
                self.deaths.look(lambda: True)
                self.at, self.deaths_seen = "hive", self.deaths_seen + 1
                return
            elif self.hit is not None and now - self.hit > self.lasts:
                self.lines = [self.ends]
        if now >= self.next_look:
            self.next_look = now + 1
            self.watch.hear(self.lines)

    def world_beyond(self):
        half = HALF[self.at]
        x, y = self.place()
        return max(abs(x) - half[0], abs(y) - half[1])

    def run(self, name, *_part):
        self.trips.append(name)
        self.c.wait(20)
        field = next((f for f, way in ways().items() if way == name), None)
        if field:
            self.at, middle = field, field_middle(field)
            self.world.advance()
            self.world.x, self.world.y, self.world.turn = -middle[0], -middle[1], -natro_field(field)[0]
        elif name.startswith("wf_"):
            assert self.world.held == set()
            assert self.world.turn % 8 == -natro_field(self.at)[0] % 8, "the camera isn't turned back"
            off = math.dist(self.place(), [-v for v in field_middle(self.at)])
            assert off < 1, f"the way home begins {off:.1f} tiles away"
            self.at = "hive"

    def go(self):
        self.hunt.night = self.clock.now() - 10
        self.hunt.run(self.ctx)
        return self

    def said(self, event):
        return [i for e, i in self.events if e == event]

    @property
    def result(self):
        return self.said("vicious")[-1]["result"]


class Hunt(unittest.TestCase):
    def after(self, rig):
        """What is true after every hunt."""
        self.assertEqual((rig.at, rig.ctx.state["where"], rig.ctx.state["need_convert"]), ("hive", "hive", True))
        self.assertEqual((rig.world.held, rig.c.held), (set(), set()))
        self.assertFalse(rig.watch.on or rig.watch.steps)
        self.assertLess(rig.beyond, 0, "it left the field")
        self.assertTrue(rig.hunt.hunted)
        self.assertEqual(rig.hunt.done_at, rig.clock.now())
        return rig

    def test_found_and_defeated_in_every_field(self):
        for field in FIELDS:
            with self.subTest(field):
                rig = self.after(Rig(HuntTask(ways(field)), bee=(field, (0, 0))).go())
                self.assertEqual((rig.result, rig.hunt.vain), ("defeated", 0))
                self.assertEqual([i["field"] for i in rig.said("found")], [field])

    def test_one_field_after_the_other(self):
        rig = self.after(Rig(HuntTask(ways("Clover", "Spider"))).go())
        self.assertEqual([i["field"] for i in rig.said("hunt")], ["Clover", "Spider"])
        self.assertEqual(rig.trips, ["gtf_clover", "wf_clover", "gtf_spider", "wf_spider"])
        self.assertEqual((rig.result, rig.hunt.vain), ("nothing", 1))
        self.assertEqual(rig.hunt.order(), ["Clover", "Spider"])
        rig.hunt.last = "Clover"
        self.assertEqual(rig.hunt.order(), ["Spider", "Clover"])

    def test_no_new_field_when_the_spike_is_gone(self):
        rig = self.after(Rig(HuntTask(ways()), bee=("none", None)).go())
        self.assertLess(len(rig.said("hunt")), 6)
        self.assertLess(rig.clock.now(), 450)

    def test_heard_that_it_is_in_another_field(self):
        rig = Rig(HuntTask(ways("Clover", "Spider", "Pepper")), bee=("none", None))
        rig.lines = attack("Pepper")
        play = rig.play

        def ends():
            if rig.at == "Pepper" and rig.said("found") and rig.clock.now() > 120:
                rig.lines = ["Vicious Bee has been defeated!"]
            play()
        rig.play = ends
        self.after(rig.go())
        self.assertEqual([i["field"] for i in rig.said("hunt")], ["Clover", "Pepper"], "it was on the way already")
        self.assertEqual(rig.result, "defeated")

    def test_somewhere_it_does_not_go(self):
        rig = Rig(HuntTask(ways("Clover")), bee=("none", None))
        rig.lines = attack("Pepper")
        rig.go()
        self.after_no_trip(rig, "elsewhere")

    def test_others_were_faster(self):
        rig = Rig(HuntTask(ways("Clover", "Rose")), bee=("none", None))
        rig.lines = ["Vicious Bee has been defeated!"]
        self.after(rig.go())
        self.assertEqual((rig.result, len(rig.said("hunt"))), ("taken", 1))

    def after_no_trip(self, rig, result):
        self.assertEqual((rig.at, rig.result), ("hive", result))
        self.assertLessEqual(len(rig.said("hunt")), 1)
        self.assertFalse(rig.said("found"))

    def test_killed_once_goes_back_twice_does_not(self):
        rig = self.after(Rig(HuntTask(ways("Rose", "Pepper")), bee=("Rose", (0, 0)), kills=1).go())
        self.assertEqual([i["field"] for i in rig.said("hunt")], ["Rose", "Rose"])
        self.assertEqual((rig.result, rig.deaths_seen), ("defeated", 1))
        rig = self.after(Rig(HuntTask(ways("Rose", "Pepper")), bee=("Rose", (0, 0)), kills=5).go())
        self.assertEqual((rig.result, rig.deaths_seen, len(rig.said("hunt"))), ("died", 2, 2))
        self.assertEqual(rig.hunt.vain, 1)

    def test_a_way_that_fails_is_not_tried_first_again(self):
        """Every hunt began with that field, and no other was ever searched."""
        rig = Rig(HuntTask(ways("Clover", "Rose")), bee=("none", None))
        run = rig.ctx.runner.run

        def fails(name, *part):
            if name == "gtf_clover":
                raise TaskFailed("no cannon")
            run(name, *part)
        rig.ctx.runner.run = fails
        self.assertRaises(TaskFailed, rig.go)
        self.assertEqual((rig.hunt.order(), rig.hunt.vain, rig.watch.on), (["Rose", "Clover"], 1, False))
        self.assertEqual(rig.hunt.done_at, rig.clock.now())
        rig.at, rig.ctx.state["where"] = "hive", "hive"
        self.assertRaises(TaskFailed, rig.go)
        self.assertEqual([i["field"] for i in rig.said("hunt")], ["Clover", "Rose", "Clover"])

    def test_a_lost_connection_ends_the_fight_and_the_way_home(self):
        for lost_at, found in ((23, False), (60, True)):
            with self.subTest(lost_at):
                rig = Rig(HuntTask(ways("Rose")), bee=("Rose", (0, 0)) if found else ("none", None), lasts=9e9)
                detect = rig.ctx.detect.value
                rig.ctx.detect = lambda n: rig.clock.now() > lost_at if n == "disconnected" else detect(n)
                with self.assertRaisesRegex(TaskFailed, "disconnected"):
                    rig.go()
                self.assertEqual((bool(rig.said("found")), rig.trips), (found, ["gtf_rose"]))
                self.assertLess(rig.clock.now(), 80)
                self.assertEqual((rig.world.held, rig.c.held, rig.ctx.walker.late), (set(), set(), None))

    def test_after_a_pause_the_fight_is_over_sooner(self):
        rig = Rig(HuntTask(ways("Rose")), bee=("Rose", (0, 0)), lasts=9e9)
        play, paused = rig.play, []

        def pause():
            play()
            if rig.said("found") and not paused:
                paused.append(rig.clock.now())
                rig.hunt.time_passed(600)
        rig.play = pause
        self.after(rig.go())
        self.assertEqual(rig.result, "timeout")
        self.assertLess(rig.clock.now() - paused[0], 45)
        self.assertIsNone(rig.hunt.until)

    def test_a_message_that_comes_just_after_the_search(self):
        """It is heard while the character stands there a moment, or on the way home; then it goes back, once."""
        for after, trips in ((1, 1), (10, 2)):
            with self.subTest(after):
                rig = Rig(HuntTask(ways("Rose")), bee=("none", None))
                play, end, found = rig.play, [], []
                go = rig.hunt.go

                def goes(ctx, goal):
                    go(ctx, goal)
                    if goal == (0.0, 0.0) and not end:
                        end.append(rig.clock.now())

                def late():
                    if end and rig.clock.now() > end[0] + after:
                        rig.lines = attack("Rose")
                    if rig.said("found"):
                        found.append(rig.clock.now())
                        if found[-1] > found[0] + 20:
                            rig.lines = ["Vicious Bee has been defeated!"]
                    play()
                rig.play = late
                with mock.patch.object(rig.hunt, "go", goes):
                    self.after(rig.go())
                self.assertEqual((rig.result, len(rig.said("hunt"))), ("defeated", trips))

    def test_goes_back_only_once(self):
        rig = Rig(HuntTask(ways("Rose")), bee=("none", None))
        with mock.patch.object(rig.hunt, "visit", lambda ctx, field: (setattr(rig.watch, "where", field), "nothing")[1]):
            rig.go()
        self.assertEqual((len(rig.said("hunt")), rig.result), (2, "elsewhere"))

    def test_haste_that_is_noticed_late(self):
        """The steps in the field are put right as the walk itself is."""
        class Speed:
            real = 27.0
            late = 0.0

            def __call__(self):
                return 27.0

            def on_the_way(self, _walking_s):
                late, self.late = self.late, 0.0
                return late
        rig, speed = Rig(HuntTask(ways("Rose"))), Speed()
        rig.at = "Rose"
        walker = rig.ctx.walker = Walker(rig.c, speed)
        steps = Steps(rig.c, speed, 0, 0)
        rig.watch.search("Rose", steps)
        walker.late = steps.late
        speed.late = 8.0  # studs that nobody counted
        walker.walk(10, "d")
        self.assertAlmostEqual(steps.place[0], 10, delta=0.3)
        self.assertAlmostEqual(steps.place[1], 0)

    def test_a_fight_without_an_end(self):
        rig = self.after(Rig(HuntTask(ways("Rose")), bee=("Rose", (0, 0)), lasts=9e9).go())
        self.assertEqual(rig.result, "timeout")

    def test_it_left(self):
        rig = self.after(Rig(HuntTask(ways("Rose")), bee=("Rose", (0, 0)), ends="The Vicious Bee has left.").go())
        self.assertEqual((rig.result, rig.hunt.vain), ("left", 1))

    def test_a_way_in_that_ends_elsewhere(self):
        """2026-12-26, Cactus: it searched beside the field, and then didn't find home (Rig.run looks where that way
        begins)."""
        for field in FIELDS:
            for sure in (True, False):
                rig = Rig(HuntTask(ways(field)), bee=("none", None))
                off = [half - 3 + m for half, m in zip(HALF[field], field_middle(field))]  # to the far right corner
                run, turned, looked = rig.ctx.runner.run, [], []

                def lands(name, *part):
                    run(name, *part)
                    if name.startswith("gtf"):
                        rig.world.x, rig.world.y = rig.world.x + off[0], rig.world.y + off[1]

                def look(_field, turn, turned, counted, again, before):
                    turn(4)
                    turn(-4)
                    looked.append(rig.place())
                    return Found(tuple(-v for v in looked[-1]), "" if sure or len(looked) > 1 else "other flowers")
                rig.ctx.runner.run, rig.ctx.field_sight = lands, types.SimpleNamespace(look=look)
                with self.subTest(field=field, sure=sure):
                    self.after(rig.go())
                    self.assertEqual(rig.result, "nothing")
                    self.assertGreater(len(looked), 2)  # there, in the middle, and before the way home
                    self.assertEqual(rig.said("middle")[0]["field"], field)

    def test_heard_while_it_looks_round(self):
        """The camera isn't left turned (Rig.run), and the bee is found all the same."""
        rig = Rig(HuntTask(ways("Rose")), bee=("Rose", (0, 0)))

        def look(_field, turn, turned, counted, again, before):
            rig.lines = rig.lines or attack("Rose")
            rig.hit = rig.hit or rig.clock.now()
            turn(4)
            rig.c.wait(2)
            turn(-4)
            return Found(tuple(-v for v in rig.place()))
        rig.ctx.field_sight = types.SimpleNamespace(look=look)
        self.after(rig.go())
        self.assertEqual((rig.result, len(rig.said("found"))), ("defeated", 1))

    def test_no_picture_shows_the_field(self):
        rig = Rig(HuntTask(ways("Rose")), bee=("none", None))
        rig.ctx.field_sight = types.SimpleNamespace(look=lambda *_a: None)
        self.after(rig.go())
        self.assertEqual(rig.said("middle")[0]["unsure"], "no field seen")

    def test_fights_at_the_edge_without_leaving_the_field(self):
        for field in FIELDS:
            half = HALF[field]
            for corner in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                bee = (field, tuple(sign * (h - 3) for sign, h in zip(corner, half)))
                with self.subTest(bee=bee):
                    self.after(Rig(HuntTask(ways(field)), bee=bee).go())

    def test_a_stop_lets_go_of_everything(self):
        rig = Rig(HuntTask(ways("Rose")), bee=("none", None))
        play = rig.play

        def stop():
            play()
            if rig.clock.now() > 25:
                self.assertIn("lmb", rig.world.held)
                rig.c.stop.set()
        rig.play = stop
        with self.assertRaises(StopRequested):
            rig.go()
        self.assertEqual((rig.world.held, rig.c.held, rig.watch.on), (set(), set(), False))

    def test_a_defeat_counts_once_though_the_way_home_breaks_off(self):
        for how, error in (("stop", StopRequested), ("disconnected", TaskFailed)):
            with self.subTest(how):
                rig = Rig(HuntTask(ways("Rose")), bee=("Rose", (0, 0)))
                detect, play = rig.ctx.detect.value, rig.play

                def after_it():
                    play()
                    if rig.watch.over and how == "stop":
                        rig.c.stop.set()
                rig.play = after_it
                rig.ctx.detect = lambda n: bool(rig.watch.over) and how == n if n == "disconnected" else detect(n)
                self.assertRaises(error, rig.go)
                self.assertEqual([i["result"] for i in rig.said("vicious")], ["defeated"])
                self.assertEqual((rig.hunt.vain, rig.watch.on), (0, False))

    def test_never_an_item_nor_e(self):
        rig, pressed = Rig(HuntTask(ways()), bee=("Cactus", (0, 0))), set()
        down = rig.world.key_down
        rig.world.key_down = lambda key: (pressed.add(key), down(key))
        rig.go()
        self.assertLessEqual(pressed, {"w", "a", "s", "d", "lmb", "comma", "period", "o"})

    def test_the_bag_is_emptied_first(self):
        rig, order = Rig(HuntTask(ways("Rose"))), []
        run = rig.ctx.runner.run
        rig.ctx.runner.run = lambda *a: (order.append(a[0]), run(*a))
        with mock.patch.object(vicious, "ready_to_leave", lambda ctx: order.append("empty")):
            rig.go()
        self.assertEqual(order[0], "empty")


class When(unittest.TestCase):
    def setUp(self):
        self.hunt, self.clock, self.events = HuntTask(ways()), FakeClock(), []
        self.ctx = types.SimpleNamespace(state={"where": "hive"}, controller=types.SimpleNamespace(clock=self.clock),
                                         deadline=None, hunt=self.hunt, log=lambda e, **i: self.events.append(e))

    def dark(self):
        """It gets dark now."""
        for _ in range(4):
            self.hunt.saw(self.ctx, self.clock.now(), True)
            self.clock.sleep(4)

    def look(self, *said, every=4):
        for dark in said:
            self.clock.sleep(every)
            self.hunt.saw(self.ctx, self.clock.now(), dark)

    def test_four_looks_of_five_make_a_night_and_a_night_is_one(self):
        saw, now = self.hunt.saw, self.clock.now
        for _ in range(6):
            saw(self.ctx, now(), True)  # the same look
        self.look(*[False, True, True, False, True, False] * 10)
        self.assertIsNone(self.hunt.night)
        self.look(True, True, False, True)
        self.assertIsNone(self.hunt.night)
        self.look(True)
        self.assertEqual(self.hunt.night, now() - 16)
        self.hunt.hunted = True
        for _ in range(20):
            self.clock.sleep(8)
            saw(self.ctx, now(), True)
        self.assertEqual((self.events, self.hunt.hunted), (["night"], True))
        self.clock.sleep(600)
        self.dark()
        self.assertEqual((self.events, self.hunt.hunted), (["night"] * 2, False))

    def test_looks_long_ago(self):
        self.look(True, True, True)
        self.clock.sleep(300)  # another stay
        self.look(True)
        self.assertIsNone(self.hunt.night)
        self.look(True, True)
        self.hunt.time_passed(300)  # in a pause, while the run's clock stood still
        self.look(True)
        self.assertIsNone(self.hunt.night)
        self.look(True, True, True)
        self.assertEqual(self.hunt.night, self.clock.now() - 12)

    def test_looks_that_cannot_tell(self):
        """A tree right before the camera, again and again: 2026-12-26 that hid a second night."""
        self.look(True, None, True, None, None, None, True, None)
        self.assertIsNone(self.hunt.night)
        self.look(True)
        self.assertEqual(self.hunt.night, self.clock.now() - 32)

    def test_another_server(self):
        self.look(True, True, True)
        self.hunt.other_server()
        self.look(True)
        self.assertIsNone(self.hunt.night)

    def test_every_hour_or_every_night_for_a_quest(self):
        self.assertFalse(self.hunt.ready(self.ctx))
        self.dark()
        self.assertTrue(self.hunt.ready(self.ctx) and self.hunt.calls_home(self.ctx))
        self.hunt.hunted, self.hunt.done_at, self.hunt.called = True, self.clock.now(), None  # as run does
        self.assertFalse(self.hunt.ready(self.ctx))
        self.clock.sleep(900)
        self.dark()
        self.assertFalse(self.hunt.ready(self.ctx))
        self.hunt.quest = True
        self.assertTrue(self.hunt.ready(self.ctx))
        self.hunt.vain = 3
        self.assertFalse(self.hunt.ready(self.ctx))
        self.clock.sleep(900)
        self.dark()
        self.assertTrue(self.hunt.ready(self.ctx))

    def test_another_quest_comes_first(self):
        self.dark()
        self.assertTrue(self.hunt.calls_home(self.ctx))
        self.assertFalse(self.hunt.calls_home(self.ctx, for_quest=True))
        self.hunt.during_quests = True
        self.assertTrue(self.hunt.calls_home(self.ctx, for_quest=True))
        self.hunt.during_quests, self.hunt.quest = False, True
        self.assertTrue(self.hunt.calls_home(self.ctx, for_quest=True))

    def test_not_too_late(self):
        self.dark()
        self.clock.sleep(100)
        self.assertEqual((self.hunt.calls_home(self.ctx), self.hunt.ready(self.ctx)), (False, True))
        self.clock.sleep(150)
        self.assertFalse(self.hunt.ready(self.ctx))
        self.assertEqual(self.hunt.vain, 0)  # no stay was ended for it

    def test_a_stay_that_was_ended_in_vain(self):
        """The way home took too long, night after night: then it is left alone for a while."""
        self.hunt.quest = True
        for night in range(4):
            self.dark()
            self.assertEqual(self.hunt.calls_home(self.ctx), night < 3)
            self.clock.sleep(300)
            self.assertFalse(self.hunt.ready(self.ctx))
            self.assertEqual(self.hunt.vain, min(night + 1, 3))
            self.clock.sleep(150)

    def test_another_server(self):
        """There it is day, or a night of its own."""
        self.dark()
        self.hunt.hunted = True
        self.hunt.other_server()
        self.assertFalse(self.hunt.ready(self.ctx))
        self.dark()
        self.assertTrue(self.hunt.ready(self.ctx))

    def test_not_near_the_end_of_the_run(self):
        self.dark()
        self.ctx.deadline = self.clock.now() + 500
        self.assertEqual((self.hunt.calls_home(self.ctx), self.hunt.ready(self.ctx)), (False, True))
        self.ctx.deadline = self.clock.now() + 300
        self.assertFalse(self.hunt.ready(self.ctx))

    def test_only_from_the_hive_with_the_honey_made(self):
        self.dark()
        for change in ({"where": "field"}, {"need_convert": True}, {"needs_you": "x"}, {"facing_unknown": True}):
            self.ctx.state = {"where": "hive", **change}
            self.assertFalse(self.hunt.ready(self.ctx), change)

    def test_a_pause(self):
        """The game's night goes on while the run's clock stands still."""
        self.dark()
        self.assertTrue(self.hunt.calls_home(self.ctx))
        self.hunt.time_passed(240)
        self.assertFalse(self.hunt.ready(self.ctx))
        self.assertEqual((self.hunt.vain, self.hunt.done_at), (0, None))  # that it is too late now was the player's doing


class Stay(unittest.TestCase):
    """What a stay in a field does when it gets dark."""

    def gather(self, facts=None, frame=None, **state):
        clock = FakeClock()
        hunt = HuntTask(ways())
        ctx = types.SimpleNamespace(state=state, controller=types.SimpleNamespace(clock=clock), deadline=None,
                                    hunt=hunt, log=lambda *_a, **_i: None, frame=lambda: frame)
        gather = GatherTask.__new__(GatherTask)
        gather.lookout = facts and types.SimpleNamespace(fact=lambda name, **_kw: facts(clock.now()))
        return gather, ctx, clock

    def test_by_the_lookout_or_between_the_rounds(self):
        dark = Frame.solid(96, 50, (17, 71, 29))
        for how in ({"facts": lambda now: (now, True)}, {"frame": dark}):
            gather, ctx, clock = self.gather(**how)
            for _ in range(3):
                self.assertFalse(gather.dark(ctx))
                clock.sleep(4)
            self.assertTrue(gather.dark(ctx))
            gather.for_quest = True
            self.assertFalse(gather.dark(ctx))

    def test_by_day_or_without_a_hunt(self):
        gather, ctx, clock = self.gather(facts=lambda now: (now, False))
        for _ in range(3):
            self.assertFalse(gather.dark(ctx))
            clock.sleep(8)
        del ctx.hunt
        self.assertFalse(gather.dark(ctx))

    def test_a_quests_stay_cut_short_counts_for_nothing(self):
        clock = FakeClock()
        plan = quests.Plan("Rose", "", quests.Quest("Bucko Bee", "Tour"),
                           quests.parse_objective("Defeat 4 Scorpions. 0/4"))
        for why, counted in ((NIGHT, False), (HOP, False), ("bag full", True)):
            stay = types.SimpleNamespace(run=lambda ctx: clock.sleep(20), field="Rose", name="gather Rose", watch=None,
                                         left_for=why)
            task = QuestTask(lambda ctx, only=None: [plan.quest], lambda quests, ctx: plan,
                             lambda *a, **kw: stay, "Rose")
            ctx = types.SimpleNamespace(state={"where": "hive"}, log=lambda *a, **i: None, deadline=None, now=clock.now,
                                        controller=types.SimpleNamespace(clock=clock, wait=clock.sleep))
            task.run(ctx)
            self.assertTrue(stay.for_quest)
            self.assertEqual(bool(ctx.state.get("mob_visits")), counted, why)


class Wired(unittest.TestCase):
    def settings(self, **changed):
        s = copy.deepcopy(DEFAULTS)
        s["vicious"].update(changed)
        return s

    def task(self, hive_bees=50, names=None, **changed):
        s, self.events = self.settings(**changed), []
        s["hive_bees"] = hive_bees
        ctx = types.SimpleNamespace(log=lambda e, **i: self.events.append((e, i)))
        return live.hunt_task(ctx, s, route_names() if names is None else names)

    def test_off_by_default(self):
        self.assertIsNone(self.task())
        self.assertEqual(self.events, [])

    def test_the_fields(self):
        self.assertEqual(list(self.task(on=True).ways), list(FIELDS))
        self.assertEqual(list(self.task(on=True, hive_bees=25).ways), ["Clover", "Spider", "Cactus", "Rose"])
        self.assertEqual(list(self.task(on=True, fields={"Rose": True, "Clover": False}).ways), ["Rose"])
        self.assertEqual(self.task(on=True, every_minutes=30).every_s, 1800)

    def test_among_the_tasks(self):
        """The night doesn't wait for the balloon, and the menu tells whether a quest wants the bee."""
        s, clock = self.settings(on=True), FakeClock()
        s.update(mode="quests", quests=[], only_listed=False, hive_bees=50)
        quest = quests.Quest("Panda Bear", "Test", [quests.parse_objective("Defeat 5 Vicious Bees. 0/5")])
        menu = [quest]
        with tempfile.TemporaryDirectory() as folder:
            ctx = types.SimpleNamespace(
                state={}, log=lambda e, **i: None, now=clock.now, deadline=None,
                controller=Controller(RecordingBackend(clock), clock), errands=ErrandState(Path(folder) / "state.json"))
            tasks = live.make_tasks(ctx, s, None, route_names(), load_fields(), lambda only=None: menu)
            by_name = {t.name: t for t in tasks}
            hunt, convert = by_name["vicious bee"], next(t for t in tasks if isinstance(t, ConvertTask))
            self.assertIs(ctx.hunt, hunt)
            self.assertFalse(convert.errand(ctx))
            hunt.night = clock.now()
            self.assertTrue(convert.errand(ctx))
            by_name["quests"].read(ctx, quest.title)  # only a look at one quest
            self.assertFalse(hunt.quest)
            by_name["quests"].read(ctx)
            self.assertTrue(hunt.quest)
            menu.clear()
            by_name["quests"].read(ctx)
            self.assertFalse(hunt.quest)
            s["vicious"]["on"] = False
            self.assertNotIn("vicious bee", [t.name for t in live.make_tasks(
                ctx, s, None, route_names(), load_fields(), lambda only=None: menu)])
            self.assertIsNone(ctx.hunt)

    def test_no_field_left(self):
        self.assertIsNone(self.task(on=True, fields={"Pepper": True}, hive_bees=25))
        self.assertIsNone(self.task(on=True, names=()))
        self.assertEqual([e for e, _i in self.events], ["warn"])

    def test_the_night_is_looked_at_only_for_a_hunt(self):
        frames = []

        class Driver:
            def game_frame(self):
                frames.append(1)
                return Frame.solid(96, 50, (17, 71, 29))
        self.assertIn("night", lookout.READ)
        with mock.patch.object(live, "ScreenDriver", Driver):
            self.assertIsNone(live.field_reader(None, FakeClock())("night"))
            self.assertEqual(frames, [])
            self.assertIs(live.field_reader(None, FakeClock(), night=True)("night"), True)

    def test_the_quest(self):
        menu = [quests.Quest("Panda Bear", "Test")]
        menu[0].objectives = [quests.parse_objective("Defeat 5 Vicious Bees. 0/5")]
        on = dict(self.settings(on=True), mode="quests", quests=[], only_listed=False)
        off = dict(on, vicious=dict(on["vicious"], on=False))
        self.assertTrue(quests.wants_vicious(menu, on))
        self.assertFalse(quests.wants_vicious(menu, dict(on, only_listed=True)))
        self.assertEqual([len(quests.stuck(menu, s)) for s in (on, off)], [0, 1])
        self.assertIsNone(quests.choose(menu, on))
        menu[0].objectives = [quests.parse_objective("Defeat 5 Vicious Bees. Complete!")]
        self.assertFalse(quests.wants_vicious(menu, on))

    def test_the_count(self):
        tally = Tally()
        self.assertEqual(hunted(tally.counts), "")
        for i, result in enumerate(("defeated", "nothing", "died")):
            tally.add(i, "vicious", {"result": result})
        self.assertEqual(hunted(tally.counts), "1 defeated in 3 hunts")


if __name__ == "__main__":
    unittest.main()
