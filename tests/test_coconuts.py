"""Falling coconuts: their discs in parts of real pictures, what isn't one, which can be caught, and the hands."""

import math
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Frame
from bss.core.png import load_png
from bss.macro import coconuts, live
from bss.macro.buffs import LiveSpeed
from bss.macro.coconuts import (ACROSS, FAR, LAST, LEFT, LONGEST, REACH, VIEW, WAIT, Coconut, Coconuts, find, place,
                                time_left)
from bss.macro.course import Course
from bss.macro.leash import MARGIN
from bss.macro.movement import SpeedModel
from bss.macro.sprinkler import spin
from bss.macro.tokens import Token
from tests import test_course, test_leash
from tests import test_walking_looks as looks

W, H = 1920, 1009
GRASS = b"\x20\x60\x30\xff"
# Every eighth pixel both ways, 44 x 44 of them a part, of pictures of 2026-12-26 and 27; where they were
PARTS = [(864, 400), (1024, 504), (712, 72), (544, 424),  # a disc each: two bright, one with bees on it, one thin
         (1240, 648), (1240, 72), (928, 72), (328, 360)]  # goo, a bloom beside the messages, thin goo, sunlit grass
DISCS = [(1.8, -2.9), (4.9, -5.8), (-1.4, 5.7), (-5.1, -1.8)]


def part(i, name="coconut_discs.png", at=None):
    """Grass with that part of a picture on it, where it was."""
    strip, buf, (left, top) = load_png(Path(__file__).parent / "pictures" / name), bytearray(GRASS * (W * H)), \
        at or PARTS[i]
    n = strip.height
    for row in range(n):
        at = (row * strip.width + i * n) * 4
        line = b"".join(strip.bgra[p:p + 4] * 8 for p in range(at, at + n * 4, 4))
        for y in range(top + row * 8, top + row * 8 + 8):
            buf[(y * W + left) * 4:(y * W + left) * 4 + len(line)] = line
    return Frame(W, H, bytes(buf))


def drawn(*discs, size=ACROSS):
    """Grass with discs: (x, y, colour as r, g, b)."""
    buf = bytearray(GRASS * (W * H))
    for x, y, (r, g, b) in discs:
        far = VIEW.here + y
        px, py = W / 2 + x * VIEW.scale * H / far, (VIEW.horizon + VIEW.drop / far) * H
        radius = size / 2 * VIEW.scale * H / far
        for row in range(max(0, math.ceil(py - radius)), min(H, int(py + radius) + 1)):
            half = math.sqrt(max(0, radius ** 2 - (row - py) ** 2))
            a, z = max(0, round(px - half)), min(W, round(px + half))
            buf[(row * W + a) * 4:(row * W + z) * 4] = bytes((b, g, r, 255)) * (z - a)
    return Frame(W, H, bytes(buf))


FULL, HALF = (41, 255, 44), (43, 190, 40)


def fallen(frame):
    """What find() has of it but for the one word that the character stands on something."""
    return [c for c in find(frame) if c.left is not None]


