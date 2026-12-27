"""Convert Natro Macro's paths (third_party/natro/paths/*.ahk, GPL-3.0) into route files.

    python tools/natro_convert.py            writes to bss/data/routes/natro/: {gtf,wf}_<field>.json,
                                             gtq_<giver>, gtc_<dispenser> and gtb_<booster>.json,
                                             <name>_cannon.json where Natro has a way for "Cannon", and
                                             <name>_after.json for what it walks there after pressing E

Natro's paths are AutoHotkey: nm_Walk(tiles, key[, key]) moves, camera turns with RotLeft/RotRight,
and a few raw key sequences (a jump part way through a walk). A Natro tile is 4 studs, the same as
ours. Natro starts each trip with the camera facing the hives; ours faces away from them and never
turns. So each move is worked out as a compass direction from Natro's camera heading at that point
and written as our w/a/s/d (w = away from the hives, a = toward the cannon end).

Choices made where a path branches:
  if (MoveMethod = "Cannon")  -> the walking branch for gtf_<field>; the cannon branch for
                                 gtf_<field>_cannon (nm_gotoCannon -> our natro_cannon route, then
                                 E only on a confirmed "Fire the Red Cannon" prompt and Natro's own
                                 millisecond timings for the flight)
  if (HiveBees < 12 / < 25)   -> the walking branch (bee gates only set a minimum, so it's open)
  if (HiveBees > 25)           -> both: the else branch as <name>, the other as <name>_short
  switch HiveSlot              -> what comes before it, up against the hives, then our own to_pad: along the row
                                 until the own pad's prompt shows (see home_end); hive_from_ramp if it doesn't
  nm_gotoramp()                -> our natro_ramp route (Natro's own numbers)
  E on a portal                -> an interact step that presses E only if the portal's prompt is read, and before
                                 it a look for that prompt, tile by tile: the shop's begins right beside it
  send "{FwdKey down}"         -> nothing: the variable's name inside the quotes is no key, and AutoHotkey
                                 skips names it doesn't know (a slip in gtc-blueberrydis.ahk)

Every walk-from-field path ends with one of those two: along the hive row to your pad and on until
"Make Honey" shows (no reset). The other paths (quest givers, dispensers, boosters) only go one way.

All are converted "tight", except the cannon ways to the fields, whose flights stay exactly as they were
measured: a walk that starts in the air right after a jump joins the jump's keys step (a walk step first
looks at the screen for Haste, which takes a moment; on the way to Pepper the character was falling again
by then and now and then missed the ledge: 2026-12-23), and in one Send the taps go last (ours take 30 ms,
Natro's none, and a key let go in that Send shouldn't wait for them).

The Beesmas machines drop their tokens on the ground. Natro's walk over them is not in a path file but in its main
script (AFTER, below), and goes on from the camera heading the way there ended with.

ant_to_challenge, ant_stand and glue_inside in the same folder are written by hand, from nm_Ant and
nm_GlueDis in Natro's submacros/natro_macro.ahk; this script doesn't touch them.

The way to the Night Memory Match has a function of its own, Jump([tiles, keys], ...): Space for 100 ms, the walks in
the air, and then a wait until 1.4 s after it began. How long the walks take depends on the player, so here the wait
after them is the one of a fast player (AIR_SPEED): it can only be too long, and then the character stands a moment.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "third_party" / "natro" / "paths"
OUT = ROOT / "bss" / "data" / "routes" / "natro"
COMMIT = "094f9c7b97e27f05e23f04beebecb7396bff5fd9"

FIELDS = {"bamboo": "bamboo", "blueflower": "blue_flower", "cactus": "cactus", "clover": "clover",
          "coconut": "coconut", "dandelion": "dandelion", "mountaintop": "mountain_top",
          "mushroom": "mushroom", "pepper": "pepper", "pineapple": "pineapple",
          "pinetree": "pine_tree", "pumpkin": "pumpkin", "rose": "rose", "spider": "spider",
          "strawberry": "strawberry", "stump": "stump", "sunflower": "sunflower"}

# the other paths: Natro's file -> (our route, where it ends)
OTHERS = {"gtq-black": ("gtq_black", "quest_giver"), "gtq-brown": ("gtq_brown", "quest_giver"),
          "gtq-bucko": ("gtq_bucko", "quest_giver"), "gtq-honey": ("gtq_honey", "quest_giver"),
          "gtq-polar": ("gtq_polar", "quest_giver"), "gtq-riley": ("gtq_riley", "quest_giver"),
          "gtc-antpass": ("gtc_ant_pass", "dispenser"), "gtc-gluedis": ("gtc_glue", "dispenser"),
          "gtc-blueberrydis": ("gtc_blueberry", "dispenser"),
          "gtc-strawberrydis": ("gtc_strawberry", "dispenser"),
          "gtc-clock": ("gtc_clock", "dispenser"),
          "gtc-stockings": ("gtc_stockings", "beesmas"), "gtc-feast": ("gtc_feast", "beesmas"),
          "gtc-gingerbread": ("gtc_gingerbread", "beesmas"), "gtc-snowmachine": ("gtc_snow_machine", "beesmas"),
          "gtc-candles": ("gtc_candles", "beesmas"), "gtc-samovar": ("gtc_samovar", "beesmas"),
          "gtc-lidart": ("gtc_lid_art", "beesmas"), "gtc-gummybeacon": ("gtc_gummy_beacon", "beesmas"),
          "gtc-wreath": ("gtc_wreath", "beesmas"),
          "gtc-normalmm": ("gtc_normal_mm", "memory_match"), "gtc-megamm": ("gtc_mega_mm", "memory_match"),
          "gtc-extrememm": ("gtc_extreme_mm", "memory_match"), "gtc-nightmm": ("gtc_night_mm", "memory_match"),
          "gtc-wintermm": ("gtc_winter_mm", "memory_match"),
          "gtb-blue": ("gtb_blue", "booster"), "gtb-red": ("gtb_red", "booster"),
          "gtb-mountain": ("gtb_mountain", "booster")}

# What Natro walks after pressing E, from submacros/natro_macro.ahk: nm_Stockings, nm_Feast, nm_Candles, nm_Samovar,
# nm_LidArt, nm_Wreath, and for the Snow Machine the walk down to Dandelion in nm_Honeystorm(1) and over the field there.
# route -> (the path it goes on from, the statements, what is different here). It has none for the other two.
ZIGZAG = """
Loop %d {
nm_Walk(%s, BackKey)
nm_Walk(%s, LeftKey)
nm_Walk(%s, FwdKey)
nm_Walk(%s, LeftKey)
}
nm_Walk(%s, BackKey)"""
JUMP = 'send "{space down}"\nHyperSleep(500)\nsend "{space up}"\n'
AFTER = {
    "gtc_stockings_after": ("gtc-stockings", f"""Sleep 500
