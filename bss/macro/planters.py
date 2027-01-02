"""Places planters beside the sprinkler, collects them when they are grown, and gathers there for what they drop.

    python -m bss.macro.planters look                          the planters' names in the item menu (Grid View)
    python -m bss.macro.planters tips                          the names of everything on the menu's first page
    python -m bss.macro.planters collect "Pine Tree"           that field's planter, as the settings have it, once
    python -m bss.macro.planters place "Candy Planter" "Pine Tree"

A planter is placed by dragging it out of the item menu, and dragging anything else out could use that up. So its name is
read first, in the box the game shows beside the pointer. That box can be left over from another cell: in our own picture
of 2026-12-25 "Treat" stands over two balloons, after the list was scrolled. So the pointer goes to the planter, to
another cell, where the name has to go, and back to the planter, where it has to come again. Then one drag. The game asks
Yes or No, and Yes is clicked only when that text was read and names this planter, or a planter without saying which.
When nobody can say what came of a drag there is never another one for that slot, unless the planter is seen standing.

A planter that belongs to the player ("leave" in the settings) is never collected, nor is a Festive Planter that no slot
asks for in that very field. E is pressed only on a prompt whose every word is known (judge). How the game words these
prompts and questions had not been seen when this was written: each is logged as it was read.

Hours, nectar and how Natro Macro goes about it: submacros/natro_macro.ahk, GPL-3.0, NatroTeam/NatroMacro v1.1.0
(ba_placePlanter, ba_harvestPlanter, nm_searchForE). Unlike Natro this drags once, not up to ten times.
"""

import functools
import json
import re
import sys
from collections import namedtuple
from pathlib import Path

from bss.core.contracts import StopRequested
from bss.macro.crab import Crab, Steps, left_alone
from bss.macro.died import Died
from bss.macro.engine import Task
from bss.macro.errands import (LIST, MOST_RETRY_S, PATIENCE_S, RETRY_S, TRIP_S, close_items, decline, open_items, press_e,
                               read_wait, ready_to_leave, see_question, tidy, time_left, wait_for_question)
from bss.macro.fieldcheck import feed_lines
from bss.macro.quests import _ALIKE, _slips
from bss.macro.settings import field_middle, natro_field
from bss.macro.tasks import note, to_field, turn, turn_back, walk_home
from bss.macro.vicious import HuntTask, edges
from bss.tracker import inventory_grid

DATA = Path(__file__).resolve().parent.parent / "data" / "planters.json"
FESTIVE = "Festive Planter"
UNKNOWN_H = 4.0       # hours, for the kinds nobody has measured: too soon costs a walk, and the game says so
LEAST_S = 600         # before it goes to a planter that isn't grown once more
LONG_S = 4 * 3600     # the game said no, or another planter stands there
LOOK_AGAIN_S = 2 * 3600  # with collecting off: whether the player has collected it


# ------------------------------------------------------------------ the kinds

@functools.lru_cache(maxsize=1)
def data():
    return json.loads(DATA.read_text(encoding="utf-8"))


def _letters(text):
    """Its letters, with those that look alike made one."""
    return re.sub(r"[^a-z]", "", (text or "").lower().translate(_ALIKE))


@functools.lru_cache(maxsize=1)
def _kinds():
    """{letters: planter}. The Planter of Plenty goes with and without its article."""
    return {_letters(name.removeprefix("The ")): name for name in data()["planters"]}


def full_name(text):
    """The planter with exactly this name, or None. "Clay Planter" is none, nor is "Candy Planter x2"."""
    shape = _letters(text)
    if re.search(r"[2-9]", text or ""):
        return None
    return _kinds().get(shape) or _kinds().get(shape.removeprefix("the"))


def named_in(text):
    """(planters whose name is in the text letter for letter, planters whose name it may be with up to two letters
    misread). What was read to the letter isn't taken for another as well: Ticket and Sticker are two letters apart."""
    rest = _letters(text)
    exact = {name for kind, name in _kinds().items() if kind in rest}
    for kind, name in _kinds().items():
        if name in exact:
            rest = rest.replace(kind, " ")
    return exact, exact | {name for kind, name in _kinds().items() if _slips(kind, rest, anywhere=True) <= 2}


def grow_hours(planter, field):
    kind = data()["planters"][planter]
    return kind["fields"].get(field, (kind["hours"],))[0] or UNKNOWN_H


# ------------------------------------------------------------------ the slots

Slot = namedtuple("Slot", "planter field")


def key_of(slot):
    return f"{slot.planter}@{slot.field}"


