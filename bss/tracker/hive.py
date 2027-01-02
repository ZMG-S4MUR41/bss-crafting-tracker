"""The Hive builder's knowledge: the bees, the Hive Combos, and what a hive is worth.

A hive is {"slots": 50 slots, "level": the bees' average level, "aim": "auto" or a colour}. Slots go row by row from
the top left, five in a row; the 2nd and 4th column sit half a slot higher. An empty one is None, else it is a bee:
{"bee": "tadpole", "gifted": True, "mutation": "Energy" or None, "beequip": "elf-cap" or None}.

A Hive Combo is a shape of bees. It works anywhere in the hive, but not turned or mirrored; a bee counts for one combo
only and the same combo counts once. Shapes are in half slots: two bees on top of each other are 2 apart.

The rating says how near a hive is to the best known one of its colour (100). It rests on the guides of players, named
in the guide hives (data/hive.json). Of a beequip it counts which one it is and who wears it, not its stats; gear and
amulets aren't in it.
"""

import json
from collections import Counter
from functools import cache, lru_cache
from pathlib import Path

SIZE, ACROSS = 50, 5
TOP_LEVEL = 25
COLORS = ("blue", "red", "white", "mixed")
MUTATIONS = ("Ability Rate", "Attack", "Convert Amount", "Critical Chance", "Energy", "Gather Amount",
             "Instant Conversion", "Movespeed")
DATA = json.loads((Path(__file__).resolve().parent.parent / "data" / "hive.json").read_text(encoding="utf-8"))
BEES, COMBOS, GUIDES = DATA["bees"], {c["name"]: c for c in DATA["combos"]}, DATA["hives"]
BEEQUIPS = DATA["beequips"]
RARITIES = ("Common", "Rare", "Epic", "Legendary", "Mythic", "Event")
NORMAL = [b for b, x in BEES.items() if x["rarity"] not in ("Mythic", "Event")]

# Most points for each part of the rating
PARTS = (("size", "Bees in the hive", 10), ("level", "Level", 12), ("core", "Main bees", 35),
         ("singles", "Single bees", 12), ("gifted", "Gifted", 8), ("combos", "Hive Combos", 15), ("beequips", "Beequips", 8))
MOST = {key: points for key, _name, points in PARTS}
GOOD_LEVEL = 20     # full points for the level from here on

# ---------------------------------------------------------------- what each colour wants

# What the guides say a combo is worth to a colour, of 10. Others are estimated by worth()
WORTH = {
    "blue": {"Emboldening Song": 10, "Hyper Pop": 9, "Furry Friends": 8, "Floating Wish": 8, "True Blue": 7,
             "Big Snowman": 6, "Bloat Buddies": 6, "Evapor-Hate": 6, "Blue Team Go!": 6, "Unexpected Surprise": 6,
             "Fertile Fields": 5, "Reaction Time": 5, "Lobflation": 5, "Limit Breakers": 5, "Fusion Bomb": 4,
             "The Pluckers": 4, "Liquid Gold": 4, "Hive Hustle": 4, "Tough Crowd": 3, "Fleeting Tune": 0},
    "red": {"Red Faction": 10, "Mythic Trio": 10, "Flames of Fury": 9, "Fervent Wish": 8, "The Kindlers": 7,
            "Fleeting Marks": 7, "Getting Revenge": 7, "Walk On The Wild Side": 6, "Pentamarks": 6, "Red Team Go!": 6,
            "Forest Fire": 5, "Furry Friends": 5, "Little Legion": 4, "Red Buds": 3, "Hot Shot": 2, "Rock Star": 2,
            "Cosmic Coconuts": 2, "Flower Power": 2, "Forever Young": 0, "Fleeting Tune": 0},
    "white": {"Fighter Jet": 10, "Fleeting Marks": 9, "Trampoline": 8, "Big Brothers": 8, "Degunkulation": 8,
              "Furry Friends": 7, "Safari": 7, "Petals in the Wind": 6, "Getting Revenge": 6, "Gummy Force": 5,
              "Tri-Toss": 5, "Greyscale": 5, "The Undyed": 5, "Instant Gratification": 5, "Fleeting Tune": 0},
    "mixed": {"Evapor-Hate": 7, "Safari": 7, "Big Brothers": 7, "Normies": 7, "Red Team Go!": 6, "Blue Team Go!": 6,
              "Fusion Bomb": 6, "Microboosters": 6, "Epic Winners": 6, "The Three Kings": 6, "Crater Conversion": 5,
              "Sillies": 5, "The Undyed": 4, "TNT Time": 4, "Lobbing Links": 4, "Fleeting Tune": 0},
}
BY_KIND = {"pollen": 4, "capacity": 4, "conversion": 3, "stacks": 3, "inspire": 3, "tokens": 2, "nectar": 1,
           "attack": 1}
ENOUGH = {"blue": 34, "red": 45, "white": 45, "mixed": 40}  # worth of all combos together for full points

