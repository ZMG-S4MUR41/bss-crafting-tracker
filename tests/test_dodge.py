"""Beside the Coconut Crab (dodge.py, claws.py): whole stays of a pretend character with a crab that attacks the way the
wiki says, and its red discs and claws in pictures."""

import math
import unittest
from unittest import mock

from bss.core.contracts import Frame
from bss.macro import claws, crab, dodge
from bss.macro.dodge import LEFT, LINE, RIGHT, Dangers, steer
from bss.macro.leash import WAYS
from bss.macro.sprinkler import shift, spin
from tests import test_crab
from tests.test_course import Meadow

SPEED = 27 / 4
HEALTH = 230


class Beside(test_crab.Coconut, Meadow):
    """The Coconut field with tokens in it and a crab: three times it lines up with the character for up to 1.8 seconds,
    stands still for 0.4 and jabs for 1.6 to where the character was; then eight jumps, and with each a coconut that lands
    2.5 seconds later, the first on the character. claw: how near to the near edge a jab reaches."""
    KINDS = ("blue", "honey", "white", "link", "rage", "impale")
    comes, goes, claw, pace, lands = 4.5, math.inf, -2.5, 9.0, 2.5
    WIDE, FRONT = 2.4, 5.0

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.crab, self.aim, self.front, self.fought = -2.5, None, self.FRONT, 0.0
        self.jabbed = self.hits = self.thrown = 0
        self.coming, self.bruised, self.health, self.least = [], [], HEALTH, HEALTH

    def phase(self, now):
        """(what it does, since when)."""
        t = (now - self.comes) % 24
        if t < 11.4:
            part = t % 3.8
            return ("lines up", part) if part < 1.8 else ("waits", part) if part < 2.2 else ("jabs", part)
        return ("jumps", t - 12.4) if 12.4 <= t < 18.8 else ("rests", t)

    def hurt(self, by, now):
        self.health -= by
        self.least = min(self.least, self.health)
        self.bruised.append((round(now, 1), by, tuple(round(v, 1) for v in self.place)))

    def advance(self):
        super().advance()
        now = self.clock.now()
        while self.fought < now:
            dt = min(0.05, now - self.fought)
            self.fought += dt
            if self.comes <= self.fought < self.goes and self.left is None:
                self.fight(self.fought, dt)
            elif self.fought >= self.goes:
                self.coming = []

    def fight(self, now, dt):
        (x, y), (does, since) = self.place, self.phase(now)
        self.health = min(HEALTH, self.health + 2 * dt)
        self.front = self.FRONT
        if does in ("lines up", "rests"):
            to = x if does == "lines up" else -2.5
            self.crab += max(-self.pace * dt, min(self.pace * dt, min(9.0, max(-13.0, to)) - self.crab))
            self.aim = None
        elif does == "jabs":
            self.front = self.claw
            if self.aim is None:
                self.aim, self.jabbed = self.crab, now
            if now >= self.jabbed:  # seven in 1.6 seconds
                self.jabbed += 0.23
                if abs(x - self.crab) < self.WIDE and y > self.claw:
                    self.hurt(40, now)
        elif does == "jumps":
            number = int(since // 0.8)
            if number >= self.thrown:
                at = (x, y) if number == 0 else (self.luck.uniform(-15, 11), self.luck.uniform(-9, 10))
                self.coming.append((*at, now))
                self.thrown = number + 1
        if does != "jumps":
            self.thrown = 0
        for one in [c for c in self.coming if now - c[2] >= self.lands]:
            self.coming.remove(one)
            if math.dist(one[:2], (x, y)) < claws.RADIUS:
                self.hurt(150, now)

    def tokens_seen(self):
        out, now, (x, y) = super().tokens_seen(), self.clock.now(), self.place
        if not (self.sight and self.sight.overhead and self.sight.dangers) or not self.comes <= now < self.goes:
            return out
        seen = [("red", *c[:2]) for c in self.coming if now - c[2] > 0.3 and self.luck.random() < 0.9]
        seen += [("claw", self.crab - 2 + i, self.front + j) for i in range(5) for j in range(4)]
        for kind, a, b in seen:
            dx, dy = spin((a - x, b - y), 4 + self.began - self.turn)  # in the view it arrives with, half round from a route's
            if abs(dx) < 17 and -9.5 < dy < 10.5:
                out.append(claws.Danger(kind, dx + self.luck.gauss(0, 0.2), dy + self.luck.gauss(0, 0.2), 1.0))
        return out


class Stays(test_crab.Field):
    def beside(self, minutes=3, tokens=None, above=True, seed=0, text=test_crab.Field.ROUND, **crab_has):
        def prepare(world, ctx):
            ctx.sprinkler.overhead = ctx.sprinkler.dangers = False
            world.sight = ctx.sprinkler
            world.task.overhead, world.task.tokens = above, {"hive": "blue", "wish": None, **(tokens or {})}
            look = ctx.crabs.look

            def sees(_frame):
                now = world.clock.now()
                there = world.comes <= now < world.goes
                look(test_crab.part("crab_far") if there else test_crab.part("puffshroom"))
                ctx.crabs.health = world.health / HEALTH if world.health < HEALTH else None
            ctx.crabs.look = sees
        kind = type("World", (Beside,), crab_has)
        with mock.patch.object(test_crab, "Coconut", kind):
            return self.stay(comes=kind.comes, settings=self.settings(text), minutes=minutes, prepare=prepare, seed=seed)

    @staticmethod
    def said(w, event):
        return [i for e, i in w.events if e == event]

    def spared(self, w, least=HEALTH - 150):
        """Nothing that kills, and where it should be in the end."""
        self.assertIsNone(w.failed)
        self.assertFalse(w.fell)
        self.assertGreaterEqual(w.least, least, w.bruised)
        self.assertEqual((w.held, w.tilt, (w.turn - w.began) % 8), (set(), 0, 0))
        state = w.ctx.state
        self.assertEqual((state["where"], state["field_here"], state["turned"], state["need_convert"]),
                         ("hive", None, 0, True))
        self.assertFalse(w.ctx.crabs.steps or w.ctx.sprinkler.overhead or w.ctx.sprinkler.dangers or w.ctx.sprinkler.rims)

    def test_tokens_from_beside_it(self):
        """Impale and Rage first. What is out of its reach, and nothing that isn't worth a claw."""
        got, came, clawed = [0, 0], [0, 0], 0
        for seed in range(2):
            w = self.beside(minutes=3, seed=seed)
            self.spared(w)
            stay, = self.said(w, "crab_stay")
            self.assertEqual((self.said(w, "crab_here")[0]["sign"], w.presses), ("its tag", 1))
            inside = [b for b in w.bruised if b[0] < w.comes + stay["seconds"]]
            clawed += sum(by == 40 for _t, by, _at in inside)
            if stay["reason"] == "time":  # and the field is open to the next stay
                self.assertEqual((w.ctx.crabs.until, self.said(w, "crab")), (0.0, []))
                self.assertEqual(self.said(w, "gathered")[0]["reason"], "time")
            for i, kinds in enumerate((dodge.TOKENS, set(w.KINDS) - dodge.TOKENS)):
                got[i] += sum(token[0] in kinds for token in w.got)
                came[i] += sum(token[0] in kinds for token in w.came)
        self.assertLessEqual(clawed, 1)
        self.assertGreater(sum(got) / sum(came), 0.25)
        self.assertGreater(got[0] / came[0], got[1] / came[1])

    def test_whenever_it_comes(self):
        for comes, text in ((1.0, self.ROUND), (2.6, self.ROUND), (33.0, self.ROUND), (20.0, None)):
            with self.subTest(comes=comes, text=text):
                w = self.beside(minutes=0.7, comes=comes, text=text, seed=1)
                self.spared(w)
                self.assertEqual((len(self.said(w, "crab_stay")), w.presses), (1, 1))

    def test_once_it_is_beaten_the_stay_goes_on(self):
        w = self.beside(minutes=2, goes=30)
        self.spared(w)
        stay, = self.said(w, "crab_stay")
        self.assertEqual(stay["reason"], dodge.GONE)
        self.assertLess(stay["seconds"], 30 + dodge.GONE_S)
        last = self.said(w, "gathered")
        self.assertEqual((len(last), last[0]["reason"]), (1, "time"))
        self.assertGreater(last[0]["cycles"], 1)
        self.assertEqual((w.ctx.crabs.until, self.said(w, "crab")), (0.0, []))

    def test_away_when_health_is_being_lost(self):
        """A crab whose claws reach everywhere and are quick: it can't be dodged."""
        w = self.beside(minutes=3, claw=-12.0, pace=40.0, WIDE=9.0, hurt=lambda self, by, now: setattr(
            self, "health", max(100, self.health - by)))
        self.spared(w, 0)
        stay, = self.said(w, "crab_stay")
        self.assertEqual(stay["reason"], dodge.HARMED)
        self.assertLess(stay["seconds"], 60)
        self.assertEqual(self.said(w, "crab")[0]["hours"], 2)
        self.assertGreater(w.ctx.crabs.until, crab.AWAY_S)

    def test_away_when_no_pictures_come(self):
        def asleep(self):
            return self.now() > 30
        with mock.patch.object(test_crab.looks.Film, "asleep", asleep):
            w = self.beside(minutes=3)
        self.spared(w)
        self.assertEqual(self.said(w, "crab_stay")[0]["reason"], dodge.BLIND)
        self.assertGreater(w.ctx.crabs.until, crab.AWAY_S)

    def test_out_at_once_when_it_can_not_see_enough(self):
        for how in ({"above": False}, {"tokens": {"petals": {"White": 5}}}):
            with self.subTest(how):
                w = self.beside(**how)
                self.assertEqual((self.said(w, "crab_stay"), len(self.said(w, "crab"))), ([], 1))
                self.assertLess(w.left, 20)


class Steering(unittest.TestCase):
    BOX = LEFT, -7.3, RIGHT, 6.0

    def setUp(self):
        self.d = Dangers([-17.5, -10.0, 12.5, 11.0])

    def walk(self, here, to, seconds, t=0.0, held=()):
        for i in range(round(seconds / 0.05)):
            held = steer(here, to, SPEED, self.d, self.BOX, t + i * 0.05, held)
            here = tuple(a + b for a, b in zip(here, shift(held, SPEED * 0.05)))
        return here

    def test_out_of_a_disc_before_anything_else(self):
        for at in ((-2.0, -4.0), (-10.0, -7.0), (5.5, 5.0)):
            self.d.saw([("red", at)], 0.0)
            self.d.reds[-1].last = 9.0
            end = self.walk(at, at, 1.6)
            self.assertGreater(math.dist(end, at), claws.RADIUS + 0.2, at)
            self.d.reds.clear()

    def test_never_into_the_reach_of_the_claws(self):
        self.d.saw([("claw", (x / 2, 5.0)) for x in range(-8, 3)], 0.0)
        self.d.claws_at = 9.0
        here, worst = (-9.0, LINE), -99.0
        for i in range(60):
            keys = steer(here, (5.0, 0.0), SPEED, self.d, self.BOX, 0.05 * i)
            here = tuple(a + b for a, b in zip(here, shift(keys, SPEED * 0.05)))
            worst = max(worst, here[1] if -4 < here[0] < 1 else -99.0)
        self.assertLess(worst, dodge.OUT_OF_REACH + 0.5)
        self.assertGreater(here[0], 1.0)

    def test_back_inside(self):
        self.assertGreater(self.walk((-3.0, -9.5), (-3.0, -12.0), 1.0)[1], -7.8)
        self.assertIn(steer((-3.0, LINE), (5.0, LINE), SPEED, self.d, self.BOX, 0.0), (WAYS[2],))

    def test_a_disc_that_a_bee_hides_for_a_moment_is_still_the_same(self):
        for t, found in ((0.0, [("red", (0, 0))]), (0.3, []), (0.6, []), (0.9, [("red", (0.3, 0.2))])):
            self.d.saw(found, t)
            self.assertEqual(len(self.d.red(t)), 1)
        self.assertEqual((self.d.seen, self.d.reds[0].began), (1, 0.0))
        self.d.saw([], 2.0)
        self.assertEqual(self.d.red(2.0), [])
        self.assertTrue(self.d.clear(2.0))

    def test_what_lies_beside_the_field_is_nothing_of_the_crab(self):
        """The giant coconuts, the cave and the stones."""
        self.d.saw([("red", (15.0, 0.0)), ("claw", (-14.0, 5.0)), ("claw", (4.0, -9.0))], 1.0)
        self.assertEqual((self.d.red(1.0), self.d.claw(1.0), self.d.last), ([], {}, None))


class Pictures(unittest.TestCase):
    def field(self, *discs, grey=(), night=1.0):
        """Green leaves and white flowers from straight above, a red flower here and there, red discs (x, y, how thick)
        and grey pieces (left, near, right, far) on them."""
        W, H = 1920, 1009
        data = bytearray(Frame.solid(W, H, (0, 0, 0)).bgra)
        view = claws.VIEW
        for y in range(66, H):
            far = view.drop / (y / H - view.horizon)
            ahead, per = far - view.here, far / (view.scale * H)
            row = bytearray()
            for x in range(0, W, 4):
                right = (x + 2 - W / 2) * per
                flower = (math.floor(right / 0.6) + math.floor(ahead / 0.6)) % 2
                red = flower and (math.floor(right / 3) * 7 + math.floor(ahead / 3) * 3) % 11 == 0
                r, g, b = (225, 45, 40) if red else (246, 246, 246) if flower else (76, 162, 88)
                r, g, b = r * night, g * night, b * night
                for dx, dy, thick in discs:
                    if math.hypot(right - dx, ahead - dy) < claws.RADIUS:
                        r, g, b = (v + (to - v) * thick for v, to in zip((r, g, b), (255, 60, 16)))
                if any(a <= right <= c and n <= ahead <= d for a, n, c, d in grey):
                    r, g, b = 96, 112, 120
                row += bytes((int(b), int(g), int(r), 255)) * 4
            data[y * W * 4:(y + 1) * W * 4] = row
        return Frame(W, H, bytes(data))

    def test_red_discs_thin_and_thick_by_day_and_night(self):
        for night, discs in ((1.0, ((-6.0, 2.0, 0.35), (5.0, -3.0, 0.8))), (0.5, ((0.0, 0.0, 0.5), (9.0, 4.0, 0.3))),
                             (0.4, ((-6.0, 2.0, 0.4), (5.0, -3.0, 0.7)))):
            found = [d for d in claws.find(self.field(*discs, night=night)) if d.kind == "red"]
            self.assertEqual(len(found), 2)
            for x, y, _thick in discs:
                self.assertLess(min(math.dist((x, y), d[1:3]) for d in found), 0.8)

    def test_two_that_overlap(self):
        discs = (-3.0, 0.0, 0.5), (2.5, 1.0, 0.7)
        found = [d for d in claws.find(self.field(*discs)) if d.kind == "red"]
        for x, y, _thick in discs:
            self.assertLess(min(math.dist((x, y), d[1:3]) for d in found), 1.5)

    def test_claws_and_nothing_else(self):
        found = claws.find(self.field(grey=((-4.0, 3.0, -2.0, 8.0), (1.0, 4.0, 2.0, 5.0))))
        self.assertEqual({d.kind for d in found}, {"claw"})
        self.assertTrue(all(-4.5 < d.x < -1.5 and 2.5 < d.y < 8.5 for d in found))  # the other one is no more than a bee
        self.assertEqual(claws.find(self.field()), [])

    def test_the_colours_of_the_recorded_ones(self):
        """2026-12-23, the disc that took two thirds of the health, and the claw beside it."""
        def kinds(name):
            piece = test_crab.part(name)
            points = [claws._class(*piece.pixel(x, y)) for x in range(0, piece.width, 3) for y in range(0, piece.height, 3)]
            return {kind: points.count(kind) / len(points) for kind in (claws.PINK, claws.OLIVE, claws.RED, claws.GREY)}
        disc, claw = kinds("crab_disc"), kinds("crab_claw")
        self.assertGreater(min(disc[claws.PINK], disc[claws.OLIVE]), 2 * claws.BOTH)
        self.assertGreater(sum(disc[k] for k in (claws.PINK, claws.OLIVE, claws.RED)), 1.5 * claws.FILLED)
        self.assertGreater(claw[claws.GREY], 0.9)

    def test_how_much_health_is_left(self):
        for name, left in (("health_green", 0.83), ("health_orange", 0.27)):
            self.assertAlmostEqual(crab.health_in(test_crab.screen(name)), left, delta=0.05, msg=name)
        self.assertIsNone(crab.health_in(test_crab.screen("health_gone")))


if __name__ == "__main__":
    unittest.main()