def sort_out(settings, ways):
    """([Slot] to work on, [Slot] that are the player's own, [what is wrong with the others]). A slot that shares its field
    with one of the player's isn't worked on at all: the game has room for one planter in a field."""
    mine, leave, wrong = [], [], []
    chosen = [s for s in settings["planters"]["slots"] if s["planter"] or s["field"]][:3]
    for s in chosen:
        if s["leave"]:  # with a name nobody knows its field counts all the same
            leave.append(Slot(full_name(s["planter"]) or s["planter"], s["field"]))
    for s in chosen:
        slot = Slot(full_name(s["planter"]), s["field"])
        if s["leave"]:
            continue
        if not slot.planter:
            wrong.append(f"no planter is called {s['planter']!r}")
        elif slot.field not in ways:
            wrong.append(f"{slot.planter}: no way to the field {slot.field!r}")
        elif slot.field in {o.field for o in leave}:
            wrong.append(f"{slot.planter}: a planter of your own stands in {slot.field}, so nothing is done there")
        elif slot.field in {o.field for o in mine} or slot.planter in {o.planter for o in mine}:
            wrong.append(f"{slot.planter} in {slot.field}: that field or planter is in another slot already")
        else:
            mine.append(slot)
    return mine, leave, wrong


# ------------------------------------------------------------------ what a prompt says

_VERBS = ("harvest", "collect", "gather", "pick")
# What else such a prompt may hold. Any other word, a player's name for one, and it isn't taken for the slot's planter
_PLAIN = {_letters(w) for w in (
    "e press to up the your this a an is it it's its still planter grown growing grow fully full not yet ready in of at time left "
    "remaining until done complete progress h m s hr hrs min mins sec hour hours minute minutes second seconds").split()}
_GROWING = {_letters(w) for w in ("growing", "grow", "not", "yet", "left", "remaining", "until")}
_PERCENT = re.compile(r"(\d{1,3})(?:[.,]\d+)?\s*%")


def percent_in(text):
    found = [int(n) for n in _PERCENT.findall(text or "")]
    return found[0] if found and found[0] <= 100 else None


def judge(text, slot, leave=(), ours=False):
    """What the prompt means for this slot:
    ready     E collects this planter         growing  this one, and the prompt itself says that it isn't grown
    leave     the player's own, or may be     another  another planter than the slot's
    unnamed   some planter, and nobody knows whose: only one that the macro has placed here itself (ours) is taken for it.
              Or one with a word that isn't known
    other     legible, but about no planter        unread"""
    text = re.sub(r"\s\|(?=\s)", " ", str(text or ""))  # between two lines: "Harvest the Blue Clay | Planter"
    shape = _letters(text)
    if len(shape) < 3:
        return "unread"
    if _slips("planter", shape, anywhere=True) > 1:
        return "other"
    exact, near = named_in(text)
    festive = FESTIVE in near or _slips(_letters("festive"), shape, anywhere=True) <= 2
    if festive and slot.planter != FESTIVE or near & {o.planter for o in leave} - {slot.planter}:
        return "leave"
    if near - {slot.planter}:
        return "another"
    named = slot.planter in exact
    if slot.field in {o.field for o in leave} and not named:
        return "leave"
    own = {_letters(w) for w in slot.planter.replace("-", " ").split()} | {_letters(slot.planter.split()[0])}
    words = _words(text)
    verb = any(_slips(_letters(v), w) <= (len(v) > 4) or w.startswith(_letters(v)) for v in _VERBS for w in words)

    def known(w):
        if named:  # the reader runs words together: "HarvestCandyPlanter"
            w = w.replace(_letters(slot.planter), "")
        w = next((w.removeprefix(_letters(v)) for v in _VERBS if w.startswith(_letters(v))), w)
        return not w or w in _PLAIN or named and w in own or _slips("planter", w) <= 1 \
            or any(len(v) > 4 and _slips(_letters(v), w) <= 1 for v in _VERBS)
    if near and not named or not verb or not all(known(w) for w in words):
        return "unnamed"
    if not named and not ours:
        return "unnamed"
    share = percent_in(text)
    if share is not None and share < 100 or read_wait(text) or set(words) & _GROWING:
        return "growing"
    return "ready"


def _words(text):
    """Its words by their letters. Of "45m" only the m: a number read as letters would be a word nobody knows."""
    out = []
    for w in re.split(r"[^0-9a-z|!']+", text.lower()):
        number = re.fullmatch(r"\d+([a-z]*)", w)
        out.append(_letters(number[1] if number else w))
    return [w for w in out if w.strip("l")]  # a lone stroke is no word


SAME = ("ready", "growing", "leave", "another", "unnamed")


def read(ctx, slot, leave, ours):
    """Read the prompt once and log what it said, unless there is none: (state, text)."""
    try:
        text = ctx.prompt() or ""
    except StopRequested:
        raise
    except Exception as e:  # not readable just now
        note(ctx, "warn", message=f"prompt not read ({type(e).__name__}: {e})")
        return "unread", ""
    state = judge(text, slot, leave, ours)
    if state == "ready" and getattr(text, "red", False):  # E does nothing now
        state = "growing"
    elif state == "ready" and getattr(text, "key", None) is False:
        state = "unread"
    if text:
        note(ctx, "prompt", at=f"planter in {slot.field}", text=text, taken_as=state)
    return state, text


