"""The machines of Beesmas: their prompts, what comes after E, the ones that aren't unlocked, the Honey Wreath, and how
much of a run they take (against tests/test_errands.Rig, which fails the test when E goes down on anything but the
prompt it has just read)."""

import math
import types
import unittest

from bss.core.contracts import StopRequested
from bss.macro import errands, live
from bss.macro import settings as st
from bss.macro.died import Died
from bss.macro.drops import FeedWatch
from bss.macro.engine import Engine
from bss.macro.errands import LOCKED_S, MACHINES, PATIENCE_S, DispenserTask, WreathTask, collect, judge
from bss.macro.rejoin import PromptText
from bss.macro.routes import load_route
from tests.test_errands import NOW, READY, Case

# What the wiki has them say before their quest is done
LOCKED = {"wreath": "This Wreath looks frankly uninspired...",
          "stockings": "This mantle looks so barren without Stockings on the hooks...",
          "feast": "An empty plate... where's the Beesmas Feast, Polar Bear?",
          "gingerbread": "This Gingerbread House is far from complete...",
          "snow_machine": "The Snow Machine is missing some integral parts...",
          "candles": "The red bees are having trouble lighting the candles...",
          "samovar": "This strange thing is looking a little rusty...",
          "lid_art": "This art is missing something... It's not very impactful.",
          "gummy_beacon": "The satellite dish isn't working, but it still emits bad vibes..."}

# What the game showed and the macro read at each on 2026-12-25, before their quests were done
READ = {"stockings": "This mantle looks so barren | without Stockings on the hooks...",
        "feast": "An empty plate... Where's the | Beesmas Feast, Polar Bear? | An empty plate... Wherels the",
        "gingerbread": "This Gingerbread House is far | from complete...",
        "snow_machine": "The Snow Machine is missing | someontegral parts... | some integral parts...",
        "candles": "The Red Bees are having | trouble lighting the candles...",
        "samovar": "This strange thing is looking a | little rusty...",
        "lid_art": "This art is missing something. | It's not very impactful... | Itrs not very impactful...",
        "gummy_beacon": "This satellite dish isn't working, | but it still emits bad vibes... | This satellite dish "
                        "isnrt working,"}


def on(*names):
    return {"beesmas": {**st.DEFAULTS["beesmas"], **dict.fromkeys(names, True)}}


def red(text):
    out = PromptText(text)
    out.red, out.key = True, False
    return out


def left(seconds):
    s = int(seconds)
    return f"({s // 3600}:{s // 60 % 60:02}:{s % 60:02})"