class Pictures(unittest.TestCase):
    def test_real_discs(self):
        for i, want in enumerate(DISCS):
            with self.subTest(i):
                got = fallen(part(i))
                self.assertEqual(len(got), 1)
                self.assertLess(math.dist((got[0].x, got[0].y), want), 0.3)
                self.assertEqual(got[0].kind, "coconut")
        self.assertEqual(find(part(1))[0].left, LEFT[-1][1])  # the brightest: full, and nobody knows for how long
        self.assertGreater(find(part(3))[0].left, 2.8)        # the thin one

    def test_the_one_it_stands_on(self):
        """Of 2026-12-27, a second before it landed: a balloon, bees, numbers and the character are on it."""
        got = find(part(0, "coconut_under.png", (664, 208)))
        self.assertEqual([c.left for c in got], [None])
        self.assertLess(math.hypot(got[0].x, got[0].y), 1)

    def test_what_is_none(self):
        for i in range(len(DISCS), len(PARTS)):
            with self.subTest(i):
                self.assertEqual(find(part(i)), [])

    def test_the_place_and_the_order(self):
        got = find(drawn((-6, 3, HALF), (5, -4, FULL)))
        self.assertEqual(len(got), 2)
        for one, want in zip(got, [(5, -4), (-6, 3)]):
            self.assertLess(math.dist((one.x, one.y), want), 0.2)
        self.assertLess(got[0].left, got[1].left)

    def test_two_that_touch(self):
        got = fallen(drawn((-2.4, 2, FULL), (2.4, 3, FULL)))
        self.assertEqual(sorted(round(c.x / 2.4) for c in got), [-1, 1])

    def test_the_wrong_size_is_none(self):
        self.assertEqual(fallen(drawn((0, 2, FULL), size=9)), [])
        self.assertEqual(fallen(drawn((0, 2, FULL), size=2.4)), [])

    def test_place(self):
        x, y = place(W / 2, (VIEW.horizon + VIEW.drop / VIEW.here) * H, W, H)
        self.assertAlmostEqual(x, 0)
        self.assertAlmostEqual(y, 0)

    def test_the_greener_the_sooner(self):
        times = [time_left(g) for g in range(90, 230)]
        self.assertEqual(times, sorted(times, reverse=True))
        self.assertEqual((times[0], times[-1]), (LEFT[0][1], LEFT[-1][1]))


