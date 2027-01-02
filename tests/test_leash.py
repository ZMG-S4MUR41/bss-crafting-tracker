"""Staying in the field: the leash's sums, and whole gathers of a pretend character that really moves with the keys,
with step errors, Haste misread and a sprinkler that is mostly hidden."""

import math
import random
import threading
import types
import unittest
from unittest import mock

from bss.core.contracts import Controller, FakeClock, KeyBackend, RecordingBackend, StopRequested
from bss.macro import settings as st
from bss.macro.ahk import AhkPattern
from bss.macro.dryrun import route_names
from bss.macro.engine import TaskFailed, load_fields
from bss.macro.leash import LAG, MARGIN, SEARCH, SLACK, Leash, LeashedHands, Paced, one_round, round_about
from bss.macro.live import gather_task
from bss.macro.movement import Walker
from bss.macro.settings import FieldSetup
from bss.macro.sprinkler import Track, spin
from bss.macro.tasks import GatherTask

DIRS = {"w": (0, 1), "s": (0, -1), "a": (-1, 0), "d": (1, 0)}


class World(KeyBackend):
    """A field and the character in it, in tiles from the field's true middle on Natro's arrival view. What the macro
    can't know: every step is off by about 3%, Haste is misread by 10% now and then, the sprinkler shows in a share
    `seen` of the glances. walls: they stop the character at the edges, else it walks on."""

    def __init__(self, clock, half, start, turn, rng, walls=False, seen=0.3, older=None, false=lambda world, t: None):
        self.clock, self.half, self.rng, self.walls, self.seen = clock, half, rng, walls, seen
        (self.x, self.y), self.turn, self.tilt = start, turn, 0
        self.held, self.last = set(), clock.now()
        self.slip = self.haste = 1.0
        self.haste_until = 0.0
        self.start, self.older, self.false = start, older, false  # older: a sprinkler of the last visit
        self.sprinkler, self.refused = None, False
        self.out = self.outside_s = self.tiles = self.still = 0.0
        self.reached = [0.0] * 4
        self.presses, self.missed = 0, 0  # of the sprinkler's key; missed: how many first ones don't count
        self.spent = []  # (seconds, x, y) from the sprinkler, once it stands

    def beyond(self):
        return max(abs(self.x) - self.half[0], abs(self.y) - self.half[1])

    def advance(self):
        while self.last < self.clock.now() - 1e-12:
            dt = min(self.clock.now() - self.last, 0.25)
            self.last += dt
            if self.last > self.haste_until:
                self.haste = self.rng.choice((1.0, 1.0, 1.0, 1.1, 0.9))
                self.haste_until = self.last + self.rng.uniform(4, 25)
            dx = sum(DIRS[k][0] for k in self.held if k in DIRS)
            dy = sum(DIRS[k][1] for k in self.held if k in DIRS)
            self.still = 0.0 if dx or dy else self.still + dt
            if dx or dy:
                tiles = 27 / 4 * self.haste * self.slip * dt
                way = math.atan2(dx, dy) + math.radians(45 * self.turn)
                self.x, self.y = self.x + tiles * math.sin(way), self.y + tiles * math.cos(way)
                self.tiles += tiles
                if self.walls:
                    self.x, self.y = (max(-h, min(h, v)) for v, h in zip((self.x, self.y), self.half))
                r = self.reached
                self.reached = [min(r[0], self.x), min(r[1], self.y), max(r[2], self.x), max(r[3], self.y)]
            if self.sprinkler:  # looking for a place for it may lead anywhere
                self.out = max(self.out, self.beyond())
                self.outside_s += dt * (self.beyond() > 0.01)
                self.spent.append((dt, self.x - self.sprinkler[0], self.y - self.sprinkler[1]))

    def key_down(self, key):
        self.advance()
        self.held.add(key)
        self.turn += {"period": 1, "comma": -1}.get(key, 0)
        # presses from level; it goes no further up than straight over the character, 4 presses from there
        self.tilt = max(-7, min(4, self.tilt + {"pageup": 1, "pagedown": -1}.get(key, 0)))
        if key in DIRS:
            self.slip = max(0.9, min(1.1, self.rng.gauss(1, 0.03)))
        if key == "1":
            self.presses += 1
            if self.presses <= self.missed:
                return
            self.refused = "field" if self.beyond() > 0 else "close" if self.older or self.sprinkler else False
            self.sprinkler = self.sprinkler or (None if self.beyond() > 0 else self.older or (self.x, self.y))

    def average(self):
        """How far from the sprinkler it was on average, all directions together."""
        time = sum(t for t, _x, _y in self.spent)
        return math.hypot(sum(t * x for t, x, _y in self.spent), sum(t * y for t, _x, y in self.spent)) / time

    def within(self, share=0.95):
        """Tiles from the sprinkler it stayed within for that share of the time."""
        far, left = sorted((math.hypot(x, y), t) for t, x, y in self.spent), share * sum(t for t, _x, _y in self.spent)
        for tiles, t in far:
            left -= t
            if left <= 0:
                return tiles

    def key_up(self, key):
        self.advance()
        self.held.discard(key)

    def once(self, expected, drift=8):
        self.advance()
        false = self.false(self, self.clock.now())
        if self.sprinkler is None or self.tilt or not false and self.rng.random() > self.seen:
            return None
        dx, dy, a = self.x - self.sprinkler[0], self.y - self.sprinkler[1], math.radians(45 * self.turn)
        dx, dy = dx - (false or (0, 0))[0], dy - (false or (0, 0))[1]
        place = (dx * math.cos(a) - dy * math.sin(a) + self.rng.gauss(0, 0.2),
                 dx * math.sin(a) + dy * math.cos(a) + self.rng.gauss(0, 0.2))
        return place if math.dist(place, expected) <= drift else None

    def look(self, expected, max_drift=8):
        for _ in range(6):
            place = self.once(expected, max_drift)
            if place:
                return place
            self.clock.sleep(0.2)
        return None