class Prompts(unittest.TestCase):
    def test_all_of_them_and_nothing_else(self):
        self.assertEqual(sorted(LOCKED), sorted(st.BEESMAS))
        self.assertEqual(sorted((*MACHINES, "wreath")), sorted(st.BEESMAS))
        self.assertEqual(sorted(n for n, p in errands.places().items() if p.get("quest")), sorted(st.BEESMAS))
        self.assertFalse(any(st.DEFAULTS["beesmas"].values()))

    def test_however_the_game_words_it(self):
        """None has been read in the game: any verb, the owner's name or not, and the reader's slips."""
        for name, texts in {
                "stockings": ("Check the Stockings", "Check Inside Brown Bear's Stockings", "Use the Stockings", "Stockings"),
                "wreath": ("Admire Black Bear's Honey Wreath", "Use the Honey Wreath", "Admire the Wreath", "Admire the H0ney Wrcath"),
                "feast": ("Dig into Polar Bear's Beesmas Feast", "Use the Beesmas Feast", "Dig Into the Feast"),
                "gingerbread": ("Check Mother Bear's Gingerbread House", "Use the Gingerbread House", "Check the Ginger bread House"),
                "snow_machine": ("Use Bucko Bee's Snow Machine", "Activate the Snow Machine", "Use the SnowMachine", "Use the 5now Machlne"),
                "candles": ("Admire Riley Bee's Honeyday Candles", "Light the Honeyday Candles", "Admire the Honey day Candles"),
                "samovar": ("Use Dapper Bear's Samovar", "Use the Sam0var", "Activate the Samovar"),
                "lid_art": ("Gander at the Lid Art", "Gander at Onetts LidArt", "Use Onett's Lid Art", "Gander at the Art on The Lid"),
                "gummy_beacon": ("Activate the Gummy Beacon", "Use Gummy Bear's Beacon")}.items():
            for text in texts:
                self.assertEqual(judge(name, text), ("ready", None), text)
                self.assertEqual(judge(name, text + " (28:05)"), ("cooldown", 1685), text)

    def test_one_that_asks_for_anything_is_refused(self):
        for name in st.BEESMAS:
            its = READY[name].split(" ", 1)[1]
            for text in (f"Spend 5 Tickets to Use {its}", f"Spend 1 Snowflake to {READY[name]}", f"Donate to {its}",
                         f"Buy {its}", f"{READY[name]} for 1,000,000 Honey", f"{READY[name]} (10 Tickets)",
                         f"Give 6 Blueberries to {its}", f"Trade for {its}", f"Exchange Gumdrops at {its}",
                         f"You need 10 Gingerbread Bears for {its}", f"{READY[name]} | Shop", f"Purchase {its}",
                         f"Sacrifice a Bee to {its}", f"Craft {its}", f"{READY[name]} 25 Robux"):
                self.assertEqual(judge(name, text)[0], "refused", f"{text} at {name}")

            for text in (f"Spekdz25 Snowflakes to {READY[name]}", f"ucve 10 Coconuts to {its}", f"{READY[name]} (10)"):
                self.assertIn(judge(name, text)[0], ("refused", "other"), f"{text} at {name}")  # however it is misread

    def test_one_that_takes_something_without_a_number(self):
        for name in st.BEESMAS:
            its = "the " + READY[name].split(" the ")[-1] if " the " in READY[name] else READY[name].split(" ", 1)[1]
            for text in (f"Use a Gumdrop to {READY[name]}", f"Fill {its} with Royal Jelly", f"Contribute Coconuts to {its}",
                         f"Don te to {its}", f"{READY[name]} for Star Jelly", f"Upgrade {its}", f"{READY[name]} 1jCoconuts",
                         f"{READY[name]} for5 Cloud Vials", f"Insert 2d Bitterberries in {its}", f"{READY[name]} (1e Eggs)"):
                self.assertEqual(judge(name, text)[0], "refused", f"{text} at {name}")
        for name, text in (("feast", "Dig 1nto the Beesmas Feast"), ("feast", "Dig In to the Beesmas Feast"),
                           ("lid_art", "Gander at 0nett's Lid Art"), ("gingerbread", "Check the Gingerbread H0use")):
            self.assertEqual(judge(name, text), ("ready", None), text)

    def test_two_words_that_are_no_wreath(self):
        for text in ("Rea the Sign", "Browse the Treat Sh p"):
            self.assertNotEqual(judge("wreath", text)[0], "ready", text)
        self.assertEqual(judge("wreath", "Admire the Honey Wr eath"), ("ready", None))

    def test_the_summoner_and_the_like_are_no_machines_of_ours(self):
        for text in ("Summon the Snowbear", "Use the Snowbear Summoner", "Talk to Black Bear", "Talk to Onett", "Talk to Gummy Bear",
                     "Use the Treat Dispenser", "Use the Vending Machine", "Use the Robo Party Cake", "Open the Presents",
                     "Donate to the Wind Shrine", "Check the Naughty List", "Use the Winter Memory Match",
                     "Talk to Riley Bee | Admire the Honeyday Candles"):
            for name in st.BEESMAS:
                self.assertNotEqual(judge(name, text)[0], "ready", f"{text} at {name}")

    def test_before_the_quest_is_done(self):
        for name, text in (*LOCKED.items(), *READ.items()):
            for other in st.BEESMAS:
                self.assertNotIn(judge(other, text)[0], ("ready", "cooldown"), f"{text} at {other}")
            self.assertEqual(judge(name, text)[0], "locked", name)