def look(ctx, slot, leave, ours, looks=4):
    """read() until it has said the same twice: a prompt can still be the one of a spot that was only passed."""
    before = None
    for i in range(looks):
        if i:
            ctx.controller.wait(0.4)
        state, text = read(ctx, slot, leave, ours)
        if state == before and state in SAME:
            return state, text
        before = state
    return "unread", ""


# ------------------------------------------------------------------ the item menu

Shot = namedtuple("Shot", "crop cells")  # the menu's column, and its cells in it
MOST_READ = 70   # names read in one look through the menu, half a second each
PAGES = 30


def shot(ctx):
    frame = ctx.frame()
    if frame is None:
        return None
    x, y, w = LIST
    crop = frame.crop(x, y, w, frame.height - y)
    return Shot(crop, inventory_grid.cells(crop))


def at_rest(ctx, tries=10):
    """The menu once two looks in a row show the cells in the same place: it slides on after the wheel. A few may be missing
    in either: bees and tokens go by behind the menu, which shows a little of them."""
    last = None
    for _ in range(tries):
        now = shot(ctx)
        if now and last and now.cells and 4 * len(set(now.cells) & set(last.cells)) > 3 * max(len(now.cells), len(last.cells)):
            return now
        last = now
        ctx.controller.wait(0.2)
    return None


def middle_of(box):
    """A cell's middle in the window."""
    return LIST[0] + box[0] + box[2] // 2, LIST[1] + box[1] + box[3] // 2


def name_beside(ctx, at):
    """The name the game shows now beside the pointer (at), or ""."""
    frame = ctx.frame()
    for bx, by, bw, bh in inventory_grid.name_boxes(frame, at)[:3] if frame else ():
        try:
            result = ctx.ocr(frame.crop(bx, by, bw, bh)) or {}
        except StopRequested:
            raise
        except Exception:  # as if there were nothing to read
            continue
        text = " ".join(line.get("text", "") for line in result.get("lines", [])).strip()
        if len(_letters(text)) >= 3:
            return text
    return ""


def name_shown(ctx, box, tries=6):
    """Rest the pointer on a cell and read the name the game shows beside it, twice the same; "" when that can't be
    done. The words as read, not judged."""
    ctx.point(*middle_of(box))
    last = ""
    for _ in range(tries):
        ctx.controller.wait(0.2)
        text = name_beside(ctx, middle_of(box))
        if text and text == last:
            return text
        last = text
    return ""


def unmoved(before, now):
    """Whether the menu shows cells only where it did before, and most of them: a name may cover some."""
    return bool(now) and set(now.cells) <= set(before.cells) and 2 * len(now.cells) >= len(before.cells)


def surely(ctx, planter, box, before):
    """The pointer has just shown the planter's name at box. Whether that name belongs to this cell: another cell has to show
    another name, with none left beside this one, and here it has to come back. A name that is merely left over stays where
    it is, and would seem to go and come as well. Nothing may have moved, and the picture is none of an item we know."""
    far = [c for c in before.cells if abs(c[1] - box[1]) > 2 * box[3]]
    if not far:
        return False
    said = ""
    for other in sorted(far, key=lambda c: -abs(c[1] - box[1]))[:3]:
        said = name_shown(ctx, other)
        if said:
            break
    now = shot(ctx)
    if not said or planter in named_in(said)[1] or name_beside(ctx, middle_of(box)) \
            or not unmoved(before, now) or box not in now.cells:
        return False
    if not inventory_grid.alike(inventory_grid.look_of(before.crop, box), inventory_grid.look_of(now.crop, box)) \
            or inventory_grid.item_in(now.crop, box):
        return False
    return full_name(name_shown(ctx, box)) == planter and unmoved(before, shot(ctx))


def worth_reading(page, planter):
    """The cells of a page whose name is worth a look, the likeliest first: what looks like this planter, then what
    stands within two rows of any planter. And whether there is one on it."""
    looks = {box: inventory_grid.planter_in(page.crop, box) for box in page.cells}
    like = [i for i, box in enumerate(page.cells) if looks[box]]
    first = [box for box in page.cells if looks[box] == planter]
    near = [box for i, box in enumerate(page.cells) if not looks[box] and any(abs(i - j) <= 8 for j in like)]
    return first + near, bool(like)


