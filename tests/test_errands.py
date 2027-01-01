"""Errands: quest givers, dispensers, boosters and the Ant Challenge, against a made-up game.

The rig's keyboard refuses an E that doesn't follow a reading of the right prompt, so every test checks that.
"""

import json
import random
import re
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend, StopRequested
from bss.macro import errands, settings as macro_settings
from bss.macro.engine import TaskFailed
from bss.macro.errands import (DispenserTask, ErrandState, MOST_RETRY_S, NO_GUMDROP_S, RETRY_S, ant_challenge, boost, choice_open,
                               collect, find_dialog, judge, offers, read_wait, talk)
from bss.macro.rejoin import PromptText
from bss.macro.routes import ROUTES_DIR, RouteFailed, RouteRunner, route_path

NOW = 1_800_000_000.0
W, H = 1000, 600
GRASS = (70, 130, 50)

READY = {
    "giver:Black Bear": "Talk to Black Bear", "giver:Brown Bear": "Talk to Brown Bear",
    "giver:Bee Bear": "Talk to Bee Bear",
    "giver:Bucko Bee": "Talk to Bucko Bee", "giver:Honey Bee": "Talk to Honey Bee",
    "giver:Polar Bear": "Talk to Polar Bear", "giver:Riley Bee": "Talk to Riley Bee",
    "blueberry": "Use the Blueberry Dispenser", "strawberry": "Use the Strawberry Dispenser",
    "glue": "Use the Glue Dispenser", "ant_pass": "Use the Free Ant Pass Dispenser",
    "wealth_clock": "Use the Wealth Clock", "ant_challenge": "Spend an Ant Pass to Play the Ant Challenge", "booster:blue": "Use the Blue Field Booster",
    "booster:red": "Use the Red Field Booster", "booster:mountain": "Use the Field Booster",
    "stockings": "Check Inside the Stockings", "feast": "Dig Into the Beesmas Feast",
    "gingerbread": "Check the Gingerbread House", "snow_machine": "Use the Snow Machine",
    "candles": "Admire the Honeyday Candles", "samovar": "Use the Samovar", "lid_art": "Gander at Onett's Lid Art",
    "gummy_beacon": "Use the Gummy Beacon", "wreath": "Admire the Honey Wreath",
    "memory:normal": "Spend 25,000 Honey to Play Memory Match",
    "memory:mega": "Spend 500,000 Honey to Play Mega Memory Match",
    "memory:night": "Spend 5,000,000 Honey to Play Night Memory Match",
    "memory:extreme": "Spend 25,000,000 Honey to Play Extreme Memory Match",
    "memory:winter": "Spend 100 Snowflakes to Play Winter Memory Match",
}
OTHERS = ["Make Honey", "Stop Making Honey", "Claim Hive", "Fire the Red Cannon", "Send Trade Request to Bucko123",
          "Send Trade Request to TalkToBlackBear", "Open Shop", "Leave Shop", "Enter the Portal",
          "To Make Honey, Collect Pollen From Flower Fields", "Use the Coconut Dispenser", "Use the Treat Dispenser",
          "Use the Honey Dispenser", "Spend 10 Tickets to Use the Ant Pass Dispenser", "Talk to Mother Bear",
          "Spend 5 Tickets to Play Memory Match", "Spend a Robo Pass to Play the Robo Bear Challenge",
          "Claim Free Robo Pass", "Buy a Free Ant Pass", "Talk to Black Bear for 5 Tickets",
          "Use the Blueberry Dispenser for 1.68B Honey", "You need an Ant Pass to Play the Ant Challenge", "", " | ",
          "Summon a Honeystorm", "Summon the Snowbear", "Spend 10 Tickets to Play Winter Memory Match", "Donate to the Wind Shrine",
          "Spend 25 Snowflakes to Use the Snow Machine", "Give 10 Gingerbread Bears to the Gingerbread House", "Claim Royal Jelly", "Use the Wealth Clock for 5 Tickets"]


def line(text, x=20, y=20, h=16):
    """An OCR line with its words side by side, 10 pixels a letter."""
    words = []
    for t in text.split():
        words.append({"t": t, "x": x, "y": y, "w": 10 * len(t), "h": h})
        x += 10 * len(t) + 8
    return {"text": text, "words": words}


def dialog_frame(edge=520):
    f = Frame.solid(W, H, GRASS)
    f = f.with_rect(250, edge - 80, 500, 80, errands.DIALOG_DARK)
    return f.with_rect(250, edge, 500, 25, errands.DIALOG_BRIGHT)


def health_frame(full, w=1920, h=1009, ground=(20, 150, 20)):
    """The game with its health bar at that share, as measured in an Ant Challenge."""
    f = Frame.solid(w, h, ground).with_rect(w - 137, 9, 122, 21, (10, 14, 10)).with_rect(w - 135, 12, 119, 16, (60, 81, 73))
    colour = (107, 240, 69) if full > 0.5 else (240, 190, 60) if full > 0.25 else (235, 60, 50)
    return f.with_rect(w - 135, 12, round(118 * full), 16, colour)


def amulet_frame():
    f = Frame.solid(W, H, GRASS)
    return f.with_rect(320, 380, 150, 40, errands.KEEP_RED).with_rect(500, 380, 150, 40, errands.REPLACE_GREEN)


class Keyboard(RecordingBackend):
    """Notes keys, and fails the test when E goes down without the right prompt just read."""

    def __init__(self, clock, rig):
        super().__init__(clock)
        self.rig = rig

    def key_down(self, key):
        super().key_down(key)
        if key == "e":
            self.rig.pressed_e()


class Rig:
    """A little world. prompts: {route the character came by: text, or the texts of one look after another (the
    last one stays; one that E is for stays until E)}. fail: routes that don't arrive. dialogs: the lines each E
    opens, one a click. off: {route: the steps from where it ends to where the prompt shows, e.g. "as"}."""

    def __init__(self, prompts=(), settings=None, fail=(), dialogs=(), rows=None, state=None, errands_state=None, off=None):
        self.off, self.steps, self.feed = off or {}, "", ["The Gumm Bee wants Gumdrops"]
        self.clock = FakeClock()
        self.keys = Keyboard(self.clock, self)
        self.stop = threading.Event()
        c = Controller(self.keys, self.clock, self.stop)
        self.at, self.fail = "hive", fail
        self.prompts = {k: v if isinstance(v, str) else list(v) for k, v in dict(prompts).items()}
        self.trips, self.events, self.clicks, self.drags, self.wheels, self.presses = [], [], [], [], [], []
        self.read, self.dialogs, self.open = None, [list(d) for d in dialogs], []
        self.menu, self.rows, self.scrolled = False, rows or {}, 0
        self.frames = lambda: Frame.solid(W, H, GRASS)
        self.amulet = None  # the lines of an amulet choice, while one is open
        self.on_prompt = self.on_click = self.on_route = lambda *a: None
        self.dir = tempfile.TemporaryDirectory()
        folder = Path(self.dir.name)
        self.squared = []  # lined up on the pad before a way that starts straight from it
        for name in {p["route"] for p in errands.places().values()} | {"gtc_strawberry_short", "gtc_blueberry_cannon"}:
            first = {"wait": 1} if name in ("gtc_ant_pass", "gtc_glue") else {"route": "natro_ramp"}
            (folder / f"{name}.json").write_text(json.dumps(
                {"name": name, "measured": False, "lands": "x", "facing": "x", "params": [], "steps": [first]}))
        self.errands = errands_state or ErrandState(folder / "state.json")

        class Detect:
            def value(_self, name):
                if name == "disconnected":
                    return self.at == "disconnected"
                return name == "hive_banner" and self.at in ("hive", "reset_to_hive")
            __call__ = value
        self.ctx = types.SimpleNamespace(
            settings={"move": "cannon", "hive_bees": 25, "sprinkler_key": "1", "ant_quests": False, "auto_quests": [],
                      "dispensers": {}, **(settings or {})},
            state={"where": "hive", **(state or {})}, controller=c, detect=Detect(),
            walker=types.SimpleNamespace(walk=self.walk, zoom_out=lambda: None, level=lambda: None),
            runner=types.SimpleNamespace(run=self.run, folder=folder), errands=self.errands,
            log=lambda e, **i: self.events.append((e, i)), prompt=self.prompt, frame=lambda: self.frames(),
            ocr=self.ocr, click=self.click, drag=lambda *a: self.drags.append(a),
            wheel=self.wheel, now=lambda: NOW + self.clock.now(), aim_mouse=lambda: None)

    # -- the game
    def walk(self, tiles, *keys):
        self.steps += "".join(keys)
        self.clock.sleep(tiles / 6.75)

    def run(self, name, first=0):
        self.steps = ""
        if name == "pad_square_up":
            self.squared.append(len(self.trips))
            return
        self.trips.append(name)
        self.on_route(name)
        self.ctx.controller.wait(1)
        if name == "orient_at_hive":
            return
        if name in self.fail:
            self.at = "lost" if self.at != "disconnected" else self.at
            raise RouteFailed(name, 0, {"walk": {}}, "reset", "stuck")
        self.at = name

    def prompt(self):
        self.on_prompt()
        texts = self.prompts.get(self.at, "") if self.steps == self.off.get(self.at, self.steps) else ""
        if not isinstance(texts, str):
            stays = texts[0] in READY.values() and self.at != "ant_stand"  # nobody presses E in the challenge
            texts = texts.pop(0) if len(texts) > 1 and not stays else texts[0]
        self.read = (texts, self.clock.now())
        return texts

    def pressed_e(self):
        text, at = self.read or ("nothing", -1)
        if at != self.clock.now() or not any(text == t for t in READY.values()):
            raise AssertionError(f"E pressed after reading {text!r}, {self.clock.now() - at:.1f} s ago")
        self.presses.append(text)
        self.read = None
        texts = self.prompts.get(self.at)
        if isinstance(texts, list) and len(texts) > 1:
            texts.pop(0)
        if self.dialogs:
            self.open = self.dialogs.pop(0)
            self.frames = lambda: dialog_frame() if self.open else Frame.solid(W, H, GRASS)

    def click(self, x, y):
        self.ctx.controller.check_stop()
        self.clicks.append((x, y))
        if (x, y) == errands.INVENTORY_BUTTON:
            self.menu = not self.menu
        elif self.open and self.open[0] != "stuck":
            self.open.pop(0)
        self.on_click(x, y)

    def wheel(self, x, y, notches):
        self.wheels.append(notches)
        self.scrolled = min(25, max(0, self.scrolled - notches))

    def ocr(self, crop):
        lines = []
        if crop.width == int(W * 0.236):
            lines = [line(t) for t in self.feed] if self.at == "gtc_glue" else []
        elif crop.width == 306 and self.menu:
            shown = self.rows() if callable(self.rows) else self.rows
            shown = {t: y - 30 * self.scrolled for t, y in shown.items()}
            lines = [line(t, 120, y) for t, y in shown.items() if 0 <= y < 320]
        elif crop.width == 500 and self.amulet:
            lines = self.amulet
        elif crop.width == int(W * 0.56) and self.open:
            lines = [line(self.open[0])]
        return {"lines": lines, "width": crop.width, "height": crop.height}

    # -- questions
    def said(self, event):
        return [i for e, i in self.events if e == event]

    def downs(self, key):
        return sum(k == key and what == "down" for _t, k, what in self.keys.events)

    def close(self):
        self.dir.cleanup()


