"""Hunts the Vicious Bee, which hides in one of six fields when it gets dark.

It waits under a small grey spike (golden: a gifted one) and comes out when somebody walks close by. The spike stays for
5 minutes, the night lasts 2:35. The bee can kill the character: that costs time and what is in the bag, nothing else.
So the bag is emptied first. Nothing of the player's is used: no item, no E, no key of the hotbar.

Which fields, how many bees each wants, the lines walked through them and the small square walked in the fight are Natro
Macro's (submacros/natro_macro.ahk, GPL-3.0, NatroTeam/NatroMacro v1.1.2: nm_locateVB, nm_killVB). The game's message
feed tells what happens: "Vicious Bee is attacking ... in the Rose Field", "Vicious Bee has been defeated". It names players;
what is kept of a line here is only what happened, the field, and whether the bee was gifted.

GatherTask looks whether it is dark, its lookout in most fields, and goes home for a hunt (HuntTask.calls_home).
HuntTask then takes one field after the other.
"""

import math
import re
import threading
import time
from collections import deque, namedtuple

from bss.macro.crab import Steps
from bss.macro.died import Died
from bss.macro.engine import Task, TaskFailed
from bss.macro.errands import TRIP_S, ready_to_leave, time_left
from bss.macro.fieldcheck import GAME_NAMES
from bss.macro.leash import MARGIN
from bss.macro.middle import walk_to_middle
from bss.macro.quests import _shape, _slips
from bss.macro.settings import field_half, field_middle, natro_field
from bss.macro.tasks import note, to_field, turn, walk_home

# The fields, the easy and near ones first: (how many bees a hive must have more than; the way through: how often there
# and back, how wide, tiles from one line to the next)
FIELDS = {"Clover": (0, (2, 22, 5.7)), "Spider": (5, (2, 21, 5.7)), "Cactus": (15, (1, 26, 5.5)),
          "Rose": (15, (2, 13, 6)), "Mountain Top": (25, (2, 17, 5.5)), "Pepper": (35, (1, 20, 7))}


# -- the night

# The picture without the quest menu, the bars and the hotbar. At night little of it is lit, and some of it is dark green:
# ground or trees. Nearly all black says nothing: it is that by day too with a wall or a tree right before the camera.
# The ground's own two greens, which Natro looks for, don't do: bubbles, planters and the bees' lights leave too little
# of them (2026-12-26: a tenth in 1 of 5 pictures at night; the macro missed the whole night).
VIEW = (0.175, 0.13, 0.94, 0.83)
LIT, SEEN = 128, 60               # the brightest of a pixel's three colours is above that, or at least that
MOST_LIT, LEAST_SEEN, GREEN = 0.25, 0.25, 0.07
# One look can be wrong: by night 4 of 5 say so, by day 1 of 4 at most. In 7,378 pictures of 100 stays in fields (11
# hours) every night was noticed by 4 of the last 5 looks, half of them within 14 seconds, and nothing else was.
LOOKS, DARK = 5, 4
LOOKS_S = 60      # older ones don't count
NIGHT_S = 300     # after the first of them it is still the same night


