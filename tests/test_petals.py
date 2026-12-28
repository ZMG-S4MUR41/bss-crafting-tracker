"""Blooms and petals: both in parts of real pictures, which to be at, and the hands that go for them."""

import math
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import Frame
from bss.core.png import load_png
from bss.macro import live, petals
from bss.macro import quests as q
from bss.macro import settings as macro_settings
from bss.macro.petals import COLOURS, LASTS, ROUND_IT, STILL_S, Bloom, Petal, Petals
from bss.macro.sprinkler import spin
from tests import test_course
from tests import test_walking_looks as looks

W, H = 1920, 1009
GRASS = b"\x20\x60\x30\xff"
# 168 x 192 pixels each, of pictures of 2026-12-28, and where they were
PARTS = [(530, 282), (687, 195), (1137, 570),  # blooms, the last with a white petal among the yellow ones
         (636, 315), (636, 532), (649, 340), (1139, 359),  # a yellow, a yellow, a green and a violet petal
         (1020, 282)]  # flowers and a bee
FAST = 7.0  # tiles a second


def part(i):
    """Grass with that part of a picture on it, where it was."""
    strip, buf, (left, top) = load_png(Path(__file__).parent / "pictures" / "petals_and_blooms.png"), \
        bytearray(GRASS * (W * H)), PARTS[i]
    for row in range(strip.height):
        at, to = (row * strip.width + i * 168) * 4, ((top + row) * W + left) * 4
        buf[to:to + 168 * 4] = strip.bgra[at:at + 168 * 4]
    return Frame(W, H, bytes(buf))


class Pictures(unittest.TestCase):
    def test_blooms(self):
        for i, (x, y) in enumerate([(-7.1, 2.3), (-4.0, 4.2), (5.0, -3.5)]):
            found = petals.blooms(part(i))
            self.assertEqual(len(found), 1, i)
            self.assertLess(math.dist(found[0][:2], (x, y)), 0.3)
            self.assertEqual(found[0].colours, {"yellow", "white"} if i == 2 else {"yellow"})
        for i in range(3, 8):
            self.assertEqual(petals.blooms(part(i)), [], i)

    def test_petals(self):
        for i, (colour, x, y) in enumerate([("yellow", -4.9, 1.8), ("yellow", -4.7, -2.6), ("green", -4.6, 1.3),
                                            ("violet", 5.3, 0.9)], 3):
            found = petals.petals(part(i), COLOURS)
            self.assertEqual([p.colour for p in found], [colour], i)
            self.assertLess(math.dist(found[0][1:3], (x, y)), 0.3)
            self.assertEqual(petals.petals(part(i), [colour]), found)
            self.assertEqual(petals.petals(part(i), [c for c in COLOURS if c != colour]), [])

    def test_one_on_its_bloom_and_flowers_are_none(self):
        for i in (0, 1, 2, 7):
            self.assertEqual(petals.petals(part(i), COLOURS), [], i)

    def test_every_colour_in_the_sun_and_in_the_shade(self):
        for colour, rgb in COLOURS.items():
            for shade in (1.0, 0.8) if colour not in ("white", "grey", "black", "scarlet") else (1.0,):
                self.assertEqual(petals._name(*(int(v * shade) for v in rgb)), colour, shade)


