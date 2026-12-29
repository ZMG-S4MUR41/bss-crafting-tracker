"""Commands for the macro from Discord: /status, /pause, /screenshot and so on, through a bot that the player makes.

    python -m bss.macro.bot

It is a small program of its own without a window. The tracker and every run start it when it is switched on
(ensure), it outlives both, and it ends when it is switched off. It keeps one connection to Discord open (Gateway) and
answers so that only its owner sees it (Commands). It never presses a key, and changes nothing but whether the macro
runs or is paused, and tells it to go to another server.

The bot's token is a secret as the webhook's address is: whoever has it controls the bot. It is in the settings file
and in what is sent to Discord, and nowhere else; the same goes for the token that comes with every command. So nothing
in here passes on what an error from the network says.
"""

import functools
import json
import math
import os
import random
import re
import subprocess
import sys
import threading
import time
from collections import deque
from urllib.parse import urlsplit

from bss.core import websocket
from bss.core.capture import ScreenDriver
from bss.core.input import roblox_window_ok
from bss.core.websocket import Closed
from bss.macro import now, pausing, session, stopping, webhook
from bss.macro import settings as macro_settings
from bss.macro.session import short, uptime
from bss.macro.webhook import GREEN, HONEY, RED, cut, embed, plain
from bss.paths import HERE

STATE_FILE = HERE / "bss_bot_state.json"
RUN_LOG = "from_discord.log"  # in bss_macro_runs: what a run says that the bot started
BASE = "https://discord.com/api/v10"
USER_AGENT = "DiscordBot (https://example.com/bss-tracker, 1.0)"  # Discord wants this form
WAITS = (2, 5, 15, 40, 120)  # seconds before each new connection; then the last again. With these it can't come to 1000
STABLE_S = 600               # new sessions in a day, for which Discord would reset the token
FEW_LEFT = 50                # so many of them left: wait until Discord counts anew
MISSES = 3                   # tries to take a session up again; then a new one
HELLO_S = 20
NO_MORE = (4010, 4011, 4012, 4013, 4014)  # the connection was closed for good (4004: because of the token)
NEW_SESSION = (4007, 4009)
AT_ONCE = 8                  # commands that are worked on at the same time
PRIVATE = 64                 # the flag of an answer that only who asked can see
ANSWER_S = 120               # so long an answer is tried again
OVER, REFUSED, FAILED = "over", "refused", "failed"  # why a Gateway ended

COMMANDS = (
    ("status", "What the macro is doing right now"),
    ("screenshot", "A picture of the game"),
    ("honey", "Honey so far and per hour"),
    ("quests", "Your quests as the macro last read them"),
    ("pause", "Pause the macro until you let it go on"),
    ("resume", "Let the paused macro go on"),
    ("hop", "Go to another public server, once the Balloon Blessing is claimed"),
    ("stop", "Stop the macro"),
    ("start", "Start the macro with the settings on its page"),
)


# -- the token

def check_token(text):
    """The bot's token, or ValueError saying in plain words what is wrong (never the token itself)."""
    text = re.sub(r"^Bot\s+", "", (text or "").strip())
    if not text:
        raise ValueError("Paste the bot's token first.")
    if len(text) > 200 or not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", text, re.ASCII):
        raise ValueError("That isn't a bot's token. It has three parts with dots between them. Copy it from the Bot "
                         "page.")
    return text


# -- requests

def api(method, path, body=None, kind="application/json", token=None, timeout=10, send=webhook.post):
    """(status, what Discord answered or None, seconds to wait if it asks for that). Status 0: no answer."""
    headers = {"User-Agent": USER_AGENT}
    if body is not None:
        headers["Content-Type"] = kind
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
    if token:
        headers["Authorization"] = f"Bot {token}"
    try:
        status, got, answer = send(BASE + path, body, headers, timeout, method)
    except Exception:  # what it says can hold a secret
        return 0, None, 0
    wait = webhook._retry_after(got, answer) if status == 429 else 0
    try:
        return status, json.loads(answer), wait
    except ValueError:
        return status, None, wait


