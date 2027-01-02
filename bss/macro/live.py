"""Run the macro on the real game.

    python -m bss.macro run --field Sunflower --slot 4 --speed 27 --minutes 10

Same engine, tasks and route files as the dry run, but with real keys (SendInput behind the focus
guard), real screenshots (PrintWindow) and the OCR service. The stop key (F7, see stopping.py) stops
it, and so does minimising Roblox. The pause key pauses it and lets it go on again (pausing.py). The focus guard refuses
keys when Roblox isn't in front; that is a pause too, until nobody has touched the computer for a while.

It goes on until the player stops it, for days if need be, or until the time limit if one is set. What ends it by itself
is only what nobody should go on with: an open shop, a question only the player can answer (needs_you), or Roblox put
away. Anything else that goes wrong is tried again, later each time.

It doesn't reset when it can walk (a reset empties the bag): on the hive pad it only turns the camera the way
the routes expect; elsewhere it walks home (tasks.walk_home), and resets only when lost, or when the way to a field
ended somewhere else (tasks.off_course). Without
--slot it finds your hive itself by walking the hive row once.

If Roblox disconnects (the 20-minute idle kick, a lost connection, a server shutdown) it reconnects, and when the game
puts the player into another server without a word it notices that from Roblox's log (hop.ServerWatch). Then it
claims a free hive (a new server gives you a new one), works out the new slot and carries on. When that fails, or the
way home does, it tries again for as long as the run goes on, with pauses that get longer (bring_back).
"""

import contextlib
import ctypes
import itertools
import math
import threading
import time
import types
from collections import deque

from bss.core.capture import ScreenDriver
from bss.core.input import FocusLost, high_resolution_timer, make_controller, roblox_window_ok, stay_awake, type_text
from bss.core.ocr_service import OcrService
from bss.core.vision import load_profile
from bss.macro import chart
from bss.macro.circle import beside_ramp, circle_in
from bss.macro.crab import FIELD as CRABS_FIELD, Crab, CrabWatch, left_alone, stand_in
from bss.macro.detect import Detect
from bss.macro.died import DeathWatch, Died, expected, shows_death
from bss.macro.drops import FeedWatch
from bss.macro.session import (DayTimes, HoneyMeter, Tally, Uptime, hunted, past_runs, read_honey, run_name, save_run,
                               short)
from bss.macro.dryrun import route_names
from bss.macro.engine import PAUSES, Engine, TaskFailed, in_short, let_go, load_fields, rest, why
from bss.macro.facing import HiveSight
from bss.macro.buffbar import BuffBar
from bss.macro.buffs import HasteReader, LiveSpeed
from bss.macro.lookout import Lookout
from bss.macro.middle import FieldSight
from bss.macro.movement import SpeedModel, Walker
from bss.macro.routes import RouteFailed, RouteRunner
from bss.macro.fieldcheck import blessing_in, current_field, feed_lines, feed_rows, fields_here, sprinkler_refusal
from bss.macro.rejoin import claim_hive, face_hives, natro_claim, in_game, prompt_box_text, prompt_text, rejoin, server_link
from bss.macro.guard import ShopGuard, shop_open
from bss.macro import bot, fruit, pausing, pinned
from bss.macro.memory import night_eye
from bss.macro.now import LiveState
from bss.macro.pausing import MOVED, Hands, same_prompt
from bss.macro.sprinkler import SprinklerSight, spin
from bss.macro.wall import Wall
from bss.macro.hop import HopTask, ServerWatch, on_own_pages
from bss.macro.snail import SnailWatch
from bss.macro.stopping import stoppable
from bss.core.contracts import BrokenOff, StopRequested
from bss.macro import quests as questlog
from bss.macro import settings as macro_settings
from bss.macro.vicious import FIELDS as VICIOUS_FIELDS, HuntTask, ViciousWatch, night_in
from bss.macro.webhook import Notifier
from bss.tracker import handed_in
from bss.macro.tasks import (FULL_BAG, ConvertTask, GatherTask, OneFieldTask, QuestTask, RotationTask, at_hive, beesmas_turn, blessing_old,
                             on_pad, orient_at_hive, read_bag, recover, reset_to_hive, walk_home)


def focus_game(drv):
    """Bring Roblox to the front. Returns False if it isn't open."""
    drv.unminimize()
    win = drv.game_window()
    if not win:
        return False
    if roblox_window_ok(lambda: win[0])():  # started with the key, in the game: the game would get the Alt tap
        return True
    u = ctypes.windll.user32
    u.keybd_event(0x12, 0, 0, 0)  # an Alt tap lets this process move the foreground window
    u.keybd_event(0x12, 0, 2, 0)
    u.SetForegroundWindow(ctypes.c_void_p(win[0]))
    time.sleep(0.4)
    return True


BAG_FIRST_PCT = 10  # a run that starts with this much in the bag makes honey first
AIM = (0.5, 0.22)  # where the pointer rests while the tool swings, as a share of the game area


class HiveNotFound(RuntimeError):
    """None on the row walked along is the player's."""


@expected  # there is nothing to die of at the hives: an old message
def find_slot_at_start(ctx, ocr, drv, on_own_pad):
    """find_slot from the pad. on_own_pad: it was seen to be the player's, so when none on the row is, the camera faces
    another way than it seemed (2026-12-23: left tilted up at the night sky, as dark as the wall behind the routes' way;
    the character walked off past the hives into a corner). No free hive is looked for then: a reset puts it right."""
    try:
        return find_slot(ctx, ocr, drv, press=False, claim=not on_own_pad)
    except HiveNotFound as e:
        ctx.log("warn", message=f"{e}; resetting")
    reset_to_hive(ctx)
    return find_slot(ctx, ocr, drv, press=False)


def find_slot(ctx, ocr, drv, press, claim=True):
    """From a fresh spawn (press=True: claim a free hive) or from your own pad (press=False): the slot.
    A reset has just emptied the bag, so your own pad shows its banner and not "Make Honey" (2026-12-22: it
    walked past). If no hive on the row is yours, a free one is claimed (claim)."""
    if not press:
        ctx.walker.rotate(4)  # reset_to_hive leaves the camera facing away from the hives
    say = lambda m: ctx.log("hive", message=m)  # noqa: E731
    slot = None
    if press:
        free = face_hives(ctx.walker, drv.game_frame, log=say, wait=ctx.controller.wait)
        if free is None:  # walking along a row that isn't there only leads away from the spawn point
            raise HiveNotFound("couldn't see the hives")
        slot = natro_claim(ctx.walker, ocr, drv.game_frame, ctx.controller.tap, free, prefer=ctx.runner.hive_slot,
                           log=say, wait=ctx.controller.wait)
    mine = lambda: ctx.detect("hive_banner") is True  # noqa: E731
    if not press:
        slot = claim_hive(ctx.walker, ocr, drv.game_frame, ctx.controller.tap, press=False, log=say, mine_only=True,
                          is_mine=mine)
    if slot is None and claim:
        slot = claim_hive(ctx.walker, ocr, drv.game_frame, ctx.controller.tap, press=True, log=say, is_mine=mine)
    if slot is None:
        raise HiveNotFound("couldn't find or claim a hive")
    ctx.runner.hive_slot = slot
    ctx.state.update(slot_unknown=False, away=False)  # whatever goes wrong from here on, it has a hive
    ctx.controller.wait(1.5)
    ctx.walker.rotate(4)  # the row was walked facing the hives, so this is the routes' way
    ctx.walker.zoom_out()
    ctx.controller.wait(0.5)
    if (ctx.detect.value("facing_away_from_hive") or 0.0) >= 0.55:
        ctx.state.update(facing_unknown=False, turned=0)
    else:
        face_the_routes_way(ctx)
    if ctx.detect("hive_prompt") is False:
        walk_home(ctx)
    ctx.state["where"] = "hive"
    return slot


