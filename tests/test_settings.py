"""The macro's settings, importing patterns, and taking over a Natro folder."""

import fnmatch
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bss.macro import bot
from bss.macro import settings as st
from bss.macro.ahk import AhkPattern
from bss.macro.dryrun import route_names
from bss.macro.engine import load_fields
from bss.macro.live import field_route, gather_task

FIELD_INI = """[Rose]
camera=Left
distance=10
drift=1
gathertime=12
invertFB=0
invertLR=1
pattern=mine
percent=90
size=L
sprinkler=Lower Right
turns=2
width=4

[Stump]
pattern=not there
"""


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.mine = self.root / "mine"

    def natro(self, config=None):
        n = self.root / "natro"
        (n / "patterns").mkdir(parents=True)
        (n / "settings").mkdir()
        (n / "patterns" / "Mine.ahk").write_text("\ufeffloop reps {\nnm_Walk(2, FwdKey)\n}", encoding="utf-8")
        (n / "patterns" / "Bad.ahk").write_text('Run "x.exe"', encoding="utf-8")
        (n / "settings" / "field_config.ini").write_text(FIELD_INI, encoding="utf-16")
        if config:
            (n / "settings" / "nm_config.ini").write_text(config, encoding="utf-16")
        return n


class Import(Folder):
    def test_a_natro_folder(self):
        s = st.load(self.root / "none.json")
        results, done = st.import_natro(self.natro(), s, self.mine)
        self.assertEqual(dict(results)["Mine"], None)
        self.assertIn("Run", dict(results)["Bad"])
        self.assertFalse((self.mine / "Bad.ahk").exists())
        self.assertEqual(done, ["Rose"])
        setup = st.setup_for(s, "Rose")
        self.assertEqual((setup.pattern, setup.turns, setup.size, setup.reps, setup.invert_lr),
                         ("Mine", -2, "L", 4, True))
        right, fwd = st.sprinkler_walk("Rose", setup)
        self.assertGreater(right, 0)
        self.assertLess(fwd, 0)

    def test_the_fields_picked_in_natro_win(self):
        s = st.load(self.root / "none.json")
        _r, done = st.import_natro(self.natro("[Gather]\nFieldName1=Rose\nFieldPattern1=Mine\nFieldPatternSize1=S\n"
                                              "FieldSprinklerLoc1=Upper\nWebhook=secret\n"), s, self.mine)
        self.assertEqual(done, ["Rose"])
        self.assertEqual((s["fields"]["Rose"]["size"], s["fields"]["Rose"]["sprinkler"]), ("S", "Upper"))
        self.assertNotIn("secret", str(s))

    def test_only_ahk_files(self):
        f = self.root / "x.txt"
        f.write_text("hi")
        self.assertIsNotNone(st.import_patterns([f], self.mine)[0][1])


