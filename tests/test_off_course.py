"""Somewhere wrong on the way to a field (asked for on 2027-01-02): in the Ticket Shop's tent, in a tunnel, beside another
field. Then a reset, and on from the hive, instead of looking for a way out on foot for minutes."""

import json
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.core.png import load_png
from bss.macro import dryrun
from bss.macro import settings as st
from bss.macro.ahk import AhkPattern
from bss.macro.detect import Detect
from bss.macro.engine import TaskFailed
from bss.macro.fight import FightTask
from bss.macro.routes import RouteFailed, RouteRunner
from bss.macro.tasks import GatherTask, off_course, to_field, walk_home
from tests import test_leash

PICTURES = Path(__file__).parent / "pictures"


def pretend(fail=(), bag=5.0, sees=()):
    """A ctx whose routes only leave their names in ran. sees: what the screen shows all the time."""
    ran = []

    def run(name):
        ran.append(name)
        if name in fail:
            raise RouteFailed(name, 0, {"walk": {}}, "reset", "test")
    clock = FakeClock()
    ctx = types.SimpleNamespace(state={"where": "arriving"}, log=None, runner=types.SimpleNamespace(run=run))
    ctx.detect = type("Detect", (), {"__call__": lambda self, name: name in sees,
                                     "value": lambda self, name: bag if name == "backpack_pct" else name in sees})()
    ctx.controller = Controller(RecordingBackend(clock), clock, threading.Event())
    return ctx, ran


class Home(unittest.TestCase):
    def home(self, ctx):
        with mock.patch("bss.macro.tasks.reset_to_hive") as reset:
            how = walk_home(ctx)
        self.assertEqual(reset.call_count, how == "reset")
        self.assertIsNone(ctx.state.get("off_course"))  # the next way home is an ordinary one again
        return how

    def test_a_reset_at_once(self):
        for bag in (0.0, 19.0, None):
            for sees in ((), ("in_tent",), ("cannon_prompt",)):
                ctx, ran = pretend(bag=bag, sees=sees)
                ctx.state["field_here"], said = "Cactus", []
                ctx.log = lambda event, _said=said, **info: _said.append((event, info))
                off_course(ctx, "landed in Cactus, not Pine Tree")
                self.assertEqual((self.home(ctx), ran), ("reset", []))
                self.assertEqual(said, [("home", {"how": "reset", "bag": bag, "why": "landed in Cactus, not Pine Tree"})])
                self.assertIsNone(ctx.state["field_here"])

    def test_with_pollen_in_the_bag_one_way_on_foot_first(self):
        for sees, field, way in (((), None, "home_approach"), (("in_tent",), None, "leave_cannon"), ((), "Cactus", "wf_cactus")):
            for fail in (False, True):
                ctx, ran = pretend(bag=60.0, sees=sees, fail=(way,) if fail else ())
                ctx.state["field_here"] = field
                off_course(ctx, "test")
                self.assertEqual((self.home(ctx), ran), ("reset" if fail else way, [way]))

    def test_on_its_own_pad_there_is_nothing_to_reset(self):
        ctx, ran = pretend(sees=("hive_prompt",))
        off_course(ctx, "test")
        self.assertEqual((self.home(ctx), ran), ("already", []))

    def test_any_other_way_home_is_walked_as_before(self):
        ctx, ran = pretend(fail=("home_approach", "leave_alcove"))
        self.assertEqual(self.home(ctx), "reset")
        self.assertEqual(ran, ["home_approach", "leave_alcove", "unstick", "home_approach"])


class OnTheWay(unittest.TestCase):
    def test_there(self):
        ctx, ran = pretend()
        ctx.state["off_course"] = "the trip before"
        to_field(ctx, "gtf_rose", "Rose")
        self.assertEqual((ran, "off_course" in ctx.state), (["gtf_rose"], False))

    def test_the_way_broke_off(self):
        ctx, _ran = pretend(fail=("gtf_rose",))
        with self.assertRaises(RouteFailed):
            to_field(ctx, "gtf_rose", "Rose")
        self.assertEqual(ctx.state["off_course"], "the way to Rose went wrong")

    def test_by_real_pictures(self):
        for name, wrong in (("tent_back", True), ("tent_corner", True), ("tent_not_cannon", False)):
            ctx, _ran = pretend()
            picture = load_png(PICTURES / f"{name}.png")
            ctx.detect = Detect(types.SimpleNamespace(detectors={}), lambda picture=picture: picture, ctx.controller.clock)
            if wrong:
                with self.assertRaisesRegex(TaskFailed, "in the Ticket Shop's tent, not Rose"):
                    to_field(ctx, "gtf_rose", "Rose")
            else:
                to_field(ctx, "gtf_rose", "Rose")
            self.assertEqual("off_course" in ctx.state, wrong, name)

    def test_still_at_the_hive(self):
        ctx, _ran = pretend(sees=("hive_prompt",))
        type(ctx.detect).prompt_up = lambda self: True
        with self.assertRaisesRegex(TaskFailed, "still at the hive"):
            to_field(ctx, "gtf_rose", "Rose")
        ctx, _ran = pretend()  # a planter's prompt, or another player's
        type(ctx.detect).prompt_up = lambda self: True
        to_field(ctx, "gtf_rose", "Rose")


