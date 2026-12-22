"""Reads your quests from the game's quest menu and picks what to do next.

The menu says everything needed: "Collect 54,000,000 Pollen from the Mushroom Field.
2,594,407/54,000,000", "Defeat 8 Scorpions. 0/8", "Complete!". So no table of quests is kept; new ones
work as long as their wording does. Only the quest menu's own button is clicked, to open and close it.
This file only reads and plans: choose() can say "go to Bucko Bee", but only for givers switched on in
settings["auto_quests"], and the going and talking is errands.py. Other finished quests are left to you.
"""

import json
import re
import time
from dataclasses import dataclass, field as dc_field
from functools import lru_cache
from pathlib import Path

from bss.core.contracts import Frame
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

GIVER = re.compile(r"\b(bear|bee|ant|beetle|crab|onett|gummy|chick)\b", re.I)
VERB = re.compile(r"^(collect|defeat|kill|use|catch|gather|get|craft|feed|convert|grow|plant|harvest|find|raise|"
                  r"complete|earn|make|obtain|ride|pop|hit|win|play|visit|discover|donate|purchase|buy|reach|spawn|"
                  r"trade|deliver|talk|c\S*?\d)", re.I)
PETALS = ("red", "blue", "white", "scarlet", "cyan", "grey", "gray", "black", "yellow", "green", "pink", "violet",
          "merigold", "marigold", "periwinkle")
_FIELDS = sorted(((re.sub(r"[^a-z]", "", k.lower()), v) for k, v in GAME_NAMES.items()), key=lambda x: -len(x[0]))

# The six givers whose quests never run out, one quest at a time each. The rest are here so that a misread name
# isn't taken for one of the six: any two of these names differ by three letters or more.
REPEATERS = ("Black Bear", "Brown Bear", "Bucko Bee", "Honey Bee", "Polar Bear", "Riley Bee")
GIVERS = REPEATERS + ("Mother Bear", "Panda Bear", "Science Bear", "Spirit Bear", "Dapper Bear", "Gummy Bear",
                      "Robo Bear", "Bee Bear", "Sun Bear", "Onett")
HONEY_HUNT = "Honey Bee's Honey Hunt"  # the one repeating quest whose heading has no "Giver:" (live, 2026-12-21)

# Tokens that turn up while bees gather, whatever the field (wiki Ability Tokens page), and the berries Bucko and
# Riley ask for: (colour, field) as Natro goes. Any other token (Glue, Treat, Sprout...) is an item.
GATHER_TOKENS = ("ability", "boost", "honey", "bomb", "focus", "haste", "mark", "melody", "love", "link", "inspire",
                 "pulse", "morph")
BERRIES = {"blueberr": ("blue", None), "strawberr": (None, "Strawberry")}  # "Blueberry Tokens", "Blueberries Tokens"
ANTS = ("ants", "fire ants", "army ants", "flying ants", "giant ants")
ANY_MOB = "any mob"  # in quest_fields.json: where to fight when it doesn't matter what
TRIPS = ("ant", "booster")  # kinds that take a trip (errands.py) instead of gathering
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
    # pollen | mob | petals | tokens | goo | ant (ants, Ant Field, Ant Challenge) | booster | other (left to you)
    kind: str = "other"
    field: str = None
    colour: str = None  # booster: blue, red or mountain
    mob: str = None
    have: int = None
    need: int = None
    done: bool = False


@dataclass
class Quest:
    giver: str
    name: str
    objectives: list = dc_field(default_factory=list)
    boxes: int = None  # how many objectives the menu shows for it; None: the next heading wasn't on the same screen

    @property
    def title(self):
        return f"{self.giver}: {self.name}" if self.giver and self.name != HONEY_HUNT else self.name

    @property
    def unread(self):
        """Objectives that are in the menu but couldn't be read."""
        return max(0, (self.boxes or 0) - len(self.objectives))

    @property
    def done(self):
        if any(_talk_to(o.text) is not None for o in self.objectives):
            return True
        return bool(self.objectives) and all(o.done for o in self.objectives) and not self.unread

    @property
    def turn_in_to(self):
        """The giver's plain name: as a finished box says, else from the heading. None: not known."""
        return next(filter(None, (_talk_to(o.text) for o in self.objectives)), None) or giver_name(self.giver)


def load_data(path=DATA):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _int(text):
    digits = re.sub(r"\D", "", re.sub(r"[OoQ]", "0", text))
    return int(digits) if digits else None


