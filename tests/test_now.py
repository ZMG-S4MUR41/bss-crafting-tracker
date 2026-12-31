"""What a run says about itself while it is on (now.json)."""

import json
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.macro import now, session
from bss.macro.now import LiveState
from bss.macro.quests import Quest, parse_objective
from bss.macro.session import past_runs


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        p = mock.patch.object(session, "RUNS_DIR", self.folder)
        p.start()
        self.addCleanup(p.stop)
        self.summary = {"field": "Rose", "result": "error", "honey_gained": 5, "readings": [(1.0, 5)]}
        self.live = LiveState(lambda: self.summary, lambda: 60.4, lambda: 3600)

    def now(self):
        self.live._write()
        return now.read()["now"]

    def until(self, true):
        end = time.monotonic() + 5
        while not true():
            self.assertLess(time.monotonic(), end, "waited too long")
            time.sleep(0.005)


class Follows(Case):
    def test_field_and_quest(self):
        def at():
            return self.now()["field"], self.now()["quest"]
        for event, info, expected in (
                ("start", {"task": "quests"}, (None, None)),
                ("quest", {"quest": "Riley Bee: Goo", "field": "Rose"}, (None, "Riley Bee: Goo")),
                ("quest", {"quest": "Riley Bee: Goo", "field": "Rose", "left": "about 12 min"},
                 (None, "Riley Bee: Goo (about 12 min left)")),
                ("quest", {"message": "quest order: Riley Bee: Goo about 12 min"},
                 (None, "Riley Bee: Goo (about 12 min left)")),
                ("quest", {"quest": "Riley Bee: Goo", "field": "Rose"}, (None, "Riley Bee: Goo")),
                ("field", {"here": "Clover"}, (None, "Riley Bee: Goo")),
                ("field", {"here": "Rose"}, ("Rose", "Riley Bee: Goo")),
                ("gathered", {"task": "gather Rose"}, (None, "Riley Bee: Goo")),
                ("start", {"task": "gather Pine Tree"}, (None, None)),
                ("round", {}, ("Pine Tree", None)),
                ("fail", {"task": "gather Pine Tree", "error": "TaskFailed: lost"}, (None, None)),
                ("turn", {"field": "Rose"}, (None, None)),
                ("gathering", {}, ("Rose", None)),
                ("broken_off", {}, (None, None))):
            self.live.event(event, info)
            self.assertEqual(at(), expected, event)
        self.assertEqual([t["text"] for t in self.now()["trouble"]], ["Failed: gather Pine Tree (lost)"])
        self.live.event("fail", {"task": "quests", "error": "lost", "ways": ["route leave_cannon"]})
        self.assertEqual(self.now()["trouble"][-1]["ways"], ["route leave_cannon"])  # the last steps, to find out why

    def test_a_pause_says_why(self):
        self.live.event("paused", {"message": "still paused: a shop is open"})
        self.assertEqual(self.now()["paused_why"], "still paused: a shop is open")
        self.live.event("continued", {"paused_for": "3 s"})
        self.assertIsNone(self.now()["paused_why"])

    def test_only_the_last_troubles(self):
        for event in ("skip", "disconnected", "not_back", "shop", "needs_you", "died", "crab"):
            self.live.event(event, {"task": "x", "error": "RuntimeError: y", "message": "z *a*"})
        self.assertEqual([t["text"] for t in self.now()["trouble"]], [
            "Couldn't get back to the hive (y)", "A shop opened", "z \\*a\\*", "Died", "The Coconut Crab came"])

    def test_the_quests(self):
        self.assertIsNone(self.now()["quests"])
        self.live.quests([Quest("Riley Bee", "Goo", [parse_objective("Collect 5 Red Goo. 2/5"),
                                                     parse_objective("Collect 5 Blue Goo. Complete!")])])
        quest, = self.now()["quests"]
        self.assertEqual((quest["title"], quest["done"]), ("Riley Bee: Goo", False))
        self.assertEqual([(o["have"], o["need"], o["done"]) for o in quest["objectives"]][0], (2, 5, False))
        self.assertTrue(quest["objectives"][1]["done"])
        self.live.quests([])
        self.assertEqual(self.now()["quests"], [])

    def test_nothing_raises(self):
        self.live.event("start", None)
        self.live.quests([1])
        self.live.summary = lambda: 1 / 0
        self.live._write()
        with self.live:
            pass
        self.assertIsNone(now.read())

    def test_events_that_change_nothing(self):
        self.live.event("haste", {"stacks": 3})
        self.live.event("warn", {"message": "x"})
        self.assertFalse(self.live._changed)


