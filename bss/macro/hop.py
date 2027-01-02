"""Goes to another public server of Bee Swarm Simulator, once the hive's balloon is used up: that gives the Balloon
Blessing, and what is left in the balloon would stay behind.

    python -m bss.macro.hop        tells the run that is on; without one, does just this and ends

The Discord bot's /hop asks for the same (stopping.ask_hop). The run ends its stay in the field, goes home, makes honey
of the bag and the balloon to the end (LastHoney), and joins the other server (change_server).

Which servers there are, Roblox tells anybody: open_servers sends nothing but the game's number. Which one the player is
in stands in Roblox's own log on this computer; only that line of it is read. A link can end in the server that was just
left (it has to be another one, so that is looked at), and in a full one.
"""

import json
import os
import random
import re
import sys
import threading
import urllib.request
from pathlib import Path

from bss.core.contracts import BrokenOff
from bss.macro.engine import Task, TaskFailed, rest
from bss.macro.rejoin import BSS_PLACE_ID, JOIN_LINK
from bss.macro.tasks import HOP, ConvertTask, hop_wanted, note

SERVERS = f"https://games.roblox.com/v1/games/{BSS_PLACE_ID}/servers/Public?sortOrder=Asc&excludeFullGames=true&limit=100"
JOINED = re.compile(rb"^([^,\s]+),.*Joining game '([0-9a-f-]{36})' place " + str(BSS_PLACE_ID).encode() + rb"\b", re.M)
LINKS = 3       # servers that are tried, before the link that leaves it to Roblox
JOIN_S = 60     # from opening a link until Roblox says which server it joins
BLIND_S = 25    # the same when its log can't be read
SLOW_FPS = 50   # a server that runs slower than this isn't chosen


def open_servers(fetch=urllib.request.urlopen):
    """The ids of public servers with room, in any order; [] when Roblox doesn't say (it answers only a few times a
    minute). The list begins with the emptiest ones: there a hive is free, and they aren't full by the time of joining."""
    try:
        with fetch(SERVERS, timeout=15) as answer:
            found = json.load(answer)["data"]
        ids = [s["id"] for s in found if s["playing"] < s["maxPlayers"] and s.get("fps", 60) >= SLOW_FPS
               and re.fullmatch("[0-9a-f-]{36}", s["id"])]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    random.shuffle(ids)
    return ids


def last_joined(folder=None):
    """(when, server id) of the last server of this game that Roblox joined, or None when its log doesn't tell."""
    folder = Path(folder or Path(os.environ.get("LOCALAPPDATA", "")) / "Roblox" / "logs")
    try:
        logs = sorted((p for p in folder.glob("*_Player_*.log") if "CrashHandler" not in p.name),
                      key=lambda p: p.stat().st_mtime, reverse=True)
        for path in logs[:3]:
            found = JOINED.findall(path.read_bytes())
            if found:
                return tuple(part.decode() for part in found[-1])
    except OSError:
        pass
    return None


class OtherServer(BrokenOff):
    """The game has put the player into another server: no fault of the task's, but there it has no hive yet."""


