"""Discord messages from a macro run, through a webhook: an address that posts into one channel.

live.run gives every log event to a Notifier. It turns the few that matter into short messages, in groups the
player switches on the Macro page's Discord tab, and hands them to a thread of its own: event() only puts them
in a line, so a slow or missing internet connection never holds up a key press.

The address is a secret, because whoever has it can post in the channel. It is in bss_macro_settings.json, in that
file's second copy and in the request to Discord, and nowhere else: errors from the network are never passed on as text, since they
can hold it.
"""

import functools
import json
import math
import re
import secrets
import struct
import threading
import time
import urllib.error
import urllib.request
import zlib
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs

from bss.core.contracts import StopRequested
from bss.macro import chart as honey_chart, fruit
from bss.macro.session import hunted, lasted, short, uptime

GROUPS = ("run", "honey", "quests", "fields", "collected", "problems")
HONEY, GREEN, RED, BLUE = 0xF5B82E, 0x57B368, 0xD9534F, 0x5B9BD5  # the stripe beside a message
FOLD_S = 600        # the same problem again within this long is counted, not sent
FOLD_MOST_S = 3600  # for one that goes on, it doubles with every message up to this
STUCK_AFTER = 3     # tries to get back to the hive that failed before the player reads of it
WAITING = 50        # messages kept while Discord can't be reached; then the oldest go
WAITS = (2, 5, 15, 40)  # seconds before each new try when the internet or Discord has a problem; then the last again
FRESH_S = 20        # a message kept back longer gets no picture: it would show something else
TITLE, TEXT, FIELD_NAME, FIELD_TEXT, ALL_TEXT = 256, 4096, 256, 1024, 6000  # Discord's limits, in characters
USER_AGENT = "BSS-Tracker (webhook, 1.0)"  # Discord turns Python's own away

ADDRESS = re.compile(r"(?i:https://((?:ptb\.|canary\.)?discord\.com|discordapp\.com))/api/(?:v\d{1,2}/)?"
                     r"webhooks/(\d{5,25})/([A-Za-z0-9_-]{20,200})/?(?:\?([^#\s]*))?", re.ASCII)


# -- the address

def check_address(text):
    """The address to post to, or ValueError saying in plain words what is wrong (never the address itself)."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Paste the webhook address first.")
    m = ADDRESS.fullmatch(text)
    if m:
        host, number, token, query = m.groups()
        thread = parse_qs(query or "").get("thread_id", [""])[0]
        return (f"https://{host.lower()}/api/webhooks/{number}/{token}"
                + (f"?thread_id={thread}" if re.fullmatch(r"\d{5,25}", thread, re.ASCII) else ""))
    if text.lower().startswith("http://"):
        raise ValueError("The address has to start with https://, not http://.")
    if re.match(r"(?i)https://[a-z.]*discord(app)?\.com/channels/", text):
        raise ValueError("That is the address of a channel. Copy the one of a webhook instead.")
    if not re.match(r"(?i)https://((ptb\.|canary\.)?discord\.com|discordapp\.com)/", text):
        raise ValueError("That isn't a webhook address. It starts with https://discord.com/api/webhooks/.")
    raise ValueError("Part of the address is missing or wrong. Copy it again with Copy webhook URL.")


def check_ping(text):
    """A Discord user ID, or "" for nobody. ValueError when it is neither."""
    text = (text or "").strip()
    if text and not re.fullmatch(r"\d{15,22}", text, re.ASCII):
        raise ValueError("A user ID is a number of about 18 digits, not a name.")
    return text


# -- what a message looks like

def cut(text, most):
    """At most `most` characters; never ends in half of an escaped one."""
    return text if len(text) <= most else text[:most - 1].rstrip("\\") + "\u2026"


def plain(text):
    """Text from the game or an error, as it is: on one line, nothing in it formats or mentions, and without the
    folder names that hold the player's Windows name."""
    text = str(text).encode("utf-8", "replace").decode("utf-8")
    home = re.escape(str(Path.home()))
    text = re.sub(home.replace(r"\\", r"[\\/]+"), "\u2026", text, flags=re.IGNORECASE)
    return re.sub(r"([\\*_~`|<>@\[\]]|:(?=//)|^[#-])", r"\\\1", " ".join(text.split()))


