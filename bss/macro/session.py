"""Honey per hour and uptime of a macro run: read the honey counter at the start and after every convert,
keep only believable readings, and save a summary of the run.

The macro never spends honey, so the counter only goes up. A reading lower than the last good one, or
far higher (OCR dropping or doubling a digit), is ignored. Each reading takes the middle of a few
quick reads, so one bad read can't win.

A run goes on until the player stops it, for days if need be: nothing in here grows with the time, and the
summary is saved every few minutes as well, so that a restart of Windows costs no more than those.
"""

import json
import math
import os
import re
import statistics
import threading
import time
from collections import deque
from pathlib import Path

from bss.paths import HERE

RUNS_DIR = HERE / "bss_macro_runs"
MAX_JUMP = 0.5  # a new reading more than 50% above the last good one is a misread
AGREE = 3       # so many ignored readings in a row that fit each other: the last good one was wrong, or honey was spent
MOST_READINGS = 1200  # a day and a half at least, and the newer half of them all


def believable(last, value):
    """Whether value can follow the last good reading (None: no reading yet)."""
    if value is None or value <= 0:
        return False
    if last is None:
        return True
    return last <= value <= last + max(last, 1_000_000) * MAX_JUMP


def per_hour(gained, seconds):
    return gained * 3600 / seconds if seconds > 0 else 0


class Tally:
    """How often each thing happened in a run, and the last few of them as (seconds since start, event, info)."""

    def __init__(self, last=200):
        self.counts, self.last = {}, deque(maxlen=last)
        self._lock = threading.Lock()  # the watches log from threads of their own

    def add(self, t, event, info):
        key = {"home": f"home_{info.get('how')}", "vicious": f"vicious_{info.get('result')}"}.get(event, event)
        with self._lock:
            self.counts[key] = self.counts.get(key, 0) + 1
            self.last.append((t, event, info))


class HoneyMeter:
    """Good honey readings over a run, as (seconds since start, honey). Of many, only some older ones are kept."""

    def __init__(self):
        self.readings = []
        self.ignored = 0
        self.doubted = []     # the last readings, all ignored, that fit each other
        self.base = None      # the reading that gained counts from
        self.before = (0, 0)  # (honey, seconds) made before that one

    def add(self, t, value):
        """Keep the reading if it is believable; returns whether it was kept."""
        last = self.readings[-1][1] if self.readings else None
        if not believable(last, value):
            if value is None or not self._agree(value):
                self.ignored += value is not None
                return False
            self._begin_again(value)
        self.doubted = []
        self.readings.append((round(t, 1), int(value)))
        self.base = self.base or self.readings[-1]
        if len(self.readings) > MOST_READINGS:
            r, old = self.readings, len(self.readings) // 2
            self.readings = r[:1] + r[1:old:2] + r[old:]  # the chart shows the last hours, so those stay whole
        return True

    def _agree(self, value):
        """Whether this ignored reading and those just before it say the same thing. Otherwise a single misread that was
        believed, or honey spent in a pause, would be the last reading of a run of days."""
        if value <= 0:
            return False
        self.doubted = [*self.doubted, value] if self.doubted and believable(self.doubted[-1], value) else [value]
        return len(self.doubted) >= AGREE

    def _begin_again(self, value):
        """The counter really is at value. One reading alone above it was a misread. Else it was right until now: what
        was made by then counts, and from here it counts anew."""
        if self.readings[-1][1] > value and (len(self.readings) < 2 or self.readings[-2][1] <= value):
            wrong = self.readings.pop()
            if self.base == wrong:
                self.base = None
            if self.base and believable(self.readings[-1][1], value):
                return
        self.before, self.base = (self.gained, self.seconds), None

    @property
    def gained(self):
        return self.before[0] + (self.readings[-1][1] - self.base[1] if self.base else 0)

    @property
    def seconds(self):
        return self.before[1] + (self.readings[-1][0] - self.base[0] if self.base else 0)

    @property
    def rate(self):
        """Honey per hour between the first and last good readings."""
        return per_hour(self.gained, self.seconds)

    def summary(self):
        first = self.readings[0][1] if self.readings else None
        last = self.readings[-1][1] if self.readings else None
        return {"honey_start": first, "honey_end": last, "honey_gained": self.gained,
                "measured_seconds": self.seconds, "honey_per_hour": round(self.rate),
                "readings": self.readings, "ignored_reads": self.ignored}


