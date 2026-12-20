"""The macro's tasks: gather in a field, convert at the hive, and the recover step.

A task only talks to ctx: ctx.controller (keys and time), ctx.walker, ctx.runner (route files),
ctx.detect (screen questions), ctx.state (shared notes such as where the player is) and ctx.log.
"""

from bss.macro.engine import Task, TaskFailed
from bss.macro.movement import Directions
from bss.macro.patterns import bounding_box, fits_field, get_pattern, run_pattern
from bss.macro.routes import RouteFailed


def note(ctx, event, **info):
    if getattr(ctx, "log", None):
        ctx.log(event, **info)


class GatherTask(Task):
    """Travel to a field, place the sprinkler, run pattern cycles until the bag is full or time is up,
    then come back. A reset (respawn at the hive) is the quick, sure way home but drops what's in the
    bag, so the walk-back route is only used when the bag holds at least walk_above_pct (or can't be
    read); a nearly empty bag (bees that turn pollen into honey in the field keep it that way) resets.

    The sprinkler goes in the middle of the pattern's area (the pattern starts where the route lands,
    which isn't always its middle): walk there, tap the sprinkler's hotbar key, walk back. With click
    on, the left mouse button is held while the pattern runs so the tool collects pollen too; it is let
    go between cycles and on any stop (ctx.aim_mouse, when set, first puts the pointer somewhere safe).
    """

    priority = 1

    def __init__(self, field, route_to, route_back=None, pattern="snake", size="M", reps=3,
                 until_pct=95, max_minutes=15, sprinkler_key="1", invert_fb=False, invert_lr=False,
                 field_info=None, click=True, walk_above_pct=10):
        self.field = field
        self.name = f"gather {field}"
        self.route_to, self.route_back = route_to, route_back
        self.moves = get_pattern(pattern, size, reps)
        self.pattern = pattern
        self.until_pct, self.max_s = until_pct, max_minutes * 60
        self.sprinkler_key = sprinkler_key
        self.directions = Directions(invert_fb, invert_lr)
        self.field_info = field_info or {}
        self.click = click
        self.walk_above_pct = walk_above_pct
        x0, y0, x1, y1 = bounding_box(self.moves)
        self.middle = ((x0 + x1) / 2, (y0 + y1) / 2)  # tiles from the pattern's start

    def ready(self, ctx):
        return not ctx.state.get("need_convert")

    def check_fits(self):
        """None if the field size is unmeasured, else whether one pattern cycle stays inside it."""
        length, width = self.field_info.get("length"), self.field_info.get("width")
        if not length or not width:
            return None
        return fits_field(self.moves, length, width)

    def run(self, ctx):
        fits = self.check_fits()
        if fits is False:
            raise TaskFailed(f"{self.pattern} doesn't fit inside {self.field}; use a smaller size")
        if fits is None:
            note(ctx, "warn", task=self.name, message="field size unmeasured; pattern not checked against it")
        clock = ctx.controller.clock
        ctx.state["where"] = "arriving"  # the route's last step confirms arrival (bag starts filling)
        ctx.runner.run(self.route_to)
        ctx.state["where"] = "field"
        if self.sprinkler_key:
            self.place_sprinkler(ctx)
        start, cycles, reason = clock.now(), 0, "time"
        while True:
            if ctx.detect("disconnected") is True:
                raise TaskFailed("disconnected")
            self.one_cycle(ctx)
            cycles += 1
            if cycles == 1:
                self.check_field(ctx)
            bag = ctx.detect.value("backpack_pct")
            if bag is not None and bag >= self.until_pct:
                reason = "bag full"
                break
            if clock.now() - start >= self.max_s:
                break
        note(ctx, "gathered", task=self.name, cycles=cycles, reason=reason, bag=bag,
             seconds=round(clock.now() - start, 1))
        self.go_home(ctx, bag)
        ctx.state["need_convert"] = True

    def check_field(self, ctx):
        """After the first cycle the message feed names the field being gathered in
        ("+Honey (from Rose Field)"); in the wrong one, fail so the engine resets and tries again."""
        reader = getattr(ctx, "field_here", None)
        here = reader() if reader else None
        if here is None:
            return  # nothing in the feed yet (or no reader): can't tell, carry on
        note(ctx, "field", here=here)
        if here != self.field:
            raise TaskFailed(f"landed in {here}, not {self.field}")

    def walk_offset(self, ctx, x, y):
        """Walk x tiles along away_lr and y along away_fb (negative: the other way)."""
        for tiles, pos, neg in ((x, "away_lr", "toward_lr"), (y, "away_fb", "toward_fb")):
            if abs(tiles) >= 0.25:
                ctx.walker.walk(abs(tiles), *self.directions.keys(pos if tiles > 0 else neg))

    def place_sprinkler(self, ctx):
        mx, my = self.middle
        self.walk_offset(ctx, mx, my)
        ctx.controller.tap(self.sprinkler_key, 0.05)
        ctx.controller.wait(0.4)  # let it land before walking off
        self.walk_offset(ctx, -mx, -my)
        note(ctx, "sprinkler", key=self.sprinkler_key, at=(round(mx, 1), round(my, 1)))

    def one_cycle(self, ctx):
        c = ctx.controller
        if not self.click:
            run_pattern(ctx.walker, self.directions, self.moves)
            return
        if getattr(ctx, "aim_mouse", None):
            ctx.aim_mouse()
        c.down("lmb")
        try:
            run_pattern(ctx.walker, self.directions, self.moves)
        finally:
            c.up("lmb")

    def go_home(self, ctx, bag=None):
        if self.route_back and (bag is None or bag >= self.walk_above_pct):
            ctx.state["where"] = "walking"
            try:
                ctx.runner.run(self.route_back)
                ctx.state["where"] = "hive"
                return
            except RouteFailed as e:
                note(ctx, "warn", task=self.name, message=f"walk back failed ({e}); resetting")
        else:
            note(ctx, "home", how="reset", bag=bag)
        reset_to_hive(ctx)