class Choice(unittest.TestCase):
    def setUp(self):
        self.p = Petals({"blue"})

    def saw(self, *found, t=0.0, here=(0.0, 0.0)):
        self.p.saw([(one, (one.x, one.y)) for one in found], here, t)

    def goal(self, now=0.1, here=(0.0, 0.0), stand=lambda p, reach: p):
        return self.p.goal(now, here, FAST, stand)

    def bloom(self, x, y, colour="blue"):
        return Bloom(x, y, frozenset({colour}))

    def test_it_walks_round_a_bloom_of_the_colour(self):
        for t in (0.0, 0.3):
            self.saw(self.bloom(8, 0), self.bloom(-3, 0, "red"), t=t)
        here, been = (0.0, 0.0), []
        for _ in range(8):
            here = self.goal(0.4, here)
            been.append(here)
            self.assertAlmostEqual(math.dist(here, (8, 0)), ROUND_IT)
        self.assertEqual(len({(round(x, 2), round(y, 2)) for x, y in been}), 4)

    def test_another_one_when_there_is_none_of_the_colour(self):
        for t in (0.0, 0.3):
            self.saw(self.bloom(-3, 0, "red"), t=t)
        self.assertLess(math.dist(self.goal(0.4), (-3, 0)), 2)

    def test_seen_once_is_not_enough(self):
        self.saw(self.bloom(8, 0))
        self.assertIsNone(self.goal())
        self.saw(Petal("blue", 3, 0, 1.0), t=0.3)
        self.assertIsNone(self.goal(0.4))
        self.saw(Petal("blue", 3, 0, 1.0), t=0.5)
        self.assertEqual(self.goal(0.6), (3, 0))

    def test_a_petal_comes_before_a_bloom(self):
        for t in (0.0, 0.3):
            self.saw(self.bloom(4, 0), t=t)
        self.saw(Petal("blue", 0, 4, 1.0), t=0.6)
        self.assertEqual(self.goal(0.7), (0, 4))

    def test_as_many_petals_as_can_be_had(self):
        for t in (0.0, 0.2):
            self.saw(Petal("blue", -6, 0, 1.0), Petal("blue", 4, 0, 1.0), Petal("blue", 6, 0, 1.0), t=t)
        self.assertEqual(self.goal(0.3), (4, 0))

    def test_not_one_that_is_gone_before(self):
        for t in (0.0, 0.2):
            self.saw(Petal("blue", 20, 0, 1.0), t=t)
        self.assertIsNone(self.goal(0.3))

    def test_a_thing_that_lies_there_is_no_petal(self):
        for i in range(40):
            t = i * 0.3
            self.saw(Petal("blue", 3, 0, 1.0), t=t)
            if t > LASTS + 0.3:
                self.assertIsNone(self.goal(t))
        self.saw(Petal("blue", 3, 0, 1.0), t=t + STILL_S)
        self.saw(Petal("blue", 3, 0, 1.0), t=t + STILL_S + 0.3)
        self.assertIsNotNone(self.goal(t + STILL_S + 0.3))

    def test_caught(self):
        for t in (0.0, 0.2):
            self.saw(Petal("blue", 3, 0, 1.0), t=t)
        self.p.walked(3, (2.5, 0), 0.6, True)
        self.assertIsNone(self.goal(0.7))
        self.assertEqual((self.p.report()["seen"], self.p.report()["caught"]), (1, 1))

    def test_a_bloom_that_is_gone(self):
        for t in (0.0, 0.3):
            self.saw(self.bloom(4, 0), t=t)
        for i in range(6):
            self.saw(t=0.6 + i * 0.3)
        self.assertIsNone(self.goal(2.5))
        self.assertEqual(self.p.report()["burst"], 1)

    def test_never_where_it_may_not_stand(self):
        for t in (0.0, 0.3):
            self.saw(self.bloom(4, 0), Petal("blue", 0, 4, 1.0), t=t)
        self.assertIsNone(self.goal(0.4, stand=lambda p, reach: None))

    def test_any_colour(self):
        self.assertEqual(set(Petals(()).colours), set(COLOURS))
        self.assertEqual(self.p.colours, ("blue",))


class Glade(test_course.Meadow):
    """The pretend field with blooms: one every 12 seconds somewhere, there for 20. One that the character is near to (as
    then its bees collect there) for 5 seconds bursts, and five petals lie round it for 2 seconds."""
    colours = ("blue", "yellow")

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.standing, self.petals, self.caught, self.next_bloom = [], [], [], 5.0  # standing: [x, y, until, near, colour]

    def tokens_seen(self):
        if self.sight.petals is None:
            return super().tokens_seen()
        out, luck = [], self.luck
        for x, y, colour in [(x, y, None) for x, y, *_rest in self.standing] + [(p[0], p[1], p[3]) for p in self.petals]:
            dx, dy = spin((x - self.x, y - self.y), -self.turn)
            if abs(dx) < 15 and abs(dy) < 9 and luck.random() < 0.75 and (not colour or colour in self.sight.petals):
                at = dx + luck.gauss(0, 0.2), dy + luck.gauss(0, 0.2)
                bloom = next((b for b in self.standing if b[:2] == [x, y]), None)
                out.append(Petal(colour, *at, 0.8) if colour else Bloom(*at, frozenset({bloom[4]})))
        return out

    def advance(self):
        super().advance()
        now, luck, last = self.clock.now(), self.luck, getattr(self, "then", 0.0)
        self.then = now
        if not self.sprinkler:
            return
        if now >= self.next_bloom:
            self.next_bloom = now + 12
            self.standing.append([*(luck.uniform(-h, h) * 0.8 for h in self.half), now + 20, 0.0, luck.choice(self.colours)])
        for one in list(self.standing):
            one[3] += (now - last) * (math.dist(one[:2], (self.x, self.y)) < 3)
            if one[3] > 5:
                for i in range(5):
                    at = [v + 4 * f(i * math.tau / 5) for v, f in zip(one, (math.cos, math.sin))]
                    self.petals.append((*at, now + 2.0, one[4]))
            if one[3] > 5 or now > one[2]:
                self.standing.remove(one)
        for petal in list(self.petals):
            near = math.dist(petal[:2], (self.x, self.y)) <= 1.0
            self.caught += [petal[3]] * near
            if near or now > petal[2]:
                self.petals.remove(petal)