class DayTimes:
    """What time of day it was at each second of a run, whose clock stands still in a pause: marks are [run seconds,
    unix time], and from one to the next both go on alike."""

    def __init__(self, began):
        self.marks = [[0.0, began]]
        self._lock = threading.Lock()  # the watches log from threads of their own

    def look(self, t, unix):
        """The run is at t and it is unix now. A new mark when the two have come apart since the last."""
        with self._lock:
            t0, unix0 = self.marks[-1]
            if t < t0 or abs((unix - unix0) - (t - t0)) <= 1:
                return
            if t - t0 < 0.05:  # it still stands still
                self.marks[-1] = [t, unix]
            else:
                self.marks.append([t, unix])


def read_honey(read, wait, tries=3, gap=0.3):
    """The middle of a few honey reads (read() -> int or None); None if none could be read."""
    values = []
    for i in range(tries):
        v = read()
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            values.append(v)
        if i < tries - 1:
            wait(gap)
    return int(statistics.median_low(values)) if values else None


def short(n):
    for suffix, size in (("Q", 1e15), ("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(n) >= size:
            return f"{n / size:.2f}{suffix}"
    return f"{n:,.0f}"


def hunted(events):
    """What the hunts for the Vicious Bee came to, by a Tally's counts: "1 defeated in 3 hunts", or "" without any."""
    hunts = sum(n for what, n in events.items() if what.startswith("vicious_"))
    return f"{events.get('vicious_defeated', 0)} defeated in {hunts} hunt{'' if hunts == 1 else 's'}" if hunts else ""


def lasted(seconds):
    """A time in whole minutes, in words."""
    minutes = round(seconds / 60)
    return "less than a minute" if minutes < 1 else f"{minutes} minute{'' if minutes == 1 else 's'}"


def run_name():
    """What the file of a run that starts now is called."""
    return f"run_{time.strftime('%Y%m%d_%H%M%S')}.json"


def save_run(summary, folder=None, name=None, indent=1):
    """Write the run's summary to bss_macro_runs/<name>; returns the path. Beside it first and then in its place: with
    the power gone in the middle, the one from before is still whole."""
    folder = Path(folder or RUNS_DIR)
    folder.mkdir(exist_ok=True)
    path = folder / (name or run_name())
    new = path.with_suffix(".new")
    new.write_text(json.dumps(summary, indent=indent), encoding="utf-8")
    for tries_left in (3, 2, 1, 0):
        try:
            os.replace(new, path)
            return path
        except PermissionError:  # the tracker or a virus scanner is reading it just now
            if not tries_left:
                raise
            time.sleep(0.1)


def newest_run(folder=None):
    """(what is in the file of the last run, when it was written), or None: there is none, or it can't be read."""
    try:
        path = max(Path(folder or RUNS_DIR).glob("run_*.json"), key=lambda p: p.name)
        run = json.loads(path.read_text(encoding="utf-8"))
        return (run, path.stat().st_mtime) if isinstance(run, dict) else None
    except (OSError, ValueError):
        return None


# -- uptime

def uptime(seconds):
    """"3d 4h 12m", "4h 12m", "12m": whole minutes that are over."""
    minutes = int((max(0, seconds) + 0.001) // 60)
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    return (f"{days}d " if days else "") + (f"{hours}h " if days or hours else "") + f"{minutes}m"


def past_runs(folder=None):
    """(seconds of all runs saved so far, those of the last one or None). Damaged files are left out."""
    total, last = 0.0, None
    for path in sorted(Path(folder or RUNS_DIR).glob("run_*.json")):  # by name is by time
        try:
            seconds = json.loads(path.read_text(encoding="utf-8"))["minutes"] * 60.0
        except (OSError, ValueError, LookupError, TypeError):
            continue
        if math.isfinite(seconds) and seconds >= 0:
            total, last = total + seconds, seconds
    return total, last


class Uptime:
    """The time of all runs and of this one, on the run's clock now(), which stands still in a pause. As long as the run
    is on (with ...) it says both every SAY_S and calls save() every SAVE_S, on a thread of its own, so that no key is
    held too long over it. before: the seconds of the runs before this one, read before this one has a file."""

    SAY_S, SAVE_S = 600, 300

    def __init__(self, now, log, save=lambda: None, before=0.0):
        self.now, self.log, self.save, self.before = now, log, save, before
        self.start = self.said = self.saved = now()
        self._over, self._thread = threading.Event(), None

    def session(self):
        return self.now() - self.start

    def total(self):
        return self.before + self.session()

    def say(self):
        """The line the tracker goes by. Total first."""
        self.said = self.now()
        self.log("uptime", total=uptime(self.total()), session=uptime(self.session()))

    def due(self):
        """There is something new to save: at the next look, on the thread that does it."""
        self.saved = -math.inf

    def look(self):
        """Do what is due. The line first: it doesn't depend on the disk."""
        now = self.now()
        if now - self.said >= self.SAY_S:
            self.say()
        if now - self.saved >= self.SAVE_S:
            self.saved = now  # first: when it fails, not again at once
            self.save()

    def _loop(self):
        while not self._over.wait(2):
            try:
                self.look()
            except Exception:  # the next one may work: the run goes on
                pass

    def __enter__(self):
        self.say()
        self.due()  # so that the run has a file from the start
        self._thread = threading.Thread(target=self._loop, name="uptime", daemon=True)
        self._thread.start()
        return self

    def stop(self):
        """Nothing is said or saved by itself any more."""
        self._over.set()
        if self._thread:
            self._thread.join(5)

    def __exit__(self, *_exc):
        self.stop()
        return False


_SAID = re.compile(r"\s*[\d.]+s  uptime +total=([\ddhm ]+), session=([\ddhm ]+?)\s*$")


def _seconds(text):
    return sum(int(n) * {"d": 86400, "h": 3600, "m": 60}[unit] for n, unit in re.findall(r"(\d+)([dhm])", text))


class UptimeShown:
    """The uptimes as the tracker shows them. It goes by the run's own lines (heard) and counts on by itself between
    two of them, unless it is to stand still."""

    def __init__(self, now=time.monotonic):
        self.now = now
        self.running = self.still = False
        self.total, self.session = None, None  # as of self.at, in seconds; None: not known
        self.at, self.sure = 0.0, False        # sure: the run said so itself

    def _on(self):
        return self.now() - self.at if self.running and not self.still else 0

    def read(self):
        """(total, this session or the last one) in seconds."""
        on = self._on()
        return tuple(None if s is None else s + on for s in (self.total, self.session))

    def _set(self, total, session):
        self.total, self.session, self.at = total, session, self.now()

    def begin(self):
        """A run starts."""
        total = self.read()[0]
        self.running, self.still, self.sure = True, False, False
        self._set(total, 0)

    def heard(self, line):
        """A line of the run's log. Returns whether it was one about the uptime."""
        m = _SAID.match(line)
        if m:
            self.sure = True
            self._set(_seconds(m[1]), _seconds(m[2]))
        return bool(m)

    def stand_still(self, still=True):
        """While the run is paused; and on again with False."""
        self._set(*self.read())
        self.still = still

    def end(self):
        """The run is over: what it came to stays."""
        self._set(*self.read())
        self.running = self.still = False

    def found(self, total, last):
        """past_runs() as it was read. A run that is on knows better: its own file may be among them."""
        if not self.running:
            self._set(total, last)
        elif not self.sure:
            self._set(total + self.read()[1], self.read()[1])
