"""From one field straight on to the next, without standing at the hive in between (asked for on 2026-12-29).

After a visit for mobs the way home, the look at the quests there and the way out again took over a minute, most often for
another field with the same mobs. Two ways save that:

  a hop      where the fields lie side by side, or the next one below: a few tiles on foot, from middle to middle. The end
             needn't be exact, as every visit begins with a look for the field's middle (middle.py).
  the row    everywhere else: the field's own way home, but only as far as the row of hives, then on to the cannon without
             looking for the own pad.

Tiles are in our own way of facing, with the hives behind: x to the right, y away from the hives."""

import math

from bss.macro.engine import TaskFailed

# (from, to): (where the other field's middle is, seen from this one's; the corners of the way there).
# The three up by the cannon wall stand in each other's pictures (outline.py's maps); the others are from their places on
# the game's map. Each is walked one way after the other, sideways first unless a corner says otherwise.
HOPS = {
    ("Cactus", "Pumpkin"): ((0, 20), [(0, 20)]),
    ("Pumpkin", "Cactus"): ((0, -20), [(0, -20)]),
    ("Pine Tree", "Pumpkin"): ((35, 0), [(35, 0)]),
    ("Pumpkin", "Pine Tree"): ((-35, 0), [(-35, 0)]),
    ("Pine Tree", "Cactus"): ((35, -20), [(15, 0), (15, -20), (35, -20)]),
    ("Cactus", "Pine Tree"): ((-35, 20), [(-20, 0), (-20, 20), (-35, 20)]),
    ("Strawberry", "Spider"): ((28, 0), [(28, 0)]),
    ("Spider", "Strawberry"): ((-28, 0), [(-28, 0)]),
    ("Spider", "Bamboo"): ((37.5, 5), [(0, 5), (37.5, 5)]),
    ("Bamboo", "Spider"): ((-37.5, -5), [(-37.5, 0), (-37.5, -5)]),
}
AT_WALL = 45  # tiles to the ramp's side at most, where a way home doesn't say how far from it it comes out
TRIES = 2     # a hop that ended somewhere else so often isn't taken again in this run


class Astray(TaskFailed):
    """A hop didn't end in the field it leads to."""


def hop(here, there):
    """{"by": the steps from this field's middle, "ends": the other's middle seen from the last of them}, or None."""
    found = HOPS.get((here, there))
    if not found:
        return None
    (x, y), by = found
    return {"by": by, "ends": (x - by[-1][0], y - by[-1][1])}


def walk(ctx, by, start=(0.0, 0.0)):
    """Walk these corners from `start`, all of them seen from the middle of the field it begins in."""
    x, y = start
    for to_x, to_y in by:
        for tiles, right, left in ((to_x - x, "d", "a"), (to_y - y, "w", "s")):
            if abs(tiles) >= 0.25:
                ctx.walker.walk(abs(tiles), right if tiles > 0 else left)
        x, y = to_x, to_y


def home_as_far_as_the_row(route):
    """(how many steps of a way home lead to the row of hives, how many tiles from the ramp it comes out there), or None
    when it ends some other way."""
    last = route["steps"][-1]
    if "to_pad" in last and "from_ramp" in last["to_pad"]:
        return len(route["steps"]) - 1, last["to_pad"]["from_ramp"]
    if last.get("route") == "hive_from_ramp":
        return len(route["steps"]) - 1, AT_WALL
    return None


def slot_for(tiles):
    """The hive from which it is at least so far to the ramp: every way out begins with the walk there from the own one."""
    return min(6, max(1, math.ceil((tiles + 5) / 9.2)))