class ServerWatch:
    """Notices that the game went to another server without the macro: when its server closes for an update, Roblox sends
    everybody to a new one, without the message of a lost connection. Nothing in the picture says so (2027-01-02: it
    went on gathering in front of the hives, and then reset seven times to a hive it no longer had: 7 minutes).

    A thread of its own reads what is new in Roblox's log. check() is for the controller (Controller.interrupt): it
    raises OtherServer until settled(), which takes the server of now as the one it is to be in."""
    EVERY = 2.0
    LIST_EVERY = 10  # looks: the folder has hundreds of logs. In between only the newest is read (20 ms)
    OVERLAP = 2000  # bytes read again: the line may have been half written

    def __init__(self, folder=None):
        self.folder = Path(folder or Path(os.environ.get("LOCALAPPDATA", "")) / "Roblox" / "logs")
        self.last = self.known = None  # (when, server id)
        self._read, self._quit, self._thread = {}, threading.Event(), None
        self._logs, self._looks = [], 0

    def look(self):
        every_log = self._looks % self.LIST_EVERY == 0
        if every_log:
            logs = [p for p in self.folder.glob("*_Player_*.log") if "CrashHandler" not in p.name]
            self._logs = sorted(logs, key=lambda p: p.stat().st_mtime, reverse=True)[:3]
        self._looks += 1
        for path in self._logs if every_log else self._logs[:1]:
            start = max(0, self._read.get(path, 0) - self.OVERLAP)
            with open(path, "rb") as f:
                f.seek(start)
                new = f.read()
            self._read[path] = start + len(new)
            for when, server in JOINED.findall(new[new.find(b"\n") + 1:] if start else new):  # not from amid a line
                found = when.decode(), server.decode()
                if self.last is None or found[0] > self.last[0]:
                    self.last = found

    def settled(self):
        self.known = self.last

    def moved(self):
        return self.known is not None and self.last != self.known

    def check(self):
        if self.moved():
            raise OtherServer("the game went to another server")

    def _loop(self):
        while not self._quit.wait(self.EVERY):
            self._try()

    def _try(self):
        try:
            self.look()
        except OSError:  # without the log it is as it was before there was this watch
            pass

    def __enter__(self):
        self._try()
        self.settled()
        self._thread = threading.Thread(target=self._loop, name="server watch", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._quit.set()
        self._thread.join(2)
        return False


LEFT = re.compile(rb"Joining game '[^']*' place (\d+)\b|returnToLuaApp: \(stage:")


def on_own_pages(folder=None):
    """Whether an open Roblox shows its own pages (Home, Charts...) or another game, as its newest log tells. False also
    when that can't be read: then nobody knows, and a game that is on must not be left. Opening a link writes a small log
    of its own, without a word about a game: those don't count."""
    folder = Path(folder or Path(os.environ.get("LOCALAPPDATA", "")) / "Roblox" / "logs")
    try:
        logs = sorted(folder.glob("*_Player_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in logs[:8]:
            last = None
            for last in LEFT.finditer(path.read_bytes()):
                pass
            if last:
                return last[1] != str(BSS_PLACE_ID).encode()
    except OSError:
        pass
    return False


def links(here):
    """What to open, one after the other, until one ends in another server than here."""
    servers = [s for s in open_servers() if s != here][:LINKS]
    return [f"{JOIN_LINK}&gameInstanceId={s}" for s in servers] + [JOIN_LINK]


def join_another(ctx, launch=os.startfile, joined=last_joined):
    """Out of this server and into another one: True as soon as Roblox says so, long before the game has loaded."""
    before = joined()
    for link in links(before and before[1]):
        launch(link)
        clock = ctx.controller.clock
        end, now = clock.now() + (JOIN_S if before else BLIND_S), before
        while clock.now() < end and now == before:
            rest(ctx, 1)
            now = joined() if before else None
        if not before or now and now[1] != before[1]:
            return True
        note(ctx, "hop", message="that was the same server again; the next one" if now != before else
             "that server didn't open; the next one")
        before = now
    return False


class LastHoney(ConvertTask):
    """Honey of all that is in the bag and the balloon, whatever is in the bag and whenever the last Blessing was."""

    ROUNDS = 3  # of ConvertTask.BALLOON_S, and as often as it stops by itself

    def __init__(self):
        super().__init__(balloon=True)
        self.over = True  # the balloon is used up: a pad that offers nothing more says so too

    def make_honey(self, ctx):
        only_full, ctx.state["full_only"] = ctx.state.get("full_only"), False
        if getattr(ctx, "errands", None) is not None:
            ctx.errands.mark("balloon", ctx.now(), 0)
        ctx.state["balloon_got"] = None
        try:
            super().make_honey(ctx)
        finally:
            ctx.state["full_only"] = only_full

    def convert_balloon(self, ctx):
        for _ in range(self.ROUNDS):
            how = super().convert_balloon(ctx)
            self.over = how in ("banner", "blessing", "no prompt")
            if self.over or how == "run time":
                break
        return how


class HopTask(Task):
    """ctx.hop: the wish (stopping.Signal). ctx.change_server(): live.change_server."""

    name = "hop"
    priority = 11  # before the honey, which is made here
    max_failures = 3
    rest_s = 300
    TRIES = 3

    def __init__(self):
        self.failed = 0

    def ready(self, ctx):
        return hop_wanted(ctx) and not ctx.state.get("needs_you")

    def run(self, ctx):
        note(ctx, "hop", message=f"{HOP}; first all the honey of the bag and the balloon")
        try:
            honey = LastHoney()
            honey.make_honey(ctx)
            if not honey.over:
                raise TaskFailed("the hive balloon isn't used up yet")
            ctx.change_server()
        except (TaskFailed, RuntimeError) as e:
            self.failed += 1
            if self.failed >= self.TRIES:
                self.failed = 0
                ctx.hop.clear()
                note(ctx, "hop", worked=False, message=f"no other server: {e}")
            raise
        self.failed = 0


def main():
    from bss.macro import live, settings as macro_settings, stopping
    asked = stopping.ask_hop()
    if asked is not None:
        print("The macro changes servers as soon as the hive balloon is used up." if asked else "It was asked already.")
        return 0

    def once(ctx, *_a):
        if ctx is None:
            return None
        ctx.hop.ask()
        return HopTask()
    settings = macro_settings.load()
    settings["bot"]["on"] = False  # this run ends at once
    live.run(settings, trial=once)
    return 0


if __name__ == "__main__":
    sys.exit(main())
