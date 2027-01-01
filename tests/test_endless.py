"""A run without an end: live.run as a whole with a made-up game, time that only passes in the test, and nothing that
could press a key; and what must still be there after days."""

import contextlib
import json
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.capture import ScreenDriver
from bss.core.contracts import Controller, FakeClock, RecordingBackend, StopRequested
from bss.core.input import stay_awake
from bss.macro import errands, live, session, webhook
from bss.macro import settings as macro_settings
from bss.macro.engine import Task, TaskFailed, load_fields
from bss.macro.session import past_runs
from bss.macro.tasks import OneFieldTask
from tests.test_ocr_service import FakeProc, OcrService

DAY = 86400


def settings(**changes):
    return {**json.loads(json.dumps(macro_settings.DEFAULTS)), "hive_slot": 3, **changes}


class Work(Task):
    """Ten minutes of something. After `until` seconds it is stopped, as with the key."""

    name, priority, rest_s = "gather Sunflower", 1, 600

    def __init__(self, until, does=None):
        self.until, self.does, self.runs = until, does, 0

    def run(self, ctx):
        self.runs += 1
        ctx.controller.clock.sleep(600)
        if ctx.controller.clock.now() >= self.until:
            ctx.controller.stop.set()
        if self.does:
            self.does(self, ctx)


