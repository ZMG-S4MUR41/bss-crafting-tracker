"""The macro's own settings: bss_macro_settings.json in the project folder, and your gather patterns.

mode "field" gathers in one field; "quests" works through your quests and uses that field in between; "fruit" gathers
where the chosen fruits drop (fruit.py).
fields holds a setup per field (pattern, camera turns, sprinkler spot...), usually imported from Natro.
Patterns are .ahk files in bss_patterns/; importing one reads and rehearses it first (see ahk.py).
"""

import json
import math
import os
import re
import shutil
from dataclasses import asdict, dataclass, fields as dataclass_fields
from pathlib import Path

from bss.core.hotkey import VK_KEYS
from bss.macro import fruit
from bss.macro.ahk import SIZES, AhkError, AhkPattern
from bss.macro.leash import MARGIN, fit
from bss.macro.outline import field_size
from bss.macro.patterns import PATTERNS
from bss.macro.sprinkler_types import NAMES as SPRINKLERS
from bss.paths import HERE

FILE = HERE / "bss_macro_settings.json"
PATTERN_DIR = HERE / "bss_patterns"
NATRO_FIELDS = Path(__file__).resolve().parent.parent / "data" / "natro_fields.json"
SPOTS = ("Center", "Upper Left", "Upper", "Upper Right", "Right", "Lower Right", "Lower", "Lower Left", "Left")
BEESMAS = ("stockings", "wreath", "feast", "gingerbread", "snow_machine", "candles", "samovar", "lid_art",
           "gummy_beacon")  # the machines of the event that ask for nothing
MEMORY_GAMES = ("normal", "mega", "night", "extreme", "winter")  # the Memory Match machines, see memory.py
MEMORY_FILE = NATRO_FIELDS.with_name("memory_match.json")
GIVERS = ("Black Bear", "Brown Bear", "Bucko Bee", "Honey Bee", "Polar Bear", "Riley Bee")  # quests without end
QUEST_ORDERS = ("tasks", "list")
STEP_GIVERS = (*GIVERS, "Beesmas", "Every giver")                              # for quest_steps
STEP_KINDS = ("pollen", "mobs", "petals", "tokens", "ants", "everything")
HIVES = ("blue", "red", "white", "mixed")  # the colour most of its bees have
CLICK_MS = (20, 10000)
SPARE_KEYS = ("F6", "F7", "F10", "F5", "Insert", "Home", "Pause")
MS_TO_TILES = 18 / 4 / 1000  # Natro's sprinkler distances are walking times at movespeed 18

