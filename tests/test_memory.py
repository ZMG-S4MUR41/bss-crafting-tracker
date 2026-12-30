"""Memory Match: which tile is turned over next, what is seen of a board (one drawn from the same pictures, as the game
is thought to draw it), and the errand, with a made-up game that turns its tiles as slowly as a real one."""

import functools
import json
import random
import types
import unittest

from bss.core.contracts import Frame, StopRequested
from bss.core.png import load_png
from bss.macro import errands, memory, settings as st
from bss.macro.errands import LOCKED_S, DispenserTask, collect, judge
from bss.macro.engine import TaskFailed
from bss.macro.memory import ALIKE, Board, Player, apart, chances_left, find_board, item_on, spots, tile_at, worth
from bss.macro.rejoin import PromptText
from bss.paths import HERE
from tests.test_errands import GRASS, NOW, READY, Case

W, H = 700, 450  # as small as a board fits in, to be quick; the game draws it as big in every window
CLOSED = (120, 86, 40)
ICONS = HERE / "bss_icons"


def on(*games, blacklist=()):
    return {"memory_match": {"games": {g: g in games for g in memory.GAMES}, "blacklist": list(blacklist)}}


def blend(px, back=memory.EMPTY[::-1]):
    a = px[3]
    return bytes((c * a + b * (255 - a)) // 255 for c, b in zip(px, back))


@functools.lru_cache(maxsize=None)
def drawn(item, amount=1):
    """An open tile of 66 x 66: the rim, the item 50 x 50 in the middle, and for an amount some white in a corner."""
    parts, wholes, _digits = memory.pictures()
    side = 66
    rows = [[memory.EMPTY[::-1]] * side for _ in range(side)]
    for row in rows:  # its left edge begins 33 pixels before the middle
        row[:3] = [memory.RIM[0][::-1]] * 2 + [memory.RIM[2][::-1]]
    icon = memory.data()["items"][item]["icon"] if item in memory.data()["items"] else None
    if icon:
        f = load_png(ICONS / f"{icon.replace(' ', '_')}_80.png")
        scale = max(f.width, f.height) / 50
        for y in range(50):
            for x in range(50):
                sx, sy = int((x - 25) * scale + f.width / 2), int((y - 25) * scale + f.height / 2)
                if 0 <= sx < f.width and 0 <= sy < f.height:
                    rows[8 + y][8 + x] = blend(f.bgra[(sy * f.width + sx) * 4:(sy * f.width + sx) * 4 + 4])
    elif item in parts:
        w, h, px = parts[item][0]
        for y in range(50):
            for x in range(50):
                i = 3 * ((y - 20) % h * w + (x - 20) % w)
                rows[8 + y][8 + x] = px[i:i + 3]
    else:  # nothing we have a picture of
        shade = random.Random(item)
        colours = [bytes(shade.randrange(256) for _ in range(3)) for _ in range(9)]
        for y in range(50):
            for x in range(50):
                rows[8 + y][8 + x] = colours[y // 17 * 3 + x // 17]
    for y in range(48, 48 + (8 if amount > 1 else 0)):
        for x in range(44 - amount % 7, 56):
            rows[y][x] = (255, 255, 255)
    return [b"".join(bytes(p) + b"\xff" for p in row) for row in rows]


def flat(rgb, side=66):
    return [bytes((*rgb[::-1], 255)) * side] * side


class Game:
    """A board that is open. pairs: (item, amount) of each pair; tiles are dealt by seed. lost: clicks it doesn't take."""

    TURN, FLAT, BACK, END = 0.35, 0.15, 1.0, 1.5  # seconds: to turn over, without the item on it, until turned back

    def __init__(self, clock, pairs, chances, seed=1, columns=4, lost=(), shuffle=True):
        self.clock, self.columns, self.left, self.lost = clock, columns, chances, set(lost)
        self.tiles = [p for p in pairs for _ in (0, 1)]
        if shuffle:
            random.Random(seed).shuffle(self.tiles)
        self.opened, self.closing, self.up = {}, {}, []  # tile: when; the ones of this turn
        self.won, self.clicks, self.over, self.wrong = [], 0, None, []
        self.show_digit = True

    def spots(self):
        return spots(types.SimpleNamespace(width=W, height=H), self.columns)

    def click(self, x, y):
        now = self.clock.now()
        self.tick(now)
        self.clicks += 1
        if self.over is not None or self.clicks in self.lost:
            return
        tile = next((t for t, (a, b) in enumerate(self.spots()) if abs(a - x) < 33 and abs(b - y) < 33), None)
        if tile is None or tile in self.opened or len(self.up) == 2:
            self.wrong.append(tile)
            return
        self.opened[tile] = now
        self.up.append(tile)
        if len(self.up) == 2:
            a, b = self.up
            if self.tiles[a] == self.tiles[b]:
                self.won.append(self.tiles[a])
                self.closing = {}
                self.free = now + self.TURN + self.FLAT
            else:
                self.closing = dict.fromkeys(self.up, now + self.TURN + self.FLAT + self.BACK)
                self.free = now + self.TURN + self.FLAT + self.BACK

    def tick(self, now):
        if len(self.up) == 2 and now >= self.free:
            for t in self.closing:
                self.opened.pop(t)
            self.up, self.closing = [], {}
            self.left -= 1
            if not self.left:
                self.over = now + self.END

    def frame(self):
        now = self.clock.now()
        self.tick(now)
        if self.over is not None and now >= self.over:
            return Frame.solid(W, H, GRASS)
        side = memory.SIDES[self.columns][-1] + 5
        px = bytearray(Frame.solid(W, H, GRASS).with_rect(W // 2 - side, H // 2 - 205, 2 * side, 30, memory.GOLD)
                       .with_rect(W // 2 - 80, H // 2 - 197, 160, 12, memory.INK).bgra)
        box = W // 2 - 275 - (40 if self.columns == 5 else 0), H // 2 - 146
        put(px, *box, flat(memory.GOLD, 100))
        if self.show_digit and self.left:
            rows = memory.pictures()[2][self.left]
            put(px, box[0] + 35, box[1] + 30, [b"".join(bytes((*(memory.INK if c == "#" else memory.GOLD)[::-1], 255))
                                                        for c in row) for row in rows])
        for t, (x, y) in enumerate(self.spots()):
            age = now - self.opened[t] if t in self.opened else -1
            put(px, x - 33, y - 33, flat(CLOSED) if age < self.TURN else flat(memory.EMPTY)
                if age < self.TURN + self.FLAT else drawn(*self.tiles[t]))
        return Frame(W, H, bytes(px))


def put(px, x, y, rows):
    for i, row in enumerate(rows):
        at = ((y + i) * W + x) * 4
        px[at:at + len(row)] = row


EIGHT = [("royal_jelly", 1), ("royal_jelly", 1), ("ticket", 1), ("sunflower_seed", 15), ("treat", 15), ("glitter", 1),
         ("micro_converter", 1), ("jelly_bean", 1)]


class Choosing(unittest.TestCase):
    def play(self, tiles, chances, worth, seed=0, left=True):
        p, won, opened = Player(len(tiles), worth, random.Random(seed).choice), [], []
        for c in range(chances, 0, -1):
            p.left = c if left else None
            a = p.first()
            if a is None:
                break
            p.saw(a, tiles[a])
            b = p.second(a)
            self.assertNotEqual(a, b)
            self.assertFalse({a, b} & p.gone)
            partners = p.partners(a)
            opened.append((a, b, b in partners))
            p.saw(b, tiles[b])
            if tiles[a] == tiles[b]:
                p.matched(a, b)
                won.append(tiles[a])
            else:
                p.missed(a, b)
        return won, opened

    def test_a_known_pair_is_taken(self):
        for left in (None, 1, 2):
            p = Player(16, lambda look: 1)
            for tile, look in ((3, "a"), (7, "b"), (9, "a"), (12, "b")):
                p.saw(tile, look)
            p.left = left
            first = p.first()
            self.assertIn(first, (3, 7, 9, 12))
            self.assertEqual({first, p.second(first)}, {3, 9} if first in (3, 9) else {7, 12})

    def test_the_rarest_first(self):
        p = Player(16, {"a": 1, "b": 5}.get)
        for tile, look in ((3, "a"), (7, "b"), (9, "a"), (12, "b")):
            p.saw(tile, look)
        self.assertEqual(p.first(), 7)

    def test_with_chances_to_spare_a_pair_can_wait(self):
        p = Player(16, lambda look: 1)
        p.saw(3, "a")
        p.saw(9, "a")
        p.left = 2
        first = p.first()
        self.assertNotIn(first, (3, 9))
        p.saw(first, "b")
        self.assertNotIn(p.second(first), (3, 9))
        p.left = 1
        self.assertEqual(p.first(), 3)

    def test_the_partner_of_an_unknown_one(self):
        p = Player(16, lambda look: 1, choice=lambda some: some[0])
        p.saw(5, "a")
        self.assertEqual(p.first(), 0)
        p.saw(0, "a")
        self.assertEqual(p.second(0), 5)
        p.missed(0, 5)  # they look alike and aren't a pair: 1 Ticket and 5 Tickets
        self.assertEqual((p.first(), p.pairs()), (1, []))
        self.assertNotEqual(p.second(0), 5)

    def test_a_blacklisted_pair_is_never_taken_on_purpose(self):
        """Not with the last chance either, as long as there is anything else to click on."""
        rnd = random.Random(3)
        for seed in range(400):
            tiles = [i % 8 for i in range(16)]
            rnd.shuffle(tiles)
            _won, opened = self.play(tiles, 8, lambda look: None if look < 4 else 1, seed)
            seen, gone = set(), set()
            for a, b, meant in opened:
                others = set(range(16)) - gone - {a, b}
                if meant and tiles[a] < 4:  # nothing else is left
                    self.assertFalse([t for t in others if t not in seen or tiles[t] != tiles[a]], (seed, opened))
                seen |= {a, b}
                gone |= {a, b} if tiles[a] == tiles[b] else set()

    def test_with_only_blacklisted_ones_the_chances_are_still_used(self):
        """Or the board stays open."""
        won, opened = self.play([i % 8 for i in range(16)], 6, lambda look: None)
        self.assertEqual(len(opened), 6)

    def test_never_stuck(self):
        rnd = random.Random(5)
        for seed in range(300):
            tiles = [rnd.randrange(6) for _ in range(20)] * 2  # any number of each, also odd ones
            tiles = tiles[:rnd.choice((4, 16, 20))]
            shut = {i for i in range(6) if rnd.random() < 0.3}
            self.play(tiles, 10, lambda look: None if look in shut else look, seed, left=bool(seed % 2))

    def test_as_many_as_a_perfect_memory_finds(self):
        """With as many chances as tiles all wanted pairs are found; and with six the average is the simulation's."""
        rnd, total = random.Random(8), 0
        for seed in range(1500):
            tiles = [i % 8 for i in range(16)]
            rnd.shuffle(tiles)
            total += len(self.play(tiles, 6, lambda look: 1, seed)[0])
            if seed < 100:
                self.assertEqual(sorted(self.play(tiles, 16, lambda look: 1, seed)[0]), list(range(8)))
        self.assertGreater(total / 1500, 2.3)


class Data(unittest.TestCase):
    def test_the_games(self):
        d = memory.data()
        self.assertEqual(set(d["games"]), set(memory.GAMES))
        self.assertEqual(set(st.MEMORY_GAMES), set(memory.GAMES))
        self.assertFalse(any(st.DEFAULTS["memory_match"]["games"].values()))  # each costs something
        for game, g in d["games"].items():
            place = errands.places()[f"memory:{game}"]
            self.assertEqual((place["expect"], place["wait"]), (g["expect"], g["wait"]))
            self.assertTrue(g["cost"][0] > 0 and g["cost"][1] in ("honey", "snowflakes"))
            self.assertLessEqual({p[0] for p in g["prizes"]} | set(g["also"]) | {g["twice"][0]}, set(d["items"]))
            self.assertIn(g["twice"], [p[:2] for p in g["prizes"]])
            self.assertGreaterEqual(len(g["prizes"]), 2 * g["columns"])
            self.assertEqual(len(memory.items_of(game)), len(set(memory.items_of(game))))
            for icon in (d["items"][i]["icon"] for i in memory.items_of(game)):
                self.assertTrue(icon is None or (ICONS / f"{icon.replace(' ', '_')}_40.png").exists(), icon)

    def test_worth(self):
        value = worth("normal", ["ticket", "treat"])
        self.assertEqual((value("ticket"), value("treat")), (None, None))
        self.assertGreater(value("glitter"), value("royal_jelly"))
        self.assertGreater(value(None), value("glitter"))  # what we have no picture of is rare


class Seeing(unittest.TestCase):
    def clock(self, now=10.0):
        return types.SimpleNamespace(now=lambda: now)

    def test_the_board_and_its_size(self):
        for columns in (4, 5):
            game = Game(self.clock(), EIGHT if columns == 4 else EIGHT + EIGHT[2:4], 3, columns=columns)
            f = game.frame()
            self.assertEqual(find_board(f), columns)
            self.assertEqual([chances_left(f, columns)], [3])
            self.assertEqual(len({s for s in spots(f, columns)}), 4 * columns)
        for f in (Frame.solid(W, H, GRASS), Frame.solid(W, H, memory.GOLD), Frame.solid(300, 200, memory.GOLD), None):
            self.assertIsNone(find_board(f))
            self.assertIsNone(f and f.width > 600 and chances_left(f, 4) or None)

    def test_every_number_of_chances(self):
        for n in range(1, 9):
            self.assertEqual(chances_left(Game(self.clock(), EIGHT, n).frame(), 4), n)

    def tile(self, item, amount=1):
        rows = drawn(item, amount)
        return b"".join(row[3 * 4:63 * 4] for row in rows[3:63])

    def test_the_name_of_everything_we_have_a_picture_of(self):
        parts, wholes, _digits = memory.pictures()
        for item in {**parts, **wholes}:
            for amount in (1, 25):
                self.assertEqual(item_on(self.tile(item, amount)), item)
        for item in ("star_treat", "mythic_egg", "festive_bean", "spirit_bear_sticker"):
            self.assertIsNone(item_on(self.tile(item)))

    def test_which_ones_look_alike(self):
        items = list(memory.data()["items"])
        for a in items:
            for b in items:
                self.assertEqual(apart(self.tile(a), self.tile(b)) <= ALIKE, a == b, (a, b))
        self.assertGreater(apart(self.tile("ticket"), self.tile("ticket", 5)), ALIKE)

    def test_a_tile_that_is_turning_over_is_not_open(self):
        clock = types.SimpleNamespace(now=lambda: self.now)
        self.now = 0.0
        game = Game(clock, EIGHT, 3)
        spot = game.spots()[0]
        game.click(*spot)
        for self.now, blank, rim in ((0.2, False, False), (0.4, True, False), (0.6, False, True)):
            f = game.frame()
            self.assertEqual((memory.nothing_on(tile_at(f, spot)), memory.has_rim(f, spot)), (blank, rim), self.now)


class Playing(Case):
    def game(self, pairs=EIGHT, chances=6, blacklist=(), name="normal", **kw):
        rig = self.rig({"gtc_normal_mm": READY["memory:normal"]}, on("normal", blacklist=blacklist))
        game = Game(rig.clock, pairs, chances, **kw)
        rig.frames, rig.on_click, rig.ctx.point = game.frame, game.click, lambda x, y: None
        return rig, game, Board(rig.ctx, worth(name, blacklist))

    def test_to_the_end(self):
        for seed in range(2):
            rig, game, board = self.game(seed=seed)
            result = board.play()
            self.assertEqual((result.over, result.why, result.turns, game.wrong), (True, "", 6, []))
            self.assertEqual(sorted(result.won), sorted(item for item, _n in game.won))
            self.assertEqual(rig.clicks, [s for s in rig.clicks if s in game.spots()])
            self.assertLess(rig.clock.now(), 45)

    def test_five_columns(self):
        rig, game, board = self.game(EIGHT + [("oil", 3), ("star_jelly", 1)], 8, name="extreme", columns=5)
        result = board.play()
        self.assertEqual((result.over, result.turns, sorted(result.won)), (True, 8, sorted(i for i, _n in game.won)))

    def test_without_the_number_of_chances(self):
        rig, game, board = self.game(chances=5)
        game.show_digit = False
        result = board.play()
        self.assertEqual((result.over, result.turns, game.wrong), (True, 5, []))
        self.assertEqual(sorted(result.won), sorted(i for i, _n in game.won))

    def test_a_lost_click_is_made_again(self):
        rig, game, board = self.game(lost=(1, 4))
        result = board.play()
        self.assertEqual((result.over, result.turns, game.wrong), (True, 6, []))

    def test_clicks_that_do_nothing(self):
        rig, game, board = self.game(lost=range(1, 99))
        result = board.play()
        self.assertEqual((result.over, result.won, result.why), (False, [], "a tile doesn't turn over"))
        self.assertEqual(len(rig.clicks), 2)

    def test_things_without_a_picture_are_matched_all_the_same(self):
        rig, game, board = self.game([(f"thing {i}", 1) for i in range(8)], 8)
        result = board.play()
        self.assertTrue(result.over and game.won)
        self.assertEqual(result.won, [None] * len(game.won))

    def test_alike_but_no_pair(self):
        """Should the game not write the amount on a tile: it is tried once, and then known."""
        class Same(Game):
            def frame(self):
                tiles, self.tiles = self.tiles, [(i, 1) for i, _n in self.tiles]
                try:
                    return super().frame()
                finally:
                    self.tiles = tiles
        rig = self.rig({}, on("normal"))
        pairs = [("ticket", 1), ("ticket", 5)] * 2
        game = Same(rig.clock, pairs, 8, columns=4)
        game.tiles = (game.tiles + [("ticket", n) for n in range(10, 14) for _ in (0, 1)])[:16]
        rig.frames, rig.on_click, rig.ctx.point = game.frame, game.click, lambda x, y: None
        result = Board(rig.ctx, worth("normal")).play()
        self.assertEqual((result.over, len(result.won), game.wrong), (True, len(game.won), []))

    def test_something_over_the_board(self):
        """No click goes where no closed tile is to be seen."""
        rig, game, board = self.game()
        plain = game.frame

        def covered():
            f = plain()
            return f.with_rect(W // 2 - 150, H // 2 - 150, 300, 300, (30, 60, 160)) if rig.clock.now() > 8 else f
        rig.frames = covered
        result = board.play()
        self.assertFalse(result.over)
        self.assertTrue(result.why)
        self.assertLess(max(t for t in [rig.clock.now()]), 45)
        n = len(rig.clicks)
        self.assertLessEqual(n, 8)

    def test_a_board_that_was_begun_before(self):
        rig, game, board = self.game(chances=6)
        a = 0
        b = next(t for t in range(1, 16) if game.tiles[t] == game.tiles[a])
        for t in (a, b):
            game.click(*game.spots()[t])
            rig.clock.sleep(1)
        result = board.play()
        self.assertEqual((result.over, result.turns, game.wrong), (True, 5, []))

    def test_no_board(self):
        rig, game, board = self.game()
        rig.frames = lambda: Frame.solid(W, H, GRASS)
        self.assertEqual(board.play()[:3], (True, [], 0))  # there is none, so none is open
        self.assertEqual(rig.clicks, [])

    def test_the_blacklist_is_kept_to(self):
        blacklist = ["royal_jelly", "treat", "ticket"]
        for seed in range(2):
            rig, game, board = self.game(blacklist=blacklist, seed=seed)
            board.play()
            for pair, item in board.won.items():
                self.assertTrue(item not in blacklist or max(pair, key=lambda t: list(board.player.seen).index(t)) in pair)

    def test_stop(self):
        rig, game, board = self.game()
        rig.on_click = lambda x, y: (game.click(x, y), rig.stop.set() if game.clicks == 3 else None)
        self.assertRaises(StopRequested, board.play)
        self.assertEqual(len(rig.clicks), 3)


class Prompt(unittest.TestCase):
    def test_what_it_says(self):
        for name, text, state in (
                ("normal", "Spend 25,000 Honey to | Play Memory Match", "ready"),
                ("normal", "Spend 25,OOO Honey to | Play Memory Match | Spend 25.000 H0ney to", "ready"),
                ("normal", "Spend25,000Honey to Play MemoryMatch", "ready"),
                ("normal", "Spend 50,000 Honey to Play Memory Match", "refused"),
                ("normal", "Spend 2,500 Honey to Play Memory Match", "refused"),
                ("normal", "Spend Honey to Play Memory Match", "unpriced"),
                ("normal", "Play Memory Match", "unpriced"),
                ("normal", "Spend 5 Tickets to Play Memory Match", "refused"),
                ("normal", "Spend 25,000 Honey to Play Mega Memory Match", "other"),
                ("mega", "Spend 25,000 Honey to Play Memory Match", "other"),
                ("mega", "Spend 500,000 Honey to Play Meqa Memory Match", "ready"),
                ("extreme", "Spend 25,000,000 Honey to | Play Extrerne Memory Match", "other"),
                ("extreme", "Spend 25,000,000 Honey to | Play Extreme Memory Match", "ready"),
                ("extreme", "Spend 25,000 Honey to Play Extreme Memory Match", "refused"),
                ("winter", "Spend 100 Snowflakes to | Play Winter Memory Match", "ready"),
                ("winter", "Spend 200 Snowflakes to Play Winter Memory Match", "refused"),
                ("winter", "You need 100 Snowflakes to play Winter Memory Match", "locked"),
                ("winter", "Looks like you need a membership | of some sort to play Winter | Memory Match...", "locked"),
                ("extreme", "spend Honey to | Play Extreme Memory Match", "unpriced"),  # as read 40 times on 2026-12-30
                ("extreme", "spend Honey to | Play Extreme Memory Match | Spend 25+000.000 Honey to", "unpriced"),
                ("extreme", "spend Honey to | Play Extreme Memory Match | spend 25.OOO.OOO Honey to", "ready"),
                ("extreme", "spend Honey to | Play Extreme Memory Match | spend 35.OOO.OOO Honey to", "refused"),
                ("night", "", "unread"), ("night", "Talk to Bubble Bee Man", "other"),
                ("normal", "Buy the Memory Match for 25,000 Honey", "refused")):
            self.assertEqual(judge(f"memory:{name}", text)[0], state, f"{name}: {text}")

    def test_not_ready_yet(self):
        text = "Spend 25,000 Honey to Play Memory Match (1:59:56)"
        self.assertEqual(judge("memory:normal", text), ("cooldown", 7196))
        self.assertEqual(judge("memory:normal", "Memory Match (12:5?)"), ("cooldown", None))

    def test_digits_that_were_misread_never_pay_more(self):
        rnd = random.Random(2)
        for game in memory.GAMES:
            text, (amount, _what) = READY[f"memory:{game}"], memory.data()["games"][game]["cost"]
            digits = [i for i, c in enumerate(text) if c.isdigit()]
            for _ in range(200):
                letters = list(text)
                letters[rnd.choice(digits)] = rnd.choice("123456789")
                if "".join(letters) != text:
                    self.assertNotEqual(judge(f"memory:{game}", "".join(letters))[0], "ready", letters)


class Errand(Case):
    def go(self, name="normal", prompt=None, chances=3, settings=None, opens=True, pairs=EIGHT, **kw):
        route = errands.places()[f"memory:{name}"]["route"]
        rig = self.rig({route: prompt or [READY[f"memory:{name}"], red(READY[f"memory:{name}"] + " (1:59:58)")]},
                       settings or on(name))
        self.game = None
        plain = rig.pressed_e

        def pressed():
            plain()
            if opens:
                self.game = Game(rig.clock, pairs, chances, columns=memory.data()["games"][name]["columns"], **kw)
                rig.frames, rig.on_click = self.game.frame, self.game.click
        rig.pressed_e, rig.ctx.point = pressed, lambda x, y: None
        return rig

    def test_there_one_game_and_home(self):
        rig = self.go()
        rig.feed = ["Winner!"]
        self.assertEqual(collect(rig.ctx, "memory:normal"), "played")
        said = rig.said("memory")[0]
        self.assertEqual((said["over"], said["game"], said["chances"], said["pairs"]), (True, "normal", 3, len(self.game.won)))
        self.assertEqual(rig.presses, [READY["memory:normal"]])  # E costs honey: once
        self.assertEqual(rig.at, "reset_to_hive")
        self.assertAlmostEqual(self.left(rig, "memory:normal"), 7200, delta=120)
        self.assertEqual((rig.ctx.state["where"], rig.ctx.state["memory_open"]), ("hive", None))

    def test_only_what_is_switched_on(self):
        rig = self.go(settings=on("mega"))
        self.assertRaises(ValueError, collect, rig.ctx, "memory:normal")
        self.assertEqual((rig.trips, rig.presses), ([], []))
        self.assertEqual(memory.switched_on({}), [])
        self.assertEqual(errands.switched_on({**on("normal", "night"), "move": "walk"}), ["memory:normal"])
        self.assertEqual(errands.switched_on({**on("normal", "night"), "move": "cannon"}), ["memory:normal", "memory:night"])

    def test_another_price_or_none_to_pay_with(self):
        for name, prompt in (("normal", "Spend 30,000 Honey to Play Memory Match"),
                             ("winter", "You need 100 Snowflakes to play Winter Memory Match")):
            rig = self.go(name, prompt)
            result = collect(rig.ctx, f"memory:{name}")
            self.assertEqual((result, rig.presses), ("locked", []))
            self.assertAlmostEqual(self.left(rig, f"memory:{name}"), LOCKED_S, delta=60)
            self.assertEqual(len(rig.said("locked")), 1)

    def test_not_ready_yet(self):
        rig = self.go(prompt=red(READY["memory:normal"] + " (0:30:00)"))
        self.assertEqual((collect(rig.ctx, "memory:normal"), rig.presses), ("cooldown", []))
        self.assertLess(self.left(rig, "memory:normal"), 1800)

    def test_an_e_that_was_lost(self):
        rig = self.go(prompt=READY["memory:normal"], opens=False)
        self.assertEqual(collect(rig.ctx, "memory:normal"), "unclear")
        self.assertEqual(len(rig.presses), 2)

    def test_paid_and_no_board(self):
        """The prompt is on cooldown: no second E."""
        rig = self.go(opens=False)
        self.assertEqual(collect(rig.ctx, "memory:normal"), "unclear")
        self.assertEqual(len(rig.presses), 1)
        self.assertGreater(self.left(rig, "memory:normal"), 7000)

    def test_the_connection_is_lost(self):
        rig = self.go()
        rig.ctx.state["where"] = "hive"

        def lost(x, y):
            self.game.click(x, y)
            if self.game.clicks == 2:
                rig.frames, rig.at = (lambda: Frame.solid(W, H, GRASS)), "disconnected"
        rig.on_click = lost
        plain = rig.pressed_e

        def pressed():
            plain()
            rig.on_click = lost
        rig.pressed_e = pressed
        self.assertRaises(TaskFailed, collect, rig.ctx, "memory:normal")

    def test_a_board_left_open_is_played_to_the_end(self):
        """After a pause in which the player moved the character the task is begun anew, and the board is still there."""
        rig = self.go()
        rig.ctx.state["memory_open"] = "normal"
        game = Game(rig.clock, EIGHT, 2)
        rig.frames, rig.on_click = game.frame, game.click
        errands.tidy(rig.ctx)
        self.assertEqual((game.left, rig.presses, rig.ctx.state["memory_open"]), (0, [], None))
        self.assertEqual(rig.said("memory")[0]["game"], "normal")

    def test_the_task_goes_when_there_is_time(self):
        rig = self.go(settings={**on("normal", "night"), "move": "cannon"})
        task = DispenserTask()
        self.assertEqual(task.next(rig.ctx), "memory:normal")
        rig.ctx.deadline = rig.clock.now() + 290
        self.assertIsNone(task.next(rig.ctx))
        rig.ctx.deadline = None
        rig.errands.mark("memory:normal", rig.ctx.now())
        self.assertIsNone(task.next(rig.ctx))  # the other one only at night
        rig.ctx.hunt = memory.night_eye(None)
        self.assertIsNone(task.next(rig.ctx))
        rig.ctx.hunt.night = rig.clock.now()
        self.assertEqual(task.next(rig.ctx), "memory:night")
        rig.clock.sleep(memory.NIGHT_START_S + 1)
        self.assertIsNone(task.next(rig.ctx))

    def test_a_stay_ends_for_a_game_that_waited_for_long(self):
        rig = self.go(settings={**on("normal", "night"), "move": "cannon"})
        rig.ctx.hunt = memory.night_eye(None)
        for name, wait, ends in (("normal", 0, False), ("normal", errands.PATIENCE_S + 9, True), ("night", 9999, False)):
            rig.errands.mark(f"memory:{name}", rig.ctx.now(), wait=0)
            rig.clock.sleep(wait)
            rig.ctx.hunt.night = rig.clock.now()
            self.assertTrue(errands.due(rig.ctx, f"memory:{name}"))
            self.assertEqual(errands.calls_home(rig.ctx, f"memory:{name}"), ends, (name, wait))

    def test_a_stay_ends_for_the_night_only_with_an_empty_bag(self):
        rig = self.go(settings={**on("night"), "move": "cannon"})
        bag = {"now": 10}
        plain = rig.ctx.detect
        rig.ctx.detect = types.SimpleNamespace(value=lambda name: bag["now"] if name == "bag" else plain(name))
        eye = rig.ctx.hunt = memory.night_eye(None)
        with unittest.mock.patch.object(memory, "read_bag", lambda ctx: bag["now"]):
            self.assertFalse(eye.calls_home(rig.ctx))
            eye.night = rig.clock.now()
            self.assertTrue(eye.calls_home(rig.ctx))
            self.assertFalse(eye.calls_home(rig.ctx, for_quest=True))
            bag["now"] = 60
            self.assertFalse(eye.calls_home(rig.ctx))
            self.assertFalse(eye.due(rig.ctx))  # and it hunts nothing


def red(text):
    out = PromptText(text)
    out.red, out.key = True, False
    return out


class Settings(unittest.TestCase):
    def load(self, saved):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.json"
            path.write_text(json.dumps(saved), encoding="utf-8")
            return st.load(path)["memory_match"]

    def test_only_what_is_known(self):
        self.assertEqual(self.load({}), {"games": dict.fromkeys(st.MEMORY_GAMES, False), "blacklist": []})
        got = self.load({"memory_match": {"games": {"normal": True, "mega": 1, "x": True}, "blacklist": ["treat", 3, "x", "treat"]}})
        self.assertEqual(got, {"games": {**dict.fromkeys(st.MEMORY_GAMES, False), "normal": True}, "blacklist": ["treat"]})
        for bad in (True, [], {"games": [], "blacklist": "treat"}, {"games": None}):
            self.assertEqual(self.load({"memory_match": bad}), {"games": dict.fromkeys(st.MEMORY_GAMES, False), "blacklist": []})


if __name__ == "__main__":
    unittest.main()
