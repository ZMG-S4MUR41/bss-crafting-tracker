"""A visit to a field only for the mobs that guard it (asked for on 2026-12-28): 45 seconds at most, no sprinkler, no
tool and no pattern. The bees fight by themselves; the character walks to the field's middle and keeps moving there.
When another quest wants something from the same field it is an ordinary stay instead (tasks.QuestTask.gathers_here)."""

from bss.core.contracts import StopRequested
from bss.macro.crab import Crab
from bss.macro.engine import TaskFailed
from bss.macro.sprinkler import spin
from bss.macro.tasks import GatherTask, QuestTask, note, off_course, read_bag, turn

FIGHT_S = QuestTask.FIGHT_S  # from the end of the way in until the way home begins


class FightTask(GatherTask):
    """GatherTask's ways, and between them only the fight."""

    pollen = False
    SIDE = 4.0    # tiles of each step, all of them near the middle
    STOP_S = 0.6  # between two of them
    SILENT_S = 20  # so long after coming to a place that doesn't look like a field something has to say that it is one
    LAST_S = 1.3  # no other step so shortly before the time is up
    enough = None  # (how many were beaten before, how many guard this field): then there is nothing left to wait for
    others = False  # whether another quest asks for another mob that guards this field: those get OTHERS_S more
    OTHERS_S = 12
    all_at = None
    counted_up = None  # after the visit: how many more the quest counts, or None: it couldn't be read

    def check_fits(self):
        return True  # there is no pattern to fit in

    def gather(self, ctx):
        c = ctx.controller
        start, self.track, self.leash, self.at = c.clock.now(), None, None, [0.0, 0.0]
        until, self.all_at = start + FIGHT_S, None
        try:
            self.open_menu(ctx)
            home = self.to_the_middle(ctx)
            note(ctx, "fighting", field=self.field)
            self.left_for = self.fight(ctx, until)
            self.stayed = c.clock.now() - start
            had, now = self.enough and self.enough[0], self.progress()
            self.counted_up = now[0] - had if now and had is not None else None
            note(ctx, "fought", task=self.name, reason=self.left_for, more=self.counted_up,
                 seconds=round(self.stayed, 1))
            # The bees gather a little all the same, so the feed names the field; but after so short a stay it can still
            # be the field before (2026-12-29 and 30: at home in Cactus, "landed in Pine Tree", and got lost on its way
            # home). When the picture has shown the field, that is what counts.
            if not self.placed:
                self.check_field(ctx)
            self.close_menu(ctx)
            self.step(ctx, home[0] - self.at[0], home[1] - self.at[1])
        except StopRequested:  # as GatherTask.gather has them
            self.leave_menu(ctx)
            raise
        except Crab:
            raise
        except Exception:
            self.clear_menu(ctx)
            raise
        ctx.walker.zoom_out()  # something behind the camera may have pushed it closer
        ctx.state["field_here"] = self.field
        self.watch_no_more(ctx)
        self.leave(ctx, read_bag(ctx))

    def to_the_middle(self, ctx):
        """Walk there. Returns where the way home starts, seen from the middle."""
        ctx.walker.level_out()
        if self.ahk:
            turn(ctx, self.view)
            ctx.controller.wait(0.2)
        if not self.find_middle(ctx, 0 if self.ahk else -self.view):
            self.step(ctx, 0, self.field_middle[1])
            self.step(ctx, self.field_middle[0], 0)
        if not self.ahk:
            return self.leave_from
        leave = spin(self.leave_from, self.setup.turns)  # it is told in the view the pattern would run in
        return tuple(s + a - m for s, a, m in zip(self.spot, leave, self.field_middle))

    def fight(self, ctx, until):
        """Small steps round the middle until the quest's part is done, all that were there are beaten, or time is up."""
        c = ctx.controller
        look_at, bag = (c.clock.now() + self.SILENT_S, read_bag(ctx)) if self.unseen else (None, None)
        while True:
            if ctx.detect("disconnected") is True:
                raise TaskFailed("disconnected")
            if look_at and c.clock.now() >= look_at:
                look_at = None
                if self.nothing_here(ctx, bag):
                    ctx.state["field_here"] = None
                    raise off_course(ctx, f"nothing says this is {self.field}")
            for axis, way in ((1, 1), (0, 1), (1, -1), (0, -1)):  # ahead, right, back, left
                why = self.over(c.clock.now())
                if why:
                    return why
                if c.clock.now() >= until - self.LAST_S:
                    return "time"
                tiles = way * self.SIDE
                self.step(ctx, *((0, tiles) if axis else (tiles, 0)))
                self.at[axis] += tiles
                c.wait(self.STOP_S)
            self.tend_menu(ctx)

    def nothing_here(self, ctx, bag):
        """No sprinkler is placed here that the game could refuse. But in a field the bees bring in pollen: the feed names
        the field and the bag fills. Neither, and none beaten: a tunnel, a shop or a path. When one of them can't be told,
        it may be the field."""
        names, now, count = getattr(ctx, "fields_here", lambda: None)(), read_bag(ctx), self.progress()
        if names is None or names or None in (bag, now) or now > bag:
            return False
        return not (count and self.enough and self.enough[0] is not None and count[0] > self.enough[0])

    def over(self, at):
        if self.watch and self.watch.done:
            self.all_at = at if self.all_at is None else self.all_at
            return self.watch.done if not self.others or at - self.all_at >= self.OTHERS_S else None
        now = self.progress()
        if not (now and self.enough and self.enough[0] is not None):
            return None
        had, there = self.enough
        # Many more than ever stood there is a misread number
        if not there <= now[0] - had <= 2 * there + 1:
            return None
        self.all_at = at if self.all_at is None else self.all_at
        return "all of them beaten" if not self.others or at - self.all_at >= self.OTHERS_S else None
