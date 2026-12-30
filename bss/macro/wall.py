"""Has the character come to a stop at a wall? Told from the ground: while it walks, everything in the picture moves.

The routes walk against walls on purpose, to line up on them, and by the clock: a few tiles more than it can be, so that
the character surely gets there. What is too much is time standing still. A Wall watches thinned pictures while the keys
are down, and says so once the view has stood still for a while.

A stop too early loses the way, so whatever it can't tell counts as walking on:
  only places with an edge in them count: a blue sky or a dark hive looks the same wherever one walks;
  bees, tokens and snow move while the character stands, so a part of the view that stood still is enough;
  what is on the screen itself, and the character with its bag, stands still while the ground moves: left out;
  two pictures that are the same to the last point are the game hanging, not a wall.

First tried with half a second of standing still, on pictures of 150 walks, 10 a second (2026-12-27: six recordings, by day and at night). It says so within 2
seconds of the character's stop in 13 of them, and was wrong in 2: along the bare slope beside Pine Tree, whose edge
looks the same wherever one is on it, and backing into a hive, where the camera is in the dark a second before the
character is at the wall. So a route may only listen to it from the point on where the wall
surely is when all went as it should (stop_at_wall's "least"); then it only decides whether to walk on for longer."""

import functools

STEP = 6  # only every sixth point of every ROWS'th line of the picture is looked at: 2 thousandths of a second
ROWS = 30
EDGE = 16  # brightness (0 to 255) from one point to the next that makes an edge
SAME = 10  # a point changed by less: still
BLOCK_X, BLOCK_ROWS = 32, 6  # points and rows of one block of the view: 192 x 180 pixels
LEAST_EDGES, MOST_EDGES = 4, 12  # points with an edge a block must have to say anything, and as many as are looked at
MOVED = 0.25  # of a block's edges that have changed: it moved
# At 1920x1009, from the window's nearest side: what is on the screen itself, and the character with its bag and bees
COVERED = ((0, 0, 340, 440), (0, 440, 290, 1009), (650, 0, 1260, 130), (690, 860, 1360, 1009), (1555, 630, 1920, 1009),
           (1420, 0, 1920, 520), (640, 330, 1280, 1009))


class Wall:
    """Asked again and again while the keys are down (walked: seconds of it so far): True once it stands still.
    look() gives a picture (a capture Frame) or None."""

    EVERY = 0.04    # seconds from one picture to the next
    STILL_S = 0.2  # so long the same parts of the view must not have moved, in at least LOOKS pictures: 1.4 tiles
    LOOKS = 3
    LEAST_SHARE = 0.45  # of the parts with something to see in them
    LEAST_BLOCKS = 4

    def __init__(self, look, now):
        self.look, self.now = look, now
        self.first = None  # (time, rows, {block: [(row, x, brightness)]}) of the picture the others are held against
        self.last = None   # the rows of the picture before
        self.alive = set()  # the blocks that have moved in this walk: a menu left open never does
        self.looks, self.next = 0, 0.0

    def __call__(self):
        now = self.now()
        if now < self.next:
            return False
        frame = self.look()
        self.next = self.now() + self.EVERY
        return frame is not None and self.stands(now, thinned(frame))

    def stands(self, t, rows):
        """One more picture, taken at t. Has the view stood still for long enough?"""
        if rows == self.last:  # the game hangs: as if there had been no picture, but the time doesn't count either
            self.first = None
            return False
        self.last = rows
        if self.first is None or len(rows) != len(self.first[1]) or len(rows[0]) != len(self.first[1][0]):
            return self.begin(t, rows)
        began, _rows, blocks = self.first
        for block, edges in list(self.still.items()):
            if sum(abs(rows[y][x] - v) >= SAME for y, x, v in edges) >= MOVED * len(edges):
                del self.still[block]
                self.alive.add(block)
        self.looks += 1
        if len(self.alive & set(self.still)) < max(self.LEAST_BLOCKS, self.LEAST_SHARE * len(self.alive & set(blocks))):
            return self.begin(t, rows)
        return self.looks >= self.LOOKS and t - began >= self.STILL_S

    def picture(self):
        frame = self.look()
        return frame and thinned(frame)

    def same(self, before, after):
        """Whether it stands where it did, from a picture before and one after a walk: who is stuck from the first step on
        never sees anything move, and that isn't enough for stands (at the edge of the cannon's platform, 2026-12-30)."""
        if not before or not after or len(before) != len(after) or len(before[0]) != len(after[0]):
            return False
        blocks = edges_of(before)
        still = sum(sum(abs(after[y][x] - v) >= SAME for y, x, v in edges) < MOVED * len(edges) for edges in blocks.values())
        return still >= max(self.LEAST_BLOCKS, self.LEAST_SHARE * len(blocks))

    def begin(self, t, rows):
        blocks = edges_of(rows)
        self.first, self.still, self.looks = (t, rows, blocks), dict(blocks), 0
        return False


def thinned(frame):
    """Some points of the picture, as rows of their brightness (the green in them)."""
    line = frame.width * 4
    return [bytes(frame.bgra[y * line + 1:(y + 1) * line:4 * STEP]) for y in range(ROWS // 2, frame.height, ROWS)]


@functools.lru_cache(maxsize=4)
def _open(wide, high):
    """For every row of a thinned picture of that size the parts of it that are looked at: [(first point, end)]."""
    points, height = wide * STEP, high * ROWS
    hidden = []  # what is on the screen is measured from the side it sticks to, or from the middle
    for left, top, right, bottom in COVERED:
        by = 0 if right <= 600 else points - 1920 if left >= 1400 else (points - 1920) // 2
        down = height - 1020 if bottom > 1000 else 0
        hidden.append(((left + by) // STEP - 1, top + down * (top > 600), -(-(right + by) // STEP), bottom + down))
    out = []
    for y in range(high):
        at, spans, x = y * ROWS + ROWS // 2, [], 0
        for a, b in sorted((a, b) for a, top, b, bottom in hidden if top <= at < bottom):
            if a > x:
                spans.append((x, a))
            x = max(x, b)
        out.append(spans + [(x, wide - 1)] * (x < wide - 1))
    return out


def edges_of(rows):
    """{block: [(row, x, brightness)]} of the blocks of the view that have enough edges in them."""
    found = {}
    for y, (row, spans) in enumerate(zip(rows, _open(len(rows[0]), len(rows)))):
        for a, b in spans:
            for x, (v, w) in enumerate(zip(row[a:b], row[a + 1:b + 1]), a):
                if not -EDGE < v - w < EDGE:
                    found.setdefault((y // BLOCK_ROWS, x // BLOCK_X), []).append((y, x, v))
    return {block: edges[::max(1, len(edges) // MOST_EDGES)] for block, edges in found.items()
            if len(edges) >= LEAST_EDGES}
