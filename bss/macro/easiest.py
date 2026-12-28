"""How long every quest still takes, so that the one done soonest comes first (settings: quest_order "easiest").

Asked for on 2026-12-27: quests in the order of how easy they are, and not by a list. A quest's time is what it still
asks for against how fast that comes in there. What one field serves is done at the same time, and waiting (a mob that
isn't back, the next Ant Pass) goes on beside the gathering, so the longer of the two counts and not both.
How fast it comes in is learned from the stays (Paces) and kept in bss_macro_state.json. Until then the numbers in
here count; which of them were seen and which are guesses is said beside them. This file only reckons: quests.py has the
rules of what may be done now.
"""

import math
from collections import Counter
from functools import lru_cache
from typing import NamedTuple

from bss.macro.engine import load_fields
from bss.macro.quests import (ANY_MOB, Quest, _amount, _counting, _has, _hunting, _shape, _task, fields_for,
                              load_data, of_beesmas)

STAY_ON = 2 / 3  # another quest has to take less than this of the time of the one begun, or it goes on with that one
TOGETHER, TOGETHER_LEFT = 0.5, 0.25  # what a minute is worth that brings another quest forward, too; one that is left
                                     # to the player in the end counts for less

# Minutes. The ways: 38 s there, 57 s home and to make honey (the middle of 69 stays in the log up to 2026-12-27)
WAY_MIN, FIGHT_MIN = 1.6, 0.75
ANT_MIN, PASS_MIN = 3, 120  # 171 s in 8 trips; a free Ant Pass every 2 hours, and nobody knows how many are left
BOOST_MIN, BOOSTER_MIN = 2, 45  # a guess; its cooldown
BEE_MIN = 160  # for each Vicious Bee: a night every 19 minutes (34 in the log), and 2 hunts of 17 found it
UNREAD_MIN = 30  # something is left, but not how much: a guess
NO_COUNT_MIN = 10  # at least, while what is done of it can't be read: else what looks short would come first for ever
ASIDE_MIN = 60  # an objective is set aside for an hour (tasks.QuestTask)

# Mobs beaten in one visit; one everywhere else. In the log: Bamboo 1.8 in the middle of 6 visits, Rose 2, Pine Tree 2 in
# one of 2, and one beetle each in Blue Flower and Pineapple. The ladybugs are a guess
GUARDS = {("rhino beetle", "Bamboo"): 2, ("scorpion", "Rose"): 2, ("mantis", "Pine Tree"): 2, ("ladybug", "Strawberry"): 2,
          (ANY_MOB, None): 4}  # Rage tokens: a guess
ANTS = 20  # beaten in one Ant Challenge: a guess

# In a minute, in the field. Pollen, for a hive of the field's colour: 82, 134 and 290 million were seen in Blue Flower,
# Pine Tree and Bamboo. Other fields and the other colour are guesses (red pollen in Cactus once: 5 million).
OWN, OTHER, AGAINST = 1e8, 3e7, 1e7
GOO = 1e6  # a guess; many bees make none
# Petals: blue in Pine Tree 4.5 (102 minutes), yellow in Sunflower 6.4 (61); blue in Stump 0.5 (9 minutes), and in Clover,
# where blue is rare, 32 in 70 minutes. Those of any colour are a guess
PETALS_BEST, PETALS_OTHER, PETALS_RARE, PETALS_ANY = 5.0, 1.5, 0.5, 8.0
# Tokens by name, in Pine Tree: bomb 27 (69 minutes), blueberry 4 (39), blue ability tokens 49 (43), blue boosts 22 (5
# minutes, one stay); honey as the honey per hour. The rest are guesses
TOKENS = (("make honey", 2.5e8), ("blueberr", 4), ("strawberr", 3), ("sunflower seed", 3), ("treat", 3),
          ("snowflake", 1), ("inspire", 1), ("bomb", 25), ("boost", 20), ("ability", 40), ("honey token", 10), ("", 5))

START_MIN = 10   # the starting value counts as so many minutes seen
MEMORY_MIN = 90  # of the minutes seen the last count so long: bees and tools get better
SHORT_MIN = 1    # a stay under a minute says nothing
MOST = 5         # a misread number ("45/50" of 16) counts as so many times the pace known at most; a pace that is really
                 # that much faster is found in a few stays


@lru_cache(maxsize=1)
def _colours():
    return {name: info.get("colour") for name, info in load_fields().items()}


def left_of(o):
    """How much of an objective is still to do, or None: not read."""
    need = o.need or _amount(_task(o.text))
    return max(0, need - (o.have or 0)) if need else None


