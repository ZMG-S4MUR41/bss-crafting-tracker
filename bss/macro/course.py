"""Which token to walk to next, while a gather pattern runs.

From straight above (camera.OVERHEAD) the tokens round the character show in every picture (tokens.py). Here they are
remembered at their places seen from the sprinkler, and the one that is worth most for the way there and back is
picked; leash.WalkingHands walks to it and goes on with the pattern where it was. Nothing in here looks at the screen or
presses a key.

Tokens go first, but the pattern has to stay alive, as most pollen comes from walking all over the field. And what looks
like a token may be none. So every token is worth only so many tiles, the detours have a purse that the pattern's own
steps fill, and no place is walked to twice in a row. A wrong one costs a few steps.

Nobody can see how old a token is. Those of the bees' abilities stay for some 4 to 20 seconds, so what is near and what
lies on the way comes first by its price, and nothing waits for later.
"""

import math

from bss.macro.tokens import GROUP

# What a token is worth. TILES_EACH for every point is the most it may cost, in tiles walked more than the pattern alone
TILES_EACH = 2.5
WORTH = {"link": 8, "ticket": 6, "gumdrop": 5.5, "morph": 5.5, "treat": 4.5, "blueberry": 4, "strawberry": 4,
         "sunflower_seed": 4, "pineapple": 4, "honey": 3.5, "white": 3, "other": 2}
HIVES = {"blue": {"blue": 7, "blueberry": 5, "red": 1},
         "red": {"red": 7, "strawberry": 5, "blue": 1},
         "white": {"white": 7, "pineapple": 5, "sunflower_seed": 5, "blue": 2, "red": 2},
         "mixed": {"blue": 6, "red": 6, "white": 5}}
WISH = 20  # more for what a quest needs: before everything else, however far

ASIDE = 12.0     # tiles; the furthest from the pattern's own way that a detour leads
PURSE = 24.0     # tiles; the most that may be saved up for detours, one there and back
EARNS = 1.0      # tiles for the purse from every tile of the pattern: at most about half of the walking is detours
TOUCH = 0.75     # tiles; walked past that near, it is taken. The game takes them from about 1 tile
STEP = 2.0       # tiles; so short a detour is worth one unsure glimpse
SAME = 1.25      # tiles; two glimpses this close together are of one token
SURE, UNSURE = 0.9, 0.3  # so sure, one glimpse is enough for any detour; and less than that is no glimpse at all
FORGET_S = 3.0   # not seen for so long, it is gone
MISSED, NEAR = 4, (1.5, 8.0)  # so many pictures in a row without it are enough, when it lay that near: closer the
#                               character hides it, further off it may be outside the picture
AGAIN_S = 8.0    # so long a place is left alone after a visit, and AGAIN times longer after each more within KEPT_S:
AGAIN, KEPT_S = 4, 60.0  # what still looks like a token there is a flower


def worth(kind, hive, wish):
    """What a token of that kind (tokens.KINDS) is worth to that hive, or else one of its group (tokens.GROUP); 0: not
    walked to. wish: the kinds or groups a quest needs."""
    of, group = {**WORTH, **HIVES.get(hive, HIVES["mixed"])}, GROUP.get(kind, kind)
    return of.get(kind, of.get(group, of["other"])) + (WISH if wish and (kind in wish or group in wish) else 0)


def way(a, b):
    """Tiles walked from a to b: the keys lead in eight directions."""
    x, y = sorted((abs(a[0] - b[0]), abs(a[1] - b[1])))
    return y + (math.sqrt(2) - 1) * x


def rejoin(place, base, ahead):
    """Where the pattern's way, from base on by `ahead`, is nearest to a place: (which share of it that is, the spot)."""
    length = ahead[0] ** 2 + ahead[1] ** 2
    share = ((place[0] - base[0]) * ahead[0] + (place[1] - base[1]) * ahead[1]) / length if length > 1e-9 else 0.0
    share = max(0.0, min(1.0, share))
    return share, (base[0] + share * ahead[0], base[1] + share * ahead[1])


class Spot:
    """A token at its place seen from the sprinkler."""

    def __init__(self, place, t):
        self.place, self.last = place, t
        self.votes, self.sure, self.times, self.missed = {}, 0.0, 0, 0
        self.counted = None  # the kind it was put down as in Course.counts

    def glimpse(self, kind, place, sure, t):
        """The newest place counts: it was seen from the nearest, and the count of steps may have changed."""
        self.votes[kind] = self.votes.get(kind, 0.0) + sure
        self.place, self.last, self.sure = place, t, max(self.sure, sure)
        self.times, self.missed = self.times + 1, 0

    @property
    def kind(self):
        return max(self.votes, key=self.votes.get)

    @property
    def known(self):
        """Honey only at the second glimpse: gold numbers drift on and gold beams are gone by then."""
        return self.times > 1 or self.sure >= SURE and self.kind != "honey"