class Choice(unittest.TestCase):
    """Which one, at 6.75 tiles a second."""

    def setUp(self):
        self.c = Coconuts()

    def next(self, here=(0, 0), now=0.0, stand=lambda p: p):
        one = self.c.next(here, now, 6.75, stand)
        return one and one.place

    def test_only_in_time(self):
        self.c.saw([((9, 0), 0.5)], (0, 0), 0)
        self.assertIsNone(self.next())
        self.assertEqual(self.next(here=(6, 0)), (9, 0))
        self.c.saw([((0, 9), 1.8)], (0, 0), 0)
        self.assertEqual(self.next(), (0, 9))
        self.assertIsNone(self.next(now=1.0))

    def test_not_too_far(self):
        self.c.saw([((FAR + 1, 0), 2.4)], (0, 0), 0)
        self.assertIsNone(self.c.next((0, 0), 0, 50, lambda p: p))

    def test_not_where_it_may_not_stand(self):
        self.c.saw([((3, 0), 2.0)], (0, 0), 0)
        self.assertIsNone(self.next(stand=lambda p: None))

    def test_as_many_as_can_be_had(self):
        # the first to land is on the other side, and the two after it are lost with it
        self.c.saw([((-5, 0), 0.8), ((5, 0), 1.0), ((7, 0), 1.5)], (0, 0), 0)
        self.assertEqual(self.next(), (5, 0))

    def test_one_that_lands_first_and_then_the_other(self):
        self.c.saw([((3, 0), 0.6), ((-3, 0), 1.8)], (0, 0), 0)
        self.assertEqual(self.next(), (3, 0))

    def test_the_least_time_counts(self):
        self.c.saw([((3, 0), 1.0)], (0, 0), 0)
        self.c.saw([((3.4, 0), 1.6)], (0, 0), 0.3)  # a bee over it makes it look thinner
        self.assertEqual((self.c.seen, self.c.falling[0].lands, self.c.falling[0].place), (1, 1.0, (3.4, 0)))
        self.c.saw([((3.4, 0), 0.25)], (0, 0), 1.2)  # still there: it hasn't landed
        self.assertAlmostEqual(self.c.falling[0].lands, 1.2 + LAST)

    def test_as_long_as_it_shows_it_has_not_landed(self):
        """2026-12-27: it went by the time alone and left 0.8 s before the coconut was there."""
        self.c.saw([((3, 0), 0.5)], (3, 0), 0)
        one = self.c.falling[0]
        for t in (0.3, 0.6, 0.9, 1.2, 1.5):
            self.c.saw([((2.2, 0.7), None)], (3, 0), t)
            self.assertFalse(self.c.over(one, t + 0.29))
            self.assertTrue(self.c.in_time(one, (3, 0), t + 0.29, 6.75))
        self.c.saw([], (3, 0), 1.75)
        self.assertTrue(self.c.over(one, 1.5 + WAIT + 0.01))
        self.assertEqual((one.place, one.lands, self.c.seen), ((3, 0), 0.5, 1))

    def test_the_word_that_it_stands_on_one_begins_none(self):
        self.c.saw([((0, 0), None)], (0, 0), 0)
        self.assertEqual((self.c.falling, self.c.seen), ([], 0))
        self.c.saw([((9, 0), 2)], (0, 0), 0.3)
        self.c.saw([((0, 0), None)], (0, 0), 0.6)  # nor is it the one over there
        self.assertEqual(self.c.falling[0].last, 0.3)

    def test_gone_too_soon_was_none(self):
        self.c.saw([((3, 0), 2.4)], (0, 0), 0)
        self.c.saw([], (0, 0), 0.3)
        self.assertEqual(len(self.c.falling), 1)
        self.c.saw([], (0, 0), 0.6)
        self.assertEqual(self.c.falling, [])

    def test_something_green_that_stays_is_none(self):
        """It holds the character up once, not for good."""
        t, busy = 0.0, 0
        while t < 60:
            self.c.saw([((3, 0), 1.0)], (0, 0), t)
            busy += bool(self.c.falling)
            t += 0.3
        self.assertEqual(self.c.seen, 1)
        self.assertLessEqual(busy * 0.3, LONGEST + 0.3)
        for t in (62.0, 62.3):  # another one, after it was gone
            self.c.saw([((3, 0), 1.0)], (0, 0), t)
        self.assertEqual(self.c.seen, 2)

    def test_done_is_done(self):
        self.c.saw([((3, 0), 0.5)], (0, 0), 0)
        self.c.landed(self.c.falling[0], (3, 0), 0.6)
        self.c.saw([((3, 0), 0.25)], (0, 0), 0.5)  # a picture from before
        self.assertEqual((self.c.falling, self.c.seen, self.c.under), ([], 1, 1))

    def test_put_right(self):
        self.c.saw([((3, 0), 2)], (0, 0), 0)
        self.c.moved((0.5, -1))
        self.assertEqual(self.c.falling[0].place, (3.5, -1))

    def test_coconut_haste_is_counted_when_it_begins(self):
        for t, on in ((0, False), (1, True), (2, True), (3, False), (9, True), (9.5, True)):
            self.c.haste(on, t)
        self.assertEqual(self.c.hastes, 2)


