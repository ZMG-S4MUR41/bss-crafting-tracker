"""Gather patterns: one cycle of moves in field directions that ends where it started.

A move is (direction, tiles) where direction is an abstract name from movement.Directions
(away_fb, toward_fb, away_lr, toward_lr) or a pair of them for a diagonal, measured along the
diagonal. Positions are (x, y) in tiles: x on the left-right axis (away_lr positive), y on the
front-back axis (away_fb positive). The geometry here is this project's own.
"""

import math

SIZES = {"XS": 0.25, "S": 0.5, "M": 1.0, "L": 1.5, "XL": 2.0}

AXIS = {
    "away_fb": (0, 1), "toward_fb": (0, -1), "away_lr": (1, 0), "toward_lr": (-1, 0),
    "forward": (0, 1), "back": (0, -1), "right": (1, 0), "left": (-1, 0),
}


def _scale(size):
    if isinstance(size, str):
        try:
            return SIZES[size]
        except KeyError:
            raise ValueError(f"unknown size {size!r}; use one of {', '.join(SIZES)}") from None
    return float(size)


def _reps(reps):
    if reps < 1:
        raise ValueError(f"reps must be at least 1, got {reps}")
    return int(reps)


def snake(size="M", reps=3):
    """Side-to-side sweeps stepping toward the front, then the same stepping back.

    Sweeps alternate away_lr / toward_lr; an even number of sweeps (2 x reps) brings x back to 0.
    """
    s, reps = _scale(size), _reps(reps)
    sweep, step = 7 * s, 1.5 * s
    moves = []
    for i in range(2 * reps):
        moves.append(("away_lr" if i % 2 == 0 else "toward_lr", sweep))
        moves.append(("toward_fb" if i < reps else "away_fb", step))
    return moves


QUADRANTS = ((1, 1), (-1, 1), (-1, -1), (1, -1))


def squares(size="M", reps=3):
    """Growing squares with one corner on the start, each in the next quadrant round the start."""
    s, reps = _scale(size), _reps(reps)
    moves = []
    for k in range(1, reps + 1):
        side = 2.5 * s * k
        sx, sy = QUADRANTS[(k - 1) % 4]
        fb = "away_fb" if sy > 0 else "toward_fb"
        lr = "away_lr" if sx > 0 else "toward_lr"
        back_fb = "toward_fb" if sy > 0 else "away_fb"
        back_lr = "toward_lr" if sx > 0 else "away_lr"
        moves += [(fb, side), (lr, side), (back_fb, side), (back_lr, side)]
    return moves


def corner_x_snake(size="M", reps=2):
    """An X: corner to opposite corner along each diagonal through the start, then a snake."""
    s = _scale(size)
    arm = 4 * s
    moves = []
    for a, b in ((("away_fb", "away_lr"), ("toward_fb", "toward_lr")),
                 (("away_fb", "toward_lr"), ("toward_fb", "away_lr"))):
        moves += [(a, arm), (b, 2 * arm), (a, arm)]
    return moves + snake(size, reps)


def stationary(size="M", reps=1):
    """Stand still: the sprinkler and bees do the work."""
    return []


PATTERNS = {"snake": snake, "squares": squares, "corner_x_snake": corner_x_snake,
            "stationary": stationary}


def get_pattern(name, size="M", reps=3):
    try:
        fn = PATTERNS[name]
    except KeyError:
        raise ValueError(f"unknown pattern {name!r}; use one of {', '.join(PATTERNS)}") from None
    return fn(size, reps)


def _vector(direction, tiles):
    names = (direction,) if isinstance(direction, str) else tuple(direction)
    if not 1 <= len(names) <= 2:
        raise ValueError(f"a move has one or two directions, got {direction!r}")
    vx = vy = 0
    for n in names:
        if n not in AXIS:
            raise ValueError(f"unknown direction {n!r}")
        vx, vy = vx + AXIS[n][0], vy + AXIS[n][1]
    norm = math.hypot(vx, vy)
    if norm == 0:
        raise ValueError(f"directions cancel out: {direction!r}")
    return vx / norm * tiles, vy / norm * tiles


def points(moves, start=(0.0, 0.0)):
    """Every corner of the path, starting point included."""
    x, y = start
    out = [(x, y)]
    for direction, tiles in moves:
        dx, dy = _vector(direction, tiles)
        x, y = x + dx, y + dy
        out.append((x, y))
    return out


def displacement(moves):
    """(x, y) tiles from the start of the cycle to its end; ~0 for a good pattern."""
    return points(moves)[-1]


def bounding_box(moves):
    """(min_x, min_y, max_x, max_y) in tiles around the start."""
    pts = points(moves)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def fits_field(moves, length, width, offset=(0.0, 0.0), margin=0.0):
    """Whether the pattern stays inside a field length (front-back) x width (left-right) in tiles.

    offset is where the pattern starts, as a fraction of width and length from the centre
    (the sprinkler offset, each -0.5..0.5); margin keeps that many tiles clear of the edge.
    """
    x0, y0, x1, y1 = bounding_box(moves)
    cx, cy = offset[0] * width, offset[1] * length
    half_w, half_l = width / 2 - margin, length / 2 - margin
    return (cx + x0 >= -half_w - 1e-9 and cx + x1 <= half_w + 1e-9
            and cy + y0 >= -half_l - 1e-9 and cy + y1 <= half_l + 1e-9)


def run_pattern(walker, directions, moves, leave=None):
    """Walk one cycle of the pattern. leave() is asked before every move: a reason ends the cycle there, with a straight
    walk back to where it began. Returns that reason, else None."""
    for i, (direction, tiles) in enumerate(moves):
        why = leave() if leave else None
        if why:
            x, y = displacement(moves[:i])
            for far, there, back in ((x, "away_lr", "toward_lr"), (y, "away_fb", "toward_fb")):
                if abs(far) >= 0.25:
                    walker.walk(abs(far), *directions.keys(back if far > 0 else there))
            return why
        walker.walk(tiles, *directions.keys(direction))
    return None
