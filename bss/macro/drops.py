"""What was picked up at a machine of Beesmas, counted from the game's own messages.

The things a machine drops lie on the ground and have to be walked over, and whether that worked shows only in the feed
at the bottom right: "+1 Treat (from Cactus Field)". FeedWatch reads it on a thread of its own while errands.py walks,
and Drops keeps count. Nothing in here presses a key.

A line stays for some seconds, so it is read many times, each time with other slips. Counting one too few only costs a
second walk; one too many would hide that something was left behind. In doubt it therefore doesn't count.
"""

import difflib
import re
import threading
import time
from collections import Counter

from bss.macro.fieldcheck import field_in_line
from bss.tracker.data import ITEMS

EVERY = 0.1       # seconds between two looks; each takes about 0.4
SAME_ROW = 12     # pixels; rows are 31 apart in a window 1009 high
SURE_LOOKS = 2    # a line that doesn't say where it is from, or a changed amount, could be a slip: so often to believe it
MOST_ROWS = 12    # of the new lines kept for the log
NO_ITEMS = ("honey", "pollen", "bond", "haste", "boost", "nectar", "blessing")

# "+1 ", "+l ", "+1,354 ", "+1Treat"
_AMOUNT = re.compile(r"^\W{0,3}([\dlIO|][\dlIO|.,]*(?=\s)|\d[\d.,]*)\s*(.+)$")
# " (from Cactus Field)", with other brackets, or with some letters of "from" or the bracket lost
_SOURCE = re.compile(r"\s*[({\[]\s*(?:[ft]?r?[o0]m\s*)?(.*)$|\s+\S?[ft]rom\s+(.*)$", re.IGNORECASE)


def _letters(text):
    return re.sub("[^a-z]", "", text.lower())