class Under(looks.Walking):
    """The hands, in pretend time, with pictures as told."""

    def hands(self, half=(30.0, 30.0), leave=None, wish=None):
        h = super().hands(half, leave)
        h.course = self.course = Course("blue", wish, coconuts=True)
        return h

    def shown(self, spots, until, lands=None, tokens=(), step=0.3, haste=lambda t: False, told=lambda left: left):
        """Pictures every so often of what lies at places in the field. spots: [(x, y, when it lands)]. They come 0.1 s
        late, taken where the character then is."""
        film = self.film

        def taken():
            t = getattr(film, "at", 0.0)
            now = self.clock.now()
            while t + 0.1 <= now and t < until:
                walked = self.track.then(t)
                here = [at + then - now for at, then, now in zip(self.track.place, walked[1], self.track.walked)]
                seen = [Coconut("coconut", *spin((x - here[0], y - here[1]), -walked[2]), 0.8, told(at - t))
                        for x, y, at in spots if at - 2.4 < t < at]
                seen += [Token(kind, *spin((x - here[0], y - here[1]), -walked[2]), 0.7) for kind, x, y in tokens]
                film.queue.append((t + 0.1, (t, [], (0, haste(t)), seen)))
                t += step
                film.at = t
        film.world = types.SimpleNamespace(advance=taken)

    def where(self):
        """(time, place) as the hands go."""
        out, moved = [], self.track.moved
        self.track.moved = lambda *a: (moved(*a), out.append((self.clock.now(), self.track.place)))
        return out

    def at(self, path, t):
        return min(path, key=lambda p: abs(p[0] - t))[1]

    def test_it_is_there_when_it_lands_and_goes_on(self):
        h = self.hands()
        self.shown([(5.0, 5.0, 2.2)], 6)
        path = self.where()
        h.walk(20, "w")
        h.finish()
        last = [p for t, p in path if t <= 2.2][-1]
        self.assertLess(math.dist(last, (5, 5)), REACH)
        self.assertLess(math.dist(self.track.place, (0, 20)), 0.5)
        self.assertEqual((self.course.coconuts.seen, self.course.coconuts.under), (1, 1))
        self.assertIn("1 seen, 1 stood under", self.course.report()["coconuts"])
        self.assertLess(self.clock.now(), 2.2 + WAIT + 0.4 + 17 / looks.SPEED * 1.1)
        self.assertEqual(self.c.held, set())

    def test_a_token_of_a_coconut_is_a_token(self):
        """2026-12-31: taken for a falling one it broke off a dozen stays (AttributeError: left)."""
        h = self.hands()
        self.shown([], 6, tokens=[("coconut", 3.0, 6.0)])
        h.walk(20, "w")
        h.finish()
        self.assertEqual(self.course.coconuts.seen, 0)
        self.assertGreater(self.course.report()["seen"], 0)

    def test_it_stays_until_the_disc_is_gone(self):
        """However wrong the time was that its colour told."""
        h = self.hands()
        self.shown([(5.0, 5.0, 3.0)], 6, told=lambda left: max(left - 0.6, 0.1))
        path = self.where()
        h.walk(20, "w")
        h.finish()
        near = [t for t, p in path if math.dist(p, (5, 5)) < REACH]
        self.assertLess(near[0], 2.5)
        self.assertLess(math.dist([p for t, p in path if t < 3.0][-1], (5, 5)), REACH)  # and no step away before that
        self.assertEqual(self.course.coconuts.under, 1)

    def test_it_waits_with_no_key_down(self):
        h = self.hands()
        self.shown([(2.0, 2.0, 2.3)], 6)
        h.walk(20, "w")
        ups = [t for t, _key, way in self.keys.events if way == "up"]
        downs = [t for t, _key, way in self.keys.events if way == "down"]
        self.assertGreater(max(min((d for d in downs if d > u), default=u) - u for u in ups), 1.0)

    def test_two_after_each_other(self):
        h = self.hands()
        self.shown([(4.0, 4.0, 1.8), (-1.0, 6.0, 3.1)], 6)
        h.walk(20, "w")
        self.assertEqual((self.course.coconuts.seen, self.course.coconuts.under), (2, 2))

    def test_too_late_it_stays_with_the_pattern(self):
        h = self.hands()
        self.shown([(11.0, 0.0, 0.8)], 6)
        h.walk(20, "w")
        self.assertEqual(self.track.x, 0)
        self.assertEqual((self.course.coconuts.seen, self.course.coconuts.under), (1, 0))

    def test_never_outside(self):
        h = self.hands(half=(5.0, 30.0))
        self.shown([(4.2, 5.0, 2.2)], 6)
        path = self.where()
        h.walk(20, "w")
        self.assertEqual(self.course.coconuts.under, 1)  # as near as it may
        self.assertLessEqual(max(p[0] for _t, p in path), 5 - MARGIN + 0.1)
        h = self.hands(half=(5.0, 30.0))
        self.shown([(9.0, 5.0, 2.2)], 6)
        h.walk(20, "w")
        self.assertEqual((self.track.x, self.course.coconuts.under), (0, 0))

    def test_with_the_camera_turned(self):
        for turns in (1, 3, 6):
            h = self.hands()
            self.track.turn = turns
            self.shown([(3.0, 3.0, 2.2)], 6)
            h.walk(12, "w")
            self.assertEqual(self.course.coconuts.under, 1, turns)

    def test_an_ordinary_token_waits(self):
        h = self.hands()
        self.shown([(-5.0, 5.0, 2.3)], 9, tokens=[("blue", 6.0, 6.0)])
        path = self.where()
        h.walk(20, "w")
        self.assertEqual(self.course.coconuts.under, 1)
        self.assertLess(math.dist([p for t, p in path if t <= 2.3][-1], (-5, 5)), REACH)

    def test_a_quests_token_does_not(self):
        h = self.hands(wish={"blueberry"})
        self.shown([(-5.0, 0.0, 2.6)], 9, tokens=[("blueberry", 6.0, 6.0)])
        path = self.where()
        h.walk(20, "w")
        self.assertLess(min(math.dist(p, (6, 6)) for _t, p in path), 0.7)
        self.assertEqual(self.course.coconuts.under, 0)

    def test_a_reason_to_leave_counts_there_too(self):
        from bss.macro.leash import LeaveRound
        h = self.hands(leave=lambda: "bag full" if self.clock.now() > 1.5 else None)
        self.shown([(2.0, 2.0, 2.3)], 6)
        with self.assertRaises(LeaveRound):
            h.walk(20, "w")
        self.assertEqual(self.c.held, set())
        self.assertIsNone(self.course.coconuts.target)

    def test_pictures_come_faster_while_one_falls(self):
        h = self.hands()
        self.shown([(2.0, 2.0, 2.3)], 6)
        hurried = []
        heed = h.heed
        h.heed = lambda *a: (heed(*a), hurried.append((self.clock.now(), self.film.hurry)))[0]
        h.walk(20, "w")
        self.assertTrue(all(on for t, on in hurried if 0.5 < t < 1.9))
        self.assertFalse(hurried[-1][1])

    def test_off_nothing_changes(self):
        def keys(coconuts, spots):
            h = self.hands()
            h.course = self.course = Course("blue", coconuts=coconuts)
            self.shown(spots, 6, tokens=[("blue", 4.0, 6.0)])
            h.walk(20, "w")
            return self.keys.events
        self.assertEqual(keys(True, []), keys(False, []))
        self.assertNotIn("coconuts", self.course.report())

    def test_coconut_haste_from_the_catch_is_counted_once(self):
        """The hands' count against where a character really gets: 1.5 times as fast for 4 s from the landing on."""
        h = self.hands()
        model = SpeedModel(base=27)
        live_speed = LiveSpeed(model, lambda: None, None, now=self.clock.now)
        h.walker.speed_fn = live_speed
        caught = lambda t: 2.2 <= t < 6.2  # noqa: E731
        real, sleep = [0.0, 0.0], self.clock.sleep

        def moving(seconds):
            keys = [test_leash.DIRS[k] for k in self.c.held if k in test_leash.DIRS]
            speed = (37 * 1.1 if caught(self.clock.now()) else 27) / 4
            for axis in (0, 1):
                if keys:
                    real[axis] += seconds * speed * sum(k[axis] for k in keys) / math.hypot(*map(sum, zip(*keys)))
            sleep(seconds)
        self.clock.sleep = moving
        self.shown([(4.0, 4.0, 2.2)], 20, haste=caught)
        for way in "wsws":
            h.walk(20, way)
        h.finish()
        self.assertEqual((self.course.coconuts.under, self.course.coconuts.hastes), (1, 1))
        self.assertGreater(self.clock.now(), 8)
        self.assertLess(math.dist(real, self.track.place), 1.0)

    # those of the base class are about walking without a course
    for _name in [n for n in dir(looks.Walking) if n.startswith("test_")]:
        locals()[_name] = None
    del _name