def later(status):
    """Whether the same request can work after a while."""
    return status in (0, 429) or status >= 500


def check(token, call=api):
    """For the Discord tab: (what is up with this token, as a sentence; the link that adds the bot to a server or
    None). Only asks, posts nothing."""
    try:
        call = functools.partial(call, token=check_token(token))
    except ValueError as e:
        return str(e), None
    status, app, wait = call("GET", "/applications/@me")
    link = None
    if status == 200:
        number = str(app.get("id")) if isinstance(app, dict) else ""
        if number.isascii() and number.isdigit():
            link = (f"https://discord.com/oauth2/authorize?client_id={number}&scope=bot+applications.commands"
                    "&permissions=0&integration_type=0")
            if app.get("interactions_endpoint_url"):
                return "Remove the Interactions Endpoint URL in the developer portal, or no command gets here.", link
            status, servers, wait = call("GET", "/users/@me/guilds?limit=1")
            if status == 200:
                return ("It works, and it is in your server." if servers else
                        "It works. Now add it to your server."), link
    return ("Discord doesn't accept this token. Reset it and paste the new one." if status == 401 else
            "Couldn't reach Discord. Check your internet connection." if status == 0 else
            f"Discord asks for a pause. Try again in {math.ceil(wait)} seconds." if status == 429 else
            "Discord has a problem right now. Try again later."), link


# -- the program: is it there, and starting it

