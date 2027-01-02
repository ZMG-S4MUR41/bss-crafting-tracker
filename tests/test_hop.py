"""Another server (hop.py): Roblox's list and log, the links, and the honey first. Nothing is opened, nothing goes out."""

import io
import json
import os
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bss.core.contracts import BrokenOff, FakeClock
from bss.macro import hop, live, webhook
from bss.macro.engine import TaskFailed
from bss.macro.tasks import HOP, GatherTask
from tests.test_tasks import HivePad
from tests.test_webhook import settings as with_webhook


def server(n):
    return f"{n:08d}-1111-2222-3333-444444444444"


def line(n, second=0, place=1537690962):
    return (f"2026-12-29T13:27:{second:02d}.546Z,234694.546875,3980,6 [FLog::Output] "
            f"! Joining game '{server(n)}' place {place} at 10.0.0.1\n")


class Wish:
    def __init__(self):
        self.on = True

    def wait(self, _seconds):
        return self.on

    def clear(self):
        self.on = False


class List(unittest.TestCase):
    def ids(self, data):
        return hop.open_servers(lambda url, timeout: io.BytesIO(json.dumps(data).encode()))

    def test_those_with_room(self):
        one = lambda n, playing=1, **more: {"id": server(n), "playing": playing, "maxPlayers": 6, "fps": 59.9, **more}
        data = [one(1), one(2, 6), one(3, 5), one(4, fps=12.0), one(5, id="x&launchData=1")]
        self.assertEqual(sorted(self.ids({"data": data})), [server(1), server(3)])

    def test_roblox_says_nothing_of_use(self):
        for data in ({}, [], {"data": None}, {"data": [{}]}, "no"):
            self.assertEqual(self.ids(data), [], data)
        self.assertEqual(hop.open_servers(mock.Mock(side_effect=OSError("429"))), [])

    def test_whether_roblox_shows_its_own_pages(self):
        home = "2026-12-29T13:30:00.250Z,63659.250000,44c0,6 [FLog::SingleSurfaceApp] returnToLuaApp: (stage:UGCGame).\n"
        start = home.replace("UGCGame", "InitializedLuaApp")
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(hop.on_own_pages(folder))  # nobody knows
            path = Path(folder) / "0.700_20261229_Player_AB_last.log"
            for text, own in ((start, True), (start + line(1), False), (start + line(1) + home, True),
                              (line(1) + home + line(2), False), (line(1) + line(2, place=920587237), True)):
                path.write_text(text, encoding="utf-8")
                self.assertEqual(hop.on_own_pages(folder), own, text)
            older = Path(folder) / "0.700_20261228_Player_CD_last.log"
            older.write_text(line(1), encoding="utf-8")
            os.utime(older, (1, 1))
            path.write_text(start, encoding="utf-8")  # only the newest counts: that is the Roblox that is open
            self.assertTrue(hop.on_own_pages(folder))
            path.write_text(start + line(1), encoding="utf-8")
            os.utime(path, (10, 10))
            opener = Path(folder) / "0.700_20261230_Player_EF_last.log"  # what opening a link leaves behind
            opener.write_text("2026-12-30T10:00:00Z,0.35,5b48,6 [FLog::RobloxStarter] Starting module\n", encoding="utf-8")
            self.assertFalse(hop.on_own_pages(folder))

    def test_the_links(self):
        with mock.patch.object(hop, "open_servers", lambda: [server(n) for n in range(1, 9)]):
            got = hop.links(server(2))
        self.assertEqual(got, [f"roblox://placeId=1537690962&gameInstanceId={server(n)}" for n in (1, 3, 4)] +
                         ["roblox://placeId=1537690962"])