class Case(unittest.TestCase):
    def rig(self, *a, **kw):
        rig = Rig(*a, **kw)
        self.addCleanup(rig.close)
        return rig

    def left(self, rig, name):
        return round(rig.errands.wait_left(name, rig.ctx.now()))


class Prompts(unittest.TestCase):
    def test_each_place_knows_its_own_and_only_its_own(self):
        self.assertEqual(set(READY), set(errands.places()))
        for text in list(READY.values()) + OTHERS:
            for name in READY:
                state = judge(name, text)[0]
                self.assertEqual(state == "ready", READY[name] == text, f"{text!r} at {name}: {state}")

    def test_slips_of_the_reader(self):
        for name, text in (("giver:Black Bear", "E | Ta1k to B1ack Bear"), ("giver:Black Bear", "TalktoBlackBear"),
                           ("giver:Bucko Bee", "Talk to Gifted Bucko Bee"), ("giver:Riley Bee", "TaIk to Rlley Bee"),
                           ("blueberry", "Use Blue berry Dispenser"), ("blueberry", "Use tne B1ueberrv Dispenscr"),
                           ("strawberry", "Use the Strawbeny Dispenser"), ("ant_pass", "Use the Frce Ant Pass"),
                           ("ant_pass", "8 Use the Free AntPass Dispenser"), ("glue", "Use the G1ue Dispenser"),
                           ("wealth_clock", "Use the Wea1th C1ock"), ("wealth_clock", "Use the VVealth | Cl ck"),
                           ("wealth_clock", "UsetheWealthClock"), ("wealth_clock", "Use the W a th Clack"),
                           ("giver:Black Bear", "Talk to Block Bear"),
                           ("ant_challenge", "Spend 1 Ant Pass to Play"),
                           ("ant_challenge", "Spend Ant Pass to P1ay"), ("booster:blue", "Use Blue Fie1d Boostcr")):
            self.assertEqual(judge(name, text)[0], "ready", text)

    def test_a_word_that_could_be_its_own_is_not_another_places(self):
        """"lack" is as near to "black" as to "clack" (the clock's), and "lock" to "clock" as to "block" (black)."""
        for text in ("Talk to Black Bear | Talk to lack Bear", "Talk to Slack Bear | Talk to Black Bear",
                     "Talk to 8lack Bear"):
            self.assertEqual(judge("giver:Black Bear", text), ("ready", None), text)
        for text in ("Use the Wealth Clock | Use the Wealth lock", "Use the Wealth (lock", "Use the Wealth Glock"):
            self.assertEqual(judge("wealth_clock", text), ("ready", None), text)
        self.assertEqual(judge("wealth_clock", "Use the Wealth lock (45:10)"), ("cooldown", 2710))
        # Its own words must still be there for sure, and nothing else that is another place's or forbidden
        for name, text, state in (("giver:Black Bear", "Talk to lack Bear", "other"),
                                  ("giver:Black Bear", "Talk to Black Bear | Use the Wealth lock", "other"),
                                  ("giver:Black Bear", "Talk to lack Bear | Shop", "refused"),
                                  ("wealth_clock", "Use the lock", "other"),
                                  ("wealth_clock", "Use the Wealth Block", "other"),
                                  ("wealth_clock", "Talk to lack Bear", "other"),
                                  ("wealth_clock", "Spend 5 Tickets to Use the Wealth lock", "refused"),
                                  ("wealth_clock", "Send Trade Request to Wealth lock", "refused")):
            self.assertEqual(judge(name, text)[0], state, f"{text} at {name}")

    def test_slips_never_lead_to_another_place(self):
        """Any two letters misread: another place's prompt still doesn't pass."""
        rnd = random.Random(7)
        # Left out: the ones known by a word too short to be known with two letters of it wrong
        short = "Buy", "You need", "Claim Free Robo"
        for text in [t for t in OTHERS if len(t) > 5 and not t.startswith(short)] + list(READY.values()):
            for _ in range(25):
                letters = list(text)
                for i in rnd.sample(range(len(letters)), 2):
                    letters[i] = rnd.choice("abcdefghijklmnopqrstuvwxyz1|")
                read = "".join(letters)
                for name in READY:
                    if READY[name] != text and not (name == "booster:mountain" and "Booster" in text):
                        self.assertNotEqual(judge(name, read)[0], "ready", f"{read!r} ({text}) at {name}")

    def test_a_price_is_refused(self):
        for name, text in (("ant_pass", "Spend 10 Tickets to Use the Ant Pass Dispenser"),
                           ("ant_pass", "Spend 10 T1ckets to Use the Free Ant Pass Dispenser"),
                           ("ant_challenge", "Spend 5 Tickets to Play the Ant Challenge"),
                           ("ant_challenge", "Buy an Ant Pass to Play the Ant Challenge"),
                           ("ant_challenge", "Spend 10 Tlkctz to Play the Ant Challenge"),
                           ("blueberry", "Use the Blueberry Dispenser for 1.68B Hqncy"),
                           ("blueberry", "Use the Blueberry Dispenser (5 Tickets)"),
                           ("wealth_clock", "Spend 5 Tickets to Use the Wealth Clock"),
                           ("wealth_clock", "Use the Wealth Clock for 1,000,000 Honey"),
                           ("glue", "Purchase the Glue Dispenser"), ("glue", "Use the Glue Dispenser 1,000,000 Honey"),
                           ("booster:red", "Red Field Booster 25 Robux")):
            self.assertEqual(judge(name, text), ("refused", None), text)

    def test_times(self):
        for text, seconds in (("(3:12:05)", 11525), ("Blueberry Dispenser (3:l2:O5)", 11525), ("(45:10)", 2710),
                              ("(3.12.05)", 11525), ("ready in 45m", 2700), ("1h 20m", 4800), ("in 2 hours", 7200),
                              ("(45s)", 45), ("no time", None), ("(3:99:05)", None), ("10 more", None)):
            self.assertEqual(read_wait(text), seconds, text)

    def test_a_time_means_not_yet_even_if_it_cannot_be_made_out(self):
        self.assertEqual(judge("blueberry", "Use the Blueberry Dispenser (3:12:05)"), ("cooldown", 11525))
        self.assertEqual(judge("blueberry", "Use the Blueberry Dispenser (3:1?:05)"), ("cooldown", None))
        self.assertEqual(judge("blueberry", "Use the Blueberry Dispenser (13:12:05)"), ("cooldown", None))  # over 4 h
        self.assertEqual(judge("blueberry", "Blueberry Dispenser is on cooldown"), ("cooldown", None))
        self.assertEqual(judge("wealth_clock", "Use the Wealth Clock (59:58)"), ("cooldown", 3598))
        self.assertEqual(judge("wealth_clock", "Use the Wealth Clock (1:00:00)"), ("cooldown", 3600))
        self.assertEqual(judge("wealth_clock", "Use the Wealth Clock (2:00:00)"), ("cooldown", None))  # over 1 h
        self.assertEqual(judge("ant_challenge", READY["ant_challenge"] + " (3)"), ("ready", None))  # passes left

    def test_as_our_reader_read_them_in_the_game(self):
        for name, text, state in (
                ("blueberry", "Use the Blueberry | Dis enser", "ready"),
                ("strawberry", "Use the Strawberry I | Dis enser", "ready"),
                ("ant_pass", "You Already Have IO or More | Ant Passes", "full"),
                ("ant_challenge", "Spend IAnt Pass to | Play$e Ant Challenge", "ready"),
                ("ant_challenge", "Spend IAnt Pass to | Play the Ant Challenge", "ready"),
                ("ant_challenge", "Spend 1 Ant Pass to | Play#he Ant Challenge", "ready"),
                ("ant_challenge", "A challenge is in progress", "busy"),
                ("strawberry", "Usethe S raw erry | Dis enser", "other"),  # the plain reading alone
                ("strawberry", "Usethe S raw erry | Dis enser | Use the Strawberry | Dispenser", "ready"),
                ("booster:red", "Use the Bed Field | Booster | Use the Red Field", "ready"),
                ("giver:Bucko Bee", "Talkt0Gifted Buc 0 | Bee | Talk to Gifted Bucko", "ready"),
                ("ant_pass", "Use the Free Ant Pass | Spend 10 T1ckets to Use the Ant Pass Dispenser", "refused"),
                ("ant_pass", "A challenge is in progress", "other"),
                ("giver:Bucko Bee", "Talk to Gifted Bucko | Bee", "ready"),
                ("booster:red", "Use the Red Field | Booster", "ready"),
                ("booster:mountain", "Use the Field Booster", "ready"),
                ("giver:Brown Bear", "Talk to Brown Bear", "ready"),
                ("giver:Brown Bear", "Talk to Brown Bear | Shop", "refused"),  # never with a shop in it
                ("giver:Brown Bear", "Bhop", "refused")):
            self.assertEqual(judge(name, text)[0], state, text)

    def test_full_and_none(self):
        self.assertEqual(judge("ant_pass", "You already have 10 Ant Passes!")[0], "full")
        self.assertEqual(judge("ant_challenge", "You need an Ant Pass to Play")[0], "none")

    def test_the_words_can_be_corrected_in_one_place(self):
        for name, place in errands.places().items():
            self.assertTrue(place["expect"] and place["sources"])
            if place["seen"]:  # what the game said on 2026-12-22 (it had 10 Ant Passes already)
                self.assertEqual(judge(name, place["seen"])[0], "full" if name == "ant_pass" else "ready", name)
            else:
                self.assertTrue(name in ("glue", *errands.MACHINES, "wreath") or name.startswith("memory:"), name)
            text = re.split("[;]", place["expect"])[0]
            self.assertEqual(judge(name, text)[0], "ready", name)

    def test_the_ways_are_all_there(self):
        runner = RouteRunner(None, None, None)
        for place in errands.places().values():
            for route in filter(None, (place["route"], place.get("home"), place.get("onward"), place.get("stand"),
                                       place.get("inside"), place.get("after"))):
                self.assertTrue(route_path(route, ROUTES_DIR).exists(), route)
                runner.check(route)

    def test_what_is_counted(self):
        """What errands.json says about the things a machine drops, for drops.Drops."""
        counted = {name: place["drops"] for name, place in errands.places().items() if "drops" in place}
        self.assertEqual({name for name, d in counted.items() if "count" in d}, {"stockings", "candles"})
        for name, d in counted.items():
            self.assertTrue(errands.places()[name].get("after") and errands.places()[name].get("quest"), name)
            self.assertLessEqual(set(d), {"count", "from", "by", "only", "again", "walks"})
            self.assertTrue(d["from"] and all(w == re.sub("[^a-z]", "", w) for w in (*d["from"], d.get("only", ""))), name)
            self.assertIn(d.get("by", "pieces"), ("pieces", "amount"))
            self.assertTrue(all(tiles > 0 and key in ("w", "a", "s", "d") for tiles, key in d.get("again", ())), name)


