"""Run the macro on the real game.

    python -m bss.macro run --field Sunflower --slot 4 --speed 27 --minutes 10

Same engine, tasks and route files as the dry run, but with real keys (SendInput behind the focus
guard), real screenshots (PrintWindow) and the OCR service. Click away from Roblox to stop it: the
focus guard refuses keys when Roblox isn't in front, and the run ends.

It never resets by choice (a reset empties the bag): on the hive pad it only turns the camera the way
the routes expect; elsewhere it walks home (tasks.walk_home), and resets only when lost. Without
--slot it finds your hive itself by walking the hive row once.

If Roblox disconnects (the 20-minute idle kick, a lost connection, a server shutdown) it reconnects,
claims a free hive (a new server gives you a new one), works out the new slot and carries on.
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
from bss.macro.session import HoneyMeter, read_honey, save_run, short
from bss.macro.dryrun import route_names
from bss.macro.engine import Engine, load_fields
from bss.macro.buffs import HasteReader, LiveSpeed
from bss.macro.movement import SpeedModel, Walker
from bss.macro.routes import RouteRunner
from bss.macro.fieldcheck import current_field
from bss.macro.rejoin import claim_hive, prompt_text, rejoin
from bss.macro.guard import ShopGuard
from bss.core.contracts import StopRequested
from bss.macro.tasks import ConvertTask, GatherTask, recover, reset_to_hive, walk_home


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


AIM = (0.5, 0.22)  # where the pointer rests while the tool swings, as a share of the game area


def find_slot(ctx, ocr, drv, press):
    """From a fresh spawn (press=True: claim a free hive) or from your own pad (press=False): the slot."""
    if not press:
        ctx.walker.rotate(4)  # reset_to_hive leaves the camera facing away from the hives
    slot = claim_hive(ctx.walker, ocr, drv.game_frame, ctx.controller.tap, press=press,
                      log=lambda m: ctx.log("hive", message=m))
    if slot is None:
        raise RuntimeError("couldn't find or claim a hive")
    ctx.runner.hive_slot = slot
    ctx.controller.wait(1.5)
    ctx.runner.run("orient_at_hive")  # standing at the pad already: just face the routes' way
    ctx.state["facing_unknown"] = False
    if ctx.detect("hive_prompt") is False:
        walk_home(ctx)
    ctx.state["where"] = "hive"
    return slot


def on_pad(ctx, looks=3):
    """Whether the character stands on its own hive pad: the "Make Honey" prompt, or with an (almost)
    empty bag the hive's banner, which shows instead of the prompt. Looks a few times: either can take
    a moment to appear."""
    for i in range(looks):
        if ctx.detect("hive_prompt") is True or ctx.detect("hive_banner") is True:
            return True
        if i < looks - 1:
            ctx.controller.wait(0.7)
    return False


def back_in_game(ctx, ocr, drv):
    """After a disconnect: reconnect, claim a hive, and carry on from it."""
    ctx.log("disconnected")
    ctx.state["facing_unknown"] = True  # a new server starts the camera any way round
    if not rejoin(drv, ocr, log=lambda m: ctx.log("rejoin", message=m)):
        raise RuntimeError("couldn't get back into the game")
    focus_game(drv)
    ctx.controller.wait(5)  # let the character and camera settle after loading
    slot = find_slot(ctx, ocr, drv, press=True)
    ctx.log("hive", slot=slot)
    ctx.state.update(need_convert=True)  # the bag is kept across servers


def run(field="Sunflower", hive_slot=None, speed=27.0, minutes=10, pattern="snake", size="M", reps=3,
        until_pct=95, gather_minutes=15, sprinkler_key="1", click=True, print_fn=print):
    fields = load_fields()
    if field not in fields:
        raise ValueError(f"unknown field {field!r}; choose from {', '.join(fields)}")
    key = field.lower().replace(" ", "_")
    names = route_names()
    route_to, route_back = f"gtf_{key}", f"wf_{key}"  # own route files first, else bss/data/routes/natro/
    if route_to not in names:
        raise ValueError(f"no route {route_to}.json yet")
    drv = ScreenDriver()
    if not focus_game(drv):
        raise RuntimeError("Roblox isn't open")
    stop = threading.Event()
    start = time.perf_counter()
    # Until the first orient or reset the camera may face any way: no blind walking (see walk_home)
    ctx = types.SimpleNamespace(state={"where": "unknown", "facing_unknown": True}, events=[])
    meter = HoneyMeter()

    def log(event, **info):
        t = round(time.perf_counter() - start, 1)
        ctx.events.append((t, event, info))
        print_fn(f"{t:7.1f}s  {event:<9} " + ", ".join(f"{k}={v}" for k, v in info.items()), flush=True)
        if event in ("converted", "gathering", "gathered"):  # gathering: staying out with a near-empty bag
            take_honey(event)
    ctx.log = log

    def take_honey(why):
        """Read the honey counter (the middle of 3 reads) for honey per hour; never stops the run."""
        try:
            v = read_honey(lambda: ctx.detect.value("honey"), ctx.controller.wait)
        except StopRequested:
            raise
        except Exception as e:  # a reading is only for the log
            log("warn", message=f"honey not read ({type(e).__name__}: {e})")
            return
        kept = meter.add(time.perf_counter() - start, v)
        info = {"why": why, "honey": short(v) if v else "unread", "kept": kept}
        if meter.seconds:
            info.update(gained=short(meter.gained), per_hour=short(meter.rate))
        log("honey", **info)

    def aim_mouse():
        """Pointer over open ground, above where dialogs and below where the HUD sit, so a held click
        only swings the tool (it never lands on a button)."""
        gw = drv.game_window()
        if gw:
            _, x, y, w, h = gw
            drv.move(x + w * AIM[0], y + h * AIM[1])
    ctx.aim_mouse = aim_mouse
    ctx.controller = make_controller(stop=stop, armed=True)
    model = SpeedModel.from_entered_speed(speed)
    ctx.speed = model
    ctx.walker = Walker(ctx.controller, LiveSpeed(model, drv.game_frame, HasteReader(), log=log))
    def read_prompt():
        frame = drv.game_frame()
        return prompt_text(ocr, frame) if frame is not None else ""

    with OcrService() as ocr, high_resolution_timer(), ShopGuard(read_prompt, stop, log=log) as guard:
        ctx.guard = guard
        ctx.detect = Detect(load_profile(), drv.game_frame, ctx.controller.clock, ocr=ocr)
        ctx.field_here = lambda: current_field(drv.game_frame(), ocr)
        ctx.runner = RouteRunner(ctx.controller, ctx.walker, ctx.detect, hive_slot=hive_slot or 1)
        realign = f"realign_{key}" if f"realign_{key}" in names else None
        gather = GatherTask(field, route_to, route_back if route_back in names else None, pattern=pattern,
                            realign_route=realign,
                            size=size, reps=reps, until_pct=until_pct, max_minutes=gather_minutes,
                            sprinkler_key=sprinkler_key, field_info=fields[field], click=click)
        def rescan_slot():
            """Walk the hive row reading the E prompt (never pressing it); on "Make Honey" that slot is
            yours: use it from now on. The character ends on the pad."""
            slot = claim_hive(ctx.walker, ocr, drv.game_frame, ctx.controller.tap, facing_hives=False,
                              press=False, log=lambda m: log("hive", message=m), mine_only=True,
                              is_mine=lambda: ctx.detect("hive_banner") is True)
            if slot is None:
                return False
            if slot != ctx.runner.hive_slot:
                log("hive", message=f"your hive is slot {slot}, not {ctx.runner.hive_slot}: using {slot}")
            ctx.runner.hive_slot = slot
            return True
        ctx.rescan_slot = rescan_slot

        def recover_or_rejoin(ctx):
            if ctx.detect.value("disconnected") is True or drv.game_window() is None:
                back_in_game(ctx, ocr, drv)
            else:
                recover(ctx)
        engine = Engine(ctx, [ConvertTask(), gather], recover=recover_or_rejoin, log=log)
        limit = minutes * 60
        ctx.deadline = ctx.controller.clock.now() + limit - (time.perf_counter() - start)  # gathering stops here
        real_pick = engine.pick
        def pick():  # out of time: end the run instead of idling
            if time.perf_counter() - start >= limit:
                stop.set()
                return None
            return real_pick()
        engine.pick = pick
        try:
            if ctx.detect.value("disconnected") is True:
                back_in_game(ctx, ocr, drv)
            else:
                if on_pad(ctx):  # already on the pad: no reset, just face the routes' way
                    log("start", task="orient_at_hive")
                    ctx.runner.run("orient_at_hive")
                    ctx.state["facing_unknown"] = False
                else:
                    log("start", task="walk_home")
                    walk_home(ctx)
                ctx.state["where"] = "hive"
                if hive_slot is None:
                    log("hive", slot=find_slot(ctx, ocr, drv, press=False))
            take_honey("start")
            ctx.result = engine.run(max_tasks=None)
        except StopRequested:
            ctx.result = "stopped"
            log("end", reason="stopped")
        finally:
            ctx.controller.release_all()
            ctx.summary = run_summary(ctx, meter, field, time.perf_counter() - start)
            try:
                path = save_run(ctx.summary)
                print_fn(f"Run saved to {path}")
            except OSError as e:
                print_fn(f"Run summary not saved: {e}")
            print_fn(summary_text(ctx.summary))
    return ctx


def run_summary(ctx, meter, field, seconds):
    """What a run did, for bss_macro_runs/: honey per hour and how often each thing happened."""
    counts = {}
    for _t, event, info in ctx.events:
        key = event if event != "home" else f"home_{info.get('how')}"
        counts[key] = counts.get(key, 0) + 1
    return {"field": field, "started": time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - seconds)),
            "minutes": round(seconds / 60, 1), "result": getattr(ctx, "result", "stopped"),
            "events": counts, **meter.summary()}


def summary_text(s):
    if not s["measured_seconds"]:
        honey = "Honey per hour: not enough readings (needs one at the start and one after a convert)."
    else:
        honey = (f"Honey: {short(s['honey_gained'])} in {s['measured_seconds'] / 60:.1f} min = "
                 f"{short(s['honey_per_hour'])} per hour")
    ev = s["events"]
    return (f"{s['field']}, {s['minutes']} min: {ev.get('gathered', 0)} gather cycles, "
            f"{ev.get('converted', 0)} converts, {ev.get('home_reset', 0)} resets, {ev.get('fail', 0)} failed tasks.\n"
            + honey)
