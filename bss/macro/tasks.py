"""The macro's tasks: gather in a field, convert at the hive, and the recover step.

A task only talks to ctx: ctx.controller (keys and time), ctx.walker, ctx.runner (route files),
ctx.detect (screen questions), ctx.state (shared notes such as where the player is) and ctx.log.
"""

import copy
import math
import re
from dataclasses import replace

from bss.core.contracts import BrokenOff, StopRequested
from bss.macro import onward, pinned
from bss.macro.ahk import AhkPattern, Hands, LeaveRound
from bss.macro.course import Course
from bss.macro.petals import Petals
from bss.macro import dodge, snail
from bss.macro.crab import FIELD as CRABS_FIELD, JUMP, WAY_HOME, Crab, Steps, left_alone, way_out
from bss.macro.died import Died, expected, has_died
from bss.macro.engine import Task, TaskFailed, last_ways, let_go
from bss.macro.leash import CUT_MOST, MARGIN, OFF_MOST, Leash, LeashedHands, Paced, WalkingHands, fit, round_about
from bss.macro.middle import beside, walk_to_middle
from bss.macro.movement import Directions
from bss.macro.patterns import bounding_box, fits_field, get_pattern, run_pattern
from bss.macro.quests import ANY_MOB, UNSURE, Quest, handed_in, held_back, in_words, load_data, of_beesmas, stay_wish
from bss.macro.routes import RouteError, RouteFailed
from bss.macro.sprinkler import LOST_S, Track, spin
from bss.macro.sprinkler_types import HOLD_LEAST_S, SEEN, STEPS, TRIES, Jump, group, middle_for


AT_HIVE = "back at the hive"  # why a round is broken off, see GatherTask.told
HOP = "another server was asked for"  # it ends a stay as well: hop.py
NIGHT = "it got dark"  # and a stay, see GatherTask.dark
AMULET = "a new amulet is offered"  # and a choice that only the player can make now: amulet_settled
BALLOON_AGAIN_S = 2700  # the Balloon Blessing runs out after about an hour: home for one after 45 minutes
BALLOON_REST_S = 2400   # and no stay for one sooner than 40 minutes after the last, whatever else goes home
BLESSING_OLD_S = 9000   # the last blessing so long ago (2.5 hours): then the balloon comes before a finished quest
# With the camera straight above (GatherTask.tend_camera): so long without the sprinkler and it goes level, as something
# hangs over the picture (the trees in Pine Tree). It stays so for LEVEL_S, twice as long each time that comes soon again
BLIND_S, LEVEL_S, LEVEL_MOST = 25, 180, 900
# Without a sprinkler that can be seen (GatherTask.landmark) the picture of the field says where the character stands: so
# often, in seconds, and believed no further than so many tiles from the count of steps. See look_where
FIELD_S, FIELD_OFF = 180, 10.0


def note(ctx, event, **info):
    if getattr(ctx, "log", None):
        ctx.log(event, **info)


# For a pattern that can't be made to go round the sprinkler: sweeps 9 wide and 1.5 apart, there and back
SWEEPS = """nm_Walk(4.5, FwdKey, LeftKey)
loop 3 {
nm_Walk(9, RightKey)
nm_Walk(1.5, BackKey)
nm_Walk(9, LeftKey)
nm_Walk(1.5, BackKey)
}
loop 3 {
nm_Walk(9, RightKey)
nm_Walk(1.5, FwdKey)
nm_Walk(9, LeftKey)
nm_Walk(1.5, FwdKey)
}
nm_Walk(4.5, BackKey, RightKey)"""


STAND_S = 10.0  # a round of the built-in pattern that only stands
FULL_BAG = 99  # percent; of what the bag holds, which goes on filling past it for a moment
RESET_BAG = 20  # percent: with so much in it honey is made before a trip that ends in a reset, which empties the bag
NO_FIELD = "no field seen"  # what middle.py says when no picture shows enough of one