def _token(o):
    """(name, a minute) of TOKENS for an objective."""
    shape = _shape(_task(o.text))
    return next(x for x in TOKENS if not x[0] or _has(x[0], shape, len(x[0]) // 6))


def what(o):
    """What an objective wants collected, as Paces calls it: "blue petals", "pollen", "blue ability"."""
    name = o.kind if o.kind != "tokens" else _token(o)[0] or "tokens"
    return f"{o.colour} {name}" if o.colour else name


def serves(o, field, data):
    """Whether an objective gets on in a field."""
    if o.kind not in ("pollen", "goo", "petals", "tokens"):
        return False
    return o.field == field if o.field else not o.colour or field in data["petals"].get(o.colour, ())


def start(o, field, settings, data):
    """So much of it in a minute there, before any stay has told."""
    if o.kind == "petals":
        fields = data["petals"].get(o.colour, ())
        return PETALS_ANY if not o.colour else PETALS_BEST if field in fields[:1] else \
            PETALS_OTHER if field in fields else PETALS_RARE
    if o.kind == "tokens":
        return _token(o)[1]
    if o.kind == "goo":
        return GOO
    colour, hive = _colours().get(field), (settings.get("tokens") or {}).get("hive")

    def pace(c):
        return OWN if c == hive and hive != "mixed" else OTHER if c not in ("blue", "red") or hive not in ("blue", "red") \
            else AGAINST
    return pace(colour) if not o.colour else pace(o.colour) * (1 if colour == o.colour else 0.3)


class Paces:
    """How much came in per minute in the stays so far, by what it was and the field: {"blue petals@Clover": (amount,
    minutes)}. store: errands.ErrandState, which keeps them for the next run."""

    def __init__(self, settings, store=None):
        self.settings, self.store = settings, store
        self.seen = dict(store.paces()) if hasattr(store, "paces") else {}
        self.before = self.stay = None

    def of(self, o, field, data=None):
        """So much of it in a minute there."""
        amount, minutes = self.seen.get(f"{what(o)}@{field}", (0, 0))
        return (start(o, field, self.settings, data or load_data()) * START_MIN + amount) / (START_MIN + minutes)

    def saw(self, o, field, gained, minutes):
        data = load_data()
        if minutes < SHORT_MIN or gained < 0 or not serves(o, field, data):
            return
        key, gained = f"{what(o)}@{field}", min(gained, MOST * self.of(o, field, data) * minutes)
        amount, before = self.seen.get(key, (0, 0))
        minutes = min(minutes, MEMORY_MIN)
        keep = min(1.0, (MEMORY_MIN - minutes) / before) if before else 0
        self.seen[key] = amount * keep + gained, before * keep + minutes
        if hasattr(self.store, "keep_pace"):
            self.store.keep_pace(key, *self.seen[key])

    # -- a stay: the quests as read before it and after it
    def begin(self, quests):
        self.stay, self.before = None, {}
        for q in quests:
            alike = Counter(_same_one(o) for o in q.objectives)
            for o in q.objectives:
                if not o.done and o.have is not None and alike[_same_one(o)] == 1:  # two alike can't be told apart
                    self.before[(q.title, *_same_one(o))] = o, o.have

    def end(self, field, minutes, done=None):
        """done: the objective that the stay ended with, as all of it was there."""
        self.stay = field, minutes
        for key, (o, have) in list((self.before or {}).items()):
            if o is done:
                del self.before[key]
                self.saw(o, field, left_of(o) or 0, minutes)

    def drop(self):
        self.stay = self.before = None

    def read(self, quests):
        """The quests as they are now. What was done before the stay was over came in faster than this tells, so it is
        left out, as is what couldn't be read."""
        if not self.stay:
            return
        for q in quests:
            for o in q.objectives:
                was, have = (self.before or {}).pop((q.title, *_same_one(o)), (None, None))
                if was and not o.done and o.have is not None:
                    self.saw(o, self.stay[0], o.have - have, self.stay[1])
        self.drop()


def _same_one(o):
    return what(o), o.kind, o.field, o.mob, o.need


class Left(NamedTuple):
    """What a quest still takes."""
    quest: Quest
    minutes: float  # until it is done (what the macro can do of it), with the waits
    whole: bool     # False: some of it only the player can do
    doable: bool    # the macro can do something for it
    parts: list     # [(objective, field)]: what is to be gathered, in the order to do it
    weight: float   # the minutes, less for what it does for other quests on the way


class _Reckoner:
    def __init__(self, settings, now, visited, data, blocked, errands, wall, paces):
        self.settings, self.now, self.visited, self.data = settings, now, visited or {}, data or load_data()
        self.blocked, self.errands, self.wall = blocked, errands, wall
        self.paces = paces or Paces(settings)

    def there(self, o):
        """The fields for an objective that aren't to be left alone now, or all of them when that is all."""
        fields = fields_for(o, self.settings, self.data)
        return [f for f in fields if f not in self.blocked] or fields

    def minutes(self, o, field):
        left = left_of(o)
        if left is None:
            return UNREAD_MIN
        minutes = left / max(1e-3, self.paces.of(o, field, self.data))
        return max(NO_COUNT_MIN, minutes) if o.have is None else minutes

    def gathering(self, q):
        """({field: minutes}, {objective's place in the quest: field}). What names no field is done in the one the rules
        and the player's settings have for it (quests.fields_for), or where the quest takes it anyway, if that takes no
        longer."""
        fields, where = {}, {}
        todo = [i for i, o in enumerate(q.objectives)
                if not o.done and o.kind in ("pollen", "goo", "petals", "tokens") and not comes_along(q, o)]
        for i in sorted(todo, key=lambda i: not q.objectives[i].field):
            o = q.objectives[i]
            there = self.there(o)[:1] + [f for f in fields if f not in self.blocked and serves(o, f, self.data)]

            def longer(f, o=o):
                return max(0, self.minutes(o, f) - fields.get(f, 0)) + (0 if f in fields else WAY_MIN)
            where[i] = f = min(there, key=longer)
            fields[f] = max(fields.get(f, 0), self.minutes(o, f))
        return fields, where

    def back(self, mob, field):
        """Minutes until a mob is back in a field."""
        last = self.visited.get((mob, field))
        return 0 if last is None else max(0, self.data["mobs"][mob]["respawn"] - (self.now - last) / 60)

    def fights(self, o):
        """(minutes until so many are beaten, how many of those are spent on it)."""
        left, beaten, at, work = left_of(o) or 1, 0, 0, 0
        back = {f: self.back(o.mob, f) for f in self.there(o)}
        while beaten < left and work < 1000:
            field = min(back, key=lambda f: max(at, back[f]))
            at = max(at, back[field]) + WAY_MIN + FIGHT_MIN
            work += WAY_MIN + FIGHT_MIN
            beaten += GUARDS.get((o.mob, field)) or GUARDS.get((o.mob, None), 1)
            back[field] = at + self.data["mobs"][o.mob]["respawn"]
        return at * max(1, left / beaten), work * max(1, left / beaten)

    def wait(self, errand):
        left = getattr(self.errands, "wait_left", None)
        return left(errand, self.wall) / 60 if left else 0

    def trips(self, o):
        """The same for the Ant Challenge and the boosters."""
        left = left_of(o) or 1
        if o.kind == "ant":
            times = left if _has("ant challenge", _shape(_task(o.text)), 1) else math.ceil(left / ANTS)
            return self.wait("ant_challenge") + times * ANT_MIN + (times - 1) * PASS_MIN, times * ANT_MIN
        return self.wait(f"booster:{o.colour}") + left * BOOST_MIN + (left - 1) * BOOSTER_MIN, left * BOOST_MIN

    def quest(self, q):
        """(Left with its weight still to come, {field: minutes})."""
        fields, where = self.gathering(q)
        work, longest = sum(fields.values()) + WAY_MIN * len(fields), 0
        whole, doable = True, bool(fields)
        for o in q.objectives:
            if o.done:
                continue
            if o.kind == "other" or o.kind == "ant" and not self.settings["ant_quests"] or \
                    o.kind == "vicious" and not _hunting(self.settings):
                whole = False
                continue
            doable = True
            if o.kind == "vicious":
                longest = max(longest, (left_of(o) or 1) * BEE_MIN)
            elif o.kind == "mob" or o.kind in ("ant", "booster"):
                until, busy = self.fights(o) if o.kind == "mob" else self.trips(o)
                longest, work = max(longest, until), work + busy
            elif comes_along(q, o):
                longest = max(longest, self.minutes(o, self.there(o)[0]))
        minutes = max(work, longest, UNREAD_MIN if q.unread else 0, ASIDE_MIN if q.aside else 0)
        return Left(q, minutes, whole, doable, where, minutes), fields

    def forward(self, field, minutes, q):
        """How many minutes so long a stay in a field saves another quest."""
        saved = [min(minutes, self.minutes(o, field)) for o in q.objectives
                 if not o.done and not comes_along(q, o) and serves(o, field, self.data)]
        if minutes >= FIGHT_MIN and any(o.kind == "mob" and not o.done and field in fields_for(o, self.settings, self.data)
                                        and not self.back(o.mob, field) for o in q.objectives):
            saved.append(WAY_MIN + FIGHT_MIN)  # the mobs of a field are beaten in any stay there
        return max(saved, default=0)


def by_field(parts, settings, now, visited, data, blocked, errands, wall, paces=None):
    """parts: [(quest, objective)] of any quests -> [(quest, objective, field)] in the order to do them. A field counts by
    its minutes for each part that gets on there, the way included, the fewest first. In a field the longest part first:
    the stay goes on until that one is done, and the others are done on the way. What names no field goes where another
    one takes it anyway, if that is no longer. Mobs and trips: mobs first, by the time to beat them."""
    r = _Reckoner(settings, now, visited, data, blocked, errands, wall, paces)
    fields, where, others = {}, {}, []
    gather = [i for i, (_q, o) in enumerate(parts) if o.kind in ("pollen", "goo", "petals", "tokens")]
    for i in sorted(gather, key=lambda i: not parts[i][1].field):
        o = parts[i][1]
        there = r.there(o)[:1] + [f for f in fields if f not in r.blocked and serves(o, f, r.data)]

        def longer(f, o=o):
            return max(0, r.minutes(o, f) - fields.get(f, 0)) + (0 if f in fields else WAY_MIN)
        where[i] = f = min(there, key=longer)
        fields[f] = max(fields.get(f, 0), r.minutes(o, f))
    many = Counter(where.values())
    for i, (q, o) in enumerate(parts):
        if i not in where:
            work = r.fights(o)[1] if o.kind == "mob" else r.trips(o)[1] if o.kind in ("ant", "booster") else 0
            others.append((o.kind != "mob", work, i))
    out = sorted(((fields[f] + WAY_MIN) / many[f], f, -r.minutes(parts[i][1], f), i) for i, f in where.items())
    return [(*parts[i], where[i]) for *_, i in out] + [(*parts[i], None) for *_, i in sorted(others)]


def comes_along(q, o):
    """The 1,000 snowflakes of a Beesmas quest: they take days, and come in whatever field it is in."""
    return o.kind == "tokens" and not (o.field or o.colour) and of_beesmas(q)


def order(quests, settings, now=0.0, visited=None, data=None, blocked=(), errands=None, wall=None, paces=None,
          current=None):
    """[Left] of the unfinished quests that count, in the order to do them: those that can be finished, the least time
    left first, and then those that only the player can finish. current: the title of the one begun. It stays first
    unless another one takes less than two thirds of its time. The arguments are quests.choose()'s."""
    r = _Reckoner(settings, now, visited, data, blocked, errands, wall, paces)
    found = [r.quest(q) for q in _counting(quests, settings) if not q.done]
    out = []
    for left, fields in found:
        extra = {f: sum((TOGETHER if x.whole else TOGETHER_LEFT) * r.forward(f, minutes, x.quest)
                        for x, _fields in found if x.quest is not left.quest) for f, minutes in fields.items()}
        # The field that takes the least first: the one begun stays the first. In it the longest, as the stay ends with it
        parts = sorted((fields[f] - extra[f], f, -r.minutes(left.quest.objectives[i], f), i) for i, f in left.parts.items())
        out.append(left._replace(parts=[(left.quest.objectives[i], f) for _less, f, _long, i in parts],
                                 weight=max(left.minutes / 2, left.minutes - sum(extra.values()))))

    def place(left):
        begun = left.quest.title == current
        return not left.doable, not left.whole, left.weight * (STAY_ON if begun else 1), not begun
    return sorted(out, key=place)


def about(minutes):
    return f"about {max(1, round(minutes))} min" if minutes < 90 else f"about {minutes / 60:.0f} h"


def in_words(lefts, most=6):
    """"Bucko Bee: Petals about 12 min, Polar Bear: Trail Mix about 40 min; not without you: ..."."""
    lefts = [x for x in lefts if x.doable]
    parts = [", ".join(f"{x.quest.title} {about(x.minutes)}" for x in lefts[:most] if x.whole is whole)
             for whole in (True, False)]
    more = f" and {len(lefts) - most} more" if len(lefts) > most else ""
    return "; not without you: ".join(parts).removeprefix("; ") + more if parts[1] else parts[0] + more
