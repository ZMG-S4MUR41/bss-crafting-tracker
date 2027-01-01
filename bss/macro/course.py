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

What is worth most also depends on the buffs that are on (buffbar.py): a tenth Blue Boost that is fresh needs no more, one
that is about to end does. CHANGES says by how much. Where nothing is known of a buff, its tokens have their fixed values.

And on the field (asked for on 2026-12-29): a Blue Bomb takes pollen from blue flowers only, so in Rose it brings next to
nothing, whatever the hive. FLOWERS says for which tokens the field's flowers count, by_field how much.
"""

import math

from bss.macro.bubbles import BUBBLES, STAR_S
from bss.macro.buffbar import LASTS, Buffs
from bss.macro.coconuts import Coconuts, way
from bss.macro.outline import field_mix
from bss.macro.tokens import GROUP, WAYS

# What a token is worth. TILES_EACH for every point is the most it may cost, in tiles walked more than the pattern alone
TILES_EACH = 2.5
# Honey was 3.5 until 2026-12-30: two of three detours in Pine Tree went to it, and detours were a third of all walking.
WORTH = {"balloon": 10, "link": 8, "ticket": 6, "gumdrop": 5.5, "morph": 5.5, "treat": 4.5, "royal_jelly": 4.5, "blueberry": 4,
         "strawberry": 4, "sunflower_seed": 4, "pineapple": 4, "coconut": 4, "honey": 2, "white": 3, "other": 2,
         # Known by their icons since 2026-12-30. By what the wiki's "Ability Tokens" says of them: gifts and what gives
         # tokens or converts, then much pollen in the whole field, then some round the token, then what only helps in a
         # fight (Rage, Impale), needs a ball kicked (Fetch) or is for good and mostly full (Tabby Love). Surprise
         # Party is as much as a balloon by the user's wish: its balloons drop tokens (2026-12-30)
         "festive_gift": 7, "festive_blessing": 6, "surprise_party": 10, "gumdrop_barrage": 5.5, "pollen_haze": 5.5,
         "cheer": 5, "buzz_bomb": 5, "inferno": 5, "beamstorm": 5, "glitch": 5, "target_practice": 5, "fuzz_bombs": 4.5,
         "inspire": 4, "glob": 4, "flame_fuel": 3, "scratch": 3, "puppy_love": 3, "map_corruption": 3, "tabby_love": 2,
         "fetch": 1.5, "rage": 1, "impale": 1, "smiley": 2,
         # No tokens, but walked to like them while a blue hive's Pop Star is on (bubbles.py): each popped is 1 % more blue
         # pollen for the rest of it, and pollen at once; a golden one brings more. Below a Blue Bomb and a Blue Boost
         "bubble": 4.5, "gold_bubble": 6}
HIVES = {"blue": {"blue": 7, "blueberry": 5, "red": 1},
         "red": {"red": 7, "strawberry": 5, "blue": 1},
         "white": {"white": 7, "pineapple": 5, "sunflower_seed": 5, "blue": 2, "red": 2},
         "mixed": {"blue": 6, "red": 6, "white": 5}}
WISH = 20  # more for what a quest needs: before everything else, however far

# Token -> (the buff it gives, times its fixed value when that buff needs nothing, and when it needs it most; see need).
# What the buffs do is from the game's wiki ("Buffs & Debuffs", "Ability Tokens", 2026-12-27); how much that is worth
# in steps is our own opinion:
#   Boost: 1.2 times the pollen of its colour for each of 10 stacks, for 15 s. Not nothing when it is full: every 30th
#   Boost token calls a Pop Star, for those who have that. Focus: 3 % critical chance for each of 10, 20 s. Melody: twice
#   the critical power, 30 s, only one. Haste: a tenth more speed for each of 10, 20 s. Baby Love: twice the pollen, 30 s.
#   Inspire: more pollen for each of 50 stacks, but for 5 s only
CHANGES = {"blue_boost": ("blue_boost", 0.2, 1.35), "red_boost": ("red_boost", 0.2, 1.35),
           "white_boost": ("white_boost", 0.2, 1.35), "focus": ("focus", 0.3, 1.8), "melody": ("melody", 0.3, 2.2),
           "haste": ("haste", 0.3, 1.3), "baby_love": ("baby_love", 0.2, 3.0),
           "inspire": ("inspire", 0.3, 1.5)}
# Bombs take pollen from flowers of their colour only, and a Boost is for pollen of its colour only (the wiki's "Ability
# Tokens", 2026-12-29). So these go by the flowers of the field. Not in here: Focus, which is for all pollen, and Summon Frog,
# of which the wiki says nothing like that
FLOWERS = {"blue_bomb": "blue", "blue_boost": "blue", "blue": "blue", "red_bomb": "red", "red_boost": "red", "red": "red",
           "white_boost": "white", "blue_sync": "blue", "red_sync": "red", "bubble": "blue", "gold_bubble": "blue"}
# Without any flower of its colour such a token is worth so many times what it is to the hive: it still counts for what every
# so many tokens call, as the Pop Star. From so large a share of them on it is worth all of that, and at least so much
# even to a hive of the other colour. An opinion, as the values above
NO_FLOWERS, MOSTLY, AT_LEAST = 0.35, 0.5, 4.0
STACK = 0.75     # how much a buff with room for another stack needs one, with all of its time left; 1: more than anything
# Bombs collect a quarter more for each stack of Bomb Combo, which ends 5 s after the last one: times the fixed value
# without a combo, and with a full one
BOMBS, COMBO = ("blue_bomb", "red_bomb", "buzz_bomb", "bomb"), (0.9, 1.4)
# A Token Link takes all other tokens of the bees' abilities, wherever they lie: so much by itself, this share of what the
# others are worth, and at least and at most so much. Always less than what a quest needs
LINK = 3.0, 0.5, (4.0, 16.0)
# Percent of the bag, from where on pollen begins to be worth less and until where: then so many times the fixed value for
# the tokens that bring pollen, and for those that bring or make honey
FULL, POLLEN_THEN, HONEY_THEN = (75.0, 95.0), 0.6, 2.8
PACE = 6.75      # tiles a second, about: a buff that ends before it gets there can't be kept up any more
SAY_S = 120.0    # seconds between two lines in the log about a choice that the buffs changed

ASIDE = 12.0     # tiles; the furthest from the pattern's own way that a detour leads
PURSE = 24.0     # tiles; the most that may be saved up for detours, one there and back
EARNS = 1.0      # tiles for the purse from every tile of the pattern: at most about half of the walking is detours
TOUCH = 0.75     # tiles; walked past that near, it is taken. The game takes them from about 1 tile
STEP = 2.0       # tiles; so short a detour is worth one unsure glimpse
BESIDE = 1.0     # tiles more, to pick up another one on the way to a better one
MIDDLE = 1.2     # tiles; so near the sprinkler only what is sure counts: its own top, white with a golden hexagon, was
#                  taken for honey, a Surprise Party, Haste and a Token Link (2026-12-31)
SAME = 1.25      # tiles; two glimpses this close together are of one token
SURE, UNSURE = 0.9, 0.3  # so sure, one glimpse is enough for any detour; and less than that is no glimpse at all
FORGET_S = 3.0   # not seen for so long, it is gone
MISSED, NEAR = 2 * WAYS, (1.5, 8.0)  # so many pictures in a row without it are enough, when it lay that near: closer the
#                               character hides it, further off it may be outside the picture
AGAIN_S = 8.0    # so long a place is left alone after a visit, and AGAIN times longer after each more within KEPT_S:
AGAIN, KEPT_S = 4, 60.0  # what still looks like a token there is a flower
# The same for a bubble: it is a ball some 4 tiles across that bursts when it is touched, a new one may come where one was,
# and every picture is looked through for them
B_TOUCH, B_MISSED, B_AGAIN_S = 1.3, 3, 2.5


def need(buff, name):
    """0 to 1: how much a buff (buffbar.Buff) needs another token of its kind now. One stack more is worth the same at any
    count, but when it ends, all of them are lost."""
    lasts, most = LASTS[name]
    if not buff.stacks:
        return 1.0 if most == 1 else STACK
    ends = max(0.0, 1 - buff.left / lasts) if buff.left is not None else 0.0
    return min(1.0, (STACK if buff.stacks < most else 0.0) + buff.stacks / most * ends)


def by_field(kind, fixed, field):
    """What a token that is worth so much to the hive is worth in a field with those shares of red, blue and white flowers."""
    if not field or kind not in FLOWERS:
        return fixed
    there = min(1.0, field[("red", "blue", "white").index(FLOWERS[kind])] / MOSTLY)
    return NO_FLOWERS * fixed * (1 - there) + max(fixed, AT_LEAST) * there


def worth(kind, hive, wish, buffs=None, around=None, bag=None, field=None):
    """What a token of that kind (tokens.KINDS) is worth to that hive; 0: not walked to. wish: the kinds a quest needs.

    buffs: {name: buffbar.Buff} as they are when it gets there; around: the kinds of the other tokens lying about; bag:
    how full it is, in percent; field: the shares of red, blue and white flowers. None: not known. Without buffs only the
    values for hive and field count, and what a quest needs always has the hive's value on top of WISH."""
    of, group = {**WORTH, **HIVES.get(hive, HIVES["mixed"])}, GROUP.get(kind, kind)
    fixed = of.get(kind, of.get(group, of["other"]))
    if wish and (kind in wish or group in wish):
        return fixed + WISH
    fixed = by_field(kind, fixed, field)
    if not buffs:
        return fixed
    if kind == "link":
        if around is None:
            return fixed
        alone, share, (least, most) = LINK
        others = [k for k in around if k == "balloon" or k != "link" and GROUP.get(k, k) in ("blue", "red", "white")]
        return min(most, max(least, alone + share * sum(worth(k, hive, wish, buffs, None, bag, field) for k in others)))
    name, little, much = CHANGES.get(kind, (None, 1, 1))
    if name in buffs:
        fixed *= little + (much - little) * need(buffs[name], name)
    elif kind in BOMBS and "bomb_combo" in buffs:
        fixed *= COMBO[0] + (COMBO[1] - COMBO[0]) * buffs["bomb_combo"].stacks / LASTS["bomb_combo"][1]
    if bag is not None:
        full = min(1.0, max(0.0, (bag - FULL[0]) / (FULL[1] - FULL[0])))
        if kind in ("honey", "honey_mark"):
            fixed *= 1 + (HONEY_THEN - 1) * full
        elif group in ("blue", "red", "white", *BUBBLES):
            fixed *= 1 + (POLLEN_THEN - 1) * full
    return fixed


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
        self.ball = False  # a bubble: what lies under it is something else
        self.left_lying = False  # only its value without the buffs would have been worth the way

    def glimpse(self, kind, place, sure, t):
        """The newest place counts: it was seen from the nearest, and the count of steps may have changed. Two half sure
        glimpses of one token make it surer than either."""
        self.votes[kind] = self.votes.get(kind, 0.0) + sure
        self.place, self.last = place, t
        self.sure = max(self.sure, sure, min(SURE, 1 - (1 - min(1.0, self.sure)) * (1 - min(1.0, sure))))
        self.times, self.missed = self.times + 1, 0

    @property
    def kind(self):
        return max(self.votes, key=self.votes.get)

    @property
    def known(self):
        """Honey only at the second glimpse: gold numbers drift on and gold beams are gone by then."""
        return self.times > 1 or self.sure >= SURE and self.kind != "honey"