def gather(settings, field, minutes, seed=0, start=(0.0, 0.0), signs=lambda t: True, half=None, home=False, prepare=None,
           **kw):
    """A whole gather in a pretend field as big as the macro thinks. start: how far from where the macro expects it
    the path ends. Returns the World with events, failed and task."""
    rng, clock = random.Random(f"{field}{seed}"), FakeClock()
    view = st.natro_field(field)[0] if st.setup_for(settings, field) else 0
    half = half or st.field_half(field)
    if not st.setup_for(settings, field) and st.natro_field(field)[0] % 4 == 2:
        half = half[::-1]  # built-in patterns run in our own way of facing
    middle = st.field_middle(field) if view or st.setup_for(settings, field) else \
        spin(st.field_middle(field), st.natro_field(field)[0])
    world = World(clock, half, (start[0] - middle[0], start[1] - middle[1]), -view, rng,
                  **{"seen": rng.uniform(0.1, 0.6), **kw})
    world.events, world.failed = [], None
    c = Controller(world, clock, threading.Event())
    c.STEP = 0.05

    def run(route):
        if not route.startswith("gtf"):
            raise StopRequested  # on the way home: that's another test

    def refused():
        was, world.refused = world.refused, False  # its message goes away again
        return was or None
    detect = types.SimpleNamespace(value=lambda n: 5 + int(clock.now()) % 7 / 10 * signs(clock.now()))
    ctx = types.SimpleNamespace(
        state={}, deadline=None if home else minutes * 60, log=lambda e, **i: world.events.append((e, i)), controller=c,
        walker=Walker(c, lambda: 27.0), sprinkler=types.SimpleNamespace(look=world.look, once=world.once),
        sprinkler_refused=refused, runner=types.SimpleNamespace(run=run),
        fields_here=lambda: [field] if signs(clock.now()) else [], field_here=lambda: field if signs(clock.now()) else None)
    ctx.detect = type("Detect", (), {"value": staticmethod(detect.value), "__call__": lambda self, n: False})()
    world.task = gather_task(settings, field, route_names(), load_fields(), minutes=minutes, stay=not home)
    if prepare:
        prepare(world, ctx)
    try:
        world.task.run(ctx)
    except StopRequested:
        pass
    except TaskFailed as e:
        world.failed = str(e)
    world.advance()
    return world


