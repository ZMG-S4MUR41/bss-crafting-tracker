"""From one field straight on to the next, without standing at the hive in between (asked for on 2026-12-29).

After a visit for mobs the way home, the look at the quests there and the way out again took over a minute, most often for
another field with the same mobs. Two ways save that:

  a hop      where the fields lie side by side, or the next one below: a few tiles on foot, from middle to middle. The end
             needn't be exact, as every visit begins with a look for the field's middle (middle.py).
  the row    everywhere else: the field's own way home, but only as far as the row of hives, then on to the cannon without
             looking for the own pad.

Tiles are in our own way of facing, with the hives behind: x to the right, y away from the hives."""


from bss.macro.engine import TaskFailed

# (from, to): (where the other field's middle is, seen from this one's; the corners of the way there).
# Measured in the game on 2026-12-29. Each is walked one way after the other, sideways first. Strawberry, Spider and Bamboo
# have a rim that only a jump gets over. No way from Bamboo to Blue Flower: it got stuck at that rim, and as both have the
# same flowers it took the one for the other.
HOPS = {
    ("Cactus", "Pumpkin"): ((0, 20), [(0, 20)]),
    ("Pumpkin", "Cactus"): ((0, -20), [(0, -20)]),
    ("Pine Tree", "Pumpkin"): ((35, 0), [(35, 0)]),
    ("Pumpkin", "Pine Tree"): ((-35, 0), [(-35, 0)]),
    ("Pine Tree", "Cactus"): ((35, -20), [(15, 0), (15, -20), (35, -20)]),
    ("Cactus", "Pine Tree"): ((-35, 20), [(0, 20), (-35, 20)]),
    ("Strawberry", "Spider"): ((37, -3), [(13, 0, "d"), (37, 0)]),
    ("Spider", "Strawberry"): ((-37, 3), [(-14, 0, "a"), (-37, 0)]),
    ("Spider", "Bamboo"): ((39, 5), [(14, 0, "d"), (39, 0), (39, 5)]),
    ("Bamboo", "Spider"): ((-39, -5), [(-9, 0, "a"), (-39, 0), (-39, -5)]),
}
AGAINST = 3   # tiles more than up to a ledge, so that it surely stands against it
BEYOND = 4    # tiles from the foot of a ledge to where a jump on to it ends
LAND_S = 0.5  # until it stands again after that
AT_WALL = 20  # tiles to the ramp's side where the way home doesn't say it: from Rose, worked out on the map of test_routes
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
    """Walk these corners from `start`, all of them seen from the middle of the field it begins in. A corner with a key
    behind it is at the foot of a ledge that lies across the way there: the walk with that key comes last and ends against
    it, and a jump takes it up there, BEYOND further."""
    x, y = start
    for to_x, to_y, *ledge in by:
        ways = [(to_x - x, "d", "a"), (to_y - y, "w", "s")]
        if ledge and ledge[0] in "da":
            ways.reverse()
        for tiles, right, left in ways:
            key, against = right if tiles > 0 else left, AGAINST if ledge and ledge[0] in right + left else 0
            if abs(tiles) + against >= 0.25:
                ctx.walker.walk(abs(tiles) + against, key)
        x, y = to_x, to_y
        if ledge:
            step_up(ctx, *ledge)
            right, ahead = {"d": (1, 0), "a": (-1, 0), "w": (0, 1), "s": (0, -1)}[ledge[0]]
            x, y = x + right * BEYOND, y + ahead * BEYOND


def step_up(ctx, key):
    """On to the ledge it stands against. Only one jump: another one in the air would open the parachute."""
    c = ctx.controller
    ctx.walker.refresh_speed()
    with c.in_the_air():
        c.down(key)
        try:
            ctx.walker.jump()
            ctx.walker.cover(BEYOND)
        finally:
            c.up(key)
        c.wait(LAND_S)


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
    """The place on the row so far from the ramp, as a hive's number (2.5: between the second and the third). Every way out
    begins with the walk along the row from the own one's; pad k is 9.6 x k - 5.6 tiles from the ramp."""
    return (tiles + 5.6) / 9.6