class Trips(Case):
    def way(self, name):
        return errands.places()[name]["route"]

    def test_collects_and_picks_up_what_it_drops(self):
        for name in st.BEESMAS:
            place, state = errands.places()[name], {}
            wait = place["wait"]
            rig = self.rig({self.way(name): [READY[name], f"{READY[name]} {left(wait - 2)}"]}, settings=on(name), state=state)
            self.assertEqual(collect(rig.ctx, name), "collected", name)
            self.assertEqual(rig.presses, [READY[name]])
            self.assertEqual(rig.trips, [r for r in (self.way(name), place.get("after"), place.get("home", "reset_to_hive")) if r])
            self.assertAlmostEqual(self.left(rig, name), wait - 2, delta=5, msg=name)
            self.assertEqual(rig.ctx.state["where"], "hive")

    def test_nothing_is_walked_over_when_nothing_was_collected(self):
        for name in st.BEESMAS:
            for texts in (f"{READY[name]} (28:00)", LOCKED[name], "", [READY[name]], "Use the Treat Dispenser"):
                rig = self.rig({self.way(name): texts}, settings=on(name))
                self.assertNotEqual(collect(rig.ctx, name), "collected", (name, texts))
                self.assertNotIn(errands.places()[name].get("after"), rig.trips)

    def test_one_that_is_not_unlocked_is_left_alone(self):
        """Its own text, none at all, or a prompt that E doesn't change: not there again for two hours, said once."""
        for name in st.BEESMAS:
            for text, presses in ((LOCKED[name], 0), ("", 0), (red(""), 0), ([READY[name]], 3)):
                rig = self.rig({self.way(name): text}, settings=on(name))
                for again in (1, 2):
                    self.assertEqual(collect(rig.ctx, name), "locked", (name, text))
                    self.assertEqual(rig.trips.count(self.way(name)), again)
                    self.assertAlmostEqual(self.left(rig, name), LOCKED_S, delta=60)
                    self.assertEqual(len(rig.presses), presses * again)
                    said, = rig.said("locked")
                    self.assertIn(f"not unlocked yet? It needs the quest \"{errands.places()[name]['quest']}\"", said["message"])
                    self.assertEqual(rig.said("warn")[presses // 3 * again:], [])

    def test_one_that_asks_for_something_is_said_to(self):
        rig = self.rig({self.way("samovar"): "Spend 5 Tickets to Use the Samovar"}, settings=on("samovar"))
        self.assertEqual(collect(rig.ctx, "samovar"), "locked")
        self.assertEqual((rig.presses, rig.trips.count(self.way("samovar"))), ([], 1))
        self.assertIn("asks for something", rig.said("locked")[0]["message"])
        self.assertAlmostEqual(self.left(rig, "samovar"), LOCKED_S, delta=60)

    def test_e_shows_that_it_is_not_unlocked(self):
        rig = self.rig({self.way("samovar"): [READY["samovar"], LOCKED["samovar"]]}, settings=on("samovar"))
        self.assertEqual(collect(rig.ctx, "samovar"), "locked")
        self.assertEqual(len(rig.presses), 1)
        self.assertAlmostEqual(self.left(rig, "samovar"), LOCKED_S, delta=60)

    def test_one_that_worked_before_was_only_missed(self):
        rig = self.rig({self.way("feast"): [READY["feast"], f"{READY['feast']} (1:29:58)", ""]}, settings=on("feast"))
        collect(rig.ctx, "feast")
        self.assertEqual(collect(rig.ctx, "feast"), "missed")
        self.assertEqual(rig.trips.count(self.way("feast")), 3)  # once, and then tried twice
        self.assertAlmostEqual(self.left(rig, "feast"), errands.RETRY_S, delta=60)
        self.assertEqual(rig.said("locked"), [])

    def test_a_red_box_without_a_time_we_can_read(self):
        """On cooldown, or a text we don't know: not back there every ten minutes."""
        rig = self.rig({self.way("candles"): red(READY["candles"])}, settings=on("candles"))
        self.assertEqual(collect(rig.ctx, "candles"), "cooldown")
        self.assertEqual((rig.presses, self.left(rig, "candles") // 60), ([], 120 - 1))

    def test_an_after_walk_that_fails_costs_nothing(self):
        rig = self.rig({self.way("candles"): [READY["candles"], f"{READY['candles']} (3:59:58)"]}, settings=on("candles"),
                       fail=("gtc_candles_after",))
        self.assertEqual(collect(rig.ctx, "candles"), "collected")
        self.assertEqual(rig.ctx.state["where"], "hive")


class PickedUp(Case):
    """Counting what a machine drops. The feed is read whenever the character walks over it, by the watch the run has but
    without its thread."""

    TREAT, OIL, CAP = (f"+1 {item} (from Stockings)" for item in ("Treat", "Oil", "Elf Cap"))

    def visit(self, name, *walks, looks=3, fail=(), on_walk=lambda n: None):
        """Collect from it, with these lines in the feed on the first walk over what it dropped, the second..."""
        place, wait = errands.places()[name], errands.places()[name]["wait"]
        rig = self.rig({place["route"]: [READY[name], f"{READY[name]} {left(wait - 2)}"]}, settings=on(name), fail=fail)
        rig.over, rig.watches, rig.first = [], [], []

        class Watch(FeedWatch):
            def __enter__(self):
                rig.watches.append(self)
                self.see("+1 Oil (from Clover Field)")
                return self

            def __exit__(self, *_exc):
                rig.watches.append("ended")

            def see(self, *texts):
                self.drops.add(self.now(), [(31 * i, t) for i, t in enumerate(texts)])
        rig.ctx.feed_watch = lambda drops: Watch(None, drops, rig.clock.now)
        run = rig.ctx.runner.run

        def go(route, **kw):
            if route == place["after"]:
                rig.first.append(kw.get("first", 0))
                rig.over.append(rig.steps)
                on_walk(len(rig.first))
                for _ in range(looks):
                    rig.watches[-1].see(*walks[len(rig.first) - 1])
            run(route, **kw)
        rig.ctx.runner.run = go
        try:
            self.assertEqual(collect(rig.ctx, name), "collected")
        finally:
            self.assertEqual(rig.watches[1:], ["ended"])
        self.assertEqual(rig.presses, [READY[name]])  # one E, whatever was seen
        self.assertAlmostEqual(self.left(rig, name), wait - 2, delta=25)
        self.assertEqual(len(rig.said("collected")), 1)
        self.assertEqual(rig.ctx.state["where"], "hive")
        return rig

    def test_all_three_at_once(self):
        rig = self.visit("stockings", [self.TREAT, self.OIL, self.CAP], looks=2)
        said, = rig.said("picked_up")
        self.assertEqual(said, {"what": "stockings", "count": 3, "of": 3, "items": "Treat, Oil, Elf Cap", "walks": 1,
                                "feed": [self.TREAT, self.OIL, self.CAP], "message": "stockings: 3 of 3: Treat, Oil, Elf Cap"})
        self.assertEqual((rig.first, rig.said("picked_short")), ([0], []))

    def test_the_third_on_the_second_walk(self):
        rig = self.visit("stockings", [self.TREAT, self.OIL], [self.CAP])
        self.assertEqual(rig.first, [0, 1])  # not the wait for the things to fall again
        said, = rig.said("picked_up")
        self.assertEqual((said["message"], said["walks"]), ("stockings: 3 of 3: Treat, Oil, Elf Cap", 2))

    def test_never_a_third_walk(self):
        rig = self.visit("stockings", [self.TREAT, self.OIL, "Somebody123 is here"], [self.TREAT])
        self.assertEqual((rig.first, rig.said("picked_up")), ([0, 1], []))
        said, = rig.said("picked_short")
        self.assertEqual(said["message"], "warning: stockings: 2 of 3 seen after 2 walks: Treat, Oil")
        self.assertEqual((said["count"], said["of"], said["feed"][-1]), (2, 3, "Somebody123 is here"))
        rig = self.visit("stockings", [], [])
        self.assertEqual(rig.said("picked_short")[0]["message"], "warning: stockings: 0 of 3 seen after 2 walks")

    def test_when_the_feed_could_not_be_read(self):
        rig = self.visit("stockings", [], [], looks=1)
        said, = rig.said("picked_short")
        self.assertEqual((said["message"], said["looks"]), ("stockings: couldn't read the messages, so not counted", 2))
        self.assertNotIn("count", said)

    def test_no_second_walk_from_who_knows_where(self):
        rig = self.visit("stockings", [self.TREAT] * 2, looks=4, fail=("gtc_stockings_after",))
        self.assertEqual((rig.first, len(rig.said("warn"))), ([0], 1))
        self.assertEqual(rig.said("picked_short")[0]["message"], "warning: stockings: 2 of 3 seen after 1 walk: Treat x2")

    def test_candles(self):
        wax = "+{} Soft Wax (from Honeyday Candles)"
        rig = self.visit("candles", [wax.format(2), "+9 Treat (from Honeyday Candles)"], [wax.format(3)])
        self.assertEqual((rig.first, rig.over[1]), ([0, 1], "w"))  # back to where that way began
        self.assertEqual(rig.said("picked_up")[0]["message"], "candles: 3 of 3: Soft Wax x3")

    def test_where_nobody_knows_how_many(self):
        rig = self.visit("samovar", ["+26 Treat (from Samovar)", "+3 Bitterberry (from Samovar)"])
        said, = rig.said("picked_up")
        self.assertEqual((rig.first, said["of"], said["message"]),
                         ([0], None, "samovar: picked up Treat x26, Bitterberry x3"))
        rig = self.visit("lid_art", [], looks=5)
        self.assertEqual(rig.said("picked_up")[0]["message"], "lid art: saw nothing being picked up")
        rig = self.visit("samovar", [], looks=1)
        self.assertIn("not counted", rig.said("picked_up")[0]["message"])
        self.assertEqual((rig.first, rig.said("picked_short")), ([0], []))

    def test_the_feast_until_nothing_more_comes(self):
        treat, berry, seed = (f"+{n} {what} (from Beesmas Feast)" for n, what in (
            (26, "Treat"), (3, "Bitterberry"), (5, "Sunflower Seed")))
        for walks, first, items in (
                (([treat, berry], [treat, berry]), [0, 1], "Treat x26, Bitterberry x3"),  # nothing new on the second
                (([treat], [berry], [seed]), [0, 1, 1], "Treat x26, Bitterberry x3, Sunflower Seed x5"),
                (([], [treat], []), [0, 1, 1], "Treat x26")):
            rig = self.visit("feast", *walks)
            said, = rig.said("picked_up")
            self.assertEqual((rig.first, said["walks"], said["message"]), (first, len(first), f"feast: picked up {items}"))
            self.assertIn("w", rig.over)  # back to where that way began
        rig = self.visit("feast", [], [])
        self.assertEqual((rig.first, rig.said("picked_up")[0]["message"]), ([0, 1], "feast: saw nothing being picked up"))
        rig = self.visit("feast", [treat], fail=("gtc_feast_after",))
        self.assertEqual((rig.first, len(rig.said("warn"))), ([0], 1))  # not from who knows where

    def test_the_feast_as_the_game_words_it(self):
        """As it was read on 2026-12-28: the second of a kind makes its line say more."""
        dinner = "+{} (from Beesmas Dinner)".format
        rig = self.visit("feast", ["Serving up some Beesmas Dinner", "+293,500 Bond (from Beesmas Dinner)",
                                   dinner("5.804 Treats"), dinner("20 Bitterberries"), dinner("48 Pineapples")], [])
        self.assertEqual(rig.said("picked_up")[0]["message"],
                         "feast: picked up Treats x5804, Bitterberry x20, Pineapple x48")

    def test_the_feasts_walk_ends_where_the_way_back_begins(self):
        """What "again" says is what the walk itself leaves over."""
        x = y = 0.0
        for walk in (s["walk"] for s in load_route("gtc_feast_after")["steps"] if "walk" in s):
            part = walk["tiles"] / math.sqrt(len(walk["keys"]))
            x += part * (("d" in walk["keys"]) - ("a" in walk["keys"]))
            y += part * (("w" in walk["keys"]) - ("s" in walk["keys"]))
        (tiles, key), = errands.places()["feast"]["drops"]["again"]
        self.assertEqual(key, "w")
        self.assertLess(math.hypot(x, y + tiles), 0.1)

    def test_stop_and_death_end_the_watch(self):
        for error in (StopRequested("stop"), Died("died")):
            for at in (1, 2):
                def on_walk(n):
                    if n == at:
                        raise error
                rigs = []
                make = self.rig
                self.rig = lambda *a, **kw: rigs.append(make(*a, **kw)) or rigs[-1]
                with self.assertRaises(type(error)):
                    self.visit("stockings", [self.TREAT], [self.OIL], on_walk=on_walk)
                self.rig = make
                self.assertEqual(len(rigs[0].first), at)
                self.assertEqual([e for e, _i in rigs[0].events if e.startswith("picked")], [])

    def test_a_watch_only_where_something_is_dropped(self):
        made = []
        for name in st.BEESMAS:
            rig = self.rig({errands.places()[name]["route"]: f"{READY[name]} (20:00)"}, settings=on(name))
            rig.ctx.feed_watch = lambda drops: made.append(name) or FeedWatch(lambda: lambda: None, drops)
            self.assertEqual(collect(rig.ctx, name), "cooldown")
            self.assertEqual([e for e, _i in rig.events if e.startswith("picked")], [])
        self.assertEqual(made, ["stockings", "feast", "candles", "samovar", "lid_art"])


class Wreath(Case):
    def wreath(self, bag, prompts=None, **state):
        rig = self.rig({"gtc_wreath": [READY["wreath"], f"{READY['wreath']} (29:58)"] if prompts is None else prompts}, settings=on("wreath"),
                       state={"need_convert": True, "facing_unknown": False, **state})
        look = rig.ctx.detect
        rig.ctx.detect = type("Bag", (), {
            "value": lambda _s, name: bag if name == "backpack_pct" else False if name == "hive_banner" else look(name),
            "__call__": lambda _s, name: _s.value(name)})()
        return rig

    def test_with_half_a_bag_and_before_the_honey_is_made(self):
        for bag, goes in ((50, True), (310, True), (49, False), (None, False)):
            self.assertEqual(WreathTask().ready(self.wreath(bag).ctx), goes, bag)
        rig = self.wreath(80)
        task = WreathTask()
        self.assertGreater(task.priority, live.ConvertTask.priority)
        task.run(rig.ctx)
        self.assertEqual(rig.trips, ["gtc_wreath", "gtc_wreath_after", "leave_alcove"])  # no reset, no honey made first
        self.assertTrue(rig.ctx.state["need_convert"])  # the balloon, and what the wreath left
        self.assertFalse(task.ready(rig.ctx))

    def test_only_from_the_hive(self):
        for state in ({"where": "field"}, {"need_convert": False}, {"facing_unknown": True}, {"needs_you": "x"}):
            self.assertFalse(WreathTask().ready(self.wreath(80, **state).ctx), state)

    def test_the_bag_is_never_lost_to_a_reset(self):
        for texts in ("", LOCKED["wreath"], [READY["wreath"]], "Talk to Black Bear"):
            for works in (set(), {"wreath"}):
                rig = self.wreath(80, texts, machines_work=works)
                WreathTask().run(rig.ctx)
                self.assertEqual(rig.trips, ["gtc_wreath", "leave_alcove"], (texts, works))
                self.assertGreaterEqual(self.left(rig, "wreath"), errands.RETRY_S - 60)


class Order(Case):
    def test_after_the_clock_and_the_pass(self):
        every = {"dispensers": dict.fromkeys(errands.DISPENSERS, True), **on(*st.BEESMAS), "move": "cannon"}
        self.assertEqual(errands.switched_on(every), ["wealth_clock", "ant_pass", *MACHINES, "blueberry", "strawberry", "glue"])
        self.assertNotIn("gummy_beacon", errands.switched_on({**every, "move": "walk"}))  # no way on foot
        self.assertEqual(errands.switched_on({**every, "beesmas": {}}), list(errands.DISPENSERS))
        self.assertEqual(errands.switched_on({**every, "dispensers": {"glue": True, "ant_pass": True}, "beesmas": {"feast": True}}),
                         ["ant_pass", "feast", "glue"])

    def test_a_machine_waits_for_the_next_time_home(self):
        rig = self.rig(settings=on("feast"))
        rig.errands.mark("feast", NOW, wait=0)
        for late, calls in ((0, False), (PATIENCE_S - 1, False), (PATIENCE_S, True)):
            rig.clock.sleep(NOW + late - rig.ctx.now())
            self.assertEqual((errands.due(rig.ctx, "feast"), errands.calls_home(rig.ctx, "feast")), (True, calls))
        self.assertEqual(errands.ready_text("candles"), "candles are ready")
        self.assertEqual(errands.ready_text("lid_art"), "lid art is ready")

    def test_the_quest_menu_tells_which_are_not_unlocked(self):
        rig = self.rig(settings={**on(*MACHINES), "move": "cannon"}, state={"shut": None})
        ctx, menu = rig.ctx, ["Brown Bear's Stockings", "Polar Bear: Polar Bear's Beesmas Feast", "Beesmas Begins"]
        self.assertIsNone(DispenserTask.next(ctx))  # not before the menu was read
        errands.menu_seen(ctx, menu)
        self.assertEqual(ctx.state["shut"], {"stockings", "feast"})
        self.assertEqual(DispenserTask.next(ctx), "gingerbread")
        errands.menu_seen(ctx, None)  # couldn't be read this time
        self.assertEqual(ctx.state["shut"], {"stockings", "feast"})
        ctx.errands.mark("feast", ctx.now(), wait=LOCKED_S)
        errands.menu_seen(ctx, menu[:1])  # turned in, or its heading was missed
        self.assertEqual(DispenserTask.next(ctx), "gingerbread")
        errands.menu_seen(ctx, menu)  # missed: no walk for nothing
        errands.menu_seen(ctx, menu[:1])
        self.assertEqual((ctx.state["shut"], DispenserTask.next(ctx)), ({"stockings", "feast"}, "gingerbread"))
        errands.menu_seen(ctx, menu[:1])  # turned in
        self.assertEqual((ctx.state["shut"], DispenserTask.next(ctx)), ({"stockings"}, "feast"))
        ctx.state["shut"] = None
        errands.menu_seen(ctx, None)
        self.assertEqual(ctx.state["shut"], set())

    def test_a_run_on_quests_asks_the_menu_first(self):
        rig = self.rig()
        settings = {**st.DEFAULTS, **on("feast", "quests"), "mode": "quests"}
        quest = types.SimpleNamespace(title="Polar Bear's Beesmas Feast")
        task = live.make_tasks(rig.ctx, settings, None, (), {}, lambda only=None: [quest])[-1]
        self.assertIsNone(rig.ctx.state["shut"])
        self.assertEqual(task.read(rig.ctx), [quest])
        self.assertEqual(rig.ctx.state["shut"], {"feast"})
        task.read(rig.ctx, "Polar Bear's Beesmas Feast")  # a look at one quest says nothing about the others


class ADay(Case):
    """A run of a day with everything on. The trips take as long as the routes do at movespeed 29, by cannon."""

    TRIP = {"gtc_clock_cannon": 19.5, "gtc_ant_pass": 32, "gtc_blueberry_cannon": 24, "gtc_strawberry": 72,
            "gtc_stockings_cannon": 15, "gtc_feast_cannon": 15, "gtc_gingerbread": 16, "gtc_snow_machine_cannon": 15,
            "gtc_candles": 19, "gtc_samovar_cannon": 25, "gtc_lid_art_cannon": 29, "gtc_gummy_beacon_cannon": 14, "gtc_wreath": 9.5,
            "gtc_stockings_after": 7, "gtc_feast_after": 8, "gtc_candles_after": 7, "gtc_samovar_after": 12.5,
            "gtc_lid_art_after": 9, "gtc_snow_machine_after": 39, "gtc_wreath_after": 12, "leave_alcove": 30, "reset_to_hive": 13}
    OUT_S, HOME_S = 45, 30  # to the field and its sprinkler, and back to the hive

    def play(self, hours=24, bag=0, **settings):
        """(share of the time spent in the field, {place: how often it was collected from})"""
        rig = self.rig()
        ctx, clock, ready_at, field = rig.ctx, rig.clock, {}, [0.0]
        ways = {p["route"]: name for name, p in errands.places().items() if name in READY and not name.startswith(("giver", "boost", "ant_c"))}
        got = dict.fromkeys(ways.values(), 0)

        def run(route, *_):
            clock.sleep(self.TRIP.get(route, 1))
            rig.at = "hive" if route in ("reset_to_hive", "leave_alcove") else route
        ctx.runner = types.SimpleNamespace(run=run, folder=errands.ROUTES_DIR)

        def prompt():
            clock.sleep(0.4)
            name = ways.get(rig.at.removesuffix("_cannon")) or ways.get(rig.at)
            wait = ready_at.get(name, 0) - clock.now()
            text = "" if name is None else READY[name] if wait <= 0 else f"{READY[name]} {left(wait)}"
            rig.read = (text, clock.now())
            return text
        ctx.prompt = prompt

        def pressed():
            name = next(n for n in got if READY[n] == rig.read[0])
            got[name] += 1
            ready_at[name] = clock.now() + errands.places()[name]["wait"]
        rig.pressed_e = pressed
        s = {**st.json.loads(st.json.dumps(st.DEFAULTS)), "move": "cannon", "balloon": False, **settings}
        ctx.settings = s

        class Gather:
            name, priority, rest_s, max_failures, cooldown_s = "gather", 1, 600, 5, 0
            field, check, stay, check_s, max_s = "Pine Tree", None, True, 600, 900

            def ready(self, ctx):
                return not ctx.state.get("need_convert")

            def run(self, ctx):
                clock.sleep(ADay.OUT_S)
                rig.at, since = "field", clock.now()
                while clock.now() < hours * 3600:
                    clock.sleep(self.check_s)
                    if self.check and self.check(ctx) or bag and clock.now() - since >= self.max_s:
                        break
                field[0] += clock.now() - since
                clock.sleep(ADay.HOME_S)
                rig.at = "hive"
                ctx.state.update(where="hive", need_convert=True)

            def time_passed(self, _s):
                pass
        look = ctx.detect
        ctx.detect = type("Bag", (), {"value": lambda _s, n: bag if n == "backpack_pct" else look(n),
                                      "__call__": lambda _s, n: _s.value(n)})()
        engine = Engine(ctx, live.make_tasks(ctx, s, Gather(), (), {}, None), log=ctx.log)
        pick = engine.pick
        engine.pick = lambda: pick() if clock.now() < hours * 3600 else ctx.controller.stop.set()
        engine.run()
        self.assertEqual(rig.said("fail"), [])
        return field[0] / clock.now(), got

    def test_what_they_cost(self):
        clock = {"dispensers": {**st.DEFAULTS["dispensers"], "wealth_clock": True, "ant_pass": True}}
        without, _got = self.play(**clock)
        share, got = self.play(**clock, **on(*MACHINES))
        self.assertGreater(without, 0.95)
        self.assertGreater(share, without - 0.08)
        for name in MACHINES:
            most = 24 * 3600 / errands.places()[name]["wait"]
            self.assertGreaterEqual(got[name], 0.6 * most, name)
        self.assertEqual(got["wreath"], 0)

    def test_the_wreath_calls_nobody_home(self):
        """Every 30 minutes at most, and only when it is home with a bag anyway."""
        alone, got = self.play(**on("wreath"))
        self.assertEqual((got["wreath"], alone > 0.99), (0, True))  # the tool keeps the bag near empty: it stays out
        plain, _got = self.play(bag=90)
        share, got = self.play(bag=90, **on("wreath"))
        self.assertGreater(got["wreath"], 30)
        self.assertGreater(share, plain - 0.03)


class AfterE(unittest.TestCase):
    def test_natros_walks(self):
        """Read off natro_macro.ahk by hand: in our own way of facing, which is where the way there leaves Natro's camera."""
        def walks(name):
            return [(s["walk"]["tiles"], "".join(s["walk"]["keys"])) for s in load_route(name)["steps"] if "walk" in s]
        self.assertEqual(walks("gtc_candles_after"), [(4, "a"), (6, "w"), (10, "s")])  # turned right twice on the way
        self.assertEqual(walks("gtc_feast_after")[:4], [(3, "w"), (1, "wd"), (5, "sd"), (1.5, "sa")])  # and once more, left
        for name in st.BEESMAS:
            after = errands.places()[name].get("after")
            self.assertEqual(after is None, name in ("gingerbread", "gummy_beacon"), name)
            self.assertTrue(after or "drops" not in errands.places()[name], name)
            if after:
                self.assertFalse([s for s in load_route(after)["steps"] if set(s) - {"walk", "wait", "keys"}], after)

    def test_the_walks_that_are_gone_twice(self):
        """The second begins where the first ended: it must be the same way then. Over the Stockings and the Candles the
        steps forward end at them, so only the steps to the sides have to add up."""
        def ends(name):
            at = {"x": 0, "y": 0}

            def go(tiles, keys):
                for key in keys:
                    at["x" if key in "ad" else "y"] += tiles if key in "dw" else -tiles
            for step in load_route(errands.places()[name]["after"])["steps"]:
                if "walk" in step:
                    go(step["walk"]["tiles"], step["walk"]["keys"])
                held = []
                for op, *args in step.get("keys", {}).get("ops", ()):
                    if op == "down":
                        held += [k for k in args if k != "space"]
                    elif op == "up":
                        held = [k for k in held if k not in args]
                    elif op == "tiles":
                        go(args[0], held)
            for tiles, key in errands.places()[name]["drops"].get("again", ()):
                go(tiles, key)
            return at
        self.assertEqual(ends("stockings")["x"], 0)  # forward is s there
        self.assertEqual(ends("candles")["y"], 0)    # and a here
        for name in ("stockings", "candles"):
            self.assertIn("wait", load_route(errands.places()[name]["after"])["steps"][0])  # what first=1 leaves out


if __name__ == "__main__":
    unittest.main()
