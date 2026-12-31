"""The macro's main loop: pick the next task, run it, recover when something goes wrong.

Tasks are small objects with a run(ctx) method (go gather in a field, convert at the hive, turn in a
quest...). The engine knows nothing about the game: it only orders tasks, counts failures, calls
recover() (normally "back to the hive") after a failure, and stops cleanly when asked. That keeps it
testable with fake tasks and a FakeClock.

Whatever goes wrong, in a task, between two tasks or in recover() itself, is logged and the run goes on: only a stop,
or nothing left to do, ends it.
"""

import json
import traceback
from pathlib import Path

from bss.core.contracts import BrokenOff, StopRequested

FIELDS_FILE = Path(__file__).resolve().parent.parent / "data" / "fields.json"
PAUSES = (60, 120, 240, 300)  # seconds before the next try of what failed once, twice, ... in a row
WORKED_S = 1800  # a task that fails after so long did its work until then
BUGS = (TypeError, ValueError, AttributeError, NameError, LookupError, ArithmeticError, AssertionError)


def why(stop):
    """What a StopRequested says about itself: that the game was closed, or nothing for the stop key."""
    return {"why": str(stop)} if str(stop) else {}


class TaskFailed(Exception):
    """A task couldn't finish; the engine recovers and may try it again later."""


def in_short(error):
    """What went wrong, for the log. When it looks like a fault in the macro itself, with the place in the code."""
    text = f"{type(error).__name__}: {error}"
    steps = traceback.extract_tb(error.__traceback__) if isinstance(error, BUGS) else None
    return f"{text} ({Path(steps[-1].filename).name}, line {steps[-1].lineno})" if steps else text


def last_ways(ctx):
    """What the routes did last, to tell afterwards where a way went wrong."""
    return [str(line) for line in list(getattr(getattr(ctx, "runner", None), "log", None) or [])[-14:]]


def let_go(ctrl):
    """Every key up. Windows takes no key-ups on a lock screen: the backend keeps them to try again."""
    try:
        ctrl.release_all()
    except OSError:
        ctrl.held.clear()


def rest(ctx, seconds):
    """Wait with nothing held, whether Roblox is in front or not (controller.wait wants it to be). The stop key ends it,
    and so does the run's end, which ends the run as well."""
    ctrl, over = ctx.controller, getattr(ctx, "deadline", None)  # None: the run has no end
    end = ctrl.clock.now() + seconds
    while True:
        now = ctrl.clock.now()
        if over is not None and now >= over:
            ctrl.stop.set()
        if ctrl.stop.is_set():
            raise StopRequested()
        if hasattr(ctrl, "check_pause"):
            ctrl.check_pause(resting=True)
        if now >= end:
            return
        ctrl.clock.sleep(min(0.05, end - now))


class Task:
    """Something the macro can do. Subclasses override run(ctx) and, if needed, ready(ctx).

    priority: higher runs first.  cooldown_s: wait this long after it finishes before it's ready again.
    max_failures: after this many failures in a row it's skipped for the rest of the session, or with rest_s: left
    alone that long, and so again after every further one. Every task of a real run has a rest_s: with all of them
    skipped there would be nothing left to do, and the run would end.
    A failure after WORKED_S begins a new row. A stay in a field ends only when something calls it home, and that can be
    a lost connection each time: after five of those, days apart, every further one would cost a rest.
    """

    name = "task"
    priority = 0
    cooldown_s = 0.0
    max_failures = 5
    rest_s = None

    def ready(self, ctx):
        return True

    def run(self, ctx):
        raise NotImplementedError

    def time_passed(self, seconds):
        """The run was paused so long, and its clock stood still. What goes by real time has got that much nearer."""


