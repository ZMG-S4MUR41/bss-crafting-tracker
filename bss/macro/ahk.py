"""Runs Natro Macro gather patterns (AutoHotkey v2 files) without AutoHotkey.

A pattern file is ordinary AutoHotkey, which could do anything to a PC. This reads only the part of the
language patterns use (loops, if, sums, small helper functions, send/Walk/nm_Walk/Sleep/camera turns)
and runs it through the macro's own keys, so the focus guard, the shop guard and the stop key all still
work. Anything else is refused when the file is loaded, not half-way through a field. Only movement,
jump, camera, zoom and the sprinkler's key can be pressed: never E and never an item's hotbar slot.
"""

import math
import random
import re

from bss.macro.movement import TILT_DOWN, TILT_UP
from bss.macro.sprinkler import shift

# What a pattern may press: AutoHotkey key name -> the controller's key
KEYS = {"w": "w", "a": "a", "s": "s", "d": "d", "space": "space", "1": "1",
        ",": "comma", ".": "period", "pgup": "pageup", "pgdn": "pagedown", "i": "i", "o": "o",
        "up": "w", "down": "s", "left": "a", "right": "d"}
ROTATE = {"left": "comma", "right": "period", "up": "pageup", "down": "pagedown"}
MAX_STEPS = 200_000  # a pattern that loops for ever is stopped here
MAX_CYCLE_TILES = 20_000


class AhkError(ValueError):
    """The pattern uses something this can't (or won't) run. The message says what and on which line."""


# -- words

TOKEN = re.compile(r"""
    (?P<str>"(?:`.|[^"`\n])*"|'(?:`.|[^'`\n])*')
  | (?P<num>\d+\.\d*|\.\d+|\d+)
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>\*\*|//|:=|\+=|-=|\*=|/=|\.=|=>|==|!=|<=|>=|<>|&&|\|\||\+\+|--|[-+*/<>=!?:.,()\[\]{}%&|^~])
""", re.X)


