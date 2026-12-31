"""A whole evening in a made-up game: the real engine, planner, trips and prompt rules together. Only the walking,
the gathering and the game itself are fakes (tests/test_errands.Rig fails the test when E goes down on anything
but the prompt it has just read)."""

import math
import threading
import types
import unittest
from unittest import mock

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro import live, rejoin, tasks
from bss.macro import quests as q
from bss.macro import settings as st
from bss.macro.engine import Engine, TaskFailed
from bss.macro.movement import Walker
from bss.macro.routes import RouteFailed, RouteRunner
from tests.test_errands import READY, Case, amulet_frame, line


class World:
    """Bucko's quests as the menu would show them."""

    def __init__(self, rig):
        self.rig, self.gathered, self.turned_in = rig, [], 0

    def pressed(self, words):
        return sum(words in t for t in self.rig.presses)

    def bucko(self):
        if self.turned_in == 0:
            return "Booster", [("Use the Blue Field Booster 1 Time.", self.pressed("Booster"), 1),
                               ("Collect 1,150 Blue Boost Tokens.", 1150 * ("Pine Tree" in self.gathered), 1150)]
        return "Picnic", [("Defeat 20 Ants.", 20 * self.pressed("Ant Challenge"), 20),
                          ("Feed 25 Blueberries to your Bees.", 0, 25),
                          ("Collect 5,000 Pollen from the Blue Flower Field.", 5000 * ("Blue Flower" in self.gathered),
                           5000)]

    def menu(self, only=None):
        name, tasks = self.bucko()
        done = all(have >= need for _t, have, need in tasks)
        texts = [f"{t} Complete!{' Talk to Gifted Bucko Bee.' if done else ''}" if have >= need else
                 f"{t} {have:,}/{need:,}" for t, have, need in tasks]
        return [q.Quest("Bucko Bee", name, [q.parse_objective(t) for t in texts]),
                q.Quest("Polar Bear", "Trail Mix", [q.parse_objective(
                    "Collect 5 Pollen from the Sunflower Field. Complete! Talk to Polar Bear.")])]