def embed(title, text="", colour=HONEY, fields=()):
    """One message in Discord's form, cut to its limits. fields: (name, value) pairs shown side by side."""
    title = cut(title, TITLE)
    fields = [{"name": cut(str(n), FIELD_NAME), "value": cut(str(v), FIELD_TEXT), "inline": True} for n, v in fields]
    left = ALL_TEXT - len(title) - sum(len(f["name"]) + len(f["value"]) for f in fields)
    out = {"title": title, "color": colour, "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if text:
        out["description"] = cut(text, min(TEXT, left))
    if fields:
        out["fields"] = fields
    return out


def size(message):
    """How much of ALL_TEXT an embed takes."""
    return (len(message["title"]) + len(message.get("description", ""))
            + sum(len(f["name"]) + len(f["value"]) for f in message.get("fields", ())))


def png(frame, most=1280):
    """A Frame as PNG bytes, every second or third pixel of it when it is larger than `most`. (1280 x 1280 is under
    5 MB even unpacked; Discord takes 8.) Row by row with a moment for the other threads after each: the macro's
    key timing runs beside this."""
    step = max(1, math.ceil(max(frame.width, frame.height) / most))
    w, h = frame.width // step, frame.height // step
    pixels, packer, packed = memoryview(frame.bgra).cast("I"), zlib.compressobj(6), []
    for y in range(h):
        start = y * step * frame.width
        row = pixels[start:start + w * step:step].tobytes()
        line = bytearray(1 + 3 * w)  # the first byte: no row filter
        line[1::3], line[2::3], line[3::3] = row[2::4], row[1::4], row[0::4]
        packed.append(packer.compress(line))
        time.sleep(0)
    packed.append(packer.flush())

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", b"".join(packed)) + chunk(b"IEND", b""))


def compose(embeds, ping_id="", picture=None):
    """(body, content type) of a request. Nobody but ping_id can be mentioned, whatever the text says."""
    payload = {"embeds": embeds, "allowed_mentions": {"parse": []}}
    if ping_id:
        payload.update(content=f"<@{ping_id}>", allowed_mentions={"parse": [], "users": [ping_id]})
    if picture is None:
        return json.dumps(payload).encode(), "application/json"
    payload["embeds"] = [*embeds[:-1], {**embeds[-1], "image": {"url": "attachment://game.png"}}]
    mark = secrets.token_hex(16)
    return b"".join((
        f'--{mark}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
        "Content-Type: application/json\r\n\r\n".encode(), json.dumps(payload).encode(),
        f'\r\n--{mark}\r\nContent-Disposition: form-data; name="files[0]"; filename="game.png"\r\n'
        "Content-Type: image/png\r\n\r\n".encode(), picture, f"\r\n--{mark}--\r\n".encode(),
    )), f"multipart/form-data; boundary={mark}"


# -- sending

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # the message goes to Discord or nowhere


@functools.cache
def opener():
    """Made once: reading Windows' certificates takes a third of a second in which no other thread gets on."""
    return urllib.request.build_opener(_NoRedirect)


def post(url, body, headers, timeout, method="POST"):
    """(status, headers, answer) of a request. Raises when there was no answer."""
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with opener().open(request, timeout=timeout) as r:
            return r.status, r.headers, r.read(65536)
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.headers, e.read(65536)


def attempt(send, url, body, kind, timeout=10):
    """Post once: (what happened, seconds to wait). "sent"; "gone": Discord doesn't know the address; "busy": wait
    that long first; "down": Discord has a problem; "offline": no answer; "refused": it won't take this one."""
    url += ("&" if "?" in url else "?") + "wait=true"  # else Discord says yes before it knows
    try:
        status, headers, answer = send(url, body, {"Content-Type": kind, "User-Agent": USER_AGENT}, timeout)
    except Exception:  # what it says can hold the address
        return "offline", 0
    if 200 <= status < 300:
        return "sent", 0
    if status == 429:
        return "busy", _retry_after(headers, answer)
    return "gone" if status in (401, 404) else "down" if status >= 500 else "refused", 0


def _retry_after(headers, answer):
    """Seconds, from the answer or its header; the longer when both say one."""
    found = [headers.get("Retry-After")]
    try:
        found.append(json.loads(answer).get("retry_after"))
    except (ValueError, AttributeError):
        pass
    seconds = []
    for value in found:
        try:
            seconds.append(float(value))
        except (TypeError, ValueError):
            pass
    return min(3600.0, max([0.5] + [s for s in seconds if math.isfinite(s)] if seconds else [5.0]))


def send_test(address, ping_id="", send=post):
    """Post a test message; what came of it, as a sentence for the player."""
    try:
        url, ping_id = check_address(address), check_ping(ping_id)
    except ValueError as e:
        return str(e)
    body, kind = compose([embed("Test message", "The Bee Swarm macro can post here.", GREEN)], ping_id)
    what, wait = attempt(send, url, body, kind)
    return {"sent": "Sent. Check your channel.",
            "gone": "Discord doesn't know this address any more. Make a new webhook and paste its address.",
            "busy": f"Discord asks for a pause. Try again in {math.ceil(wait)} seconds.",
            "down": "Discord has a problem right now. Try again later.",
            "offline": "Couldn't reach Discord. Check your internet connection.",
            "refused": "Discord didn't accept the message. Check that the address is the webhook's."}[what]


# -- a run

def about(settings):
    """What a run with these settings does, in a few sentences."""
    settings = fruit.settled(settings)
    turns, beesmas = settings["rotation"], settings["beesmas"]
    where = ", ".join(turns[:-1]) + " and " + turns[-1] + ", in turn" if len(turns) > 1 else settings["field"]
    quests = "quests, those of Beesmas too" if beesmas["quests"] else "quests"
    out = [f"Works on {quests}, and gathers in {settings['field']} in between." if settings["mode"] == "quests"
           else f"Gathers {fruit.names(settings)} in {where}." if settings["mode"] == "fruit" else f"Gathers in {where}."]
    collects = [name.replace("_", " ") for name, on in (*settings["dispensers"].items(), *beesmas.items())
                if on and name != "quests"]
    if collects:
        out.append(f"Collects from these when they are ready: {', '.join(collects)}.")
    memory = [name for name, on in settings["memory_match"]["games"].items() if on]
    if memory:
        out.append(f"Plays Memory Match, and pays for it: {', '.join(memory)}.")
    if settings["vicious"]["on"]:
        out.append("Hunts the Vicious Bee at night.")
    if settings["mode"] == "quests" and settings["auto_quests"]:
        out.append(f"Turns quests in for {', '.join(settings['auto_quests'])}.")
    limit = settings["minutes"]
    return " ".join([*out, "Runs until you stop it." if limit is None else f"Stops after {lasted(limit * 60)}."])


class Notifier:
    """Tells Discord about one run. Use it around the run (with ...): it says when the run starts, and on the way
    out how it ended, whatever ended it. summary: live.run_summary's, set just before that. ran: the run's
    session.Uptime. chart: gives chart.data of the run so far.

    log(event, **info) writes to the macro's log only. It must not lead back to event()."""

    MOST_TOLD = 200  # problems remembered: some have a text of their own each time, and a run can last for days

    def __init__(self, settings, log=None, frame=None, send=post, now=time.monotonic, ran=None, chart=None):
        hook = settings["webhook"]
        self.log, self.frame, self.send, self.now = log or (lambda event, **info: None), frame, send, now
        self.groups = {g for g, on in hook["groups"].items() if on}
        self.every_s, self.pictures = hook["every_minutes"] * 60, hook["pictures"]
        self.chart, self.charts = chart, hook["chart"]
        self.intro, self.minutes, self.summary = about(settings), settings["minutes"], None  # minutes None: no end
        self._url, self.ping_id = None, ""
        if hook["on"]:
            try:
                self._url = check_address(hook["url"])
            except ValueError as e:
                self.log("warn", message=f"no Discord messages: {e}")
            try:
                self.ping_id = check_ping(hook["ping_id"])
            except ValueError as e:
                self.log("warn", message=f"nobody is pinged on Discord: {e}")
        # the run so far
        self.began = self.reported = now()
        self.ran = ran
        self.here = self.going = None  # the field it is in, the one it is on its way to
        self.lost, self.loss_told = None, False  # when the connection went, and whether the player read of it
        self.off_told = False  # the player read that it walked off the field
        self.stuck_told = False  # and that it can't get back to the hive
        self.honey, self.quest, self.stopped = {}, None, ""
        self._told = {}  # what a problem is -> [when it was sent, how often again since, for how long it is folded]
        # the line to Discord
        self._lock = threading.RLock()  # events come from the shop guard's thread too
        self._news = threading.Condition(self._lock)
        self._waiting, self._lost_some = deque(), 0
        self._hold = 0.0  # no request before this (Discord said so)
        self._deadline = None  # set at the end of the run
        self._complained, self._thread = False, None

    def __enter__(self):
        if self._url:
            try:
                opener()  # now, while no key is held
                self._thread = threading.Thread(target=self._work, name="discord", daemon=True)
                self._thread.start()
            except Exception:  # Windows' certificates can't be read, say: the run is worth more than its messages
                self._url = self._thread = None
                self._say("no Discord messages: a secure connection couldn't be set up")
            if "run" in self.groups:
                self._put(embed("Macro started", plain(self.intro), HONEY))
        return self

    def __exit__(self, _kind, error, _trace):
        if self._url:
            try:
                self._ended(error if isinstance(error, Exception) and not isinstance(error, StopRequested) else None)
            except Exception:  # never in the way of the run's own error
                pass
            self.close()
        return False

    def event(self, event, info):
        """Something was logged. Never waits for the network, never raises."""
        if not self._url:
            return
        try:
            with self._lock:
                self._take(event, info)
                # Not while the connection is gone: nothing changes, and all of it would come at once afterwards
                if self.lost is None and self.now() - self.reported >= self.every_s:
                    self.reported = self.now()
                    self._report()
        except Exception:  # a message less, and the run goes on
            pass

    # what the events say

    def _take(self, event, info):
        tell = getattr(self, f"_on_{event}", None)
        if tell:
            tell(info)
        if self.going and event in ("round", "gathering", "fighting"):  # after the look at which field it is (tasks.GatherTask)
            self._there(self.going)

    def _there(self, field):
        self.here, self.going = field, None
        if "fields" in self.groups:
            self._put(embed(f"Arrived in {plain(field)}", f"For the quest {plain(self.quest)}." if self.quest else "",
                            BLUE))

    def _on_start(self, info):
        self.here, self.quest = None, None
        task = str(info.get("task"))
        self.going = task[7:] if task.startswith("gather ") else None

    def _on_turn(self, info):
        self.going = info.get("field")

    def _on_field(self, info):
        if self.going and info.get("here") == self.going:
            self._there(self.going)

    def _on_gathered(self, info):
        field, self.here, self.going = str(info.get("task"))[7:], None, None
        if "fields" in self.groups:
            why = {"time": "its time is up", "run time": "the run is almost over"}.get(
                info.get("reason"), info.get("reason"))
            self._put(embed(f"Left {plain(field)}", f"After {lasted(info.get('seconds') or 0)}: {plain(why)}.", BLUE))

    _on_fought = _on_gathered

    def _on_honey(self, info):
        if "gained" in info and info.get("kept", True):  # not kept: the counter couldn't be read, these are the last
            self.honey = {"gained": info["gained"], "per_hour": info["per_hour"], "at": self.now()}

    def _report(self):
        if "honey" not in self.groups:
            return
        if not self.honey:
            text, fields = "The honey count couldn't be read often enough yet.", []
        else:
            old = self.now() - self.honey["at"]
            text = f"Counted {lasted(old)} ago." if old >= 60 else ""
            fields = [("Honey gained", self.honey["gained"]), ("Per hour", self.honey["per_hour"])]
        fields += [*self._uptimes(), ("Field", plain(self.here or "between fields"))]
        picture = False
        try:
            d = self.chart() if self.chart else None
            if d:
                _per_hour, this_hour, _session, quests, bees = honey_chart.fields(d)  # the other two are in it already
                fields += [this_hour, quests, bees]
                if self.charts and d["session"] is not None:  # else there is nothing to see on it yet
                    picture = lambda: honey_chart.picture(d)  # noqa: E731  drawn on the thread that sends
        except Exception:  # the report goes without
            pass
        self._put(embed("Honey so far", text, HONEY, fields), picture=picture)

    def _uptimes(self):
        session = self.ran.session() if self.ran else self.now() - self.began
        return [("Total uptime", uptime(self.ran.total() if self.ran else session)), ("This session", uptime(session))]

    def _on_quest(self, info):
        title = info.get("quest")
        if "field" in info:  # where it goes next, and what for
            self.going, self.quest = info["field"], title
        elif info.get("action"):
            self.quest = title
        if "quests" not in self.groups:
            return
        if info.get("done"):
            self._put(embed(f"Quest finished: {plain(info['done'])}", "Turn it in yourself."
                            if "yourself" in str(info.get("message")) else "The macro turns it in.", GREEN))
        elif info.get("needs_you"):
            self._put(embed(f"Quest needs you: {plain(info['needs_you'])}", plain(info.get("objective", "")), HONEY))
        elif info.get("new"):
            self._put(embed("New quest", plain(info["new"]), GREEN))
        elif title and info.get("message"):
            self._put(embed(f"Quest: {plain(title)}", f"{plain(info.get('objective', ''))}\n{plain(info['message'])}"))

    def _on_trip(self, info):
        if "quests" not in self.groups:
            return
        action, giver, worked = info.get("action"), plain(info.get("giver")), info.get("worked")
        if action == "turn_in" and not worked and self._again(("turn_in", giver)) is not None:
            self._put(embed(f"Couldn't turn in to {giver}", f"{plain(self.quest or '')}\nIt tries again later."))
        elif action == "ant" and worked:
            self._put(embed("Fought the Ant Challenge", plain(self.quest or ""), GREEN))
        elif action == "feed" and worked:
            self._put(embed("Fed the bees for a quest", plain(self.quest or ""), GREEN))

    def _on_handed_in(self, info):
        if "quests" in self.groups:
            self._put(embed(f"Turned in to {plain(info.get('giver'))}", plain(info.get("quest")), GREEN))

    def _on_vicious(self, info):
        if "quests" not in self.groups:
            return
        field, took = plain(info.get("field")), f"The hunt took {lasted(info.get('seconds') or 0)}."
        if info.get("result") == "defeated":
            self._put(embed(f"{'Gifted ' if info.get('gifted') else ''}Vicious Bee defeated in {field}", took, GREEN))
        elif info.get("result") == "timeout":
            self._put(embed(f"Gave up on the Vicious Bee in {field}", took))

    @staticmethod
    def _picked(info):
        name = plain(str(info.get("what")).replace("_", " ").capitalize())
        return name, f"{min(info.get('count', 0), info['of'])} of {info['of']}" if info.get("of") else ""

    def _on_picked_up(self, info):
        name, share = self._picked(info)
        if share and "collected" in self.groups:
            self._put(embed(f"{name}: {share}", plain(info.get("items") or ""), GREEN))

    def _on_picked_short(self, info):
        """Never what info["feed"] says: other players' names can be in it."""
        name, share = self._picked(info)
        if "count" in info:
            title, text = f"{name}: {share} picked up", plain(info.get("items") or "")
        else:
            title, text = f"{name}: not counted", "The game's messages about what was picked up couldn't be read."
        self._problem(("picked", info.get("what")), title, text, HONEY)

    def _on_memory(self, info):
        """Never info["feed"]: another player's name could be in it."""
        chances = info.get("chances")
        text = f"Matched {plain(info['won'])}" if info.get("won") else "No pair this time"
        if not info.get("over"):
            self._problem(("memory", info.get("game")), f"{plain(info.get('title'))}: not played to the end",
                          f"{text}. Its board may still be open.", HONEY)
        elif "collected" in self.groups:
            self._put(embed(plain(info.get("title")), f"{text}, with {chances} chance{'' if chances == 1 else 's'}.", GREEN))

    @staticmethod
    def _reason(info):
        return re.sub(r"^(TaskFailed|RouteFailed|HiveNotFound|RuntimeError): ", "", str(info.get("error")))

    def _on_fail(self, info):
        task, error = str(info.get("task")), self._reason(info)
        if self.here and "fields" in self.groups:
            self._put(embed(f"Left {plain(self.here)}", f"{plain(error)}.", BLUE))
        self.here = self.going = None
        if error == "disconnected":
            return  # its own event comes next
        times = info.get("failures") or 1
        self._problem(("fail", task, re.sub(r"[\d.]+", "", error)), f"Failed: {plain(task)}",
                      plain(error) + (f"\n{times} times in a row." if times > 1 else ""))

    def _on_skip(self, info):
        self._problem(("skip", info.get("task")), f"Gave up on: {plain(info.get('task'))}",
                      "It failed too often, so it is left out for the rest of the run.")

    def _on_disconnected(self, _info):
        again = self.lost is not None  # it hasn't got back in since the last one
        self.here, self.lost = None, self.lost if again else self.now()
        told = self._problem("disconnected", "Disconnected", "Roblox lost its connection. The macro tries to get back in.")
        self.loss_told = told or again and self.loss_told

    def _on_rejoin(self, info):
        if self.lost is not None and "in the game" in str(info.get("message")):
            if self.loss_told:  # whoever read the one reads the other
                self._put(embed("Back in the game", f"After {lasted(self.now() - self.lost)}.", GREEN))
            self.lost = None

    def _on_hop(self, info):
        """Asked for by the player, so it is told whatever else is."""
        worked = info.get("worked")
        if worked:
            self.here = None
            self._put(embed("In another server", "The Balloon Blessing came first. The macro goes on there.", GREEN))
        elif worked is False:
            self._put(embed("Still in the same server", cut(plain(info.get("message")), 300), RED))

    def _on_not_back(self, info):
        """Said once, when it takes long: a lost connection or a failed task was said already."""
        if info.get("failures") == STUCK_AFTER:
            self.stuck_told = self._problem("not_back", "Can't get back to the hive", (
                f"{plain(self._reason(info))}\nIt goes on trying every few minutes."))

    def _on_back(self, _info):
        if self.stuck_told or self.lost is not None and self.loss_told:
            self._put(embed("Back at the hive", "The macro goes on.", GREEN))
        self.stuck_told, self.lost = False, None  # it may have found itself on its pad without a word of the rejoin

    def _on_shop(self, _info):
        self.stopped = "A shop opened, so it let go of every key and stopped."
        self._problem("shop", "A shop opened", "The macro let go of every key and stopped, so that nothing is bought. "
                                               "Leave the shop yourself.")

    def _on_needs_you(self, info):
        self.stopped = plain(info.get("message"))
        self._problem("needs_you", "The macro needs you", self.stopped)

    def _on_died(self, _info):
        self._problem("died", "Died", "The pollen in the bag is lost. The macro goes on from the hive.", HONEY)

    def _on_crab(self, info):
        if self.here and "fields" in self.groups:  # nothing else says that it left
            self._put(embed(f"Left {plain(self.here)}", "The Coconut Crab came.", BLUE))
        self.here = self.going = None
        self._problem("crab", "The Coconut Crab came", f"The macro leaves the {plain(info.get('field'))} field and stays "
                                                       f"away from it for {info.get('hours')} hours.", HONEY)

    def _on_broken_off(self, info):
        """After a pause: the player was there, so nothing else about it is news. Or the game changed the server."""
        if self.here and "fields" in self.groups:
            why = ("The game went to another server. The macro claims a hive there." if "another server" in str(info.get("why"))
                   else "After a pause it goes on from the hive.")
            self._put(embed(f"Left {plain(self.here)}", why, BLUE))
        self.here = self.going = None

    def _on_off_field(self, info):
        by = info.get("by")
        self.off_told = self._problem("off_field", f"Walked off {plain(self.here or 'the field')}", (
            f"About {by:.0f} tile{'' if round(by) == 1 else 's'} outside. " if by else "") + "It is walking back.", HONEY)

    def _on_back_on_field(self, _info):
        if self.off_told:
            self._put(embed(f"Back on {plain(self.here or 'the field')}", "", GREEN))
        self.off_told = False

    def _again(self, what):
        """None when the same was sent a short time ago (FOLD_S), else how often it was kept back since."""
        sent, now, fold = self._told.get(what), self.now(), FOLD_S
        if sent:
            if now - sent[0] < sent[2]:
                sent[1] += 1
                return None
            if now - sent[0] < 2 * sent[2]:  # it goes on: a task that rests ten minutes fails all night
                fold = min(FOLD_MOST_S, 2 * sent[2])
        self._told[what] = [now, 0, fold]
        if len(self._told) > self.MOST_TOLD:
            del self._told[min(self._told, key=lambda w: self._told[w][0])]
        return sent[1] if sent else 0

    def _problem(self, what, title, text, colour=RED):
        """Red ones ping the player and get a picture. True if it was sent."""
        if "problems" not in self.groups:
            return False
        more = self._again(what)
        if more is None:
            return False
        if more:
            text += f"\n{more} more like this since the last message."
        self._put(embed(title, text.strip(), colour), ping=colour == RED, picture=colour == RED)
        return True

    def _ended(self, error):
        if "run" not in self.groups and not (error and "problems" in self.groups):
            return
        s = self.summary
        if error:
            title, text = "The macro ended with an error", plain(f"{type(error).__name__}: {error}")
        elif self.stopped:
            title, text = "The macro stopped", self.stopped
        elif s and s["result"] == "no tasks":
            title, text = "The macro stopped", "Everything it had to do failed too often."
        elif s and self.minutes is not None and s["minutes"] >= self.minutes - 0.1:
            title, text = "The macro is done", f"Its time is up: {lasted(self.minutes * 60)}."
        else:
            title, text = "The macro stopped", "You stopped it, or Roblox was minimised or closed."
        with self._lock:
            if self._lost_some:
                text += f"\n{self._lost_some} message{'' if self._lost_some == 1 else 's'} couldn't be sent."
        fields = []
        if s:
            ev, measured = s["events"], s["measured_seconds"]
            fields = [*self._uptimes(),
                      ("Honey gained", short(s["honey_gained"]) if measured else "not measured"),
                      ("Per hour", short(s["honey_per_hour"]) if measured else "not measured"),
                      ("Gathers", ev.get("gathered", 0)), ("Converts", ev.get("converted", 0)),
                      ("Resets", ev.get("home_reset", 0)), ("Failed tasks", ev.get("fail", 0))]
            if hunted(ev):
                fields.append(("Vicious Bee", hunted(ev)))
        self._put(embed(title, text, RED if error else GREEN if title.endswith("done") else HONEY, fields),
                  ping=bool(error) and "problems" in self.groups, picture=True)

    # the thread that sends

    def _put(self, message, ping=False, picture=False):
        """picture: True for one of the game, or what makes a Frame."""
        with self._lock:
            if self._url is None:
                return
            if len(self._waiting) >= WAITING:
                self._waiting.popleft()
                self._lost_some += 1
            self._waiting.append((message, ping, picture, self.now()))
            self._news.notify_all()

    def close(self, timeout=8):
        """Send what is waiting, for at most `timeout` seconds."""
        with self._lock:
            self._deadline = self.now() + timeout
            self._news.notify_all()
        if self._thread is not None:
            self._thread.join(timeout)

    def _work(self):
        while True:
            with self._lock:
                self._news.wait_for(lambda: self._waiting or self._deadline is not None)
                if not self._waiting or self._url is None:
                    return
                batch = [self._waiting.popleft()]
                # One with a picture of its own goes alone: a request has room for one, under its last message
                while self._waiting and len(batch) < 10 and \
                        not callable(batch[0][2]) and not callable(self._waiting[0][2]) and \
                        sum(size(m[0]) for m in batch) + size(self._waiting[0][0]) <= ALL_TEXT:
                    batch.append(self._waiting.popleft())  # what piled up goes in one request
            try:
                self._deliver(batch)
            except Exception:
                self._complain()

    def _deliver(self, batch):
        picture = self._picture(batch)
        ping = self.ping_id if any(m[1] for m in batch) else ""
        embeds = [m[0] for m in batch]
        tries = 0
        while True:  # with no internet until there is: the line drops the oldest by itself
            if not self._pause(self._hold - self.now()):
                return
            left = 10 if self._deadline is None else max(1.0, min(10, self._deadline - self.now()))
            what, seconds = attempt(self.send, self._url, *compose(embeds, ping, picture), left)
            if what == "sent":
                return
            if what == "gone":
                with self._lock:
                    self._url = None
                    self._waiting.clear()
                self._say("Discord doesn't know the webhook address any more: no more messages in this run")
                return
            if what == "busy":
                self._hold = self.now() + seconds
            elif what == "refused":
                if picture is None:
                    break
                picture = None  # perhaps it was that
            else:
                if tries == len(WAITS):
                    self._complain()
                if not self._pause(WAITS[min(tries, len(WAITS) - 1)], at_the_end=1):
                    break
                tries += 1
        with self._lock:
            self._lost_some += len(batch)
        self._complain()

    def _pause(self, seconds, at_the_end=None):
        """Wait before the next request. False when the run is over and its last seconds don't reach that far.
        at_the_end: once the run is over, wait only so many seconds."""
        until = self.now() + seconds
        with self._lock:
            while self.now() < until:
                if self._deadline is not None and at_the_end is not None:
                    until, at_the_end = min(until, self.now() + at_the_end), None
                if self._deadline is not None and until > self._deadline:
                    return False
                self._news.wait(until - self.now())
        return True

    def _picture(self, batch):
        """What a message brings itself, or the game window now, taken on this thread, for one that is about now."""
        if callable(batch[0][2]):
            try:
                return png(batch[0][2]())
            except Exception:
                return None
        if not (self.pictures and self.frame and any(m[2] and self.now() - m[3] < FRESH_S for m in batch)):
            return None
        try:
            frame = self.frame()
            return png(frame) if frame is not None else None
        except Exception:
            return None

    def _complain(self):
        if not self._complained:
            self._complained = True
            self._say("a Discord message couldn't be sent; later ones are still tried")

    def _say(self, message):
        try:
            self.log("warn", message=message)
        except Exception:
            pass
