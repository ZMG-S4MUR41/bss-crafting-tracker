"""Reads your quests from the game's quest menu and picks the field to work on next.

The menu says everything needed: "Collect 54,000,000 Pollen from the Mushroom Field.
2,594,407/54,000,000", "Defeat 8 Scorpions. 0/8", "Complete!". So no table of quests is kept; new ones
work as long as their wording does. Only the quest menu's own button is clicked, to open and close it.
Quests are never accepted, turned in or claimed: a finished one is reported and left to you.
"""

import json
import re
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from bss.macro.fieldcheck import GAME_NAMES
from bss.tracker.data import QUESTLINES

DATA = Path(__file__).resolve().parent.parent / "data" / "quest_fields.json"

# The open menu at 1920x1009 (Roblox draws it in pixels from the left, so only the bottom moves)
PANEL = (0, 170, 306, 720)
BUTTON = (83, 130)
CLOSED_WAIT = 0.9
BOX_GAP = 22  # lines further apart than this are in different boxes
HEAD_GAP = (35, 43)  # from a heading's line to its first box's (box to box it is 34 or 50, never both ways)

GIVER = re.compile(r"\b(bear|bee|ant|beetle|crab|onett|gummy|chick)\b", re.I)
VERB = re.compile(r"^(collect|defeat|kill|use|catch|gather|get|craft|feed|convert|grow|plant|harvest|find|raise|"
                  r"complete|earn|make|obtain|ride|pop|hit|win|play|visit|discover|c\S*?\d)", re.I)
PETALS = ("red", "blue", "white", "scarlet", "cyan", "grey", "gray", "black", "yellow", "green", "pink", "violet",
          "merigold", "marigold", "periwinkle")
_FIELDS = sorted(((re.sub(r"[^a-z]", "", k.lower()), v) for k, v in GAME_NAMES.items()), key=lambda x: -len(x[0]))


@dataclass
class Objective:
    text: str
    kind: str = "other"   # pollen | mob | petals | other
    field: str = None
    colour: str = None
    mob: str = None
    have: int = None
    need: int = None
    done: bool = False


@dataclass
class Quest:
    giver: str
    name: str
    objectives: list = dc_field(default_factory=list)

    @property
    def title(self):
        return f"{self.giver}: {self.name}" if self.giver else self.name

    @property
    def done(self):
        return bool(self.objectives) and all(o.done for o in self.objectives)


def load_data(path=DATA):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _int(text):
    digits = re.sub(r"\D", "", re.sub(r"[OoQ]", "0", text))
    return int(digits) if digits else None


def parse_objective(text):
    """An Objective from one box's text."""
    o = Objective(text)
    low = text.lower()
    squashed = re.sub(r"[^a-z]", "", low)
    o.done = "complete!" in low or squashed.endswith("complete") or "completetalkto" in squashed
    m = re.search(r"([\dOo][\dOo.,;'` ]*)/\s*([\dOo][\dOo.,;'`]*)\s*$", text)
    if m:
        o.have, o.need = _int(m[1]), _int(m[2])
        if o.have is not None and o.need and o.have >= o.need:
            o.done = True
    o.field = next((name for key, name in _FIELDS if key in squashed), None)
    words = re.findall(r"[a-z]+", low)
    colour = next((w for w in words if w in PETALS), None)
    if "petal" in squashed or "bloom" in squashed:
        o.kind, o.colour = "petals", {"gray": "grey", "marigold": "merigold"}.get(colour, colour)
        return o
    if re.match(r"(defeat|kill)", low):
        mob = next((m for m in load_data()["mobs"] if m.replace(" ", "") in squashed), None)
        if mob is None and "mantes" in squashed:
            mob = "mantis"
        if mob is None and "werewol" in squashed:
            mob = "werewolf"
        if mob:
            o.kind, o.mob = "mob", mob
            if mob == "spider" and "field" not in squashed:
                o.field = None
        return o
    if "pollen" in squashed:
        o.kind = "pollen"
        o.colour = colour if colour in ("red", "blue", "white") else None
        if o.field == "Blue Flower" and "bluepollen" not in squashed:
            o.colour = None
    return o


