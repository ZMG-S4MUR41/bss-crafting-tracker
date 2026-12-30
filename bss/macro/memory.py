"""Memory Match: walks to the machine, pays what it takes, and turns the tiles over by itself.

Every game costs something, so all are off until the player switches one on (settings, memory_match), and then no more is
paid than bss/data/memory_match.json says: the price in the prompt is compared before E is pressed. A game has so many
chances: two tiles turned over cost one, whether they match or not, and a board has more pairs than chances.

The blacklist holds what not to match for. Such a pair is never taken on purpose, not even with the last chance (Natro
takes it then): it is what the player asked for, and nothing else is lost by it. By accident it can happen, two unknown
tiles can be anything. Two tiles count as a pair when they look the same, whatever is on them, so an item without a
picture of ours is matched too; only it can't be known as blacklisted.

The ways to the machines, where the tiles are and most of the pictures are Natro Macro's (submacros/natro_macro.ahk,
nm_MemoryMatch and nm_SolveMemoryMatch by OfficerAC, GPL-3.0, NatroTeam/NatroMacro v1.1.2). Nothing of this has been seen in the
game yet (2026-12-27). So it goes by what changes: how each tile looks before the first click is how it looks closed.
Whatever isn't as expected ends the clicking, never the run.
"""

import base64
import functools
import json
import math
import random
import re
from collections import namedtuple
from pathlib import Path

from bss.core.contracts import StopRequested
from bss.macro.engine import TaskFailed
from bss.macro.fieldcheck import feed_lines
from bss.macro.tasks import note, read_bag
from bss.macro.vicious import HuntTask

DATA = Path(__file__).resolve().parent.parent / "data"
GAMES = ("normal", "mega", "extreme", "winter", "night")  # of several ready ones the first here goes first


@functools.lru_cache(maxsize=1)
def data():
    return json.loads((DATA / "memory_match.json").read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=1)
def pictures():
    """({item: [(width, height, BGR)]}, {item: BGR of its blocks}, {digit: its rows})."""
    d = json.loads((DATA / "memory_pictures.json").read_text(encoding="utf-8"))

    def bgr(text):
        b = bytearray(base64.b64decode(text))
        b[0::3], b[2::3] = b[2::3], b[0::3]
        return bytes(b)
    return ({k: [(w, h, bgr(px)) for w, h, px in v["parts"]] for k, v in d["items"].items() if "parts" in v},
            {k: bgr(v["whole"]) for k, v in d["items"].items() if "whole" in v},
            {int(k): rows for k, rows in d["digits"].items()})


def items_of(game):
    """The ids of what a game can give, the most common first."""
    g, weights = data()["games"][game], {}
    for item, _amount, weight in g["prizes"]:
        weights[item] = weights.get(item, 0) + weight
    return sorted(weights, key=lambda i: -weights[i]) + [i for i in g["also"] if i not in weights]


def cost_text(game):
    amount, what = data()["games"][game]["cost"]
    return f"{amount:,} {what.capitalize()}"


def item_name(item):
    return data()["items"][item]["name"] if item else "something unknown"


def worth(game, blacklist=()):
    """worth(item) for the Player: the rarer in that game, the more; None: on the blacklist."""
    weights = {}
    for item, _amount, weight in data()["games"][game]["prizes"] if game else ():
        weights[item] = weights.get(item, 0) + weight
    shut = set(blacklist)
    return lambda item: None if item in shut else 100 - weights[item] if item in weights else 100


# ------------------------------------------------------------------ which tile next