def pages(ctx):
    """The open menu page by page, from the top, each once it stands still."""
    over, off = (LIST[0] + LIST[2] // 2, 400), (LIST[0] + LIST[2] + 60, 400)  # between two columns; beside the menu
    ctx.wheel(*over, 100)
    last = None
    for _ in range(PAGES):
        ctx.point(*off)  # or a name would go on covering a cell
        ctx.controller.wait(0.4)
        page = at_rest(ctx)
        if page is None:
            note(ctx, "planter", step="menu", message="the item menu doesn't stand still, or it isn't in Grid View")
            return
        if last and page.cells == last.cells and all(inventory_grid.alike(
                inventory_grid.look_of(last.crop, b), inventory_grid.look_of(page.crop, b)) for b in page.cells[::5]):
            return  # the end of the list
        yield page
        last = page
        ctx.wheel(*over, -3)


class Seen:
    """The cells looked at already: the pages overlap."""

    def __init__(self):
        self.looks = []

    def new(self, page, box):
        look = inventory_grid.look_of(page.crop, box)
        if any(inventory_grid.alike(look, other, 2.0) for other in self.looks):
            return False
        self.looks.append(look)
        return True


DOUBTS = 3  # cells that showed the name, but not surely as their own, before it gives up


def find_cell(ctx, planter):
    """(the cell, its page, how) in the open menu: "found", "none" (it isn't there) or "unsure" (its name was read, but
    not surely that cell's, or the menu couldn't be read). Reads names, drags nothing. The pointer ends on the cell."""
    reads = doubts = 0
    for every in (False, True):  # a kind whose neighbours have no picture here either: then all cells
        any_planter, seen, shown = False, Seen(), False
        for page in pages(ctx):
            shown = True
            cells, here = worth_reading(page, planter)
            any_planter = any_planter or here
            for box in page.cells if every else cells:
                if not seen.new(page, box):
                    continue
                if reads >= MOST_READ:
                    note(ctx, "planter", step="menu", message=f"{planter}: not among the first {reads} names")
                    return None, None, "unsure"
                reads += 1
                if full_name(name_shown(ctx, box)) != planter:
                    continue
                if surely(ctx, planter, box, page):
                    return box, page, "found"
                doubts += 1
                note(ctx, "warn", message=f"{planter}: its name was read, but not surely that of the cell; not dragged")
                if doubts == DOUBTS:
                    return None, None, "unsure"
        if not shown:
            return None, None, "unsure"
        if any_planter:
            break
    return None, None, "unsure" if doubts else "none"


# ------------------------------------------------------------------ placing

# Words of a question that isn't about planting. "Ticket" is one, but for the planter of that name
_NOT_PLANTING = ("harvest", "collect", "robux", "ticket", "honey", "buy", "purchase", "trade", "destroy", "remove", "donate",
                 "sell", "discard", "delete", "replace", "amulet")


def asks_to_plant(text, planter):
    """Whether Yes is the answer: the question was read, has "planter" in it, names no other one, and nothing in it is
    about anything else."""
    shape = _letters(text)
    exact, near = named_in(text)
    if "planter" not in shape and _letters("plenty") not in shape or near - {planter} or near and planter not in exact:
        return False
    for kind, name in _kinds().items():
        if name == planter:
            shape = shape.replace(kind, "")
    return not any(_letters(w) in shape for w in _NOT_PLANTING)


def refusal(lines):
    """Why the game didn't place it: "three" stand already, one stands "already" in this field, not in a "field"; or
    None. Natro's pictures of these messages show only "3 Planters", "already" and "standing"."""
    text = " ".join(lines).lower()
    shape = _letters(text)
    if "planter" not in shape:
        return None
    if re.search(r"\b3\s*planters|three\s*planters", text):
        return "three"
    return "already" if "already" in text else "field" if "standing" in text else None


def told(ctx):
    frame = ctx.frame()
    return feed_lines(frame, ctx.ocr) if frame is not None else []


def place(ctx, planter, before_drag=lambda: None):
    """Out of the menu and onto the ground where the character stands: "placed", "none" (not in the menu), "refused",
    "three", "already", "field" (see refusal), "unsure" (nothing was dragged) or "unknown" (dragged, and nobody knows
    what came of it). At most one drag. before_drag: called just before it."""
    try:
        if not open_items(ctx):
            close_items(ctx)
            return "unsure"
        box, page, how = find_cell(ctx, planter)
        if how == "unsure":  # once more, from a menu just opened
            close_items(ctx)
            if open_items(ctx):
                box, page, how = find_cell(ctx, planter)
        frame = ctx.frame()
        if box is None or frame is None or see_question(ctx):  # another one would be taken for this planter's
            close_items(ctx)
            return "unsure" if box else how
        old, at = refusal(told(ctx)), middle_of(box)  # its message stays for some seconds

        def sure():
            """Asked with nothing left to wait for: in a pause the player may have scrolled the list."""
            if full_name(name_beside(ctx, at)) != planter or not unmoved(page, shot(ctx)):
                return False
            before_drag()
            ctx.state["question_open"] = True  # or will be: should it be broken off now, tidy() looks
            return True
        if not ctx.drag(*at, frame.width // 2, frame.height // 2, sure):
            note(ctx, "warn", message=f"{planter}: the item menu changed just before the drag; not dragged")
            close_items(ctx)
            return "unsure"
        note(ctx, "planter", step="drag", planter=planter, at=at)
        result = answer(ctx, planter, old)
        close_items(ctx)
        return result
    except StopRequested:  # no click any more; what is open is remembered
        raise
    except Exception:
        shut(ctx)
        raise


def shut(ctx):
    """tidy(), when something else went wrong already: that is what counts."""
    try:
        tidy(ctx)
    except StopRequested:
        raise
    except Exception as e:
        note(ctx, "warn", message=f"item menu not closed ({type(e).__name__}: {e})")


def answer(ctx, planter, old=None):
    """After the drag: the game's question, and what it says to the answer."""
    asks = wait_for_question(ctx, 5)
    if asks is None:
        ctx.state["question_open"] = False
        why = refusal(told(ctx))
        note(ctx, "planter", step="no question", planter=planter, refused=why)
        return why if why and why != old else "unknown"
    note(ctx, "planter", step="question", planter=planter, text=asks.text, buttons=(asks.yes, asks.no))
    clicked = 0
    while asks and asks.yes and clicked < 3 and asks_to_plant(asks.text, planter):
        ctx.click(*asks.yes)  # a click can get lost; it is repeated only on the same question, read again
        clicked += 1
        ctx.controller.wait(0.6)
        asks = wait_for_question(ctx, 0.6)
    if asks:
        note(ctx, "warn", message=f"{planter}: the question isn't surely about placing it; answering No", text=asks.text)
        gone = decline(ctx)
        return "unknown" if clicked or not gone else "refused"
    ctx.state["question_open"] = False
    for _ in range(4):
        why = refusal(told(ctx))
        if why and why != old:
            return why
        ctx.controller.wait(0.6)
    return "placed"


# ------------------------------------------------------------------ collecting

GOT = "collected"


def harvest(ctx, slot, leave, ours):
    """The prompt was just found to be this planter's: (GOT, "") or ("growing", the text that says so), or (None, "")
    when neither can be told. Yes is never clicked here."""
    for _ in range(3):  # a press can get lost; it is only repeated on the same prompt, read again
        state, text = look(ctx, slot, leave, ours)
        if state != "ready":
            return (state, text) if state == "growing" else (None, "")
        state, text = read(ctx, slot, leave, ours)  # E has to follow a reading at once
        if state != "ready":
            continue
        ctx.state["question_open"] = True
        press_e(ctx, key_of(slot))
        asks = wait_for_question(ctx, 2.0)
        if asks:  # it isn't fully grown
            note(ctx, "planter", step="question", planter=slot.planter, text=asks.text, answer="No")
            decline(ctx)
            return "growing", asks.text
        ctx.state["question_open"] = False
        gone = 0
        for _ in range(4):
            gone = gone + 1 if read(ctx, slot, leave, ours)[0] in ("unread", "other") else 0
            if gone == 2:
                asks = see_question(ctx)  # it came late, and hides the prompt
                if asks:
                    decline(ctx)
                    return "growing", asks.text
                return GOT, ""
            ctx.controller.wait(0.4)
    return None, ""


def wait_for(text, slot):
    """Seconds until it is grown by what the game said, or None."""
    share, wait = percent_in(text), read_wait(text)
    if wait:
        return max(LEAST_S, wait)
    if share is not None and share < 100:
        return max(LEAST_S, (100 - share) / 100 * grow_hours(*slot) * 3600)
    return None


# ------------------------------------------------------------------ in the field

BESIDE = 5.0    # tiles from the sprinkler: to its side, where it stands between it and no place it is looked for from
INSIDE = 2.0    # tiles from the field's edge
APART = 4.0     # between two places where the prompt is read: it shows about that far round a planter
SEARCH_S = 120


def beside(field, spot):
    """Where the planter goes: BESIDE the sprinkler, on the side with more room."""
    x0, y0, x1, y1 = edges(field, INSIDE)
    x, y = min(max(spot[0], x0), x1), min(max(spot[1], y0), y1)
    return (min(x + BESIDE, x1) if x1 - x >= x - x0 else max(x - BESIDE, x0)), y


def search_places(field, first):
    """The places to read the prompt at, in tiles from the end of the way in: first, then round it, further out each
    time, all inside the field."""
    x0, y0, x1, y1 = edges(field, INSIDE)
    out = [first]
    for ring in range(1, 12):
        side = [i for i in range(-ring, ring + 1)]
        round_it = [(i, ring) for i in side] + [(ring, -i) for i in side[1:]] + [(-i, -ring) for i in side[1:]] \
            + [(-ring, i) for i in side[1:-1]]
        places = [(first[0] + i * APART, first[1] + j * APART) for i, j in round_it]
        out += [(x, y) for x, y in places
                if x0 - APART / 2 <= x <= x1 + APART / 2 and y0 - APART / 2 <= y <= y1 + APART / 2]
    inside = [(min(max(x, x0), x1), min(max(y, y0), y1)) for x, y in out]
    return list(dict.fromkeys(inside))


class PlanterTask(Task):
    """One planter a run, from the hive: there, collect it if it is grown, place it again, gather, and home. A planter that
    was never seen is looked for first, as the player may have placed it. What is known of each is kept over restarts
    (errands.ErrandState.planter)."""

    name = "planters"
    priority = 4  # after the bag, the night's hunt and the dispensers; before gathering and the quests
    rest_s = 600

    def __init__(self, slots, leave, ways, make_gather, collect=True, gather_minutes=1.5):
        self.slots, self.leave, self.ways, self.make_gather = slots, leave, ways, make_gather
        self.collect, self.gather_minutes = collect, gather_minutes
        self.may_place = True

    # -- when
    def record(self, ctx, slot):
        kept = ctx.errands.planter(key_of(slot))
        if kept and kept["seen"] > ctx.now() + 120:  # the clock was set back: its times mean nothing now
            kept.update(seen=ctx.now(), next=ctx.now(), grown=None)
        return kept

    def keep(self, ctx, slot, wait, **what):
        """Note what is known now, and when to go there again."""
        now, old = ctx.now(), self.record(ctx, slot) or {"is": "free", "placed": None, "grown": None}
        if what.get("is") == "standing" and "misses" not in what:
            what["misses"] = 0
        ctx.errands.keep_planter(key_of(slot), {**old, "planter": slot.planter, "field": slot.field, **what, "seen": now,
                                                "next": now + wait})

    def late(self, ctx, slot):
        """Seconds since it was due; below 0: not yet."""
        kept = self.record(ctx, slot)
        return ctx.now() - kept["next"] if kept else 0.0

    def due(self, ctx):
        """The slot that has waited longest, or None."""
        away = left_alone(ctx)
        ready = [(self.late(ctx, s), -i, s) for i, s in enumerate(self.slots) if s.field not in away]
        ready = [r for r in ready if r[0] >= 0]
        return max(ready)[2] if ready else None

    def needs_s(self):
        return 2 * TRIP_S + self.gather_minutes * 60

    def hunt_waits(self, ctx):
        hunt = getattr(ctx, "hunt", None)
        return bool(hunt and hunt.due(ctx))

    def ready(self, ctx):
        state = ctx.state
        return state.get("where") == "hive" and not (state.get("need_convert") or state.get("needs_you")
                                                     or state.get("facing_unknown")) \
            and time_left(ctx) > self.needs_s() and not self.hunt_waits(ctx) and self.due(ctx) is not None

    def calls_home(self, ctx):
        """Why to end a stay in a field, or None: a planter loses nothing by waiting, so not before PATIENCE_S."""
        if time_left(ctx) < self.needs_s() + TRIP_S:
            return None
        slot = self.due(ctx)
        return f"the {slot.planter} in {slot.field} waits" if slot and self.late(ctx, slot) >= PATIENCE_S else None

    # -- there and home
    connected = staticmethod(HuntTask.connected)
    go = staticmethod(HuntTask.go)
    look_round = staticmethod(HuntTask.look_round)
    find_middle = HuntTask.find_middle

    def run(self, ctx):
        slot = self.due(ctx)
        if slot:
            self.visit(ctx, slot)

    def visit(self, ctx, slot):
        """Returns what came of it: see out()."""
        kept = self.record(ctx, slot)
        note(ctx, "planter", step="going", planter=slot.planter, field=slot.field, known=kept["is"] if kept else "nothing")
        # Whatever goes wrong from here on: not at once again
        self.keep(ctx, slot, RETRY_S, **({} if kept else {"is": "standing"}))
        ready_to_leave(ctx)
        ctx.state["need_convert"] = True  # the way there and the drops
        result = "died"
        try:
            result = self.out(ctx, slot, kept)
        except Died:  # walk_home knows
            pass
        note(ctx, "planter", step="done", planter=slot.planter, field=slot.field, result=result,
             again_in=round(-self.late(ctx, slot) / 60))
        if ctx.state.get("needs_you"):  # stays where it is, as errands.trip does
            return result
        self.connected(ctx)
        if ctx.state.get("where") != "hive" and time_left(ctx) > 0:
            walk_home(ctx)
        return result

    def out(self, ctx, slot, kept):
        """In the field, and home when it gathered: collected | placed | growing | standing | leave | another | missing |
        refused | ... (place)."""
        c, state, watch, field = ctx.controller, ctx.state, ctx.vicious, slot.field
        view = natro_field(field)[0]
        gather = self.make_gather(field, self.gather_minutes or 1)
        gather.pollen = False  # it is there for what the planter dropped
        spot = tuple(gather.spot) if gather.ahk else field_middle(field)
        state["where"] = "arriving"
        to_field(ctx, self.ways[field], field)
        state.update(where="field", field_here=field)
        turn(ctx, view)
        steps = Steps(c, ctx.walker.speed_fn, view, state.get("turned", 0))
        watch.search(None, steps)  # who counts the steps in a run; it listens for no bee
        ctx.walker.late = steps.late
        got = False
        try:
            ctx.walker.level_out()
            self.find_middle(ctx, field)
            result = self.tend(ctx, slot, kept, beside(field, spot))
            got = result.startswith(GOT)
            if state.get("needs_you"):
                return result
            self.go(ctx, (0.0, 0.0))  # where the way home begins, and GatherTask
        finally:
            watch.leave()
            ctx.walker.late = None
        ctx.walker.zoom_out()
        if got and self.gather_minutes and not self.hunt_waits(ctx) and time_left(ctx) > self.gather_minutes * 60 + 60:
            self.connected(ctx)
            turn_back(ctx)
            gather_here(ctx, gather)
        return result

    def tend(self, ctx, slot, kept, place_at):
        """Look for the planter, collect it, place it."""
        known = kept["is"] if kept else None
        ours = known in ("standing", "doubt") and kept.get("placed") is not None
        state, text = self.search(ctx, slot, place_at, ours)
        note(ctx, "planter", step="looked", planter=slot.planter, field=slot.field, found=state or "nothing")
        if state in ("leave", "another", "unnamed"):
            note(ctx, "warn", message=f"{slot.field}: the prompt there isn't surely that of the {slot.planter}, so it is left "
                                      f"alone", text=text)
            self.keep(ctx, slot, LEAST_S * 3 if state == "unnamed" else LONG_S, **({} if ours else {"is": "standing"}))
            return state
        collected = False
        if state in ("ready", "growing"):
            if not self.collect:
                self.keep(ctx, slot, LOOK_AGAIN_S, **{"is": "standing"})
                return "standing"
            if state == "ready":
                state, text = harvest(ctx, slot, self.leave, ours)
            if state != GOT:
                self.not_grown(ctx, slot, kept, text)
                return "growing" if state == "growing" else "unsure"
            collected = True
            self.keep(ctx, slot, 0, **{"is": "free", "placed": None, "grown": None})
            note(ctx, "planter", step=GOT, planter=slot.planter, field=slot.field, message=f"{slot.planter} collected")
            if self.gather_minutes:
                self.loot(ctx, slot.field)
        elif not self.may_drag(ctx, slot, kept):
            return "missing"
        if not self.may_place:
            return GOT if collected else "missing"
        self.go(ctx, place_at)
        result = self.put_down(ctx, slot, kept)
        return f"{GOT}, {result}" if collected else result

    def search(self, ctx, slot, first, ours):
        """Walk round the field until the prompt shows: (what it is, its text), or (None, "")."""
        clock = ctx.controller.clock
        until = clock.now() + SEARCH_S
        for at in search_places(slot.field, first):
            self.connected(ctx)
            self.go(ctx, at)
            ctx.controller.wait(0.25)
            if read(ctx, slot, self.leave, ours)[0] in SAME:
                state, text = look(ctx, slot, self.leave, ours)
                if state in SAME:
                    return state, text
            if clock.now() >= until:
                break
        return None, ""

    def may_drag(self, ctx, slot, kept):
        """No prompt was found. Whether one may be placed: not after a drag that nobody knows the outcome of, and not at
        once where the macro has placed one that is used up by it, as the menu has more of those to drag."""
        if not kept:
            return True
        if kept["is"] == "doubt":
            self.keep(ctx, slot, LONG_S)
            note(ctx, "warn", message=f"{slot.planter} in {slot.field}: nobody knows what came of the last try to place it, "
                                      "so there is no other. Place it yourself, and the macro goes on with it")
            return False
        misses = kept.get("misses", 0) + 1
        if kept["is"] == "standing" and data()["planters"][slot.planter]["used_up"] and misses < 3:
            self.keep(ctx, slot, LEAST_S * 3 * misses, misses=misses)
            return False
        return True

    def not_grown(self, ctx, slot, kept, text):
        now, wait = ctx.now(), wait_for(text, slot)
        if wait is None:  # by the table, from when it was placed; after that, a tenth of its time at once
            grown = kept.get("grown") if kept else None
            wait = max(LEAST_S, grown - now if grown and grown > now else grow_hours(*slot) * 360)
        self.keep(ctx, slot, wait, **{"is": "standing"}, grown=now + wait)

    def loot(self, ctx, field):
        """A short way round where it stood: what it dropped doesn't lie there for ever, and placing takes a while."""
        x0, y0, x1, y1 = edges(field, INSIDE)
        x, y = ctx.vicious.steps.place
        HuntTask.swing(ctx)
        try:
            for dx, dy in ((3, 3), (3, -3), (-3, -3), (-3, 3), (0, 0)):
                self.go(ctx, (min(max(x + dx, x0), x1), min(max(y + dy, y0), y1)))
        finally:
            ctx.controller.up("lmb")

    def put_down(self, ctx, slot, kept):
        """Place the slot's planter where the character stands, and remember what came of it."""
        def dragging():  # before the drag: a stop during it mustn't cost another one
            self.keep(ctx, slot, RETRY_S, **{"is": "doubt"}, placed=ctx.now(), grown=None)
        result = place(ctx, slot.planter, dragging)
        hours = grow_hours(*slot)
        if result == "placed":
            now = ctx.now()
            wait = hours * 3600 if self.collect else max(hours * 3600, LOOK_AGAIN_S)
            self.keep(ctx, slot, wait, **{"is": "standing"}, placed=now, grown=now + hours * 3600)
            note(ctx, "planter", step="placed", planter=slot.planter, field=slot.field, hours=hours,
                 message=f"{slot.planter} placed in {slot.field}, grown in {hours:g} hours")
            read(ctx, slot, self.leave, True)  # how its prompt is worded, for the log
        elif result == "unknown":
            self.keep(ctx, slot, LEAST_S)  # which looks whether it stands there
        elif result in ("three", "already", "field", "refused"):  # known not to be placed by this
            self.keep(ctx, slot, LONG_S, **{"is": "free"}, placed=None, grown=None)
        else:  # not in the menu, or not sure of it: nothing was dragged
            misses = (kept or {}).get("misses", 0) + 1
            wait = min(MOST_RETRY_S, 3 * RETRY_S * 2 ** min(misses - 1, 4))
            self.keep(ctx, slot, wait, misses=misses)
        if result != "placed":
            note(ctx, "warn", message=f"{slot.planter} not placed in {slot.field}: {WHY.get(result, result)}")
        return result


WHY = {"none": "it isn't in the item menu, so it stands somewhere else, or there is none left",
       "unsure": "its name in the item menu couldn't be read surely, so nothing was dragged (Grid View has to be on)",
       "three": "the game says that 3 stand already", "already": "the game says that one stands in this field already",
       "field": "the game says that this is no field",
       "refused": "the game's question wasn't understood, the answer was No",
       "unknown": "it was dragged, but the game neither asked nor said anything. No other drag until one is seen there"}


def gather_here(ctx, gather):
    """GatherTask.run from the end of its way in, where the character stands already, and the way home."""
    if gather.check_fits() is False and not gather.field_info.get("estimated"):
        note(ctx, "warn", task=gather.name, message=f"{gather.pattern} doesn't fit inside {gather.field}; not gathering")
        return
    gather.arrived, gather.track, gather.leash = False, None, None
    gather.watch_for_crab(ctx)
    try:
        gather.gather(ctx)
    except Crab:
        gather.flee(ctx)
    finally:
        gather.watch_no_more(ctx)
        gather.stop_looking(ctx)


# ------------------------------------------------------------------ supervised tests

def show_names(ctx, everything=False, print_fn=print):
    """Read names in the item menu without dragging anything: those of the planters and what stands around them, or of
    everything on the first page."""
    if not open_items(ctx):
        return 1
    try:
        n, seen = 0, Seen()
        for page in pages(ctx):
            cells = page.cells if everything else worth_reading(page, None)[0] + [
                b for b in page.cells if inventory_grid.planter_in(page.crop, b)]
            for box in sorted(cells, key=lambda b: (b[1], b[0])):
                if not seen.new(page, box):
                    continue
                said, n = name_shown(ctx, box), n + 1
                print_fn(f"{box[:2]}: {said or 'nothing read'!s:<28} name: {full_name(said) or '-':<24} "
                         f"picture: {inventory_grid.planter_in(page.crop, box) or '-'}")
            if everything:
                break
        print_fn(f"{n} names" if n else "no planters found in the item menu")
    finally:
        if not ctx.controller.stop.is_set():
            close_items(ctx)
    return 0


def one_visit(what, planter, field):
    """live.run's trial: the task that does this once. ValueError when the settings speak against it."""
    def make(ctx, settings, ways, make_gather):
        slots, leave, _wrong = sort_out(settings, ways)
        if field not in ways:
            raise ValueError(f"no way to the field {field!r}")
        if field in {s.field for s in leave}:
            raise ValueError(f"the planter in {field} is your own and is left alone")
        slot = next((s for s in slots if s.field == field), None)
        if what == "place":
            kind = full_name(planter)
            if not kind:
                raise ValueError(f"no planter is called {planter!r}")
            slot = Slot(kind, field)
        elif slot is None:
            raise ValueError(f"no slot in the settings names {field}")
        task = PlanterTask([slot], leave, ways, make_gather, collect=what == "collect",
                           gather_minutes=settings["planters"]["gather_minutes"])
        task.may_place = what == "place"
        task.due = lambda ctx: slot
        return task
    return make


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m bss.macro.planters", description="Try the planters out, once")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("look", help="read the planters' names in the item menu; nothing is dragged")
    sub.add_parser("tips", help="read the names of all on the menu's first page; nothing is dragged")
    p = sub.add_parser("collect", help="collect the planter of the slot with this field, gather, and home")
    p.add_argument("field")
    p = sub.add_parser("place", help="place this planter in this field, if none stands there, and home")
    p.add_argument("planter")
    p.add_argument("field")
    args = ap.parse_args(argv)
    from bss.macro import live, settings as macro_settings
    settings = macro_settings.load()
    if args.command in ("look", "tips"):
        done = live.item_menu_only(settings, lambda ctx: show_names(ctx, args.command == "tips"))
        return done if isinstance(done, int) else 0
    field = next((f for f in data()["nectar"] if f.lower() == args.field.lower()), args.field)
    ctx = live.run(settings, trial=one_visit(args.command, getattr(args, "planter", None), field))
    print("ended:", getattr(ctx, "result", "stopped"))
    return 0


if __name__ == "__main__":
    from bss.macro.planters import main as run_main  # one copy of this module, not two
    sys.exit(run_main())
