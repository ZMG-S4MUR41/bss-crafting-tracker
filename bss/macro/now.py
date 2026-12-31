"""What the run that is on is doing right now, in bss_macro_runs/now.json, for whoever asks from outside: the Discord
bot (bot.py), whichever program started the run. After the run its last state stays there.

It is the run's summary (live.run_summary) and beside it, under "now", the field, the quest, the quest menu as it was
last read, why it is paused and what went wrong last. Nothing of the settings is in it."""

import json
import os
import re
import threading
import time
from collections import deque

from bss.macro import session
from bss.macro.session import save_run
from bss.macro.webhook import plain

NAME = "now.json"
EVERY_S = 3   # between two writes when something has changed
STILL_S = 20  # and when nothing has. Older than a minute, then: the run has hung or was ended from outside
TROUBLE = {   # what the last troubles are called, by the log's events
    "fail": lambda i: f"Failed: {i.get('task')} ({_reason(i)})",
    "skip": lambda i: f"Gave up on {i.get('task')} for the rest of the run",
    "disconnected": lambda i: "Roblox lost its connection",
    "not_back": lambda i: f"Couldn't get back to the hive ({_reason(i)})",
    "shop": lambda i: "A shop opened",
    "needs_you": lambda i: i.get("message"),
    "died": lambda i: "Died",
    "crab": lambda i: "The Coconut Crab came",
}


def _reason(info):
    return re.sub(r"^(TaskFailed|RouteFailed|HiveNotFound|RuntimeError): ", "", str(info.get("error")))


class LiveState:
    """Use it around the run (with ...). summary(): live.run_summary's. session(), total(): session.Uptime's.
    event() and quests() only remember; a thread of its own does the writing, by real time, so that a pause shows too.
    None of it ever raises: the run is worth more."""

    def __init__(self, summary, session, total):
        self.summary, self.session, self.total = summary, session, total
        self.state = {"paused_why": None, "task": None, "field": None, "quest": None, "quests": None}
        self.going, self.trouble = None, deque(maxlen=5)  # going: the field it is on its way to
        self._lock = threading.Lock()  # the watches log from threads of their own
        self._changed, self._wrote = False, 0.0
        self._over, self._thread = threading.Event(), None

    def __enter__(self):
        self._write()
        self._thread = threading.Thread(target=self._loop, name="live state", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._over.set()
        self._thread.join(5)
        self._write(over=True)
        return False

    def event(self, event, info):
        """Something was logged."""
        try:
            with self._lock:
                self._changed = self._take(event, info) or self._changed
        except Exception:
            pass

    def _take(self, event, info):
        """As webhook.Notifier follows it. Whether it changed something."""
        state = self.state
        if event == "start":
            task = str(info.get("task"))
            state.update(task=plain(task), field=None, quest=None)
            self.going = task[7:] if task.startswith("gather ") else None
        elif event == "turn":
            self.going = info.get("field")
        elif event == "quest":
            if "field" in info:
                self.going = info["field"]
            if "field" in info or info.get("action"):
                left = f" ({info['left']} left)" if info.get("left") else ""
                state["quest"] = plain(info["quest"]) + left if info.get("quest") else None
        elif self.going and (event in ("round", "gathering", "fighting") or event == "field" and info.get("here") == self.going):
            state["field"], self.going = plain(self.going), None
        elif event == "paused":
            state["paused_why"] = plain(info.get("message") or "")
        elif event == "continued":
            state["paused_why"] = None
        elif event in ("gathered", "fought", "broken_off", "fail", "crab"):
            state["field"] = self.going = None
        elif event not in TROUBLE and event not in ("honey", "handed_in", "back"):
            return False
        if event in TROUBLE:
            self.trouble.append({"at": round(time.time()), "text": plain(TROUBLE[event](info))[:300],
                                 **({"ways": info["ways"]} if info.get("ways") else {})})
        return True

    def quests(self, quests):
        """The whole quest menu, as it was just read."""
        try:
            found = [{"title": plain(q.title), "done": q.done, "objectives": [
                {"text": plain(o.text), "have": o.have, "need": o.need, "done": o.done} for o in q.objectives]}
                for q in quests]
            with self._lock:
                self.state["quests"], self._changed = found, True
        except Exception:
            pass

    def _loop(self):
        while not self._over.wait(EVERY_S):
            if self._changed or time.monotonic() - self._wrote >= STILL_S:
                self._write()

    def _write(self, over=False):
        self._wrote = time.monotonic()  # first: when it fails, not again at once
        try:
            with self._lock:
                self._changed = False
                now = {"pid": os.getpid(), "at": round(time.time(), 1), "over": over, **self.state,
                       "trouble": list(self.trouble)}
            now.update(session_s=round(self.session()), total_s=round(self.total()))
            # In one line: that is written in C, in a moment, and beside this the run times its keys
            save_run({**self.summary(), "now": now}, name=NAME, indent=None)
        except Exception:
            pass


def read():
    """What is in the file: the last run's summary with "now" in it. None: nothing that can be read."""
    for _ in range(10):
        try:
            got = json.loads((session.RUNS_DIR / NAME).read_text(encoding="utf-8"))
            return got if isinstance(got["now"], dict) and isinstance(got["now"]["at"], (int, float)) else None
        except PermissionError:  # the run is putting the next one in its place
            time.sleep(0.02)
        except (OSError, ValueError, LookupError, TypeError):
            return None
    return None
