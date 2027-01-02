"""Route files (JSON) and the runner that walks them.

A route is {"name", "measured", "lands", "facing", "params", "steps"}. Each step is a one-key
object, {kind: args}, for example {"walk": {"tiles": 3, "keys": ["w"]}}. Short forms:
{"route": "name"}, {"rotate": 2}, {"zoom": 5}, {"tilt": -1}, {"wait": 250}, {"jump": {}},
{"confirm": "detector"}.

Step kinds and their fields (* = required):
  walk          tiles*, keys*, stop_at_wall, until_prompt
                tiles is a number or {"per_slot": a, "plus": b} = a*slot + b, with "least" never less than that.
                stop_at_wall {"least": n}: a walk
                against a wall on purpose, let go once the view stands still (wall.py), but never before n tiles:
                where the wall surely is when the walk began where it should. tiles is still the most it walks
                until_prompt {"least": tiles}: over once a prompt comes up, whatever it says, after so many tiles or more. For where the next pad on the hive row begins; nothing is pressed
  to_pad        from_ramp or keys and tiles, fallback_route
                along the hive row, about 3 tiles out from it, until the own hive's prompt shows. from_ramp: how many
                tiles from the ramp's side it starts (the slot then says which way and how far); or keys and tiles
  rotate        presses*                 + = . (right), - = , (left)
  zoom          presses*                 + = out, - = in
  tilt          presses*                 + = Page Up, - = Page Down
  jump
  tap           key*, ms, times
  wait          ms*
  route         name*                    run another route file here
  strafe_until  keys*, detector* ("a|b": either one), max_s*, overshoot_back_tiles, poll_ms, settle_ms, on_fail,
                step_tiles (walk in steps this long and look after each, for small targets),
                fallback_route (if not found, run this route once instead of failing; without step_tiles its own
                last step may name another one to go on with),
                both_ways (step mode only: if not found ahead, search as far again the other way)
  search        detector*, legs*, settle_ms, stuck_route, first_free, fallback_route, on_fail, landmarks
                walk the legs, a list of [keys, tiles], one after the other until the detector's prompt is up.
                stuck_route: go on with that when it stood still against something and saw nothing. first_free: true
                where the first leg can't end against something; if it does, this is another place, and it ends there.
                landmarks: {text: legs}: at another prompt with this in it, from there on these legs instead
  tries         route*, back*, times*, lost_route, again_route  run the route; each time it fails, run the routes in back
                and then it again. lost_route: instead of the first of them, when that fails. again_route: from the
                second time on this one instead of route
  cannon        hold*, deploy_after_ms*, glide_ms*, post_rotate, land_ms
  fly           actions*, land_ms         fire the Red Cannon (only on a confirmed "Fire the Red Cannon"
                prompt) and steer: actions is a list of [keys, start_s, hold_s], times counted from
                firing; keys is "space" or move keys joined by "+" ("w+a"); hold_s 0 is a tap
  keys          ops*                     a timed key sequence, for moves that change keys part way (a
                jump in the middle of a walk). ops is a list run in order: ["down", k], ["up", k],
                ["tap", k, times], ["tiles", n] (wait while the held keys carry the player n tiles),
                ["ms", n]; k is "space" or move keys joined by "+" ("w+a"). Held keys are let go at the end
  interact      detector*, on_fail, wait_ms, hold (keys that go down with E and stay down for the next step)
                press E only if the detector confirms the prompt on screen (never blind), then wait
  confirm       detector* ("a|b": either one), timeout_s*, on_fail, poll_ms
  orient        detector*, max_turns, presses, good, min_score, settle_ms, on_fail
                turn the camera step by step and stop on the direction where the detector's score
                (a number 0..1) is highest; used after a reset, when the camera's direction varies

Keys are w/a/s/d (or forward/back/left/right) for movement and any contracts.KEYS name for tap.
Every in-game number in the shipped route files is a placeholder until "measured" is true.
"""

import contextlib
import json
import math

from bss.core.contracts import KEYS
from bss.macro.movement import Directions
from bss.paths import HERE

ROUTES_DIR = HERE / "bss" / "data" / "routes"
ON_FAIL = ("reset", "retry", "abort")
MOVE_NAMES = ("w", "a", "s", "d", "forward", "back", "left", "right")
OPPOSITE = {"w": "s", "s": "w", "a": "d", "d": "a"}

# kind -> (required fields, optional fields)
STEP_FIELDS = {
    "walk": (("tiles", "keys"), ("stop_at_wall", "until_prompt")),
    "to_pad": ((), ("from_ramp", "keys", "tiles", "fallback_route")),
    "out_of_tent": ((), ("then",)),
    "out_of_gap": (("then",), ()),
    "rotate": (("presses",), ()),
    "zoom": (("presses",), ()),
    "tilt": (("presses",), ()),
    "jump": ((), ()),
    "tap": (("key",), ("ms", "times")),
    "wait": (("ms",), ()),
    "route": (("name",), ()),
    "strafe_until": (("keys", "detector", "max_s"),
                     ("overshoot_back_tiles", "back_tries", "poll_ms", "settle_ms", "on_fail", "step_tiles", "max_tiles",
                      "fallback_route", "both_ways")),
    "search": (("detector", "legs"), ("settle_ms", "stuck_route", "first_free", "fallback_route", "on_fail", "landmarks")),
    "to_circle": (("detector", "looks"), ("settle_ms", "beside_route", "stuck_route", "fallback_route", "on_fail")),
    "tries": (("route", "back", "times"), ("lost_route", "again_route")),
    "cannon": (("hold", "deploy_after_ms", "glide_ms"), ("post_rotate", "land_ms")),
    "fly": (("actions",), ("land_ms",)),
    "keys": (("ops",), ()),
    "interact": (("detector",), ("on_fail", "wait_ms", "hold")),
    "confirm": (("detector", "timeout_s"), ("on_fail", "poll_ms")),
    "orient": (("detector",), ("max_turns", "presses", "good", "min_score", "settle_ms", "on_fail", "contrast")),
}
SHORT_FORM = {"route": "name", "rotate": "presses", "zoom": "presses", "tilt": "presses",
              "wait": "ms", "confirm": "detector"}
TOP_FIELDS = {"name": str, "measured": bool, "lands": str, "facing": str, "params": list,
              "steps": list, "method": str, "note": str}
KNOWN_PARAMS = ("hive_slot",)


class RouteError(ValueError):
    """A route file is malformed, missing, or includes itself."""


class RouteFailed(Exception):
    """A step's check failed at run time. on_fail says what the caller should do next."""

    def __init__(self, route, index, step, on_fail, reason):
        super().__init__(f"{route} step {index + 1} ({step_kind(step)}): {reason}; on_fail={on_fail}")
        self.route, self.index, self.step, self.on_fail, self.reason = route, index, step, on_fail, reason