nm_Walk(8, FwdKey)
nm_Walk(2.5, BackKey)
nm_Walk(3, RightKey)
{JUMP}nm_Walk(3, RightKey)
Sleep 200
nm_Walk(9, LeftKey)
{JUMP}nm_Walk(3, LeftKey)
Sleep 200
nm_Walk(6, RightKey)""", " Natro waits 600 ms less the walk's own time after each jump; here 200."),
    "gtc_feast_after": ("gtc-feast", """Sleep 3000
send "{" RotLeft "}"
nm_Walk(3, FwdKey, RightKey)
nm_Walk(1, RightKey)""" + ZIGZAG % (2, 5, 1.5, 5, 1.5, 5), ""),
    "gtc_candles_after": ("gtc-candles", """Sleep 4000
nm_Walk(4, FwdKey)
nm_Walk(6, RightKey)
nm_Walk(10, LeftKey)""", ""),
    "gtc_samovar_after": ("gtc-samovar", """Sleep 5000
nm_Walk(4, FwdKey, RightKey)
nm_Walk(1, RightKey)""" + ZIGZAG % (3, 6, 1.25, 6, 1.25, 6), ""),
    "gtc_lid_art_after": ("gtc-lidart", """Sleep 5000
nm_Walk(3, FwdKey, RightKey)""" + ZIGZAG % (2, 4.5, 1.25, 4.5, 1.25, 4.5), ""),
    "gtc_snow_machine_after": ("gtc-snowmachine", """nm_Walk(18, LeftKey)