class Course:
    """hive: "blue" | "red" | "white" | "mixed". wish: the kinds a quest needs, or None. One for a stay in a field.
    buffs: whether the ones that are on count as well (buffed, bag). coconuts: whether it goes for falling ones too.
    field: the field's name, for its flowers. pollen: whether the stay is for pollen: only then does a blue hive go for
    bubbles, while its Pop Star is on."""

    def __init__(self, hive="blue", wish=None, buffs=False, coconuts=False, field=None, pollen=False):
        self.bubbles = pollen and hive == "blue"
        self.stars, self.star_at = 0, None  # how many Pop Stars there were, and when one was seen last
        self.hive, self.wish, self.field = hive, wish, field_mix(field) if field else None
        self.coconuts = Coconuts() if coconuts else None
        self.buffs, self.bag = Buffs() if buffs else None, None
        self.instead, self.changed = None, [0, 0]  # what hive and field say now; how often they said something else:
        #                                            [gone to another one, one left lying]
        self.news, self.say_next = None, 0.0  # for the log, see told
        self.spots, self.been = [], []  # been: [place, left alone until, visits, the last one, a bubble?]
        self.purse, self.tiles = PURSE, 0.0
        self.target = None
        self.counts = {}  # kind -> [seen, gone to, taken on the pattern's way]

    # -- what is known
    def saw(self, tokens, here, t):
        """A picture of time t, taken from `here`: [(kind, place, sure)], all of them seen from the sprinkler."""
        found, new = set(), []
        for kind, place, sure in sorted(tokens, key=lambda token: -token[2]):
            if sure < UNSURE or sure < SURE and math.hypot(*place) < MIDDLE:
                continue
            ball = kind in BUBBLES
            if ball and not self.starry(t):
                continue
            near = [s for s in self.spots if s.ball == ball and s not in found and math.dist(s.place, place) <= SAME]
            if near:
                spot = min(near, key=lambda s: math.dist(s.place, place))
            elif self._left_alone(place, t, ball) or any(s.ball == ball and math.dist(s.place, place) <= SAME for s in found):
                continue
            else:
                spot = Spot(place, t)
                spot.ball = ball
                new.append(spot)
            spot.glimpse(kind, place, sure, t)
            found.add(spot)
            if spot.known:
                self._count(spot)
        for spot in self.spots:
            if spot not in found and NEAR[0] < math.dist(spot.place, here) < NEAR[1]:
                spot.missed += 1
        # Every picture is looked at in one of WAYS ways only (tokens.find, turn), and not all of them see every token
        self.spots = [s for s in self.spots + new if t - s.last <= FORGET_S and s.missed < (B_MISSED if s.ball else MISSED)]
        self.been = [b for b in self.been if t - b[3] < KEPT_S or t < b[1]]

    def moved(self, by):
        """The count of steps was put right by so much: what was seen lately was seen from there."""
        for spot in {*self.spots, *([self.target] if self.target else [])}:
            spot.place = spot.place[0] + by[0], spot.place[1] + by[1]
        for visit in self.been:
            visit[0] = visit[0][0] + by[0], visit[0][1] + by[1]
        if self.coconuts:
            self.coconuts.moved(by)

    def starry(self, t):
        """Whether the player's Pop Star is on, as far as the pictures tell."""
        return self.bubbles and self.star_at is not None and t - self.star_at <= STAR_S

    def _left_alone(self, place, now, ball=False):
        return any(now < until and was == ball and math.dist(at, place) <= SAME for at, until, _n, _last, was in self.been)

    def _visited(self, spot, now):
        """Not again to that place for a while, whether or not there was anything."""
        self.spots = [s for s in self.spots if s is not spot]
        old = next((b for b in self.been if b[4] == spot.ball and math.dist(b[0], spot.place) <= SAME), None)
        visits = old[2] + 1 if old else 1
        self.been = [b for b in self.been if b is not old]
        again = (B_AGAIN_S if spot.ball else AGAIN_S) * AGAIN ** (min(visits, 4) - 1)
        self.been.append([spot.place, now + again, visits, now, spot.ball])

    def _count(self, spot, what=0):
        if not spot.counted:
            spot.counted = spot.kind
            self.counts.setdefault(spot.counted, [0, 0, 0])[0] += 1
        self.counts[spot.counted][what] += bool(what)

    def buffed(self, read, t):
        """The buffs a picture of time t showed (buffbar.BuffBar.read), with "pop_star" if that was looked for."""
        if read and "pop_star" in read:
            read = dict(read)
            if read.pop("pop_star"):
                if self.star_at is None or t - self.star_at > 2 * STAR_S:
                    self.stars += 1
                self.star_at = t
        if self.buffs:
            self.buffs.saw(read, t)

    # -- while it walks
    def walked(self, tiles, here, now, detour):
        """So many tiles more, to `here`: takes what lay there off the list. Those to a coconut neither cost the purse
        anything nor fill it: there are five every few minutes, and the tokens shall still get their share then."""
        if self.coconuts and self.coconuts.target:
            self.coconuts.tiles += tiles
        elif detour:
            self.purse, self.tiles = max(0.0, self.purse - tiles), self.tiles + tiles
        else:
            self.purse = min(PURSE, self.purse + EARNS * tiles)
        for spot in [s for s in self.spots if s is not self.target and math.dist(s.place, here) <= (B_TOUCH if s.ball else TOUCH)]:
            if spot.known:
                self._count(spot, 2)
            self._visited(spot, now)

    def first(self, kinds):
        """These kinds too are gone for before all others."""
        self.wish = {*(self.wish or ()), *kinds}

    def stood(self, tiles):
        """The pattern stood still for as long as so many tiles take: that fills the purse as walking does."""
        self.purse = min(PURSE, self.purse + EARNS * tiles)

    def next(self, now, here, base, ahead, may):
        """The token to walk to from `here`, or None. The pattern goes on from base by `ahead` (0, 0: from base, nobody
        knows where to). may(place): whether the character may go there."""
        length = way((0.0, 0.0), ahead)

        def left(place):
            """Tiles from there until the pattern is where it wants to be."""
            share, back = rejoin(place, base, ahead)
            return way(place, back) + (1 - share) * length
        passed, known, found = rejoin(here, base, ahead)[0], self.buffs and self.buffs.at(now), []
        for spot in self.spots:
            share, back = rejoin(spot.place, base, ahead)
            off = math.dist(spot.place, back)
            if now - spot.last > FORGET_S or off > ASIDE or not may(spot.place):
                continue
            if off <= (B_TOUCH if spot.ball else TOUCH) / 2 and share > passed:
                continue  # the pattern walks over it anyway
            more = way(here, spot.place) + left(spot.place) - left(here)
            # What a quest needs doesn't wait until there is enough in the purse
            most = PURSE if self.wanted(spot) else self.purse
            if more > most or more > STEP and not spot.known:
                continue
            found.append((spot, more))

        def fixed(spot):
            return worth(spot.kind, self.hive, self.wish, field=self.field)
        plain = self._passing(found, fixed, self._best(found, fixed), here)
        if not known:
            self.instead = plain
            return plain

        def now_worth(spot):
            then = self.buffs.at(now, way(here, spot.place) / PACE)
            around = [s.kind for s in self.spots if s is not spot and s.known and now - s.last <= FORGET_S]
            return worth(spot.kind, self.hive, self.wish, then, around, self.bag, self.field)
        best, self.instead = self._passing(found, now_worth, self._best(found, now_worth), here), plain
        if plain and not best and not plain.left_lying:
            plain.left_lying = True
            self._changed(1, now, plain, None, known)
        return best

    @staticmethod
    def _best(found, value):
        """The one of [(spot, tiles more)] that is worth most for its way, or None if none is worth it."""
        best, most = None, 0.0
        for spot, more in found:
            gain = value(spot) * spot.sure - more / TILES_EACH
            if gain > most:
                best, most = spot, gain
        return best

    @staticmethod
    def _passing(found, value, best, here):
        """The nearest one that lies beside the way to the best one, BESIDE more at most and worth that, or the best one."""
        def beside(spot):
            more = way(here, spot.place) + way(spot.place, best.place) - way(here, best.place)
            return more <= BESIDE and value(spot) * spot.sure > more / TILES_EACH
        near = [spot for spot, _more in found if best and spot is not best and beside(spot)
                and way(here, spot.place) < way(here, best.place)]
        return min(near, key=lambda spot: way(here, spot.place), default=best)

    def _changed(self, what, now, plain, best, known):
        self.changed[what] += 1
        if now >= self.say_next:
            self.say_next = now + SAY_S
            kinds = {spot.kind for spot in (plain, best) if spot}
            names = {CHANGES[k][0] for k in kinds if k in CHANGES} | ({"bomb_combo"} if kinds & {*BOMBS} else set())
            on = [(name, known[name]) for name in sorted(names) if name in known]
            said = [f"{name} x{b.stacks}" + (f" {b.left:.0f} s" if b.left else "") for name, b in on]
            self.news = {"goes_to": best.kind if best else "none", "instead_of": plain.kind if plain else "none",
                         "buffs": ", ".join(said),
                         "bag": None if self.bag is None else round(self.bag)}

    def told(self):
        """A line for the log about a choice that the buffs changed, seldom: a dict, or None."""
        news, self.news = self.news, None
        return news

    def set_out(self, spot):
        if self.buffs and spot is not self.instead:
            self._changed(0, spot.last, self.instead, spot, self.buffs.at(spot.last))
        self.target = spot

    def wanted(self, spot):
        """Whether a quest needs what lies there. That comes before a coconut, which is pollen out of the bag as honey and
        a stack of Haste: good, but the hive does that too. Any other token waits, as it lies there for longer."""
        return bool(self.wish) and worth(spot.kind, self.hive, self.wish) >= WISH

    def put_off(self):
        """On to something better: the token it was walking to stays on the list."""
        self.target = None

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
        more = {"by_buffs": "{} others gone to, {} left".format(*self.changed)} if self.buffs else {}
        if self.coconuts:
            more["coconuts"] = self.coconuts.report()
        if self.stars:
            more["pop_stars"] = self.stars
        return {"seen": seen, "gone_to": gone, "on_the_way": passed, "tiles": round(self.tiles),
                "kinds": {kind: f"{c[1] + c[2]} of {c[0]}" for kind, c in sorted(self.counts.items())}, **more}
