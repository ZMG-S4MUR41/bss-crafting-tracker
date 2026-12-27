"""Honey per hour for a macro run: which readings count, the rate, and the saved summary."""
import json
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import FakeClock
from bss.core.vision import _NUMBER, _int
from bss.macro.live import run_summary, summary_text
from bss.macro.session import (MOST_READINGS, DayTimes, HoneyMeter, Tally, Uptime, UptimeShown, believable, newest_run,
                               past_runs, read_honey, save_run, short, uptime)


class Believable(unittest.TestCase):
    def test_first_reading_and_small_rises_count(self):
        self.assertTrue(believable(None, 4_300_000_000_000))
        self.assertTrue(believable(4_300_000_000_000, 4_300_000_000_000))
        self.assertTrue(believable(4_300_000_000_000, 4_310_000_000_000))

    def test_drops_and_extra_digits_are_misreads(self):
        last = 4_300_000_000_000
        self.assertFalse(believable(last, 430_000_000_000))      # a digit dropped
        self.assertFalse(believable(last, 43_000_000_000_000))   # a digit doubled
        self.assertFalse(believable(last, None))
        self.assertFalse(believable(None, 0))


class Meter(unittest.TestCase):
    def test_rate_from_good_readings_only(self):
        m = HoneyMeter()
        m.add(0, 1_000_000_000)
        m.add(600, 10_000_000)          # misread: ignored
        m.add(1800, 1_500_000_000)
        self.assertEqual(m.gained, 500_000_000)
        self.assertEqual(m.rate, 1_000_000_000)  # 0.5B in half an hour
        self.assertEqual(m.ignored, 1)
        self.assertEqual(m.summary()["honey_per_hour"], 1_000_000_000)

    def test_one_reading_has_no_rate(self):
        m = HoneyMeter()
        m.add(0, 5_000_000)
        self.assertEqual((m.gained, m.seconds, m.rate), (0, 0, 0))

    def test_days_of_readings(self):
        m = HoneyMeter()
        for i in range(5000):
            self.assertTrue(m.add(i * 600, 10 ** 12 + i * 10 ** 9))
        self.assertLessEqual(len(m.readings), MOST_READINGS)
        self.assertEqual((m.gained, m.seconds), (4999 * 10 ** 9, 4999 * 600))
        self.assertEqual((m.readings[0], m.readings[-1][1]), ((0, 10 ** 12), 10 ** 12 + 4999 * 10 ** 9))
        self.assertEqual(m.readings, sorted(m.readings))
        self.assertEqual([t for t, _v in m.readings[-400:]], [i * 600 for i in range(4600, 5000)])  # for the chart

    def feed(self, *values):
        m = HoneyMeter()
        kept = [m.add(600 * i, v) for i, v in enumerate(values)]
        return m, kept

    def test_a_misread_that_was_believed_does_not_stop_the_count_for_good(self):
        m, kept = self.feed(1000e9, 1010e9, 1400e9, 1020e9, 1030e9, 1040e9, 1050e9)
        self.assertEqual(kept, [True, True, True, False, False, True, True])
        self.assertEqual((m.gained, m.seconds, m.ignored), (50e9, 3600, 2))

    def test_the_first_reading_was_wrong(self):
        for wrong in (100e9, 9000e9):
            m, _kept = self.feed(wrong, 1000e9, 1010e9, 1020e9, 1030e9)
            self.assertEqual((m.gained, m.seconds), (10e9, 600), wrong)

    def test_honey_spent_in_a_pause(self):
        m, _kept = self.feed(1000e9, 1010e9, 1020e9, 500e9, 501e9, 502e9, 512e9)
        self.assertEqual(m.gained, 20e9 + 10e9)

    def test_misreads_that_do_not_agree(self):
        m, _kept = self.feed(1000e9, 1010e9, 101e9, 9e9, 5000e9, 102e9, 1e9, 1020e9)
        self.assertEqual((m.gained, m.ignored), (20e9, 5))

    def test_read_takes_the_middle_of_three(self):
        reads = iter([4_349_063_705_146, 434_906_370_514, 4_349_063_705_146])
        waits = []
        self.assertEqual(read_honey(lambda: next(reads), waits.append), 4_349_063_705_146)
        self.assertEqual(waits, [0.3, 0.3])
        self.assertIsNone(read_honey(lambda: None, lambda s: None))