DEFAULTS = {
    "mode": "field",          # field | quests | fruit
    "fruits": ["blueberry"],  # mode fruit: which ones (fruit.FRUITS), each in its best field, see fruit.py
    "field": "Sunflower",
    "quest_order": "tasks",   # tasks: mobs that are back, then the quest with the least work left, pollen before the rest
                              # (easiest.in_turn; until 2026-12-29 "easiest" was one of its own); list: by "quests"
    "quests": [],             # which quests first: givers ("Brown Bear") or quests ("Riley Bee: Extraction"); [] = all
    "quest_steps": [],        # [giver, kind] (STEP_GIVERS, STEP_KINDS), in turn: what they ask for comes before all else,
                              # as Bucko Bee's pollen, then Polar Bear's pollen. The rest follows by quest_order
    "only_listed": False,     # True: leave quests not in the list alone, but for those of auto_quests' givers
    "bloom_field": "Sunflower",  # for "any petals" quests; nobody has published spawn rates per field
    "colour_fields": {"red": "Rose", "blue": "Pine Tree", "white": "Pineapple", "any": None},
    "move": "cannon",         # cannon | walk
    "speed": 27.0,
    "hive_slot": None,        # None: the macro finds it
    "private_server": "",     # the link of a private server, joined whenever the game has to be opened; "": a public one.
                              # A secret, whoever has it can join: never print it (rejoin.server_link)
    "minutes": None,          # the run ends by itself after that long; None: it goes on until the player stops it
    "keys": {"start": "F6", "stop": "F7", "clicker": "F10", "pause": "Pause"},  # not F1 to F4, which Natro uses.
                              # Added later, so last: own_keys() leaves the others theirs
    "click_ms": 100,          # the autoclicker: from one click to the next
    "sprinkler_key": "1",
    "sprinkler_type": "supreme",  # none | basic | silver | golden | diamond | supreme, see sprinkler_types.py
    "sprinkler_middle": True,  # in the middle of the field, with every pattern going round it; False: where each
                              # field's setup says
    "overhead": True,         # while it gathers the camera looks straight down on the field; False: it stays level
    "tokens": {"on": True, "hive": "blue", "buffs": True, "coconuts": True},
                              # walk to tokens first, the best ones for a hive of that colour or for the quest, then
                              # back to the pattern. They are only seen from above: overhead has to be on.
                              # buffs: which are the best also depends on the buffs that are on (course.py, CHANGES)
                              # coconuts: stand under falling ones in time (coconuts.py)
    "full_bag": True,         # make honey at the hive only with a full backpack (tasks.FULL_BAG), the balloon's too; until
                              # then it stays out. False: after every stay, and when a field's until_pct is reached
    "balloon": True,          # at the hive also convert the hive's balloon to the end: that gives the Balloon Blessing
    "fields": {},
    "rotation": [],           # mode field: these fields in turn, each for its own setup's minutes; [] = only "field"
    "quest_minutes": None,    # longest stay in a field for a quest; None: the field's own minutes
    "auto_quests": [],        # givers to walk to when their quest is done: turn it in and take the next one
    "pin_quests": True,       # pin the quests it works on to the screen and read them there; nothing is ever unpinned.
                              # False: it opens the quest menu each time
    "dispensers": {"blueberry": False, "strawberry": False, "glue": False, "ant_pass": False, "wealth_clock": False},
                              # collect when ready; glue also uses up one Gumdrop from the inventory
    "beesmas": {"quests": False, **dict.fromkeys(BEESMAS, False)},
                              # quests: work on the event's quests too; the machines: collect when ready
    "planters": {             # placed near the sprinkler and collected when they are grown, see planters.py
        "on": False, "collect": True, "gather_minutes": 1.5,  # so long it gathers for what a planter dropped
        # Up to three stand at once. leave: that one is the player's own, never collected and never placed
        "slots": [{"planter": "", "field": "", "leave": False} for _ in range(3)]},
    # Play these when they are ready. Each costs honey or snowflakes (memory_match.json), so all are off; what is on the
    # blacklist (its ids) is never matched on purpose
    "memory_match": {"games": dict.fromkeys(MEMORY_GAMES, False), "blacklist": []},
    "ant_quests": False,      # quests that need ants: use an Ant Pass for the Ant Challenge
    "feed_berries": False,  # quests of Bucko Bee and Riley Bee that ask for it: feed the bees as many berries as are missing
    "replace_snail_amulet": False,  # the Stump Snail is beaten and a new Shell Amulet offered: take it, for good. False:
                              # the old one is kept
    "hive_bees": 25,          # Natro has a shorter way to some places with more than 25 bees
    "vicious": {              # hunt the Vicious Bee at night, see vicious.py
        "on": False, "every_minutes": 60, "during_quests": False,  # both don't count while a quest asks for it
        "fields": {"Clover": True, "Spider": True, "Cactus": True, "Rose": True, "Mountain Top": True, "Pepper": True}},
    "webhook": {              # messages to a Discord channel, see webhook.py. url is a secret: never print it
        "on": False, "url": "", "every_minutes": 30, "ping_id": "", "pictures": False,
        "chart": True,        # a picture of the honey hour by hour with each honey report
        "groups": {"run": True, "honey": True, "quests": True, "fields": False, "collected": False,
                   "problems": True}},
    "bot": {"on": False, "token": "", "user_id": ""},  # commands from Discord, see bot.py. token is a secret as the
                              # webhook's url is; user_id: who may use them, "" the bot's owner
}