class GatherTask(Task):
    """Travel to a field, place the sprinkler, run pattern cycles until the bag is full or time is up,
    then walk back (walk_home: never a reset unless lost).

    The sprinkler goes in the middle of the field when its size is known (settings: sprinkler_middle), and the rounds
    go round it, on a leash that ends at the field's edges, see leash.py. Else it goes in the middle of the pattern's
    area, which starts where the route lands: walk there, tap the sprinkler's hotbar key, walk back. With click
    on, the left mouse button is held while the pattern runs so the tool collects pollen too; it is let
    go between cycles and on any stop (ctx.aim_mouse, when set, first puts the pointer somewhere safe).

    watch (quests.QuestWatch): the quest menu stays open while it gathers, and is looked at every few seconds. Once
    the objective is done it leaves, in the middle of a round if need be. The menu is opened and closed only with
    nothing held, and is closed before the walk home.

    ctx.lookout (lookout.Lookout), when there is one and the field's size is known, does the looking while the character
    walks: it stops neither for a look at the sprinkler nor at the end of a round. Without one it stands still for that.

    overhead: then the camera also looks straight down during the rounds, and with tokens ({"hive": ..., "wish": ...,
    "buffs": ..., "coconuts": ...}, see course.Course) those seen from there are walked to first. All else is looked at
    with the camera level.
    """

    priority = 1
    rest_s = 600   # left out for good, it stood on the pad for the rest of the night after half an hour of trouble
    CENTRED = 8.0  # tiles; see natro_start
    LITTLE_S = 6   # with the tool alone, for a little pollen (QuestWatch.little); the sprinkler and all takes 20
    SAY_S = 60     # between two lines in the log about how far the objective is
    pollen = True      # whether this stay is for pollen: not for fruits, mobs, petals, tokens or what a planter dropped
    for_quest = False  # whether this stay is for a quest (QuestTask says so)
    left_for = None    # why the last stay ended
    placed = False     # whether the picture was sure of the field it stands in (find_middle)
    unseen = False     # whether it showed no field at all. Not enough to say that it isn't one: 28 of 29 times it was
    stayed = None      # and how many seconds it was in the field, without the ways
    ASTRAY_S = 12  # seconds the feed has to name only other fields: near an edge it does so for a moment
    above, course = False, None  # whether the camera is straight above; what is known of the tokens, during a stay
    hopped = False     # whether it came from the field beside it
    goes_on = False    # state["full_only"]: whether a stay for a quest goes on past its time while it brings something
    ON_S = 1800        # but not for longer than that: then another look at all the quests
    still_best = None  # still_best(ctx): whether that would be the next stay as well; else it doesn't go on
    may_go_on = None   # may_go_on(ctx, why it left, bag): whether it stays in the field for now, instead of the way home
    out = None         # {"bag": ...} when it did: it stands where that way begins, and nobody has gone home yet
    REACH = 6.0    # tiles a round should have on every side; closer to the edge it goes round a point further in

    def __init__(self, field, route_to, route_back=None, pattern="snake", size="M", reps=3,
                 until_pct=95, max_minutes=15, sprinkler_key="1", invert_fb=False, invert_lr=False,
                 field_info=None, click=True, home_min_pct=25, realign_route=None, realign_minutes=1,
                 setup=None, ahk=None, view=0, spot=(0.0, 0.0), leave_from=(0.0, 0.0), check=None, check_minutes=3, stay=None,
                 half=None, watch=None, middle=(0.0, 0.0), centre=False, overhead=False, tokens=None,
                 sprinkler_type=SEEN):
        self.field = field
        self.overhead, self.tokens = overhead, tokens
        self.above_from, self.level_s = 0.0, LEVEL_S  # since when it is above, or when it may be; see tend_camera
        self.watch, self.menu_open = watch, False
        self.lookout = None
        self.feed_at = self.bag_at = self.honey_at = self.other_since = None  # what the lookout read last, see told
        self.full, self.zoomed_at = 0, 0.0
        self.said, self.say_next = None, 0.0  # the progress last logged, and when the next may be
        # An imported pattern (ahk) runs the way Natro runs it: turn the camera to how Natro arrives (view,
        # presses to the right), walk to the sprinkler spot (tiles right and forward in that view), place
        # the sprinkler, turn by the setup's own camera turns, then repeat the pattern from there.
        # leave_from: the setup's own spot seen from `spot` (which may be moved in from the field's edge), in
        # the view the pattern runs in. Natro's ways home count on starting there.
        self.setup, self.ahk, self.view, self.spot, self.leave_from = setup, ahk, view, spot, leave_from
        # half: half the field's width and length on the arrival view. Known, no step leaves the field.
        # middle: the field's own middle, seen from where the path ends (a built-in pattern: in our way of facing).
        # centre: an imported pattern is walked so that on average it is at the sprinkler, wall or no wall.
        self.half, self.leash = half, None
        self.field_middle, self.centre = middle, centre
        self.aside = (0.0, 0.0)  # from the sprinkler to what the rounds of a built-in pattern go round
        self.track, self.moved, self.refused = None, (0.0, 0.0), []
        self.stands = (0.0, 0.0)
        self.first = (0.0, 0.0)  # of several sprinklers the first one, seen from the middle of them all
        self.looked_at = 0.0     # when the field was last looked at for the place, see look_where
        self.next_search, self.search_wait = 0.0, 60
        self.silent, self.last_bag = 0, None  # rounds in a row without a sign of this field; the bag after the last
        self.arrived, self.home = False, (0.0, 0.0)
        self.early = False  # the quest is watched already, before the first round
        self.steps = None  # crab.Steps, while the Coconut Crab may come
        self.put, self.dodging = None, False  # where the sprinkler's key was pressed, as Steps counts; see beside_crab
        self.snails = None  # snail.SnailWatch, in the Stump Snail's field
        self.beside_snail = self.laid_for = False  # whether the leash counts on it being there, and the rounds do
        self.elsewhere = 0  # rounds in a row the feed named only other fields
        # check(ctx), every check_minutes: a reason to leave the field (a quest objective is done), or None
        self.check, self.check_s = check, check_minutes * 60
        # stay: with a near-empty bag, go on gathering here after max_minutes (one field for the whole run).
        # False: its time is its time (fields in turn, a quest); then home and on to the next thing.
        self.stay = check is None if stay is None else stay
        # Every move is a timed key hold, so small errors add up and the pattern drifts off the field
        # (2026-12-21: off Sunflower after about 15 minutes). Every realign_minutes the character lines up
        # on its own sprinkler (ctx.sprinkler, see sprinkler.py; any field), or when that can't be seen, on
        # the field's fences (realign_route, where there is one), and is back at the pattern's start.
        self.realign_route, self.realign_s = realign_route, realign_minutes * 60
        self.home_min_pct = home_min_pct  # at the time limit, a bag below this stays out gathering
        self.name = f"gather {field}"
        self.route_to, self.route_back = route_to, route_back
        self.moves = get_pattern("stationary" if ahk else pattern, size, reps)
        self.pattern, self.size, self.reps = pattern, size, reps
        self.until_pct, self.max_s = until_pct, max_minutes * 60
        self.sprinkler_key = None if sprinkler_type == "none" else sprinkler_key
        self.sprinkler_type = sprinkler_type  # see sprinkler_types.py
        self.directions = Directions(invert_fb, invert_lr)
        self.field_info = field_info or {}
        self.click = click
        x0, y0, x1, y1 = bounding_box(self.moves)
        self.middle = ((x0 + x1) / 2, (y0 + y1) / 2)  # tiles from the pattern's start
        if not ahk and self.half is None and self.field_info.get("length") and self.field_info.get("width"):
            self.half = self.field_info["width"] / 2, self.field_info["length"] / 2

    def ready(self, ctx):
        return not ctx.state.get("need_convert")

    def check_fits(self):
        """None if the field size is unmeasured, else whether one pattern cycle stays inside it."""
        length, width = self.field_info.get("length"), self.field_info.get("width")
        if not length or not width:
            return None
        return fits_field(self.moves, length, width, offset=(-self.middle[0] / width, -self.middle[1] / length))

    def run(self, ctx):
        fits = self.check_fits()
        if fits is False and self.field_info.get("estimated"):  # maybe it does fit; the leash keeps it in
            note(ctx, "warn", task=self.name, message=f"{self.pattern} is about as big as the field; steps past its "
                                                      "edge are left out")
        elif fits is False:
            raise TaskFailed(f"{self.pattern} doesn't fit inside {self.field}; use a smaller size")
        if fits is None and not self.ahk:
            note(ctx, "warn", task=self.name, message="field size unmeasured; pattern not checked against it")
        if ctx.state.get("facing_unknown"):  # the way home before this failed too: the route would be walked blind
            walk_home(ctx)
        ctx.state["where"] = "arriving"  # the route's last step confirms arrival (bag starts filling)
        self.arrived, self.out, self.placed = False, None, False
        self.track = self.leash = None  # of the last visit
        self.come(ctx)
        ctx.state["where"] = "field"
        ctx.state["field_here"] = self.field
        self.watch_for_crab(ctx)
        try:
            while True:
                try:
                    self.gather(ctx)
                    break
                except Crab:
                    if not self.beside_crab(ctx):
                        break
        finally:
            self.watch_no_more(ctx)
            self.stop_looking(ctx)

    def come(self, ctx):
        """The way there: from the hive, or from the field that the last stay was in (QuestTask.go_on)."""
        way = ctx.state.pop("way_on", None)
        self.hopped = way.get("from", self.field) if way and way["to"] == self.field else None  # the field it came from
        if way and not self.hopped:
            walk_home(ctx)
        if not self.hopped:
            to_field(ctx, self.route_to, self.field)
        elif way["by"]:
            ctx.state["field_here"] = None  # until it is seen to be there
            turn_back(ctx)
            onward.walk(ctx, way["by"], way["start"])
            middle = spin(way["ends"], -self.view) if self.ahk else way["ends"]
            if self.ahk:
                self.spot = tuple(s - m + new for s, m, new in zip(self.spot, self.field_middle, middle))
            self.field_middle = middle

    def gather(self, ctx):
        """The stay in the field, and the way home."""
        clock = ctx.controller.clock
        self.set_up(ctx)
        if self.over_already():
            self.left_for, self.stayed, bag = self.watch.done, 0.0, read_bag(ctx)
            self.arrived = True
            note(ctx, "gathered", task=self.name, cycles=0, reason=self.left_for, bag=bag, seconds=0.0)
            self.close_menu(ctx)
            self.go_home(ctx, bag)
            return
        start = clock.now()
        try:
            self.look_out(ctx)
            self.open_menu(ctx)
            cycles, reason, bag = self.rounds(ctx)
            self.left_for, self.stayed = reason, clock.now() - start
            note(ctx, "gathered", task=self.name, cycles=cycles, reason=reason, bag=bag,
                 seconds=round(clock.now() - start, 1))
            self.close_menu(ctx)
            if reason != AMULET and not self.amulet_settled(ctx):  # it was beaten in the last round
                reason = AMULET
            self.look_level(ctx, "leaving")
        except StopRequested:  # stopped, or Roblox isn't in front: no click any more, the menu stays as it is
            self.leave_menu(ctx)
            raise
        except Crab:  # first away from it, see flee
            raise
        except Exception as e:
            self.level_after(ctx, e)
            self.clear_menu(ctx)
            raise
        self.stop_looking(ctx)
        if reason == AMULET:  # stays here with it, and the run ends (live.py, pick)
            turn_back(ctx)
            return
        if reason == "bag full":
            ctx.state["bag_full"] = True  # the tool may make some honey of it on the way home
        if reason == "run time" and bag is not None and bag < self.worth_going(ctx):
            note(ctx, "home", how="stayed in the field", bag=bag, why="run over, bag nearly empty")
            turn_back(ctx)
            return
        self.go_home(ctx, bag)

    def set_up(self, ctx):
        """From the end of the way there to the start of the first round. A quest that is pinned is watched all the while:
        a little pollen is there before the sprinkler is (2026-12-31: 90,000, and it gathered 20 s more)."""
        self.early = bool(self.watch and hasattr(self.watch, "begin") and self.watch.begin())
        try:
            if self.ahk:
                self.natro_start(ctx)
            elif self.half:
                self.built_in_start(ctx)
            elif self.sprinkler_key:
                self.place_sprinkler(ctx)
        except StopRequested:
            self.leave_menu(ctx)
            raise
        except Crab:  # see flee
            raise
        except Exception:
            if self.early:
                self.watch.close()
            raise

    def over_already(self):
        return bool(self.early and self.watch.done)

    def nothing_to_stay_for(self, ctx, x, y):
        """In the field's middle, before the sprinkler: whether what it came for is there, given a few seconds with the
        tool when that may do. Then it has walked to where the way home begins, x and y from here."""
        if not self.early or not self.placed:  # not sure where it stands: the sprinkler will help
            return False
        c = ctx.controller
        if not self.watch.done and self.watch.little:
            until = c.clock.now() + self.LITTLE_S
            if self.click:
                if getattr(ctx, "aim_mouse", None):
                    ctx.aim_mouse()
                c.down("lmb")
            try:
                while not self.watch.done and c.clock.now() < until:
                    c.wait(0.25)
            finally:
                if self.click:
                    c.up("lmb")
        if not self.watch.done:
            return False
        self.step(ctx, x, y)
        return True

    def progress(self):
        """(have, of) of the quest's objective as the watch read it last, or None."""
        read = self.watch.progress if self.watch else None
        return read if read and None not in read else None

    def worth_going(self, ctx):
        """How full the bag has to be for a way home only for it."""
        return self.until_pct if ctx.state.get("full_only") else self.home_min_pct

    # -- the Coconut Crab (crab.py)
    def watch_for_crab(self, ctx):
        """From the end of the way into its field until the way home begins. In any other field nothing is done here."""
        crabs = getattr(ctx, "crabs", None)
        if crabs and self.field == CRABS_FIELD:
            self.steps = Steps(ctx.controller, ctx.walker.speed_fn, self.view, ctx.state.get("turned", 0), self.counted)
            self.put = None
            crabs.begin(self.steps, self.can_dodge(ctx))
        snails = getattr(ctx, "snails", None)
        if snails and self.field == snail.FIELD:
            self.snails, self.beside_snail, self.laid_for = snails, False, False
            snails.begin(lambda: self.above)
            if hasattr(ctx, "sprinkler"):
                ctx.sprinkler.rims = lambda: snails.there

    # -- the Coconut Crab (crab.py, dodge.py)
    def can_dodge(self, ctx):
        """Whether it sees enough from above to stay beside the crab: the discs, the tokens and the sprinkler, which says
        where in the field it is. Petals are no reason to: they'd lead it anywhere."""
        return bool(self.overhead and self.tokens and "petals" not in self.tokens and self.half and self.landmark(ctx)
                    and getattr(ctx, "lookout", None))

    def beside_crab(self, ctx):
        """The crab has come, wherever in the stay that was: on beside it, or out of the field. True when it is gone and
        the stay can begin anew, from where the way in ends; else the character has gone home."""
        crabs, clock = ctx.crabs, ctx.controller.clock
        if not crabs.stays:
            self.flee(ctx)
            return False
        crabs.beside, began = True, clock.now()
        try:
            hands, why = self.dodge(ctx)
        except StopRequested:
            self.leave_menu(ctx)
            raise
        except Died:
            crabs.leave("the character died")
            raise
        finally:
            self.dodging, ctx.sprinkler.dangers, ctx.sprinkler.rims = False, False, None
        note(ctx, "crab_stay", reason=why, seconds=round(clock.now() - began, 1), **hands.report())
        if why == dodge.GONE:
            hands.go(lambda: self.leash.from_sprinkler((0.0, 0.0)), dodge.CLOSE)
            hands.press(())
            self.look_level(ctx, why)
            self.stop_looking(ctx)
            turn_back(ctx)
            ctx.controller.wait(0.2)
            self.track = self.leash = None
            self.steps.place = (0.0, 0.0)
            crabs.begin(self.steps, True)
            return True
        self.arrived = True
        if why in (dodge.HARMED, dodge.BLIND):
            crabs.leave(why)
        else:
            self.left_for, self.stayed, bag = why, clock.now() - began, self.bag_now(ctx)
            note(ctx, "gathered", task=self.name, cycles=0, reason=why, bag=bag, seconds=round(self.stayed, 1))
            if why == "bag full":
                ctx.state["bag_full"] = True
        self.flee(ctx)
        return False

    def dodge(self, ctx):
        """Collects tokens beside the crab until there is a reason not to: (the hands that did, the reason)."""
        c, steps, view = ctx.controller, self.steps, self.view
        at = self.put
        if self.leash:  # a built-in pattern's is in our own way of facing
            at = self.leash.at if self.ahk else spin(self.leash.at, -view)
        ctx.state["turned"] = steps.turned % 8  # a turn may have been broken off half way
        turn(ctx, view - ctx.state["turned"])
        if at is None:
            at = self.put = steps.place
            c.tap(self.sprinkler_key, 0.05)
            note(ctx, "sprinkler", key=self.sprinkler_key, placed="beside the Coconut Crab")
        side = "a" if steps.place[0] > (dodge.LEFT + dodge.RIGHT) / 2 else "d"  # not one moment in the same place
        c.down(side)
        try:
            ctx.walker.look_down_from_any()
        finally:
            c.up(side)
        now, place = c.clock.now, steps.place
        self.track = Track(self.landmark(ctx), (place[0] - at[0], place[1] - at[1]))
        self.track.last_seen = now()
        self.leash = Leash(self.half, self.track, now, at, say=lambda event, **info: note(ctx, event, **info),
                           middle=self.field_middle if self.ahk else spin(self.field_middle, -view))
        self.dodging = True
        if not self.lookout:
            self.look_out(ctx)
        self.above_from = now()
        self.seen_from(ctx, above=True)
        self.course.first(dodge.TOKENS)
        self.course.coconuts = None  # to stand still under one is no good idea here
        ctx.sprinkler.dangers, ctx.sprinkler.rims = True, lambda: True
        began = now()

        def sign(t):
            ctx.crabs.tag_at = max(ctx.crabs.tag_at, t)
        hands = dodge.Dodge(ctx.walker, self.track, self.leash, lambda: self.why_leave(ctx, began), self.lookout, self.course,
                            sign)
        hands.tag_at = lambda: ctx.crabs.tag_at
        if self.click:
            if getattr(ctx, "aim_mouse", None):
                ctx.aim_mouse()
            c.down("lmb")
        try:
            return hands, hands.stay()
        finally:
            hands.press(())
            if self.click:
                c.up("lmb")

    def why_leave(self, ctx, began):
        """Beside the crab: a reason to go, or None."""
        if ctx.crabs.harmed():
            return dodge.HARMED
        now, deadline = ctx.controller.clock.now(), getattr(ctx, "deadline", None)
        why = self.watch.done if self.watch else None
        why = why or self.told(ctx)
        if why == AT_HIVE:
            self.check_back_at_hive(ctx)  # raises when it is there
            why = None
        if why:
            return why
        if deadline is not None and now >= deadline:
            return "run time"
        bag = self.knows("bag", 30)
        if now - began >= self.max_s and not (self.stay and hasattr(ctx, "deadline") and bag
                                              and bag[1] < self.worth_going(ctx)):
            return "time"
        return None

    def watch_no_more(self, ctx):
        if self.steps:
            self.steps = None
            ctx.crabs.end()
        if self.snails:
            self.snails.end()
            self.snails = None
            if hasattr(ctx, "sprinkler"):
                ctx.sprinkler.rims = None

    # -- the Stump Snail (snail.py)
    def mind_snail(self):
        """Once it is there: at once no further out than is safe, and its tokens first. Once it is gone: as before."""
        if not self.snails or not self.leash or self.snails.there == self.beside_snail:
            return
        self.beside_snail = self.snails.there
        self.leash.within(*((snail.SAFE, snail.REACH) if self.beside_snail else (None,)))
        if self.course and self.beside_snail:
            self.course.first(snail.TOKENS)
        elif self.course:
            self.course.wish = self.tokens.get("wish")

    def amulet_settled(self, ctx):
        """When the snail is beaten a new amulet is offered: answered between two rounds. False: it couldn't be."""
        if not (self.snails and getattr(self.snails, "choice", False)):
            return True
        from bss.macro.errands import snail_amulet
        if not snail_amulet(ctx):
            return False
        self.snails.beaten()
        return True

    def lay_out_again(self, ctx):
        """Between two rounds: the next ones go round where there is room for them now."""
        self.mind_snail()
        if self.beside_snail == self.laid_for:
            return
        if self.ahk:
            self.ahk, self.size, self.reps = self.own_pattern  # plain sweeps may have taken its place
            self.lay_out(ctx, self.rehearsed())
            goal = self.home
        else:
            self.lay_out_built_in()
            goal = self.goal()
        self.held_back = []
        self.leash.new_round()
        if self.lookout and not self.lookout.asleep():
            self.begin_from(goal)
        else:
            self.go(ctx, goal)
            self.next_round(ctx)

    def counted(self):
        """Where in the field the rounds' own count has the character, on the arrival view; None before there is one."""
        if not (self.track and self.leash):
            return None
        place = self.leash.field(self.track.place)
        # A built-in pattern's is in our own way of facing
        return place if self.ahk or self.dodging else spin(place, -self.view)

    def flee(self, ctx):
        """Out of the field from wherever the character stands, by the end of the way home that jumps off it. What else
        a stay ends with takes seconds, so that comes after."""
        steps = self.steps
        self.watch_no_more(ctx)
        ctx.state.update(turned=steps.turned % 8, field_here=self.field)  # a turn may have been broken off half way
        try:
            turn_back(ctx)
            for keys, tiles in way_out(steps.place):
                ctx.walker.walk(tiles, *keys)
            ctx.runner.run(WAY_HOME, JUMP, JUMP + 1)
        except StopRequested:
            self.leave_menu(ctx)
            raise
        except Died:  # walk_home goes on from the hive
            pass
        self.stop_looking(ctx)
        self.clear_menu(ctx, getattr(ctx, "hide_menu", None))  # the check of a quest may have been reading it
        ctx.walker.level_out()  # a pattern may have tilted the camera, or zoomed in
        walk_home(ctx, done=JUMP + 1)
        ctx.state["need_convert"] = True

    def rounds(self, ctx):
        """Round after round until there is a reason to leave: (rounds, the reason, the bag's fill)."""
        clock = ctx.controller.clock
        deadline = getattr(ctx, "deadline", None)  # the run's end, on the controller's clock, if it has one
        period = aligned = checked = clock.now()
        cycles, reason, had, since = 0, "time", None, clock.now()  # had: the quest's progress when the period began
        self.elsewhere = 0
        while True:
            if not self.knows("disconnected") and ctx.detect("disconnected") is True:
                raise TaskFailed("disconnected")
            if not self.amulet_settled(ctx):
                return cycles, AMULET, read_bag(ctx)
            self.lay_out_again(ctx)
            self.tend_camera(ctx)
            why = self.one_cycle(ctx)
            cycles += 1
            if why == AT_HIVE:
                self.check_back_at_hive(ctx)
            elif why:
                if cycles == 1:  # the way home starts from the field it is in, whatever the quest says. That pollen
                    self.check_field(ctx)  # comes in (check_gathering) is clear when an objective got done by it
                return cycles, why, read_bag(ctx)
            if cycles == 1:
                self.check_field(ctx)
                if not (self.watch and self.watch.done):
                    self.check_gathering(ctx)
                self.arrived = True
            if self.ahk:
                began = self.round_began
                self.hold_place(ctx)
                if self.above and self.tend_camera(ctx):
                    pass  # level now: from there it may well be in sight
                elif self.track.unseen(clock.now()) > LOST_S:
                    self.find_again(ctx)
                elif self.track.sight and self.track.last_seen < began and clock.now() - self.track.last_seen > 30:
                    self.check_gathering(ctx)  # not one glimpse of the sprinkler lately: still in the field?
                if cycles > 1 and not self.lookout:  # which reads it all the time, see told
                    self.check_field(ctx, quiet=True)  # the feed names the field: every round, not only the first
            elif self.track and not self.track.sight:
                self.look_where(ctx)
            bag = self.bag_now(ctx)
            if self.watch and self.watch.done:
                reason = self.watch.done
                break
            if bag is not None and bag >= self.until_pct:
                reason = "bag full"
                break
            if deadline is not None and clock.now() >= deadline:
                reason = "run time"
                break
            if self.dark(ctx):
                reason = NIGHT
                break
            if hop_wanted(ctx):
                reason = HOP
                break
            self.tend_menu(ctx)
            if self.watch and self.watch.done:  # while the menu was put right
                reason = self.watch.done
                break
            if self.check and not self.menu_open and not getattr(self.watch, "pinned", False) and \
                    clock.now() - checked >= self.check_s:
                checked = clock.now()
                why = self.check(ctx)
                if self.lookout:
                    self.track.mark(None)  # its pictures meanwhile showed the menu that this opens
                if why:
                    reason = why
                    break
            if (self.realign_route or getattr(ctx, "sprinkler", None)) and clock.now() - aligned >= self.realign_s:
                self.realign(ctx)
                aligned = clock.now()
            had = had or self.progress()
            if clock.now() - period >= self.max_s:
                # A tool that makes honey as it gathers keeps the bag near empty: a walk home would
                # convert almost nothing (2026-12-21: 0-5% after 15 minutes). Stay while the run goes on.
                # Its deadline is None when it has no end; without one at all this is no run, only this one stay.
                full_only = ctx.state.get("full_only")
                stay = self.stay and hasattr(ctx, "deadline") and (
                    full_only if bag is None else bag < self.worth_going(ctx))
                if not stay and full_only and self.goes_on and clock.now() - since + self.max_s <= self.ON_S:
                    progress = self.progress()
                    stay, had = bool(progress and had and progress != had), progress
                    stay = stay and (not self.still_best or self.still_best(ctx))
                if stay and balloon_waits(ctx):
                    reason = "time to convert the hive balloon"
                elif stay:
                    note(ctx, "gathering", task=self.name, message=(
                        "bag not read" if bag is None else f"bag only {bag:g}%") + ": staying out", cycles=cycles)
                    period = clock.now()
                    self.check_field(ctx)  # still in the right field after the drift of a long stay?
                    continue
                break
        return cycles, reason, bag

    # -- looks while it walks
    def look_out(self, ctx):
        self.feed_at = self.bag_at = self.honey_at = self.other_since = None
        self.full, self.zoomed_at = 0, ctx.controller.clock.now()
        make = getattr(ctx, "lookout", None)
        self.lookout = make() if make and self.leash else None
        self.above_from, self.level_s = 0.0, LEVEL_S
        self.course = None
        if self.tokens and self.overhead and self.lookout:
            petals = self.tokens.get("petals")
            self.course = Course(**self.tokens, pollen=self.pollen) if petals is None else Petals(petals)
            if self.beside_snail:
                self.course.first(snail.TOKENS)
        if hasattr(ctx, "sprinkler"):  # what its pictures are looked through for
            ctx.sprinkler.petals = getattr(self.course, "colours", None)
            bubbles = getattr(self.course, "bubbles", False)
            ctx.sprinkler.bubbles = lambda: bubbles and not self.beside_snail

    def stop_looking(self, ctx):
        if self.above:  # left without a key: whoever walks next from here levels it (face_by_hives, natro_start)
            self.seen_from(ctx, above=False)
        out, self.lookout = self.lookout, None
        course, self.course = self.course, None
        if not out:
            return
        if course:
            note(ctx, "petals" if isinstance(course, Petals) else "tokens", **course.report())
        out.stop()
        note(ctx, "looks", pictures=out.taken, seen=out.seen, late_ms=out.late)
        if out.error:
            note(ctx, "warn", task=self.name, message=f"a look while walking failed ({out.error})")

    # -- the camera, straight above during the rounds
    def seen_from(self, ctx, above):
        """The pictures from now on are taken from above, or level: for whoever reads them."""
        self.above = ctx.sprinkler.overhead = above
        if self.lookout:
            self.lookout.often = above and bool(self.course)

    def tend_camera(self, ctx):
        """Between two rounds: straight above when it can be, and level for a while when the sprinkler isn't seen
        from there. True if it has just gone level. Coconut's crab is seen only with the camera level (crab.py). Sprinklers
        that can't be seen level either are no reason to change anything."""
        out, now = self.lookout, ctx.controller.clock.now()
        if not (self.overhead and out) or self.steps:
            return False
        if not self.above:
            if now >= self.above_from and not out.asleep():
                self.look_down(ctx)
            return False
        if self.snails and self.snails.doubtful():
            self.look_level(ctx, "looking for the Stump Snail", again_in=snail.LEVEL_S + 2)
            return True
        why = "no pictures come" if out.asleep() else "the sprinkler isn't seen from above" \
            if self.track.sight and min(now - self.above_from, self.track.unseen(now)) > BLIND_S else None
        if why:
            if now - self.above_from > LEVEL_S:  # it did work for a good while
                self.level_s = LEVEL_S
            self.look_level(ctx, why, again_in=self.level_s)
            self.level_s = min(LEVEL_MOST, 2 * self.level_s)
        return bool(why)

    def look_down(self, ctx):
        self.above = True  # first: broken off half way, it isn't level any more either
        ctx.walker.look_down()
        self.seen_from(ctx, above=True)
        self.above_from = ctx.controller.clock.now()
        self.track.mark(None)  # no picture from before or meanwhile
        note(ctx, "camera", view="overhead", why="gathering")

    def look_level(self, ctx, why, again_in=0):
        """Before anything that reads the field as the routes and sights know it. again_in: seconds until tend_camera may
        try from above again."""
        if not self.above:
            return
        self.seen_from(ctx, above=False)
        ctx.walker.look_level()
        self.above_from = ctx.controller.clock.now() + again_in
        self.track.mark(None)
        note(ctx, "camera", view="level", why=why)

    def level_after(self, ctx, error):
        """Something went wrong, and recover walks home next. After a death the way home levels the camera itself."""
        if not self.above or isinstance(error, Died):
            return
        try:
            ctx.controller.release_all()
            self.look_level(ctx, "something went wrong")
        except (StopRequested, Crab):
            raise
        except Exception as e:  # what went wrong first is what counts
            note(ctx, "warn", task=self.name, message=f"camera not levelled ({type(e).__name__}: {e})")

    def knows(self, name, seconds=10):
        """What the lookout read in the last seconds, as (when, what), or None."""
        return self.lookout.fact(name, within=seconds) if self.lookout else None

    def bag_now(self, ctx):
        bag = self.knows("bag", 30)  # behind an effect it can't be read for a while
        return bag[1] if bag else read_bag(ctx)

    def told(self, ctx):
        """What the lookout read lately: a reason to leave, or None. Fails when the connection or the field is gone."""
        out = self.lookout
        if not out:
            return None
        lost, hive = self.knows("disconnected"), self.knows("hive")
        if lost and lost[1] is True:
            raise TaskFailed("disconnected")
        out.doubtful = self.track.unseen(ctx.controller.clock.now()) > 8
        if out.doubtful and hive and hive[1] is True:
            return AT_HIVE
        feed = out.fact("fields", newer_than=self.feed_at)
        if feed:
            self.astray(ctx, *feed)
        bag = out.fact("bag", newer_than=self.bag_at)
        if bag:  # one reading alone may be wrong
            self.bag_at, self.full = bag[0], self.full + 1 if bag[1] >= self.until_pct else 0
        honey = out.fact("honey", newer_than=self.honey_at)
        if honey and getattr(ctx, "count_honey", None):  # else a stay of most of an hour would have no count
            self.honey_at = honey[0]
            ctx.count_honey(*honey)
        return "bag full" if self.full >= 2 else NIGHT if self.dark(ctx) else HOP if hop_wanted(ctx) else None

    def dark(self, ctx):
        """Whether to go home as it got dark, for the hunt for the Vicious Bee (vicious.py)."""
        hunt = getattr(ctx, "hunt", None)
        if not hunt:
            return False
        if self.lookout:
            night = self.lookout.fact("night")
            if night:
                hunt.saw(ctx, *night)
        else:
            hunt.look(ctx)
        return hunt.calls_home(ctx, self.for_quest)

    def astray(self, ctx, when, names):
        """The feed at that time named these fields: fails when it has been only others for a while (check_field)."""
        self.feed_at = when
        if not names:
            return
        self.leash_in(0.0 if self.field in names else 3.0)
        if self.field in names:
            self.other_since = None
        elif self.other_since is None:
            self.other_since = when
            note(ctx, "field", here=names[0])
        elif when - self.other_since >= self.ASTRAY_S:
            ctx.state["field_here"] = names[0]
            raise off_course(ctx, f"landed in {names[0]}, not {self.field}")

    def carry_on(self, ctx, fresh=15):
        """hold_place with a lookout: the count is as good as it gets, so there is nothing to stand still for, and the
        first steps of the next round make up for where this one ended (WalkingHands.join)."""
        now, track = ctx.controller.clock.now, self.track
        if track.last_seen < self.round_began and track.unseen(now()) > 20 and now() - self.zoomed_at > 60:
            self.zoomed_at = now()
            ctx.walker.zoom_out()  # the camera may have come closer (hold_place)
            track.mark(None)  # and pictures from before would be read with the wrong distance
        unseen = track.unseen(now())
        cut = spin(self.leash.cut, -self.leash.turns)
        end = self.home[0] + self.lap[0] + cut[0], self.home[1] + self.lap[1] + cut[1]
        # A glimpse in this round has put right what a tree took before it, and then this would do so once more. And one
        # round alone may only have been counted wrong (2026-12-23, pretend Bamboo: 13 tiles over the edge by that)
        short = self.left_short(LOST_S) if track.last_seen < self.round_began else None
        if short and self.centred:
            track.x, track.y = end[0] + short[0], end[1] + short[1]
        x, y = track.place
        dx, dy = self.home[0] - x, self.home[1] - y
        if self.sure and not self.leash.pulled and unseen <= 6:
            self.held_back = [*self.held_back, (x - end[0], y - end[1])][-2:]
        note(ctx, "round", ended=(round(-dx, 1), round(-dy, 1)), sprinkler=self.seen_ago(now()),
             **self.leash.report())
        if not self.centred and unseen > fresh:
            dx, dy = self.leash.free((dx, dy))  # hold_place says why
        self.next_round(ctx)
        self.begin_from((x + dx, y + dy))

    def begin_from(self, goal):
        """The round now begun starts from there, seen from the sprinkler, wherever the character still stands."""
        leash = self.leash
        here = leash.field(self.track.place)
        leash.want = list(leash.field(leash.inside(goal)))
        leash.cut = [a - b for a, b in zip(here, leash.want)]

    # -- the quest menu, open while it gathers
    def menu_is(self, ctx, shown):
        """The sprinkler sight has to know: the menu's green bars and blue pictures lie over the left of the field."""
        self.menu_open = shown
        if getattr(ctx, "sprinkler", None):
            ctx.sprinkler.menu_open = shown

    def show_menu(self, ctx, show):
        """show: the watch's open or again. Both click and scroll, so only with nothing held."""
        self.menu_is(ctx, bool(show()))
        self.pointer_back(ctx)

    def pointer_back(self, ctx):
        if getattr(ctx, "aim_mouse", None):
            ctx.controller.check_stop()  # moving the pointer isn't checked like a key is
            ctx.aim_mouse()

    def open_menu(self, ctx):
        self.said, self.say_next = None, 0.0
        if self.watch and not self.early:
            self.show_menu(ctx, self.watch.open)

    def tend_menu(self, ctx):
        """Between two rounds: show the quest again when it isn't seen any more, and log how far the objective is."""
        w, now = self.watch, ctx.controller.clock.now()
        if not w:
            return
        if not w.gave_up and (w.lost or not self.menu_open and not getattr(w, "pinned", False)):
            self.show_menu(ctx, w.again)
        if w.gave_up and self.menu_open:
            self.menu_is(ctx, False)
        progress = w.progress
        if progress and None not in progress and progress != self.said and now >= self.say_next:
            self.said, self.say_next = progress, now + self.SAY_S
            note(ctx, "quest", progress="{:,}/{:,}".format(*progress))

    def close_menu(self, ctx):
        if self.watch:
            self.watch.close()
            self.menu_is(ctx, False)
            self.pointer_back(ctx)

    def leave_menu(self, ctx):
        if self.watch:
            self.watch.drop()
            self.menu_is(ctx, False)

    def clear_menu(self, ctx, hide=None):
        """Something went wrong, and recover walks home next: the menu has to go first, as it covers a part of what that
        walk looks at. Not without a connection (there is nothing to click, and the new server starts without a menu),
        nor when that is a click into another window. hide: closes it when it wasn't the watch that had it open."""
        if not self.watch and not hide:
            return
        closed = False
        try:
            ctx.controller.release_all()
            ctx.controller.check_stop()
            if ctx.detect("disconnected") is not True:
                self.close_menu(ctx)
                if hide:
                    hide()
                closed = True
        except (StopRequested, Crab):  # see flee: then it is closed once the character is out of there
            raise
        except Exception as e:  # what went wrong first is what counts
            note(ctx, "warn", task=self.name, message=f"quest menu not closed ({type(e).__name__}: {e})")
        finally:
            if not closed:
                self.leave_menu(ctx)

    def leave_now(self, ctx, within=6):
        """Asked between the steps of a round: why to leave right here, or None. The way home is walked from the count
        of where the character stands. Where trees or walls hold it back that is only good after a glimpse of the
        sprinkler in the last few seconds; else the round is finished first, whose end is known (hold_place). A pattern
        that leans on the field's edges counts steps into them that weren't walked: a glimpse just now, then."""
        self.mind_snail()
        why = self.watch.done if self.watch else None
        why = why or self.told(ctx)
        if not why or why == AT_HIVE:
            return why
        if self.ahk:
            unseen = self.track.unseen(ctx.controller.clock.now())
            if not self.leash and not self.centred or unseen > within and self.left_short(unseen) or \
                    self.leash and self.leash.walls and unseen > 2:
                return None
        return why

    def check_field(self, ctx, quiet=False):
        """The message feed names the fields pollen comes from ("+Honey (from Rose Field)"). Near an edge bees
        bring some from the field next door too (Cactus and Pumpkin), so this field anywhere in the feed is
        fine. Only another one: note which (so recover walks home from there) and fail, at once on arrival,
        later the second time running."""
        reader = getattr(ctx, "fields_here", None)
        if reader:
            names = reader()
        else:
            one = getattr(ctx, "field_here", lambda: None)()
            names = [one] if one else []
        if not names:
            return  # nothing in the feed (or no reader): can't tell, carry on
        self.leash_in(0.0 if self.field in names else 3.0)  # another one only: near an edge, whichever it is
        if self.field in names:
            self.elsewhere = 0
            if not quiet:
                note(ctx, "field", here=self.field)
            return
        note(ctx, "field", here=names[0])
        self.elsewhere += 1
        if quiet and self.elsewhere < 2:
            return
        ctx.state["field_here"] = names[0]
        raise off_course(ctx, f"landed in {names[0]}, not {self.field}")

    def check_gathering(self, ctx, looks=5, gap=1.5):
        """Fail when nothing says the character is in a field: the sprinkler isn't in sight, the feed names
        no field and the bag is quite empty (on 2026-12-21 the way to Sunflower ended beside Black Bear and
        the pattern ran there for 4 minutes). A tool that makes honey as it gathers empties the bag again and
        again, so it takes several looks in a row; any one sign of a field is enough to carry on."""
        if not getattr(ctx, "sprinkler", None) or not getattr(ctx, "field_here", None):
            return
        for i in range(looks):
            bag = read_bag(ctx, tries=1)
            if bag is None or bag > 0.01 or ctx.field_here():
                return
            sight = self.landmark(ctx)
            if sight:
                self.look_level(ctx, "is this still the field?")
                if sight.look(self.home if self.ahk else self.goal()):
                    return
            if i < looks - 1:
                ctx.controller.wait(gap)
        if not self.arrived:
            ctx.state["field_here"] = None  # the way home mustn't start from a field it never reached
        raise off_course(ctx, f"no pollen coming in: not in {self.field}")

    def landmark(self, ctx):
        """What finds the player's sprinkler in the picture, or None: only the Supreme Saturator's look is known, and
        with another type any Saturator in sight is somebody else's."""
        return getattr(ctx, "sprinkler", None) if self.sprinkler_key and self.sprinkler_type == SEEN else None

    def goal(self):
        """Where the pattern starts, seen from the sprinkler in its middle, on the sight's axes (the
        screen's right and away; the pattern's may be flipped)."""
        sx = 1 if self.directions.key("away_lr") == "d" else -1
        sy = 1 if self.directions.key("away_fb") == "w" else -1
        return self.aside[0] - self.middle[0] * sx, self.aside[1] - self.middle[1] * sy

    def realign(self, ctx):
        """Get back to the pattern's start: from the sprinkler, else along the fences (realign_route)."""
        if self.track and not self.track.sight and not self.realign_route:
            if not self.lookout:  # see told; where it stands is look_where's
                self.check_back_at_hive(ctx)
                self.check_field(ctx)
            return
        if self.landmark(ctx):
            if self.lookout and (self.ahk or self.track.unseen(ctx.controller.clock.now()) < 15):
                return  # the count is right as it is, and told() asks whether this is still the field
            if self.ahk:  # hold_place keeps it in place; with the sprinkler long unseen, is this still a field?
                if self.track.last_seen is None or ctx.controller.clock.now() - self.track.last_seen > 60:
                    self.check_back_at_hive(ctx)
                    self.check_field(ctx)  # the feed often names no field in the first round
                    self.check_gathering(ctx)
                return
            self.look_level(ctx, "looking for the sprinkler")
            if self.realign_on_sprinkler(ctx):
                self.back_at_start(ctx)
                return
            self.check_back_at_hive(ctx)
            self.check_gathering(ctx)
        if not self.realign_route:
            note(ctx, "warn", task=self.name, message="sprinkler not seen; carrying on")
            self.check_field(ctx)
            return
        try:
            ctx.runner.run(self.realign_route)
        except (RouteFailed, RouteError) as e:
            note(ctx, "warn", task=self.name, message=f"realign failed ({e}); carrying on")
            return
        self.back_at_start(ctx)
        note(ctx, "realign", task=self.name, route=self.realign_route)

    def back_at_start(self, ctx):
        """Lined up on the sprinkler or the fences (built-in patterns): the count starts afresh from there."""
        if self.leash:
            self.track.x, self.track.y = self.goal()
            self.track.last_seen = ctx.controller.clock.now()
            self.leash.new_round()

    def check_back_at_hive(self, ctx):
        """Defeated by a mob, the character comes back at the hive with the camera any way round."""
        if at_hive(ctx.detect):
            if self.above:  # orient_at_hive levels the camera
                self.seen_from(ctx, above=False)
            ctx.state.update(where="walking", field_here=None)  # first: when orient_at_hive fails it isn't in the field
            orient_at_hive(ctx)
            ctx.state["where"] = "hive"
            raise TaskFailed("back at the hive in the middle of gathering")

    def step(self, ctx, right, away):
        """Walk tiles on the screen's own axes, whichever way the camera faces."""
        legs = [(right, "d", "a"), (away, "w", "s")]
        if self.leash:  # with the camera at an angle to the field one of the two corners can lie outside
            x, y = self.track.place
            if self.leash.off_by((x + right, y)) > max(0.0, self.leash.off_by((x, y + away))):
                legs.reverse()
        for tiles, pos, neg in legs:
            if abs(tiles) >= 0.25:
                ctx.walker.walk(abs(tiles), pos if tiles > 0 else neg)

    def go(self, ctx, goal):
        """Walk to a place seen from the sprinkler, by the count and no further than the leash."""
        if self.leash:
            goal = self.leash.inside(goal)
        dx, dy = goal[0] - self.track.x, goal[1] - self.track.y
        self.step(ctx, dx, dy)
        self.track.moved(("d",), dx)
        self.track.moved(("w",), dy)

    def left_short(self, unseen):
        """How far things in the way (trees, walls) keep a round from the end it is counted to, from the last rounds
        that were seen to their end; None if nothing does. Only a good bit counts, and one round alone only for a
        while: a step error taken for a tree is made up again every unseen round, each time further off."""
        far = [h for h in self.held_back if math.hypot(*h) > 3.5]
        if len(far) == 2 and math.dist(*far) <= 4:
            return tuple(sum(v) / 2 for v in zip(*far))
        return far[-1] if far and far[-1] is self.held_back[-1] and unseen < LOST_S else None

    def hold_place(self, ctx, loose=1.5, fresh=15):
        """After a round of an imported pattern: walk back to where the first one began, seen from the
        sprinkler (Track: counted steps, corrected by every glimpse of it). Left alone, patterns that line up
        on a wall leave the sprinkler (and a planter beside it) for the nearest corner, and creep off the
        field where the wall ends (2026-12-21: across Mushroom into the giant mushroom's stem; down the ramp
        beside Rose). A pattern that needs its wall is only put right after a glimpse in the last `fresh`
        seconds: walking into walls makes the count alone wrong."""
        if self.lookout and not self.lookout.asleep():
            self.carry_on(ctx, fresh)
            return
        self.look_level(ctx, "no pictures come", again_in=LEVEL_S)
        now = ctx.controller.clock.now
        off, cut = None, (0.0, 0.0)
        blind = self.track.last_seen is None or self.track.last_seen < self.round_began
        if blind:
            # Not one glimpse all round: the camera may have come closer (2026-12-22, Mushroom: from one round
            # to the next, and the sprinkler wasn't seen again)
            ctx.walker.zoom_out()
        # Before walking back a good look, unless there was a glimpse just now or a good look a moment ago
        looked = self.track.last_hard
        self.track.glance(now(), force=True, hard=(blind or now() - self.track.last_seen > 6)
                          and (looked is None or now() - looked > 15))
        last = self.track.last_seen
        if self.leash:
            cut = spin(self.leash.cut, -self.leash.turns)  # the end of a round without them isn't where it got to
        end = self.home[0] + self.lap[0] + cut[0], self.home[1] + self.lap[1] + cut[1]
        short = self.left_short(self.track.unseen(now()))
        if short and self.centred and (last is None or now() - last > 6):
            # Trees and walls stop steps that are counted all the same, so without a fresh glimpse go by where
            # the last round that was seen to its end left off. (2026-12-22, Coconut: a palm took 9 tiles;
            # walking "back" by the bare count went over the field's open edge, twice.)
            self.track.x, self.track.y = end[0] + short[0], end[1] + short[1]
        for again in (False, True):  # walk back, look again, and put right what the count had wrong
            if again:
                self.track.glance(now(), force=True)
            seen = self.track.last_seen
            x, y = self.track.place
            dx, dy = self.home[0] - x, self.home[1] - y
            if off is None:
                off = (round(-dx, 1), round(-dy, 1))
                # Not after a round that began unseen, or was brought back in: then it is mostly errors of the count
                if self.sure and not (self.leash and self.leash.pulled) and seen is not None and now() - seen <= 6:
                    self.held_back = [*self.held_back, (x - end[0], y - end[1])][-2:]
            if not self.centred and (seen is None or now() - seen > fresh):
                if not self.leash:
                    self.track.moved(("d",), dx)  # take it that the wall did its work
                    self.track.moved(("w",), dy)
                    break
                dx, dy = self.leash.free((dx, dy))  # along the wall the count is as good as ever
            if math.hypot(dx, dy) <= loose:
                break
            self.go(ctx, (x + dx, y + dy))
        note(ctx, "round", ended=off, sprinkler=self.seen_ago(now()),
             **(self.leash.report() if self.leash else {}))
        self.next_round(ctx)

    def seen_ago(self, now):
        if self.track.last_seen is None:
            return "not seen yet"
        return f"{'seen' if self.track.sight else 'not looked for, place known'} {now - self.track.last_seen:.0f} s ago"

    def next_round(self, ctx):
        self.round_began = ctx.controller.clock.now()
        self.sure = self.track.last_seen is not None and self.round_began - self.track.last_seen <= 6
        if self.leash:
            self.leash.watch("seen" if self.track.unseen(self.round_began) < 1 else "count")
            self.leash.new_round()

    def find_again(self, ctx):
        """The sprinkler hasn't been seen for LOST_S: stand still and look for it properly, from here and from two
        places beside it. Still nothing: a planter may hide it (2026-12-22, Mushroom: seen in 1 of 10 pictures), so
        carry on, on a shorter leash, while anything else says this is the field."""
        if not self.track.sight:
            self.look_where(ctx)
            return
        now = ctx.controller.clock.now
        if now() < self.next_search:
            self.silent = 0 if self.sign(ctx) else self.silent + 1
            self.leash_in(3.0 if self.silent else 0.0)
            if self.silent < 2:
                return
        self.silent = 0
        self.look_level(ctx, "looking for the sprinkler", again_in=LEVEL_S)
        ctx.walker.zoom_out()
        found = False
        for spot in (None, (-4.0, -4.0), (4.0, -4.0)):  # standing on it hides it
            if spot:
                self.go(ctx, spot)
            found = self.track.glance(now(), hard=True)  # one far from the count is settled from the next spot
            if found:
                break
        self.search_wait = 60 if found else min(300, self.search_wait * 2)
        self.next_search = now() + self.search_wait
        note(ctx, "sprinkler", looked_for=True, found=found)
        self.go(ctx, self.home)
        self.next_round(ctx)
        if not found and not self.still_gathering(ctx):
            raise off_course(ctx, f"sprinkler lost, and nothing says this is {self.field}")

    def look_where(self, ctx):
        """Between two rounds, for sprinklers whose look isn't known, and for none at all: every FIELD_S look where in the
        field the character stands and go back to where a round begins. Only if that isn't sure and nothing else says
        that this is the field is the stay over."""
        now = ctx.controller.clock.now
        if not self.leash or min(self.track.unseen(now()), now() - self.looked_at) < FIELD_S:
            return
        if not self.lookout:
            self.check_back_at_hive(ctx)
        found = self.place_by_field(ctx)
        self.go(ctx, self.home if self.ahk else self.goal())
        self.next_round(ctx)
        if not found and not self.still_gathering(ctx):
            raise off_course(ctx, f"nothing says this is {self.field}")

    def place_by_field(self, ctx):
        """Put the count of steps right by what the picture shows of the field and what is round it (middle.py): the
        camera goes level and turns round for that, and back. True if that was sure; if not, the count stays."""
        self.looked_at = ctx.controller.clock.now()
        sight = getattr(ctx, "field_sight", None)
        if not sight or not self.leash:
            return False
        self.look_level(ctx, "looking where in the field it stands")

        def turn_and_wait(presses):
            turn(ctx, presses)
            ctx.walker.zoom_out()
            ctx.controller.wait(0.3)
        # It looks along the field's sides, and the setup's turns may be an eighth. A built-in pattern has none
        turns, turned = (self.setup.turns, 0) if self.ahk else (0, -self.view)
        turn_and_wait(-turns)
        place, middle = self.leash.field(self.track.place), self.field_middle
        counted = spin([m - v for m, v in zip(middle, place)], turned)
        found = sight.look(self.field, turn_and_wait, turned, counted)
        turn(ctx, turns)
        ctx.walker.zoom_out()
        self.track.mark(None)
        why, off = found.why if found else "no field seen", None
        if found:
            off = [c - v for c, v in zip(spin(counted, -turned), spin(found.middle, -turned))]  # from the count to there
            if not why and math.hypot(*off) > FIELD_OFF:
                why = "too far from where the steps lead"
        if not why:
            x, y = self.leash.from_sprinkler([v + o for v, o in zip(place, off)])
            if self.course:
                self.course.moved((x - self.track.x, y - self.track.y))
            self.track.x, self.track.y, self.track.last_seen = x, y, ctx.controller.clock.now()
        note(ctx, "where", field=self.field, was_off=off and tuple(round(v, 1) for v in off), why=why or "sure")
        return not why

    def leash_in(self, tiles):
        if self.leash:
            self.leash.extra = tiles

    def sign(self, ctx):
        """A quick look after a round: the feed names this field, or the bag isn't what it was. Unreadable: no sign that
        it is another place either."""
        reader = getattr(ctx, "fields_here", None) or (lambda: [getattr(ctx, "field_here", lambda: None)()])
        bag, last = read_bag(ctx, tries=1), self.last_bag
        self.last_bag = bag
        return bag is None or last is None or bag != last or bag >= min(self.until_pct, 99) or self.field in reader()

    def still_gathering(self, ctx, looks=5, gap=1.5):
        """The feed names this field, or the bag's reading changes (a tool that makes honey empties it now and then).
        Unreadable both: no reason to give up."""
        reader = getattr(ctx, "fields_here", None) or (lambda: [getattr(ctx, "field_here", lambda: None)()])
        bags = set()
        for i in range(looks):
            if self.field in reader():
                return True
            bag = read_bag(ctx, tries=1)
            if bag is not None:
                bags.add(bag)
                if len(bags) > 1 or bag >= min(self.until_pct, 99):
                    return True
            if i < looks - 1:
                ctx.controller.wait(gap)
        return not bags

    def realign_on_sprinkler(self, ctx, close=0.75, tries=3):
        """Walk until the character stands where the pattern starts, seen from the sprinkler (which is in
        the pattern's middle). True if the sprinkler was seen."""
        return self.walk_to(ctx, self.goal(), close, tries)

    def walk_to(self, ctx, goal, close, tries=3):
        """Walk until within close tiles of goal (seen from the sprinkler). False if it can't be seen."""
        off = None
        for _ in range(tries):
            place = ctx.sprinkler.look(goal)
            if place is None:
                break
            dx, dy = goal[0] - place[0], goal[1] - place[1]
            if off is None:
                off = (round(-dx, 1), round(-dy, 1))
            if math.hypot(dx, dy) <= close:
                break
            self.step(ctx, dx, dy)
        if off is None:
            return False
        if math.hypot(*off) > close:
            note(ctx, "realign", task=self.name, on="sprinkler", was_off=off)
        return True

    def walk_offset(self, ctx, x, y):
        """Walk x tiles along away_lr and y along away_fb (negative: the other way)."""
        for tiles, pos, neg in ((x, "away_lr", "toward_lr"), (y, "away_fb", "toward_fb")):
            if abs(tiles) >= 0.25:
                ctx.walker.walk(abs(tiles), *self.directions.keys(pos if tiles > 0 else neg))

    def natro_start(self, ctx):
        """From the end of Natro's path: its view, the sprinkler, then the setup's camera turns."""
        ctx.walker.level_out()  # what is seen on the ground and the sprinkler's distance are worked out for this
        turn(ctx, self.view)
        ctx.controller.wait(0.2)
        if self.find_middle(ctx):
            to_spot = tuple(s - m for s, m in zip(self.spot, self.field_middle))
            if self.nothing_to_stay_for(ctx, *(a + b for a, b in zip(to_spot, spin(self.leave_from, self.setup.turns)))):
                return
            self.step(ctx, *to_spot)
        else:
            self.step(ctx, 0, self.spot[1])
            self.step(ctx, self.spot[0], 0)
        turn(ctx, self.setup.turns)
        ctx.controller.wait(0.2)
        sight = self.landmark(ctx)
        x, y = self.place_and_see(ctx, sight)  # where the character is, seen from the sprinkler
        # A round goes round some point beside its start: begin so that this point is the sprinkler spot. A
        # pattern that spends its time further off than CENTRED walks into a wall first and must be let.
        self.own_pattern = self.ahk, self.size, self.reps
        r = self.rehearsed()
        self.held_back = []  # how far short of its end things in the way leave a round, from the last two rounds seen
        self.track, self.leash = Track(sight, (x, y)), None
        # The game just let the sprinkler stand here, so this is a field and there it is: as good as a glimpse.
        # (2026-12-22, Stump: given up 20 s later because no pollen showed yet.)
        self.track.last_seen = ctx.controller.clock.now()
        self.next_search, self.search_wait = 0.0, 60
        if self.half:
            self.put_on_leash(ctx, r)
        if self.over_already():
            return
        self.go(ctx, self.home)
        self.next_round(ctx)

    def rehearsed(self):
        """A round of the pattern with nothing in the way, and where it begins."""
        r = self.ahk.rehearse(size=self.size, reps=self.reps, invert_fb=self.setup.invert_fb,
                              invert_lr=self.setup.invert_lr)
        mx, my = r.middle
        self.lap = (r.x, r.y)  # from a round's start to its end
        self.centred = math.hypot(mx, my) <= self.CENTRED
        self.home = (-mx, -my) if self.centred else (0.0, 0.0)
        return r

    def find_middle(self, ctx, turned=0, refused=False):
        """Walk to the field's middle as the picture shows it (middle.py). A way in may end 20 tiles from where it did the
        last time (2026-12-23, Pumpkin), so the steps counted from its end are gone by only when the picture doesn't
        tell. All that follows, the way home too, goes by field_middle, which is then where the character stands, as
        well as anybody knows. False when it can't look round, and then it hasn't walked either.
        turned: the camera, in presses to the right of the field's arrival view. refused: the game has just refused the
        sprinkler where the character stands, so it is beside the field, wherever it was thought to be."""
        sight = getattr(ctx, "field_sight", None)
        if not sight:
            return False

        def turn_and_wait(presses):
            turn(ctx, presses)
            ctx.walker.zoom_out()
            ctx.controller.wait(0.3)

        def step(right, ahead):
            x, y = spin((right, ahead), -turned)
            self.step(ctx, 0, y)
            self.step(ctx, x, 0)
            ctx.controller.wait(0.3)
        middle = spin(self.field_middle, turned)
        spot = self.spot if self.ahk else middle  # where it stands by the count when it presses the sprinkler's key
        counted = tuple(m - s for m, s in zip(middle, spot)) if refused else middle

        def look(left, again, before):
            found = sight.look(self.field, turn_and_wait, turned, left, again, before)
            if self.steps and found and found.sure:  # the crab comes just when it looks and walks there
                self.steps.place = tuple(a - b for a, b in zip(middle, found.middle))
            return found
        off, looks, why = walk_to_middle(look, step, counted, beside(self.field) if refused else None)
        if self.steps:
            self.steps.place = middle
        self.placed, self.unseen = not why, why.startswith(NO_FIELD)
        if why:
            note(ctx, "warn", task=self.name, message=f"not sure where the middle of {self.field} is ({why}): walked "
                                                      f"{off}, the sprinkler may stand off it")
            # More than one place of it fits: its flowers they are (2026-12-29, in the middle of Pumpkin)
            names = ctx.fields_here() or [] if self.hopped and why != "more than one place fits" else [self.field]
            if self.field not in names:
                # Home from there: it got stuck at that field's edge (looking for the hives from there took four minutes)
                ctx.state["field_here"] = names[0] if names else self.hopped
                why = f"not seen to be in {self.field} after the walk from the field beside it"
                off_course(ctx, why)
                raise onward.Astray(why)
        else:
            note(ctx, "middle", field=self.field, was_off=off, looks=looks, counted=tuple(round(v, 1) for v in counted))
        return True

    def put_on_leash(self, ctx, r):
        """The sprinkler stands: where in the field is that, and how far may a round (r, rehearsed) go from it?"""
        turns = self.setup.turns
        at, *refused = ((self.spot[0] + x, self.spot[1] + y) for x, y in (spin(p, turns) for p in (self.stands, *self.refused)))
        self.leash = Leash(self.half, self.track, ctx.controller.clock.now, at, turns,
                           say=lambda event, **info: note(ctx, event, **info), middle=self.field_middle)
        self.leash.edge_between(refused, tuple(a + b for a, b in zip(at, spin(self.first, turns))))
        self.mind_snail()
        self.lay_out(ctx, r)

    def lay_out(self, ctx, r):
        """Where the rounds go, by the edges the leash has now."""
        at, turns, self.laid_for = self.leash.at, self.setup.turns, self.beside_snail
        if self.centre:
            self.go_round(ctx, at)
        elif self.centred:  # beside an edge nobody knew of, a round goes round a point further in
            x, y = self.leash.from_sprinkler(fit(at, r.box, r.middle, turns, self.leash.edges))
            self.home = x - r.middle[0], y - r.middle[1]
        else:
            self.leash.lean(r.box, self.home)

    def go_round(self, ctx, at):
        """Begin and hold the rounds so that on average they are at the sprinkler (`at` in the field). Only when it
        stands closer than REACH to an edge do they go round a point that much further in. A pattern that can't be
        walked that way gives way to plain sweeps."""
        edges, tiles = self.leash.edges, MARGIN + 1  # as far as the leash lets it go a few seconds after a glimpse
        low, high = [v + tiles for v in edges[:2]], [v - tiles for v in edges[2:]]
        round_what = [max(lo + self.REACH, min(hi - self.REACH, v)) if hi - lo > 2 * self.REACH else (lo + hi) / 2
                      for lo, hi, v in zip(low, high, at)]
        low, high = [[v - o for v, o in zip(side, round_what)] for side in (low, high)]
        for again in (False, True):
            r = Paced()
            self.ahk.run(r, size=self.size, reps=self.reps, invert_fb=self.setup.invert_fb,
                         invert_lr=self.setup.invert_lr)
            start, limits, lag, average, out = round_about([(*spin((x, y), self.setup.turns), t) for x, y, t in r.steps],
                                                           low, high)
            if again or math.hypot(*average) <= OFF_MOST and out <= CUT_MOST * r.tiles:
                break
            note(ctx, "warn", task=self.name, message=f"{self.pattern} can't be walked round the sprinkler in this "
                                                      "field; plain sweeps instead")
            self.ahk, self.size, self.reps = AhkPattern(SWEEPS, "sweeps"), "M", 1
        self.lap, self.centred = (r.x, r.y), True
        self.home = self.leash.from_sprinkler([o + v for o, v in zip(round_what, start)])
        self.leash.lag = lag
        self.leash.limits = limits and tuple(tuple(o + v for o, v in zip(round_what, side)) for side in limits)
        note(ctx, "centred", pattern=self.ahk.name, from_sprinkler=tuple(
            round(o + v - a, 1) for o, v, a in zip(round_what, average, at)), left_out=round(out), of=round(r.tiles))

    def place_once(self, ctx, step=8.0, further=11.0, first=(0.0, 0.0), press=None):
        """Place the sprinkler: one press. Only when the game itself refuses because the character isn't in a
        field (the way in can end on the grass beside it) look round once more, knowing that, and press again where that
        led. Refused there too, move over and press again close by. In a circle further out only when the picture was sure
        of the field: in 465 visits (until 2027-01-01) that never found one, and who ended in a tunnel would walk about
        in there. No field is less than 17 tiles wide, so a step doesn't lead past its middle. A refused press places
        nothing, so there is never more than one.
        first: where from the spot to begin; press: what to do instead of the one press. Both for place_group."""
        at, looked = (0.0, 0.0), False
        self.refused, self.already = [], False
        near = ((0.0, 0.0), (0.0, -step), (0.0, step), (-step, 0.0), (step, 0.0))
        slant = further * math.sqrt(0.5)
        circle = ((slant, slant), (0.0, further), (-slant, slant), (-further, 0.0), (-slant, -slant), (0.0, -further),
                  (slant, -slant), (further, 0.0))
        places, far = [[(first[0] + x, first[1] + y) for x, y in some] for some in (near, circle)]
        while places or self.placed and far:
            if not places:
                places, far = far, []
            x, y = places.pop(0)
            self.step(ctx, x - at[0], y - at[1])
            at = (x, y)
            why = press() if press else self.press_sprinkler(ctx, "field")
            if why != "field":
                self.moved, self.already = (at[0] - first[0], at[1] - first[1]), bool(why)
                note(ctx, "sprinkler", key=self.sprinkler_key, placed="one already stands here" if why else True,
                     moved=self.moved)
                self.arrived = True  # in a field, so the way home starts from it
                return
            if ctx.detect("in_tent") is True:
                break
            if not looked and self.back_to_spot(ctx):
                places.insert(0, at)
                at = (0.0, 0.0)
            else:
                self.refused.append(at)
            looked = True
        ctx.state["field_here"] = None
        raise off_course(ctx, f"not in {self.field}: the game won't let a sprinkler be placed here")

    def back_to_spot(self, ctx):
        """Refused where the sprinkler should go: look round again and walk to where that is. False if it can't look."""
        if not self.ahk:
            return self.find_middle(ctx, -self.view, refused=True)
        turn(ctx, -self.setup.turns)  # which may be an eighth, and it looks along the field's sides
        ctx.walker.zoom_out()
        ctx.controller.wait(0.2)
        walked = self.find_middle(ctx, refused=True)
        if walked:
            self.step(ctx, *(s - m for s, m in zip(self.spot, self.field_middle)))
        turn(ctx, self.setup.turns)
        ctx.controller.wait(0.2)
        return walked

    def place_group(self, ctx):
        """Silver Soakers, Golden Gushers and Diamond Drenchers (sprinkler_types.py): one after the other round the spot,
        or as much further in as they need to stand in the field, and back to the middle of them. That is the landmark,
        though it is only counted from. No more of them are placed than there are: one that the game refuses at each jump
        is left out. For the first one alone it looks further, as place_once does.
        Those of the last visit may stand here still (a refusal, "too close"): then that is it, or, when it isn't this
        run that placed them, each of the others is tried once."""
        places, turns = group(self.sprinkler_type), self.setup.turns if self.ahk else 0
        spot, further_in = self.spot if self.ahk else self.field_middle, (0.0, 0.0)
        if self.half:
            (x, y), (w, h) = self.field_middle, self.half
            middle = middle_for(places, spot, turns, (x - w, y - h, x + w, y + h))
            further_in = spin((middle[0] - spot[0], middle[1] - spot[1]), -turns)
        self.first, jump = places[0], Jump()
        ours = ctx.state.get("sprinklers") == self.field
        # Refused at three heights, that was no question of the jump: from then on one for each place
        self.place_once(ctx, first=tuple(a + b for a, b in zip(self.first, further_in)), press=lambda: self.jump_and_press(
            ctx, jump, 1 if jump.hold <= HOLD_LEAST_S else TRIES, ours))
        self.stands = self.moved[0] + further_in[0], self.moved[1] + further_in[1]
        said, here = ["close" if self.already else "placed"], self.first
        for place in places[1:] if not (self.already and ours) else ():
            self.step(ctx, place[0] - here[0], place[1] - here[1])
            here = place
            ctx.controller.wait(0.5)
            said.append(self.jump_and_press(ctx, jump, 1 if self.already else TRIES) or "placed")
        self.step(ctx, -here[0], -here[1])
        ctx.state["sprinklers"] = self.field
        note(ctx, "sprinkler", type=self.sprinkler_type, of=len(places), said=said,
             further_in=tuple(round(v, 1) for v in further_in))

    def jump_and_press(self, ctx, jump, tries, close_will_do=False):
        """One sprinkler, placed in a jump: again, less or more high up, when the game refuses it (nothing is placed
        then). Returns the last refusal, or None when it took it."""
        for _ in range(tries):
            why = self.press_sprinkler(ctx, "field", "close", jump=jump)
            if not why or why == "close" and close_will_do:
                break
            jump.refused(why)
        return why

    def press_sprinkler(self, ctx, *old, jump=None):
        """One press of the sprinkler's key, and what the game says to it (vision's sprinkler_refusal). old: answers of
        an earlier press, which stay on screen for a few seconds, to wait out first. jump: a sprinkler_types.Jump, to
        press it in the air."""
        said = getattr(ctx, "sprinkler_refused", None)
        for _ in range(8):
            if not said or said() not in old:
                break
            ctx.controller.wait(1.0)
        if self.steps and not self.put:
            self.put = self.steps.place
        if jump:
            jump.press(ctx.controller, self.sprinkler_key)
        else:
            ctx.controller.tap(self.sprinkler_key, 0.05)
        ctx.controller.wait(0.8)
        return said() if said else None

    def place_and_see(self, ctx, sight):
        """Place the sprinkler (place_once), step aside (standing on it hides it) and look for it. Returns
        where the character is, seen from the sprinkler. The game won't place one close to one already
        standing (from the last visit); then that one is what's seen, and is the landmark.

        Not seen from anywhere, the press may not have counted: back to the same place for one more, never a third.
        That can't put down a second sprinkler, as the game refuses one so close to another, and says so."""
        self.stands = (0.0, 0.0)  # where the sprinkler is, from where it was meant to go
        if not self.sprinkler_key:
            return 0.0, 0.0
        if self.sprinkler_type in STEPS:
            self.place_group(ctx)
            return 0.0, 0.0
        self.place_once(ctx)
        self.stands = self.moved
        if sight is None or self.over_already():
            return 0.0, 0.0
        here, place = self.look_round(ctx, sight)
        sure = "seen" if place else "one already stands here" if self.already else None
        if not sure and getattr(ctx, "sprinkler_refused", None):
            self.step(ctx, -here[0], -here[1])
            why = self.press_sprinkler(ctx, "field", "close")
            sure = {"close": "not seen, but the game says it stands here", None: "placed at the second press"}.get(why)
            note(ctx, "sprinkler", key=self.sprinkler_key, second_press=why or "taken")
            here, place = self.look_round(ctx, sight, quick=why == "close")
        note(ctx, "sprinkler", seen_from=place and (round(place[0], 1), round(place[1], 1)),
             sure=sure or "no: it wasn't seen")
        if place and self.already:  # it is another one than was meant
            self.stands = tuple(m + h - p for m, h, p in zip(self.moved, here, place))
        return place or here

    def look_round(self, ctx, sight, aside=4.0, quick=False):
        """Look for the sprinkler, which the character stands on, from places beside it: (the last place by the count,
        what was seen there or None). First from behind it, as it is hidden least there. The camera is 14 tiles behind
        the character, so close to a wall or a tree it hangs in the leaves or is pushed in (2026-12-22, Pine Tree's far
        corner: never seen in four visits). So then from in front of it, which takes the camera 8 tiles along,
        and at last with the camera on the other side. quick: only from the first two."""
        here = (0.0, 0.0)
        for x, y, half_round in ((-aside, -aside, 0), (aside, -aside, 0), (aside, aside, 0), (-aside, aside, 0),
                                 (-aside, aside, 4), (aside, aside, 4)):
            if quick and y > 0:
                break
            self.step(ctx, x - here[0], y - here[1])
            if (x, y) == (aside, aside) and not half_round:
                ctx.walker.zoom_out()  # out again, in case something had pushed the camera in
            here = (x, y)
            if half_round:
                turn(ctx, 4)
                ctx.walker.zoom_out()
                ctx.controller.wait(0.2)
                place = sight.look((-x, -y))
                place = place and (-place[0], -place[1])
                turn(ctx, 4)
                ctx.walker.zoom_out()
                ctx.controller.wait(0.2)
            else:
                place = sight.look(here)
            if place:
                return here, place
        return here, None

    def built_in_start(self, ctx):
        """A built-in pattern in a field of known size: the sprinkler goes in the field's middle, and the rounds go
        round it."""
        ctx.walker.level_out()  # as in natro_start
        if not self.find_middle(ctx, -self.view):
            self.step(ctx, 0, self.field_middle[1])
            self.step(ctx, self.field_middle[0], 0)
        elif self.nothing_to_stay_for(ctx, *self.leave_from):
            return
        sight = self.landmark(ctx)
        self.track, now = Track(sight, self.place_and_see(ctx, sight)), ctx.controller.clock.now
        self.track.last_seen = now()  # as in natro_start
        at, *refused = ((self.field_middle[0] + x, self.field_middle[1] + y) for x, y in (self.stands, *self.refused))
        self.leash = Leash(self.half, self.track, now, at, say=lambda event, **info: note(ctx, event, **info),
                           middle=self.field_middle)
        self.leash.edge_between(refused, tuple(a + b for a, b in zip(at, self.first)))
        self.mind_snail()
        self.lay_out_built_in()
        self.go(ctx, self.goal())
        self.leash.new_round()

    def lay_out_built_in(self):
        """Where the rounds of a built-in pattern go, by the edges the leash has now."""
        at, self.laid_for = self.leash.at, self.beside_snail
        x0, y0, x1, y1 = bounding_box(self.moves)
        wide, long = (x1 - x0) / 2, (y1 - y0) / 2
        x, y = fit(at, (-wide, -long, wide, long), (0.0, 0.0), 0, self.leash.edges)  # beside an edge: further in
        self.aside = x - at[0], y - at[1]

    def place_sprinkler(self, ctx):
        mx, my = self.middle
        self.walk_offset(ctx, mx, my)
        if self.sprinkler_type in STEPS:
            self.place_group(ctx)
            self.step(ctx, -self.stands[0], -self.stands[1])
        else:
            ctx.controller.tap(self.sprinkler_key, 0.05)
        ctx.controller.wait(0.4)  # let it land before walking off
        self.walk_offset(ctx, -mx, -my)
        note(ctx, "sprinkler", key=self.sprinkler_key, at=(round(mx, 1), round(my, 1)))

    def one_cycle(self, ctx):
        """One round. Returns why to leave when that broke it off, else None."""
        c = ctx.controller
        if self.click:
            if getattr(ctx, "aim_mouse", None):
                ctx.aim_mouse()
            c.down("lmb")
        try:
            self.pattern_once(ctx)
        except LeaveRound as e:
            return str(e)
        finally:
            if self.click:
                c.up("lmb")

    def hands(self, ctx):
        leave = (lambda: self.leave_now(ctx)) if self.watch or self.lookout else None
        if self.leash and self.lookout:
            course = self.course if self.above else None
            hands = WalkingHands(ctx.walker, self.track, self.leash, leave, self.lookout, course, self.above)
        else:
            hands = LeashedHands(ctx.walker, self.track, self.leash, leave) if self.leash else \
                Hands(ctx.walker, self.track, leave)
        hands.places = bool(self.sprinkler_key) and self.sprinkler_type not in STEPS  # all of those stand already
        return hands

    def pattern_once(self, ctx):
        if self.ahk:
            hands = self.hands(ctx)
            try:
                self.ahk.run(hands, size=self.size, reps=self.reps, invert_fb=self.setup.invert_fb,
                             invert_lr=self.setup.invert_lr)
            except LeaveRound:  # the pattern's camera turns are undone by now, but not its zooming in
                if hands.zoomed:
                    ctx.walker.zoom_out()
                raise
        elif self.leash:
            hands = self.hands(ctx)
            try:
                if self.moves:
                    run_pattern(hands, self.directions, self.moves)
                else:
                    hands.rest(STAND_S)
            finally:
                hands.finish()  # WalkingHands keep the last step's keys down until the next one
            if self.lookout:
                self.leash.new_round()
                self.begin_from(self.goal())
                return
            if math.dist(self.track.place, self.goal()) > 1.5:  # steps were cut, or a glimpse showed it elsewhere
                self.go(ctx, self.goal())
            self.leash.new_round()
        else:
            leave = [lambda: self.leave_now(ctx)] if self.watch else []
            if not self.moves:
                ctx.controller.wait(STAND_S)
            why = run_pattern(ctx.walker, self.directions, self.moves, *leave)
            if why:
                raise LeaveRound(why)

    def to_leaving_spot(self, ctx):
        """Back to the setup's sprinkler spot, where Natro's way home starts from. (2026-12-22, Rose: from 8
        tiles further left its first steps went over the field's edge, and no way home worked from there.)"""
        if not self.track:
            return
        if not self.track.sight and self.track.unseen(ctx.controller.clock.now()) > LOST_S:
            self.place_by_field(ctx)  # the way home counts on it
        now, looked = ctx.controller.clock.now(), self.track.last_hard
        # A round broken off had no good look at its end yet (hold_place)
        self.track.glance(now, force=True, hard=self.track.unseen(now) > 6 and (looked is None or now - looked > 15))
        x, y = self.track.place
        self.step(ctx, self.leave_from[0] - self.stands[0] - x, self.leave_from[1] - self.stands[1] - y)

    def go_home(self, ctx, bag=None):
        ctx.state["field_here"] = self.field
        self.to_leaving_spot(ctx)
        self.look_again(ctx)
        self.watch_no_more(ctx)
        self.leave(ctx, bag)

    def leave(self, ctx, bag):
        """From where the way home begins: that way, or nowhere yet."""
        if self.may_go_on and self.may_go_on(ctx, self.left_for, bag):
            self.out = {"bag": bag, "start": self.stands_at()}
            return
        walk_home(ctx, bag=bag)
        ctx.state["need_convert"] = True

    def stands_at(self):
        """Where the way home begins, seen from the field's middle in our own way of facing."""
        if not self.ahk:
            return self.leave_from
        leave = spin(self.leave_from, self.setup.turns)  # it is told in the view the pattern would run in
        return spin(tuple(s + a - m for s, a, m in zip(self.spot, leave, self.field_middle)), self.view)

    def look_again(self, ctx, looks=4):
        """On the leaving spot: the look before the walk there (to_leaving_spot) may have shown the sprinkler far from
        where it was counted, which one look alone doesn't settle. From another place a second one does."""
        track = self.track
        if not track or not track.doubt:
            return
        spot = [a - b for a, b in zip(self.leave_from, self.stands)]
        x, y = spot[0] - track.x, spot[1] - track.y
        track.x, track.y = spot
        track.doubt = track.doubt[0] + x, track.doubt[1] + y
        if math.hypot(x, y) < 2:  # from the same place it would only be seen again
            self.go(ctx, (spot[0] + (4 if spot[0] < 0 else -4), spot[1]))
        for _ in range(looks):
            if track.glance(ctx.controller.clock.now(), force=True):
                break
            ctx.controller.wait(0.2)
        self.step(ctx, spot[0] - track.x, spot[1] - track.y)