class State(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "state.json"

    def test_survives_a_restart(self):
        s = ErrandState(self.path)
        self.assertTrue(s.due("blueberry", NOW))
        s.mark("blueberry", NOW)
        s.mark("strawberry", NOW, wait=90)
        again = ErrandState(self.path)
        self.assertEqual(again.wait_left("blueberry", NOW + 400), 4 * 3600 - 400)
        self.assertFalse(again.due("strawberry", NOW + 89))
        self.assertTrue(again.due("strawberry", NOW + 90))
        self.assertTrue(again.due("glue", NOW))

    def test_usual_waits(self):
        s = ErrandState(self.path)
        for name, wait in (("blueberry", 14400), ("strawberry", 14400), ("glue", 79200), ("ant_pass", 7200), ("wealth_clock", 3600),
                           ("booster:red", 2700), ("giver:Black Bear", 3600), ("giver:Brown Bear", 3600)):
            s.mark(name, NOW)
            self.assertEqual(s.wait_left(name, NOW), wait, name)

    def test_a_damaged_file(self):
        good = {"done": NOW, "next": NOW + 500}
        for text in ("", "{", "[]", "null", '{"errands": 5}', "\x00\x00", "[" * 100000):
            self.path.write_text(text, encoding="utf-8")
            s = ErrandState(self.path)
            self.assertTrue(s.due("glue", NOW), text[:20])
            s.mark("glue", NOW)
            self.assertFalse(ErrandState(self.path).due("glue", NOW + 5))
        self.path.write_bytes(b"\xff\xfe\x80")
        self.assertTrue(ErrandState(self.path).due("glue", NOW))
        for bad in (None, 5, {}, {"done": "x", "next": 1}, {"done": NOW}, {"done": NOW, "next": float("nan")},
                    {"done": NOW, "next": float("inf")}, {"done": True, "next": True}, {"done": NOW, "next": NOW - 9},
                    {"done": NOW, "next": NOW + 1e9}, {"done": -5, "next": 9}):
            self.path.write_text(json.dumps({"errands": {"glue": bad, "blueberry": good}}), encoding="utf-8")
            s = ErrandState(self.path)
            self.assertTrue(s.due("glue", NOW), bad)
            self.assertFalse(s.due("blueberry", NOW), bad)  # the rest of the file still counts

    def test_the_clock_set_back(self):
        ErrandState(self.path).mark("blueberry", NOW)
        earlier = NOW - 400 * 24 * 3600
        s = ErrandState(self.path)
        self.assertEqual(s.wait_left("blueberry", earlier), 14400)  # not until the clock has caught up
        self.assertEqual(ErrandState(self.path).wait_left("blueberry", earlier + 14000), 400)
        s.mark("glue", NOW)
        self.assertEqual(s.wait_left("glue", NOW - 60), 79260)  # a minute's correction is nothing

    def test_the_clock_set_forward(self):
        s = ErrandState(self.path)
        s.mark("blueberry", NOW)
        self.assertTrue(s.due("blueberry", NOW + 10 * 24 * 3600))

    def test_two_at_once(self):
        """Two processes (two objects, as each has its own) write in turn and at the same moment."""
        a, b = ErrandState(self.path), ErrandState(self.path)
        a.mark("glue", NOW)
        b.mark("ant_pass", NOW)
        self.assertFalse(a.due("ant_pass", NOW + 1))
        self.assertFalse(b.due("glue", NOW + 1))
        b.mark("glue", NOW + 100, wait=0)
        self.assertTrue(a.due("glue", NOW + 101))  # the later word counts

        def work(state, names):
            for n in names:
                state.mark(n, NOW)
        names = [[f"{who}{i}" for i in range(15)] for who in "xy"]
        threads = [threading.Thread(target=work, args=(s, n)) for s, n in zip((a, b), names)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        saved = json.loads(self.path.read_text(encoding="utf-8"))["errands"]
        self.assertEqual({n for part in names for n in part} - set(saved), set())
        self.assertEqual([p.name for p in self.path.parent.iterdir()], [self.path.name])  # nothing left lying about

    def test_leaves_other_things_in_the_file(self):
        self.path.write_text('{"other": [1, 2]}', encoding="utf-8")
        ErrandState(self.path).mark("glue", NOW)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["other"], [1, 2])

    def test_a_file_that_cannot_be_written(self):
        s = ErrandState(self.path.parent / "nowhere" / "state.json")
        s.mark("glue", NOW)
        self.assertFalse(s.due("glue", NOW + 5))


class Dispensers(Case):
    def test_collects_and_takes_the_time_from_the_prompt(self):
        rig = self.rig({"gtc_blueberry_cannon": [READY["blueberry"], "Blueberry Dispenser (3:59:58)"]})
        self.assertEqual(collect(rig.ctx, "blueberry"), "collected")
        self.assertEqual(rig.trips, ["gtc_blueberry_cannon", "reset_to_hive"])
        self.assertEqual(rig.presses, [READY["blueberry"]])
        self.assertAlmostEqual(self.left(rig, "blueberry"), 14398, delta=3)
        self.assertEqual(rig.ctx.state["where"], "hive")
        self.assertFalse(rig.ctx.state["facing_unknown"])
        self.assertEqual([i["text"] for i in rig.said("prompt")],
                         [READY["blueberry"]] * 2 + ["Blueberry Dispenser (3:59:58)"])  # read twice before E

    def test_the_usual_time_when_the_prompt_says_nothing_after(self):
        rig = self.rig({"gtc_blueberry_cannon": [READY["blueberry"], ""]})
        self.assertEqual(collect(rig.ctx, "blueberry"), "collected")
        self.assertAlmostEqual(self.left(rig, "blueberry"), 14400, delta=3)

    def test_the_prompt_can_take_a_moment(self):
        rig = self.rig({"gtc_blueberry_cannon": ["", "Use the", READY["blueberry"], "Blueberry Dispenser (3:59:58)"]})
        self.assertEqual(collect(rig.ctx, "blueberry"), "collected")
        self.assertEqual(rig.trips.count("gtc_blueberry_cannon"), 1)

    def test_a_lost_press_is_repeated_but_not_for_ever(self):
        rig = self.rig({"gtc_blueberry_cannon": READY["blueberry"]})
        self.assertEqual(collect(rig.ctx, "blueberry"), "collected")
        self.assertEqual(len(rig.presses), 3)
        self.assertFalse(rig.errands.due("blueberry", rig.ctx.now()))

    def test_another_prompt_is_never_pressed(self):
        for text in OTHERS:
            rig = self.rig({"gtc_blueberry_cannon": text})
            self.assertEqual(collect(rig.ctx, "blueberry"), "missed", text)
            self.assertEqual(rig.presses, [])
            self.assertEqual(rig.trips, ["gtc_blueberry_cannon", "reset_to_hive"] * 2)  # the whole way once more
            self.assertAlmostEqual(self.left(rig, "blueberry"), RETRY_S, delta=3)
            self.assertEqual({i["text"] for i in rig.said("prompt")}, {text})

    def test_found_on_the_second_trip(self):
        rig = self.rig({"gtc_blueberry_cannon": [""] * (5 + 8) + [READY["blueberry"], "Blueberry Dispenser (3:59:58)"]})
        self.assertEqual(collect(rig.ctx, "blueberry"), "collected")
        self.assertEqual(rig.trips.count("gtc_blueberry_cannon"), 2)
        self.assertAlmostEqual(self.left(rig, "blueberry"), 14398, delta=3)

    def test_a_few_steps_beside_it(self):
        """Carried a bit too far by a Haste token: found by stepping round the place, without a second trip."""
        for off in ("a", "asd", "asddwwaa"):
            rig = self.rig({"gtc_blueberry_cannon": [READY["blueberry"], "Blueberry Dispenser (3:59:58)"]},
                           off={"gtc_blueberry_cannon": off})
            self.assertEqual(collect(rig.ctx, "blueberry"), "collected", off)
            self.assertEqual(rig.trips.count("gtc_blueberry_cannon"), 1)
            self.assertEqual(len(rig.presses), 1)

    def test_a_prompt_that_was_only_passed(self):
        """Still shown for a moment after walking past: E isn't pressed on one reading."""
        rig = self.rig({"gtc_blueberry_cannon": ""})
        shown = iter([READY["blueberry"]])
        rig.ctx.prompt = lambda: next(shown, "")
        self.assertEqual(collect(rig.ctx, "blueberry"), "missed")
        self.assertEqual(rig.presses, [])

    def test_searching_passes_the_paid_machine(self):
        rig = self.rig({"gtc_ant_pass": "Spend 10 Tickets to Use the Ant Pass Dispenser"})
        self.assertEqual(collect(rig.ctx, "ant_pass"), "missed")
        self.assertEqual((rig.presses, rig.clicks), ([], []))

    def test_a_price_that_cant_be_read_is_looked_at_again_on_the_spot(self):
        """2026-12-30: it stood at the Extreme Memory Match, didn't get its price, and walked away to look for it."""
        rig = self.rig({"gtc_extreme_mm": ""})
        said = iter(["spend Honey to | Play Extreme Memory Match"] * 6 +
                    ["spend Honey to | Play Extreme Memory Match | spend 25.OOO.OOO Honey to"] * 3)
        rig.ctx.prompt = lambda: next(said)
        walked, rig.ctx.walker.walk = [], lambda *a, **k: walked.append(a)
        self.assertEqual(errands.find(rig.ctx, "memory:extreme")[0], "ready")
        self.assertEqual((walked, rig.presses), ([], []))

    def signed(self, text, red, key):
        t = PromptText(text)
        t.red, t.key = red, key
        return t

    def test_a_red_prompt_is_never_pressed(self):
        """Seen in the game: right after collecting, the time was passed over and it read like a ready one."""
        rig = self.rig({"gtc_blueberry_cannon": self.signed(READY["blueberry"], True, False)})
        waits = []
        for _ in range(3):
            self.assertEqual(collect(rig.ctx, "blueberry"), "cooldown")
            waits.append(self.left(rig, "blueberry"))
            rig.clock.sleep(waits[-1] + 1)
        self.assertEqual(rig.presses, [])
        for got, want in zip(waits, (600, 1200, 2400)):  # not back every ten minutes for four hours
            self.assertAlmostEqual(got, want, delta=15)

    def test_no_e_key_shown_yet(self):
        rig = self.rig({"gtc_blueberry_cannon": self.signed(READY["blueberry"], False, False)})
        self.assertEqual(collect(rig.ctx, "blueberry"), "missed")
        self.assertEqual(rig.presses, [])
        rig = self.rig({"gtc_blueberry_cannon": [self.signed(READY["blueberry"], False, True),
                                                 self.signed(READY["blueberry"], True, False)]})
        self.assertEqual(collect(rig.ctx, "blueberry"), "collected")
        self.assertEqual(len(rig.presses), 1)  # red now: it worked, no second press
        self.assertAlmostEqual(self.left(rig, "blueberry"), 14400, delta=20)

    def test_both_kinds_of_cooldown(self):
        rig = self.rig({"gtc_blueberry_cannon": "Use the Blueberry Dispenser (1:02:03)"})
        self.assertEqual(collect(rig.ctx, "blueberry"), "cooldown")
        self.assertAlmostEqual(self.left(rig, "blueberry"), 3723, delta=2)
        rig = self.rig({"gtc_ant_pass": "Free Ant Pass ready in 45m"})
        self.assertEqual(collect(rig.ctx, "ant_pass"), "cooldown")
        self.assertAlmostEqual(self.left(rig, "ant_pass"), 2700, delta=2)
        rig = self.rig({"gtc_blueberry_cannon": "Use the Blueberry Dispenser (?:0?:03)"})
        self.assertEqual(collect(rig.ctx, "blueberry"), "cooldown")
        self.assertAlmostEqual(self.left(rig, "blueberry"), RETRY_S, delta=5)
        self.assertEqual(rig.presses, [])

    def test_a_time_that_is_known_is_not_given_up(self):
        """The ant challenge passes the dispenser; once its prompt was read without the time in it."""
        rig = self.rig({"gtc_ant_pass": "Use the Free Ant Pass Dispenser (Ready soon)"})
        rig.errands.mark("ant_pass", rig.ctx.now(), wait=6947)
        errands.settle(rig.ctx, "ant_pass", "cooldown", None)
        self.assertAlmostEqual(self.left(rig, "ant_pass"), 6947, delta=1)

    def test_an_unreadable_time_does_not_put_an_hourly_clock_off_for_hours(self):
        rig, waits = self.rig(), []
        for state in ["cooldown"] * 5 + ["ready"] + ["cooldown"] * 2:
            if state == "ready":
                with mock.patch.object(errands, "press_e"), mock.patch.object(errands, "read", return_value=("cooldown", None)):
                    self.assertEqual(errands.settle(rig.ctx, "wealth_clock", state, None), "collected")
                rig.clock.sleep(3601)
                continue
            errands.settle(rig.ctx, "wealth_clock", state, None)
            waits.append(self.left(rig, "wealth_clock"))
            rig.clock.sleep(waits[-1] + 1)
        self.assertEqual(waits, [600, 1200, 1200, 1200, 1200, 600, 1200])  # collected: it begins anew

    def test_full_of_passes(self):
        rig = self.rig({"gtc_ant_pass": "You already have 10 Ant Passes"})
        self.assertEqual(collect(rig.ctx, "ant_pass"), "full")
        self.assertEqual(rig.presses, [])
        self.assertEqual(rig.trips.count("gtc_ant_pass"), 1)
        for hours in (0, 2, 8, 23):  # not every 2 hours to be told the same (2026-12-28), nor in the next run
            self.assertFalse(ErrandState(rig.errands.path).due("ant_pass", rig.ctx.now() + hours * 3600), hours)
        self.assertTrue(rig.errands.due("ant_pass", rig.ctx.now() + 24 * 3600))  # one may have been used by hand

    def test_never_buys_a_pass(self):
        rig = self.rig({"gtc_ant_pass": "Spend 10 Tickets to Use the Ant Pass Dispenser"})
        self.assertEqual(collect(rig.ctx, "ant_pass"), "missed")
        self.assertEqual(rig.presses, [])

    def test_a_way_that_fails(self):
        rig = self.rig(fail=("gtc_blueberry_cannon",))
        self.assertEqual(collect(rig.ctx, "blueberry"), "missed")
        self.assertEqual(rig.trips.count("gtc_blueberry_cannon"), 2)
        self.assertAlmostEqual(self.left(rig, "blueberry"), RETRY_S, delta=2)

    def test_empties_the_bag_before_leaving(self):
        rig = self.rig({"gtc_blueberry_cannon": READY["blueberry"]}, state={"need_convert": True})
        order = []
        rig.ctx.detect = type("Pad", (), {"value": lambda s, n: {"hive_banner": bool(order), "hive_prompt": not order,
                                                                 "backpack_pct": 60.0}.get(n, False),
                                          "__call__": lambda s, n: s.value(n)})()
        rig.pressed_e = lambda: order.append(rig.at)  # Make Honey first; the bag is empty from then on
        rig.on_route = lambda name: self.assertTrue(order, "left with a full bag")
        collect(rig.ctx, "blueberry")
        self.assertEqual(order[0], "hive")

    def test_a_fifth_of_a_bag_is_made_honey_of_before_a_way_that_ends_in_a_reset(self):
        """And of nothing less, or before a way that is walked back, while only a full bag counts (state["full_only"])."""
        for place, route, bag, first in (("blueberry", "gtc_blueberry_cannon", 25.0, True), ("blueberry", "gtc_blueberry_cannon", 15.0, False)):
            rig = self.rig({route: READY[place]}, state={"need_convert": False, "full_only": True})
            made = []
            rig.ctx.detect = type("Pad", (), {"value": lambda s, n, made=made, bag=bag: {
                "hive_banner": bool(made), "hive_prompt": not made, "backpack_pct": bag}.get(n, False),
                "__call__": lambda s, n: s.value(n)})()
            rig.pressed_e = lambda made=made, rig=rig: made.append(rig.at)
            collect(rig.ctx, place)
            self.assertEqual(made[:1] == ["hive"], first, bag)
        asked = []
        with mock.patch.object(errands, "ready_to_leave", lambda ctx, **kw: asked.append(kw["full"])):
            for name in ("giver:Black Bear", "giver:Bucko Bee", "giver:Polar Bear"):
                rig = self.rig()
                errands.trip(rig.ctx, name, lambda: "there")
        self.assertEqual(asked, [errands.FULL_BAG, errands.RESET_BAG, errands.RESET_BAG])

    def test_a_grey_bar_on_the_pad_is_an_empty_bag(self):
        """No E, no minute of waiting: the pad says "Stop Making Honey" while the balloon is used up."""
        rig = self.rig({"gtc_blueberry_cannon": READY["blueberry"]}, state={"need_convert": True})
        rig.ctx.detect = type("Pad", (), {"value": lambda s, n: n in ("hive_converting", "backpack_empty"),
                                          "__call__": lambda s, n: s.value(n)})()
        errands.ready_to_leave(rig.ctx)
        self.assertEqual((rig.presses, rig.ctx.state["need_convert"]), ([], False))
        self.assertLess(rig.clock.now(), 1)

    def test_not_from_somewhere_else(self):
        rig = self.rig({"gtc_blueberry_cannon": READY["blueberry"]})
        rig.at = "nowhere"  # the notes say hive, the screen doesn't
        with self.assertRaises(TaskFailed):
            collect(rig.ctx, "blueberry")
        self.assertEqual(rig.presses, [])
        self.assertAlmostEqual(self.left(rig, "blueberry"), RETRY_S, delta=5)

    def test_a_lost_connection_is_left_to_the_rejoin(self):
        rig = self.rig()
        rig.on_route = lambda name: setattr(rig, "fail", (name,)) or setattr(rig, "at", "disconnected")
        with self.assertRaises(TaskFailed):
            collect(rig.ctx, "blueberry")
        self.assertNotIn("reset_to_hive", rig.trips)

    def test_the_way_for_the_settings(self):
        rig = self.rig()

        def way(name, **s):
            return errands.route_for(types.SimpleNamespace(settings=s, runner=rig.ctx.runner), name)
        self.assertEqual(way("blueberry", move="cannon", hive_bees=25), "gtc_blueberry_cannon")
        self.assertEqual(way("blueberry", move="walk", hive_bees=50), "gtc_blueberry")
        self.assertEqual(way("strawberry", move="cannon", hive_bees=25), "gtc_strawberry")
        self.assertEqual(way("strawberry", move="cannon", hive_bees=26), "gtc_strawberry_short")

    def test_boosters(self):
        for colour in ("blue", "red", "mountain"):
            rig = self.rig({f"gtb_{colour}": [READY[f"booster:{colour}"], "Booster (44:58)"]})
            self.assertEqual(boost(rig.ctx, colour), "collected")
            self.assertAlmostEqual(self.left(rig, f"booster:{colour}"), 2700, delta=5)
        rig = self.rig({"gtb_red": READY["booster:blue"]})
        self.assertEqual(boost(rig.ctx, "red"), "missed")
        for bad in (lambda: boost(rig.ctx, "green"), lambda: collect(rig.ctx, "honey")):
            with self.assertRaises(ValueError):
                bad()

    def test_a_stop_goes_through(self):
        rig = self.rig({"gtc_blueberry_cannon": READY["blueberry"]})
        rig.on_prompt = rig.stop.set
        with self.assertRaises(StopRequested):
            collect(rig.ctx, "blueberry")
        self.assertEqual(rig.ctx.controller.held, set())
        self.assertNotIn("reset_to_hive", rig.trips)


class Talking(Case):
    BUCKO = {"settings": {"auto_quests": ["Bucko Bee"]}}
    AT = {"gtq_bucko": READY["giver:Bucko Bee"]}

    def test_hands_in_and_takes_the_next(self):
        rig = self.rig(self.AT, dialogs=[["Thanks!", "Here are 5 Tickets!"], ["Now bring me", "10,000 Honey Tokens"]],
                       **self.BUCKO)
        self.assertTrue(talk(rig.ctx, "Bucko Bee"))
        self.assertEqual(rig.presses, [READY["giver:Bucko Bee"]] * 2)
        self.assertEqual(rig.clicks, [(500, 520 - 10 - 15)] * 4)  # Natro's point: 15 above the picture it finds
        self.assertEqual(rig.trips, ["gtq_bucko", "reset_to_hive"])
        self.assertAlmostEqual(self.left(rig, "giver:Bucko Bee"), 300, delta=5)

    def test_a_talk_about_a_finished_quest_is_noted(self):
        """Before the way home, which may fail; whether it was handed in shows in the quest menu afterwards."""
        for dialogs, noted in (([["Thanks!"], ["Now this"]], True), ([], False)):
            rig = self.rig(self.AT, dialogs=dialogs, **self.BUCKO)
            seen = []
            rig.on_route = lambda name: name == "reset_to_hive" and seen.append(rig.errands.talks())
            talk(rig.ctx, "Bucko Bee", "Goo")
            for talks in (seen[0], rig.errands.talks()):
                self.assertEqual([(g, t[0], t[2]) for g, t in talks.items()], [("Bucko Bee", "Goo", True)] * noted)
        rig = self.rig(self.AT, dialogs=[["Now bring me", "10,000 Honey Tokens"]], **self.BUCKO)
        talk(rig.ctx, "Bucko Bee")  # he had no quest: nothing to hand in
        self.assertEqual(rig.errands.talks(), {})

    def test_only_givers_from_the_list(self):
        for giver in ("Black Bear", "Mother Bear"):
            rig = self.rig(self.AT, settings={"auto_quests": ["Bucko Bee", "Mother Bear"]})
            self.assertFalse(talk(rig.ctx, giver))
            self.assertEqual(rig.trips, [])
            self.assertFalse(rig.errands.due(f"giver:{giver}", rig.ctx.now()))  # not asked again at once

    def test_another_giver_is_not_talked_to(self):
        for text in ["Talk to Riley Bee", "Send Trade Request to Bucko123", "Bucko Bee"]:
            rig = self.rig({"gtq_bucko": text}, dialogs=[["Hi"]], **self.BUCKO)
            self.assertFalse(talk(rig.ctx, "Bucko Bee"))
            self.assertEqual((rig.presses, rig.clicks), ([], []))
            self.assertEqual(rig.trips.count("gtq_bucko"), 2)
            self.assertAlmostEqual(self.left(rig, "giver:Bucko Bee"), RETRY_S, delta=5)

    def test_black_bear_walks_home(self):
        for fail, trips in (((), ["gtq_black", "leave_alcove"]),
                            (("leave_alcove",), ["gtq_black", "leave_alcove", "reset_to_hive"])):
            rig = self.rig({"gtq_black": READY["giver:Black Bear"]}, dialogs=[["Hi"], ["Bye"]], fail=fail,
                           settings={"auto_quests": ["Black Bear"]})
            self.assertTrue(talk(rig.ctx, "Black Bear"))
            self.assertEqual(rig.trips, trips)
            self.assertEqual(rig.ctx.state["where"], "hive")
            self.assertAlmostEqual(self.left(rig, "giver:Black Bear"), 3600, delta=5)

    def test_black_bear_never_reached(self):
        """Not there, so no walk home from who knows where: a reset."""
        for prompts, fail in (({}, ()), ({"gtq_black": READY["giver:Black Bear"]}, ("gtq_black",))):
            rig = self.rig(prompts, fail=fail, settings={"auto_quests": ["Black Bear"]})
            self.assertFalse(talk(rig.ctx, "Black Bear"))
            self.assertNotIn("leave_alcove", rig.trips)
            self.assertEqual(rig.trips.count("reset_to_hive"), 2)

    def test_names_as_the_planner_reads_them(self):
        rig = self.rig(self.AT, dialogs=[["Hi"], ["Bye"]], settings={"auto_quests": ["bucko  bee"]})
        self.assertTrue(talk(rig.ctx, "Bucko Bee"))
        rig = self.rig(self.AT, settings={"auto_quests": ["Riley Bee"]})
        self.assertFalse(talk(rig.ctx, "Bucko Bee"))
        self.assertEqual(rig.trips, [])

    def test_a_dialog_that_never_closes(self):
        rig = self.rig(self.AT, dialogs=[["stuck"]], **self.BUCKO)
        began = rig.clock.now()
        self.assertTrue(talk(rig.ctx, "Bucko Bee"))
        self.assertLessEqual(len(rig.clicks), 150)
        self.assertLess(rig.clock.now() - began, 180)
        self.assertEqual(len(rig.presses), 1)
        self.assertAlmostEqual(self.left(rig, "giver:Bucko Bee"), RETRY_S, delta=5)
        self.assertEqual(rig.trips[-1], "reset_to_hive")

    def test_something_for_sale_is_left_alone(self):
        for text in ("Buy this Planter for 25 Tickets?", "It costs 1,000,000 Honey", "Only 400 Robux!"):
            rig = self.rig(self.AT, dialogs=[["Hello!", text]], **self.BUCKO)
            talk(rig.ctx, "Bucko Bee")
            self.assertEqual(len(rig.clicks), 1, text)  # "Hello!" only
            self.assertTrue(any("not clicked" in i.get("message", "") for i in rig.said("warn")))
            self.assertAlmostEqual(self.left(rig, "giver:Bucko Bee"), RETRY_S, delta=5)

    def test_a_yes_or_no_box_over_the_dialog_is_left_alone(self):
        rig = self.rig(self.AT, dialogs=[["Sure?"]], **self.BUCKO)
        both = dialog_frame().with_rect(320, 300, 150, 40, errands.REPLACE_GREEN)
        both = both.with_rect(500, 300, 150, 40, errands.KEEP_RED)
        plain = rig.pressed_e
        rig.pressed_e = lambda: (plain(), setattr(rig, "frames", lambda: both))
        talk(rig.ctx, "Bucko Bee")
        self.assertEqual(rig.clicks, [])

    def test_no_dialog_came(self):
        rig = self.rig(self.AT, **self.BUCKO)
        self.assertFalse(talk(rig.ctx, "Bucko Bee"))
        self.assertEqual(len(rig.presses), 2)
        self.assertEqual(rig.trips.count("gtq_bucko"), 1)
        self.assertAlmostEqual(self.left(rig, "giver:Bucko Bee"), RETRY_S, delta=5)

    def test_by_its_last_line_when_the_colours_have_changed(self):
        rig = self.rig(self.AT, dialogs=[["Click to continue"], ["Click to continue"]], **self.BUCKO)
        plain = rig.pressed_e
        rig.pressed_e = lambda: (plain(), setattr(rig, "frames", lambda: Frame.solid(W, H, GRASS)))
        self.assertTrue(talk(rig.ctx, "Bucko Bee"))
        self.assertEqual(rig.clicks, [(220 + 20 + (50 + 8 + 20 + 8 + 80) // 2, 360 + 28)] * 2)

    def test_a_stop_in_the_middle_of_a_dialog(self):
        rig = self.rig(self.AT, dialogs=[["stuck"]], **self.BUCKO)
        rig.on_click = lambda *a: len(rig.clicks) == 3 and rig.stop.set()
        with self.assertRaises(StopRequested):
            talk(rig.ctx, "Bucko Bee")
        self.assertEqual(len(rig.clicks), 3)
        self.assertEqual(rig.ctx.controller.held, set())

    def test_offers(self):
        for text in ("Here are 10 Tickets!", "Thanks for your help! +5 Tickets", "Make some honey for me",
                     "I'll pay you 5 Tickets", "Do you want to help me?", "Collect 5,000 Honey Tokens"):
            self.assertFalse(offers(text), text)
        for text in ("Give it to me for 25 Tickets", "Spend 10 T1ckets?", "Do you want to donate 5,000 Honey?",
                     "Price: 1.68B Honey", "Buy", "R$ 400", "Purchase it with Tickets"):
            self.assertEqual(offers(text), text != "Buy", text)


class DialogPicture(unittest.TestCase):
    """Natro's dialog.png: ten rows of dark blue over ten rows of bright blue, 20 pixels wide."""

    def test_finds_the_lowest_edge(self):
        self.assertEqual(find_dialog(dialog_frame(520)), 510)
        two = dialog_frame(520).with_rect(250, 440, 500, 15, errands.DIALOG_BRIGHT)
        self.assertEqual(find_dialog(two), 510)

    def test_colours_within_ten(self):
        f = Frame.solid(W, H, GRASS)
        for off, seen in ((10, True), (11, False)):
            dark = tuple(v + off for v in errands.DIALOG_DARK)
            g = f.with_rect(250, 440, 500, 80, dark).with_rect(250, 520, 500, 25, errands.DIALOG_BRIGHT)
            self.assertEqual(find_dialog(g) is not None, seen)

    def test_only_where_natro_looks(self):
        f = Frame.solid(W, H, GRASS)

        def box(x, w, edge, below=25):
            g = f.with_rect(x, edge - 80, w, 80, errands.DIALOG_DARK)
            return find_dialog(g.with_rect(x, edge, w, below, errands.DIALOG_BRIGHT))
        self.assertIsNone(box(100, 300, 520))  # beside the middle
        self.assertIsNone(box(250, 500, 300))  # above the lowest third
        self.assertIsNone(box(500, 19, 520))   # narrower than the picture
        self.assertIsNotNone(box(507, 20, 520))
        self.assertIsNone(box(250, 500, 520, below=9))
        self.assertIsNone(find_dialog(f))

    def test_the_two_buttons(self):
        self.assertTrue(choice_open(amulet_frame()))
        f = Frame.solid(W, H, GRASS).with_rect(320, 380, 150, 40, errands.KEEP_RED)
        self.assertFalse(choice_open(f))
        self.assertFalse(choice_open(f.with_rect(500, 100, 150, 40, errands.REPLACE_GREEN)))  # not side by side


class Glue(Case):
    ROWS = {"Ticket": 40, "Stinger": 130, "Gumdrops": 220, "Coconut": 310}
    ON = {"settings": {"dispensers": {"glue": True}}, "rows": ROWS}
    INSIDE = {"glue_inside": [READY["glue"], "Glue Dispenser (21:59:58)"]}

    def test_off_unless_switched_on(self):
        for dispensers in ({}, {"glue": False}, {"glue": 1}, None):
            rig = self.rig(self.INSIDE, settings={"dispensers": dispensers}, rows=self.ROWS)
            self.assertEqual(collect(rig.ctx, "glue"), "missed")
            self.assertEqual((rig.trips, rig.drags), ([], []))

    def test_one_gumdrop_and_in(self):
        rig = self.rig(self.INSIDE, **self.ON)
        self.assertEqual(collect(rig.ctx, "glue"), "collected")
        self.assertEqual(rig.drags, [(30, 150 + 220 + 35, 500, 300)])  # from its picture to the screen's middle
        self.assertFalse(rig.menu)  # closed again
        self.assertEqual(rig.trips, ["gtc_glue", "glue_inside", "reset_to_hive"])
        self.assertAlmostEqual(self.left(rig, "glue"), 79198, delta=5)

    def test_further_down_the_list(self):
        rows = {"Ticket": 40, "Stinger": 130, "Coconut": 220, "Whirligig": 310, "Gumdrops": 580, "Oil": 670}
        rig = self.rig(self.INSIDE, settings=self.ON["settings"], rows=rows)
        self.assertEqual(collect(rig.ctx, "glue"), "collected")
        self.assertEqual(len(rig.drags), 1)
        self.assertEqual(rig.drags[0][1], 150 + 35 + 580 - 30 * -sum(n for n in rig.wheels if n < 0))

    def test_no_row_no_drag(self):
        rig = self.rig(self.INSIDE, settings=self.ON["settings"], rows={"Ticket": 40, "Stinger": 130, "Coconut": 220})
        self.assertEqual(collect(rig.ctx, "glue"), "missed")
        self.assertEqual(rig.drags, [])
        self.assertFalse(rig.menu)
        self.assertEqual(rig.trips.count("gtc_glue"), 1)
        self.assertAlmostEqual(self.left(rig, "glue"), NO_GUMDROP_S, delta=15)

    def test_a_description_is_not_a_row(self):
        rows = {"Ticket": 40, "Stinger": 130, "Drops many Gumdrops around you": 190, "Coconut": 220}
        rig = self.rig(self.INSIDE, settings=self.ON["settings"], rows=rows)
        collect(rig.ctx, "glue")
        self.assertEqual(rig.drags, [])

    def test_a_list_that_is_still_moving(self):
        tick = iter(range(1000))
        rig = self.rig(self.INSIDE, settings=self.ON["settings"],
                       rows=lambda: {"Ticket": 40, "Stinger": 130, "Gumdrops": 180 + 10 * (next(tick) % 2)})
        collect(rig.ctx, "glue")
        self.assertEqual(rig.drags, [])  # never twice at the same place

    def test_the_menu_does_not_open(self):
        rig = self.rig(self.INSIDE, **self.ON)
        rig.on_click = lambda *a: setattr(rig, "menu", False)
        self.assertEqual(collect(rig.ctx, "glue"), "missed")
        self.assertEqual((rig.drags, rig.presses), ([], []))
        self.assertAlmostEqual(self.left(rig, "glue"), RETRY_S, delta=5)

    def test_never_a_second_gumdrop(self):
        """The Gumdrop is gone and the dispenser wasn't found: no second trip, and not again before its usual
        time: a prompt this code can't read would cost a Gumdrop each time."""
        for kw in ({"prompts": {"glue_inside": "Open Shop"}}, {"prompts": {}},
                   {"prompts": self.INSIDE, "fail": ("glue_inside",)}):
            rig = self.rig(**kw, **self.ON)
            self.assertEqual(collect(rig.ctx, "glue"), "missed")
            self.assertEqual((len(rig.drags), rig.presses), (1, []))
            self.assertEqual(rig.trips.count("gtc_glue"), 1)
            self.assertGreater(self.left(rig, "glue"), 79200 - 120)

    def test_not_ready_yet_inside(self):
        rig = self.rig({"glue_inside": "Glue Dispenser (5:00:00)"}, **self.ON)
        self.assertEqual(collect(rig.ctx, "glue"), "cooldown")
        self.assertAlmostEqual(self.left(rig, "glue"), 18000, delta=5)

    def test_no_gumdrop_in_the_wrong_place(self):
        for text in ("Make Honey", "Talk to Riley Bee", "Send Trade Request to someone"):
            rig = self.rig({"gtc_glue": text, **self.INSIDE}, **self.ON)
            self.assertEqual(collect(rig.ctx, "glue"), "missed")
            self.assertEqual((rig.drags, rig.clicks), ([], []))
        rig = self.rig({"gtc_glue": "The Gummy Bee wants Gumdrops", **self.INSIDE}, **self.ON)
        self.assertEqual(collect(rig.ctx, "glue"), "collected")

    def test_no_gumdrop_unless_the_gummy_bee_asks(self):
        for feed in ([], ["+18,237 Honey (from Dandelion Field)"], ["noam1127 has planted a Sprout..."]):
            rig = self.rig(self.INSIDE, **self.ON)
            rig.feed = feed
            self.assertEqual(collect(rig.ctx, "glue"), "missed")
            self.assertEqual((rig.drags, rig.clicks), ([], []))

    def test_whatever_happens_during_the_drag_it_was_noted_first(self):
        """Stopped, focus lost or Roblox gone in that moment: the next run must not use another Gumdrop."""
        for trouble in (StopRequested(), RuntimeError("Roblox isn't open"), OSError("click")):
            rig = self.rig(self.INSIDE, **self.ON)

            def drag(*a):
                rig.drags.append(a)
                raise trouble
            rig.ctx.drag = drag
            with self.assertRaises(type(trouble)):
                collect(rig.ctx, "glue")
            self.assertGreater(self.left(rig, "glue"), 79200 - 60)
            again = ErrandState(rig.errands.path)  # the next run, from the file
            self.assertGreater(again.wait_left("glue", rig.ctx.now()), 79200 - 60)

    def test_a_stop_before_the_drag(self):
        rig = self.rig(self.INSIDE, **self.ON)
        rig.wheel = rig.ctx.wheel = lambda *a: rig.stop.set()
        with self.assertRaises(StopRequested):
            collect(rig.ctx, "glue")
        self.assertEqual(rig.drags, [])
        self.assertEqual(self.left(rig, "glue"), 0)  # nothing was used


class SnailAmulet(Case):
    """The Stump Snail is beaten: a choice is open, and after Replace the game asks once more."""
    CHOICE = [line("Diamond Shell Amulet", 150, 100), line("Keep Old", 80, 392), line("Replace", 260, 392)]
    SURE = [line("Are you sure you want to replace your old amulet?", 60, 200), line("Yes", 90, 300), line("No", 280, 300)]
    KEEP, REPLACE, YES = (370, 400), (540, 400), (355, 388)

    def offer(self, on, choice=None, sure=None, deaf=0, asks=True):
        """deaf: so many clicks get lost. asks: the game asks once more."""
        rig = self.rig({}, settings={"replace_snail_amulet": on})
        choice, sure = self.CHOICE if choice is None else choice, self.SURE if sure is None else sure
        rig.amulet, rig.window, rig.taken, lost = choice, "choice", None, [deaf]

        def near(at, button):
            return abs(at[0] - button[0]) < 40 and abs(at[1] - button[1]) < 15

        def click(*_a):
            at = rig.clicks[-1]
            if lost[0]:
                lost[0] -= 1
            elif rig.window == "choice" and near(at, self.KEEP):
                rig.window, rig.taken = None, "old"
            elif rig.window == "choice" and near(at, self.REPLACE):
                rig.window, rig.taken = ("sure", None) if asks else (None, "new")
            elif rig.window == "sure" and near(at, self.YES):
                rig.window, rig.taken = None, "new"
            else:
                self.fail(f"clicked {at} with {rig.window} open")
            rig.amulet = {"choice": choice, "sure": sure, None: None}[rig.window]
        rig.on_click = click
        rig.frames = lambda: amulet_frame() if rig.window else Frame.solid(W, H, GRASS)
        rig.answered = errands.snail_amulet(rig.ctx)
        return rig

    def test_the_old_one_is_kept_unless_switched_on(self):
        for on in (False, None, 1, "yes"):
            rig = self.offer(on)
            self.assertEqual((rig.answered, rig.taken, len(rig.clicks)), (True, "old", 1), on)
        self.assertIs(macro_settings.DEFAULTS["replace_snail_amulet"], False)

    def test_replaced(self):
        for how, clicks in (({}, 2), ({"deaf": 1}, 3), ({"asks": False}, 1)):
            rig = self.offer(True, **how)
            self.assertEqual((rig.answered, rig.taken, len(rig.clicks)), (True, "new", clicks), how)
            self.assertNotIn("needs_you", rig.ctx.state)

    def test_what_cannot_be_read_is_left_to_the_player(self):
        keep, new = self.CHOICE[1:]
        for choice in ([], [keep], [new], [keep, line("Rep1ace", 260, 392)], [line("Replace", 80, 392), line("Keep Old", 260, 392)],
                       [keep, line("Do you want to replace it", 260, 392)]):
            rig = self.offer(True, choice=choice)
            self.assertEqual((rig.answered, rig.clicks), (False, []), choice)
            self.assertIn("Stump Snail", rig.ctx.state["needs_you"])
        rig = self.offer(False, choice=[new])
        self.assertEqual((rig.answered, rig.clicks), (False, []))
        self.assertIn("Stump Snail", rig.ctx.state["needs_you"])

    def test_yes_only_to_that_question(self):
        for sure in ([line("Buy 5 Tickets?", 60, 200), *self.SURE[1:]], self.SURE[:1], [self.SURE[0], self.SURE[2]]):
            rig = self.offer(True, sure=sure)
            self.assertEqual((rig.answered, rig.taken, rig.clicks), (False, None, rig.clicks[:1]), sure)

    def test_no_other_kind_is_replaced(self):
        rig = self.offer(True, choice=[line("Gold Ant Amulet", 150, 100), *self.CHOICE[1:]])
        self.assertEqual((rig.answered, rig.taken), (True, "old"))


class Ants(Case):
    ON = {"settings": {"ant_quests": True}}
    READY = {"gtc_ant_pass": [READY["ant_pass"], "Free Ant Pass Dispenser (1:59:58)"],
             "ant_to_challenge": READY["ant_challenge"]}
    BUTTONS = [line("Gold Ant Amulet", 150, 100), line("Keep Old", 80, 392), line("Replace", 260, 392)]

    def choice(self, rig, after=20, lines=None, closes=1):
        """An amulet choice shows after that many seconds of fighting, and closes after so many clicks on Keep."""
        began = []

        def frames():
            if rig.at == "ant_stand" and not began:
                began.append(rig.clock.now())
            up = began and rig.clock.now() - began[0] >= after and len(rig.clicks) < closes
            rig.amulet = (self.BUTTONS if lines is None else lines) if up else None
            return amulet_frame() if up else Frame.solid(W, H, GRASS) if rig.clicks else None
        rig.frames = frames
        rig.on_click = lambda *a: self.assertNotIn("lmb", rig.ctx.controller.held)

    def test_off_unless_switched_on(self):
        rig = self.rig(self.READY)
        self.assertFalse(ant_challenge(rig.ctx))
        self.assertEqual(rig.trips, [])

    def test_the_whole_thing(self):
        rig = self.rig(self.READY, **self.ON)
        self.choice(rig)
        self.assertTrue(ant_challenge(rig.ctx))
        self.assertEqual(rig.trips, ["gtc_ant_pass", "ant_to_challenge", "ant_stand", "reset_to_hive"])
        self.assertEqual(rig.squared, [0])  # this way starts straight from the pad: lined up there first
        self.assertEqual(rig.presses, [READY["ant_pass"], READY["ant_challenge"]])  # one pass, once
        self.assertEqual(rig.downs("lmb"), 1)
        self.assertEqual(rig.ctx.controller.held, set())
        self.assertEqual(rig.clicks, [(250 + 80 + 20, 392 + 8)])  # the word Keep, not Replace beside it
        self.assertEqual({k for _t, k, _w in rig.keys.events}, {"e", "1", "lmb"})
        self.assertNotIn("needs_you", rig.ctx.state)
        self.assertAlmostEqual(self.left(rig, "ant_pass"), 7198 - rig.clock.now(), delta=10)

    def test_full_of_passes_until_one_is_used(self):
        full = {"gtc_ant_pass": "You Already Have 10 or More Ant Passes"}
        rig = self.rig({**self.READY, **full}, **self.ON)
        self.choice(rig)
        self.assertTrue(ant_challenge(rig.ctx))
        self.assertEqual(rig.presses, [READY["ant_challenge"]])
        self.assertTrue(rig.errands.due("ant_pass", rig.ctx.now()))
        for text in ("A challenge is in progress", "You need an Ant Pass to Play the Ant Challenge"):  # none used
            rig = self.rig({**full, "ant_to_challenge": text}, **self.ON)
            self.assertFalse(ant_challenge(rig.ctx))
            self.assertFalse(rig.errands.due("ant_pass", rig.ctx.now() + 7300), text)

    def test_read_anew_before_every_click(self):
        """Once the buttons can't be read any more nothing is clicked, however often it worked before."""
        rig = self.rig(self.READY, **self.ON)
        self.choice(rig, closes=99)
        plain = rig.on_click
        rig.on_click = lambda *a: (plain(), self.BUTTONS and setattr(self, "BUTTONS", [line("??", 80, 392)]))
        self.assertTrue(ant_challenge(rig.ctx))
        self.assertEqual(len(rig.clicks), 1)
        self.assertIn("amulet", rig.ctx.state["needs_you"])

    def test_a_choice_that_cannot_be_read_is_left_to_the_player(self):
        for lines in ([], [line("Replace", 260, 392)], [line("Kcep Old", 80, 392), line("Replace", 260, 392)],
                      [line("Do you want to keep it", 80, 392)]):
            rig = self.rig(self.READY, **self.ON)
            self.choice(rig, lines=lines)
            self.assertTrue(ant_challenge(rig.ctx))
            self.assertEqual(rig.clicks, [], lines)
            self.assertEqual(rig.ctx.controller.held, set())
            self.assertIn("amulet", rig.ctx.state["needs_you"])
            self.assertEqual(rig.trips[-1], "ant_stand")  # no reset with the choice open
            self.assertFalse(DispenserTask().ready(rig.ctx))
            before = list(rig.trips)
            self.assertEqual(collect(rig.ctx, "blueberry"), "missed")  # and no other errand either
            self.assertEqual(rig.trips, before)

    def test_words_side_by_side_in_one_line(self):
        rig = self.rig(self.READY, **self.ON)
        self.choice(rig, lines=[line("Replace Keep Old", 80, 392)])
        self.assertTrue(ant_challenge(rig.ctx))
        self.assertEqual(rig.clicks, [(250 + 80 + 78 + 20, 400)])

    def test_no_pass(self):
        rig = self.rig({"gtc_ant_pass": "Free Ant Pass Dispenser (0:30:00)",
                        "ant_to_challenge": "You need an Ant Pass to Play the Ant Challenge"}, **self.ON)
        self.assertFalse(ant_challenge(rig.ctx))
        self.assertEqual((rig.presses, rig.downs("lmb")), ([], 0))
        self.assertEqual(rig.trips, ["gtc_ant_pass", "ant_to_challenge", "reset_to_hive"])
        self.assertAlmostEqual(self.left(rig, "ant_challenge"), 1800, delta=10)

    def test_with_passes_in_the_bag_already(self):
        rig = self.rig({**self.READY, "gtc_ant_pass": "You already have 10 Ant Passes"}, **self.ON)
        self.choice(rig)
        self.assertTrue(ant_challenge(rig.ctx))
        self.assertEqual(rig.presses, [READY["ant_challenge"]])

    def test_never_for_tickets(self):
        rig = self.rig({**self.READY, "ant_to_challenge": "Spend 10 Tickets to Play the Ant Challenge"}, **self.ON)
        self.assertFalse(ant_challenge(rig.ctx))
        self.assertEqual(rig.downs("lmb"), 0)
        self.assertNotIn(READY["ant_challenge"], rig.presses)
        self.assertAlmostEqual(self.left(rig, "ant_challenge"), RETRY_S, delta=5)

    def test_not_on_from_a_dispenser_it_did_not_find(self):
        rig = self.rig({"ant_to_challenge": READY["ant_challenge"]}, **self.ON)
        self.assertFalse(ant_challenge(rig.ctx))
        self.assertNotIn("ant_to_challenge", rig.trips)

    def test_five_minutes_at_most(self):
        rig = self.rig(self.READY, **self.ON)
        rig.frames = lambda: None
        self.assertTrue(ant_challenge(rig.ctx))
        down, up = (next(t for t, k, w in rig.keys.events if (k, w) == ("lmb", way)) for way in ("down", "up"))
        self.assertAlmostEqual(up - down, 300, delta=3)
        self.assertLess(rig.clock.now(), 400)
        self.assertAlmostEqual(self.left(rig, "ant_challenge"), RETRY_S, delta=5)  # not through every pass in a row

    def test_defeated(self):
        rig = self.rig(self.READY, **self.ON)
        rig.frames = lambda: rig.clock.now() > 60 and setattr(rig, "at", "hive") or None
        self.assertTrue(ant_challenge(rig.ctx))
        self.assertEqual(rig.said("ants")[0]["ended"], "back at the hive")
        self.assertLess(rig.clock.now(), 90)
        self.assertEqual(rig.trips[-1], "orient_at_hive")

    def test_another_player_is_in_it(self):
        """Seen in the game: "A challenge is in progress". Wait there for a while, then come back later."""
        busy = "A challenge is in progress"
        rig = self.rig({**self.READY, "ant_to_challenge": [busy] * 9 + [READY["ant_challenge"]]}, **self.ON)
        self.choice(rig)
        self.assertTrue(ant_challenge(rig.ctx))
        self.assertEqual(rig.presses.count(READY["ant_challenge"]), 1)
        rig = self.rig({**self.READY, "ant_to_challenge": busy}, **self.ON)
        self.assertFalse(ant_challenge(rig.ctx))
        self.assertNotIn(READY["ant_challenge"], rig.presses)
        self.assertEqual(rig.trips.count("ant_to_challenge"), 1)  # it was the right place: no second trip
        self.assertLess(rig.clock.now(), 300)
        self.assertGreater(self.left(rig, "ant_challenge"), 120)
        rig = self.rig({**self.READY, "ant_to_challenge": busy}, **self.ON)
        rig.ctx.deadline = rig.clock.now() + 200
        self.assertFalse(ant_challenge(rig.ctx))
        self.assertLess(rig.clock.now(), 60)  # no time left to wait for it

    def test_the_start_prompt_back_again(self):
        rig = self.rig({**self.READY, "ant_stand": [READY["ant_challenge"], "", "", READY["ant_challenge"]]}, **self.ON)
        rig.frames = lambda: None
        self.assertTrue(ant_challenge(rig.ctx))
        self.assertEqual(rig.said("ants")[0]["ended"], "prompt")
        self.assertEqual(rig.presses.count(READY["ant_challenge"]), 1)

    def test_no_sprinkler_key_no_sprinkler(self):
        for key in (None, "4"):
            rig = self.rig(self.READY, settings={"ant_quests": True, "sprinkler_key": key})
            self.choice(rig)
            ant_challenge(rig.ctx)
            self.assertEqual({k for _t, k, _w in rig.keys.events}, {"e", "lmb"})

    def test_a_stop_lets_go_of_the_button(self):
        rig = self.rig(self.READY, **self.ON)
        rig.frames = lambda: rig.at == "ant_stand" and rig.clock.now() > 40 and rig.stop.set() or None
        with self.assertRaises(StopRequested):
            ant_challenge(rig.ctx)
        self.assertEqual(rig.keys.events[-1][1:], ("lmb", "up"))
        self.assertEqual(rig.ctx.controller.held, set())
        self.assertNotIn("reset_to_hive", rig.trips)

    def test_reading_the_health_bar(self):
        for full in (0.98, 0.8, 0.55, 0.3, 0.1):
            for ground in (GRASS, (235, 235, 240), (230, 200, 60), (90, 170, 235)):
                self.assertAlmostEqual(errands.health(health_frame(full, ground=ground)), full, delta=0.03)
        for ground in (GRASS, (235, 235, 240), (230, 200, 60), (5, 5, 5)):  # no bar: nothing is missing
            if ground != (5, 5, 5):
                self.assertEqual(errands.health(Frame.solid(1920, 1009, ground)), 1.0)

    def test_the_tool_rests_while_health_is_low(self):
        """The pollen it collects calls more ants: after a hit it waits until the health is back."""
        rig = self.rig(self.READY, **self.ON)
        began, seen = [], []

        def frames():
            if rig.at != "ant_stand":
                return Frame.solid(1920, 1009, GRASS)
            began or began.append(rig.clock.now())
            t = rig.clock.now() - began[0]
            full = 1.0 if t < 30 else min(1.0, 0.6 + (t - 30) / 100)  # one hit, 1 % a second back
            seen.append((full, "lmb" in rig.ctx.controller.held))
            return health_frame(full) if full < 1 else Frame.solid(1920, 1009, GRASS)
        rig.frames = frames
        self.assertTrue(ant_challenge(rig.ctx))
        self.assertEqual(rig.downs("lmb"), 2)
        said = rig.said("ants")[0]
        self.assertEqual(said["rests"], 1)
        self.assertAlmostEqual(said["lowest_health"], 0.6, delta=0.04)
        self.assertTrue(all(not held for full, held in seen if 0.63 < full < 0.93))
        self.assertEqual(rig.ctx.controller.held, set())

    def test_any_failure_lets_go_of_the_button(self):
        rig = self.rig(self.READY, **self.ON)

        def frames():
            if rig.at == "ant_stand":
                raise RuntimeError("Roblox isn't open")
        rig.frames = frames
        with self.assertRaises(RuntimeError):
            ant_challenge(rig.ctx)
        self.assertEqual(rig.ctx.controller.held, set())


class TheTask(Case):
    def test_when_it_is_its_turn(self):
        rig = self.rig({"gtc_ant_pass": [READY["ant_pass"], "Free Ant Pass Dispenser (1:59:58)"],
                        "gtc_strawberry": "Strawberry Dispenser (2:00:00)"},
                       settings={"dispensers": {"ant_pass": True, "strawberry": True, "blueberry": False}})
        task = DispenserTask()
        self.assertEqual(task.priority, 5)
        for _ in range(2):  # one a run
            self.assertTrue(task.ready(rig.ctx))
            task.run(rig.ctx)
        self.assertFalse(task.ready(rig.ctx))
        self.assertEqual([t for t in rig.trips if t.startswith("gtc")], ["gtc_ant_pass", "gtc_strawberry"])
        rig.clock.sleep(2 * 3600 + 5)
        self.assertTrue(task.ready(rig.ctx))

    def test_the_wealth_clock_every_hour_and_before_the_others(self):
        """The game starts its hour again after a rejoin: the file says ready, the prompt says when it is."""
        rig = self.rig({"gtc_clock": [READY["wealth_clock"], "Use the Wealth Clock (59:58)"],
                        "gtc_ant_pass": [READY["ant_pass"], "Free Ant Pass Dispenser (1:59:58)"]},
                       settings={"dispensers": {"ant_pass": True, "wealth_clock": True}})
        task = DispenserTask()
        for _ in range(2):
            task.run(rig.ctx)
        self.assertEqual(rig.trips, ["gtc_clock", "reset_to_hive", "gtc_ant_pass", "reset_to_hive"])
        self.assertEqual(rig.presses, [READY["wealth_clock"], READY["ant_pass"]])
        self.assertFalse(task.ready(rig.ctx))
        rig.clock.sleep(3600)
        self.assertEqual(task.next(rig.ctx), "wealth_clock")
        rig.prompts["gtc_clock"] = "Use the Wealth Clock (12:00)"
        task.run(rig.ctx)
        self.assertEqual(len(rig.presses), 2)
        self.assertAlmostEqual(self.left(rig, "wealth_clock"), 720, delta=15)

    def test_only_from_the_hive_with_nothing_to_convert(self):
        rig = self.rig(settings={"dispensers": {"blueberry": True}})
        task = DispenserTask()
        for state in ({"where": "field"}, {"where": "hive", "need_convert": True},
                      {"where": "hive", "needs_you": "x"}, {}):
            rig.ctx.state = state
            self.assertFalse(task.ready(rig.ctx), state)

    def test_everything_off(self):
        self.assertFalse(DispenserTask().ready(self.rig().ctx))

    def test_waits_longer_each_time_it_finds_nothing(self):
        rig = self.rig({}, settings={"dispensers": {"blueberry": True}})
        waits = []
        for _ in range(7):
            self.assertEqual(collect(rig.ctx, "blueberry"), "missed")
            waits.append(self.left(rig, "blueberry"))
            rig.clock.sleep(waits[-1] + 1)
        for got, want in zip(waits, (600, 1200, 2400, 4800, 9600, MOST_RETRY_S, MOST_RETRY_S)):
            self.assertAlmostEqual(got, want, delta=15)

    def test_what_a_quest_waits_for_is_tried_every_hour_at_least(self):
        rig = self.rig({}, settings={"auto_quests": ["Bucko Bee"]})
        for name, go in (("giver:Bucko Bee", lambda: talk(rig.ctx, "Bucko Bee")),
                         ("booster:blue", lambda: boost(rig.ctx, "blue"))):
            waits = []
            for _ in range(5):
                go()
                waits.append(self.left(rig, name))
                rig.clock.sleep(waits[-1] + 1)
            for got, want in zip(waits, (600, 1200, 2400, 3600, 3600)):
                self.assertAlmostEqual(got, want, delta=15)

    def test_no_trip_just_before_the_end(self):
        rig = self.rig(settings={"dispensers": {"blueberry": True}})
        rig.ctx.deadline = rig.clock.now() + 100
        self.assertFalse(DispenserTask().ready(rig.ctx))
        rig.ctx.deadline = rig.clock.now() + 1000
        self.assertTrue(DispenserTask().ready(rig.ctx))

    def test_gathering_gets_its_turn_in_between(self):
        self.assertGreaterEqual(DispenserTask.cooldown_s, 300)


class SmallWords(unittest.TestCase):
    """2026-12-27 03:07, "Place Blue Clay Planter?": the question was read, Yes and No below it weren't."""
    YES, NO = (780, 535, 160, 40), (980, 535, 160, 40)

    def ask(self, *small, red=True):
        frame = Frame.solid(1920, 1008, (40, 60, 40)).with_rect(*self.YES, errands.REPLACE_GREEN)
        frame = frame.with_rect(*self.NO, errands.KEEP_RED) if red else frame
        self.widths = []

        def ocr(crop):
            self.widths.append(crop.width)
            k = crop.width // 500
            words = [(t, (x - 710) * k, (y - 284) * k) for t, x, y in small] if k == 2 else []
            return {"width": crop.width, "lines": [
                {"text": "Place Blue Clay Planter?", "words": [{"t": "Place", "x": 5, "y": 5, "w": 60, "h": 20}]},
                *({"text": t, "words": [{"t": t, "x": x, "y": y, "w": 30 * k, "h": 16 * k}]} for t, x, y in words)]}
        return errands.see_question(types.SimpleNamespace(frame=lambda: frame, ocr=ocr))

    def test_read_at_twice_the_size(self):
        self.assertEqual(self.ask(("Yes", 845, 547), ("No", 1050, 547)), ("Place Blue Clay Planter?", (860, 555), (1065, 555)))
        self.assertEqual(self.widths, [500, 1000])
        asks = self.ask(("Yes", 845, 547))  # No by its colour, as ever
        self.assertEqual(asks.yes, (860, 555))
        self.assertAlmostEqual(asks.no[0], 1060, delta=10)

    def test_yes_is_never_told_by_its_colour(self):
        self.assertIsNone(self.ask().yes)
        self.assertIsNone(self.ask(("Ves", 845, 547), ("No", 1050, 547)).yes)
        self.assertIsNone(self.ask(("Yes", 845, 420)).yes)  # nor when it stands elsewhere
        self.assertIsNone(self.ask(("Yes", 1050, 547)).yes)  # on the red one
        self.assertIsNone(self.ask(("Yes", 845, 547), red=False))


if __name__ == "__main__":
    unittest.main()