class Rig(unittest.TestCase):
    def leash(self, half=(10.0, 20.0), at=(0.0, 0.0), turns=0, start=(0.0, 0.0), once=lambda expected, drift: None):
        self.clock, self.said = FakeClock(), []
        self.track = Track(types.SimpleNamespace(once=once, look=once), start)
        self.track.last_seen = 0.0
        self.l = Leash(half, self.track, self.clock.now, at, turns, say=lambda e, **i: self.said.append((e, i)))
        return self.l

    def walk(self, keys, tiles):
        """One stretch as LeashedHands walks it; returns the tiles left out."""
        walks, short = self.l.plan(keys, tiles)
        for held, n in walks:
            self.track.moved(held, n)
        self.l.watch("count")
        return short

    def at(self, x, y):
        self.assertAlmostEqual(self.l.field(self.track.place)[0], x, places=5)
        self.assertAlmostEqual(self.l.field(self.track.place)[1], y, places=5)


class Steps(Rig):
    EDGE = 10 - MARGIN

    def test_nothing_is_changed_inside(self):
        self.leash()
        self.assertEqual(self.l.plan(["w", "d"], 5)[0][0][0], ("w", "d"))
        self.assertEqual(self.l.cuts, 0)

    def test_a_step_out_stops_and_the_step_back_makes_it_up_first(self):
        self.leash()
        self.assertGreater(self.walk(["d"], 12), 3)
        self.at(self.EDGE, 0)
        self.walk(["w"], 4)
        self.walk(["a"], 12)  # as wide as the way out: back where it began, not 3.5 further left
        self.at(0, 4)
        self.assertEqual(self.l.cuts, 2)

    def test_a_diagonal_slides_along_the_edge(self):
        self.leash(start=(6.0, 0.0))
        walks, _short = self.l.plan(["w", "d"], 10)
        self.assertEqual([k for k, _n in walks], [("w", "d"), ("w",)])
        self.assertAlmostEqual(sum(n for k, n in walks if k == ("w",)) + walks[0][1] / 2 ** 0.5, 10 / 2 ** 0.5)

    def test_with_the_camera_turned(self):
        for turns, turned in ((0, 1), (2, 0), (4, 1), (2, -2), (1, 0)):
            self.leash(turns=turns, at=(2.0, -3.0))
            self.track.turned(turned)
            for key in "wasd":  # wherever the keys lead, it stays in and comes back
                self.walk([key], 40)
                x, y = self.l.field(self.track.place)
                self.assertLessEqual(abs(x), self.EDGE + 1e-6)
                self.assertLessEqual(abs(y), 20 - MARGIN + 1e-6)

    def test_a_pattern_bigger_than_the_field_goes_on_from_the_edge(self):
        self.leash()
        self.walk(["d"], 60)
        self.walk(["a"], LAG + 3)
        self.at(self.EDGE - 3, 0)

    def test_found_outside_it_first_walks_back_in(self):
        self.leash(start=(8.0, 0.0))
        before = self.track.place
        self.track.x = 13.0
        self.l.seen(before)
        self.assertEqual(self.said, [("off_field", {"by": 3.0, "how": "seen"})])
        walks, _short = self.l.plan(["w"], 2)
        self.assertEqual(walks[0][0], ("a",))
        self.assertAlmostEqual(walks[0][1], 13 - self.EDGE)
        for held, n in walks:
            self.track.moved(held, n)
        self.l.watch("count")
        self.assertEqual(self.said[-1], ("back_on_field", {}))
        self.walk(["a"], 2)  # it was a wrong count, not a cut step: nothing to make up
        self.at(self.EDGE - 2, 2)

    def test_shorter_the_longer_the_sprinkler_is_unseen(self):
        self.leash()
        self.walk(["d"], 20)
        near = [self.l.box()[0][1]]
        for s in (10, 50, 5000):
            self.clock.sleep(s)
            near.append(self.l.box()[0][1])
        self.assertEqual(near, sorted(near, reverse=True))
        self.assertGreaterEqual(near[-1], 3)  # but there is always room to move

    def test_a_pattern_that_needs_its_wall_gets_there(self):
        self.leash()
        self.l.lean((0, 0, 30, 5), (0, 0))
        self.assertEqual(self.l.walls, {2})
        self.walk(["d"], 30)
        self.at(10 + SEARCH, 0)
        self.walk(["a"], 4)  # the wall stopped the character, so the count goes on from there
        self.at(10 + SEARCH - 4, 0)
        self.walk(["w"], 60)
        self.assertLess(self.l.field(self.track.place)[1], 20)

    def test_no_wall_where_it_is_seen_past_the_edge(self):
        self.leash(start=(11.0, 0.0))
        self.l.lean((0, 0, 30, 5), (0, 0))
        self.glimpse(12.8)  # the field may be this much bigger than thought
        self.assertEqual(self.l.walls, {2})
        self.glimpse(13.4)
        self.assertEqual(self.l.walls, set())

    def glimpse(self, x):
        before = self.track.place
        self.track.x = x
        self.l.seen(before)

    def test_a_wall_shows_itself_by_steps_that_are_not_walked(self):
        self.leash()
        self.l.lean((0, 0, 30, 5), (0, 0))
        self.walk(["d"], 30)
        self.glimpse(11.7)
        self.assertEqual((self.l.walls, self.l.edges[2]), ({2}, 11.7))
        self.walk(["d"], 30)
        self.at(11.7 + SLACK, 0)
        self.glimpse(11.6)  # against it again: it is where it was
        self.assertEqual(self.l.edges[2], 11.7)
        self.glimpse(13.0)  # past it: that was a wrong count, not a wall
        self.assertEqual((self.l.walls, self.l.found, self.l.edges[2]), ({2}, {}, 10))

    def test_both_places_stay_in_the_field_while_it_is_not_clear_which(self):
        self.leash(start=(0.0, 0.0))
        free = self.l.box()
        self.track.set_other((5.0, 0.0), self.clock.now(), 10)  # it may stand 5 further right
        self.assertEqual(self.l.box(), [(free[0][0], free[0][1] - 5), free[1]])
        self.clock.sleep(11)
        self.assertGreater(self.l.box()[0][1], free[0][1] - 5)