def turn(ctx, presses):
    """Turn the camera (right positive) and remember it, so every way home can turn it back."""
    presses = (presses + 3) % 8 - 3  # the short way round: -3 .. 4
    if presses:
        ctx.walker.rotate(presses)
        ctx.state["turned"] = (ctx.state.get("turned", 0) + presses) % 8


def turn_back(ctx):
    """Back to the way the routes expect: facing away from the hives."""
    if ctx.state.get("turned"):
        turn(ctx, -ctx.state["turned"])
        ctx.controller.wait(0.1)  # what is read next must show the camera turned
    ctx.state["turned"] = 0


class RotationTask(Task):
    """Several fields in turn, each for its own gather time, home in between (Natro's field slots). A field
    that fails is tried again on its next turn; the others carry on meanwhile. One to stay away from is left out."""

    name = "fields in turn"
    priority = 1
    max_failures = 12
    rest_s = GatherTask.rest_s

    def __init__(self, gathers):
        self.gathers, self.at = list(gathers), 0

    def ready(self, ctx):
        return not ctx.state.get("need_convert")

    def run(self, ctx):
        away = left_alone(ctx)
        for _ in self.gathers:
            gather = self.gathers[self.at % len(self.gathers)]
            self.at += 1
            if gather.field not in away:
                break
        note(ctx, "turn", field=gather.field, minutes=gather.max_s / 60)
        gather.run(ctx)


