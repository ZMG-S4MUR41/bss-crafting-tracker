"""The macro's tasks: gather in a field, convert at the hive, and the recover step.

A task only talks to ctx: ctx.controller (keys and time), ctx.walker, ctx.runner (route files),
ctx.detect (screen questions), ctx.state (shared notes such as where the player is) and ctx.log.
"""

from bss.macro.engine import Task, TaskFailed
from bss.macro.movement import Directions
from bss.macro.patterns import bounding_box, fits_field, get_pattern, run_pattern
from bss.macro.routes import RouteError, RouteFailed


def note(ctx, event, **info):
    if getattr(ctx, "log", None):
        ctx.log(event, **info)


class GatherTask(Task):
    """Travel to a field, place the sprinkler, run pattern cycles until the bag is full or time is up,
    then walk back (walk_home: never a reset unless lost).

    The sprinkler goes in the middle of the pattern's area (the pattern starts where the route lands,
    which isn't always its middle): walk there, tap the sprinkler's hotbar key, walk back. With click
    on, the left mouse button is held while the pattern runs so the tool collects pollen too; it is let
    go between cycles and on any stop (ctx.aim_mouse, when set, first puts the pointer somewhere safe).
    """

    priority = 1

    def __init__(self, field, route_to, route_back=None, pattern="snake", size="M", reps=3,
                 until_pct=95, max_minutes=15, sprinkler_key="1", invert_fb=False, invert_lr=False,
                 field_info=None, click=True, home_min_pct=25, realign_route=None, realign_minutes=3):
        self.field = field
        # Every move is a timed key hold, so small errors add up and the pattern drifts off the field
        # (2026-12-21: off Sunflower after about 15 minutes). realign_route lines up on the field's fences
        # and walks back to the pattern's start; it runs every realign_minutes.
        self.realign_route, self.realign_s = realign_route, realign_minutes * 60
        self.home_min_pct = home_min_pct  # at the time limit, a bag below this stays out gathering
        self.name = f"gather {field}"
        self.route_to, self.route_back = route_to, route_back
        self.moves = get_pattern(pattern, size, reps)
        self.pattern = pattern
        self.until_pct, self.max_s = until_pct, max_minutes * 60
        self.sprinkler_key = sprinkler_key
        self.directions = Directions(invert_fb, invert_lr)
        self.field_info = field_info or {}
        self.click = click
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
        deadline = getattr(ctx, "deadline", None)  # the run's end, on the controller's clock
        start = period = aligned = clock.now()
        cycles, reason = 0, "time"
        while True:
            if ctx.detect("disconnected") is True:
                raise TaskFailed("disconnected")
            self.one_cycle(ctx)
            cycles += 1
            if cycles == 1:
                self.check_field(ctx)
            bag = read_bag(ctx)
            if bag is not None and bag >= self.until_pct:
                reason = "bag full"
                break
            if deadline is not None and clock.now() >= deadline:
                reason = "run time"
                break
            if self.realign_route and clock.now() - aligned >= self.realign_s:
                self.realign(ctx)
                aligned = clock.now()
            if clock.now() - period >= self.max_s:
                # A tool that makes honey as it gathers keeps the bag near empty: a walk home would
                # convert almost nothing (2026-12-21: 0-5% after 15 minutes). Stay while the run goes on.
                if deadline is not None and bag is not None and bag < self.home_min_pct:
                    note(ctx, "gathering", task=self.name, message=f"bag only {bag:g}%: staying out", cycles=cycles)
                    period = clock.now()
                    self.check_field(ctx)  # still in the right field after the drift of a long stay?
                    continue
                break
        note(ctx, "gathered", task=self.name, cycles=cycles, reason=reason, bag=bag,
             seconds=round(clock.now() - start, 1))
        if reason == "run time" and bag is not None and bag < self.home_min_pct:
            note(ctx, "home", how="stayed in the field", bag=bag, why="run over, bag nearly empty")
            return
        self.go_home(ctx, bag)
        ctx.state["need_convert"] = True

    def check_field(self, ctx):
        """After the first cycle the message feed names the field being gathered in
        ("+Honey (from Rose Field)"); in the wrong one, note which (so recover walks home from there)
        and fail so the engine tries again."""
        reader = getattr(ctx, "field_here", None)
        here = reader() if reader else None
        if here is None:
            return  # nothing in the feed yet (or no reader): can't tell, carry on
        note(ctx, "field", here=here)
        if here != self.field:
            ctx.state["field_here"] = here
            raise TaskFailed(f"landed in {here}, not {self.field}")

    def realign(self, ctx):
        """Line up on the field's fences and walk back to the pattern's start (see realign_route)."""
        try:
            ctx.runner.run(self.realign_route)
        except (RouteFailed, RouteError) as e:
            note(ctx, "warn", task=self.name, message=f"realign failed ({e}); carrying on")
            return
        note(ctx, "realign", task=self.name, route=self.realign_route)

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
        ctx.state["field_here"] = self.field
        walk_home(ctx, bag=bag)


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
            walk_home(ctx)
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


