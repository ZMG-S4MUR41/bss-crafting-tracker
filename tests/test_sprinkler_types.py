"""The other sprinklers: where they go, the jumps they are placed in, and a stay without one that can be seen."""

import math
import types
import unittest
from unittest import mock

from bss.core.contracts import FakeClock
from bss.macro import settings as st
from bss.macro.ahk import AhkPattern
from bss.macro.dryrun import route_names
from bss.macro.engine import TaskFailed, load_fields
from bss.macro.leash import MARGIN
from bss.macro.live import gather_task
from bss.macro.middle import Found
from bss.macro.settings import FieldSetup
from bss.macro.sprinkler import spin
from bss.macro.sprinkler_types import APART, HOLD_LEAST_S, HOLD_MOST_S, HOLD_S, NAMES, STEPS, Jump, group, middle_for
from bss.macro.tasks import GatherTask
from tests import test_course

COUNT = {"silver": 2, "golden": 3, "diamond": 4}


class Places(unittest.TestCase):
    def test_as_many_as_there_are_round_the_middle(self):
        self.assertEqual({kind: len(group(kind)) for kind in STEPS}, COUNT)
        for kind in STEPS:
            places = group(kind)
            for axis in (0, 1):
                self.assertAlmostEqual(sum(p[axis] for p in places), 0)
            for a, b in zip(places, places[1:]):  # from one to the next is one straight walk
                self.assertAlmostEqual(math.dist(a, b), APART)
        self.assertEqual([group(kind) for kind in NAMES if kind not in STEPS], [[], [], []])

    def test_none_comes_near_the_edge_of_any_field(self):
        for field in load_fields():
            (x, y), (w, h) = st.field_middle(field), st.field_half(field)
            edges = x - w, y - h, x + w, y + h
            for kind in STEPS:
                for turns in range(8):
                    for spot in ((x, y), (x - w, y - h), (x + w, y), (x + 40, y + 40)):
                        middle = middle_for(group(kind), spot, turns, edges)
                        for place in group(kind):
                            px, py = (m + v for m, v in zip(middle, spin(place, turns)))
                            self.assertLessEqual(max(abs(px - x) - w, abs(py - y) - h), -MARGIN + 1e-6)
                    self.assertAlmostEqual(math.dist(middle_for(group(kind), (x, y), turns, edges), (x, y)), 0)

    def test_the_jump_learns_from_a_refusal(self):
        jump = Jump()
        for why, hold in (("field", 0.15), ("field", 0.1), ("field", HOLD_LEAST_S), ("close", 0.15)):
            jump.refused(why)
            self.assertAlmostEqual(jump.hold, hold)
        for _ in range(20):
            jump.refused("close")
        self.assertEqual(jump.hold, HOLD_MOST_S)


