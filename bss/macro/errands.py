"""Errands: walk somewhere, do one thing there, walk home. Quest givers, dispensers, the machines of Beesmas, field
boosters and the Ant Challenge.

The ways and what to do there are Natro Macro's (submacros/natro_macro.ahk, GPL-3.0, NatroTeam/NatroMacro
commit 094f9c7: nm_gotoQuestgiver, nm_BlueberryDis, nm_GlueDis, nm_toBooster, nm_Ant, nm_Stockings and
the like). Natro presses E as soon as it sees an E button; here the prompt's text is read first and E is
pressed only when it names the very thing that was walked to (bss/data/errands.json has the words). Every prompt
read is logged as it was read, so the words can be put right after a first look in the game.

Nothing is ever bought: a prompt or dialog that asks for tickets, honey or Robux is left alone. Two things use
up an item, each behind its own setting: the Glue Dispenser (one Gumdrop) and the Ant Challenge (one Ant Pass).
A Memory Match costs honey or snowflakes; each is behind its own setting too, and has its own judge (memory.py).

A trip starts on the hive pad with an empty bag and may end in a reset, which would empty the bag. Only the Honey
Wreath wants a bag with something in it (WreathTask). ctx is the macro's (see live.py) with settings, errands,
prompt(), frame(), ocr(frame), click, drag, wheel and now().
"""

import functools
import json
import math
import os
import re
import tempfile
import time
import zlib
from collections import namedtuple
from contextlib import contextmanager, nullcontext
from pathlib import Path

from bss.core.contracts import StopRequested
from bss.macro.drops import Drops
from bss.macro.engine import Task, TaskFailed
from bss.macro.fieldcheck import feed_lines
from bss.macro.quests import beesmas_name, giver_name
from bss.macro.routes import ROUTES_DIR, RouteError, RouteFailed, all_route_names, load_route
from bss.macro.session import lasted
from bss.macro.settings import sprinkler_of
from bss.macro.died import Died, expected
from bss.macro.tasks import (FULL_BAG, RESET_BAG, ConvertTask, after_death, at_hive, note, orient_at_hive, read_bag, reset_to_hive,
                             walk_home)
from bss.paths import HERE
from bss.tracker import inventory_grid
from bss.tracker.inventory_scan import INVENTORY_BUTTON, button_says, inventory_layout
from bss.tracker.ocr_parse import _names_and_numbers

try:
    import msvcrt
except ImportError:  # not Windows: no lock between processes
    msvcrt = None

DATA = Path(__file__).resolve().parent.parent / "data" / "errands.json"
STATE_FILE = HERE / "bss_macro_state.json"
RETRY_S = 600         # after a trip that didn't work out
MOST_RETRY_S = 4 * 3600  # it doubles with every trip in a row that didn't, up to this
QUEST_RETRY_S = 3600  # the same for a giver, a booster or the ants: a quest stands still meanwhile
FULL_S = 24 * 3600    # as many Ant Passes as it gives: so long, unless the macro uses one before
NO_GUMDROP_S = 3600   # none in the inventory: no need to look again soon
MAX_WAIT_S = 24 * 3600  # no errand waits longer than 22 h
SHORT_WAY_BEES = 25   # Natro's HiveBees > 25 ways
DISPENSERS = ("wealth_clock", "ant_pass", "blueberry", "strawberry", "glue")  # of several ready ones the first here
# The machines of Beesmas that are visited like a dispenser, the ones that are ready soonest again first
MACHINES = ("stockings", "feast", "gingerbread", "snow_machine", "candles", "samovar", "lid_art", "gummy_beacon")
LOCKED_S = 2 * 3600   # a machine whose quest isn't done
PATIENCE_S = 1800     # so long a machine waits for the next time home, before it ends a stay in a field


# ------------------------------------------------------------------ when each errand is due

class ErrandState:
    """When each errand was last done and is next due, in bss_macro_state.json (seconds since 1970).

    Survives a damaged file (its unusable parts count as never done), a file that can't be written (this
    process still knows) and a clock that was set back (the wait then starts again, instead of lasting until
    the clock has caught up). Two processes can use the file at once: each entry is written on its own over
    what the file holds at that moment, under a lock, and the file is replaced in one step."""

    SLACK = 120  # seconds a time may lie in the future before the clock is taken to have been set back

    def __init__(self, path=None):
        self.path = Path(path or STATE_FILE)
        self.mine = {}  # name -> (done, next) as this process wrote it
        self.my_talks = {}  # giver -> (quest, when) of this process
        self.my_planters = {}  # as this process wrote them

    def due(self, name, now):
        return self.wait_left(name, now) <= 0

    def wait_left(self, name, now):
        entry = self._entry(name, now)
        return max(0.0, entry[1] - now) if entry else 0.0

    def late(self, name, now):
        """Seconds since it has been ready; below 0: not yet."""
        entry = self._entry(name, now)
        return now - entry[1] if entry else math.inf

    def mark(self, name, now, wait=None):
        """Done (or tried) now; due again after wait seconds (None: its usual time)."""
        wait = usual_wait(name) if wait is None else wait
        self._keep(name, now, min(MAX_WAIT_S, max(0.0, float(wait))))

    # -- quests that may have been handed in
    def talked(self, giver, quest, now):
        """The macro has talked to this giver about a finished quest. Whether that handed it in shows in the quest
        menu later, maybe only in the next run: the way home can fail, and the run can be stopped before the look."""
        self.my_talks[giver] = (quest, float(now))
        self._save(lambda data: {"talks": {**self._talks(data), giver: {"quest": quest, "t": float(now)}}})

    def talks(self):
        """{giver: (quest, when, whether in this run)} of the talks whose outcome isn't known yet."""
        try:
            saved = self._talks(self._load())
        except OSError:
            saved = {}
        return {**{g: (e["quest"], e["t"], False) for g, e in saved.items()},
                **{g: (quest, when, True) for g, (quest, when) in self.my_talks.items()}}

    def talk_settled(self, giver):
        """What came of the talk is known. False: the file still has it and can't be changed, so the next run would
        come across it again."""
        self.my_talks.pop(giver, None)
        try:
            if giver not in self._talks(self._load()):
                return True
        except OSError:
            return False
        return self._save(lambda data: {"talks": {g: e for g, e in self._talks(data).items() if g != giver}})

    @staticmethod
    def _talks(data):
        talks = data.get("talks")
        return {g: e for g, e in talks.items() if isinstance(e, dict) and isinstance(e.get("quest"), str)
                and isinstance(e.get("t"), (int, float)) and math.isfinite(e["t"])} if isinstance(talks, dict) else {}

    # -- what is known of the planters (planters.py)
    def planter(self, key):
        """The record kept under that key ("Candy Planter@Pine Tree"), or None: never seen."""
        try:
            saved = self._planters(self._load()).get(key)
        except OSError:
            saved = None
        mine = self.my_planters.get(key)
        return dict(max((r for r in (mine, saved) if r), key=lambda r: r["seen"])) if mine or saved else None

    def keep_planter(self, key, record):
        """False: it can't be written, so the next run won't know."""
        self.my_planters[key] = dict(record)
        return self._save(lambda data: {"planters": {**self._planters(data), key: dict(record)}})

    @staticmethod
    def _planters(data):
        """The records that can be used: "is" says what is known, the others are times ("placed" and "grown" can be None)."""
        def when(v):
            return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        kept = data.get("planters")
        return {k: r for k, r in kept.items() if isinstance(r, dict) and r.get("is") in ("standing", "free", "doubt")
                and when(r.get("seen")) and when(r.get("next")) and all(r.get(n) is None or when(r[n]) for n in
                ("placed", "grown")) and isinstance(r.get("misses", 0), int)} if isinstance(kept, dict) else {}

    # -- when the mobs were beaten
    MOBS_S = 3600  # none takes longer to come back

    def mobs(self, now):
        """{(mob, field): when it was last fought there}, of the last hour."""
        try:
            kept = self._load().get("mobs")
        except OSError:
            kept = None
        out = {}
        for name, at in kept.items() if isinstance(kept, dict) else ():
            mob, _at, field = name.partition("@")
            if field and isinstance(at, (int, float)) and not isinstance(at, bool) and 0 <= now - at < self.MOBS_S:
                out[mob, field] = float(at)
        return out

    def keep_mobs(self, times):
        return self._save(lambda data: {"mobs": {f"{mob}@{field}": round(float(at)) for (mob, field), at in times.items()}})

    # -- how fast things come in (easiest.py)
    def paces(self):
        """{"blue petals@Clover": (amount, minutes)}, as far as they can be used."""
        try:
            kept = self._load().get("paces")
        except OSError:
            kept = None
        return {k: (e["amount"], e["minutes"]) for k, e in kept.items() if isinstance(e, dict) and all(
            isinstance(e.get(n), (int, float)) and not isinstance(e[n], bool) and math.isfinite(e[n]) and e[n] >= 0
            for n in ("amount", "minutes")) and 0 < e["minutes"] <= 1440} if isinstance(kept, dict) else {}

    def keep_pace(self, name, amount, minutes):
        """False: it can't be written; this run still knows it."""
        return self._save(lambda data: {"paces": {
            **(data["paces"] if isinstance(data.get("paces"), dict) else {}),
            name: {"amount": round(float(amount), 2), "minutes": round(float(minutes), 2)}}})

    # -- the file
    def _entry(self, name, now):
        try:
            saved = self._entries(self._load()).get(name)
        except OSError:
            saved = None
        found = [e for e in (self.mine.get(name), saved) if e]
        past = [e for e in found if e[0] <= now + self.SLACK]
        if past:
            return max(past, key=lambda e: e[0])
        if not found:
            return None
        self._keep(name, now, min(e[1] - e[0] for e in found))  # the clock was set back: start its wait again
        return self.mine[name]

    def _load(self):
        """The file's contents as a dict ({} if there is none or it is damaged). OSError: it can't be read now."""
        for again in range(10):
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
            except FileNotFoundError:
                return {}
            except (ValueError, RecursionError):
                return {}
            except OSError:  # being replaced by the other process at this very moment
                if again == 9:
                    raise
                time.sleep(0.02)

    @staticmethod
    def _entries(data):
        out = {}
        errands = data.get("errands")
        for name, e in errands.items() if isinstance(errands, dict) else ():
            pair = (e.get("done"), e.get("next")) if isinstance(e, dict) else (None, None)
            if all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in pair) \
                    and 0 <= pair[0] <= pair[1] <= pair[0] + MAX_WAIT_S:
                out[name] = pair
        return out

    def _keep(self, name, now, wait):
        self.mine[name] = (float(now), float(now) + wait)
        self._save(lambda data: {"errands": {**{k: {"done": d, "next": n} for k, (d, n) in self._entries(data).items()},
                                             name: dict(zip(("done", "next"), self.mine[name]))}})

    def _save(self, change):
        """Write what change(the file's contents) returns over them; False if it can't be written: this run still
        knows it, the next one goes and looks."""
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        try:
            with _locked(self.path):
                data = self._load()  # what the other process wrote meanwhile stays
                tmp.write_text(json.dumps({**data, **change(data)}, indent=1), encoding="utf-8")
                self._replace(tmp)
            return True
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False

    def _replace(self, tmp):
        for again in range(25):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError:  # Windows won't replace a file somebody is just reading
                if again == 24:
                    raise
                time.sleep(0.02)


