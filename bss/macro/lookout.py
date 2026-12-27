"""Looks at the screen while the character keeps walking in a field.

Standing still for every look took a quarter to a third of a gather (2026-12-23). So two threads look instead. The
first takes a picture every EVERY seconds and works out where the character may stand (sprinkler.SprinklerSight.places),
its Haste and, from above, the tokens and the buffs that are on; as that takes a moment, every answer goes with the time of its picture
(sprinkler.Track.take). The second reads what only has to be known every few seconds: the bag, whether the game is still
connected, the fields in the message feed and, when asked to, whether this is the hive.

Neither presses a key or clicks, or writes to the log. They live as long as the stay in the field. Whatever goes wrong
in them counts as a look that saw nothing; when the pictures stop coming (asleep), the character stands still for its
looks again, as it does without a lookout.
"""

import threading
import time
from collections import deque

# Seconds from one picture to the next. HURRY: when one is waited for; OFTEN: while tokens are walked to, some of which
# are gone after 4 seconds
EVERY, HURRY, OFTEN = 0.8, 0.25, 0.35
# A picture shows what the keys did up to this many seconds earlier. Lookout.late, in the log at the end of a stay, is
# what it really was too little (above 0) or too much. (2026-12-23: with 0.035 it said 92 and 107 ms in two stays. In
# pretend stays with pictures known to be 100 ms late it says 95 to 117.)
LATE = 0.13
ASLEEP = 3.0
# How often each thing is read, in seconds. hive: only while the sprinkler isn't seen (doubtful). night: nothing is read
# unless Vicious Bees are hunted (vicious.py); after "disconnected", whose picture may do for it. honey: for the first
# time after that long, as it is also counted when a stay begins
READ = {"bag": 2.0, "disconnected": 4.0, "night": 4.0, "fields": 6.0, "hive": 4.0, "honey": 300.0}


class Lookout:
    """make_eyes() gives look() -> (places, Haste as HasteReader reads it, tokens.Tokens, and maybe the buffs as
    buffbar.BuffBar reads them) or None; make_reader() gives read(name), name as in READ. Both are called on the thread that uses what they give, as ScreenDriver wants it."""

    def __init__(self, make_eyes, make_reader, now=time.perf_counter):
        self.make_eyes, self.make_reader, self.now = make_eyes, make_reader, now
        self.hurry = self.often = self.doubtful = False
        self.pictures = deque(maxlen=20)  # (when it was taken, places, Haste, tokens, maybe buffs), not taken in yet
        self.last = None                  # when the last one was
        self.facts = {}                   # name -> (when it was read, what it said)
        self.taken = self.seen = 0
        self.lags = deque(maxlen=400)
        self.error = None
        self._stop, self._threads = threading.Event(), []

    # -- main thread
    def start(self):
        self.last = self.now()  # time to wake up in
        for name, work in (("field eyes", self._look), ("field reader", self._read)):
            thread = threading.Thread(target=work, name=name, daemon=True)
            self._threads.append(thread)
            thread.start()
        return self

    def stop(self):
        """Ends both; one that is in the middle of a look ends after it."""
        self._stop.set()
        for thread in self._threads:
            thread.join(0.5)

    def asleep(self):
        return self._stop.is_set() or self.last is None or self.now() - self.last > ASLEEP

    def news(self):
        """The pictures looked through since the last call, oldest first."""
        out = []
        while self.pictures:
            out.append(self.pictures.popleft())
        return out

    def fact(self, name, newer_than=None, within=None):
        """(when, what) was last read, or None: not yet, not since newer_than, or not in the last `within` seconds."""
        found = self.facts.get(name)
        if not found or newer_than is not None and found[0] <= newer_than or \
                within is not None and self.now() - found[0] > within:
            return None
        return found

    @property
    def late(self):
        """How many milliseconds later than reckoned the pictures show the character, by the glimpses while walking."""
        lags = sorted(self.lags)
        return round(1000 * lags[len(lags) // 2]) if len(lags) >= 10 else None

    # -- the threads
    def _look(self):
        look = None
        while not self._stop.is_set():
            began = self.now()
            try:
                look = look or self.make_eyes()
                found = look()
                if found:
                    self.pictures.append((began - LATE, *found))
                    self.last = self.now()
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
            while not self._stop.is_set():  # hurry may be asked for meanwhile
                left = began + (HURRY if self.hurry else OFTEN if self.often else EVERY) - self.now()
                if left <= 0:
                    break
                self._stop.wait(min(0.1, left))
            self._stop.wait(0.05)

    def _read(self):
        read, due = None, {**dict.fromkeys(READ, 0.0), "honey": self.now() + READ["honey"]}
        while not self._stop.wait(0.2):
            for name, every in READ.items():
                began = self.now()
                if self._stop.is_set() or began < due[name] or name == "hive" and not self.doubtful:
                    continue
                due[name] = began + every
                try:
                    read = read or self.make_reader()
                    said = read(name)
                    if said is not None:  # can't tell: what was read before still counts
                        self.facts[name] = began, said
                except Exception as e:
                    self.error = f"{type(e).__name__}: {e}"