class Player:
    """Decides which tile to turn over next, by what it saw so far. A tile is a number, what it shows a "look": two of
    the same look are a pair. worth(look): how much it is wanted, None: not at all.

    A known pair that is wanted comes first, the rarest of several. Else an unknown tile, and then the one that goes
    with it if that is known, else another unknown one: a known one would tell nothing new. With more chances left (left)
    than such pairs known, these can wait: what is seen meanwhile may make a third tile of a kind useful, or be rarer.
    That is all there is to win by thinking; it is as many pairs as in Natro's way, and 1 in 100 more with all chances (simulated,
    20,000 boards of each game, 2026-12-27). left is None when the number can't be read: then no pair waits."""

    def __init__(self, tiles, worth, choice=random.choice):
        self.tiles, self.worth, self.choice = list(range(tiles)), worth, choice
        self.left = None
        self.seen, self.gone = {}, set()  # {tile: its look}; the tiles of the pairs that were found
        self.differ = set()  # pairs that look the same and aren't: 1 Ticket and 5 Tickets, should they look alike

    # -- what happened
    def saw(self, tile, look):
        self.seen[tile] = look

    def matched(self, a, b):
        self.gone |= {a, b}

    def missed(self, a, b):
        self.gone -= {a, b}
        if self.seen[a] == self.seen[b]:
            self.differ.add(frozenset((a, b)))

    # -- what next
    def unknown(self, *but):
        return [t for t in self.tiles if t not in self.seen and t not in self.gone and t not in but]

    def partners(self, tile):
        return [t for t, look in self.seen.items() if t != tile and t not in self.gone and look == self.seen[tile]
                and frozenset((t, tile)) not in self.differ]

    def pairs(self):
        """A tile of each known pair that is wanted, the best first; one of three of a kind has no partner left."""
        found = [(self.worth(look), t) for t, look in self.seen.items()
                 if t not in self.gone and self.worth(look) is not None and self.partners(t)]
        out, taken = [], set()
        for _worth, t in sorted(found, key=lambda f: (-f[0], f[1])):
            partner = next((p for p in self.partners(t) if p not in taken), None)
            if t not in taken and partner is not None:
                out.append(t)
                taken |= {t, partner}
        return out

    def first(self):
        """The first tile of a turn, or None: there is nothing left to click on."""
        known = self.pairs()
        if known and not (self.left and self.left > len(known) and self.unknown()):
            return known[0]
        if self.unknown():
            return self.choice(self.unknown())
        rest = [t for t in self.seen if t not in self.gone]  # the chances left are used up, or the board stays open
        return next((t for t in rest if self._other(t) is not None), rest[0] if len(rest) > 1 else None)

    def second(self, first):
        """The tile to go with it, after the look of the first is known."""
        partners = self.partners(first)
        if partners and self.worth(self.seen[first]) is not None:
            return partners[0]
        if self.unknown(first):
            return self.choice(self.unknown(first))
        other = self._other(first)
        # Only one pair is left, and it is on the blacklist: there is nothing else to click on
        return other if other is not None else next((t for t in self.seen if t != first and t not in self.gone), None)

    def _other(self, tile):
        """A known one that doesn't go with it."""
        return next((t for t, look in self.seen.items() if t != tile and t not in self.gone
                     and look != self.seen[tile]), None)


# ------------------------------------------------------------------ what is on the screen

# Natro's places, in pixels from the middle of the game's picture; the game draws the board the same size in any window
STEP = 80                # from one tile's middle to the next, four rows of them
HALF = 30                # of the square of a tile that is compared; the item on it is 50 wide
TITLE = (-210, -160)     # somewhere in there is the title, dark on gold
GOLD, INK = (235, 200, 76), (73, 58, 23)
SIDES = {5: (-195, -170, 170, 195), 4: (-145, -125, 125, 145)}  # gold beside the title, on boards with so many columns
COUNT = (-275, -146, 100)  # the number of chances left: a square, 40 further to the left with 5 columns
RIM = ((177, 128, 62), (177, 128, 62), (124, 89, 44), (159, 115, 56), (159, 115, 56))  # the left edge of an open tile
REST = (0, -190)         # where the pointer waits, off the tiles


def _is(rgb, colour, tol=10):
    return all(abs(a - b) <= tol for a, b in zip(rgb, colour))


def find_board(frame):
    """How many columns the board that is open has, 4 or 5; None: there is none."""
    if frame is None or frame.width < 2 * 320 or frame.height < 2 * 215:
        return None
    mx, my = frame.width // 2, frame.height // 2
    for columns, sides in SIDES.items():
        rows = [y for y in range(my + TITLE[0], my + TITLE[1], 2) if all(_is(frame.pixel(mx + x, y), GOLD) for x in sides)]
        ink = sum(_is(frame.pixel(mx + x, y), INK, 25) for y in rows for x in range(-110, 110, 2))
        if len(rows) >= 3 and ink >= 10:
            return columns
    return None