@contextmanager
def _locked(path):
    """Only one process at a time. Windows lets go of the lock when a process dies; after 2 seconds go on
    without it, a stuck process mustn't hold up a run."""
    if msvcrt is None:
        yield
        return
    name = zlib.crc32(str(path.resolve()).lower().encode("utf-8"))
    try:
        f = open(Path(tempfile.gettempdir()) / f"bss_macro_state_{name:08x}.lock", "a+b")
    except OSError:
        f = None
    if f is None:
        yield
        return
    with f:
        have = False
        for _ in range(100):
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                have = True
                break
            except OSError:
                time.sleep(0.02)
        try:
            yield
        finally:
            if have:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


# ------------------------------------------------------------------ what a prompt says

@functools.lru_cache(maxsize=1)
def data():
    return json.loads(DATA.read_text(encoding="utf-8"))


def places():
    return data()["places"]


def memory():
    """memory.py, which builds on this file."""
    from bss.macro import memory
    return memory


def spoken(name):
    """A dispenser's name in a sentence. The Wealth Clock and the machines of Beesmas aren't called dispensers."""
    if name.startswith("memory:"):
        return memory().spoken(name)
    return name.replace("_", " ") + (" dispenser" if name in DISPENSERS and name != "wealth_clock" else "")


def ready_text(name):
    return f"{spoken(name)} {'are' if name in ('stockings', 'candles') else 'is'} ready"


def switched_on(settings):
    """The dispensers and machines to collect from, in the order they go in when several are ready. The Memory Matches
    last: they take the longest."""
    wanted, beesmas = settings.get("dispensers") or {}, settings.get("beesmas") or {}
    machines = [m for m in MACHINES if beesmas.get(m) is True
                and (m != "gummy_beacon" or settings.get("move") == "cannon")]  # there is no way there on foot
    chosen = [d for d in DISPENSERS if wanted.get(d) is True]
    return chosen[:len({"wealth_clock", "ant_pass"} & set(chosen))] + machines \
        + [d for d in chosen if d not in ("wealth_clock", "ant_pass")] + memory().switched_on(settings)


def usual_wait(name):
    place = places().get(name)
    return place["wait"] if place else RETRY_S


@functools.lru_cache(maxsize=1)
def _vocabulary():
    """Every word that matters or could be taken for one that does, and what it counts as."""
    d = data()
    words = {w for key in ("never", "neutral", "waiting", "never_beesmas", "locked") for w in d[key]}
    for p in d["places"].values():
        for groups in (p["words"], p.get("full", ()), p.get("none", ()), p.get("busy", ())):
            words.update(w for group in groups for w in group)
    return {**{w: w for w in words}, **d["alias"]}


@functools.lru_cache(maxsize=1)
def _against():
    return {*data()["never"], *data()["never_beesmas"]}


def _distance(a, b, most):
    """Letters to change, add or drop to get from a to b (more than most: just most + 1)."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return min(row[-1], most + 1)


@functools.lru_cache(maxsize=4096)
def _nearest(token):
    """The known words a token was most likely meant to be. Two that fit equally well are both returned: "blue"
    is one letter from "glue", so a word only counts for a place when it is the only one."""
    known = _vocabulary()
    if token in known:
        return frozenset({known[token]})
    best, found = 9, set()
    for word, meaning in known.items():
        room = 0 if len(word) <= 3 else 1 if len(word) <= 5 else 2
        d = _distance(token, word, room)
        if d <= room and d <= best:
            found = {meaning} if d < best else found | {meaning}
            best = d
    return frozenset(found)


_LOOKALIKE = str.maketrans("01|!5$8", "ollissb")


def _spellings(raw):
    """A token as letters: with digits read as the letters they look like, and with those round it dropped."""
    bare = re.sub(r"^[^a-z]+|[^a-z]+$", "", raw)
    return {re.sub(r"[^a-z]", "", v.translate(_LOOKALIKE)) for v in (raw, bare)} - {""} if bare else set()


def _meanings(text):
    """For every word of the text the set of known words it was perhaps meant to be, from the ones errands.json knows.
    Compared by letters, with one or two of them wrong; OCR also runs words together and splits them."""
    tokens = [s for s in map(_spellings, re.split(r"[^0-9a-z|!$]+", (text or "").lower())) if s]
    found, i = [], 0
    while i < len(tokens):
        near = [_nearest(t) for t in tokens[i]]
        if i + 1 < len(tokens):  # "Blue berry": one word, and then not also "blue"
            joined = {w for a in tokens[i] for b in tokens[i + 1] if len(a + b) >= 6 for w in _nearest(a + b)
                      if len(w) >= 6 and w not in {n for each in near for n in each}
                      and (len(w) > 6 or _distance(a + b, w, 1) <= 1)}  # "Rea the" is no "wreath"
            if joined:  # a word against it still counts: "Treat Sh p" is no "wreath" either
                near = [joined, *({t} for t in (*tokens[i], *tokens[i + 1]) if t in _against())]
                i += 1
        if not any(near):  # "TalktoBlackBear"
            near = [{meaning} for word, meaning in _vocabulary().items() if len(word) >= 4 and any(
                t.startswith(word) or t.endswith(word) or len(word) >= 5 and word in t for t in tokens[i])]
        found += near
        i += 1
    return found


def said(text):
    """(words surely in the text, words perhaps in it)."""
    found = _meanings(text)
    return {w for words in found if len(words) == 1 for w in words}, {w for words in found for w in words}


@functools.lru_cache(maxsize=None)
def _rivals(name):
    """What other places' prompts are known by: any of these in a prompt, and it isn't this place's."""
    place = places()[name]
    own = {w for groups in ("words", "full", "none", "busy") for group in place.get(groups, ()) for w in group}
    own.update(place.get("also", ()))
    return frozenset(w for p in places().values() for group in p["words"] for w in group) - own


# "1.68B Honey", "Spend 10 ...", "for 25 ...": a price, even with the word after the number misread. One is fine
# ("Spend 1 Ant Pass").
_PRICE = re.compile(r"\d[\d,. ]*\s*[kmbtq]?\s*h[o0]ney|\b(?:sp\w{1,4}|for|costs?|pay)\s+(?!1\s)\d")
_NUMBER = re.compile(r"(?<![a-z0-9|])\d[\d,.]*(?![a-z0-9|])|\d\d")  # any number, but not the digit in "5tockings"
# What a prompt of Beesmas would say only if it took something: "Donate Gumdrops to ...", "Fill ... with Royal Jelly".
# Those they are known by have none of it ("Dig into" is one word, or read as "in to").
_ASKS = re.compile(r"(?<!in )(?<![a-z0-9])(?:t[o0]|for|with|fill|refill|feed|insert|contribute|upgrade|repair|restock|unlock"
                   r"|gumdrops?|jelly|coconuts?|vials?|[a-z]*berr(?:y|ies))(?![a-z0-9])")
