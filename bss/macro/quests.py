"""Reads your quests from the game's quest menu and picks what to do next.

The menu says everything needed: "Collect 54,000,000 Pollen from the Mushroom Field.
2,594,407/54,000,000", "Defeat 8 Scorpions. 0/8", "Complete!". So no table of quests is kept; new ones
work as long as their wording does. Only the quest menu's own button is clicked, to open and close it.
QuestWatch leaves the menu open in a field and looks at one quest from a thread of its own.
This file only reads and plans: choose() can say "go to Bucko Bee", but only for givers switched on in
settings["auto_quests"], and the going and talking is errands.py. Other finished quests are left to you.
Beesmas quests are worked on after those givers' quests, if settings["beesmas"]["quests"] is on.
That, and the order of rank(), is for settings["quest_order"] "list". With "tasks", the default, the quests are worked on
side by side, see _weigh_by_task.
"""

import json
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field as dc_field, replace  # noqa: F401  (replace: for pinned.py)
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import groupby
from pathlib import Path
from typing import NamedTuple

from bss.core.contracts import Frame, StopRequested
from bss.macro.crab import Crab
from bss.macro.fieldcheck import GAME_NAMES
from bss.tracker.data import QUESTLINES

DATA = Path(__file__).resolve().parent.parent / "data" / "quest_fields.json"

# The open menu at 1920x1009 (Roblox draws it in pixels from the left, so only the bottom moves)
PANEL = (0, 170, 306, 720)
BUTTON = (83, 130)
CLOSED_WAIT = 0.9
BOX_GAP = 22  # lines further apart than this are in different boxes
HEAD_GAP = (35, 43)  # from a heading's line to its first box's (box to box it is 34 or 50, never both ways)
BOX_STEP = 50  # from one box to the next; from one heading to the next it is this for every box, and once more

# Its colours (red, green, blue), the same in every picture of 2026-12-22, by day and by night, and in the new menu of
# Beesmas (2026-12-25), where the seasonal quests have a green heading over red. Between two quests the game shows
# through. A box fills up from the left with FILL, over RED. A finished one is one colour all over that
# never rests: red 105..151, green 210..255, blue 95..140, now and then nearly FILL.
HEAD_COLOUR, SIDE_COLOUR = (229, 240, 247), (150, 195, 222)
SEASON_HEAD, SEASON_SIDE = (59, 176, 88), (208, 47, 29)
FILL, RED = (110, 255, 96), (244, 108, 85)
FINISHED = ((95, 165), (200, 256), (85, 150))
SIDE_X, BOX_X, BOX_W, BOX_H = 2, 9, 288, 40
CORNER = 4            # its corners are round
TITLE_H = 40  # at the top of the menu its title and "Always Pin" stand over the first quest (78); below it a gap of 10
HEAD_H = 30
FACE, PIN = 42, 281   # a heading's text is between the giver's face and the box to pin it with
TICK, TICK_GREY = (290, 15), (106, 119, 127)  # the middle of that box, seen from its heading's corner
HALF_TICK = 6  # so much of it to each side: it is 15 wide with round corners
LIT = (60, 104, 48, 48)  # the menu's button: 1405 white pixels in here with the menu open, none with it closed
NOTCH = 80  # how far one notch of the wheel moves it, about; show() goes by what it sees

GIVER = re.compile(r"\b(bear|bee|ant|beetle|crab|onett|gummy|chick)\b", re.I)
VERB = re.compile(r"^\W{0,2}(collect|defeat|kill|use|catch|gather|get|craft|feed|convert|grow|plant|harvest|find|raise|"
                  r"complete|earn|make|obtain|ride|pop|hit|win|play|visit|discover|donate|purchase|buy|reach|spawn|"
                  r"trade|deliver|talk|(level up|give|activate|chase|deal|let|share|match)\b|c\S*?\d)", re.I)
PETALS = ("red", "blue", "white", "scarlet", "cyan", "grey", "gray", "black", "yellow", "green", "pink", "violet",
          "merigold", "marigold", "periwinkle")
_FIELDS = sorted(((re.sub(r"[^a-z]", "", k.lower()), v) for k, v in GAME_NAMES.items()), key=lambda x: -len(x[0]))

# The six givers whose quests never run out, one quest at a time each. The rest are here so that a misread name
# isn't taken for one of the six: any two of these names differ by three letters or more.
REPEATERS = ("Black Bear", "Brown Bear", "Bucko Bee", "Honey Bee", "Polar Bear", "Riley Bee")
GIVERS = REPEATERS + ("Mother Bear", "Panda Bear", "Science Bear", "Spirit Bear", "Dapper Bear", "Gummy Bear",
                      "Robo Bear", "Bee Bear", "Sun Bear", "Onett")
WALKED_TO = ("Bee Bear",)  # the others errands.json has a way to
HONEY_HUNT = "Honey Bee's Honey Hunt"  # the one repeating quest whose heading has no "Giver:" (live, 2026-12-21)

# The quests of Beesmas 2026 and who gives them. Eleven were read in the game (2026-12-25), the others are from guides.
# Everybody but Bee Bear has only one of them, beside the quests that keep coming.
BEESMAS = {
    "Beesmas Begins": "Bee Bear", "The Basics of Beesmas": "Bee Bear", "Our First Delivery": "Bee Bear",
    "Stick Bug's Nymph Hats": "Stick Bug",
    "Mother Bear's Gingerbread House": "Mother Bear",
    "Bucko Bee's Snow Machine": "Bucko Bee", "Brown Bear's Stockings": "Brown Bear",
    "Science Bear's Beesmas Lights": "Science Bear", "Dapper Bear's Samovar": "Dapper Bear",
    "Panda Bear's Snowbear": "Panda Bear", "Polar Bear's Beesmas Feast": "Polar Bear",
    "Riley Bee's Honeyday Candles": "Riley Bee", "Black Bear's Honey Wreath": "Black Bear",
    "Onett's Yard Art on The Lid": "Onett", "Gummy Bear's Goo Years Beacon": "Gummy Bear",
    "Spirit Bear's Galentine Shrine": "Spirit Bear", "Honey Bee's Honey Wreath?": "Honey Bee",
    "Robo Bear's Party Cake": "Robo Bear"}
# Those that take nothing when they are handed in. The others want stickers or berries of yours, and the box that says so
# may not have been read: only these are ever handed in.
FREE = {"Beesmas Begins", "The Basics of Beesmas", "Our First Delivery", "Mother Bear's Gingerbread House",
        "Bucko Bee's Snow Machine", "Brown Bear's Stockings", "Polar Bear's Beesmas Feast",
        "Riley Bee's Honeyday Candles", "Black Bear's Honey Wreath", "Gummy Bear's Goo Years Beacon"}
COSTLY = {giver for name, giver in BEESMAS.items() if name not in FREE}

# Tokens that turn up while bees gather, whatever the field (wiki Ability Tokens page; snowflakes fall on every field),
# and the food that does in some: (colour, field), the berries as Natro goes, the rest by the wiki's page of each.
# Any other token (Glue, Gumdrops, Sprout...) is an item.
GATHER_TOKENS = ("ability", "boost", "honey", "bomb", "focus", "haste", "mark", "melody", "love", "link", "inspire",
                 "pulse", "morph", "snowflake")
FOOD = {"blueberr": ("blue", None), "strawberr": (None, "Strawberry"),  # "Blueberry Tokens", "Blueberries Tokens"
        "sunflower seed": (None, "Sunflower"), "treat": (None, "Clover")}
# The kinds of tokens.py that hold the tokens an objective names, seen from above: the first name in it counts, so what
# is told apart by more than its colour comes first. A kind of its own in tokens.KINDS is asked for by itself.
TOKEN_KINDS = frozenset(("honey", "blue", "red", "white", "link", "royal_jelly", "coconut", "blueberry", "strawberry", "sunflower_seed",
                         "pineapple", "treat", "gumdrop", "ticket", "morph", "balloon", "other"))
NAMED_TOKENS = (("blueberr", {"blueberry"}), ("strawberr", {"strawberry"}), ("sunflower seed", {"sunflower_seed"}),
                ("pineapple", {"pineapple"}), ("treat", {"treat"}), ("token link", {"link"}), ("link token", {"link"}),
                ("morph token", {"morph"}), ("honey token", {"honey"}), ("snowflake", {"other"}),
                ("inspire", {"inspire"}), ("focus token", {"focus"}), ("haste token", {"haste"}),
                ("melody token", {"melody"}), ("mark token", {"honey_mark", "pollen_mark"}),
                ("love token", {"baby_love", "tabby_love", "puppy_love"}),
                ("ability token", {"blue", "red", "white", "link", "balloon"}), ("pulse token", {"blue", "red"}),
                ("boost token", {"blue", "red", "white"}), ("bomb token", {"blue", "red", "white"}))
# Objectives no field is chosen for, though their tokens lie about in one: "Collect 40 Pineapple Tokens."
_BY_THE_WAY = re.compile(r"collect(plneapples?(tokens?)?|tokenllnks?(tokens?)?)")
ALONG = ("make honey", "collect snowflakes", "collect stacks of inspire")  # these come in any field, too
# Not done by gathering, though there is "Goo", "Pollen" or "Honey Tokens" in it: 'Complete 10 "Collect Goo" quests in
# Robo Bear's Challenge', "Discover the Goo Unit Hive Combo", "Collect 400,000 Pollen with the Pulsar" (a tool)
ELSEWHERE = ("in robo bears challenge", "hive combo", "in the hub field", "pollen with the")
ANTS = ("ants", "fire ants", "army ants", "flying ants", "giant ants")
ANY_MOB = "any mob"  # in quest_fields.json: where to fight when it doesn't matter what
TRIPS = ("feed", "ant", "booster")  # kinds that are no gathering: feeding.py, errands.py
FEEDS_FOR = ("Bucko Bee", "Riley Bee")  # whose quests the bees are fed for (settings: feed_berries)
BERRIES = {"blueberr": "Blueberry", "strawberr": "Strawberry"}  # and what with
_COLOURED = "(pollen|abl|boost|bomb|flower|fleld|goo|bloom)"  # what has a colour, by the shape of its first letters
_GOO = re.compile(r"\b([gc6][o0]{2}|g[o0]\w|g\w[o0])(\b|from)", re.I)


# -- reading past the OCR's slips

@lru_cache(maxsize=8192)
def _slips(want, text, anywhere=False):
    """Fewest letters to change, add or drop to turn text (anywhere: some stretch of it) into want."""
    row = [0] * (len(text) + 1) if anywhere else list(range(len(text) + 1))
    for i, a in enumerate(want, 1):
        new = [i]
        for j, b in enumerate(text, 1):
            new.append(min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (a != b)))
        row = new
    return min(row) if anywhere else row[-1]


def _close(a, b, slips):
    return abs(len(a) - len(b)) <= slips and _slips(a, b) <= slips


_ALIKE = str.maketrans("0158i|", "olsbll")
_RUN_IN = re.compile(r"^c\S*?[\d.,][\do.,]+\S*", re.I)  # "Coii8R30.ooo.ooo", "collecil.ooo.ooo": Collect 30,000,000
_NUMBER = re.compile(r"(?=.*\d)[\dolisb.,;:'`]+|[o.,]+|[il]o")