@dataclass
class FieldSetup:
    """How to gather in one field. turns: camera presses to the right from the way Natro arrives."""

    pattern: str = "snake"
    size: str = "M"
    reps: int = 3
    invert_fb: bool = False
    invert_lr: bool = False
    turns: int = 0
    sprinkler: str = "Center"
    distance: int = 0
    minutes: float = 15
    until_pct: float = 95

    @classmethod
    def from_dict(cls, d):
        known = {f.name: f.type for f in dataclass_fields(cls)}
        out = cls(**{k: v for k, v in d.items() if k in known and v is not None})
        if out.size not in SIZES:
            raise ValueError(f"unknown size {out.size!r}")
        if out.sprinkler not in SPOTS:
            raise ValueError(f"unknown sprinkler spot {out.sprinkler!r}")
        for f in dataclass_fields(cls):  # a damaged file: "minutes": "x"
            v, plain = getattr(out, f.name), f.default
            if isinstance(v, bool) != isinstance(plain, bool) or not isinstance(
                    v, (int, float) if isinstance(plain, (int, float)) else str):
                raise ValueError(f"{f.name} can't be {v!r}")
        return out


def backup_of(path):
    """The second copy that save() keeps beside the file."""
    return Path(path).with_suffix(".backup.json")


def _read(path):
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return saved if isinstance(saved, dict) else None


def load(path=None):
    """The saved settings over the defaults. When the file is damaged or gone, its second copy counts: the Discord
    address and all the choices would have to be made again. Without either, the defaults."""
    s = json.loads(json.dumps(DEFAULTS))
    path = Path(path or FILE)
    saved = _read(path)
    if saved is None:
        saved = _read(backup_of(path))
    if saved is not None:
        if "feed_blueberries" in saved:  # its name up to 2027-01-01, when it was only for Bucko Bee
            saved.setdefault("feed_berries", saved["feed_blueberries"])
        for k, v in saved.items():
            if k not in s or not _fits(v, DEFAULTS[k], k):
                continue
            if k == "colour_fields":
                s[k].update({c: f for c, f in v.items() if f is None or isinstance(f, str)})
            elif k in ("dispensers", "beesmas"):
                s[k].update({d: on for d, on in v.items() if d in s[k] and isinstance(on, bool)})
            elif k == "memory_match":
                games, blacklist = v.get("games"), v.get("blacklist")
                s[k]["games"].update({g: on for g, on in games.items() if g in s[k]["games"] and isinstance(on, bool)}
                                     if isinstance(games, dict) else {})
                s[k]["blacklist"] = [i for i in memory_items() if isinstance(blacklist, list) and i in blacklist]
            elif k == "vicious":
                fields = v.pop("fields", None)
                s[k].update({name: x for name, x in v.items() if name in s[k] and _fits(x, s[k][name], name)})
                if isinstance(fields, dict):
                    s[k]["fields"].update({f: on for f, on in fields.items()
                                           if f in s[k]["fields"] and isinstance(on, bool)})
            elif k == "planters":
                slots = v.pop("slots", None)
                s[k].update({name: x for name, x in v.items() if name in s[k] and _fits(x, s[k][name], name)})
                for mine, slot in zip(s[k]["slots"], slots if isinstance(slots, list) else ()):
                    if isinstance(slot, dict):
                        mine.update({n: x for n, x in slot.items() if n in mine and _fits(x, mine[n], n)})
            elif k in ("bot", "tokens"):
                s[k].update({name: x for name, x in v.items() if name in s[k] and _fits(x, s[k][name], name)})
            elif k == "webhook":
                groups = v.pop("groups", None)
                s[k].update({name: x for name, x in v.items() if name in s[k] and _fits(x, s[k][name], name)})
                if isinstance(groups, dict):
                    s[k]["groups"].update({g: on for g, on in groups.items()
                                           if g in s[k]["groups"] and isinstance(on, bool)})
            else:
                s[k] = v
    for k in ("quests", "rotation", "auto_quests", "fruits"):
        s[k] = [x for x in s[k] if isinstance(x, str)]
    s["fruits"] = fruit.chosen(s["fruits"])
    s["quest_steps"] = own_steps(s["quest_steps"])
    s["sprinkler_key"] = safe_sprinkler_key(s["sprinkler_key"])
    s["keys"] = own_keys(s["keys"])
    return s