_CLOCK = r"([0-9oil|sb]{1,2})\s?[%s]\s?([0-9oil|sb]{2})(?:\s?[%s]\s?([0-9oil|sb]{2}))?(?![0-9a-z])"
_IN_BRACKETS = re.compile(r"(?<![0-9a-z])" + _CLOCK % (":;.,", ":;.,"))
_ANYWHERE = re.compile(r"(?<![0-9a-z])" + _CLOCK % (":;", ":;"))
_UNITS = re.compile(r"(\d+)\s*(d|h|m|s)(?:ays?|ours?|rs?|in(?:ute)?s?|ec(?:ond)?s?)?(?![a-z])")
_DIGITS = str.maketrans("oil|sb", "011158")


def read_wait(text, most=MAX_WAIT_S):
    """Seconds until ready, from "(3:12:05)", "(45:10)", "in 45m" or "1h 20m". None: no time in it, or one that
    can't be right (more than `most`: a digit misread)."""
    low = (text or "").lower()
    bracket = low.split("(", 1)[1] if "(" in low else ""
    found = _IN_BRACKETS.search(bracket) or _ANYWHERE.search(low)
    if found and re.search(r"\d", found.group()):
        parts = [int(p.translate(_DIGITS)) for p in found.groups() if p]
        if any(p > 59 for p in parts[1:]) or len(parts) == 2 and parts[0] > 59:
            return None
        seconds = functools.reduce(lambda total, p: total * 60 + p, parts, 0)
    else:
        units = _UNITS.findall(low)
        if not units:
            return None
        seconds = sum(int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u] for n, u in units)
    return float(seconds) if seconds <= most else None


def _names_a_rival(name, text):
    """Whether a word of the text is perhaps one that another place is known by. One that could as well be this place's
    own doesn't tell: "lack" is as near to "black" as to "clack", which is the clock's."""
    own = {w for group in places()[name]["words"] for w in group} | set(places()[name].get("also", ()))
    return any(words & _rivals(name) and not words & own for words in _meanings(text))


def _has(words, groups):
    return bool(groups) and all(any(w in words for w in group) for group in groups)


def _asks_for_something(low):
    """So many of something, whatever the word for giving it, or such a word. A number can have a letter read into it,
    "1jCoconuts": a digit counts unless it is in a word that is known, "5tockings"."""
    numbers = (t for t in re.split(r"[^0-9a-z|!$]+", low) if re.search(r"\d", t))
    return bool(_NUMBER.search(low) or _ASKS.search(low)) or any(
        not any(_nearest(s) for s in _spellings(t)) for t in numbers)


def judge(name, text):
    """What the prompt means for this place: (state, seconds until ready or None). States:
    ready     it names this very thing and nothing speaks against pressing E
    cooldown  this thing, not ready yet          full   nothing more fits in the inventory
    none      no Ant Pass to use                 refused  it asks a price or is another kind of prompt
    busy      another player is in the challenge  locked   a machine of Beesmas whose quest isn't done
    other     legible, but not this place        unread
    unpriced  a Memory Match whose price couldn't be read"""
    place = places()[name]
    if place.get("memory"):
        return memory().judge(name, text)
    sure, maybe = said(text)
    if len(re.sub(r"[^a-z]", "", (text or "").lower())) < 3:
        return "unread", None
    if _has(maybe, place.get("none")):
        return "none", None
    if _has(sure, place.get("full")):
        return "full", None
    if _has(sure, place.get("busy")):
        return "busy", None
    if maybe & set(data()["never"]) or _PRICE.search(text.lower()):
        return "refused", None
    if place.get("quest"):  # nothing of Beesmas is known to cost anything: one that does isn't the one we know
        if maybe & set(data()["never_beesmas"]):
            return "refused", None
        if maybe & set(data()["locked"]):
            return "locked", None
    if not _has(sure, place["words"]) or _names_a_rival(name, text):
        return "other", None
    wait = read_wait(text, most=place["wait"] * 1.02 + 60)
    timed = re.search(r"\d\s?[:;]|[:;]\s?\d|\([^)]*\d\D?\d\D?\d", text)  # a time, even if it can't be made out
    if wait is not None or timed or maybe & set(data()["waiting"]):
        return "cooldown", wait
    if place.get("quest") and _asks_for_something(text.lower()):
        return "refused", None
    return "ready", None


def read(ctx, name):
    """Read the prompt once and log exactly what it said. (state, wait)"""
    try:
        text = ctx.prompt() or ""
    except StopRequested:
        raise
    except Exception as e:  # not readable just now
        text = ""
        note(ctx, "warn", message=f"prompt not read ({type(e).__name__}: {e})")
    state, wait = judge(name, text)
    if state == "ready" and getattr(text, "red", False):  # not now, even if the time in it couldn't be read
        state = "cooldown"
    elif state == "ready" and getattr(text, "key", None) is False:  # no E key beside it (yet)
        state = "unread"
    note(ctx, "prompt", at=name, text=text, taken_as=state, **({"wait": wait} if wait is not None else {}))
    return state, wait


SURE = ("ready", "full", "none", "busy", "locked")


def look(ctx, name, looks=5, gap=0.6):
    """Read the prompt until it has said the same thing twice: just after a walk the game can still show the one
    of a spot that was only passed (seen 2026-12-22 at the Ant Pass dispenser: there, and gone a second later).
    After "ready" E can be pressed at once: nothing happens in between."""
    best, before = ("unread", None), set()
    for i in range(looks):
        if i:
            ctx.controller.wait(gap)
        state, wait = read(ctx, name)
        if wait is not None or state in before:
            return state, wait
        if state in SURE:
            before.add(state)
        elif best[0] != "cooldown":
            best = state, wait
    return best


# Round the spot where a way ended, RING tiles at a time. A Haste token picked up on the way can carry the
# character 2 to 3 tiles too far (2026-12-22: the Ant Pass dispenser once in three trips, Brown Bear once in two).
RING, RING_TILES = "asddwwaa", 2.5


def find(ctx, name):
    """look(), and when the prompt isn't there, a few steps round the place, only reading: quicker than going the
    whole way again."""
    here = (*SURE, "cooldown")
    state, wait = look(ctx, name)
    if state in here:
        return state, wait
    if state == "unpriced":  # it stands at it: going to look for it would only lose the place (2026-12-30)
        ctx.controller.wait(2)
        return look(ctx, name, looks=8)
    note(ctx, "searching", at=name)
    for key in RING:
        ctx.walker.walk(RING_TILES, key)
        ctx.controller.wait(0.6)
        if read(ctx, name)[0] in here:
            state, wait = look(ctx, name)
            if state in here:
                break
    return state, wait


def press_e(ctx, name):
    note(ctx, "press", key="e", at=name)
    ctx.controller.tap("e", 0.1)


# ------------------------------------------------------------------ there and home

def route_for(ctx, name):
    """The route's name for these settings: Natro's shorter way with enough bees, by cannon where there is one."""
    route, s = places()[name]["route"], ctx.settings
    names = set(all_route_names(getattr(ctx.runner, "folder", ROUTES_DIR)))
    if (s.get("hive_bees") or 0) > SHORT_WAY_BEES and f"{route}_short" in names:
        route += "_short"
    if s.get("move") == "cannon" and f"{route}_cannon" in names:
        route += "_cannon"
    return route


TRIP_S = 180  # there, back and what is done there; the Ant Challenge takes longer
ANT_TRIP_S = 540


def time_left(ctx):
    """Seconds until the run's end; for ever without one."""
    end = getattr(ctx, "deadline", None)
    return math.inf if end is None else end - ctx.controller.clock.now()


def square_up(ctx, route):
    """Most of Natro's ways start with nm_gotoramp, which lines up on the hive wall. The others count on standing
    at the spawn point; a walk home can end anywhere on the pad, so line up there first."""
    first = load_route(route, getattr(ctx.runner, "folder", ROUTES_DIR))["steps"][0]
    if first != {"route": "natro_ramp"}:
        ctx.runner.run("pad_square_up")


def ready_to_leave(ctx, empty_pct=2, full=FULL_BAG):
    """On the hive pad with an empty bag: the trip may end in a reset, and that empties the bag. When honey is made only
    of a full one (ConvertTask.leaves_it), what is in it comes along, unless it is as much as full says (percent)."""
    if ctx.state.get("where") != "hive":
        walk_home(ctx)
    for i in range(3):
        if ctx.detect("hive_banner") is True or ctx.detect("backpack_empty") is True and at_hive(ctx.detect):
            ctx.state["need_convert"] = False
            return
        if i < 2:
            ctx.controller.wait(0.7)
    if not ctx.state.get("need_convert") and at_hive(ctx.detect):
        bag = read_bag(ctx)
        if bag is not None and bag <= empty_pct:
            return
    ConvertTask(full=full).run(ctx)  # fails when this isn't the pad