def rescan_slot(ctx, ocr, drv):
    """Walk the hive row reading the E prompt (never pressing it); on "Make Honey" that slot is
    yours: use it from now on. The character ends on the pad."""
    say = lambda m: ctx.log("hive", message=m)  # noqa: E731
    slot = claim_hive(ctx.walker, ocr, drv.game_frame, ctx.controller.tap, facing_hives=False, press=False, log=say,
                      mine_only=True, is_mine=lambda: ctx.detect("hive_banner") is True,
                      known=None if ctx.state.get("slot_unknown") else ctx.runner.hive_slot)
    if slot is None:
        return False
    if slot != ctx.runner.hive_slot and not ctx.state.get("slot_unknown"):
        say(f"your hive is slot {slot}, not {ctx.runner.hive_slot}: using {slot}")
    ctx.runner.hive_slot = slot
    ctx.state["slot_unknown"] = False
    return True


def bag_first(ctx):
    """The run starts with pollen in the bag: honey of that before anything else (2026-12-24: it left for a quest's field
    with 159M in a bag for 73M). A bag that can't be read counts as one with pollen in it. When it doesn't work, the run
    goes on without (ConvertTask, state["bag_first"]). No error in here ends the run, which has no task yet."""
    try:
        if ctx.detect.value("backpack_empty") is True or ctx.detect.value("hive_banner") is True:
            return
        bag = read_bag(ctx)
    except StopRequested:
        raise
    except Exception as e:  # no picture, or the character died just then
        ctx.log("warn", message=f"bag not read ({in_short(e)})")
        bag = None
    if bag is None or bag >= BAG_FIRST_PCT:
        ctx.state.update(need_convert=True, bag_first=ConvertTask.max_failures)


def go_to_hive(ctx, ocr, drv):
    """The run's start: onto the own pad with the camera the routes' way, and find out the pad's slot if it isn't
    known (state["slot_unknown"])."""
    search = ctx.state.get("slot_unknown")
    own = on_pad(ctx)
    if own:  # already on the pad: no reset, just face the routes' way
        face_the_routes_way(ctx)
    elif face_hives(ctx.walker, drv.game_frame, log=lambda m: None, wait=ctx.controller.wait):
        # It stands where you spawn without a hive, and the game points at the free ones: that it does only for
        # somebody who has none. No walk home and no reset, which would end in the same place
        ctx.log("hive", message="you have no hive yet: claiming a free one")
        ctx.state["away"] = True
        return back_in_game(ctx, ocr, drv)
    else:
        ctx.log("start", task="walk_home")
        try:
            walk_home(ctx)
        except (RouteFailed, TaskFailed):  # not even a reset ended on a pad of its own: whoever just joined has none
            ctx.log("hive", message="no hive of your own found: looking for a free one")
            ctx.state["away"] = True
            return back_in_game(ctx, ocr, drv)
    ctx.state["where"] = "hive"
    if ctx.state.get("slot_unknown"):  # still: the way home may have walked along the row for it already
        find_slot_at_start(ctx, ocr, drv, own)
    if search:
        ctx.log("hive", slot=ctx.runner.hive_slot)


@expected
def face_the_routes_way(ctx):
    """On the pad at the start: turn the camera the way the routes expect. When that can't be told, a reset puts it
    right, which makes honey of what is in the bag first."""
    ctx.log("start", task="orient_at_hive")
    try:
        return orient_at_hive(ctx)
    except RouteFailed as e:
        ctx.log("warn", message=f"camera: {e}; resetting")
    reset_to_hive(ctx)


def to_the_front(ctx, drv, seconds):
    """The game to the front, and wait there. That it doesn't get there is no stop: nobody clicked away from it."""
    if pause_wanted(ctx):
        rest(ctx, 0)
    focus_game(drv)
    try:
        ctx.controller.wait(seconds)
    except FocusLost:
        raise RuntimeError("the game is there, but Windows didn't put it in front") from None


@expected
def back_in_game(ctx, ocr, drv):
    """After a disconnect: reconnect, claim a hive, and carry on from it. Fails when that doesn't work; state["away"]
    then says that it still has no hive, and bring_back does this again."""
    if not ctx.state.get("away"):  # else it was said already
        ctx.log("disconnected")
    # A new server starts the camera any way round, and the bag is kept across servers
    ctx.state.update(away=True, where="walking", facing_unknown=True, turned=0, field_here=None, need_convert=True)
    # The player's private server if there is one; each third try a public one, in case the link has expired
    server, failed = getattr(ctx, "server", None), ctx.state.get("not_joined", 0)
    if server and failed % 3 == 2:
        ctx.log("rejoin", message="your private server didn't open: trying a public one")
        server = None
    # Roblox needn't be in front now, as controller.wait wants it
    if not rejoin(drv, ocr, log=lambda m: ctx.log("rejoin", message=m), sleep=lambda s: rest(ctx, s),
                  now=ctx.controller.clock.now, again=failed > 0,
                  paused=lambda: pause_wanted(ctx), own_pages=on_own_pages, server=server):
        ctx.state["not_joined"] = failed + 1
        raise RuntimeError("couldn't get back into the game")
    ctx.state["not_joined"] = 0
    if getattr(ctx, "servers", None):
        ctx.servers.settled()  # a change after this is another one
    if getattr(ctx, "hunt", None):
        ctx.hunt.other_server()
    to_the_front(ctx, drv, 5)  # let the character and camera settle after loading
    if ctx.state.get("wandered"):  # looked for a hive in this server before
        ctx.runner.run("respawn")
    ctx.state["wandered"] = True  # however this ends, unless with a hive: it is on its way along the row
    for tries_left in (2, 1, 0):
        try:
            slot = find_slot(ctx, ocr, drv, press=True)
            break
        except HiveNotFound as e:
            if not tries_left:
                raise
            ctx.log("warn", message=f"{e}; again from the spawn point")
            ctx.runner.run("respawn")  # without a hive the character comes back there
    ctx.log("hive", slot=slot)
    ctx.state.update(need_convert=True, away=False, wandered=False)


def game_is_on(ocr, drv):
    """Whether the character is in Bee Swarm Simulator, at the start of a run. Only what is sure counts as not."""
    if drv.game_window() is None:
        return False
    frame = drv.game_frame()
    return frame is not None and in_game(ocr, frame) or not on_own_pages()


def change_server(ctx, ocr, drv):
    """From the own pad into another public server and to a hive there (hop.py). Fails when none opened."""
    from bss.macro import hop
    before_click(ctx)  # in front and not stopped, like everything that changes the game
    # away: whatever goes wrong from here on, bring_back looks for the game and a hive
    ctx.state.update(away=True, wandered=False, where="walking", facing_unknown=True, turned=0, field_here=None)
    if not hop.join_another(ctx):
        raise RuntimeError("no other server opened")
    ctx.hop.clear()
    back_in_game(ctx, ocr, drv)
    ctx.log("hop", worked=True, message="in another server", slot=ctx.runner.hive_slot)


MOVED_S = 8  # from Roblox's word that it joins another server until the old one is surely gone from the picture


def way_back(ctx, ocr, drv, failed=0):
    """One try to get onto the own pad with the camera the routes' way, first into the game and to a hive if need be.
    failed: how many tries in a row didn't work. Fails when this one doesn't either."""
    state = ctx.state
    if state.pop("moved", None):  # the own pad would be the old server's
        rest(ctx, MOVED_S)
    if put_away(ctx, drv):
        raise StopRequested()
    if ctx.detect.value("disconnected") is True or drv.game_window() is None:
        state["wandered"] = False
        return back_in_game(ctx, ocr, drv)
    # After two tries that ended on no pad of its own: the hive it went by may never have been claimed (E got lost)
    if state.get("away") or failed % 3 == 2:
        if state.get("away"):
            to_the_front(ctx, drv, 0.1)
        if not on_pad(ctx):
            state["away"] = True
            return back_in_game(ctx, ocr, drv)
        if state.get("away"):  # it has one after all, only the look that should have told missed it
            state.update(away=False, slot_unknown=True)
            if getattr(ctx, "servers", None):
                ctx.servers.settled()
    if state.get("slot_unknown") or state.get("where") == "unknown":  # the run's start, or that never worked
        go_to_hive(ctx, ocr, drv)
    else:
        recover(ctx)