class Edges(Rig):
    """The game took the sprinkler in one place and not in another: an edge lies between."""

    def edges(self, refused, stands):
        self.leash(half=(10.0, 20.0), at=stands)
        self.l.edge_between(refused, stands)
        return self.l.edges

    def test_between_the_paths_end_and_the_sprinkler(self):
        # refused at the path's end, taken 6 nearer: the field begins in between and goes on that way
        self.assertEqual(self.edges([(0.0, 0.0)], (0.0, -6.0)), [-10.0, -40.0, 10.0, -6.0 + MARGIN])

    def test_only_one_side_is_blamed(self):
        left, near, right, far = self.edges([(0.0, 0.0), (0.0, -6.0), (0.0, 6.0)], (-6.0, 0.0))
        self.assertEqual((near, far), (-20.0, 20.0))
        self.assertEqual((left, right), (-20.0, -6.0 + MARGIN))

    def test_a_corner(self):
        self.assertEqual(self.edges([(0.0, 0.0), (6.0, 0.0), (0.0, 6.0)], (7.8, 7.8)),
                         [7.8 - MARGIN, 7.8 - MARGIN, 20.0, 40.0])

    def test_nothing_learnt_without_a_refusal(self):
        self.assertEqual(self.edges([], (3.0, 3.0)), [-10.0, -20.0, 10.0, 20.0])