def go_home(ctx, name, arrived):
    """Back to the pad. With RESET_BAG or more in the bag honey was made before leaving, so a reset costs little; a walk home from places
    nobody has walked back from could end in a shop. arrived: it was surely there (its prompt was read);
    without that even a known walk home could start from anywhere."""
    if ctx.detect("disconnected") is True:
        raise TaskFailed("disconnected")
    walk = places()[name].get("home")
    if at_hive(ctx.detect):  # defeated by a mob, or never left: only the camera needs turning
        how, go = "there already", lambda: orient_at_hive(ctx)
    elif walk and arrived:
        how, go = walk, lambda: ctx.runner.run(walk)
    else:
        how, go = "errand", lambda: reset_to_hive(ctx)
    try:
        go()
    except Died:
        after_death(ctx)
        return
    except (RouteFailed, RouteError) as e:
        note(ctx, "warn", message=f"{how} failed ({e}); resetting")
        how = "errand"
        reset_to_hive(ctx)
    ctx.state.update(where="hive", facing_unknown=False, turned=0, field_here=None)
    note(ctx, "home", how=how, back_from=name)


def trip(ctx, name, act, tries=2):
    """From the hive to a place, act() there, and home. act returns its result, or None when it wasn't there:
    then the whole way once more, and after that not again for ten minutes. Returns None if it never worked."""
    route = route_for(ctx, name)
    result = None
    if ctx.state.get("needs_you"):
        note(ctx, "warn", message=f"{name}: not going, something is still open that needs you")
        ctx.errands.mark(name, ctx.now(), wait=RETRY_S)
        return None
    try:
        for attempt in range(1, tries + 1):
            if name != "wreath":  # that one empties the bag itself
                ready_to_leave(ctx, full=FULL_BAG if places()[name].get("home") else RESET_BAG)
            note(ctx, "errand", to=name, route=route, attempt=attempt)
            # The routes turn the camera, so after any failure on the way only a reset is safe (see walk_home)
            ctx.state.update(where="errand", facing_unknown=True, field_here=None)
            try:
                square_up(ctx, route)
                ctx.runner.run(route)
                result = act()
            except (RouteFailed, RouteError) as e:
                note(ctx, "warn", message=f"{name}: {e}")
            if ctx.state.get("needs_you"):  # something is open that only the player can answer: stay
                return result
            if result is None and attempt == tries:
                give_up(ctx, name)
            go_home(ctx, name, arrived=result is not None)
            if result is not None:
                ctx.state.get("errand_misses", {}).pop(name, None)
                break
    except StopRequested:
        raise
    except Exception:
        if result is None and ctx.errands.due(name, ctx.now()):  # not over a time set on the way
            ctx.errands.mark(name, ctx.now(), wait=RETRY_S)
        raise
    return result


def _longer(ctx, what):
    """RETRY_S, and twice as long each time in a row this is asked for the same thing."""
    misses = ctx.state.setdefault("errand_misses", {})
    misses[what] = misses.get(what, 0) + 1
    collected = what.split("'")[0] in (*DISPENSERS, *MACHINES, "wreath") or what.startswith("memory:")
    most = MOST_RETRY_S if collected else QUEST_RETRY_S
    return min(most, RETRY_S * 2 ** (misses[what] - 1))


def give_up(ctx, name):
    """Not found: again later, and later still each time, or a prompt nobody can read would keep the macro
    walking instead of gathering."""
    wait = _longer(ctx, name)
    ctx.errands.mark(name, ctx.now(), wait=wait)
    note(ctx, "warn", message=f"{name}: didn't find its prompt; trying again in {wait // 60} minutes")


# ------------------------------------------------------------------ dispensers and boosters

def settle(ctx, name, state, wait, watch=None):
    """Collect if it's ready, and remember when it is next. "collected", "cooldown", "full", or None when
    this isn't the place. What a machine of Beesmas drops is picked up; one that still says the same after E isn't
    unlocked ("locked"). watch: see pick_up."""
    place = places()[name]
    if state == "ready":
        if watch:
            watch.press()  # takes no time: E has to follow the reading at once
        for _ in range(3):  # a press can get lost; it is only repeated on the same prompt, read again
            press_e(ctx, name)
            ctx.errands.mark(name, ctx.now())
            ctx.controller.wait(1.0)
            state, wait = read(ctx, name)
            if state == "cooldown" and wait is not None:  # it now says exactly when
                ctx.errands.mark(name, ctx.now(), wait=wait)
            if state == "locked":
                return not_unlocked(ctx, name)
            if state != "ready":
                break
        else:
            note(ctx, "warn", message=f"{name}: pressed E, but the prompt still says the same")
            if place.get("quest"):
                return not_unlocked(ctx, name)
        ctx.state.get("errand_misses", {}).pop(f"{name}'s time", None)
        note(ctx, "collected", what=name)
        if place.get("after"):
            pick_up(ctx, name, place, watch)
        return "collected"
    if state == "locked":
        return not_unlocked(ctx, name)
    if state == "cooldown":
        if wait is None and place.get("quest"):  # perhaps not unlocked, with a text we don't know
            wait = max(usual_wait(name) / 2, ctx.errands.wait_left(name, ctx.now()))
        elif wait is None:  # not before a time it gave earlier (2026-12-23: 10 minutes, with 1:52 h to go)
            # Later each time, but no more than a third of what it can be: it is ready again at some point in that
            most = max(RETRY_S, usual_wait(name) / 3)
            wait = max(min(most, _longer(ctx, f"{name}'s time")), ctx.errands.wait_left(name, ctx.now()))
        else:
            ctx.state.get("errand_misses", {}).pop(f"{name}'s time", None)
        ctx.errands.mark(name, ctx.now(), wait=wait)
        return "cooldown"
    if state == "full":  # 10 Ant Passes: no more until one is used (ant_challenge), or by hand, which nothing tells
        ctx.errands.mark(name, ctx.now(), wait=FULL_S)
        return "full"
    return None


LOOKS = 4  # at the feed; with fewer nobody can say what was picked up


def pick_up(ctx, name, place, watch):
    """Walk over what it dropped. watch: a drops.FeedWatch that counts it, or None. Where the number is known
    (errands.json, drops) and fewer were seen, the same way once more, but never a third time, and no E for it. Where
    nobody knows it, "walks" says how many times at most: always a second time, and on while the last one brought more."""
    def walk(**kw):
        try:
            ctx.runner.run(place["after"], **kw)
            return True
        except (RouteFailed, RouteError) as e:
            note(ctx, "warn", message=f"{name}: collected, but not all of it picked up ({e})")
            return False
    walked, walks = walk(), 1
    if watch is None:
        return
    drops, of, had = watch.drops, place["drops"].get("count"), None
    most = 2 if of else place["drops"].get("walks", 1)
    watch.settled(of or math.inf, ctx.controller.wait)
    while walked and walks < most and (drops.count() < of if of else drops.items() != had):
        had = drops.items()
        for tiles, key in place["drops"].get("again", ()):  # back to where that way began
            ctx.walker.walk(tiles, key)
        walked = walk(first=1)  # without its wait for the things to fall
        walks += 1
        watch.settled(of or math.inf, ctx.controller.wait)
    count, items = drops.count(), ", ".join(f"{item} x{n}" if n > 1 else item for item, n in drops.items())
    info = {"what": name, "count": count, "of": of, "items": items, "walks": walks}
    feed = {"feed": list(drops.new_rows)}
    if drops.looks < LOOKS and (count < of if of else not items):
        note(ctx, "picked_short" if of else "picked_up", what=name, of=of, looks=drops.looks, walks=walks,
             message=f"{spoken(name)}: couldn't read the messages, so not counted")
    elif of and count < of:
        note(ctx, "picked_short", **info, **feed, message=f"warning: {spoken(name)}: {count} of {of} seen after "
             f"{walks} walk{'s' if walks > 1 else ''}" + (f": {items}" if items else ""))
    else:
        said = f"{of} of {of}: {items}" if of else f"picked up {items}" if items else "saw nothing being picked up"
        # Until its messages were seen in the game: how they are worded
        note(ctx, "picked_up", **info, **({} if place["seen"] else feed), message=f"{spoken(name)}: {said}")


def watching(ctx, name):
    """The watch that counts what this machine drops, for a with; None where there is nothing to count."""
    drops, make = places()[name].get("drops"), getattr(ctx, "feed_watch", None)
    if not drops or not make:
        return nullcontext()
    return make(Drops(drops["from"], drops.get("by", "pieces"), drops.get("only", "")))


def collect(ctx, name):
    """A dispenser or a machine of Beesmas, there and home: "collected", "cooldown", "full", "locked" or "missed"."""
    if places().get(name, {}).get("quest"):
        return _machine(ctx, name)
    if places().get(name, {}).get("memory"):
        return memory().collect(ctx, name)
    if name not in DISPENSERS:
        raise ValueError(f"no dispenser called {name!r}")
    if name == "glue":
        return _glue(ctx)
    return trip(ctx, name, lambda: settle(ctx, name, *find(ctx, name))) or "missed"


# ------------------------------------------------------------------ the machines of Beesmas