def memory_items():
    """The ids of all that a Memory Match can give, for its blacklist."""
    return list(json.loads(MEMORY_FILE.read_text(encoding="utf-8"))["items"])


def _fits(value, default, key):
    if key == "minutes":
        return value is None or isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < math.inf
    if key == "quest_minutes":
        return value is None or isinstance(value, (int, float)) and not isinstance(value, bool)
    if key in ("hive_slot", "sprinkler_key"):
        return value is None or isinstance(value, int if key == "hive_slot" else str)
    if key == "quest_order":
        return value in QUEST_ORDERS
    if key == "hive":
        return value in HIVES
    if key == "sprinkler_type":
        return isinstance(value, str) and value in SPRINKLERS
    if key == "click_ms":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and CLICK_MS[0] <= value <= CLICK_MS[1]
    if key == "gather_minutes":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 30
    if key == "every_minutes":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 5 <= value <= 1440
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(value, bool) and isinstance(default, bool)
    return isinstance(value, (int, float) if isinstance(default, (int, float)) else type(default))


def own_steps(steps):
    """quest_steps without what isn't one and without what is there twice."""
    out = []
    for x in steps:
        if isinstance(x, (list, tuple)) and len(x) == 2 and x[0] in STEP_GIVERS and x[1] in STEP_KINDS \
                and list(x) not in out:
            out.append(list(x))
    return out


def own_keys(keys, scan=None):
    """The macro's keys with every key used once. What isn't a key, or is the scan key or another one's, is replaced by
    the one it has by default or else a free one."""
    out = {}
    for name in DEFAULTS["keys"]:
        if isinstance(keys.get(name), str) and keys[name] in VK_KEYS and keys[name] not in (scan, *out.values()):
            out[name] = keys[name]
    for name, usual in DEFAULTS["keys"].items():
        if name not in out:
            out[name] = next(k for k in (usual, *SPARE_KEYS) if k not in (scan, *out.values()))
    return {name: out[name] for name in DEFAULTS["keys"]}


def safe_sprinkler_key(key):
    """Slot 1 or none: the other hotbar slots hold items, and pressing one uses it up."""
    return None if key is None or str(key).lower() == "off" else "1"


def sprinkler_of(settings):
    """(the key that places it or None, its type). Either of the two settings can say that there is none."""
    key, kind = settings.get("sprinkler_key"), settings.get("sprinkler_type", DEFAULTS["sprinkler_type"])
    return (None, "none") if key != "1" or kind == "none" else (key, kind)


def save(settings, path=None):
    path = Path(path or FILE)
    text = json.dumps(settings, indent=2)
    _put(path, text)
    try:
        _put(backup_of(path), text)
    except OSError:  # the settings themselves are saved
        pass


def _put(path, text):
    tmp = path.with_suffix(".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())  # else a power cut can leave the new name on an empty file
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)  # it holds the webhook address and the bot's token
        raise


def natro_field(name):
    """(camera presses right from our way of facing to Natro's on arrival, tiles to the front edge spot,
    tiles to the side spot) for a sprinkler distance of 10."""
    d = json.loads(NATRO_FIELDS.read_text(encoding="utf-8"))["fields"][name]
    return d["heading"] // 45, d["length_ms"] * MS_TO_TILES, d["width_ms"] * MS_TO_TILES


def sprinkler_walk(field, setup):
    """(tiles right, tiles forward) from where the path ends to the sprinkler spot, in Natro's view."""
    _turn, length, width = natro_field(field)
    k = setup.distance / 10
    spot = setup.sprinkler
    fwd = length * k * (("Upper" in spot) - ("Lower" in spot))
    right = width * k * (("Right" in spot) - ("Left" in spot))
    return right, fwd