class RoundAbout(unittest.TestCase):
    """Where a round has to begin, and how far it may go, to be at the sprinkler on average."""

    def plan(self, text, low=(-7.0, -17.0), high=(7.0, 17.0)):
        r = Paced()
        AhkPattern(text).run(r)
        self.low, self.high, self.steps, self.tiles = low, high, r.steps, r.tiles
        return round_about(r.steps, low, high)

    def test_a_small_round_just_begins_beside_it(self):
        start, limits, lag, average, out = self.plan("nm_Walk(8, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\n"
                                                     "nm_Walk(6, BackKey)")
        self.assertLess(math.dist(start, (-4, -3)), 0.3)
        self.assertEqual((limits, lag), (None, LAG))
        self.assertAlmostEqual(out, 0)

    def test_a_pattern_for_a_wall_gets_one_beside_the_sprinkler(self):
        start, limits, lag, average, out = self.plan(CORNER)
        self.assertLess(math.hypot(*average), 0.5)
        self.assertEqual(lag, 0)  # against it the count stops with the character
        self.assertLess(limits[1][0], 7)  # it lines up on the right and the near side
        self.assertGreater(limits[0][1], -17)
        self.assertLess(one_round(self.steps, start, *limits, lag)[1], 0.5 * self.tiles)

    def test_a_round_is_walked_as_the_leash_walks_it(self):
        for lag in (0.0, LAG):
            leash = Leash((8.5, 11.5), Track(None), lambda: 0.0)
            leash.track.last_seen, leash.lag = 0.0, lag
            r = Paced()
            AhkPattern(CORNER).run(r)
            for *step, _takes in r.steps:
                leash.sure = leash.field(leash.track.place)  # as with the sprinkler in sight all the time
                for keys, tiles in (("d", step[0]), ("w", step[1])):
                    if abs(tiles) > 1e-6:
                        for held, n in leash.plan(keys if tiles > 0 else {"d": "a", "w": "s"}[keys], abs(tiles))[0]:
                            leash.track.moved(held, n)
            r.steps.append((0.0, 0.0, 1e9))  # stay there for good: then the average is where the round ended
            end, _out = one_round(r.steps, (0.0, 0.0), (-7.0, -10.0), (7.0, 10.0), lag)
            self.assertLess(math.dist(end, leash.track.place), 0.05)

    def test_time_standing_still_counts(self):
        r = Paced()
        AhkPattern("nm_Walk(4, RightKey)\nSleep(2000)\nnm_Walk(4, LeftKey)").run(r)
        self.assertEqual([round(t, 1) for _x, _y, t in r.steps], [4, 13.5, 4])
        self.assertGreater(one_round(r.steps, (0.0, 0.0), (-9, -9), (9, 9), LAG)[0][0], 3)


class Keys(Rig):
    def hands(self, **kw):
        self.leash(**kw)
        self.keys = RecordingBackend(self.clock)
        self.c = Controller(self.keys, self.clock, threading.Event())
        return LeashedHands(Walker(self.c, lambda: 27.0), self.track, self.l)

    def test_no_key_stays_down_at_the_edge(self):
        h = self.hands()
        h.down("d")
        h.cover(30)
        self.assertEqual((self.c.held, h.held), (set(), ["d"]))
        self.assertLess(self.clock.now(), 2.5)  # and it doesn't stand there for the rest: 30 tiles take 4.4 s
        h.up("d")
        AhkPattern('nm_CameraRotation("Left", 2)\nsend "{" FwdKey " down}{" LeftKey " down}"\nWalk(9)').run(h)
        self.assertEqual((self.c.held, h.held, self.track.turn), (set(), [], 0))

    def test_a_long_stretch_is_looked_at_on_the_way(self):
        glances = []
        h = self.hands(half=(100.0, 100.0), once=lambda expected, drift: glances.append(self.c.held.copy()))
        h.walk(40, "w")
        self.assertGreaterEqual(len(glances), 4)
        self.assertEqual(set(map(frozenset, glances)), {frozenset()})  # standing still
        self.assertAlmostEqual(self.track.y, 40)

    def test_walking_by_holding_a_key_through_a_sleep(self):
        h = self.hands()
        h.down("a")
        h.wait(10)
        self.assertAlmostEqual(self.track.x, -10 + MARGIN, delta=1.5)
        self.assertEqual(self.c.held, set())