class Summary(unittest.TestCase):
    def test_summary_counts_events_and_saves(self):
        ctx = types.SimpleNamespace(result="stopped", events=Tally())
        for thing in ((1, "gathered", {}), (2, "converted", {}), (3, "home", {"how": "wf_sunflower"}),
                      (4, "gathered", {}), (5, "home", {"how": "reset"}), (6, "converted", {}),
                      (7, "balloon", {"seconds": 80.0, "how": "banner"})):
            ctx.events.add(*thing)
        m = HoneyMeter()
        m.add(0, 2_000_000_000_000)
        m.add(3600, 2_008_000_000_000)
        s = run_summary(ctx, m, "Sunflower", 3700)
        self.assertEqual(s["events"]["gathered"], 2)
        self.assertEqual((s["events"]["home_reset"], s["events"]["balloon"]), (1, 1))
        text = summary_text(s)
        self.assertIn("2 gather cycles", text)
        self.assertIn("8.00B per hour", text)
        with tempfile.TemporaryDirectory() as d:
            saved = json.loads(save_run(s, d).read_text(encoding="utf-8"))
        self.assertEqual(saved["honey_per_hour"], 8_000_000_000)

    def test_a_tally_keeps_counts_and_the_last_few(self):
        t = Tally(last=3)
        for i in range(1000):
            t.add(i, "round", {"n": i})
        self.assertEqual((t.counts, [when for when, _e, _i in t.last]), ({"round": 1000}, [997, 998, 999]))

    def test_saved_again_under_the_same_name(self):
        with tempfile.TemporaryDirectory() as d:
            for minutes in (5, 10):
                save_run({"minutes": minutes}, d, "run_1.json")
            self.assertEqual([p.name for p in Path(d).iterdir()], ["run_1.json"])
            self.assertEqual(past_runs(d), (600, 600))
            with mock.patch("os.replace", side_effect=[PermissionError, PermissionError, None]) as put, \
                    mock.patch("time.sleep"):
                save_run({"minutes": 15}, d, "run_1.json")  # somebody was reading it
            self.assertEqual(put.call_count, 3)

    def test_a_save_that_breaks_off_leaves_the_last_one(self):
        with tempfile.TemporaryDirectory() as d:
            save_run({"minutes": 5}, d, "run_1.json")
            with mock.patch("os.replace", side_effect=OSError), self.assertRaises(OSError):
                save_run({"minutes": 10}, d, "run_1.json")
            self.assertEqual(past_runs(d), (300, 300))

    def test_short(self):
        self.assertEqual(short(8_000_000_000), "8.00B")
        self.assertEqual(short(950), "950")
        self.assertEqual(short(999_996_000_000), "1.00T")


class TimesOfDay(unittest.TestCase):
    def test_a_pause(self):
        times = DayTimes(5000.0)
        for t, unix in ((0.2, 5000.3), (100, 5100.4), (100, 5150), (100, 5200), (101, 5201), (90, 5300), (200, 5300.5)):
            times.look(t, unix)  # two things are logged while it stands still, and one comes late from another thread
        self.assertEqual(times.marks, [[0.0, 5000.0], [100, 5200]])
        times.look(201, 5000)  # the computer's clock was put back
        self.assertEqual(times.marks[2:], [[201, 5000]])

    def test_the_last_runs_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(newest_run(d))
            self.assertIsNone(newest_run(Path(d) / "none"))
            save_run({"minutes": 5}, d, "run_20260101_000000.json")
            path = save_run({"minutes": 6}, d, "run_20260102_000000.json")
            self.assertEqual(newest_run(d), ({"minutes": 6}, path.stat().st_mtime))
            for text in ("{oops", "[]", ""):
                path.write_text(text, encoding="utf-8")
                self.assertIsNone(newest_run(d))