class OneFieldTask(Task):
    """One field for the whole run, and another one for as long as the first is to be left alone."""

    priority = 1
    rest_s = GatherTask.rest_s

    def __init__(self, gather, meanwhile):
        self.gather, self.meanwhile, self.name = gather, meanwhile, gather.name

    def ready(self, ctx):
        return self.gather.ready(ctx)

    def run(self, ctx):
        gather = self.gather
        if gather.field in left_alone(ctx):
            gather = self.meanwhile
            note(ctx, "turn", field=gather.field, minutes=gather.max_s / 60)
        gather.run(ctx)


TURN_S = 2700  # so far behind at most: a kind of quest that had nothing to do for hours doesn't get them all at once


def took_its_turn(ctx, quest, seconds):
    """Count a stay for the kind of quest it was for: Beesmas or the givers' (quests.shared)."""
    if quest:
        times = ctx.state.setdefault("turns", {True: 0.0, False: 0.0})
        kind = of_beesmas(quest)
        times[kind] = min(times[kind] + seconds, times[not kind] + TURN_S)


def beesmas_turn(ctx):
    """Whether the Beesmas quests had less time in the fields so far than the givers'."""
    times = ctx.state.get("turns") or {True: 0.0, False: 0.0}
    return times[True] < times[False]


def part_in_words(plan):
    """"Polar Bear: Ladybug Poppers: Defeat 30 Ladybugs in Strawberry"."""
    if not plan.objective:
        return f"to {plan.giver}" + (f" with {plan.quest.title}" if plan.quest else " for a quest")
    what = re.split(r"\s+[\d.,]+\s*/", plan.objective.text)[0].rstrip(". ")
    return f"{plan.quest.title}: {what}" + (f" in {plan.field}" if plan.field else "")