class Fitted(unittest.TestCase):
    def test_a_round_stays_inside_the_field(self):
        from bss.macro.ahk import AhkPattern
        lap = AhkPattern("nm_Walk(10, RightKey)\nnm_Walk(12, FwdKey)\nnm_Walk(10, LeftKey)\nnm_Walk(12, BackKey)")
        corner = st.FieldSetup(pattern="x", sprinkler="Upper Right", distance=10)
        right, fwd = st.fitted_spot("Mushroom", corner, lap)
        (wide, long), (mx, my) = st.field_half("Mushroom"), st.field_middle("Mushroom")
        self.assertLessEqual(right + 5, mx + wide - st.MARGIN + 1e-6)
        self.assertLessEqual(fwd + 6, my + long - st.MARGIN + 1e-6)
        corner.turns = 2  # run with the camera a quarter round: the round's sides swap
        right2, fwd2 = st.fitted_spot("Mushroom", corner, lap)
        self.assertLessEqual(right2 + 6, mx + wide - st.MARGIN + 1e-6)
        self.assertGreaterEqual(fwd2, fwd)

    def test_where_the_middle_is(self):
        # 2026-12-22: the way into Pumpkin ends at its near edge, and the game refused a sprinkler there
        (_x, ahead), (_wide, long) = st.field_middle("Pumpkin"), st.field_half("Pumpkin")
        self.assertLess(abs(ahead - long), 1.5)
        for field in load_fields():
            (x, y), (wide, long) = st.field_middle(field), st.field_half(field)
            self.assertTrue(abs(x) <= wide and abs(y) <= long + 1, field)  # every other way in ends in its field

    def test_where_to_leave_from_in_the_patterns_view(self):
        s = st.FieldSetup(pattern="x", sprinkler="Upper", distance=10)  # its spot is `length` tiles ahead
        length = st.sprinkler_walk("Rose", s)[1]
        self.assertAlmostEqual(st.leave_from("Rose", s, (0, length - 2))[1], 2)
        s.turns = 2  # camera a quarter to the right: ahead is now on the left
        x, y = st.leave_from("Rose", s, (0, length - 2))
        self.assertAlmostEqual(x, -2)
        self.assertAlmostEqual(y, 0)
        # Pumpkin begins a tile further on than the path goes: a spot 7 nearer would lie in the field next door
        s = st.FieldSetup(pattern="x", sprinkler="Lower", distance=10)
        self.assertAlmostEqual(st.leave_from("Pumpkin", s, (0, 0))[1], 9.5 - 8.5)

    def test_a_pattern_that_needs_its_wall_keeps_its_spot(self):
        from bss.macro.ahk import AhkPattern
        s = st.FieldSetup(pattern="x", sprinkler="Upper Right", distance=10)
        self.assertEqual(st.fitted_spot("Mushroom", s, AhkPattern("nm_Walk(40, RightKey)")),
                         st.sprinkler_walk("Mushroom", s))

    def test_but_never_beside_the_field(self):
        """Found by a review on 2026-12-24: most of Pumpkin's spots were in the Cactus field in front of it."""
        from bss.macro.ahk import AhkPattern
        wall = AhkPattern("nm_Walk(40, RightKey)")
        for field in load_fields():
            (wide, long), (x, y) = st.field_half(field), st.field_middle(field)
            for spot in st.SPOTS:
                for distance in range(11):
                    right, ahead = st.fitted_spot(field, st.FieldSetup(pattern="x", sprinkler=spot, distance=distance), wall)
                    self.assertLess(abs(right - x), wide - 1, (field, spot, distance))
                    self.assertLess(abs(ahead - y), long - 1, (field, spot, distance))

    def test_stump_is_round(self):
        self.assertEqual(st.field_half("Stump"), (10, 10))  # a square that lies within it, not the 27 x 25 round it