def spawn(args, out=subprocess.DEVNULL):
    """A Python program of ours that goes on when this one ends."""
    env = {k: v for k, v in os.environ.items() if k != stopping.BY_TRACKER}
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    start = functools.partial(subprocess.Popen, [sys.executable, "-u", "-m", *args], cwd=HERE, env=env,
                              stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    try:
        return start(creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except OSError:  # not allowed to leave the terminal's job
        return start(creationflags=flags)


def code():
    """When the newest of our source files was changed."""
    return max((p.stat().st_mtime for p in (HERE / "bss").rglob("*.py")), default=0)


def ensure(settings):
    """Start the bot if it is switched on and isn't there yet, or runs older code. Returns whether it is to run."""
    try:
        check_token(settings["bot"]["token"])
    except ValueError:
        return False
    if not settings["bot"]["on"]:
        return False
    name = stopping.bot_name()
    if stopping.run_is_on(name) and not stopping.is_set(name):
        since = (read_state() or {}).get("code")
        if not isinstance(since, (int, float)) or since >= code():
            return True
        stop()
    spawn(["bss.macro.bot"])  # it waits for the one that is ending
    return True


def stop():
    """Ask the bot to end. False: there is none."""
    return stopping.stop_run(stopping.bot_name())


def read_state():
    """What the bot last wrote about itself: state (connecting, online, offline, refused, failed), at, name, app_id,
    code (code() when it started)."""
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else None
    except (OSError, ValueError):
        return None


def in_words():
    """(how the bot is doing, whether that is good, bad or neither (None)) for the tracker."""
    state = read_state() or {}
    how = state.get("state")
    if stopping.run_is_on(stopping.bot_name()):
        if how != "online":
            return "Connecting\u2026", None
        name = f" as {state['name']}" if state.get("name") else ""
        if state.get("commands") is False:
            return f"Online{name}, but Discord didn't take its commands.", False
        return f"Online{name}.", True
    if how == REFUSED:
        return "Discord doesn't accept the token. Reset it and paste the new one.", False
    return ("It ended with an error. Switch it off and on to try again." if how == FAILED else
            "It isn't running."), False


class State:
    """Writes the state file. It never raises."""

    def __init__(self):
        self.state = {"state": "connecting", "at": 0, "name": "", "app_id": "", "code": code()}
        self.say("connecting")

    def say(self, state, **more):
        self.state.update(state=state, at=round(time.time()), **more)
        new = STATE_FILE.with_suffix(".new")
        try:
            new.write_text(json.dumps(self.state), encoding="utf-8")
            for _ in range(5):
                try:
                    os.replace(new, STATE_FILE)
                    return
                except PermissionError:  # the tracker is reading it just now
                    time.sleep(0.1)
        except OSError:
            pass


# -- the connection

def discords(url):
    """The address if it is one of Discord's gateways, else None: the token is sent there."""
    try:
        at = urlsplit(url)
        fine = at.scheme == "wss" and (at.hostname or "").endswith(".discord.gg") and at.port in (None, 443)
    except (ValueError, TypeError, AttributeError):
        return None
    return f"wss://{at.hostname}" if fine else None


class Gateway:
    """Discord's gateway: keeps one connection open for as long as it is wanted, and gives every command to
    on_command(interaction), which mustn't wait. over(seconds): wait so long; True when the bot is to end.
    say(state, **more): State.say. call: api with the token in it."""

    def __init__(self, token, on_command, over, say, call, connect=websocket.connect, clock=time.monotonic,
                 rand=random.random):
        self.token, self.on_command, self.over, self.say, self.call = token, on_command, over, say, call
        self.connect, self.now, self.rand = connect, clock, rand
        self.intents = 0  # commands come without any
        self.wait = 0     # Discord asked for so long a pause
        self.online_since = None
        self.forget()

    def forget(self):
        """The next connection begins a new session."""
        self.session = self.resume_url = self.seq = None
        self.misses = 0

    def run(self):
        """Returns why it ended: OVER, REFUSED (the token) or FAILED."""
        tries = 0
        while True:
            self.wait, self.online_since = 0, None
            how = self._connection()
            if how:
                return how
            if self.online_since is not None and self.now() - self.online_since >= STABLE_S:
                tries = 0
            wait = WAITS[min(tries, len(WAITS) - 1)] * (0.8 + 0.4 * self.rand())
            tries += 1
            self.say("connecting")
            if self.over(max(wait, self.wait)):
                return OVER

    def _connection(self):
        """One connection, from its beginning to its end. Returns why there is to be no other, or None."""
        if self.session and self.misses >= MISSES:
            self.forget()
        url = self.resume_url
        if self.session:
            self.misses += 1
        else:
            status, got, self.wait = self.call("GET", "/gateway/bot")
            if status == 401:
                return REFUSED
            try:
                url, left = discords(got["url"]), got["session_start_limit"]
                if left["remaining"] < FEW_LEFT:
                    self.wait = left["reset_after"] / 1000
                    return None
            except (TypeError, LookupError):  # no answer, or not this one
                return None
            if not url:
                return None
        ws = None
        try:
            ws = self.connect(url + "/?v=10&encoding=json")
            return self._talk(ws)
        except Closed as e:
            return self._closed(e.code)
        except (ValueError, TypeError, LookupError, AttributeError):  # something that isn't as it should be
            return None
        finally:
            if ws:
                ws.close(4000)  # not 1000, which would end the session; nothing if it is closed already

    def _closed(self, code):
        if code == 4004:
            return REFUSED
        if code == 4013 and not self.intents:
            self.intents = 1  # GUILDS: it may want one after all
            self.forget()
        elif code in NO_MORE:
            return FAILED
        elif code in NEW_SESSION:
            self.forget()
        return None

    def _talk(self, ws):
        hello = self._hear(ws, HELLO_S)
        if hello.get("op") != 10:
            return None
        every = hello["d"]["heartbeat_interval"] / 1000
        beat, heard = self.now() + every * self.rand(), True  # heard: Discord has answered the last one
        if self.session:
            self._say(ws, 6, {"token": self.token, "session_id": self.session, "seq": self.seq})
        else:
            self._say(ws, 2, {"token": self.token, "intents": self.intents, "properties": {
                "os": "windows", "browser": "bss-tracker", "device": "bss-tracker"}})
        while True:
            if self.over(0):
                ws.close(1000)  # so it is shown as offline at once
                return OVER
            now = self.now()
            if now >= beat:
                if not heard or now - beat > 2 * every:  # nobody is there any more, or this computer has slept
                    return None
                self._say(ws, 1, self.seq)
                beat, heard = now + every, False
            got = self._hear(ws, min(1.0, beat - now))
            if not got:
                continue
            op = got.get("op")
            if got.get("s") is not None:
                self.seq = got["s"]
            if op == 0:
                self._event(got.get("t"), got.get("d"))
            elif op == 1:
                self._say(ws, 1, self.seq)
            elif op == 7:
                return None
            elif op == 9:
                if got.get("d") is not True:
                    self.forget()
                return None
            elif op == 11:
                heard = True

    def _hear(self, ws, seconds):
        text = ws.recv(seconds)
        got = json.loads(text) if text else {}
        return got if isinstance(got, dict) else {}

    @staticmethod
    def _say(ws, op, d):
        ws.send(json.dumps({"op": op, "d": d}))

    def _event(self, kind, d):
        if kind == "READY":
            self.session, self.resume_url = d["session_id"], discords(d["resume_gateway_url"])
            if not self.resume_url:
                self.session = None
            self._online(name=str(d["user"]["username"]))
        elif kind == "RESUMED":
            self._online()
        elif kind == "INTERACTION_CREATE":
            try:
                self.on_command(d)
            except Exception:  # one that isn't as it should be: no reason to lose the connection
                pass

    def _online(self, **more):
        self.misses, self.online_since = 0, self.now()
        self.say("online", **more)


# -- the commands

def listed():
    """The commands as Discord wants to be told of them: on servers and in the bot's own messages."""
    yes = {"type": 5, "name": "now", "description": "Even if somebody is using the computer: brings Roblox to the front",
           "required": False}
    return [{"name": name, "type": 1, "description": text, "contexts": [0, 1], "integration_types": [0],
             "options": [yes] if name in ("resume", "start") else []} for name, text in COMMANDS]


def owner_of(app):
    """The user ID of whoever made the bot, or None."""
    team, owner = app.get("team"), app.get("owner")
    return (team.get("owner_user_id") if isinstance(team, dict) else
            owner.get("id") if isinstance(owner, dict) else None) or None


def in_use():
    """Somebody is at the computer and does something else than play."""
    return not roblox_window_ok()() and pausing.untouched() < pausing.AWAY_S


def until(true, seconds, every=0.25):
    """Whether true() came to be so within that time."""
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() >= end:
            return False
        time.sleep(every)
    return True


def the_last_run():
    """The summary of the newest run, from before there was a now.json. None: there is none."""
    for path in sorted(session.RUNS_DIR.glob("run_*.json"), reverse=True):
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(run, dict) and "honey_gained" in run:
            return run
    return None


def numbers(run):
    """The fields of a message about a run."""
    live, measured = run.get("now", {}), run.get("measured_seconds")
    fields = [("This session", uptime(live.get("session_s", run.get("minutes", 0) * 60)))]
    if "total_s" in live:
        fields.append(("Total uptime", uptime(live["total_s"])))
    return fields + [("Honey gained", short(run["honey_gained"]) if measured else "not measured yet"),
                     ("Per hour", short(run["honey_per_hour"]) if measured else "not measured yet")]


NOT_ON = "The macro isn't running"
STAYS = "It stays paused until you use /resume or continue it at the computer."
HOPS = "It goes to another server as soon as the hive balloon is used up."
DRAWING_S = 15  # so long a command waits for the picture that another one makes


class Commands:
    """Does what the owner asks for. Every command is on a thread of its own and its answer private. owner: a user ID;
    None: not known, so nobody's commands count."""

    def __init__(self, app_id, owner, call=api):
        self.app_id, self.owner, self.call = app_id, owner, call
        # For the owner; for what must always get through, whatever else hangs; for others
        self.room, self.first, self.others = (threading.Semaphore(n) for n in (AT_ONCE, 4, 2))
        self.drawing, self.starting = threading.Lock(), threading.Lock()  # one at a time
        # A run that was started takes a few seconds to load, and can't be told anything yet
        self.loading, self.wishing = False, threading.Lock()
        self.wanted, self.granted = None, False  # "stop" or "pause", asked for by then; and whether it was told
        self.stops = 0  # how often /stop was used
        self.at_work = set()  # threads
        self.seen = deque(maxlen=100)

    def take(self, asked):
        """An interaction came. Returns at once."""
        if asked.get("type") != 2 or asked["id"] in self.seen:
            return
        self.seen.append(asked["id"])
        who = (asked.get("member") or asked).get("user") or {}
        owners = self.owner is not None and who.get("id") == self.owner
        room = self.others if not owners else \
            self.first if (asked.get("data") or {}).get("name") in ("stop", "pause") else self.room
        if not room.acquire(blocking=False):
            return

        def work():
            try:
                self._answer(asked, owners)
            except Exception:  # nobody is there to read it, and it could hold a secret
                pass
            finally:
                room.release()
                self.at_work.discard(threading.current_thread())
        thread = threading.Thread(target=work, name="command", daemon=True)
        self.at_work.add(thread)
        thread.start()

    def finish(self, seconds=10):
        """The bot ends: give the commands that came time for their answers."""
        end = time.monotonic() + seconds
        for thread in list(self.at_work):
            thread.join(max(0.0, end - time.monotonic()))

    def _answer(self, asked, owners):
        name = asked["data"]["name"]
        back = f"/interactions/{asked['id']}/{asked['token']}/callback"
        if not owners:
            self.call("POST", back, {"type": 4, "data": {"content": "This bot only listens to its owner.",
                                                         "flags": PRIVATE}})
            return
        # First of all, as Discord waits for 3 seconds only. The answer itself comes in the place of this
        status, _got, _wait = self.call("POST", back, {"type": 5, "data": {"flags": PRIVATE}}, timeout=5)
        if not 200 <= status < 300 and not (later(status) and name in ("stop", "pause")):
            return  # 404: it is too old, and came again after a lost connection. An old /start must not count
        options = {o.get("name"): o.get("value") for o in asked["data"].get("options") or ()}
        try:
            message, picture = self.do(name, options.get("now") is True)
        except Exception as e:
            message, picture = embed("That didn't work", f"There was an error ({type(e).__name__}).", RED), None
        self._send(asked["token"], message, picture)

    def _send(self, token, message, picture):
        end, tries = time.monotonic() + ANSWER_S, 0
        while True:
            status, _got, wait = self.call(
                "PATCH", f"/webhooks/{self.app_id}/{token}/messages/@original",
                *webhook.compose([message], "", picture), timeout=60 if picture else 10)
            if 200 <= status < 300:
                return
            if later(status):
                wait = wait or WAITS[min(tries, len(WAITS) - 1)]
                tries += 1
                if time.monotonic() + wait > end:
                    return
                time.sleep(wait)
            elif picture:
                picture = None  # perhaps it was that
            else:
                return

    def do(self, name, now=False):
        """(message, PNG or None). now: also while somebody uses the computer."""
        if name not in [n for n, _text in COMMANDS]:
            return embed("This command isn't known here"), None
        got = getattr(self, f"_{name}")(*([now] if name in ("resume", "start") else []))
        return got if isinstance(got, tuple) else (got, None)

    # what each does

    def _screenshot(self):
        # No picture of a window that doesn't answer: Windows would wait for it for as long as it takes
        if not self.drawing.acquire(timeout=DRAWING_S):
            return self._frozen()
        try:
            drv = ScreenDriver()  # made on the thread that uses it
            if drv.game_hangs():
                return self._frozen()
            frame = drv.game_frame()
            if frame is None:
                return embed("No picture", "Roblox is minimised or not open.")
            return embed("The game right now"), webhook.png(frame)
        finally:
            self.drawing.release()

    @staticmethod
    def _frozen():
        return embed("No picture", "Roblox isn't responding.", RED)

    def _status(self):
        run, on = now.read(), stopping.run_is_on()
        live = run["now"] if run else {}
        if not on:
            return embed(NOT_ON, self._ended(run), fields=numbers(run) if run else ())
        if stopping.is_set():
            return embed("The macro is stopping")
        paused = stopping.is_paused()
        title = "The macro is paused" if paused else "The macro is running"
        if not run or live.get("over"):
            return embed(title, "It is just starting or ending.")
        text = [live["paused_why"]] if paused and live.get("paused_why") else []
        if paused and stopping.is_set(stopping.hold_name()):  # whatever it was that paused it first
            text = [STAYS]
        if stopping.is_set(stopping.hop_name()):
            text.append(HOPS)
        old = time.time() - live["at"]
        if old > 60:
            text.append(f"This is from {session.lasted(old)} ago: it hasn't said anything since.")
        fields = [*numbers(run), ("Field", live.get("field") or "between fields")]
        if live.get("quest"):
            fields.append(("Quest", live["quest"]))
        if live.get("trouble"):
            text += ["**Last troubles**", *(f"<t:{t['at']}:t> {t['text']}" for t in live["trouble"])]
        return embed(title, "\n".join(text), HONEY if paused else GREEN, fields)

    @staticmethod
    def _ended(run):
        if not run:
            return ""
        at = f"<t:{int(run['now']['at'])}:f>"
        if not run["now"].get("over"):
            return f"The last run broke off without a word, some time after {at}."
        return {"error": f"The last run ended with an error, {at}.",
                "no tasks": f"The last run ended {at}: everything it had to do failed too often."}.get(
                    run.get("result"), f"The last run ended {at}.")

    def _honey(self):
        run = now.read()
        on = bool(run) and stopping.run_is_on() and not run["now"].get("over")
        run = run or the_last_run()
        if not run:
            return embed("Honey", "There was no run yet.")
        fields, picture = numbers(run), None
        if run.get("measured_seconds"):
            try:  # the numbers do without it
                from bss.macro import chart
                drawn = chart.data(run, time.time() if on else None)
                fields = [f for f in fields if f[0] == "This session"] + chart.fields(drawn)  # it has the others too
                if self.drawing.acquire(timeout=DRAWING_S):
                    try:
                        picture = webhook.png(chart.picture(drawn))
                    finally:
                        self.drawing.release()
            except Exception:
                pass
        return embed("Honey so far" if on else "Honey in the last run", fields=fields), picture

    def _quests(self):
        run = now.read()
        if not run:
            return embed("Quests", "There was no run yet that said something about them.")
        text = [] if stopping.run_is_on() and not run["now"].get("over") else ["As the last run saw them."]
        for q in run["now"].get("quests") or ():
            text.append(f"**{q['title']}**" + (" (finished)" if q["done"] else ""))
            text += [f"{'\u2713' if o['done'] else '\u2022'} {o['text']}" for o in q["objectives"]]
        if run["now"].get("quests") is None:
            text.append("It hasn't read the quest menu yet. It does so only when it works on quests.")
        done = run.get("events", {}).get("handed_in", 0)
        return embed("Quests", "\n".join(text), fields=[("Turned in", done)])

    def _wish(self, what, act):
        """act()'s answer; or "later" when a run that is still loading will be told so as soon as it can hear."""
        got = act()
        with self.wishing:
            got = got or act()  # it can have begun just now
            if self.loading and (got or not stopping.is_set()):
                # An open tracker's run hears it at once, but says nothing before it is let go on: _begin is to know
                self.wanted, self.granted = "stop" if self.wanted == "stop" else what, bool(got)
                got = got or "later"
        return got

    def _grant(self):
        """While a run loads: tell it what was asked for since."""
        with self.wishing:
            if self.wanted == "stop" and not self.granted:
                self.granted = stopping.stop_run()
            elif self.wanted and not self.granted:  # its events come one after the other
                self.granted = stopping.set_pause(True) is not None and stopping.is_set(stopping.hold_name())

    def _pause(self):
        got = self._wish("pause", lambda: stopping.set_pause(True))
        if got is None:
            return embed("The macro is stopping" if stopping.run_is_on() else NOT_ON)
        if got == "later":
            return embed("It pauses as soon as it has loaded", STAYS)
        return embed("Paused" if got == "pause" else "It was paused already", "Every key is up. " + STAYS)

    def _resume(self, now_too):
        with self.wishing:
            waiting = self.loading and self.wanted == "pause" and not self.granted
            if waiting:
                self.wanted = None
        if not stopping.run_is_on():
            return embed("It is still loading, and won't pause then" if waiting else NOT_ON)
        if not stopping.is_paused():
            return embed("It isn't paused")
        if in_use() and not now_too:
            return self._somebody()
        asked = time.time()
        if stopping.set_pause(False) is None:
            return embed("The macro is stopping")

        def went_on():
            run = now.read()
            return stopping.is_paused() or bool(run) and run["now"]["at"] > asked and not run["now"].get("over") \
                and run["now"].get("paused_why") is None
        seen = until(went_on, 10)
        if not stopping.is_paused():
            return (embed("The macro has stopped") if not stopping.run_is_on() else embed("It goes on", colour=GREEN)
                    if seen else embed("It was told to go on", "It hasn't said yet that it does. /status shows it."))
        until(lambda: (now.read() or {"now": {"at": 0}})["now"]["at"] > asked, 5)  # its word about why
        return embed("Still paused", ((now.read() or {}).get("now") or {}).get("paused_why") or "", RED)

    def _hop(self):
        got = stopping.ask_hop()
        if got is None:
            return embed("The macro is stopping") if stopping.run_is_on() else embed(NOT_ON, "/start it first.")
        text = "First it goes home and makes honey of the bag and the balloon, for the Balloon Blessing. " \
               "That can take 10 minutes or more. /status shows whether it is still to come."
        if stopping.is_paused():
            text += "\nIt is paused: it goes once you use /resume."
        return embed("It goes to another server" if got else "It was told already", text, GREEN)

    @staticmethod
    def _somebody():
        return embed("Somebody is using the computer", "Use the command with now set to True to bring Roblox to the "
                                                       "front anyway.", RED)

    def _stop(self):
        self.stops += 1
        got = self._wish("stop", stopping.stop_run)
        if not got:
            return embed(NOT_ON)
        if got == "later":
            return embed("It stops as soon as it has loaded", "The macro was only just starting.")
        if not until(lambda: not stopping.run_is_on(), stopping.LAST_S):
            return embed("The macro is stopping", "It has let go of every key, but hasn't ended yet.")
        run = now.read()
        return embed("The macro has stopped", fields=numbers(run) if run else ())

    def _start(self, now_too):
        stops = self.stops
        with self.starting:
            if stopping.run_is_on():
                return embed("The macro is running already", "It is paused: /resume lets it go on."
                             if stopping.is_paused() else "")
            drv = ScreenDriver()
            if drv.game_window() is None and not drv.minimized():
                return embed("Roblox isn't open", "Open Bee Swarm Simulator first.", RED)
            if in_use() and not now_too:
                return self._somebody()
            with self.wishing:
                if self.stops != stops:  # it waited for another /start, and /stop was the last word
                    return embed("The macro was told to stop", "You used /stop after this.")
                self.loading, self.wanted, self.granted = True, None, False
            try:
                return self._begin()
            finally:
                with self.wishing:
                    self.loading = False
                self._grant()

    def _begin(self):
        """Start the macro and see how that goes."""
        before, program = (now.read() or {"now": {}})["now"].get("pid"), None
        # An open tracker does it as with its start key: with all its checks, and its window shows the run
        by_tracker = stopping.stop_run(stopping.tracker_name())
        if not by_tracker:
            session.RUNS_DIR.mkdir(exist_ok=True)
            with open(session.RUNS_DIR / RUN_LOG, "wb") as out:
                program = spawn(["bss.macro", "run"], out)

        def begun():
            run = now.read()
            return run and run["now"].get("pid") != before and run

        def told():
            self._grant()
            return begun() or program and program.poll() is not None or \
                by_tracker and self.granted and (self.wanted == "stop" or stopping.is_paused())
        # That wish is not to be forgotten. But a tracker that hasn't begun by now doesn't: the next run is another one
        if not until(told, 30) and program and self.wanted and not self.granted:
            until(told, 90)
        run = begun()
        if self.wanted == "stop" and self.granted:
            return embed("The macro was told to stop", "You used /stop while it was loading.")
        if self.wanted == "pause" and self.granted and stopping.is_paused():
            return embed("The macro is paused", STAYS, HONEY)
        if run and not run["now"].get("over"):
            return embed("The macro is running", "/status says how it goes.", GREEN)
        if by_tracker:
            why = ("It ended at once. The tracker's Log tab says why." if run else
                   "The tracker didn't start it. Perhaps it is reading the game, or asks something in its window.")
        elif program.poll() is None:
            return embed("The macro is taking long to start", "/status shows when it is on.")
        else:
            why = self._last_words() or "It said nothing about why."
        return embed("The macro didn't start", why, RED)

    @staticmethod
    def _last_words():
        try:
            lines = (session.RUNS_DIR / RUN_LOG).read_bytes()[-4000:].decode("utf-8", "replace").split("\n")
        except OSError:
            return ""
        return cut(plain(next((line for line in reversed(lines) if line.strip()), "")), 500)


# -- the bot

def only_one(seconds=40):
    """The bot's event (stopping.Signal), or None when there is another bot that doesn't end within that time."""
    end = time.monotonic() + seconds
    while True:
        mine = stopping.Signal(stopping.bot_name())
        if not mine.there_before:
            return mine
        mine.close()
        if time.monotonic() >= end:
            return None
        time.sleep(0.2)


def insist(call, over, *request):
    """A request until Discord says something for good. (status, answer), or None: the bot is to end."""
    tries = 0
    while True:
        status, got, wait = call(*request)
        if not later(status):
            return status, got
        if over(wait or WAITS[min(tries, len(WAITS) - 1)]):
            return None
        tries += 1


def serve(bot, over, state, call=api, **parts):
    """The bot's work until over() says so. bot: the settings' part about it. Returns as Gateway.run."""
    token = check_token(bot["token"])
    mine = functools.partial(call, token=token)
    got = insist(mine, over, "GET", "/applications/@me")
    if got is None:
        return OVER
    status, app = got
    if status == 401:
        return REFUSED
    if status != 200 or not isinstance(app, dict) or not str(app.get("id")).isdigit():
        return FAILED
    try:
        owner = webhook.check_ping(bot["user_id"]) or owner_of(app)
    except ValueError:
        owner = owner_of(app)
    got = insist(mine, over, "PUT", f"/applications/{app['id']}/commands", listed())
    if got is None:
        return OVER
    if got[0] == 401:
        return REFUSED
    state.say("connecting", app_id=str(app["id"]), commands=200 <= got[0] < 300)
    commands = Commands(str(app["id"]), owner, call)
    try:
        return Gateway(token, commands.take, over, state.say, mine, **parts).run()
    finally:
        commands.finish()


def main():
    signal = only_one()
    if signal is None:
        return 0
    how = FAILED
    try:
        bot = macro_settings.load()["bot"]  # only now: they can have changed while the one before was ending
        if not bot["on"]:
            return 0
        state = State()
        try:
            how = serve(bot, signal.wait, state)
        finally:
            state.say("offline" if how == OVER else how)
    except Exception:  # not a word of it: it could hold a secret
        return 1
    finally:
        signal.close()
    return 0 if how == OVER else 1


if __name__ == "__main__":
    sys.exit(main())