class Placing(unittest.TestCase):
    """GatherTask up to the first round, with a character that walks where the keys lead."""
    LAP = "nm_Walk(8, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nnm_Walk(6, BackKey)"

    def start(self, kind, answers=(), state=None, setup=None, **kw):
        """answers: what the game says after each press of the key; None from then on."""
        self.at, self.pressed, self.events, self.held, self.holds = [0.0, 0.0], [], [], {}, []
        answers, clock = list(answers), FakeClock()

        def walk(tiles, key):
            self.at[0 if key in "ad" else 1] += tiles * (1 if key in "dw" else -1)

        def tap(key, _seconds):
            self.assertEqual(key, "1")
            self.pressed.append(tuple(self.at))
            self.holds.append(round(clock.now() - self.held["space"], 3) if "space" in self.held else None)

        def said():  # it goes away after a second
            n = len(self.pressed)
            return answers[n - 1] if 0 < n <= len(answers) and not clock.sleep(0.4) else None
        self.ctx = types.SimpleNamespace(
            state={} if state is None else state, log=lambda e, **i: self.events.append((e, i)),
            sprinkler_refused=lambda: said() if clock.now() - self.last_press() < 1.5 else None,
            controller=types.SimpleNamespace(tap=lambda k, s: (tap(k, s), setattr(self, "when", clock.now())),
                                             wait=clock.sleep, clock=clock,
                                             down=lambda k: self.held.update({k: clock.now()}), up=self.held.pop),
            walker=types.SimpleNamespace(walk=walk, rotate=lambda n: None, level=lambda: None, zoom_out=lambda: None,
                                         level_out=lambda: None),
            detect=lambda name: False, sprinkler=mock.Mock())  # a look of the Saturator's sight would be a tuple out of nothing
        self.when = -99
        self.task = GatherTask("Mushroom", "gtf_mushroom", setup=setup or FieldSetup(pattern="x"),
                               ahk=AhkPattern(self.LAP), sprinkler_type=kind, **kw)
        self.task.natro_start(self.ctx)

    def last_press(self):
        return self.when

    def placed(self):
        return next(i["said"] for e, i in reversed(self.events) if "said" in i)

    def test_one_jump_for_each_and_back_to_the_middle(self):
        for kind, n in COUNT.items():
            self.start(kind)
            self.assertEqual(self.holds, [HOLD_S] * n)
            for a, b in zip(self.pressed, group(kind)):
                self.assertAlmostEqual(math.dist(a, b), 0)
            self.assertEqual(self.placed(), ["placed"] * n)
            self.assertAlmostEqual(math.dist(self.at, (-4, -3)), 0)  # where a round begins that goes round (0, 0)
            self.assertAlmostEqual(math.dist(self.task.track.place, self.task.home), 0)
            self.assertEqual(self.ctx.sprinkler.mock_calls, [])  # nobody looks for a Saturator
            self.assertEqual(self.held, {})

    def test_basic_is_one_press_on_the_ground_and_none_is_none(self):
        self.start("basic")
        self.assertEqual((self.pressed, self.holds), ([(0.0, 0.0)], [None]))
        self.start("none")
        self.assertEqual(self.pressed, [])
        self.assertEqual(self.ctx.sprinkler.mock_calls, [])

    def test_refused_it_jumps_as_natro_does_and_at_most_three_times(self):
        self.start("silver", [None, "close", "close", None])
        self.assertEqual(self.holds, [0.2, 0.2, 0.25, 0.3])
        self.assertEqual(self.placed(), ["placed", "placed"])
        self.start("golden", [None, "field", "field", "field", "close", None])
        self.assertEqual(self.holds, [0.2, 0.2, 0.15, 0.1, 0.1, 0.15])
        self.assertEqual(self.placed(), ["placed", "field", "placed"])  # that one is left out
        self.assertAlmostEqual(math.dist(self.at, (-4, -3)), 0)

    def test_those_of_the_last_visit(self):
        self.start("diamond", ["close"], state={"sprinklers": "Mushroom"})
        self.assertEqual((len(self.pressed), self.placed()), (1, ["close"]))
        self.start("diamond", ["close"] * 9, state={"sprinklers": "Rose"})  # not ours: one jump for each other place
        self.assertEqual((len(self.pressed), self.placed()), (6, ["close"] * 4))
        self.assertEqual(self.ctx.state["sprinklers"], "Mushroom")
        self.assertAlmostEqual(math.dist(self.at, (-4, -3)), 0)

    def test_beside_the_field_it_looks_further_with_one_jump_each(self):
        self.start("silver", ["field"] * 4, half=(16.0, 11.0))
        self.assertEqual(len(self.pressed), 6)
        first = group("silver")[0]
        self.assertEqual([tuple(round(a - b, 6) for a, b in zip(p, first)) for p in self.pressed[2:5]],
                         [(0, 0), (0, -8), (0, 8)])
        self.assertEqual(self.task.stands, (0.0, 8.0))
        with self.assertRaises(TaskFailed):
            self.start("silver", ["field"] * 99)
        self.assertEqual(len(self.pressed), 2 + 5)  # not far and wide: that is no field (test_off_course)

    def test_at_the_fields_edge_they_go_further_in(self):
        for turns in (0, 1, 2, -3):
            self.start("diamond", spot=(16.0, -11.0), half=(16.0, 11.0), setup=FieldSetup(pattern="x", turns=turns))
            pressed = [spin((x - 16, y + 11), turns) for x, y in self.pressed]  # seen from the spot, in the field's view
            for x, y in pressed:
                self.assertLessEqual(max(abs(16 + x) - 16, abs(-11 + y) - 11), -MARGIN + 1e-6, turns)
            x, y = self.task.leash.at  # and the middle of them is what everything is counted from
            self.assertAlmostEqual(math.dist((x - 16, y + 11), [sum(v) / 4 for v in zip(*pressed)]), 0)

    def test_a_pattern_cannot_place_more_of_them(self):
        for kind, may in (("supreme", True), ("basic", True), ("diamond", False), ("none", False)):
            task = GatherTask("Mushroom", "gtf_mushroom", sprinkler_type=kind)
            ctx = types.SimpleNamespace(walker=types.SimpleNamespace(controller=mock.Mock()))
            hands = task.hands(ctx)
            hands.held = ["w"]
            hands.tap("1", 1)
            hands.down("1")
            self.assertEqual(bool(ctx.walker.controller.mock_calls), may, kind)