# For a corner: into it first, then a few sweeps beside it
CORNER = "nm_Walk(30, RightKey)\nnm_Walk(40, BackKey)\nloop 4 {\nnm_Walk(9, LeftKey)\nnm_Walk(2, FwdKey)\n" \
         "nm_Walk(9, RightKey)\nnm_Walk(2, FwdKey)\n}"


class Gathering(unittest.TestCase):
    WIDE = "nm_Walk(9, RightKey)\nnm_Walk(9, FwdKey)\nloop 3 {\nnm_Walk(18, LeftKey)\nnm_Walk(6, BackKey)\n" \
           "nm_Walk(18, RightKey)\n}\nnm_Walk(9, LeftKey)\nnm_Walk(9, FwdKey)"

    def settings(self, field, text=None, **setup):
        s = st.json.loads(st.json.dumps(st.DEFAULTS))
        s["move"] = "walk"
        s["overhead"] = False  # these are about the level camera; test_course.py is about the other
        if text:
            s["fields"][field] = {"pattern": "x", **setup}
            old = st.load_pattern
            st.load_pattern = lambda name, folder=None: AhkPattern(text) if name == "x" else old(name, folder)
            self.addCleanup(setattr, st, "load_pattern", old)
        return s

    def test_a_pattern_as_wide_as_the_field(self):
        for turns in (0, 1, 2):
            w = gather(self.settings("Mushroom", self.WIDE, turns=turns), "Mushroom", 8, seed=turns)
            self.assertIsNone(w.failed)
            self.assertLess(w.out, 1.5)  # over 432 such stays it was past the edge twice, by 0.6 and 1.1 tiles
            self.assertLess(w.average(), 1)
            self.assertGreater(w.tiles, 2000)  # and it kept moving

    def test_a_pattern_far_bigger_than_the_field(self):
        w = gather(self.settings("Stump", "nm_Walk(40, RightKey)\nnm_Walk(40, FwdKey)\nnm_Walk(40, LeftKey)\n"
                                          "nm_Walk(40, BackKey)"), "Stump", 8, walls=True)
        self.assertGreater(w.tiles, 1000)
        self.assertGreater(w.reached[2] - w.reached[0], 10)

    def test_a_path_that_ends_off_the_field(self):
        lap = "nm_Walk(8, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nnm_Walk(6, BackKey)"
        for start in ((0.0, 14.0), (18.5, 0.0)):
            w = gather(self.settings("Mushroom", lap), "Mushroom", 4, start=start)
            self.assertIsNone(w.failed, start)
            self.assertLess(w.out, 0.5, start)
        # Past its corner no step close by leads into it, and the picture doesn't show the field: a reset (test_off_course)
        w = gather(self.settings("Mushroom", lap), "Mushroom", 4, start=(-18.0, -13.0))
        self.assertIn("not in Mushroom", w.failed)

    def test_a_built_in_pattern_goes_round_the_middle(self):
        w = gather(self.settings("Blue Flower"), "Blue Flower", 5)  # its size is only estimated
        self.assertIsNone(w.failed)
        self.assertEqual(w.out, 0)
        self.assertLess(math.hypot(*w.sprinkler), 1)  # the way in ends 3 tiles beside the middle
        self.assertLess(w.average(), 1)
        self.assertLess(w.within(), 7)

    def test_a_pattern_for_a_corner_goes_round_the_middle(self):
        for field, turns in (("Blue Flower", 4), ("Strawberry", 2), ("Pumpkin", 1), ("Mushroom", 0)):
            s = self.settings(field, CORNER, turns=turns, sprinkler="Upper Right", distance=6)
            for seed in range(2):
                w = gather(s, field, 8, seed=seed)
                self.assertIsNone(w.failed)
                self.assertEqual(w.presses, 1)
                self.assertLess(math.hypot(*w.sprinkler), 1.5, field)
                self.assertLess(w.average(), 2, field)
                self.assertLess(w.within(), 14, field)
                self.assertLess(w.out, 0.5, field)
                self.assertGreater(w.tiles, 2000)
            s["sprinkler_middle"] = False  # and then it goes into its corner, as the pattern says
            self.assertGreater(gather(s, field, 8).average(), 4, field)

    def test_a_way_in_that_ends_beside_where_it_should(self):
        w = gather(self.settings("Strawberry", CORNER, turns=2), "Strawberry", 8, start=(-2.5, 2.5))
        self.assertLess(w.average(), 2)  # it goes round the sprinkler, wherever that stands
        self.assertLess(w.out, 1)

    def test_an_older_sprinkler_near_the_edge(self):
        # The game takes no second one beside it. Half of each round would lie past the edge, so it stays further in
        runs = [gather(self.settings("Mushroom", self.WIDE), "Mushroom", 8, seed=seed, seen=0.6, older=(12.0, 0.0))
                for seed in range(3)]
        self.assertLess(sorted(w.out for w in runs)[1], 1)  # one of ten goes 1.7 tiles past it once
        w = runs[0]
        x = sum(t * x for t, x, _y in w.spent) / sum(t for t, _x, _y in w.spent)
        self.assertLess(x, -3)
        self.assertGreater(x, -8)

    def test_a_pattern_that_would_only_stand_in_a_corner(self):
        s = self.settings("Mushroom", "nm_Walk(60, RightKey)\nSleep(60000)\nnm_Walk(60, LeftKey)")
        w = gather(s, "Mushroom", 6)
        self.assertIn("plain sweeps instead", str([i for e, i in w.events if e == "warn"]))
        self.assertIn("sweeps", [i["pattern"] for e, i in w.events if e == "centred"])
        self.assertLess(w.average(), 1)
        self.assertGreater(w.tiles, 1500)
        self.assertGreater(w.within(), 4)

    def test_a_first_press_that_does_not_count(self):
        for missed, seen in ((1, 0.5), (0, 0.0)):
            w = gather(self.settings("Mushroom", self.WIDE), "Mushroom", 4, seed=1, seen=seen,
                       prepare=lambda world, ctx: setattr(world, "missed", missed))
            self.assertEqual(w.presses, 2)
            self.assertLess(math.hypot(*w.sprinkler), 1.5)

    def test_the_way_home_starts_from_the_setups_own_spot(self):
        for field, turns in (("Strawberry", 2), ("Rose", 1), ("Pumpkin", 4)):
            s = self.settings(field, CORNER, turns=turns, sprinkler="Lower Left", distance=7, minutes=4)
            w = gather(s, field, 4, seen=0.6, home=True)
            own = [a - b for a, b in zip(st.sprinkler_walk(field, st.setup_for(s, field)), st.field_middle(field))]
            own = [max(-h, min(h, v)) for v, h in zip(own, w.half)]  # Pumpkin's lies past its near edge
            self.assertLess(math.dist((w.x, w.y), own), 2.5, field)
            self.assertLess(w.out, 0.5, field)

    def test_a_sprinkler_that_is_never_seen(self):
        hidden = dict(seen=0.0)
        w = gather(self.settings("Mushroom", self.WIDE), "Mushroom", 6, **hidden)
        self.assertIsNone(w.failed)  # the feed and the bag still say so
        self.assertIn(("sprinkler", {"looked_for": True, "found": False}), w.events)
        w = gather(self.settings("Mushroom", self.WIDE), "Mushroom", 6, signs=lambda t: t < 60, **hidden)
        self.assertIn("nothing says this is Mushroom", w.failed)

    def test_no_sign_of_the_field_while_the_sprinkler_is_lost(self):
        # Between two searches (up to 5 minutes apart) a few rounds without a sign are enough
        w = gather(self.settings("Mushroom", self.WIDE), "Mushroom", 20, signs=lambda t: t < 700, seen=0.0)
        self.assertIn("nothing says this is Mushroom", w.failed)
        self.assertLess(w.clock.now(), 800)

    def test_a_wall_two_tiles_further_than_thought(self):
        lean = "nm_Walk(20, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(20, LeftKey)\nnm_Walk(6, BackKey)"
        with mock.patch.object(st, "field_half", lambda f, real=st.field_half: tuple(v - 2 for v in real(f))):
            half = tuple(v + 2 for v in st.field_half("Mushroom"))
            s = {**self.settings("Mushroom", lean), "sprinkler_middle": False}
            w = gather(s, "Mushroom", 10, half=half, walls=True, seen=0.4)
        self.assertEqual((w.failed, w.task.leash.lag), (None, 0))
        self.assertIn(2, w.task.leash.walls)
        self.assertAlmostEqual(w.reached[2], half[0])
        self.assertAlmostEqual(w.task.leash.edges[2] + w.start[0], half[0], delta=1.5)

    def test_a_false_glimpse_does_not_pull_it_out(self):
        # Something in the sprinkler's colours beside it for half a second, again and again
        def false(world, t):
            return (6.0, 0.0) if t % 7 < 0.5 else None
        w = gather(self.settings("Mushroom", self.WIDE), "Mushroom", 10, seen=0.3, false=false)
        self.assertIsNone(w.failed)
        self.assertLess(w.out, 1.0)

    def test_the_way_home_starts_from_the_same_spot_with_an_older_sprinkler(self):
        text = "nm_Walk(8, RightKey)\nnm_Walk(6, FwdKey)\nnm_Walk(8, LeftKey)\nnm_Walk(6, BackKey)"
        left = []
        for older in (None, (-5.0, 2.0)):
            w = gather(self.settings("Mushroom", text, minutes=3), "Mushroom", 3, seen=0.6, older=older, home=True)
            left.append((w.x, w.y))
        self.assertLess(math.dist(*left), 2.5)

    def test_the_log_says_how_far_a_round_got(self):
        w = gather(self.settings("Mushroom", self.WIDE), "Mushroom", 2)
        notes = [i for e, i in w.events if e == "round"]
        self.assertTrue(all(0 < n["furthest"][0] < n["edge"][0] for n in notes))
        self.assertTrue(all(n["cut"] >= 0 for n in notes))

    def test_the_players_own_fields(self):
        """Every field set up here, with its real pattern: 6 minutes without any walls."""
        s = st.load()
        if not s["fields"] or not st.PATTERN_DIR.is_dir():
            self.skipTest("no fields set up on this PC")
        for field in s["fields"]:
            with self.subTest(field=field):
                w = gather({**s, "sprinkler_middle": True}, field, 6, seed=1)
                self.assertIsNone(w.failed)
                self.assertLess(w.average(), 2)
                self.assertLess(w.out, 1.0)
                self.assertGreater(w.tiles, 1500)
                w = gather({**s, "sprinkler_middle": False}, field, 6, seed=1)
                self.assertIsNone(w.failed)
                # Without the wall a pattern leans on, it goes as far past the edge as it is let, plus the count's error
                self.assertLess(w.out, SEARCH + 3 if w.task.leash.lag == 0 else 1.0)


class Kept(unittest.TestCase):
    def test_no_leash_without_a_size(self):
        self.assertIsNone(GatherTask("Rose", "gtf_rose", field_info={"length": None}).half)
        self.assertEqual(GatherTask("Rose", "gtf_rose", field_info={"length": 30, "width": 20}).half, (10, 15))

    def test_measured_fields_are_turned_to_natros_view(self):
        self.assertEqual(st.field_half("Sunflower"), (16.5, 10))  # 33 long and 20 wide, seen a quarter round
        self.assertEqual(FieldSetup().turns, 0)


if __name__ == "__main__":
    unittest.main()
