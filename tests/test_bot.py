"""The Discord bot with a made-up Discord, clock, game and macro. Nothing here goes to the network, starts a program or
touches a real run."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

from bss.core.contracts import Frame
from bss.core.png import decode_png
from bss.core.websocket import Closed
from bss.macro import bot, now, pausing, session, stopping, webhook
from bss.macro import settings as macro_settings

TOKEN = "MTIz.s3cret.t0ken-of_the-bot"
WORD = "interaction-s3cret"  # the token of a command
ME, OTHER, APP = "111111111111111111", "222222222222222222", "333333333333333333"
URL = "wss://gateway.discord.gg"
MINE = "wss://gateway-us-east1-b.discord.gg"


class Token(unittest.TestCase):
    def test_good_ones(self):
        for text in (TOKEN, f" {TOKEN}\n", f"Bot {TOKEN}"):
            self.assertEqual(bot.check_token(text), TOKEN)

    def test_bad_ones_are_never_repeated(self):
        for text in (None, "", "  ", "s3cret", "s3cret.b", "s3cret.b.c.d", "s3cret.b.c d", "s3cret.b.\u00e4",
                     "s3cret.b." + "c" * 200,
                     "https://discord.com/api/webhooks/1/s3cret"):
            with self.assertRaises(ValueError) as e:
                bot.check_token(text)
            self.assertNotIn("s3cret", str(e.exception))


class Requests(unittest.TestCase):
    def test_what_is_sent(self):
        asked = []

        def send(url, body, headers, timeout, method):
            asked.append((method, url, body, headers))
            return 200, {}, b'{"id": "1"}'
        self.assertEqual(bot.api("GET", "/users/@me", token=TOKEN, send=send), (200, {"id": "1"}, 0))
        self.assertEqual(bot.api("PUT", "/x", [1], send=send)[0], 200)
        (method, url, body, headers), (_m, _u, put, plain) = asked
        self.assertEqual((method, url, body), ("GET", "https://discord.com/api/v10/users/@me", None))
        self.assertEqual(headers["Authorization"], f"Bot {TOKEN}")
        self.assertRegex(headers["User-Agent"], r"^DiscordBot \(\S+, [\d.]+\)$")
        self.assertNotIn("Content-Type", headers)
        self.assertEqual((put, plain["Content-Type"], "Authorization" in plain), (b"[1]", "application/json", False))

    def test_what_goes_wrong(self):
        def send(status, headers, answer):
            return lambda *_a: (status, headers, answer)
        self.assertEqual(bot.api("GET", "/", send=mock.Mock(side_effect=OSError(TOKEN))), (0, None, 0))
        self.assertEqual(bot.api("GET", "/", send=send(429, {"Retry-After": "3"}, b'{"retry_after": 4.5}'))[2], 4.5)
        self.assertEqual(bot.api("GET", "/", send=send(502, {}, b"<html>")), (502, None, 0))
        self.assertEqual(bot.api("GET", "/", send=send(204, {}, b"")), (204, None, 0))

    def test_the_test_button(self):
        app = {"id": APP}

        def said(*answers):
            answers = list(answers)
            return bot.check(TOKEN, lambda method, path, token: (self.assertEqual((method, token), ("GET", TOKEN)),
                                                                 answers.pop(0))[1])
        text, link = said((200, app, 0), (200, [], 0))
        self.assertEqual(text, "It works. Now add it to your server.")
        self.assertEqual(link, f"https://discord.com/oauth2/authorize?client_id={APP}&scope=bot+applications.commands"
                               "&permissions=0&integration_type=0")
        self.assertEqual(said((200, app, 0), (200, [{"id": "1"}], 0)), ("It works, and it is in your server.", link))
        self.assertIn("Interactions Endpoint URL", said((200, {**app, "interactions_endpoint_url": "https://x"}, 0))[0])
        for answer, word in (((401, None, 0), "doesn't accept"), ((0, None, 0), "internet connection"),
                             ((429, None, 2.5), "in 3 seconds"), ((503, None, 0), "right now"),
                             ((200, {"id": "1&x=2"}, 0), "right now"), ((200, None, 0), "right now")):
            text, link = said(answer)
            self.assertIn(word, text)
            self.assertIsNone(link)
        self.assertEqual(bot.check("", None), ("Paste the bot's token first.", None))


class Wire:
    """A connection to the made-up Discord. says: what comes, in this order: a dict, an exception, a function to call,
    or a number of seconds in which nothing does. After the last one nothing ever comes."""

    def __init__(self, case, *says):
        self.case, self.says, self.sent, self.closed = case, list(says), [], None

    def recv(self, seconds):
        self.case.assertGreater(seconds, 0)
        if self.says and isinstance(self.says[0], (int, float)):
            wait = min(seconds, self.says[0])
            self.says[0] -= wait
            if self.says[0] <= 1e-9:
                self.says.pop(0)
            self.case.time += wait
            return None
        if not self.says:
            self.case.time += seconds
            return None
        got = self.says.pop(0)
        if callable(got):
            return got()
        if isinstance(got, Exception):
            raise got
        return json.dumps(got)

    def send(self, text):
        got = json.loads(text)
        self.sent.append((self.case.time, got["op"], got["d"]))

    def close(self, code=1000):
        if self.closed is None:
            self.closed = code


HELLO = {"op": 10, "d": {"heartbeat_interval": 40_000}, "s": None, "t": None}
ACK = {"op": 11}


def ready(session="abc", url=MINE, s=1):
    return {"op": 0, "t": "READY", "s": s, "d": {"session_id": session, "resume_gateway_url": url,
                                                 "user": {"username": "Bee"}}}


class Connection(unittest.TestCase):
    def setUp(self):
        self.time, self.end, self.waits, self.said, self.urls = 1000.0, float("inf"), [], [], []
        self.limit = {"remaining": 900, "reset_after": 5_000_000}
        self.commands, self.answers = [], []

    def over(self, seconds):
        if seconds:
            self.waits.append(seconds)
            self.time += seconds
        return self.time >= self.end

    def call(self, method, path):
        self.assertEqual((method, path), ("GET", "/gateway/bot"))
        return self.answers.pop(0) if self.answers else (200, {"url": URL, "session_start_limit": self.limit}, 0)

    def go(self, *wires, seconds=None):
        """Until the last connection has ended, or for so many seconds. Each of wires: a Wire, or an exception."""
        wires = list(wires)

        def connect(url):
            if not wires:
                self.end = self.time
                raise Closed()
            self.urls.append(url)
            wire = wires.pop(0)
            if isinstance(wire, Exception):
                raise wire
            return wire
        if seconds:
            self.end = self.time + seconds
        self.gateway = bot.Gateway(TOKEN, self.commands.append, self.over, lambda state, **more: self.said.append(state),
                                   self.call, connect, lambda: self.time, lambda: 0.5)
        return self.gateway.run()

    def test_identifies_and_beats(self):
        wire = Wire(self, HELLO, ready(s=7), 20.5, ACK, 40, ACK)
        self.assertEqual(self.go(wire, seconds=70), bot.OVER)
        self.assertEqual(self.urls, [URL + "/?v=10&encoding=json"])
        at, op, d = wire.sent[0]
        self.assertEqual((at, op, d["token"], d["intents"], sorted(d["properties"])),
                         (1000, 2, TOKEN, 0, ["browser", "device", "os"]))
        self.assertEqual([(round(t), op, d) for t, op, d in wire.sent[1:]], [(1020, 1, 7), (1060, 1, 7)])
        self.assertEqual((wire.closed, self.said), (1000, ["online"]))  # so that it is offline at once

    def test_a_beat_when_discord_asks(self):
        wire = Wire(self, HELLO, ready(s=3), {"op": 1, "d": None})
        self.go(wire, seconds=5)
        self.assertEqual([(op, d) for _t, op, d in wire.sent[1:]], [(1, 3)])

    def test_no_answer_to_a_beat(self):
        first, second = Wire(self, HELLO, ready(s=4)), Wire(self, HELLO)
        self.go(first, second, seconds=70)
        self.assertEqual((first.closed, first.sent[-1][0]), (4000, 1020))
        self.assertEqual(second.sent[0][1:], (6, {"token": TOKEN, "session_id": "abc", "seq": 4}))
        self.assertEqual(self.urls[1], MINE + "/?v=10&encoding=json")

    def test_the_computer_slept(self):
        def sleeps():
            self.time += 3 * 3600
        first = Wire(self, HELLO, ready(), 5, sleeps)
        self.go(first, Wire(self, HELLO), seconds=3 * 3600 + 20)
        self.assertEqual((first.closed, [op for _t, op, _d in first.sent]), (4000, [2]))
        self.assertLess(self.waits[0], 3)

    def test_a_command(self):
        command = {"op": 0, "t": "INTERACTION_CREATE", "s": 2, "d": {"id": "9"}}
        self.go(Wire(self, HELLO, ready(), command, {"op": 0, "t": "GUILD_CREATE", "s": 3, "d": {}}), seconds=5)
        self.assertEqual((self.commands, self.gateway.seq), ([{"id": "9"}], 3))

    def test_a_command_that_cannot_be_taken(self):
        self.commands = mock.Mock(append=mock.Mock(side_effect=KeyError(WORD)))
        wire = Wire(self, HELLO, ready(), {"op": 0, "t": "INTERACTION_CREATE", "s": 2, "d": {}}, 1)
        self.go(wire, seconds=5)
        self.assertEqual(wire.closed, 1000)

    def test_after_each_way_to_end(self):
        """6: the session goes on. 2: a new one."""
        for end, op in (({"op": 7, "d": None}, 6), ({"op": 9, "d": True}, 6), ({"op": 9, "d": False}, 2),
                        (Closed(), 6), (Closed(1000), 6), (Closed(1006), 6), (Closed(4007), 2), (Closed(4009), 2),
                        *((Closed(code), 6) for code in (4000, 4001, 4002, 4003, 4005, 4008)),
                        (lambda: "no json", 6), (lambda: "[]", 6)):
            with self.subTest(str(end)):
                self.setUp()
                second = Wire(self, HELLO)
                self.go(Wire(self, HELLO, ready(), end, Closed()), second, seconds=20)
                self.assertEqual(second.sent[0][1], op)
                self.assertEqual(self.urls[1].startswith(MINE), op == 6)

    def test_for_good(self):
        for code in (4004, 4010, 4011, 4012, 4014):
            self.setUp()
            self.assertEqual(self.go(Wire(self, HELLO, Closed(code))), bot.REFUSED if code == 4004 else bot.FAILED)
            self.assertEqual((self.waits, len(self.urls)), ([], 1))
        self.answers = [(401, None, 0)]
        self.assertEqual(self.go(), bot.REFUSED)

    def test_if_it_wants_an_intent_after_all(self):
        second = Wire(self, HELLO, ready())
        self.go(Wire(self, HELLO, Closed(4013)), second, seconds=10)
        self.assertEqual((second.sent[0][1], second.sent[0][2]["intents"]), (2, 1))
        self.setUp()
        self.assertEqual(self.go(*(Wire(self, HELLO, Closed(4013)) for _ in range(2))), bot.FAILED)

    def test_a_session_that_cannot_be_taken_up_again(self):
        new = Wire(self, HELLO, ready())
        self.go(Wire(self, HELLO, ready(), Closed()), Closed(), Wire(self, HELLO, Closed(4000)), Wire(self), new,
                seconds=500)
        self.assertEqual(new.sent[0][1], 2)
        self.assertEqual([url.startswith(MINE) for url in self.urls], [False, True, True, True, False])

    def test_a_foreign_address_never_gets_the_token(self):
        for url in ("wss://evil.example/", "ws://a.discord.gg", "wss://discord.gg.evil.example", "wss://x@evil.example",
                    "wss://gateway.discord.gg:99", None, 5, "wss://[x.discord.gg"):
            self.setUp()
            second = Wire(self, HELLO)
            self.go(Wire(self, HELLO, ready(url=url), Closed()), second, seconds=10)
            self.assertEqual((self.urls[1], second.sent[0][1]), (URL + "/?v=10&encoding=json", 2), url)
            self.setUp()
            self.answers = [(200, {"url": url}, 0)]
            self.go(seconds=1)
            self.assertEqual(self.urls, [])

    def test_waits_longer_each_time(self):
        self.go(*(Closed() for _ in range(6)))
        self.assertEqual([round(w) for w in self.waits[:6]], [2, 5, 15, 40, 120, 120])
        self.assertEqual(set(self.said), {"connecting"})

    def test_only_a_long_connection_makes_the_waits_short_again(self):
        """Or a connection that ends right after its beginning would use up the day's 1000 sessions."""
        for lasts, wait in ((5, 5), (700, 2)):
            self.setUp()
            beats = [x for _ in range(20) for x in (40, ACK)]
            self.go(Wire(self, HELLO, ready(), Closed()),
                    Wire(self, HELLO, {"op": 0, "t": "RESUMED", "s": 2, "d": {}},
                         *([20.5, ACK, *beats] if lasts > 5 else [5]),
                         Closed()))
            self.assertEqual([round(w) for w in self.waits[:2]], [2, wait])

    def test_a_day_of_connections_that_end_at_once(self):
        with mock.patch.object(bot.Gateway, "_closed", lambda self, code: self.forget()):
            self.go(*(Wire(self, HELLO, Closed()) for _ in range(5000)), seconds=86400)
        self.assertLess(len(self.urls), 800)

    def test_few_sessions_left(self):
        self.limit = {"remaining": 49, "reset_after": 5_000_000}
        self.go(seconds=5100)
        self.assertEqual((self.urls, self.waits[0]), ([], 5000))

    def test_discord_cannot_be_reached_or_asks_for_a_pause(self):
        self.answers = [(0, None, 0), (429, None, 77), (500, None, 0), (200, None, 0)]
        self.go(Wire(self, HELLO, ready()), seconds=300)
        self.assertEqual([round(w) for w in self.waits[:4]], [2, 77, 15, 40])
        self.assertEqual(len(self.urls), 1)

    def test_answers_that_are_not_as_they_should_be(self):
        self.answers = [(200, x, 0) for x in ([], "x", {}, {"url": URL}, {"url": URL, "session_start_limit": None},
                                              {"url": URL, "session_start_limit": {"remaining": "x"}})]
        self.go(seconds=700)
        self.assertEqual(self.waits[5:6], [120])

    def test_no_hello(self):
        first = Wire(self)
        self.go(first, seconds=21)
        self.assertEqual((first.sent, first.closed), ([], 4000))