class Run(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.clock, self.lines, self.open = Path(folder.name), FakeClock(1000), [], True
        self.bag_first, self.menu = lambda _ctx: None, mock.MagicMock()
        (self.folder / "run_20260101_000000.json").write_text('{"minutes": 60}', encoding="utf-8")

    def go(self, task, **changes):
        """live.run without its ear for the stop key. Returns ctx."""
        stop = threading.Event()

        def controller(**_kw):
            return Controller(RecordingBackend(self.clock), self.clock, stop)
        still = lambda *_a, **_k: contextlib.nullcontext(mock.MagicMock())  # noqa: E731
        self.awake = mock.MagicMock()
        with mock.patch.multiple(
                live, ScreenDriver=mock.MagicMock(), focus_game=lambda drv: self.open, game_is_on=lambda *_a: self.open,
                make_controller=controller,
                OcrService=still, ShopGuard=still, DeathWatch=still, CrabWatch=still, high_resolution_timer=still,
                stay_awake=self.awake, Detect=mock.MagicMock(), bring_back=mock.Mock(), take_honey=mock.Mock(),
                bag_first=self.bag_first,
                wire_errands=mock.Mock(), mobs_from_before=mock.Mock(), make_tasks=lambda *_a, **_k: [task],
                run_name=lambda: "run_20260102_000000.json"), \
                mock.patch.object(session, "RUNS_DIR", self.folder), \
                mock.patch.object(live.questlog, "QuestMenu", self.menu):
            return live.run.__wrapped__(settings(**changes), stop=stop,
                                        print_fn=lambda line, flush=False: self.lines.append(line))

    def uptimes(self):
        return [line for line in self.lines if "  uptime  " in line]

    def test_a_bag_that_is_full_at_the_start_comes_first(self):
        seen = []
        self.bag_first = lambda ctx: ctx.state.update(need_convert=True)
        self.go(Work(1000 + 60, does=lambda _task, ctx: seen.append(ctx.state.get("need_convert"))))
        self.assertTrue(seen and seen[0])

    def test_the_game_is_opened_when_it_is_closed(self):
        self.open, seen = False, []
        link = "https://www.roblox.com/share?code=0123456789abcdef&type=Server"
        ctx = self.go(Work(1000 + 60, does=lambda _task, ctx: seen.append((ctx.state.get("away"), ctx.server))),
                      private_server=link)
        self.assertEqual(seen[0], (True, "roblox://navigation/share_links?code=0123456789abcdef&type=Server"))
        self.assertEqual(ctx.result, "stopped")
        self.assertIn("opening it", " ".join(self.lines))
        self.assertNotIn("0123456789abcdef", " ".join(self.lines))

    def test_it_goes_on_until_it_is_stopped(self):
        ctx = self.go(Work(1000 + 5 * DAY))
        self.assertIsNone(ctx.deadline)
        self.awake.return_value.__enter__.assert_called_once()
        self.assertEqual((ctx.result, ctx.summary["minutes"]), ("stopped", 5 * 1440))
        said = self.uptimes()
        self.assertEqual(said[0], "      0.0s  uptime    total=1h 0m, session=0m")
        self.assertEqual(said[-1], " 432000.0s  uptime    total=5d 1h 0m, session=5d 0h 0m")
        self.assertEqual(len({line.index("s  ") for line in self.lines if "s  " in line}), 1)  # the columns stay
        self.assertLessEqual(len(ctx.events.last), 200)
        self.assertEqual(past_runs(self.folder), ((60 + 5 * 1440) * 60, 5 * DAY))  # one file, and not counted twice

    def test_a_time_limit_ends_it(self):
        task = Work(10 ** 9)
        ctx = self.go(task, minutes=60)
        self.assertEqual((ctx.deadline, task.runs, ctx.result), (1000 + 3600, 6, "stopped"))

    def test_its_file_is_there_while_it_runs(self):
        """Windows restarts for an update: all but the last minutes count."""
        seen = []

        def look(task, ctx):
            ctx.uptime.look()  # what its thread does every two seconds
            seen.append(sorted(p.name for p in self.folder.glob("run_*")))
            seen.append(json.loads((self.folder / seen[-1][-1]).read_text(encoding="utf-8")))
        ctx = self.go(Work(1000 + 1800, look))
        self.assertEqual([len(names) for names in seen[::2]], [2, 2, 2])
        self.assertEqual([(s["minutes"], s["result"]) for s in seen[1::2]],
                         [(10, "running"), (20, "running"), (30, "running")])
        self.assertEqual(seen[-1]["started"], ctx.summary["started"])
        last = json.loads((self.folder / seen[-2][-1]).read_text(encoding="utf-8"))
        self.assertEqual((last["minutes"], last["result"]), (30, "stopped"))

    def test_what_the_chart_needs(self):
        """In the file, and for Discord from the run itself."""
        made = []

        def work(_task, ctx):
            ctx.log("handed_in", giver="Bucko Bee", quest="Petals")
            for result in ("defeated", "nothing"):
                ctx.log("vicious", result=result, field="Rose")
            made.append(self.notifier.call_args.kwargs["chart"]())
        with mock.patch.object(live, "Notifier") as self.notifier:
            ctx = self.go(Work(1000 + 600, work))
        self.assertEqual((made[0]["quests"], made[0]["bars"][-1]["names"], made[0]["running"]),
                         (1, ["Bucko Bee: Petals"], True))
        self.assertEqual((made[0]["vicious"], made[0]["bars"][-1]["vicious"]), (1, 1))
        saved = json.loads((self.folder / "run_20260102_000000.json").read_text(encoding="utf-8"))
        self.assertAlmostEqual(saved["began"], time.time(), delta=60)
        self.assertEqual(saved["marks"][0], [0.0, saved["began"]])
        self.assertEqual([q[1:] for q in saved["handed_in"]], [["Bucko Bee", "Petals"]])
        self.assertAlmostEqual(saved["vicious"][0], time.time(), delta=60)
        self.assertEqual(len(saved["vicious"]), 1)
        self.assertEqual(saved["events"], ctx.summary["events"])

    def test_time_that_stands_still_does_not_count(self):
        """A pause: the run's clock stops, whatever the computer's does."""
        ctx = self.go(Work(1000 + 1200), minutes=60)
        self.assertEqual(ctx.summary["minutes"], 20)
        self.assertEqual(ctx.deadline - 1000, 3600)
        started = time.mktime(time.strptime(ctx.summary["started"], "%Y-%m-%d %H:%M"))
        self.assertLess(abs(time.time() - started), 120)  # when it was, not so many minutes ago as the run has

    def test_honey_goes_by_the_runs_clock_too(self):
        ctx = types.SimpleNamespace(controller=Controller(RecordingBackend(self.clock), self.clock), log=mock.Mock(),
                                    detect=mock.Mock(**{"value.return_value": 5_000_000}))
        meter = session.HoneyMeter()
        live.take_honey(ctx, meter, self.clock.now() - 3600, "start")
        self.assertAlmostEqual(meter.readings[0][0], 3600, delta=2)

    def test_honey_read_in_the_field_before_the_last_count(self):
        ctx = types.SimpleNamespace(controller=Controller(RecordingBackend(self.clock), self.clock), log=mock.Mock())
        meter = session.HoneyMeter()
        for when, honey in ((600, 5_000_000), (550, 4_900_000), (600, 5_000_000), (900, 5_300_000)):
            live.count_honey(ctx, meter, 0, "in the field", when, honey)
        self.assertEqual(meter.readings, [(600, 5_000_000), (900, 5_300_000)])
        self.assertEqual(ctx.log.call_count, 2)

    def test_two_threads_never_write_into_one_line(self):
        text = []

        def slow(line, flush=False):
            for part in (line, "\n"):  # as print does it
                text.append(part)
                time.sleep(0.002)
        threads = [threading.Thread(target=lambda: [live.put_out(slow, "x") for _ in range(10)]) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual("".join(text), "x\n" * 30)

    def test_failures_alone_never_end_it(self):
        def fails(task, ctx):
            if not ctx.controller.stop.is_set():
                raise TaskFailed("lost")
        task = Work(1000 + 4 * 3600, fails)
        ctx = self.go(task)
        self.assertEqual(ctx.result, "stopped")
        self.assertGreater(task.runs, 10)  # after 5 of them it rests in between

    def test_the_quest_menu_cannot_be_closed_at_the_start(self):
        ctx, menu = mock.Mock(), mock.Mock()
        menu.hide.side_effect = OSError("no picture")
        live.close_menu(ctx, menu)
        self.menu.return_value.hide.side_effect = OSError("no picture")
        task = Work(1000 + 600)
        self.go(task)
        self.assertEqual(task.runs, 1)  # it came as far as that
        ctx.log.assert_called_once()
        menu.hide.side_effect = StopRequested
        self.assertRaises(StopRequested, live.close_menu, ctx, menu)

    def test_the_messages_know_the_uptimes(self):
        made = []

        class Listening(webhook.Notifier):
            def __init__(self, *args, **kw):
                super().__init__(*args, **kw)
                made.append(self)
        with mock.patch.object(live, "Notifier", Listening):
            self.go(Work(1000 + 7200))
        self.assertEqual(made[0]._uptimes(), [("Total uptime", "3h 0m"), ("This session", "2h 0m")])


class Lasting(unittest.TestCase):
    def test_every_task_is_tried_again_after_a_rest(self):
        """With one left out for good after a few failures, a run could come to stand on the pad, or end."""
        fields, names = load_fields(), live.route_names()
        every, beesmas = dict.fromkeys(errands.DISPENSERS, True), dict.fromkeys(macro_settings.DEFAULTS["beesmas"], True)
        ctx = mock.Mock(state={}, **{"errands.paces.return_value": {}})
        for changes in ({}, {"field": "Coconut"}, {"rotation": ["Sunflower", "Rose"]}, {"mode": "quests"}):
            s = settings(**changes, dispensers=every, beesmas=beesmas)
            gather = live.gather_task(s, s["field"], names, fields)
            tasks = live.make_tasks(ctx, s, gather, names, fields, lambda only=None: [])
            self.assertGreaterEqual(len(tasks), 4)
            for task in tasks:
                self.assertTrue(task.rest_s, task.name)
        self.assertTrue(OneFieldTask.rest_s)

    def test_an_ocr_worker_that_dies_comes_back(self):
        procs = []

        def start(*_a, **_k):
            procs.append(FakeProc(lambda req: {"lines": [{"text": f"worker {len(procs)}"}]}))
            return procs[-1]
        ocr = OcrService(popen=start)
        spare = live.SpareOcr(lambda: ocr)
        self.addCleanup(spare.close)
        for n in (1, 2, 3):
            self.assertEqual(spare("x.png")["lines"][0]["text"], f"worker {n}")
            procs[-1].kill()  # between two reads
        self.assertEqual(spare("x.png")["lines"][0]["text"], "worker 4")
        procs[-1].write = mock.Mock(side_effect=BrokenPipeError)  # and just as it is asked
        self.assertIsNone(spare("x.png"))
        self.assertEqual(spare("x.png")["lines"][0]["text"], "worker 5")

    def test_a_picture_that_fails_leaves_nothing_behind(self):
        """Windows gives a program 10,000 of these handles, and then it draws nothing any more."""
        for take in (lambda d: d.grab(0, 0, 4, 4), lambda d: d.grab_window(1, 4, 4)):
            drv = ScreenDriver.__new__(ScreenDriver)
            drv.u, drv.g = mock.MagicMock(), mock.MagicMock()
            with mock.patch("bss.core.capture.ctypes.create_string_buffer", side_effect=MemoryError):
                self.assertRaises(MemoryError, take, drv)
            for given_back in (drv.g.DeleteObject, drv.g.DeleteDC, drv.u.ReleaseDC):
                given_back.assert_called_once()

    def test_the_computer_stays_awake_as_long_as_it_runs(self):
        k = mock.Mock()
        with stay_awake(k):
            self.assertEqual(k.SetThreadExecutionState.call_args.args[0].value, 0x80000003)
        self.assertEqual(k.SetThreadExecutionState.call_args.args[0].value, 0x80000000)


if __name__ == "__main__":
    unittest.main()