nm_Walk(7, RightKey)
nm_Walk(11, FwdKey)
nm_Walk(2, LeftKey)
nm_Walk(11, FwdKey)
Loop 3 {
nm_Walk(20, LeftKey)
nm_Walk(3, FwdKey)
nm_Walk(20, RightKey)
nm_Walk(3, FwdKey)
}
nm_Walk(1.5, FwdKey)
Loop 2 {
nm_Walk(20, LeftKey)
nm_Walk(3, BackKey)
nm_Walk(20, RightKey)
nm_Walk(3, BackKey)
}""", " Natro stops this walk after 35 s; it ends after about as long here."),
    "gtc_wreath_after": ("gtc-wreath", """Sleep 4000
nm_Walk(1, BackKey)
nm_Walk(4.5, BackKey, LeftKey)
nm_Walk(1, LeftKey)
Loop 3 {
nm_Walk(6, FwdKey)
nm_Walk(1.25, RightKey)
nm_Walk(6, BackKey)
nm_Walk(1.25, RightKey)
}
nm_Walk(6, FwdKey)""", ""),
}

# Natro key -> degrees clockwise from the camera's facing
# In the Blue HQ the shop's prompt begins right in front of the portal's. A step too far (2026-12-24, 3 of 12 times) and
# the way home was lost: back first, then as far the other way
TO_THE_PORTAL = {"strafe_until": {"keys": ["s"], "detector": "portal_prompt", "max_s": 1.0, "step_tiles": 1,
                                  "settle_ms": 300,
                                  "both_ways": True, "fallback_route": "hq_to_portal"}}
KEY_OFFSET = {"FWD": 0, "RIGHT": 90, "BACK": 180, "LEFT": 270}
# compass degrees (0 = away from the hives) -> our keys
OURS = {0: "w", 45: "w+d", 90: "d", 135: "s+d", 180: "s", 225: "s+a", 270: "a", 315: "w+a"}
START_HEADING = 180  # Natro's camera faces the hives
AIR_S, AIR_SPEED = 1.4, 45  # Jump(): its whole time, and the studs a second it is worked out for
VARS = {"fwdkey": "FWD", "backkey": "BACK", "leftkey": "LEFT", "rightkey": "RIGHT",
        "rotleft": "ROTL", "rotright": "ROTR", "sc_e": "e", "sc_space": "space"}


class ConvertError(ValueError):
    pass


# -- parsing: AHK text -> nested statements

def tokens(text):
    out = []
    text = re.sub(r"(?ms)^\w+\([^()\n]*\) *\{ *$.*?^\}", "", text.lstrip("\ufeff"))  # Jump's definition: see Converter.jump
    for line in text.splitlines():
        line = re.sub(r"(^|\s);.*$", "", line).strip()
        if not line:
            continue
        # split braces off: "} else {", "if (x) {", "{"
        parts = re.split(r"(\{\s*$|^\}\s*|^\{)", line)
        for p in parts:
            p = p.strip()
            if p:
                out += split_calls(p)
    return out


def split_calls(line):
    """'f(1, 2), g(3)' -> ["f(1, 2)", "g(3)"]: only a comma after a finished call starts a new statement."""
    out, depth, quoted, start = [], 0, False, 0
    for i, c in enumerate(line):
        if c == '"':
            quoted = not quoted
        elif not quoted:
            depth += (c == "(") - (c == ")")
            if c == "," and depth == 0 and re.fullmatch(r"\w+\(.*\)", line[start:i].strip()):
                out.append(line[start:i].strip())
                start = i + 1
    return out + [line[start:].strip()]


def parse(toks, i=0, closing=False):
    """-> (list of nodes, next index). Node: ("stmt", text) | ("if", cond, then, else) |
    ("loop", n, body) | ("switch", {label: body})."""
    nodes = []
    while i < len(toks):
        t = toks[i]
        if t == "}":
            if not closing:
                raise ConvertError("unexpected }")
            return nodes, i + 1
        m = re.match(r"(?i)if\s*(\(.*\))\s*$", t)
        if m:
            then, i = _block(toks, i + 1)
            other = []
            if i < len(toks) and toks[i].lower() == "else":
                other, i = _block(toks, i + 1)
            nodes.append(("if", m.group(1), then, other))
            continue
        m = re.match(r"(?i)loop\s+(\d+)$", t)
        if m:
            body, i = _block(toks, i + 1)
            nodes.append(("loop", int(m.group(1)), body))
            continue
        if re.match(r"(?i)switch\s+hiveslot$", t):
            if toks[i + 1] != "{":
                raise ConvertError("switch without {")
            cases, label, i = {}, None, i + 2
            while toks[i] != "}":
                m = re.match(r"(?i)(case\s+\d+|default)\s*:$", toks[i])
                if m:
                    label = m.group(1).lower()
                    cases[label] = []
                elif label is None:
                    raise ConvertError(f"statement before case: {toks[i]}")
                else:
                    cases[label].append(("stmt", toks[i]))
                i += 1
            nodes.append(("switch", cases))
            i += 1
            continue
        nodes.append(("stmt", t))
        i += 1
    if closing:
        raise ConvertError("missing }")
    return nodes, i


def _block(toks, i):
    if i >= len(toks):
        raise ConvertError("block missing at the end")
    if toks[i] != "{":  # no braces: the body is the one statement that follows
        return [("stmt", toks[i])], i + 1
    return parse(toks, i + 1, closing=True)


def take_if(cond, cannon=False, short=False):
    c = cond.replace(" ", "").lower()
    if 'movemethod="cannon"' in c:
        return cannon
    if "hivebees<" in c:
        return True
    if "hivebees>" in c:
        return short
    if 'movemethod="walk"' in c:
        return not cannon
    raise ConvertError(f"don't know which way to take: if {cond}")


def _branches_on(nodes, *conditions):
    return any(n[0] == "if" and any(c in n[1].replace(" ", "").lower() for c in conditions) for n in nodes)


def only_cannon(nodes):
    """No way on foot at all: the Gummy Beacon."""
    return ("stmt", "nm_gotocannon()") in nodes


def has_cannon(nodes):
    return only_cannon(nodes) or _branches_on(nodes, 'movemethod="cannon"', 'movemethod="walk"')


def has_short(nodes):
    return _branches_on(nodes, "hivebees>")


def flatten(nodes, cannon=False, short=False):
    """Choose branches, unroll loops -> flat list of statement strings."""
    out = []
    for n in nodes:
        if n[0] == "stmt":
            out.append(n[1])
        elif n[0] == "if":
            out += flatten(n[2] if take_if(n[1], cannon, short) else n[3], cannon, short)
        elif n[0] == "loop":
            out += flatten(n[2], cannon, short) * n[1]
        elif n[0] == "switch":
            if "default" not in n[1]:
                raise ConvertError("switch HiveSlot without default")
            out += flatten(n[1]["default"], cannon, short)
    return out


def send_items(arg):
    """'"{" FwdKey " down}{space down}"' -> [("FWD", "down"), ("space", "down")]."""
    s = ""
    for lit, ident in re.findall(r'"((?:[^"]|"")*)"|([A-Za-z_]\w*)', arg):
        if ident:
            if ident.lower() not in VARS:
                raise ConvertError(f"unknown variable {ident} in send")
            s += VARS[ident.lower()]
        else:
            s += lit.replace('""', '"')
    items = []
    for body in re.findall(r"\{([^}]*)\}", s):
        parts = body.split()
        name = parts[0] if parts[0] in KEY_OFFSET or parts[0] in ("ROTL", "ROTR") else parts[0].lower()
        if name in VARS:  # the variable's name was inside the quotes: no key is called that, so none is sent
            continue
        what = parts[1].lower() if len(parts) > 1 else "1"
        items.append((name, what))
    if not items:
        raise ConvertError(f"nothing to send in {arg}")
    return items


# -- conversion: statements -> our steps

class Converter:
    def __init__(self, heading, cannon=False, tight=False):
        self.heading = heading
        self.cannon = cannon
        self.tight = tight  # see the top of the file
        self.steps = []
        self.ops = []     # the key sequence being built
        self.held = {}    # Natro key -> our keys pressed for it
        self.jumping = False  # space is down

    def ours(self, natro_key):
        return OURS[(self.heading + KEY_OFFSET[natro_key]) % 360]

    def way(self, natro_keys):
        """Our keys for one or two of Natro's."""
        dirs = sorted({(self.heading + KEY_OFFSET[k]) % 360 for k in natro_keys})
        if len(dirs) == 2:  # two keys: the diagonal between them
            a, b = dirs
            return OURS[(a + b) // 2 if b - a == 90 else (a + b + 360) // 2 % 360]
        return OURS[dirs[0]]

    def flush(self):
        if self.held or self.jumping:
            raise ConvertError(f"keys still held at the end of a sequence: {sorted(self.held) or 'space'}")
        if self.ops:
            self.steps.append({"keys": {"ops": self.ops}})
            self.ops = []

    def turn(self, presses):
        self.heading = (self.heading + 45 * presses) % 360
        for k, old in list(self.held.items()):  # the camera turned under a held key: it now goes a new way
            new = self.ours(k)
            if new != old:
                self.ops += [["up", old], ["down", new]]
                self.held[k] = new
        self.check_held()

    def check_held(self):
        mine = [c for v in self.held.values() for c in v.split("+")]
        if len(mine) != len(set(mine)):
            raise ConvertError("two held keys map onto the same key of ours")

    def statement(self, st):
        low = st.lower()
        m = re.match(r"nm_walk\(\s*([\d.]+)\s*,\s*(\w+)\s*(?:,\s*(\w+)\s*)?\)$", low)
        if m:
            # part of what's going on
            if self.held or self.jumping or self.tight and self.ops[-1:] == [["up", "space"]]:
                keys = [VARS[k] for k in m.groups()[1:] if k]
                for what in ("down", "up"):
                    for k in keys:
                        self.send(k, what)
                    if what == "down":
                        self.ops.append(["tiles", float(m.group(1))])
                return
            self.flush()
            self.steps.append({"walk": {"tiles": float(m.group(1)),
                                        "keys": self.way([VARS[k] for k in m.groups()[1:] if k]).split("+")}})
            return
        if low == "nm_gotoramp()":
            self.flush()
            if self.heading != START_HEADING or self.steps:
                raise ConvertError("nm_gotoramp() part way through a path")
            self.steps.append({"route": "natro_ramp"})
            return
        if low == "nm_gotocannon()":
            if not self.cannon or self.steps[-1:] != [{"route": "natro_ramp"}]:
                raise ConvertError("nm_gotocannon() outside the cannon way")
            self.steps.append({"route": "natro_cannon"})
            return
        m = re.match(r"walk\(\s*([\d.]+)\s*\)$", low)
        if m:
            if not self.held:
                raise ConvertError("Walk() with no key held")
            self.ops.append(["tiles", float(m.group(1))])
            return
        m = re.match(r"(?:hyper)?sleep\s*\(?\s*(\d+)\s*\)?$", low)
        if m:
            if self.ops or self.held:
                self.ops.append(["ms", int(m.group(1))])
            else:
                self.steps.append({"wait": int(m.group(1))})
            return
        m = re.match(r"(?i)send(?:input)?\s*\(?\s*(.*?)\s*\)?$", st)
        if m:
            items = send_items(m.group(1))
            if self.tight:
                items.sort(key=lambda item: item[0] == "space" and item[1] not in ("down", "up"))
            for name, what in items:
                self.send(name, what)
            return
        m = re.match(r"jump\((.*)\)$", low)
        if m:
            self.jump(re.findall(r"\[\s*([\d.]+)\s*,([^\]]*)\]", m.group(1)))
            return
        raise ConvertError(f"can't convert: {st}")

    def jump(self, walks):
        """Natro's Jump(), as one keys step: nothing may look at the screen in the air."""
        if self.held or self.jumping or not walks:
            raise ConvertError("Jump() with a key held, or without a walk")
        self.flush()
        self.ops += [["down", "space"], ["ms", 100], ["up", "space"]]
        for tiles, keys in walks:
            keys = self.way([VARS[k.strip()] for k in keys.split(",")])
            self.ops += [["down", keys], ["tiles", float(tiles)], ["up", keys]]
        rest = AIR_S - 0.1 - sum(float(tiles) for tiles, _keys in walks) * 4 / AIR_SPEED
        self.ops.append(["ms", max(0, round(rest * 1000))])
        self.flush()

    def send(self, name, what):
        if name in ("ROTL", "ROTR"):
            self.turn((1 if name == "ROTR" else -1) * int(what))
        elif name == "e":
            if what == "down":
                self.flush()
                before = [s for s in self.steps if "wait" not in s]  # Polar turns the camera first and waits
                at_cannon = before[-1:] == [{"route": "natro_cannon"}]
                if not at_cannon:
                    self.steps += [{"wait": 400}, TO_THE_PORTAL]  # what shows before is still from the walk there
                self.steps.append({"interact": {"detector": "cannon_prompt" if at_cannon else "portal_prompt",
                                                "wait_ms": 0}})
            elif what != "up":
                raise ConvertError("E tapped without a down/up pair")
        elif name == "space":
            if what in ("down", "up"):
                if what == "down" or self.jumping:  # Riley lets go of a space that is already up
                    self.ops.append([what, "space"])
                self.jumping = what == "down"
            else:
                self.ops.append(["tap", "space", int(what)])
        elif name in KEY_OFFSET:
            if what == "down" and name in self.held:  # nm_Walk with the key it holds already: no second press
                return
            if what == "down":
                self.held[name] = self.ours(name)
                self.check_held()
                self.ops.append(["down", self.held[name]])
            elif what == "up":
                if name in self.held:
                    self.ops.append(["up", self.held.pop(name)])
            else:
                raise ConvertError(f"{name} {what}")
        else:
            raise ConvertError(f"can't send {name} {what}")


def fix_launch(steps):
    """The interact step holds E for 100 ms itself, so Natro's "{e down} HyperSleep(100) {e up}" is already
    waited there: take that first 100 ms out, and let a key Natro presses together with E go down with it."""
    out = []
    for step in steps:
        prev = out[-1] if out else {}
        launched = "interact" in prev and not prev.get("_done")
        if launched and step == {"wait": 100}:
            prev["_done"] = True
            continue
        if launched and "keys" in step:
            ops = list(step["keys"]["ops"])
            if ops[0][0] == "down" and ops[1:2] == [["ms", 100]]:
                prev["interact"]["hold"] = ops[0][1]
                ops[:2] = []
                step = {"keys": {"ops": ops}}
        out.append(step)
    for step in out:
        step.pop("_done", None)
    return out


def convert(path, heading=START_HEADING, cannon=False, short=False, tight=False):
    """-> (steps, camera heading at the end). None instead of the steps when the path has no such way: none for the
    cannon, no shorter one for hives with many bees, or none on foot."""
    nodes = parse(tokens(path.read_text(encoding="utf-8-sig")))[0]
    if cannon and not has_cannon(nodes) or short and not has_short(nodes) or only_cannon(nodes) and not cannon:
        return None, heading
    stmts = flatten(nodes, cannon, short)
    conv = Converter(heading, cannon, tight)
    for st in stmts:
        conv.statement(st)
    conv.flush()
    return fix_launch(conv.steps), conv.heading


def route(name, steps, src, lands, extra="", method="walk"):
    return {"name": name, "measured": False, "method": method,
            "note": (f"Converted from Natro Macro paths/{src} (GPL-3.0, NatroTeam/NatroMacro commit "
                     f"{COMMIT[:7]}) by tools/natro_convert.py; directions turned into our camera's "
                     f"(facing away from the hives).{extra} Not yet checked in game."),
            "lands": lands, "facing": "away_from_hive", "params": ["hive_slot"], "steps": steps}


CANNON_NOTE = " The cannon way: E only on a confirmed 'Fire the Red Cannon' prompt."
NOTES = {  # what's special about some of the OTHERS
    "gtc_strawberry": " Natro's way with 25 bees or fewer.",
    "gtc_strawberry_short": " Natro takes this shorter way with more than 25 bees.",
    "gtc_blueberry_cannon": CANNON_NOTE + ' At the end Natro sends "{FwdKey down}{space down}", with the variable\'s '
                            "name inside the quotes; AutoHotkey presses no key for that, so what's left is a jump on "
                            "the spot and the glider, as here.",
    "gtc_night_mm": " Only at night. Natro calls it best at an ordinary speed without Haste: 11 jumps onto the Moon.",
    "gtc_night_mm_cannon": CANNON_NOTE + " Only at night. Natro calls it best at an ordinary speed without Haste: 11 "
                           "jumps onto the Moon.",
    "gtb_red_cannon": " What Natro does when set to Cannon, but it's all on foot: past the cannon without firing it."}


def convert_other(natro):
    """Every way of one of the OTHERS: [(route, camera heading at the end)]."""
    base, lands = OTHERS[natro]
    src = SRC / f"{natro}.ahk"
    out = []
    for suffix, way in (("", {}), ("_short", {"short": True}), ("_cannon", {"cannon": True})):
        steps, heading = convert(src, tight=True, **way)
        if steps is None:
            continue
        name = base + suffix
        fires = {"route": "natro_cannon"} in steps
        out.append((route(name, steps, src.name, lands, NOTES.get(name, CANNON_NOTE if fires else ""),
                          "cannon" if fires else "walk"), heading))
    return out


def convert_after(name):
    """One of the AFTER walks."""
    natro, text, extra = AFTER[name]
    headings = {heading for _route, heading in convert_other(natro)}
    if len(headings) != 1:
        raise ConvertError(f"{natro}: its ways end facing different ways, so what comes after isn't one walk")
    conv = Converter(headings.pop(), tight=True)
    for st in flatten(parse(tokens(text))[0]):
        conv.statement(st)
    conv.flush()
    home = name.endswith("_home")
    return {**route(name, conv.steps + [{"route": "hive_from_ramp"}] * home, f"{natro}.ahk", "hive" if home else "beesmas",
                    extra),
            "note": f"After {natro}.ahk: from Natro Macro's submacros/natro_macro.ahk (GPL-3.0, NatroTeam/NatroMacro "
                    f"commit {COMMIT[:7]}), converted by tools/natro_convert.py like the paths.{extra} Not yet checked "
                    "in game."}


# Where a way home comes up against the hives, in tiles from the ramp's side. PAD_3 is Natro's: with slot 3 it only steps
# out there ("center on hive pad 3"); 23 in the pictures of Clover's and Pine Tree's (2026-12-27). The others are from how
# long the walk to the ramp moved: Pepper and Strawberry in the films of 2026-12-23, Sunflower on 2026-12-27 (5, at most 11,
# and twice 2 or less by where its pad came up). Out by 5 tiles they still do, see RouteRunner.SLACK. The way through the Blue HQ comes out beside the ramp.
PAD_3 = 23.2
FROM_RAMP = {"bamboo": 1, "blueflower": 1, "pepper": 35, "strawberry": 31, "sunflower": 4}

# Walks against a wall that go on for seconds after it is reached, by field and place in the way home: the tiles after
# which it surely stands there, starting from the field's leaving spot. Measured (2026-12-27; Pepper in the films of
# 2026-12-23), in tiles of all: Pine Tree 15 of 31 and 55 of 75, Sunflower 8 of 13.5 and 10 of 45, Pepper 13 of 42,
# Clover 23 of 36, Blue Flower 58 of 65, Strawberry 12 of 18, Cactus 18 of 28 and 31 of 36, Spider 8 of 22.5 and 13 of 27.
# Where the watch was wrong before the wall (Pine Tree's bare slope at 38, Cactus' last way at 8) the least is well past
# that; elsewhere it may be before the wall, as the watch then waits for it. Not marked: Rose, whose walk gets stuck and
# slides on, and the last way against the hives, where it is too dark to tell.
AT_WALL = {("pinetree", 0): 16, ("pinetree", 1): 64, ("sunflower", 0): 8, ("sunflower", 1): 12, ("pepper", 0): 15,
           ("clover", 1): 18, ("blueflower", 2): 50, ("strawberry", 2): 11, ("cactus", 3): 15, ("cactus", 4): 28,
           ("spider", 0): 9, ("spider", 1): 13}


def home_end(natro, steps):
    """Our own end of a way home. Natro's goes left to the ramp's side, past the own pad, and is lined up there; from
    the ramp we had to go back to the pad: over 60 tiles more than straight to it. The walk out of the hives and to the
    ramp is left away for to_pad, which finds the pad on the way. Not Coconut's: nobody knows how far from the ramp it
    comes up against the hives (nor Dandelion's and Rose's, but those went 35 tiles to the ramp, so the pad is passed)."""
    steps = [dict(s) for s in steps]
    for (name, n), least in AT_WALL.items():
        if name == natro:
            steps[n] = {"walk": {**steps[n]["walk"], "stop_at_wall": {"least": least}}}
    end = [(s.get("walk", {}).get("tiles"), *s.get("walk", {}).get("keys", ())) for s in steps[-3:]]
    to_ramp = end[0] == (1.5, "w") and end[1][1:] == ("a",) and end[2] == (2.7, "w")
    if to_ramp and (end[1][0] == 35 or natro in FROM_RAMP):
        steps = steps[:-3]
    elif natro in ("bamboo", "blueflower") and end[1:] == [(5, "s"), (4, "w")]:
        steps[-2:] = [{"walk": {"tiles": 12, "keys": ["s"]}}]  # as far back as before, 5 and 8 with 4 out between
    else:
        return steps + [{"route": "hive_from_ramp"}]
    return steps + [{"walk": {"tiles": 3.2, "keys": ["w"]}},
                    {"to_pad": {"from_ramp": FROM_RAMP.get(natro, PAD_3), "fallback_route": "hive_from_ramp"}}]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    done, n = [], 0
    for natro, ours in FIELDS.items():
        steps, heading = convert(SRC / f"gtf-{natro}.ahk", tight=True)
        gtf = route(f"gtf_{ours}", steps, f"gtf-{natro}.ahk", "field")
        back, _ = convert(SRC / f"wf-{natro}.ahk", heading, tight=True)
        back = home_end(natro, back)
        wf = route(f"wf_{ours}", back, f"wf-{natro}.ahk", "hive",
                   " Its end is our own (along the hive row until 'Make Honey' shows).")
        out = [gtf, wf]
        csteps, cheading = convert(SRC / f"gtf-{natro}.ahk", cannon=True)
        if csteps is not None:
            if cheading != heading:  # wf_<field> starts from the walking way's camera heading
                raise ConvertError(f"gtf-{natro}: the cannon way ends facing another way")
            out.append(route(f"gtf_{ours}_cannon", csteps, f"gtf-{natro}.ahk", "field",
                             CANNON_NOTE, "cannon"))
        for r in out:
            (OUT / f"{r['name']}.json").write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")
        done.append(ours)
        n += len(out)
    for natro in OTHERS:
        for r, _heading in convert_other(natro):
            (OUT / f"{r['name']}.json").write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")
            done.append(r["name"])
            n += 1
    for name in AFTER:
        (OUT / f"{name}.json").write_text(json.dumps(convert_after(name), indent=1) + "\n", encoding="utf-8")
        done.append(name)
        n += 1
    print(f"wrote {n} routes to {OUT.relative_to(ROOT)}: {', '.join(done)}")


if __name__ == "__main__":
    sys.exit(main())