def reset_to_hive(ctx, attempts=3):
    """Run the reset_to_hive route, trying again on failure; afterwards the player is at the hive."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            ctx.runner.run("reset_to_hive")
            ctx.state.update(where="hive", facing_unknown=False)  # the reset route turns the camera
            return
        except RouteFailed as e:
            last = e
            note(ctx, "warn", message=f"reset attempt {attempt} failed: {e}")
            ctx.controller.wait(2.0 * attempt)  # longer waits each time, for laggy moments
    raise TaskFailed(f"couldn't reset to the hive: {last}")


def walk_home(ctx, bag=None):
    """Get back to the hive pad by walking. A reset empties the bag and the user doesn't want them,
    so it's the last resort: lost (no known field to walk back from) tries home_approach first; if that
    or the field's walk fails, escape moves (unstick) and home_approach again; a reset only after that.
    Already on the pad: nothing to do. In a known field (state["field_here"], from the route taken or
    the message feed): that field's walk-home route, which ends by finding "Make Honey" on the row and
    falls back to home_approach (line up on the hive walls and the ramp, look again)."""
    if ctx.detect("hive_prompt") is True or ctx.detect("hive_banner") is True:  # the banner: bag empty
        ctx.state["where"] = "hive"
        return "already"
    field = ctx.state.get("field_here")
    if field is None and getattr(ctx, "field_here", None):
        field = ctx.field_here()
    names = [f"wf_{field.lower().replace(' ', '_')}"] if field else []
    ctx.state["where"] = "walking"
    for name in names:
        try:
            ctx.runner.run(name)
        except (RouteFailed, RouteError) as e:
            note(ctx, "warn", message=f"walk home {name} failed ({e})")
            continue
        ctx.state.update(where="hive", field_here=None)
        note(ctx, "home", how=name, bag=bag)
        return name
    # Lost (most often somewhere around the hives), or the field's way home failed: line up on the hive
    # walls; then, in case the character is wedged, escape moves and line up once more. Reset only after.
    # Those moves need the camera facing away from the hives. When it may face any way (state
    # "facing_unknown": a fresh start before the first orient), walking blind can end anywhere (on
    # 2026-12-21 it walked into the Ticket Shop), so reset straight away.
    # The hive slot can be wrong (a new server gives a new hive: 2026-12-21 slot 6 became 3), so before
    # escape moves, scan the row for "Make Honey" (read only, E never pressed) and take that slot.
    tries = [] if ctx.state.get("facing_unknown") else \
        (["home_approach"] if not names else []) + (["rescan"] if getattr(ctx, "rescan_slot", None) else []) + ["unstick"]
    for how in tries:
        try:
            if how == "rescan":
                if not ctx.rescan_slot():
                    note(ctx, "warn", message="hive row scanned: no \"Make Honey\" found")
                    continue
            else:
                if how == "unstick":
                    ctx.runner.run("unstick")
                ctx.runner.run("home_approach")
        except (RouteFailed, RouteError) as e:
            note(ctx, "warn", message=f"{how} then home_approach failed ({e})")
            continue
        ctx.state.update(where="hive", field_here=None)
        note(ctx, "home", how=how, bag=bag)
        return how
    why = "camera direction unknown" if ctx.state.get("facing_unknown") else \
        "lost" if not names else "walk home failed"
    note(ctx, "home", how="reset", bag=bag, why=why)
    reset_to_hive(ctx)
    ctx.state["field_here"] = None
    return "reset"


def recover(ctx):
    """Engine hook after any failure: release keys and walk back to the hive (walk_home)."""
    ctx.controller.release_all()
    ctx.state["converting"] = False
    try:
        walk_home(ctx)
    except TaskFailed as e:
        note(ctx, "warn", message=str(e))