def pause_wanted(ctx):
    pause = getattr(ctx.controller, "pausing", None)
    return bool(pause) and pause.wanted()


def put_away(ctx, drv):
    """Whether the player minimised the game: nothing to read, but not closed. That stops the macro, unless it was paused
    first. Then this waits for the pause to be over, and the game is back up."""
    if drv.minimized() and pause_wanted(ctx):
        rest(ctx, 0)
    return bool(drv.minimized())


def bring_back(ctx, ocr, drv):
    """Onto the own pad again after anything went wrong, however often it takes: every task starts from there, so with
    a lost connection, or a camera whose way can't be told, there is nothing else to do. Between the tries it stands
    still, longer each time. Only a stop or the run's end leaves this with an exception."""
    failed = 0
    while True:
        try:
            if any(ctx.state.get(k) for k in ("question_open", "feed_open", "items_open", "memory_open")):
                from bss.macro import errands
                errands.tidy(ctx)  # over the left of the picture, and a question over its middle
            way_back(ctx, ocr, drv, failed)
            break
        except BrokenOff as e:  # the player moved it during a pause: from the start, from where it is now
            let_go(ctx.controller)
            ctx.log("broken_off", task="the way back", why=str(e))
            continue
        except StopRequested:
            raise
        except Exception as e:  # whatever it was, the night isn't over: in_short says where, if it is a fault in here
            let_go(ctx.controller)
            if put_away(ctx, drv):
                raise StopRequested() from None
            failed += 1
            ctx.state.update(where="walking", facing_unknown=True, turned=0, converting=False)
            pause = PAUSES[min(failed, len(PAUSES)) - 1]
            ctx.log("not_back", error=in_short(e), failures=failed, again_in=pause)
        stand_by(ctx, drv, pause)
    if failed:
        ctx.log("back", failures=failed)


def stand_by(ctx, drv, seconds):
    """The pause between two tries. In the game, a click into another window pauses the run as it does anywhere else."""
    end = ctx.controller.clock.now() + seconds
    while (left := end - ctx.controller.clock.now()) > 0:
        rest(ctx, min(1.0, left))
        if put_away(ctx, drv):
            raise StopRequested()
        if not ctx.state.get("away") and drv.game_window():
            try:
                ctx.controller.check_stop()
            except (Died, BrokenOff):  # it comes back on its pad, or is somewhere else: on from there
                return


CLOSED, CUT_OFF = "Roblox was closed", "the connection was lost"


def after_a_pause(ctx, drv, ocr, menu, before, key, resting, flying):
    """Pause.look: before the run goes on, the game to the front, and a look at what the player left there. Returns (why
    it has to stay paused, why the macro has lost its place), each None if it is not so. Nothing is pressed or clicked
    as long as something is open that a key could answer.
    before, key: what the E prompt said when the pause began, if E was the next key. flying: the pause cut a flight or a
    jump short. menu: a QuestMenu that waits with Pause.settle, as the run's clock stands still in here."""
    pause = ctx.controller.pausing
    hands, state = pause.hands, ctx.state
    closed = not drv.minimized() and drv.game_window() is None
    if not closed:
        focus_game(drv)
        pause.settle(0.5)
        if not hands.in_front():
            return "Windows didn't put the game in front. Click into it first", None
    ctx.detect.forget()
    if closed or ctx.detect("disconnected") is True:
        return None, CLOSED if closed else CUT_OFF
    frame = drv.game_frame()
    if frame is None:
        return "there is no picture of the game", None
    prompt = prompt_text(ocr, frame)
    if shop_open(prompt):
        return "a shop is open. Leave it first", None
    if hands.typing:
        return "the chat is open. Close it with Enter or Esc first", None
    from bss.macro.errands import choice_open, find_dialog
    if (hands.moved or hands.clicked) and (find_dialog(frame) is not None or choice_open(frame)):
        return "a talk or a choice is open in the game. Finish it first", None
    lost = MOVED if hands.moved else pause.lost
    if not lost and flying:
        lost = "it was in the air, so it came down somewhere else"
    elif not lost and hands.clicked and state.get("where") == "errand":  # what it was about to answer may be another one
        lost = "you clicked in the game while it was talking or collecting something"
    elif not lost and key == "e" and not same_prompt(before, prompt):
        lost = "the prompt it was about to answer isn't there any more"
    elif not lost and state.get("where") == "field" and at_hive(ctx.detect):
        lost = "the character is back at the hive"
    if lost or hands.clicked and not ctx.sprinkler.menu_open:  # the run's own is open during a stay for a quest
        try:
            menu.hide()
        except OSError as e:
            ctx.log("warn", message=f"quest menu not closed ({e})")
    if not lost and not resting:
        back = ctx.controller.backend
        try:
            back.key_down("o")  # all the way out: the player may have turned the wheel
        except FocusLost:
            return "the game isn't in front any more", None
        try:
            pause.settle(0.85)
        finally:
            back.key_up("o")
        aim(drv)
        refresh = getattr(ctx.walker.speed_fn, "after_pause", None)
        if refresh:
            refresh()
    return None, lost


def off_course(ctx, why):
    """After a pause the character may be anywhere, and look any way: as after a disconnect, but for the server."""
    state = ctx.state
    state.update(where="unknown", facing_unknown=True, turned=0, field_here=None, converting=False, need_convert=True)
    if state.get("away") and why not in (CLOSED, CUT_OFF):
        state["wandered"] = True  # not at the spawn point any more, where the look for a hive begins
    ctx.deaths.forget()
    if getattr(ctx, "pins", None):
        ctx.pins.stale()  # you may have handed a quest in, or taken one


def time_passed(ctx, engine, seconds):
    """The run's clock stood still so long. What the game itself goes on with meanwhile is that much nearer."""
    state, visits = ctx.state, ctx.state.get("mob_visits", {})
    for mob in visits:
        visits[mob] -= seconds
    if state.get("balloon_at") is not None:
        state["balloon_at"] -= seconds
    if state.get("balloon_got") is not None:
        state["balloon_got"] -= seconds
    ctx.crabs.until -= seconds
    engine.time_passed(seconds)


def before_click(ctx):
    """Whoever is about to click has worked out the place already."""
    pause = getattr(ctx.controller, "pausing", None)
    pause.careful(ctx.controller.check_stop) if pause else ctx.controller.check_stop()


class Touched(Exception):
    """You clicked in the game while the quest menu was being read."""


def quest_reader(ctx, menu):
    """menu.read(only), begun again when you clicked in the game during a pause in the middle of it: the menu may be
    closed since, and the last click, which should close it, would open it."""
    plain = menu.wait

    def wait(seconds):
        pause = getattr(ctx.controller, "pausing", None)
        before = pause and pause.clicked
        plain(seconds)
        if pause and pause.clicked != before:
            raise Touched()

    def read(only=None):
        while True:
            menu.wait = wait
            try:
                return menu.read(only)
            except Touched:
                menu.wait = plain
                menu.hide()
            finally:
                menu.wait = plain
    return read


def window_of(drv, hands):
    """Where the game's window is, for Pause.window."""
    if drv.minimized():
        return pausing.MINIMISED
    if drv.game_window() is None:
        return pausing.CLOSED
    return pausing.FRONT if hands.in_front() else pausing.COVERED


def wire_pause(ctx, pause, drv, ocr, engine):
    """What the run's Pause needs of the real game. From here on the run can be paused; until here it has only loaded."""
    pause.hands, pause.log = Hands(), ctx.log
    pause.window = lambda: window_of(drv, pause.hands)
    pause.let_go = getattr(ctx.controller.backend, "release_left", pause.let_go)

    def careful():
        pause.settle(0)
        if not pause.hands.in_front():
            raise OSError("the game isn't in front any more")
    menu = questlog.QuestMenu(CheckedMouse(drv, careful), ocr, pause.settle, always_close=True)

    def prompt():
        frame = drv.game_frame()
        return prompt_text(ocr, frame) if frame is not None else ""
    pause.prompt = prompt
    pause.look = lambda *now: after_a_pause(ctx, drv, ocr, menu, *now)
    pause.passed = lambda seconds: time_passed(ctx, engine, seconds)
    pause.off_course = lambda why: off_course(ctx, why)
    pause.clock, ctx.controller.pausing = ctx.controller.clock, pause