class Seen(test_course.Meadow):
    """What the game says of four that are to stand 3.5 tiles apart at least."""
    def key_down(self, key):
        super().key_down(key)
        if key == "1":
            self.stand = getattr(self, "stand", [])
            here = self.x, self.y
            self.refused = "field" if self.beyond() > 0 else "close" if any(
                math.dist(p, here) < 3.5 for p in self.stand) else False
            self.stand += [] if self.refused else [here]


class Stay(test_course.Stay):
    """Whole gathers, in which steps are off and Haste is misread, but nothing ever sees a sprinkler."""

    for _name in [n for n in dir(test_course.Stay) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    def whole(self, kind, seed=0, sure=True, minutes=11, field="Mushroom"):
        self.looks = []

        def prepare(world, ctx):
            task = world.task
            task.sprinkler_type, task.sprinkler_key = kind, None if kind == "none" else "1"

            def look(where, turn, turned=0, counted=None, again=False, before=None):
                turn(4)
                turn(-4)
                world.clock.sleep(1.0)
                world.advance()
                self.looks.append((world.clock.now(), world.above(), world.turn))
                return Found((-world.x, -world.y), "" if sure else "more than one place fits")
            ctx.field_sight = types.SimpleNamespace(look=look)
        return self.stay(minutes=minutes, seed=seed, field=field, meadow=Seen, prepare=prepare, seen=0.0)

    def test_it_stays_on_the_field_and_the_camera_mostly_above(self):
        for kind, seed in (("diamond", 0), ("golden", 1), ("basic", 2)):
            w = self.whole(kind, seed)
            self.assertIsNone(w.failed)
            self.assertEqual(len(w.stand), COUNT.get(kind, 1))
            self.assertLess(w.out, 0.5)
            self.assertLess(w.average(), 4.5)  # 0.3 to 4.05 in 30 runs
            self.assertGreater(len(w.got), 100)  # it goes for tokens too
            levels = [i["why"] for e, i in w.events if e == "camera" and i["view"] == "level"]
            self.assertEqual(levels[:-1], ["looking where in the field it stands"] * 3)
            self.assertFalse(any(above for _t, above, _turn in self.looks))
            self.assertFalse([i for e, i in w.events if e == "sprinkler" and "looked_for" in i])

    def test_not_sure_where_is_no_reason_to_leave(self):
        w = self.whole("diamond", sure=False)
        self.assertIsNone(w.failed)
        self.assertEqual(len(w.stand), 4)
        self.assertEqual({i["why"] for i in self.said(w, "where")}, {"more than one place fits"})

    def test_none(self):
        w = self.whole("none")
        self.assertEqual((w.failed, w.presses), (None, 0))
        self.assertEqual(len(self.said(w, "where")), 3)


class Settings(unittest.TestCase):
    def test_the_type(self):
        s = st.json.loads(st.json.dumps(st.DEFAULTS))
        self.assertEqual(st.sprinkler_of(s), ("1", "supreme"))
        for kind in NAMES:
            s["sprinkler_type"] = kind
            self.assertTrue(st._fits(kind, "supreme", "sprinkler_type"))
            task = gather_task(s, "Rose", route_names(), load_fields())
            self.assertEqual((task.sprinkler_type, task.sprinkler_key), (kind, None if kind == "none" else "1"))
        for wrong in ("Supreme", "", 1, None, ["basic"], {}):
            self.assertFalse(st._fits(wrong, "supreme", "sprinkler_type"))
        self.assertEqual(st.sprinkler_of({"sprinkler_key": None, "sprinkler_type": "golden"}), (None, "none"))


if __name__ == "__main__":
    unittest.main()