def field_half(field):
    """(half the field's width, half its length) in tiles, on Natro's arrival view."""
    half = json.loads(NATRO_FIELDS.read_text(encoding="utf-8"))["fields"][field].get("half")
    return tuple(half or (n / 2 for n in field_size(field)))


def field_middle(field):
    """The field's middle in tiles (right, ahead) from where the path ends, on Natro's arrival view."""
    return tuple(json.loads(NATRO_FIELDS.read_text(encoding="utf-8"))["fields"][field]["middle"])


def fitted_spot(field, setup, pattern, centred=8.0):
    """sprinkler_walk moved toward the field's middle, just so far that a round of the pattern (which goes
    round the spot, see GatherTask.natro_start) stays inside the field. Patterns that need a wall (their
    middle is further than `centred` from their start) keep the setup's own spot, unless it lies beside the field:
    in front of Pumpkin stands Cactus, and the sprinkler went there."""
    right, fwd = sprinkler_walk(field, setup)
    r = pattern.rehearse(size=setup.size, reps=setup.reps, invert_fb=setup.invert_fb, invert_lr=setup.invert_lr)
    (x, y), (mx, my) = field_half(field), field_middle(field)
    edges = mx - x, my - y, mx + x, my + y
    if math.hypot(*r.middle) > centred:  # only the spot itself has to be in the field
        return fit((right, fwd), (0, 0, 0, 0), (0, 0), 0, edges)
    return fit((right, fwd), r.box, r.middle, setup.turns, edges)


def leave_from(field, setup, spot):
    """The setup's own sprinkler spot seen from `spot` (where the sprinkler goes), both on Natro's arrival view,
    turned into the view the pattern runs in."""
    own = zip(sprinkler_walk(field, setup), field_middle(field), field_half(field))
    x, y = (min(m + h, max(m - h, v)) - s for (v, m, h), s in zip(own, spot))  # never off the field
    a = math.radians(45 * setup.turns)
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def setup_for(settings, field):
    """The field's setup, or None when it has none (the built-in pattern in the middle is used)."""
    d = (settings.get("fields") or {}).get(field)
    try:
        return FieldSetup.from_dict(d) if isinstance(d, dict) and d else None
    except (ValueError, TypeError):
        return None  # a damaged entry: as if there were none


# -- patterns

def pattern_names(folder=None):
    folder = Path(folder or PATTERN_DIR)
    return sorted(PATTERNS) + sorted((p.stem for p in folder.glob("*.ahk")), key=str.lower)


def load_pattern(name, folder=None):
    """An imported pattern by name (any case), or None if the name is one of the built-in ones."""
    if name in PATTERNS:
        return None
    for p in Path(folder or PATTERN_DIR).glob("*.ahk"):
        if p.stem.lower() == name.lower():
            return AhkPattern(p.read_text(encoding="utf-8-sig"), p.stem)
    raise ValueError(f"no pattern called {name!r}; import it first")


def import_patterns(paths, folder=None):
    """Copy .ahk files (or every one in a folder) into bss_patterns/ after a rehearsal.
    Returns [(name, None or why it was refused)]."""
    folder = Path(folder or PATTERN_DIR)
    files = []
    for p in map(Path, paths):
        files += sorted(p.glob("*.ahk")) if p.is_dir() else [p]
    out = []
    for f in files:
        try:
            if f.suffix.lower() != ".ahk":
                raise AhkError("not an .ahk file")
            if f.stem in PATTERNS:
                raise AhkError("a built-in pattern has that name; rename the file")
            pattern = AhkPattern(f.read_text(encoding="utf-8-sig"), f.stem)
            for size in ("S", "XL"):
                pattern.rehearse(size=size, reps=2)
        except (AhkError, OSError, UnicodeDecodeError, RecursionError, TypeError, ValueError, IndexError, OverflowError) as e:
            out.append((f.stem, str(e) or type(e).__name__))
            continue
        folder.mkdir(exist_ok=True)
        if f.resolve() != (folder / f.name).resolve():
            shutil.copyfile(f, folder / f.name)
        out.append((f.stem, None))
    return out