def night_in(frame):
    """Whether it looks dark in a field; None: can't tell. Takes 3 thousandths of a second."""
    step = max(1, frame.width // 160)
    x0, y0, x1, y1 = (int(of * share) for of, share in zip((frame.width, frame.height) * 2, VIEW))
    lit = seen = green = every = 0
    for y in range(y0, y1, step):
        row = frame.bgra[4 * (y * frame.width + x0):4 * (y * frame.width + x1)]
        for b, g, r in zip(row[::4 * step], row[1::4 * step], row[2::4 * step]):
            every += 1
            if b > LIT or g > LIT or r > LIT:
                lit += 1
            elif b >= SEEN or g >= SEEN or r >= SEEN:
                seen += 1
            if 45 <= g <= 85 and r < 45 and b < 60 and g > r + 20:
                green += 1
    if lit + seen < LEAST_SEEN * every or not every:
        return None
    return lit <= MOST_LIT * every and green >= GREEN * every


# -- what the feed says

Heard = namedtuple("Heard", "kind field gifted")  # attacking | defeated | left | own (the player's own line)
_BEE = re.compile("(g.?l?f?ted)?v.?c.?o.?.?sb[eco]{2}")  # "vlclousbee", as quests._shape has it, with letters lost
_PLACES = {_shape(f"in the {name}"): field for name, field in GAME_NAMES.items() if field in FIELDS}
NAMES = 90  # letters after "attacking" in which the field is named: a player's two names can stand between them


def heard(lines):
    """[Heard] in the feed's lines, from the top down. A message can go on in the next line, and lines come twice (see
    feed_lines)."""
    text, out = "".join(_shape(line) for line in lines), []
    bees = list(_BEE.finditer(text))
    for bee, after in zip(bees, [*bees[1:], None]):
        said, gifted = text[bee.end():after.start() if after else None], bool(bee[1])
        if _slips("lsattacklng", said[:11]) <= 3:
            slips, field = min((_slips(place, said[:NAMES], anywhere=True), field) for place, field in _PLACES.items())
            if slips <= 2:  # else its second line isn't read yet; the next look may have it
                out.append(Heard("attacking", field, gifted))
        elif _slips("hasbeendefeated", said[:15]) <= 4:
            out.append(Heard("defeated", None, gifted))
        elif re.match("(has)?left", said):  # not seen yet: by the wiki
            out.append(Heard("left", None, gifted))
        elif _slips("defeated", text[:bee.start()][-8:]) <= 1:  # not seen yet: as the other mobs have it
            out.append(Heard("own", None, gifted))
    return out


class News(Exception):
    """The feed said something about the bee that ends the search: see ViciousWatch.over and .where."""


class ViciousWatch:
    """Reads the feed during a hunt. make_read() gives read() -> its lines, or None; both are called on the watch's
    thread, once a second, as a message can be gone after 4. check() is for the controller (Controller.interrupt): it
    counts the character's steps in the field, and raises News once when the search there is over. paused(): the run is,
    and nothing is read."""

    EVERY = 1.0

    def __init__(self, make_read, paused=lambda: False):
        self.make_read, self.paused = make_read, paused
        self.on = False
        self.steps = self.searching = None  # crab.Steps while it is in a field; the field, while it looks for the bee
        self._quit, self._thread = threading.Event(), None
        self.forget()

    def forget(self):
        self.where = self.over = None  # the field the bee attacks somebody in; "defeated" or "left"
        self.gifted = self.own = False

    # -- main thread
    def begin(self):
        """A hunt begins."""
        self.forget()
        self.on = True

    def search(self, field, steps):
        self.steps, self.searching = steps, field

    def leave(self):
        self.steps = self.searching = None

    def end(self):
        self.on = False
        self.leave()

    def check(self):
        if not self.steps:
            return
        self.steps.tick()
        if self.searching and (self.over or self.where):
            self.searching = None
            raise News("the feed told of the Vicious Bee")

    # -- its thread
    def hear(self, lines):
        if not self.on:
            return
        for what in heard(lines or ()):
            self.gifted = self.gifted or what.gifted
            if what.kind == "attacking":
                self.where = what.field
            else:
                self.own = self.own or what.kind == "own"
                self.over = "defeated" if what.kind == "own" else what.kind

    def _loop(self):
        read = None
        while not self._quit.wait(self.EVERY):
            if not self.on or self.paused():
                continue
            try:
                read = read or self.make_read()
                self.hear(read())
            except Exception:  # a failed look heard nothing
                pass

    def __enter__(self):
        self._thread = threading.Thread(target=self._loop, name="vicious watch", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._quit.set()
        self._thread.join(2)
        return False


# -- the ways walked in a field, on its arrival view, from where the way in ends

def edges(field, inside=MARGIN):
    (x, y), (wide, long) = field_middle(field), field_half(field)
    return x - wide + inside, y - long + inside, x + wide - inside, y + long - inside


def search_way(field):
    """The corners of the way through a field. Natro's begins so far from where its way in ends that in Spider and
    Cactus it leaves the field. Here it goes round the field's middle, and is narrower where the field is."""
    rounds, wide, apart = FIELDS[field][1]
    x0, y0, x1, y1 = edges(field)
    x, y = field_middle(field)
    wide, apart = min(wide, x1 - x0), min(apart, (y1 - y0) / (2 * rounds))
    left, right, top = x - wide / 2, x + wide / 2, y + rounds * apart
    way = [(right, 0.0)]  # to the side first, then ahead: along the first line
    for line in range(2 * rounds + 1):
        way += [(at, top - line * apart) for at in ((left, right) if line % 2 else (right, left))]
    return way


# -- the hunt

class HuntTask(Task):
    """At night: through the fields one after the other, from the hive and back each time, until the bee is found, and
    the fight with it. ways: {field: the route there} of the fields to look in.

    quest: whether a quest that counts asks for Vicious Bees (live.make_tasks keeps that up to date). Then it goes every
    night, but after VAIN hunts in a row that brought nothing only every VAIN_S. Without one, every_s after the last."""

    name = "vicious bee"
    priority = 6  # after the honey is made, before the dispensers: the bee doesn't wait
    rest_s = 600
    # Seconds after it got dark (NIGHT_S is how long the spike stays)
    CALL_S = 80    # until then a stay in a field ends for it: the way home and making honey take up to 150 more
    START_S = 240  # until then a hunt begins, and until NIGHT_S it goes into another field
    HUNT_S = 360   # before the run's end none begins any more
    VAIN, VAIN_S = 3, 1800
    FIGHT_S = 240
    SIDE, STOP_S = 4.0, 1.0  # the square walked in the fight, and the stop at each of its corners
    NEAR = 2.0     # tiles from the edge where that square turns round
    OWN_S = 2      # the player's own line comes after the bee's
    LISTEN_S = 1.5  # after a search: the message about a bee beside the last steps may still be on its way

    def __init__(self, ways, every_minutes=60, during_quests=False):
        self.ways, self.every_s, self.during_quests = ways, every_minutes * 60, during_quests
        self.quest = False
        self.night = None      # since when it is dark
        self.looks = deque(maxlen=LOOKS)  # (when, whether it looked dark)
        self.hunted = False    # in this night
        self.called = None     # since when it was dark when a stay ended for a hunt that hasn't begun
        self.until = None      # the end of the fight at the latest
        self.done_at, self.vain = None, 0
        self.last = None       # the field searched last
        self.moon = None       # moon(ctx): whether the Night Memory Match wants a night nobody hunts in (memory.py)

    def time_passed(self, seconds):
        for name in ("night", "done_at", "until"):
            if getattr(self, name) is not None:
                setattr(self, name, getattr(self, name) - seconds)
        self.looks = deque(((when - seconds, dark) for when, dark in self.looks), LOOKS)
        self.called = None  # a hunt that now comes too late does so because of the player

    def other_server(self):
        """After a disconnect: there it need not be night."""
        self.night = self.called = None
        self.looks.clear()
        self.hunted = False

    # -- when
    def saw(self, ctx, when, dark):
        """A look at that time said whether it is dark. It takes DARK of the last LOOKS that could tell."""
        if dark is None or self.looks and when == self.looks[-1][0]:
            return
        self.looks.append((when, dark))
        since = [t for t, was in self.looks if was and when - t <= LOOKS_S]
        if len(since) >= DARK and (self.night is None or when - self.night >= NIGHT_S):
            self.night, self.hunted = since[0], False
            note(ctx, "night", message="it got dark")

    def look(self, ctx):
        """Without a lookout, between two rounds."""
        frame = ctx.frame()
        if frame is not None:
            self.saw(ctx, ctx.controller.clock.now(), night_in(frame))

    def due(self, ctx, within=START_S, spare=0):
        now = ctx.controller.clock.now()
        if self.called is not None and now - self.called > self.START_S:  # it came home too late: as good as vain
            self.called, self.done_at = None, now
            self.vain += 1
        if self.night is None or self.hunted or now - self.night > within or time_left(ctx) <= self.HUNT_S + spare:
            return False
        wait = self.every_s if not self.quest else self.VAIN_S if self.vain >= self.VAIN else 0
        return self.done_at is None or now - self.done_at >= wait

    def calls_home(self, ctx, for_quest=False):
        """Whether it ends a stay in a field. for_quest: that is one for a quest, which come first; another quest's
        Vicious Bees are as good a reason to be out."""
        if not (self.quest or self.during_quests or not for_quest) or not self.due(ctx, self.CALL_S, TRIP_S):
            return bool(self.moon and not for_quest and not self.due(ctx) and self.moon(ctx))
        self.called = self.night
        return True

    def ready(self, ctx):
        state = ctx.state
        return state.get("where") == "hive" and not (state.get("need_convert") or state.get("needs_you")
                                                     or state.get("facing_unknown")) and self.due(ctx)

    # -- where
    def order(self):
        """The fields, beginning after the one searched last."""
        fields = [f for f in FIELDS if f in self.ways]
        at = fields.index(self.last) + 1 if self.last in fields else 0
        return fields[at:] + fields[:at]

    def run(self, ctx):
        clock, watch = ctx.controller.clock, ctx.vicious
        began, todo = clock.now(), self.order()
        field = result = None
        self.fought, searched, died, again = False, 0, False, False
        self.hunted, self.called = True, None  # whatever comes: not again tonight
        self.vain += 1  # until it is known better: also when it breaks off with an error
        watch.begin()

        def tell(result):
            note(ctx, "vicious", result=result, field=field, searched=searched, seconds=round(clock.now() - began),
                 gifted=watch.gifted, own_line=watch.own)
        try:
            ready_to_leave(ctx)  # a death costs what is in the bag
            while clock.now() - self.night < NIGHT_S and not watch.over:
                if watch.where and watch.where not in todo:  # heard on the way home, or somebody else woke it since
                    if self.fought or again or watch.where not in self.ways:
                        break
                    again, todo = True, [watch.where, *todo]
                if not todo:
                    break
                field = watch.where or todo[0]
                todo.remove(field)
                searched += 1
                note(ctx, "hunt", field=field, attempt=searched)
                ctx.state["need_convert"] = True  # the tool collects pollen on the way
                self.last = field  # first: with a way that fails, the next hunt begins after it
                result = self.visit(ctx, field)
                if result == "died" and self.fought and not died:  # once more: it may still be there
                    died, todo = True, [field, *todo]
                elif result not in ("nothing", "elsewhere"):
                    break
        except BaseException:  # stopped or disconnected on the way home: a bee that is defeated counts all the same
            if self.outcome(watch, None) == "defeated":
                self.vain = 0
                tell("defeated")
            raise
        else:
            result = self.outcome(watch, result)
            if result == "defeated":
                self.vain = 0
            tell(result)
        finally:
            watch.end()
            self.done_at, self.until = clock.now(), None

    def outcome(self, watch, result):
        """What came of it: defeated | left | taken (by others) | elsewhere | died | timeout | nothing."""
        if watch.over:
            return watch.over if self.fought else "taken"
        return "elsewhere" if watch.where and not self.fought else result or "nothing"

    # -- in a field
    def visit(self, ctx, field):
        """There, the search and perhaps the fight, and home."""
        try:
            result = self.out(ctx, field)
        except Died:  # walk_home knows
            result = "died"
        self.connected(ctx)  # else the whole way home would be tried against Roblox's message
        walk_home(ctx)
        return result

    @staticmethod
    def connected(ctx):
        if ctx.detect("disconnected") is True:
            raise TaskFailed("disconnected")

    def out(self, ctx, field):
        c, state, watch, view = ctx.controller, ctx.state, ctx.vicious, natro_field(field)[0]
        state["where"] = "arriving"
        to_field(ctx, self.ways[field], field)
        state.update(where="field", field_here=field)
        turn(ctx, view)
        result = "nothing"
        try:
            known = watch.where == field
            steps = Steps(c, ctx.walker.speed_fn, view, state.get("turned", 0))
            watch.search(None if known else field, steps)
            ctx.walker.late = steps.late
            try:
                self.find_middle(ctx, field)
                if known:
                    raise News()
                self.swing(ctx)
                for corner in search_way(field):
                    self.go(ctx, corner)
                self.go(ctx, (0.0, 0.0))
                c.wait(self.LISTEN_S)
            except News:
                if watch.over or watch.where != field:
                    result = self.outcome(watch, None)
                else:
                    result = self.fight(ctx, field, known)
            c.up("lmb")
            watch.searching = None  # what is heard from here on is for the next trip
            self.look_round(ctx, field)
            self.go(ctx, (0.0, 0.0))  # where the way home begins
        finally:
            c.up("lmb")
            watch.leave()
            ctx.walker.late = None
        ctx.walker.zoom_out()  # something behind the camera may have pushed it closer
        return result

    @staticmethod
    def look_round(ctx, field, counted=None, again=False, before=None):
        """Where in the field the character stands, by the pictures (middle.FieldSight.look). When that is sure, the steps
        go on from there. Nothing that is heard meanwhile breaks it off: the camera would stay turned."""
        sight, watch, middle = getattr(ctx, "field_sight", None), ctx.vicious, field_middle(field)
        if not sight:
            return None

        def turn_and_wait(presses):
            turn(ctx, presses)
            ctx.walker.zoom_out()
            ctx.controller.wait(0.3)
        searching, watch.searching = watch.searching, None
        try:
            found = sight.look(field, turn_and_wait, 0, counted or tuple(m - p for m, p in zip(middle, watch.steps.place)),
                               again, before)
        finally:
            watch.searching = searching
        if found and found.sure:
            watch.steps.place = tuple(m - f for m, f in zip(middle, found.middle))
        return found

    def find_middle(self, ctx, field):
        """To the field's middle, as when it gathers there. (2026-12-26, Cactus: the way in ended 9 tiles further on than
        it should, so half of the search went past the field, and the way home ended in the Ticket Shop.)"""
        if not getattr(ctx, "field_sight", None):
            return
        steps, middle = ctx.vicious.steps, field_middle(field)

        def step(right, ahead):
            self.go(ctx, (steps.place[0] + right, steps.place[1] + ahead))
            ctx.controller.wait(0.3)
        off, _looks, why = walk_to_middle(lambda *a: self.look_round(ctx, field, *a), step,
                                          tuple(m - p for m, p in zip(middle, steps.place)))
        steps.place = middle
        note(ctx, "middle", field=field, was_off=off, **({"unsure": why} if why else {}))

    @staticmethod
    def swing(ctx):
        if getattr(ctx, "aim_mouse", None):
            ctx.aim_mouse()
        ctx.controller.down("lmb")

    @staticmethod
    def go(ctx, goal):
        """Walk to a place in the field, to the side first."""
        for axis, ahead, back in ((0, "d", "a"), (1, "w", "s")):
            tiles = goal[axis] - ctx.vicious.steps.place[axis]
            if abs(tiles) >= 0.25:
                ctx.walker.walk(abs(tiles), ahead if tiles > 0 else back)

    def fight(self, ctx, field, known):
        """Small steps, so that the spikes that come up under the character miss it, until the feed says it is over.
        known: the bee was heard of before the character came here, so it isn't beside it: to the field's middle."""
        c, watch = ctx.controller, ctx.vicious
        self.fought = True
        note(ctx, "found", field=field)
        self.swing(ctx)  # News let go of it
        middle = field_middle(field)
        if known:
            self.go(ctx, middle)
        low, high = (edges(field, self.NEAR)[i:i + 2] for i in (0, 2))
        self.until = c.clock.now() + self.FIGHT_S  # sooner after a pause (time_passed): the bee doesn't wait
        while not watch.over and c.clock.now() < self.until:
            self.connected(ctx)
            for axis, way in ((1, 1), (0, 1), (1, -1), (0, -1)):  # ahead, right, back, left
                place = list(watch.steps.place)
                to = place[axis] + way * self.SIDE
                if not low[axis] <= to <= high[axis]:
                    to = place[axis] + math.copysign(self.SIDE, middle[axis] - place[axis])
                place[axis] = to
                self.go(ctx, place)
                c.wait(self.STOP_S)
                if watch.over:
                    break
        if not watch.over:
            return "timeout"
        if watch.over == "defeated":
            c.wait(self.OWN_S)
        return watch.over