def spots(frame, columns):
    """The middle of every tile, row by row."""
    mx, my = frame.width // 2, frame.height // 2
    return [(mx + STEP * col - STEP * (columns - 1) // 2, my - 120 + STEP * row) for row in range(4) for col in range(columns)]


def tile_at(frame, spot):
    return frame.crop(spot[0] - HALF, spot[1] - HALF, 2 * HALF, 2 * HALF).bgra


def apart(a, b, off=25):
    """How much of two tiles differs, 0 to 1."""
    if a == b:
        return 0.0
    if len(a) != len(b):
        return 1.0
    return sum(abs(x - y) > off for x, y in zip(a, b)) * 4 / 3 / len(a)  # every fourth byte is the same in all


# Two tiles of a pair are drawn alike to the pixel. An amount written on them is more than that: a small "5" about 0.03
ALIKE = 0.015
# A closed one may look a little different by then. The smallest item, the Stinger, covers 0.2 of its tile
CLOSED = 0.1
EMPTY = (159, 115, 56)  # an open tile before the item is on it


def nothing_on(tile):
    """It is just turning over."""
    return all(_is(tile[i:i + 3], EMPTY[::-1]) for y in range(HALF - 8, HALF + 8, 2)
               for i in range((y * 2 * HALF + HALF - 8) * 4, (y * 2 * HALF + HALF + 8) * 4, 8))


def has_rim(frame, spot):
    """Natro's sign of an open tile: the rim at its left."""
    x, y = spot
    return any(all(_is(frame.pixel(x + at + i, y + dy), colour, 6) for dy in (-12, -6, 0) for i, colour in enumerate(RIM))
               for at in range(-37, -26))


def item_on(tile):
    """What a tile shows, or None: nothing we have a picture of. Natro's small pictures first, 1 in 100,000 of which
    would fit by accident; then the whole item in blocks, when it is nearer to one than to any other."""
    parts, wholes, _digits = pictures()
    wide, edge = 2 * HALF, HALF - 25
    rows = [bytes(v for i in range(edge, wide - edge) for v in tile[(y * wide + i) * 4:(y * wide + i) * 4 + 3])
            for y in range(edge, wide - edge)]  # the 50 x 50 pixels of the item, without the fourth byte
    for item, few in parts.items():
        for w, h, px in few:
            if _within(rows, w, h, px):
                return item
    blocks = [sum(rows[y][3 * x + c] for y in range(5 * r, 5 * r + 5) for x in range(5 * q, 5 * q + 5)) / 25
              for r in range(10) for q in range(10) for c in range(3)]
    near = sorted((_blocks_off(blocks, px), item) for item, px in wholes.items())
    return near[0][1] if near[0][0] < 15 and near[1][0] > near[0][0] * 1.5 else None


def _blocks_off(blocks, px):
    """How far the colours are off, without the fifth of the blocks that is furthest off: an amount may be written there."""
    off = sorted(sum((blocks[i + c] - px[i + c]) ** 2 for c in range(3)) for i in range(0, len(px), 3))
    return math.sqrt(sum(off[:80]) / 240)


def _within(rows, w, h, px, tol=12):
    """Whether that little picture is somewhere in the 50 x 50."""
    middle, line = 3 * (w * (h // 2) + w // 2), 3 * w
    b, g, r = px[middle:middle + 3]
    for y in range(h // 2, 50 - (h - h // 2) + 1):
        row = rows[y]
        for x in range(3 * (w // 2), 3 * (50 - (w - w // 2) + 1), 3):
            if abs(row[x] - b) <= tol and abs(row[x + 1] - g) <= tol and abs(row[x + 2] - r) <= tol:
                top, left = y - h // 2, x - 3 * (w // 2)
                if all(abs(p - q) <= tol for j in range(h)
                       for p, q in zip(rows[top + j][left:left + line], px[j * line:(j + 1) * line])):
                    return True
    return False


def chances_left(frame, columns):
    """The number beside the board, 1 to 8, or None: not read for sure."""
    dx, dy, side = COUNT
    x0, y0 = frame.width // 2 + dx - (40 if columns == 5 else 0), frame.height // 2 + dy
    if x0 < 0 or y0 < 0:
        return None
    dark = []
    for y in range(y0, y0 + side):
        row = frame.bgra[(y * frame.width + x0) * 4:(y * frame.width + x0 + side) * 4]
        dark.append(sum(1 << i for i in range(side) if row[4 * i] + row[4 * i + 1] + row[4 * i + 2] < 330))
    best = []
    for digit, rows in pictures()[2].items():
        w, h = len(rows[0]), len(rows)
        lines = [sum(1 << i for i, c in enumerate(row) if c == "#") for row in rows]
        mask, room = (1 << w + 4) - 1, w * h * 0.08  # with 2 pixels beside it, which are empty: a 1 is part of a 4
        for y in range(side - h + 1):
            for x in range(side - w - 3):
                off = 0
                for line, row in zip(lines, dark[y:y + h]):
                    off += ((row >> x & mask) ^ line << 2).bit_count()
                    if off > room:
                        break
                else:
                    best.append((off / (w * h), digit))
    return min(best)[1] if best else None


# ------------------------------------------------------------------ playing

class Over(Exception):
    """The board is gone."""


class Unclear(Exception):
    """It isn't as it should be, and why."""


Result = namedtuple("Result", "over won turns why")  # won: the item of each pair (None: one without a name)


class Board:
    """Plays the board that is open. Every click goes to a tile that looks closed on a picture just taken."""

    GAP = 0.15
    OPEN_S = 3.0    # a tile takes that long to turn over at most, then it is clicked once more
    BACK_S = 4.0    # two that aren't a pair turn back within
    MATCH_S = 1.5   # two that look alike and are still open after that are a pair
    END_S = 12.5    # Natro waits so long for it to close after the last chance
    MOST_S = 150    # for the whole game; one of 8 chances takes about 40
    MOST_TURNS = 10

    def __init__(self, ctx, worth, tell=lambda **info: None):
        self.ctx, self.tell = ctx, tell  # tell: for each tile, what is on it
        self.clock, self.wait = ctx.controller.clock, ctx.controller.wait
        self.worth = worth
        self.looks = []  # (how a tile looks, its item); a "look" is the place in here
        self.won, self.turns, self.back = {}, 0, 0.0  # won: {the two tiles: their item}
        self.left = None  # chances, before this turn

    def play(self):
        over, why = False, ""
        try:
            self.begin()
            end = self.clock.now() + self.MOST_S
            while self.turns < self.MOST_TURNS and self.clock.now() < end:
                last = self.turn()
                if last is None:
                    why = "nothing is left to click on"
                if last is not False:
                    break
            else:
                why = "it takes too long"
        except Over:
            over = True
        except Unclear as e:
            why = str(e)
        over = over or self.closes()
        return Result(over, list(self.won.values()), self.turns, "" if over else why or "the board stays open")

    # -- looking
    def see(self):
        """The game's picture with the board on it. Over: it is gone, by three looks."""
        for i in range(3):
            if i:
                self.wait(self.GAP)
            frame = self.ctx.frame()
            if find_board(frame) == self.columns:
                return frame
        raise Over()

    def closes(self):
        end = self.clock.now() + self.END_S
        gone = 0
        while self.clock.now() < end:
            gone = 0 if find_board(self.ctx.frame()) else gone + 1
            if gone >= 3:
                return True
            self.wait(self.GAP)
        return False

    def begin(self):
        """How every tile looks closed, once the board stands still. On one that was begun before (the run was broken off)
        some can be open: these aren't clicked on. Closed ones all look the same; when no half of them do, those without
        Natro's signs of an open one count as closed."""
        before, end = None, self.clock.now() + self.BACK_S
        while True:
            frame = self.ctx.frame()
            self.columns = find_board(frame)
            now = self.columns and [tile_at(frame, s) for s in spots(frame, self.columns)]
            if now and before and len(now) == len(before) and all(apart(a, b) <= ALIKE for a, b in zip(now, before)):
                break
            if self.clock.now() > end:
                raise Unclear("the board doesn't stand still" if self.columns else "no board is open")
            before = now
            self.wait(self.GAP)
        self.spots = spots(frame, self.columns)
        self.player = Player(len(now), lambda look: self.worth(self.looks[look][1]))
        kinds = [[t for t, tile in enumerate(now) if apart(tile, one) <= CLOSED] for one in now]
        shut = max(kinds, key=len)
        if 2 * len(shut) < len(now):
            shut = [t for t, tile in enumerate(now) if not has_rim(frame, self.spots[t]) or nothing_on(tile)]
        if len(shut) < 2:
            raise Unclear("no tile looks closed")
        self.player.gone = set(range(len(now))) - set(shut)
        self.closed = {t: now[t] for t in shut}

    def shut(self, frame, tile):
        return apart(tile_at(frame, self.spots[tile]), self.closed[tile]) <= CLOSED

    # -- one chance
    def turn(self):
        """Two tiles. True: that was the last chance; None: nothing left to click on."""
        frame = self.see()
        for pair in [p for p in self.won if all(self.shut(frame, t) for t in p)]:  # they looked like a pair and weren't
            self.won.pop(pair)
            self.player.missed(*pair)
        read = chances_left(frame, self.columns)
        self.player.left = read if read and (self.left is None or read == self.left - 1) else None
        self.left = read or (self.left - 1 if self.left else None)
        first = self.player.first()
        if first is None:
            return None
        self.open(first)
        second = self.player.second(first)
        if second is None:
            return None
        self.turns += 1
        try:
            self.open(second)
            self.settle(first, second)
        except Over:  # it can close at once after the last one
            if second in self.player.seen and self.player.seen[first] == self.player.seen[second]:
                self.pair(first, second)
            raise
        return self.left == 1

    def open(self, tile):
        """Click on a tile and wait until what is on it stands still."""
        end = self.clock.now() + self.BACK_S
        while not self.shut(self.see(), tile):
            if self.clock.now() > end:
                raise Unclear("a tile that should be closed doesn't look it")
            self.wait(self.GAP)
        for _ in range(2):  # a click can get lost
            frame = self.see()
            if not self.shut(frame, tile):
                break
            self.ctx.click(*self.spots[tile])
            self.wait(0.1)
            self.ctx.point(frame.width // 2 + REST[0], frame.height // 2 + REST[1])
            shows = self.shows(tile)
            if shows:
                return self.saw(tile, shows)
        shows = self.shows(tile)
        if shows:
            return self.saw(tile, shows)
        raise Unclear("a tile doesn't turn over")

    def shows(self, tile):
        """How it looks open: two looks that agree, three without Natro's sign for it. None: it stays closed."""
        end, before, alike = self.clock.now() + self.OPEN_S, None, 0
        while self.clock.now() < end:
            self.wait(self.GAP)
            frame = self.see()
            now = tile_at(frame, self.spots[tile])
            if self.shut(frame, tile) or nothing_on(now):
                before, alike = None, 0
                continue
            alike = alike + 1 if before and apart(now, before) <= ALIKE else 0
            if alike >= (1 if has_rim(frame, self.spots[tile]) else 2):
                return now
            before = now
        return None

    def saw(self, tile, picture):
        look = next((i for i, (seen, _item) in enumerate(self.looks) if apart(picture, seen) <= ALIKE), None)
        if look is None:
            look = len(self.looks)
            self.looks.append((picture, item_on(picture)))
        self.player.saw(tile, look)
        self.tell(tile=tile + 1, item=self.looks[look][1] or "?", look=look + 1, left=self.left)

    def settle(self, a, b):
        """Wait until the two are taken or turned back."""
        same = self.player.seen[a] == self.player.seen[b]
        began = self.clock.now()
        end = began + (max(self.MATCH_S, 1.5 * self.back) if same else self.BACK_S)
        while self.clock.now() < end:
            self.wait(self.GAP)
            frame = self.see()
            if self.shut(frame, a) and self.shut(frame, b):
                self.back = max(self.back, self.clock.now() - began)
                self.player.missed(a, b)
                return
        if same:
            self.pair(a, b)
        else:
            self.player.missed(a, b)

    def pair(self, a, b):
        self.player.matched(a, b)
        self.won[a, b] = self.looks[self.player.seen[a]][1]


# ------------------------------------------------------------------ what a prompt says

_AMOUNT = re.compile(r"\d[\doil|sb.,' ]*(?=h[o0e]n\w|sn[o0]w)")
_LETTERS = str.maketrans("oil|sb", "011158")


def judge(name, text):
    """errands.judge for a Memory Match: ready only for this very game, at the very price that is known. "refused": it asks
    for something else, or for more or less."""
    from bss.macro import errands
    game, low = name.partition(":")[2], (text or "").lower()
    if len(re.sub("[^a-z]", "", low)) < 3:
        return "unread", None
    sure, maybe = errands.said(text)
    if maybe & {"ticket", "robux", "buy", "purchase", "trade", "request", "shop"}:
        return "refused", None
    if not sure & {"memory", "match"}:
        return "other", None
    words = re.findall("[a-z]+", low.translate(str.maketrans("013|5", "oieis")))
    named = {g for g in GAMES if g != "normal" and any(errands._distance(w, g, 1) <= 1 for w in words)}
    if named - {game}:
        return "other", None
    if re.search(r"\bneed|member|requir|enough|locked", low):  # "You need 100 Snowflakes", "Looks like you need a membership"
        return "locked", None
    amount, what = data()["games"][game]["cost"]
    asked = [int(re.sub(r"\D", "", n.translate(_LETTERS))) for n in _AMOUNT.findall(low)]
    rest = _AMOUNT.sub(" ", low)
    wait = errands.read_wait(rest, most=errands.usual_wait(name) * 1.02 + 60)
    if wait is not None or re.search(r"\d\s?[:;]|[:;]\s?\d", rest) or "cooldown" in maybe:
        return "cooldown", wait
    if not named and game != "normal":
        return "other", None
    if re.search(r"\d[^\w\s.,'()|:;/-]\d", low):  # "25+000.000": a number, but not read right
        return "unpriced", None
    if any(n != amount for n in asked) or re.search("sn[o0]w", low) and what == "honey":
        return "refused", None
    return ("ready" if asked else "unpriced"), None  # it is the one, but its price couldn't be read: nothing is paid so


# ------------------------------------------------------------------ the errand

def switched_on(settings):
    """The errands of the games that are on, in the order they go in when several are ready."""
    games = (settings.get("memory_match") or {}).get("games") or {}
    return [f"memory:{g}" for g in GAMES if games.get(g) is True
            and (g != "night" or settings.get("move") == "cannon")]  # on foot the night is over before it is there


LONG_S = 300  # there, a game and home: a run that ends sooner begins none
# The night lasts 155 s and the way to its game takes about 70 by cannon. It is left for with an empty bag, so a stay in a
# field ends for it only when there is next to nothing to make honey of
NIGHT_START_S, NIGHT_CALL_S, NIGHT_BAG = 80, 25, 25


def fits(ctx, name):
    """Whether there is time for it now."""
    from bss.macro import errands
    if errands.time_left(ctx) <= LONG_S:
        return False
    return name != "memory:night" or _dark_for(ctx) <= NIGHT_START_S


def _dark_for(ctx):
    """Seconds since it got dark; for ever when it isn't known to be."""
    since = getattr(getattr(ctx, "hunt", None), "night", None)
    return math.inf if since is None else ctx.controller.clock.now() - since


class NightEye(HuntTask):
    """Notices the night as the hunt for the Vicious Bee does, and hunts nothing."""

    def __init__(self):
        super().__init__({})

    def due(self, ctx, *_args, **_kw):
        return False


def night_eye(hunt):
    """The hunt, or without one a NightEye, that also ends a stay for the Night Memory Match."""
    eye = hunt or NightEye()

    def moon(ctx):
        from bss.macro import errands
        if _dark_for(ctx) > NIGHT_CALL_S or not errands.due(ctx, "memory:night"):
            return False
        if ctx.state.get("full_only"):  # then no honey is made at the hive, which would take the time
            return True
        bag = read_bag(ctx)
        return bag is not None and bag <= NIGHT_BAG
    eye.moon = moon
    return eye


def spoken(name):
    return data()["games"][name.partition(":")[2]]["name"]


def collect(ctx, name):
    """There, one game, and home: "played", "unclear", "cooldown", "locked" or "missed"."""
    from bss.macro import errands
    game = name.partition(":")[2]
    if name not in switched_on(ctx.settings):  # it costs something: nothing else may start it
        raise ValueError(f"{name} isn't switched on")

    def act():
        finish(ctx)
        state, wait = errands.find(ctx, name)
        if state == "ready":
            return start(ctx, name, game)
        if state in ("locked", "refused"):
            return shut(ctx, name, state)
        return errands.settle(ctx, name, state, wait)
    # The night is short: a second time it would be over
    return errands.trip(ctx, name, act, tries=1 if game == "night" else 2) or "missed"


def shut(ctx, name, state):
    """It isn't unlocked, there isn't enough to pay with, or it wants something else than we know. Looked at again in two
    hours; said once a run."""
    from bss.macro import errands
    ctx.errands.mark(name, ctx.now(), wait=errands.LOCKED_S)
    told = ctx.state.setdefault("told_locked", set())
    if name not in told:
        told.add(name)
        why = f"it takes {cost_text(name.partition(':')[2])}, and its prompt asks for something else" if state == "refused" \
            else "its prompt says that something is needed for it"
        note(ctx, "locked", what=name, message=f"{spoken(name)}: {why}, so E isn't pressed (see the prompt in this log). "
             f"Looking again every {errands.LOCKED_S // 3600} hours")
    return "locked"


BOARD_S = 6  # from E until the board shows


def board_comes(ctx, seconds=BOARD_S):
    end = ctx.controller.clock.now() + seconds
    while not find_board(ctx.frame()):
        if ctx.controller.clock.now() > end:
            return False
        ctx.controller.wait(0.3)
    return True


def start(ctx, name, game):
    """Pay for a game (its prompt was read just now) and play it. E a second time only when nothing came of the first and
    the prompt, read again, still offers the game: one that was paid for is on cooldown."""
    from bss.macro import errands
    ctx.state["memory_open"] = game
    for again in (False, True):
        if again and errands.read(ctx, name)[0] != "ready":
            break
        errands.press_e(ctx, name)
        ctx.errands.mark(name, ctx.now())
        if board_comes(ctx):
            return finish(ctx)
        if errands.see_question(ctx):  # not known to happen
            errands.decline(ctx)
            break
    ctx.state["memory_open"] = None
    if ctx.detect("disconnected") is True:
        raise TaskFailed("disconnected")
    note(ctx, "warn", message=f"{spoken(name)}: pressed E, but no board opened. Not again before {again_in(ctx, name)}")
    return "unclear"


def again_in(ctx, name):
    from bss.macro.session import lasted
    return f"{lasted(ctx.errands.wait_left(name, ctx.now()))} are over"


def finish(ctx):
    """Play the board that is open to its end, also one that was left when a run or a trip was broken off: it stays over
    the picture until its chances are used up. None: none is open."""
    game = ctx.state.get("memory_open")
    columns = find_board(ctx.frame())
    if not columns:
        ctx.state["memory_open"] = None
        return None
    if game not in GAMES or data()["games"][game]["columns"] != columns:
        game = None  # not one we opened: then nothing is known of what is on it
    title = data()["games"][game]["name"] if game else "Memory Match"
    blacklist = (ctx.settings.get("memory_match") or {}).get("blacklist") or ()
    won, turns, began = [], 0, ctx.controller.clock.now()
    for _ in range(2):  # after something unclear it begins anew, with what it sees then
        board = Board(ctx, worth(game, blacklist), lambda **info: note(ctx, "tile", **info))
        result = board.play()
        won, turns = won + result.won, turns + result.turns
        if result.over:
            break
        note(ctx, "warn", message=f"{title}: {result.why}")
        if ctx.detect("disconnected") is True:
            raise TaskFailed("disconnected")
    ctx.state["memory_open"] = None
    names = ", ".join(f"{item_name(i)} x{won.count(i)}" if won.count(i) > 1 else item_name(i) for i in dict.fromkeys(won))
    told = game_said(ctx) if result.over else []
    note(ctx, "memory", game=game or "?", over=result.over, pairs=len(won), won=names, chances=turns, feed=told,
         seconds=round(ctx.controller.clock.now() - began), title=title,
         message=f"{title}: {f'matched {names}' if won else 'no pair'} with {turns} chance{'' if turns == 1 else 's'}"
                 + ("" if result.over else ". Its board is still open and couldn't be played to the end"))
    return "played" if result.over else "unclear"


def game_said(ctx, looks=3):
    """The feed's lines about the game that just ended: "Winner!" and what was won, or "Better luck next time!". No other
    ones are kept: they name players."""
    out = []
    for i in range(looks):
        if i:
            ctx.controller.wait(0.7)
        try:
            lines = feed_lines(ctx.frame(), ctx.ocr)
        except StopRequested:
            raise
        except Exception:  # only for the log
            continue
        out += [line for line in lines if re.search("winner|betterluck|nexttime", re.sub("[^a-z]", "", line.lower()))
                and line not in out]
    return out
