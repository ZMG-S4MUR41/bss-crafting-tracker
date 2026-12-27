"""Discord messages: what is said and when, and the sending, against a small server on this computer. Nothing here
goes to Discord: `local` turns the address into the test server's after the notifier has checked it."""

import contextlib
import io
import json
import re
import threading
import time
import traceback
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from bss.core.contracts import FakeClock, Frame, StopRequested
from bss.core.png import decode_png
from bss.macro import chart, webhook
from bss.macro import settings as macro_settings
from bss.macro.webhook import GREEN, HONEY, RED, Notifier, check_address, check_ping, cut, embed, plain, png

TOKEN = "s3cret-T0ken_" + "x" * 50
ADDRESS = f"https://discord.com/api/webhooks/123456789012345678/{TOKEN}"
ME = "987654321098765432"


def settings(**hook):
    s = json.loads(json.dumps(macro_settings.DEFAULTS))
    s["webhook"].update({"on": True, "url": ADDRESS, **hook})
    s["webhook"]["groups"] = {g: True for g in webhook.GROUPS} | hook.get("groups", {})
    return s


def only(*groups):
    return {g: g in groups for g in webhook.GROUPS}


class Address(unittest.TestCase):
    def test_good_ones(self):
        for host in ("discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"):
            for api in ("/api/", "/api/v10/"):
                self.assertEqual(check_address(f" https://{host}{api}webhooks/123456789012345678/{TOKEN}\n"),
                                 f"https://{host}/api/webhooks/123456789012345678/{TOKEN}")
        self.assertEqual(check_address(ADDRESS + "?wait=true"), ADDRESS)
        self.assertEqual(check_address(ADDRESS + "?wait=true&thread_id=123456789"), ADDRESS + "?thread_id=123456789")
        self.assertEqual(check_address(ADDRESS + "?thread_id=1%26x"), ADDRESS)

    def test_bad_ones_and_never_repeats_them(self):
        path = f"/api/webhooks/123456789012345678/{TOKEN}"
        for bad in ("", None, "hello", "http://discord.com" + path, "https://evil.com" + path,
                    "https://discord.com.evil.com" + path, "https://evildiscord.com" + path,
                    "https://discord.com@evil.com" + path, "https://me:pw@discord.com" + path,
                    "https://discord.com:8443" + path, ADDRESS + "#x", ADDRESS + "/slack", ADDRESS + "/../x",
                    "https://discord.com/api/webhooks/123456789012345678/", "https://discord.com/api/webhooks/abc/" + TOKEN,
                    "https://discord.com/channels/123456789/123456789", "https://media.discord.com" + path,
                    ADDRESS + "\nHost: x", ADDRESS.replace("1", "\u0661", 1)):
            with self.subTest(bad), self.assertRaises(ValueError) as e:
                check_address(bad)
            self.assertNotIn(TOKEN, str(e.exception))

    def test_user_id(self):
        self.assertEqual((check_ping(f" {ME} "), check_ping(""), check_ping(None)), (ME, "", ""))
        for bad in ("bee", "123", f"<@{ME}>", ME + "0" * 10):
            with self.assertRaises(ValueError):
                check_ping(bad)


class Words(unittest.TestCase):
    def test_text_from_the_game_stays_text(self):
        self.assertEqual(plain("**Rose** <@1> @everyone\n[x](https://a.b)"),
                         r"\*\*Rose\*\* \<\@1\> \@everyone \[x\](https\://a.b)")
        self.assertEqual(plain("Brown Bear: Mush-Clove (3:59)"), "Brown Bear: Mush-Clove (3:59)")
        self.assertEqual(plain("# big"), r"\# big")

    def test_no_windows_name(self):
        home = str(Path.home())
        for path in (home, home.replace("\\", "/"), home.replace("\\", "\\\\"), home.upper()):
            self.assertEqual(plain(f"no file '{path}/x.json'"), "no file '\u2026/x.json'")

    def test_limits(self):
        self.assertEqual(cut("abc", 3), "abc")
        self.assertEqual(cut(r"ab\*c", 4), "ab\u2026")  # not half of an escaped star
        e = embed("t" * 999, "d" * 9999, fields=[("n" * 999, "v" * 9999)] * 3)
        self.assertEqual((len(e["title"]), len(e["fields"][0]["name"]), len(e["fields"][0]["value"])), (256, 256, 1024))
        self.assertLessEqual(webhook.size(e), 6000)
        self.assertEqual(len(embed("t", "d" * 9999)["description"]), 4096)