class Engine:
    """Runs tasks until stopped, out of tasks, or max_tasks is reached."""

    def __init__(self, ctx, tasks, recover=None, log=None):
        self.ctx = ctx
        self.tasks = list(tasks)
        self.recover = recover or (lambda ctx: None)
        self.log = log or (lambda event, **info: None)
        self.failures = {t.name: 0 for t in self.tasks}
        self.next_ready = {t.name: 0.0 for t in self.tasks}
        self.skipped = set()
        self.amiss = 0  # failures in a row outside the tasks

    def clock(self):
        return self.ctx.controller.clock

    def time_passed(self, seconds):
        self.next_ready = {name: at - seconds for name, at in self.next_ready.items()}
        for task in self.tasks:
            task.time_passed(seconds)

    def pick(self):
        """The highest-priority task that is ready now, or None."""
        now = self.clock().now()
        ready = [t for t in self.tasks if t.name not in self.skipped and now >= self.next_ready[t.name]
                 and t.ready(self.ctx)]
        return max(ready, key=lambda t: t.priority) if ready else None

    def run(self, max_tasks=None, idle_s=1.0):
        """Main loop. Returns the reason it ended: "stopped", "no tasks" or "max tasks"."""
        done = 0
        ctrl = self.ctx.controller
        try:
            while max_tasks is None or done < max_tasks:
                try:
                    ctrl.check_stop()
                    if len(self.skipped) == len(self.tasks):
                        self.log("end", reason="no tasks")
                        return "no tasks"
                    task = self.pick()
                    if task is None:
                        ctrl.wait(idle_s)
                        self.amiss = 0
                        continue
                except BrokenOff as e:
                    self.broken_off("between tasks", e)
                    continue
                except StopRequested:
                    raise
                except Exception as e:  # the character died just then, say
                    let_go(ctrl)
                    self.amiss += 1
                    self.log("fail", task="between tasks", error=in_short(e), failures=self.amiss)
                    if self.amiss > 1:
                        self.pause()
                    self.bring_back()
                    continue
                done += 1
                self.run_task(task)
            self.log("end", reason="max tasks")
            return "max tasks"
        except StopRequested as e:
            let_go(ctrl)
            self.log("end", reason="stopped", **why(e))
            return "stopped"

    def pause(self):
        rest(self.ctx, PAUSES[min(self.amiss, len(PAUSES)) - 1])

    def bring_back(self):
        """recover(). When that fails, the next task finds the player nowhere known: not at once, then."""
        try:
            self.recover(self.ctx)
        except BrokenOff as e:
            self.broken_off("recover", e)
        except StopRequested:
            raise
        except Exception as e:
            let_go(self.ctx.controller)
            self.amiss += 1
            self.log("fail", task="recover", error=in_short(e), failures=self.amiss)
            self.pause()

    def broken_off(self, what, why):
        """The player moved the character during a pause, say: no fault of a task's. On from the hive."""
        let_go(self.ctx.controller)
        self.log("broken_off", task=what, why=str(why))
        self.bring_back()

    def run_task(self, task):
        ctrl, began = self.ctx.controller, self.clock().now()
        self.log("start", task=task.name)
        try:
            task.run(self.ctx)
        except BrokenOff as e:
            self.broken_off(task.name, e)
            return False
        except StopRequested:
            raise
        except Exception as e:  # any failure: let go of keys, get back to a known place, carry on
            let_go(ctrl)
            if self.clock().now() - began >= WORKED_S:
                self.failures[task.name] = 0
            self.failures[task.name] += 1
            n = self.failures[task.name]
            self.log("fail", task=task.name, error=in_short(e), failures=n, ways=last_ways(self.ctx))
            if n >= task.max_failures and task.rest_s:
                self.next_ready[task.name] = self.clock().now() + task.rest_s
                self.log("rest", task=task.name, minutes=round(task.rest_s / 60))
            elif n >= task.max_failures:
                self.skipped.add(task.name)
                self.log("skip", task=task.name)
            self.bring_back()
            return False
        self.failures[task.name] = self.amiss = 0
        self.next_ready[task.name] = self.clock().now() + task.cooldown_s
        self.log("done", task=task.name)
        return True


def load_fields(path=FIELDS_FILE):
    """{field name: info} from bss/data/fields.json."""
    return json.loads(Path(path).read_text(encoding="utf-8"))["fields"]