def step_kind(step):
    return next(iter(step)) if isinstance(step, dict) and len(step) == 1 else "?"


def normalise_step(step):
    """(kind, args dict) from a step in long or short form. Raises RouteError if it isn't one."""
    if not isinstance(step, dict) or len(step) != 1:
        raise RouteError(f"a step must be an object with exactly one key (its kind), got {step!r}")
    kind, args = next(iter(step.items()))
    if kind not in STEP_FIELDS:
        raise RouteError(f"unknown step kind {kind!r}; use one of {', '.join(STEP_FIELDS)}")
    if args is None or args is True:
        args = {}
    elif not isinstance(args, dict):
        if kind not in SHORT_FORM:
            raise RouteError(f"{kind} needs an object of fields, got {args!r}")
        args = {SHORT_FORM[kind]: args}
    return kind, args


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_tiles(v):
    if _is_number(v):
        if v < 0:
            raise RouteError(f"tiles can't be negative, got {v}")
        return False
    if isinstance(v, dict) and set(v) <= {"per_slot", "plus", "least"} and "per_slot" in v:
        if not all(_is_number(x) for x in v.values()):
            raise RouteError(f"per_slot and plus must be numbers, got {v!r}")
        return True
    raise RouteError(f"tiles must be a number or {{\"per_slot\": a, \"plus\": b}}, got {v!r}")


def _check_move_keys(keys, field, allow_empty=False):
    if isinstance(keys, str):
        keys = [keys]
    if not isinstance(keys, list) or not (0 if allow_empty else 1) <= len(keys) <= 2:
        raise RouteError(f"{field} must be a list of one or two movement keys, got {keys!r}")
    bad = [k for k in keys if k not in MOVE_NAMES]
    if bad:
        raise RouteError(f"{field}: {bad[0]!r} is not a movement key; use {', '.join(MOVE_NAMES)}")
    real = Directions().keys(keys)
    if len(real) == 2 and (real[0] == real[1] or OPPOSITE[real[0]] == real[1]):
        raise RouteError(f"{field}: {keys!r} cancel out or repeat")


def _check_number(args, field, minimum=None, integer=False):
    if field not in args:
        return
    v = args[field]
    if not _is_number(v) or (integer and int(v) != v):
        raise RouteError(f"{field} must be {'a whole number' if integer else 'a number'}, got {v!r}")
    if minimum is not None and v < minimum:
        raise RouteError(f"{field} must be at least {minimum}, got {v}")


def _check_key_names(k, field):
    if k == "space":
        return
    if not isinstance(k, str):
        raise RouteError(f"{field}: keys must be text, got {k!r}")
    _check_move_keys(k.split("+"), field)


def _check_ops(ops):
    if not isinstance(ops, list) or not ops:
        raise RouteError("keys: ops must be a non-empty list")
    for op in ops:
        if not isinstance(op, list) or not op or op[0] not in ("down", "up", "tap", "tiles", "ms"):
            raise RouteError(f"keys: bad op {op!r}; use down, up, tap, tiles or ms")
        if op[0] in ("down", "up"):
            if len(op) != 2:
                raise RouteError(f"keys: {op[0]} takes one key name, got {op!r}")
            _check_key_names(op[1], "keys")
        elif op[0] == "tap":
            if len(op) != 3 or not (_is_number(op[2]) and op[2] >= 1 and int(op[2]) == op[2]):
                raise RouteError(f"keys: tap takes a key and a count, got {op!r}")
            _check_key_names(op[1], "keys")
        elif len(op) != 2 or not _is_number(op[1]) or op[1] < 0:
            raise RouteError(f"keys: {op[0]} takes one number, got {op!r}")


def _check_step(kind, args):
    """Returns True if the step needs hive_slot."""
    required, optional = STEP_FIELDS[kind]
    for f in required:
        if f not in args:
            raise RouteError(f"{kind} is missing {f!r}")
    extra = set(args) - set(required) - set(optional)
    if extra:
        raise RouteError(f"{kind} has unknown field {sorted(extra)[0]!r}")
    needs_slot = False
    if kind == "walk":
        needs_slot = _check_tiles(args["tiles"])
        _check_move_keys(args["keys"], "keys")
        wall = args.get("stop_at_wall")
        if wall is not None:
            if not isinstance(wall, dict) or set(wall) != {"least"}:
                raise RouteError(f"walk: stop_at_wall must be {{'least': tiles}}, got {wall!r}")
            _check_number(wall, "least", minimum=0)
        prompt = args.get("until_prompt")
        if prompt is not None:
            if not isinstance(prompt, dict) or set(prompt) != {"least"}:
                raise RouteError(f"walk: until_prompt must be {{'least': tiles}}, got {prompt!r}")
            needs_slot = _check_tiles(prompt["least"]) or needs_slot
    elif kind == "to_pad":
        needs_slot = "from_ramp" in args
        if needs_slot == ("keys" in args) or ("keys" in args) != ("tiles" in args):
            raise RouteError("to_pad needs either from_ramp, or keys and tiles")
        if "keys" in args:
            _check_move_keys(args["keys"], "keys")
        for f in ("from_ramp", "tiles"):
            _check_number(args, f, minimum=0)
    elif kind in ("rotate", "zoom", "tilt"):
        _check_number(args, "presses", integer=True)
    elif kind == "tap":
        if args["key"] not in KEYS:
            raise RouteError(f"tap: unknown key {args['key']!r}")
        _check_number(args, "ms", minimum=1)
        _check_number(args, "times", minimum=1, integer=True)
    elif kind == "wait":
        _check_number(args, "ms", minimum=0)
    elif kind == "route":
        if not isinstance(args["name"], str) or not args["name"]:
            raise RouteError(f"route name must be text, got {args['name']!r}")
    elif kind == "strafe_until":
        _check_move_keys(args["keys"], "keys")
        _check_number(args, "max_s", minimum=0)
        for f in ("overshoot_back_tiles", "poll_ms", "settle_ms", "step_tiles", "max_tiles"):
            _check_number(args, f, minimum=0)
        if "max_tiles" in args and not args.get("step_tiles"):
            raise RouteError("strafe_until: max_tiles only goes with step_tiles")
    elif kind == "search":
        if not isinstance(args["legs"], list) or not args["legs"]:
            raise RouteError("search: legs must be a list of [keys, tiles]")
        marks = args.get("landmarks", {})
        if not isinstance(marks, dict) or not all(isinstance(legs, list) and legs for legs in marks.values()):
            raise RouteError("search: landmarks must be {text: legs}")
        for leg in args["legs"] + [leg for legs in marks.values() for leg in legs]:
            if not isinstance(leg, list) or len(leg) != 2 or not _is_number(leg[1]) or leg[1] <= 0:
                raise RouteError(f"search: bad leg {leg!r}; use [keys, tiles]")
            _check_move_keys(leg[0], "legs")
        _check_number(args, "settle_ms", minimum=0)
    elif kind == "to_circle":
        _check_number(args, "looks", minimum=1, integer=True)
        _check_number(args, "settle_ms", minimum=0)
    elif kind == "tries":
        _check_number(args, "times", minimum=1, integer=True)
        if not isinstance(args["back"], list) or not all(isinstance(r, str) for r in args["back"]):
            raise RouteError("tries: back must be a list of routes")
    elif kind == "cannon":
        _check_move_keys(args["hold"], "hold", allow_empty=True)
        for f in ("deploy_after_ms", "glide_ms", "land_ms"):
            _check_number(args, f, minimum=0)
        _check_number(args, "post_rotate", integer=True)
    elif kind == "fly":
        if not isinstance(args["actions"], list):
            raise RouteError("fly: actions must be a list of [keys, start_s, hold_s]")
        for a in args["actions"]:
            if not (isinstance(a, list) and len(a) == 3 and isinstance(a[0], str)
                    and all(isinstance(v, (int, float)) and v >= 0 for v in a[1:])):
                raise RouteError(f"fly: bad action {a!r}; use [keys, start_s, hold_s]")
            if a[0] != "space":
                _check_move_keys(a[0].split("+"), "actions")
        _check_number(args, "land_ms", minimum=0)
    elif kind == "keys":
        _check_ops(args["ops"])
    elif kind == "interact":
        _check_number(args, "wait_ms", minimum=0)
    elif kind == "confirm":
        _check_number(args, "timeout_s", minimum=0)
        _check_number(args, "poll_ms", minimum=1)
    elif kind == "orient":
        _check_number(args, "max_turns", minimum=1, integer=True)
        _check_number(args, "presses", integer=True)
        if args.get("presses", 1) == 0:
            raise RouteError("orient: presses can't be 0")
        _check_number(args, "settle_ms", minimum=0)
        for f in ("good", "min_score"):
            _check_number(args, f, minimum=0)
    if kind in ("strafe_until", "search", "to_circle", "confirm", "orient", "interact"):
        if not isinstance(args["detector"], str) or not args["detector"]:
            raise RouteError(f"{kind}: detector must be a name, got {args['detector']!r}")
        if args.get("on_fail", "reset") not in ON_FAIL:
            raise RouteError(f"{kind}: on_fail must be one of {', '.join(ON_FAIL)}, "
                             f"got {args['on_fail']!r}")
    return needs_slot