# One of it for all its fields together: beaten in one, or not there, it isn't in the others either (in the log of 14 visits
# up to 2026-12-29, none of the 6 to the Pumpkin Patch right after the Cactus Field brought one)
ROAMS = {"werewolf"}


class QuestTask(Task):
    """Work on quests: read the menu at the hive, go to the best field for the next one, and look again.

    With nothing to do for a quest (all done, or their mobs aren't back yet) it gathers in the chosen field
    for a while. read(ctx, only=None) gives the quests (None: couldn't read; only: stop after that title),
    plan(quests, ctx) the next quests.Plan or None, make_gather(field, minutes, check, wish) a GatherTask (minutes
    None: the field's own gather time; wish: the kinds of tokens the quest needs, or None).

    trips: {"turn_in" | "ant" | "booster": trip(ctx, plan) -> True if it worked}, for plans that aren't
    gathering (errands.py). Without them those plans don't come up. auto: the givers whose finished quests
    are turned in here; the others' are reported and left to the player. hands_in(quest): whether this finished one is
    turned in here, if it goes by more than that.

    make_watch(quest title, objective): the quests.QuestWatch that keeps the menu open during a stay for that
    objective. Without one, and when it gives up, check() reads the whole menu every 3 minutes.

    errand(ctx): why to go home for something else now (a dispenser is ready), or None.

    meanwhile: the field instead of the chosen one for as long as that is to be left alone.

    waits(quests, ctx): quests.waiting for them, for the log and to tell whether there is anything to wait for.

    pin(quests, plan): before a stay for plan, pins that quest and the givers' to the screen (pinned.Tracker).

    order(quests, ctx): easiest.order for them, or []: how long each still takes, for the log. paces: the easiest.Paces
    that learns from the stays.

    upcoming(quests, ctx): quests.upcoming for them, with the quests side by side (quest_order "tasks"). Then every stay
    is a part of its own: it ends when something of a lower Plan.stage can be done, as mobs that are back.

    to_hand_in(quests, ctx): the finished ones of them that a talk can hand in right now. One that gets finished during
    a stay for another ends it, and at the hive that goes before the dispensers and the planters (ready).

    ways: whether the character goes from one field straight on to the next (onward.py) while nothing calls it home:
    calls_home(ctx) says why it does. glance(): the quests by the pinned list alone, or None. knows(quests, title,
    objective): told what a stay has shown, see pinned.Tracker.knows. keep_mobs(ctx): saves when the mobs were beaten.

    make_fight(field, check): a fight.FightTask, for a visit only for mobs. parts(quests, ctx): quests.upcoming for them,
    whatever the order: with another part to be done in the mob's field it gathers there for that one instead, and the
    mobs are beaten on the way. Without make_fight it gathers for mob_minutes."""

    name = "quests"
    priority = AFTER_ALL = 1
    HAND_IN_FIRST = 5.5  # after the honey and the hunt at night, before the dispensers (errands.py) and the planters
    max_failures = 12  # one field's trouble shouldn't end quest work; the field itself is left out after 2
    rest_s = 600       # nor should trouble everywhere: left out for good, it stood on the pad for the rest of the run
    FORGIVE_S = 600
    MOST_S = 3600  # what keeps failing (a field, a talk) is tried less and less, but at least this often
    LOOKS = 3      # at a quest menu that can't be read, LOOK_GAP_S apart
    LOOK_GAP_S = 4
    TOLD = 4       # parts of the quests that the log names as the next ones
    STAY_S = 600   # so long in a field at least, before an errand or a menu that couldn't be read ends the stay
    LAST_S = 300   # before the run's end: no use in going anywhere else any more
    LEAST_S = 120  # so long at least, with the way there, before a stay ends for a part that comes first
    NO_USE_S = 900  # for one that it ended for and that then wasn't done, it doesn't end again; nor goes such a talk first
    FIGHT_S = 45   # so long in a field and its mobs are beaten (fight.py)
    WAIT_S = 480   # so long at least a stay that fills the time goes on when mobs are back: else the bag never fills
    ON_MOST, ON_S = 8, 1500  # so many fields in one go, and for so long, before the menu is looked at again at the hive
    AGAIN_S = 600  # a mob that a visit didn't beat, or that wasn't back yet: once this soon, then after its usual time
    TELL_S = 900   # a talk in an earlier run: by then the player may have handed the quest in, and counted it

    def __init__(self, read, plan, make_gather, fallback, minutes=10, mob_minutes=3, trips=None, auto=(),
                 stuck=None, make_watch=None, errand=None, meanwhile=None, waits=None, hands_in=None, pin=None,
                 order=None, paces=None, upcoming=None, to_hand_in=None, make_fight=None, parts=None, ways=False,
                 calls_home=None, glance=None, knows=None, keep_mobs=None):
        self.ways, self.calls_home, self.glance = ways, calls_home or (lambda ctx: None), glance or (lambda: None)
        self.knows, self.keep_mobs = knows or (lambda quests, title, objective: None), keep_mobs or (lambda ctx: None)
        self.astray = {}  # (from, to) -> hops there that ended somewhere else
        self.order, self.paces, self.told_order = order, paces, None
        self.upcoming = upcoming
        self.make_fight, self.parts = make_fight, parts or (lambda quests, ctx: [])
        self.unbeaten = set()  # (mob, field) of visits that brought nothing
        self.to_hand_in = to_hand_in or (lambda quests, ctx: [q for q in quests if q.done and self.hands_in(q)])
        # What the last stay ended for before its time: (key of a part, the stage of the stay's plan), or (title of a
        # finished quest, None)
        self.left_for = None
        self.no_use = {}       # such a one that wasn't done then -> until when no stay ends for it
        self.not_first = 0.0   # until then no talk goes before the dispensers: the last one that did failed
        self.pin = pin or (lambda quests, plan: None)
        self.hands_in = hands_in or (lambda quest: quest.turn_in_to in self.auto)
        self.read, self.plan, self.make_gather, self.make_watch = read, plan, make_gather, make_watch
        self.waits = waits or (lambda quests, ctx: [])
        self.trips, self.auto, self.stuck, self.errand = trips or {}, set(auto), stuck, errand
        self.fallback, self.meanwhile, self.minutes, self.mob_minutes = fallback, meanwhile, minutes, mob_minutes
        self.quests, self.told = [], set()
        self.stays = {}  # (quest, objective) -> [how far it was at the last start, starts without progress, aside until]
        # Left as done by the watch, which goes by the boxes' colours too. Listed as unfinished all the same, by the
        # words alone: another stay without the watch, or it would walk there and straight back again and again
        self.doubted = set()
        self.once_more = set()  # set aside, and taken again before the hour was over; not again until it gets further
        self.field_failures = {}  # field -> [failures in a row, time of the last]
        self.in_vain = {}  # giver -> talks in a row that brought nothing new
        self.none_seen = {}  # giver -> the talk after which a look showed no quest of his at all
        self.called = self.undone = None  # the errand a stay last ended for; one that nobody did after that

    def ready(self, ctx):
        if ctx.state.get("need_convert"):
            return False
        self.priority = self.HAND_IN_FIRST if self.hand_in_waits(ctx) else self.AFTER_ALL
        return True

    def hand_in_waits(self, ctx):
        """Whether a quest is known to be finished that a talk can hand in now."""
        return ctx.controller.clock.now() >= self.not_first and bool(self.quests and self.to_hand_in(self.quests, ctx))

    def time_passed(self, seconds):
        self.not_first -= seconds
        self.no_use = {what: until - seconds for what, until in self.no_use.items()}
        for stay in self.stays.values():
            stay[2] -= seconds
        for failure in self.field_failures.values():
            failure[1] -= seconds

    def look(self, ctx):
        for again in range(self.LOOKS):  # one look that failed isn't worth ten minutes in the chosen field
            if again:
                ctx.controller.wait(self.LOOK_GAP_S)
            quests = self.read(ctx)
            if quests is not None:
                break
        talks = self.talks(ctx)
        # An unfinished quest doesn't go away by itself, and a giver has a new one after the old: look again before
        # believing anything else
        gone = {q.title for q in self.quests if not q.done} - {q.title for q in quests or []} \
            or set(talks) - {q.turn_in_to for q in quests or []}
        if quests is not None and gone:
            again = self.read(ctx)
            if again and len(again) >= len(quests):
                quests = again
        if quests is None:
            note(ctx, "warn", task=self.name, message="couldn't read the quest menu")
            return False
        self.quests = quests
        for giver, talk in talks.items():
            self.settle_talk(ctx, giver, *talk)
        held = held_back(quests)
        for q in quests:
            if q.done and q.title not in self.told:
                self.told.add(q.title)
                first = held.get(q.turn_in_to) if self.hands_in(q) else None
                note(ctx, "quest", done=q.title, message=f"finished: not handed in, as {first} may cost you something: "
                     "turn that one in yourself first" if first else "finished" if self.hands_in(q) else
                     "finished: turn it in yourself")
        for title, text in self.stuck(quests) if self.stuck else []:
            if (title, text) not in self.told:
                self.told.add((title, text))
                note(ctx, "quest", needs_you=title, objective=text)
        return True

    @staticmethod
    def talks(ctx):
        """The talks about a finished quest whose outcome isn't known yet (errands.ErrandState.talks)."""
        talks = getattr(getattr(ctx, "errands", None), "talks", None)
        return talks() if talks else {}

    def settle_talk(self, ctx, giver, quest, when, in_this_run):
        """The macro talked to this giver about a finished quest: does the menu show that it was handed in? Then it is
        told once to whoever counts them (ctx.handed_in; the tracker's Quests tab). Better one missed than one counted
        twice: what isn't clear waits for the next good look."""
        def warn(message):
            note(ctx, "warn", task=self.name, message=f"{giver}: {quest}: {message}")
        if not in_this_run and not 0 <= ctx.now() - when <= self.TELL_S:
            ctx.errands.talk_settled(giver)
            warn("talked about in an earlier run, too long ago to tell whether the macro handed it in; not counted")
            return
        gone = handed_in(self.quests, giver, quest)
        if gone is None:
            return
        # No quest of his at all: he had no new one, or the menu was cut short and the old one is further down, to be
        # handed in and counted later. The next look has to say so too
        # (And always for one of Beesmas: his other quest is there all the same)
        if gone and self.none_seen.get(giver) != when and \
                (of_beesmas(Quest("", quest)) or not any(q.turn_in_to == giver for q in self.quests)):
            self.none_seen[giver] = when
            return
        settled = ctx.errands.talk_settled(giver)  # first: whatever happens next, it isn't counted a second time
        if not gone:
            warn("still in the quest menu, so it wasn't handed in")
        elif not settled:
            warn("handed in, but bss_macro_state.json can't be written; not counted")
        else:
            note(ctx, "handed_in", giver=giver, quest=quest)
            count = getattr(ctx, "handed_in", None)
            try:
                if count:
                    count(giver, quest)
            except OSError as e:
                warn(f"handed in, but the tracker's list of them can't be written ({e})")

    @staticmethod
    def _key(quest, objective):
        return quest.title, re.sub(r"[^a-z]", "", re.split(r"\d[\d.,]*\s*/", objective.text.lower())[0])

    def getting_nowhere(self, ctx, plan):
        """Before a stay for an objective: did the last two for it bring anything? Some depend on the player's
        bees (goo, Rage tokens). If not it is set aside for an hour, so that the other quests get their turn."""
        have, key = plan.objective.have, self._key(plan.quest, plan.objective)
        if have is None and key not in self.doubted or plan.objective.kind == "mob":  # not read, or the mob wasn't there
            return False
        before, still, _until = self.stays.get(key, (None, 0, 0.0))
        still = still + 1 if before == have else 0
        if not still:
            self.once_more.discard(key)
        aside = still >= 2
        self.stays[key] = [have, 0 if aside else still, ctx.controller.clock.now() + 3600 if aside else 0.0]
        if aside:
            note(ctx, "quest", quest=plan.quest.title, objective=plan.objective.text,
                 message="no progress in two stays; set aside for an hour")
        return aside

    def set_aside_longest(self, ctx):
        """With nothing else to do and nothing to wait for: a Plan for the objective set aside longest ago, before its
        hour is over, or None. Only once until it gets any further. Some never do (goo, with bees that make none): those
        get this one stay more and then one an hour, and the chosen field the time between, which at least is of use."""
        now = ctx.controller.clock.now()
        for key in sorted((k for k, s in self.stays.items() if s[2] > now and k not in self.once_more),
                          key=lambda k: self.stays[k][2]):
            until, self.stays[key][2] = self.stays[key][2], 0.0
            plan = self.next_plan(ctx)
            if plan is not None:
                if getattr(plan, "action", "gather") != "gather":  # a trip that got possible just now: not its stay
                    self.stays[key][2] = until
                    return plan
                self.once_more.add(key)
                self.getting_nowhere(ctx, plan)  # counts this stay
                return plan
            self.stays[key][2] = until  # not in the menu any more, or its field is to be left alone
        return None

    def without_stalled(self, now, quests=None):
        """The quests, less the objectives set aside. aside says how many: a quest that lacks one isn't finished, but
        it was read."""
        out = []
        for q in self.quests if quests is None else quests:
            left = [o for o in q.objectives if now >= self.stays.get(self._key(q, o), (0, 0, 0.0))[2]]
            out.append(q if len(left) == len(q.objectives) else
                       replace(q, objectives=left, boxes=max(q.boxes or 0, len(q.objectives)),
                               aside=len(q.objectives) - len(left)))
        return out

    def trip(self, ctx, plan):
        """Turn a quest in and take the next, fight ants, use a booster. There and home again."""
        note(ctx, "quest", quest=plan.quest.title if plan.quest else None, action=plan.action,
             giver=plan.giver, colour=plan.colour)
        worked = self.trips[plan.action](ctx, plan)
        note(ctx, "trip", action=plan.action, giver=plan.giver, colour=plan.colour, worked=bool(worked))
        if plan.action != "turn_in" or not worked:
            return
        self.not_first = 0.0
        if plan.quest:  # it can come round again, and starting at 0 once more is no standing still
            for key in [k for k in self.stays if k[0] == plan.quest.title]:
                del self.stays[key]
                self.once_more.discard(key)
        before = {q.title for q in self.quests}
        if not self.look(ctx):
            self.quests = []  # the finished quest is gone from the menu: don't go by the old list
            return
        theirs = [q for q in self.quests if q.turn_in_to == plan.giver]
        # A Beesmas quest comes only once, and often there is no other after it
        seasonal = plan.quest and of_beesmas(plan.quest) and handed_in(self.quests, plan.giver, plan.quest.name)
        if seasonal or theirs and not any(q.done for q in theirs):
            self.doubted.clear()  # the same quest can come round again
            self.in_vain.pop(plan.giver, None)
            for q in theirs:
                if not q.done:
                    self.told.discard(q.title)  # the same quest can come round again
            new = [q for q in self.quests if q.title not in before] if seasonal else theirs
            note(ctx, "quest", new=", ".join(q.title for q in new) or None)
            return
        # Talked, and still nothing new (or the menu misread): not straight back there, and later each time
        note(ctx, "warn", task=self.name, message=f"talked to {plan.giver}, but the quest menu shows no new quest")
        self.in_vain[plan.giver] = times = self.in_vain.get(plan.giver, 0) + 1
        ctx.errands.mark(f"giver:{plan.giver}", ctx.now(), wait=min(self.MOST_S, 600 * 2 ** (times - 1)))

    def ahead(self, ctx, field):
        """ctx as next_plan wants it to tell, during a stay in this field, what would come next: changing it changes
        nothing of the run's, so the watch's thread can ask as well. A mob of this field is fought right here."""
        now, ahead = ctx.controller.clock.now(), copy.copy(ctx)
        ahead.state = {**ctx.state, "mob_visits": {**(ctx.state.get("mob_visits") or {}),
                                                   **{(mob, field): now for mob in load_data()["mobs"]}}}
        return ahead

    def key_of(self, plan):
        return self._key(plan.quest, plan.objective) if plan.objective else (plan.action, plan.giver)

    def comes_first(self, ctx, since, plan, field):
        """Why to end the stay for this plan that began at `since`: a part of a lower stage can be done now, or None."""
        now = ctx.controller.clock.now()
        if not self.upcoming or now - since < self.LEAST_S:
            return None
        found = self.next_plan(self.ahead(ctx, field))
        if self.can_wait(found, now - since):
            return None
        if found is None or found.stage >= plan.stage or self.no_use.get(self.key_of(found), 0.0) > now:
            return None
        self.left_for = self.key_of(found), plan.stage
        return f"back to the quests: {found.why}"

    def can_wait(self, plan, stayed):
        """Whether the mobs of this plan can wait until the stay that fills the time has lasted WAIT_S."""
        objective = getattr(plan, "objective", None)
        return bool(self.ways and objective and objective.kind == "mob" and stayed < self.WAIT_S)

    def still_best(self, ctx, plan, field, watch):
        """Whether the stay for this plan, whose time is up, would be the next one again."""
        got, quests = getattr(watch, "progress", None), self.quests
        if got and got[0] is not None:
            better = [replace(o, have=got[0]) if o is plan.objective else o for o in plan.quest.objectives]
            quests = [replace(q, objectives=better) if q.title == plan.quest.title else q for q in quests]
        found = self.next_plan(self.ahead(ctx, field), quests)
        return found is not None and (self.key_of(found), found.field) == (self.key_of(plan), field)

    def finished_beside(self, ctx, plan, listed):
        """The title of a quest that the pinned list (or the menu) says is finished, other than the plan's, and that can
        be handed in now, or None. Changes nothing, as ahead."""
        now = ctx.controller.clock.now()
        for p in listed:
            if not p.done or p.title == plan.quest.title:
                continue
            after = self.with_finished(p)
            for q in self.to_hand_in(after, ctx) if after else ():
                if pinned.named([q], p.title) and self.no_use.get(q.title, 0.0) <= now:
                    return q.title
        return None

    def with_finished(self, seen):
        """The quests as known, with this one as it was just seen: finished. None if that can't be told."""
        old = pinned.named(self.quests, seen.title)
        new = pinned.update([old], [seen]) if old else None
        return new and [new[0] if q is old else q for q in self.quests]

    def next_plan(self, ctx, quests=None):
        """What to do now for a quest, going by the last look at the menu and by the time."""
        now = ctx.controller.clock.now()
        # Longer each time: every try of a field that can't be reached ends the stay in the chosen field
        ctx.state["quest_blocked"] = left_alone(ctx) | {
            f for f, (n, t) in self.field_failures.items()
            if n >= 2 and now - t < min(self.MOST_S, self.FORGIVE_S * 2 ** (n - 2))}
        return self.plan(self.without_stalled(now, quests), ctx)

    def time_left(self, ctx, quest=None):
        """Log the order of the quests' parts when it is another than the last time, and return how long
        this one still takes: "about 12 min", or None when the time isn't what they go by."""
        quests = self.without_stalled(ctx.controller.clock.now())
        if self.upcoming:
            plans = self.upcoming(quests, ctx)[:self.TOLD]
            keys = [self.key_of(p) for p in plans]
            if keys and keys != self.told_order:
                self.told_order = keys
                note(ctx, "quest", message="next: " + ", then ".join(map(part_in_words, plans)))
        if not self.order:
            return None
        from bss.macro import easiest
        return next((easiest.about(x.minutes) for x in self.order(quests, ctx) if quest and x.quest.title == quest.title), None)

    def fights(self, plan):
        """Whether this is a visit only for mobs. Rage tokens have to be picked up: those take an ordinary stay."""
        return bool(self.make_fight and plan and plan.objective and plan.objective.kind == "mob"
                    and plan.objective.mob != ANY_MOB)

    def gathers_here(self, ctx, plan):
        """Instead of a visit for mobs: the plan for another part of the quests that is done in that field anyway."""
        if not self.fights(plan):
            return None
        for p in self.parts(self.without_stalled(ctx.controller.clock.now()), ctx):
            if p.field == plan.field and p.objective.kind != "mob" and not self.getting_nowhere(ctx, p):
                return p
        return None

    def guards(self, mob, field):
        """How many of a mob a visit finds in a field."""
        from bss.macro import easiest
        return easiest.GUARDS.get((mob, field), 1)

    def others_too(self, mob, field):
        """Whether a quest asks for another mob that guards this field too."""
        mobs = load_data()["mobs"]
        return any(o.mob in mobs and o.mob not in (mob, ANY_MOB) and not o.done and field in mobs[o.mob]["fields"]
                   for q in self.quests for o in q.objectives)

    def sooner(self, mob, field, more):
        """How many seconds before its usual time a mob is to be looked for again. more: how many a visit brought."""
        if more != 0 or (mob, field) in self.unbeaten:
            self.unbeaten.discard((mob, field))
            return 0
        self.unbeaten.add((mob, field))
        return max(0, load_data()["mobs"][mob]["respawn"] * 60 - self.AGAIN_S)

    def called_away(self, ctx, since):
        """Why to end a stay in a field that began at `since` for something that isn't gathering, or None."""
        long_enough = ctx.controller.clock.now() - since >= self.STAY_S
        why = self.errand(ctx) if self.errand and long_enough else None
        if not why or why == self.undone:
            return None
        self.called = why
        return why

    def met(self, ctx, field, since, over=False):
        """The mobs that guard a field are fought in any stay there, whatever it is for. Note when each was last beaten
        during this one: not home and here again for one that isn't there any more, for this quest or the next.
        It takes as long as a stay for it, from when it is back. Returns the ones beaten since the last call.
        over: the stay is. One that came back near its end counts too, but not if the whole stay was that short."""
        now, visits, beaten = ctx.controller.clock.now(), ctx.state.setdefault("mob_visits", {}), set()
        fight = self.FIGHT_S if self.make_fight else self.mob_minutes * 60
        for mob, info in load_data()["mobs"].items():
            if field in info["fields"]:
                last, respawn = visits.get((mob, field)), info["respawn"] * 60
                least = 0 if over and now - since >= fight else fight
                back = since if last is None else max(since, last + respawn)
                while back + least <= now:
                    visits[(mob, field)] = min(now, back + fight)
                    beaten.add(mob)
                    back += fight + respawn
        return beaten

    def something_to_do(self, ctx, since, read, here):
        """Why to end a stay in the chosen field, where nothing could be done for a quest when it began: by now a mob
        is back, a trip is possible again, or a field or an objective that was left alone gets another try. (2026-12-23:
        45 minutes in Pine Tree without another thought.) The menu isn't read for that, except after a mob that a quest
        asks for was beaten here: that may have finished it. read: it could be, before.
        here: the field; a mob that is back in this one is no reason to leave."""
        now, end = ctx.controller.clock.now(), getattr(ctx, "deadline", None)
        if end is not None and end - now < self.LAST_S:
            return None
        beaten = self.met(ctx, here, since)
        for i, q in enumerate(self.quests):
            if any(o.mob in beaten and not o.done for o in q.objectives):
                self.quests[i] = next((x for x in self.read(ctx, q.title) or [] if x.title == q.title), q)
        visits = ctx.state["mob_visits"]
        ctx.state["mob_visits"] = {**visits, **{(mob, here): now for mob in load_data()["mobs"]}}
        try:
            plan = self.next_plan(ctx)
        finally:
            ctx.state["mob_visits"] = visits
        if self.can_wait(plan, now - since):
            return None
        if plan is not None:
            return f"back to the quests: {plan.why}"
        return None if read or now - since < self.STAY_S else "another look at the quest menu"

    def is_over(self, title, plan):
        """This quest was seen to be finished during the stay (None: none was). At the hive it is handed in first."""
        quest = title and next((q for q in self.quests if q.title == title), None)
        if quest and not quest.done:
            done = replace(quest, objectives=[replace(o, done=True, have=o.need) for o in quest.objectives],
                           boxes=len(quest.objectives), aside=0)
            self.quests = [done if q is quest else q for q in self.quests]
            if plan is None or title != plan.quest.title:
                self.left_for = title, None

    def was_it_so(self, plan, now):
        """The last stay ended for something that comes first: is that done now? If not, no other ends for it soon."""
        (what, stage), self.left_for = self.left_for or (None, None), None
        if what is None:
            return
        in_vain = plan is None or self.key_of(plan) != what and plan.stage >= stage if stage is not None else \
            any(q.title == what and not q.done for q in self.quests)
        if in_vain:
            self.no_use[what] = now + self.NO_USE_S

    def run(self, ctx):
        # Errands come before this task. One that is still open after a stay ended for it isn't being done (the engine
        # lets a task rest after 5 failures): not home for it again after every 10 minutes. Unless another one was done
        # instead, which got ready on the way home and goes first
        if ctx.state.pop("dispenser_done", False) or self.called and self.errand(ctx) != self.called:
            self.called = None
        self.undone = self.called
        if self.hand_in_waits(ctx):
            self.not_first = ctx.controller.clock.now() + self.NO_USE_S  # if that talk fails; trip takes it back
        read = self.look(ctx)
        if self.paces and read:
            self.paces.read(self.quests)
        began, went = ctx.controller.clock.now(), 0
        gather = self.part(ctx, read)
        while gather is not None and getattr(gather, "out", None):
            went += 1
            over = went >= self.ON_MOST or ctx.controller.clock.now() - began >= self.ON_S
            plan = self.go_on(ctx, gather, "another look at the quest menu" if over else None)
            if plan is None:
                return
            gather = self.part(ctx, True, plan)

    def go_on(self, ctx, gather, home=None):
        """The character still stands in the field of the last stay. The Plan for the next one, with the way there begun, or
        None: then it has gone home. home: why it has to."""
        here, at = gather.field, gather.out
        gather.out, plan, way = None, None, None
        seen = None if home else self.glance()
        if seen is not None:
            self.quests = list(seen)
        home = home or hop_wanted(ctx) and HOP or self.errand and self.errand(ctx) or self.calls_home(ctx)
        if not home and self.to_hand_in(self.quests, ctx):
            home = "a quest is finished"
        if not home:
            plan, way = self.next_field(ctx, here, at["start"])
            home = None if plan else "nothing for a quest in another field"
        if home:
            walk_home(ctx, bag=at["bag"])
            ctx.state["need_convert"] = True
            return None
        note(ctx, "onward", here=here, to=plan.field, how="on foot" if way else "by the hives")
        if way:
            ctx.state["way_on"] = way
            return plan
        turn_back(ctx)
        steps, from_ramp = onward.home_as_far_as_the_row(ctx.runner.route(way_home(here)))
        try:
            ctx.state["where"] = "walking"
            ctx.runner.run(way_home(here), 0, steps)
        except (RouteFailed, RouteError) as e:
            note(ctx, "warn", message=f"on the way from {here} to {plan.field}: {e}")
            ctx.state["field_here"] = None
            off_course(ctx, f"the way from {here} to {plan.field} went wrong")
            walk_home(ctx, bag=at["bag"])
            ctx.state["need_convert"] = True
            return None
        ctx.state["field_here"], ctx.runner.on_row = None, onward.slot_for(from_ramp)
        return plan

    def next_field(self, ctx, here, start):
        """(Plan, the hop there or None: by the hives) for the next stay, or (None, None). Of mobs that are to be beaten
        next, those come first that stand in a field beside this one."""
        plan = self.next_plan(ctx)
        while plan is not None and getattr(plan, "action", "gather") == "gather" and self.getting_nowhere(ctx, plan):
            plan = self.next_plan(ctx)
        if plan is None or getattr(plan, "action", "gather") != "gather" or not plan.objective:
            return None, None
        plans = [plan]
        if plan.objective.kind == "mob" and self.upcoming:
            plans += [p for p in self.upcoming(self.without_stalled(ctx.controller.clock.now()), ctx)
                      if p.stage == plan.stage and p.objective and p.objective.kind == "mob"]
        for p in plans:
            if p.field == here:
                return p, {"to": here, "by": None}
            found = onward.hop(here, p.field) if self.astray.get((here, p.field), 0) < onward.TRIES else None
            if found:
                return p, {**found, "to": p.field, "from": here, "start": start}
        if onward.home_as_far_as_the_row(ctx.runner.route(way_home(here))) is None:
            return None, None
        return plan, None

    def stays_out(self, ctx, why, bag):
        """Whether a stay that is over ends right in the field, for go_on."""
        state, end = ctx.state, getattr(ctx, "deadline", None)
        if bag is None or not state.get("full_only") or state.get("bag_full") or why in ("bag full", "run time", NIGHT, HOP):
            return False
        return bag < FULL_BAG and not left_alone(ctx) and (end is None or end - ctx.controller.clock.now() > self.LAST_S)

    def learn(self, ctx, plan, gather):
        """What the stay has shown of its objective, which the next look need not find out once more."""
        watch = getattr(gather, "watch", None)
        done = bool(getattr(watch, "done", None)) and not getattr(watch, "called", False) and \
            getattr(gather, "left_for", None) == "quest objective done"
        got = getattr(watch, "progress", None)
        quest = pinned.named(self.quests, plan.quest.title)
        old = quest and next((o for o in quest.objectives if pinned.asks(o) == pinned.asks(plan.objective)
                              and o.need == plan.objective.need), None)
        if not old:
            return
        have = old.need if done else max(got[0], old.have or 0) if got and got[0] is not None else old.have
        new = replace(old, have=have, done=old.done or done)
        self.quests = [replace(q, objectives=[new if o is old else o for o in q.objectives]) if q is quest else q
                       for q in self.quests]
        self.knows(self.quests, quest.title, plan.objective if done else None)

    def part(self, ctx, read, plan=None):
        """One thing for a quest: a stay in a field, or a trip. plan: what was settled already (go_on). Returns the task of
        the stay, or None after a trip."""
        now, settled = ctx.controller.clock.now(), plan
        plan = plan or self.next_plan(ctx)
        self.was_it_so(plan, now)
        while not settled and plan is not None and getattr(plan, "action", "gather") == "gather" and self.getting_nowhere(ctx, plan):
            plan = self.next_plan(ctx)
        if plan is None:
            waits = self.waits(self.quests, ctx)
            if all(left is None for _quest, _what, left in waits):
                plan = self.set_aside_longest(ctx)
        plan = self.gathers_here(ctx, plan) or plan
        left = self.time_left(ctx, plan and plan.quest)
        if plan is None:
            field, minutes = self.fallback, self.minutes
            if self.meanwhile and field in ctx.state["quest_blocked"] and (
                    field in left_alone(ctx) or self.meanwhile not in ctx.state["quest_blocked"]):
                field = self.meanwhile
            why = "the quest menu couldn't be read" if not read and not self.quests else in_words(waits)
            note(ctx, "quest", message="nothing to do for a quest right now", field=field, **({"why": why} if why else {}))
            if any(what == UNSURE for _quest, what, _left in waits):  # a chosen giver's: soon another look
                read = False
        elif getattr(plan, "action", "gather") != "gather":
            self.trip(ctx, plan)
            return None
        else:
            note(ctx, "quest", quest=plan.quest.title, field=plan.field, **({"left": left} if left else {}),
                 objective=plan.objective.text)
            field = plan.field
            minutes = self.mob_minutes if plan.objective.kind == "mob" else self.minutes
        self.pin(self.quests, plan)

        def ends():
            """Asked by the watch's thread."""
            return self.errand and self.called_away(ctx, now) or self.comes_first(ctx, now, plan, field)

        def check(ctx):
            why = self.called_away(ctx, now)
            if why or plan is None:
                return why or self.something_to_do(ctx, now, read, field)
            quests = self.read(ctx, plan.quest.title) or []
            quest = next((q for q in quests if q.title == plan.quest.title), None)
            same = [o for o in quest.objectives if (o.kind, o.field, o.colour, o.mob) == (
                plan.objective.kind, plan.objective.field, plan.objective.colour, plan.objective.mob)] if quest else []
            if same and all(o.done for o in same):
                over.append(plan.quest.title) if quest.done else None
                return "quest objective done"
            beside = self.finished_beside(ctx, plan, quests)
            if beside:
                over.append(beside)
                return f"{beside} is finished"
            return self.comes_first(ctx, now, plan, field)
        over, self.left_for = [], None
        came = (ctx.state.get("way_on") or {}).get("from"), field
        try:
            fights = self.fights(plan)
            gather = self.make_fight(field, check) if fights else \
                self.make_gather(field, minutes, check, stay_wish(plan) if plan else None)
            if fights:
                gather.enough = plan.objective.have, self.guards(plan.objective.mob, field)
                gather.others = self.others_too(plan.objective.mob, field)
            if self.ways and plan is not None:
                gather.may_go_on = self.stays_out
            gather.for_quest = plan is not None
            gather.pollen = plan is None or plan.objective.kind == "pollen"
            gather.goes_on = plan is not None and plan.objective.kind != "mob"
            key = self._key(plan.quest, plan.objective) if plan else None
            watched = plan and self.make_watch and key not in self.doubted
            gather.watch = self.make_watch(plan.quest.title, plan.objective) if watched else None
            if watched:
                gather.watch.parts = sum(not o.done for o in plan.quest.objectives)
                gather.watch.call = ends
                gather.watch.beside = lambda listed: self.finished_beside(ctx, plan, listed)
            if self.upcoming and gather.goes_on:
                gather.still_best = lambda ctx: self.still_best(ctx, plan, field, gather.watch)
            if self.paces:
                self.paces.begin(self.quests)
            gather.run(ctx)
            if getattr(gather.watch, "done", None) and not getattr(gather.watch, "called", False):
                self.doubted.add(key)
            if self.paces and (fights or getattr(gather, "stayed", None) == 0):
                self.paces.drop()  # without tool and tokens it tells nothing about how fast things come in
            elif self.paces:
                done = plan and getattr(gather, "left_for", None) == "quest objective done"
                self.paces.end(field, (getattr(gather, "stayed", None) or ctx.controller.clock.now() - now) / 60,
                               plan.objective if done else None)
            took_its_turn(ctx, plan and plan.quest, ctx.controller.clock.now() - now)
        except BrokenOff:  # you moved the character: that was no stay, and no fault of the field's
            if self.paces:
                self.paces.drop()
            if plan is not None:
                self.stays.pop(self._key(plan.quest, plan.objective), None)
            raise
        except StopRequested:
            raise
        except onward.Astray:
            if self.paces:
                self.paces.drop()
            if plan is not None:
                self.stays.pop(self._key(plan.quest, plan.objective), None)
            self.astray[came] = self.astray.get(came, 0) + 1
            raise
        except Exception:  # whatever went wrong, a field that keeps failing is left alone for a while
            if self.paces:
                self.paces.drop()
            self.field_failures[field] = [self.field_failures.get(field, (0, 0))[0] + 1, ctx.controller.clock.now()]
            if plan is not None:
                self.stays.pop(self._key(plan.quest, plan.objective), None)  # that was no stay
            raise
        self.field_failures.pop(field, None)
        self.is_over(over[0] if over else getattr(gather.watch, "over", None), plan)
        if self.left_for and key in self.stays and ctx.controller.clock.now() - now < self.STAY_S / 2:
            self.stays[key][1] -= 1  # cut short: whether it brought anything says little
        if field in left_alone(ctx):  # it had to run from there: that was no stay
            self.stays.pop(key, None)
        elif getattr(gather, "left_for", None) in (NIGHT, HOP):  # cut short: that was none either, nor surely a fight
            self.stays.pop(key, None)
            self.met(ctx, field, now, over=True)
        elif plan is not None and plan.objective.kind == "mob":  # fought: not back there before it respawns
            mob = plan.objective.mob
            at = ctx.controller.clock.now() - self.sooner(mob, field, getattr(gather, "counted_up", None))
            for f in load_data()["mobs"][mob]["fields"] if mob in ROAMS else [field]:
                ctx.state.setdefault("mob_visits", {})[(mob, f)] = at
        else:
            self.met(ctx, field, now, over=True)
        self.keep_mobs(ctx)
        if plan is not None and self.ways:
            self.learn(ctx, plan, gather)
        return gather