def parse_page(lines):
    """[(top, text)] of one screen of the menu -> [("quest", giver, name) | ("objective", text)]."""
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
    out = []
    for i, (first, last, texts) in enumerate(boxes):
        text = " ".join(texts)
        m = re.match(r"^([A-Z][\w.' -]{2,30}?)\s*:\s*(\S.*)$", text)
        if m and GIVER.search(m[1]) and not VERB.match(text):
            out.append(("quest", m[1].strip(), m[2].strip()))
            continue
        # Story quests show only their name: one line, a little closer to its first box than boxes are
        gap = boxes[i + 1][0] - last if i + 1 < len(boxes) else None
        if gap is not None and HEAD_GAP[0] <= gap <= HEAD_GAP[1] and first == last and not text.endswith("."):
            out.append(("quest", giver_of(text), text))
        elif i == len(boxes) - 1 and first == last and not text.endswith(".") and not VERB.match(text):
            continue  # maybe a heading whose boxes are below the edge: the next screen shows it again
        else:
            out.append(("objective", text))
    return out


def _letters(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def giver_of(name):
    """Who gives a story quest, from the tracker's questlines; "" if it isn't there."""
    want = _letters(name)
    for giver, lines in QUESTLINES.items():
        for quests in (lines.values() if isinstance(lines, dict) else [lines]):
            if any(_letters(x) == want for x in quests):
                return giver
    return ""


def merge(pages):
    """Quests from the menu's screens, top to bottom; screens overlap, so a box can show twice."""
    quests, current = [], None
    for page in pages:
        for item in page:
            if item[0] == "quest":
                title = Quest(item[1], item[2]).title
                current = next((q for q in quests if _letters(q.title) == _letters(title)), None)
                if current is None:
                    current = Quest(item[1], item[2])
                    quests.append(current)
            elif current is not None:
                o = parse_objective(item[1])
                twin = next((x for x in current.objectives if _same(x.text, o.text)), None)
                if twin is None:
                    if VERB.match(o.text) or o.kind != "other":
                        current.objectives.append(o)
                elif o.done or (twin.have or 0) < (o.have or 0) or len(o.text) > len(twin.text) and not twin.done:
                    current.objectives[current.objectives.index(twin)] = o
    return quests


def _same(a, b):
    """Two reads of one text: compare the letters before the progress numbers. A box cut off at the edge
    of the screen is the start of the whole one."""
    a, b = (re.sub(r"[^a-z]", "", re.split(r"complete!|\d[\d.,]*/", t.lower())[0]) for t in (a, b))
    short, long = sorted((a, b), key=len)
    return a == b or len(short) >= 16 and long.startswith(short)


class QuestMenu:
    """Opens the quest menu, reads all of it and closes it again."""

    def __init__(self, driver, ocr, wait, log=None, max_pages=10, always_close=False):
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
        result = self.ocr(frame.crop(x, y, w, h)) or {}
        k = w / (result.get("width") or w)
        out = []
        for line in result.get("lines", []):
            words = line.get("words") or []
            if words:
                top, tall = words[0]["y"] * k, words[0]["h"] * k
                if top > 4 and top + tall < h - 6:  # a line cut off by the menu's edge shows on the next screen
                    out.append((top, line["text"]))
        return out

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
            texts = [t for _y, t in lines]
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
    field: str
    why: str
    quest: Quest = None
    objective: Objective = None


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
    if o.kind == "pollen":
        return [o.field or settings["colour_fields"].get(o.colour or "any") or settings["field"]]
    return []


def choose(quests, settings, now=0.0, visited=None, data=None, blocked=()):
    """The next Plan, or None when no quest can be worked on now.

    visited: {(mob, field): when it was last fought there}; a mob field is left alone until the mob is back.
    blocked: fields that failed too often this run. When several objectives fit one field the first counts."""
    data = data or load_data()
    visited = visited or {}
    for q in rank(quests, settings["quests"], settings["only_listed"]):
        for o in q.objectives:
            if o.done:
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