class Picture(unittest.TestCase):
    def test_png_is_smaller_and_right(self):
        w, h = 2000, 1000
        row = b"".join(bytes((x % 251, x // 251, 7, 0)) for x in range(w))
        back = decode_png(png(Frame(w, h, row * h)))
        self.assertEqual((back.width, back.height), (1000, 500))
        self.assertEqual([back.pixel(x, 499) for x in (0, 300, 999)], [(7, 2 * x // 251, 2 * x % 251) for x in (0, 300, 999)])
        small = Frame(3, 2, bytes(range(24)))
        self.assertEqual(decode_png(png(small)).pixel(2, 1), small.pixel(2, 1))


class Said(unittest.TestCase):
    """What the events of a run become. The thread isn't started, so the messages wait to be looked at."""

    def notifier(self, minutes=60, **hook):
        self.clock = FakeClock()
        s = settings(**hook)
        s["minutes"] = minutes
        return Notifier(s, now=self.clock.now)

    def said(self, n):
        out = [(m[0]["title"], m[0].get("description", "")) for m in n._waiting]
        n._waiting.clear()
        return out

    def test_off_says_nothing(self):
        n = self.notifier(on=False)
        with n:
            n.event("shop", {})
        self.assertEqual((self.said(n), n._thread), ([], None))

    def test_what_does_not_matter(self):
        n = self.notifier()
        for event, info in (("haste", {"stacks": 3}), ("warn", {"message": "x"}), ("converted", {"seconds": 3}),
                            ("honey", {"why": "converted", "gained": "1B", "per_hour": "2B"}), ("home", {"how": "x"}),
                            ("done", {"task": "x"}), ("rejoin", {"message": "rejoin: in the game"}), ("quest", {})):
            n.event(event, info)
        self.assertEqual(self.said(n), [])

    def test_fields(self):
        n = self.notifier()
        n.event("start", {"task": "gather Rose"})
        n.event("sprinkler", {"key": "1", "placed": True})
        self.assertEqual(self.said(n), [])  # it can stand in the field next door
        n.event("field", {"here": "Rose"})
        n.event("round", {})
        n.event("gathered", {"task": "gather Rose", "reason": "bag full", "seconds": 720})
        n.event("start", {"task": "fields in turn"})
        n.event("turn", {"field": "Pine Tree", "minutes": 10})
        n.event("field", {"here": "Cactus"})  # landed next door: not there yet
        n.event("fail", {"task": "fields in turn", "error": "TaskFailed: landed in Cactus, not Pine Tree", "failures": 1})
        n.event("start", {"task": "quests"})
        n.event("quest", {"quest": "Brown Bear: Mush-Clove", "field": "Clover", "objective": "x"})
        n.event("field", {"here": "Clover"})
        n.event("gathered", {"task": "gather Clover", "reason": "time", "seconds": 20})
        self.assertEqual(self.said(n), [
            ("Arrived in Rose", ""), ("Left Rose", "After 12 minutes: bag full."),
            ("Failed: fields in turn", "landed in Cactus, not Pine Tree"),
            ("Arrived in Clover", "For the quest Brown Bear: Mush-Clove."),
            ("Left Clover", "After less than a minute: its time is up.")])
        n.event("start", {"task": "gather Stump"})
        n.event("round", {})
        n.event("fail", {"task": "gather Stump", "error": "TaskFailed: no pollen coming in", "failures": 1})
        self.assertIn(("Left Stump", "no pollen coming in."), self.said(n))

    def test_quests(self):
        n = self.notifier()
        for info in ({"done": "Bucko Bee: Bee Dance", "message": "finished"},
                     {"done": "Brown Bear: X", "message": "finished: turn it in yourself"},
                     {"needs_you": "Bucko Bee: Picnic", "objective": "Feed 5 *Treats*"},
                     {"quest": "Bucko Bee: Bee Dance", "action": "turn_in", "giver": "Bucko Bee", "colour": None}):
            n.event("quest", info)
        n.event("trip", {"action": "turn_in", "giver": "Bucko Bee", "colour": None, "worked": True})  # talked, so far
        n.event("handed_in", {"giver": "Bucko Bee", "quest": "Bee Dance"})
        n.event("quest", {"new": "Bucko Bee: Abilities"})
        for _ in range(3):
            n.event("trip", {"action": "turn_in", "giver": "Bucko Bee", "colour": None, "worked": False})
        self.assertEqual([t for t, _ in self.said(n)], [
            "Quest finished: Bucko Bee: Bee Dance", "Quest finished: Brown Bear: X", "Quest needs you: Bucko Bee: Picnic",
            "Turned in to Bucko Bee", "New quest", "Couldn't turn in to Bucko Bee"])

    def test_what_was_picked_up(self):
        feed = ["somebody123 has planted a Sprout"]
        three = {"what": "stockings", "count": 4, "of": 3, "items": "Elf Cap, Treat x2, Oil", "walks": 1, "feed": feed}
        two = {**three, "count": 2, "items": "Treat, *Oil*", "message": "warning: stockings: ..."}
        n = self.notifier()
        for event, info in (("picked_up", three), ("picked_up", {**three, "what": "lid_art", "of": None}),
                            ("picked_short", two), ("picked_short", two),
                            ("picked_short", {"what": "candles", "of": 3, "looks": 2, "message": "x"})):
            n.event(event, info)
        self.assertNotIn("somebody123", str(n._waiting))
        self.assertEqual([m[1] for m in n._waiting], [False] * 3)  # nobody is pinged
        self.assertEqual(self.said(n), [
            ("Stockings: 3 of 3", "Elf Cap, Treat x2, Oil"), ("Stockings: 2 of 3 picked up", "Treat, \\*Oil\\*"),
            ("Candles: not counted", "The game's messages about what was picked up couldn't be read.")])
        for groups, said in ((only("collected"), ["Stockings: 3 of 3"]), (only("problems"), ["Stockings: 2 of 3 picked up"]),
                             (macro_settings.DEFAULTS["webhook"]["groups"], ["Stockings: 2 of 3 picked up"])):
            n = self.notifier(groups=groups)
            n.event("picked_up", three)
            n.event("picked_short", two)
            self.assertEqual([title for title, _text in self.said(n)], said)

    def test_groups_are_kept_apart(self):
        everything = (("start", {"task": "gather Rose"}), ("round", {}), ("shop", {"message": "x"}),
                      ("quest", {"new": "Riley Bee: X"}), ("honey", {"gained": "1B", "per_hour": "2B"}))
        for group, title in (("fields", "Arrived in Rose"), ("problems", "A shop opened"), ("quests", "New quest"),
                             ("honey", "Honey so far")):
            n = self.notifier(groups=only(group))
            for event, info in everything:
                n.event(event, info)
            self.clock.sleep(1801)
            n.event("round", {})
            self.assertEqual([t for t, _ in self.said(n)], [title])

    def test_honey_every_so_many_minutes(self):
        n = self.notifier(every_minutes=30, groups=only("honey"))
        for minute in range(1, 95):
            self.clock.sleep(60)
            n.event("honey", {"why": "converted", "gained": f"{minute}B", "per_hour": "60B"})
        reports = [m[0] for m in n._waiting]
        self.assertEqual([r["fields"][0]["value"] for r in reports], ["30B", "60B", "90B"])
        self.assertEqual({f["name"] for f in reports[0]["fields"]}, {"Honey gained", "Per hour", "Total uptime",
                                                                      "This session", "Field"})

    def test_the_uptimes_in_a_report(self):
        n = self.notifier(minutes=None, every_minutes=30, groups=only("honey"))
        n.ran = mock.Mock(**{"total.return_value": 95760.0, "session.return_value": 24 * 60.0})
        self.clock.sleep(1800)
        n.event("honey", {"gained": "1B", "per_hour": "60B"})
        fields = [(f["name"], f["value"]) for f in n._waiting[0][0]["fields"]]
        self.assertEqual(fields[2:4], [("Total uptime", "1d 2h 36m"), ("This session", "24m")])

    def test_the_chart_in_a_report(self):
        began = 1_800_000_000 // 3600 * 3600
        run = {"began": began, "marks": [[0.0, began]], "readings": [[0, 10 ** 12], [1800, 10 ** 12 + 10 ** 9]],
               "honey_gained": 10 ** 9, "honey_per_hour": 2 * 10 ** 9, "measured_seconds": 1800,
               "events": {"handed_in": 2, "vicious_defeated": 3}}
        d = chart.data(run, began + 1900)
        for on, make, more, picture in ((True, lambda: d, ["1.00B", "2", "3"], True),
                                        (False, lambda: d, ["1.00B", "2", "3"], False),
                                        (True, lambda: chart.data({"began": began}, began + 60), ["not yet", "0", "0"],
                                         False),
                                        (True, mock.Mock(side_effect=ValueError), [], False), (True, None, [], False)):
            n = self.notifier(every_minutes=30, groups=only("honey"), chart=on)
            n.chart = make
            self.clock.sleep(1800)
            n.event("honey", {"gained": "1B", "per_hour": "2B"})
            (message, _ping, brings, _at), = n._waiting
            self.assertEqual(callable(brings), picture)
            self.assertEqual([f["value"].split(" (")[0] for f in message["fields"][5:]], more)
            self.assertEqual(message["fields"][0], {"name": "Honey gained", "value": "1B", "inline": True})
        self.assertEqual(self.notifier().charts, True)  # it is on until it is switched off

    def test_what_it_remembers_does_not_grow(self):
        n = self.notifier(groups=only("problems"))
        for i in range(1000):
            n.event("fail", {"task": f"gather {'x' * i}", "error": "lost"})
            self.clock.sleep(1)
        self.assertLessEqual(len(n._told), min(n.MOST_TOLD, 500))
        n._waiting.clear()
        n.event("fail", {"task": f"gather {'x' * 999}", "error": "lost"})
        self.assertEqual(self.said(n), [])  # the latest are still known

    def test_honey_that_could_not_be_read_is_old(self):
        n = self.notifier(every_minutes=30, groups=only("honey"))
        n.event("honey", {"gained": "1B", "per_hour": "2B", "kept": True})
        for _ in range(3):
            self.clock.sleep(601)
            n.event("honey", {"honey": "unread", "gained": "1B", "per_hour": "2B", "kept": False})
        self.assertEqual(self.said(n), [("Honey so far", "Counted 30 minutes ago.")])

    def test_a_repeated_problem_is_folded(self):
        n = self.notifier(ping_id=ME)
        for i in range(5):
            n.event("fail", {"task": "gather Rose", "error": f"TaskFailed: bag stopped at {i}.5%", "failures": 1})
            self.clock.sleep(60)
        n.event("fail", {"task": "gather Rose", "error": "RouteFailed: lost", "failures": 6})  # another one
        self.assertEqual(self.said(n), [("Failed: gather Rose", "bag stopped at 0.5%"),
                                        ("Failed: gather Rose", "lost\n6 times in a row.")])
        self.clock.sleep(600)
        n.event("fail", {"task": "gather Rose", "error": "TaskFailed: bag stopped at 9%", "failures": 1})
        (_t, text), = self.said(n)
        self.assertIn("4 more like this", text)

    def test_disconnected_and_back(self):
        n = self.notifier()
        n.event("fail", {"task": "gather Rose", "error": "TaskFailed: disconnected", "failures": 1})
        n.event("disconnected", {})
        self.clock.sleep(130)
        n.event("rejoin", {"message": "rejoin: clicked Reconnect"})
        n.event("rejoin", {"message": "rejoin: in the game"})
        self.assertEqual([(m[0]["title"], m[0]["color"], m[1]) for m in n._waiting],
                         [("Disconnected", RED, True), ("Back in the game", GREEN, False)])
        self.assertEqual(self.said(n)[1][1], "After 2 minutes.")

    def test_who_reads_disconnected_also_reads_back_in_the_game(self):
        n = self.notifier()
        titles = []
        for lost, back in ((0, 120), (630, 700), (800, 900)):  # the last loss is too soon after the one before
            for at, event, info in ((lost, "disconnected", {}), (back, "rejoin", {"message": "rejoin: in the game"})):
                self.clock.sleep(at - self.clock.now())
                n.event(event, info)
                titles.append([t for t, _ in self.said(n)])
        self.assertEqual(titles, [["Disconnected"], ["Back in the game"]] * 2 + [[], []])

    def test_a_problem_that_goes_on_all_night(self):
        """A task that rests ten minutes after every failure."""
        n, at = self.notifier(minutes=780, groups=only("problems")), []
        for _ in range(70):
            n.event("fail", {"task": "gather Rose", "error": "TaskFailed: lost", "failures": 9})
            at += [round(self.clock.now() / 60)] * len(self.said(n))
            self.clock.sleep(660)
        self.assertEqual(at[:5], [0, 11, 33, 77, 143])
        self.assertLess(len(at), 16)
        self.clock.sleep(3 * 3600)  # over, and later once more
        for _ in range(3):
            n.event("fail", {"task": "gather Rose", "error": "TaskFailed: lost", "failures": 1})
            self.clock.sleep(601)
        self.assertEqual(len(self.said(n)), 2)

    def test_hours_without_a_connection_are_two_messages(self):
        n = self.notifier(minutes=780)
        n.event("disconnected", {})
        for i in range(1, 60):
            self.clock.sleep(480)
            n.event("not_back", {"error": "RuntimeError: couldn't get back into the game", "failures": i, "again_in": 300})
        self.assertEqual([(m[0]["title"], m[1]) for m in n._waiting],
                         [("Disconnected", True), ("Can't get back to the hive", True)])
        self.assertTrue(self.said(n)[1][1].startswith("couldn't get back into the game\n"))
        n.event("rejoin", {"message": "rejoin: in the game"})
        n.event("back", {"failures": 59})
        self.assertEqual([t for t, _ in self.said(n)], ["Back in the game", "Honey so far", "Back at the hive"])
        n.event("not_back", {"error": "TaskFailed: lost", "failures": 1})
        n.event("back", {"failures": 1})
        self.assertEqual(self.said(n), [])

    def test_on_its_pad_without_a_word_of_the_rejoin(self):
        """The honey count couldn't be read, so the rejoin gave up on a game that was there."""
        n = self.notifier(minutes=780)
        n.event("disconnected", {})
        n.event("not_back", {"error": "RuntimeError: couldn't get back into the game", "failures": 1, "again_in": 60})
        n.event("back", {"failures": 1})
        self.assertEqual([t for t, _ in self.said(n)], ["Disconnected", "Back at the hive"])
        self.clock.sleep(3600)
        n.event("round", {})
        self.assertEqual([t for t, _ in self.said(n)], ["Honey so far"])

    def test_lost_again_before_it_was_back(self):
        n = self.notifier()
        for event, info in (("disconnected", {}), ("disconnected", {}), ("rejoin", {"message": "rejoin: in the game"})):
            n.event(event, info)
            self.clock.sleep(120)
        self.assertEqual(self.said(n)[1:], [("Back in the game", "After 4 minutes.")])

    def test_off_the_field_once_in_ten_minutes(self):
        n = self.notifier()
        n.event("start", {"task": "gather Rose"})
        n.event("round", {})
        for _ in range(20):  # 20 minutes of it
            n.event("off_field", {"by": 3.6, "how": "seen"})
            self.clock.sleep(30)
            n.event("back_on_field", {})
            self.clock.sleep(30)
        _arrived, first, back, second, _back = self.said(n)
        self.assertEqual((first, back), (("Walked off Rose", "About 4 tiles outside. It is walking back."),
                                         ("Back on Rose", "")))
        self.assertIn("9 more like this", second[1])

    def test_a_pause_is_no_news(self):
        """The player is there. Only the field it was said to be in isn't true any more."""
        n = self.notifier()
        n.event("start", {"task": "gather Rose"})
        n.event("field", {"here": "Rose"})
        self.said(n)
        n.event("paused", {"message": "x"})
        n.event("continued", {"paused_for": "5 s"})
        self.assertEqual(self.said(n), [])
        n.event("broken_off", {"task": "gather Rose", "why": "you moved"})
        self.assertEqual([t for t, _d in self.said(n)], ["Left Rose"])
        n.event("broken_off", {"task": "between tasks", "why": "you moved"})
        self.assertEqual(self.said(n), [])

    def test_the_coconut_crab(self):
        n = self.notifier(groups=only("problems", "fields"), ping_id=ME)
        n.event("start", {"task": "gather Coconut"})
        n.event("round", {})
        n.event("crab", {"field": "Coconut", "sign": "its tag", "hours": 2, "message": "the Coconut Crab is here: leaving"})
        self.assertIsNone(n.here)  # for the next message about the honey
        came, ping = n._waiting[-1][:2]
        self.assertEqual((came["color"], ping), (HONEY, False))  # the macro deals with it by itself
        there, left = ("Arrived in Coconut", ""), ("Left Coconut", "The Coconut Crab came.")
        self.assertEqual(self.said(n), [there, left, (
            "The Coconut Crab came", "The macro leaves the Coconut field and stays away from it for 2 hours.")])
        n = self.notifier(groups=only("fields", "quests", "honey", "run"))
        n.event("start", {"task": "gather Coconut"})
        n.event("crab", {"field": "Coconut", "hours": 2})  # before the first round: nothing said that it was there
        self.assertEqual(self.said(n), [])
        n.event("start", {"task": "gather Coconut"})
        n.event("round", {})
        n.event("crab", {"field": "Coconut", "hours": 2})
        self.assertEqual(self.said(n), [there, left])

    def test_the_vicious_bee(self):
        def told(groups, **info):
            n = self.notifier(groups=groups)
            n.event("vicious", {"field": "Rose", "seconds": 240, "gifted": False, **info})
            return self.said(n)
        self.assertEqual([title for title, _text in told(only("quests"), result="defeated")],
                         ["Vicious Bee defeated in Rose"])
        self.assertEqual([title for title, _text in told(only("quests"), result="defeated", gifted=True)],
                         ["Gifted Vicious Bee defeated in Rose"])
        self.assertEqual([title for title, _text in told(only("quests"), result="timeout")],
                         ["Gave up on the Vicious Bee in Rose"])
        for result in ("nothing", "taken", "left", "elsewhere", "died"):
            self.assertEqual(told(only("quests"), result=result), [], result)
        self.assertEqual(told(only("run"), result="defeated"), [])

    def test_events_never_raise(self):
        n = self.notifier()
        for name in [m[4:] for m in dir(n) if m.startswith("_on_")]:
            for info in ({}, {"task": None, "seconds": "x", "gained": 1, "quest": 5, "field": 3}, None):
                n.event(name, info)

    def test_how_it_ended(self):
        def end(error=None, minutes=60.0, events=(), result="stopped", measured=1800, end_after=60, **hook):
            n = self.notifier(end_after, **hook)
            n.ran = mock.Mock(**{"total.return_value": 52 * 3600, "session.return_value": 3600})
            for event, info in events:
                n.event(event, info)
            n._waiting.clear()
            n.summary = {"minutes": minutes, "result": result, "measured_seconds": measured, "honey_gained": 5e9,
                         "honey_per_hour": 1e10, "events": {"gathered": 4, "converted": 3, "home_reset": 1, "fail": 2}}
            n.__exit__(type(error), error, None)
            return n._waiting[0] if n._waiting else None
        message, ping, picture, _at = end()
        self.assertEqual((message["title"], message["color"], ping, picture), ("The macro is done", GREEN, False, True))
        self.assertEqual({f["name"]: f["value"] for f in message["fields"]},
                         {"Total uptime": "2d 4h 0m", "This session": "1h 0m", "Honey gained": "5.00B",
                          "Per hour": "10.00B", "Gathers": "4",
                          "Converts": "3", "Resets": "1", "Failed tasks": "2"})
        self.assertEqual([f["name"] for f in message["fields"]][:2], ["Total uptime", "This session"])
        self.assertIn("You stopped it", end(minutes=12)[0]["description"])
        message = end(minutes=9000.0, end_after=None)[0]  # with no time limit
        self.assertEqual((message["title"], "You stopped it" in message["description"]), ("The macro stopped", True))
        self.assertIn("A shop opened", end(minutes=12, events=[("shop", {})])[0]["description"])
        self.assertIn("amulet", end(minutes=12, events=[("needs_you", {"message": "amulet"})])[0]["description"])
        self.assertIn("failed too often", end(minutes=12, result="no tasks")[0]["description"])
        self.assertIn("not measured", str(end(measured=0)[0]["fields"]))
        for stopped in (StopRequested(), KeyboardInterrupt()):
            self.assertEqual(end(stopped, minutes=1)[0]["title"], "The macro stopped")
        message, ping, _p, _at = end(RuntimeError("couldn't get back into the game"), result="error")
        self.assertEqual((message["title"], message["color"], ping), ("The macro ended with an error", RED, True))
        self.assertIn("couldn't get back into the game", message["description"])
        self.assertIsNone(end(groups=only("problems")))
        self.assertIsNotNone(end(RuntimeError("x"), groups=only("problems")))

    def test_what_it_is_going_to_do(self):
        s = settings()
        self.assertEqual(webhook.about(s), "Gathers in Sunflower. Runs until you stop it.")
        s.update(rotation=["Rose", "Clover", "Pepper"], minutes=90)
        s["dispensers"].update(ant_pass=True, wealth_clock=True)
        self.assertEqual(webhook.about(s), "Gathers in Rose, Clover and Pepper, in turn. Collects from these when they are "
                                           "ready: ant pass, wealth clock. Stops after 90 minutes.")
        s.update(mode="quests", auto_quests=["Bucko Bee"])
        self.assertIn("Works on quests, and gathers in Sunflower in between.", webhook.about(s))
        self.assertIn("Turns quests in for Bucko Bee.", webhook.about(s))
        s["beesmas"].update(quests=True, lid_art=True)
        self.assertIn("Works on quests, those of Beesmas too, and gathers", webhook.about(s))
        self.assertIn("ready: ant pass, wealth clock, lid art.", webhook.about(s))
        self.assertNotIn("Vicious", webhook.about(s))
        s["vicious"]["on"] = True
        self.assertIn("Hunts the Vicious Bee at night.", webhook.about(s))
        self.assertNotIn("Memory", webhook.about(s))
        s["memory_match"]["games"]["normal"] = True
        self.assertIn("Plays Memory Match, and pays for it: ", webhook.about(s))

    def test_a_bad_address_is_said_but_not_shown(self):
        log = []
        n = Notifier(settings(url=ADDRESS.replace("https", "http"), ping_id="bee"), log=lambda e, **i: log.append(str(i)))
        with n:
            n.event("shop", {})
        self.assertEqual((n._thread, len(log)), (None, 2))
        self.assertNotIn(TOKEN, "".join(log))


class Server(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"] or 0))
        self.server.got.append((self.path, {**self.headers, ":method": self.command}, body))
        status, headers, answer = self.server.answers.pop(0) if self.server.answers else (204, {}, b"")
        if status == "hang":
            self.server.go_on.wait(10)
            status = 204
        self.send_response(status)
        for k, v in {**headers, "Content-Length": len(answer)}.items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(answer)

    do_GET = do_PUT = do_PATCH = do_POST

    def log_message(self, *_):
        pass


class Sending(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.server.daemon_threads = True
        self.server.got, self.server.answers, self.server.go_on = [], [], threading.Event()
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.go_on.set)
        quick = mock.patch.object(webhook, "WAITS", (0.01, 0.01))
        quick.start()
        self.addCleanup(quick.stop)
        self.log = []

    def local(self, url, body, headers, timeout):
        self.assertTrue(url.startswith(ADDRESS), "sent somewhere else")
        return webhook.post(url.replace("https://discord.com", self.base), body, headers, timeout)

    def notifier(self, frame=None, send=None, **hook):
        return Notifier(settings(**{"groups": only("problems"), **hook}), frame=frame, send=send or self.local,
                        log=lambda event, **info: self.log.append(f"{event} {info}"))

    def sent(self):
        """The messages the server got."""
        return [json.loads(body) for _p, _h, body in self.server.got]

    def until(self, what):
        end = time.time() + 5
        while not what() and time.time() < end:
            time.sleep(0.01)
        self.assertTrue(what())

    def test_a_whole_run(self):
        with self.notifier(groups={}, ping_id=ME) as n:
            self.until(lambda: self.server.got)
            n.event("shop", {"message": "a shop opened ('@everyone')"})
        messages = self.sent()
        embeds = [e for m in messages for e in m["embeds"]]
        self.assertEqual([e["title"] for e in embeds], ["Macro started", "A shop opened", "The macro stopped"])
        self.assertEqual(messages[0]["allowed_mentions"], {"parse": []})
        self.assertNotIn("content", messages[0])
        self.assertEqual((messages[1]["content"], messages[1]["allowed_mentions"]),
                         (f"<@{ME}>", {"parse": [], "users": [ME]}))
        path, headers, _body = self.server.got[0]
        self.assertEqual(path, ADDRESS.removeprefix("https://discord.com") + "?wait=true")
        self.assertEqual((headers["User-Agent"], headers["Content-Type"]), (webhook.USER_AGENT, "application/json"))
        self.assertEqual(self.log, [])

    def test_other_methods(self):
        """The Discord bot's requests go the same way."""
        for method, body in (("GET", None), ("PUT", b"[]"), ("PATCH", b"{}")):
            self.server.answers = [(200, {}, b'{"id": 1}')]
            status, _headers, answer = webhook.post(self.base + "/x", body, {"Content-Type": "application/json"}, 5,
                                                    method)
            self.assertEqual((status, answer), (200, b'{"id": 1}'))
            self.assertEqual((self.server.got[-1][1][":method"], self.server.got[-1][2]), (method, body or b""))

    def test_a_crash_still_says_how_it_ended(self):
        with self.assertRaisesRegex(RuntimeError, "OCR"):
            with self.notifier(), mock.MagicMock(__enter__=mock.Mock(side_effect=RuntimeError("no OCR worker"))):
                self.fail("never gets here")
        self.assertIn("no OCR worker", self.sent()[-1]["embeds"][-1]["description"])
        self.server.got.clear()
        with self.assertRaises(StopRequested):
            with self.notifier(groups=only("run")):
                raise StopRequested()
        self.assertEqual(self.sent()[-1]["embeds"][-1]["title"], "The macro stopped")

    def test_waits_when_discord_says_so(self):
        for headers, body in (({"Retry-After": "1"}, b""), ({}, b'{"retry_after": 0.9}')):
            self.server.got.clear()
            self.server.answers = [(429, headers, body)]
            start = time.monotonic()
            with self.notifier() as n:
                n.event("shop", {})
                self.until(lambda: len(self.server.got) == 2)
                self.assertGreater(time.monotonic() - start, 0.85)
            bodies = [b for _p, _h, b in self.server.got]
            self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(self.log, [])

    def test_does_not_post_early_at_the_end(self):
        self.server.answers = [(429, {"Retry-After": "500"}, b"")]
        with self.notifier(groups=only("problems", "run")) as n:
            self.until(lambda: self.server.got)
            n.event("shop", {})
            start = time.monotonic()
        self.assertLess(time.monotonic() - start, 3)
        self.assertEqual(len(self.server.got), 1)

    def test_retry_after_nonsense(self):
        for value, seconds in (("x", 5), ("nan", 0.5), ("-3", 0.5), ("inf", 0.5), ("99999", 3600), (None, 5)):
            self.assertEqual(webhook._retry_after({"Retry-After": value}, b"[]"), seconds, value)

    def test_keeps_trying_until_discord_is_back(self):
        self.server.answers = [(502, {}, b"")] * 2
        with self.notifier() as n:
            n.event("shop", {})
            self.until(lambda: len(self.server.got) == 3)
            self.assertEqual(self.log, [])
            self.server.answers = [(500, {}, b"")] * 6
            n.event("disconnected", {})
            self.until(lambda: self.log)
            n.event("needs_you", {"message": "x"})
            self.until(lambda: len(self.server.got) >= 10)
        self.assertEqual(len(self.log), 1)  # said once
        titles = [e["title"] for m in self.sent() for e in m["embeds"]]
        self.assertEqual(titles, ["A shop opened"] * 3 + ["Disconnected"] * 7 + ["The macro needs you"])  # none lost

    def test_the_last_seconds_are_used(self):
        self.server.answers = [(500, {}, b"")]
        with mock.patch.object(webhook, "WAITS", (30,)):
            with self.notifier() as n:
                n.event("shop", {})
                self.until(lambda: self.server.got)
                start = time.monotonic()
        self.assertLess(time.monotonic() - start, 3)
        self.assertEqual(len(self.server.got), 2)

    def test_a_setup_that_fails_does_not_stop_the_run(self):
        with mock.patch.object(webhook, "opener", side_effect=OSError(ADDRESS)), self.notifier(groups={}) as n:
            n.event("shop", {})
        self.assertEqual((len(self.log), self.server.got), (1, []))
        self.assertNotIn(TOKEN, self.log[0])

    def test_a_deleted_webhook_ends_it(self):
        for status in (401, 404):
            self.server.got.clear()
            self.log.clear()
            self.server.answers = [(status, {}, b"{}")]
            n = self.notifier(groups={})
            n.log = lambda event, **info: (self.log.append(f"{event} {info}"), n.event(event, info), n.event("shop", {}))
            with n:
                self.until(lambda: self.log)
                n.event("disconnected", {})
            self.assertEqual((len(self.server.got), len(self.log)), (1, 1))
            self.assertIn("doesn't know the webhook address", self.log[0])

    def test_no_redirects(self):
        for status in (301, 302, 303, 307, 308):
            self.server.got.clear()
            self.server.answers = [(status, {"Location": self.base + "/elsewhere"}, b"")]
            with self.notifier() as n:
                n.event("shop", {})
            self.assertEqual([p for p, _h, _b in self.server.got if "elsewhere" in p], [])
            self.assertEqual(len(self.server.got), 1)

    def test_a_full_line_drops_the_oldest_and_never_waits(self):
        self.server.answers = [("hang", {}, b"")]
        with self.notifier(groups=only("quests", "run")) as n:
            self.until(lambda: self.server.got)
            start = time.monotonic()
            for i in range(webhook.WAITING + 30):
                n.event("quest", {"new": f"quest {i}"})
            self.assertLess(time.monotonic() - start, 0.5)
            self.assertEqual(len(n._waiting), webhook.WAITING)
            self.server.go_on.set()
        embeds = [e for m in self.sent() for e in m["embeds"]]
        self.assertEqual(embeds[1]["description"], "quest 31")  # one more went for the end message
        self.assertIn("couldn't be sent", embeds[-1]["description"])
        self.assertEqual(max(len(m["embeds"]) for m in self.sent()), 10)

    def test_the_end_does_not_wait_for_ever(self):
        self.server.answers = [("hang", {}, b"")]
        n = self.notifier()
        n.__enter__()
        n.event("shop", {})
        self.until(lambda: self.server.got)
        start = time.monotonic()
        n.close(0.3)
        self.assertLess(time.monotonic() - start, 1)

    def test_events_from_several_threads(self):
        with self.notifier(groups=only("quests")) as n:
            threads = [threading.Thread(target=lambda k=k: [n.event("quest", {"new": f"{k} {i}"}) for i in range(10)])
                       for k in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(sum(len(m["embeds"]) for m in self.sent()), 40)

    # -- pictures

    def form(self, body, headers):
        mark = re.search("boundary=(.+)", headers["Content-Type"])[1].encode()
        parts = body.split(b"--" + mark)
        self.assertEqual((parts[0], parts[-1]), (b"", b"--\r\n"))
        return [part.strip(b"\r\n").split(b"\r\n\r\n", 1) if i == 0 else part[2:-2].split(b"\r\n\r\n", 1)
                for i, part in enumerate(parts[1:-1])]

    def test_a_picture_with_a_problem(self):
        frame, threads = Frame(40, 30, bytes(range(240)) * 20), []

        def grab():
            threads.append(threading.current_thread().name)
            return frame
        with self.notifier(frame=grab, pictures=True, groups=only("problems", "quests")) as n:
            n.event("shop", {})
            self.until(lambda: self.server.got)
            n.event("quest", {"new": "x"})
        self.assertEqual(threads, ["discord"])  # not on the macro's own
        _path, headers, body = self.server.got[0]
        (about, message), (kind, picture) = self.form(body, headers)
        self.assertIn(b'name="payload_json"', about)
        self.assertEqual(json.loads(message)["embeds"][0]["image"], {"url": "attachment://game.png"})
        self.assertIn(b'name="files[0]"; filename="game.png"', kind)
        self.assertEqual(decode_png(picture).pixel(5, 5), frame.pixel(5, 5))
        self.assertEqual(self.server.got[1][1]["Content-Type"], "application/json")

    def test_without_the_switch_or_the_game_no_picture(self):
        grab = mock.Mock(side_effect=OSError("closed"))
        for pictures, looks in ((False, 0), (True, 1)):
            self.server.got.clear()
            with self.notifier(frame=grab, pictures=pictures) as n:
                n.event("shop", {})
            self.assertEqual(self.sent()[0]["embeds"][0]["title"], "A shop opened")
            self.assertEqual(grab.call_count, looks)

    def test_a_picture_of_its_own_goes_alone(self):
        """The chart belongs to its report, whatever else is waiting, and needs neither the game nor the switch."""
        threads = []

        def draw():
            threads.append(threading.current_thread().name)
            return Frame(2, 2, bytes(range(16)))
        n = self.notifier(frame=mock.Mock(side_effect=AssertionError), pictures=False)
        for title, picture in (("a", False), ("b", False), ("c", draw), ("d", draw), ("e", False),
                               ("f", mock.Mock(side_effect=OSError)), ("g", False)):
            n._put(embed(title), picture=picture)
        self.clock = n.now
        n.now = lambda: self.clock() + 1000  # they have waited long: the chart is as of then
        with n:
            self.until(lambda: len(self.server.got) == 6)
        sent = []
        for _path, headers, body in self.server.got:
            form = self.form(body, headers) if "boundary" in headers["Content-Type"] else None
            message = json.loads(form[0][1] if form else body)
            sent.append(("".join(e["title"] for e in message["embeds"]), form and decode_png(form[1][1]).pixel(1, 1)))
        there = (14, 13, 12)
        self.assertEqual(sent, [("ab", None), ("c", there), ("d", there), ("e", None), ("f", None), ("g", None)])
        self.assertEqual(threads, ["discord"] * 2)

    def test_a_refused_picture_goes_without(self):
        self.server.answers = [(413, {}, b"")]
        with self.notifier(frame=lambda: Frame(2, 2, bytes(16)), pictures=True) as n:
            n.event("shop", {})
        self.assertEqual(json.loads(self.server.got[1][2])["embeds"][0]["title"], "A shop opened")

    # -- the test message, and the secret

    def test_the_test_message(self):
        for answer, said in (((200, {}, b"{}"), "Sent. Check your channel."),
                             ((404, {}, b""), "doesn't know this address"), ((401, {}, b""), "doesn't know this address"),
                             ((429, {"Retry-After": "7"}, b""), "in 7 seconds"), ((503, {}, b""), "has a problem"),
                             ((400, {}, b""), "didn't accept"), ((302, {"Location": "/x"}, b""), "didn't accept")):
            self.server.answers = [answer]
            self.assertIn(said, webhook.send_test(ADDRESS, send=self.local))
        self.assertIn("Paste", webhook.send_test("", send=self.local))
        self.assertIn("number", webhook.send_test(ADDRESS, "bee", send=self.local))

    def test_no_internet(self):
        def send(url, *_):
            raise OSError(f"no route to {url}")
        said = webhook.send_test(ADDRESS, send=send)
        self.assertIn("Check your internet", said)
        self.assertNotIn(TOKEN, said)

    def test_the_address_is_never_said(self):
        out = io.StringIO()

        def send(url, *_):
            raise ValueError(f"bad: {url}")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                with self.notifier(send=send, groups={}) as n:
                    n.event("shop", {})
                    self.until(lambda: self.log)
                    raise RuntimeError("crash")
            except RuntimeError:
                traceback.print_exc()
            for status in (404, 500):
                self.server.answers = [(status, {}, b"")] * 9
                with self.notifier(groups={}) as n:
                    n.event("shop", {})
        self.assertIn("crash", out.getvalue())
        self.assertGreaterEqual(len(self.log), 2)
        for text in (out.getvalue(), repr(n), str(self.log), str(self.sent())):
            self.assertNotIn(TOKEN, text)


if __name__ == "__main__":
    unittest.main()