# The main bees: (bees that fill the part, from, up to, points, what they are for). Full points from "from" on
CORE = {
    "blue": ((("buoyant",), 14, 18, 13, "balloons: capacity and blue pollen"),
             (("tadpole",), 6, 10, 9, "frogs and bubbles"),
             (("diamond",), 8, 12, 5, "turns pollen into honey"),
             (("music",), 3, 4, 5, "Melody and Token Link"),
             (("baby",), 4, 4, 3, "Baby Love: more pollen and luck")),
    "red": ((("spicy",), 9, 12, 9, "flames"), (("precise",), 9, 11, 9, "critical hits"),
            (("vector",), 9, 11, 9, "marks"), (("carpenter",), 1, 3, 3, "marks and honey marks"),
            (("baby",), 2, 3, 3, "Baby Love"), (("tadpole",), 1, 2, 2, "Baby Love and a combo")),
    "white": ((("vector",), 17, 19, 17, "marks and triangulates"), (("precise",), 7, 9, 9, "critical hits"),
              (("carpenter",), 1, 4, 4, "marks and a combo"), (("baby",), 3, 4, 5, "Baby Love")),
    "mixed": ((("baby",), 4, 5, 6, "Baby Love: more pollen and luck"),
              (("music",), 3, 5, 5, "Melody, Focus and Token Link"),
              (("rad", "riley", "shy"), 3, 4, 3, "Red Boost"),
              (("cool", "bucko", "diamond", "frosty"), 3, 6, 4, "Blue Boost"),
              (("hasty", "ninja"), 2, 3, 3, "Haste"), (("looker", "commander"), 2, 3, 2, "Focus"),
              (("shocked", "rage", "exhausted"), 3, 6, 2, "Token Link")),
}
# Before the mythics, as [from at 25 bees, from at 50]. A hive that has all of it gets half of the main bees' points
EARLY = {
    "blue": ((("music",), (5, 4), 5, 6, "Melody and Token Link"), (("baby",), (4, 4), 5, 6, "Baby Love"),
             (("bubble",), (2, 9), 14, 5, "hold the places of Buoyant and Tadpole Bees"),
             (("diamond",), (1, 5), 6, 4, "honey and Blue Boost"), (("frosty",), (2, 1), 3, 2, "Blue Boost")),
    "red": ((("music",), (5, 5), 6, 6, "Melody and Token Link"), (("baby",), (4, 4), 5, 6, "Baby Love"),
            (("demon",), (3, 7), 9, 5, "hold the places of Spicy Bees"),
            (("carpenter",), (3, 6), 7, 4, "marks"), (("shy",), (4, 4), 5, 4, "Red Boost and blooms")),
}
# One of each of these, gifted: for its bonus and its tokens. That many give full points
SINGLES = {
    "blue": (("bubble", "bucko", "bumble", "cool", "ninja", "stubborn", "basic", "shocked", "commander", "looker",
              "bear", "festive", "tabby", "puppy"), 12),
    "red": (("riley", "rad", "fire", "rage", "shy", "stubborn", "basic", "shocked", "hasty", "music", "crimson",
             "bear", "tabby", "digital", "photon"), 12),
    "white": (("honey", "stubborn", "lion", "music", "hasty", "looker", "brave", "demo", "shocked", "commander",
               "basic", "bear", "puppy", "tabby", "windy", "gummy", "digital", "photon"), 14),
    "mixed": ((*NORMAL, "bear", "tabby", "festive"), 26),
}
LEFT_OUT = {"red": ("buoyant", "festive", "gummy")}  # the guides' finished hives go without these
# Beequips worth a place: (which, how many, importance from 3 down to 1, who wears it, the best first, what to look for).
# Nobody named: any bee that can
WEAR = {
    "blue": (("pinecone", 2, 3, ("bear", "bumble", "frosty"), "Pine Tree Forest capacity"),
             ("elf-cap", 2, 3, ("diamond", "tabby", "gummy"), "Honey at Hive"),
             ("camphor-lip-balm", 1, 3, ("bubble",), "Bubble Pollen"),
             ("candy-ring", 1, 3, ("diamond",), "Honey at Hive and much Convert Amount"),
             ("snow-tiara", 1, 3, ("diamond", "shocked", "stubborn"), "Blue Field Capacity"),
             ("reindeer-antlers", 1, 3, ("puppy",), "the ability Focus"),
             ("rose-headband", 1, 2, ("diamond",), "much Convert Amount"),
             ("toy-drum", 1, 2, ("bucko",), "Bee Ability Pollen"),
             ("autumn-sunhat", 1, 2, ("diamond", "looker", "exhausted"), "much Convert Amount"),
             ("bead-lizard", 1, 2, ("basic", "looker", "hasty", "stubborn"), "the ability Token Link"),
             ("whistle", 1, 1, ("cool", "commander"), "the ability Melody"),
             ("festive-wreath", 1, 1, ("festive",), "Honey at Hive"),
             ("beesmas-tree-hat", 3, 1, ("diamond", "buoyant"), "Convert Rate at Hive"),
             ("beret", 2, 1, ("diamond", "buoyant"), "Convert Amount"),
             ("paperclip", 1, 1, ("exhausted", "looker"), "the ability Token Link"),
             ("kazoo", 1, 1, ("buoyant", "shocked"), "a hive bonus for capacity or blue pollen")),
    "red": (("camphor-lip-balm", 1, 3, ("crimson", "stubborn"), "Pepper Patch Pollen"),
            ("toy-drum", 2, 3, ("riley", "brave", "demo"), "Bee Ability Pollen"),
            ("whistle", 1, 3, ("commander", "rage"), "Super-Crit Power"),
            ("pink-shades", 1, 3, ("basic", "shy"), "Super-Crit Power"),
            ("kazoo", 1, 3, ("shocked", "riley"), "Critical Power"),
            ("toy-horn", 2, 3, ("lion", "rage", "crimson"), "Bee Ability Pollen"),
            ("sweatband", 1, 3, ("digital",), "Red Gather Amount, 20% or more"),
            ("paperclip", 2, 2, ("fire", "hasty", "looker"), "the ability Token Link"),
            ("smiley-sticker", 2, 2, ("spicy",), "the ability Honey Mark"),
            ("paper-angel", 2, 2, ("photon", "shy"), "Bee Ability Pollen"),
            ("poinsettia", 2, 2, ("tadpole", "baby"), "Red Pollen"),
            ("charm-bracelet", 1, 2, ("carpenter",), "the ability Melody"),
            ("peppermint-antennas", 1, 1, ("bear",), "Ability Rate"),
            ("bead-lizard", 1, 1, ("hasty", "basic"), "the ability Token Link"),
            ("reindeer-antlers", 1, 1, ("puppy",), "the ability Baby Love")),
    "white": (("toy-drum", 2, 3, ("demo", "brave"), "Bee Ability Pollen"),
              ("paperclip", 2, 3, ("hasty", "stubborn", "looker"), "Token Lifespan or Token Link"),
              ("whistle", 1, 3, ("commander",), "Super-Crit Power"),
              ("pink-shades", 1, 3, ("honey", "basic"), "Super-Crit Power"),
              ("kazoo", 1, 3, ("shocked",), "Super-Crit Power"),
              ("toy-horn", 1, 3, ("lion",), "Bee Ability Pollen"),
              ("smiley-sticker", 2, 3, ("precise", "basic", "honey", "stubborn"), "the ability Honey Mark"),
              ("sweatband", 1, 3, ("digital",), "White Gather Amount, 26% or more"),
              ("paper-angel", 2, 3, ("photon", "shy", "bomber"), "Bee Ability Pollen"),
              ("bead-lizard", 1, 1, ("basic", "looker", "brave"), "the ability Token Link"),
              ("peppermint-antennas", 1, 1, ("bear", "windy"), "Ability Rate"),
              ("reindeer-antlers", 1, 1, ("puppy",), "the ability Baby Love")),
    "mixed": (("pinecone", 2, 3, ("bear", "bumble", "bucko", "stubborn"), "Pine Tree Forest capacity"),
              ("paper-angel", 2, 3, ("shy", "bomber", "rascal"), "Bee Ability Pollen"),
              ("elf-cap", 2, 2, ("diamond", "tabby", "carpenter"), "Honey at Hive"),
              ("toy-drum", 2, 2, ("brave", "demo", "bucko", "riley"), "Bee Ability Pollen"),
              ("bead-lizard", 1, 1, ("basic", "looker"), "the ability Token Link")),
}
DRESSED = {"blue": 32, "red": 36, "white": 36, "mixed": 20}  # importance of all worn ones together for full points
AVOID = {"blue": ("sweatband",), "white": ("autumn-sunhat",)}  # the guides say so
PLACES = 15         # beequips in one hive at most; most players have up to 13 places
# The mutations that suit a bee, the best first; None: every other bee
MUTATED = {
    "blue": {"buoyant": ("Ability Rate", "Movespeed"), "tadpole": ("Movespeed", "Ability Rate"), "diamond": ("Convert Amount",),
             "puppy": ("Movespeed", "Ability Rate"), "digital": ("Ability Rate", "Gather Amount"),
             **dict.fromkeys(("bear", "festive", "tabby"), ("Ability Rate",)), None: ("Movespeed",)},
    "red": {"precise": ("Movespeed", "Attack"), "spicy": ("Attack", "Ability Rate"), "vector": ("Movespeed", "Ability Rate"),
            "digital": ("Gather Amount",), **dict.fromkeys(("bear", "tabby"), ("Ability Rate",)), None: ("Movespeed",)},
    "white": {"vector": ("Movespeed", "Ability Rate"), "precise": ("Movespeed", "Ability Rate"), "digital": ("Gather Amount",),
              **dict.fromkeys(("bear", "tabby"), ("Ability Rate",)), None: ("Movespeed",)},
    "mixed": {},
}
WEAK = 4    # bees aren't moved or asked for to get a combo worth less than this


