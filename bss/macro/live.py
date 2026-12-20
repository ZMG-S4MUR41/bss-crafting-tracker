"""Run the macro on the real game.

    python -m bss.macro run --field Sunflower --slot 4 --speed 27 --minutes 10

Same engine, tasks and route files as the dry run, but with real keys (SendInput behind the focus
guard), real screenshots (PrintWindow) and the OCR service. Click away from Roblox to stop it: the
focus guard refuses keys when Roblox isn't in front, and the run ends.

It starts with reset_to_hive so it knows where the player is (a reset empties the bag).
"""

import ctypes
import threading
import time
import types

from bss.core.capture import ScreenDriver
from bss.core.input import make_controller, high_resolution_timer
from bss.core.ocr_service import OcrService
from bss.core.vision import load_profile
from bss.macro.detect import Detect
from bss.macro.dryrun import route_names
from bss.macro.engine import Engine, load_fields
from bss.macro.movement import SpeedModel, Walker
from bss.macro.routes import RouteRunner
from bss.macro.tasks import ConvertTask, GatherTask, recover, reset_to_hive


def focus_game(drv):
    """Bring Roblox to the front. Returns False if it isn't open."""
    win = drv.game_window()
    if not win:
        return False
    u = ctypes.windll.user32
    u.keybd_event(0x12, 0, 0, 0)  # an Alt tap lets this process move the foreground window
    u.keybd_event(0x12, 0, 2, 0)
    u.SetForegroundWindow(ctypes.c_void_p(win[0]))
    time.sleep(0.4)
    return True


def run(field="Sunflower", hive_slot=4, speed=27.0, minutes=10, pattern="snake", size="M", reps=3,
        until_pct=95, gather_minutes=15, sprinkler_key=None, print_fn=print):
    fields = load_fields()
    if field not in fields:
        raise ValueError(f"unknown field {field!r}; choose from {', '.join(fields)}")
    key = field.lower().replace(" ", "_")
    names = route_names()
    route_to, route_back = f"gtf_{key}", f"wf_{key}"
    if route_to not in names:
        raise ValueError(f"no route {route_to}.json yet")
    drv = ScreenDriver()
    if not focus_game(drv):
        raise RuntimeError("Roblox isn't open")
    stop = threading.Event()
    start = time.perf_counter()
    ctx = types.SimpleNamespace(state={"where": "unknown"}, events=[])

    def log(event, **info):
        t = round(time.perf_counter() - start, 1)
        ctx.events.append((t, event, info))
        print_fn(f"{t:7.1f}s  {event:<9} " + ", ".join(f"{k}={v}" for k, v in info.items()), flush=True)
    ctx.log = log
    ctx.controller = make_controller(stop=stop, armed=True)
    model = SpeedModel.from_entered_speed(speed)
    ctx.speed = model
    ctx.walker = Walker(ctx.controller, model.speed)
    with OcrService() as ocr, high_resolution_timer():
        ctx.detect = Detect(load_profile(), drv.game_frame, ctx.controller.clock, ocr=ocr)
        ctx.runner = RouteRunner(ctx.controller, ctx.walker, ctx.detect, hive_slot=hive_slot)
        gather = GatherTask(field, route_to, route_back if route_back in names else None, pattern=pattern,
                            size=size, reps=reps, until_pct=until_pct, max_minutes=gather_minutes,
                            sprinkler_key=sprinkler_key, field_info=fields[field])
        engine = Engine(ctx, [ConvertTask(), gather], recover=recover, log=log)
        limit = minutes * 60
        real_pick = engine.pick
        def pick():  # out of time: end the run instead of idling
            if time.perf_counter() - start >= limit:
                stop.set()
                return None
            return real_pick()
        engine.pick = pick
        try:
            log("start", task="reset_to_hive")
            reset_to_hive(ctx)
            ctx.state["where"] = "hive"
            ctx.result = engine.run(max_tasks=None)
        finally:
            ctx.controller.release_all()
    return ctx