def validate(route):
    """Check a loaded route; raises RouteError naming the route and step. Returns the route."""
    if not isinstance(route, dict):
        raise RouteError("a route must be a JSON object")
    name = route.get("name", "?")
    for f in ("name", "measured", "steps"):
        if f not in route:
            raise RouteError(f"route {name}: missing {f!r}")
    for f, t in TOP_FIELDS.items():
        if f in route and not isinstance(route[f], t):
            raise RouteError(f"route {name}: {f!r} must be {t.__name__}")
    params = route.get("params", [])
    unknown = [p for p in params if p not in KNOWN_PARAMS]
    if unknown:
        raise RouteError(f"route {name}: unknown param {unknown[0]!r}; known: {', '.join(KNOWN_PARAMS)}")
    for i, step in enumerate(route["steps"]):
        try:
            kind, args = normalise_step(step)
            if _check_step(kind, args) and "hive_slot" not in params:
                raise RouteError("tiles use per_slot but the route doesn't list \"hive_slot\" in params")
        except RouteError as e:
            raise RouteError(f"route {name} step {i + 1}: {e}") from None
    return route


CONVERTED = "natro"  # subfolder of route files converted from Natro Macro's paths (GPL-3.0)


def route_path(name, folder=ROUTES_DIR):
    """folder/<name>.json, or the converted copy in folder/natro/ when there is no own one."""
    own = folder / f"{name}.json"
    other = folder / CONVERTED / f"{name}.json"
    return other if not own.exists() and other.exists() else own


def all_route_names(folder=ROUTES_DIR):
    return sorted({p.stem for p in folder.glob("*.json")} | {p.stem for p in (folder / CONVERTED).glob("*.json")})


def load_route(name, folder=ROUTES_DIR):
    """Read and validate folder/<name>.json (or folder/natro/<name>.json if there's no own one)."""
    path = route_path(name, folder)
    try:
        with open(path, encoding="utf-8") as f:
            route = json.load(f)
    except FileNotFoundError:
        raise RouteError(f"no route file {path.name} in {folder}") from None
    except json.JSONDecodeError as e:
        raise RouteError(f"{path.name} isn't valid JSON: {e}") from None
    validate(route)
    if route["name"] != name:
        raise RouteError(f"{path.name} says its name is {route['name']!r}")
    return route


def resolve_tiles(tiles, hive_slot):
    if isinstance(tiles, dict):
        return max(tiles["per_slot"] * hive_slot + tiles.get("plus", 0), tiles.get("least", -math.inf))
    return tiles