class WholeRound(Case):
    def play(self, tasks=16, **chosen):
        rig = self.rig({**{"gtq_bucko": READY["giver:Bucko Bee"], "gtb_blue": [READY["booster:blue"], "Use the Blue Field Booster (44:58)"],
                           "gtc_blueberry_cannon": [READY["blueberry"], "Use the Blueberry Dispenser (3:59:58)"],
                           "gtc_ant_pass": "Free Ant Pass Dispenser (1:10:00)",
                           "ant_to_challenge": READY["ant_challenge"], "ant_stand": ""}},
                       dialogs=[["Thank you!", "Here is your reward."], ["I have another job for you.", "Good luck!"]])
        world = World(rig)
        settings = st.json.loads(st.json.dumps(st.DEFAULTS))
        settings.update(mode="quests", field="Stump", hive_bees=25, **chosen)
        rig.ctx.settings = settings

        def on_route(name):
            if name == "reset_to_hive" and world.pressed("Talk to Bucko"):
                world.turned_in = 1
            if name == "ant_stand":  # the fight goes well: an amulet is offered
                rig.amulet = [line("Keep Old", 90, 390), line("Replace", 280, 390)]  # read from x 250 on
                rig.frames = amulet_frame
        rig.on_route = on_route
        self.handed_in = []
        rig.ctx.handed_in = lambda *a: self.handed_in.append(a)

        def on_click(x, y):
            if rig.amulet:
                self.assertTrue(320 <= x < 470 and 380 <= y < 420, "only the red Keep button may be clicked")
                rig.amulet, rig.frames = None, rig.grass
        rig.grass, rig.on_click = rig.frames, on_click

        def gather(settings, field, names, fields, minutes=None, **kw):
            def run(ctx):
                rig.clock.sleep(600)
                world.gathered.append(field)
                ctx.state["need_convert"] = True
            return types.SimpleNamespace(field=field, name=f"gather {field}", run=run, check=None, stay=True)
        failed = []
        with mock.patch.object(live, "gather_task", gather):
            engine = Engine(rig.ctx, live.make_tasks(rig.ctx, settings, None, (), {}, world.menu),
                            recover=lambda ctx: None, log=rig.ctx.log)
            engine.run(max_tasks=tasks)
        failed = rig.said("fail")
        self.assertEqual(failed, [])
        self.assertEqual(rig.ctx.controller.held, set())
        return rig, world

    ON = dict(auto_quests=["Bucko Bee"], ant_quests=True,
              dispensers={"blueberry": True, "strawberry": False, "glue": False, "ant_pass": False})

    def test_a_giver_switched_on(self):
        rig, world = self.play(**self.ON)
        gather = [f for f in world.gathered if f != "Stump"]
        self.assertEqual(gather, ["Pine Tree", "Blue Flower"])  # the tokens, then the next quest's pollen
        self.assertEqual(world.pressed("Blue Field Booster"), 1)
        self.assertEqual(world.pressed("Talk to Bucko"), 2)  # hand in, and take the next: one visit
        self.assertEqual(rig.trips.count("gtq_bucko"), 1)
        self.assertEqual(self.handed_in, [("Bucko Bee", "Booster")])  # for the tracker's Quests tab
        self.assertEqual(world.pressed("Ant Challenge"), 1)  # one pass
        self.assertEqual(world.pressed("Blueberry"), 1)
        self.assertEqual([i["new"] for i in rig.said("quest") if "new" in i], ["Bucko Bee: Picnic"])
        # What only the player can do is said once, and then it goes on gathering
        self.assertEqual([i["objective"] for i in rig.said("quest") if "needs_you" in i],
                         ["Feed 25 Blueberries to your Bees. 0/25"])
        self.assertEqual(world.gathered[-1], "Stump")
        # The other giver's finished quest is left to the player
        self.assertFalse(any("polar" in t for t in rig.trips))
        self.assertIn("finished: turn it in yourself",
                      [i.get("message") for i in rig.said("quest") if i.get("done") == "Polar Bear: Trail Mix"])

    def test_nothing_is_started_near_the_end(self):
        """With 5 minutes left a turn-in still fits, the ants don't; with 2 minutes nothing does."""
        world, rig = mock.Mock(), self.rig()
        done = q.Quest("Bucko Bee", "Goo", [q.parse_objective("Collect 5 Blue Goo. Complete! Talk to Bucko Bee.")])
        ants = q.Quest("Riley Bee", "Rampage", [q.parse_objective("Defeat 20 Ants. 0/20")])
        busy = q.Quest("Bucko Bee", "Picnic", [q.parse_objective("Feed 25 Blueberries to your Bees. 0/25")])
        settings = {**st.DEFAULTS, "mode": "quests", **self.ON}
        rig.ctx.settings = settings
        with mock.patch.object(live, "gather_task", world):
            task = live.make_tasks(rig.ctx, settings, None, (), {}, lambda only=None: [])[-1]
        for left, quests, action in ((300, [done, ants], "turn_in"), (120, [done, ants], None), (300, [ants, busy], None),
                                     (900, [ants, busy], "ant")):
            rig.ctx.deadline = rig.clock.now() + left
            plan = task.plan(quests, rig.ctx)
            self.assertEqual(plan and plan.action, action, (left, action))

    def test_everything_off(self):
        rig, world = self.play()
        self.assertEqual([t for t in rig.presses if "Talk" in t or "Ant" in t or "Dispenser" in t], [])
        self.assertFalse(any(t.startswith(("gtq", "gtc")) for t in rig.trips))
        self.assertEqual((world.turned_in, self.handed_in), (0, []))
        self.assertEqual([k for _t, k, what in rig.keys.events if what == "down" and k in "234567"], [])

    def test_the_order_of_the_evening(self):
        rig, _world = self.play(**self.ON)
        trips = [t for t in rig.trips if t.startswith(("gt", "ant"))]
        self.assertEqual(trips, ["gtc_blueberry_cannon", "gtb_blue", "gtq_bucko", "gtc_ant_pass", "ant_to_challenge",
                                 "ant_stand"])