class Uptimes(unittest.TestCase):
    def test_in_words(self):
        self.assertEqual([uptime(60 * m) for m in (0, 12, 60, 252, 1440, 3 * 1440 + 252)],
                         ["0m", "12m", "1h 0m", "4h 12m", "1d 0h 0m", "3d 4h 12m"])
        self.assertEqual([uptime(s) for s in (59, 119.9, -1, 60 * 0.1 * 10 * 36)], ["0m", "1m", "0m", "36m"])

    def test_all_runs_so_far(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(past_runs(d), (0, None))
            self.assertEqual(past_runs(Path(d) / "none"), (0, None))
            for i, text in enumerate(('{"minutes": 10.5}', '{"minutes": 60}', "{oops", "[]", "{}", '{"minutes": "x"}',
                                      '{"minutes": NaN}', '{"minutes": -5}', '{"minutes": null}')):
                (Path(d) / f"run_{i}.json").write_text(text, encoding="utf-8")
            (Path(d) / "run_1.new").write_text('{"minutes": 60}', encoding="utf-8")
            self.assertEqual(past_runs(d), (4230, 3600))

    def test_said_and_saved_now_and_then(self):
        clock, said, saved = FakeClock(500), [], []
        up = Uptime(clock.now, lambda e, **i: said.append((round(clock.now()) - 500, i["total"], i["session"])),
                    lambda: saved.append(round(clock.now()) - 500), before=26 * 3600)
        up.say()
        for _ in range(130):
            clock.sleep(10)
            up.look()
        self.assertEqual(said, [(0, "1d 2h 0m", "0m"), (600, "1d 2h 10m", "10m"), (1200, "1d 2h 20m", "20m")])
        self.assertEqual(saved, [300, 600, 900, 1200])
        for _ in range(50):
            up.look()  # the run's clock stands still: it is paused
        self.assertEqual((len(said), len(saved)), (3, 4))

    def test_saved_when_there_is_something_new(self):
        clock, save = FakeClock(500), mock.Mock()
        up = Uptime(clock.now, lambda e, **i: None, save)
        up.look()
        save.assert_not_called()
        up.due()
        up.look()  # at once, in a pause too
        up.look()
        save.assert_called_once()
        clock.sleep(299)
        up.look()
        save.assert_called_once()
        clock.sleep(1)
        up.look()
        self.assertEqual(save.call_count, 2)
        with mock.patch("threading.Thread"), Uptime(clock.now, lambda e, **i: None, save) as up:
            up.look()  # the run has a file from the start
        self.assertEqual(save.call_count, 3)

    def test_a_save_that_fails_is_not_the_end_of_it(self):
        clock, said = FakeClock(), []
        up = Uptime(clock.now, lambda e, **i: said.append(e), mock.Mock(side_effect=OSError("disk full")))
        up._over = mock.Mock(**{"wait.side_effect": lambda s: clock.sleep(400) or clock.now() > 2000})
        up._loop()
        self.assertEqual((up.save.call_count, len(said)), (5, 2))

    def test_the_thread(self):
        said = []
        with Uptime(time.perf_counter, lambda e, **i: said.append(i)) as up:
            self.assertEqual(said, [{"total": "0m", "session": "0m"}])
            self.assertTrue(up._thread.is_alive())
        self.assertFalse(up._thread.is_alive())


class Shown(unittest.TestCase):
    """What the tracker makes of the run's lines."""

    def setUp(self):
        self.clock = FakeClock(100)
        self.up = UptimeShown(self.clock.now)

    def shows(self):
        return [None if s is None else uptime(s) for s in self.up.read()]

    def test_a_run_from_start_to_end(self):
        self.assertEqual(self.shows(), [None, None])
        self.up.found(7200, 600)
        self.clock.sleep(9999)
        self.assertEqual(self.shows(), ["2h 0m", "10m"])  # nothing runs
        self.up.begin()
        self.assertEqual(self.shows(), ["2h 0m", "0m"])
        self.clock.sleep(180)
        self.assertEqual(self.shows(), ["2h 3m", "3m"])
        self.assertTrue(self.up.heard("    180.0s  uptime    total=1d 2h 36m, session=1h 24m"))
        self.assertEqual(self.shows(), ["1d 2h 36m", "1h 24m"])
        for line in ("    180.0s  start     task=uptime", "uptime", "Run saved to x"):
            self.assertFalse(self.up.heard(line), line)
        self.up.found(1, 1)  # read from the files meanwhile, with this run's own among them
        self.clock.sleep(60)
        self.assertEqual(self.shows(), ["1d 2h 37m", "1h 25m"])
        self.up.end()
        self.clock.sleep(600)
        self.assertEqual(self.shows(), ["1d 2h 37m", "1h 25m"])
        self.up.begin()
        self.assertEqual(self.shows(), ["1d 2h 37m", "0m"])

    def test_it_can_stand_still(self):
        self.up.found(0, None)
        self.up.begin()
        self.clock.sleep(120)
        self.up.stand_still()
        self.clock.sleep(600)
        self.assertEqual(self.shows(), ["2m", "2m"])
        self.up.stand_still(False)
        self.clock.sleep(60)
        self.assertEqual(self.shows(), ["3m", "3m"])

    def test_the_files_are_read_after_the_start(self):
        self.up.begin()
        self.clock.sleep(60)
        self.assertEqual(self.shows(), [None, "1m"])
        self.up.found(3600, 60)
        self.clock.sleep(60)
        self.assertEqual(self.shows(), ["1h 2m", "2m"])


class CounterNumber(unittest.TestCase):
    def test_commas_read_as_other_marks(self):
        for text in ("4,349,063,705,146", "4;349'063`705,146", "4349063705146"):
            self.assertEqual(max((_int(m) for m in _NUMBER.findall(text))), 4_349_063_705_146, text)


if __name__ == "__main__":
    unittest.main()