class Stays(test_course.Stay):
    def test_many_more_are_caught(self):
        for text in (self.LAP, self.WIDE):
            for_petals, for_tokens = ([self.stay(text, seed=seed, seen=0.4, tokens=tokens, meadow=Glade, home=True)
                                       for seed in range(3)] for tokens in ({"petals": {"blue"}}, None))
            for w in for_petals + for_tokens:
                self.assertIsNone(w.failed)
                self.assertLess(w.out, 0.6)
                self.assertEqual(w.presses, 1)  # of the sprinkler's key
            got = [sum(w.caught.count("blue") for w in ws) for ws in (for_petals, for_tokens)]
            self.assertGreater(got[0], 3 * got[1] + 10)
            said = self.said(for_petals[0], "petals")[0]
            self.assertEqual(said["of"], "blue")
            self.assertGreater(said["caught"], 0)
            self.assertEqual(self.said(for_petals[0], "tokens"), [])
            self.assertEqual(self.said(for_tokens[0], "petals"), [])

    # those of the base class are about tokens
    for _name in [n for n in dir(test_course.Stay) if n.startswith("test_")]:
        locals()[_name] = None
    del _name


class Wish(unittest.TestCase):
    def wish(self, field, nth, *texts):
        objectives = [q.parse_objective(t) for t in texts]
        return q.stay_wish(q.Plan(field, "", q.Quest("Bucko Bee", "Petals", objectives), objectives[nth]))

    def test_petals_and_nothing_else(self):
        self.assertEqual(self.wish("Pineapple", 0, "Catch a Blue Bloom Petal in the Pineapple Patch.",
                                   "Collect 50 Blue Ability Tokens.", "Catch 5 Yellow Bloom Petals.",
                                   "Catch 5 Red Bloom Petals in the Rose Field."), {"petal:blue", "petal:yellow"})
        self.assertEqual(self.wish("Pineapple", 0, "Catch 5 Bloom Petals.", "Catch 5 Blue Bloom Petals."), {"petal:any"})

    def test_the_task_goes_for_them(self):
        settings = macro_settings.Settings() if hasattr(macro_settings, "Settings") else None
        settings = settings or macro_settings.load(Path("there is none.json"))
        fields = {"Pineapple": {"length": 20.0, "width": 30.0}}
        for wish, want in (({"petal:blue"}, {"petals": {"blue"}}), ({"petal:any"}, {"petals": set()})):
            for on in (True, False):  # for tokens or not, a quest asks for petals
                settings["overhead"], settings["tokens"]["on"] = True, on
                task = live.gather_task(settings, "Pineapple", {"gtf_pineapple"}, fields, wish=wish)
                self.assertEqual(task.tokens, want)
        settings["overhead"] = False
        self.assertIsNone(live.gather_task(settings, "Pineapple", {"gtf_pineapple"}, fields, wish=wish).tokens)


class Eyes(unittest.TestCase):
    def test_what_is_looked_for(self):
        for colours, want in ((None, ["token"]), (("blue",), ["bloom", ("blue",)])):
            sight = types.SimpleNamespace(places=lambda frame: [], menu_open=True, overhead=True, petals=colours)
            haste = types.SimpleNamespace(read=lambda frame: (0, False))
            with mock.patch.object(live, "ScreenDriver", lambda: types.SimpleNamespace(game_frame=lambda: "frame")), \
                    mock.patch("bss.macro.tokens.find", lambda *a: ["token"]), \
                    mock.patch.object(petals, "blooms", lambda frame, menu_open: ["bloom"]), \
                    mock.patch.object(petals, "petals", lambda frame, wanted, menu_open: [wanted]):
                self.assertEqual(live.field_eyes(sight, haste)()[2], want)


if __name__ == "__main__":
    unittest.main()