class Saved(Folder):
    def test_round_trip_and_damage(self):
        f = self.root / "s.json"
        s = st.load(f)
        s["mode"] = "quests"
        s["quests"] = ["Brown Bear"]
        st.save(s, f)
        self.assertEqual(st.load(f)["quests"], ["Brown Bear"])
        f.write_text("{broken")
        st.backup_of(f).write_text("[1]")
        self.assertEqual(st.load(f)["mode"], "field")

    def test_the_second_copy(self):
        """The Discord address isn't lost with the file."""
        f = self.root / "s.json"
        s = st.load(f)
        s["webhook"].update(url="https://x", on=True)
        st.save(s, f)
        for text in ("", "{broken", "[]", None):
            f.unlink() if text is None else f.write_text(text)
            self.assertEqual(st.load(f), s, text)
        s["webhook"]["url"] = ""  # taken away: from both
        st.save(s, f)
        f.write_text("")
        self.assertEqual(st.load(f)["webhook"]["url"], "")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["s.backup.json", "s.json"])

    def test_git_leaves_both_alone(self):
        ignored = [line.strip() for line in (st.HERE / ".gitignore").read_text(encoding="utf-8").splitlines()]
        for path in (st.FILE, st.FILE.with_suffix(".tmp"), st.backup_of(st.FILE),
                     st.backup_of(st.FILE).with_suffix(".tmp"), bot.STATE_FILE, bot.STATE_FILE.with_suffix(".new")):
            self.assertTrue(any(fnmatch.fnmatch(path.name, line) for line in ignored), path.name)

    def test_the_balloon_is_on_in_an_older_file(self):
        path = self.root / "s.json"
        for text, on in (('{"mode": "quests"}', True), ('{"balloon": false}', False), ('{"balloon": 0}', True)):
            path.write_text(text, encoding="utf-8")
            self.assertIs(st.load(path)["balloon"], on, text)

    def test_a_time_limit_is_kept_and_nothing_else_is_one(self):
        """No limit unless somebody set one: an older file has a number."""
        self.assertIsNone(st.DEFAULTS["minutes"])
        path = self.root / "s.json"
        for text, limit in (('{}', None), ('{"minutes": 720}', 720), ('{"minutes": null}', None),
                            ('{"minutes": 0}', None), ('{"minutes": NaN}', None),
                            ('{"minutes": Infinity}', None), ('{"minutes": true}', None)):
            path.write_text(text, encoding="utf-8")
            self.assertEqual(st.load(path)["minutes"], limit, text)
        st.save({**st.DEFAULTS, "minutes": None}, path)
        self.assertIsNone(st.load(path)["minutes"])

    def test_wrong_kinds_of_values_are_dropped(self):
        f = self.root / "s.json"
        f.write_text('{"fields": null, "quests": "x", "colour_fields": [], "minutes": "1", "speed": 30, '
                     '"only_listed": 1, "sprinkler_key": "3"}')
        s = st.load(f)
        self.assertEqual((s["fields"], s["quests"], s["minutes"], s["speed"], s["only_listed"]),
                         ({}, [], None, 30, False))
        self.assertEqual(s["sprinkler_key"], "1")  # slots 2-7 hold items
        self.assertIsNone(st.setup_for({"fields": {"Rose": {"size": "huge"}}}, "Rose"))

    def test_vicious(self):
        f = self.root / "s.json"
        plain = st.DEFAULTS["vicious"]
        self.assertIs(plain["on"], False)
        f.write_text('{"field": "Rose"}')  # a file from before
        self.assertEqual(st.load(f)["vicious"], plain)
        s = st.load(f)
        s["vicious"].update(on=True, every_minutes=30)
        s["vicious"]["fields"]["Rose"] = False
        st.save(s, f)
        self.assertEqual(st.load(f), s)
        self.assertIs(plain["fields"]["Rose"], True)
        f.write_text('{"vicious": {"on": 1, "every_minutes": 2, "during_quests": true, "x": 1, '
                     '"fields": {"Rose": false, "Clover": 0, "Bamboo": true}}}')
        self.assertEqual(st.load(f)["vicious"],
                         {**plain, "during_quests": True, "fields": {**plain["fields"], "Rose": False}})
        for bad in ('[]', 'null', '"x"', '{"fields": []}', '{"fields": null}', '{"every_minutes": NaN}'):
            f.write_text(f'{{"vicious": {bad}}}')
            self.assertEqual(st.load(f)["vicious"], plain, bad)

    def test_webhook(self):
        f = self.root / "s.json"
        s = st.load(f)
        self.assertEqual(s["webhook"], st.DEFAULTS["webhook"])
        self.assertIs(s["webhook"]["on"], False)
        s["webhook"].update(url="https://x", on=True, every_minutes=45)
        s["webhook"]["groups"]["fields"] = True
        st.save(s, f)
        self.assertEqual(st.load(f), s)
        plain = st.DEFAULTS["webhook"]
        f.write_text('{"webhook": {"on": 1, "url": 5, "every_minutes": true, "ping_id": 12, "pictures": "yes", "x": 1, "chart": 0, '
                     '"groups": {"honey": false, "run": "no", "y": true}}}')
        self.assertEqual(st.load(f)["webhook"], {**plain, "groups": {**plain["groups"], "honey": False}})
        self.assertIs(st.load(f)["webhook"]["groups"]["collected"], False)  # a file from before there was this one
        self.assertIs(plain["chart"], True)  # in files from before it, too
        f.write_text('{"webhook": {"chart": false}}')
        self.assertEqual(st.load(f)["webhook"], {**plain, "chart": False})
        for bad in ('[]', 'null', '"x"', '{"groups": []}', '{"every_minutes": 0}', '{"every_minutes": NaN}'):
            f.write_text(f'{{"webhook": {bad}}}')
            self.assertEqual(st.load(f)["webhook"], plain, bad)
        self.assertEqual(st.DEFAULTS["webhook"]["url"], "")

    def test_the_view_from_above_and_tokens(self):
        f = self.root / "s.json"
        f.write_text("{}")  # a file from before there was either
        s = st.load(f)
        self.assertEqual((s["overhead"], s["tokens"]), (True, {"on": True, "hive": "blue", "buffs": True,
                                                                 "coconuts": True}))
        s["overhead"], s["tokens"] = False, {"on": False, "hive": "mixed", "buffs": False, "coconuts": False}
        st.save(s, f)
        again = st.load(f)
        self.assertEqual((again["overhead"], again["tokens"]), (False, s["tokens"]))
        for bad in ("true", "[]", '{"on": 1, "hive": "green"}', '{"on": null, "hive": ["red"]}', '{"hive": 5, "x": 1}',
                    '{"buffs": 0}', '{"coconuts": "no"}'):
            f.write_text(f'{{"overhead": "yes", "tokens": {bad}}}')
            again = st.load(f)
            self.assertEqual((again["overhead"], again["tokens"]), (True, st.DEFAULTS["tokens"]), bad)
        f.write_text('{"tokens": {"on": "x", "hive": "red"}}')  # what is good of it counts
        self.assertEqual(st.load(f)["tokens"], {"on": True, "hive": "red", "buffs": True, "coconuts": True})

    def test_bot(self):
        f = self.root / "s.json"
        s = st.load(f)
        plain = {"on": False, "token": "", "user_id": ""}
        self.assertEqual(s["bot"], plain)
        s["bot"].update(on=True, token="a.b.c", user_id="123456789012345678")
        st.save(s, f)
        self.assertEqual(st.load(f), s)
        f.write_text("")  # damaged: the second copy has the token too
        self.assertEqual(st.load(f)["bot"], s["bot"])
        for bad in ('[]', 'null', '"x"', '{"on": 1, "token": 5, "user_id": 12, "x": 1}'):
            f.write_text(f'{{"bot": {bad}}}')
            self.assertEqual(st.load(f)["bot"], plain, bad)
        f.write_text('{"mode": "quests"}')  # from before there was a bot
        self.assertEqual(st.load(f)["bot"], plain)
        self.assertEqual(st.DEFAULTS["bot"], plain)

    def test_planters(self):
        f = self.root / "s.json"
        s = st.load(f)
        empty = {"planter": "", "field": "", "leave": False}
        plain = {"on": False, "collect": True, "gather_minutes": 1.5, "slots": [empty] * 3}
        self.assertEqual(s["planters"], plain)
        s["planters"].update(on=True, gather_minutes=2)
        s["planters"]["slots"][1].update(planter="Festive Planter", field="Stump", leave=True)
        st.save(s, f)
        self.assertEqual(st.load(f), s)
        for bad in ('[]', '{"on": 1, "gather_minutes": 99, "slots": 3, "x": 1}', '{"slots": [5, {"planter": 1}]}'):
            f.write_text(f'{{"planters": {bad}}}')
            self.assertEqual(st.load(f)["planters"], plain, bad)
        f.write_text('{"mode": "quests"}')  # from before there were any
        self.assertEqual(st.load(f)["planters"], plain)
        self.assertEqual(st.DEFAULTS["planters"], plain)

    def test_a_failed_save_leaves_no_copy_behind(self):
        f = self.root / "s.json"
        f.mkdir()  # can't be replaced
        with self.assertRaises(OSError):
            st.save(st.load(self.root / "none.json"), f)
        self.assertEqual([p.name for p in self.root.iterdir()], ["s.json"])

    def test_defaults_are_not_shared(self):
        st.load(self.root / "a.json")["fields"]["Rose"] = {}
        self.assertEqual(st.load(self.root / "a.json")["fields"], {})