def field_route(field, move, names):
    """Natro's way to a field: by cannon and parachute where it has one (move "cannon"), else walking.
    Pumpkin's flight lands just above the patch, so gtf_pumpkin adds the last steps down."""
    key = field.lower().replace(" ", "_")
    if move == "cannon" and f"gtf_{key}_cannon" in names:
        return "gtf_pumpkin" if key == "pumpkin" else f"gtf_{key}_cannon"
    return f"gtf_{key}"


def gather_task(settings, field, names, fields, pattern=None, size=None, reps=None, minutes=None, until_pct=None,
                click=True, check=None, stay=None, wish=None, kind=GatherTask):
    """A GatherTask for a field from the settings: its own setup, or the built-in pattern. wish: the kinds of tokens a
    quest needs (quests.stay_wish), which come before those that are good for the hive. kind: or a fight.FightTask."""
    key = field.lower().replace(" ", "_")
    route_to = field_route(field, settings["move"], names)
    if route_to not in names:
        raise ValueError(f"no route {route_to}.json yet")
    if wish is None and settings["mode"] == "fruit":
        wish = fruit.wish(settings["fruits"], field)
    setup = macro_settings.setup_for(settings, field)
    if pattern:  # asked for this one: keep the rest of the field's setup
        base = setup or macro_settings.FieldSetup()
        hint = None
        if pattern not in macro_settings.PATTERNS:
            macro_settings.load_pattern(pattern)
            hint = macro_settings.suggested_setup(pattern)
        setup = hint[1] if hint and hint[0] == field else base
        setup.pattern = pattern
    setup = setup or macro_settings.FieldSetup()
    ahk = macro_settings.load_pattern(setup.pattern)
    view, middle = macro_settings.natro_field(field)[0], macro_settings.field_middle(field)
    if ahk:
        centre = settings["sprinkler_middle"]
        spot = middle if centre else macro_settings.fitted_spot(field, setup, ahk)
        extra = {"setup": setup, "ahk": ahk, "view": view, "spot": spot, "centre": centre, "middle": middle,
                 "leave_from": macro_settings.leave_from(field, setup, spot), "half": macro_settings.field_half(field)}
    else:  # these run in our own way of facing, and their way home starts from where the path ends
        middle = spin(middle, view)
        extra = {"view": view, "middle": middle, "leave_from": (-middle[0], -middle[1])}
    sprinkler_key, sprinkler_type = macro_settings.sprinkler_of(settings)
    info = fields[field]
    if not info.get("length") or not info.get("width"):  # not measured: about its size, for the built-in patterns
        x, y = macro_settings.field_half(field)
        x, y = (y, x) if view % 4 == 2 else (x, y)
        info = {**info, "length": round(2 * y, 1), "width": round(2 * x, 1), "estimated": True}
    chosen = settings["tokens"]
    petals = {kind.partition(":")[2] for kind in wish or () if kind.startswith("petal:")}
    if settings["overhead"] and petals:  # what the quest asks for, whether or not it goes for tokens at other times
        extra["tokens"] = {"petals": petals - {"any"}}
    elif settings["overhead"] and chosen["on"]:  # with the camera level none are seen
        extra["tokens"] = {"hive": chosen["hive"], "wish": wish, "buffs": chosen["buffs"],
                           "coconuts": chosen["coconuts"], "field": field}
    task = kind(field, route_to, f"wf_{key}" if f"wf_{key}" in names else None, pattern=setup.pattern,
                size=size or setup.size, reps=reps or setup.reps,
                until_pct=until_pct or (FULL_BAG if settings["full_bag"] else setup.until_pct),
                max_minutes=minutes or setup.minutes, sprinkler_key=sprinkler_key, sprinkler_type=sprinkler_type,
                field_info=info, click=click, check=check, stay=stay, overhead=settings["overhead"],
                **extra)
    if settings["mode"] == "fruit":  # there it is about the fruits
        task.pollen = False
    return task


def trips_for(ctx, read=None):
    """What QuestTask does for a plan that isn't gathering (errands.py, feeding.py). read(ctx, title): the quests."""
    from bss.macro import errands, feeding
    return {"turn_in": lambda ctx, plan: errands.talk(ctx, plan.giver, plan.quest and plan.quest.name),
            "ant": lambda ctx, plan: errands.ant_challenge(ctx),
            "feed": lambda ctx, plan: feeding.feed(ctx, plan.quest.title, plan.objective.food, read),
            "booster": lambda ctx, plan: errands.boost(ctx, plan.colour) == "collected"}


class CheckedMouse:
    """The screen driver as the quest menu gets it: before every click and every few notches of the wheel, check()
    raises when the run is stopped or Roblox isn't in front, as it does for every key."""

    NOTCHES = 5  # 0.2 s of scrolling

    def __init__(self, drv, check):
        self.drv, self.check = drv, check
        self.game_frame, self.game_window = drv.game_frame, drv.game_window

    def click(self, x, y, sure=None):
        """sure(): asked last, when no pause can come any more. False: then nothing was clicked."""
        self.check()
        if sure and not sure():
            return False
        self.drv.click(x, y)
        return True

    def wheel(self, x, y, notches):
        way = 1 if notches > 0 else -1
        for done in range(0, abs(notches), self.NOTCHES):
            self.check()
            self.drv.wheel(x, y, way * min(self.NOTCHES, abs(notches) - done))


def quest_eyes(ocr):
    """The quest menu for the thread that looks at it while the character gathers. Made on that thread, as ScreenDriver
    wants it, and with nothing in it that could click or scroll."""
    drv = ScreenDriver()
    eyes = questlog.QuestMenu(types.SimpleNamespace(game_frame=drv.game_frame, game_window=drv.game_window), ocr,
                              time.sleep)
    eyes.pinned_list = lambda: pinned.read(drv.game_frame(), ocr)
    return eyes


def aim(drv):
    """The mouse to AIM in the game's window. Every round asks for it, and moving takes 0.08 s: not when it's there."""
    gw = drv.game_window()
    if gw:
        _, x, y, w, h = gw
        to = x + w * AIM[0], y + h * AIM[1]
        if math.dist(drv.cursor(), to) > 2:
            drv.move(*to)


def field_eyes(sight, haste, bar=None, coconuts=False):
    """lookout.Lookout's look() -> (places the character may stand in, its Haste, the tokens round it), or None without a
    picture. Made on its thread. sight: the run's SprinklerSight, which knows whether the quest menu is open and whether
    the camera is straight above: only from there are tokens looked for. bar: a buffbar.BuffBar; then the buffs that are
    on come last, as long as tokens are looked for, and with sight.bubbles() whether the Pop Star is; while it is, the bubbles
    come with the tokens. coconuts: the falling ones (coconuts.py) come with the tokens."""
    drv, turns = ScreenDriver(), itertools.count()
    star_at = None

    def look():
        nonlocal star_at
        frame = drv.game_frame()
        if frame is None:
            return None
        tokens, buffs = [], ()
        if sight.overhead and getattr(sight, "petals", None) is not None:  # a quest asks for petals of these colours: nothing else counts
            from bss.macro.petals import blooms, petals
            tokens = [*blooms(frame, sight.menu_open), *petals(frame, sight.petals, sight.menu_open)]
        elif sight.overhead:
            from bss.macro.tokens import TURNS, find
            tokens = find(frame, sight.menu_open, next(turns) % TURNS)
            if getattr(sight, "dangers", None):  # first of all: what the Coconut Crab does is not to be missed
                from bss.macro.claws import find as harm
                tokens = [*harm(frame, sight.menu_open), *tokens]
            if getattr(sight, "rims", None) and sight.rims():
                from bss.macro.rims import find as by_rim
                tokens = [*tokens, *by_rim(frame, sight.menu_open)]
            if coconuts and not getattr(sight, "dangers", None):
                with contextlib.suppress(Exception):  # the rest matters more
                    from bss.macro.coconuts import find as falling
                    tokens = [*tokens, *falling(frame, sight.menu_open)]
            with contextlib.suppress(Exception):  # where it stands and its Haste matter more
                buffs = (bar.read(frame),) if bar else ()
            if getattr(sight, "bubbles", None) and sight.bubbles():
                from bss.macro import bubbles
                with contextlib.suppress(Exception):
                    now, star = time.perf_counter(), bubbles.pop_star(frame)
                    buffs = ({**(buffs[0] if buffs else {}), "pop_star": star},)
                    star_at = now if star else star_at
                    if star_at is not None and now - star_at <= bubbles.STAR_S:
                        tokens = [*tokens, *bubbles.find(frame, sight.menu_open)]
        return sight.places(frame), haste.read(frame), tokens, *buffs
    return look