def plural(n, bee, gifted=False):
    name = ("gifted " if gifted else "") + BEES[bee]["name"]
    return f"{n} {name}{'' if n == 1 else 's'}"


def listed(things):
    things = list(things)
    return ", ".join(things[:-1]) + " and " + things[-1] if len(things) > 1 else "".join(things)


# ---------------------------------------------------------------- hives

def new_hive():
    return {"slots": [None] * SIZE, "level": 1, "aim": "auto"}


def bee(name, gifted=False, mutation=None, beequip=None):
    return {"bee": name, "gifted": bool(gifted), "mutation": mutation, "beequip": beequip}


def can_wear(s, beequip):
    """Whether this bee can wear it. Its level isn't asked for: only the hive's average is known."""
    q, b = BEEQUIPS[beequip], BEES[s["bee"]]
    return ((not (q.get("bees") or q.get("rarity") or q.get("color")) or s["bee"] in q.get("bees", ())
             or b["rarity"] in q.get("rarity", ()) or b["color"] == q.get("color"))
            and (s["gifted"] or not q.get("gifted")) and bool(s["mutation"] or not q.get("mutated"))
            and q.get("mutation") in (None, s["mutation"]))


def who_wears(beequip):
    """The bees a beequip is for, in words."""
    q = BEEQUIPS[beequip]
    more = ("gifted " if q.get("gifted") else "") + ("mutated " if q.get("mutated") else "")
    if q.get("bees"):
        text = listed(BEES[b]["name"].removesuffix(" Bee") for b in q["bees"]) + " Bee" + "s" * (len(q["bees"]) > 1)
    elif q.get("rarity"):
        text = " or ".join(filter(None, (", ".join(q["rarity"][:-1]), q["rarity"][-1]))).lower() + " bees"
    else:
        text = f"{q.get('color', '')} bees".strip()
    if q.get("mutation"):
        text += f" with the mutation {q['mutation']}"
    return f"{more}{text}" if more or q.get("bees") or q.get("rarity") or q.get("color") or q.get("mutation") else "any bee"


def worn(hive):
    """{beequip: the slots whose bees wear it}"""
    out = {}
    for k, s in enumerate(hive["slots"]):
        if s and s["beequip"]:
            out.setdefault(s["beequip"], []).append(k)
    return out


def why_not(hive, slot, beequip, moving=False):
    """Why the bee in this slot can't get this beequip, None if it can. moving: it comes from another bee."""
    s, q, have = hive["slots"][slot], BEEQUIPS[beequip], worn(hive)
    if not s:
        return "Beequips go on a bee: this slot is empty."
    if not can_wear(s, beequip):
        return f"{q['name']} is for {who_wears(beequip)}."
    others = [k for k in have.get(beequip, ()) if k != slot]
    if not moving and len(others) >= q["limit"]:
        return f"A hive can have {q['limit']} {q['name']}{'' if q['limit'] == 1 else 's'} at most."
    if not moving and not s["beequip"] and sum(map(len, have.values())) >= PLACES:
        return f"A hive can have {PLACES} beequips at most."
    return None


def undressed(s):
    """The bee, without its beequip if it can't wear that any more."""
    return dict(s, beequip=None) if s and s["beequip"] and not can_wear(s, s["beequip"]) else s


def checked(saved):
    """A hive from the save file, whatever is in it: what isn't understood is left out."""
    hive, saved = new_hive(), saved if isinstance(saved, dict) else {}
    slots = saved.get("slots")
    for k, s in enumerate(slots[:SIZE] if isinstance(slots, list) else ()):
        if isinstance(s, dict) and isinstance(s.get("bee"), str) and s["bee"] in BEES:
            mutation, beequip = s.get("mutation"), s.get("beequip")
            hive["slots"][k] = bee(s["bee"], s.get("gifted") is True, mutation if mutation in MUTATIONS else None)
            if isinstance(beequip, str) and beequip in BEEQUIPS and not why_not(hive, k, beequip):
                hive["slots"][k]["beequip"] = beequip
    level = saved.get("level")
    if isinstance(level, int) and not isinstance(level, bool):
        hive["level"] = min(TOP_LEVEL, max(1, level))
    if saved.get("aim") in COLORS:
        hive["aim"] = saved["aim"]
    return hive


def xy(slot):
    """Where a slot is, in half slots from the top left."""
    row, x = divmod(slot, ACROSS)
    return x, 2 * row + (x + 1) % 2


def slot_at(x, y):
    """The slot there, None outside the hive."""
    row, odd = divmod(y - (x + 1) % 2, 2)
    return row * ACROSS + x if 0 <= x < ACROSS and not odd and 0 <= row < SIZE // ACROSS else None


