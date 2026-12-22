"""Convert Natro Macro's field paths (third_party/natro/paths/*.ahk, GPL-3.0) into route files.

    python tools/natro_convert.py            writes bss/data/routes/natro/{gtf,wf}_<field>.json
                                             and gtf_<field>_cannon.json where Natro has a cannon way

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
  switch HiveSlot              -> the default branch (walk to the ramp), then our own hive_from_ramp
  nm_gotoramp()                -> our natro_ramp route (Natro's own numbers)
  E on a portal                -> an interact step that presses E only if the portal's prompt is read

Every walk-from-field path ends with hive_from_ramp: along the hive row to your pad and on until
"Make Honey" shows (no reset).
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

# Natro key -> degrees clockwise from the camera's facing
KEY_OFFSET = {"FWD": 0, "RIGHT": 90, "BACK": 180, "LEFT": 270}
# compass degrees (0 = away from the hives) -> our keys
OURS = {0: "w", 45: "w+d", 90: "d", 135: "s+d", 180: "s", 225: "s+a", 270: "a", 315: "w+a"}
START_HEADING = 180  # Natro's camera faces the hives
VARS = {"fwdkey": "FWD", "backkey": "BACK", "leftkey": "LEFT", "rightkey": "RIGHT",
        "rotleft": "ROTL", "rotright": "ROTR", "sc_e": "e", "sc_space": "space"}


class ConvertError(ValueError):
    pass


# -- parsing: AHK text -> nested statements

def tokens(text):
    out = []
    for line in text.lstrip("\ufeff").splitlines():
        line = re.sub(r"(^|\s);.*$", "", line).strip()
        if not line:
            continue
        # split braces off: "} else {", "if (x) {", "{"
        parts = re.split(r"(\{\s*$|^\}\s*|^\{)", line)
        for p in parts:
            p = p.strip()
            if p:
                out.append(p)
    return out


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


def take_if(cond, cannon=False):
    c = cond.replace(" ", "").lower()
    if 'movemethod="cannon"' in c:
        return cannon
    if "hivebees<" in c or 'movemethod="walk"' in c:
        return True
    raise ConvertError(f"don't know which way to take: if {cond}")


def has_cannon(nodes):
    return any(n[0] == "if" and 'movemethod="cannon"' in n[1].replace(" ", "").lower() for n in nodes)


def flatten(nodes, cannon=False):
    """Choose branches, unroll loops -> flat list of statement strings."""
    out = []
    for n in nodes:
        if n[0] == "stmt":
            out.append(n[1])
        elif n[0] == "if":
            out += flatten(n[2] if take_if(n[1], cannon) else n[3], cannon)
        elif n[0] == "loop":
            out += flatten(n[2], cannon) * n[1]
        elif n[0] == "switch":
            if "default" not in n[1]:
                raise ConvertError("switch HiveSlot without default")
            out += flatten(n[1]["default"], cannon)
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
        what = parts[1].lower() if len(parts) > 1 else "1"
        items.append((name, what))
    if not items:
        raise ConvertError(f"nothing to send in {arg}")
    return items


# -- conversion: statements -> our steps

class Converter:
    def __init__(self, heading, cannon=False):
        self.heading = heading
        self.cannon = cannon
        self.steps = []
        self.ops = []     # the key sequence being built
        self.held = {}    # Natro key -> our keys pressed for it

    def ours(self, natro_key):
        return OURS[(self.heading + KEY_OFFSET[natro_key]) % 360]

    def flush(self):
        if self.held:
            raise ConvertError(f"keys still held at the end of a sequence: {sorted(self.held)}")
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
        if self.held:
            mine = [c for v in self.held.values() for c in v.split("+")]
            if len(mine) != len(set(mine)):
                raise ConvertError("two held keys map onto the same key of ours")

    def statement(self, st):
        low = st.lower()
        m = re.match(r"nm_walk\(\s*([\d.]+)\s*,\s*(\w+)\s*(?:,\s*(\w+)\s*)?\)$", low)
        if m:
            self.flush()
            dirs = sorted({(self.heading + KEY_OFFSET[VARS[k]]) % 360 for k in m.groups()[1:] if k})
            if len(dirs) == 2:  # two keys: the diagonal between them
                a, b = dirs
                ang = (a + b) // 2 if b - a == 90 else (a + b + 360) // 2 % 360
            else:
                ang = dirs[0]
            self.steps.append({"walk": {"tiles": float(m.group(1)), "keys": OURS[ang].split("+")}})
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
            for name, what in send_items(m.group(1)):
                self.send(name, what)
            return
        raise ConvertError(f"can't convert: {st}")

    def send(self, name, what):
        if name in ("ROTL", "ROTR"):
            self.turn((1 if name == "ROTR" else -1) * int(what))
        elif name == "e":
            if what == "down":
                self.flush()
                at_cannon = self.steps[-1:] == [{"route": "natro_cannon"}]
                self.steps.append({"interact": {"detector": "cannon_prompt" if at_cannon else "portal_prompt",
                                                "wait_ms": 0}})
            elif what != "up":
                raise ConvertError("E tapped without a down/up pair")
        elif name == "space":
            if what in ("down", "up"):
                self.ops.append([what, "space"])
            else:
                self.ops.append(["tap", "space", int(what)])
        elif name in KEY_OFFSET:
            if what == "down":
                self.held[name] = self.ours(name)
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


def convert(path, heading=START_HEADING, cannon=False):
    """-> (steps, camera heading at the end). With cannon, None when the path has no cannon way."""
    nodes = parse(tokens(path.read_text(encoding="utf-8-sig")))[0]
    if cannon and not has_cannon(nodes):
        return None, heading
    stmts = flatten(nodes, cannon)
    conv = Converter(heading, cannon)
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


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    done, n = [], 0
    for natro, ours in FIELDS.items():
        steps, heading = convert(SRC / f"gtf-{natro}.ahk")
        gtf = route(f"gtf_{ours}", steps, f"gtf-{natro}.ahk", "field")
        back, _ = convert(SRC / f"wf-{natro}.ahk", heading)
        back.append({"route": "hive_from_ramp"})
        wf = route(f"wf_{ours}", back, f"wf-{natro}.ahk", "hive",
                   " Ends with hive_from_ramp (along the hive row until 'Make Honey' shows).")
        out = [gtf, wf]
        csteps, cheading = convert(SRC / f"gtf-{natro}.ahk", cannon=True)
        if csteps is not None:
            if cheading != heading:  # wf_<field> starts from the walking way's camera heading
                raise ConvertError(f"gtf-{natro}: the cannon way ends facing another way")
            out.append(route(f"gtf_{ours}_cannon", csteps, f"gtf-{natro}.ahk", "field",
                             " The cannon way: E only on a confirmed 'Fire the Red Cannon' prompt.", "cannon"))
        for r in out:
            (OUT / f"{r['name']}.json").write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")
        done.append(ours)
        n += len(out)
    print(f"wrote {n} routes to {OUT.relative_to(ROOT)}: {', '.join(done)}")


if __name__ == "__main__":
    sys.exit(main())