class Written(Case):
    def test_from_the_start_to_the_end(self):
        with mock.patch.object(now, "EVERY_S", 0.01), self.live:
            first = now.read()
            self.assertEqual((first["honey_gained"], first["now"]["over"], first["now"]["session_s"],
                              first["now"]["total_s"]), (5, False, 60, 3600))
            self.live.event("paused", {"message": "a pause"})
            self.until(lambda: now.read()["now"]["paused_why"])
            self.summary["result"] = "stopped"
        last = now.read()
        self.assertEqual((last["now"]["over"], last["result"]), (True, "stopped"))
        self.assertEqual([p.name for p in self.folder.iterdir()], ["now.json"])
        self.assertEqual(past_runs(), (0.0, None))  # it isn't one of the runs
        self.assertFalse([t for t in threading.enumerate() if t.name == "live state"])

    def test_how_often(self):
        with mock.patch.object(now, "EVERY_S", 0.01), mock.patch.object(now, "save_run") as save, \
                mock.patch.object(now, "STILL_S", 1000), self.live:
            time.sleep(0.1)
            self.assertEqual(save.call_count, 1)  # nothing has changed
            self.live.event("honey", {})
            self.until(lambda: save.call_count == 2)
            now.STILL_S = 0.02
            self.until(lambda: save.call_count > 4)  # and in a pause it still says that it is there

    def test_damaged_files(self):
        self.assertIsNone(now.read())
        for text in ("", "[]", "{}", '{"now": 3}', '{"now": {}}', '{"now": {"at": "x"}}'):
            (self.folder / "now.json").write_text(text, encoding="utf-8")
            self.assertIsNone(now.read(), text)

    def test_it_is_written_in_one_line(self):
        """That way it is written in C; the other way takes long enough to be felt beside the keys."""
        self.live._write()
        self.assertNotIn("\n", (self.folder / "now.json").read_text(encoding="utf-8"))


class InTheRun(unittest.TestCase):
    def test_the_whole_menu_goes_there(self):
        from bss.macro import live
        from bss.macro import settings as st
        ctx = types.SimpleNamespace(state={}, live=mock.Mock(), log=mock.Mock())
        settings = {**json.loads(json.dumps(st.DEFAULTS)), "mode": "quests"}
        quests = [Quest("Riley Bee", "Goo")]
        with mock.patch("bss.macro.errands.menu_seen"):
            task = live.make_tasks(ctx, settings, None, (), {}, lambda only=None: quests)[-1]
            task.read(ctx)
            ctx.live.quests.assert_called_once_with(quests)
            task.read(ctx, "Riley Bee: Goo")
        ctx.live.quests.assert_called_once()

    def test_the_run_gives_it_everything_and_forgets_the_secrets(self):
        from bss.macro import live
        code = live.run.__wrapped__.__code__
        self.assertLessEqual({"LiveState", "ensure"}, set(code.co_names))
        from tests.test_endless import Run, Work
        run = Run("test_a_time_limit_ends_it")
        run.setUp()
        self.addCleanup(run.doCleanups)
        seen = {}

        def look(_task, ctx):
            seen.update(ctx.live.summary(), live=ctx.live)
        token = "s3cret-t0ken.abc.def"
        with mock.patch.object(live.bot, "ensure", side_effect=RuntimeError(token)) as ensure:
            run.go(Work(1000 + 600, look), bot={"on": True, "token": token, "user_id": ""})
        self.assertEqual(ensure.call_args.args[0].get("bot"), None)  # taken out after that
        self.assertIn("no commands from Discord", "".join(run.lines))
        self.assertNotIn(token, "".join(run.lines))
        written = (run.folder / "now.json").read_text(encoding="utf-8")
        self.assertNotIn(token, written)
        got = json.loads(written)
        self.assertEqual((got["now"]["over"], got["result"], got["field"]), (True, "stopped", "Sunflower"))
        self.assertIs(type(seen["live"]), LiveState)


if __name__ == "__main__":
    unittest.main()