def field_reader(ocr, clock, night=False):
    """lookout.Lookout's read(name), made on its thread. Nothing in it could press a key or click. night: whether
    anybody wants to know if it is dark."""
    drv = ScreenDriver()
    detect = Detect(load_profile(), drv.game_frame, clock, ocr=ocr)

    def feed():
        frame = drv.game_frame()
        return None if frame is None else fields_here(frame, ocr)

    def dark():
        frame = detect.frame() if night else None
        return None if frame is None else night_in(frame)
    reads = {"bag": lambda: detect.value("backpack_pct"), "disconnected": lambda: detect.value("disconnected"),
             "hive": lambda: at_hive(detect), "fields": feed, "night": dark,
             "honey": lambda: read_honey(lambda: detect.value("honey"), time.sleep)}
    return lambda name: reads[name]()


def death_look(ocr, clock):
    """died.DeathWatch's look(), made on its thread."""
    drv = ScreenDriver()
    detect = Detect(load_profile(), drv.game_frame, clock)

    def look():
        detect.forget()  # the clock stands still during a pause, and the first picture of it would do for all of it
        empty = detect.value("backpack_empty")
        return shows_death(detect.frame(), empty, ocr)
    return look


def feed_look(ocr):
    """drops.FeedWatch's look(), made on its thread."""
    drv = ScreenDriver()

    def look():
        frame = drv.game_frame()
        return None if frame is None else feed_rows(frame, ocr)
    return look


def crab_eyes():
    """crab.CrabWatch's and snail.SnailWatch's grab(), made on its thread."""
    return ScreenDriver().game_frame


def feed_reader(ocr):
    """vicious.ViciousWatch's read(), made on its thread."""
    drv = ScreenDriver()

    def read():
        frame = drv.game_frame()
        return None if frame is None else feed_lines(frame, ocr)
    return read


def hunt_task(ctx, settings, names):
    """The hunt for the Vicious Bee, if it is switched on and there is a field to look in, else None."""
    chosen = settings["vicious"]
    if not chosen["on"]:
        return None
    ways = {f: field_route(f, settings["move"], names) for f, (bees, _way) in VICIOUS_FIELDS.items()
            if chosen["fields"].get(f) and (settings["hive_bees"] or 0) > bees}
    ways = {f: route for f, route in ways.items() if route in names and f"wf_{f.lower().replace(' ', '_')}" in names}
    if not ways:
        ctx.log("warn", message="no Vicious Bee hunting: no field is left to look in with that many bees in the hive")
        return None
    return HuntTask(ways, chosen["every_minutes"], chosen["during_quests"])


class SpareOcr:
    """An OCR worker of its own for that thread. The run's one has a queue: a look at the whole quest menu takes it for
    0.3 s (measured on a saved picture; more when a line has to be read again), and the shop guard would have to wait
    for that. It also starts anew after a read that failed, which takes 3 s and would hold up all of them. It starts
    with the first look, so a run without quests has none, and after close() nothing starts it again."""

    def __init__(self, make=OcrService):
        self.make, self.ocr, self.over = make, None, False
        self.lock = threading.Lock()

    def __call__(self, frame, masks=None):
        with self.lock:
            if self.over:
                return None
            self.ocr = self.ocr or self.make()
        read = self.ocr(frame, masks)
        if self.over:  # closed in the meantime: this read may have started the worker again
            self.ocr.close()
        return read

    def close(self):
        with self.lock:
            self.over = True
        if self.ocr:
            self.ocr.close()


def planter_ways(settings, names):
    """{field: the way there} of the fields with a way there and one home."""
    ways = {f: field_route(f, settings["move"], names) for f in load_fields()}
    return {f: way for f, way in ways.items() if way in names and f"wf_{f.lower().replace(' ', '_')}" in names}


def planter_task(ctx, settings, names, gather_in):
    """The planters, if they are switched on and a slot is the macro's to work on, else None."""
    from bss.macro import planters
    chosen = settings["planters"]
    if not chosen["on"]:
        return None
    ways = planter_ways(settings, names)
    slots, leave, wrong = planters.sort_out(settings, ways)
    for why in wrong:
        ctx.log("warn", message=f"planters: {why}")
    if not slots:
        return None
    return planters.PlanterTask(slots, leave, ways, lambda f, minutes: gather_in(f, minutes=minutes, stay=False),
                                chosen["collect"], chosen["gather_minutes"])