def way_home(field):
    return f"wf_{field.lower().replace(' ', '_')}"


def at_hive(detect):
    """Whether the character stands on its own pad: "Make Honey", "Stop Making Honey", or with an empty bag
    the hive's banner. detect(name) -> True / False / None."""
    return any(detect(name) is True for name in ("hive_prompt", "hive_banner", "hive_converting")) or \
        getattr(detect, "own_hive_up", bool)() == "sure"  # none of them can be read, but its R key is there


def on_pad(ctx, looks=3):
    """at_hive, looking a few times: the prompt or the banner can take a moment to appear."""
    for i in range(looks):
        if at_hive(ctx.detect):
            return True
        if i < looks - 1:
            ctx.controller.wait(0.7)
    return False


def hop_wanted(ctx):
    """Whether the player has asked for another server: the event ctx.hop is set (hop.py)."""
    wish = getattr(ctx, "hop", None)
    return wish is not None and wish.wait(0)


def balloon_waits(ctx):
    """Whether the hive's balloon was last converted long ago (state["balloon_at"]; not kept when that is off). With
    honey made only of a full bag that is no reason to go home."""
    at = None if ctx.state.get("full_only") else ctx.state.get("balloon_at")
    return at is not None and ctx.controller.clock.now() - at >= BALLOON_AGAIN_S