def suggested_setup(name, folder=None):
    """(field, FieldSetup) from a pattern's own "@Settings {...}" line, or None."""
    text = (Path(folder or PATTERN_DIR) / f"{name}.ahk").read_text(encoding="utf-8-sig")
    m = re.search(r"@Settings\s*(\{.*\})", text)
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
        return d["Name"], FieldSetup(
            pattern=name, size=d.get("PatternSize", "M"), reps=int(d.get("PatternReps", 1)),
            invert_fb=bool(d.get("PatternInvertFB")), invert_lr=bool(d.get("PatternInvertLR")),
            turns=_turns(d.get("RotateDirection"), d.get("RotateTimes", 0)), sprinkler=d.get("SprinklerLoc", "Center"),
            distance=int(d.get("SprinklerDist", 0)), minutes=float(d.get("UntilMins", 15)),
            until_pct=float(d.get("UntilPack", 95)))
    except (ValueError, KeyError, TypeError):
        return None


def _turns(way, times):
    return {"right": 1, "left": -1}.get(str(way).lower(), 0) * int(times)


def import_natro(root, settings, folder=None):
    """Take over a Natro folder: every pattern, and each field's setup from settings/field_config.ini.
    Reads only those two places. Returns (pattern results, fields set up)."""
    root = Path(root)
    results = import_patterns([root / "patterns"], folder)
    names = {n.lower(): n for n in pattern_names(folder)}
    text = (root / "settings" / "field_config.ini").read_bytes()
    text = text.decode("utf-16" if text[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace").replace("\0", "")
    known = json.loads(NATRO_FIELDS.read_text(encoding="utf-8"))["fields"]
    done, field, block = [], None, {}

    def finish():
        if field not in known or block.get("pattern", "").lower() not in names:
            return
        spot = block.get("sprinkler", "Center").title()
        settings["fields"][field] = asdict(FieldSetup(
            pattern=names[block["pattern"].lower()], size=block.get("size", "M"), reps=int(block.get("width", 1)),
            invert_fb=block.get("invertfb") == "1", invert_lr=block.get("invertlr") == "1",
            turns=_turns(block.get("camera"), block.get("turns", 0)), sprinkler=spot if spot in SPOTS else "Center",
            distance=int(block.get("distance", 0)), minutes=float(block.get("gathertime", 15)),
            until_pct=float(block.get("percent", 95))))
        done.append(field)
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            finish()
            field, block = line.strip("[]").title(), {}
        elif "=" in line:
            k, v = line.split("=", 1)
            block[k.strip().lower()] = v.strip()
    finish()
    # The fields picked in Natro's window win over the per-field defaults: they are what really ran
    try:
        text = (root / "settings" / "nm_config.ini").read_bytes()
    except OSError:
        return results, done
    text = text.decode("utf-16" if text[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace").replace("\0", "")
    active = dict(re.findall(r"(?m)^(Field(?:Name|Pattern|PatternSize|PatternReps|PatternInvertFB|PatternInvertLR|"
                             r"RotateDirection|RotateTimes|SprinklerLoc|SprinklerDist|UntilMins|UntilPack)[123])=([^\r\n]*)", text))  # nothing else in that file is looked at
    bees = re.search(r"(?m)^HiveBees=(\d+)", text)
    if bees:
        settings["hive_bees"] = int(bees[1])
    for n in "321":
        get = lambda key, default="0": active.get(f"Field{key}{n}", default)  # noqa: E731
        field, block = get("Name", "").title(), {
            "pattern": get("Pattern", ""), "size": get("PatternSize", "M"), "width": get("PatternReps", "1"),
            "invertfb": get("PatternInvertFB"), "invertlr": get("PatternInvertLR"), "camera": get("RotateDirection"),
            "turns": get("RotateTimes"), "sprinkler": get("SprinklerLoc", "Center"), "distance": get("SprinklerDist"),
            "gathertime": get("UntilMins", "15"), "percent": get("UntilPack", "95")}
        finish()
    return results, sorted(set(done))
