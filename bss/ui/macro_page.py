"""The tracker's Macro page: what the macro will do and its start button, and below that a tab for each part of it.

The start and the tabs stay in place while a tab scrolls. A tab is built when it is first opened. A change that only
alters some words or colours updates those (macro_follow); one that adds or moves things builds the tab again where
it was (macro_redraw).

The macro itself runs as its own program (python -m bss.macro run) with the settings saved here, so a busy
window never upsets its timing. The stop key and the button end a run (see stopping.py), and so does minimising
Roblox. The pause key and its button pause it, and let it go on again. Any window in front of Roblox, this one
included, pauses it too, until nobody has touched the computer for a while.
"""

import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from dataclasses import asdict
from tkinter import filedialog, messagebox

from bss.core.clicker import AutoClicker, not_over_the_game
from bss.core.hotkey import VK_KEYS, HotKey, cue
from bss.macro import settings as macro_settings
from bss.macro import bot, chart, course, fruit, stopping, webhook
from bss.macro.ahk import SIZES
from bss.macro.engine import load_fields
from bss.macro.memory import cost_text, data as memory_data, items_of
from bss.macro.outline import field_mix
from bss.macro.quests import whose
from bss.macro.rejoin import server_link
from bss.macro.session import UptimeShown, newest_run, past_runs, uptime
from bss.macro.tokens import KINDS
from bss.macro.vicious import FIELDS as VICIOUS_FIELDS
from bss.paths import HERE
from bss.ui import theme
from bss.ui.widgets import (
    B, BERRY, BG, CREAM, EDGE, FAINT, FIELD, G, GLYPH, H, HONEY, LEAF, MUTED, PAGE_PAD, PAGE_WIDTH, POLLEN, S, WAX, Btn, Card,
    Choice, Entry, Segments, Switch, Tile, Tiles, Words, clickable, counted, hint, pollen_cell, walk,
)

LOG_LINES = 300
END = 10 ** 6  # further down than any tab goes
MOVES = {"cannon": "Cannon and parachute", "walk": "Walking"}
GIVERS = macro_settings.GIVERS
DISPENSERS = (("blueberry", "Blueberries", "Every 4 hours"), ("strawberry", "Strawberries", "Every 4 hours"),
              ("glue", "Glue", "Every 22 hours"), ("ant_pass", "Ant Pass", "Every 2 hours"),
              ("wealth_clock", "Wealth Clock", "Every hour"))
TO_KNOW = {"glue": "Uses up one Gumdrop from your inventory each time.", "ant_pass": "Only with fewer than 10 of them."}
PICTURES = {"blueberry": "Blueberry", "strawberry": "Strawberry", "glue": "Glue", "ant_pass": "Ant Pass",
            "wealth_clock": "Wealth Clock"}
# The machines of Beesmas: what each is called here, its picture, how often it is ready and what it gives
BEESMAS = (("stockings", "Stockings", "Beequip Case", "Every hour", "A Beequip and two other items. It counts all 3."),
           ("wreath", "Honey Wreath", "Honey Wreath", "Every 30 minutes", "Makes honey of a bag that is at least half full."),
           ("feast", "Beesmas Feast", "Beesmas Feast", "Every 90 minutes", "Bond, treats, berries and seeds."),
           ("gingerbread", "Gingerbread House", "Gingerbread Bear", "Every 2 hours", "A Gingerbread Bear. They pile up."),
           ("snow_machine", "Snow Machine", "Snowflake", "Every 2 hours", "Snow on every field. The server is told your name."),
           ("candles", "Honeyday Candles", "Honeyday Candles", "Every 4 hours", "Three red bees for 30 minutes, and waxes."),
           ("samovar", "Samovar", "Samovar", "Every 6 hours", "Nectar, Honeysuckle and other items."),
           ("lid_art", "Lid Art", "Onett", "Every 8 hours", "Three bees, seeds and other items."),
           ("gummy_beacon", "Gummy Beacon", "Gummy Beacon", "Every 8 hours", "Gumdrops on five fields. The server is told your name."))
# The Memory Match machines: its picture, how often it is ready and what else there is to know (the price: memory.py)
MEMORY = (("normal", "Memory Match", "Every 2 hours", ""), ("mega", "Mega Memory Match", "Every 4 hours", "It wants 15 badges."),
          ("extreme", "Mega Memory Match", "Every 8 hours", ""),
          ("night", "Night Bell", "Every 8 hours", "Over 11 jumps: this one can fail."),
          ("winter", "Winter Memory Match", "Every 4 hours", "After Spirit Bear's quest."))
# The pictures of the parts on the overview's cards; the Stump Snail has its field, Discord a sign
BOARD_PICTURES = {"Dispensers": "Glue", "Planters": "Blue Clay Planter", "Vicious Bee": "Stinger", "Beesmas": "Snowflake",
                  "Memory Match": "Memory Match", "Discord": "Discord"}
HIVE_SHARES = {"Red": (1, 0, 0), "Blue": (0, 1, 0), "White": (0, 0, 1), "Mixed": (1, 1, 1)}
VICIOUS_LEVELS = {"Clover": "1-3", "Spider": "2-4", "Cactus": "4-7", "Rose": "5-7", "Mountain Top": "6-8",
                  "Pepper": "9-12"}
# As the game names them; the last three are used up by planting, the others come back when they are collected
PLANTERS = (*(f"{kind} Planter" for kind in ("Plastic", "Candy", "Red Clay", "Blue Clay", "Tacky", "Pesticide",
                                             "Heat-Treated", "Hydroponic", "Petal")),
            "The Planter of Plenty", "Paper Planter", "Ticket Planter", "Festive Planter")
PLANTED_ONCE = PLANTERS[-3:]
NECTARS = {"Comforting": ("Dandelion", "Bamboo", "Pine Tree"), "Refreshing": ("Coconut", "Strawberry", "Blue Flower"),
           "Satisfying": ("Pineapple", "Sunflower", "Pumpkin"),
           "Motivating": ("Stump", "Spider", "Mushroom", "Rose"),
           "Invigorating": ("Pepper", "Mountain Top", "Clover", "Cactus")}
NECTAR_OF = {field: nectar for nectar, some in NECTARS.items() for field in some}
FRUIT_PICTURES = {"blueberry": "Blueberry", "strawberry": "Strawberry", "pineapple": "Pineapple",
                  "sunflower_seed": "Sunflower Seed"}
NO_PLANTER, NO_FIELD = "None", "Choose a field"
LOOK_AFTER, LEAVE_ALONE = "The macro looks after it", "Leave this one alone"
OWN_TIME, FIXED_TIME = "The field's own time", "A fixed time"
QUEST_MINUTES = 10  # what a fixed time starts at
LIMIT_MINUTES = 60  # and a time limit
TICK_MS = 5000      # how often the uptime is looked at while the macro runs, and the run's file for the honey chart
CHART_HEIGHT, CHART_SIZE, CHART_TOP = 340, 0.68, 104  # of the honey chart, of what is on it beside the one for Discord
BOT_MS = 1000       # from a change of the Discord bot's settings until it is started with them
BOT_LOOK_MS = 2000  # how often the Discord tab looks how the bot is doing
BOT_BEGINS_S = 5    # after a change it may not be there yet
KEYS = (("start", "Start the macro"), ("stop", "Stop the macro"), ("pause", "Pause the macro"),
        ("clicker", "Autoclicker"))
KEY_DOES = {"start": "starts the macro", "stop": "stops the macro", "pause": "pauses the macro",
            "clicker": "switches the autoclicker", "scan": "scans your inventory"}
NEWS = (("run", "Start and end", "What it is going to do, and how much honey it made."),
        ("honey", "Honey reports", "Honey so far and per hour."),
        ("quests", "Quests", "Finished, turned in, new, and the ones that need you."),
        ("fields", "Fields", "Each time it gets to a field or leaves it."),
        ("collected", "Collected", "What it picked up from the Stockings and the Candles."),
        ("problems", "Problems", "Lost connection, failed tasks, an open shop, and anything that needs you."))


def move_quest(order, title, step):
    """The priority list with one entry moved up (-1) or down (+1)."""
    order = list(order)
    i = order.index(title)
    j = min(len(order) - 1, max(0, i + step))
    order.insert(j, order.pop(i))
    return order


def tidy(s, fields):
    """Settings the page can show. Names it doesn't know (a damaged file, or one from another version) are
    dropped, because what runs should be what you see. "field" is always the first of the rotation."""
    defaults = macro_settings.DEFAULTS
    turns = [f for f in dict.fromkeys(s["rotation"]) if f in fields]
    if len(turns) < 2:
        turns = [s["field"] if s["field"] in fields else (turns + [defaults["field"]])[0]]
    s["field"], s["rotation"] = turns[0], turns if len(turns) > 1 else []
    for key, known in (("mode", ("field", "quests", "fruit")), ("move", MOVES), ("bloom_field", fields)):
        if s[key] not in known:
            s[key] = defaults[key]
    s["fruits"] = fruit.chosen(s["fruits"])
    s["auto_quests"] = [g for g in GIVERS if g in s["auto_quests"]]
    for slot in s["planters"]["slots"]:
        slot["planter"] = slot["planter"] if slot["planter"] in PLANTERS else ""
        slot["field"] = slot["field"] if slot["field"] in fields else ""
    if s["webhook"]["on"] and hook_problem(s["webhook"]["url"]):
        s["webhook"]["on"] = False  # the address stays, so that the Discord tab can say what is wrong with it
    if s["bot"]["on"] and token_problem(s["bot"]["token"]):
        s["bot"]["on"] = False
    return s


def hook_problem(address):
    """What is wrong with a webhook address, or ""."""
    try:
        webhook.check_address(address)
    except ValueError as e:
        return str(e)
    return ""


def link_problem(link):
    """What is wrong with a private server's link, or ""."""
    try:
        server_link(link)
    except ValueError as e:
        return str(e)
    return ""


def token_problem(token):
    """What is wrong with a bot's token, or ""."""
    try:
        bot.check_token(token)
    except ValueError as e:
        return str(e)
    return ""


def read_setup(settings, field):
    """The field's setup, or the built-in one when it has none or its entry is damaged."""
    setup = macro_settings.setup_for(settings, field)
    if setup and all(isinstance(getattr(setup, k), (int, float)) for k in ("reps", "turns", "distance", "minutes")):
        return setup
    return macro_settings.FieldSetup()


def number_var(value):
    """The text of a number box. kept is the last number that counted, whatever is being typed."""
    var = tk.StringVar(value=f"{value:g}")
    var.kept = value
    return var


def words(names):
    """"Rose", "Rose and Clover", "Rose, Clover and Pepper"."""
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def zone(field):
    """The heading a field stands under in a drop-down: where it is, by the bees you need to get in. None for anything
    that isn't a field."""
    bees = load_fields().get(field, {}).get("bees")
    return None if bees is None else f"{bees} bee zone" if bees else "Start, no gate"


def by_zone(values):
    """A drop-down's choices, the fields among them from the start of the map to its top, after everything else."""
    fields = load_fields()
    return sorted(values, key=lambda v: fields[v]["bees"] if v in fields else -1)


def planted(s):
    """The planters the macro places with these settings, not those that are left alone."""
    return [slot["planter"] for slot in s["planters"]["slots"]
            if s["planters"]["on"] and slot["planter"] and slot["field"] and not slot["leave"]]


def lasts(minutes):
    return f"{minutes:g} minute{'' if minutes == 1 else 's'}"


def moment(seconds, day):
    """A time of day, "18:20", or with the day "Thursday, 18:20"."""
    return time.strftime("%A, %H:%M" if day else "%H:%M", time.localtime(seconds))


def summary(s):
    """What a run with these settings works on, in a sentence. board() has what it does besides."""
    turns = s["rotation"]

    def minutes(field):
        return read_setup(s, field).minutes
    if s["mode"] == "quests":
        listed, givers = s["quests"], s["auto_quests"]
        only = [listed[0] if len(listed) == 1 else f"the {len(listed)} quests on your list"] if listed else []
        if givers:
            only.append(f"the quests from {words(givers) if len(givers) < 4 else f'the {len(givers)} givers you switched on'}")
        order = ", the fastest first" if s["quest_order"] == "tasks" else ""
        steps = s["quest_steps"]
        first = f", {steps[0][0]}: {steps[0][1]} before everything else" if steps else ""
        if not s["only_listed"]:
            text = "Works on your quests" + (order or (", the ones on your list first" if listed else ""))
        elif not only:
            text = "Works on no quests, because your list is empty and no quest giver is switched on"
        else:
            text = f"Works only on {words(only)}" + (order if order and (givers or listed[1:]) else "")
        return f"{text}{first}, and gathers in {s['field']}{' in between' if only or not s['only_listed'] else ''}."
    if s["mode"] == "fruit":
        farm = [f"{fruit.FRUITS[f]} in {fruit.best_field(f)}" for f in fruit.chosen(s["fruits"])]
        return f"Farms {words(farm)}{', in turn' if farm[1:] else ''}."
    if len(turns) > 4:
        return f"Gathers in {len(turns)} fields in turn, in each for its own time."
    if turns:
        rest = [f"{f} for {minutes(f):g}" for f in turns[1:]]
        return f"Gathers in {words([f'{turns[0]} for {lasts(minutes(turns[0]))}', *rest])}, in turn."
    return f"Gathers in {s['field']} for {lasts(minutes(s['field']))} at a time."


def tokens_first(s):
    """Which tokens it goes for first, in a few words; "": none."""
    s = fruit.settled(s)
    if not (s["overhead"] and s["tokens"]["on"]):
        return ""
    first = {"quests": "What the quest needs, then the", "fruit": f"{fruit.names(s).capitalize()}, then the"}.get(s["mode"], "The")
    return f"{first} best for a {s['tokens']['hive']} hive"


def token_order(s, most=12):
    """The tokens that count most with these settings, the best first."""
    s = fruit.settled(s)
    field = None if s["mode"] == "quests" else s["field"]
    wish = fruit.wish(s["fruits"], field) if s["mode"] == "fruit" else None
    mix = field_mix(field) if field else None
    worth = {name: course.worth(kind, s["tokens"]["hive"], wish, field=mix) for kind, name in KINDS.items()}
    return [name[0].upper() + name[1:] for name in sorted(worth, key=lambda name: -worth[name])][:most]