def balloon_rests(ctx):
    """Whether the balloon was converted less than BALLOON_REST_S ago. Kept beside the errands' times, so a run that
    begins soon after the last one waits too."""
    errands = getattr(ctx, "errands", None)
    if errands is not None:
        return errands.wait_left("balloon", ctx.now()) > 0
    at = ctx.state.get("balloon_got")
    return at is not None and ctx.controller.clock.now() - at < BALLOON_REST_S


def blessing_old(ctx):
    """Whether the balloon was last used up BLESSING_OLD_S ago or longer, or never as far as is known. Kept beside the
    errands' times. On 2026-12-29 the last one was 23 hours old: each time a finished quest had ended the stay."""
    errands = getattr(ctx, "errands", None)
    if errands is not None:
        return errands.due("blessing", ctx.now())
    at = ctx.state.get("blessed_at")
    return at is None or ctx.controller.clock.now() - at >= BLESSING_OLD_S


class ConvertTask(Task):
    """At the hive: press E on "Make Honey" and wait until the bag is empty.

    Empty is told three ways: the pollen bar without any colour in it, the pollen counter at or below
    empty_pct, or the hive's banner "To Make Honey, Collect Pollen From Flower Fields". The banner only comes
    once the hive's balloon is used up too: until then the pad says "Stop Making Honey" over an empty bag
    (2026-12-23: a minute lost with a bag that was empty after a second, as the text "0/73,365,338" couldn't be
    read either). With none of them readable for fallback_s it is taken to be done.

    balloon: then stay for the hive's balloon too, see convert_balloon. errand(ctx): whether something else has to be
    done now, or it is too late for it; the balloon then waits for the next time.

    state["full_only"]: honey is made only when the bag is full: it says so now, or it did when the character left the
    field (state["bag_full"]). Else what is in it stays there, and the balloon waits too. full: what counts as full here;
    before a reset RESET_BAG is enough.

    state["bag_first"]: so many tries for what was in the bag when the run began (live.bag_first). When they all fail
    the run begins without: before it has done anything, it needn't stand on the pad for that.
    """

    name = "convert"
    priority = 10
    max_failures = 3
    rest_s = 300  # not for good: nothing else runs with a bag that is still to be emptied

    FULL_S = 150  # a bag can hold several times what fits (435M/73M at the hive: 35 s until it read less than full)

    CARRIED_S = 8  # see carried

    # convert_balloon
    BALLOON_S = 600  # at most, as Natro
    GONE_S = 8     # so long no prompt of the pad: there is nothing left to make honey of
    STILL_S = 45   # so long no more honey: it isn't being made
    LOOK_S = 4     # between two looks at the feed and the honey, which take longer than the prompt
    FEED_S = 12    # a message is gone from the feed after that (died.py: 3 to 11 seconds)
    PRESSES = 3

    def __init__(self, empty_pct=2, max_minutes=6, fallback_s=60, poll_s=1.0, stall_s=20, balloon=False,
                 errand=None, full=FULL_BAG):
        self.empty_pct, self.max_s, self.fallback_s = empty_pct, max_minutes * 60, fallback_s
        self.poll_s, self.stall_s, self.balloon, self.errand, self.full = poll_s, stall_s, balloon, errand, full

    def ready(self, ctx):
        return bool(ctx.state.get("need_convert"))

    def run(self, ctx):
        try:
            self.make_honey(ctx)
        except StopRequested:
            raise
        except Exception:
            left = ctx.state.get("bag_first", 0)
            if left:
                ctx.state["bag_first"] = left - 1
            if left == 1:
                ctx.state["need_convert"] = False
                note(ctx, "warn", task=self.name, message="no honey of what was in the bag at the start; on without")
            raise
        ctx.state["bag_first"] = 0

    def make_honey(self, ctx):
        c = ctx.controller
        if ctx.state.get("where") != "hive":
            walk_home(ctx)
        # E also answers other prompts (a trade request on someone else's pad): press it only on a prompt
        # just read as "Make Honey"; not being able to read it is a no.
        there = False
        for _ in range(3):  # just after a respawn or a walk the prompt can take a moment to show
            there = at_hive(ctx.detect.value)
            if there:
                break
            c.wait(0.7)
        if self.leaves_it(ctx, there):
            return
        if ctx.detect.value("hive_converting") is True:
            pass  # making honey already: E would stop it
        elif ctx.detect.value("hive_prompt") is True:
            # "Stop Making Honey" is near enough to that, and the look before it may have been misread: E would stop it
            if ctx.detect.value("hive_converting") is not True:
                c.tap("e", 0.05)
        else:
            # with an empty bag the pad shows the banner instead of the prompt: nothing to convert
            if ctx.detect.value("hive_banner") is True:
                ctx.state["need_convert"] = False
                note(ctx, "converted", seconds=0, how="already empty")
                self.balloon_done(ctx)
                return
            raise TaskFailed("not on the hive pad (no Make Honey prompt); E not pressed")
        ctx.state["converting"] = True
        how = "time"
        try:
            start = c.clock.now()
            last, last_change, read = None, start, start  # read: when the bag was last read
            while True:
                c.wait(self.poll_s)
                now = c.clock.now()
                if ctx.detect.value("backpack_empty") is True:  # first: no text to read, so it takes no time
                    how = "bar"
                    break
                if ctx.detect.value("hive_banner") is True:
                    how = "banner"
                    break
                bag = ctx.detect.value("backpack_pct")
                if bag is not None:
                    read = now
                    if bag <= self.empty_pct:
                        how = "bag"
                        break
                    if last is None or bag < last - 0.1:
                        last, last_change = bag, now
                    elif now - last_change >= (self.FULL_S if bag >= 100 else self.stall_s):
                        raise TaskFailed(f"bag stopped emptying at {bag:g}%")
                elif now - read >= self.fallback_s:
                    break  # can't read the bag or the banner: convert for a fixed time instead
                if now - start >= self.max_s:
                    raise TaskFailed("converting took too long")
            if how in ("bar", "bag") and (not self.balloon or balloon_rests(ctx)):
                self.carried(ctx)
        finally:
            ctx.state["converting"] = False
        note(ctx, "converted", seconds=round(c.clock.now() - start, 1), how=how)
        ctx.state["need_convert"] = False
        if self.balloon and how != "banner":  # that one says the balloon is used up too
            if balloon_rests(ctx):
                return  # balloon_at stays: home for it 45 minutes after the last one
            if self.convert_balloon(ctx) not in ("errand", "run time"):  # those left it for the next time home
                self.balloon_got(ctx)
        self.balloon_done(ctx)

    def leaves_it(self, ctx, there):
        """On the pad (there): whether the bag isn't full, and only a full one counts. Then there is nothing to do here.
        One reading alone may be wrong, and so may one look at the pad (2026-12-28: honey made three times of a bag that
        was 13 to 33 % full when it left the field): full is what two readings say, and without the pad E isn't pressed."""
        full = ctx.state.pop("bag_full", False)
        if full or not ctx.state.get("full_only"):
            return False
        if not there:
            raise TaskFailed("not on the hive pad; E not pressed")
        bag = read_bag(ctx)
        if bag is not None and bag >= self.full:
            ctx.controller.wait(0.3)
            again = read_bag(ctx)
            if again is not None and again >= self.full:
                note(ctx, "full", bag=bag, again=again, **({"before": "a reset"} if self.full < FULL_BAG else {}))
                return False
            bag = again
        ctx.state["need_convert"] = False
        note(ctx, "kept", bag=bag, message="the backpack isn't full, so no honey is made yet" if self.full >= FULL_BAG else
             f"less than {self.full}% in the backpack, so no honey is made of it before the reset")
        return True

    def carried(self, ctx):
        """The bag shows 0 as soon as the bees have taken the last of it; the first honey of that comes 2 to 3 seconds
        later. Leaving before gives it all back (2026-12-27: 0/94,905,891, a step, and it said 94,905,891/94,905,891;
        the next field was over after 3 seconds with a full bag)."""
        until = ctx.controller.clock.now() + self.CARRIED_S
        while ctx.controller.clock.now() < until:
            ctx.controller.wait(self.poll_s)
            if ctx.detect.value("hive_banner") is True:
                return

    @staticmethod
    def balloon_got(ctx):
        """The next stay for the balloon is BALLOON_REST_S from now at the soonest."""
        ctx.state["balloon_got"] = ctx.controller.clock.now()
        if getattr(ctx, "errands", None) is not None:
            ctx.errands.mark("balloon", ctx.now(), BALLOON_REST_S)

    def balloon_done(self, ctx):
        """Used up or only tried: the next time is 45 minutes from now, see GatherTask.rounds."""
        if self.balloon:
            ctx.state["balloon_at"] = ctx.controller.clock.now()

    def convert_balloon(self, ctx):
        """The bag is empty, and the game goes on by itself with the pollen in the balloon over the hive. Only when that
        is used up too does it give the Balloon Blessing. What is left when this gives up stays in the balloon.
        Returns what ended it."""
        c, value = ctx.controller, ctx.detect.value
        blessed = getattr(ctx, "blessed", None) or (lambda: False)
        deadline = getattr(ctx, "deadline", None)
        start = seen = rose = c.clock.now()  # seen: a prompt of the pad; rose: the honey
        look, honey, offers, presses = start + self.LOOK_S, None, 0, 0
        ctx.state["converting"] = True
        try:
            old = start + self.FEED_S if blessed() else start  # until then a message in the feed is an earlier one
            while True:
                now = c.clock.now()
                if deadline is not None and now >= deadline:
                    done, how = False, "run time"
                    break
                if now - start >= self.BALLOON_S:
                    done, how = False, "time"
                    break
                if self.errand and now - start >= self.CARRIED_S and self.errand(ctx):
                    done, how = False, "errand"
                    break
                if value("hive_banner") is True:
                    done, how = True, "banner"
                    break
                making = value("hive_converting")
                offered = making is not True and value("hive_prompt") is True
                if making is True or offered:
                    seen = now
                if offered and making is False:
                    # The prompt's look takes "Stop Making Honey" for an offer too, and the look before it says False
                    # when it found no words at all. So that one once more: E now could stop the honey
                    making = value("hive_converting")
                offers = offers + 1 if offered and making is False else 0  # not being able to read it is a no
                gone = now - seen >= self.GONE_S
                if offers >= 2:  # "Make Honey": it isn't being made, and E starts it
                    if presses == self.PRESSES:
                        done, how = False, "E didn't help"
                        break
                    c.tap("e", 0.05)
                    presses, offers = presses + 1, 0
                    seen = rose = c.clock.now()
                    if blessed():
                        old = seen + self.FEED_S
                elif now >= look or gone or offers == 1:
                    look = now + self.LOOK_S
                    if value("disconnected") is True:  # that dialog covers the prompt too
                        raise TaskFailed("disconnected")
                    if now >= old and blessed():
                        done, how = True, "blessing"
                        break
                    count = value("honey")
                    if count is not None:
                        if honey is None or count > honey:
                            rose = now
                        elif count == honey and now - rose >= self.STILL_S:
                            done, how = False, "no more honey"
                            break
                        honey = count  # also when it is less: it never is, so this one or the last was misread
                    if gone:
                        done, how = True, "no prompt"
                        break
                c.wait(self.poll_s)
        finally:
            ctx.state["converting"] = False
        if done:
            ctx.state["blessed_at"] = c.clock.now()
            if getattr(ctx, "errands", None) is not None:
                ctx.errands.mark("blessing", ctx.now(), BLESSING_OLD_S)
        note(ctx, "balloon", seconds=round(c.clock.now() - start, 1), how=how, used_up=done)
        return how