class RouteRunner:
    """Runs route files through a Controller and Walker.

    detect(name) -> True / False / None is injected: None means the detector can't tell (not built
    yet, or broken by a game UI change). strafe_until treats None as "not yet"; confirm treats None
    as unchecked and carries on (logged), so routes still run open-loop when a detector is down.
    """

    POLL_MS = 50
    SETTLE_MS = 150
    OVERSHOOT_BACK_TILES = 0.5
    MOST_LOG = 2000  # lines kept of it: a run can last for days
    BEFORE = 6  # tiles before the least of an until_prompt from which on it is looked for, to see it come up
    WATCHED = 12  # tiles before the least of a stop_at_wall from which on it is looked at: it has to be seen moving first

    def __init__(self, controller, walker, detect, hive_slot=1, folder=ROUTES_DIR):
        if not 1 <= hive_slot <= 6:
            raise ValueError(f"hive_slot must be 1-6, got {hive_slot}")
        self.controller = controller
        self.walker = walker
        self.detect = detect
        self.hive_slot = hive_slot
        self.folder = folder
        self.directions = Directions()
        self.log = []
        self._cache = {}
        self._running = []  # names of the routes that are being run, each inside the one before
        self.wall = None  # makes the watch of one walk with stop_at_wall (wall.Wall); without it they are walked in full
        self.stood = False  # whether the last search ended standing against something
        self.beside_ramp = None  # () -> whether the ramp's side fills the picture's left (circle.beside_ramp)
        self.circle = None  # () -> (right, ahead) in tiles to the cannon's circle, when the picture shows it (circle.find)
        self.failed = None  # the route a step of which failed in the run before
        self.tried = set()  # and all the routes that run had walked by then
        self.owed = 0.0  # seconds the look whether the cannon fired took: the flight's first wait is that much shorter
        self.read = lambda: ""  # what the prompt shown now says
        self.tell = lambda _kind, **_what: None  # for the run's log: what a player reading it should know
        self.on_row = None  # it doesn't stand at the own hive but at the one with this number: for the next way out only

    def route(self, name):
        if name not in self._cache:
            self._cache[name] = load_route(name, self.folder)
        return self._cache[name]

    def check(self, name, _stack=()):
        """Load and validate name and every route it includes; raises RouteError on a cycle."""
        if name in _stack:
            raise RouteError(f"route include cycle: {' -> '.join(_stack + (name,))}")
        for step in self.route(name)["steps"]:
            kind, args = normalise_step(step)
            if kind == "route":
                self.check(args["name"], _stack + (name,))
            elif kind in ("out_of_tent", "out_of_gap") and args.get("then"):
                self.check(args["then"], _stack + (name,))
            elif kind == "tries":
                for r in filter(None, (args["route"], *args["back"], args.get("lost_route"), args.get("again_route"))):
                    self.check(r, _stack + (name,))
            elif kind in ("strafe_until", "to_pad", "search", "to_circle"):
                for r in filter(None, (args.get("fallback_route"), args.get("stuck_route"), args.get("beside_route"))):
                    self.route(r)  # must exist; it runs at most once, so may loop back

    def run(self, name, first=0, end=None):
        """first, end: only these of its steps, as in steps[first:end]."""
        self.check(name)
        del self.log[:-self.MOST_LOG]
        self.failed, self.tried = None, set()
        began = len(self.log)
        try:
            self._run(name, first, end)
        except RouteFailed as e:
            self.failed = e.route
            self.tried = {line[6:] for line in self.log[began:] if line.startswith("route ")}
            raise
        finally:
            self.on_row = None

    # Natro's two steps from the own pad to the cannon, and the way that does both in one (6 s instead of 10)
    TO_CANNON, QUICK = [{"route": "natro_ramp"}, {"route": "natro_cannon"}], "hive_to_cannon"

    def _run(self, name, first=0, end=None):
        route = self.route(name)
        self.log.append(f"route {name}")
        self._running.append(name)
        try:
            quick = False
            for i, step in list(enumerate(route["steps"]))[first:end]:
                if quick:
                    quick = False
                    continue
                if route["steps"][i:i + 2] == self.TO_CANNON and self.on_row is None and i + 2 <= (end or i + 2) and \
                        route_path(self.QUICK, self.folder).exists():
                    self._run(self.QUICK)
                    quick = True
                    continue
                kind, args = normalise_step(step)
                if getattr(self, f"_do_{kind}")(name, i, step, args) == self.THERE:
                    break
        finally:
            self._running.pop()

    # -- steps
    def _keys(self, keys):
        return self.directions.keys([keys] if isinstance(keys, str) else keys)

    def _do_walk(self, name, i, step, args):
        tiles = resolve_tiles(args["tiles"], self.hive_slot)
        if tiles < 0:
            raise RouteFailed(name, i, step, "abort", f"tiles worked out negative ({tiles:g})")
        keys, wall = self._keys(args["keys"]), args.get("stop_at_wall")
        up = getattr(self.detect, "prompt_up", None)
        if args.get("until_prompt") and up:
            least, looks, there = resolve_tiles(args["until_prompt"]["least"], self.hive_slot), [], []

            def met(walked):
                if walked < least - self.BEFORE:
                    return False
                looks.append(bool(up()))
                if looks[-2:] == [False, True] and walked >= least:
                    there.append(walked)
                return bool(there)
            self.walker.walk(tiles, *keys, stop=met)
            self.log.append(f"{''.join(keys)} {tiles:g}: " + (f"a prompt after {there[0]:.1f}" if there else "no prompt"))
            return
        if not wall or not self.wall:
            self.walker.walk(tiles, *keys)
            return
        stands, stopped = self.wall(), []

        def stop(walked):
            if walked < wall["least"] - self.WATCHED:
                return False
            if stands() and walked >= wall["least"]:
                stopped.append(walked)
            return bool(stopped)
        self.walker.walk(tiles, *keys, stop=stop)
        self.log.append(f"{''.join(keys)} {tiles:g}: " + (f"stands at a wall after {stopped[0]:.1f}" if stopped else
                                                          "walked in full"))

    def _do_rotate(self, name, i, step, args):
        self.walker.rotate(args["presses"])

    def _do_zoom(self, name, i, step, args):
        self.walker.zoom(args["presses"])

    def _do_tilt(self, name, i, step, args):
        self.walker.tilt(args["presses"])

    def _do_jump(self, name, i, step, args):
        self.walker.jump()

    def _do_tap(self, name, i, step, args):
        self.controller.tap(args["key"], args.get("ms", 50) / 1000, times=args.get("times", 1))

    def _do_wait(self, name, i, step, args):
        self.controller.wait(args["ms"] / 1000)

    def _do_route(self, name, i, step, args):
        own, at = self.hive_slot, self.on_row if args["name"] == "natro_ramp" else None
        if at is None:
            return self._run(args["name"])
        self.hive_slot, self.on_row = at, None
        try:
            self._run(args["name"])
        finally:
            self.hive_slot = own

    def _seen(self, detector):
        """A detector, or several as "a|b" (any of them seen counts): True, False, or None (can't tell)."""
        results = []
        for d in detector.split("|"):  # each is a text to read: not the second when the first says yes
            results.append(self.detect(d))
            if results[-1] is True:
                return True
        return None if all(r is None for r in results) else False

    def _do_strafe_until(self, name, i, step, args):
        c = self.controller
        keys = self._keys(args["keys"])
        detector = args["detector"]
        on_fail = args.get("on_fail", "reset")
        poll = args.get("poll_ms", self.POLL_MS) / 1000
        if args.get("step_tiles"):
            try:
                return self._step_until(name, i, step, args, keys, detector, on_fail)
            except RouteFailed:
                again = args.get("fallback_route")
                # Nor the way it is on already: home_approach was walked twice in each try, 80 s of it, and never once
                # found the second time what it hadn't the first (2026-12-23)
                if not again or again in self._running:
                    raise
                self.log.append(f"{detector} not found; trying again via {again}")
                return self._run(again)
        up = getattr(self.detect, "prompt_up", None) if detector.endswith("_prompt") and "|" not in detector else None
        found = self._run_to_prompt(keys, detector, args, 0.01, up) if up else self._run_until(
            keys, detector, args["max_s"], poll)
        if not found:
            again = args.get("fallback_route")
            if again and again not in self._running:
                self.log.append(f"{detector} not seen; going on with {again}")
                return self._run(again)
            raise RouteFailed(name, i, step, on_fail, f"{detector} not seen within {args['max_s']} s")
        c.wait(args.get("settle_ms", self.SETTLE_MS) / 1000)
        if self._seen(detector) is True:
            return
        back = args.get("overshoot_back_tiles", self.OVERSHOOT_BACK_TILES)
        for _ in range(args.get("back_tries", 1)):
            self.log.append(f"{detector} lost after stopping; stepping back {back:g} tiles")
            self.walker.walk(back, *(OPPOSITE[k] for k in keys))
            if args.get("back_tries"):
                c.wait(args.get("settle_ms", self.SETTLE_MS) / 1000)
            if self._seen(detector) is True:
                break
        else:
            again = args.get("fallback_route")
            if again and again not in self._running:
                self.log.append(f"{detector} lost; going on with {again}")
                return self._run(again)
            raise RouteFailed(name, i, step, on_fail, f"{detector} lost after overshoot correction")

    def _run_until(self, keys, detector, max_s, poll):
        """Holds the keys until the detector says yes: True, or False after max_s seconds."""
        c = self.controller
        end = c.clock.now() + max_s
        c.down(*keys)
        try:
            while True:
                if self._seen(detector) is True:
                    return True
                if c.clock.now() >= end:
                    return False
                c.wait(min(poll, max(0.0, end - c.clock.now())))
        finally:
            c.up(*keys)

    def _run_to_prompt(self, keys, detector, args, poll, up):
        """_run_until for a prompt: stops at once for any prompt, seen by its colours (up), and only then reads what it
        says. Read while running, the cannon's was missed on a busy computer: it shows for half a second on the way past
        (2026-12-27: 22 trips in a night). True when it stands at one that says the right thing or has just run past
        one; another one, to trade with somebody say, is run past."""
        c = self.controller
        left = args["max_s"]
        while left > 0:
            began = c.clock.now()
            if not self._hold_until(keys, up, left, poll):
                return False
            left -= c.clock.now() - began
            c.wait(args.get("settle_ms", self.SETTLE_MS) / 1000)
            if self._seen(detector) is True or not up() or self._seen(detector) is True:
                return True
            self.log.append(f"another prompt than {detector}; going on")
            began = c.clock.now()
            self._hold_until(keys, lambda: not up(), left, poll)
            left -= c.clock.now() - began
        return False

    def _hold_until(self, keys, true, max_s, poll):
        c = self.controller
        end = c.clock.now() + max_s
        c.down(*keys)
        try:
            while not true():
                if c.clock.now() >= end:
                    return False
                c.wait(min(poll, max(0.0, end - c.clock.now())))
            return True
        finally:
            c.up(*keys)

    def _step_until(self, name, i, step, args, keys, detector, on_fail):
        """Short steps with a look after each, for small targets a held key would run past
        (the hive pad: OCR takes long enough that walking on through it loses the prompt)."""
        size = args["step_tiles"]
        from bss.macro.movement import STUDS_PER_TILE
        # max_tiles, where running further ends somewhere it shouldn't: by time it is half as far again with Haste
        most = args.get("max_tiles") or args["max_s"] * self.walker._speed() / STUDS_PER_TILE
        steps = max(1, int(round(most / size)))
        settle = args.get("settle_ms", self.SETTLE_MS) / 1000
        legs = [(keys, steps)]
        if args.get("both_ways"):  # not ahead: go back past the start and as far the other way
            legs.append((tuple(OPPOSITE[k] for k in keys), 2 * steps))
        for leg, (leg_keys, n) in enumerate(legs, 1):
            for k in range(n + 1):
                if self._seen(detector) is True:
                    self.controller.wait(settle)
                    if self._seen(detector) is True:
                        return
                    # It slid over the rim (2026-12-31, at the hive: gone a moment after it was seen)
                    self.log.append(f"{detector} gone after stopping; back {size:g}")
                    self.walker.walk(size, *(OPPOSITE[key] for key in leg_keys))
                    self.controller.wait(settle)
                    if self._seen(detector) is True:
                        return
                if leg == len(legs) and k == n:
                    break  # it was the last look: no step on from here
                self.walker.walk(size, *leg_keys)
                self.controller.wait(settle)
        raise RouteFailed(name, i, step, on_fail, f"{detector} not seen within {args['max_s']} s")

    # -- search and tries
    BACK, BACKS = 1.5, 3  # tiles back when the prompt was only run past, so often at most
    PROMPTS = 4  # looked at in one leg

    def _do_search(self, name, i, step, args):
        """By distance, never by time: 2 s to the left were 14 tiles, with Haste over 20, and the cannon's circle is never
        more than 5.3 away; whenever its prompt was missed the character ran off past it (2026-12-30)."""
        still, legs, marks = [], list(args["legs"]), dict(args.get("landmarks") or {})
        while legs:
            keys, tiles = legs.pop(0)
            found = self._leg(self._keys(keys), tiles, args, still, marks)
            if found is True:
                return
            if found:  # it knows where it is
                self.log.append(f"at the {found}; from there to {args['detector']}")
                legs, still[:] = list(marks[found]), []
                marks.clear()
                continue
            if args.get("first_free") and still == [True]:
                raise RouteFailed(name, i, step, args.get("on_fail", "reset"), f"{args['detector']}: not even near it")
        self.stood = bool(still and still[-1])
        again = args.get("stuck_route") if self.stood else None
        again = again or args.get("fallback_route")
        if again and again not in self._running:
            self.log.append(f"{args['detector']} not seen; going on with {again}")
            return self._run(again)
        raise RouteFailed(name, i, step, args.get("on_fail", "reset"), f"{args['detector']} not found around there")

    ON_IT, HELD = 1.0, 0.3  # tiles: so near its middle it stands on the circle; and with less than that share of the way done it was held
    BEHIND, BACK = 1.2, 3.0  # tiles: so far behind the character, it goes back first; and so far back when the circle doesn't show

    def _do_to_circle(self, name, i, step, args):
        """By looking: where the circle is, there; and then once more, until its prompt shows. What holds the character on the
        way is jumped over: the edge of the platform, mostly (2026-12-30)."""
        was = keys = None
        held, tiles, backed, no_way_back, self.stood = self.stood, 0.0, False, False, False  # held: the search before ended against something
        beside = args.get("beside_route")
        for _ in range(args["looks"]):
            if self._stays(args):
                return
            at = self._circle_in_time()
            if at is None:
                if beside and beside not in self._running and self.beside_ramp and self.beside_ramp():
                    self.log.append(f"still beside the ramp: {beside}")
                    self._run(beside)
                    self.controller.wait(args.get("settle_ms", self.SETTLE_MS) / 1000)
                    beside, held, backed = None, False, False
                    continue
                if backed:
                    break
                backed, was = True, None  # beside the cannon it is behind the character or that, and shows from further back
                self.log.append("no circle to be seen; a little back")
                if self._leg(self._keys(["s"]), self.BACK, args, []) is True:
                    return
                continue
            far = math.hypot(*at)
            if far < self.ON_IT:  # somebody else is on it as well, whose own prompt hides this one
                self.log.append("on the circle, but no prompt")
                self.controller.wait(1.0)
                was, held = None, False
                continue
            if was is not None:
                held = math.dist(at, was) < self.HELD * tiles
            before, tiles = keys, min(6.0, 0.9 * far)
            no_way_back = no_way_back or held and before == ["s"]
            if at[1] < -self.BEHIND and before != ["s"] and not no_way_back:  # right beside it stand the cannon and its sign, before it nothing
                keys, tiles = ["s"], min(6.0, -at[1])
            else:
                keys = [key for key, v, other in (("w" if at[1] > 0 else "s", abs(at[1]), abs(at[0])),
                                                  ("d" if at[0] > 0 else "a", abs(at[0]), abs(at[1]))) if v > 0.4 * other]
            held = held and (before in (None, keys) or before == ["s"])
            self.log.append(f"the circle is {at[0]:.1f} to the right, {at[1]:.1f} ahead: {''.join(keys)}" + (", with a jump" if held else ""))
            if held:
                self._keys_over(keys, tiles)
                was, held = None, False
            else:
                was = at
                if self._leg(self._keys(keys), tiles, args, []) is True:
                    return
        else:
            if self._stays(args):
                return
        again = args.get("stuck_route") if held and keys is None else None
        again = again or args.get("fallback_route")
        if again and again not in self._running:
            self.log.append(f"{args['detector']} not seen; going on with {again}")
            return self._run(again)
        raise RouteFailed(name, i, step, args.get("on_fail", "reset"), f"{args['detector']} not found by its circle")

    def _stays(self, args):
        """Whether its prompt is up, and still is once the character has stopped: at the rim it slid out of it (2026-12-30)."""
        if self._seen(args["detector"]) is not True:
            return False
        self.controller.wait(args.get("settle_ms", self.SETTLE_MS) / 1000)
        return self._seen(args["detector"]) is True

    def _circle_in_time(self):
        """Not seen in one picture says little: the camera still follows, bees fly past (2026-12-30: 0.3 s later it was)."""
        for n in range(5 if self.circle else 0):
            if n:
                self.controller.wait(0.2)
            at = self.circle()
            if at is not None:
                return at
        return None

    def _keys_over(self, keys, tiles):
        """One jump that way, and on. Another one in the air would open the parachute."""
        ops = [["down", "space"], *(["down", key] for key in keys), ["ms", 100], ["up", "space"], ["tiles", min(tiles, 3.0)],
               *(["up", key] for key in keys)]
        self._do_keys("", 0, {}, {"ops": ops})
        self.controller.wait(0.4)  # down again

    def _leg(self, keys, tiles, args, still, marks=()):
        """One way of a search: True when it stands at the prompt, one of marks when at a prompt with that in its text. Another prompt is run past: with a player at the cannon
        it says "Send Trade Request" instead (2026-12-30). still: gets whether it was standing against something."""
        detector, settle = args["detector"], args.get("settle_ms", self.SETTLE_MS) / 1000
        up = getattr(self.detect, "prompt_up", None) or (lambda: self._seen(detector) is True)
        watch = self.wall() if self.wall else None
        before = watch.picture() if watch else None
        other = up()  # at a prompt that isn't the one: nothing until it is gone
        if other and self._seen(detector) is True:
            self.controller.wait(settle)  # it still slides on a little
            if self._seen(detector) is True:
                return True
        if other and (mark := self._mark(marks)):
            return mark
        for _ in range(self.PROMPTS):
            at, why = [0.0], []

            def stop(walked):
                nonlocal other
                at.append(walked)
                now = up()
                if now and not other:
                    why.append("prompt")
                elif watch and watch():
                    why.append("still")
                other = other and now
                return bool(why)
            self.walker.walk(tiles, *keys, stop=stop)
            self.controller.wait(settle)
            if self._seen(detector) is True:
                return True
            if why != ["prompt"]:
                break
            other = up()
            if other and (mark := self._mark(marks)):
                return mark
            for _ in range(0 if other else self.BACKS):  # run past it in the time it takes to stop
                self.walker.walk(self.BACK, *(OPPOSITE[k] for k in keys))
                self.controller.wait(settle)
                if self._seen(detector) is True:
                    return True
            tiles -= at[-1]
            if tiles < 0.5:
                break
        still.append(why == ["still"] or bool(watch) and watch.same(before, watch.picture()))
        return False

    def _mark(self, marks):
        """The one of marks that the prompt shown now has in its text, or None."""
        text = " ".join(str(self.read()).lower().split()) if marks else ""
        return next((m for m in marks if m.lower() in text), None)

    def _do_tries(self, name, i, step, args):
        began = len(self.log)
        for n in range(1, args["times"] + 1):
            try:
                self._run(args.get("again_route") or args["route"] if n > 1 else args["route"])
                break
            except RouteFailed as e:
                # To a field: a reset is the quicker way out of there (tasks.to_field)
                to_field = bool(self._running) and self.route(self._running[0]).get("lands") == "field"
                if n == args["times"] or to_field and (n > 1 or self.detect("in_tent") is True):
                    raise
                self.tell("again", route=name, tries=n, message=f"{e.reason}; back, and once more")
                for k, r in enumerate(args["back"]):
                    try:
                        self._run(r)
                    except RouteFailed:
                        if k or "lost_route" not in args or to_field:
                            raise
                        self._run(args["lost_route"])
        ways = [line[6:] for line in self.log[began:] if line.startswith("route ")][1:]
        if ways:
            self.tell("way", route=name, tries=n, by=", ".join(ways))

    # -- to_pad
    HIVE = "hive_prompt|hive_banner"
    SLACK = 5  # tiles a walk home can end beside where it should
    FURTHER = 14  # tiles more along the row, when the own hive doesn't show until there
    ROW = 9.6 * 6 - 5.6 + 3  # tiles from the ramp's side to the last hive, and some; behind that it can get wedged
    AT_RAMP = 3  # tiles to the left, from where on a view that stands still is the ramp's side

    def _pad_legs(self, args):
        """[(keys, tiles)] to walk along the hive row, one after the other, looking for the own pad. Whoever has come to the
        ramp's side without seeing it began between the two (Pepper, 2026-12-27): then from there to the right."""
        pad = 9.6 * self.hive_slot - 5.6
        from_the_ramp = (("d",), pad + self.SLACK)
        if "keys" in args:
            keys = self._keys(args["keys"])
            return [(keys, args["tiles"])] + [from_the_ramp] * (keys == ("a",))
        here = args["from_ramp"]
        to_ramp = here + 2  # as far as the ramp's side stops it
        if pad < here - self.SLACK:
            return [(("a",), to_ramp), from_the_ramp]
        # Two tiles short of its prompt all the rest was a search (2026-12-31: the Haste had run out on the way, and that shows
        # a second or two late), so on, while there are hives
        right = max(0, pad - here) + self.SLACK
        right = max(right, min(right + self.FURTHER, self.ROW - here))
        return [(("d",), right)] + ([(("a",), right + to_ramp)] if pad <= here + self.SLACK else [])

    def _do_to_pad(self, name, i, step, args):
        """The ways home used to go past the own pad to the ramp's side and from there back to it by count, over 60 tiles
        or 9 seconds more. On the way past, its prompt shows: in all three walks filmed on 2026-12-27, for 0.3 s at 1.5
        tiles from the hives and for 0.5 s at the 3.2 of today, at 7 tiles a second."""
        up = getattr(self.detect, "own_hive_up", None) or (lambda: self._seen(self.HIVE) is True)
        for keys, tiles in self._pad_legs(args):
            if self._along_to_pad(keys, tiles, up):
                return
        again = args.get("fallback_route")
        if again and self._running.count(again) < 2:  # row_to_pad goes on with home_approach, which ends in it once more
            self.log.append(f"own hive not seen on the way; going on with {again}")
            return self._run(again)
        raise RouteFailed(name, i, step, "reset", "own hive not seen along the row")

    def _along_to_pad(self, keys, tiles, up):
        """True once it stands where the own hive's prompt or banner can be read, at most tiles further that way."""
        settle = self.SETTLE_MS / 1000
        at_ramp = self.wall() if self.wall and tuple(keys) == ("a",) else None

        def stop(walked):
            if up():
                met.append(walked)
                return True
            return at_ramp is not None and at_ramp() and walked > self.AT_RAMP
        for _ in range(8):  # prompts it stops at; other players' hives have one too
            if not up():
                met = []
                self.walker.walk(tiles, *keys, stop=stop)
                if not met and not up():  # it can come up with the last step (Sunflower, 2026-12-27)
                    return False
                tiles -= met[0] if met else tiles
            self.controller.wait(settle)
            if up() == "sure":
                self.controller.wait(settle)  # at the very edge of the pad it goes again (Blue Flower, 2026-12-27)
                if up():
                    return True
            elif self._seen(self.HIVE) is True:
                return True
            if up():
                if self._seen(self.HIVE) is True:  # not readable at the first look
                    return True
                # Somebody else's: on, past it
                self.log.append("another prompt than the own hive's; going on")
                past = []
                self.walker.walk(min(tiles, 6), *keys, stop=lambda walked: not up() and not past.append(walked))
                tiles -= past[0] if past else 6
                if tiles <= 0:
                    return False
                continue
            for back in range(1, 5):  # run past it
                self.log.append("the own hive's prompt is gone after stopping; stepping back 1 tile")
                self.walker.walk(1, *(OPPOSITE[k] for k in keys))
                self.controller.wait(settle)
                if up() == "sure" or self._seen(self.HIVE) is True:
                    return True
            tiles += back
        return False

    # -- out_of_tent
    TENT = 26  # tiles from its back wall to the cannon's circle, and some

    def _do_out_of_tent(self, name, i, step, args):
        """Out of the Ticket Shop's tent, when it stands in there, to the cannon's circle. The tent's door is 5 tiles
        behind the circle, and all the ways home begin by walking backwards, only deeper into it (2026-12-30: 3 minutes,
        until it was stopped by hand). So ahead against the front wall, and along that until the door lets it out. then:
        the route from the circle on, only when it was in there."""
        if self.detect("in_tent") is not True or self.detect("cannon_prompt") is True:  # the cannon is red as well
            return
        self.log.append("in the Ticket Shop's tent; out through its door")
        self._through_the_door(name, i, step)
        if args.get("then"):
            self._run(args["then"])

    GAP = 14  # tiles from its end to the cannon's circle, and some
    THERE = "there"  # a step says that: the rest of its route isn't needed any more

    def _do_out_of_gap(self, name, i, step, args):
        """Out of the gap between that tent and the first hive, if it stands in there after walking ahead. A post of the
        hive half closes it: straight ahead the character is caught on that for good, ahead and left at once it is at
        the cannon's circle after 12 tiles (2026-12-30). From there on by the route then; the rest of this one isn't
        needed. No cannon there: it wasn't in the gap, and the same way back."""
        if self._ahead_to_cannon(self.GAP, "w", "a"):
            self.log.append("out of the gap beside the Ticket Shop's tent")
            self._run(args["then"])
            return self.THERE
        self.walker.walk(self.GAP, "s", "d")
        return None

    def _through_the_door(self, name, i, step):
        if self._ahead_to_cannon(self.TENT):
            return
        # The door is in the middle, 5 tiles from either corner. The things for sale stand on both sides of the way to it:
        # caught behind one it came out on the right, along the wall, and then the door was to the left (2026-12-30)
        for keys, tries in (("a", 4), ("d", 8), ("a", 7)):
            for _ in range(tries):
                self.walker.walk(1.5, keys)
                if self._ahead_to_cannon(8):
                    return
        raise RouteFailed(name, i, step, "reset", "the way out of the Ticket Shop's tent not found")

    def _ahead_to_cannon(self, tiles, *keys):
        """Straight on until the cannon's prompt. The shop's is up nearly everywhere in the tent, but not at its door."""
        up = getattr(self.detect, "prompt_up", None) or (lambda: self._seen("cannon_prompt") is True)
        gone = [] if up() else [True]

        def stop(_walked):
            if up():
                return bool(gone)
            gone.append(True)
            return False
        self.walker.walk(tiles, *(keys or ("w",)), stop=stop)
        self.controller.wait(self.SETTLE_MS / 1000)
        return self._seen("cannon_prompt") is True

    SHOT_S, SHOTS = 0.6, 3  # so long the cannon's prompt may stay up after E, and so often E is pressed on it

    def _shoot(self, name, i, step):
        """E on the cannon's prompt, which was read just now, until it is gone: then it flies. An E that got lost left the
        character standing there, and the flight's keys walked it off past the cannon. Returns when E was let go."""
        c, up = self.controller, getattr(self.detect, "prompt_up", None)
        for _ in range(self.SHOTS):
            c.tap("e", 0.1)
            fired = c.clock.now()
            if not up:
                return fired
            while up():
                if c.clock.now() - fired > self.SHOT_S:
                    break
                c.wait(0.01)
            else:
                return fired
            if self.detect("cannon_prompt") is not True:  # another one, shown in the flight
                return fired
            self.log.append("the cannon didn't fire; E once more")
        raise RouteFailed(name, i, step, "reset", f"the cannon didn't fire: E {self.SHOTS} times, and its prompt is still up")

    def _do_cannon(self, name, i, step, args):
        c = self.controller
        hold = self._keys(args["hold"]) if args["hold"] else ()
        # E also answers other prompts (a trade request on someone's hive pad): never press it blind
        if self.detect("cannon_prompt") is not True:
            raise RouteFailed(name, i, step, "reset", "cannon prompt not confirmed; E not pressed")
        self._shoot(name, i, step)
        with c.in_the_air():
            c.down(*hold)
            try:
                c.wait(args["deploy_after_ms"] / 1000)
                c.tap("space", 0.05, times=2, gap=0.05)
                c.wait(args["glide_ms"] / 1000)
                c.tap("space", 0.05)
            finally:
                c.up(*hold)
            self.walker.rotate(args.get("post_rotate", 0))
            c.wait(args.get("land_ms", 0) / 1000)

    def _do_fly(self, name, i, step, args):
        c = self.controller
        if self.detect("cannon_prompt") is not True:
            raise RouteFailed(name, i, step, "reset", "cannon prompt not confirmed; E not pressed")
        events = []
        for keys, start, hold in args["actions"]:
            keys = ("space",) if keys == "space" else self._keys(keys.split("+"))
            events.append((start, 1, keys))
            events.append((start + max(hold, 0.06), 0, keys))
        events.sort()
        t0 = self._shoot(name, i, step)
        with c.in_the_air():
            try:
                for at, down, keys in events:
                    c.wait(max(0.0, t0 + at - c.clock.now()))
                    (c.down if down else c.up)(*keys)
            finally:
                c.release_all()
            c.wait(args.get("land_ms", 3000) / 1000)

    def _press_names(self, k):
        return ("space",) if k == "space" else self._keys(k.split("+"))

    def _do_keys(self, name, i, step, args):
        """One with a jump or a parachute in it can't be cut in the middle and go on from there."""
        jumps = any(op[1] == "space" for op in args["ops"])
        with self.controller.in_the_air() if jumps else contextlib.nullcontext():
            self._keys_in_turn(args)

    def _keys_in_turn(self, args):
        c = self.controller
        if any(op[0] == "tiles" for op in args["ops"]):
            self.walker.refresh_speed()  # before any key is down; a timed-only sequence (a cannon
            # flight right after E) doesn't use the speed, and must not wait for the look
        # Natro's taps take no time; ours do, so the next timed wait is that much shorter. So does the look whether the
        # cannon has fired
        owed, self.owed = self.owed, 0.0
        try:
            for op in args["ops"]:
                if op[0] == "down":
                    c.down(*self._press_names(op[1]))
                elif op[0] == "up":
                    c.up(*self._press_names(op[1]))
                elif op[0] == "tap":
                    start = c.clock.now()
                    c.tap(self._press_names(op[1])[0], 0.03, times=op[2], gap=0.02)
                    owed += c.clock.now() - start
                elif op[0] == "tiles":
                    self.walker.cover(op[1])
                else:
                    c.wait(max(0.0, op[1] / 1000 - owed))
                    owed = max(0.0, owed - op[1] / 1000)
        finally:
            c.release_all()

    def _do_interact(self, name, i, step, args):
        # E answers whatever prompt is up (a trade request, a shop): only on a confirmed one
        if self.detect(args["detector"]) is not True:
            raise RouteFailed(name, i, step, args.get("on_fail", "reset"),
                              f"{args['detector']} not confirmed; E not pressed")
        if args.get("hold"):
            self.controller.down(*self._press_names(args["hold"]))
        if "cannon" in args["detector"]:
            fired = self._shoot(name, i, step)
            with self.controller.in_the_air():
                self.controller.wait(max(0.0, args.get("wait_ms", 1500) / 1000 - (self.controller.clock.now() - fired)))
            self.owed = max(0.0, self.controller.clock.now() - fired - args.get("wait_ms", 1500) / 1000)
            return
        self.controller.tap("e", 0.1)
        self.controller.wait(args.get("wait_ms", 1500) / 1000)

    def _do_orient(self, name, i, step, args):
        c = self.controller
        detector = args["detector"]
        score_of = getattr(self.detect, "value", self.detect)
        turns = args.get("max_turns", 8)
        press = args.get("presses", 1)
        good, floor = args.get("good", 0.9), args.get("min_score", 0.6)
        settle = args.get("settle_ms", 350) / 1000
        scores = []
        for k in range(turns):
            if k:
                self.walker.rotate(press)
                self.walker.zoom_out()
                c.wait(settle)
            v = score_of(detector)
            if v is None:
                self.log.append(f"orient {detector}: detector can't tell; camera left as it is")
                if k:
                    self.walker.rotate(-press * k)
                return
            v = float(v)
            scores.append(v)
            if v >= good:
                return self._best_of_good(v, score_of, detector, press, good, settle, look_back=k == 0)
        best = max(range(len(scores)), key=scores.__getitem__)
        # One way should stand out: with contrast 3, the best must score 3 times the next best
        others = [v for n, v in enumerate(scores) if n != best]
        clear = scores[best] >= floor and scores[best] >= args.get("contrast", 0) * max(others, default=0.0)
        found = scores[best]
        if not clear:  # nothing convincing: leave the camera the way it started
            best = 0
        back = best - (len(scores) - 1)  # we're on the last direction tried
        self.walker.rotate(press * back)
        self.walker.zoom_out()
        c.wait(settle)
        if not clear:
            raise RouteFailed(name, i, step, args.get("on_fail", "retry"),
                              f"{detector} best score {found:.2f}, next {max(others, default=0.0):.2f}: not clear")

    def _best_of_good(self, here, score_of, detector, press, good, settle, look_back):
        """The camera faces a good way. The ways beside it can be as good (2026-12-23: from one side of the pad two
        looked dark, the first was an eighth off, and the character ended up behind Black Bear): turn to the best of
        them, of equal ones to the middle one. look_back: the way before this one hasn't been looked at."""
        scores, at = {0: here}, 0
        for way in (1, -1) if look_back else (1,):
            for n in (way, 2 * way):
                self.walker.rotate(press * (n - at))
                self.walker.zoom_out()
                at = n
                self.controller.wait(settle)
                v = score_of(detector)
                if v is None or v < good:
                    break
                scores[n] = v
        best = max(scores.values())
        ways = sorted(n for n, v in scores.items() if v >= best - 0.01)
        self.walker.rotate(press * (ways[len(ways) // 2] - at))
        self.walker.zoom_out()
        self.controller.wait(settle)

    def _do_confirm(self, name, i, step, args):
        c = self.controller
        detector = args["detector"]
        poll = args.get("poll_ms", self.POLL_MS) / 1000
        end = c.clock.now() + args["timeout_s"]
        while True:
            seen = self._seen(detector)
            if seen is True:
                return
            if seen is None:
                self.log.append(f"confirm {detector}: detector can't tell; carrying on unchecked")
                return
            if c.clock.now() >= end:
                raise RouteFailed(name, i, step, args.get("on_fail", "reset"),
                                  f"{detector} not confirmed within {args['timeout_s']} s")
            c.wait(min(poll, max(0.0, end - c.clock.now())))