def _amount(task):
    """The number a task asks for, or None."""
    return _int((re.search(r"\d\S*", task) or [""])[0])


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
        if o.have is not None and o.need and o.have > 1.5 * o.need:  # a digit too many, not a finished quest
            o.have = None
        # The game says "Complete!" at the end, not "8/8": more than needed is a digit lost, unless it's all there
        if o.have is not None and o.need and o.have >= o.need and _amount(task) in (None, o.need):
            o.done = True
    words = _shapes(task)
    shape = "".join(words)
    if not shape:
        return o
    pollen, petals = _has("pollen", shape, 1), "petal" in shape or "bloom" in shape or _has("bloom petal", shape, 2)
    goo = not pollen and _verb(text) and _GOO.search(task)
    o.field = field_of(task) if pollen or petals or goo else next((n for key, n in _FIELDS if key in squashed), None)
    colour = colour_of(task)
    plain = colour if colour in ("red", "blue", "white") else None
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
        berry = next((b for b in BERRIES if _has(b, shape, 1)), None)
        if _has("ragetoken", shape, 1):  # rage only comes while fighting: gathering brings none (Natro: kill all)
            o.kind, o.mob = "mob", ANY_MOB
        elif berry:
            o.kind, (o.colour, o.field) = "tokens", BERRIES[berry]
        elif any(_has(t + "token", shape, 2 if t == "ability" else 1) for t in GATHER_TOKENS):
            o.kind, o.colour = "tokens", plain
    elif goo:
        o.kind, o.colour = "goo", None if o.field else plain
    elif pollen:
        o.kind, o.colour = "pollen", plain
        if o.field == "Blue Flower" and "bluepollen" not in squashed:
            o.colour = None
    return o