class HiveRow(RecordingBackend):
    """A flat hive row in the game, for the real walker, routes and tasks. x: tiles from the ramp, y: from the hives'
    wall. way: the camera, in presses to the right of the routes' way. combs, dark: whether they tell the way."""

    def __init__(self, slot=4, aside=0.0, y=5.0, way=3, bag=60.0, combs=False, dark=False, **state):
        clock = FakeClock()
        super().__init__(clock)
        self.pad = 9.6 * slot - 5.6
        self.x, self.y, self.way, self.bag, self.combs, self.dark = self.pad + aside, y, way, bag, combs, dark
        self.dark_after_reset, self.back_after, self.back_at = True, 4, None
        self.field_dark, self.lost = None, False  # the way that is dark in the field too; the next Enter does nothing
        self.held, self.making, self.ran, self.log, self.resets, self.blind = set(), False, [], [], [], 0
        self.e_lost = 0  # so many presses of E the game misses
        real = clock.sleep
        clock.sleep = lambda s: (self.go_on(s), real(s))
        c = Controller(self, clock, threading.Event())
        walker = Walker(c, lambda: 27.0)
        detect = mock.Mock(side_effect=self.value)
        detect.value = self.value
        runner = RouteRunner(c, walker, detect)
        run = runner.run
        runner.run = lambda name, *a: (self.ran.append(name), run(name, *a))
        self.ctx = types.SimpleNamespace(
            state={"where": "unknown", "facing_unknown": True, **state}, controller=c, walker=walker, detect=detect,
            runner=runner, log=lambda e, **i: self.log.append((e, i)), field_here=lambda: None,
            hive_sight=types.SimpleNamespace(way=self.look))
        self.drv = types.SimpleNamespace(game_frame=lambda: None)
        self.ctx.rescan_slot = lambda: live.rescan_slot(self.ctx, None, self.drv)

    def key_down(self, key):
        super().key_down(key)
        self.held.add(key)
        self.way = (self.way + {"period": 1, "comma": -1}.get(key, 0)) % 8
        self.blind += key in "wasd" and self.ctx.state["facing_unknown"]
        if key == "e":
            if self.prompt() != "Make Honey":
                raise AssertionError(f"E on {self.prompt()!r}")
            self.making = not self.e_lost
            self.e_lost = max(0, self.e_lost - 1)
        if key == "enter":
            self.back_at, self.lost = None if self.lost else self.clock.now() + self.back_after, False

    def key_up(self, key):
        super().key_up(key)
        self.held.discard(key)

    def go_on(self, s):
        if self.back_at is not None and self.clock.now() + s >= self.back_at:
            self.resets.append(self.bag)
            self.x, self.y, self.way, self.bag, self.back_at, self.making = self.pad, 5.0, 5, 0.0, None, False
            self.dark = self.dark_after_reset
        if self.making:
            self.bag = max(0.0, self.bag - 10 * s)
            self.making = self.bag > 0
        across, out = ("d" in self.held) - ("a" in self.held), ("w" in self.held) - ("s" in self.held)
        if across or out:
            turned, far = math.radians(45 * self.way), 27 / 4 * s / math.hypot(across, out)
            self.x = max(0.0, self.x + far * (across * math.cos(turned) + out * math.sin(turned)))
            self.y = max(0.0, self.y + far * (out * math.cos(turned) - across * math.sin(turned)))

    def prompt(self, *_):
        if abs(self.x - self.pad) > 2.5 or not 1.5 <= self.y <= 6.5:
            return ""
        return "Stop Making Honey" if self.making else "Make Honey" if self.bag else "To Make Honey, Collect Pollen"

    def value(self, name):
        text = self.prompt()
        return {"in_tent": False, "cannon_prompt": False, "hive_prompt": text == "Make Honey", "hive_converting": text.startswith("Stop"),
                "hive_banner": text.startswith("To"), "backpack_pct": self.bag, "backpack_empty": self.bag <= 0,
                "disconnected": False,
                "facing_away_from_hive": 0.8 if self.dark and text and self.way == 0 or
                not text and self.way == self.field_dark else 0.05}[name]

    def look(self, turn, near):
        for _ in range(8):
            turn(1)
        return self.way if self.combs else None

    def start(self):
        with mock.patch.object(rejoin, "prompt_text", self.prompt):
            live.go_to_hive(self.ctx, None, self.drv)

    def said(self, event, key):
        return [i[key] for e, i in self.log if e == event and key in i]