class Sprinkler(unittest.TestCase):
    """The game refuses it in a tunnel: the surest sign there is."""

    def presses(self, sees=(), sure=False):
        ctx, _ran = pretend(sees=sees)
        ctx.walker = types.SimpleNamespace(walk=lambda *a: None)
        task = GatherTask("Rose", "gtf_rose")
        task.placed, pressed = sure, []
        task.press_sprinkler = lambda ctx, *old, jump=None: pressed.append(1) or "field"
        with self.assertRaisesRegex(TaskFailed, "not in Rose"):
            task.place_once(ctx)
        self.assertIn("off_course", ctx.state)
        return len(pressed)

    def test_not_looked_for_far_and_wide(self):
        self.assertEqual(self.presses(), 5)
        self.assertEqual(self.presses(sure=True), 13)  # the picture showed the field
        self.assertEqual(self.presses(sees=("in_tent",), sure=True), 1)


class Cannon(unittest.TestCase):
    """The way to the cannon is tried again and again, each time after a walk home. To a field: once more at most."""

    def tried(self, lands, tent=False):
        with tempfile.TemporaryDirectory() as folder:
            for name, steps, to in (("way", [{"tries": {"route": "quick", "back": ["back"], "lost_route": "lost", "times": 4}}], lands),
                                    ("quick", [{"strafe_until": {"keys": ["a"], "detector": "cannon_prompt", "max_s": 1}}], "cannon"),
                                    ("back", [{"walk": {"tiles": 1, "keys": ["d"]}}], "hive"),
                                    ("lost", [{"walk": {"tiles": 1, "keys": ["d"]}}], "hive")):
                (Path(folder) / f"{name}.json").write_text(json.dumps(
                    {"name": name, "measured": False, "lands": to, "facing": "away_from_hive", "params": [], "steps": steps}))
            clock = FakeClock()
            c = Controller(RecordingBackend(clock), clock, threading.Event())
            runner = RouteRunner(c, types.SimpleNamespace(walk=lambda *a, **k: None, _speed=lambda: 28),
                                 lambda name: tent and name == "in_tent", folder=Path(folder))
            with self.assertRaises(RouteFailed):
                runner.run("way")
            return sum(line == "route quick" for line in runner.log)

    def test_how_often(self):
        self.assertEqual(self.tried("field"), 2)
        self.assertEqual(self.tried("field", tent=True), 1)
        self.assertEqual(self.tried("giver"), 4)


class Mobs(unittest.TestCase):
    """A visit only for mobs places no sprinkler that the game could refuse."""

    def fight(self, unseen=True, feed=(), bags=(3.0, 3.0)):
        ctx, _ran = pretend()
        left = list(bags)
        type(ctx.detect).value = lambda self, name: left.pop(0) if len(left) > 1 else left[0]
        ctx.fields_here = lambda: None if feed is None else list(feed)
        task = FightTask("Rose", "gtf_rose")
        task.unseen, task.tend_menu, task.watch = unseen, lambda ctx: None, None
        task.step = lambda ctx, right, ahead: ctx.controller.wait(1)
        task.at = [0.0, 0.0]
        clock = ctx.controller.clock
        try:
            return task.fight(ctx, clock.now() + 45)
        except TaskFailed as e:
            self.assertEqual(ctx.state["off_course"], str(e))
            self.assertLess(clock.now(), 28)
            return str(e)

    def test_where_nothing_says_that_it_is_a_field(self):
        self.assertEqual(self.fight(), "nothing says this is Rose")

    def test_any_sign_is_enough(self):
        for kw in ({"unseen": False}, {"feed": ("Rose",)}, {"feed": None}, {"bags": (3.0, 3.4)}, {"bags": (None, None)}):
            self.assertEqual(self.fight(**kw), "time", kw)


class WholeTrip(unittest.TestCase):
    def test_it_resets_and_goes_again(self):
        """The first way out ends in the tent, the second in the field."""
        seen, value = [], dryrun.SimDetect.value

        def once(self, name):
            if name == "in_tent" and self.ctx.state.get("where") == "arriving" and not seen:
                return seen.append(1) or True
            return value(self, name)
        with mock.patch.object(dryrun.SimDetect, "value", once):
            ctx = dryrun.run(minutes=12, field="Sunflower")
        events = [(e, i.get("error") or i.get("why")) for _t, e, i in ctx.events if e in ("fail", "home", "gathered")]
        self.assertIn("tent", events[0][1])
        self.assertEqual(events[1], ("home", "in the Ticket Shop's tent, not Sunflower"))
        self.assertEqual(events[2][0], "gathered")
        self.assertEqual([e for e, _ in events].count("fail"), 1)

    def test_a_tunnel(self):
        """60 tiles beside the field, where no step leads into it: given up soon, and nothing is placed."""
        settings, state = json.loads(json.dumps(st.DEFAULTS)), []
        for pattern in (None, AhkPattern("nm_Walk(4, RightKey)\nnm_Walk(4, LeftKey)", "own")):
            if pattern:
                settings["fields"]["Rose"] = {"pattern": "own", "minutes": 10}
            with mock.patch.object(st, "load_pattern", lambda name, pattern=pattern: pattern):
                world = test_leash.gather(settings, "Rose", 10, start=(60.0, 60.0), signs=lambda t: False,
                                          prepare=lambda world, ctx: state.append(ctx.state))
            self.assertIn("not in Rose", world.failed or "")
            self.assertEqual((state[-1]["off_course"], world.sprinkler), (world.failed, None))
            self.assertLess(world.clock.now(), 30)


if __name__ == "__main__":
    unittest.main()