def _alike(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def _stem(name):
    """Its letters, one or many ("Blueberries" is the Blueberry), with those that look alike as one: "OiI" is Oil."""
    letters = _letters(name.translate(str.maketrans("1|!0", "lllo")))
    return re.sub("ies$", "y", letters).rstrip("s").replace("i", "l")


_KNOWN = {_stem(item): item for item in ITEMS if item != "Honey"}


def _known(name):
    """The item from the tracker's list that is meant, or None: the list has only what recipes need."""
    key = _stem(name)
    near = [key] if key in _KNOWN else difflib.get_close_matches(key, _KNOWN, 1, 0.85)
    return _KNOWN[near[0]] if near else None


def _split(text):
    """(amount, name, source or None) of a line that begins like "+1 Treat", whatever it is that was gained; or None.
    source "": it named one, but that can't be read."""
    m = _AMOUNT.match(text.strip())
    if not m:
        return None
    amount = int(re.sub("[.,]", "", m[1].translate(str.maketrans("lI|O", "1110"))))
    name, source = m[2], None
    found = _SOURCE.search(name)
    if found:
        name, source = name[:found.start()], (found[1] or found[2] or "").strip(" )}]")
    elif name[-1] in ")}]":
        source = ""
    if source is None and "+" not in text[:3]:  # a chat line can begin with a number too
        return None
    name = " ".join(re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", name).split())
    return (amount, name, source) if name else None


def parse_gain(text):
    """(amount, item, source or None) from a line such as "+1 Treat (from Cactus Field)"; None for any other line, and
    for what is no item: honey, Haste, bond..."""
    gain = _split(text)
    if not gain:
        return None
    amount, name, source = gain
    item = _known(name)
    if not item:  # "Hone", "White Pollen"; but not Honeysuckle
        if any(_alike(_letters(part), word) >= 0.8 for part in (name, name.split()[-1]) for word in NO_ITEMS):
            return None
    return amount, item or name, source


def _same(a, b):
    """Whether two texts are readings of the same line. Compared part by part, as "(from Stockings)" is most of one."""
    one, other = _split(a), _split(b)
    if not one or not other:
        return one is other and _alike(_letters(a), _letters(b)) >= 0.8
    return one[0] == other[0] and _alike(_letters(one[1]), _letters(other[1])) >= 0.8 and \
        _alike(_letters(one[2] or ""), _letters(other[2] or "")) >= 0.6


def one_look(rows):
    """rows: [(y, text)], in which each line shows up to three times (see fieldcheck.feed_rows). One (amount, name,
    source, text) for each line; name None: it isn't an item."""
    lines, top = [], None
    for y, text in sorted(rows, key=lambda row: row[0]):
        if top is None or y - top >= SAME_ROW:
            lines.append([])
            top = y
        lines[-1].append(text)
    out = []
    for texts in lines:
        found = [(parse_gain(text), text) for text in texts]
        often = Counter(gain for gain, _text in found)

        def worth(reading):
            gain, _text = reading
            return (gain is not None, bool(gain and gain[2]), bool(gain and _known(gain[1])), often[gain])
        gain, text = max(found, key=worth)
        out.append((*(gain or (0, None, None)), text))
    return out


class _Seen:
    """One item: in how many looks, the most lines with it in one of them, and how often each amount was read."""

    def __init__(self):
        self.looks, self.rows, self.amounts = 0, 0, Counter()

    def sure_amounts(self):
        return [a for a, n in self.amounts.items() if n >= SURE_LOOKS]


class Drops:
    """words: one of them is in the source of what counts ("stockings"). by: "pieces" on the ground, whatever amount
    each gave; or "amount", for a machine that gives so many of one thing. only: a word every item that counts has."""

    def __init__(self, words, by="pieces", only=""):
        self.words, self.by, self.only = words, by, only
        self.looks = 0        # since E
        self.new_rows = []    # as they were read. For the log here only: other players' names can be in them
        self._pressed = None
        self._before = []     # the lines that were there before E
        self._names, self._elsewhere = [], set()
        self._sure, self._maybe = {}, {}
        self._lock = threading.Lock()

    def press(self, t):
        """E goes down now. Without the lock: nothing may hold that up."""
        self._pressed = t

    def add(self, t, rows):
        """One look; t: when it began."""
        lines = one_look(rows)
        with self._lock:
            lines = [(amount, name and self._name(name), source, text) for amount, name, source, text in lines]
            if self._pressed is None or t < self._pressed:
                self._before += lines
                return
            self.looks += 1
            sure, maybe = {}, {}
            for amount, name, source, text in lines:
                self._keep(name, text)
                if name is None:
                    if "beequip" in _letters(text) and not any("beequip" in _letters(b[3]) for b in self._before):
                        maybe.setdefault("Beequip", []).append(1)  # not the line itself: a player's name can be in it
                elif self.only and self.only not in _letters(name):
                    pass
                elif source is None:
                    if not any(b[1] == name for b in self._before):
                        maybe.setdefault(name, []).append(amount)
                elif not self._ours(source):
                    self._elsewhere.add(name)
                elif not any(b[:2] == (amount, name) and b[2] and self._ours(b[2]) for b in self._before):
                    sure.setdefault(name, []).append(amount)
            for found, seen in ((sure, self._sure), (maybe, self._maybe)):
                for name, amounts in found.items():
                    item = seen.setdefault(name, _Seen())
                    item.looks += 1
                    item.rows = max(item.rows, len(amounts))
                    item.amounts.update(set(amounts))

    def _name(self, name):
        """As it was first read: one that isn't in the tracker's list comes a little different each time."""
        if name not in _KNOWN.values():
            for other in self._names:
                if _alike(_stem(name), _stem(other)) >= 0.8:
                    return other
        if name not in self._names:
            self._names.append(name)
        return name

    def _ours(self, source):
        if field_in_line(f"from {source}"):
            return False
        text = _letters(source)
        return any(w in text or any(_alike(w, text[i:i + len(w)]) >= 0.8 for i in range(max(1, len(text) - len(w) + 1)))
                   for w in self.words)

    def _keep(self, name, text):
        if len(self.new_rows) >= MOST_ROWS or name is None and _split(text):  # honey and the like
            return
        if not any(_same(text, known) for known in (*(b[3] for b in self._before), *self.new_rows)):
            self.new_rows.append(text)

    def _counted(self):
        """{name: _Seen} of what counts. A line without a source does when it was there twice, and nothing says that
        this item came from elsewhere; one with a name that isn't in the tracker's list when it was there twice. That
        may be the Beequip, which then doesn't count for a line of its own."""
        strange = {name for name in self._sure if name not in _KNOWN.values()}
        sure = {name: s for name, s in self._sure.items() if name not in strange or s.looks >= SURE_LOOKS}
        named = any(_alike(_stem(name), "treat") < 0.8 for name in strange & sure.keys())
        return {**{name: s for name, s in self._maybe.items()
                   if s.looks >= SURE_LOOKS and name not in self._elsewhere and not (name == "Beequip" and named)},
                **sure}

    def _of(self, item):
        amounts = item.sure_amounts()
        return max(item.rows, len(amounts) if self.by == "pieces" else max(amounts, default=0))

    def count(self):
        with self._lock:
            return sum(map(self._of, self._counted().values()))

    def items(self):
        """[(name, how many)]"""
        with self._lock:
            return [(name, max(self._of(s), max(s.sure_amounts(), default=0) or s.amounts.most_common(1)[0][0]))
                    for name, s in self._counted().items()]


class FeedWatch:
    """Reads the feed for drops (a Drops) while it is entered. make_look() gives look() -> fieldcheck.feed_rows, or None
    when nothing could be read; both are called on the watch's thread. paused(): the run is, and nothing is read."""

    def __init__(self, make_look, drops, now=time.perf_counter, paused=lambda: False):
        self.make_look, self.drops, self.now, self.paused = make_look, drops, now, paused
        self._quit, self._thread = threading.Event(), None

    def press(self):
        self.drops.press(self.now())

    def settled(self, enough, wait, most=1.5):
        """Give the last lines time to be read (twice), through wait(seconds), unless enough were counted."""
        until = self.now() + most
        while self.drops.count() < enough and self.now() < until:
            wait(0.2)

    def _loop(self):
        look = None
        while not self._quit.wait(EVERY):
            if self.paused():
                continue
            try:
                look = look or self.make_look()
                t = self.now()
                rows = look()
                if rows is not None and not self.paused():
                    self.drops.add(t, rows)
            except Exception:  # a failed look is just skipped
                pass

    def __enter__(self):
        self._thread = threading.Thread(target=self._loop, name="feed watch", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._quit.set()
        self._thread.join(1)
        return False