def _machine(ctx, name):
    """Each works only once the quest it is named after is done. Before that it shows another text or none at all, so
    a prompt that can't be found is no reason to go there again soon, unless it was there earlier in this run."""
    works = ctx.state.setdefault("machines_work", set())

    def act():
        with watching(ctx, name) as watch:  # from before E: what the feed says by then isn't from this machine
            state, wait = find(ctx, name)
            result = settle(ctx, name, state, wait, watch)
        if result in ("collected", "cooldown"):
            works.add(name)
        elif state == "refused" or result is None and name not in works:
            result = not_unlocked(ctx, name, asks=state == "refused")
        elif result is None and name == "wreath":  # home on foot all the same: a reset would empty the bag
            give_up(ctx, name)
            result = "missed"
        return result
    return trip(ctx, name, act) or "missed"


def not_unlocked(ctx, name, asks=False):
    """Leave it alone for two hours. Said once a run: it is nothing that goes wrong. asks: its prompt was read, and
    wants something for it."""
    ctx.errands.mark(name, ctx.now(), wait=LOCKED_S)
    told = ctx.state.setdefault("told_locked", set())
    if name not in told:
        told.add(name)
        why = "its prompt asks for something, so E isn't pressed (see the prompt in this log)" if asks else \
            f"not unlocked yet? It needs the quest \"{places()[name]['quest']}\""
        note(ctx, "locked", what=name, message=f"{name.replace('_', ' ')}: {why}. Looking again every "
             f"{LOCKED_S // 3600} hours")
    return "locked"


def _letters(text):
    return re.sub("[^a-z]", "", text.lower())


def menu_seen(ctx, titles):
    """The quest menu was read (titles: its quests; None: it couldn't be). A machine whose quest is still in there isn't
    unlocked: no need to go and look. Once the quest is gone it is worth a look at once; gone in two readings in a row, as
    each one that misses a heading would be a walk for nothing."""
    before = ctx.state.get("shut") or set()
    if titles is None:
        ctx.state["shut"] = before
        return
    titles = [_letters(t) for t in titles]
    shut = {name for name, place in places().items()
            if place.get("quest") and any(_letters(place["quest"]) in t for t in titles)}
    gone = before - shut
    done = gone & ctx.state.get("shut_missed", set())
    ctx.state["shut"], ctx.state["shut_missed"] = shut | gone - done, gone - done
    for name in done:
        ctx.errands.mark(name, ctx.now(), wait=0)


def due(ctx, name):
    """Whether to go there: it is ready, and not known to be shut. (state["shut"] is None in a run on quests until the
    menu was read.)"""
    if places()[name].get("quest"):
        shut = ctx.state.get("shut", ())
        if shut is None or name in shut:
            return False
    if places()[name].get("memory") and not memory().fits(ctx, name):
        return False
    return ctx.errands.due(name, ctx.now())


def calls_home(ctx, name):
    """Whether it ends a stay in a field. A machine of Beesmas waits for the next time home first: each stay that ends
    for one costs the walk home and out again, and there are eight of them. So does a Memory Match."""
    if name == "memory:night":  # only with next to nothing in the bag, or the night is over before it gets there: ctx.hunt.moon
        return False
    waits = name in MACHINES or name.startswith("memory:")
    return due(ctx, name) and (not waits or ctx.errands.late(name, ctx.now()) >= PATIENCE_S)


def boost(ctx, colour):
    """A field booster (blue, red, mountain), there and home. It boosts a field of its own choice."""
    name = f"booster:{colour}"
    if name not in places():
        raise ValueError(f"no field booster called {colour!r}")
    return trip(ctx, name, lambda: settle(ctx, name, *find(ctx, name))) or "missed"


def _glue(ctx):
    """The Glue Dispenser is inside the gummy lair, which lets you in for one Gumdrop."""
    if (ctx.settings.get("dispensers") or {}).get("glue") is not True:
        note(ctx, "warn", message="glue: switched off (it uses up a Gumdrop)")
        return "missed"

    def act():
        if elsewhere(ctx) or not gummy_bee_asks(ctx):
            return None
        how = use_gumdrop(ctx)
        if how == "closed":
            return None
        if how == "none":
            ctx.errands.mark("glue", ctx.now(), wait=NO_GUMDROP_S)
            return "missed"
        # From here on one Gumdrop is spent, and use_gumdrop noted the full wait before it was: whatever
        # happens now, no other one for this visit
        try:
            ctx.controller.wait(0.5)
            ctx.runner.run(places()["glue"]["inside"])
        except (RouteFailed, RouteError) as e:
            note(ctx, "warn", message=f"glue: {e}")
            return "missed"
        result = settle(ctx, "glue", *find(ctx, "glue"))
        if result is None:
            note(ctx, "warn", message="glue: a Gumdrop was used, but the dispenser's prompt wasn't recognised; "
                                      "not going again until its usual time (see the prompt in this log)")
        return result or "missed"
    return trip(ctx, "glue", act) or "missed"


def gummy_bee_asks(ctx, looks=5):
    """Whether the message feed says "The Gummy Bee wants Gumdrops", as it does on the pad outside the gummy lair
    (seen 2026-12-22). Anywhere else a Gumdrop would be wasted."""
    lines = []
    for i in range(looks):
        if i:
            ctx.controller.wait(0.7)
        frame = ctx.frame()
        lines = feed_lines(frame, ctx.ocr) if frame is not None else []
        if any("wantsgumdrop" in re.sub("[^a-z]", "", text.lower()) for text in lines):
            return True
    note(ctx, "warn", message="glue: the Gummy Bee doesn't ask for Gumdrops here, so none is used", feed=lines[-3:])
    return False


def elsewhere(ctx):
    """Outside the gummy lair no E prompt is expected (the wiki has "The Gummy Bee wants Gumdrops"). One that
    belongs to something else means the way there went wrong: no Gumdrop then."""
    try:
        text = ctx.prompt() or ""
    except StopRequested:
        raise
    except Exception:
        text = ""
    sure, maybe = said(text)
    wrong = maybe & set(data()["never"]) or sure & _rivals("glue")
    note(ctx, "prompt", at="outside the gummy lair", text=text, taken_as="another place" if wrong else "fine")
    return bool(wrong)


# The open item menu is drawn in pixels from the left edge, whatever the window's size: titles down the middle
# of a 306 wide column, each item's picture at x 30, 35 below its title's top (Natro's nm_InventorySearch;
# checked on our own scans at 1920x1009).
LIST = (0, 150, 306)
PICTURE = (30, 35)


def item_rows(ctx):
    """{item: y of its title in the window} in the open item menu, or None when it isn't open."""
    frame = ctx.frame()
    if frame is None:
        return None
    x, y, w = LIST
    crop = frame.crop(x, y, w, frame.height - y - 115)  # above the bottom edge, where rows are cut off
    result = _ocr(ctx, crop)
    # Open: known titles, or further down among things errands don't know, at least the lines describing them
    sentences = sum(len(line.get("words", [])) >= 3 for line in result.get("lines", []))
    if inventory_layout({**result, "width": 10 ** 5}) is None and sentences < 6:
        return None
    k = crop.width / (result.get("width") or crop.width)  # OCR may have read an enlarged copy
    return {n["item"]: y + n["box"]["y"] * k for n in _names_and_numbers(result)[0]}