class Folder(unittest.TestCase):
    """Runs and state files of its own, and events with a name of their own."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.frame, self.window, self.minimised = Frame.solid(4, 4, (200, 100, 50)), (1, 0, 0, 900, 900), None
        self.front, self.idle, self.hangs = False, 10_000, False
        self.popen = mock.Mock(return_value=mock.Mock(poll=lambda: None))
        for target, new in (
                ("bss.macro.session.RUNS_DIR", self.folder), ("bss.macro.bot.STATE_FILE", self.folder / "state.json"),
                ("bss.macro.stopping.NAME", "Local\\bss_test_" + uuid.uuid4().hex),
                ("bss.macro.bot.ScreenDriver", lambda: types.SimpleNamespace(
                    game_frame=lambda: self.frame, game_window=lambda: self.window, minimized=lambda: self.minimised,
                    game_hangs=lambda: self.hangs)),
                ("bss.macro.bot.roblox_window_ok", lambda: lambda: self.front),
                ("bss.macro.pausing.untouched", lambda: self.idle), ("subprocess.Popen", self.popen)):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)

    def open(self, name=None):
        signal = stopping.Signal(name)
        self.addCleanup(signal.close)
        return signal

    def run_on(self):
        """The events of a run that is on."""
        self.stop, self.pause = self.open(), self.open(stopping.pause_name())
        self.hold, self.hop = self.open(stopping.hold_name()), self.open(stopping.hop_name())

    def say(self, over=False, result="stopped", **live):
        state = {"pid": 5, "at": time.time(), "over": over, "paused_why": None, "task": "quests", "field": "Rose",
                 "quest": "Riley Bee: Goo", "quests": None, "trouble": [], "session_s": 7200, "total_s": 90000, **live}
        session.save_run({"field": "Rose", "started": "2026-12-26 03:35", "minutes": 120.0, "result": result,
                          "events": {"handed_in": 3}, "honey_gained": 5 * 10 ** 9, "measured_seconds": 3600,
                          "honey_per_hour": 5 * 10 ** 9, "readings": [], "now": state}, name=now.NAME)


class Answers(Folder):
    """What each command says and does, without Discord."""

    def do(self, name, now=False):
        message, self.picture = self.commands.do(name, now)
        webhook.compose([message])  # it can be sent
        return "\n".join([message["title"], message.get("description", ""),
                          *(f"{f['name']}={f['value']}" for f in message.get("fields", ()))])

    def setUp(self):
        super().setUp()
        self.commands = bot.Commands(APP, ME)

    def test_every_command_without_a_run(self):
        for name, _text in bot.COMMANDS:
            if name not in ("start", "screenshot", "honey", "quests"):
                self.assertTrue(self.do(name).startswith("The macro isn't running"), name)
        self.assertIn("no run yet", self.do("honey"))
        self.assertIn("no run yet", self.do("quests"))
        self.assertIn("isn't known", self.do("sell_everything"))
        self.assertIn("isn't known", self.do("_send"))

    def test_screenshot(self):
        self.do("screenshot")
        drawn = decode_png(self.picture)
        self.assertEqual((drawn.width, drawn.height), (4, 4))
        self.frame = None
        self.assertIn("minimised or not open", self.do("screenshot"))
        self.assertIsNone(self.picture)

    def test_no_picture_of_a_frozen_game(self):
        """Windows gives none until the game answers again. Every later picture waited for that one."""
        self.hangs = True
        self.frame = property()  # it isn't asked for
        self.assertIn("isn't responding", self.do("screenshot"))
        self.hangs = False
        self.say()
        with mock.patch.object(bot, "DRAWING_S", 0.05), self.commands.drawing:  # one hangs all the same
            self.assertIn("isn't responding", self.do("screenshot"))
            self.assertIn("Honey per hour=5.00B", self.do("honey"))
            self.assertIsNone(self.picture)
        self.assertFalse(self.commands.drawing.locked())

    def test_status(self):
        self.run_on()
        self.assertIn("just starting", self.do("status"))
        self.say(trouble=[{"at": 1_700_000_000, "text": "Died"}])
        said = self.do("status")
        for part in ("The macro is running", "This session=2h 0m", "Total uptime=1d 1h 0m", "Honey gained=5.00B",
                     "Field=Rose", "Quest=Riley Bee: Goo", "<t:1700000000:t> Died"):
            self.assertIn(part, said)
        self.pause.ask()
        self.say(paused_why="a shop is open", field=None, quest=None)
        said = self.do("status")
        self.assertIn("paused\na shop is open", said)
        self.assertIn("Field=between fields", said)
        self.say(at=time.time() - 300)
        self.assertIn("5 minutes ago", self.do("status"))
        self.stop.ask()
        self.assertIn("is stopping", self.do("status"))

    def test_how_the_last_run_ended(self):
        for over, result, word in ((True, "stopped", "The last run ended <t:"), (True, "error", "with an error"),
                                   (True, "no tasks", "failed too often"), (False, "error", "broke off")):
            self.say(over=over, result=result)
            self.assertIn(word, self.do("status"))

    def chart(self, **parts):
        return mock.patch.dict(sys.modules, {"bss.macro.chart": types.SimpleNamespace(**parts)}), \
            mock.patch("bss.macro.chart", types.SimpleNamespace(**parts), create=True)

    def test_honey(self):
        """The chart may fail: then the numbers alone."""
        with mock.patch("bss.macro.chart.data", side_effect=OSError):
            self.run_on()
            self.say()
            self.assertIn("Honey so far\n\nThis session=2h 0m", self.do("honey"))
            self.assertIsNone(self.picture)

    def test_honey_with_the_real_chart(self):
        self.run_on()
        self.say(measured_seconds=3600.0, readings=[[0.0, 10 ** 9], [3600.0, 6 * 10 ** 9]], began=time.time() - 3700)
        said = self.do("honey")
        for name in ("This session", "Honey per hour", "Honey this hour", "Honey this session", "Quests turned in"):
            self.assertEqual(said.count(name + "="), 1, said)
        self.assertNotIn("Honey gained", said)
        self.assertTrue(self.picture.startswith(b"\x89PNG"))

    def test_honey_with_the_chart(self):
        asked = []

        def data(run, at):
            asked.append((run["honey_gained"], at))
            return "drawn"
        good = dict(data=data, fields=lambda d: [("This hour", d)], picture=lambda d: self.frame)
        self.run_on()
        self.say()
        first, second = self.chart(**good)
        with first, second:
            self.assertIn("This session=2h 0m\nThis hour=drawn", self.do("honey"))
            self.assertTrue(self.picture.startswith(b"\x89PNG"))
            self.say(over=True)
            self.assertIn("in the last run", self.do("honey"))
        self.assertAlmostEqual(asked[0][1], time.time(), delta=60)
        self.assertEqual(asked[1], (5 * 10 ** 9, None))
        first, second = self.chart(**{**good, "picture": mock.Mock(side_effect=OSError)})
        with first, second:
            self.assertIn("This hour=drawn", self.do("honey"))
            self.assertIsNone(self.picture)

    def test_honey_from_before_there_was_a_live_state(self):
        (self.folder / "run_20260101_000000.json").write_text(json.dumps(
            {"minutes": 60, "honey_gained": 7000, "honey_per_hour": 7000, "measured_seconds": 0}), encoding="utf-8")
        (self.folder / "run_20260102_000000.json").write_text("damaged", encoding="utf-8")
        said = self.do("honey")
        self.assertIn("in the last run", said)
        self.assertIn("This session=1h 0m\nHoney gained=not measured yet", said)

    def test_quests(self):
        self.run_on()
        self.say()
        self.assertIn("hasn't read the quest menu yet", self.do("quests"))
        self.say(quests=[{"title": "Riley Bee: Goo", "done": False, "objectives": [
            {"text": "Collect 5 Goo. 2/5", "have": 2, "need": 5, "done": False},
            {"text": "Collect 5 Red Goo.", "have": 5, "need": 5, "done": True}]},
            {"title": "Honey Hunt", "done": True, "objectives": []}])
        self.assertEqual(self.do("quests"), "Quests\n**Riley Bee: Goo**\n\u2022 Collect 5 Goo. 2/5\n\u2713 Collect 5 "
                                            "Red Goo.\n**Honey Hunt** (finished)\nTurned in=3")
        self.say(quests=[{"title": "x" * 300, "done": False, "objectives": []}] * 30)
        self.commands.do("quests")  # cut to Discord's limits
        self.assertLessEqual(webhook.size(self.commands.do("quests")[0]), webhook.ALL_TEXT)

    def test_pause(self):
        self.run_on()
        self.assertTrue(self.do("pause").startswith("Paused\n"))
        self.assertTrue(self.pause.wait(0) and self.hold.wait(0))
        self.assertIn("already", self.do("pause"))
        self.stop.ask()
        self.assertIn("is stopping", self.do("pause"))

    def quick(self, *seconds):
        """until() with waits that are short here."""
        real, most = bot.until, seconds[0] if seconds else 0.1
        p = mock.patch.object(bot, "until", lambda true, _s, every=0.005: real(true, most, every))
        p.start()
        self.addCleanup(p.stop)

    def test_resume(self):
        self.quick()
        self.run_on()
        self.assertIn("isn't paused", self.do("resume"))
        self.do("pause")
        self.say(paused_why="every key is up")
        self.assertIn("told to go on", self.do("resume"))  # it hasn't said anything yet
        self.do("pause")
        self.say(at=time.time() + 1)
        self.assertIn("It goes on", self.do("resume"))
        self.assertFalse(self.pause.wait(0) or self.hold.wait(0))
        self.do("pause")
        self.idle = 3
        self.assertIn("Somebody is using the computer", self.do("resume"))
        self.assertTrue(self.pause.wait(0) and self.hold.wait(0))
        self.assertIn("It goes on", self.do("resume", now=True))
        self.do("pause")
        self.front = True  # they are playing, then: nothing has to come to the front
        self.assertIn("It goes on", self.do("resume"))

    def test_resume_when_it_cannot_go_on(self):
        self.quick(3)
        self.run_on()
        self.do("pause")

        def run():  # looks at the game, and stays paused
            while self.pause.wait(0):
                time.sleep(0.002)
            self.pause.ask()
            self.say(paused_why="still paused: a shop is open", at=time.time() + 1)
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        said = self.do("resume")
        thread.join(5)
        self.assertEqual(said, "Still paused\nstill paused: a shop is open")

    def test_another_server(self):
        self.assertIn("/start it first", self.do("hop"))
        self.run_on()
        self.say()
        self.assertNotIn("another server", self.do("status"))
        self.assertTrue(self.do("hop").startswith("It goes to another server\nFirst it goes home"))
        self.assertTrue(self.hop.wait(0))
        self.assertIn("another server as soon as the hive balloon is used up", self.do("status"))
        self.do("pause")
        said = self.do("hop")
        self.assertTrue(said.startswith("It was told already"))
        self.assertIn("once you use /resume", said)
        self.stop.ask()
        self.assertIn("is stopping", self.do("hop"))

    def test_stop(self):
        self.quick(3)
        self.run_on()
        self.say(over=True)
        ends = threading.Thread(target=lambda: (self.stop.wait(5), self.stop.close()), daemon=True)
        ends.start()
        said = self.do("stop")
        ends.join(5)
        self.assertIn("The macro has stopped\n\nThis session=2h 0m", said)

    def loading(self, *asked, on_after=0.1):
        """/start, with these commands while the run still loads. (what /start said, what they said)"""
        self.quick(3)
        said, commands = [], self.commands

        def loads():
            until = time.monotonic() + on_after
            for name in asked:
                said.append("\n".join(filter(None, (lambda m: (m["title"], m.get("description")))(commands.do(name)[0]))))
            time.sleep(max(0, until - time.monotonic()))
            self.run_on()
            time.sleep(0.05)
            self.say(pid=6, over=self.stop.wait(0))
        self.popen.side_effect = lambda *_a, **_kw: (
            threading.Thread(target=loads, daemon=True).start(), mock.Mock(poll=lambda: None))[1]
        return self.do("start"), said

    def test_a_stop_while_it_loads(self):
        """"The macro isn't running", it said, and seconds later the macro played."""
        started, said = self.loading("stop", "pause")  # a stop stays one
        self.assertIn("It stops as soon as it has loaded", said[0])
        self.assertIn("told to stop", started)
        self.assertTrue(self.stop.wait(0))

    def test_a_pause_while_it_loads(self):
        started, said = self.loading("pause")
        self.assertIn("It pauses as soon as it has loaded", said[0])
        self.assertIn("The macro is paused", started)
        self.assertTrue(self.pause.wait(0) and self.hold.wait(0))
        self.assertFalse(self.stop.wait(0) or self.commands.loading)
        self.assertIn("It stays paused until you use /resume", self.do("status"))

    def test_a_pause_taken_back_while_it_loads(self):
        started, said = self.loading("pause", "resume")
        self.assertIn("won't pause", said[1])
        self.assertIn("The macro is running", started)
        self.assertFalse(self.pause.wait(0) or self.hold.wait(0))

    def test_an_old_wish_is_forgotten(self):
        self.loading("pause")
        for event in (self.stop, self.pause, self.hold):
            event.close()
        self.assertEqual(self.do("stop"), "The macro isn't running\n")
        self.say(over=True)
        self.assertIn("The macro is running", self.loading()[0])

    def test_the_players_pause_after_one_of_its_own(self):
        """It said still that it goes on by itself."""
        self.run_on()
        self.pause.ask()
        self.say(paused_why="covered; it goes on by itself")
        self.assertIn("goes on by itself", self.do("status"))
        self.do("pause")
        self.assertNotIn("goes on by itself", self.do("status"))

    def test_a_stop_that_takes_long(self):
        self.quick()
        self.run_on()
        self.assertIn("hasn't ended yet", self.do("stop"))
        self.assertTrue(self.stop.wait(0))

    def test_start_refuses(self):
        self.window = None
        self.assertIn("Roblox isn't open", self.do("start"))
        self.window, self.idle = (1, 0, 0, 900, 900), 3
        self.assertIn("Somebody is using the computer", self.do("start"))
        self.run_on()
        self.assertIn("is running already", self.do("start"))
        self.pause.ask()
        self.assertIn("/resume", self.do("start"))
        self.popen.assert_not_called()

    def test_start_without_a_tracker(self):
        self.quick(3)
        self.say(over=True)
        self.window, self.minimised = None, 1  # minimised: the run brings it back up
        self.idle = 3

        def started(*_a, **kw):
            self.say(pid=6)
            kw["stdout"].write(b"")
            return mock.Mock(poll=lambda: None)
        self.popen.side_effect = started
        with mock.patch.dict(os.environ, {stopping.BY_TRACKER: "1"}):
            self.assertIn("The macro is running", self.do("start", now=True))
        args, kw = self.popen.call_args
        self.assertEqual(args[0], [sys.executable, "-u", "-m", "bss.macro", "run"])
        self.assertNotIn(stopping.BY_TRACKER, kw["env"])
        self.assertEqual(Path(kw["stdout"].name), self.folder / bot.RUN_LOG)

    def test_a_run_that_takes_long_to_start(self):
        self.quick()
        self.assertIn("taking long to start", self.do("start"))

    def test_a_run_that_ends_at_once(self):
        self.quick(3)

        def started(*_a, **kw):
            kw["stdout"].write(b"Traceback\r\nRuntimeError: Roblox isn't open *really*\r\n\r\n")
            return mock.Mock(poll=lambda: 1)
        self.popen.side_effect = started
        self.assertEqual(self.do("start"),
                         "The macro didn't start\nRuntimeError: Roblox isn't open \\*really\\*")

    def test_an_open_tracker_starts_it(self):
        self.quick(3)
        self.say(over=True)
        tracker = self.open(stopping.tracker_name())
        run = threading.Thread(target=lambda: tracker.wait(5) and self.say(pid=6), daemon=True)
        run.start()
        self.assertIn("The macro is running", self.do("start"))
        run.join(5)
        self.popen.assert_not_called()

    def by_a_tracker(self, *asked, starts=True):
        """/start with an open tracker and these commands after it: (what /start said, how long it took). The tracker
        opens the run's events before its program begins, and a run that is paused or stopped by then says nothing."""
        self.quick(1)
        self.say(over=True)
        tracker, self.starts = self.open(stopping.tracker_name()), 0
        over = threading.Event()
        self.addCleanup(over.set)

        def loop():
            while not over.is_set():
                if tracker.wait(0.02):
                    tracker.clear()
                    if starts:
                        self.starts += 1
                        self.run_on()
        threading.Thread(target=loop, daemon=True).start()
        said, began = [], time.monotonic()
        thread = threading.Thread(target=lambda: said.extend((self.do("start"), time.monotonic() - began)), daemon=True)
        thread.start()
        self.assertTrue(bot.until(lambda: self.starts if starts else self.commands.loading, 3))
        for name in asked:
            self.commands.do(name)
        thread.join(10)
        return said

    def test_a_pause_while_the_trackers_run_loads(self):
        """It said "The macro didn't start", half a minute later, of a run that was on and paused."""
        said, took = self.by_a_tracker("pause")
        self.assertIn("The macro is paused", said)
        self.assertLess(took, 0.9)

    def test_a_stop_while_the_trackers_run_loads(self):
        with mock.patch.object(stopping, "LAST_S", 0):
            said, took = self.by_a_tracker("stop")
        self.assertIn("told to stop", said)
        self.assertLess(took, 0.9)

    def test_the_last_word_is_the_stop(self):
        """A second /start waited for the first, and began the macro again after the /stop."""
        with self.commands.starting:
            said = []
            thread = threading.Thread(target=lambda: said.append(self.do("start")), daemon=True)
            thread.start()
            time.sleep(0.1)
            self.do("stop")
        thread.join(5)
        self.assertIn("You used /stop after this", said[0])
        self.popen.assert_not_called()
        self.quick()
        self.assertNotIn("told to stop", self.do("start"))  # one after it counts

    def test_a_wish_does_not_wait_for_the_players_own_run(self):
        said, took = self.by_a_tracker("stop", starts=False)
        self.assertIn("The tracker didn't start it", said)
        self.assertLess(took, 1.9)  # not another wait after the first
        self.run_on()
        time.sleep(0.1)
        self.assertFalse(self.stop.wait(0))

    def test_a_tracker_that_does_not(self):
        self.quick()
        self.open(stopping.tracker_name())
        self.assertIn("The tracker didn't start it", self.do("start"))
        self.popen.assert_not_called()


