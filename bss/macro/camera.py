"""The game's camera: where a spot on the ground shows in the picture.

Worked out on 2026-12-23 from the tiles of the fields in some 400 pictures; it fits them to a tenth of a tile. The view is
70 degrees high. All the way out the camera hangs BACK tiles from a point UP tiles above the flowers the character
stands on, and looks at that point. How far it looks down is up to the game: 22.9 degrees after a respawn, 20.0 after
joining, anything once a player has moved it. So Walker.level() sets it to TILT before anything is measured in a picture.

Something behind the camera (a wall, a hedge) pushes it closer. The point it looks at stays the same.
"""

import math
from collections import namedtuple

LENS = 0.5 / math.tan(math.radians(35))  # from the eye to the picture, in heights of the picture
BACK, UP = 14.975, 0.595
TILT = 20.0
OVERHEAD = 80.0  # as far down as the game lets it look: like a map, with the character in the middle of the picture

# All in heights of the picture and tiles. A spot x tiles to the right and `far` tiles away shows at
# (middle + scale * x / far, horizon + drop / far). `here` is how far the character is away in that sense, and `level`
# takes the difference to it into tiles ahead: ahead = far - here.
View = namedtuple("View", "horizon drop scale here")


def view(above=0.0, tilt=TILT, back=BACK):
    """What a picture shows of everything that is `above` tiles higher than the flowers."""
    t = math.radians(tilt)
    sin, cos, tan = math.sin(t), math.cos(t), math.tan(t)
    down = UP - above + back * sin
    return View(0.5 - LENS * tan, LENS * down / cos ** 2, LENS / cos, back * cos + down * tan)
