"""The sprinklers there are: how many of each may stand, and where they go.

Basic Sprinkler and Supreme Saturator are one press. Of the others two to four stand together, a few steps apart, each
placed in the middle of a jump: the distances, the jumps and what is done when the game refuses one are Natro Macro's
(nm_setSprinkler and nm_JumpSprinkler in submacros/natro_macro.ahk, v1.1.2, GPL-3.0). Natro begins at the spot with the
first one; here the middle of all of them is at the spot. Not yet tried in the game: the player has a Saturator.

Places are (x, y) in tiles, x to the right and y away from the camera.
"""

from bss.macro.leash import fit

NAMES = {"none": "None", "basic": "Basic Sprinkler", "silver": "Silver Soakers", "golden": "Golden Gushers",
         "diamond": "Diamond Drenchers", "supreme": "Supreme Saturator"}
SEEN = "supreme"  # the only one whose look is known, so that it can be found in the picture (sprinkler.py)
APART = 4.5       # tiles: Natro walks 1000 ms at movespeed 18
# From the first one on, as Natro places them unless its spot is at the far end or on the left
STEPS = {"silver": ((0, 0), (0, 1)), "golden": ((0, 0), (0, 1), (-1, 1)),
         "diamond": ((0, 0), (0, 1), (-1, 1), (-1, 0))}
# Seconds from the jump to the press of the key: to begin with, how much more or less after a refusal, least and most
HOLD_S, HOLD_STEP_S, HOLD_LEAST_S, HOLD_MOST_S = 0.2, 0.05, 0.1, 0.5
TRIES = 3         # jumps for one sprinkler


def group(kind):
    """Where the sprinklers go, seen from the middle of them all; empty for the types that are one press."""
    steps = STEPS.get(kind, ())
    middle = [sum(s[axis] for s in steps) / len(steps) for axis in (0, 1)] if steps else ()
    return [tuple(APART * (v - m) for v, m in zip(s, middle)) for s in steps]


def middle_for(places, spot, turns, edges):
    """Where in the field the middle of these places belongs: at the spot, or just so far further in that none of them
    comes near the field's edge. turns: camera presses to the right from the field's view; edges as leash.Leash has
    them."""
    xs, ys = zip(*places)
    return fit(spot, (min(xs), min(ys), max(xs), max(ys)), (0.0, 0.0), turns, edges)


class Jump:
    """A jump with the sprinkler's key pressed on the way up. What the game says to one press changes the next."""

    def __init__(self):
        self.hold = HOLD_S

    def press(self, controller, key):
        controller.down("space")
        try:
            controller.wait(self.hold)
            controller.tap(key, 0.05)
        finally:
            controller.up("space")

    def refused(self, why):
        """ "field": too high above it; "close": not high enough over the last one."""
        self.hold = max(HOLD_LEAST_S, self.hold - HOLD_STEP_S) if why == "field" else \
            min(HOLD_MOST_S, self.hold + HOLD_STEP_S)