def _defeat(o, squashed, beaten):
    """Which mob an objective wants beaten; beaten: the shape of what comes after "Defeat 8"."""
    if beaten == "ant" or any(_close(_shape(a), beaten, 1) for a in ANTS):
        o.kind = "ant"
        return
    mobs = [m for m in load_data()["mobs"] if m != ANY_MOB]
    mob = next((m for m in mobs if m.replace(" ", "") in squashed), None) or \
        ("mantis" if "mantes" in squashed else "werewolf" if "werewol" in squashed else None) or \
        next((m for m in mobs if _has(m.replace("wolf", "wol"), beaten, len(m) // 5)), None)
    if mob:
        o.kind, o.mob = "mob", mob
        if mob == "spider" and "field" not in squashed:
            o.field = None


def heading(text, one_line=True, over_a_box=False):
    """(giver, name) of a line like "Bucko Bee: Booster", or None. A slip in the giver's name doesn't hide it, nor
    does a lost colon if the line stands over_a_box the way headings do (the bee menu has "Bucko Bee" in it too):
    a quest that seems to be missing would send the macro off to its giver."""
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


def parse_page(lines):
    """[(top, text)] of one screen of the menu -> [("quest", giver, name) | ("objective", text) |
    ("boxes", how many the quest before has)]."""
    boxes = []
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
        head = heading(text, first == last, over_a_box)
        if head is None and first == last and not text.endswith("."):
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
            out.append(("objective", text))
    return out


def _letters(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def giver_of(name):
    """Who gives a quest whose heading is only its name, from the tracker's questlines; "" if it isn't there."""
    want, shape = _letters(name), _shape(name)
    names = [(HONEY_HUNT, "Honey Bee")] + [
        (x, giver) for giver, lines in QUESTLINES.items()
        for quests in (lines.values() if isinstance(lines, dict) else [lines]) for x in quests]
    exact = next((giver for x, giver in names if _letters(x) == want), None)
    if exact or len(shape) < 6:
        return exact or ""
    return next((giver for x, giver in names if _close(_shape(x), shape, len(shape) // 6)), "")


NAME_LOST = "(name not read)"


def merge(pages):
    """Quests from the menu's screens, top to bottom; screens overlap, so a box can show twice."""
    quests, current = [], None
    for page in pages:
        above = True  # above the screen's first heading: boxes of a quest that began on an earlier screen
        for item in page:
            if item[0] == "quest":
                above, new = False, Quest(item[1], item[2])
                current = next((q for q in quests if _same_quest(q, new)), None)
                if current is None:
                    current = new
                    quests.append(current)
            elif current is None:
                continue
            elif item[0] == "boxes":
                current.boxes = max(item[1], current.boxes or 0)
            else:
                o = parse_objective(item[1])
                if above:  # not always the last one: the box shows on both screens
                    current = _owner(quests, o) or current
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
    as 1384309117: more than enough). It also passes over a line of digits alone less often this way."""
    b = frame.bgra
    v = bytes(map(max, b[0::4], b[1::4], b[2::4]))
    out = bytearray(b"\xff") * len(b)
    out[0::4] = out[1::4] = out[2::4] = v
    return Frame(frame.width, frame.height, bytes(out))


def larger(frame, k):
    """The frame k times as large, each pixel repeated."""
    w, b = frame.width * 4, frame.bgra
    rows = (b"".join(b[i:i + 4] * k for i in range(y * w, (y + 1) * w, 4)) * k for y in range(frame.height))
    return Frame(frame.width * k, frame.height * k, b"".join(rows)) if k > 1 else frame


class QuestMenu:
    """Opens the quest menu, reads all of it and closes it again."""

    def __init__(self, driver, ocr, wait, log=None, max_pages=20, always_close=False):
        self.driver, self.ocr, self.wait = driver, ocr, wait
        self.log = log or (lambda message: None)
        self.max_pages = max_pages
        self.always_close = always_close  # during a run: an open menu hides the left of the field

    def lines(self):
        frame = self.driver.game_frame()
        if frame is None:
            return []
        x, y, w, h = PANEL
        h = min(h, frame.height - y - 115)
        panel = without_colours(frame.crop(x, y, w, h))
        result = self.ocr(panel) or {}
        k = w / (result.get("width") or w)
        out = []
        for line in result.get("lines", []):
            words = line.get("words") or []
            if words:
                top, tall = words[0]["y"] * k, words[0]["h"] * k
                if top > 4 and top + tall < h - 6:  # a line cut off by the menu's edge shows on the next screen
                    out.append((top, line["text"]))
        return out + self._second_lines(panel, sorted(out))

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
            if self.is_open(lines):
                was_open = attempt == 0
                break
            self.driver.click(*self._at(BUTTON))
            self.wait(CLOSED_WAIT)
        else:
            lines = self.lines()
            if not self.is_open(lines):
                return None
        over = self._at((PANEL[0] + PANEL[2] // 2, PANEL[1] + 300))
        self.driver.wheel(*over, 30)
        self.wait(0.5)
        pages, last = [], None
        for _ in range(self.max_pages):
            lines = self.lines()
            texts = [_shape(t) for _y, t in lines]  # at the end the same screen again, but for a slip here and there
            if texts == last:
                break
            last = texts
            pages.append(parse_page(lines))
            if only and self._passed(merge(pages), only):
                break
            self.driver.wheel(*over, -5)
            self.wait(0.5)
        self.driver.wheel(*over, 30)
        if not was_open or self.always_close:
            self.driver.click(*self._at(BUTTON))
            self.wait(0.3)
        return merge(pages)


    @staticmethod
    def _passed(quests, title):
        """Whether the quest is there and another one follows it."""
        return any(q.title == title and q.objectives for q in quests[:-1])


@dataclass
class Plan:
    field: str  # where to gather; None for a trip
    why: str
    quest: Quest = None
    objective: Objective = None
    action: str = "gather"  # gather | turn_in (and take the next one) | ant | booster
    giver: str = None       # turn_in: whom to talk to
    colour: str = None      # booster: blue, red or mountain


def rank(quests, wanted, only_listed=False):
    """Quests in the order to work on them: the ones in wanted (a giver, or "Giver: Quest") first."""
    def place(q):
        for i, w in enumerate(wanted):
            if w.strip().lower() in (q.giver.lower(), q.title.lower(), q.name.lower()):
                return i
        return None
    listed = sorted((q for q in quests if place(q) is not None), key=place)
    return listed + ([] if only_listed else [q for q in quests if place(q) is None])


def fields_for(o, settings, data):
    """Fields where an objective can be worked on, best first."""
    if o.kind == "mob":
        return [o.field] if o.field else list(data["mobs"][o.mob]["fields"])
    if o.kind == "petals":
        if o.field:
            return [o.field]
        return data["petals"].get(o.colour) or [settings["bloom_field"]]
    best = o.field or settings["colour_fields"].get(o.colour or "any") or settings["field"]
    if o.kind == "tokens" and not o.field:  # any field will do
        return list(dict.fromkeys((best, settings["field"])))
    if o.kind in ("pollen", "goo", "tokens"):
        return [best]
    return []


def lacks_quest(quests, giver):
    """Whether this giver surely has no quest in the menu. Only if the menu was read (at least one other giver's
    quest, whole) and none of the headings that say nothing could be this giver's."""
    def could_be_theirs(q):
        start = _shapes(f"{q.giver} {q.name}")[:2]
        if len(start) > 1 and start[1] in ("bees", "bears"):  # "Bucko Bee's Snow Machine", a seasonal quest
            return False
        names = "".join(start), _shape(re.split("[:;]", q.giver or q.name)[0])
        return min(_slips(_shape(giver), name) for name in names) <= len(giver) // 2
    if any(q.turn_in_to == giver or q.turn_in_to is None and could_be_theirs(q) for q in quests):
        return False
    return any(q.turn_in_to and q.objectives and not q.unread for q in quests)


def _to_giver(quests, settings, errands, wall):
    """A Plan to turn a quest in, or to get one from a giver that has none running."""
    auto = list(dict.fromkeys(filter(None, map(giver_name, settings["auto_quests"]))))
    due = [g for g in auto if errands.due(f"giver:{g}", wall)]
    for q in rank(quests, settings["quests"]):
        if q.turn_in_to in due and q.done:
            return Plan(None, f"{q.title} - finished", q, action="turn_in", giver=q.turn_in_to)
    giver = next((g for g in due if lacks_quest(quests, g)), None)
    return Plan(None, f"{giver} has no quest running", action="turn_in", giver=giver) if giver else None


def _trip(q, o, settings, errands, wall):
    """A Plan for ants or a field booster, or None: switched off, or not ready again yet."""
    why = f"{q.title} - {o.text}"
    if o.kind == "ant":
        # Passes in the inventory count too, so it isn't the dispenser that decides: errands.py puts
        # "ant_challenge" off until the next free pass when it finds there is none
        ready = settings["ant_quests"] and errands.due("ant_challenge", wall)
        return Plan(None, why, q, o, action="ant") if ready else None
    ready = errands.due(f"booster:{o.colour}", wall)
    return Plan(None, why, q, o, action="booster", colour=o.colour) if ready else None


def choose(quests, settings, now=0.0, visited=None, data=None, blocked=(), errands=None, wall=None):
    """The next Plan, or None when no quest can be worked on now.

    visited: {(mob, field): when it was last fought there}; a mob field is left alone until the mob is back.
    blocked: fields that failed too often this run. When several objectives fit one field the first counts.
    errands: when each trip is possible again (errands.ErrandState), wall: the time it goes by (epoch seconds).
    With it, turning in comes first, then in each quest the trips that are ready (they have to wait hours in
    between, gathering doesn't). Without it only pollen, mobs and petals are planned."""
    data = data or load_data()
    visited = visited or {}
    if errands is not None:
        wall = time.time() if wall is None else wall
        plan = _to_giver(quests, settings, errands, wall)
        if plan:
            return plan
    for q in rank(quests, settings["quests"], settings["only_listed"]):
        if errands is None:
            todo = [o for o in q.objectives if o.kind not in (*TRIPS, "tokens", "goo") and o.mob != ANY_MOB]
        else:
            todo = [] if q.done else sorted(q.objectives, key=lambda o: o.kind not in TRIPS)
        for o in todo:
            if o.done:
                continue
            if o.kind in TRIPS:
                plan = _trip(q, o, settings, errands, wall)
                if plan:
                    return plan
                continue
            for f in fields_for(o, settings, data):
                if f in blocked:
                    continue
                if o.kind == "mob":
                    last = visited.get((o.mob, f))
                    if last is not None and now - last < data["mobs"][o.mob]["respawn"] * 60:
                        continue
                return Plan(f, f"{q.title} - {o.text}", q, o)
    return None


def stuck(quests, settings):
    """[(quest title, objective text)] of quests that get no further without you: nothing left in them that the
    macro does (feeding, crafting, donating; ants without the ant_quests switch), or a box it can't read."""
    out = []
    for q in rank(quests, settings["quests"], settings["only_listed"]):
        left = [o for o in q.objectives if not o.done]
        if q.done or any(o.kind != "other" and (o.kind != "ant" or settings["ant_quests"]) for o in left):
            continue
        out += [(q.title, o.text) for o in left]
        if q.unread:
            out.append((q.title, "(an objective that couldn't be read)"))
    return out