def _shapes(text):
    """Its words without the numbers, and look-alike letters made one: Blue, Biue and B1ue are the same."""
    words = (w.translate(_ALIKE) for w in _RUN_IN.sub("collect", text.lower()).split() if not _NUMBER.fullmatch(w))
    return [w for w in (re.sub(r"[^a-z]", "", w) for w in words) if w]


@lru_cache(maxsize=2048)
def _shape(text):
    return "".join(_shapes(text))


def _has(want, shape, slips):
    return _slips(_shape(want), shape, anywhere=True) <= slips


def _task(text):
    """What a box asks for, without the progress behind it: up to "Complete!" or "3/50", or its first sentence."""
    text = re.split(r"complete!|\bcom\w{3,6}\W{0,3}talk|(?<![a-z])[\do][\do.,;'` ]*/\s*[\do]", text, flags=re.I)[0]
    sentence = re.match(r"\S+ .*?[a-z]\.(?=\s+[\do(])", text, re.I)
    return sentence[0] if sentence else text


def _verb(text):
    """Whether it starts the way objectives do. What is left of a box cut off by the menu's edge doesn't."""
    first = (_shapes(text) or [""])[0]
    return bool(VERB.match(text)) or _close("collect", first, 1) or _close("defeat", first, 1) or any(
        first[:1] == v[0] and _close(v, first, n) for v, n in (("collect", 2), ("defeat", 2), ("catch", 1)))


def giver_name(text):
    """The giver meant by a name as read: "Gifted Bucko Bee" is Bucko Bee, and so is "8ucko Bec". None: nobody known."""
    shape = _shape(text)
    if _slips("glfted", shape[:6]) <= 1:
        shape = shape[6:]
    near = sorted((_slips(_shape(g), shape), g) for g in GIVERS)[:2]
    slips, name = near[0]
    return name if slips <= (2 if len(name) > 8 else 1) and slips < near[1][0] else None


def _talk_to(text):
    """Every box of a quest ends in "Complete! Talk to Gifted Bucko Bee." once all of it is done, and only then:
    whom to talk to, "" if the name can't be read, or None."""
    shape = _shape(text)
    if not _has("complete talk to", shape, 2):
        return None
    return giver_name(shape.rpartition("talkto")[2]) or ""


@dataclass
class Objective:
    text: str
    # pollen | mob | petals | tokens | goo | ant (ants, Ant Field, Ant Challenge) | booster | vicious (a hunt at night,
    # vicious.py) | feed (berries to the bees) | other (left to you)
    kind: str = "other"
    field: str = None
    colour: str = None  # booster: blue, red or mountain
    mob: str = None
    food: str = None  # feed: Blueberry or Strawberry
    have: int = None
    need: int = None
    done: bool = False
    place: int = None  # which box of its quest it is, from 0 (only QuestMenu.glance says)


@dataclass
class Quest:
    giver: str
    name: str
    objectives: list = dc_field(default_factory=list)
    boxes: int = None  # how many objectives the menu shows for it; None: the next heading wasn't on the same screen
    aside: int = 0  # how many objectives were read but left out here (tasks.QuestTask.without_stalled)

    @property
    def title(self):
        return f"{self.giver}: {self.name}" if self.giver and self.name != HONEY_HUNT else self.name

    @property
    def unread(self):
        """Objectives that are in the menu but couldn't be read."""
        return max(0, (self.boxes or 0) - len(self.objectives) - self.aside)

    @property
    def done(self):
        if any(_talk_to(o.text) is not None for o in self.objectives):
            return True
        return bool(self.objectives) and all(o.done for o in self.objectives) and not (self.unread or self.aside)

    @property
    def turn_in_to(self):
        """The giver's plain name: as a finished box says, else from the heading. None: not known, or a Beesmas quest
        that isn't finished (he has another one, and that is the one that keeps coming) or that only you hand in."""
        if of_beesmas(self) and (self.takes or not self.done):
            return None
        return next(filter(None, (_talk_to(o.text) for o in self.objectives)), None) or giver_name(self.giver) or \
            _seasonal_giver(self)

    @property
    def takes(self):
        """Whether handing it in costs something of yours, "Obtain 1 ... Sticker to give to Onett.", or may do so, as
        not every box could be read, or it is a Beesmas quest that isn't known to be free."""
        return self.asks_a_gift or beesmas_name(self.title) not in FREE and (self.unread > 0 or of_beesmas(self))

    @property
    def asks_a_gift(self):
        shapes = [_shape(_task(o.text)) for o in self.objectives]
        return any(_has("to give to", s, 1) or s.startswith(_shape("give")) for s in shapes)


def load_data(path=DATA):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _int(text):
    digits = re.sub(r"\D", "", re.sub(r"[OoQ]", "0", text))
    return int(digits) if digits else None


def _amount(task):
    """The number a task asks for, or None."""
    return _int((re.search(r"\d\S*", task) or [""])[0])


def may_be(o, other):
    """Whether these may be the same objective, with a word misread in one of them ("Defeat 1 spidg"): they ask for the
    same amount, and in what both were understood they agree."""
    need, theirs = (x.need or _amount(_task(x.text)) for x in (o, other))
    return bool(need) and need == theirs and (o.kind == other.kind or "other" in (o.kind, other.kind)) and all(
        a == b or a is None or b is None for a, b in ((o.field, other.field), (o.colour, other.colour), (o.mob, other.mob)))


def field_of(task):
    """The field a task names ("Ant" for the Ant Field), or None: its whole name, then with slips, then what is
    left of it when the box's second line is missing ("... Pollen from the Strawberry")."""
    letters = re.sub(r"[^a-z]", "", task.lower())
    name = next((name for key, name in _FIELDS if key in letters), None) or ("Ant" if "antfield" in letters else None)
    if name:
        return name
    shape = _shape(task)
    names = [(_shape(key), name) for key, name in _FIELDS] + [("antfleld", "Ant")]
    slips, _length, name = min((_slips(key, shape, anywhere=True), -len(key), name) for key, name in names)
    if slips <= (1 if name in ("Ant", "Rose") else 2):
        return name
    rest = re.search(r"(?:from|ln)the(\w{3,})$", shape)
    near = [n for _key, n in names if rest and (_shape(n).startswith(rest[1]) or rest[1].startswith(_shape(n)))]
    return near[0] if len(near) == 1 else None


def colour_of(task):
    """The first colour in a task: as a word, run together with the next one ("Bluepollen"), or with a slip in it
    where a colour is to be expected ("Blve Pollen"; "Glue Token" is none)."""
    known, words = {_shape(c): c for c in PETALS}, _shapes(task)
    colour = next((known[w] for w in words if w in known), None)
    joined = re.search(r"(red|blue|whlte)" + _COLOURED, "".join(words))
    if colour or joined:
        return colour or known[joined[1]]
    return next((known[c] for w, after in zip(words, words[1:]) if re.match(_COLOURED, after)
                 for c in known if _close(c, w, 1)), None)