def item_pictures(ctx):
    """{item: (x, y) of its picture's middle in the window} in the open item menu, or None when it isn't open. In Grid
    View (since December 2026) there are only pictures; else a title stands beside each."""
    frame = ctx.frame()
    if frame is None:
        return None
    x, y, w = LIST
    crop = frame.crop(x, y, w, frame.height - y)
    if len(inventory_grid.cells(crop)) >= 2 * inventory_grid.COLUMNS:  # only cells that are in view whole
        return {i["item"]: (x + i["box"][0] + i["box"][2] // 2, y + i["box"][1] + i["box"][3] // 2)
                for i in inventory_grid.items_in(crop)}
    if button_says(frame) is False:  # what is read there then is the list of pinned quests
        return None
    rows = item_rows(ctx)
    lowest = frame.height - 115 - 80  # its picture must be in view too
    return None if rows is None else {i: (PICTURE[0], int(at) + PICTURE[1]) for i, at in rows.items() if at <= lowest}


def use_gumdrop(ctx, item="Gumdrops", pages=30):
    """Drag one Gumdrop from the item menu onto the screen's middle, where a click there would drop it. Dragged
    once, from a place that was just read twice as Gumdrops. "used", "none" (not there),
    or "closed" (the menu couldn't be opened or read)."""
    if not open_items(ctx):
        return "closed"
    over = (LIST[2] // 2, 400)  # between two columns of the grid: over a cell its name would cover others
    ctx.wheel(*over, 100)
    ctx.controller.wait(0.6)
    how, last = "none", None
    for _ in range(pages):
        rows, frame = item_pictures(ctx) or {}, ctx.frame()
        if item in rows and frame is not None:
            ctx.controller.wait(0.3)  # the list may still be sliding
            again = item_pictures(ctx) or {}
            if item in again and max(abs(a - b) for a, b in zip(again[item], rows[item])) <= 4:
                ctx.errands.mark("glue", ctx.now())  # before the drag: a stop during it mustn't cost another one
                ctx.drag(*again[item], frame.width // 2, frame.height // 2)
                how = "used"
                note(ctx, "item", used=item, row=again[item][1])
                break
            continue
        at = {i: round(y / 8) for i, (_x, y) in rows.items()}
        if at and at == last:
            break  # the end of the list
        last = at
        ctx.wheel(*over, -3)
        ctx.controller.wait(0.5)
    if how == "none":
        note(ctx, "warn", message=f"item menu: no {item} found")
        ctx.wheel(*over, 100)  # it opens again where it was left
    close_items(ctx)
    return how


def open_items(ctx):
    """Open the item menu. False when it couldn't be opened or read. state["items_open"]: it may be open."""
    for again in range(4):
        if item_pictures(ctx) is not None:
            ctx.state["items_open"] = True
            return True
        if again < 3:
            ctx.state["items_open"] = True
            ctx.click(*INVENTORY_BUTTON)
            ctx.controller.wait(1.2)
    note(ctx, "warn", message="item menu: couldn't open it")
    return False


def close_items(ctx):
    """An open menu hides the left of the view."""
    for _ in range(3):
        ctx.controller.wait(0.4)
        if item_pictures(ctx) is None:
            break
        ctx.click(*INVENTORY_BUTTON)
    ctx.state["items_open"] = False


# ------------------------------------------------------------------ talking

DIALOG_DARK, DIALOG_BRIGHT = (0x22, 0x57, 0xA8), (0x32, 0x83, 0xFF)
DIALOG_BOX = (0.22, 0.6, 0.56, 0.4)  # where the dialog's text is (shares of the window)
KEEP_RED, REPLACE_GREEN = (0xC9, 0x27, 0x1C), (0x1B, 0x77, 0x2B)


def _near(b, i, rgb, tol):
    return abs(b[i] - rgb[2]) <= tol and abs(b[i + 1] - rgb[1]) <= tol and abs(b[i + 2] - rgb[0]) <= tol


def find_dialog(frame, tol=10, size=20):
    """Natro's search for an open dialog. Its picture (dialog.png, 20 x 20) is the edge where 10 rows of the
    dialog's dark blue meet 10 rows of its bright blue; it is looked for in the middle 100 pixels of the lowest
    third of the window, from the bottom up, each colour within 10. Returns the y of the picture's top or None."""
    W, b = frame.width, frame.bgra
    left, top, bottom, half = max(0, W // 2 - 50), 2 * frame.height // 3, frame.height, size // 2
    right = min(W, left + 100)

    def fits(x, edge):
        return all(_near(b, (y * W + x) * 4, DIALOG_DARK if y < edge else DIALOG_BRIGHT, tol)
                   for y in range(edge - half, edge + half))
    # A run of 20 columns holds one of these; so only they need looking at until an edge turns up
    posts = range(left + size - 1, right, size)
    for edge in range(bottom - half, top + half - 1, -1):
        for x in posts:
            at = (edge * W + x) * 4
            if _near(b, at, DIALOG_BRIGHT, tol) and _near(b, at - W * 4, DIALOG_DARK, tol):
                run = 0
                for col in range(max(left, x - size + 1), min(right, x + size)):
                    run = run + 1 if fits(col, edge) else 0
                    if run == size:
                        return edge - half
    return None


def choice_open(frame, step=5, tol=3, wide=4):
    """Whether a red and a green button stand side by side in the middle: an amulet's Keep and Replace, or Yes
    and No (Natro's colours for them). Only used to keep hands off, never to say where to click."""
    W, H, b = frame.width, frame.height, frame.bgra
    left, right = max(0, W // 2 - 250), min(W, W // 2 + 250) - step

    def spots(y, rgb):
        return sum(_near(b, (y * W + x) * 4, rgb, tol) and _near(b, (y * W + x + step) * 4, rgb, tol)
                   and _near(b, ((y + step) * W + x) * 4, rgb, tol) for x in range(left, right, step))
    return any(spots(y, KEEP_RED) >= wide and spots(y, REPLACE_GREEN) >= wide for y in range(0, H - step, step))


Question = namedtuple("Question", "text yes no")  # where to click for Yes and for No; None: not seen
QUESTION_BOX = 250, 220, 200  # pixels to each side of the window's middle, above it and below it


def see_question(ctx):
    """The box that is open in the window's middle and asks Yes or No, or None. A button counts only when its one word
    was read exactly, if need be from the picture at twice its size. Unread, the red one of the pair is No all the same
    (Keep of an amulet: as harmless); Yes is never told by its colour."""
    frame = ctx.frame()
    if frame is None:
        return None
    wide, up, down = QUESTION_BOX
    left, top = max(0, frame.width // 2 - wide), max(0, frame.height // 2 - up)
    box = left, top, min(2 * wide, frame.width - left), min(up + down, frame.height - top)
    text, yes, no = _question_in(_lines(ctx, frame, *box))
    if yes and no and abs(yes[1] - no[1]) <= 20:
        return Question(text, yes, no)
    if not choice_open(frame):
        return None
    # 2026-12-27, "Place Blue Clay Planter?": the question was read, the two small words below it weren't
    again, yes, small_no = _question_in(_lines(ctx, frame, *box, twice=True))
    no, red = no or small_no, red_button(frame)
    near_red = red and yes and abs(yes[1] - red[1]) <= 20 and 20 < red[0] - yes[0] < 250
    return Question(text or again, yes if near_red else None, no or red)


def _question_in(lines):
    """(the words of a box, where its Yes stands, where its No), of what was read; None: not once and exactly."""
    text, buttons = [], {"yes": [], "no": []}
    for line, words in lines:
        names = [re.sub(r"[^a-z]", "", w[0].lower()) for w in words]
        if names and all(n in ("", "yes", "no") for n in names):
            for name, (_t, x, y, w, h) in zip(names, words):
                if name:
                    buttons[name].append((int(x + w / 2), int(y + h / 2)))
        else:
            text.append(line)
    return " ".join(text), *(at[0] if len(at) == 1 else None for at in buttons.values())


def red_button(frame, step=5, tol=3):
    """The middle of the red button beside a green one (choice_open), or None."""
    W, b, left = frame.width, frame.bgra, max(0, frame.width // 2 - 250)
    red = [(x, y) for y in range(0, frame.height, step) for x in range(left, min(W, W // 2 + 250), step)
           if _near(b, (y * W + x) * 4, KEEP_RED, tol)]
    if not red:
        return None
    at = sorted(x for x, _y in red)[len(red) // 2], sorted(y for _x, y in red)[len(red) // 2]
    return at if min(math.dist(at, p) for p in red) <= 2 * step else None


def wait_for_question(ctx, seconds):
    """The box, once two looks in a row show it in the same place and with the same words; None: none came. One that is
    open but never read twice alike is returned without a Yes."""
    clock, last = ctx.controller.clock, None
    end = clock.now() + seconds
    while True:
        now = see_question(ctx)
        if now and last and now.text == last.text and all(
                (a is None) == (b is None) and (a is None or math.dist(a, b) <= 6) for a, b in zip(now[1:], last[1:])):
            return now
        last = now
        if clock.now() >= end:
            return now and now._replace(yes=None)
        ctx.controller.wait(0.3)


def decline(ctx, tries=6):
    """Click No until nothing is asked any more. False: it couldn't; the box stays for the player (state["needs_you"])."""
    gone = 0
    ctx.state["question_open"] = True
    for _ in range(tries):
        asks = see_question(ctx)
        if asks is None:
            gone += 1
            if gone == 2:
                ctx.state["question_open"] = False
                return True
        elif asks.no:
            gone = 0
            ctx.click(*asks.no)
        ctx.controller.wait(0.5)
    ctx.state["needs_you"] = ("The game asks something about a planter and I couldn't answer No. "
                              "Answer it yourself, then start the macro again.")
    note(ctx, "warn", message=ctx.state["needs_you"])
    return False


def tidy(ctx):
    """Close what a task had open when it was broken off: by a death, or by the player during a pause."""
    state = ctx.state
    if state.get("memory_open"):
        try:
            if ctx.detect("disconnected") is not True:
                memory().finish(ctx)  # its board stays over the picture until it is played to the end
        finally:
            state["memory_open"] = None  # not again and again, should that fail
    if not any(state.get(k) for k in ("question_open", "feed_open", "items_open")):
        return
    if ctx.detect("disconnected") is True:  # the new server starts without
        state.update(question_open=False, feed_open=False, items_open=False)
    if state.get("feed_open"):
        from bss.macro import feeding
        feeding.close_box(ctx)
    if state.get("question_open"):
        decline(ctx)
    if state.get("items_open"):
        close_items(ctx)


def _ocr(ctx, frame):
    try:
        result = ctx.ocr(frame)
    except StopRequested:
        raise
    except Exception:
        return {}
    return result if isinstance(result, dict) else {}


def _lines(ctx, frame, x, y, w, h, twice=False):
    """[(text, [(word, left, top, width, height)])] read in a part of the frame, in the frame's own pixels. twice: from
    that part at twice its size."""
    crop = frame.crop(x, y, w, h)
    result = _ocr(ctx, crop.doubled() if twice else crop)
    k = crop.width / (result.get("width") or crop.width or 1)
    return [(line.get("text", ""), [(i.get("t", ""), x + i["x"] * k, y + i["y"] * k, i["w"] * k, i["h"] * k)
                                    for i in line.get("words", [])]) for line in result.get("lines", [])]


_SUM = r"\d[\d,.]*\s*[kmbtq]?\s*(?:tickets?|honey|robux)\b"
_OFFER = re.compile(
    r"robux|r\$|\b(?:buy|purchase)\b.{0,60}(?:tickets?|honey|\d)"
    r"|\bfor\s+(?:only\s+|just\s+)?" + _SUM
    + r"|\b(?:costs?|price|spend|pay(?!\s+you)|charge)\b[^.!?]{0,25}?" + _SUM
    + r"|\b(?:would you like|do you want|wanna|want to|donate|exchange)\b.{0,60}?" + _SUM)


def offers(text):
    """Whether a dialog's text asks for tickets, honey or Robux. Rewards ("Here are 5 Tickets!") don't count."""
    low = re.sub(r"(?<=[a-z])[1|!](?=[a-z])", "i", (text or "").lower())
    return bool(_OFFER.search(re.sub(r"(?<=[a-z])0(?=[a-z])", "o", low)))


def see_dialog(ctx):
    """(where to click it, or None; its text; whether it must be left alone)"""
    frame = ctx.frame()
    if frame is None:
        return None, "", False
    x, y, w, h = DIALOG_BOX
    lines = _lines(ctx, frame, int(frame.width * x), int(frame.height * y), int(frame.width * w), int(frame.height * h))
    text = " ".join(t for t, _w in lines)
    top, spot = find_dialog(frame), None
    if top is not None:
        spot = frame.width // 2, top - 15  # Natro's point: above the edge, inside the box
    else:  # its colours have changed: go by its last line, "Click to continue"
        for line, words in lines:
            letters = re.sub(r"[^a-z]", "", line.lower())
            if words and "click" in letters and "continue" in letters:
                (_t, x0, y0, _w, tall), (_t, x1, _y, wide, _h) = words[0], words[-1]
                spot = int((x0 + x1 + wide) / 2), int(y0 + tall / 2)
    return spot, text, spot is not None and (offers(text) or choice_open(frame))


def converse(ctx, name, most_clicks=150, most_s=90):
    """Click through an open dialog, reading it before every click. "talked", "nothing" (no dialog), "offer"
    (it asks a price: left as it is) or "open" (it wouldn't close)."""
    clock = ctx.controller.clock
    end = clock.now() + most_s
    clicks = gone = 0
    text = ""
    while clicks < most_clicks and clock.now() < end:
        spot, now_says, hands_off = see_dialog(ctx)
        text = now_says or text
        if hands_off:
            note(ctx, "warn", message=f"{name}: the dialog asks for something; not clicked", text=now_says)
            return "offer"
        if spot is None:
            gone += 1
            if gone >= 3:  # between two lines it can be gone for a moment
                note(ctx, "dialog", at=name, clicks=clicks, last=text[:200])
                return "talked" if clicks else "nothing"
            ctx.controller.wait(0.25)
            continue
        gone = 0
        ctx.click(*spot)
        clicks += 1
        ctx.controller.wait(0.15)
    note(ctx, "warn", message=f"{name}: the dialog won't close after {clicks} clicks", text=text[:200])
    return "open"


def talk(ctx, giver, quest=None):
    """Go to a quest giver, hand in the finished quest and take the next one (Natro: E and through the dialog,
    twice over), and come home. True if there was a conversation. Only for the givers in settings["auto_quests"], and
    with the Beesmas quests on for a finished one of those.
    quest: the finished one's name, without the giver; noted as talked about (see tasks.QuestTask.settle_talk)."""
    name = f"giver:{giver}"
    listed = {giver_name(str(g)) for g in ctx.settings.get("auto_quests") or ()}
    if (ctx.settings.get("beesmas") or {}).get("quests") and quest and beesmas_name(quest):
        listed.add(giver)
    if giver not in listed or name not in places():
        why = "no way there" if giver in listed else "not in your list of quests to turn in"
        note(ctx, "warn", message=f"{giver}: {why}; not going")
        ctx.errands.mark(name, ctx.now(), wait=RETRY_S)  # or the planner would send it again at once
        return False

    def act():
        state, wait = find(ctx, name)
        if state == "cooldown":
            ctx.errands.mark(name, ctx.now(), wait=RETRY_S if wait is None else wait)
            return False
        if state != "ready":
            return None
        heard = set()
        for again in (False, True):
            if again:
                ctx.controller.wait(0.5)
                if look(ctx, name, looks=3)[0] != "ready":
                    break
            press_e(ctx, name)
            ctx.controller.wait(2.0)
            heard.add(converse(ctx, name))
            if quest and heard & {"talked", "open"}:
                ctx.errands.talked(giver, quest, ctx.now())
            if heard & {"offer", "open"}:
                break
        talked = bool(heard & {"talked", "open"})
        ctx.errands.mark(name, ctx.now(), wait=None if talked and not heard & {"offer", "open"} else RETRY_S)
        return talked
    return bool(trip(ctx, name, act))


# ------------------------------------------------------------------ the Ant Challenge

BUSY_S = 180  # a challenge lasts 5 minutes at most: this long there, then the same again at home


def ant_challenge(ctx):
    """A free Ant Pass from the dispenser if it's ready, then the Ant Challenge beside it, and home. True if it
    was fought. Uses up one Ant Pass, never buys one."""
    if ctx.settings.get("ant_quests") is not True:
        note(ctx, "warn", message="ant challenge: switched off (it uses up an Ant Pass)")
        return False
    here = places()["ant_challenge"]

    def act():
        passes = settle(ctx, "ant_pass", *find(ctx, "ant_pass"))
        if passes is None:
            return None  # not at the dispenser, so the next steps would lead anywhere
        ctx.runner.run(here["onward"])
        state, _wait = find(ctx, "ant_challenge")
        since = ctx.controller.clock.now()
        while state == "busy" and ctx.controller.clock.now() - since < BUSY_S and time_left(ctx) > ANT_TRIP_S:
            ctx.controller.wait(5)
            state, _wait = look(ctx, "ant_challenge")
        if state == "busy":
            ctx.errands.mark("ant_challenge", ctx.now(), wait=BUSY_S)
            note(ctx, "warn", message="ant challenge: another player is in it; trying again later")
            return False
        if state == "none":
            wait = max(60.0, ctx.errands.wait_left("ant_pass", ctx.now()))
            ctx.errands.mark("ant_challenge", ctx.now(), wait=wait)
            note(ctx, "warn", message=f"ant challenge: no Ant Pass; the next free one in {lasted(wait)}")
            return False
        if state != "ready":
            return None
        press_e(ctx, "ant_challenge")  # once: a second press could use a second pass
        if passes == "full":  # one less now, and the free one beside it is ready
            ctx.errands.mark("ant_pass", ctx.now(), wait=0)
        # Defeated or no result: a while until the next one, or it goes through all passes in a row
        won = fight(ctx, here["stand"]) == "amulet"
        ctx.errands.mark("ant_challenge", ctx.now(), wait=None if won else RETRY_S)
        return True
    return bool(trip(ctx, "ant_challenge", act))


def health(frame):
    """How full the health bar in the top right corner is, 0 to 1. The game shows it only while some is missing:
    no bar is 1. Measured 2026-12-23: 120 pixels wide, right-anchored, a black edge round it, the full part one flat
    colour (green to red)."""
    W = frame.width
    if W < 300 or frame.height < 40:
        return 1.0
    if any(max(frame.pixel(W - dx, 10)) > 45 for dx in range(28, 125, 8)):  # its black upper edge
        return 1.0
    full = frame.pixel(W - 131, 20)
    if max(full) - min(full) < 90:
        return 0.0
    n = 0
    for x in range(W - 135, W - 16):
        if any(abs(a - b) > 40 for a, b in zip(frame.pixel(x, 20), full)):
            if x < W - 131:  # the round end
                continue
            break
        n = x - (W - 135) + 1
    return min(1.0, n / 118)


REST, GO_ON = 0.85, 0.97  # shares of full health; see fight()


@expected  # defeated is one of the ways it ends
def fight(ctx, stand, hold_s=300, after_s=60):
    """Swing the tool at the ants until the challenge is over: 5 minutes at most, then up to a minute more for
    the amulet choice to show. Returns how it ended (see _Watch.over; None: nothing said so).

    The pollen the tool collects calls the next wave of ants. Swinging all the time brought them faster than the bees
    could beat them: five of six fights were lost after 85 to 116 of the 300 s (2026-12-23). A hit costs a fifth
    to a third of the health, and about 1 % a second comes back, but three fights ended at one blow from 64 to 77 %; so below REST the tool rests until GO_ON."""
    c = ctx.controller
    c.wait(0.5)
    ctx.walker.zoom_out()  # see the field (2026-12-23: a camera close up at the first press stayed so)
    if sprinkler_of(ctx.settings)[0] == "1":  # slot 1 or nothing: the other slots hold items
        c.tap("1", 0.05)
        ctx.state.pop("sprinklers", None)  # of several that stand in a field this may be one (GatherTask.place_group)
    try:
        ctx.runner.run(stand)
    except (RouteFailed, RouteError) as e:
        note(ctx, "warn", message=f"ant challenge: {e}; fighting from here")
    if getattr(ctx, "aim_mouse", None):
        ctx.aim_mouse()
    watch = _Watch(ctx)
    start = c.clock.now()
    over, swinging, rests, lowest = None, True, 0, 1.0
    c.down("lmb")
    try:
        while over is None and c.clock.now() - start < hold_s:
            c.wait(1.0)
            over = watch.over()
            lowest = min(lowest, watch.health)
            if swinging and watch.health < REST:
                c.up("lmb")
                swinging, rests = False, rests + 1
            elif not swinging and watch.health >= GO_ON:
                c.down("lmb")
                swinging = True
    finally:
        c.up("lmb")
    while over is None and c.clock.now() - start < hold_s + after_s:
        c.wait(1.0)
        over = watch.over()
    note(ctx, "ants", seconds=round(c.clock.now() - start), ended=over or "time", rests=rests,
         lowest_health=round(lowest, 2))
    if over == "amulet":
        keep_amulet(ctx)
    return over


class _Watch:
    """Looks for the end of the challenge about once a second."""

    def __init__(self, ctx):
        self.ctx, self.looks, self.text, self.left = ctx, 0, None, False
        self.health = 1.0  # at the last look

    def over(self):
        """"amulet", "back at the hive", "prompt", or None while it goes on."""
        ctx = self.ctx
        self.looks += 1
        frame = ctx.frame()
        if frame is not None:
            self.health = health(frame)
        if frame is not None and (choice_open(frame) or self.looks % 3 == 0 and see_amulet(ctx, frame)[0]):
            return "amulet"
        if self.looks % 3 != 1:  # reading takes a moment: not every second
            return None
        if at_hive(ctx.detect):  # defeated
            return "back at the hive"
        try:
            text = ctx.prompt() or ""
        except StopRequested:
            raise
        except Exception:
            text = ""
        state, _wait = judge("ant_challenge", text)
        if text != self.text:
            self.text = text
            note(ctx, "prompt", at="in the challenge", text=text, taken_as=state)
        # The start prompt is back, after it had gone
        back = state in ("ready", "none")
        self.left = self.left or not back
        return "prompt" if back and self.left else None


def see_amulet(ctx, frame):
    """(whether an amulet choice shows, the middle of its Keep button or None, what was read)."""
    shows, keep, _replace, text = amulet_buttons(ctx, frame)
    return shows, keep, text


def amulet_buttons(ctx, frame):
    """(whether an amulet choice shows, the middle of Keep or None, that of Replace or None, what was read). Only a word
    read exactly as "Keep" ("Keep Old") or "Replace" counts, in a line with nothing but the buttons' own words."""
    W = frame.width
    left = max(0, W // 2 - 250)  # Natro's strip
    lines = _lines(ctx, frame, left, 0, min(500, W), frame.height)
    key = lambda t: re.sub(r"[^a-z]", "", t.lower())  # noqa: E731
    keeps, replaces, replace = [], [], False
    for _text, words in lines:
        names = [key(w[0]) for w in words]
        replace = replace or any("replace" in n for n in names)
        if any(n not in ("", "keep", "keepold", "old", "replace", "new", "amulet") for n in names):
            continue  # a sentence, not a button
        keeps += [w for w, n in zip(words, names) if n in ("keep", "keepold")]
        replaces += [w for w, n in zip(words, names) if n == "replace"]

    def lowest(found):  # buttons are at the bottom
        if found:
            _t, x, y, w, h = max(found, key=lambda k: k[2])
            return int(x + w / 2), int(y + h / 2)
    return bool(keeps or replace), lowest(keeps), lowest(replaces), " | ".join(t for t, _w in lines)


def keep_amulet(ctx, looks=10, after="The Ant Challenge is over"):
    """Click Keep, reading it anew before every click, until the choice is gone. If it can't be read nothing is
    clicked: the choice stays open for the player (state "needs_you")."""
    unread = clicks = 0
    text = ""
    for _ in range(looks):
        frame = ctx.frame()
        if frame is None:
            ctx.controller.wait(0.7)
            continue
        shows, spot, text = see_amulet(ctx, frame)
        if not shows and not choice_open(frame):
            note(ctx, "amulet", kept=clicks > 0, clicks=clicks)
            return True
        if spot is None:
            unread += 1
            if unread >= 5:
                break
        else:
            note(ctx, "amulet", message="clicking Keep", read=text[:200])
            ctx.click(*spot)
            clicks += 1
        ctx.controller.wait(1.0)
    return _amulet_open(ctx, after, text)


def _amulet_open(ctx, after, text):
    ctx.state["needs_you"] = (f"{after} and an amulet choice is open that I couldn't answer. "
                              "Choose Keep or Replace yourself, then start the macro again.")
    note(ctx, "warn", message=ctx.state["needs_you"], read=text[:200])
    return False


SNAIL_BEATEN = "The Stump Snail is beaten"
_OTHER_AMULET = re.compile(r"\b(ant|beetle|stick ?bug|star|moon|cog) amulet")


def snail_amulet(ctx):
    """The choice that opens in the Stump field when the snail is beaten: the old Shell Amulet is kept, or replaced if the
    player has switched that on. False: it couldn't be answered and stays open."""
    if ctx.settings.get("replace_snail_amulet") is True:
        return replace_amulet(ctx)
    return keep_amulet(ctx, after=SNAIL_BEATEN)


def replace_amulet(ctx, looks=14, tries=3):
    """Click Replace, and Yes when the game asks once more. It can't be undone. So both buttons have to be read in the same
    place twice in a row, and another kind of amulet is never replaced: that one is kept. What can't be read isn't clicked."""
    last, clicks, text = None, 0, ""
    for _ in range(looks):
        frame = ctx.frame()
        if frame is None:
            ctx.controller.wait(0.7)
            continue
        shows, keep, new, text = amulet_buttons(ctx, frame)
        if not shows and not choice_open(frame):
            note(ctx, "amulet", replaced=clicks > 0, clicks=clicks)
            return True
        if _OTHER_AMULET.search(text.lower()):
            return keep_amulet(ctx, after=SNAIL_BEATEN)
        now = (keep, new) if keep and new and new[0] > keep[0] and abs(new[1] - keep[1]) <= 20 else None
        if not (now and last and all(math.dist(a, b) <= 6 for a, b in zip(now, last))):
            last = now
            ctx.controller.wait(0.5)
            continue
        if clicks == tries:
            break
        note(ctx, "amulet", message="clicking Replace", read=text[:200])
        ctx.click(*new)
        clicks, last = clicks + 1, None
        _say_yes(ctx)
    return _amulet_open(ctx, SNAIL_BEATEN, text)


def _say_yes(ctx, looks=8):
    """To the question whether to replace the amulet, once it was read twice alike."""
    last = None
    for _ in range(looks):
        ctx.controller.wait(0.4)
        now = see_question(ctx)
        if not (now and now.yes and now.no and re.search(r"replace|amulet|sure", now.text.lower())):
            last = None
            continue
        if last and math.dist(now.yes, last.yes) <= 6:
            note(ctx, "amulet", message="clicking Yes", read=now.text[:200])
            ctx.click(*now.yes)
            ctx.controller.wait(1.0)
            return
        last = now


# ------------------------------------------------------------------ the engine's task

class DispenserTask(Task):
    """Collect from the switched-on dispensers and machines of Beesmas whenever one is ready, one a run, starting from
    the hive. The machines go in a row, for one time home; between two dispensers it gathers."""

    name = "dispensers"
    priority = 5
    GAP_S = cooldown_s = 300  # with several ready, gather in between
    rest_s = 600      # not left out for good: half an hour of trouble cost the clock for the rest of the night

    @staticmethod
    def next(ctx):
        return next((name for name in switched_on(ctx.settings) if due(ctx, name)), None)

    def ready(self, ctx):
        return ctx.state.get("where") == "hive" and not ctx.state.get("need_convert") \
            and not ctx.state.get("needs_you") and time_left(ctx) > TRIP_S and self.next(ctx) is not None

    def run(self, ctx):
        name = self.next(ctx)
        if name:
            note(ctx, "dispenser", what=name, result=collect(ctx, name))
            ctx.state["dispenser_done"] = True  # for QuestTask.run
            self.cooldown_s = 0 if name in MACHINES or self.next(ctx) in MACHINES else self.GAP_S


class WreathTask(Task):
    """The Honey Wreath makes honey of all that is in the bag at once, a few steps from the hives. So it comes before
    the honey is made at the hive, when there is enough in the bag to be worth the walk, and never ends a stay."""

    name = "honey wreath"
    priority = 11  # before ConvertTask
    rest_s = 600
    BAG = 50  # percent

    def ready(self, ctx):
        state = ctx.state
        if state.get("where") != "hive" or not state.get("need_convert") or state.get("facing_unknown") \
                or state.get("needs_you") or time_left(ctx) <= TRIP_S or not due(ctx, "wreath"):
            return False
        bag = read_bag(ctx)
        return bag is not None and bag >= (FULL_BAG if state.get("full_only") else self.BAG)

    def run(self, ctx):
        note(ctx, "dispenser", what="wreath", result=collect(ctx, "wreath"))
