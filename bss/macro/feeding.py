"""Feeds the bees the berries that a quest of Bucko Bee or Riley Bee asks for ("Feed 45 Blueberries to your Bees.", "Feed 25
Strawberries to your Bees."): as many as are still missing, not one more. Off until it is switched on (settings:
feed_berries), as it uses them up. Blueberries were fed in the game on 2026-12-29; strawberries not yet.

    python -m bss.macro.feeding look      at your hive: opens the game's box for a berry, says what it reads, cancels

One berry is dragged out of the item menu onto a bee in the hive; the game then asks how many. The number is typed as
text and not with the number keys, which would use what lies on the hotbar should the box not have the keyboard. A 1 stands
in the box when it opens (2026-12-29), and the game corrects what is typed at once: no leading 0, never more than there are.
So first 00 is typed: the 1 has to become 10 or 100, else the box hasn't the keyboard. That is erased and the number typed.
Feed is clicked only when the box was read twice with exactly the number wanted; else Cancel.

How Natro Macro goes about it (it always types 100, behind or before that 1): nm_Feed in submacros/natro_macro.ahk, GPL-3.0,
NatroTeam/NatroMacro v1.1.2.
"""

import functools
import json
import re
import sys
from collections import namedtuple
from pathlib import Path

from bss.core.contracts import StopRequested
from bss.macro.engine import TaskFailed
from bss.macro.errands import MOST_RETRY_S, RETRY_S, _lines, close_items, open_items
from bss.macro.quests import BERRIES, _slips, feed_errand, feeds, left_to_feed
from bss.macro.tasks import note, on_pad, orient_at_hive, turn, turn_back, walk_home
from bss.tracker import inventory_counts, inventory_grid

SHORT_S = 3600        # with too few of them: until it looks again
SPOTS = ((0.5, 0.27), (0.46, 0.33), (0.54, 0.33), (0.5, 0.2), (0.5, 0.41))  # of the window, where the hive's bees are
BOX = 320, 200, 200   # pixels to each side of the window's middle, above it and below it: where the box opens
FIELD = 200, 2        # from the middle of the word Feed to the middle of the number; pixels, whatever the window's size
FIELD_SIZE = 250, 36  # inside its edges
BLUE = (34, 87, 168)  # the field's; the digits on it are white, thin and 24 high, the bar that blinks behind them is higher
DIGITS = Path(__file__).resolve().parent.parent / "data" / "feed_digits.json"
FAR, CLEAR = 0.10, 0.06  # further off than FAR it is no digit; the next one has to be CLEAR further off

Box = namedtuple("Box", "text feed cancel")


# ------------------------------------------------------------------ the game's box