class Course:
    """hive: "blue" | "red" | "white" | "mixed". wish: the kinds a quest needs, or None. One for a stay in a field."""

    def __init__(self, hive="blue", wish=None):
        self.hive, self.wish = hive, wish
        self.spots, self.been = [], []  # been: [place, left alone until, visits, the last one]
        self.purse, self.tiles = PURSE, 0.0
        self.target = None
        self.counts = {}  # kind -> [seen, gone to, taken on the pattern's way]

    # -- what is known
    def saw(self, tokens, here, t):
        """A picture of time t, taken from `here`: [(kind, place, sure)], all of them seen from the sprinkler."""
        found, new = set(), []
        for kind, place, sure in sorted(tokens, key=lambda token: -token[2]):
            if sure < UNSURE:
                continue
            near = [s for s in self.spots if s not in found and math.dist(s.place, place) <= SAME]
            if near:
                spot = min(near, key=lambda s: math.dist(s.place, place))
            elif self._left_alone(place, t) or any(math.dist(s.place, place) <= SAME for s in found):
                continue
            else:
                spot = Spot(place, t)
                new.append(spot)
            spot.glimpse(kind, place, sure, t)
            found.add(spot)
            if spot.known:
                self._count(spot)
        for spot in self.spots:
            if spot not in found and NEAR[0] < math.dist(spot.place, here) < NEAR[1]:
                spot.missed += 1
        self.spots = [s for s in self.spots + new if s.missed < MISSED and t - s.last <= FORGET_S]
        self.been = [b for b in self.been if t - b[3] < KEPT_S or t < b[1]]

    def moved(self, by):
        """The count of steps was put right by so much: what was seen lately was seen from there."""
        for spot in {*self.spots, *([self.target] if self.target else [])}:
            spot.place = spot.place[0] + by[0], spot.place[1] + by[1]
        for visit in self.been:
            visit[0] = visit[0][0] + by[0], visit[0][1] + by[1]

    def _left_alone(self, place, now):
        return any(now < until and math.dist(at, place) <= SAME for at, until, _n, _last in self.been)

    def _visited(self, spot, now):
        """Not again to that place for a while, whether or not there was anything."""
        self.spots = [s for s in self.spots if s is not spot]
        old = next((b for b in self.been if math.dist(b[0], spot.place) <= SAME), None)
        visits = old[2] + 1 if old else 1
        self.been = [b for b in self.been if b is not old]
        self.been.append([spot.place, now + AGAIN_S * AGAIN ** (min(visits, 4) - 1), visits, now])

    def _count(self, spot, what=0):
        if not spot.counted:
            spot.counted = spot.kind
            self.counts.setdefault(spot.counted, [0, 0, 0])[0] += 1
        self.counts[spot.counted][what] += bool(what)

    # -- while it walks
    def walked(self, tiles, here, now, detour):
        """So many tiles more, to `here`: takes what lay there off the list."""
        if detour:
            self.purse, self.tiles = self.purse - tiles, self.tiles + tiles
        else:
            self.purse = min(PURSE, self.purse + EARNS * tiles)
        for spot in [s for s in self.spots if s is not self.target and math.dist(s.place, here) <= TOUCH]:
            if spot.known:
                self._count(spot, 2)
            self._visited(spot, now)

    def next(self, now, here, base, ahead, may):
        """The token to walk to from `here`, or None. The pattern goes on from base by `ahead` (0, 0: from base, nobody
        knows where to). may(place): whether the character may go there."""
        length = way((0.0, 0.0), ahead)

        def left(place):
            """Tiles from there until the pattern is where it wants to be."""
            share, back = rejoin(place, base, ahead)
            return way(place, back) + (1 - share) * length
        best, most, passed = None, 0.0, rejoin(here, base, ahead)[0]
        for spot in self.spots:
            share, back = rejoin(spot.place, base, ahead)
            off = math.dist(spot.place, back)
            if now - spot.last > FORGET_S or off > ASIDE or not may(spot.place):
                continue
            if off <= TOUCH / 2 and share > passed:
                continue  # the pattern walks over it anyway
            more = way(here, spot.place) + left(spot.place) - left(here)
            if more > self.purse or more > STEP and not spot.known:
                continue
            gain = worth(spot.kind, self.hive, self.wish) * spot.sure - more / TILES_EACH
            if gain > most:
                best, most = spot, gain
        return best

    def set_out(self, spot):
        self.target = spot

    def there(self):
        """Whether the token it is walking to still seems to be there."""
        return any(s is self.target for s in self.spots)

    def arrived(self, now):
        """At the token, or it has given up on it."""
        self._count(self.target, 1)
        self._visited(self.target, now)
        self.target = None

    def resumed(self, tiles):
        """Back on the pattern's way, that many tiles further along it: those weren't a detour."""
        self.purse, self.tiles = min(PURSE, self.purse + tiles), max(0.0, self.tiles - tiles)

    def report(self):
        """For the log: known tokens seen, gone to and taken on the way, the tiles spent, and the same for each kind."""
        seen, gone, passed = (sum(c[i] for c in self.counts.values()) for i in range(3))
        return {"seen": seen, "gone_to": gone, "on_the_way": passed, "tiles": round(self.tiles),
                "kinds": {kind: f"{c[1] + c[2]} of {c[0]}" for kind, c in sorted(self.counts.items())}}