def tokenize(text):
    """[(kind, value, line, space before)]; kinds: str num name op nl."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(?m)^[ \t]*/\*.*?(?:\*/|\Z)", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        i, gap = 0, True
        while i < len(line):
            c = line[i]
            if c in " \t\u00a0":
                i, gap = i + 1, True
                continue
            if c == ";" and gap:
                break
            m = TOKEN.match(line, i)
            if not m:
                raise AhkError(f"line {n}: can't read {line[i:i + 12]!r}")
            out.append((m.lastgroup, m.group(0), n, gap))
            i, gap = m.end(), False
        out.append(("nl", "\n", n, True))
    return out


# -- sentences

WORD_OPS = {"and": "&&", "or": "||", "not": "!"}
BINARY = [("||",), ("&&",), ("=", "==", "!=", "<>"), ("<", ">", "<=", ">="), (" . ",), ("+", "-"), ("*", "/", "//")]
ASSIGN = (":=", "+=", "-=", "*=", "/=", ".=")


class Parser:
    def __init__(self, text):
        self.toks, self.i, self.functions = tokenize(text), 0, {}
        self.depth = 0  # inside ( or [: line ends don't end the expression

    def peek(self, skip_nl=False):
        i = self.i
        while (skip_nl or self.depth) and i < len(self.toks) and self.toks[i][0] == "nl":
            i += 1
        return self.toks[i] if i < len(self.toks) else ("end", "", self.toks[-1][2] if self.toks else 0, True)

    def next(self, skip_nl=False):
        while (skip_nl or self.depth) and self.i < len(self.toks) and self.toks[self.i][0] == "nl":
            self.i += 1
        t = self.peek()
        self.i += 1
        return t

    def at(self, *values, skip_nl=False):
        t = self.peek(skip_nl)
        return t[0] == "op" and t[1] in values

    def expect(self, value, skip_nl=False):
        t = self.next(skip_nl)
        if t[0] != "op" or t[1] != value:
            raise AhkError(f"line {t[2]}: expected {value!r}, found {t[1]!r}")

    def skip_lines(self):
        while self.peek()[0] == "nl":
            self.i += 1

    # statements
    def program(self):
        body = []
        while True:
            self.skip_lines()
            if self.peek()[0] == "end":
                return body
            if self.at("}"):
                raise AhkError(f"line {self.peek()[2]}: a }} too many")
            st = self.statement()
            if st:
                body.append(st)

    def block(self):
        """A { block } or the single statement that follows."""
        self.skip_lines()
        if not self.at("{"):
            st = self.statement()
            return [st] if st else []
        self.next()
        body = []
        while True:
            self.skip_lines()
            if self.peek()[0] == "end":
                raise AhkError("a { is never closed")
            if self.at("}"):
                self.next()
                return body
            st = self.statement()
            if st:
                body.append(st)

    def statement(self):
        kind, value, line, _ = self.peek()
        word = value.lower() if kind == "name" else None
        if word == "loop":
            self.next()
            count = None if self.peek()[0] == "nl" or self.at("{") else self.expression()
            return ("loop", count, self.block(), line)
        if word == "while":
            self.next()
            return ("while", self.expression(), self.block(), line)
        if word == "if":
            self.next()
            cond = self.expression()
            then, other = self.block(), []
            keep = self.i
            self.skip_lines()
            if self.peek()[0] == "name" and self.peek()[1].lower() == "else":
                self.next()
                other = self.block()
            else:
                self.i = keep
            return ("if", cond, then, other, line)
        if word in ("break", "continue"):
            self.next()
            return (word, line)
        if word == "return":
            self.next()
            return ("return", None if self.peek()[0] in ("nl", "end") or self.at("}") else self.comma(), line)
        if word in ("global", "local", "static"):
            self.next()
            if self.i + 1 < len(self.toks) and self.toks[self.i + 1][1] not in ASSIGN:
                while self.peek()[0] not in ("nl", "end"):
                    self.next()
                return None
            return ("expr", self.comma(), line)
        if kind == "name" and self.is_function():
            self.function()
            return None
        if kind == "name" and self.is_command():
            name = self.next()[1]
            args = [] if self.peek()[0] in ("nl", "end") or self.at("}") else [self.expression()]
            while self.at(","):
                self.next()
                args.append(self.expression())
            return ("expr", ("call", name, args, line), line)
        e = self.comma()
        if self.peek()[0] not in ("nl", "end") and not self.at("}"):
            t = self.peek()
            raise AhkError(f"line {t[2]}: didn't expect {t[1]!r}")
        return ("expr", e, line)

    def is_command(self):
        """send "..." or Sleep 100: a name, a space, then something that starts a value."""
        kind, value, _line, gap = self.toks[self.i + 1] if self.i + 1 < len(self.toks) else ("end", "", 0, True)
        return kind in ("nl", "end") or (gap and kind in ("str", "num", "name")
                                         and value.lower() not in WORD_OPS)

    def is_function(self):
        """name(...) followed by { or => is a definition."""
        i = self.i + 1
        if i >= len(self.toks) or self.toks[i][1] != "(" or self.toks[i][3]:
            return False
        depth = 0
        while i < len(self.toks):
            v = self.toks[i][1] if self.toks[i][0] == "op" else ""
            depth += (v == "(") - (v == ")")
            i += 1
            if depth == 0:
                break
        while i < len(self.toks) and self.toks[i][0] == "nl":
            i += 1
        return i < len(self.toks) and self.toks[i][0] == "op" and self.toks[i][1] in ("{", "=>")

    def function(self):
        name = self.next()[1].lower()
        self.expect("(")
        params = []
        while not self.at(")"):
            p = self.next()[1].lower()
            default = ("missing",)
            if self.at("?"):
                self.next()
                default = ("unset",)
            elif self.at(":="):
                self.next()
                default = self.expression()
            params.append((p, default))
            if self.at(","):
                self.next()
        self.expect(")")
        self.skip_lines()
        if self.at("=>"):
            self.next()
            line = self.peek()[2]
            self.functions[name] = (params, [("return", self.expression(), line)])
        else:
            self.functions[name] = (params, self.block())

    # expressions, loosest first
    def comma(self):
        parts = [self.expression()]
        while self.at(","):
            self.next()
            parts.append(self.expression())
        return parts[0] if len(parts) == 1 else ("comma", parts)

    def expression(self):
        left = self.ternary()
        if self.at(*ASSIGN):
            op = self.next()[1]
            if left[0] != "var":
                raise AhkError(f"line {self.peek()[2]}: can only assign to a name")
            return ("assign", op, left[1], self.expression())
        return left

    def ternary(self):
        cond = self.binary(0)
        if self.at("?"):
            self.next()
            yes = self.expression()
            self.expect(":")
            return ("if", cond, yes, self.expression())
        return cond

    def binary(self, level):
        if level == len(BINARY):
            return self.unary()
        left = self.binary(level + 1)
        while True:
            t = self.peek()
            if BINARY[level] == (" . ",):  # joining text: a dot with spaces, or just side by side
                if t[0] == "op" and t[1] == "." and t[3]:
                    self.next()
                elif not (t[0] in ("str", "num", "name") and t[1].lower() not in WORD_OPS
                          or t[0] == "op" and t[1] == "(" and t[3]):
                    return left
                op = "."
            else:
                op = WORD_OPS.get(t[1].lower()) if t[0] == "name" else t[1] if t[0] == "op" else None
                if op not in BINARY[level]:
                    return left
                self.next()
            left = ("op", op, left, self.binary(level + 1))

    def unary(self):
        t = self.peek()
        if t[0] == "op" and t[1] in ("-", "+", "!") or t[0] == "name" and t[1].lower() == "not":
            self.next()
            return ("not", self.unary()) if t[1].lower() in ("!", "not") else \
                ("neg", self.unary()) if t[1] == "-" else self.unary()
        base = self.postfix()
        if self.at("**"):
            self.next()
            return ("op", "**", base, self.unary())
        return base

    def postfix(self):
        node = self.atom()
        while True:
            t = self.peek()
            if t[0] != "op" or t[3]:
                return node
            if t[1] == "(" and node[0] == "var":
                self.next()
                node = ("call", node[1], self.items(")"), t[2])
            elif t[1] == "[":
                self.next()
                node = ("index", node, self.items("]"))
            elif t[1] in ("++", "--") and node[0] == "var":
                self.next()
                node = ("assign", "+=" if t[1] == "++" else "-=", node[1], ("num", 1))
            else:
                return node

    def items(self, close):
        self.depth += 1
        out = []
        while not self.at(close):
            out.append(self.expression())
            if self.at(","):
                self.next()
            elif not self.at(close):
                t = self.peek()
                raise AhkError(f"line {t[2]}: expected {close!r}, found {t[1]!r}")
        self.next()
        self.depth -= 1
        return out

    def atom(self):
        t = self.next()
        kind, value, line, _ = t
        if kind == "num":
            return ("num", float(value) if "." in value else int(value))
        if kind == "str":
            return ("str", re.sub(r"`(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), value[1:-1]))
        if kind == "name":
            return ("var", value.lower(), line)
        if value == "(":
            self.depth += 1
            e = self.comma()
            self.expect(")")
            self.depth -= 1
            return e
        if value == "[":
            return ("list", self.items("]"))
        raise AhkError(f"line {line}: didn't expect {value!r}")


# -- running

class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Return(Exception):
    def __init__(self, value):
        self.value = value


UNSET = object()


def _round(x, n):
    """Half away from zero, and a whole number for n = 0, as AutoHotkey does."""
    v = math.floor(abs(x) * 10 ** n + 0.5) / 10 ** n * (1 if x >= 0 else -1)
    return int(v) if n <= 0 else v


def _power(a, b):
    if abs(b) > 64 or abs(a) > 1e6:
        raise AhkError("a number gets far too big")
    return a ** b


MATH = {"sqrt": math.sqrt, "abs": abs, "floor": math.floor, "ceil": math.ceil, "round": lambda x, n=0: _round(x, int(n)),
        "min": min, "max": max, "mod": math.fmod, "sin": math.sin, "cos": math.cos, "tan": math.tan,
        "atan": math.atan, "exp": math.exp, "random": random.uniform, "integer": int, "float": float,
        "number": float}
ACTIONS = ("walk", "nm_walk", "sleep", "hypersleep", "send", "sendinput", "sendevent", "nm_camerarotation")
CONSTANTS = {"true": 1, "false": 0, "pi": math.pi, "fwdkey": "w", "leftkey": "a", "backkey": "s", "rightkey": "d",
             "rotleft": ",", "rotright": ".", "rotup": "pgup", "rotdown": "pgdn", "zoomin": "i", "zoomout": "o",
             "sc_space": "space", "sc_1": "1"}


def number(v):
    if isinstance(v, str):
        try:
            return float(v) if "." in v else int(v)
        except ValueError:
            raise AhkError(f"{v!r} isn't a number") from None
    return v


class LeaveRound(Exception):
    """There is a reason to leave the field before the round is over; its text says which."""


class Hands:
    """What a running pattern does, on the macro's Walker and Controller. track (sprinkler.Track), when
    given, is told every step and glances at the screen between steps. leave(), when given, is asked between
    steps, with nothing held: its reason breaks the round off (LeaveRound)."""

    REST = 1.0  # seconds of a long wait between two questions
    places = True  # whether the pattern may press the sprinkler's key (1)

    def __init__(self, walker, track=None, leave=None):
        self.walker, self.c, self.track, self.leave = walker, walker.controller, track, leave
        self.held = []
        self.turned = {"comma": 0, "period": 0}
        self.tilted, self.lowest = 0, 0  # presses of Page Up from level, and the least it has been
        self.zoomed = False

    def may_leave(self):
        """Called only where no movement key is down and every step so far is counted."""
        why = self.leave() if self.leave else None
        if why:
            raise LeaveRound(why)

    def rest(self, seconds):
        """A wait with nothing held."""
        while self.leave and seconds > self.REST:
            self.may_leave()
            self.c.wait(self.REST)
            seconds -= self.REST
        self.may_leave()
        self.c.wait(seconds)

    def down(self, key):
        if key == "1" and not self.places:
            return
        if key not in self.held:
            if not self.held:  # standing still: time to look at the screen
                self.may_leave()
                self.walker.refresh_speed()
                if self.track:
                    self.track.glance(self.c.clock.now())
            self.held.append(key)
            self.c.down(key)

    def up(self, key):
        if key in self.held:
            self.held.remove(key)
            self.c.up(key)

    def tap(self, key, times):
        if not self.held:
            self.may_leave()
        if key == "1" and not self.places:
            return
        self.zoomed = self.zoomed or key in ("i", "o")
        if key in ("pageup", "pagedown"):
            self.tilted = tilt_after(self.tilted, key, times)
            self.lowest = min(self.lowest, self.tilted)
            self.walker.camera(key, times)
        elif key in self.turned:
            self.turned[key] += times
            self.walker.camera(key, times)
        else:
            self.c.tap(key, 0.05, times=times, gap=0.05)
        self._tell_turn(key, times)

    def _tell_turn(self, key, times):
        if self.track and key in ("comma", "period"):
            self.track.turned(times if key == "period" else -times)
        elif self.track and key in ("pageup", "pagedown"):
            self.track.tilt = tilt_after(self.track.tilt, key, times)

    def cover(self, tiles):
        if not self.held:
            self.may_leave()
        self.walker.cover(tiles)
        if self.track:
            self.track.moved(self.held, tiles)

    def wait(self, seconds):
        if not self.held:
            self.rest(seconds)
            return
        self.c.wait(seconds)
        if self.track:  # some patterns walk by holding a key through a Sleep
            self.track.moved(self.held, seconds * self.walker.speed_fn() / 4)

    def finish(self):
        """Let go of everything and turn the camera back to how the pattern found it."""
        for key in list(self.held):
            self.up(key)
        t = self.turned
        n = (t["comma"] - t["period"] + 3) % 8 - 3
        for n, plus, minus in ((n, "period", "comma"), (self.tilted, "pagedown", "pageup")):
            if n:
                key = plus if n > 0 else minus
                self.walker.camera(key, abs(n))
                self._tell_turn(key, abs(n))
        if self.lowest < -TILT_DOWN:  # it was at the other end, which is no whole number of presses from level
            self.walker.level()
            if self.track:
                self.track.tilt = 0
        self.turned = dict.fromkeys(t, 0)
        self.tilted = self.lowest = 0


def tilt_after(tilt, key, times):
    """The camera's tilt, in presses of Page Up from level, after so many more of that key."""
    return min(TILT_UP, tilt + (times if key == "pageup" else -times))


class Rehearsal:
    """Follows a pattern without keys: where it goes, how far it walks and how long it waits. It is how an
    imported file is checked. x is right and y is away, as the pattern's camera first sees them."""

    def __init__(self):
        self.held, self.turn = [], 0
        self.x = self.y = self.tiles = self.waited = 0.0
        self.box = [0.0, 0.0, 0.0, 0.0]
        self.sum = [0.0, 0.0]
        self.keys = set()

    def down(self, key):
        self.keys.add(key)
        if key not in self.held:
            self.held.append(key)

    def up(self, key):
        if key in self.held:
            self.held.remove(key)

    def tap(self, key, times):
        self.keys.add(key)
        self.turn += {"period": times, "comma": -times}.get(key, 0)

    def cover(self, tiles):
        self.tiles += tiles
        if self.tiles > MAX_CYCLE_TILES:
            raise AhkError(f"one cycle walks more than {MAX_CYCLE_TILES} tiles: does it loop for ever?")
        dx, dy = shift(self.held, tiles, self.turn)
        if dx or dy:
            self.sum = [self.sum[0] + tiles * (self.x + dx / 2), self.sum[1] + tiles * (self.y + dy / 2)]
            self.x, self.y = self.x + dx, self.y + dy
            b = self.box
            self.box = [min(b[0], self.x), min(b[1], self.y), max(b[2], self.x), max(b[3], self.y)]

    def wait(self, seconds):
        self.waited += seconds
        if any(k in "wasd" for k in self.held):
            self.cover(seconds * 27 / 4)  # at movespeed 27

    def finish(self):
        pass

    @property
    def middle(self):
        """Where a round spends its time on average, seen from its start."""
        return (self.sum[0] / self.tiles, self.sum[1] / self.tiles) if self.tiles else (0.0, 0.0)


SIZES = {"XS": 0.25, "S": 0.5, "M": 1.0, "L": 1.5, "XL": 2.0}


class AhkPattern:
    """A parsed pattern file. run(hands) does one cycle."""

    def __init__(self, text, name="pattern"):
        self.name = name
        p = Parser(text)
        self.body, self.functions = p.program(), p.functions
        self._check(self.body)
        for _params, body in self.functions.values():
            self._check(body)

    def _check(self, node):
        """Refuse unknown functions up front."""
        if isinstance(node, (list, tuple)):
            if len(node) == 4 and node[0] == "call" and isinstance(node[1], str):
                name = node[1].lower()
                if name not in self.functions and name not in MATH and name not in ACTIONS and name != "isset":
                    raise AhkError(f"line {node[3]}: uses {node[1]}, which gather patterns here can't do")
            for child in node:
                self._check(child)

    def rehearse(self, **settings):
        r = Rehearsal()
        self.run(r, **settings)
        return r

    def run(self, hands, size="M", reps=1, invert_fb=False, invert_lr=False, facing_corner=False, extra=None):
        fb = ("s", "w") if invert_fb else ("w", "s")
        lr = ("d", "a") if invert_lr else ("a", "d")
        self.hands, self.steps = hands, 0
        self.globals = dict(CONSTANTS, size=SIZES[size] if isinstance(size, str) else size, reps=reps,
                            facingcorner=int(facing_corner), tcfbkey=fb[0], afcfbkey=fb[1], tclrkey=lr[0],
                            afclrkey=lr[1], **{k.lower(): v for k, v in (extra or {}).items()})
        try:
            self._body(self.body, self.globals)
        except _Return:
            pass
        except (_Break, _Continue):
            raise AhkError("break or continue outside a loop") from None
        finally:
            hands.finish()

    # statements
    def _body(self, body, scope):
        for st in body:
            self._statement(st, scope)

    def _tick(self):
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise AhkError("the pattern never ends")

    def _statement(self, st, scope):
        self._tick()
        kind = st[0]
        if kind == "expr":
            self._value(st[1], scope)
        elif kind == "loop":
            n = None if st[1] is None else int(number(self._value(st[1], scope)))
            before, i = scope.get("a_index", UNSET), 0
            while n is None or i < n:
                self._tick()
                i += 1
                scope["a_index"] = i
                try:
                    self._body(st[2], scope)
                except _Continue:
                    continue
                except _Break:
                    break
            if before is UNSET:
                scope.pop("a_index", None)
            else:
                scope["a_index"] = before
        elif kind == "while":
            i = 0
            while self._true(self._value(st[1], scope)):
                self._tick()
                i += 1
                scope["a_index"] = i
                try:
                    self._body(st[2], scope)
                except _Continue:
                    continue
                except _Break:
                    break
        elif kind == "if":
            self._body(st[2] if self._true(self._value(st[1], scope)) else st[3], scope)
        elif kind == "break":
            raise _Break
        elif kind == "continue":
            raise _Continue
        elif kind == "return":
            raise _Return(self._value(st[1], scope) if st[1] else "")

    @staticmethod
    def _true(v):
        return v not in (0, 0.0, "", "0") and v is not UNSET

    # values
    def _value(self, e, scope):
        kind = e[0]
        if kind in ("num", "str"):
            return e[1]
        if kind == "var":
            v = scope.get(e[1], self.globals.get(e[1], UNSET))
            if v is UNSET:
                raise AhkError(f"line {e[2]}: {e[1]} has no value")
            return v
        if kind == "list":
            return [self._value(x, scope) for x in e[1]]
        if kind == "index":
            items = self._value(e[1], scope)
            i = int(number(self._value(e[2][0], scope)))
            if not isinstance(items, list) or not 1 <= abs(i) <= len(items):
                raise AhkError(f"no item {i} in the list")
            return items[i - 1] if i > 0 else items[i]
        if kind == "comma":
            for x in e[1]:
                v = self._value(x, scope)
            return v
        if kind == "if":
            return self._value(e[2] if self._true(self._value(e[1], scope)) else e[3], scope)
        if kind == "not":
            return int(not self._true(self._value(e[1], scope)))
        if kind == "neg":
            return -number(self._value(e[1], scope))
        if kind == "assign":
            v = self._value(e[3], scope)
            if e[1] != ":=":
                v = self._op(e[1][0], self._value(("var", e[2], 0), scope), v)
            scope[e[2]] = v
            return v
        if kind == "op":
            if e[1] in ("&&", "||"):
                left = self._value(e[2], scope)
                return left if self._true(left) == (e[1] == "||") else self._value(e[3], scope)
            return self._op(e[1], self._value(e[2], scope), self._value(e[3], scope))
        if kind == "call":
            return self._call(e, scope)
        raise AhkError(f"can't work out {kind}")

    @staticmethod
    def _op(op, a, b):
        if op == ".":
            return f"{a}{b}"
        if op in ("=", "==", "!=", "<>"):
            same = str(a).lower() == str(b).lower() if isinstance(a, str) and isinstance(b, str) else a == b
            return int(same == (op in ("=", "==")))
        a, b = number(a), number(b)
        try:
            return {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b, "/": lambda: a / b,
                    "//": lambda: int(a / b), "**": lambda: _power(a, b), "<": lambda: int(a < b),
                    ">": lambda: int(a > b), "<=": lambda: int(a <= b), ">=": lambda: int(a >= b)}[op]()
        except ZeroDivisionError:
            raise AhkError("divides by zero") from None

    def _call(self, e, scope):
        name, args = e[1].lower(), e[2]
        if name == "isset":
            v = scope.get(args[0][1], self.globals.get(args[0][1], UNSET))
            return int(v is not UNSET)
        values = [self._value(a, scope) for a in args]
        if name in self.functions:
            params, body = self.functions[name]
            if len(values) > len(params):
                raise AhkError(f"line {e[3]}: too many values for {e[1]}")
            inner = {}
            for i, (p, default) in enumerate(params):
                if i < len(values):
                    inner[p] = values[i]
                elif default[0] == "missing":
                    raise AhkError(f"line {e[3]}: {e[1]} needs a value for {p}")
                else:
                    inner[p] = UNSET if default[0] == "unset" else self._value(default, scope)
            self._tick()
            try:
                self._body(body, inner)
            except _Return as r:
                return r.value
            return ""
        if name in MATH:
            return MATH[name](*(number(v) for v in values))
        return self._act(name, values, e[3]) or ""

    def _act(self, name, v, line):
        h = self.hands
        if name == "walk":
            h.cover(max(0.0, number(v[0])))
        elif name == "nm_walk":
            keys = [self._key(k, line) for k in v[1:3] if k not in (0, "", "0")]
            for k in keys:
                h.down(k)
            h.cover(max(0.0, number(v[0])))
            for k in keys:
                h.up(k)
        elif name in ("sleep", "hypersleep"):
            h.wait(max(0.0, number(v[0])) / 1000)
        elif name == "nm_camerarotation":
            way = str(v[0]).lower()
            if way not in ROTATE:
                raise AhkError(f"line {line}: can't turn the camera {v[0]!r}")
            h.tap(ROTATE[way], int(number(v[1])))
        else:
            self._send(str(v[0]), line)

    @staticmethod
    def _key(name, line):
        try:
            return KEYS[str(name).strip().lower()]
        except KeyError:
            raise AhkError(f"line {line}: presses {name!r}; patterns may only move, jump, turn the camera, zoom "
                           "and place the sprinkler (1)") from None

    def _send(self, text, line):
        rest = re.sub(r"\{([^{}]+|[{}])\}", "", text).strip(" }")  # a stray } (Natro's CornerXSnake) types nothing
        if rest:
            raise AhkError(f"line {line}: types {rest!r}")
        for part in re.findall(r"\{([^{}]+)\}", text):
            words = part.split()
            key = self._key(words[0], line)
            how = words[1].lower() if len(words) > 1 else "1"
            if how == "down":
                self.hands.down(key)
            elif how == "up":
                self.hands.up(key)
            elif how.isdigit():
                self.hands.tap(key, int(how))
            else:
                raise AhkError(f"line {line}: can't send {{{part}}}")
