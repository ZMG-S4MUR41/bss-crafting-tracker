"""A whole evening in a made-up game: the real engine, planner, trips and prompt rules together. Only the walking,
the gathering and the game itself are fakes (tests/test_errands.Rig fails the test when E goes down on anything
but the prompt it has just read)."""

import threading
import types
import unittest
from unittest import mock

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro import live
from bss.macro import quests as q
from bss.macro import settings as st
from bss.macro.engine import Engine
from bss.macro.movement import Walker
from bss.macro.routes import RouteRunner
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


class Start(Case):
    """The run's start on the pad, with a camera nobody can tell the direction of."""

    def begin(self, prompt, pad=True):
        rig, done = self.rig(), []
        rig.ctx.detect = lambda name: name == prompt and pad
        fail = live.RouteFailed("orient_at_hive", 2, {"orient": {}}, "retry", "not clear")
        with mock.patch.object(live, "orient_at_hive", side_effect=fail), \
                mock.patch.object(live, "reset_to_hive", lambda ctx: done.append("reset")), \
                mock.patch.object(live.ConvertTask, "run", lambda self, ctx: done.append("convert")):
            live.face_the_routes_way(rig.ctx)
        return done

    def test_honey_is_made_before_the_reset(self):
        self.assertEqual(self.begin("hive_prompt"), ["convert", "reset"])
        self.assertEqual(self.begin("hive_prompt", pad=False), ["reset"])  # not on the pad any more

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