def filled(hive):
    return [k for k, s in enumerate(hive["slots"]) if s]


def color_of(hive):
    """The colour a hive is rated as: what you chose, else what its bees say."""
    if hive["aim"] in COLORS:
        return hive["aim"]
    have = [s["bee"] for s in hive["slots"] if s]
    if not have:
        return "blue"
    if have.count("vector") >= 13:
        return "white"
    share = Counter(BEES[b]["color"] for b in have)
    best = max(("blue", "red"), key=lambda c: share[c])
    return best if share[best] >= 0.34 * len(have) else "mixed"


# ---------------------------------------------------------------- combos

@cache
def places(name):
    """Everywhere a combo fits: for each place ((slot, bee, has to be gifted), ...)."""
    out = []
    for x in range(ACROSS):
        for y in range(2 * SIZE // ACROSS + 1):
            spots = [(slot_at(x + dx, y + dy), b, bool(g)) for dx, dy, b, *g in COMBOS[name]["bees"]]
            if all(slot is not None for slot, _b, _g in spots):
                out.append(tuple(spots))
    return out


@cache
def worth(name, color):
    """What a combo is worth to a hive of this colour, 0 to 10."""
    if name in WORTH[color]:
        return WORTH[color][name]
    combo = COMBOS[name]
    text = " ".join(combo["effects"])
    points = BY_KIND[combo["kind"]]
    for other in ("Red", "Blue", "White"):
        if color != "mixed" and f"{other} " in text and other.lower() != color and color.title() not in text:
            return 1
    return points


def lobs(name):
    """Whether what it does is mostly throwing tokens: you have to catch them, and the macro doesn't."""
    effects = COMBOS[name]["effects"]
    return sum(" lob" in e or "Lob" in e for e in effects) * 2 > len(effects)


def fits(s, name, gifted):
    return s is not None and s["bee"] == name and (s["gifted"] or not gifted)


def _without_sharing(found, most=4000):
    """The places that are worth most together when no bee is used twice and every combo counts once."""
    found = sorted(found, key=lambda f: (-f[0], len(f[2]), f[1]))
    after = [0] * (len(found) + 1)          # what could still come, each combo once
    names = set()
    for k in range(len(found) - 1, -1, -1):
        after[k] = after[k + 1] + (found[k][0] if found[k][1] not in names else 0)
        names.add(found[k][1])
    best, steps = [-1.0, ()], [0]

    def look(k, got, used, have, chosen):
        steps[0] += 1
        if got > best[0]:
            best[:] = [got, chosen]
        if k == len(found) or steps[0] > most or got + after[k] <= best[0]:
            return
        value, name, slots = found[k]
        if name not in have and not used & slots:
            look(k + 1, got + value, used | slots, have | {name}, (*chosen, found[k]))
        look(k + 1, got, used, have, chosen)
    look(0, 0.0, frozenset(), frozenset(), ())
    return best[1]


def standing(hive, ready=True):
    """[(combo, its slots)] whose bees stand in the right shape. ready=False: also those that only miss a gifted bee
    or the mutation."""
    slots, out = hive["slots"], []
    have = {s["bee"] for s in slots if s}
    for name, combo in COMBOS.items():
        if not all(b[2] in have for b in combo["bees"]):
            continue
        mutation = combo.get("mutation")
        for spots in places(name):
            if all(fits(slots[k], b, g and ready) and (not ready or not mutation or slots[k]["mutation"] == mutation)
                   for k, b, g in spots):
                out.append((name, tuple(k for k, _b, _g in spots)))
    return out


def active(hive, color=None):
    """The combos that work: {name: its slots}. Where two want the same bee, the one worth more to the colour."""
    color = color or color_of(hive)
    found = [(worth(name, color) + 0.01, name, frozenset(slots)) for name, slots in standing(hive)]
    return {name: tuple(sorted(slots)) for _value, name, slots in _without_sharing(found)}


def lacks(name, slots_of):
    """What bees of these kinds still need for a combo: ([bees to gift], [bees to mutate]). slots_of: the bees."""
    combo, left = COMBOS[name], list(slots_of)
    gift, mutate = [], []
    for _x, _y, b, *g in sorted(combo["bees"], key=len, reverse=True):
        mine = [s for s in left if s["bee"] == b]
        if not mine:
            return None
        s = max(mine, key=lambda s: (s["gifted"] or not g, s["mutation"] == combo.get("mutation")))
        left.remove(s)
        if g and not s["gifted"]:
            gift.append(b)
        if combo.get("mutation") and s["mutation"] != combo["mutation"]:
            mutate.append(b)
    return gift, mutate


# ---------------------------------------------------------------- moving bees so that combos work

def _hand_out(cells, slots):
    """Which bee goes where: cells are [(slot, bee, gifted, mutation)]. Returns {slot: the slot its bee is in now}, or
    None. The cells that ask for most choose first, and a bee that is right already stays."""
    def good(k, cell):
        return fits(slots[k], cell[1], cell[2]) and (not cell[3] or slots[k]["mutation"] == cell[3])
    out, taken = {}, set()
    for cell in cells:
        if good(cell[0], cell):
            out[cell[0]] = cell[0]
            taken.add(cell[0])
    for cell in sorted(cells, key=lambda c: -(bool(c[2]) + 2 * bool(c[3]))):
        if cell[0] in out:
            continue
        mine = [k for k, s in enumerate(slots) if s and k not in taken and good(k, cell)]
        if not mine:
            return None
        pick = min(mine, key=lambda k: (slots[k]["gifted"] and not cell[2], bool(slots[k]["mutation"]) and not cell[3]))
        out[cell[0]] = pick
        taken.add(pick)
    return out


def _enough_bees(names, slots):
    need = [(-1, b, bool(g), COMBOS[n].get("mutation")) for n in names for _x, _y, b, *g in COMBOS[n]["bees"]]
    left = [s for s in slots if s]
    for _slot, b, g, mutation in sorted(need, key=lambda c: -(bool(c[2]) + 2 * bool(c[3]))):
        mine = [s for s in left if fits(s, b, g) and (not mutation or s["mutation"] == mutation)]
        if not mine:
            return False
        pick = min(mine, key=lambda s: (s["gifted"] and not g, bool(s["mutation"]) and not mutation))
        left = [s for s in left if s is not pick]
    return True


def _choose(names, slots, color, most=3000):
    """The combos worth most together that there are enough bees for."""
    names = sorted(names, key=lambda n: (-worth(n, color), len(COMBOS[n]["bees"]), n))[:16]
    after = [sum(worth(n, color) for n in names[k:]) for k in range(len(names) + 1)]
    best, steps = [0, ()], [0]

    def look(k, got, chosen):
        steps[0] += 1
        if got > best[0]:
            best[:] = [got, chosen]
        if k == len(names) or steps[0] > most or got + after[k] <= best[0]:
            return
        if _enough_bees((*chosen, names[k]), slots):
            look(k + 1, got + worth(names[k], color), (*chosen, names[k]))
        look(k + 1, got, chosen)
    look(0, 0, ())
    return list(best[1])


def _place(names, hive, most=20000):
    """A place for each combo, none sharing a slot, with as many bees as possible where they are: {combo: its spots}."""
    slots, steps, out = hive["slots"], [0], {}
    there = set(filled(hive))
    tries = {n: sorted((p for p in places(n) if all(k in there for k, _b, _g in p)),
                       key=lambda p: -sum(fits(slots[k], b, g) for k, b, g in p)) for n in names}
    order = sorted(names, key=lambda n: -len(COMBOS[n]["bees"]))

    def look(k, used):
        steps[0] += 1
        if k == len(order):
            return True
        if steps[0] > most:
            return False
        for p in tries[order[k]]:
            mine = {slot for slot, _b, _g in p}
            if not used & mine:
                out[order[k]] = p
                if look(k + 1, used | mine):
                    return True
                del out[order[k]]
        return False
    return out if look(0, frozenset()) else None


def arrange(hive, color=None):
    """The same bees in better places. Returns (the new hive, its combos, [(slot, slot) that change places, in this
    order]), or None if moving them makes no more combos than there are."""
    color = color or color_of(hive)
    slots = hive["slots"]
    bees, now = [s for s in slots if s], active(hive, color)
    had = sum(worth(n, color) for n in now)
    can = [n for n in COMBOS if worth(n, color) >= WEAK and lacks(n, bees) == ([], [])]
    names = _choose(can, slots, color)
    while names and sum(worth(n, color) for n in names) > had:
        spots = _place(names, hive)
        cells = [(k, b, g, COMBOS[n].get("mutation")) for n, p in (spots or {}).items() for k, b, g in p]
        where = _hand_out(cells, slots) if cells else None
        if where is not None:
            new, combos, swaps = _moved(hive, where)
            if sum(worth(n, color) for n in combos) > had:
                return new, combos, swaps
        names.pop()  # the one worth least
    return None


def _moved(hive, where):
    """where: {slot: the slot its bee comes from}. Everyone else stays, or takes a slot that became free."""
    slots = hive["slots"]
    gone = set(where.values())
    for k in filled(hive):
        if k not in where and k not in gone:
            where[k] = k
    free = [k for k in filled(hive) if k not in where]
    rest = [k for k in filled(hive) if k not in set(where.values())]
    # the bee that is sent away goes where its follower came from: fewer swaps
    for k in list(rest):
        end = where.get(k)
        while end is not None and end in where and end != k:
            end = where[end]
        if end in free:
            where[end] = k
            free.remove(end)
            rest.remove(k)
    where.update(zip(free, rest))
    new = dict(hive, slots=[slots[where[k]] if k in where else None for k in range(SIZE)])
    at, swaps = {k: k for k in where}, []
    for k in sorted(where):
        if at[k] != where[k]:
            other = next(j for j in at if at[j] == where[k])
            at[k], at[other] = at[other], at[k]
            swaps.append((k, other))
    return new, active(new, color_of(hive)), swaps


def put_combo(hive, name):
    """The hive with this combo in it, where it changes least and breaks no other one. Returns (hive, its slots)."""
    slots, mutation = hive["slots"], COMBOS[name].get("mutation")
    busy = {k for n, ks in active(hive).items() if n != name for k in ks}

    def cost(p):
        return sum(0 if fits(slots[k], b, False) else 1 if slots[k] is None else 3 + 20 * (k in busy) for k, b, _g in p)
    place = min(places(name), key=lambda p: (cost(p), -p[0][0]))
    out = list(slots)
    for k, b, g in place:
        same = slots[k] if fits(slots[k], b, False) else bee(b)
        out[k] = undressed(bee(b, same["gifted"] or g, mutation or same["mutation"], same["beequip"]))
    return dict(hive, slots=out), tuple(k for k, _b, _g in place)


def where_is(slot):
    row, x = divmod(slot, ACROSS)
    return f"column {x + 1}, {row + 1}{'st' if row == 0 else 'nd' if row == 1 else 'rd' if row == 2 else 'th'} from the top"


# ---------------------------------------------------------------- the rating

def _wants(color, n, early):
    """The main bees as (bees, from, up to, points, why)."""
    if not early:
        return CORE[color]
    share = min(1.0, max(0.0, (n - 25) / 25))
    return [(bees, int(at25 + (at50 - at25) * share), high, points, why)
            for bees, (at25, at50), high, points, why in EARLY[color]]


def _core(count, gifted, color, n, early):
    """Points for the main bees, 0 to 1."""
    got = total = 0
    for bees, low, _high, points, _why in _wants(color, n, early):
        have = sum(count[b] for b in bees)
        if color == "blue" and bees == ("baby",) and not early:  # gifted Tadpole Bees make Baby Love too
            have = max(have, min(4, 0.8 * gifted["tadpole"]))
        got += points * min(1, have / low)
        total += points
    return got / total


def _dressed(hive, color):
    """Points for the beequips, 0 to 1: on the bees the guides give them to they count in full, on others less."""
    have, got = worn(hive), 0
    for beequip, many, value, bees, _look in WEAR[color]:
        shares = sorted((1 if not bees or hive["slots"][k]["bee"] in bees else 0.7 for k in have.get(beequip, ())), reverse=True)
        got += value * sum(shares[:many])
    return min(1, got / DRESSED[color])


def dress(hive, color, places=PLACES):
    """{slot: beequip}: what the bees of this hive could still wear, the most important first, each on its best bee."""
    have, out = worn(hive), {}
    room = min(places, PLACES) - sum(map(len, have.values()))
    for beequip, many, _value, bees, _look in sorted(WEAR[color], key=lambda w: -w[2]):
        if BEEQUIPS[beequip]["level"] > hive["level"]:
            continue
        free = [k for k in filled(hive) if k not in out and not hive["slots"][k]["beequip"] and can_wear(hive["slots"][k], beequip)
                and (not bees or hive["slots"][k]["bee"] in bees)]
        # another bee each time, if there are some
        firsts = {}
        for k in sorted(free, key=lambda k: not hive["slots"][k]["gifted"]):
            firsts.setdefault(hive["slots"][k]["bee"], k)
        order = sorted(firsts.values(), key=lambda k: bees.index(hive["slots"][k]["bee"]) if bees else k)
        order += [k for k in free if k not in order]
        for k in order[:max(0, min(room - len(out), many - len(have.get(beequip, ()))))]:
            out[k] = beequip
    return out


def is_early(hive, color):
    """Before the mythics: what such a hive needs next is something else."""
    main = [b for bees, *_ in CORE[color] for b in bees if BEES[b]["rarity"] == "Mythic"]
    return color in EARLY and sum(1 for s in hive["slots"] if s and s["bee"] in main) < 6


def rate(hive, color=None, combos=None):
    """{"color", "parts": {key: points}, "total": 0 to 100, "combos": the active ones}."""
    color = color or color_of(hive)
    bees = [s for s in hive["slots"] if s]
    n = len(bees)
    count = Counter(s["bee"] for s in bees)
    gifted = Counter(s["bee"] for s in bees if s["gifted"])
    combos = active(hive, color) if combos is None else combos
    core = _core(count, gifted, color, n, False)
    if color in EARLY:
        core = max(core, _core(count, gifted, color, n, True) / 2)
    elif color == "mixed":
        core *= 25 / MOST["core"]  # the strongest hives have one colour
    elif color == "white":  # until the mythics are there, the bees of a mixed hive do the work
        core = max(core, _core(count, gifted, "mixed", n, False) / 2)
    singles, enough = SINGLES[color]
    alone = sum(1 if gifted[b] else 0.5 if count[b] else 0 for b in singles)
    share = {"size": n / SIZE, "level": min(1, hive["level"] / GOOD_LEVEL) if n else 0, "core": core,
             "singles": min(1, alone / enough), "gifted": sum(gifted.values()) / SIZE,
             "combos": min(1, sum(worth(c, color) for c in combos) / ENOUGH[color]), "beequips": _dressed(hive, color)}
    parts = {key: points * share[key] for key, _name, points in PARTS}
    return {"color": color, "parts": parts, "total": round(sum(parts.values())), "exact": sum(parts.values()),
            "combos": combos}


# ---------------------------------------------------------------- what to do

def spare(hive, color, combos=()):
    """Slots whose bee does least for this colour, the least useful first. Event Bees stay: they aren't made from
    Royal Jelly. So do the bees that these combos need."""
    n = len(filled(hive))
    early = is_early(hive, color)
    room = Counter()
    for bees, _low, high, *_ in (*_wants(color, n, early), *(_wants(color, n, False) if early else ())):
        for b in bees:
            room[b] = max(room[b], high)
    if color == "blue" and sum(1 for s in hive["slots"] if s and s["bee"] == "tadpole" and s["gifted"]) >= 5:
        room["baby"] = 0    # gifted Tadpole Bees make Baby Love too
    for b in SINGLES[color][0]:
        room[b] = max(room[b], 1)
    for b, many in _in_all(combos).items():
        room[b] = max(room[b], many)
    busy = {k for slots in active(hive, color).values() for k in slots}
    used, out = Counter(), []
    for k in sorted(filled(hive), key=lambda k: (k not in busy, not hive["slots"][k]["gifted"])):
        s = hive["slots"][k]
        if BEES[s["bee"]]["rarity"] == "Event" or k in busy:
            used[s["bee"]] += 1
        elif used[s["bee"]] < room[s["bee"]]:
            used[s["bee"]] += 1
        else:
            out.append((room[s["bee"]] > 0, bool(s["beequip"]), s["gifted"], RARITIES.index(BEES[s["bee"]]["rarity"]), k))
    return [k for *_x, k in sorted(out)]


def _in_all(combos):
    """How many of each bee these combos take together."""
    return Counter(b[2] for c in combos for b in COMBOS[c]["bees"])


def _with(hive, changes, **more):
    slots = list(hive["slots"])
    for k, s in changes.items():
        slots[k] = s
    return dict(hive, slots=slots, **more)


def advice(hive, color=None):
    """What makes this hive better, the most worthwhile first: [{"text", "gain": points, "do": None or "arrange"}]."""
    color = color or color_of(hive)
    here = filled(hive)
    if not here:
        return [{"text": "Put your bees in the hive, or open one of the guide hives below to start from it.",
                 "gain": 0, "do": None}]
    now = rate(hive, color)
    n, slots, out = len(here), hive["slots"], []
    count = Counter(s["bee"] for s in slots if s)
    gifted = Counter(s["bee"] for s in slots if s and s["gifted"])
    early = is_early(hive, color)

    def tell(text, changed=None, do=None, gain=None):
        if gain is None:
            gain = rate(changed, color)["exact"] - now["exact"] if changed else 0
        if changed is None or gain > 0.15:
            out.append({"text": text, "gain": round(gain, 1), "do": do})

    # main bees that are missing, in the places of the ones that do least
    places_left = [k for k in range(SIZE - 1, -1, -1) if not slots[k]]
    better = arrange(hive, color)
    loose = spare(hive, color, better[1] if better else ())
    wants = list(_wants(color, n, early))
    if early and n >= 45:
        myths = [(w[0][0], w[1], w[2]) for w in CORE[color] if BEES[w[0][0]]["rarity"] == "Mythic" and w[2] > 2]
        tell("Now the mythics: " + listed(f"{low} to {high} {BEES[b]['name']}s" for b, low, high in myths) + ". Gift one of "
             f"each first. {'Bubble' if color == 'blue' else 'Demon'} Bees make way for them one by one.",
             gain=MOST["core"] - now["parts"]["core"])
    for bees, low, high, _points, why in wants:
        have = sum(count[b] for b in bees)
        if bees == ("diamond",) and not early and hive["level"] < 18 and have < low:
            step = 1 if hive["level"] < 16 else 4   # the higher the level, the sooner the bag is full
            if have >= step:
                tell(f"Put in Diamond Bees as the level rises: {'about 4 at level 17, ' if step == 1 else ''}{low} to {high} "
                     f"from level 18. You have {have}.",
                     gain=rate(_with(hive, {k: bee("diamond") for k in loose[:low - have]}), color)["exact"] - now["exact"]
                     if len(loose) >= low - have else _points * (low - have) / low)
                continue
            low, high = step, 2 * step
        if color == "blue" and bees == ("baby",) and (gifted["tadpole"] >= 5 or not early and count["tadpole"] >= 5):
            continue  # gifting the Tadpole Bees does it
        if have >= low:
            continue
        pick, more = bees[0] if len(bees) == 1 else min(bees, key=lambda b: count[b]), low - have
        room = (places_left + loose)[:more]
        changed = _with(hive, {k: bee(pick) for k in room})
        # no bee is to spare: what the part itself is worth
        alone = None if room else (25 if color == "mixed" else MOST["core"] / (2 if early else 1)) * _points * more / low / sum(
            w[3] for w in _wants(color, n, early))
        aim = f"{low} to {high}" if high > low else str(low)
        name = BEES[pick]["name"] + "s" * (more > 1)
        if len(bees) > 1:
            name = f"of the bees for {why}, " + listed(BEES[b]["name"] for b in bees)
        text = f"{more} more {name}{'' if len(bees) > 1 else f' ({why})'}: you have {have}, aim for {aim}."
        swap = Counter(slots[k]["bee"] for k in room if slots[k] and k in loose)
        if swap and not places_left:
            text += f" Replace {listed(plural(c, b) for b, c in swap.most_common(4))}."
        tell(text, changed, gain=alone)
        places_left, loose = ([k for k in ks if k not in room] for ks in (places_left, loose))  # named once

    # too many of one
    for bees, low, high, _points, _why in (() if early else CORE[color]):
        have = sum(count[b] for b in bees)
        if len(bees) == 1 and have > high and now["parts"]["core"] < MOST["core"] - 0.5:
            tell(f"{have} {BEES[bees[0]]['name']}s are more than the {high} that pay off: {have - high} of those slots do more "
                 "with the bees above.")
    extra = [] if early else [BEES[b]["name"] for b in LEFT_OUT.get(color, ()) if count[b]]
    if extra:
        tell(f"The {color} guides go without {listed(extra)}: a slot for one of the bees above.")

    # single bees
    singles, _enough = SINGLES[color]
    missing = [b for b in singles if not count[b]]
    if missing:
        room = (places_left + loose)[:len(missing)]
        some = missing[:max(1, min(6, len(room) or 6))]
        text = "One each of " if len(some) > 1 else "A "
        text += listed(f"{BEES[b]['name']} ({BEES[b]['gifted']} when gifted)" if k < 3 else BEES[b]["name"]
                       for k, b in enumerate(some)) + "."
        if any(BEES[b]["rarity"] == "Event" for b in some):
            text += " Event Bees come from tickets, shops and quests, not from Royal Jelly."
        tell(text, _with(hive, {k: bee(b) for k, b in zip(room, some)}) if room else None, gain=None if room else 0)

    # size and level
    if n < SIZE:
        more, places_left = min(5, SIZE - n), [k for k in range(SIZE - 1, -1, -1) if not slots[k]]
        good = (loose and slots[loose[0]]["bee"]) or next((w[0][0] for w in wants), "basic")
        tell(f"Open more slots: {n} of {SIZE} are in use. The next {more} bring" + ("s" if more == 1 else "") +
             " this much by themselves, and room for the bees above.",
             _with(hive, {k: bee(good) for k in places_left[:more]}))
    if hive["level"] < GOOD_LEVEL:
        up = min(GOOD_LEVEL, hive["level"] + 2)
        tell(f"Raise your bees from level {hive['level']} to {up}: feed the main bees first, they are most of your pollen.",
             dict(hive, level=up))

    # gifted
    main = [b for bees, *_ in _wants(color, n, early) for b in bees]
    order = [b for b in dict.fromkeys([*main, *singles]) if count[b] and not gifted[b]]
    plain = [k for k in here if not slots[k]["gifted"]]
    if order:
        first = order[:4]
        ks = [next(k for k in plain if slots[k]["bee"] == b) for b in first]
        star = any(BEES[b]["rarity"] == "Event" for b in first)
        tell("Gift one each of these next, as the bonus counts once for each kind: " +
             listed(f"{BEES[b]['name']} ({BEES[b]['gifted']})" for b in first) + "." +
             (" An Event Bee needs a Star Treat." if star else ""),
             _with(hive, {k: dict(slots[k], gifted=True) for k in ks}))
    elif plain:
        ks = sorted(plain, key=lambda k: slots[k]["bee"] not in main)[:10]
        kinds = Counter(slots[k]["bee"] for k in ks)
        tell(f"{len(gifted) and sum(gifted.values())} of {n} bees are gifted. Next: "
             f"{listed(plural(c, b) for b, c in kinds.most_common(4))}.",
             _with(hive, {k: dict(slots[k], gifted=True) for k in ks}))

    out += _combo_advice(hive, color, now, count, better) + _beequip_advice(hive, color, now)
    out.sort(key=lambda a: -a["gain"])
    return out + _hints(hive, color, n, now["total"])


def _combo_advice(hive, color, now, count, better):
    out, full = [], ENOUGH[color]
    bees = [s for s in hive["slots"] if s]
    have = sum(worth(c, color) for c in now["combos"])

    def gain(more):
        return round(MOST["combos"] * (min(full, have + more) - min(full, have)) / full, 1)
    done = set(now["combos"])
    if better:
        _new, combos, swaps = better
        fresh = [c for c in combos if c not in done]
        add = sum(worth(c, color) for c in combos) - have
        if fresh and gain(add) > 0:
            lost = [c for c in done if c not in combos]
            out.append({"text": f"Move bees to get {listed(fresh)}: you have everything for it. That is {len(swaps)} "
                        f"Slot-Swapper{'' if len(swaps) == 1 else 's'}." + (f" {listed(lost)} ends for it." if lost else ""),
                        "gain": gain(add), "do": "arrange"})
            done |= set(combos)
    almost, lacking = [], []
    for name, combo in COMBOS.items():
        value = worth(name, color)
        if name in done or value < WEAK + 1 or not gain(value):
            continue
        need = Counter(b[2] for b in combo["bees"])
        short = need - count
        if short:
            rare = BEES[next(iter(short))]["rarity"]
            if sum(short.values()) == 1 and rare != "Event" and not (rare == "Mythic" and len(bees) < 45):
                lacking.append((-value, len(combo["bees"]), name, next(iter(short))))
            continue
        gift, mutate = lacks(name, bees)
        if gift or mutate:
            almost.append((-value, 2 * len(mutate) + len(gift), name, gift, mutate))
    for value, _much, name, gift, mutate in sorted(almost)[:2]:
        need = []
        if gift:
            need.append("gift " + listed(plural(c, b) for b, c in Counter(gift).items()))
        if mutate:
            need.append(f"give {listed(plural(c, b) for b, c in Counter(mutate).items())} the mutation "
                        f"{COMBOS[name]['mutation']}")
        out.append({"text": f"For {name} ({'; '.join(COMBOS[name]['effects'])}): {' and '.join(need)}, then put them in "
                    "its shape.", "gain": gain(-value), "do": None})
    for value, _size, name, b in sorted(lacking)[:1 if almost else 2]:
        out.append({"text": f"A {'' if not count[b] else 'further '}{BEES[b]['name']} makes {name} possible "
                    f"({'; '.join(COMBOS[name]['effects'])}).", "gain": gain(-value), "do": None})
    return out


def _beequip_advice(hive, color, now):
    have, out, slots = worn(hive), [], hive["slots"]

    def gain(new):
        return round(MOST["beequips"] * _dressed(new, color) - now["parts"]["beequips"], 1)
    new = list(dress(hive, color).items())
    parts = {w[0]: w for w in WEAR[color]}
    kinds = list(dict.fromkeys(q for _k, q in new))
    for some in (kinds[:3], kinds[3:6]):
        on = {k: q for k, q in new if q in some}
        if not on:
            continue
        better = _with(hive, {k: dict(slots[k], beequip=q) for k, q in on.items()})
        if gain(better) > 0:
            said = (f"{BEEQUIPS[q]['name']} for your " + listed(dict.fromkeys(BEES[slots[k]["bee"]]["name"] for k in on if on[k] == q))
                    + f" ({parts[q][4]})" for q in some)
            out.append({"text": ("Beequips to get first: " if some == kinds[:3] else "Then these beequips: ") + listed(said) + ".",
                        "gain": gain(better), "do": None})
    for q, many, value, bees, _look in WEAR[color]:
        wrong = [k for k in have.get(q, ()) if slots[k]["bee"] not in bees]
        right = [k for k in filled(hive) if slots[k]["bee"] in bees and not slots[k]["beequip"] and can_wear(slots[k], q)]
        if wrong and right and value > 1 and len(have[q]) <= many:
            better = _with(hive, {wrong[0]: dict(slots[wrong[0]], beequip=None), right[0]: dict(slots[right[0]], beequip=q)})
            out.append({"text": f"Move the {BEEQUIPS[q]['name']} from your {BEES[slots[wrong[0]]['bee']]['name']} to a "
                        f"{BEES[slots[right[0]]['bee']]['name']}.", "gain": gain(better), "do": None})
            break
    idle = [BEEQUIPS[q]["name"] for q in have if q not in parts or q in AVOID.get(color, ())]
    if idle and (sum(map(len, have.values())) >= 12 or any(q in have for q in AVOID.get(color, ()))):
        out.append({"text": f"The {color} guides give no place to {listed(idle)}.", "gain": 0, "do": None})
    return out


def _mutation_hint(hive, color):
    """Which main bees still want which mutation."""
    short = []
    for bees, *_ in CORE[color]:
        suits = MUTATED[color].get(bees[0])
        mine = [s for s in hive["slots"] if s and s["bee"] == bees[0]]
        without = sum(not s["mutation"] for s in mine)
        if suits and without:
            short.append(f"{' or '.join(suits)} on {BEES[bees[0]]['name']}s ({without} without)")
    if not short:
        return None
    return (f"Mutations of the main bees: {listed(short)}. Feed a Neonberry, then Bitterberries while the bee glows: 1 in 100 "
            "each. Later, at a high level, they come out stronger.")


def _hints(hive, color, n, total):
    """Things that no points are given for."""
    out, level = [], hive["level"]
    if total >= 95:
        out.append("These are the bees of the best hives. What is left is outside this page: levels past 20, the stats of your "
                   "beequips, amulets and gear.")
    mutation = n >= 45 and level >= 15 and not is_early(hive, color) and _mutation_hint(hive, color)
    if mutation:
        out.append(mutation)
    if color == "mixed" and n >= 45:
        out.append("With 50 bees and a Supreme Star Amulet a mixed hive falls behind: go blue next.")
    if color == "red" and level < 20:
        out.append("Red pays off from level 20 with everything gifted. Until then the guides go blue.")
    if color == "white" and level < 20:
        out.append("White pays off late: from level 20, with Gummyballer and Coconut Belt. Until then the guides go blue.")
    if any(lobs(c) for c in active(hive, color)):
        out.append("Thrown tokens (lobs) have to be caught: with the macro those combos do less than when you play.")
    return [{"text": t, "gain": 0, "do": None} for t in out]


# ---------------------------------------------------------------- guide hives

@cache
def guide(name):
    """A guide hive ready to open. Its named combos have the gifted bees and mutations they need."""
    g = next(g for g in GUIDES if g["name"] == name)
    slots = []
    for b in g["slots"]:
        kind = b and b.strip("*")
        single = kind and sum(1 for o in g["slots"] if o and o.strip("*") == kind) == 1
        slots.append(b and bee(kind, g["gifted"] == "all" or b.endswith("*") or g["gifted"] == "singles" and single))
    hive = {"slots": slots, "level": g["level"], "aim": "auto"}
    if color_of(hive) != g["color"]:
        hive["aim"] = g["color"]
    found = [(1, c, frozenset(ks)) for c, ks in standing(hive, ready=False) if c in g["combos"]]
    for _one, c, _ks in (chosen := _without_sharing(found)):
        for k, b, gift in next(p for p in places(c) if {q[0] for q in p} == _ks and all(slots[q[0]]["bee"] == q[1] for q in p)):
            slots[k] = bee(b, slots[k]["gifted"] or gift, COMBOS[c].get("mutation"))
    wears = {int(k): q for k, q in g["wears"].items()} if "wears" in g else dress(hive, g["color"], 13) if sum(
        map(bool, slots)) >= 45 else {}
    for k, q in wears.items():
        if not why_not(hive, k, q):
            slots[k] = dict(slots[k], beequip=q)
    hive["named"] = sorted(c for _one, c, _ks in chosen)
    return hive


@lru_cache
def benchmark(color, n, level):
    """(the guide hive of this colour that is nearest in size and level, its rating), to compare with."""
    near = min((g for g in GUIDES if g["color"] == color), default=None,
               key=lambda g: abs(sum(map(bool, g["slots"])) - n) * 2 + abs(g["level"] - level))
    return (near["name"], rate(guide(near["name"]), color)["total"]) if near else None