class Grove(test_course.Meadow):
    """The pretend field with tokens, and every 40 seconds five coconuts, half a second apart, round the character."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.drops, self.caught, self.next_drop = [], 0, 20.0  # drops: [x, y, when it lands]
        self.dropped = 0

    def tokens_seen(self):
        out, now = super().tokens_seen(), self.clock.now()
        for x, y, lands in self.drops if out or self.sight and self.sight.overhead else ():
            dx, dy = spin((x - self.x, y - self.y), -self.turn)
            if 0 < lands - now < 2.4 and abs(dx) < 15 and abs(dy) < 9 and self.luck.random() < 0.85:
                out.append(Coconut("coconut", dx + self.luck.gauss(0, 0.2), dy + self.luck.gauss(0, 0.2), 0.8,
                                   max(0.25, lands - now + self.luck.uniform(-0.2, 0.4))))
        return out

    def advance(self):
        super().advance()
        now = self.clock.now()
        if self.sprinkler and now >= self.next_drop:
            self.next_drop = now + 40
            for i in range(5):
                at = [max(-h, min(h, v + self.luck.uniform(-7, 7))) for v, h in zip((self.x, self.y), self.half)]
                self.drops.append((*at, now + 3 + i / 2))
                self.dropped += 1
        for one in [d for d in self.drops if d[2] <= now]:
            self.drops.remove(one)
            self.caught += math.dist(one[:2], (self.x, self.y)) <= ACROSS / 2


class Stays(test_course.Stay):
    def test_more_are_caught(self):
        """And nothing else gets worse, in this pretend world, which knows no more of the game than its docstring says."""
        with_them, without = ([self.stay(text, seed=seed, seen=0.4, tokens={"coconuts": on}, meadow=Grove, home=True)
                               for text in (self.LAP, self.WIDE) for seed in range(3)] for on in (True, False))
        share = [sum(w.caught for w in ws) / sum(w.dropped for w in ws) for ws in (with_them, without)]
        self.assertGreater(share[0], 1.8 * share[1])
        for w in with_them + without:
            self.assertIsNone(w.failed)
            self.assertLess(w.out, 0.6)
            self.assertEqual(w.presses, 1)  # of the sprinkler's key
        tokens = [sum(len(w.got) for w in ws) / sum(len(w.came) for w in ws) for ws in (with_them, without)]
        self.assertGreater(tokens[0], 0.85 * tokens[1])
        self.assertRegex(self.said(with_them[0], "tokens")[0]["coconuts"], r"^\d+ seen, [1-9]\d* stood under, ")
        self.assertNotIn("coconuts", self.said(without[0], "tokens")[0])

    # those of the base class are about tokens
    for _name in [n for n in dir(test_course.Stay) if n.startswith("test_") and n != "test_more_are_caught"]:
        locals()[_name] = None
    del _name


class Eyes(unittest.TestCase):
    def looked(self, on, overhead=True):
        sight = types.SimpleNamespace(places=lambda frame: [], menu_open=True, overhead=overhead)
        haste = types.SimpleNamespace(read=lambda frame: (0, False))
        with mock.patch.object(live, "ScreenDriver", lambda: types.SimpleNamespace(game_frame=lambda: "frame")), \
                mock.patch("bss.macro.tokens.find", lambda *a: ["token"]), \
                mock.patch.object(coconuts, "find", lambda frame, menu_open: [(frame, menu_open)]):
            return live.field_eyes(sight, haste, None, on)()[2]

    def test_only_when_wanted_and_only_from_above(self):
        self.assertEqual(self.looked(True), ["token", ("frame", True)])
        self.assertEqual(self.looked(False), ["token"])
        self.assertEqual(self.looked(True, overhead=False), [])  # as while the crab is watched for


if __name__ == "__main__":
    unittest.main()
