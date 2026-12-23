"""Honey per hour for a macro run: read the honey counter at the start and after every convert,
keep only believable readings, and save a summary of the run.

The macro never spends honey, so the counter only goes up. A reading lower than the last good one, or
far higher (OCR dropping or doubling a digit), is ignored. Each reading takes the middle of a few
quick reads, so one bad read can't win.
"""

import json
import statistics
import time
from pathlib import Path

from bss.paths import HERE

RUNS_DIR = HERE / "bss_macro_runs"
MAX_JUMP = 0.5  # a new reading more than 50% above the last good one is a misread


def believable(last, value):
    """Whether value can follow the last good reading (None: no reading yet)."""
    if value is None or value <= 0:
        return False
    if last is None:
        return True
    return last <= value <= last + max(last, 1_000_000) * MAX_JUMP


def per_hour(gained, seconds):
    return gained * 3600 / seconds if seconds > 0 else 0


class HoneyMeter:
    """Good honey readings over a run, as (seconds since start, honey)."""

    def __init__(self):
        self.readings = []
        self.ignored = 0

    def add(self, t, value):
        """Keep the reading if it is believable; returns whether it was kept."""
        last = self.readings[-1][1] if self.readings else None
        if not believable(last, value):
            if value is not None:
                self.ignored += 1
            return False
        self.readings.append((round(t, 1), int(value)))
        return True

    @property
    def gained(self):
        return self.readings[-1][1] - self.readings[0][1] if len(self.readings) > 1 else 0

    @property
    def seconds(self):
        return self.readings[-1][0] - self.readings[0][0] if len(self.readings) > 1 else 0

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


def lasted(seconds):
    """A time in whole minutes, in words."""
    minutes = round(seconds / 60)
    return "less than a minute" if minutes < 1 else f"{minutes} minute{'' if minutes == 1 else 's'}"


def save_run(summary, folder=None):
    """Write the run's summary to bss_macro_runs/run_<time>.json; returns the path."""
    folder = Path(folder or RUNS_DIR)
    folder.mkdir(exist_ok=True)
    path = folder / f"run_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return path