def see_box(ctx):
    """The box that asks how many to feed, or None: one Feed and one Cancel, each a line of its own, near each other."""
    frame = ctx.frame()
    if frame is None:
        return None
    wide, up, down = BOX
    left, top = max(0, frame.width // 2 - wide), max(0, frame.height // 2 - up)
    area = left, top, min(2 * wide, frame.width - left), min(up + down, frame.height - top)
    for twice in (False, True):
        text, at = [], {"feed": [], "cancel": []}
        for line, words in _lines(ctx, frame, *area, twice=twice):
            for word, x, y, w, h in words:
                name = re.sub(r"[^a-z]", "", word.lower())
                if name in at:
                    at[name].append((int(x + w / 2), int(y + h / 2)))
            text.append(line)
        pairs = [(f, c) for f in at["feed"] for c in at["cancel"] if abs(f[0] - c[0]) <= 160 and abs(f[1] - c[1]) <= 110]
        if len(pairs) == 1:
            return Box(" ".join(text), *pairs[0])
    return None


def wait_for_box(ctx, seconds=2.0):
    """The box, once two looks in a row show it in the same place."""
    last, end = None, ctx.controller.clock.now() + seconds
    while True:
        box = see_box(ctx)
        if box and last and max(abs(a - b) for a, b in zip(box.feed + box.cancel, last.feed + last.cancel)) <= 4:
            return box
        last = box
        if ctx.controller.clock.now() >= end and not box:
            return None
        if ctx.controller.clock.now() >= end + 2:
            return None
        ctx.controller.wait(0.2)


def field_of(box):
    return box.feed[0] + FIELD[0], box.feed[1] + FIELD[1]


def digit_shapes(field):
    """The shape of each digit in a picture of the number field, left to right (inventory_counts._shape); None when it shows
    anything else. Windows OCR misses a single digit, and made 11 of a 1 (2026-12-29)."""
    red = field.bgra[2::4]
    if red.count(BLUE[0]) + red.count(BLUE[0] - 1) + red.count(BLUE[0] + 1) < 0.7 * len(red):
        return None
    light = [[max(0, v - BLUE[0]) * 255 // (255 - BLUE[0]) for v in red[y * field.width:(y + 1) * field.width]]
             for y in range(field.height)]
    inked = [x for x in range(field.width) if any(row[x] > 90 for row in light)]
    runs = []
    for x in inked:
        if runs and runs[-1][1] == x:
            runs[-1][1] = x + 1
        else:
            runs.append([x, x + 1])
    out = []
    for left, right in runs:
        ys = [y for y, row in enumerate(light) if any(v > 90 for v in row[left:right])]
        up, down = ys[0], ys[-1] + 1
        if down - up > 27 and right - left <= 3:
            continue  # the bar that blinks
        if not 20 <= down - up <= 27 or right - left > 22:
            return None
        out.append(inventory_counts._shape(light, left, up, right, down))
    return out


@functools.lru_cache(maxsize=1)
def _digits():
    return json.loads(DIGITS.read_text(encoding="utf-8"))


def digit_of(shape):
    """The digit with this shape, or None when it is none, or near to two."""
    def off(other):
        return sum(abs(a - b) for a, b in zip(shape[:-1], other[:-1])) / (len(shape) - 1) + abs(shape[-1] - other[-1]) / 3
    (best, digit), (second, _other) = sorted((min(map(off, shapes)), d) for d, shapes in _digits().items())[:2]
    return digit if best <= FAR and second >= best + CLEAR else None


def number_in(ctx, box):
    """The digits in the box's number field, as text; "" when they can't all be told."""
    frame, (x, y), (w, h) = ctx.frame(), field_of(box), FIELD_SIZE
    if frame is None:
        return ""
    digits = [digit_of(s) for s in digit_shapes(frame.crop(x - w // 2, y - h // 2, w, h)) or ()]
    return "" if None in digits else "".join(digits)


def close_box(ctx, tries=5):
    """Cancel until the box is gone. False: it stays."""
    gone = 0
    for _ in range(tries + 2):
        box = see_box(ctx)
        if box is None:
            gone += 1
            if gone == 2:
                ctx.state["feed_open"] = False
                return True
        else:
            gone = 0
            ctx.click(*box.cancel)
        ctx.controller.wait(0.4)
    ctx.state["feed_open"] = False  # not again and again
    note(ctx, "warn", message="feeding: the box that asks how many won't close")
    return False


def type_number(ctx, box, amount):
    """Whether the box surely holds this number now."""
    ctx.click(*field_of(box))
    ctx.controller.wait(0.3)

    def still_there():
        return see_box(ctx) is not None
    before = number_in(ctx, box)
    if not before or not ctx.type_digits("00", still_there):
        note(ctx, "warn", message="feeding: the box's number can't be read, or it is gone")
        return False
    ctx.controller.wait(0.4)
    now = number_in(ctx, box)
    if now not in (before + "0", before + "00"):  # two 0 on the hotbar do nothing: no slot has that key
        note(ctx, "warn", message="feeding: the number can't be typed", before=before, now=now)
        return False
    if not ctx.type_digits("\b" * (len(now) + 1), still_there):
        return False
    ctx.controller.wait(0.3)
    if not ctx.type_digits(str(amount), still_there):
        return False
    for _ in range(2):
        ctx.controller.wait(0.3)
        now = number_in(ctx, box)
        if int(now or -1) != amount:
            note(ctx, "warn", message=f"feeding: {amount} was typed, but the box shows {now or 'nothing readable'}")
            return False
    return True


# ------------------------------------------------------------------ the item menu

def many(food):
    """"blueberries"."""
    return food.lower().removesuffix("y") + "ies"


def is_food(name, food):
    """Whether the name beside the pointer is this berry's: none of the others is as near to it."""
    letters = re.sub(r"[^a-z]", "", (name or "").lower())
    return bool(letters) and min(_slips(n, letters) for n in (food.lower(), many(food))) <= 1


def find_food(ctx, food):
    """(its cell, the page, how many there are or None) in the open item menu, by its picture and its name; or None."""
    from bss.macro.planters import name_shown, pages
    for page in pages(ctx):
        for cell in page.cells:
            if inventory_grid.item_in(page.crop, cell) == food and is_food(name_shown(ctx, cell), food):
                read = inventory_counts.read(page.crop, cell)
                return cell, page, read[0] if read else None
    return None


def open_box(ctx, food, cell, page):
    """Drag one onto the bees until the game asks how many: the Box, or None. A drag that hits none uses nothing up."""
    from bss.macro.planters import middle_of, name_beside, name_shown, shot, unmoved
    at = middle_of(cell)
    for sx, sy in SPOTS:
        frame = ctx.frame()
        if frame is None or not is_food(name_shown(ctx, cell), food):
            return None

        def sure():
            """Asked with nothing left to wait for: in a pause the player may have scrolled the list."""
            if not is_food(name_beside(ctx, at), food) or not unmoved(page, shot(ctx)):
                return False
            ctx.state["feed_open"] = True  # or will be: should it be broken off now, errands.tidy looks
            return True
        if not ctx.drag(*at, int(frame.width * sx), int(frame.height * sy), sure):
            note(ctx, "warn", message="feeding: the item menu changed just before the drag; not dragged")
            return None
        box = wait_for_box(ctx)
        if box:
            return box
        ctx.state["feed_open"] = False
    note(ctx, "warn", message="feeding: no bee of the hive was hit")
    return None


# ------------------------------------------------------------------ all of it

def face_the_hive(ctx):
    """On the own pad, with the camera on the bees in the hive."""
    if ctx.state.get("where") != "hive":
        walk_home(ctx)
    if not on_pad(ctx):
        raise TaskFailed("feeding: not on the hive pad")
    if ctx.state.get("facing_unknown"):
        orient_at_hive(ctx)
    turn_back(ctx)
    turn(ctx, 4)
    ctx.controller.wait(0.6)


def tidy_up(ctx):
    if ctx.state.get("feed_open"):
        close_box(ctx)
    if ctx.state.get("items_open"):
        close_items(ctx)
    turn_back(ctx)


def missing(ctx, title, read):
    """(the berry, how many of it this quest still asks for), read twice alike just now; None: can't be told."""
    seen = []
    for _ in range(3):
        quest = next((q for q in read(ctx, title) or () if q.title == title), None)
        found = [o for o in quest.objectives if feeds(quest, o)] if quest else []
        if len(found) == 1:
            seen.append((found[0].food, 0 if found[0].done else left_to_feed(found[0])))
            if len(seen) > 1 and seen[-1][1] is not None and seen[-1] == seen[-2]:
                return seen[-1]
        ctx.controller.wait(0.5)
    return None


def feed(ctx, title, food, read):
    """What the quest still asks for of this berry, to a bee in the own hive. read(ctx, title) -> quests. True: the quest says
    it has it."""
    errand = feed_errand(food)

    def later(why, wait=None, **info):
        """Not again at once, and later each time: it goes home for that."""
        fails = ctx.state[f"{errand} fails"] = ctx.state.get(f"{errand} fails", 0) + 1
        ctx.errands.mark(errand, ctx.now(), wait=wait or min(MOST_RETRY_S, RETRY_S * 2 ** (fails - 1)))
        note(ctx, "fed", worked=False, message=f"feeding: {why}", **info)
        return False
    if ctx.settings.get("feed_berries") is not True:
        return later("switched off")
    ctx.errands.mark(errand, ctx.now(), wait=RETRY_S)  # first: whatever goes wrong, not again at once
    face_the_hive(ctx)
    clicked = False
    try:
        asked = missing(ctx, title, read)
        if asked is None or asked[0] != food:
            return later("how many are missing couldn't be read twice alike")
        amount = asked[1]
        if amount:
            if not open_items(ctx):
                return later("the item menu couldn't be opened")
            found = find_food(ctx, food)
            if not found:
                return later(f"no {many(food)} were found in the item menu")
            cell, page, have = found
            if have is not None and have < amount:
                return later(f"{amount} {many(food)} are asked for and you have {have}", SHORT_S)
            box = open_box(ctx, food, cell, page)
            if not box:
                return later("the game didn't ask how many")
            note(ctx, "feeding", food=food, amount=amount, have=have, text=box.text)
            if not type_number(ctx, box, amount):
                return later("the number couldn't be entered, so nothing was fed")
            ctx.click(*box.feed)  # once: a second click could feed them twice
            clicked = True
            ctx.controller.wait(1.0)
    finally:
        stopped = isinstance(sys.exc_info()[1], StopRequested)
        if not stopped:  # else no click any more; what is open is remembered
            tidy_up(ctx)
    left = missing(ctx, title, read) if clicked else (food, 0)
    if left and left[1]:
        return later(f"{amount} were fed, but the quest still asks for {left[1]}")
    if left is None:
        return later(f"{amount} were fed; the quest couldn't be read after it")
    ctx.errands.mark(errand, ctx.now(), wait=0)
    ctx.state[f"{errand} fails"] = 0
    note(ctx, "fed", worked=True, amount=amount, food=food, quest=title)
    return True


def show_box(ctx, food):
    """For "look": what it makes of the game's box. Feeds nothing."""
    face_the_hive(ctx)
    try:
        found = open_items(ctx) and find_food(ctx, food)
        note(ctx, "look", food=found and found[0], count=found and found[2])
        box = found and open_box(ctx, food, *found[:2])
        note(ctx, "look", box=box or None, number=box and number_in(ctx, box))
        if box:
            note(ctx, "look", typed=type_number(ctx, box, 45), number=number_in(ctx, box))
    finally:
        tidy_up(ctx)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m bss.macro.feeding", description="Try the feeding out; nothing is fed")
    ap.add_argument("command", choices=("look",), help="open the game's box for a berry, type a number into it, cancel")
    ap.add_argument("food", nargs="?", choices=tuple(BERRIES.values()), default="Blueberry")
    args = ap.parse_args(argv)
    from bss.macro import live, settings as macro_settings
    settings = macro_settings.load()
    settings["webhook"]["on"] = settings["bot"]["on"] = False  # a look is no news for Discord
    from bss.macro.engine import Task

    class Look(Task):
        name, priority = "look at the feeding", 5

        def __init__(self):
            self.over = False

        def ready(self, ctx):
            return not self.over

        def run(self, ctx):
            self.over = True
            show_box(ctx, args.food)
            ctx.controller.stop.set()
    ctx = live.run(settings, trial=lambda *a, **k: Look())
    print("ended:", getattr(ctx, "result", "stopped"))
    return 0


if __name__ == "__main__":
    from bss.macro.feeding import main as run_main  # one copy of this module, not two
    sys.exit(run_main())
