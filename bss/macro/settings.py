"""The macro's own settings: bss_macro_settings.json in the project folder, and your gather patterns.

mode "field" gathers in one field; "quests" works through your quests and uses that field in between.
fields holds a setup per field (pattern, camera turns, sprinkler spot...), usually imported from Natro.
Patterns are .ahk files in bss_patterns/; importing one reads and rehearses it first (see ahk.py).
"""

import json
import math
import re
import shutil
from dataclasses import asdict, dataclass, fields as dataclass_fields
from pathlib import Path

from bss.macro.ahk import SIZES, AhkError, AhkPattern
from bss.macro.patterns import PATTERNS
from bss.paths import HERE

FILE = HERE / "bss_macro_settings.json"
PATTERN_DIR = HERE / "bss_patterns"
NATRO_FIELDS = Path(__file__).resolve().parent.parent / "data" / "natro_fields.json"
SPOTS = ("Center", "Upper Left", "Upper", "Upper Right", "Right", "Lower Right", "Lower", "Lower Left", "Left")
GIVERS = ("Black Bear", "Brown Bear", "Bucko Bee", "Honey Bee", "Polar Bear", "Riley Bee")  # quests without end
MS_TO_TILES = 18 / 4 / 1000  # Natro's sprinkler distances are walking times at movespeed 18

DEFAULTS = {
    "mode": "field",          # field | quests
    "field": "Sunflower",
    "quests": [],             # which quests first: givers ("Brown Bear") or quests ("Riley Bee: Extraction"); [] = all
    "only_listed": False,     # True: leave quests not in the list alone
    "bloom_field": "Sunflower",  # for "any petals" quests; nobody has published spawn rates per field
    "colour_fields": {"red": "Rose", "blue": "Pine Tree", "white": "Pineapple", "any": None},
    "move": "cannon",         # cannon | walk
    "speed": 27.0,
    "hive_slot": None,        # None: the macro finds it
    "minutes": 60,
    "sprinkler_key": "1",
    "fields": {},
    "rotation": [],           # mode field: these fields in turn, each for its own setup's minutes; [] = only "field"
    "quest_minutes": None,    # longest stay in a field for a quest; None: the field's own minutes
    "auto_quests": [],        # givers to walk to when their quest is done: turn it in and take the next one
    "dispensers": {"blueberry": False, "strawberry": False, "glue": False, "ant_pass": False},
                              # collect when ready; glue also uses up one Gumdrop from the inventory
    "ant_quests": False,      # quests that need ants: use an Ant Pass for the Ant Challenge
    "hive_bees": 25,          # Natro has a shorter way to some places with more than 25 bees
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


def load(path=None):
    """The saved settings over the defaults; a damaged file gives the defaults."""
    s = json.loads(json.dumps(DEFAULTS))
    try:
        saved = json.loads(Path(path or FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return s
    if isinstance(saved, dict):
        for k, v in saved.items():
            if k not in s or not _fits(v, DEFAULTS[k], k):
                continue
            if k == "colour_fields":
                s[k].update({c: f for c, f in v.items() if f is None or isinstance(f, str)})
            elif k == "dispensers":
                s[k].update({d: on for d, on in v.items() if d in s[k] and isinstance(on, bool)})
            else:
                s[k] = v
    for k in ("quests", "rotation", "auto_quests"):
        s[k] = [x for x in s[k] if isinstance(x, str)]
    s["sprinkler_key"] = safe_sprinkler_key(s["sprinkler_key"])
    return s


def _fits(value, default, key):
    if key == "quest_minutes":
        return value is None or isinstance(value, (int, float)) and not isinstance(value, bool)
    if key in ("hive_slot", "sprinkler_key"):
        return value is None or isinstance(value, int if key == "hive_slot" else str)
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(value, bool) and isinstance(default, bool)
    return isinstance(value, (int, float) if isinstance(default, (int, float)) else type(default))


def safe_sprinkler_key(key):
    """Slot 1 or none: the other hotbar slots hold items, and pressing one uses it up."""
    return None if key is None or str(key).lower() == "off" else "1"


def save(settings, path=None):
    path = Path(path or FILE)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    tmp.replace(path)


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


# Natro's full sprinkler distance is about half way from a field's middle to its edge: times 1.95 it gives
# the two fields measured by walking (Sunflower 22 x 34, Dandelion 17 x 40 tiles) to within 2 tiles.
EDGE = 1.95
MARGIN = 1.5  # tiles to stay clear of the edge


def fitted_spot(field, setup, pattern, centred=8.0):
    """sprinkler_walk moved toward the field's middle, just so far that a round of the pattern (which goes
    round the spot, see GatherTask.natro_start) stays inside the field. Patterns that need a wall (their
    middle is further than `centred` from their start) keep the setup's own spot."""
    right, fwd = sprinkler_walk(field, setup)
    r = pattern.rehearse(size=setup.size, reps=setup.reps, invert_fb=setup.invert_fb, invert_lr=setup.invert_lr)
    mx, my = r.middle
    if math.hypot(mx, my) > centred:
        return right, fwd
    # the round's corners round its middle, turned from the view it is run in to the view on arrival
    a = math.radians(45 * setup.turns)
    corners = [(x * math.cos(a) + y * math.sin(a), y * math.cos(a) - x * math.sin(a))
               for x in (r.box[0] - mx, r.box[2] - mx) for y in (r.box[1] - my, r.box[3] - my)]
    _turn, length, width = natro_field(field)

    def fit(at, low, high, half):
        lo, hi = -half + MARGIN - low, half - MARGIN - high
        return min(hi, max(lo, at)) if lo <= hi else (lo + hi) / 2
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    return fit(right, min(xs), max(xs), width * EDGE), fit(fwd, min(ys), max(ys), length * EDGE)


def leave_from(field, setup, spot):
    """The setup's own sprinkler spot seen from `spot` (fitted_spot's), both on Natro's arrival view, turned
    into the view the pattern runs in."""
    x, y = (a - b for a, b in zip(sprinkler_walk(field, setup), spot))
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