def board(s):
    """What it does besides, in a few words for each part of the page; "": nothing."""
    beesmas, many = s["beesmas"], planted(s)
    machines = [name for key, name, *_ in BEESMAS if beesmas[key]]
    quests = ["Quests"] if s["mode"] == "quests" and beesmas["quests"] else []
    found = [f for f, on in s["vicious"]["fields"].items() if on]
    return {
        "Dispensers": ", ".join(name for key, name, _every in DISPENSERS if s["dispensers"][key]),
        "Planters": (f"{words(many) if len(many) < 3 else counted(len(many), 'planter')}"
                     + (", collected when grown" if s["planters"]["collect"] else "")) if many else "",
        "Vicious Bee": (f"At night, at most every {lasts(s['vicious']['every_minutes'])}" if found else "No field is chosen")
        if s["vicious"]["on"] else "",
        "Stump Snail": "Takes the new amulet" if s["replace_snail_amulet"] else "",
        "Beesmas": ", ".join(quests + (machines if len(machines) < 5 else [f"{len(machines)} machines"])),
        "Memory Match": ", ".join(key.capitalize() for key, *_ in MEMORY if s["memory_match"]["games"][key]),
        "Discord": ", ".join(name for name, on in (("Sends messages", s["webhook"]["on"]), ("Answers commands", s["bot"]["on"]))
                             if on)}


def newest_chart(began=None):
    """chart.data of the run that is on, or of the last one. None: nothing to go by. began: when the tracker's own run
    did, if one is on. It has no file in its first seconds."""
    now, found = time.time(), newest_run()
    if not found:
        return None
    run = found[0]
    if began and chart.began_of(run) < began - 5:
        return chart.data({"began": began}, now)
    on = run.get("result") == "running" and bool(began or stopping.run_is_on())  # else it was broken off
    return chart.data(run, now if on else None)