def make_tasks(ctx, settings, gather, names, fields, read_quests, click=True, make_watch=None,
               pins=None):
    """The tasks for these settings: always converting, then what was chosen on the Macro page. gather is the
    task for settings["field"]; read_quests(only=None) reads the quest menu; make_watch: see QuestTask.
    pins: a pinned.Tracker, which opens the menu only when the pinned quests don't tell enough."""
    from bss.macro import easiest, errands, fight
    convert = ConvertTask(balloon=settings["balloon"])
    tasks = [convert]
    if getattr(ctx, "hop", None):
        tasks.append(HopTask())
    # In DispenserTask's order: QuestTask takes one that is still ready after a stay ended for it for one nobody does
    wanted = errands.switched_on(settings)
    if settings["beesmas"]["wreath"]:
        tasks.append(errands.WreathTask())
    if wanted:
        collecting = errands.DispenserTask()
        tasks.append(collecting)
        # Near the run's end the balloon, up to 10 minutes, would use up the time a stay was ended for
        convert.errand = lambda ctx: errands.time_left(ctx) < errands.TRIP_S + 30 and collecting.ready(ctx)
    hunt = ctx.hunt = hunt_task(ctx, settings, names)
    if "memory:night" in wanted:  # looks for the night, too
        ctx.hunt = night_eye(hunt)
    if hunt:
        tasks.append(hunt)
        other = convert.errand  # the night is shorter than the balloon takes; that is converted after the hunt
        convert.errand = lambda ctx: hunt.due(ctx) or bool(other and other(ctx))

    def gather_in(field, **kw):
        """gather_task for a field that the player didn't choose for this run: that its set-up names a pattern which was
        deleted since is no reason to do nothing."""
        try:
            return gather_task(settings, field, names, fields, click=click, **kw)
        except ValueError as e:
            instead = gather_task({**settings, "fields": {}}, field, names, fields, click=click, **kw)
            ctx.log("warn", message=f"{field}: {e}. Until then it is the built-in {instead.pattern} there")
            return instead

    planters = planter_task(ctx, settings, names, gather_in)
    if planters:
        tasks.append(planters)

    def dispenser_ready(ctx):
        if errands.time_left(ctx) < 2 * errands.TRIP_S:  # the way home, and then DispenserTask wants TRIP_S
            return None
        ready = [name for name in wanted if errands.calls_home(ctx, name)]
        return errands.ready_text(ready[0]) if ready else None

    def calls(ctx):
        """Why to end a stay in a field for something that is waiting, or None."""
        return dispenser_ready(ctx) or (planters.calls_home(ctx) if planters else None)
    waiting = bool(wanted or planters)

    paces = easiest.Paces(settings, getattr(ctx, "errands", None))

    def plan(quests, ctx, ask=questlog.choose, **how):
        left = errands.time_left(ctx)  # near the run's end no trip is started that would go on past it
        now = settings if left > errands.ANT_TRIP_S else {**settings, "ant_quests": False}
        return ask(quests, now, ctx.controller.clock.now(), ctx.state.get("mob_visits"),
                   blocked=ctx.state.get("quest_blocked", ()),
                   errands=ctx.errands if left > errands.TRIP_S else None, wall=ctx.now(),
                   paces=paces, **how)

    def read_menu(ctx, only=None):
        opened = True
        if pins:
            if QuestTask.talks(ctx):  # did he take it, and is there a new one? The menu tells
                pins.stale()
            quests, opened = pins.look(only)
        else:
            quests = read_quests(only)
        if only is None:
            if opened:  # the pinned list alone doesn't tell which quests are gone
                errands.menu_seen(ctx, None if quests is None else [q.title for q in quests])
            if hunt and quests is not None:
                hunt.quest = questlog.wants_vicious(quests, settings)
            if quests is not None and getattr(ctx, "live", None):
                ctx.live.quests(quests)
        return quests

    def pin(quests, plan):
        """The quest it goes for now, and those of the givers it works for. Trouble with it is no trouble for the stay."""
        if not pins:
            return
        pins.working = plan.quest.title if plan else None
        first = [q for q in quests if plan and q.title == pins.working]
        theirs = [q for q in quests if not q.done and q not in first and q.turn_in_to in settings["auto_quests"]]
        try:
            pins.pin(first + theirs)
        except (StopRequested, Crab, Died):
            raise
        except Exception as e:
            ctx.log("warn", message=f"the quests couldn't be pinned ({in_short(e)})")

    def then_look(trip):
        """A trip changes what is in the menu."""
        def go(ctx, plan):
            try:
                return trip(ctx, plan)
            finally:
                if pins:
                    pins.stale()
        return go

    def to_hand_in(quests, ctx):
        """The finished quests that a talk can hand in right now."""
        now = ctx.now()
        if errands.time_left(ctx) <= errands.TRIP_S:
            return []
        return [q for q in questlog.ready_to_hand_in(quests, settings)
                if ctx.errands.due(f"giver:{q.turn_in_to}", now)]

    def calls_home(ctx):
        return "a Vicious Bee hunt" if hunt and hunt.due(ctx) else None

    def keep_mobs(ctx):
        now, wall = ctx.controller.clock.now(), ctx.now()
        ctx.errands.keep_mobs({key: wall - (now - at) for key, at in ctx.state.get("mob_visits", {}).items()})

    if settings["mode"] == "quests":
        ctx.state["shut"] = None  # which machines of Beesmas aren't unlocked: the quest menu tells
        by_task = questlog.by_task(settings)
        quests = QuestTask(
            read=read_menu, plan=lambda quests, ctx: plan(quests, ctx, beesmas_first=beesmas_turn(ctx)),
            make_gather=lambda f, mins, check, wish: gather_in(f, minutes=mins, check=check, wish=wish),
            make_fight=lambda f, check: gather_in(f, check=check, kind=fight.FightTask),
            parts=lambda quests, ctx: plan(quests, ctx, questlog.upcoming),
            fallback=settings["field"], minutes=settings["quest_minutes"],
            trips={k: then_look(t) for k, t in trips_for(ctx, read_menu).items()},
            auto=settings["auto_quests"], stuck=lambda quests: questlog.stuck(quests, settings),
            make_watch=make_watch, errand=calls if waiting else None, meanwhile=stand_in(settings),
            waits=lambda quests, ctx: plan(quests, ctx, questlog.waiting),
            hands_in=lambda quest: questlog.takes_it_in(quest, settings), pin=pin, paces=paces,
            order=(lambda quests, ctx: plan(quests, ctx, easiest.order)) if by_task else None,
            upcoming=(lambda quests, ctx: plan(quests, ctx, questlog.upcoming)) if by_task else None,
            to_hand_in=to_hand_in, ways=bool(pins and by_task), calls_home=calls_home, keep_mobs=keep_mobs,
            glance=pins and pins.glance, knows=pins and pins.knows)
        tasks.append(quests)
        first = convert.errand  # the balloon can wait, a finished quest shouldn't; unless the blessing is long over
        convert.errand = lambda ctx: quests.hand_in_waits(ctx) and not blessing_old(ctx) or bool(first and first(ctx))
        return tasks
    turns = [f for f in settings["rotation"] if f in fields]
    if len(turns) > 1:
        tasks.append(RotationTask([gather_task(settings, f, names, fields, click=click, stay=False) for f in turns]))
        return tasks
    if waiting:  # one field for the whole run, but home when a dispenser is ready
        gather.check, gather.stay, gather.check_s = calls, True, 600
    if settings["field"] == CRABS_FIELD:
        def back(ctx):
            return (calls(ctx) if waiting else None) or (
                None if left_alone(ctx) else f"back to {CRABS_FIELD}")
        instead = gather_in(stand_in(settings), check=back, stay=True)
        instead.check_s = gather.check_s  # sooner than that DispenserTask may not collect the next one yet
        gather = OneFieldTask(gather, instead)
    tasks.append(gather)
    return tasks


def wire_errands(ctx, settings, drv, ocr):
    """What errands.py needs of the real game. Every click first checks that Roblox is in front and the run
    isn't stopped, like every key."""
    from bss.macro import errands

    def at(x, y):
        before_click(ctx)
        gw = drv.game_window()
        if gw is None:
            raise RuntimeError("Roblox isn't open")
        return gw[1] + x, gw[2] + y
    ctx.settings, ctx.errands = settings, errands.ErrandState()
    ctx.handed_in = handed_in.record

    def prompt():
        frame = drv.game_frame()
        return prompt_box_text(ocr, frame) if frame is not None else ""
    ctx.prompt, ctx.frame, ctx.ocr, ctx.now = prompt, drv.game_frame, ocr, time.time
    ctx.click = lambda x, y: drv.click(*at(x, y))
    ctx.point = lambda x, y: drv.move(*at(x, y))

    def drag(x1, y1, x2, y2, sure=None):
        """sure(): asked last, when no pause can come any more. False: then nothing was dragged."""
        ends = *at(x1, y1), *at(x2, y2)
        if sure and not sure():
            return False
        drv.drag(*ends)
        return True
    ctx.drag = drag

    def type_digits(digits, sure):
        """As text (input.type_text), never with the number keys: those use what lies on the hotbar. sure(): as for drag."""
        before_click(ctx)
        if not sure():
            return False
        type_text(digits)
        return True
    ctx.type_digits = type_digits
    ctx.wheel = lambda x, y, notches: drv.wheel(*(int(v) for v in at(x, y)), notches)


def mobs_from_before(ctx):
    """The mobs that an earlier run has beaten aren't back any sooner for a new one."""
    since = ctx.now() - ctx.controller.clock.now()
    ctx.state["mob_visits"] = {key: at - since for key, at in ctx.errands.mobs(ctx.now()).items()}


def wire_watches(ctx, deaths, crabs, hide_menu, vicious=None, snails=None, servers=None):
    """Whoever waits on the controller hears from them. hide_menu closes the quest menu, if it is open."""
    ctx.deaths, ctx.crabs, ctx.hide_menu, ctx.vicious, ctx.snails = deaths, crabs, hide_menu, vicious, snails

    ctx.servers = servers

    def interrupt():
        if servers and not ctx.state.get("away") and servers.moved():  # away: it is on its way to a hive already
            ctx.log("warn", message="the game went to another server: claiming a hive there")
            ctx.state.update(away=True, wandered=False, moved=True,  # and there nothing is open
                             question_open=False, feed_open=False, items_open=False, memory_open=None)
            servers.check()
        deaths.check()  # first: who has died needn't run from anything any more
        crabs.check()
        if vicious:
            vicious.check()
    ctx.controller.interrupt = interrupt