class Start(Case):
    """The run's start on the pad or beside it, and the camera's direction when nothing tells it."""

    def test_honey_is_made_before_the_reset(self):
        for where in ("unknown", "field", "hive"):
            for way in range(8):
                for aside, y in ((0, 5.0), (2.4, 6.0), (-2.4, 1.6)):  # any step could lead off the pad
                    row = HiveRow(way=way, aside=aside, y=y, bag=96.0, where=where)
                    live.face_the_routes_way(row.ctx)
                    self.assertEqual((row.resets, row.blind, row.way), ([0.0], 0, 0), (where, way, aside))
                    self.assertEqual(row.said("converted", "how"), ["bar"])
                    self.assertEqual((row.ctx.state["where"], row.ctx.state["facing_unknown"]), ("hive", False))
                    self.assertEqual(row.said("balloon", "how"), [])  # what is in the balloon stays there

    def test_honey_is_made_before_the_reset_of_a_way_home_too(self):
        row = HiveRow(bag=96.0, where="field", field_here="Rose")
        self.assertEqual(tasks.walk_home(row.ctx), "reset")
        self.assertEqual((row.resets, row.blind), ([0.0], 0))

    def test_a_lost_press_of_e_does_not_cost_the_bag(self):
        for lost, left in ((1, 0.0), (99, 96.0)):  # and when none of them works, the reset all the same
            row = HiveRow(way=3, bag=96.0)
            row.e_lost = lost
            live.face_the_routes_way(row.ctx)
            self.assertEqual((row.resets, row.ctx.state["facing_unknown"]), ([left], False))
        self.assertEqual(len(row.said("warn", "message")), 1 + 2)

    def test_away_from_the_pad_there_is_no_honey_to_make(self):
        row = HiveRow(aside=20, bag=96.0)
        live.face_the_routes_way(row.ctx)
        self.assertEqual((row.resets, row.blind, row.said("converted", "how")), ([96.0], 0, []))

    def test_honey_is_made_before_the_reset_after_a_rejoin(self):
        """The bag is kept across servers."""
        row = HiveRow(way=4, bag=96.0, where="field", field_here="Rose", facing_unknown=False)

        def claim(walker, *_args, **_kw):
            row.way = 1  # it isn't the way it seemed, and nothing tells
            return 4
        with mock.patch.object(live, "rejoin", return_value=True), mock.patch.object(live, "focus_game"), \
                mock.patch.object(live, "face_hives", return_value=[4]), mock.patch.object(live, "natro_claim", claim):
            live.back_in_game(row.ctx, None, row.drv)
        self.assertEqual((row.resets, row.blind, row.way), ([0.0], 0, 0))
        self.assertEqual((row.ctx.state["where"], row.ctx.runner.hive_slot), ("hive", 4))

    def test_beside_the_pad_with_the_slot_unknown_the_row_is_walked_first_and_once(self):
        for slot in (2, 6):
            row = HiveRow(slot, aside=5, y=9.0, combs=True, slot_unknown=True)
            row.start()
            self.assertEqual((row.said("home", "how"), row.ran, row.resets), (["rescan"], [], []))
            self.assertEqual((row.said("hive", "slot"), row.ctx.runner.hive_slot), ([slot], slot))
            self.assertEqual(sum("already yours" in m for m in row.said("hive", "message")), 1)
            self.assertFalse(row.ctx.state["slot_unknown"])
            self.assertLess(row.clock.now(), 60)

    def test_beside_the_pad_with_the_slot_in_the_settings(self):
        row = HiveRow(4, aside=5, y=9.0, combs=True, slot_unknown=False)
        row.ctx.runner.hive_slot = 4
        row.start()
        self.assertEqual((row.said("home", "how"), row.said("hive", "slot")), (["home_approach"], []))

    def test_on_the_pad_with_the_slot_unknown(self):
        row = HiveRow(4, combs=True, slot_unknown=True)
        row.start()
        self.assertEqual((row.said("hive", "slot"), row.resets, row.ctx.state["slot_unknown"]), ([4], [], False))
        self.assertIn("slot_unknown", live.run.__wrapped__.__code__.co_consts)  # which itself needs the game

    def test_resets_that_do_not_tell_the_way_leave_it_unknown(self):
        """Nothing walks from there: not the way home, and not the next task when that failed too."""
        row = HiveRow(aside=30, y=60, way=0, where="field", facing_unknown=False)
        row.dark_after_reset = False
        with self.assertRaises(TaskFailed):
            tasks.reset_to_hive(row.ctx)
        self.assertEqual((row.ctx.state["facing_unknown"], row.ctx.state["turned"]), (True, 0))
        with self.assertRaises(TaskFailed):
            tasks.walk_home(row.ctx)
        self.assertNotEqual(row.ctx.state["where"], "hive")
        with self.assertRaises(TaskFailed):
            tasks.GatherTask("Rose", "gtf_rose", "wf_rose").run(row.ctx)
        self.assertEqual((set(row.ran), row.blind), ({"reset_to_hive"}, 0))

    def test_nor_do_resets_from_the_own_pad(self):
        """Making honey first says "hive"; an errand would set off from there."""
        row = HiveRow(way=3, bag=96.0, where="field", facing_unknown=False)
        row.dark_after_reset = False
        with self.assertRaises(TaskFailed):
            tasks.reset_to_hive(row.ctx)
        self.assertEqual((row.resets[0], row.ctx.state["where"], row.ctx.state["facing_unknown"]), (0.0, "walking", True))

    def test_a_dark_view_in_the_field_is_not_the_hive(self):
        """The respawn comes late, or a key of the reset got lost: the camera looks round in the field, where one way can
        be as dark as the inside of the hive."""
        for back_after in (4, 10, 14, None):
            for dark in range(8):
                row = HiveRow(aside=60, y=80, way=0, combs=True, where="field", facing_unknown=False)
                row.field_dark, row.back_after = dark, back_after or 4
                row.lost = back_after is None
                tasks.reset_to_hive(row.ctx)
                self.assertEqual((row.way, row.blind, row.prompt()[:2]), (0, 0, "To"), (back_after, dark))
                self.assertEqual((row.ctx.state["where"], row.ctx.state["facing_unknown"]), ("hive", False))
                self.assertEqual(len(row.ran), 2 if back_after is None else 1)

    def test_defeated_in_a_field_and_nothing_tells_the_way(self):
        row = HiveRow(way=5, bag=0.0, where="field", field_here="Rose", facing_unknown=False, turned=2)
        with self.assertRaises(RouteFailed):
            tasks.GatherTask("Rose", "gtf_rose", "wf_rose").check_back_at_hive(row.ctx)
        self.assertEqual((row.ctx.state["facing_unknown"], row.ctx.state["field_here"]), (True, None))
        self.assertEqual(tasks.walk_home(row.ctx), "reset")
        self.assertEqual((row.ran, row.blind), (["orient_at_hive", "reset_to_hive"], 0))

    def test_defeated_and_nobody_noticed(self):
        """The task then fails for another reason, and the next one set off with the camera as the respawn left it."""
        for where in ("arriving", "field"):
            row = HiveRow(way=5, bag=0.0, combs=True, where=where, field_here="Rose", facing_unknown=False)
            tasks.recover(row.ctx)
            self.assertEqual((row.way, row.blind, row.resets, row.ctx.state["where"]), (0, 0, [], "hive"))

    def test_no_reset_when_the_camera_is_clear(self):
        rig = self.rig()
        with mock.patch.object(live, "orient_at_hive"), mock.patch.object(live, "reset_to_hive") as reset:
            live.face_the_routes_way(rig.ctx)
        reset.assert_not_called()

    def test_left_tilted_up_at_the_night_sky(self):
        """2026-12-23: that is as dark as the inside of the hive, which tells the way, and it is so all round. The
        character walked off the wrong way, found no hive of its own, and the reset then emptied the bag."""
        clock, camera = FakeClock(), {"down": -40, "turned": 3}

        class Keys(RecordingBackend):
            def key_down(self, key):
                super().key_down(key)
                camera["turned"] += {"period": 1, "comma": -1}.get(key, 0)
                camera["down"] = max(-80, min(80, camera["down"] + {"pageup": 15, "pagedown": -15}.get(key, 0)))

        def dark(_name):
            return 0.97 if camera["down"] < 0 else 0.8 if camera["turned"] % 8 == 0 else 0.04
        c = Controller(Keys(clock), clock, threading.Event())
        walker = Walker(c, lambda: 27.0)
        ctx = types.SimpleNamespace(state={}, log=lambda e, **i: None, controller=c, walker=walker,
                                    runner=RouteRunner(c, walker, types.SimpleNamespace(value=dark)))
        live.face_the_routes_way(ctx)
        self.assertEqual((camera["turned"] % 8, ctx.state["turned"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
