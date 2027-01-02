"""live.bring_back: onto the own pad again, first into the game if need be, however often it takes."""

import types
import unittest
from unittest import mock

from bss.core.contracts import Controller, FakeClock, RecordingBackend, StopRequested
from bss.core.input import FocusLost
from bss.macro import live, tasks
from bss.macro.crab import CrabWatch
from bss.macro.died import DeathWatch, Died
from bss.macro.engine import PAUSES, Engine, Task, TaskFailed
from bss.macro.hop import ServerWatch
from tests.test_whole_round import HiveRow


class Back(unittest.TestCase):
    def row(self, **kw):
        row = HiveRow(**{"way": 3, "bag": 0.0, "where": "field", **kw})
        row.minimized, row.window, row.lost_line = False, True, False
        row.drv = types.SimpleNamespace(game_frame=lambda: None, minimized=lambda: row.minimized,
                                        game_window=lambda: (1, 0, 0, 9, 9) if row.window else None)
        row.ctx.rescan_slot = lambda: live.rescan_slot(row.ctx, None, row.drv)
        row.ctx.deadline = 13 * 3600
        seen = row.value
        row.ctx.detect.value = lambda name: row.lost_line if name == "disconnected" else seen(name)
        self.joins, self.again, self.fronts, self.servers = [], [], [], []
        for name, fake in (("rejoin", self.rejoin), ("focus_game", lambda drv: self.fronts.append(row.clock.now())),
                           ("face_hives", lambda *_a, **_k: [4]), ("natro_claim", self.claim)):
            patch = mock.patch.object(live, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        self.online_at, self.game = 0, row
        return row

    def rejoin(self, _drv, _ocr, log, sleep, again, **_kw):
        """The real one's times: it gives up after three minutes."""
        self.servers.append(_kw["server"])
        self.joins.append(round(self.game.clock.now()))
        self.again.append(again)
        for _ in range(60):
            if self.game.clock.now() >= self.online_at:
                self.game.lost_line, self.game.window = False, True
                log("rejoin: in the game")
                return True
            sleep(3)
        return False

    def claim(self, *_args, **_kw):
        self.game.way = 4
        return 4

    def bring_back(self, row):
        live.bring_back(row.ctx, None, row.drv)

    def paused(self, row):
        return [(i["failures"], i["again_in"]) for e, i in row.log if e == "not_back"]

    def test_a_private_server_and_now_and_then_a_public_one(self):
        row = self.row(combs=True)
        row.ctx.server = "private"
        row.lost_line, self.online_at = True, 1800
        self.bring_back(row)
        self.assertEqual(self.servers, ["private", "private", None, "private", "private", None][:len(self.servers)])
        self.assertGreater(len(self.servers), 3)
        self.assertNotIn("private'", str([i for e, i in row.log if e == "rejoin"]))

    def test_the_game_is_opened_and_a_hive_claimed(self):
        """A run that starts without the game: state["away"] as live.run sets it."""
        row = self.row()
        row.window = False
        row.ctx.state["away"] = True
        self.bring_back(row)
        self.assertEqual((len(self.joins), row.ctx.runner.hive_slot, row.ctx.state["away"]), (1, 4, False))
        self.assertNotIn("disconnected", [e for e, _i in row.log])

    def test_no_hive_yet_at_the_start(self):
        """The game's arrows point at free hives: one is claimed, without a walk home and without a reset."""
        row = self.row()
        row.ctx.state["slot_unknown"] = True
        with mock.patch.object(live, "walk_home") as home, mock.patch.object(live, "on_pad", lambda _c: False), \
                mock.patch.object(live, "back_in_game") as joins:
            live.go_to_hive(row.ctx, None, row.drv)
            home.assert_not_called()
            joins.assert_called_once()
            self.assertTrue(row.ctx.state["away"])

    def test_whether_the_game_is_on(self):
        frame = object()
        for window, hud, pages, on in ((None, False, False, False), (1, True, True, True), (1, False, True, False),
                                       (1, False, False, True)):
            drv = types.SimpleNamespace(game_window=lambda: window, game_frame=lambda: frame)
            with mock.patch.object(live, "in_game", lambda _o, _f: hud), mock.patch.object(live, "on_own_pages", lambda: pages):
                self.assertEqual(live.game_is_on(None, drv), on)

    def test_the_internet_is_away_for_half_an_hour(self):
        row = self.row(combs=True)
        row.lost_line, self.online_at = True, 1800
        self.bring_back(row)
        self.assertEqual(self.paused(row), [(1, 60), (2, 120), (3, 240), (4, 300), (5, 300)])
        self.assertEqual((len(self.joins), self.again), (6, [False] + [True] * 5))
        self.assertGreaterEqual(min(b - a for a, b in zip(self.joins, self.joins[1:])), 180 + 60)
        self.assertEqual([e for e, _i in row.log].count("disconnected"), 1)  # and one message to Discord
        self.assertLess(row.clock.now(), 1800 + 180)
        s = row.ctx.state
        self.assertEqual((s["where"], s["facing_unknown"], s["need_convert"], s["away"]), ("hive", False, True, False))

    def test_the_camera_cannot_be_told_after_the_hive_was_claimed(self):
        row = self.row()
        row.lost_line, row.dark_after_reset = True, False

        def look(turn, near):
            row.dark_after_reset = row.clock.now() > 2400
            return HiveRow.look(row, turn, near)
        row.ctx.hive_sight.way = look
        self.bring_back(row)
        self.assertEqual((row.blind, row.way, row.ctx.state["facing_unknown"]), (0, 0, False))
        self.assertEqual(len(self.joins), 1)  # it has its hive: only the way home is tried again
        self.assertLess(len(row.resets), 30)  # in 40 minutes; three in a row and then a pause
        self.assertEqual([p for _n, p in self.paused(row)][:4], list(PAUSES))

    def test_no_hive_in_sight_for_a_while(self):
        row = self.row(combs=True)
        row.lost_line = True
        with mock.patch.object(live, "find_slot", side_effect=[live.HiveNotFound("none")] * 7 + [4]) as find, \
                mock.patch.object(live, "on_pad", return_value=False):
            self.bring_back(row)
        self.assertEqual((find.call_count, self.paused(row), len(self.joins)), (8, [(1, 60), (2, 120)], 3))
        self.assertEqual(row.ran.count("respawn"), 2 + 1 + 2 + 1 + 1)  # and first of all, when it looked here before
        self.assertFalse(row.ctx.state["away"])

    def test_a_look_for_a_hive_that_breaks_off(self):
        """It stands somewhere along the row then. Natro's ways begin at the spawn point."""
        row, did = self.row(combs=True), []
        row.lost_line, claim, run = True, self.claim, row.ctx.runner.run
        row.x = row.pad + 20

        def breaks_off(*args, **kw):
            did.append("claim")
            if did.count("claim") == 1:
                raise OSError("no picture")
            return claim(*args, **kw)
        row.ctx.runner.run = lambda name, *a: (did.append(name), run(name, *a))
        with mock.patch.object(live, "natro_claim", breaks_off):
            self.bring_back(row)
        self.assertEqual((did[:3], len(self.paused(row))), (["claim", "respawn", "claim"], 1))
        self.assertFalse(row.ctx.state["wandered"])

    def test_a_hive_is_claimed_once(self):
        """The way from there onto its pad fails, and the pad's prompt can't be read either."""
        row, home = self.row(), []
        row.lost_line = True
        with mock.patch.object(live, "face_the_routes_way", side_effect=TaskFailed("lost")), \
                mock.patch.object(live, "on_pad", return_value=False), mock.patch.object(live, "recover", home.append):
            self.bring_back(row)
        self.assertEqual((len(self.joins), len(home), row.ctx.runner.hive_slot), (1, 1, 4))

    def test_what_it_knows_after_a_failure(self):
        row = self.row(facing_unknown=False)
        row.lost_line, self.online_at = True, 10 ** 6
        for step in (live.way_back, live.bring_back):
            row.ctx.state.update(where="hive", facing_unknown=False, need_convert=False)
            row.ctx.deadline = row.clock.now() + 200  # in the first pause
            self.assertRaises((RuntimeError, StopRequested), step, row.ctx, None, row.drv)
            s = row.ctx.state
            self.assertEqual((s["where"], s["facing_unknown"], s["need_convert"], s["away"]),
                             ("walking", True, True, True))
        row.lost_line, row.ctx.state["away"] = False, False
        row.ctx.controller.stop.clear()
        row.ctx.deadline = row.clock.now() + 30

        def breaks_off(ctx):
            ctx.state.update(where="hive", facing_unknown=False)
            raise KeyError("bag")
        with mock.patch.object(live, "recover", breaks_off):
            self.assertRaises(StopRequested, self.bring_back, row)
        self.assertEqual((row.ctx.state["where"], row.ctx.state["facing_unknown"]), ("walking", True))

    def test_minimised_before_a_try_or_during_one(self):
        for during in (False, True):
            row = self.row()
            row.minimized = not during

            def recover(ctx):
                row.minimized = True  # nothing can be read then
                raise TaskFailed("lost")
            with mock.patch.object(live, "recover", side_effect=recover) as tried:
                self.assertRaises(StopRequested, self.bring_back, row)
            self.assertEqual((tried.call_count, self.paused(row)), (during, []))

    def test_a_hive_that_was_never_claimed(self):
        """The E got lost, so resets bring it to the spawn point and to no pad."""
        row, did = self.row(), []

        def recover(ctx):
            did.append("home")
            raise TaskFailed("couldn't reset to the hive")
        with mock.patch.object(live, "recover", recover), mock.patch.object(live, "on_pad", return_value=False), \
                mock.patch.object(live, "back_in_game", side_effect=lambda *_a: did.append("claim")):
            self.bring_back(row)
        self.assertEqual(did, ["home", "home", "claim"])
        self.assertTrue(row.ctx.state["away"])  # so nobody reads of a lost connection

    def test_a_run_started_right_after_joining(self):
        """Nobody claims a hive for whoever joins by hand (2026-12-25): the first way home that fails is enough."""
        row, did = self.row(slot_unknown=True), []
        with mock.patch.object(live, "walk_home", side_effect=TaskFailed("couldn't reset to the hive")), \
                mock.patch.object(live, "on_pad", return_value=False), \
                mock.patch.object(live, "back_in_game", side_effect=lambda *_a: did.append("claim")):
            self.bring_back(row)
        self.assertEqual((did, self.paused(row)), (["claim"], []))

    def test_on_its_own_pad_after_all(self):
        row = self.row(combs=True, away=True)
        self.bring_back(row)
        self.assertEqual((self.joins, row.said("hive", "slot"), row.ctx.runner.hive_slot), ([], [4], 4))
        self.assertFalse(row.ctx.state["away"])

    def test_the_stop_key_and_the_runs_end_during_a_pause(self):
        for how in ("stop", "end", "minimised"):
            row = self.row()
            row.lost_line, self.online_at, at = True, 10 ** 6, 200  # in the first pause
            real = row.clock.sleep

            def sleep(s):
                real(s)
                if row.clock.now() >= at:
                    if how == "stop":
                        row.ctx.controller.stop.set()
                    row.minimized = how == "minimised"
            row.clock.sleep = sleep
            if how == "end":
                row.ctx.deadline = at
            self.assertRaises(StopRequested, self.bring_back, row)
            self.assertAlmostEqual(row.clock.now(), at, delta=1.1)

    def test_the_runs_end_while_it_waits_for_the_game(self):
        row = self.row()
        row.lost_line, self.online_at, row.ctx.deadline = True, 10 ** 6, 100
        self.assertRaises(StopRequested, self.bring_back, row)
        self.assertAlmostEqual(row.clock.now(), 100, delta=0.1)
        self.assertTrue(row.ctx.controller.stop.is_set())  # so the engine ends too

    def test_a_click_into_another_window(self):
        """Ends the run in a pause as well, but not while the game isn't back: then nothing is in front of anything."""
        for lost in (False, True):
            row = self.row()
            row.dark_after_reset = False
            row.lost_line, self.online_at = lost, 1000

            def check():
                if self.paused(row) and row.clock.now() < 900:
                    raise FocusLost("game window is not in front")
            row.check = check
            if lost:
                with mock.patch.object(live, "find_slot", side_effect=lambda *_a, **_k: 4):
                    self.bring_back(row)
            else:
                self.assertRaises(StopRequested, self.bring_back, row)
                self.assertEqual(len(self.paused(row)), 1)

    def test_a_game_that_does_not_come_to_the_front(self):
        row = self.row(combs=True)
        row.lost_line = True

        def check():
            if len(self.fronts) < 3:
                raise FocusLost("game window is not in front")
        row.check = check
        self.bring_back(row)
        self.assertEqual(len(self.paused(row)), 2)
        self.assertIn("didn't put it in front", row.said("not_back", "error")[0])

    def test_a_death_during_a_pause(self):
        row, deaths = self.row(), [Died("the character died")]

        def interrupt():
            if self.paused(row) and deaths:
                raise deaths.pop()
        row.ctx.controller.interrupt = interrupt
        with mock.patch.object(live, "recover", side_effect=[TaskFailed("lost"), None]):
            self.bring_back(row)
        self.assertLess(row.clock.now(), 3)

    def test_a_fault_in_the_macro_is_said_with_its_place(self):
        row = self.row()
        with mock.patch.object(live, "recover", side_effect=[KeyError("bag"), None]):
            self.bring_back(row)
        self.assertRegex(row.said("not_back", "error")[0], r"^KeyError: 'bag' \(\w+\.py, line \d+\)$")
        self.assertEqual(row.said("back", "failures"), [1])

    def test_the_run_goes_on_after_it(self):
        """Through the engine, as in a run: the task that lost the connection is started again."""
        row, runs = self.row(combs=True), []

        class Work(Task):
            def run(self, ctx):
                runs.append(round(ctx.controller.clock.now()))
                if len(runs) == 1:
                    row.lost_line = True
                    raise TaskFailed("disconnected")
        self.online_at = 900
        engine = Engine(row.ctx, [Work()], recover=lambda ctx: live.bring_back(ctx, None, row.drv), log=row.ctx.log)
        self.assertEqual(engine.run(max_tasks=2), "max tasks")
        self.assertGreater(runs[1], 900)

    def test_the_game_goes_to_another_server_during_a_task(self):
        """2027-01-02: no message, no failure of the task's; it claims a hive at once instead of resetting."""
        for on_pad in (False, True):  # True: a friend's server, where it has a hive
            with self.subTest(on_pad=on_pad), mock.patch.object(live, "on_pad", lambda _ctx: on_pad):
                self.change_during_a_task(on_pad)

    def change_during_a_task(self, on_pad):
        row, runs = self.row(combs=True), []
        servers = ServerWatch("none")
        servers.last = servers.known = ("t1", "a")
        live.wire_watches(row.ctx, DeathWatch(None, now=row.clock.now), CrabWatch(None, now=row.clock.now), None, servers=servers)
        row.ctx.state["memory_open"] = {"game": "mega"}

        class Work(Task):
            def run(self, ctx):
                runs.append(round(ctx.controller.clock.now()))
                if len(runs) == 1:
                    servers.last = ("t2", "b")
                    ctx.controller.wait(600)
        engine = Engine(row.ctx, [Work()], recover=lambda ctx: live.bring_back(ctx, None, row.drv), log=row.ctx.log)
        self.assertEqual(engine.run(max_tasks=2), "max tasks")
        events = [e for e, _i in row.log]
        self.assertEqual((events.count("broken_off"), events.count("fail"), events.count("not_back"), row.resets), (1, 0, 0, []))
        self.assertEqual((len(self.joins), row.ctx.runner.hive_slot, row.ctx.state["away"]), (0 if on_pad else 1, 4, False))
        self.assertIsNone(row.ctx.state["memory_open"])
        self.assertLess(runs[1], 60)
        self.assertFalse(servers.moved())

    def test_the_run_uses_it(self):
        self.assertIn("bring_back", live.run.__wrapped__.__code__.co_names)  # which itself needs the game

    def test_a_way_home_that_fails_is_said(self):
        row = self.row()
        with mock.patch.object(tasks, "walk_home", side_effect=TaskFailed("lost")):
            self.assertRaises(TaskFailed, tasks.recover, row.ctx)


class BagFirst(unittest.TestCase):
    """A run that starts with pollen in the bag makes honey before it goes anywhere."""

    def test_what_the_bag_says(self):
        for looks, first in (({"backpack_pct": 217.0}, True), ({"backpack_pct": 12.0}, True),
                             ({"backpack_pct": 3.0}, False), ({}, True), ({"backpack_empty": True}, False),
                             ({"hive_banner": True, "backpack_pct": 50.0}, False)):
            ctx = types.SimpleNamespace(state={}, detect=types.SimpleNamespace(value=looks.get), controller=mock.Mock())
            live.bag_first(ctx)
            self.assertEqual(bool(ctx.state.get("need_convert")), first, looks)

    def ctx(self, value):
        clock, said = FakeClock(), []
        ctx = types.SimpleNamespace(state={"where": "hive"}, detect=types.SimpleNamespace(value=value), said=said,
                                    controller=Controller(RecordingBackend(clock), clock),
                                    log=lambda event, **info: said.append((event, clock.now())))
        return ctx

    def test_an_error_in_the_look_does_not_end_the_run(self):
        """The run has no task yet, and nothing around it that goes on after a failure."""
        for error in (Died("the character died"), OSError("no picture")):
            ctx = self.ctx(mock.Mock(side_effect=error))
            live.bag_first(ctx)
            self.assertTrue(ctx.state["need_convert"])
        self.assertRaises(StopRequested, live.bag_first, self.ctx(mock.Mock(side_effect=StopRequested)))

    def begun(self, bag):
        """A run that starts with `bag` percent, in which E does nothing. Its gathering fills the bag."""
        ctx, went = self.ctx({"hive_prompt": True, "backpack_pct": bag}.get), []

        class Out(Task):
            def ready(self, ctx):
                return not ctx.state.get("need_convert")

            def run(self, ctx):
                went.append(ctx.controller.clock.now())
                ctx.state["need_convert"] = True
        live.bag_first(ctx)
        engine = Engine(ctx, [tasks.ConvertTask(), Out()], log=ctx.log)
        ctx.controller.interrupt = lambda: ctx.controller.clock.now() > 3600 and ctx.controller.stop.set()
        self.assertEqual(engine.run(), "stopped")
        return ctx, went

    def test_honey_that_cannot_be_made_does_not_keep_it_from_starting(self):
        """It stood on the pad for ever, five minutes between two tries, without having done anything."""
        for bag, by in ((60.0, 120), (217.0, 600)):
            ctx, went = self.begun(bag)
            self.assertEqual(len(went), 1)  # after that it is as ever: first the honey
            self.assertLess(went[0], by)
            self.assertEqual([t for e, t in ctx.said if e == "fail"][:3][-1], went[0])
            self.assertTrue(ctx.state["need_convert"])

    def test_once_it_worked_it_is_over(self):
        ctx = self.ctx({"hive_prompt": True, "backpack_empty": True}.get)
        ctx.state.update(need_convert=True, bag_first=1)
        tasks.ConvertTask().run(ctx)
        ctx.detect.value, ctx.state["need_convert"] = {"hive_prompt": True, "backpack_pct": 60.0}.get, True
        self.assertRaises(TaskFailed, tasks.ConvertTask().run, ctx)
        self.assertTrue(ctx.state["need_convert"])


class Output(unittest.TestCase):
    def test_a_sign_the_output_does_not_know(self):
        got = []

        def show(line, flush):
            line.encode("cp1252")
            got.append(line)
        live.put_out(show, "read: \u0416 \u2713")
        self.assertEqual(got, ["'read: \\u0416 \\u2713'"])


if __name__ == "__main__":
    unittest.main()
