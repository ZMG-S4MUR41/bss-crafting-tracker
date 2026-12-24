"""The macro's main loop: pick the next task, run it, recover when something goes wrong.

Tasks are small objects with a run(ctx) method (go gather in a field, convert at the hive, turn in a
quest...). The engine knows nothing about the game: it only orders tasks, counts failures, calls
recover() (normally "reset to the hive") after a failure, and stops cleanly when asked. That keeps it
testable with fake tasks and a FakeClock.
"""

import json
from pathlib import Path

from bss.core.contracts import StopRequested

FIELDS_FILE = Path(__file__).resolve().parent.parent / "data" / "fields.json"


class TaskFailed(Exception):
    """A task couldn't finish; the engine recovers and may try it again later."""


class Task:
    """Something the macro can do. Subclasses override run(ctx) and, if needed, ready(ctx).

    priority: higher runs first.  cooldown_s: wait this long after it finishes before it's ready again.
    max_failures: after this many failures in a row it's skipped for the rest of the session, or with rest_s: left
    alone that long, and so again after every further one.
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

    def clock(self):
        return self.ctx.controller.clock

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
                ctrl.check_stop()
                if len(self.skipped) == len(self.tasks):
                    self.log("end", reason="no tasks")
                    return "no tasks"
                task = self.pick()
                if task is None:
                    ctrl.wait(idle_s)
                    continue
                done += 1
                self.run_task(task)
            self.log("end", reason="max tasks")
            return "max tasks"
        except StopRequested:
            ctrl.release_all()
            self.log("end", reason="stopped")
            return "stopped"

    def run_task(self, task):
        ctrl = self.ctx.controller
        self.log("start", task=task.name)
        try:
            task.run(self.ctx)
        except StopRequested:
            raise
        except Exception as e:  # any failure: let go of keys, get back to a known place, carry on
            ctrl.release_all()
            self.failures[task.name] += 1
            n = self.failures[task.name]
            self.log("fail", task=task.name, error=f"{type(e).__name__}: {e}", failures=n)
            if n >= task.max_failures and task.rest_s:
                self.next_ready[task.name] = self.clock().now() + task.rest_s
                self.log("rest", task=task.name, minutes=round(task.rest_s / 60))
            elif n >= task.max_failures:
                self.skipped.add(task.name)
                self.log("skip", task=task.name)
            self.recover(self.ctx)
            return False
        self.failures[task.name] = 0
        self.next_ready[task.name] = self.clock().now() + task.cooldown_s
        self.log("done", task=task.name)
        return True


def load_fields(path=FIELDS_FILE):
    """{field name: info} from bss/data/fields.json."""
    return json.loads(Path(path).read_text(encoding="utf-8"))["fields"]