class Discord:
    """In the place of api: remembers what was asked for. answers: {method: [(status, answer, wait)]}."""

    def __init__(self, **answers):
        self.asked, self.answers = [], answers

    def __call__(self, method, path, body=None, kind="application/json", token=None, timeout=10):
        self.asked.append((method, path, body, kind, token))
        ready = self.answers.get(method)
        return ready.pop(0) if ready else (200, None, 0)


def asks(name="status", who=ME, number="77", dm=False, **options):
    user = {"user": {"id": who}}
    return {"type": 2, "id": number, "token": WORD, "data": {"name": name, "options": [
        {"name": k, "type": 5, "value": v} for k, v in options.items()]}, **(user if dm else {"member": user})}


class Asked(Folder):
    """From the interaction to its answer."""

    def take(self, *asked, discord=None, owner=ME):
        self.discord = discord or Discord()
        commands = bot.Commands(APP, owner, self.discord)
        for one in asked:
            commands.take(one)
        for thread in threading.enumerate():
            if thread.name == "command":
                thread.join(5)
        return self.discord.asked

    def test_acknowledged_first_and_then_answered(self):
        for dm in (False, True):
            first, second = self.take(asks(dm=dm))
            self.assertEqual(first, ("POST", f"/interactions/77/{WORD}/callback", {"type": 5, "data": {"flags": 64}},
                                     "application/json", None))
            self.assertEqual((second[0], second[1], second[4]),
                             ("PATCH", f"/webhooks/{APP}/{WORD}/messages/@original", None))
            got = json.loads(second[2])
            self.assertEqual((got["embeds"][0]["title"], got["allowed_mentions"]),
                             ("The macro isn't running", {"parse": []}))

    def test_a_picture(self):
        _first, second = self.take(asks("screenshot"))
        self.assertTrue(second[3].startswith("multipart/form-data; boundary="))
        self.assertIn(b"attachment://game.png", second[2])
        self.assertIn(b"\x89PNG", second[2])

    def test_a_picture_that_is_refused(self):
        asked = self.take(asks("screenshot"), discord=Discord(PATCH=[(413, None, 0)]))
        self.assertEqual([a[3][:9] for a in asked], ["applicati", "multipart", "applicati"])

    def test_nobody_else(self):
        self.run_on()
        for who, owner in ((OTHER, ME), (ME, OTHER), (ME, None), (None, None)):
            asked = self.take(asks("stop", who=who), owner=owner)
            self.assertEqual([a[2] for a in asked], [{"type": 4, "data": {
                "content": "This bot only listens to its owner.", "flags": 64}}])
        self.assertFalse(self.stop.wait(0))

    def test_others_do_not_take_the_owners_place(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        done = []

        def call(method, path, body=None, *_a, **_k):
            if body["type"] == 4:
                gate.wait(5)
            else:
                done.append(1)
            return 404, None, 0
        commands = bot.Commands(APP, ME, call)
        for i in range(30):
            commands.take(asks(who=OTHER, number=str(i)))
        self.assertLessEqual(len([t for t in threading.enumerate() if t.name == "command"]), 2)
        commands.take(asks(number="99"))
        self.assertTrue(bot.until(lambda: done, 5, 0.005))

    def test_stop_gets_through_whatever_hangs(self):
        self.run_on()
        gate = threading.Event()
        self.addCleanup(gate.set)
        commands = bot.Commands(APP, ME, Discord())
        with mock.patch.object(commands, "_screenshot", lambda: gate.wait(5)):
            for i in range(bot.AT_ONCE + 3):
                commands.take(asks("screenshot", number=str(i)))
            commands.take(asks("stop", number="99"))
            self.assertTrue(self.stop.wait(3))
            began = time.monotonic()
            commands.finish(0.1)  # nor does the bot's end wait for long
            self.assertLess(time.monotonic() - began, 2)
            self.stop.close()
            gate.set()
            commands.finish()
        self.assertEqual(commands.at_work, set())

    def test_the_bot_ends_after_its_answers(self):
        """A new version of the macro, just started by it, ended it before it had said so."""
        discord, answered = Discord(GET=[(200, {"id": APP, "owner": {"id": ME}}, 0)]), []

        class Gateway:
            def __init__(self, _token, take, *_a, **_k):
                self.take = take

            def run(self):
                self.take(asks())
                return bot.OVER

        def slow(commands, *_a):
            time.sleep(0.2)
            answered.append(1)
        with mock.patch.object(bot, "Gateway", Gateway), mock.patch.object(bot.Commands, "_answer", slow):
            self.assertEqual(bot.serve({"token": TOKEN, "user_id": ""}, lambda s=0: False, mock.Mock(), call=discord), bot.OVER)
        self.assertEqual(answered, [1])

    def test_an_old_one_that_comes_again(self):
        self.run_on()
        for answer in ((404, {"code": 10062}, 0), (400, {"code": 40060}, 0)):
            for name in ("start", "stop", "pause", "screenshot"):
                self.assertEqual(len(self.take(asks(name), discord=Discord(POST=[answer]))), 1)
        self.assertFalse(self.stop.wait(0) or self.pause.wait(0))
        self.popen.assert_not_called()
        self.assertEqual(len(self.take(asks(), asks())), 2)  # the same twice

    def test_without_a_connection_only_stop_and_pause(self):
        self.run_on()
        self.pause.ask()
        self.assertEqual(len(self.take(asks("resume"), discord=Discord(POST=[(0, None, 0)]))), 1)
        self.assertTrue(self.pause.wait(0))
        self.pause.clear()
        self.take(asks("pause"), discord=Discord(POST=[(0, None, 0)]))
        self.assertTrue(self.pause.wait(0))
        with mock.patch.object(stopping, "LAST_S", 0.05):
            self.take(asks("stop"), discord=Discord(POST=[(503, None, 0)]))
        self.assertTrue(self.stop.wait(0))

    def test_an_answer_is_tried_again(self):
        with mock.patch.object(bot.time, "sleep") as sleep:
            asked = self.take(asks(), discord=Discord(PATCH=[(0, None, 0), (429, None, 9), (500, None, 0)]))
        self.assertEqual([a[0] for a in asked], ["POST", *["PATCH"] * 4])
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, 9, 15])
        with mock.patch.object(bot, "ANSWER_S", 1):
            self.assertEqual(len(self.take(asks(), discord=Discord(PATCH=[(0, None, 0)] * 9))), 2)  # not for ever

    def test_the_option(self):
        got = []
        with mock.patch.object(bot.Commands, "_start", lambda _self, now: got.append(now) or webhook.embed("x")):
            self.take(asks("start"), asks("start", number="2", now=True), asks("start", number="3", now=False))
        self.assertEqual(sorted(got), [False, False, True])

    def test_other_interactions(self):
        self.assertEqual(self.take({**asks(), "type": 3}), [])

    def test_an_error_says_what_kind_and_no_more(self):
        with mock.patch.object(bot.Commands, "_status", side_effect=KeyError("s3cret")):
            text = self.take(asks())[1][2].decode()
        self.assertIn("KeyError", text)
        self.assertNotIn("s3cret", text)

    def test_nothing_is_ever_printed(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.take(asks(), discord=mock.Mock(side_effect=OSError(WORD)))
        self.assertEqual(out.getvalue(), "")


class Listed(unittest.TestCase):
    def test_as_discord_wants_them(self):
        names = [c["name"] for c in bot.listed()]
        self.assertEqual(sorted(names), sorted(["screenshot", "status", "honey", "quests", "pause", "resume", "stop",
                                                "start", "hop"]))
        for c in bot.listed():
            self.assertRegex(c["name"], r"^[a-z_-]{1,32}$")
            self.assertEqual((c["type"], c["contexts"], c["integration_types"]), (1, [0, 1], [0]))
            for text in (c["description"], *(o["description"] for o in c["options"])):
                self.assertTrue(1 <= len(text) <= 100, text)
            self.assertEqual([(o["name"], o["type"], o["required"]) for o in c["options"]],
                             [("now", 5, False)] if c["name"] in ("start", "resume") else [])
            self.assertTrue(callable(getattr(bot.Commands, f"_{c['name']}")))

    def test_the_owner(self):
        self.assertEqual(bot.owner_of({"owner": {"id": ME}, "team": None}), ME)
        self.assertEqual(bot.owner_of({"owner": {"id": OTHER}, "team": {"owner_user_id": ME}}), ME)
        for app in ({}, {"owner": None}, {"owner": {"id": ME}, "team": {}}):
            self.assertIsNone(bot.owner_of(app))


class Program(Folder):
    APPLICATION = {"id": APP, "owner": {"id": ME}, "team": None}

    def serve(self, *answers, over=lambda _s: False, **changes):
        """serve() with what Discord answers one after the other. Returns (why it ended, what it asked for)."""
        self.asked, answers = [], list(answers)

        def call(method, path, body=None, token=None, **_kw):
            self.asked.append((method, path, body, token))
            return answers.pop(0)
        self.made = []

        def gateway(token, on_command, *_a, **_kw):
            self.made.append(on_command.__self__)
            return mock.Mock(run=lambda: bot.OVER)
        with mock.patch.object(bot, "Gateway", gateway):
            return bot.serve({"on": True, "token": TOKEN, "user_id": "", **changes}, over, bot.State(), call)

    def test_what_it_does_first(self):
        self.assertEqual(self.serve((200, self.APPLICATION, 0), (200, [], 0)), bot.OVER)
        self.assertEqual(self.asked, [("GET", "/applications/@me", None, TOKEN),
                                      ("PUT", f"/applications/{APP}/commands", bot.listed(), TOKEN)])
        self.assertEqual((self.made[0].owner, self.made[0].app_id), (ME, APP))
        self.assertEqual((bot.read_state()["app_id"], bot.read_state()["commands"]), (APP, True))

    def test_who_may_use_it(self):
        for user, owner in ((OTHER, OTHER), ("not a number", ME)):
            self.serve((200, self.APPLICATION, 0), (200, [], 0), user_id=user)
            self.assertEqual(self.made[0].owner, owner)

    def test_what_discord_may_say(self):
        waits = []
        self.assertEqual(self.serve((0, None, 0), (429, None, 30), (200, self.APPLICATION, 0), (502, None, 0),
                                    (400, None, 0), over=lambda s: waits.append(s)), bot.OVER)
        self.assertEqual((waits, bot.read_state()["commands"]), ([2, 30, 2], False))
        self.assertEqual(self.serve((401, None, 0)), bot.REFUSED)
        self.assertEqual(self.serve((403, None, 0)), bot.FAILED)
        self.assertEqual(self.serve((200, self.APPLICATION, 0), (401, None, 0)), bot.REFUSED)
        self.assertEqual(self.serve((0, None, 0), over=lambda _s: True), bot.OVER)

    def settings(self, **changes):
        return {**macro_settings.DEFAULTS, "bot": {"on": True, "token": TOKEN, "user_id": "", **changes}}

    def main(self, serve, **changes):
        with mock.patch.object(macro_settings, "load", lambda: self.settings(**changes)), \
                mock.patch.object(bot, "serve", serve):
            return bot.main()

    def test_main(self):
        seen = []

        def serve(settings, over, state):
            seen.append((stopping.run_is_on(stopping.bot_name()), bot.read_state()["state"], bot.in_words()[0]))
            state.say("online", name="Bee")
            seen.append(bot.in_words())
            self.assertTrue(bot.stop())
            return bot.OVER if over(0) else None
        self.assertEqual(self.main(serve), 0)
        self.assertEqual(seen, [(True, "connecting", "Connecting\u2026"), ("Online as Bee.", True)])
        self.assertEqual((bot.read_state()["state"], bot.in_words()), ("offline", ("It isn't running.", False)))
        self.assertFalse(bot.stop())
        self.assertEqual(self.main(mock.Mock(side_effect=AssertionError), on=False), 0)

    def test_the_settings_of_now_count(self):
        """They can change, or it can be switched off, while it waits for the one before to end."""
        order = []
        real = bot.only_one
        with mock.patch.object(bot, "only_one", lambda: (order.append("alone"), real())[1]), \
                mock.patch.object(macro_settings, "load", lambda: (order.append("read"), self.settings(on=False))[1]), \
                mock.patch.object(bot, "serve") as serve:
            self.assertEqual(bot.main(), 0)
        self.assertEqual(order, ["alone", "read"])
        serve.assert_not_called()
        self.assertFalse(stopping.run_is_on(stopping.bot_name()))

    def test_how_it_may_end(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(self.main(lambda *_a: bot.REFUSED), 1)
            self.assertIn("doesn't accept the token", bot.in_words()[0])
            self.assertEqual(self.main(mock.Mock(side_effect=RuntimeError(TOKEN))), 1)
            self.assertIn("ended with an error", bot.in_words()[0])
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn("s3cret", (self.folder / "state.json").read_text(encoding="utf-8"))
        self.assertFalse(stopping.run_is_on(stopping.bot_name()))

    def test_only_one(self):
        other = self.open(stopping.bot_name())
        with mock.patch.object(bot.time, "sleep"):
            self.assertIsNone(bot.only_one(0))
        ends = threading.Timer(0.1, other.close)
        ends.start()
        mine = bot.only_one(5)
        self.addCleanup(mine.close)
        self.assertFalse(mine.there_before or mine.wait(0))

    def test_ensure(self):
        self.assertFalse(bot.ensure(self.settings(on=False)))
        self.assertFalse(bot.ensure(self.settings(token="x")))
        self.popen.assert_not_called()
        with mock.patch.dict(os.environ, {stopping.BY_TRACKER: "1"}):
            self.assertTrue(bot.ensure(self.settings()))
        args, kw = self.popen.call_args
        self.assertEqual(args[0], [sys.executable, "-u", "-m", "bss.macro.bot"])
        self.assertNotIn(TOKEN, repr((args, kw)))
        self.assertNotIn(stopping.BY_TRACKER, kw["env"])
        self.assertTrue(kw["creationflags"] & subprocess.CREATE_NO_WINDOW)
        self.assertEqual((kw["stdin"], kw["stdout"]), (subprocess.DEVNULL, subprocess.DEVNULL))

    def test_ensure_when_it_is_there(self):
        there = self.open(stopping.bot_name())
        for state in (None, {"code": bot.code()}, {"code": "x"}):  # None: one from another folder
            if state:
                bot.STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
            self.assertTrue(bot.ensure(self.settings()))
        self.popen.assert_not_called()
        bot.STATE_FILE.write_text(json.dumps({"code": bot.code() - 1}), encoding="utf-8")
        self.assertTrue(bot.ensure(self.settings()))
        self.assertTrue(there.wait(0))  # asked to end
        self.popen.assert_called_once()
        bot.STATE_FILE.write_text(json.dumps({"code": bot.code()}), encoding="utf-8")
        self.assertTrue(bot.ensure(self.settings()))  # it is still ending: the next one waits for that
        self.assertEqual(self.popen.call_count, 2)

    def test_a_terminal_that_lets_nothing_out(self):
        self.popen.side_effect = [PermissionError(), "started"]
        self.assertEqual(bot.spawn(["x"]), "started")
        first, second = (c.kwargs["creationflags"] for c in self.popen.call_args_list)
        self.assertEqual(first & ~second, subprocess.CREATE_BREAKAWAY_FROM_JOB)

    def test_a_state_that_cannot_be_written(self):
        with mock.patch.object(bot, "STATE_FILE", self.folder / "nowhere" / "x.json"):
            bot.State().say("online")
            self.assertIsNone(bot.read_state())


class InUse(unittest.TestCase):
    def test_somebody_at_the_computer(self):
        for front, idle, used in ((False, 1, True), (True, 1, False), (False, pausing.AWAY_S, False)):
            with mock.patch.object(bot, "roblox_window_ok", lambda: lambda: front), \
                    mock.patch.object(pausing, "untouched", lambda: idle):
                self.assertIs(bot.in_use(), used)


if __name__ == "__main__":
    unittest.main()