class Travel(unittest.TestCase):
    def test_every_field_has_natros_way_there_and_back(self):
        names = route_names()
        for f in load_fields():
            for move in ("cannon", "walk"):
                self.assertIn(field_route(f, move, names), names)
            self.assertIn(f"wf_{f.lower().replace(' ', '_')}", names)
            self.assertIn(st.natro_field(f)[0], range(8))
        self.assertEqual(field_route("Rose", "cannon", names), "gtf_rose_cannon")
        self.assertEqual(field_route("Sunflower", "cannon", names), "gtf_sunflower")

    def test_the_sprinkler_goes_in_the_middle(self):
        s = st.load(Path("nowhere.json"))
        self.assertIs(s["sprinkler_middle"], True)  # for everybody
        s["fields"]["Pumpkin"] = {"pattern": "x", "sprinkler": "Upper Right", "distance": 10}
        lap = AhkPattern("nm_Walk(4, RightKey)\nnm_Walk(4, LeftKey)")
        with mock.patch.object(st, "load_pattern", lambda name, folder=None: lap):
            on = gather_task(s, "Pumpkin", route_names(), load_fields())
            s["sprinkler_middle"] = False
            off = gather_task(s, "Pumpkin", route_names(), load_fields())
        own = st.sprinkler_walk("Pumpkin", st.setup_for(s, "Pumpkin"))
        self.assertEqual((on.spot, on.centre, on.half), (st.field_middle("Pumpkin"), True, st.field_half("Pumpkin")))
        self.assertEqual((off.spot, off.centre), (own, False))  # the setup's own spot is back
        for task in (on, off):  # Natro's way home starts from the setup's own spot either way
            self.assertAlmostEqual(math.dist([a + b for a, b in zip(task.spot, task.leave_from)], own), 0)

    def test_a_built_in_pattern_goes_there_too(self):
        task = gather_task(st.load(Path("nowhere.json")), "Strawberry", route_names(), load_fields())
        x, y = st.field_middle("Strawberry")  # 3 to the right for Natro, who arrives looking left: ahead of us
        self.assertAlmostEqual(math.dist(task.field_middle, (-y, x)), 0)
        self.assertEqual(task.leave_from, (-task.field_middle[0], -task.field_middle[1]))  # where the path ended

    def test_the_view_from_above_and_tokens(self):
        s, wish = st.load(Path("nowhere.json")), {"blueberry"}

        def made(**kw):
            task = gather_task(s, "Rose", route_names(), load_fields(), **kw)
            return task.overhead, task.tokens
        self.assertEqual(made(), (True, {"hive": "blue", "wish": None, "buffs": True, "coconuts": True,
                                         "field": "Rose"}))
        s["tokens"]["hive"] = "red"
        self.assertEqual(made(wish=wish), (True, {"hive": "red", "wish": wish, "buffs": True, "coconuts": True,
                                                  "field": "Rose"}))
        s["tokens"]["on"] = False
        self.assertEqual(made(wish=wish), (True, None))
        s["tokens"]["on"], s["overhead"] = True, False  # with the camera level none are seen
        self.assertEqual(made(wish=wish), (False, None))

    def test_home_with_a_full_bag(self):
        s = st.load(Path("nowhere.json"))
        s["fields"]["Rose"] = {"until_pct": 80.0}
        for full, asked, until in ((True, None, 99), (False, None, 80), (True, 30, 30)):
            s["full_bag"] = full
            self.assertEqual(gather_task(s, "Rose", route_names(), load_fields(), until_pct=asked).until_pct, until)

    def test_built_in_pattern_without_a_setup(self):
        s = st.load(Path("nowhere.json"))
        task = gather_task(s, "Rose", route_names(), load_fields())
        self.assertIsNone(task.ahk)
        self.assertEqual(task.pattern, "snake")


if __name__ == "__main__":
    unittest.main()