def parse_objective(text):
    """An Objective from one box's text."""
    o = Objective(text)
    low = text.lower()
    squashed = re.sub(r"[^a-z]", "", low)
    o.done = "complete!" in low or squashed.endswith("complete") or _talk_to(text) is not None or \
        len(squashed) > 16 and _slips("complete", _shape(text)[-8:]) <= 1
    m = re.search(r"(?<![a-zA-Z])([\dOo][\dOo.,;'` ]*)/\s*([\dOo][\dOo.,;'`]*)\s*$", text)
    task = _task(text)
    if m:
        o.have, o.need = _int(m[1]), _int(m[2])
        # The game says "Complete!" at the end, not "8/8": more than needed is a digit too many or one lost (2026-12-24:
        # "14.8309726/110,000.000" of 14,830,726 counted as finished)
        if o.have is not None and o.need and o.have > o.need:
            o.have = None
        elif o.have is not None and o.have == o.need and _amount(task) in (None, o.need):
            o.done = True
    words = _shapes(task)
    shape = "".join(words)
    if not shape:
        return o
    if any(_has(x, shape, 1) for x in ELSEWHERE) or shape.startswith(_shape("give")):  # "... or a Petal Wand sticker"
        return o
    pollen, petals = _has("pollen", shape, 1), "petal" in shape or "bloom" in shape or _has("bloom petal", shape, 2)
    goo = not pollen and _verb(text) and _GOO.search(task)
    o.field = field_of(task) if pollen or petals or goo else next((n for key, n in _FIELDS if key in squashed), None)
    berry = next((name for b, name in BERRIES.items() if _has(f"feed {b}", shape[:len(b) + 6], 1)), None)
    if berry and _has("to your bees", shape, 2):  # Bitterberries are 3 off
        o.kind, o.field, o.food = "feed", None, berry
        return o
    colour = colour_of(task)
    plain = colour if colour in ("red", "blue", "white") else None
    food = next((f for f in FOOD if _has(f, shape, len(f) // 6)), None)
    if o.field == "Ant" or _has("ant challenge", shape, 1) and _verb(text):
        o.kind, o.field = "ant", None
    elif petals:
        o.kind, o.colour = "petals", {"gray": "grey", "marigold": "merigold"}.get(colour, colour)
    elif re.match(r"(defeat|kill)", low) or _slips("defeat", words[0]) <= 2:
        _defeat(o, squashed, re.sub("^(defeat|klll)", "", shape) if re.match(r"(defeat|klll)", shape)
                else "".join(words[1:]))
    elif _has("field booster", shape, 2):
        o.kind, o.field = "booster", None  # "Mountain Top Field Booster" isn't the field
        o.colour = colour if colour in ("red", "blue") else "mountain"  # that one is also just "the Field Booster"
    elif _has("token", shape, 1) and not pollen and _verb(text):
        if _has("ragetoken", shape, 1):  # rage only comes while fighting: gathering brings none (Natro: kill all)
            o.kind, o.mob = "mob", ANY_MOB
        elif food:
            o.kind, (o.colour, o.field) = "tokens", FOOD[food]
        elif any(_has(t + "token", shape, 2 if t == "ability" else 1) for t in GATHER_TOKENS):
            o.kind, o.colour = "tokens", plain
        elif o.field and _has("tokens in the", shape, 1):  # "Collect 25 Tokens in the Clover Field.": of any kind
            o.kind = "tokens"
    elif goo:
        o.kind, o.colour = "goo", None if o.field else plain
    elif pollen:
        o.kind, o.colour = "pollen", plain
        if o.field == "Blue Flower" and "bluepollen" not in squashed:
            o.colour = None
    elif food and _close("collect", words[0], 2) and len(shape) < len(f"collect{food}") + 5:  # not "... from Planters"
        o.kind, (o.colour, o.field) = "tokens", FOOD[food]
    elif any(_close(_shape(x), shape, len(x) // 8) for x in ALONG):
        o.kind = "tokens"
    return o


def _defeat(o, squashed, beaten):
    """Which mob an objective wants beaten; beaten: the shape of what comes after "Defeat 8"."""
    if beaten == "ant" or any(_close(_shape(a), beaten, 1) for a in ANTS):
        o.kind = "ant"
        return
    if _has("vicious bee", beaten, 2):
        o.kind = "vicious"
        return
    mobs = [m for m in load_data()["mobs"] if m != ANY_MOB]
    mob = next((m for m in mobs if m.replace(" ", "") in squashed), None) or \
        ("mantis" if "mantes" in squashed else "werewolf" if "werewol" in squashed else None) or \
        next((m for m in mobs if _has(m.replace("wolf", "wol"), beaten, len(m) // 5)), None)
    if mob:
        o.kind, o.mob = "mob", mob
        if mob == "spider" and "field" not in squashed:
            o.field = None


@lru_cache(maxsize=2048)
def beesmas_name(text):
    """The Beesmas quest meant by "Bucko Bee's Snow Machine" or "Bucko Bee: Snow Machine", read with a slip or not: its
    name in BEESMAS, or None."""
    shape = _shape(text)
    return next((name for name in BEESMAS for x in (_shape(name), _shape(name.replace("'s ", " ", 1)))
                 if _close(x, shape, max(1, len(x) // 7))), None)


def _without_face(text):
    """A heading without what the reader makes of the giver's round picture before it. A letter or two are dropped only
    if a giver or a quest that is known comes after them: "A Breath Of Blue" is one."""
    text = re.sub(r"^([^\w\"'(]+|\W+\s)", "", text)
    first, _, rest = text.partition(" ")
    rest = re.sub(r"^\W+", "", rest)
    if len(first) > 2 or not rest:
        return text
    if beesmas_name(rest) or giver_name(rest.partition(":")[0]) or giver_name(" ".join(rest.split()[:2])):
        return rest
    name = (_listed(rest) or [""])[0]
    return rest if name and _slips(_letters(name), _letters(rest)) < _slips(_letters(name), _letters(text)) else text


def heading(text, one_line=True, over_a_box=False):
    """(giver, name) of a line like "Bucko Bee: Booster", or None. A slip in the giver's name doesn't hide it, nor
    does a lost colon if the line stands over_a_box the way headings do (the bee menu has "Bucko Bee" in it too):
    a quest that seems to be missing would send the macro off to its giver.
    A Beesmas quest is ("", its name in BEESMAS), whichever way it is written: its giver has another quest as well, and
    that is the one that keeps coming."""
    clean = _without_face(text)
    if one_line and not VERB.match(clean) and not re.search(r"\.$|\d\s*/", clean) and beesmas_name(clean):
        return "", beesmas_name(clean)
    if clean != text and giver_of(clean):
        return giver_of(clean), HONEY_HUNT if giver_of(clean) == "Honey Bee" else clean
    text = clean
    m = re.match(r"^([A-Z][\w.' -]{2,30}?)\s*:\s*(\S.*)$", text)
    if m and GIVER.search(m[1]) and not VERB.match(text):
        return giver_name(m[1]) or m[1].strip(), m[2].strip()
    if not one_line or text.endswith(".") or not (over_a_box or re.search("[:;]", text)) or giver_of(text):
        return None
    words = text.split()
    for n in (2, 3):  # "Gifted" is a word more
        giver = giver_name(" ".join(words[:n])) if len(words) > n else None
        if giver and not _shape(words[n - 1]).endswith("s"):  # "Bucko Bee's Snow Machine" is a seasonal quest
            return giver, " ".join(words[n:]).lstrip(":;. ")
    m = re.match(r"^([^:;]{5,30}?)\s*[:;]\s*(\S.*)$", text)  # no space after the colon, or in the name
    giver = giver_name(m[1]) if m else None
    return (giver, m[2].strip()) if giver else None


def parse_page(lines, red=(), heads=None):
    """[(top, text)] of one screen of the menu -> [("quest", giver, name) | ("objective", text) |
    ("boxes", how many the quest before has)]. red: the upper edges of boxes with red in their bar; their objectives are
    ("objective", text, "red"). heads: the upper edges of the headings, if the menu's colours tell; then those are the
    headings and nothing else, and one that couldn't be read has the name NAME_LOST."""
    boxes = []
    if heads:
        lines = list(lines) + [(y + 8, NAME_LOST) for y in heads if not any(y - 2 <= top < y + HEAD_H for top, _t in lines)]
    for top, text in sorted(lines):
        text = text.strip()
        if not text:
            continue
        if boxes and top - boxes[-1][1] <= BOX_GAP:
            boxes[-1][1] = top
            boxes[-1][2].append(text)
        else:
            boxes.append([top, top, [text]])
    out, before = [], None  # before: where the heading before was
    for i, (first, last, texts) in enumerate(boxes):
        text = " ".join(texts)
        # One line, a little closer to its first box than boxes are. Story quests show only their name there
        gap = boxes[i + 1][0] - last if i + 1 < len(boxes) else None
        over_a_box = gap is not None and HEAD_GAP[0] <= gap <= HEAD_GAP[1] and first == last
        if heads is not None:
            over_a_box = any(y - 2 <= first < y + HEAD_H for y in heads)
        head = heading(text, first == last, over_a_box) if over_a_box or heads is None else None
        if head is None and (over_a_box or heads is None) and first == last and not text.endswith("."):
            giver = giver_of(text)
            if giver or over_a_box:
                head = giver, HONEY_HUNT if giver == "Honey Bee" else text
        if head:
            if before is not None:
                out.append(("boxes", round((first - before) / BOX_STEP) - 1))
            before = first
            out.append(("quest", *head))
        elif i == len(boxes) - 1 and first == last and not text.endswith(".") and not VERB.match(text):
            continue  # maybe a heading whose boxes are below the edge: the next screen shows it again
        else:
            out.append(("objective", text, "red") if any(y - 2 <= first < y + BOX_H for y in red) else ("objective", text))
    return out


def _letters(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _listed(name):
    """(its name there, giver) of a quest in the tracker's questlines, or None."""
    want, shape = _letters(name), _shape(name)
    names = [(HONEY_HUNT, "Honey Bee")] + [
        (x, giver) for giver, lines in QUESTLINES.items()
        for quests in (lines.values() if isinstance(lines, dict) else [lines]) for x in quests]
    exact = next((x for x in names if _letters(x[0]) == want), None)
    if exact or len(shape) < 6:
        return exact
    return next((x for x in names if _close(_shape(x[0]), shape, len(shape) // 6)), None)


def giver_of(name):
    """Who gives a quest whose heading is only its name; "" if it isn't in the tracker's questlines."""
    return (_listed(name) or ("", ""))[1]


NAME_LOST = "(name not read)"


def merge(pages):
    """Quests from the menu's screens, top to bottom; screens overlap, so a box can show twice."""
    quests, current, before, here = [], None, [], []  # before, here: the quests on the screen before, and on this one
    # Quests whose heading showed but wasn't read, mostly because it is on another screen; and the quests of the screen
    # before, if it was the first heading: then the menu's upper edge may have cut it off, and it is one of those
    lost = []
    for page in pages:
        above = True  # above the screen's first heading: boxes of a quest that was on the screen before, too
        before, here = here or before, []
        for item in page:
            if item[0] == "quest":
                cut_off = list(before) if above and not here else []
                above, new = False, Quest(item[1], item[2])
                current = None if item[2] == NAME_LOST else next((q for q in quests if _same_quest(q, new)), None)
                if current is None:
                    current = new
                    if item[2] == NAME_LOST:
                        lost.append((current, cut_off))
                    else:
                        quests.append(current)
                here.append(current)
            elif current is None:
                continue
            elif item[0] == "boxes":
                current.boxes = max(item[1], current.boxes or 0)
            else:
                o = parse_objective(item[1])
                if "red" in item[2:]:  # whatever was read
                    o.done = False
                if above:  # not always the last one: the box shows on both screens
                    # Never one from further up (2026-12-24: "Defeat 101 Rhino Beetles. Complete!" of another quest
                    # finished Bucko Bee's "Defeat 10 Rhino Beetles")
                    current = _owner(before, o) or current
                    if current not in here:
                        here.append(current)
                giver, to = giver_name(current.giver), _talk_to(o.text)
                if giver and to and to != giver:  # another giver's: the heading in between wasn't read
                    current = next((q for q in quests if giver_name(q.giver) == to), None) or Quest(to, NAME_LOST)
                    if current not in quests:
                        quests.append(current)
                twin = next((x for x in current.objectives if _same(x.text, o.text)), None)
                if twin is None:
                    if _verb(o.text) and _shape(_task(o.text)) or o.kind != "other":
                        current.objectives.append(o)
                elif o.done or (twin.have or 0) < (o.have or 0) or len(o.text) > len(twin.text) and not twin.done:
                    current.objectives[current.objectives.index(twin)] = o
    for q, whose in lost:
        # 2026-12-26: three of "Science Bear's Beesmas Lights" were only on the screen that cut off its heading
        whose = max(reversed(whose), key=lambda x: len(_shared(q, x)), default=None)
        if whose and q.boxes and whose.boxes in (None, q.boxes):
            both = _shared(q, whose)
            more = [o for o in q.objectives if not any(o is x for x in both)]
            if both and len(whose.objectives) + len(more) <= q.boxes:
                whose.objectives += more
                whose.boxes = q.boxes
                continue
        # A finished one is left out only if all of it is in another: it may be one that costs something, or one that
        # would count as handed in
        same = any if not any(_talk_to(o.text) is not None for o in q.objectives) else \
            lambda _owned: any(all(_owner([x], o) for o in q.objectives) for x in quests)
        if q.objectives and not same(_owner(quests, o) for o in q.objectives):
            quests.append(q)
    return quests


def _same_quest(a, b):
    """One heading read twice. The six have one quest at a time, so there a slip in the name is let through."""
    if _letters(a.title) == _letters(b.title):
        return True
    a, b, same = _shape(a.name), _shape(b.name), a.giver == b.giver and a.giver in REPEATERS
    return same and _close(a, b, max(1, len(a) // 5))


def _owner(quests, o):
    """The quest that has this box already; with two of them the one that asks for the same amount."""
    have = [(q, x) for q in reversed(quests) for x in q.objectives if _same(x.text, o.text)]
    return next((q for q, x in have if _amount(_task(x.text)) == _amount(_task(o.text))), have[0][0] if have else None)


def _shared(a, b):
    """a's objectives that b has too, for the same amounts."""
    return [o for o in a.objectives if any(_same(x.text, o.text) and _amount(_task(x.text)) == _amount(_task(o.text))
                                           for x in b.objectives)]


def _same(a, b):
    """Two reads of one box: the same letters before the progress, but for a slip or two in a long one. A box cut
    off at the edge of the screen is the start of the whole one; "Catch 250 Blue Bloom Petals." is whole, and not
    the start of "Catch 10 Blue Bloom Petals in the Clover Field."."""
    (a_shape, a), (b_shape, b) = sorted(((_shape(_task(t)), t.strip()) for t in (a, b)), key=lambda x: len(x[0]))
    cut_off = _task(a) == a and not a.endswith(".")
    if len(a_shape) < 16:
        return a_shape == b_shape
    return _close(a_shape, b_shape, 2) or cut_off and b_shape.startswith(a_shape)


def without_colours(frame):
    """The menu's dark letters on white: each pixel's brightest channel. The boxes fill up from red to green, and at
    the seam the reader lost or made up letters ("138,430,117/350,000,000" with the seam in it was left out, or read
    as 1384309117: more than enough). It also passes over a line of digits alone less often this way.
    A few rows at a time: another thread gets no turn inside bytes(map(...)), and it may be timing a step."""
    b, part = frame.bgra, max(1, frame.width) * 4 * 8
    out = bytearray(b"\xff") * len(b)
    for i in range(0, len(b), part):
        c = b[i:i + part]
        v = bytes(map(max, c[0::4], c[1::4], c[2::4]))
        out[i:i + part:4] = out[i + 1:i + part:4] = out[i + 2:i + part:4] = v
    return Frame(frame.width, frame.height, bytes(out))


def for_reading(panel, found):
    """The menu's picture for the text reader: dark letters on white, only the text in the headings. found: its Blocks.
    The seasonal headings are white letters on green."""
    out, w = without_colours(panel), panel.width * 4
    b = bytearray(out.bgra)
    for block in found:
        if not block.head:
            continue
        for y in range(max(0, block.top - 3), min(panel.height, block.top + BOX_H - 1)):
            b[y * w:y * w + FACE * 4] = b"\xff" * (FACE * 4)  # the face is a little taller than the heading
            if y < block.top + HEAD_H:
                b[y * w + PIN * 4:(y + 1) * w] = b"\xff" * (w - PIN * 4)
                if block.season and y >= block.top:
                    row = panel.bgra[y * w + FACE * 4:y * w + PIN * 4]
                    v = bytes(255 - min(c) for c in zip(row[0::4], row[1::4], row[2::4]))
                    for i in range(3):
                        b[y * w + FACE * 4 + i:y * w + PIN * 4:4] = v
    return Frame(out.width, out.height, bytes(b))


def larger(frame, k):
    """The frame k times as large, each pixel repeated."""
    w, b = frame.width * 4, frame.bgra
    rows = (b"".join(b[i:i + 4] * k for i in range(y * w, (y + 1) * w, 4)) * k for y in range(frame.height))
    return Frame(frame.width * k, frame.height * k, b"".join(rows)) if k > 1 else frame


def _near(colour, want, by=10):
    return max(abs(a - b) for a, b in zip(colour, want)) <= by


@dataclass
class Box:
    top: int
    filled: float = None    # how far its bar is, 0 to 1. None: not the colours of a bar
    finished: bool = False  # has the colour only finished ones have. Not having it says nothing: see FILL


@dataclass
class Block:
    """One quest of the open menu, or as much of it as shows: where it is by the menu's colours."""
    top: int     # its heading's upper edge
    end: int     # its lower edge
    head: bool   # the heading shows
    cut: bool    # goes on below the menu's edge
    boxes: list  # the whole ones
    quest: Quest = None
    season: bool = False  # in the colours of a Beesmas quest


def bar(panel, y):
    """(filled, finished) of the box with its upper edge at y. Two rows below the edge there are no letters yet."""
    row = [panel.pixel(x, y + 2) for x in range(BOX_X + CORNER, BOX_X + BOX_W - CORNER)]
    red = next((i for i, c in enumerate(row) if _near(c, RED)), None)
    if red is not None:
        good = all(_near(c, RED) for c in row[red + 2:]) and all(_near(c, FILL) for c in row[:max(0, red - 2)])
        return ((red + CORNER) / BOX_W if red else 0, False) if good else (None, False)
    if not all(_near(c, row[0], 3) for c in row) or not all(a <= v < b for v, (a, b) in zip(row[0], FINISHED)):
        return None, False
    return 1.0, not _near(row[0], FILL, 12)


def blocks(panel):
    """[Block] of a picture of the menu, by its colours alone; [] if it isn't open (or still sliding in)."""
    if panel.width < BOX_X + BOX_W or not panel.height:
        return []
    side = [panel.pixel(SIDE_X, y) for y in range(panel.height)]
    rows = "".join("h" if _near(c, HEAD_COLOUR) or _near(c, SEASON_HEAD) else
                   "s" if _near(c, SIDE_COLOUR) or _near(c, SEASON_SIDE) else "." for c in side)
    out = []
    for m in re.finditer("(h*)(s{9,})|h{9,}", rows):
        box = "".join("b" if c == "s" and not _near(panel.pixel(BOX_X + CORNER + 1, y), side[y]) else " "
                      for y, c in enumerate(m[0], m.start()))
        found = [Box(m.start() + b.start(), *bar(panel, m.start() + b.start()))
                 for b in re.finditer("b+", box) if BOX_H - 2 <= len(b[0]) <= BOX_H + 2]
        out.append(Block(m.start(), m.end(), bool(m[1]) or m[0][0] == "h", m.end() == len(rows), found,
                         season=any(_near(side[m.start()], c) for c in (SEASON_HEAD, SEASON_SIDE))))
    return out if any(b.filled is not None for block in out for b in block.boxes) else []


def ticked(panel, block):
    """Whether the quest is pinned, by the box in its heading: True, False, or None when it doesn't look like either.
    Empty it is one grey all over, else a white tick is drawn in it."""
    x, y = TICK[0], block.top + TICK[1]
    if not block.head or block.top < 0 or y + HALF_TICK >= panel.height or x + HALF_TICK >= panel.width:
        return None
    inside = [panel.pixel(a, b) for a in range(x - HALF_TICK + 1, x + HALF_TICK) for b in range(y - HALF_TICK + 1, y + HALF_TICK)]
    grey, white = sum(_near(c, TICK_GREY, 6) for c in inside), sum(min(c) > 200 for c in inside)
    if grey == len(inside):
        return False
    return True if white >= 8 and grey > len(inside) // 2 else None


def _zeros(n):
    return len(str(n)) - len(str(n).rstrip("0"))


def _in_box(text, box):
    """The Objective in a box, its text checked against its bar: red in it means unfinished, whatever was read."""
    o = parse_objective(text)
    amount = _amount(_task(text))
    if o.need and amount and amount != o.need and max(amount, o.need) > 9999 and _slips(str(amount), str(o.need)) <= 2:
        o.need = max(o.need, amount, key=_zeros)  # "0/32.0009000" of 32,000,000: the round one
    if box.filled is None:
        return o
    if box.filled < 1:
        o.done = False
        if o.have is not None and o.need and abs(o.have / o.need - box.filled) > 0.03:
            o.have = None
    elif box.finished and o.need is None:
        o.done = True
    return o


def _named(titled, title):
    """The ones of [(Quest, anything)] that have this title: exactly, or else the one that has it with a slip."""
    exact = [x for x in titled if _letters(x[0].title) == _letters(title)]
    if exact:
        return exact
    giver, _, name = title.rpartition(": ")
    if name == NAME_LOST:  # its heading wasn't read then: the giver's only quest
        near = [x for x in titled if x[0].giver == giver]
        return near if len(near) == 1 else []
    want, shape = Quest(giver, name), _shape(title)

    def digits(t):
        return re.sub(r"\D", "", t)
    near = [x for x in titled if _same_quest(x[0], want) or digits(x[0].title) == digits(title) and
            _close(_shape(x[0].title), shape, max(1, len(shape) // 8))]
    return near if len(near) == 1 else []


class QuestMenu:
    """Opens the quest menu, reads all of it and closes it again (read), or leaves it open at one quest (show) for
    looks without any input (glance)."""

    def __init__(self, driver, ocr, wait, log=None, max_pages=20, always_close=False):
        self.driver, self.ocr, self.wait = driver, ocr, wait
        self.log = log or (lambda message: None)
        self.max_pages = max_pages
        self.always_close = always_close  # during a run: an open menu hides the left of the field
        self.red = []      # the boxes with red in their bar, in the picture lines() last read
        self.heads = None  # its headings; None: its colours aren't known here
        self.shown = None  # the quest as show() last saw it
        self.gone = False  # show() went through all of the menu, could read every heading, and the quest wasn't there

    def lines(self):
        frame, self.red, self.heads = self.driver.game_frame(), [], None
        if frame is None:
            return []
        panel, h = self._panel(frame)
        found = blocks(panel)
        if found:
            self.red = [box.top for b in found for box in b.boxes if box.filled is not None and box.filled < 1]
            self.heads = [b.top for b in found if b.head]
        elif not self._lit(frame):
            return []  # closed: a pinned quest shows in the same place
        return self._lines(panel, h, found)

    @staticmethod
    def _lit(frame):
        """Whether the menu's button looks like the menu is open."""
        x, y, w, h = LIT
        b = frame.crop(x, y, w, h)
        if (b.width, b.height) != (w, h):
            return True
        return sum(min(c) >= 245 for c in zip(b.bgra[0::4], b.bgra[1::4], b.bgra[2::4])) > 600

    @staticmethod
    def _panel(frame):
        """The open menu's part of the picture, and its height."""
        x, y, w, h = PANEL
        h = min(h, frame.height - y - 115)
        return frame.crop(x, y, w, h), h

    def _lines(self, panel, h, found=()):
        w = PANEL[2]
        panel = for_reading(panel, found)
        result = self.ocr(panel) or {}
        k = w / (result.get("width") or w)
        out = []
        for line in result.get("lines", []):
            words = line.get("words") or []
            if words:
                top, tall = words[0]["y"] * k, words[0]["h"] * k
                if found and not any(b.top - 2 <= top < b.end for b in found):
                    continue  # the menu's own title, or the game between two quests
                if top > 4 and top + tall < h - 6:  # a line cut off by the menu's edge shows on the next screen
                    out.append((top, line["text"]))
        return out + self._second_lines(panel, sorted(out)) + self._headings(panel, out, found, h)

    def _headings(self, panel, lines, found, h):
        """The headings that were passed over, looked at again on their own and larger."""
        out = []
        for b in found:
            if b.head and b.top >= 0 and b.top + HEAD_H < h and not any(b.top - 2 <= y < b.top + HEAD_H for y, _t in lines):
                strip = panel.crop(FACE, b.top, PIN - FACE, HEAD_H)
                for size in (2, 3):
                    text = " ".join(line["text"] for line in (self.ocr(larger(strip, size)) or {}).get("lines", []))
                    if len(_letters(text)) > 3:
                        out.append((b.top + 8, text))
                        break
        return out

    def _second_lines(self, panel, lines):
        """The lines like "0/1,410,000,000" that were passed over: under a box's only line, looked at again on
        their own and larger."""
        found = []
        for i, (top, text) in enumerate(lines):
            alone = (i == 0 or top - lines[i - 1][0] > BOX_GAP) and \
                (i + 1 == len(lines) or lines[i + 1][0] - top > BOX_GAP)
            y = int(top) + 11  # the lines are 16 apart
            if not (alone and VERB.match(text) and text.rstrip().endswith(".") and y + 20 < panel.height):
                continue
            strip = panel.crop(16, y, min(288, panel.width - 16), 20)
            for size in (1, 2, 3):
                again = " ".join(line["text"] for line in (self.ocr(larger(strip, size)) or {}).get("lines", []))
                if "/" in again or "omplete" in again:
                    found.append((top + 16, again))
                    break
        return found

    @staticmethod
    def is_open(lines):
        """Quest boxes show; the other menus (eggs, bees, badges...) have no "Giver: Quest" headings."""
        return any(i[0] == "quest" for i in parse_page(lines))

    def _at(self, point):
        _hwnd, x, y, _w, _h = self.driver.game_window()
        return x + point[0], y + point[1]

    def read(self, only=None):
        """[Quest], or None if the menu couldn't be opened. only: a quest's title; stop scrolling once all
        of that one was on screen (a quick look during gathering)."""
        was_open = lines = None
        for attempt in range(3):
            lines = self.lines()
            if self.heads is not None or self.is_open(lines):
                was_open = attempt == 0
                break
            self.driver.click(*self._at(BUTTON))
            self.wait(CLOSED_WAIT)
        else:
            lines = self.lines()
            if self.heads is None and not self.is_open(lines):
                return None
        over = self._at((PANEL[0] + PANEL[2] // 2, PANEL[1] + 300))
        if self.heads is None:
            self.driver.wheel(*over, 30)
            self.wait(0.5)
        else:
            self._to_top()
        pages, last = [], None

        def look():  # at the end the same screen again, but for a slip here and there
            lines = self.lines()
            return lines, [_shape(t) for _y, t in lines]
        for _ in range(self.max_pages):
            lines, texts = look()
            if texts == last or not texts:
                # The end, or the game hung and didn't scroll yet (2026-12-23: only the first screen was read, and the
                # quest below it missed for 18 minutes). Wait before scrolling again, or a late one skips a screen.
                self.wait(1.2)
                lines, texts = look()
                if texts == last or not texts:
                    self.driver.wheel(*over, -5)
                    self.wait(0.8)
                    lines, texts = look()
                    if texts == last or not texts:
                        break
            last = texts
            pages.append(parse_page(lines, self.red, self.heads))
            if only and self._passed(merge(pages), only):
                break
            self.driver.wheel(*over, -5)
            self.wait(0.5)
        self.driver.wheel(*over, 30)
        if not was_open or self.always_close:
            self.driver.click(*self._at(BUTTON))
            self.wait(0.3)
        return merge(pages)

    # -- left open at one quest

    def _blocks(self):
        """The menu's Blocks by colour, without reading; [] if it isn't open. None: no picture of the game."""
        frame = self.driver.game_frame()
        return None if frame is None else blocks(self._panel(frame)[0])

    def _screen(self):
        """([Block] with the quests as read, the shapes of all lines); ([], []) if the menu isn't open."""
        frame = self.driver.game_frame()
        panel, h = self._panel(frame) if frame is not None else (None, 0)
        found = blocks(panel) if panel else []
        if not found:
            return [], []
        lines = sorted(self._lines(panel, h, found))
        for b in found:
            def text(top, tall):
                return " ".join(t for y, t in lines if top - 2 <= y < top + tall - 4)
            # As parse_page knows a heading: by its words, and by standing right over a box
            head = b.head and parse_page([(0, text(b.top, BOX_H - 10)), (HEAD_GAP[0], "Collect 1 Token.")])
            if head and head[0][0] == "quest":
                own = [_in_box(text(box.top, BOX_H), box) for box in b.boxes]
                for i, o in enumerate(own):
                    o.place = i
                b.quest = Quest(*head[0][1:], own, len(own) + b.cut)  # cut: one more that isn't read
        return found, [_shape(t) for _y, t in lines]

    @staticmethod
    def _find(found, title):
        """The Block with this quest, or None. Two of the same title count as one quest, as in merge()."""
        same = [b for _q, b in _named([(b.quest, b) for b in found if b.quest], title)]
        if len(same) < 2:
            return same[0] if same else None
        own = [o for b in same for o in b.quest.objectives]
        for i, o in enumerate(own):
            o.place = i
        first = same[0]
        return Block(first.top, same[-1].end, True, same[-1].cut, [box for b in same for box in b.boxes],
                     Quest(first.quest.giver, first.quest.name, own, sum(b.quest.boxes for b in same)))

    def glance(self, title):
        """The Quest as the open menu shows it right now, or None if it isn't on the screen. No input; for a thread of
        its own, with a driver of its own. All its boxes are in it, one that couldn't be read with an empty text."""
        block = self._find(self._screen()[0], title)
        return block.quest if block else None

    def glance_pinned(self, title):
        """The same of the quests pinned to the screen, with the menu closed: only what is still to be done."""
        from bss.macro import pinned
        return pinned.named(pinned.read(self.driver.game_frame(), self.ocr), title)

    def _click_button(self):
        self.wait(0)  # during a run: stopped, or Roblox not in front? Then this raises
        self.driver.click(*self._at(BUTTON))

    def _scroll(self, notches):
        """Positive: up. In parts, so that a stop doesn't have to wait for all of them."""
        while notches:
            part = max(-10, min(10, notches))
            self.wait(0)
            self.driver.wheel(*self._at((PANEL[0] + PANEL[2] // 2, PANEL[1] + 300)), part)
            notches -= part
        self.wait(0.5)

    def _wait_until(self, opened, seconds):
        """Whether the menu got open (or closed) in this time. A hitch of the game can hold the click up for seconds,
        and a second click too early would undo the first."""
        for _ in range(int(seconds / 0.3)):
            self.wait(0.3)
            if bool(self._blocks()) == opened:
                return True
        return False

    def _open(self):
        for _ in range(2):  # an even number: a menu that isn't recognised is closed again after them
            found = self._blocks()
            if found or found is None:
                return bool(found)
            self._click_button()
            self.wait(CLOSED_WAIT - 0.3)
            if self._wait_until(True, 2.4):
                return True
            if self.is_open(self.lines()):  # its words show, but not in the colours known here
                self._click_button()
                self.wait(CLOSED_WAIT)
                return False
        return False

    def _to_top(self):
        """As far up as it goes: a menu of twenty quests is longer than 30 notches. There its title shows over the first
        quest. It opens where it was left, and a scroll can get lost: on 2026-12-25 the reading began in the middle, and
        the quests further up counted as gone."""
        before, same = None, 0
        for _ in range(16):  # half a second each
            self._scroll(30 if before is None else 10)
            found = self._blocks()
            if not found or found[0].head and found[0].top > TITLE_H:
                return
            now = [(b.top, b.end) for b in found]
            same = same + 1 if now == before else 0
            if same >= 12:  # the game can hang for seconds, or a few scrolls get lost
                return
            before = now

    def _search(self, title):
        """Scroll until the quest's heading shows: its Block, or None."""
        found, _texts = self._screen()
        block = self._find(found, title)
        if block:
            return block
        self._to_top()
        last, readable, others = None, True, False
        for _ in range(self.max_pages):
            found, texts = self._screen()
            block = self._find(found, title)
            if block or not found:
                return block
            if texts == last:
                self.gone = readable and others
                return None
            last = texts
            # A heading cut by the upper edge was whole on the screen before, one at the lower edge is on the next
            readable = readable and all(b.quest for b in found if b.head and b.top and b.boxes)
            others = others or any(b.quest for b in found)
            self._scroll(-5)
        return None

    def _fit(self, block, title):
        """Scroll on until all of the quest shows, or its heading is as far up as it goes."""
        notch = NOTCH
        for _ in range(8):
            down = int(block.top // notch)
            if not block.cut or down < 1:
                break
            self._scroll(-down)
            after = self._find(self._screen()[0], title)
            if after is None:  # too far: the heading went over the upper edge
                for _ in range(down):
                    self._scroll(1)
                    after = self._find(self._screen()[0], title)
                    if after:
                        break
                return after
            moved, block = block.top - after.top, after
            if moved <= 2:  # the end of the menu
                break
            notch = max(10, moved / down)
        return block

    def show(self, title):
        """Open the menu, scroll until this quest shows with all its boxes (one taller than the menu: from its heading
        on) and leave it open. False if that didn't work; then the menu is closed. Clicks and scrolls."""
        self.gone, self.shown = False, None
        block = self._search(title) if self._open() else None
        block = block and self._fit(block, title)
        if not block:
            self.hide()
            return False
        self.shown = block.quest
        return True

    def pin(self, titles):
        """Pin these quests: open the menu, click the empty box in the heading of each, close the menu. The titles whose
        box was clicked. A second click would unpin it, so there is only ever one, and only on a box that two pictures
        show empty in the same place. A quest that is pinned already is left as it is."""
        clicked = []
        if not titles:
            return clicked
        try:
            for title in titles if self._open() else ():
                block = self._search(title)
                for _ in range(4):  # until two pictures say the same: right after a scroll it may still move
                    before = block and (block.top, self._ticked(block))
                    if not block or before[1] is True:
                        break
                    self.wait(0.4)
                    window = self.driver.game_window()
                    block = self._find(self._screen()[0], title)
                    if block and before[1] is False and (block.top, self._ticked(block)) == before:
                        # Asked for once more right before the click: a pause may have come, and in it you ticked it
                        # yourself, or moved the window: then another quest's box would be where it clicks
                        if self.driver.click(window[1] + PANEL[0] + TICK[0], window[2] + PANEL[1] + block.top + TICK[1],
                                             sure=lambda b=block, w=window: self._ticked(b) is False and any(
                                                 x.top == b.top and x.head for x in self._blocks() or [])
                                             and self.driver.game_window() == w):
                            clicked.append(title)
                            self.wait(0.5)
                        break
        finally:
            self.hide()
        return clicked

    def _ticked(self, block):
        frame = self.driver.game_frame()
        return None if frame is None else ticked(self._panel(frame)[0], block)

    def hide(self):
        """Close the menu if it is open; nothing is clicked if it isn't. True: it is closed now."""
        found = self._blocks()
        if not found:
            return found is not None
        if not any(b.head for b in found):
            self._scroll(30)  # read() knows the menu by its headings, and it may open again where it was
        for _ in range(2):
            self._click_button()
            if self._wait_until(False, 3):
                self.wait(0.3)
                if not self._blocks():  # for good: not a click that came late, and then the next one
                    return True
        self.log("the quest menu doesn't close")
        return False

    @staticmethod
    def _passed(quests, title):
        """Whether the quest is there and another one follows it."""
        return any(q.title == title and q.objectives for q in quests[:-1])


class QuestWatch:
    """Looks at the open menu from a thread of its own while the character gathers, so that it can leave the moment
    the objective is done.

    menu: the QuestMenu that opens, scrolls and closes, on the main thread and with no key held. glance_menu: builds
    the one the thread looks with (a driver of its own). The thread sends no input and doesn't write to the log;
    whatever goes wrong in it counts as a look that saw nothing. log(event, **info) as everywhere in a run."""

    LOST = 3       # looks in a row without the objective: scrolled away, closed, covered
    TRIES = 3      # times it is shown again without a good look in between, then it gives up
    CONFIRM = 0.6  # s from the first look that says done to the one that confirms it
    SOON_S = 1.0   # s from look to look while it is about to be done
    LITTLE = 1_000_000  # pollen: a few seconds' worth, often there before the sprinkler is (2026-12-31: 90,000)
    SHORT = 60     # s; lost again this soon after it was shown, the list doesn't stay where it was put
    SHORTS = 3     # times in a row that is put right; then it gives up, as each takes a few seconds of gathering
    CALL_S = 30

    def __init__(self, menu, glance_menu, title, objective, every=4.0, log=None, now=time.monotonic, pins=None):
        self.menu, self.glance_menu, self.title, self.objective = menu, glance_menu, title, objective
        self.every, self.now = every, now
        self.log = log or (lambda event, **info: None)
        # pins(title): the quest as the list of pinned ones shows it, or None. With it pinned the menu stays closed
        self.pins, self.pinned, self._most = pins, False, 0
        self.parts = 0           # how many of the quest's objectives were still open when the stay was planned
        self.done = None         # why to leave
        self.call = None         # call(): another reason to leave, or None. Asked in the thread, every CALL_S
        self.called = False      # that was the reason
        # beside([Quest]): the title of another pinned quest that is finished now and to be handed in, or None. In the
        # thread, at every look at the pinned list
        self.beside = None
        self.over = None         # the title of the whole quest that was seen to be finished
        self.paused = lambda: False  # the run is: what the menu shows now is the player's doing
        self.lost = False        # call again() between two rounds
        self.gave_up = False
        self.progress = None     # (have, need) at the last good look
        self.error = None        # the last thing that went wrong in the thread
        self._lock = threading.Lock()
        self._stop = self._thread = None
        self._shown = False      # the menu was left open by this
        self._touched = False    # it may be open, whatever show() said
        self._shown_at, self._shorts = None, 0
        self._turn = 0           # goes up with every scroll: a look begun before it doesn't count
        self._missed = self._finished = self._failed = self._not_there = 0  # each in a row
        self._others = []        # pinned: the lines that stood beside the objective when it was last read surely
        self._places = Counter()  # which boxes the objective was in, and how often
        self._other = None       # what beside() said at the last look
        self._had = self._pace = None  # (when, how much) at the last good look, and what came in a second since the one before

    # -- main thread

    def open(self):
        """Show the quest and start looking. False: the menu isn't open, as the quest is pinned or can't be shown."""
        if self.begin():
            return False
        return self._show()

    def begin(self):
        """open(), but only for a quest that is pinned: whether it is looking now. That needs no click and covers nothing
        up, so it can look while the field is still being got ready."""
        self._halt(3.0)
        with self._lock:
            self.done, self.lost, self.gave_up, self.progress, self.error = None, False, False, None, None
            self._had = self._pace = None
            self.called, self.over, self._other = False, None, None
            self._missed = self._finished = self._failed = self._not_there = 0
            self._places.clear()
            self._others = []
        self._shown_at, self._shorts = None, 0
        self._most = self.parts
        if self._pinned_now():
            self._start()
        return self.pinned

    def _pinned_now(self):
        quest = self._quietly(lambda: self.pins(self.title)) if self.pins else None
        mine = self._mine(quest) if quest else []
        # Done on the way there it isn't in the list any more, or all of the quest is
        self.pinned = bool(quest and (mine or quest.done or self._gone(quest, mine)))
        if self.pinned:
            with self._lock:
                self._turn += 1
                self._missed, self.lost = 0, False
                self._most = max(self._most, 0 if quest.unread else len(quest.objectives))
        return self.pinned

    def again(self):
        """Show the quest once more, after it was lost or couldn't be opened."""
        if self.done or self.gave_up:
            return self._shown
        if self.pinned and self._pinned_now():  # something was in front of it
            return False
        if self._shown_at is not None:
            self._shorts = self._shorts + 1 if self.now() - self._shown_at < self.SHORT else 0
            if self._shorts > self.SHORTS:
                self._give_up("the list moves on by itself")
                return False
        return self._show()

    def close(self):
        """Stop looking and close the menu."""
        self._halt(3.0)
        if self.error:
            self.log("warn", task="quest watch", message=f"a look at the quest menu failed ({self.error})")
            self.error = None
        if self._touched:
            self._shown = self._touched = False
            self._quietly(self.menu.hide)

    def drop(self):
        """Stop looking, without any input: the run was stopped, or Roblox isn't in front any more."""
        self._shown = self._touched = False
        self._halt(1.0)  # a look still under way would start the text reader again after the run closed it

    def _show(self):
        if self._failed >= self.TRIES:  # shown each time, but no look saw it
            self._give_up("no look sees the quest")
            return False
        with self._lock:
            self._turn += 1
            self._failed += 1  # until a good look says otherwise
        self._touched = True
        shown = bool(self._quietly(lambda: self.menu.show(self.title)))
        self._shown_at = self.now() if shown else None
        with self._lock:
            self._turn += 1
            self._missed, self._finished = 0, 0
            self.lost = not shown
            self._shown = shown
            # The objective is in a box below the edge, of a quest taller than the menu: no use trying again
            quest = getattr(self.menu, "shown", None) if shown else None
            below = bool(quest and quest.unread and quest.objectives and not self._mine(quest)
                         and all(_shape(_task(o.text)) for o in quest.objectives))
        self._not_there = self._not_there + 1 if not shown and getattr(self.menu, "gone", False) is True else 0
        if self._not_there >= 2 and not self.done:
            self.done = "quest not in the menu any more"
        elif below or not shown and self._failed >= self.TRIES:
            self._give_up("what is to be done is further down than it shows" if below else "the quest can't be shown")
            return False
        if shown and not self.done and not (self._thread and self._thread.is_alive()):
            self._start()
        return shown

    def _give_up(self, why):
        self.log("quest", quest=self.title, message=f"the menu doesn't stay open: {why}")
        self.close()
        self.gave_up, self.lost = True, False

    def _quietly(self, act):
        """The menu's trouble isn't the gathering's. A stop goes through, and so does the Coconut Crab: then the menu is
        closed once the character is out of there."""
        try:
            return act()
        except StopRequested:
            self.drop()
            raise
        except Crab:
            raise
        except Exception as e:
            self.log("warn", task="quest watch", message=f"quest menu: {type(e).__name__}: {e}")
            return None

    def _start(self):
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._work, args=(self._stop,), name="quest watch", daemon=True)
        self._thread.start()

    def _halt(self, seconds):
        with self._lock:
            self._turn += 1
        thread, self._thread = self._thread, None
        if thread:
            self._stop.set()
            thread.join(seconds)

    # -- its own thread

    def _work(self, stop):
        menu, ask_at = None, self.now()
        while not stop.is_set() and not self.done:
            if self.paused():
                stop.wait(0.2)
                continue
            began, turn, quest, listed = self.now(), self._turn, None, None
            try:
                if self.call and began >= ask_at:
                    ask_at = began + self.CALL_S
                    why = self.call()
                    if why:
                        with self._lock:
                            if not self.done:
                                self.done, self.called = why, True
                        return
                menu = menu or self.glance_menu()
                if self.pinned and hasattr(menu, "pinned_list"):
                    from bss.macro import pinned
                    listed = menu.pinned_list()
                    quest = pinned.named(listed, self.title)
                else:
                    quest = menu.glance_pinned(self.title) if self.pinned else menu.glance(self.title)
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
            self.saw(quest, turn)
            self.saw_beside(listed, turn)
            every = self.CONFIRM if self._finished or self._other else self.SOON_S if self._soon() else self.every
            stop.wait(max(0.2, every - (self.now() - began)))

    @property
    def little(self):
        """Whether it asks for no more than a few seconds of pollen."""
        o = self.objective
        have, need = self.progress or (o.have, o.need)
        return o.kind == "pollen" and bool(need) and need - (have or 0) <= self.LITTLE

    def _soon(self):
        """Whether it may be done before the next look."""
        left = self.progress[1] - self.progress[0] if self.progress and None not in self.progress else None
        return self.little or bool(left is not None and self._pace and left <= self._pace * self.every * 1.5)

    def _gone(self, quest, mine):
        """What is done isn't in the pinned list any more. All the others have to be there, and well read."""
        return not (mine or quest.done or quest.unread) and 0 < len(quest.objectives) < self._most

    def saw_beside(self, listed, turn=None):
        """Take in the whole pinned list: another quest that two looks in a row say is finished ends the stay, too."""
        try:
            title = self.beside(listed) if self.beside and listed and not self.done else None
        except Exception as e:
            self.error, title = f"{type(e).__name__}: {e}", None
        with self._lock:
            if turn is not None and turn != self._turn or self.done:
                return
            if title and title == self._other:
                self.done, self.called, self.over = f"{title} is finished", True, title
            self._other = title

    def saw(self, quest, turn=None):
        """Take in one look: a Quest or None. turn: what _turn was when it began."""
        with self._lock:
            if turn is not None and turn != self._turn or self.done:
                return
            mine = self._mine(quest) if quest else []
            if mine and self.pinned and not quest.unread:
                self._most = max(self._most, len(quest.objectives))
            gone = self.pinned and quest and self._gone(quest, mine)
            if not mine and not gone and not (quest and quest.done):
                self._missed += 1
                self._finished = 0
                self.lost = self._missed >= self.LOST
                return
            self._missed = self._failed = self._not_there = 0
            self.lost = False
            left = [o for o in mine if not o.done]
            known = [o for o in left if o.have is not None and o.need]
            if known:
                worst = min(known, key=lambda o: o.have / o.need)
                before = self.progress if self.pinned and len(known) == 1 else None
                if not (before and before[1] == worst.need and worst.have < before[0]):  # "4/50" of 14: it never falls
                    self.progress, now = (worst.have, worst.need), self.now()
                    if self._had and now > self._had[0]:
                        self._pace = (worst.have - self._had[1]) / (now - self._had[0])
                    self._had = now, worst.have
            if left and not quest.done:
                self._finished = 0
                return
            self._finished += 1
            if self._finished >= (3 if gone else 2):
                need = self.progress[1] if self.progress else self.objective.need
                self.progress = (need, need) if need else self.progress
                self.over = self.title if quest.done else None
                self.done = "quest objective done"

    def _mine(self, quest):
        """The boxes the objective is in. By what they ask for, as the check at the hive has it, and by where they were
        before: with a word misread ("Gao" for "Goo") a box asks for something else, but it doesn't move."""
        def asks(o):
            return o.kind, o.field, o.colour, o.mob
        like = [o for o in quest.objectives if asks(o) == asks(self.objective)] or \
            [o for o in quest.objectives if _same(o.text, self.objective.text) and _shape(_task(o.text))]
        if like:
            self._others = [o.text for o in quest.objectives if not any(o is x for x in like)]
        elif self.pinned:  # it is read over the field there: more words come out wrong
            # But not one that was beside it: 2026-12-28, "Catch 999 Yellow Bloom Petals" was done and gone from the
            # list, and "Collect 999 Honey Gift Lobs. 0/999" was taken for it, 8 minutes long
            like = [o for o in quest.objectives if may_be(o, self.objective)
                    and not any(_same(o.text, t) for t in self._others)]
        self._places.update(o.place for o in like if o.place is not None)
        often = max(self._places.values(), default=0)
        return [o for o in quest.objectives if any(o is x for x in like) or 2 * self._places[o.place] >= often > 0]


@dataclass
class Plan:
    field: str  # where to gather; None for a trip
    why: str
    quest: Quest = None
    objective: Objective = None
    action: str = "gather"  # gather | turn_in (and take the next one) | ant | booster
    giver: str = None       # turn_in: whom to talk to
    colour: str = None      # booster: blue, red or mountain
    stage: int = 2          # by task: what comes first has the lower one, see _weigh_by_task


def whose(entry):
    """The giver an entry of the priority list is about: "Bucko Bee", or "Bucko Bee: Medley". None: nobody known, or it
    is only about his Beesmas quest."""
    return None if beesmas_name(entry) else giver_name(entry.partition(":")[0]) or giver_of(entry) or None


def _names(entry, q):
    """Whether an entry of the priority list is this very quest, by its title or its name, read with a slip or not."""
    if _letters(entry) in (_letters(q.title), _letters(q.name)):
        return True
    if beesmas_name(entry):
        return beesmas_name(entry) == beesmas_name(q.title)
    giver, _, name = entry.rpartition(":")
    if q.giver in REPEATERS:
        return _same_quest(q, Quest(giver_name(giver), name))
    return bool(_named([(q, q)], entry))


def of_beesmas(q):
    """"Bucko Bee's Snow Machine": it has a giver's name in it, but isn't one of those he gives without end."""
    return beesmas_name(q.title) is not None or (_shapes(f"{q.giver} {q.name}")[1:2] or [""])[0] in ("bees", "bears")


def _seasonal_giver(q):
    """Whose seasonal quest it is, by its name; None if it is none, or nobody known."""
    if not of_beesmas(q):
        return None
    return giver_name(BEESMAS.get(beesmas_name(q.title)) or " ".join(q.name.split()[:2]))


def _switched_on(settings):
    """The givers the macro turns quests in to."""
    return list(dict.fromkeys(filter(None, map(giver_name, settings["auto_quests"]))))


def _beesmas_on(settings):
    return bool((settings.get("beesmas") or {}).get("quests"))


def by_task(settings):
    """Whether what gets quests finished soonest comes first, and not the player's list."""
    return settings.get("quest_order") == "tasks"


def _hunting(settings):
    return bool((settings.get("vicious") or {}).get("on"))


def wants_vicious(quests, settings):
    """Whether a quest that counts still asks for Vicious Bees."""
    return any(o.kind == "vicious" and not o.done
               for q in _counting(quests, settings) if not q.done for o in q.objectives)


def takes_it_in(q, settings):
    """Whether the macro hands this quest in once it is finished: those of the switched-on givers, and with the Beesmas
    quests on every one of them whose giver it can walk to, unless that costs something."""
    if q.turn_in_to in _switched_on(settings):
        return True
    return _beesmas_on(settings) and of_beesmas(q) and q.done and q.turn_in_to in (*REPEATERS, *WALKED_TO)


def shared(settings):
    """Whether the time is shared between the givers' quests and those of Beesmas: with both switched on the givers
    always have something left to do, and the others would never get their turn. Only by the list: otherwise there is one
    order for all of them, and what counts is that quests get finished."""
    return not by_task(settings) and _beesmas_on(settings) and bool(_switched_on(settings) or settings["quests"])


def pollen_left(q):
    """How much pollen or goo a quest still asks for, as far as its numbers were read."""
    return sum(max(0, o.need - (o.have or 0)) for o in q.objectives
               if o.kind in ("pollen", "goo") and o.need and not o.done)


def rank(quests, wanted, only_listed=False, auto=(), beesmas=False):
    """Quests in the order to work on them: the ones in wanted (a giver, or "Giver: Quest") first.

    auto: givers whose quests are turned in, so whichever they have now counts, whatever its name (2026-12-24: both
    quests on the list were handed in at midnight, the next ones had other names, and the macro stood in the chosen
    field for ten hours). It has the place of its own entry, else that of one about its giver, else the next after the
    list.
    beesmas: the Beesmas quests count too, whoever gives them, after all of those, and the one with the least pollen left
    first: most of them unlock something, and the menu begins with one of 7,000,000,000. Without it they need an entry of
    their own, like any other quest."""
    def place(q):
        own = [i for i, w in enumerate(wanted) if _names(w, q)]
        if of_beesmas(q):
            return min(own + [len(wanted) + 1] * beesmas, default=None)
        if q.turn_in_to in auto:
            return (own or [i for i, w in enumerate(wanted) if whose(w) == q.turn_in_to] or [len(wanted)])[0]
        return min(own + [i for i, w in enumerate(wanted) if w.strip().lower() == q.giver.lower()], default=None)
    places = [(place(q), q) for q in quests]
    listed = sorted((x for x in places if x[0] is not None),
                    key=lambda x: (x[0], pollen_left(x[1]) if x[0] > len(wanted) else 0))
    return [q for _i, q in listed] + ([] if only_listed else [q for i, q in places if i is None])


def _counting(quests, settings):
    """The quests the settings want worked on, in the list's order. By task those of Beesmas would come among
    the others, so there they count only if they are switched on or on the list."""
    auto, beesmas = _switched_on(settings), _beesmas_on(settings)
    count = rank(quests, settings["quests"], settings["only_listed"], auto, beesmas)
    if by_task(settings) and not beesmas:
        listed = rank(quests, settings["quests"], True, auto)
        count = [q for q in count if not of_beesmas(q) or any(q is x for x in listed)]
    return count


def fields_for(o, settings, data):
    """Fields where an objective can be worked on, best first."""
    if o.kind == "mob":
        return [o.field] if o.field else list(data["mobs"][o.mob]["fields"])
    if o.kind == "petals":
        if o.field:
            return [o.field]
        return data["petals"].get(o.colour) or list(dict.fromkeys((settings["bloom_field"], settings["field"])))
    best = o.field or settings["colour_fields"].get(o.colour or "any") or settings["field"]
    if o.kind == "tokens" and not o.field:  # any field will do
        return list(dict.fromkeys((best, settings["field"])))
    if o.kind in ("pollen", "goo") and not o.field:  # others of the colour, for when the best is to be left alone
        others = data["petals"][o.colour] if o.colour else filter(None, settings["colour_fields"].values())
        return list(dict.fromkeys((best, *others)))
    if o.kind in ("pollen", "goo", "tokens"):
        return [best]
    return []


def token_wish(o):
    """The kinds of tokens (tokens.KINDS, or groups of them, tokens.GROUP) an objective is served by, a set, or None when
    it makes no difference which are picked up. The ability tokens of a colour are what brings the most pollen of that
    colour."""
    if o.kind == "pollen":
        return {o.colour} if o.colour else None
    if o.mob == ANY_MOB:  # it asks for Rage tokens
        return {"rage"}
    shape = _shape(_task(o.text))
    if o.kind != "tokens" and not _BY_THE_WAY.fullmatch(shape):
        return None
    shape = shape.partition("lnthe")[0]  # "Collect 25 Tokens in the Strawberry Field." is about any kind
    kinds = next((kinds for name, kinds in NAMED_TOKENS if _has(name, shape, len(name) // 6)), None)
    if kinds is None:
        return set(TOKEN_KINDS) if _has("token", shape, 1) else None  # "Make 1,000 Honey.": none
    return {o.colour} if o.colour and len(kinds) > 1 else set(kinds)


def stay_wish(plan):
    """token_wish for a stay in the plan's field: of its objective, and of what else its quest asks for that gets on
    there too. For petals only those: "petal:blue", or "petal:any" (petals.py)."""
    if plan.objective.kind == "petals":
        here = [plan.objective, *(o for o in plan.quest.objectives
                                  if o.kind == "petals" and not o.done and o.field in (None, plan.field))]
        same = {"gray": "grey", "marigold": "merigold"}
        colours = {same.get(o.colour, o.colour or "any") for o in here}
        return {f"petal:{c}" for c in ({"any"} if "any" in colours else colours)}
    wish = token_wish(plan.objective) or set()
    for o in plan.quest.objectives:
        here = o.field == plan.field or not o.field and o.kind in ("tokens", "other")
        if here and not o.done:
            wish |= token_wish(o) or set()
    return wish or None


def lacks_quest(quests, giver):
    """Whether this giver surely has no quest in the menu, but for one of Beesmas. Only if the menu was read (at least
    one other giver's quest, whole) and none of the headings that say nothing could be this giver's."""
    def could_be_theirs(q):
        names = "".join(_shapes(f"{q.giver} {q.name}")[:2]), _shape(re.split("[:;]", q.giver or q.name)[0])
        return min(_slips(_shape(giver), name) for name in names) <= len(giver) // 2
    if any(q.turn_in_to == giver or q.turn_in_to is None and could_be_theirs(q) for q in quests if not of_beesmas(q)):
        return False
    return _well_read(quests)


def _asks_for(q):
    """The giver a finished quest sends you to, whether the macro may hand it in or not."""
    return next(filter(None, (_talk_to(o.text) for o in q.objectives)), None) or giver_name(q.giver) or _seasonal_giver(q)


def _ordinary(q, giver):
    """Whether it is surely one of the quests this giver has beside those of Beesmas."""
    return not of_beesmas(q) and (_listed(q.name) or ("", ""))[1] == giver


def held_back(quests):
    """{giver: title}: who isn't to be talked to, as he would take a finished quest of his that may cost you something,
    and which that is. Where one of his Beesmas quests does, any finished one of his that isn't surely another counts:
    its heading may have been misread, or that box."""
    out = {}
    for q in quests:
        if q.done:
            giver = _asks_for(q)
            for g in [giver] if giver else COSTLY:
                if q.asks_a_gift or q.takes and of_beesmas(q) or g in COSTLY and not _ordinary(q, g):
                    out.setdefault(g, q.title)
    return out


def _well_read(quests):
    return any((q.turn_in_to or beesmas_name(q.title)) and (q.objectives or q.aside) and not q.unread for q in quests)


def handed_in(quests, giver, name):
    """Whether this giver took the finished quest he was talked to about, as the menu shows it now. None: can't tell.
    He has one quest at a time: one of his that is finished is still the old one, however its heading was read, and one
    with something left to do is the next. With the same name it can come round again, but then all of it is still to
    do: with some of it done it is the old one, which only looked finished before.
    His Beesmas quest is one more beside it, and comes only once: gone from the menu it was handed in."""
    if of_beesmas(Quest(giver_of(name), name)):
        if any(of_beesmas(q) and _same_quest(q, Quest("", name)) for q in quests):
            return False
        alike = lambda q: SequenceMatcher(None, _shape(q.name), _shape(name.partition("'s ")[2] or name)).ratio() >= 0.5
        if any(q.done and _asks_for(q) in (giver, None) and not beesmas_name(q.title) and
               (not q.giver or q.name == NAME_LOST or of_beesmas(q) or alike(q)) for q in quests):
            return None  # a finished one of his whose heading wasn't made out: it may be this one
        return True if _well_read(quests) else None
    theirs = [q for q in quests if q.turn_in_to == giver and not of_beesmas(q)]
    if not theirs:
        return True if lacks_quest(quests, giver) else None
    if any(q.done for q in theirs):
        return False
    tasks = [o for q in theirs for o in q.objectives]
    counts = [o for o in tasks if o.need and o.have is not None]
    if not any(o.have < o.need for o in counts):
        return None
    if any(NAME_LOST in (q.name, name) or _same_quest(q, Quest(q.giver, name)) for q in theirs):
        return not any(o.done for o in tasks) and all(o.have <= o.need / 10 for o in counts)  # a little on the way home
    return True


def ready_to_hand_in(quests, settings):
    """The finished quests that the macro hands in itself, in the order it does."""
    auto, held = _switched_on(settings), held_back(quests)
    return [q for q in rank(quests, settings["quests"], auto=auto) if q.done and q.turn_in_to and q.turn_in_to not in held
            and (q.turn_in_to in auto or of_beesmas(q) and takes_it_in(q, settings))]


class Wait(NamedTuple):
    """Something that can't be done for a quest now. errand (see errands.ErrandState) or seconds: when it can be again;
    neither: that isn't a matter of time."""
    quest: str  # its title, or the giver who has none
    what: str
    errand: str = None
    seconds: float = None


UNSURE = "no quest of his could be read"
TOO_LATE = "too close to the end of the run"
HAND_IN = -100  # Plan.stage


def _to_giver(quests, settings, errands, wall):
    """Plans to turn quests in, and to get one from a giver that has none running; or Waits."""
    auto, held = _switched_on(settings), held_back(quests)
    for giver, title in held.items():
        if giver in auto:
            auto.remove(giver)
            yield Wait(giver, f"not going: {title} may cost you something, turn it in yourself first")
    for q in ready_to_hand_in(quests, settings):
        due = errands.due(f"giver:{q.turn_in_to}", wall)
        yield Plan(None, f"{q.title} - finished", q, action="turn_in", giver=q.turn_in_to, stage=HAND_IN) if due else \
            Wait(q.title, f"finished, back to {q.turn_in_to}", f"giver:{q.turn_in_to}")
    for giver in auto:
        if any(q.turn_in_to == giver and not of_beesmas(q) for q in quests):
            continue
        if not lacks_quest(quests, giver):
            yield Wait(giver, UNSURE)
        elif errands.due(f"giver:{giver}", wall):
            yield Plan(None, f"{giver} has no quest running", action="turn_in", giver=giver, stage=HAND_IN)
        else:
            yield Wait(giver, "no quest running, back to him", f"giver:{giver}")


def feeds(q, o, settings=None):
    """Whether the macro feeds the bees for this. settings: and it is switched on."""
    return o.kind == "feed" and q.turn_in_to in FEEDS_FOR and (settings is None or settings["feed_berries"])


def feed_errand(food):
    """Its name in errands.ErrandState: with too few of one berry, the other can still be fed."""
    return f"feed:{food}"


def left_to_feed(o):
    """How many are still missing, or None when that isn't sure: the task and the count have to name the same number."""
    if o.need is None or o.have is None or _amount(_task(o.text)) != o.need or o.need > 1000:
        return None
    return o.need - o.have


def _step(q, o, settings, now, visited, data, blocked, errands, wall, first=None):
    """A Plan for one objective, or the Wait for it. first: the field to try before the others."""
    why = f"{q.title} - {o.text}"
    if o.kind == "ant":
        # Passes in the inventory count too, so it isn't the dispenser that decides: errands.py puts
        # "ant_challenge" off until the next free pass when it finds there is none
        if not settings["ant_quests"]:
            return Wait(q.title, "ants are switched off")
        ready = errands.due("ant_challenge", wall)
        return Plan(None, why, q, o, action="ant") if ready else Wait(q.title, "Ant Pass", "ant_challenge")
    if o.kind == "feed":
        if not feeds(q, o, settings):
            return Wait(q.title, f"needs you: {o.text}")
        return Plan(None, why, q, o, action="feed") if errands.due(feed_errand(o.food), wall) else \
            Wait(q.title, "feeding the bees again", feed_errand(o.food))
    if o.kind == "booster":
        name = f"booster:{o.colour}"
        return Plan(None, why, q, o, action="booster", colour=o.colour) if errands.due(name, wall) else \
            Wait(q.title, f"{o.colour} booster", name)
    if o.kind == "vicious":  # tasks of its own, not a Plan: it can't be done before it gets dark
        return Wait(q.title, "a Vicious Bee, at night" if _hunting(settings) else "Vicious Bee hunting is switched off")
    fields, back = list(dict.fromkeys(([first] if first else []) + fields_for(o, settings, data))), []
    for f in fields:
        if f in blocked:
            continue
        last = visited.get((o.mob, f)) if o.kind == "mob" else None
        left = 0 if last is None else data["mobs"][o.mob]["respawn"] * 60 - (now - last)
        if left <= 0:
            return Plan(f, why, q, o)
        back.append(left)
    if back:
        return Wait(q.title, f"{o.mob.capitalize()} back", seconds=min(back))
    return Wait(q.title, f"staying away from {', '.join(fields)}" if fields else f"needs you: {o.text}")


_OF_KIND = {"pollen": ("pollen", "goo"), "mobs": ("mob", "vicious"), "petals": ("petals",), "tokens": ("tokens",),
            "ants": ("ant",)}  # settings.STEP_KINDS


def step_of(q, o, settings):
    """The place of an objective in the player's own order of work (settings: quest_steps), or how many steps there are
    when none is about it."""
    steps = settings.get("quest_steps") or []
    for i, (giver, kind) in enumerate(steps):
        whose_ = giver == "Every giver" or (of_beesmas(q) if giver == "Beesmas" else
                                            q.turn_in_to == giver and not of_beesmas(q))
        if whose_ and (kind == "everything" or o.kind in _OF_KIND[kind]):
            return i
    return len(steps)


def _weigh(quests, settings, *more, **named):
    """_in_order with the player's own steps before the rest. Turning in and taking quests stays the first of all."""
    found = _in_order(quests, settings, *more, **named)
    if not settings.get("quest_steps"):
        return found
    steps, out = len(settings["quest_steps"]), []
    for x in found:
        if isinstance(x, Plan) and x.objective:
            place = step_of(x.quest, x.objective, settings)
            out.append((place, replace(x, stage=place - steps) if place < steps else x))
        else:
            out.append((-1, x))
    return [x for _place, x in sorted(out, key=lambda x: x[0])]


def _in_order(quests, settings, now, visited, data, blocked, errands, wall, beesmas_first=False, paces=None):
    """Everything there is to do for the quests that count, in the order to do it: Plans, and Waits for what can't be
    done now. The arguments are choose()'s."""
    data, visited = data or load_data(), visited or {}
    if errands is not None:
        wall = time.time() if wall is None else wall
        yield from _to_giver(quests, settings, errands, wall)
    if by_task(settings):
        yield from _weigh_by_task(quests, settings, now, visited, data, blocked, errands, wall, paces)
        return
    count, anywhere = _counting(quests, settings), []
    if beesmas_first and shared(settings):
        count = sorted(count, key=lambda q: not of_beesmas(q))
    for seasonal, some in groupby(count, of_beesmas):
        later = []  # 1,000 snowflakes take days and come along anywhere: after the pollen of all the Beesmas quests
        for q in some:
            if q.done:
                yield from _finished(q, settings, errands)
                continue
            todo = _todo(q, errands)
            if any(not o.done and not any(o is x for x in todo) for o in q.objectives):
                yield Wait(q.title, TOO_LATE)
            # Trips have to wait hours in between and mobs minutes; that time runs while it gathers for the rest
            for o in sorted(todo, key=lambda o: 1 if o.kind == "mob" else
                            0 if feeds(q, o, settings) or o.kind in TRIPS and o.kind != "feed" else 2):
                if seasonal and o.kind == "tokens":
                    later.append((q, o))
                else:
                    yield _step(q, o, settings, now, visited, data, blocked, errands, wall)
            if q.unread:
                yield Wait(q.title, "needs you: an objective that couldn't be read")
        anywhere += [x for x in later if not (x[1].field or x[1].colour)]
        for q, o in later:
            if o.field or o.colour:
                yield _step(q, o, settings, now, visited, data, blocked, errands, wall)
    for q, o in anywhere:  # last of all, whosever turn it is: they come while it gathers for the givers, too
        yield _step(q, o, settings, now, visited, data, blocked, errands, wall)


def _finished(q, settings, errands):
    if not takes_it_in(q, settings):
        yield Wait(q.title, "turn it in yourself")
    elif errands is None:
        yield Wait(q.title, TOO_LATE)


def _todo(q, errands):
    """What is left of a quest and still worth beginning: without errands the run is nearly over."""
    return [o for o in q.objectives if not o.done and (
        errands is not None or o.kind not in (*TRIPS, "tokens", "goo") and o.mob != ANY_MOB)]


def _weigh_by_task(quests, settings, now, visited, data, blocked, errands, wall, paces):
    """_weigh by what gets quests finished soonest (easiest.in_turn), whosever they are and with all of them side by side.
    Asked for on 2026-12-28 as pollen, then mobs, then the rest, and on 2026-12-29 together with the easiest quest first."""
    from bss.macro import easiest
    open_, later = [], []
    for q in _counting(quests, settings):
        if q.done:
            yield from _finished(q, settings, errands)
            continue
        todo = _todo(q, errands)
        if any(not o.done and not any(o is x for x in todo) for o in q.objectives):
            yield Wait(q.title, TOO_LATE)
        if q.unread:
            yield Wait(q.title, "needs you: an objective that couldn't be read")
        open_.append((q, todo))
        later += [(q, o) for o in todo if easiest.comes_along(q, o)]
    how = settings, now, visited, data, blocked, errands, wall
    for stage, q, o, field in easiest.in_turn([q for q, _todo_ in open_], *how, paces):
        if any(o is x for _q, todo in open_ for x in todo):
            step = _step(q, o, *how, field)
            yield replace(step, stage=stage) if isinstance(step, Plan) else step
    for q, o in later:
        yield _step(q, o, *how)


def upcoming(quests, settings, now=0.0, visited=None, data=None, blocked=(), errands=None, wall=None,
             beesmas_first=False, paces=None):
    """All that could be done now, as choose() would take it: [Plan]."""
    return [x for x in _weigh(quests, settings, now, visited, data, blocked, errands, wall, beesmas_first, paces)
            if isinstance(x, Plan)]


def choose(quests, settings, now=0.0, visited=None, data=None, blocked=(), errands=None, wall=None,
           beesmas_first=False, paces=None):
    """The next Plan, or None when no quest can be worked on now.

    visited: {(mob, field): when it was last fought there}; a mob field is left alone until the mob is back.
    blocked: fields that failed too often this run. When several objectives fit one field the first counts.
    errands: when each trip is possible again (errands.ErrandState), wall: the time it goes by (epoch seconds).
    With it, turning in comes first, then the trips that are ready, then the mobs that are back, then the rest: in each
    quest by the list, else see _weigh_by_task. Without it only pollen, mobs and petals are planned.
    beesmas_first: it is the Beesmas quests' turn (see shared).
    paces: how fast things come in (easiest.Paces)."""
    found = _weigh(quests, settings, now, visited, data, blocked, errands, wall, beesmas_first, paces)
    return next((x for x in found if isinstance(x, Plan)), None)


def waiting(quests, settings, now=0.0, visited=None, data=None, blocked=(), errands=None, wall=None,
            beesmas_first=False, paces=None):
    """[(quest title or giver, what it waits for, seconds until then or None)]: why there is nothing to do, going by
    choose()'s own rules. Whatever could be done after all was kept from choose(): tasks.QuestTask set it aside."""
    wall, out = time.time() if wall is None else wall, []
    for x in _weigh(quests, settings, now, visited, data, blocked, errands, wall, paces=paces):
        if isinstance(x, Plan):
            out.append((x.quest.title if x.quest else x.giver, "set aside, as it got no further", None))
            continue
        left = errands.wait_left(x.errand, wall) if x.errand else x.seconds
        out.append((x.quest, x.what if left is None else f"{x.what} in {max(1, round(left / 60))} min", left))
    count = _counting(quests, settings)
    return out + [(q.title, "Beesmas quests are switched off" if of_beesmas(q) else "not on your list", None)
                  for q in quests if not any(q is x for x in count)]


def in_words(waits):
    """What waiting() says as one line: "Polar Bear: Candied Beetles: Mantis back in 12 min; Brown Bear: ..."."""
    by_quest = {}
    for title, what, _left in waits:
        by_quest.setdefault(title, {})[what] = True
    return "; ".join(f"{title}: {', '.join(whats)}" for title, whats in by_quest.items())


def stuck(quests, settings):
    """[(quest title, objective text)] of quests that get no further without you: nothing left in them that the
    macro does (crafting, donating; feeding, ants or Vicious Bees with those switched off), or a box it can't read."""
    out, off = [], {"other", *([] if settings["ant_quests"] else ["ant"]), *([] if _hunting(settings) else ["vicious"])}
    for q in _counting(quests, settings):
        left = [o for o in q.objectives if not o.done]
        if q.done or any(feeds(q, o, settings) if o.kind == "feed" else o.kind not in off for o in left):
            continue
        out += [(q.title, o.text) for o in left]
        if q.unread:
            out.append((q.title, "(an objective that couldn't be read)"))
    return out