_printing = threading.Lock()  # the watches and the uptime write from threads of their own


def put_out(print_fn, line):
    with _printing:
        try:
            print_fn(line, flush=True)
        except UnicodeEncodeError:  # a sign read off the screen that the output has no letter for: the run goes on
            print_fn(ascii(line), flush=True)


def take_honey(ctx, meter, start, why):
    """Read the honey counter (the middle of 3 reads) for honey per hour; never stops the run, which began at start on
    its clock."""
    try:
        v = read_honey(lambda: ctx.detect.value("honey"), ctx.controller.wait)
    except (StopRequested, Crab):
        raise
    except Exception as e:  # a reading is only for the log
        ctx.log("warn", message=f"honey not read ({type(e).__name__}: {e})")
        return
    count_honey(ctx, meter, start, why, ctx.controller.clock.now(), v)


def count_honey(ctx, meter, start, why, when, v):
    """The honey counter said v then."""
    if meter.readings and when - start <= meter.readings[-1][0]:  # read before the last one that counted
        return
    kept = meter.add(when - start, v)
    if kept and hasattr(ctx, "uptime"):
        ctx.uptime.due()  # the tracker's chart goes by the file
    info = {"why": why, "honey": short(v) if v else "unread", "kept": kept}
    if meter.seconds:
        info.update(gained=short(meter.gained), per_hour=short(meter.rate))
    ctx.log("honey", **info)


def close_menu(ctx, menu):
    """A run stopped while it gathered for a quest left it open, over the left of the picture."""
    try:
        menu.hide()
    except StopRequested:
        raise
    except Exception as e:
        ctx.log("warn", message=f"the quest menu couldn't be closed ({in_short(e)})")


@stoppable
def run(settings=None, pattern=None, size=None, reps=None, until_pct=None, gather_minutes=None, click=True,
        print_fn=print, stop=None, trial=None):
    """Run with the given settings (see settings.py; default: the saved ones) until it is stopped, or until the time is
    up if they have a limit. The run's time is its controller's clock. trial(ctx, settings, ways, make_gather): a task to
    do once instead of all others, see planters.py's commands."""
    settings = fruit.settled({**macro_settings.DEFAULTS, **(settings or macro_settings.load())})
    field, hive_slot = settings["field"], settings["hive_slot"]
    speed, minutes = settings["speed"], settings["minutes"]
    fields = load_fields()
    for f in [field, *settings["rotation"]]:
        if f not in fields:
            raise ValueError(f"unknown field {f!r}; choose from {', '.join(fields)}")
    names = route_names()
    gather = gather_task(settings, field, names, fields, pattern, size, reps, gather_minutes, until_pct, click)
    if trial:
        trial(None, settings, planter_ways(settings, names), None)  # what speaks against it is said before anything moves
    drv = ScreenDriver()
    if not focus_game(drv) and trial:  # a run opens the game by itself
        raise RuntimeError("Roblox isn't open")
    stop = stop or threading.Event()
    before, saved_as, began = past_runs()[0], run_name(), time.time()  # before: read while this run has no file yet
    # Until the first orient or reset the camera may face any way: no blind walking (see walk_home)
    ctx = types.SimpleNamespace(state={"where": "unknown", "facing_unknown": True, "full_only": settings["full_bag"]},
                                events=Tally())
    ctx.controller = make_controller(stop=stop, armed=True)
    start = ctx.controller.clock.now()
    meter = HoneyMeter()
    times, turned_in, bees = DayTimes(began), deque(maxlen=500), deque(maxlen=500)  # for the chart

    def write(event, **info):
        t = round(ctx.controller.clock.now() - start, 1)
        ctx.events.add(t, event, info)
        times.look(t, time.time())
        if event == "handed_in":
            turned_in.append([round(time.time(), 1), str(info.get("giver")), str(info.get("quest"))])
        elif event == "vicious" and info.get("result") == "defeated":
            bees.append(round(time.time(), 1))
        put_out(print_fn, f"{t:9.1f}s  {event:<9} " + ", ".join(f"{k}={v}" for k, v in info.items()))

    def so_far():
        return run_summary(ctx, meter, what, ctx.controller.clock.now() - start, began, times.marks, turned_in,
                           bees)

    def save(result=None):
        """What the run did so far, into its file. Returns where that is."""
        summed = so_far()
        if result:
            return save_run({**summed, "result": result}, name=saved_as)
        ctx.summary = notifier.summary = summed
        return save_run(summed, name=saved_as)
    what = "Quests" if settings["mode"] == "quests" else " + ".join(settings["rotation"]) or field
    # Not log: the honey report says it too
    ctx.uptime = Uptime(ctx.controller.clock.now, write, lambda: save("running"), before)
    # A thread of its own takes the picture, with a driver of its own: that's how ScreenDriver wants it
    notifier = Notifier(settings, log=write, frame=lambda: ScreenDriver().game_frame(), ran=ctx.uptime,
                        chart=lambda: chart.data(so_far(), time.time()))
    ctx.live = LiveState(so_far, ctx.uptime.session, ctx.uptime.total)
    try:
        bot.ensure(settings)
    except Exception:  # the run is worth more than commands from Discord
        write("warn", message="no commands from Discord: the bot couldn't be started")
    for secret in ("webhook", "bot"):  # its address and token: from here on nothing can print them
        settings.pop(secret)
    try:
        ctx.server = server_link(settings.pop("private_server"))
    except ValueError:  # none given
        ctx.server = None

    def log(event, **info):
        write(event, **info)
        notifier.event(event, info)
        ctx.live.event(event, info)
        if event in ("converted", "balloon", "gathering", "gathered"):  # gathering: staying out, bag near empty
            take_honey(ctx, meter, start, event)
    ctx.log = log
    ctx.count_honey = lambda when, v: count_honey(ctx, meter, start, "in the field", when, v)

    def aim_mouse():
        """Pointer over open ground, above where dialogs and below where the HUD sit, so a held click
        only swings the tool (it never lands on a button)."""
        ctx.controller.check_pause()
        aim(drv)
    ctx.aim_mouse = aim_mouse
    pause = getattr(stop, "pause", None)  # stopping.stoppable has put it there
    paused = (lambda: pause.on) if pause else lambda: False
    model = SpeedModel.from_entered_speed(speed)
    ctx.speed = model
    # The looks on the way are on a thread of their own, so with a driver of their own
    ctx.walker = Walker(ctx.controller, LiveSpeed(model, drv.game_frame, HasteReader(), log=log,
                                                  now=ctx.controller.clock.now,
                                                  background=lambda: ScreenDriver().game_frame()))
    def read_prompt():
        frame = drv.game_frame()
        return prompt_text(ocr, frame) if frame is not None else ""

    # notifier first: whatever goes wrong in or around the rest, it says how the run ended
    with notifier, ctx.live, OcrService() as ocr, contextlib.closing(SpareOcr()) as spare_ocr, \
            contextlib.closing(SpareOcr()) as field_ocr, high_resolution_timer(), stay_awake(), ctx.uptime, \
            ShopGuard(read_prompt, stop, log=log, paused=paused) as guard, \
            DeathWatch(lambda: death_look(field_ocr, ctx.controller.clock), log=log, pause=pause) as deaths, \
            CrabWatch(crab_eyes, log=log, now=ctx.controller.clock.now, paused=paused) as crabs, \
            SnailWatch(crab_eyes, log=log, now=ctx.controller.clock.now, paused=paused) as snails, \
            ViciousWatch(lambda: feed_reader(field_ocr), paused=paused) as vicious, ServerWatch() as servers:
        ctx.guard = guard
        ctx.detect = Detect(load_profile(), drv.game_frame, ctx.controller.clock, ocr=ocr)
        ctx.sprinkler = SprinklerSight(drv.game_frame, ctx.controller.wait)
        ctx.field_sight = FieldSight(drv.game_frame)
        ctx.hive_sight = HiveSight(drv.game_frame)
        ctx.lookout = lambda: Lookout(lambda: field_eyes(ctx.sprinkler, HasteReader(),
                                                         BuffBar() if settings["tokens"]["buffs"] else None,
                                                         settings["tokens"]["coconuts"]),
                                      lambda: field_reader(field_ocr, ctx.controller.clock, bool(ctx.hunt)),
                                      ctx.controller.clock.now).start()
        ctx.field_here = lambda: current_field(drv.game_frame(), ocr)
        ctx.fields_here = lambda: fields_here(drv.game_frame(), ocr)
        ctx.sprinkler_refused = lambda: sprinkler_refusal(feed_lines(drv.game_frame(), ocr))

        def blessed():
            frame = drv.game_frame()
            return frame is not None and blessing_in(feed_lines(frame, ocr))
        ctx.blessed = blessed
        ctx.runner = RouteRunner(ctx.controller, ctx.walker, ctx.detect, hive_slot=hive_slot or 1)
        ctx.runner.wall = lambda: Wall(drv.game_frame, ctx.controller.clock.now)
        ctx.runner.circle = lambda: circle_in(drv.game_frame())
        ctx.runner.beside_ramp = lambda: beside_ramp(drv.game_frame())
        ctx.runner.tell, ctx.runner.read = ctx.log, lambda: ctx.prompt()
        ctx.state["slot_unknown"] = hive_slot is None
        ctx.rescan_slot = lambda: rescan_slot(ctx, ocr, drv)
        ctx.hop, ctx.change_server = getattr(stop, "hop", None), lambda: change_server(ctx, ocr, drv)

        wire_errands(ctx, settings, drv, ocr)
        mobs_from_before(ctx)
        menu = questlog.QuestMenu(CheckedMouse(drv, lambda: before_click(ctx)), ocr, ctx.controller.wait,
                                  log=lambda m: write("warn", message=m), always_close=True)
        wire_watches(ctx, deaths, crabs, menu.hide, vicious, snails, servers)
        # spare_ocr is free then: the quest watch only reads during a stay in a field
        ctx.feed_watch = lambda drops: FeedWatch(lambda: feed_look(spare_ocr), drops, ctx.controller.clock.now, paused)

        pins = ctx.pins = pinned.Tracker(menu, quest_reader(ctx, menu), lambda: pinned.read(drv.game_frame(), ocr),
                              ctx.controller.clock.now, ctx.controller.wait,
                              log=lambda m: write("quest", message=m)) if settings["pin_quests"] else None

        def make_watch(title, objective):
            # write, not log: that the menu doesn't stay open only makes a stay end later, which is no news for Discord
            watch = questlog.QuestWatch(menu, lambda: quest_eyes(spare_ocr), title, objective, log=write,
                                        pins=pins and (lambda title: pinned.named(pins.pinned(), title)))
            watch.paused = paused
            return watch
        if trial:
            ctx.hunt = None
            once = trial(ctx, settings, planter_ways(settings, names),
                         lambda f, m: gather_task(settings, f, names, fields, minutes=m, click=click, stay=False))
            tasks, work, tried = [ConvertTask(), once], once.run, []

            def one_try(ctx):
                tried.append(1)
                work(ctx)
            once.run = one_try
        else:
            tasks = make_tasks(ctx, settings, gather, names, fields, quest_reader(ctx, menu), click, make_watch, pins)
        engine = Engine(ctx, tasks,
                        recover=lambda ctx: bring_back(ctx, ocr, drv), log=log)
        if pause:
            wire_pause(ctx, pause, drv, ocr, engine)
        ctx.deadline = None if minutes is None else start + minutes * 60  # gathering stops here
        if settings["balloon"]:  # nobody knows when the balloon was converted before this run
            ctx.state["balloon_at"] = ctx.controller.clock.now()
        real_pick = engine.pick
        def pick():  # out of time: end the run instead of idling
            if ctx.state.get("needs_you"):  # something only the player can answer is open on the screen
                log("needs_you", message=ctx.state["needs_you"])
                stop.set()
                return None
            if trial and tried:
                stop.set()
                return None
            if ctx.deadline is not None and ctx.controller.clock.now() >= ctx.deadline:
                stop.set()
                return None
            return real_pick()
        engine.pick = pick
        if not trial and not game_is_on(ocr, drv):
            log("rejoin", message="Bee Swarm Simulator isn't open: opening it")
            ctx.state["away"] = True  # bring_back joins and claims a hive
        try:
            while True:
                try:
                    if not ctx.state.get("away") and ctx.detect.value("disconnected") is not True:
                        close_menu(ctx, menu)
                    bring_back(ctx, ocr, drv)
                    take_honey(ctx, meter, start, "start")
                    bag_first(ctx)
                    break
                except BrokenOff as e:  # the player moved the character during a pause: once more
                    let_go(ctx.controller)
                    log("broken_off", task="start", why=str(e))
            ctx.result = engine.run(max_tasks=None)
        except StopRequested as e:
            ctx.result = "stopped"
            log("end", reason="stopped", **why(e))
        except Exception:
            if not drv.minimized():
                raise
            ctx.result = "stopped"  # minimised on the way to the first task: nothing could be read
            log("end", reason="stopped")
        finally:
            ctx.controller.release_all()
            ctx.uptime.stop()
            try:
                saved = f"Run saved to {save()}"
            except OSError as e:
                saved = f"Run summary not saved: {e}"
            ctx.uptime.say()
            print_fn(saved)
            print_fn(summary_text(ctx.summary))
            if ctx.state.get("needs_you"):
                print_fn(ctx.state["needs_you"])
    return ctx