class ConvertTask(Task):
    """At the hive: press E on "Make Honey" and wait until the bag is empty.

    Empty is told two ways: the hive's banner "To Make Honey, Collect Pollen From Flower Fields"
    (the game shows it on your pad once the bag is empty, and it reads reliably), or the pollen
    counter at or below empty_pct. Inside the hive the counter often can't be read (dark, busy
    background), so the banner is the main signal. With neither readable it converts for fallback_s.
    """

    name = "convert"
    priority = 10
    max_failures = 3

    def __init__(self, empty_pct=2, max_minutes=6, fallback_s=60, poll_s=1.0, stall_s=20):
        self.empty_pct, self.max_s, self.fallback_s = empty_pct, max_minutes * 60, fallback_s
        self.poll_s, self.stall_s = poll_s, stall_s

    def ready(self, ctx):
        return bool(ctx.state.get("need_convert"))

    def run(self, ctx):
        c = ctx.controller
        if ctx.state.get("where") != "hive":
            reset_to_hive(ctx)
        # E also answers other prompts (a trade request on someone else's pad): never press it blind.
        # None means the detector can't tell (uncalibrated, or the simulator): go ahead as before.
        for _ in range(3):  # just after a respawn or a walk the prompt can take a moment to show
            if ctx.detect.value("hive_prompt") is not False or ctx.detect.value("hive_banner") is True:
                break
            c.wait(0.7)
        if ctx.detect.value("hive_prompt") is False:
            # with an empty bag the pad shows the banner instead of the prompt: nothing to convert
            if ctx.detect.value("hive_banner") is True:
                ctx.state["need_convert"] = False
                note(ctx, "converted", seconds=0, how="already empty")
                return
            raise TaskFailed("not on the hive pad (no Make Honey prompt); E not pressed")
        c.tap("e", 0.05)
        ctx.state["converting"] = True
        how = "time"
        try:
            start = c.clock.now()
            last, last_change, seen = None, start, False
            while True:
                c.wait(self.poll_s)
                now = c.clock.now()
                if ctx.detect.value("hive_banner") is True:
                    how = "banner"
                    break
                bag = ctx.detect.value("backpack_pct")
                if bag is not None:
                    seen = True
                    if bag <= self.empty_pct:
                        how = "bag"
                        break
                    if last is None or bag < last - 0.1:
                        last, last_change = bag, now
                    elif now - last_change >= self.stall_s:
                        raise TaskFailed(f"bag stopped emptying at {bag:g}%")
                elif not seen and now - start >= self.fallback_s:
                    break  # can't read the bag or the banner: convert for a fixed time instead
                if now - start >= self.max_s:
                    raise TaskFailed("converting took too long")
        finally:
            ctx.state["converting"] = False
        note(ctx, "converted", seconds=round(c.clock.now() - start, 1), how=how)
        ctx.state["need_convert"] = False


def reset_to_hive(ctx, attempts=3):
    """Run the reset_to_hive route, trying again on failure; afterwards the player is at the hive."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            ctx.runner.run("reset_to_hive")
            ctx.state["where"] = "hive"
            return
        except RouteFailed as e:
            last = e
            note(ctx, "warn", message=f"reset attempt {attempt} failed: {e}")
            ctx.controller.wait(2.0 * attempt)  # longer waits each time, for laggy moments
    raise TaskFailed(f"couldn't reset to the hive: {last}")


def recover(ctx):
    """Engine hook after any failure: release keys and get back to the hive."""
    ctx.controller.release_all()
    ctx.state["converting"] = False
    try:
        reset_to_hive(ctx)
    except TaskFailed as e:
        note(ctx, "warn", message=str(e))