class Log(unittest.TestCase):
    def test_the_last_one_of_this_game(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            self.assertIsNone(hop.last_joined(folder / "none"))
            self.assertIsNone(hop.last_joined(folder))
            for name, text, at in (("0.1_Player_A_last.log", line(1), 100),
                                   ("0.2_Player_B_last.log", line(2, 1) + "x\n" + line(3, 2) + line(4, 3, 99), 200),
                                   ("0.2_Player_C_CrashHandler_last.log", line(5), 300),
                                   ("0.2_Player_D_last.log", "nothing\n", 400)):
                (folder / name).write_text(text, encoding="utf-8")
                os.utime(folder / name, (at, at))
            self.assertEqual(hop.last_joined(folder), ("2026-12-29T13:27:02.546Z", server(3)))


class Watch(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "0.1_Player_A_last.log"
        self.path.write_text(line(1, 1), encoding="utf-8")
        self.watch = hop.ServerWatch(d.name)
        self.watch.look()
        self.watch.settled()

    def add(self, text):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(text)
        self.watch.look()

    def test_another_server_until_it_has_settled(self):
        self.add("2026-12-29T13:28:00Z,1,2,6 something else\n" * 200)
        self.watch.check()
        self.add(line(2, 5))
        self.assertRaises(hop.OtherServer, self.watch.check)
        self.assertRaises(BrokenOff, self.watch.check)
        self.watch.settled()
        self.watch.check()
        self.add("x\n")  # the same line read again is no news
        self.watch.check()

    def test_a_line_that_is_half_written(self):
        new = line(2, 5)
        self.add(new[:len(new) // 2])
        self.watch.check()
        self.add(new[len(new) // 2:])
        self.assertTrue(self.watch.moved())

    def test_an_older_log_is_no_news(self):
        (self.path.parent / "0.2_Player_B_last.log").write_text(line(7, 0), encoding="utf-8")
        for _ in range(hop.ServerWatch.LIST_EVERY):
            self.watch.look()
        self.assertFalse(self.watch.moved())

    def test_the_game_started_anew(self):
        (self.path.parent / "0.3_Player_C_last.log").write_text(line(3, 8), encoding="utf-8")
        for _ in range(hop.ServerWatch.LIST_EVERY):
            self.watch.look()
        self.assertTrue(self.watch.moved())

    def test_no_log_is_no_change(self):
        with hop.ServerWatch(self.path.parent / "none") as watch:
            watch.check()
            self.assertFalse(watch.moved())


class Join(unittest.TestCase):
    def go(self, answers, before=("t0", server(9))):
        """answers: what the log says some seconds after each link was opened; None: nothing new."""
        clock, self.opened, said, self.now = FakeClock(), [], [], before
        due = []

        def launch(link):
            self.opened.append(link)
            answer = answers[len(self.opened) - 1]
            if answer:
                due.append((clock.now() + 7, answer))

        def joined():
            while due and clock.now() >= due[0][0]:
                self.now = due.pop(0)[1]
            return self.now
        ctx = types.SimpleNamespace(state={}, log=lambda e, **i: said.append(i["message"]), controller=types.SimpleNamespace(
            clock=clock, stop=threading.Event()))
        with mock.patch.object(hop, "links", lambda here: ["a", "b", "c"]):
            return hop.join_another(ctx, launch, joined), round(clock.now()), said

    def test_the_first_link(self):
        self.assertEqual(self.go([("t1", server(1))]), (True, 7, []))
        self.assertEqual(self.opened, ["a"])

    def test_the_same_server_again_and_one_that_does_not_open(self):
        worked, seconds, said = self.go([("t1", server(9)), None, ("t2", server(3))])
        self.assertEqual((worked, seconds, self.opened), (True, 7 + 60 + 7, ["a", "b", "c"]))
        self.assertIn("same server", said[0])
        self.assertIn("didn't open", said[1])

    def test_none_opens(self):
        self.assertEqual(self.go([None] * 3)[:2], (False, 180))

    def test_without_a_log(self):
        self.assertEqual(self.go([None], before=None)[:2], (True, hop.BLIND_S))


class Honey(unittest.TestCase):
    def pad(self, **kw):
        pad = HivePad(**kw)
        pad.ctx.state["full_only"] = True
        pad.ctx.hop, self.left = Wish(), []
        pad.ctx.change_server = lambda: (self.left.append(pad.balloon), pad.ctx.hop.clear())
        return pad

    def test_only_with_the_balloon_used_up(self):
        for bag, balloon in ((2, 60), (2, 1500), (0, 40), (0, 0)):  # 1500 s: longer than one stay for it
            pad, task = self.pad(bag=bag, balloon=balloon), hop.HopTask()
            pad.ctx.state["balloon_got"] = 0.0  # the last one was just now
            self.assertTrue(task.ready(pad.ctx))
            task.run(pad.ctx)
            self.assertEqual(self.left, [0], (bag, balloon))
            self.assertTrue(pad.ctx.state["full_only"])
            self.assertFalse(task.ready(pad.ctx))

    def test_a_balloon_that_does_not_end(self):
        pad, task = self.pad(balloon=10 ** 6), hop.HopTask()
        for tries in range(3):
            self.assertTrue(task.ready(pad.ctx))
            pad.ctx.state["need_convert"], pad.making = True, False
            with self.assertRaises(TaskFailed):
                task.run(pad.ctx)
        self.assertEqual((self.left, task.ready(pad.ctx)), ([], False))  # it stays where it is, and goes on
        self.assertEqual([i for e, i in pad.said if e == "hop"][-1]["worked"], False)

    def test_no_server_opens(self):
        pad, task = self.pad(), hop.HopTask()
        pad.ctx.change_server = mock.Mock(side_effect=RuntimeError("no other server opened"))
        with self.assertRaises(RuntimeError):
            task.run(pad.ctx)
        self.assertTrue(task.ready(pad.ctx))

    def test_a_stay_ends_for_it(self):
        gather = GatherTask.__new__(GatherTask)
        ctx = types.SimpleNamespace(state={}, hop=Wish(), controller=types.SimpleNamespace(clock=FakeClock()))
        gather.lookout = types.SimpleNamespace(fact=lambda *a, **kw: None)
        gather.feed_at = gather.bag_at = gather.honey_at = None
        gather.full, gather.until_pct = 0, 99
        gather.track = types.SimpleNamespace(unseen=lambda now: 0)
        self.assertEqual(gather.told(ctx), HOP)
        ctx.hop.clear()
        self.assertIsNone(gather.told(ctx))


class Change(unittest.TestCase):
    def ctx(self):
        said = []
        return types.SimpleNamespace(state={"where": "hive"}, hop=Wish(), said=said, runner=types.SimpleNamespace(hive_slot=3),
                                     log=lambda e, **i: said.append((e, i)),
                                     controller=types.SimpleNamespace(check_stop=lambda: None))

    def test_a_hive_there(self):
        ctx = self.ctx()
        with mock.patch.object(hop, "join_another", return_value=True), mock.patch.object(live, "back_in_game") as back:
            live.change_server(ctx, "ocr", "drv")
        back.assert_called_once_with(ctx, "ocr", "drv")
        self.assertEqual((ctx.hop.on, ctx.state["away"], ctx.said), (False, True, [
            ("hop", {"worked": True, "message": "in another server", "slot": 3})]))

    def test_none(self):
        ctx = self.ctx()
        with mock.patch.object(hop, "join_another", return_value=False), mock.patch.object(live, "back_in_game") as back, \
                self.assertRaises(RuntimeError):
            live.change_server(ctx, "ocr", "drv")
        back.assert_not_called()
        self.assertTrue(ctx.hop.on and ctx.state["away"])  # whoever brings it back looks where it is


class Told(unittest.TestCase):
    def test_discord(self):
        n = webhook.Notifier(with_webhook(), log=lambda *a, **i: None)
        put = []
        n._put = lambda message, **_kw: put.append(message["title"])
        for info in ({"message": "first the honey"}, {"worked": True, "message": "x"}, {"worked": False, "message": "y"}):
            n.event("hop", info)
        self.assertEqual(put, ["In another server", "Still in the same server"])


if __name__ == "__main__":
    unittest.main()