class MacroPage:
    """Mixed into App. Uses its label, section, page_area, anchor, events, set_status and touch."""

    # The tabs and what builds each. The names are also what navigate("Macro", ...) opens; PARTS are further down one,
    # some of them folded in until you open them
    MACRO_TABS = {"Overview": "macro_overview_tab", "Quests": "macro_quests_tab", "Gathering": "macro_gather_tab",
                  "Collect": "macro_collect_tab", "Discord": "macro_discord_tab", "Settings": "macro_settings_tab",
                  "Log": "macro_log_tab"}
    MACRO_PARTS = {"Honey per hour": "Overview", "Which quests first": "Quests", "Quest givers": "Quests", "Ants": "Quests",
                   "Feeding": "Quests", "What to do first": "Quests", "Where it gathers": "Gathering", "Gather patterns": "Gathering",
                   "Camera and tokens": "Gathering", "Import patterns": "Gathering", "Dispensers": "Collect",
                   "Planters": "Collect", "Vicious Bee": "Collect", "Stump Snail": "Collect", "Beesmas": "Collect",
                   "Memory Match": "Collect",
                   "Commands from Discord": "Discord", "Getting around": "Settings", "Private server": "Settings", "Hive balloon": "Settings",
                   "Time limit": "Settings", "Keys": "Settings", "Autoclicker": "Settings"}

    macro_asked = macro_asking = None  # the event with which the Discord bot asks for a start, and who listens to it

    def macro_init(self):
        self.macro = tidy(macro_settings.load(), load_fields())
        keys = macro_settings.own_keys(self.macro["keys"], self.hotkey_var.get())
        if keys != self.macro["keys"]:  # the scan key was there first
            self.macro["keys"] = keys
            try:
                macro_settings.save(self.macro)  # a run in a terminal has the same keys then
            except OSError:
                pass
        self.macro_hotkeys = {"start": HotKey(lambda: self.events.put(("macro_key", time.monotonic()))),
                              "stop": HotKey(self.macro_stop), "pause": HotKey(self.macro_pause),
                              "clicker": HotKey(self.macro_click_key)}
        self.macro_key_said = {}  # a key's name -> why the one you chose for it can't be
        self.clicker = AutoClicker(lambda: self.macro["click_ms"] / 1000, self.macro_why_no_clicks, self.macro_click_off)
        self.macro_click_said = ""  # why the autoclicker went off, or didn't go on
        self.macro_ending = None  # the run that was asked to stop
        self.macro_stopped = 0.0  # when that was, for a start key that was pressed before it and is heard after it
        self.macro_words, self.macro_turned = "", 0.0  # what the button says, and since when
        self.macro_pressed_pause = 0.0  # when the button beside it was pressed
        self.macro_process = None
        self.macro_log = []
        self.macro_ran = ""  # since when the macro runs, or how the last run ended
        self.macro_began, self.macro_until = 0.0, None  # when the last run started, and its time limit ends, if any
        self.macro_still_since = 0.0  # when its last pause began
        self.macro_limit = self.macro["minutes"] or LIMIT_MINUTES  # what the time limit is when it is switched on
        self.macro_uptime, self.macro_tick_job = UptimeShown(), None
        self.macro_failed = False
        self.macro_quests = []  # [(title, finished)] from the last look at the quest menu
        self.macro_busy = False
        self.macro_hook_said = ("", MUTED)  # what came of the test message
        self.macro_hook_busy = False
        self.macro_bot_said, self.macro_bot_state = ("", MUTED), ("", MUTED)  # what came of its test, how it is doing
        self.macro_bot_busy, self.macro_bot_buttons, self.macro_bot_job = False, (), None
        self.macro_bot_changed = -BOT_BEGINS_S
        self.macro_bot_start = self.root.after(BOT_MS, self.macro_bot_begin)
        self.macro_setup_field = self.macro_fields()[0]
        self.macro_minute_vars = {}  # field -> the number its boxes on the page share
        self.macro_tab = "Overview"
        self.macro_frames = {}  # tab -> its frame, once it was opened
        self.macro_open = {"Dispensers"}  # the folding parts that are open
        self.macro_folds = {}   # name -> what opens or closes it
        self.macro_followers = []
        self.macro_closing = threading.Event()
        self.macro_button = self.macro_pause_button = self.macro_log_label = self.macro_hook_button = None
        self.macro_uptime_row = self.macro_card = None
        self.macro_chart = self.macro_chart_data = None  # where the honey chart is drawn, and what it shows
        self.macro_chart_picture = self.macro_chart_late = None  # drawn, and the job that draws it as wide as the window is
        self.macro_chart_job, self.macro_chart_busy = None, False
        self.macro_bot_ended = False  # by macro_bot_set, and not begun again yet

    def macro_save(self):
        """True if the settings are on the disk, where a run reads them."""
        try:
            macro_settings.save(self.macro)
        except OSError as e:
            self.set_status(f"Couldn't save the macro settings: {e}")
            return False
        return True

    def macro_set(self, key, value, redraw=False):
        self.macro[key] = value
        self.macro_save()
        self.macro_refresh()
        if redraw:
            self.root.after(10, self.macro_redraw)

    def macro_follow(self, widget, look):
        """look() is what to configure on the widget, now and whenever a setting changes."""
        widget.configure(**look())
        self.macro_followers.append((widget, look))
        return widget

    def macro_refresh(self):
        """What the page says follows the settings, without building anything."""
        self.macro_followers = [(w, look) for w, look in self.macro_followers if w.winfo_exists()]
        for w, look in self.macro_followers:
            change = {k: v for k, v in look().items() if str(w.cget(k)) != str(v)}
            if change:
                w.configure(**change)

    def macro_redraw(self):
        """Build the tabs again, where the page was scrolled to. What had the keyboard has it again."""
        if self.current != "Macro":
            self.touch("Macro")
            return
        if "Macro" in self.stale or not self.macro_frames:  # it couldn't be shown
            self.refresh_page()
            return
        key = getattr(self.focused(), "macro_key", None)
        at, old = self.macro_scroll.offset, self.macro_frames
        self.macro_frames, self.macro_minute_vars = {}, {}
        self.macro_draw_tabs()
        self.macro_refresh()
        for frame in old.values():
            frame.destroy()
        self.macro_scroll.jump(at)
        if key is not None:
            same = [w for w in walk(self.macro_frames[self.macro_tab]) if getattr(w, "macro_key", None) == key]
            (same or [self.macro_segments.buttons[self.macro_tab]])[0].focus_set()

    # ---- what is chosen

    def macro_intro(self):
        """What it may spend and accept with the switches as they are."""
        quests = self.macro["mode"] == "quests"
        givers = self.macro["auto_quests"] if quests else []
        glue, ants = self.macro["dispensers"]["glue"], quests and self.macro["ant_quests"]
        berries = quests and self.macro["feed_berries"]
        once = [f"a {p}" for p in dict.fromkeys(planted(self.macro)) if p in PLANTED_ONCE]
        beesmas = quests and self.macro["beesmas"]["quests"]
        hands_in = " It also hands in finished Beesmas quests, but none that costs you something." if beesmas else ""
        text = "It never spends anything"
        games = [f"{cost_text(key)} for each {memory_data()['games'][key]['name']}" for key, *_ in MEMORY
                 if self.macro["memory_match"]["games"][key]]
        if glue or ants or berries or once or games:
            text = (("It never spends tickets, and pays or uses up items only where you switched it on: " if games else
                     "It never spends honey or tickets, and uses up items only where you switched it on: ")
                    + words(games + [w for w, on in (("one Gumdrop each time it gets glue", glue),
                                             ("one Ant Pass each time it fights ants", ants),
                                             ("the berries Bucko Bee and Riley Bee ask for", berries)) if on]
                            + [f"{p} each time it places one" for p in once]))
        if givers:
            return (text + ". It turns in and accepts quests only for the "
                    + (f"quest givers you switched on: {words(givers)}." if len(givers) < 4 else
                       f"{len(givers)} quest givers you switched on.") + hands_in)
        if beesmas:
            return text + "." + hands_in
        return text + (". It never accepts or turns in quests." if glue or ants or berries or once or games else
                       ", and never accepts or turns in quests.")

    def macro_fields(self):
        """The fields to gather in, in turn; on the fruit farm those of the fruits."""
        s = fruit.settled(self.macro)
        return list(s["rotation"]) or [s["field"]]

    def macro_set_fields(self, fields, redraw=True):
        self.macro["field"] = fields[0]
        self.macro_set("rotation", fields if len(fields) > 1 else [], redraw)

    def macro_first_field(self, field):
        """Gather there first: it moves up if it is one of the fields in turn, else it takes the first's place."""
        fields = self.macro_fields()
        self.macro_set_fields([field] + [f for f in fields if f != field] if field in fields
                              else [field] + fields[1:], False)

    def macro_setup_set(self, field, key, value):
        """Change one thing about how a field is gathered; the rest stays as saved, or as built in."""
        setup = read_setup(self.macro, field)
        setattr(setup, key, value)
        self.macro["fields"][field] = asdict(setup)
        saved = self.macro_save()
        self.macro_refresh()
        if saved:
            self.set_status(f"{field}: gathers for {lasts(value)} now." if key == "minutes" else
                            f"{field}: {key.replace('_', ' ')} is now {value}.")

    # ---- the page

    def build_macro(self, page):
        self.macro_followers, self.macro_frames, self.macro_minute_vars = [], {}, {}
        self.macro_folds = {}
        self.macro_start_tools(page)
        head = self.macro_head(page)
        self.macro_tab_row = tk.Frame(head, bg=BG)
        self.macro_tab_row.pack(fill="x", pady=(0, 8))
        self.macro_segments = None
        tk.Frame(head, bg=EDGE, height=1).pack(fill="x")
        self.macro_uptime_block(head)
        self.macro_box = self.page_area(page)
        self.macro_scroll = page.scroll
        self.macro_draw_tabs()
        self.macro_show_state()

    def open_macro(self, item, built):
        tab = self.MACRO_PARTS.get(item, item)
        if tab not in self.MACRO_TABS:
            return
        self.macro_tab = tab if tab in self.macro_tabs() else "Overview"
        if built:
            self.macro_show_tab()
            self.macro_scroll.jump(0)
        if item in self.MACRO_PARTS:
            self.macro_unfold(item)

    def arrive_macro(self, item):
        if self.macro_tab == "Log":
            self.macro_scroll.jump(END)
        self.macro_chart_look()
        if self.MACRO_PARTS.get(item, item) in set(self.MACRO_TABS) - set(self.macro_tabs()):
            self.notify("Those settings show once the macro works on quests. Choose that here first.")

    def macro_tabs(self):
        """The tabs that apply to the chosen mode."""
        return [t for t in self.MACRO_TABS if t != "Quests" or self.macro["mode"] == "quests"]

    def macro_draw_tabs(self):
        tabs = self.macro_tabs()
        if self.macro_tab not in tabs:
            self.macro_tab = "Overview"
        if self.macro_segments is None or list(self.macro_segments.buttons) != tabs:
            if self.macro_segments is not None:
                self.macro_segments.destroy()
            self.macro_segments = Segments(self.macro_tab_row, [(t, t) for t in tabs], self.macro_tab,
                                           self.macro_pick_tab)
            self.macro_segments.pack(side="left")
        self.macro_show_tab()

    def macro_pick_tab(self, tab):
        self.macro_tab = tab
        if self.current == "Macro":
            self.state = ("Macro", tab)  # Back returns to this tab
        self.macro_show_tab()
        self.macro_scroll.jump(END if tab == "Log" else 0)

    def macro_go(self, tab):
        """A link to another tab; Back returns to this one."""
        self.state = ("Macro", self.macro_tab)
        self.navigate("Macro", tab)

    def macro_tab_frame(self, tab):
        """A tab's frame, built the first time it is asked for."""
        if tab not in self.macro_frames:
            frame = self.macro_frames[tab] = tk.Frame(self.macro_box, bg=BG)
            getattr(self, self.MACRO_TABS[tab])(frame)
        return self.macro_frames[tab]

    def macro_show_tab(self):
        new = self.macro_tab_frame(self.macro_tab)
        self.macro_segments.pick(self.macro_tab, tell=False)
        for frame in self.macro_box.pack_slaves():
            if frame is not new:
                frame.pack_forget()
        new.pack(fill="x", pady=(16, 0))
        if self.macro_tab in ("Overview", "Log") and not self.macro_running():  # a run in a terminal may have ended since
            self.macro_read_uptime()
        self.macro_show_uptime()
        self.macro_chart_look()
        if self.macro_tab == "Discord" and self.macro_bot_job is None:
            self.macro_bot_look()

    def macro_head(self, page):
        """The part that stays while a tab scrolls, with its edges where page_area has them."""
        outer = tk.Frame(page, bg=BG)
        outer.pack(fill="x")
        head = tk.Frame(outer, bg=BG)
        head.pack(fill="x", padx=PAGE_PAD, pady=(4, 0))

        def fit(e):
            right = max(PAGE_PAD, e.width - PAGE_PAD - PAGE_WIDTH)
            if right != head.right_now:
                head.right_now = right
                head.pack_configure(padx=(PAGE_PAD, right))
        head.right_now = PAGE_PAD
        outer.bind("<Configure>", fit)
        return head

    # ---- the start

    def macro_start_tools(self, page):
        """The start button, in the top bar."""
        tools = self.page_tools(page)
        self.macro_button = Btn(tools, "Start the macro", self.macro_press, "primary")
        self.macro_button.pack(side="left")
        self.macro_pause_button = Btn(tools, "Pause", self.macro_press_pause, padx=12)
        self.macro_pause_button.pack(side="left", padx=(8, 0))

    def macro_overview_tab(self, wrap):
        """What it works on, the honey, and what else it does: all of it at a glance, the settings are in the other tabs."""
        card = self.macro_card = Card(wrap, padx=20, pady=14)
        card.pack(fill="x")
        for name, font, fg, above, look in (
                ("summary", H(14), CREAM, 0, lambda: {"text": summary(self.macro)}),
                ("how", B(10), MUTED, 6, lambda: {"text": self.macro_how()})):
            label = self.macro_follow(Words(card.body, font=font, fg=fg, most=PAGE_WIDTH), look)
            label.pack(fill="x", pady=(above, 0))
            setattr(self, f"macro_{name}_label", label)

        self.section(wrap, "What it does")
        mode = tk.StringVar(master=wrap, value=self.macro["mode"])

        def pick():
            value = mode.get()
            if value != self.macro["mode"]:
                self.macro["mode"] = value
                self.macro_setup_field = self.macro_fields()[0]  # whose pattern the Gathering tab shows
                self.macro_set("mode", value, True)
        cards = Tiles(wrap, most=3, least=210)
        cards.pack(fill="x")
        for value, title, picture, look in (
                ("quests", "Work on quests", self.macro_icon("Black Bear"),
                 lambda: {"text": f"For {words(self.macro['auto_quests'])}" if 0 < len(self.macro["auto_quests"]) < 4 else
                          f"For {len(self.macro['auto_quests'])} quest givers" if self.macro["auto_quests"] else
                          "For the quests you have"}),
                ("field", "Only gather", self.macro_stamp(self.macro["field"]),
                 lambda: {"text": f"In {words(self.macro['rotation'] or [self.macro['field']])}"}),
                ("fruit", "Farm fruit", self.macro_icon("Strawberry"),
                 lambda: {"text": fruit.names(self.macro).capitalize()})):
            card = Tile(cards, title, mode, pick, picture, look()["text"], value, S(12))
            card.macro_key = ("mode", value)
            self.macro_follow(card.note, look)
        cards.lay()
        if self.macro["mode"] == "fruit":
            self.macro_fruits(wrap)
        self.macro_tokens_first(wrap)
        self.macro_honey_block(wrap)
        self.section(wrap, "On the way")
        cards = Tiles(wrap, most=3, least=250)
        cards.pack(fill="x")
        for name, does in board(self.macro).items():
            if name != "Stump Snail" or does:  # no news here: it does the usual
                self.macro_board_card(cards, name)
        cards.lay()
        self.macro_intro_label = self.macro_follow(self.macro_text(wrap, "", 14), lambda: {"text": self.macro_intro()})

    def macro_board_card(self, cards, name):
        """A part of the other tabs: what is on in it, and the way there."""
        card = Card(cards, outline=EDGE, padx=12, pady=10)
        card.macro_key = ("board", name)
        picture = (self.macro_stamp("Stump") if name == "Stump Snail" else self.macro_icon(BOARD_PICTURES[name]))(card.body)
        picture.pack(side="left", padx=(2, 12))
        self.label(card.body, GLYPH["right"], G(8), FAINT).pack(side="right", padx=(8, 2))
        box = tk.Frame(card.body, bg=WAX)
        box.pack(side="left", fill="x", expand=True)
        self.label(box, name, S(11), anchor="w").pack(fill="x")
        state = Words(box, font=B(9))
        state.pack(fill="x")
        self.macro_follow(state, lambda: self.macro_state(name))
        card.clickable(lambda: self.macro_go(name))

    def macro_fruits(self, wrap):
        """Which fruits to farm: one at least."""
        chosen = self.macro["fruits"]

        def pick(name, on):
            fruits = [f for f in fruit.FRUITS if (on if f == name else f in chosen)]
            if fruits:
                self.macro["fruits"] = fruits
                self.macro_setup_field = self.macro_fields()[0]
            else:
                self.set_status("One fruit has to stay on.")
            self.macro_set("fruits", self.macro["fruits"], True)
        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x", pady=(10, 6))
        self.label(head, "Which fruit", S(11)).pack(side="left", padx=(2, 0))
        self.macro_help(head, "Each is farmed in the field that drops most of it. With several it takes turns; how long it "
                              "stays in each is on the Gathering tab.")
        cards = Tiles(wrap, most=4, least=190)
        cards.pack(fill="x")
        for name, many in fruit.FRUITS.items():
            self.macro_tile(cards, many.capitalize(), name in chosen, lambda on, n=name: pick(n, on),
                            self.macro_icon(FRUIT_PICTURES[name]), f"In {fruit.best_field(name)}")
        cards.lay()

    def macro_tokens_first(self, wrap):
        """Whether it goes for tokens first, and for which: the same in every way of working."""
        farm, on = self.macro["mode"] == "fruit", bool(tokens_first(self.macro))

        def switch(value):
            if value:  # with the camera level none are seen
                self.macro["overhead"] = True
            self.macro_set("tokens", {**self.macro["tokens"], "on": value}, True)
        row = self.macro_row(wrap)
        if farm:  # that is what it is about
            self.label(row, "Tokens first", S(11), width=16, anchor="w").pack(side="left", padx=(8, 0))
        else:
            self.macro_switch(row, "Tokens first", on, switch).pack(side="left", padx=(8, 16))
        if on:
            self.macro_follow(self.label(row, "", B(10), MUTED), lambda: {"text": tokens_first(self.macro)}).pack(side="left")
            self.macro_help(row, f"With every pattern. The {'usual ' if self.macro['mode'] == 'quests' else ''}order: "
                                 f"{', '.join(token_order(self.macro))}, then the rest. Buffs that are on change it a little.")
        link = Btn(row, "Change", lambda: self.macro_go("Camera and tokens"), "quiet", font=B(10))
        link.pack(side="right", padx=(0, 4))

    def macro_state(self, name):
        """What a part of the page is set to, for the overview and beside its name where it is folded in."""
        text = board(self.macro)[name]
        return {"text": text or ("Keeps your amulet" if name == "Stump Snail" else "Off"), "fg": CREAM if text else FAINT}

    def macro_how(self):
        """What to know before the start, and how to pause and stop it."""
        start, stop, pause = ((self.macro["keys"][k] if self.macro_key_works(k) else "")
                              for k in ("start", "stop", "pause"))
        how = f"press {stop} or minimise Roblox" if stop else "minimise Roblox"
        if self.macro_stopping():
            return "It is stopping: it lets go of every key at once, and ends in a few seconds."
        if self.macro_paused():
            goes_on = f"{pause} or Continue" if pause else "Continue"
            return (f"It is paused, and every key is up: do what you like. {goes_on} lets it go on. If a window in "
                    "front of Roblox paused it, it also goes on by itself once you haven't touched the mouse or the "
                    "keyboard for 2 minutes. If you walked or "
                    f"turned the camera, it goes on from the hive. {stop or 'Stop the macro'} ends it.")
        if self.macro_running():
            return (f"{self.macro_ran} To stop it{' sooner' if self.macro_until else ''}, {how}: it lets go of every "
                    "key and ends. " + (f"{pause} pauses it" if pause else "Pause lets it wait for you")
                    + ", and so does any other window you click.")
        limit = self.macro["minutes"]
        return ("Close Natro or pause it first, or the two will fight over your character. "
                + (f"{start} starts the macro, in the game too. " if start else "")
                + (f"It runs until you stop it: {how}." if limit is None else
                   f"It stops after {lasts(limit)}. To stop it sooner, {how}.")
                + (f" {pause} pauses it." if pause else ""))

    def macro_since(self):
        """Since when the run is on, and until when if it has a time limit."""
        began, until = self.macro_began, self.macro_until
        day = until is None or until - began >= 24 * 3600
        return f"Since {moment(began, day)}{f', until about {moment(until, day)}' if until else ''}."

    def macro_show_state(self):
        """Whether it runs: in the sidebar, the top bar and the summary."""
        on = self.macro_running()
        still = on and stopping.is_paused()  # not macro_paused: a run stopped in a pause stands still until it ends
        if on and self.macro_uptime.still != still:
            self.macro_uptime_still(still)
            if still:
                self.macro_still_since = time.time()
            elif self.macro_until:  # the time limit doesn't count the pause
                self.macro_until += time.time() - self.macro_still_since
                self.macro_ran = self.macro_since()
        if "Macro" in getattr(self, "nav", {}):
            self.nav_note("Macro", *(("Paused" if self.macro_paused() else "On", HONEY) if on else ()))
        if self.macro_button is None or not self.macro_button.winfo_exists():
            return
        ending = self.macro_stopping()
        words = "Stopping\u2026" if ending else "Stop the macro" if on else "Start the macro"
        if words != self.macro_words:
            self.macro_words, self.macro_turned = words, time.monotonic()
        self.macro_button.configure(text=words)
        self.macro_button.set_kind("danger" if on else "primary")
        self.macro_button.enable(not ending)
        self.macro_pause_button.configure(text="Continue" if self.macro_paused() else "Pause")
        self.macro_pause_button.set_kind("primary" if self.macro_paused() else "secondary")
        self.macro_pause_button.enable(on and not ending)
        if self.macro_card is not None and self.macro_card.winfo_exists():
            self.macro_card.paint(outline=HONEY if on else None)
        self.macro_refresh()

    # ---- tab: settings

    def macro_settings_tab(self, wrap):
        self.macro_travel_block(wrap)
        self.macro_server_block(wrap)
        self.macro_balloon_block(wrap)
        self.macro_time_block(wrap)
        self.macro_keys_block(wrap)

    def macro_server_block(self, wrap):
        """The private server to join. As with the webhook, only a link that is one is saved."""
        self.anchor("Macro", "Private server", self.section(wrap, "Joining the game"))
        row = self.macro_row(wrap)
        self.macro_label(row, "Private server link")
        box = self.macro_secret(row, self.macro["private_server"], "server")
        self.macro_help(row, "Used when the macro opens Bee Swarm because it is closed, and after a lost connection. If you are "
                             "in a server already when you start the macro, it stays there. If your server doesn't open, it "
                             "goes to a public one. Keep the link private: anyone who has it can join.")
        state = self.macro_text(wrap, "", 0)

        def typed(_=None):
            text = box.text().strip()
            why = link_problem(text) if text else ""
            box.bad(bool(why))
            state.configure(fg=BERRY if why else MUTED, text=why or (
                "It joins your private server." if text else "Empty: it joins a public server."))
            link = "" if why else text
            if link != self.macro["private_server"]:
                self.macro_set("private_server", link)
        for event in ("<KeyRelease>", "<FocusOut>", "<Return>"):
            box.bind(event, typed, add="+")
        typed()

    def macro_balloon_block(self, wrap):
        self.anchor("Macro", "Hive balloon", self.section(wrap, "At the hive"))
        full = self.macro["full_bag"]
        row = self.macro_row(wrap)
        self.macro_switch(row, "Make honey only with a full backpack", full,
                          lambda on: self.macro_set("full_bag", on, True)).pack(side="left")
        self.macro_help(row, "Until it is full the macro stays out, or goes on from the hive with what is in it. From 20% on "
                             "it makes honey before a trip that ends in a reset, as to most quest givers. What is in it "
                             "when your character dies is lost.")
        row = self.macro_row(wrap)
        self.macro_switch(row, "Convert the hive balloon too", self.macro["balloon"],
                          lambda on: self.macro_set("balloon", on)).pack(side="left")
        one_field = self.macro["mode"] != "quests" and len(self.macro_fields()) == 1
        self.macro_help(row, ("After making honey, but at most every 40 minutes, it stays" if full else
                              "At most every 40 minutes it stays") + " at the hive up to 10 minutes longer, until the balloon "
                             "is used up. That brings the Balloon Blessing. A finished quest is handed in first, "
                             "unless the last blessing was over 2½ hours ago." + (
                                 " When the last time was over 45 minutes ago, it comes home with an almost empty bag too."
                                 if one_field and not full else ""))

    def macro_time_block(self, wrap):
        """Until it is stopped, or with a time limit."""
        self.anchor("Macro", "Time limit", self.section(wrap, "How long it runs"))
        limit = self.macro["minutes"]

        def pick(on):
            self.macro_limit = self.macro["minutes"] or self.macro_limit  # the same again when it is switched on again
            self.macro_set("minutes", self.macro_limit if on else None, True)
        row = self.macro_row(wrap)
        self.macro_switch(row, "Stop by itself after a time", limit is not None, pick).pack(side="left", padx=(0, 16))
        if limit is not None:
            self.macro_number(row, "", limit, lambda v: self.macro_set("minutes", v), "minutes",
                              low=1).macro_key = ("number", "limit")

    def macro_field_block(self, wrap, fields):
        """The fields to gather in, in turn, each with its own time."""
        chosen = self.macro_fields()
        several = len(chosen) > 1

        def swap(old, new):
            self.macro_set_fields([new if f == old else f for f in chosen])

        def add(field):
            self.macro_setup_field = field  # its pattern is the next thing to look at
            self.macro_set_fields(chosen + [field])
        for i, field in enumerate(chosen, 1):
            row = self.macro_row(wrap, line=i > 1)
            label = self.label(row, str(i) if several else "Field", H(11) if several else B(11),
                               HONEY if several else CREAM, width=2 if several else 0, anchor="w")
            label.pack(side="left", padx=(0, 8))
            self.macro_choice(row, None, field, [f for f in fields if f == field or f not in chosen],
                              lambda v, f=field: swap(f, v), key=("field", i)).pack(padx=(0, 12))
            self.macro_minutes(row, "for", field, "minutes", end=12)
            link = Btn(row, "", lambda f=field: self.macro_show_pattern(f), "quiet", font=B(11),
                       tip="How it gathers there: further down.")
            if several:
                self.macro_movers(row, field, i == 1, i == len(chosen),
                                  lambda step, f=field: self.macro_set_fields(move_quest(chosen, f, step)),
                                  lambda f=field: self.macro_set_fields([x for x in chosen if x != f]))
            self.label(row, "with", B(11)).pack(side="left", padx=(0, 4))
            self.macro_follow(link, lambda f=field: {"text": self.macro_pattern_name(f)}).pack(side="left")
        rest = [f for f in fields if f not in chosen]
        if rest:
            row = self.macro_row(wrap, line=several)
            self.label(row, "Add a field", B(11)).pack(side="left", padx=(0, 10))
            self.macro_choice(row, None, "Choose one", rest, add, key=("field", "add"))
        self.macro_text(wrap, "It goes to each in turn: there, home when the time is up or the bag is full, and on to "
                              "the next." if several else
                              "It stays in this field, and comes home to make honey when the bag is full."
                              if self.macro["full_bag"] else
                              "It stays in this field, and comes home to make honey when the time is up or the bag is "
                              "full. If the bag is still almost empty by then, it stays out.", 16)

    def macro_fruit_block(self, wrap, _fields):
        """The fields of the chosen fruits, each with its own time."""
        for i, name in enumerate(self.macro["fruits"]):
            field = fruit.best_field(name)
            row = self.macro_row(wrap, line=i > 0)
            self.macro_label(row, fruit.FRUITS[name].capitalize())
            self.label(row, f"in {field}", B(11), width=14, anchor="w").pack(side="left")
            self.macro_minutes(row, "for", field, "minutes", end=12)
            self.label(row, "with", B(11)).pack(side="left", padx=(0, 4))
            self.macro_follow(Btn(row, "", lambda f=field: self.macro_show_pattern(f), "quiet", font=B(11),
                                  tip="How it gathers there: further down."),
                              lambda f=field: {"text": self.macro_pattern_name(f)}).pack(side="left")
        self.macro_text(wrap, "The fruits are chosen on the Overview. Each one's field is where it drops most often.", 16)

    def macro_pattern_name(self, field):
        name = read_setup(self.macro, field).pattern
        return name if len(name) < 20 else name[:18] + "\u2026"

    def macro_show_pattern(self, field):
        """How this field is gathered in, further down on the tab."""
        self.macro_setup_field = field
        self.macro_redraw()
        self.macro_go("Gather patterns")

    def macro_between_block(self, wrap, fields):
        """Working on quests: where to gather in between, and how long a quest may keep it in a field."""
        row = self.macro_row(wrap)
        self.macro_choice(row, "Field in between", self.macro["field"], fields, self.macro_first_field)
        self.macro_text(row, "While there is nothing to do for a quest.", 0, side="left", expand=True)
        row = self.macro_row(wrap)
        minutes = self.macro["quest_minutes"]

        def pick(value):
            if (value == OWN_TIME) != (self.macro["quest_minutes"] is None):
                self.macro_set("quest_minutes", None if value == OWN_TIME else QUEST_MINUTES, True)
        self.macro_choice(row, "Longest stay for a quest", OWN_TIME if minutes is None else FIXED_TIME,
                          [OWN_TIME, FIXED_TIME], pick, 20)
        if minutes is not None:
            self.macro_number(row, "", minutes, lambda v: self.macro_set("quest_minutes", v), "minutes", low=1)
        row = self.macro_row(wrap)
        self.macro_choice(row, "Field for any petals", self.macro["bloom_field"], fields,
                          lambda v: self.macro_set("bloom_field", v)).pack(padx=(0, 0))
        self.macro_help(row, "For quests that ask for petals of any colour. Nobody has published which field spawns most "
                             "blooms, so this one is your pick. Petals of one colour it gets where blooms have that colour "
                             "most often.")

    def macro_gather_tab(self, wrap):
        fields = list(load_fields())
        self.anchor("Macro", "Where it gathers", self.section(wrap, "Where it gathers", first=True))
        {"quests": self.macro_between_block, "fruit": self.macro_fruit_block}.get(
            self.macro["mode"], self.macro_field_block)(wrap, fields)
        self.macro_pattern_block(wrap, fields)
        self.macro_tokens_block(self.macro_fold(wrap, "Camera and tokens", lambda: {"text": (
            "From above, tokens first" if tokens_first(self.macro) else "From above")
            if fruit.settled(self.macro)["overhead"] else "Level"}))
        box = self.macro_fold(wrap, "Import patterns", lambda: {"text": "From Natro, or your own"})
        self.macro_text(box, "Natro patterns (.ahk) work as they are. Each one is checked first: it may only move, jump, turn "
                             "the camera and place the sprinkler.", 0)
        row = self.macro_row(box)
        Btn(row, "Import patterns\u2026", self.macro_import).pack(side="left", padx=(0, 8))
        Btn(row, "Import everything from Natro\u2026", self.macro_import_natro,
            tip="All its patterns, and how each field is set up.").pack(side="left")

    # ---- tab: quests

    def macro_quests_tab(self, wrap):
        self.macro_giver_block(wrap)
        self.macro_order_block(wrap)
        self.macro_steps_block(wrap)

    def macro_order_block(self, wrap):
        order = self.macro["quests"]
        head = self.section(wrap, "Which quests first?")
        self.anchor("Macro", "Which quests first", head)
        known = dict(self.macro_quests)
        read = Btn(head, "Reading\u2026" if self.macro_busy else "Read my quests from the game", self.macro_read_quests,
                   tip="Brings the game to the front and looks through your quest menu.")
        read.pack(side="right")
        read.enable(not self.macro_busy)
        by_list = self.macro["quest_order"] == "list"
        which = Segments(wrap, (("tasks", "Fastest first"), ("list", "By my list")), self.macro["quest_order"],
                         lambda v: self.macro_set("quest_order", v, True))
        which.pack(anchor="w", pady=(0, 8))
        for v, b in which.buttons.items():
            b.macro_key = ("quest order", v)
        if not by_list:
            self.macro_text(wrap, "Mobs as soon as they are back, 45 seconds in a field at most. In between the easiest quest, "
                                  "pollen before petals, tokens and goo.", 0, pady=(0, 12))
            if order:
                self.macro_text(wrap, ("Only what is on your list counts now, not its order." if self.macro["only_listed"]
                                       else "Your list doesn't count now.") + " It is kept for when you go by it again.",
                                0, pady=(0, 4))

        def state(title):
            giver = whose(title)
            goes = giver in self.macro["auto_quests"]
            his = [t for t in self.macro["quests"] if whose(t) == giver]
            # As quests.rank has it: his quest has the place of its own entry, else of the first one about him
            next_here = goes and title in his[:1] and not any(t in known for t in his)
            if known.get(title):
                return {"fg": LEAF, "text": "finished: it goes there to turn it in" if goes
                        else "finished: turn it in yourself"}
            return {"fg": FAINT, "text": "" if title in known or not known else
                    "the next one takes its place" if next_here else "not in your quest menu now"}
        for i, title in enumerate(order, 1):
            row = self.macro_row(wrap, line=i > 1, pad=4)
            self.label(row, str(i), H(11), HONEY if by_list else FAINT, width=2, anchor="w").pack(side="left", padx=(0, 8))
            self.macro_movers(row, title, i == 1, i == len(order), lambda step, t=title: self.macro_set(
                "quests", move_quest(self.macro["quests"], t, step), True), lambda t=title: self.macro_toggle_quest(t))
            self.macro_quest_name(row, title, S(11), lambda t=title: state(t), CREAM if by_list else FAINT)
        rest = [t for t in known if t not in order]
        if rest:
            self.label(wrap, "Click a quest to put it on the list", B(9), FAINT).pack(
                anchor="w", pady=(20 if order else 0, 4))
        for title in rest:
            row = tk.Frame(wrap, bg=BG, pady=5)
            row.pack(fill="x")
            self.label(row, GLYPH["add"], G(9), MUTED, width=2, anchor="w").pack(side="left", padx=(0, 8))
            self.macro_quest_name(row, title, B(11), lambda t=title: state(t))
            clickable(row, lambda t=title: self.macro_toggle_quest(t), BG, WAX)
            row.macro_key = ("remove", title)  # put on the list by keyboard, the keyboard is at its Remove button
        if not known:
            self.macro_text(wrap, "Read your quests to see the others here." if order else
                            "Read your quests to see them here." + (
                                " With nothing on the list, the macro takes them in the game's own order, those from "
                                "givers you switched on first." if by_list else ""), 16 if order else 0)
        self.macro_switch(wrap, "Leave every other quest alone", self.macro["only_listed"],
                          lambda on: self.macro_set("only_listed", on)).pack(anchor="w", pady=(20, 0))
        self.macro_follow(self.macro_text(wrap, "", 0, padx=(54, 0)), lambda: {
            "text": "Your list is empty and no quest giver is switched on, so it works on none.", "fg": BERRY}
            if self.macro["only_listed"] and not self.macro["quests"] and not self.macro["auto_quests"] else {
            "text": "Quests from the givers you switch on always count.", "fg": MUTED})
        self.macro_switch(wrap, "Pin quests to the screen", self.macro["pin_quests"],
                          lambda on: self.macro_set("pin_quests", on)).pack(anchor="w", pady=(10, 0))
        self.macro_follow(self.macro_text(wrap, "", 0, padx=(54, 0)), lambda: {
            "text": "It pins the quests it works on and reads them there. It never unpins a quest."
            if self.macro["pin_quests"] else "It opens the quest menu each time to read your quests."})

    def macro_steps_block(self, wrap):
        """The player's own order of work: a giver and a kind of task each (quests.step_of)."""
        steps = self.macro["quest_steps"]
        wrap = self.macro_fold(wrap, "What to do first", lambda: {
            "text": ", ".join(f"{giver}: {kind}" for giver, kind in self.macro["quest_steps"]) or "No exceptions"})
        self.macro_text(wrap, "What you put here comes before everything else, such as Bucko Bee's petals and then Polar "
                              "Bear's mobs. It does the first one that can be done now.", 0, pady=(0, 8))

        def put(new):
            self.macro_set("quest_steps", new, True)
        for i, step in enumerate(steps, 1):
            name = f"{step[0]}: {step[1]}"
            row = self.macro_row(wrap, line=i > 1, pad=4)
            self.label(row, str(i), H(11), HONEY, width=2, anchor="w").pack(side="left", padx=(0, 8))
            self.macro_movers(row, name, i == 1, i == len(steps), lambda by, x=step: put(move_quest(steps, x, by)),
                              lambda x=step: put([y for y in steps if y != x]))
            self.label(row, name, S(11)).pack(side="left")
        row = self.macro_row(wrap, line=bool(steps))
        new = self.macro_new_step = getattr(self, "macro_new_step", None) or [macro_settings.STEP_GIVERS[0], "pollen"]
        self.macro_choice(row, None, new[0], list(macro_settings.STEP_GIVERS), lambda v: new.__setitem__(0, v),
                          key=("step", "giver")).pack(padx=(0, 8))
        self.macro_choice(row, None, new[1], list(macro_settings.STEP_KINDS), lambda v: new.__setitem__(1, v),
                          key=("step", "kind")).pack(padx=(0, 8))
        b = Btn(row, "Add", lambda: list(new) in steps or put([*steps, list(new)]))
        b.macro_key = ("step", "add")
        b.pack(side="left")

    def macro_quest_name(self, row, title, font, look, fg=CREAM):
        """A quest in a list with what there is to say about it: after its name, or under it if there is no room."""
        box = tk.Frame(row, bg=BG)
        box.pack(side="left", fill="x", expand=True)
        name = self.label(box, title, font, fg, anchor="w")
        name.grid(row=0, column=0, sticky="w")
        note = self.macro_follow(self.label(box, "", B(9)), look)

        def fit(_=None):
            under = bool(note.cget("text")) and (
                name.winfo_reqwidth() + 12 + note.winfo_reqwidth() > box.winfo_width() > 1)  # 1: not laid out yet
            if not note.grid_info() or under != (note.grid_info()["row"] == 1):
                note.grid(row=int(under), column=int(not under), sticky="w", padx=(0 if under else 12, 0))
        fit()
        box.bind("<Configure>", fit)
        note.bind("<Configure>", fit)  # it says something else

    def macro_giver_block(self, wrap):
        head = self.section(wrap, "Quest givers", first=True)
        self.anchor("Macro", "Quest givers", head)

        def give(giver, on):
            self.macro_set("auto_quests", [g for g in GIVERS if (on if g == giver else g in self.macro["auto_quests"])])
        self.macro_help(head, "Finished quests from the others wait until you turn them in yourself or switch their giver on. "
                              "Quests that need feeding or crafting stay for you, but for what you switch on below.")
        self.macro_text(wrap, "The macro turns in what is done for them and takes the next quest. Taking a quest can't be "
                              "undone in the game.", 0)
        cards = Tiles(wrap, most=3, least=210)
        cards.pack(fill="x", pady=(12, 0))
        for giver in GIVERS:
            self.macro_tile(cards, giver, giver in self.macro["auto_quests"], lambda on, g=giver: give(g, on),
                            self.macro_icon(giver))
        cards.lay()
        head = self.section(wrap, "Ants and feeding")
        self.anchor("Macro", "Ants", head)
        self.anchor("Macro", "Feeding", head)
        cards = Tiles(wrap, most=2, least=300)
        cards.pack(fill="x")
        self.macro_tile(cards, "Use an Ant Pass for quests that need ants", self.macro["ant_quests"],
                        lambda on: self.macro_set("ant_quests", on), self.macro_icon("Ant Pass"),
                        "Uses up one Ant Pass each time. If you are offered a new amulet, it keeps the one you have.")
        self.macro_tile(cards, "Feed berries for Bucko Bee and Riley Bee", self.macro["feed_berries"],
                        lambda on: self.macro_set("feed_berries", on), self.macro_icon("Strawberry"),
                        "Gives one of your bees exactly as many blueberries or strawberries as the quest still needs.")
        cards.lay()

    # ---- the other tabs

    def macro_collect_tab(self, wrap):
        """Everything it does on the way. Each part is folded in, with what is on in it beside its name."""
        box = self.macro_part(wrap, "Dispensers")
        cards = self.macro_cards(box)
        for key, text, every in DISPENSERS:
            self.macro_collect_card(cards, "dispensers", key, text, PICTURES[key], every, TO_KNOW.get(key, ""),
                                    CREAM if key == "glue" else MUTED)
        cards.lay()
        self.macro_planters_block(self.macro_part(wrap, "Planters"))
        self.macro_vicious_block(self.macro_part(wrap, "Vicious Bee"))
        row = self.macro_row(self.macro_part(wrap, "Stump Snail"))
        self.macro_switch(row, "Replace the old snail amulet with the new one", self.macro["replace_snail_amulet"],
                          lambda on: self.macro_set("replace_snail_amulet", on)).pack(side="left")
        self.macro_help(row, "When the snail is beaten, the game offers a new Shell Amulet. Off, the macro keeps the one you "
                             "have and the new one is gone. On, it takes the new one, even if it is worse. Neither can be "
                             "undone.")
        box = self.macro_part(wrap, "Beesmas")
        self.macro_text(box, "A machine works only once you have finished the quest it is named after. It never uses one that "
                             "asks for anything.", 0, pady=(0, 8))
        cards = self.macro_cards(box)
        self.macro_collect_card(cards, "beesmas", "quests", "Beesmas quests", "Gumdrops", "",
                                ("Half of the time in the fields." if self.macro["quest_order"] == "list" else
                                 "In one order with the others.") + " Hands in finished ones where it knows the way.")
        for key, text, picture, every, gives in BEESMAS:
            self.macro_collect_card(cards, "beesmas", key, text, picture, every, gives)
        cards.lay()
        self.macro_memory_block(self.macro_part(wrap, "Memory Match"))

    def macro_memory_block(self, wrap):
        """Memory Match (memory.py): which games, and what not to match for."""
        def change(redraw=False, **changes):
            self.macro_set("memory_match", {**self.macro["memory_match"], **changes}, redraw)
        chosen = self.macro["memory_match"]
        self.macro_text(wrap, "Every game costs what it says here, each time. It pays only for the ones you switch on, and "
                              "not if the price in the game is another one.", 0, CREAM, pady=(0, 8))
        cards = self.macro_cards(wrap)
        for key, picture, every, note in MEMORY:
            self.macro_collect_card(
                cards, "memory_match", key, key.capitalize(), picture, every, f"Costs {cost_text(key)}. {note}".strip(), CREAM,
                chosen["games"][key], lambda on, k=key: change(True, games={**self.macro["memory_match"]["games"], k: on}))
        cards.lay()
        games = [key for key, *_ in MEMORY if chosen["games"][key]]
        if not games:
            return
        self.label(wrap, "What not to match for", S(11)).pack(anchor="w", pady=(16, 0))
        self.macro_text(wrap, "It never matches these on purpose. Two tiles it hasn't seen yet can still turn out to be "
                              "such a pair.", 2)
        cards = Tiles(wrap, most=4, least=190, gap=8)
        cards.pack(fill="x", pady=(10, 0))
        items = memory_data()["items"]
        for item in sorted({item for key in games for item in items_of(key)}, key=lambda i: items[i]["name"]):
            card = self.macro_tile(cards, items[item]["name"], item in chosen["blacklist"], lambda on, i=item: change(
                blacklist=[k for k in items if (on if k == i else k in self.macro["memory_match"]["blacklist"])]),
                self.macro_icon(items[item]["icon"] or items[item]["shown_as"], 28), font=B(10), pady=4)
            card.macro_key = ("leave", item)  # there is a card for Glue above
        cards.lay()
        self.macro_follow(self.macro_text(wrap, "", 4, CREAM), self.macro_memory_empty)

    def macro_memory_empty(self):
        """The games that are paid for and have nothing left to match for."""
        chosen = self.macro["memory_match"]
        empty = [memory_data()["games"][key]["name"] for key, *_ in MEMORY
                 if chosen["games"][key] and set(items_of(key)) <= set(chosen["blacklist"])]
        return {"text": f"Nothing is left to match for in {words(empty)}, but it still costs the same." if empty else ""}

    def macro_vicious_block(self, wrap):
        """The hunt for the Vicious Bee (vicious.py)."""
        def change(**changes):
            self.macro_set("vicious", {**self.macro["vicious"], **changes})
        self.macro_text(wrap, "When it gets dark, it looks through these fields until it finds the bee, and fights it. Your "
                              "character can die in the fight. That costs only time and the pollen in the bag.", 0,
                        pady=(0, 8))
        cards = self.macro_cards(wrap)
        self.macro_collect_card(cards, "vicious", "on", "Hunt at night", "Stinger", "", "Gives Stingers.")
        cards.lay()
        row = self.macro_row(wrap)
        self.macro_number(row, "At most every", self.macro["vicious"]["every_minutes"],
                          lambda v: change(every_minutes=v), "minutes", low=5, high=1440, whole=True)
        self.macro_text(row, "Every night while a quest you work on asks for Vicious Bees.", 0, side="left",
                        expand=True)
        self.macro_switch(self.macro_row(wrap), "Break off work on other quests for it",
                          self.macro["vicious"]["during_quests"], lambda on: change(during_quests=on)).pack(side="left")
        cards = Tiles(wrap, most=3, least=190)
        cards.pack(fill="x", pady=(8, 0))
        for field, level in VICIOUS_LEVELS.items():
            self.macro_tile(cards, field, self.macro["vicious"]["fields"][field],
                            lambda on, f=field: change(fields={**self.macro["vicious"]["fields"], f: on}),
                            self.macro_stamp(field), f"Level {level}").macro_key = ("vicious", field)
        cards.lay()
        self.macro_follow(self.macro_text(wrap, "", 4), self.macro_vicious_bees)

    def macro_vicious_bees(self):
        """Which of the fields need a bigger hive."""
        bees = self.macro["hive_bees"]
        few = [f for f, (more_than, _way) in VICIOUS_FIELDS.items() if bees <= more_than]
        return {"text": f"With {bees} bees in your hive (Settings) it leaves out {words(few)}." if few else ""}

    def macro_cards(self, wrap):
        cards = Tiles(wrap, most=3, least=250)
        cards.pack(fill="x")
        return cards

    def macro_collect_card(self, cards, group, key, text, picture, every, note, fg=MUTED, value=None, change=None):
        """One thing to collect, or the like: how often it is ready and a few words about it. value and change: for a switch
        that isn't simply group's key."""
        card = self.macro_tile(cards, text, self.macro[group][key] if value is None else value, change or (
            lambda on: self.macro_set(group, {**self.macro[group], key: on})), self.macro_icon(picture),
            f"{every}. {note}".strip() if every else note)
        card.note.configure(fg=fg)
        return card

    def macro_planters_block(self, wrap):
        """Up to three planters: which, where, and whose they are (planters.py)."""
        def change(redraw=False, **changes):
            self.macro_set("planters", {**self.macro["planters"], **changes}, redraw)

        def set_slot(i, redraw=False, **changes):
            slots = self.macro["planters"]["slots"]
            change(redraw, slots=[{**slot, **changes} if k == i else slot for k, slot in enumerate(slots)])
        p, fields = self.macro["planters"], list(load_fields())
        self.macro_switch(self.macro_row(wrap), "Place planters by itself", p["on"], lambda on: change(on=on),
                          S(11)).pack(side="left")
        self.macro_switch(self.macro_row(wrap), "Collect them when they are grown", p["collect"],
                          lambda on: change(collect=on)).pack(side="left")
        self.macro_number(self.macro_row(wrap), "Gather there for", p["gather_minutes"],
                          lambda v: change(gather_minutes=v), "minutes afterwards to pick up the drops", high=30)
        self.macro_follow(self.macro_text(wrap, "", 0), self.macro_planters_off)

        for i, slot in enumerate(p["slots"]):
            row = self.macro_row(wrap, line=i > 0)
            self.label(row, str(i + 1), H(11), HONEY, width=2, anchor="w").pack(side="left", padx=(0, 8))
            for key, value, values, take, width in (
                    ("planter", slot["planter"] or NO_PLANTER, [NO_PLANTER, *PLANTERS],
                     lambda v, i=i: set_slot(i, True, planter="" if v == NO_PLANTER else v), 20),
                    ("field", slot["field"] or NO_FIELD, fields, lambda v, i=i: set_slot(i, field=v), 14),
                    ("leave", LEAVE_ALONE if slot["leave"] else LOOK_AFTER, [LOOK_AFTER, LEAVE_ALONE],
                     lambda v, i=i: set_slot(i, leave=v == LEAVE_ALONE), 22)):
                self.macro_choice(row, None, value, values, take, width, ("planters", i, key)).pack(padx=(0, 12))
            self.macro_follow(self.macro_text(wrap, "", 0, padx=(30, 0), pady=(2, 6)),
                              lambda i=i: self.macro_planter_note(i))
        self.macro_follow(self.macro_text(wrap, "", 8, HONEY), self.macro_planters_twice)


    def macro_planters_off(self):
        """Why no planter is placed, if that needs saying."""
        p = self.macro["planters"]
        mine = any(slot["planter"] and slot["field"] and not slot["leave"] for slot in p["slots"])
        return {"text": "Choose a planter and a field below, or there is nothing to place." if p["on"] and not mine else
                "The first switch is off, so the macro leaves every planter alone." if mine and not p["on"] else ""}

    def macro_planter_note(self, i):
        """What there is to know about one of the three: what its field gives, and what becomes of it."""
        slot = self.macro["planters"]["slots"][i]
        if not slot["planter"]:
            return {"text": "Not used.", "fg": FAINT}
        if not slot["field"]:
            return {"text": "Choose the field it stands in, so that the macro knows which one to leave alone."
                    if slot["leave"] else "Choose a field, or it isn't placed.", "fg": BERRY}
        nectar = f"Gives {NECTAR_OF[slot['field']]} Nectar." if slot["field"] in NECTAR_OF else ""
        more = ("Yours: the macro never collects it, and places nothing for it." if slot["leave"] else
                "Used up by planting: it doesn't come back." if slot["planter"] in PLANTED_ONCE else "")
        return {"text": f"{nectar} {more}".strip(), "fg": MUTED if slot["leave"] or not more else CREAM}

    def macro_planters_twice(self):
        """A gentle word when two of them share a field."""
        fields = [slot["field"] for slot in self.macro["planters"]["slots"] if slot["planter"] and slot["field"]]
        twice = [f for f in dict.fromkeys(fields) if fields.count(f) > 1]
        return {"text": f"{twice[0]} is chosen more than once. The game allows one planter per field, so choose another "
                        "field for one of them." if twice else ""}

    def macro_travel_block(self, wrap):
        self.anchor("Macro", "Getting around", self.section(wrap, "Getting around", first=True))
        self.macro_choice(self.macro_row(wrap), "Travel", MOVES[self.macro["move"]], list(MOVES.values()),
                          lambda v: self.macro_set("move", next(k for k, t in MOVES.items() if t == v)), 22)
        row = self.macro_row(wrap)
        self.macro_number(row, "Movespeed", self.macro["speed"], lambda v: self.macro_set("speed", v), low=1)
        self.macro_text(row, "What the game shows while you have no buffs.", 0, side="left", expand=True)
        row = self.macro_row(wrap)
        self.macro_number(row, "Bees in your hive", self.macro["hive_bees"], lambda v: self.macro_set("hive_bees", v),
                          low=1, high=50, whole=True)
        self.macro_text(row, "With more than 25 it takes a shorter way to some places.", 0, side="left",
                        expand=True)

    def macro_pattern_block(self, wrap, fields):
        """How a field is gathered in, one of them at a time."""
        self.anchor("Macro", "Gather patterns", self.section(wrap, "How it gathers in a field"))
        field = self.macro_setup_field
        setup = read_setup(self.macro, field)

        def change(key, value):
            self.macro_setup_set(field, key, value)

        def pick(value):
            self.macro_setup_field = value
            self.root.after(10, self.macro_redraw)
        row = self.macro_row(wrap)
        self.macro_choice(row, "Field", field, fields, pick)
        self.macro_choice(self.macro_row(wrap), "Pattern", setup.pattern, macro_settings.pattern_names(),
                          lambda v: change("pattern", v), 30)
        row = self.macro_row(wrap)
        self.macro_choice(row, "Size", setup.size, list(SIZES), lambda v: change("size", v), 5)
        self.macro_number(row, "Repeats", setup.reps, lambda v: change("reps", v), low=1, whole=True)
        self.macro_minutes(row, "Minutes", field)
        middle, kinds = self.macro["sprinkler_middle"], macro_settings.SPRINKLERS
        kind = macro_settings.sprinkler_of(self.macro)[1]

        def own(value):
            self.macro["sprinkler_key"] = "1"  # "off" can only have come from the settings file
            self.macro_set("sprinkler_type", next(k for k, name in kinds.items() if name == value), redraw=True)
        row = self.macro_row(wrap)
        self.macro_choice(row, "Your sprinkler", kinds[kind], list(kinds.values()), own, 20).pack(padx=(0, 0))
        self.macro_help(row, "After each round the macro checks where your sprinkler is and walks back if the pattern drifted."
                        if kind == "supreme" else
                        "The macro can only find a Supreme Saturator in the picture. Without one it counts its steps, and "
                        "every 3 minutes it looks round for where in the field it stands.")
        if kind not in ("supreme", "basic"):
            self.macro_text(wrap, "None is placed. The sprinkler's key is never pressed." if kind == "none" else
                            "Placed one after the other in jumps, a few steps apart, as Natro does. Not yet tried in the "
                            "game.", 0, padx=(54, 0))
        self.macro_switch(self.macro_row(wrap), "Sprinkler in the middle of the field", middle,
                          lambda on: self.macro_set("sprinkler_middle", on, redraw=True)).pack(side="left")
        self.macro_text(wrap, "In every field. Each pattern then goes round it." if middle else
                        "Each field uses its own spot, set here.", 0, padx=(54, 0))
        if not middle:
            row = self.macro_row(wrap)
            self.macro_choice(row, "Sprinkler", setup.sprinkler, list(macro_settings.SPOTS),
                              lambda v: change("sprinkler", v), 12)
            self.macro_number(row, "Distance (0-10)", setup.distance, lambda v: change("distance", v), high=10,
                              whole=True)
        self.macro_choice(self.macro_row(wrap), "Camera turns", f"{int(setup.turns):+d}",
                          [f"{n:+d}" for n in range(-4, 5)], lambda v: change("turns", int(v)), 5)

    def macro_tokens_block(self, wrap):
        """How it looks at the field while it gathers, and what it picks up there."""
        s = fruit.settled(self.macro)
        above, tokens, farm = s["overhead"], s["tokens"], s["mode"] == "fruit"

        def change(**changes):
            self.macro_set("tokens", {**self.macro["tokens"], **changes}, redraw="on" in changes)
        if farm:
            self.macro_text(wrap, "On the fruit farm the camera always looks down on the field, and the fruits' tokens always "
                                  "come first.", 0)
        else:
            self.macro_switch(self.macro_row(wrap), "Camera looks down on the field", above,
                              lambda on: self.macro_set("overhead", on, redraw=True)).pack(side="left")
            self.macro_text(wrap, "In every field. It then sees the field from above, like a map." if above else
                            "The camera stays level. The macro can't see tokens that way, so it doesn't go for them.", 0,
                            padx=(54, 0))
            if not above:
                return
            self.macro_switch(self.macro_row(wrap), "Go for tokens first", tokens["on"],
                              lambda on: change(on=on)).pack(side="left")
            self.macro_text(wrap, "It walks to the most useful token it sees, then goes on with the pattern."
                            if tokens["on"] else "It stays with the pattern and gets only the tokens on its way.", 0,
                            padx=(54, 0))
        if tokens["on"]:
            self.macro_choice(self.macro_row(wrap), "Your hive's colour", tokens["hive"].capitalize(),
                              [hive.capitalize() for hive in macro_settings.HIVES],
                              lambda v: change(hive=v.lower()), 8)
            self.macro_text(wrap, "Decides with the flowers of the field which tokens are the most useful: a Blue Bomb does "
                                  "little in Rose. Those a quest needs come before them. While it gathers pollen, a blue "
                                  "hive also goes for bubbles as long as your Pop Star is on.", 0)
            self.macro_switch(self.macro_row(wrap), "Choose by the buffs that are on", tokens["buffs"],
                              lambda on: change(buffs=on)).pack(side="left")
            self.macro_text(wrap, "A Blue Boost matters more when yours is about to end than when it is full. Off, every "
                                  "token always counts the same.", 0, padx=(54, 0))
            self.macro_switch(self.macro_row(wrap), "Catch falling coconuts", tokens["coconuts"],
                              lambda on: change(coconuts=on)).pack(side="left")
            self.macro_text(wrap, "It goes and stands on the green circles it can reach in time. That turns pollen into "
                                  "honey and gives Haste.", 0, padx=(54, 0))

    def macro_keys_block(self, wrap):
        self.anchor("Macro", "Keys", self.section(wrap, "Keys"))
        boxes = {}

        def pick(name, key):
            taken = self.key_taken(key, name)
            self.macro_key_said = {name: f"{key} already {taken}. Choose another key."} if taken else {}
            if taken:
                boxes[name].var.set(self.macro["keys"][name])
            else:
                self.macro_set("keys", {**self.macro["keys"], name: key})
                self.apply_hotkey(quiet=True)
            self.macro_refresh()
        for i, (name, text) in enumerate(KEYS):
            row = self.macro_row(wrap, line=i > 0)
            boxes[name] = self.macro_choice(row, text, self.macro["keys"][name], VK_KEYS,
                                            lambda key, n=name: pick(n, key), 8)
            self.macro_follow(self.macro_text(row, "", 0, side="left", expand=True),
                              lambda n=name: self.macro_key_state(n))
        self.macro_follow(self.macro_text(wrap, "", 12), lambda: {
            "text": f"Your scan key is {self.hotkey_var.get()}. You can change it on the Scan page. Natro Macro uses F1 "
                    "to F4."})
        self.anchor("Macro", "Autoclicker", self.section(wrap, "Autoclicker"))
        self.macro_follow(self.macro_text(wrap, "", 0), self.macro_click_state)
        self.macro_text(wrap, "It clicks wherever your pointer is, shop buttons included.", 4, CREAM)
        row = self.macro_row(wrap, pad=12)
        low, high = macro_settings.CLICK_MS
        self.macro_number(row, "One click every", self.macro["click_ms"], lambda v: self.macro_set("click_ms", v),
                          "milliseconds", low=low, high=high, whole=True)
        self.macro_follow(self.macro_text(row, "", 0, side="left", expand=True), lambda: {
            "text": f"That is {1000 / self.macro['click_ms']:.3g} clicks a second. The fastest is {low} milliseconds."})
        self.macro_follow(self.macro_text(wrap, "", 0), lambda: {
            "text": "It never moves the pointer. It switches itself off when Roblox isn't in front any more, and stays "
                    "off while the macro runs, unless that is paused. "
                    f"{self.macro['keys']['stop']} switches it off too."})

    def key_taken(self, key, but=None):
        """What this key does already, as one of the tracker's own; None: nothing. but: the one it is for."""
        ours = {"scan": self.hotkey_var.get(), **self.macro["keys"]}
        return next((KEY_DOES[name] for name, k in ours.items() if k == key and name != but), None)

    def macro_key_works(self, name):
        """A run that was started in a terminal while the tracker was closed has the stop and pause keys itself."""
        return self.macro_hotkeys[name].ok or name in ("stop", "pause") and stopping.run_is_on() \
            and not self.macro_running()

    def macro_key_state(self, name):
        if name in self.macro_key_said:
            return {"text": self.macro_key_said[name], "fg": BERRY}
        if self.macro_key_works(name):
            return {"text": "Works while the game is in front.", "fg": LEAF}
        return {"text": "Another program has this key, so it does nothing here. Choose a different one.", "fg": BERRY}

    def macro_click_state(self):
        key = self.macro["keys"]["clicker"]
        if self.clicker.on:
            return {"text": f"It is on. {key} switches it off.", "fg": HONEY}
        why = f", because {self.macro_click_said}" if self.macro_click_said else ""
        return {"text": f"It is off{why}. {key} switches it on in the game.", "fg": MUTED}

    # ---- tab: Discord

    def macro_secret(self, row, text, name):
        """A box for something nobody else should see: dots, until Show is pressed."""
        box = Entry(row, 30, show="\u2022")
        box.insert(0, text)
        box.macro_key = ("entry", name)
        box.pack(side="left", padx=(0, 8))

        def show():
            hidden = bool(str(box.cget("show")))
            box.configure(show="" if hidden else "\u2022")
            shown.configure(text="Hide" if hidden else "Show")
        shown = Btn(row, "Show", show, "ghost")
        shown.pack(side="left")
        return box

    def macro_hook_set(self, **changes):
        self.macro_set("webhook", {**self.macro["webhook"], **changes})

    def macro_discord_tab(self, wrap):
        """Messages about a run in a Discord channel. What is in the address box is what counts: as long as it isn't
        a webhook's address, none is saved and the messages are off."""
        main, side = self.macro_columns(wrap)
        hook = self.macro["webhook"]
        wanted = [hook["on"]]  # what the player chose: comes back when the address is right again

        def turn(on):
            why = hook_problem(box.text()) if on else ""
            problem.configure(text=why)
            if why:
                switch.var.set(False)
            else:
                wanted[0] = on
                self.macro_hook_set(on=on)
        switch = self.macro_switch(main, "Send messages to Discord", hook["on"], turn, S(11))
        switch.pack(anchor="w")
        row = self.macro_row(main)
        self.macro_label(row, "Webhook address")
        box = self.macro_secret(row, hook["url"], "webhook")
        problem = self.macro_text(main, "", 0, BERRY)

        def look():
            text = box.text()
            why = hook_problem(text)
            box.bad(bool(text and why))
            problem.configure(text=why if text else "")
            return "" if why else webhook.check_address(text)

        def typed(_=None):
            url = look()
            if url != self.macro["webhook"]["url"]:
                self.macro_hook_said = ("", MUTED)  # that was about another address
                self.macro_hook_set(url=url, on=bool(url) and wanted[0])
                switch.var.set(self.macro["webhook"]["on"])
        for event in ("<KeyRelease>", "<FocusOut>", "<Return>"):
            box.bind(event, typed, add="+")
        look()

        def test():
            why = hook_problem(box.text())
            problem.configure(text=why)
            if not why:
                self.macro_hook_test()
        row = self.macro_row(main)
        button = Btn(row, "Send a test message", test)
        button.pack(side="left", padx=(0, 12))
        button.enable(not self.macro_hook_busy)
        self.macro_hook_button = button
        said = self.macro_text(row, "", 0, side="left", expand=True)
        self.macro_follow(said, lambda: dict(zip(("text", "fg"), self.macro_hook_said)))

        self.section(main, "What to send")
        cards = Tiles(main, most=2, least=230)
        cards.pack(fill="x")
        for key, name, text in NEWS:
            self.macro_tile(cards, name, hook["groups"][key], lambda on, k=key: self.macro_hook_set(
                groups={**self.macro["webhook"]["groups"], k: on}), note=text)
        cards.lay()
        self.macro_number(self.macro_row(main), "Honey reports every", hook["every_minutes"],
                          lambda v: self.macro_hook_set(every_minutes=v), "minutes", low=5, high=1440).macro_key = (
            "number", "report")
        self.macro_switch(main, "Add the chart to honey reports", hook["chart"],
                          lambda on: self.macro_hook_set(chart=on)).pack(anchor="w", pady=(8, 0))

        self.section(main, "When something goes wrong")
        row = self.macro_row(main)
        self.macro_label(row, "Your user ID")
        ping = Entry(row, 22)
        ping.insert(0, hook["ping_id"])
        ping.macro_key = ("entry", "ping")
        ping.pack(side="left", padx=(0, 12))
        self.macro_text(row, "Optional. A problem then pings you.", 0, side="left", expand=True)
        wrong = self.macro_text(main, "", 0, BERRY)

        def look_ping():
            try:
                user, why = webhook.check_ping(ping.text()), ""
            except ValueError as e:
                user, why = "", f"{e} Nobody is pinged."
            ping.bad(bool(why))
            wrong.configure(text=why)
            return user

        def named(_=None):
            user = look_ping()
            if user != self.macro["webhook"]["ping_id"]:
                self.macro_hook_set(ping_id=user)
        for event in ("<KeyRelease>", "<FocusOut>", "<Return>"):
            ping.bind(event, named, add="+")
        look_ping()
        self.macro_switch(main, "Add a picture of the game", hook["pictures"],
                          lambda on: self.macro_hook_set(pictures=on)).pack(anchor="w", pady=(8, 0))
        self.macro_text(main, "With problems and at the end of a run. It can show your name and the chat to everyone "
                              "in the channel.", 0, padx=(54, 0))

        if self.macro["webhook"]["url"]:  # it is done: only for the next time
            side = self.macro_fold(main, "Where to get the address and your user ID", None, False)
        else:
            self.section(side, "Where to get the address", first=True)
        for i, step in enumerate(("In Discord, open Server settings, then Integrations.",
                                  "Choose Webhooks, then New webhook.",
                                  "Pick the channel for the messages.",
                                  "Press Copy webhook URL and paste it here."), 1):
            self.macro_text(side, f"{i}. {step}", 0 if i == 1 else 4)
        self.macro_text(side, "Keep the address private. Anyone who has it can post in that channel. It is saved only "
                              "on this computer.", 12, CREAM)
        self.macro_text(side, "Your user ID: in Discord, turn on Developer Mode under Advanced in your settings. Then right-click "
                              "your name and choose Copy User ID.", 12)
        self.macro_bot_block(wrap)

    def macro_hook_test(self):
        """Send a test message; its answer comes back as an event."""
        if self.macro_hook_busy:
            return
        hook = self.macro["webhook"]
        self.macro_hook_busy = True
        self.macro_hook_show("Sending\u2026", MUTED)

        def work():
            try:
                said = webhook.send_test(hook["url"], hook["ping_id"])
            except Exception:  # not its text: that could hold the address
                said = "The test message couldn't be sent."
            self.events.put(("macro_webhook", said))
        threading.Thread(target=work, daemon=True).start()

    def macro_hook_show(self, text, fg):
        self.macro_hook_said = (text, fg)
        if self.macro_hook_button is not None and self.macro_hook_button.winfo_exists():
            self.macro_hook_button.enable(not self.macro_hook_busy)
        self.macro_refresh()

    # ---- tab: Discord, the commands

    def macro_bot_set(self, **changes):
        """The bot reads its settings when it starts: it ends, and begins again with the new ones."""
        self.macro_set("bot", {**self.macro["bot"], **changes})  # first: whichever bot begins now reads the new ones
        bot.stop()
        self.macro_bot_changed, self.macro_bot_ended = time.monotonic(), True
        self.root.after_cancel(self.macro_bot_start)
        self.macro_bot_start = self.root.after(BOT_MS, self.macro_bot_begin)

    def macro_bot_begin(self):
        """Start the bot if it is on. Then it can ask this tracker to start the macro too."""
        self.macro_bot_ended = False
        try:
            if bot.ensure(self.macro) and self.macro_asked is None:
                self.macro_asked = stopping.Signal(stopping.tracker_name())
                self.macro_asking = threading.Thread(target=self.macro_be_asked, name="asked to start", daemon=True)
                self.macro_asking.start()
        except OSError:
            self.set_status("The Discord bot couldn't be started.")

    def macro_be_asked(self):
        """On a thread of its own, until macro_close: what the bot asks for is the start key's press."""
        signal = self.macro_asked
        while not self.macro_closing.is_set():
            if signal.wait(0.3):
                signal.clear()
                self.events.put(("macro_key", time.monotonic()))
        signal.close()

    def macro_bot_block(self, wrap):
        """Commands from Discord. As with the address above it, only what can be a token is saved."""
        wrap = self.macro_fold(wrap, "Commands from Discord", lambda: {
            "text": "On" if self.macro["bot"]["on"] else "Off", "fg": CREAM if self.macro["bot"]["on"] else FAINT})
        main, side = self.macro_columns(wrap)
        mine = self.macro["bot"]
        wanted = [mine["on"]]

        def turn(on):
            why = token_problem(box.text()) if on else ""
            problem.configure(text=why)
            if why:
                switch.var.set(False)
            else:
                wanted[0] = on
                self.macro_bot_set(on=on)
                self.macro_bot_look()
        switch = self.macro_switch(main, "Answer commands in Discord", mine["on"], turn, S(11))
        switch.pack(anchor="w")
        state = self.macro_text(main, "", 0, padx=(54, 0))
        self.macro_follow(state, lambda: dict(zip(("text", "fg"), self.macro_bot_state)))
        row = self.macro_row(main)
        self.macro_label(row, "Bot token")
        box = self.macro_secret(row, mine["token"], "token")
        problem = self.macro_text(main, "", 0, BERRY)

        def look():
            text = box.text()
            why = token_problem(text)
            box.bad(bool(text and why))
            problem.configure(text=why if text else "")
            return "" if why else bot.check_token(text)

        def typed(_=None):
            token = look()
            if token != self.macro["bot"]["token"]:
                self.macro_bot_said = ("", MUTED)  # that was about another token
                self.macro_bot_set(token=token, on=bool(token) and wanted[0])
                switch.var.set(self.macro["bot"]["on"])
        for event in ("<KeyRelease>", "<FocusOut>", "<Return>"):
            box.bind(event, typed, add="+")
        look()

        row = self.macro_row(main)
        self.macro_label(row, "Your user ID")
        user = Entry(row, 22)
        user.insert(0, mine["user_id"])
        user.macro_key = ("entry", "commander")
        user.pack(side="left", padx=(0, 12))
        self.macro_text(row, "Optional. Empty means the owner of the bot.", 0, side="left", expand=True)
        wrong = self.macro_text(main, "", 0, BERRY)

        def look_user():
            try:
                number, why = webhook.check_ping(user.text()), ""
            except ValueError as e:
                number, why = "", f"{e} Only the bot's owner can use the commands."
            user.bad(bool(why))
            wrong.configure(text=why)
            return number

        def named(_=None):
            number = look_user()
            if number != self.macro["bot"]["user_id"]:
                self.macro_bot_set(user_id=number)
        for event in ("<KeyRelease>", "<FocusOut>", "<Return>"):
            user.bind(event, named, add="+")
        look_user()

        def ask(then_add):
            why = token_problem(box.text())
            problem.configure(text=why)
            if not why:
                self.macro_bot_test(then_add)
        row = self.macro_row(main)
        self.macro_bot_buttons = (Btn(row, "Test the bot", lambda: ask(False)),
                                  Btn(row, "Add to your server", lambda: ask(True)))
        for button in self.macro_bot_buttons:
            button.pack(side="left", padx=(0, 12))
            button.enable(not self.macro_bot_busy)
        said = self.macro_text(main, "", 0)
        self.macro_follow(said, lambda: dict(zip(("text", "fg"), self.macro_bot_said)))
        self.macro_text(main, "Type / in Discord and choose one: " + ", ".join(
            f"/{name}" for name, _text in bot.COMMANDS) + ". Only you can use them, and only you see the answers. The "
            "bot goes on when you close the tracker, until you switch it off here. It can't answer while the computer "
            "is off or asleep.", 8)

        for i, step in enumerate(("Open discord.com/developers/applications and sign in.",
                                  "Press New Application, give it a name and press Create.",
                                  "Open Bot on the left. Press Reset Token, then Copy.",
                                  "Paste the token here and press Test the bot.",
                                  "Press Add to your server, choose your server and press Authorize.",
                                  "Switch on Answer commands in Discord. Then type / in any channel there, or write to "
                                  "the bot directly."), 1):
            self.macro_text(side, f"{i}. {step}", 0 if i == 1 else 4)
        self.macro_text(side, "Keep the token private. Whoever has it controls the bot. If it gets out, press Reset "
                              "Token again. It is saved only on this computer.", 12, CREAM)

    def macro_bot_test(self, then_add=False):
        """Ask Discord about the token; the answer comes back as an event. then_add: the page that adds it to a server
        opens after that."""
        if self.macro_bot_busy:
            return
        token = self.macro["bot"]["token"]
        self.macro_bot_busy = True
        self.macro_bot_show("Asking Discord\u2026", MUTED)

        def work():
            try:
                said, link = bot.check(token)
            except Exception:  # not its text: that could hold the token
                said, link = "The bot couldn't be tested.", None
            self.events.put(("macro_bot", (said, link if then_add else None)))
        threading.Thread(target=work, daemon=True).start()

    def macro_bot_show(self, text, fg):
        self.macro_bot_said = (text, fg)
        for button in self.macro_bot_buttons:
            if button.winfo_exists():
                button.enable(not self.macro_bot_busy)
        self.macro_refresh()

    def macro_bot_look(self):
        """How the bot is doing, again and again as long as its tab is the open one."""
        if self.macro_bot_job is not None:
            self.root.after_cancel(self.macro_bot_job)
            self.macro_bot_job = None
        if self.macro_tab != "Discord":
            return
        if self.current == "Macro":
            text, good = bot.in_words() if self.macro["bot"]["on"] else ("", None)
            if good is False and time.monotonic() - self.macro_bot_changed < BOT_BEGINS_S:
                text, good = "Connecting\u2026", None  # what it says is about the one before
            state = (text, MUTED if good is None else LEAF if good else BERRY)
            if state != self.macro_bot_state:
                self.macro_bot_state = state
                self.macro_refresh()
        self.macro_bot_job = self.root.after(BOT_LOOK_MS, self.macro_bot_look)

    # ---- uptime, over the log and the honey chart

    def macro_uptime_block(self, head):
        """Total uptime and this session's, in the part that doesn't scroll: the log stays at its end."""
        row = self.macro_uptime_row = tk.Frame(head, bg=BG)
        self.macro_uptime_words = [self.label(row, "", font, fg) for font, fg in ((B(11), MUTED), (S(12), CREAM)) * 2]
        for i, label in enumerate(self.macro_uptime_words):
            label.pack(side="left", padx=(0, 8 if i % 2 == 0 else 28))

    def macro_show_uptime(self):
        """Over the Overview and the Log only, and only once there is something to say."""
        row = self.macro_uptime_row
        if row is None or not row.winfo_exists():
            return
        total, session = self.macro_uptime.read()
        words = ["", "", "", ""]
        if total is not None:
            words[:2] = "Total uptime", uptime(total)
        if session is not None:
            on = self.macro_uptime.running or self.macro_tab == "Overview" and (self.macro_chart_data or {}).get("running")
            words[2:] = "This session" if on else "Last session", uptime(session)
        for label, text in zip(self.macro_uptime_words, words):
            if label.cget("text") != text:
                label.configure(text=text)
        there = self.macro_tab in ("Overview", "Log") and bool(total or session is not None)
        if there != bool(row.winfo_manager()):
            row.pack(fill="x", pady=(12, 10)) if there else row.pack_forget()

    def macro_uptime_tick(self):
        """Only while the macro runs. Nothing is read for it."""
        self.macro_show_uptime()
        self.macro_tick_job = self.root.after(TICK_MS, self.macro_uptime_tick) if self.macro_running() else None

    def macro_uptime_still(self, still=True):
        """The uptime stands still while the macro is paused, and goes on with False."""
        self.macro_uptime.stand_still(still)
        self.macro_show_uptime()

    def macro_read_uptime(self):
        """The time of the runs so far, from their files, on a thread of its own; it comes back as an event."""
        def work():
            try:
                self.events.put(("macro_uptime", past_runs()))
            except OSError:  # the folder can't be read
                pass
        threading.Thread(target=work, name="past runs", daemon=True).start()

    # ---- the honey, on the overview

    def macro_honey_block(self, wrap):
        """The honey all through the run that is on, or the last one."""
        card = Card(wrap, chart.BLACK, padx=6, pady=6)
        card.pack(fill="x", pady=(14, 0))
        self.anchor("Macro", "Honey per hour", card)
        c = self.macro_chart = tk.Canvas(card.body, width=1, height=CHART_HEIGHT, bg=chart.BLACK, highlightthickness=0, bd=0)
        c.pack(fill="x")
        c.bind("<Configure>", lambda e: self.macro_chart_soon())
        c.bind("<Motion>", lambda e: self.macro_chart_point(e.x))
        c.bind("<Leave>", lambda e: self.macro_chart_point())
        self.macro_chart_words = self.macro_text(wrap, "", 8)
        self.macro_chart_point()

    def macro_chart_look(self):
        """Read the run's file again, and again every TICK_MS as long as the tab is on the screen. It comes back as an
        event."""
        if self.macro_chart_job is not None:
            self.root.after_cancel(self.macro_chart_job)
            self.macro_chart_job = None
        if self.macro_chart_busy or self.macro_tab != "Overview" or self.current != "Macro":
            return
        self.macro_chart_busy = True
        began = self.macro_began if self.macro_running() else None

        def work():
            try:
                d = newest_chart(began)
            except Exception:  # a file with something else in it
                d = None
            self.events.put(("macro_chart", d))
        threading.Thread(target=work, name="newest run", daemon=True).start()

    def macro_chart_show(self, d):
        """What macro_chart_look found. Nothing found: what is there stays."""
        self.macro_chart_busy = False
        d = d or self.macro_chart_data or chart.data({"began": time.time()})
        if d != self.macro_chart_data:
            self.macro_chart_data = d
            self.macro_chart_draw()
            if not self.macro_running():  # a run that wasn't started here goes on in its file
                self.macro_read_uptime()
        if self.macro_chart_job is None and self.macro_tab == "Overview" and self.current == "Macro":
            self.macro_chart_job = self.root.after(TICK_MS, self.macro_chart_look)

    def macro_chart_soon(self):
        """Once the window has stopped changing its size."""
        if self.macro_chart_late is not None:
            self.root.after_cancel(self.macro_chart_late)
        self.macro_chart_late = self.root.after(60, self.macro_chart_draw)

    def macro_chart_draw(self):
        self.macro_chart_late = None
        c, d = self.macro_chart, self.macro_chart_data
        if c is None or not c.winfo_exists() or d is None or c.winfo_width() < 200:
            return
        c.delete("all")
        chart.HEAD, chart.BODY = theme.HEAD_FAMILY, theme.BODY_FAMILY
        self.macro_chart_picture = tk.PhotoImage(master=c, data=webhook.png(chart.picture(d, c.winfo_width(), CHART_HEIGHT, CHART_SIZE)))
        c.create_image(0, 0, image=self.macro_chart_picture, anchor="nw")
        self.macro_chart_point()

    def macro_chart_point(self, x=None):
        """The line under the chart: the hour at x."""
        c, d = self.macro_chart, self.macro_chart_data
        bar = chart.bar_at(d, c.winfo_width(), x, CHART_SIZE) if d and x is not None else None
        c.delete("pointer")
        if bar:
            c.create_line(x, CHART_TOP, x, CHART_HEIGHT - 60, fill=MUTED, tags="pointer")
        self.macro_chart_words.configure(text=chart.about(bar) if bar else "Point at the line to read about that hour.")

    # ---- tab: log

    def macro_log_tab(self, wrap):
        self.macro_log_card = Card(wrap, FIELD, padx=16, pady=12)
        self.macro_log_label = Words(self.macro_log_card.body, font=("Consolas", 10), fg=CREAM, most=PAGE_WIDTH)
        self.macro_log_state = self.macro_text(wrap, "", 0)
        self.macro_show_log()

    def macro_show_log(self):
        """The log as far as there is one. It stays at its end if you were looking there."""
        if self.macro_log_label is None or not self.macro_log_label.winfo_exists():
            return
        on, sf = self.macro_running(), self.macro_scroll
        self.macro_log_state.configure(
            fg=BERRY if self.macro_failed else MUTED,
            text=("" if self.macro_log else "Starting\u2026") if on else
            self.macro_ran or "Nothing yet. What the macro does during a run shows here.")
        if self.macro_log:
            follow = self.macro_log_label.winfo_ismapped() and not sf.can(1)
            self.macro_log_label.configure(text="\n".join(self.macro_log[-LOG_LINES:]))
            self.macro_log_label.pack(fill="x")
            self.macro_log_card.pack(fill="x", pady=(0, 12), before=self.macro_log_state)
            if follow:
                sf.jump(END)

    # ---- small builders

    def macro_part(self, wrap, name):
        """A part that is on the overview's board, too: its state says what is on in it."""
        return self.macro_fold(wrap, name, lambda: self.macro_state(name))

    def macro_fold(self, wrap, name, look=None, anchored=True):
        """A part that opens with a click on its name, and stays as it was when the page is built again. look() is the state
        beside the name. Returns the frame to fill."""
        head = tk.Frame(wrap, bg=BG, pady=9)
        head.pack(fill="x", pady=(10, 0))
        head.macro_key = ("fold", name)
        arrow = self.label(head, "", G(9), MUTED, width=2)
        arrow.pack(side="left", padx=(4, 6))
        self.label(head, name, H(13)).pack(side="left")
        if look:
            self.macro_follow(self.label(head, "", B(10), FAINT, anchor="e"), look).pack(side="right", padx=(16, 8))
        line = tk.Frame(wrap, bg=EDGE, height=1)
        line.pack(fill="x")
        box = tk.Frame(wrap, bg=BG)

        def show(on):
            (self.macro_open.add if on else self.macro_open.discard)(name)
            arrow.configure(text=GLYPH["down" if on else "right"])
            box.pack(fill="x", padx=(12, 0), pady=(12, 14), after=line) if on else box.pack_forget()
        show(name in self.macro_open)
        clickable(head, lambda: show(name not in self.macro_open), BG, WAX)
        self.macro_folds[name] = show
        if anchored:
            self.anchor("Macro", name, head)
        return box

    def macro_unfold(self, name):
        """Open a part that is folded in, now or when its tab is built."""
        self.macro_open.add(name)
        if name in self.macro_folds and self.MACRO_PARTS[name] in self.macro_frames:
            self.macro_folds[name](True)

    def macro_help(self, row, text):
        """A small mark behind a setting; what there is to know about it shows when the pointer rests on it."""
        mark = self.label(row, GLYPH["info"], G(11), FAINT)
        mark.pack(side="left", padx=(4, 12))
        mark.macro_help = text
        hint(mark, text)

    def macro_columns(self, parent, needs=860):
        """A main column and a narrow one beside it, or under it where the page is too narrow for both."""
        box = tk.Frame(parent, bg=BG)
        box.pack(fill="x")
        main, side = tk.Frame(box, bg=BG), tk.Frame(box, bg=BG)
        main.grid(row=0, column=0, sticky="new")
        now = {}

        def fit(width):
            wide = width >= needs
            if now.get("wide") != wide:
                now["wide"] = wide
                side.grid(row=0 if wide else 1, column=1 if wide else 0, sticky="new",
                          padx=(44 if wide else 0, 0), pady=(0 if wide else 28, 0))
                box.columnconfigure(0, weight=62, uniform="columns")
                box.columnconfigure(1, weight=38 if wide else 0, uniform="columns" if wide else "")
        fit(needs)
        box.bind("<Configure>", lambda e: fit(e.width))
        return main, side

    def macro_row(self, parent, line=False, pad=6):
        """A row of settings; line: with a thin line above it, for lists."""
        if line:
            tk.Frame(parent, bg=EDGE, height=1).pack(fill="x")
        row = tk.Frame(parent, bg=BG)
        row.macro_form = True
        row.pack(fill="x", pady=pad)
        return row

    def macro_text(self, parent, text, above, fg=MUTED, **pack):
        w = Words(parent, text, B(10), fg)
        w.pack(**{"fill": "x", "pady": (above, 0), **pack})
        return w

    def macro_label(self, parent, text):
        """What a setting is called. The first in a row is as wide as those above and below it."""
        column = hasattr(parent, "macro_form") and not parent.winfo_children()
        self.label(parent, text, B(11), width=21 if column else 0, anchor="w").pack(side="left", padx=(0, 10))

    def macro_choice(self, parent, text, value, values, command, width=16, key=None):
        if text:
            self.macro_label(parent, text)
        box = Choice(parent, by_zone(values), value, command, width, pictures=self.macro_picture, group=zone)
        box.macro_key = key or ("choice", text)
        box.pack(side="left", padx=(0, 24))
        return box

    def macro_number(self, parent, text, value, command, after="", low=0, high=100000, whole=False, var=None,
                     width=6, end=24):
        """A box for a number from low to high. Boxes with the same var always show the same number."""
        var = var or number_var(value)
        if text:
            self.macro_label(parent, text)
        e = Entry(parent, width, "right", textvariable=var)
        e.var, e.macro_key = var, ("number", text)
        e.pack(side="left", padx=(0, 8 if after else end))
        if after:
            self.label(parent, after, B(11)).pack(side="left", padx=(0, end))

        def changed(_=None):
            try:
                n = float(var.get().replace(",", ""))
            except ValueError:
                n = None
            fits = n is not None and n >= low  # nan doesn't
            e.bad(bool(var.get().strip()) and not fits)
            if not fits:
                return
            n = int(min(n, high)) if whole else min(n, high)
            if n != var.kept:
                var.kept = n
                command(n)

        def left(_=None):
            changed()
            var.set(f"{var.kept:g}")  # an empty or impossible number: show the one that counts
            e.bad(False)
        e.bind("<KeyRelease>", changed)
        e.bind("<FocusOut>", left)
        e.bind("<Return>", left)
        return e

    def macro_minutes(self, parent, text, field, after="", end=24):
        """A field's gather time. It can be on the page twice; both boxes are the same number."""
        minutes = read_setup(self.macro, field).minutes
        var = self.macro_minute_vars.setdefault(field, number_var(minutes))
        self.macro_number(parent, text, minutes, lambda v: self.macro_setup_set(field, "minutes", v), after, low=1,
                          var=var, end=end).macro_key = ("minutes", field)

    def macro_switch(self, parent, text, on, command, font=None):
        var = tk.BooleanVar(master=parent, value=on)
        switch = Switch(parent, text, var, lambda: command(var.get()), font=font)
        switch.macro_key = ("switch", text)
        return switch

    def macro_tile(self, cards, text, on, command, picture=None, note="", font=None, pady=10):
        """A switch as a card."""
        var = tk.BooleanVar(master=cards, value=on)
        card = Tile(cards, text, var, lambda: command(var.get()), picture, note, font=font, pady=pady)
        card.macro_key = ("switch", text)
        return card

    def macro_icon(self, name, size=40):
        return lambda parent: self.icon(parent, name, size)

    def macro_stamp(self, field):
        """A field's picture: the sticker of its stamp."""
        return self.macro_icon(f"{field} Stamp")

    def macro_picture(self, value):
        """What a drop-down shows beside a choice: a field's stamp, a planter, a quest giver, a colour; or None."""
        if value in load_fields():
            return self.icons.get(f"{value} Stamp", 24)
        if value in HIVE_SHARES:
            return pollen_cell(self.root, HIVE_SHARES[value])
        if value in PLANTERS or value in macro_settings.STEP_GIVERS:
            return self.icons.get(value.removeprefix("The "), 24)
        return None

    def macro_movers(self, row, name, first, last, move, remove):
        """Up, down and Remove at the end of a row of a list."""
        box = tk.Frame(row, bg=BG)
        box.pack(side="right")
        for glyph, step, off, tip in (("up", -1, first, "Sooner"), ("down", 1, last, "Later")):
            b = Btn(box, GLYPH[glyph], lambda s=step: move(s), "ghost", font=G(9), tip=tip)
            b.macro_key = (glyph, name)
            b.enable(not off)
            b.pack(side="left")
        b = Btn(box, "Remove", remove, "ghost", padx=10)
        b.macro_key = ("remove", name)
        b.pack(side="left")

    # ---- actions

    def macro_toggle_quest(self, title):
        order = self.macro["quests"]
        self.macro_set("quests", [t for t in order if t != title] if title in order else order + [title], True)

    def macro_read_quests(self):
        if self.macro_busy or self.macro_running():
            return
        if stopping.run_is_on():
            self.set_status("The macro runs in another window. Read your quests when it has stopped.")
            return
        self.macro_busy = True
        self.macro_redraw()

        def work():
            try:
                from bss.core.capture import ScreenDriver
                from bss.core.ocr_service import OcrService
                from bss.macro.live import focus_game
                from bss.macro.quests import QuestMenu
                drv = ScreenDriver()
                if not focus_game(drv):
                    raise RuntimeError("Roblox isn't open.")
                with OcrService() as ocr:
                    found = QuestMenu(drv, ocr, time.sleep).read()
                if found is None:
                    raise RuntimeError("The quest menu didn't open.")
                self.events.put(("macro_quests", [(q.title, q.done) for q in found]))
            except Exception as e:
                self.events.put(("macro_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def macro_import(self):
        paths = filedialog.askopenfilenames(parent=self.root, title="Choose gather patterns",
                                            filetypes=[("Natro patterns", "*.ahk")])
        if not paths:
            return
        results = macro_settings.import_patterns(paths)
        for name, why in results:
            hint = macro_settings.suggested_setup(name) if why is None else None
            if hint and hint[0] in load_fields() and messagebox.askyesno(
                    "Use its own setup?", f"{name} comes with a setup for {hint[0]}. Use it there?", parent=self.root):
                self.macro["fields"][hint[0]] = asdict(hint[1])
                self.macro_setup_field = hint[0]
        self.macro_save()
        self.macro_told(results, "")

    def macro_import_natro(self):
        folder = filedialog.askdirectory(parent=self.root, title="Choose your Natro Macro folder")
        if not folder:
            return
        try:
            results, done = macro_settings.import_natro(folder, self.macro)
        except OSError:
            messagebox.showerror("Not a Natro folder", "That folder has no settings/field_config.ini. Choose the "
                                 "folder that holds Natro's patterns and settings folders.", parent=self.root)
            return
        self.macro_save()
        self.macro_told(results, f" and the setups of {counted(len(done), 'field')}")

    def macro_told(self, results, more):
        bad = [f"{n}: {why}" for n, why in results if why]
        self.set_status(f"Imported {counted(len(results) - len(bad), 'pattern')}{more}.")
        if bad:
            messagebox.showwarning("Some patterns weren't imported", "\n".join(bad), parent=self.root)
        self.macro_redraw()

    def macro_running(self):
        return self.macro_process is not None and self.macro_process.poll() is None

    def macro_stopping(self):
        return self.macro_ending is not None and self.macro_ending is self.macro_process and self.macro_running()

    def macro_paused(self):
        return self.macro_running() and not self.macro_stopping() and stopping.is_paused()

    def macro_press(self):
        """The button. A press right after its words changed was meant for the ones before: a double click, or a run
        that ended by itself just as you wanted to stop it."""
        if time.monotonic() - self.macro_turned > 1:
            self.macro_stop() if self.macro_running() else self.macro_start()

    def macro_press_pause(self):
        """The button. A double click pauses it, or lets it go on, and doesn't do both."""
        last, self.macro_pressed_pause = self.macro_pressed_pause, time.monotonic()
        if self.macro_pressed_pause - last > 0.6:
            self.macro_pause()

    def macro_start(self, asked=None):
        """Start a run. Returns whether it did. asked: when that was, if not now."""
        if self.macro_running():
            return False
        asked = asked or time.monotonic()
        if self.scanning or self.macro_busy:
            self.set_status("The game is being read. Start the macro when that is done.")
            return False
        if not self.macro_save():
            return False  # it would run with other switches than the page shows
        signal = stopping.Signal()  # before the run, so that no stop comes too early for it
        if signal.there_before:
            signal.close()
            self.set_status("The macro already runs in another window. " + (
                f"{self.macro['keys']['stop']} stops it." if self.macro_key_works("stop") else "Stop it there first."))
            return False
        pause = stopping.pause_signal()
        self.clicker.off()
        if not self.macro_hotkeys["stop"].ok:  # a run in a terminal may have had it until just now
            self.apply_hotkey(quiet=True, again=True)
        try:
            self.macro_process = subprocess.Popen(
                [sys.executable, "-u", "-m", "bss.macro", "run"], cwd=HERE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                env={**os.environ, stopping.BY_TRACKER: str(os.getpid())},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            signal.close()
            pause.close()
            raise
        self.macro_log = []
        if self.macro_uptime.total is None:  # the page wasn't open yet
            self.macro_read_uptime()
        self.macro_uptime.begin()

        def follow(process):
            for line in process.stdout:
                if "  haste " not in line and process is self.macro_process:
                    self.events.put(("macro_line", line.rstrip()))
            process.wait()
            free = not process.returncode or stopping.let_go()  # it didn't end as it should: it may have left keys down
            pause.close()  # first: see stopping.Ear
            signal.close()
            self.events.put(("macro_end", process))
            while not free and process is self.macro_process:  # until the lock screen, say, is gone
                time.sleep(1)
                free = stopping.let_go()
        self.macro_reader = threading.Thread(target=follow, args=(self.macro_process,), daemon=True)
        self.macro_reader.start()
        cue("start")
        self.set_status("The macro is running.")
        limit, self.macro_began = self.macro["minutes"], time.time()
        self.macro_until = self.macro_began + limit * 60 if limit else None
        self.macro_ran = self.macro_since()
        self.macro_failed = False
        if self.macro_tick_job is None:
            self.macro_uptime_tick()
        self.macro_show_state()
        if self.macro_frames and self.macro_box.winfo_exists():
            self.macro_pick_tab("Log")
        else:
            self.macro_tab = "Log"  # started with the key before the page was ever built
        self.macro_redraw()
        if self.macro_stopped > asked:  # the stop key, while this was on its way
            self.macro_stop()
        return True

    def macro_stop(self):
        """Stop the run that is on, however it was started, and the autoclicker. The stop key calls this from a thread
        of its own, so that it works while the window is busy: nothing here may touch the window."""
        self.macro_stopped = time.monotonic()
        there, clicking, process = stopping.stop_run(), self.clicker.on, self.macro_process
        if there or clicking:
            cue("stop" if there else "off")
        self.clicker.off()
        if self.macro_running() and self.macro_ending is not process:
            self.macro_ending = process
            threading.Thread(target=stopping.see_it_end, args=(process,), daemon=True).start()
        self.events.put(("macro_stopping", None))

    def macro_pause(self):
        """Pause the run that is on, or let it go on. As macro_stop: nothing here may touch the window."""
        if stopping.is_paused():
            self.clicker.off()  # first: from the next moment on the macro holds the button itself
        now = stopping.toggle_pause()
        cue(now or "no")
        self.events.put(("macro_pausing", now))

    def macro_start_key(self, pressed):
        """As the button, but nothing while something else is on, or when the stop key was pressed after it."""
        if self.macro_running() or stopping.run_is_on() or self.scanning or pressed < self.macro_stopped:
            if self.macro_stopping() and pressed > self.macro_stopped:
                cue("no")  # too early: the last run hasn't ended yet
            return
        self.commit()
        if not self.macro_start(pressed):
            cue("no")

    def macro_close(self):
        """The tracker closes, and its run ends first: without somebody who reads what it says it breaks off at its next
        line, up to a minute later."""
        self.macro_closing.set()  # nobody is to ask this tracker for a run any more. The Discord bot goes on without it
        self.clicker.off()
        if self.macro_running():
            self.root.withdraw()
            self.macro_stop()
            stopping.see_it_end(self.macro_process)
            self.macro_reader.join(1)
        if self.macro_asked is not None:
            self.macro_asking.join(1)
        for job in filter(None, (self.macro_bot_start, self.macro_bot_job)):
            self.root.after_cancel(job)
        if self.macro_bot_ended:  # for a change a moment ago: it goes on without the tracker
            try:
                bot.ensure(self.macro)
            except OSError:
                pass
        if self.macro_tick_job is not None:
            self.root.after_cancel(self.macro_tick_job)
            self.macro_tick_job = None
        if self.macro_chart_job is not None:
            self.root.after_cancel(self.macro_chart_job)
            self.macro_chart_job = None

    def macro_why_no_clicks(self):
        if (self.macro_running() or stopping.run_is_on()) and not stopping.is_paused():
            return "the macro is running and holds the button itself"
        if self.macro_busy:
            return "your quests are being read"
        return "a scan is on" if self.scanning else not_over_the_game()

    def macro_no_scan(self):
        """Whether the macro runs, and says so. A scan would scroll in its game, and then pause the run by bringing
        this window in front of it."""
        if not self.macro_running() and not stopping.run_is_on():
            return False
        cue("no")
        self.set_status("The macro is running. Scan when it has stopped.")
        return True

    def macro_click_key(self):
        """The autoclicker's key, on a thread of its own."""
        why = self.clicker.toggle()
        cue("no" if why else "on" if self.clicker.on else "off")
        self.events.put(("macro_clicker", why))

    def macro_click_off(self, why):
        """It went off by itself; from its own thread."""
        cue("off")
        self.events.put(("macro_clicker", why))

    def macro_event(self, kind, value):
        """Called by the app's event loop for macro_* events."""
        if kind == "macro_line":
            self.macro_log.append(value)
            del self.macro_log[:-LOG_LINES]  # a run can last for days
            if self.macro_uptime.heard(value):
                self.macro_show_uptime()
            self.macro_show_log()
            if value.split()[1:2] in (["paused"], ["continued"]):  # it can stay paused, say: a shop is open
                self.macro_show_state()
            return
        if kind == "macro_pausing":
            self.set_status({"pause": "The macro is paused.", "go on": "The macro goes on.",
                             None: "The macro is stopping." if self.macro_stopping() else
                             "There is no macro running to pause."}[value])
            self.macro_show_state()
            return
        if kind == "macro_uptime":
            self.macro_uptime.found(*value)
            self.macro_show_uptime()
            return
        if kind == "macro_chart":
            self.macro_chart_show(value)
            return
        if kind == "macro_key":
            self.macro_start_key(value)
            return
        if kind == "macro_clicker":
            self.macro_click_said = value
            self.set_status(f"The autoclicker is off, because {value}." if value else
                            f"The autoclicker is {'on' if self.clicker.on else 'off'}.")
            self.macro_refresh()
            return
        if kind == "macro_stopping":
            if self.macro_stopping():
                self.set_status("Stopping the macro\u2026")
            self.macro_show_state()
            return
        if kind == "macro_webhook":
            self.macro_hook_busy = False
            self.macro_hook_show(value, LEAF if value.startswith("Sent") else BERRY)
            return
        if kind == "macro_bot":
            said, link = value
            self.macro_bot_busy = False
            self.macro_bot_show(said, LEAF if said.startswith("It works") else BERRY)
            if link:
                webbrowser.open(link)
            return
        if kind == "macro_quests":
            self.macro_quests, self.macro_busy = value, False
            self.set_status(f"Found {counted(len(value), 'quest')}.")
        elif kind == "macro_error":
            self.macro_busy = False
            self.set_status(f"Couldn't read your quests: {value}")
        elif kind == "macro_end":
            if value is not self.macro_process:
                return  # an earlier run's end, told late
            asked = value is self.macro_ending
            self.macro_failed, at = value.returncode != 0 and not asked, time.strftime("%H:%M")
            self.set_status("The macro ended with an error; see its page." if self.macro_failed else
                            "The macro has stopped.")
            self.macro_ran = f"The macro ended with an error at {at}. The last lines say why." if self.macro_failed \
                else f"The macro stopped at {at}." + (" It didn't end by itself, so its program was closed."
                                                      if value.returncode else "")
            self.macro_click_said = ""  # "the macro is running" isn't true any more
            self.macro_uptime.end()
            self.macro_show_uptime()
            self.macro_read_uptime()  # its file says it to the tenth of a minute
            self.macro_chart_look()
            if not asked:
                cue("stop")
            self.macro_show_state()
            self.macro_show_log()
            return
        self.macro_redraw()