TURNED_S = 0.35  # from turning the camera until the picture shows it


def face_by_hives(ctx, near=True):
    """Level the camera and turn it the way the routes expect, by what its pictures show of the hives (facing.py).
    near: the character stands on its own pad. False when they don't tell; it then looks the way it did."""
    ctx.walker.level()  # a respawn leaves it steeper, a player anywhere: the night sky is as dark as a hive's inside
    sight = getattr(ctx, "hive_sight", None)
    if not sight:
        return False
    ctx.walker.zoom_out()

    def turn_and_wait(presses):
        ctx.walker.rotate(presses)
        ctx.controller.wait(TURNED_S)
    way = sight.way(turn_and_wait, near)
    if way is None:
        return False
    ctx.state.update(facing_unknown=False, turned=way)
    turn_back(ctx)
    ctx.walker.zoom_out()
    ctx.controller.wait(TURNED_S)
    return True


def orient_at_hive(ctx):
    """On your hive pad, seen to be it: turn the camera to face away from the hives. The combs seen all round tell the
    way. When they don't: facing away, the zoomed-out camera sits inside the hive and much of the view is near-black
    (0.55-1.0 of it, any other way 0.06 at most); the route takes the way that clearly stands out. From the pad's
    outer edge none does: RouteFailed, and nothing is walked. Not for anywhere else: in 7 of 100 places in the fields
    one way is as dark."""
    ctx.state.update(facing_unknown=True, turned=0)
    if face_by_hives(ctx):
        return
    ctx.runner.run("orient_at_hive")
    ctx.state.update(facing_unknown=False, turned=0)


def read_bag(ctx, tries=3, gap=0.3):
    """The bag's fill in percent from the pollen counter, looking a few times (a single read often
    misses behind effects); None if it couldn't be read."""
    for i in range(tries):
        bag = ctx.detect.value("backpack_pct")
        if bag is not None:
            return bag
        if i < tries - 1:
            ctx.controller.wait(gap)
    return None


def honey_first(ctx):
    """Before a reset, which empties the bag: on the own pad, make honey of what is in it. That needs no walking, so
    the camera may face any way."""
    if not on_pad(ctx) or ctx.detect("hive_banner") is True:  # the banner: there is nothing in it
        return
    ctx.state["where"] = "hive"  # or ConvertTask would go home first, which ends in the reset
    for _ in range(2):  # a press of E can get lost, and nobody comes back for this honey
        try:
            return ConvertTask(full=RESET_BAG).run(ctx)
        except TaskFailed as e:
            note(ctx, "warn", message=f"not converted before the reset: {e}")


def off_course(ctx, why):
    """The character isn't where the way to a field should have taken it, or nobody knows where it is: the next way home
    (_walk_home) is a reset, then. Returns the failure to raise."""
    ctx.state["off_course"] = why
    return TaskFailed(why)


def to_field(ctx, route, field):
    """The way from the hive to a field. When it breaks off, or ends in the Ticket Shop's tent or still at the hive, the
    character is anywhere but there (off_course). Another wrong place looks like none: the game tells, which refuses the
    sprinkler there, or the feed, which names another field or none."""
    ctx.state.pop("off_course", None)
    try:
        ctx.runner.run(route)
    except RouteFailed:
        off_course(ctx, f"the way to {field} went wrong")
        raise
    if ctx.detect("in_tent") is True:
        raise off_course(ctx, f"in the Ticket Shop's tent, not {field}")
    if getattr(ctx.detect, "prompt_up", bool)() and at_hive(ctx.detect):  # the prompt of a planter shows in a field, too
        raise off_course(ctx, f"still at the hive, not in {field}")


@expected  # a reset says "You died!" too
def reset_to_hive(ctx, attempts=3):
    """Run the reset_to_hive route, trying again on failure; afterwards the player is at the hive."""
    honey_first(ctx)
    last = None
    ctx.state.update(where="walking", facing_unknown=True, turned=0)  # until the camera is seen to face the right way
    for attempt in range(1, attempts + 1):
        try:
            ctx.runner.run("reset_to_hive")
            ctx.state.update(where="hive", facing_unknown=False, turned=0)  # the reset route turns the camera
            return
        except RouteFailed as e:
            last = e
            note(ctx, "warn", message=f"reset attempt {attempt} failed: {e}")
            if at_hive(ctx.detect) and face_by_hives(ctx):  # it is back, only the dark view didn't tell the way
                ctx.state["where"] = "hive"
                return
            ctx.controller.wait(2.0 * attempt)  # longer waits each time, for laggy moments
    raise TaskFailed(f"couldn't reset to the hive: {last}")


@expected
def after_death(ctx, bag=None, respawn_s=10):
    """The character died: on from where it comes back, which is its own pad (as after a reset). Nothing is walked
    until then, as the camera faces any way (2026-12-23: the hives, so the way home led away from them). A reset only
    when no direction stands out. Without its pad seen it may still be in the field: _walk_home looks for the hives."""
    c = ctx.controller
    c.release_all()
    ctx.state.update(where="walking", facing_unknown=True, turned=0, field_here=None, converting=False, off_course=None)
    for _ in range(respawn_s):  # 3 to 7 seconds; at once when it was noticed late
        c.wait(1)
        if at_hive(ctx.detect):
            try:
                orient_at_hive(ctx)
            except RouteFailed as e:
                note(ctx, "warn", message=f"camera after the death: {e}")
            break
    how = _walk_home(ctx, bag, ask_feed=False)  # which may still name the field from before
    if how == "already":
        note(ctx, "home", how="after_death", bag=bag)
    return how


def walk_home(ctx, bag=None, done=0):
    """_walk_home, or when the character has died or dies on the way: on from the hive."""
    if not has_died(ctx):
        try:
            return _walk_home(ctx, bag, done=done)
        except Died:
            pass
    return after_death(ctx, bag)


AT_CANNON = ("cannon_try", "cannon_see", "cannon_again", "cannon_jump", "cannon_back")


def _walk_home(ctx, bag=None, ask_feed=True, done=0):
    """Get back to the hive pad by walking. A reset empties the bag and the user doesn't want them,
    so it's the last resort: lost (no known field to walk back from) tries home_approach first; if that
    or the field's walk fails, escape moves (unstick) and home_approach again; a reset only after that.
    Already on the pad: nothing to do. In a known field (state["field_here"], from the route taken or
    the message feed): that field's walk-home route, which ends by finding "Make Honey" on the row and
    falls back to home_approach (line up on the hive walls and the ramp, look again). done: how many of that
    route's steps are walked already.
    Ended somewhere wrong on the way to a field (state["off_course"]), a reset at once, as the user asked on 2027-01-02:
    from the Ticket Shop's tent or beside the wrong field the ways home took two to four minutes. With RESET_BAG or more
    in the bag, one of them is tried first.
    With the camera facing any way (state["facing_unknown"]) the hives tell which, when it is near them."""
    failed, tried = getattr(ctx.runner, "failed", None), getattr(ctx.runner, "tried", ())
    astray = ctx.state.pop("off_course", None)
    turn_back(ctx)  # a pattern may have turned the camera
    on_pad, field = at_hive(ctx.detect), ctx.state.get("field_here")
    if ctx.state.get("facing_unknown") and face_by_hives(ctx, near=on_pad):
        field, ask_feed = None, False  # it stands at the hives, whatever the feed still says
    if on_pad and not ctx.state.get("facing_unknown"):
        ctx.state["where"] = "hive"
        return "already"
    if astray and bag is None:
        bag = read_bag(ctx)
    if astray and (bag is None or bag < RESET_BAG):
        return reset_home(ctx, bag, astray)
    if field is None and ask_feed and getattr(ctx, "field_here", None):
        field = ctx.field_here()
    # Facing any way (see below) a field's way home is a blind walk too: 2026-12-22, started in Sunflower, it
    # wandered round Dandelion for 80 s and then had to reset all the same
    names = [way_home(field)] if field and not ctx.state.get("facing_unknown") else []
    ctx.state["where"], indoors = "walking", False
    for name in names:
        try:
            if done:
                ctx.runner.run(name, done)
            else:
                ctx.runner.run(name)
        except (RouteFailed, RouteError) as e:
            note(ctx, "warn", message=f"walk home {name} failed ({e})", ways=last_ways(ctx))
            indoors = "portal_prompt" in str(e)
            continue
        ctx.state.update(where="hive", field_here=None)
        ways = last_ways(ctx)
        ways = ways[max((i for i, line in enumerate(ways) if line == f"route {name}"), default=0):]
        note(ctx, "home", how=name, bag=bag, **({"ways": ways} if any("not seen" in line for line in ways) else {}))
        return name
    # When the last try at the cannon failed too it stands in the lane behind the ramp, not in front of the hives:
    # home_approach found nothing from there in 23 of 23 times, 36 s each, and leave_alcove next did in 20 of them
    # (the log up to 2026-12-27). Or it is up beside the cannon: leave_cannon is home from either in 8 s (2026-12-30).
    # When home_approach was a part of what failed just now, not once more: out of the lane first. (2026-12-30: beside the
    # Ticket Shop's tent it only went round that, and leave_alcove, ahead out of there, would have come 40 s later.)
    # Lost (most often somewhere around the hives), or the field's way home failed: line up on the hive
    # walls; then, in case the character is wedged, escape moves and line up once more. Reset only after.
    # Those moves need the camera facing away from the hives. When it may face any way (state
    # "facing_unknown": a fresh start before the first orient), walking blind can end anywhere (on
    # 2026-12-21 it walked into the Ticket Shop), so reset straight away.
    # First out of the lane behind the ramp (leave_alcove, half a minute): that is where most ways home that
    # went wrong have ended, and from there the row can't be reached (2026-12-23).
    # The hive slot can be wrong (a new server gives a new hive: 2026-12-21 slot 6 became 3), so before
    # escape moves, scan the row for "Make Honey" (read only, E never pressed) and take that slot. Before all
    # else while the slot isn't known at all (state "slot_unknown"): the other ways search at slot 1.
    scan = ["rescan"] if getattr(ctx, "rescan_slot", None) else []
    up_there = ctx.detect("cannon_prompt") is True
    # In the Blue HQ, its portal not found, there are no hives to look for (2026-12-24: over two minutes of that).
    tries = [] if indoors or ctx.state.get("facing_unknown") else \
        (scan if ctx.state.get("slot_unknown") else []) + \
        (["home_approach"] if not names and failed not in AT_CANNON and "home_approach" not in tried else []) \
        + (["leave_cannon"] if failed in AT_CANNON and not up_there else []) + ["leave_alcove"] + scan + ["unstick"]
    if up_there and tries:  # home_approach from up there runs along behind the hives' posts, where no prompt shows (2026-12-31)
        tries.insert(0, "leave_cannon")
    in_tent, most = False, len(tries) + 2 if not astray else 0 if names else 1
    while tries and most:
        most -= 1
        if not in_tent and tries[0] != "leave_cannon" and ctx.detect("in_tent") is True:
            in_tent = True  # the others all begin backwards, deeper into it; leave_cannon goes out through its door first
            tries.insert(0, "leave_cannon")
        how = tries.pop(0)
        try:
            if how == "rescan":
                if not ctx.rescan_slot():
                    note(ctx, "warn", message="hive row scanned: no \"Make Honey\" found")
                    continue
            elif how in ("leave_cannon", "leave_alcove"):  # beside Black Bear the ramp blocks the way back to the hives
                ctx.runner.run(how)
            else:
                if how == "unstick":
                    ctx.runner.run("unstick")
                ctx.runner.run("home_approach")
        except (RouteFailed, RouteError) as e:
            first = "" if how in ("home_approach", "rescan") else f"{how}, then "
            note(ctx, "warn", message=f"{first}{'rescan' if how == 'rescan' else 'home_approach'} failed ({e})",
                 ways=last_ways(ctx))
            continue
        ctx.state.update(where="hive", field_here=None)
        note(ctx, "home", how=how, bag=bag)
        return how
    return reset_home(ctx, bag, astray or ("camera direction unknown" if ctx.state.get("facing_unknown") else
                                           "lost" if not names else "walk home failed"))


def reset_home(ctx, bag, why):
    note(ctx, "home", how="reset", bag=bag, why=why)
    reset_to_hive(ctx)
    ctx.state["field_here"] = None
    return "reset"


def recover(ctx):
    """Engine hook after any failure: release keys and walk back to the hive (walk_home). Fails when that does."""
    let_go(ctx.controller)
    ctx.state["converting"] = False
    if ctx.state.get("where") in ("arriving", "field") and at_hive(ctx.detect):
        # On its pad without having walked there: a death that nobody noticed, just after a reset for instance (died.py,
        # IGNORE_S). The camera then faces any way
        ctx.state.update(facing_unknown=True, turned=0)
    walk_home(ctx)