@stoppable
def item_menu_only(settings, work, print_fn=print, stop=None):
    """work(ctx) with what errands.py has of the real game, for a look at the item menu. No task, and no key is pressed."""
    drv = ScreenDriver()
    if not focus_game(drv):
        print_fn("Roblox isn't open")
        return 1
    ctx = types.SimpleNamespace(state={})
    ctx.log = lambda event, **info: put_out(print_fn, f"{event:<9} " + ", ".join(f"{k}={v}" for k, v in info.items()))
    ctx.controller = make_controller(stop=stop, armed=True)
    with OcrService() as ocr, high_resolution_timer():
        ctx.detect = Detect(load_profile(), drv.game_frame, ctx.controller.clock, ocr=ocr)
        wire_errands(ctx, settings, drv, ocr)
        try:
            return work(ctx)
        except StopRequested:
            print_fn("stopped")
            return 1


def run_summary(ctx, meter, field, seconds, began=None, marks=None, turned_in=(), bees=()):
    """What a run did, for bss_macro_runs/: honey per hour and how often each thing happened. seconds: how long it ran,
    pauses not counted; began: when it did, by the computer's clock; marks: DayTimes', by which chart.py knows the time
    of day of each count; turned_in: [when, giver, quest] of each; bees: when each Vicious Bee was defeated."""
    began = time.time() - seconds if began is None else began
    return {"field": field, "started": time.strftime("%Y-%m-%d %H:%M", time.localtime(began)),
            "began": began, "marks": list(marks or [[0.0, began]]), "handed_in": list(turned_in),
            "vicious": list(bees),
            "minutes": round(seconds / 60, 1), "result": getattr(ctx, "result", "error"),
            "events": dict(ctx.events.counts), **meter.summary()}


def summary_text(s):
    if not s["measured_seconds"]:
        honey = "Honey per hour: not enough readings (needs one at the start and one after a convert)."
    else:
        honey = (f"Honey: {short(s['honey_gained'])} in {s['measured_seconds'] / 60:.1f} min = "
                 f"{short(s['honey_per_hour'])} per hour")
    ev = s["events"]
    return (f"{s['field']}, {s['minutes']} min: {ev.get('gathered', 0)} gather cycles, "
            f"{ev.get('converted', 0)} converts, {ev.get('home_reset', 0)} resets, {ev.get('fail', 0)} failed tasks.\n"
            + (f"Vicious Bee: {hunted(ev)}.\n" if hunted(ev) else "")
            + honey)
