"""Run the macro against the simulator: no game, no real keys, simulated time.

    python -m bss.macro dry-run --field Sunflower --minutes 20
    python -m bss.macro check-routes

dry-run builds the full loop (engine, gather and convert tasks, route runner, walker) on a FakeClock
with SimBackend as the keyboard and SimDetect answering the screen questions, then prints a timeline.
It shows what the macro would do and in what order, and catches broken route files and logic errors.
It says nothing about whether the in-game numbers are right: those need measuring in the game.
"""

import json
import threading
import types

from bss.core.contracts import Controller, FakeClock
from bss.macro.detect import SimDetect
from bss.macro.engine import Engine, load_fields
from bss.macro.movement import SpeedModel, Walker
from bss.macro.routes import ROUTES_DIR, RouteError, RouteRunner, all_route_names, load_route
from bss.macro.sim import SimBackend
from bss.macro.tasks import ConvertTask, GatherTask, recover


def route_names():
    return all_route_names(ROUTES_DIR)


def check_routes():
    """[(route, "ok" | error, measured)] for every route file, includes checked for cycles."""
    out = []
    runner = RouteRunner(None, None, lambda name: None, hive_slot=1)
    for name in route_names():
        try:
            runner.check(name)
            out.append((name, "ok", load_route(name)["measured"]))
        except (RouteError, OSError, json.JSONDecodeError) as e:
            out.append((name, str(e), False))
    return out


def build(field="Sunflower", hive_slot=3, speed=28.0, pattern="snake", size="M", reps=3,
          until_pct=95, gather_minutes=15, fill_pct_s=1.0, convert_pct_s=4.0, balloon_pct_s=None):
    """The macro wired to the simulator. Returns (engine, ctx). balloon_pct_s: with a balloon over the hive, which is
    converted too."""
    clock = FakeClock()
    model = SpeedModel.from_entered_speed(speed)
    backend = SimBackend(clock, model.speed)
    events = []
    ctx = types.SimpleNamespace(state={"where": "hive"}, events=events, sim=backend, speed=model)
    ctx.log = lambda event, **info: events.append((round(clock.now(), 2), event, info))
    ctx.controller = Controller(backend, clock, threading.Event())
    ctx.walker = Walker(ctx.controller, model.speed)
    ctx.detect = SimDetect(ctx, fill_pct_s=fill_pct_s, convert_pct_s=convert_pct_s, balloon_pct_s=balloon_pct_s)
    ctx.runner = RouteRunner(ctx.controller, ctx.walker, ctx.detect, hive_slot=hive_slot)
    key = field.lower().replace(" ", "_")
    fields = load_fields()
    if field not in fields:
        raise ValueError(f"unknown field {field!r}; choose from {', '.join(fields)}")
    route_to, route_back = f"gtf_{key}", f"wf_{key}"
    names = route_names()
    if route_to not in names:
        raise ValueError(f"no route file gtf_{key}.json yet (have: {', '.join(names)})")
    gather = GatherTask(field, route_to, route_back if route_back in names else None, pattern=pattern,
                        size=size, reps=reps, until_pct=until_pct, max_minutes=gather_minutes,
                        field_info=fields[field])
    engine = Engine(ctx, [ConvertTask(balloon=balloon_pct_s is not None), gather], recover=recover, log=ctx.log)
    return engine, ctx


def run(minutes=20, **kwargs):
    """Run in simulated time until about `minutes` have passed. Returns ctx (events, sim, runner)."""
    engine, ctx = build(**kwargs)
    clock = ctx.controller.clock
    limit = minutes * 60
    real_pick = engine.pick
    engine.pick = lambda: None if clock.now() >= limit else real_pick()
    real_wait = ctx.controller.wait

    def wait(seconds):  # once out of time, stop at the next wait (may be mid-task)
        real_wait(seconds)
        if clock.now() >= limit and engine.pick() is None:
            ctx.controller.stop.set()
    ctx.controller.wait = wait
    ctx.result = engine.run()
    return ctx


def report(ctx):
    lines = []
    for t, event, info in ctx.events:
        detail = ", ".join(f"{k}={v}" for k, v in info.items())
        lines.append(f"{t:8.1f}s  {event:<9} {detail}")
    x, y = ctx.sim.position
    lines.append("")
    lines.append(f"ended: {ctx.result} after {ctx.controller.clock.now() / 60:.1f} simulated minutes")
    lines.append(f"key presses: {len(ctx.sim.presses)}; sim position ({x:.1f}, {y:.1f}) tiles; "
                 f"speed {ctx.speed.speed():g} studs/s")
    lines.append("route steps run: " + str(sum(1 for line in ctx.runner.log if line.startswith("route "))))
    notes = [line for line in ctx.runner.log if not line.startswith("route ")]
    if notes:
        lines.append("route notes: " + "; ".join(sorted(set(notes))))
    lines.append("All in-game numbers are placeholders until measured (routes have \"measured\": false).")
    return "\n".join(lines)
