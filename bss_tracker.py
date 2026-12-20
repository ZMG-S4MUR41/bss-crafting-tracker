"""Bee Swarm Simulator crafting tracker.

Goals you can pick from: Gummy Boots, Tide Popper, Gummyballer, Gummy Mask, Demon Mask,
Dark Scythe, Coconut Belt and the Planter of Plenty.

Run:  python bss_tracker.py

Pages (sidebar, Ctrl+1 .. Ctrl+6, or Ctrl+K to jump to any item):
  Goals       choose which items you're going for; honeycomb progress for each one
  Inventory   type what you own; changes save automatically
  Recipes     all 20 Blender recipes with pictures; click an ingredient to open its recipe
  Craft plan  what to blend, in order, what's still missing, and the cheapest way to buy it
              with tickets and honey
  Quests      questline checklists and counters for quest givers that never run out
  Scan        read your inventory with Windows OCR: one screenshot, or a whole-inventory scan
              that scrolls the item list for you and reads every screen. Honey is read from
              the counter at the top centre of the screen.

Alt+Left / Alt+Right go back and forward, like a web browser.
Honey accepts shorthand like 2.38T, 150B, 25M or 2,378,764,222,550.
Your numbers are saved to bss_progress.json next to this file.
Item pictures live in bss_icons/ (Name_24.png, Name_40.png, Name_80.png).
Right-click any item picture to choose your own. Items without a picture show a hexagon with initials.
Recipes come from the Bee Swarm Simulator wiki Blender page (December 2026).
Only the Python standard library and Windows' built-in OCR are needed.
"""
import ctypes
import difflib
import hashlib
import json
import math
import os
import queue
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import zlib
from collections import Counter, defaultdict
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

HERE = Path(__file__).resolve().parent
SAVE_FILE = HERE / "bss_progress.json"
ICON_DIR = HERE / "bss_icons"
SCAN_DIR = HERE / "bss_scans"
OCR_SCRIPT = HERE / "bss_ocr.ps1"
ICON_SIZES = (24, 40, 80)
MAX_SCREENS = 30  # a whole-inventory scan stops after this many screenshots
CRAFT_MINUTES = 5  # Blender time per crafted item

# ================================================================ game data

# Blender recipes: item -> ingredients per 1 crafted (wiki order)
RECIPES = {
    "Red Extract": {"Royal Jelly": 10, "Strawberry": 50},
    "Blue Extract": {"Royal Jelly": 10, "Blueberry": 50},
    "Enzymes": {"Royal Jelly": 10, "Pineapple": 50},
    "Oil": {"Royal Jelly": 10, "Sunflower Seed": 50},
    "Glue": {"Royal Jelly": 10, "Gumdrops": 50},
    "Tropical Drink": {"Coconut": 10, "Enzymes": 2, "Oil": 2},
    "Gumdrops": {"Pineapple": 3, "Strawberry": 3, "Blueberry": 3},
    "Moon Charm": {"Royal Jelly": 1, "Pineapple": 5, "Gumdrops": 5},
    "Glitter": {"Moon Charm": 25, "Magic Bean": 1},
    "Star Jelly": {"Royal Jelly": 100, "Glitter": 3},
    "Purple Potion": {"Neonberry": 3, "Red Extract": 3, "Blue Extract": 3, "Glue": 3},
    "Soft Wax": {"Honeysuckle": 5, "Oil": 1, "Enzymes": 1, "Royal Jelly": 10},
    "Hard Wax": {"Soft Wax": 3, "Enzymes": 3, "Bitterberry": 33, "Royal Jelly": 33},
    "Swirled Wax": {"Hard Wax": 3, "Soft Wax": 9, "Purple Potion": 6, "Royal Jelly": 3333},
    "Caustic Wax": {"Hard Wax": 5, "Enzymes": 5, "Neonberry": 25, "Royal Jelly": 5252},
    "Field Dice": {"Soft Wax": 1, "Whirligig": 1, "Red Extract": 1, "Blue Extract": 1},
    "Smooth Dice": {"Field Dice": 3, "Soft Wax": 3, "Whirligig": 3, "Oil": 3},
    "Loaded Dice": {"Smooth Dice": 3, "Hard Wax": 3, "Oil": 3, "Glue": 1},
    "Super Smoothie": {"Neonberry": 3, "Star Jelly": 3, "Purple Potion": 3, "Tropical Drink": 6},
    "Turpentine": {"Super Smoothie": 10, "Caustic Wax": 10, "Star Jelly": 100, "Honeysuckle": 1000},
}

# Items you can go for: item -> what it costs (wiki, December 2026)
T = 1_000_000_000_000
TARGETS = {
    "Gummy Boots": {
        "Honey": 100_000_000_000, "Glue": 500, "Glitter": 250, "Red Extract": 250,
        "Blue Extract": 250, "Satisfying Vial": 1, "Motivating Vial": 1,
    },
    "Tide Popper": {
        "Honey": int(2.5 * T), "Blue Extract": 1500, "Stinger": 150,
        "Tropical Drink": 150, "Swirled Wax": 75, "Super Smoothie": 50, "Comforting Vial": 3,
    },
    "Dark Scythe": {
        "Honey": int(2.5 * T), "Red Extract": 1500, "Stinger": 150, "Hard Wax": 100,
        "Caustic Wax": 50, "Super Smoothie": 50, "Invigorating Vial": 3,
    },
    "Gummyballer": {
        "Honey": 10 * T, "Glue": 1500, "Gumdrops": 2000, "Caustic Wax": 50,
        "Super Smoothie": 50, "Turpentine": 5, "Satisfying Vial": 3,
    },
    "Gummy Mask": {
        "Honey": 5_000_000_000, "Glue": 250, "Enzymes": 100, "Oil": 100, "Glitter": 100, "Satisfying Vial": 1,
    },
    "Demon Mask": {
        "Honey": 5_000_000_000, "Stinger": 500, "Red Extract": 250, "Enzymes": 150, "Glue": 100,
        "Invigorating Vial": 1,
    },
    "Coconut Belt": {
        "Honey": int(7.5 * T), "Coconut": 500, "Tropical Drink": 1500, "Purple Potion": 200,
        "Hard Wax": 200, "Turpentine": 3, "Refreshing Vial": 3,
    },
    "Planter of Plenty": {
        "Honey": 100 * T, "Magic Bean": 500, "Super Smoothie": 100, "Swirled Wax": 100,
        "Caustic Wax": 100, "Turpentine": 25,
    },
}
# Goals that also need 250 quests from a quest giver: goal -> (giver, short label for its honeycomb cell)
QUESTS = {"Tide Popper": ("Bucko Bee", "Bucko quests"), "Dark Scythe": ("Riley Bee", "Riley quests")}
QUEST_CELLS = {label: goal for goal, (_giver, label) in QUESTS.items()}
QUESTS_NEEDED = 250

# Quest givers whose quests never run out: giver -> (where, milestones {quest count: what you get})
COUNTERS = {
    "Brown Bear": ("Repeats forever; every quest gives a ticket and Royal Jelly",
                   {5: "3 Field Dice", 10: "5 Micro-Converters", 20: "25 Bitterberries", 250: "250 Tickets",
                    275: "1 Gifted Gold Egg", 300: "Brown Cub Buddy skin", 750: "1 Star Treat",
                    1250: "1 Star Treat", 1750: "1 Star Treat", 2250: "1 Star Treat"}),
    "Bucko Bee": ("Blue HQ", {250: "Unlocks the Tide Popper"}),
    "Riley Bee": ("Red HQ", {250: "Unlocks the Dark Scythe"}),
    "Polar Bear": ("Repeating cooking quests", {}),
    "Honey Bee": ("Repeating quests near the Basic Bee Gate", {}),
    "Black Bear repeats": ("Start after the Mythic Egg questline", {}),
}

# What tickets and honey can buy (wiki Ticket and Royal Jelly pages, December 2026)
TICKET_PRICES = {"Royal Jelly": 6, "Stinger": 10, "Magic Bean": 20, "Gumdrops": 1 / 3}  # tickets per item
TICKET_SHOPS = {"Royal Jelly": "Royal Jelly Dispenser", "Stinger": "Stinger Shop", "Magic Bean": "Magic Bean Shop",
                "Gumdrops": "Gumdrop Shop"}
RJ_SHOP_START, RJ_SHOP_STEP, RJ_SHOP_CAP = 250_000, 10_000, 1_000_000  # Royal Jelly Shop honey price

QUESTLINES = {  # quest giver -> questline -> quest names, in order (wiki Quests page, December 2026)
    'Black Bear': {
        'To Silver Egg': [
            'Sunflower Start', 'Dandelion Deed', 'Pollen Fetcher', 'Red Request', 'Into The Blue',
            'Variety Fetcher',
        ],
        'To Gold Egg': [
            'Bamboo Boogie', 'Red Request 2', 'Cobweb Sweeper', 'Leisure Loot', 'White Pollen Wrangler',
            'Pineapple Picking', 'Pollen Fetcher 2', 'Weed Wacker', 'Red + Blue = Gold',
        ],
        'To Diamond Egg': [
            'Colorless Collection', 'Spirit of Springtime', 'Weed Wacker 2', 'Pollen Fetcher 3',
            'Lucky Landscaping', 'Azure Adventure', 'Pink Pineapples', 'Blue Mushrooms', 'Cobweb Sweeper 2',
            'Rojo-A-Go-Go', 'Pumpkin Plower', 'Pollen Fetcher 4', 'Bouncing Around Biomes', 'Blue Pineapples',
            'Rose Request', 'Search For The White Clover', 'Stomping Grounds', 'Collecting Cliffside',
            'Mountain Meandering', 'Quest Of Legends',
        ],
        'To Star Jelly': [
            'High Altitude', 'Blissfully Blue', 'Rouge Round-up', 'White As Snow', 'Solo On The Stump',
            'Colorful Craving', 'Pumpkins, Please!', 'Smorgasbord', 'Pollen Fetcher 5', 'White Clover Redux',
            'Strawberry Field Forever', 'Tasting The Sky', 'Whispy and Crispy', 'Walk Through The Woods',
            'Get Red-y', 'One Stop On The Tip Top', 'Blue Mushrooms 2', 'Pretty Pumpkins', 'Black Bear, Why?',
            'Bee A Star',
        ],
        'To Mythic Egg': [
            'Bamboo Boogie 2: Bamboo Boogaloo', 'Rocky Red Mountain', "Can't Without Ants", 'The 15 Bee Zone',
            'Bubble Trouble', 'Sweet And Sour', 'Rare Red Clover', 'Low Tier Treck', 'Okey-Pokey',
            'Pollen Fetcher 6', 'Capsaicin Collector', 'Mountain Mix', 'You Blue It', 'Variety Fetcher 2',
            'Getting Stumped', 'Weed Wacker 3', 'All-Whitey Then', 'Red Delicacy', 'Boss Battles',
            'Myth In The Making',
        ],
    },
    'Mother Bear': {
        'Quests': [
            'Treat Tutorial', 'Bonding With Bees', 'Search For A Sunflower Seed', 'The Gist Of Jellies',
            'Search For Strawberries', 'Binging On Blueberries', 'Royal Jelly Jamboree',
            'Search For Sunflower Seeds', 'Picking Out Pineapples', 'Seven To Seven', "Mother Bear's Midterm",
            'Eight To Eight', 'Sights On The Stars', 'The Family Final',
        ],
    },
    'Panda Bear': {
        'Silver Egg Quests': [
            'Lesson on Ladybugs', 'Rhino Rumble', 'Beetle Battle', 'Spider Slayer', 'Ladybug Bonker',
            'Spider Slayer 2', 'Rhino Wrecking', 'Final Showdown',
        ],
        'Gold Egg Quests': [
            'Werewolf Hunter', 'Skirmish with Scorpions', 'Mantis Massacre', 'The REAL Final Showdown',
        ],
        'Ant quests to Star Treat': [
            'Ant Arrival', 'Winged Wack Attack', 'Fire Fighter', 'Army Ant Assault', 'Colossal Combat',
            'Eager Exterminator', "Leaper Lickin'", 'Colossal Combat 2', 'Outrageous Onslaught', 'Royal Rumble',
            'Ultimate Ant Annihilation 1', 'Ultimate Ant Annihilation 2', 'Ultimate Ant Annihilation 3',
            'Ultimate Ant Annihilation 4', 'Ultimate Ant Annihilation 5',
        ],
    },
    'Science Bear': {
        'Initial Quest List': [
            'Preliminary Research', 'Biology Study', 'Proving The Hypothesis', 'Bear Botany', 'Kingdom Collection',
            'Defensive Adaptions', 'Benefits Of Technology', 'Spider Study', 'Roses And Weeds', 'Blue Review',
            'Ongoing Progress', 'Red / Blue Duality', 'Costs Of Computation', 'Pollination Practice',
            'Optimizing Abilities', 'Ready For Infrared',
        ],
        'Translator Quest List': [
            'Breaking Down Badges', 'Subsidized Agriculture', 'Meticulously Crafted', 'Smart, Not Hard',
            'Limits of Language', 'Patterns and Probability', 'Chemical Analysis', 'Mark Mechanics',
            'Meditating On Phenomenon', 'Beesperanto', 'Hive Minded Bias', 'Mushroom Measurement Monotony',
            'The Power Of Information', 'Testing Teamwork', 'Epistemological Endeavor',
        ],
    },
    'Spirit Bear': {
        'Quest List': [
            "Spirit's Starter", 'The First Offering', 'Rules of The Road', 'QR Quest', 'Pleasant Pastimes',
            "Nature's Lessons", 'The Gifts Of Life', 'Out-Questing Questions', 'Forcefully Friendly', 'Sway Away',
            'Memories of Memories', 'Beans Becoming', 'Do You Bee-lieve In Magic?',
            'The Ways Of The Winds / The Wind And Its Way', 'Beauty Duty', 'Witness Grandeur', 'Beeternity',
            'A Breath Of Blue', 'Glory Of Goo', 'Tickle The Wind', 'Rhubarb That Could Have Been',
            'Dreams Of Being A Bee', 'The Sky Over The Stump', 'Space Oblivion', 'Pollenpalooza',
            'Dancing With Stick Bug', 'Bear Without Despair', 'Spirit Spree', 'Echoing Call',
            'Spring Out Of The Mountain',
        ],
    },
    'Onett': {
        'Star Journey': [
            'Star Journey 1', 'Star Journey 2', 'Star Journey 3', 'Star Journey 4', 'Star Journey 5',
        ],
    },
}
DEFAULT_GOALS = ["Gummy Boots", "Tide Popper"]
ALL_GOALS = "All"  # craft plan focus: every chosen goal

# Inventory read from the game on 2026-12-18 (items it didn't show start at 0)
DEFAULT_INVENTORY = {
    "Honey": 2_378_764_222_550, "Blue Extract": 363, "Red Extract": 279, "Glitter": 127,
    "Glue": 510, "Stinger": 229, "Tropical Drink": 164, "Swirled Wax": 28,
    "Super Smoothie": 52, "Comforting Vial": 4, "Satisfying Vial": 1, "Motivating Vial": 1,
    "Invigorating Vial": 0, "Refreshing Vial": 0, "Purple Potion": 114, "Hard Wax": 50, "Soft Wax": 260, "Moon Charm": 1452,
    "Gumdrops": 2953, "Magic Bean": 219, "Oil": 199, "Enzymes": 138, "Royal Jelly": 16059,
    "Blueberry": 36840, "Strawberry": 6665, "Pineapple": 50658, "Sunflower Seed": 33879,
    "Bitterberry": 10468, "Neonberry": 295, "Honeysuckle": 2574,
    "Coconut": 0, "Star Jelly": 0, "Caustic Wax": 0, "Whirligig": 0,
    "Field Dice": 0, "Smooth Dice": 0, "Loaded Dice": 0, "Turpentine": 0, "Ticket": 0,
}
ITEMS = list(DEFAULT_INVENTORY)


def _ordered_unique(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _tree(item, acc):
    for ing in RECIPES.get(item, {}):
        if ing not in acc:
            acc.add(ing)
            _tree(ing, acc)
    return acc


def item_groups(chosen):
    """Split the inventory into what the chosen goals ask for, their ingredients, and the rest."""
    goal_items = [i for i in _ordered_unique(i for g in chosen for i in TARGETS[g]) if i in ITEMS]
    reach = set()
    for g in goal_items:
        _tree(g, reach)
    tree = [i for i in ITEMS if i in reach and i not in goal_items]
    other = [i for i in ITEMS if i not in goal_items and i not in tree]
    return goal_items, tree, other


def short_honey(n):
    for suffix, size in (("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if n >= size:
            v = n / size
            return f"{v:g}{suffix}" if v == int(v) or v >= 100 else f"{v:.1f}{suffix}"
    return f"{n:,}"


USED_IN = {i: [r for r, ings in RECIPES.items() if i in ings] for i in ITEMS}
ICON_NAMES = _ordered_unique(list(TARGETS) + ITEMS)

ITEM_COLORS = {
    "Honey": "#f5b700", "Royal Jelly": "#f2c7e8", "Blue Extract": "#3b82f6", "Red Extract": "#ef4444",
    "Glitter": "#d8b4fe", "Glue": "#a3b8cc", "Stinger": "#94a3b8", "Tropical Drink": "#fb923c",
    "Swirled Wax": "#c084fc", "Super Smoothie": "#a855f7", "Comforting Vial": "#60a5fa",
    "Satisfying Vial": "#f472b6", "Motivating Vial": "#f87171", "Purple Potion": "#9333ea",
    "Hard Wax": "#d97706", "Soft Wax": "#fcd34d", "Moon Charm": "#cbd5e1", "Gumdrops": "#f472b6",
    "Magic Bean": "#4ade80", "Oil": "#eab308", "Enzymes": "#2dd4bf", "Blueberry": "#2563eb",
    "Strawberry": "#dc2626", "Pineapple": "#facc15", "Sunflower Seed": "#a16207",
    "Bitterberry": "#7c3aed", "Neonberry": "#22d3ee", "Honeysuckle": "#fde68a", "Coconut": "#92400e",
    "Star Jelly": "#fde047", "Caustic Wax": "#84cc16", "Whirligig": "#38bdf8", "Field Dice": "#e5e7eb",
    "Smooth Dice": "#93c5fd", "Loaded Dice": "#fca5a5", "Turpentine": "#65a30d",
    "Invigorating Vial": "#ef4444", "Refreshing Vial": "#34d399", "Ticket": "#facc15",
    "Gummy Boots": "#ec4899", "Tide Popper": "#0ea5e9", "Dark Scythe": "#7c2d12", "Gummyballer": "#f9a8d4",
    "Gummy Mask": "#22d3ee", "Demon Mask": "#b91c1c", "Coconut Belt": "#a16207", "Planter of Plenty": "#65a30d",
}

# ================================================================ crafting logic

SUFFIXES = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12, "Q": 1e15}


def parse_number(text):
    """Turn '2.38T', '150b', '1,500' or '' into an int. Raises ValueError if invalid."""
    t = text.strip().replace(",", "").replace(" ", "").upper()
    if not t:
        return 0
    value = int(round(float(t[:-1]) * SUFFIXES[t[-1]])) if t[-1] in SUFFIXES else int(t)
    if value < 0:
        raise ValueError("negative")
    return value


def short_number(n):
    for suffix, size in (("Q", 1e15), ("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if n >= size:
            return f"{n / size:.2f}{suffix}"
    return f"{n:,}"


def fmt(item, n):
    return short_number(n) if item == "Honey" else f"{n:,}"


def expand(inventory, wants, buy=()):
    """Use what you own first, craft the rest; return (crafts, raw shortfall).

    Items in buy are bought instead of crafted, so they show up in the shortfall.
    """
    pool = dict(inventory)
    crafts = defaultdict(int)
    short = defaultdict(int)

    def need(item, amount):
        have = pool.get(item, 0)
        used = min(have, amount)
        pool[item] = have - used
        amount -= used
        if amount <= 0:
            return
        if item in RECIPES and item not in buy:
            crafts[item] += amount
            for ingredient, per in RECIPES[item].items():
                need(ingredient, per * amount)
        else:
            short[item] += amount

    for item, amount in wants:
        need(item, amount)
    return dict(crafts), dict(short)


def plan(inventory, target_names, buy=()):
    return expand(inventory, [(i, a) for n in target_names for i, a in TARGETS[n].items()], buy)


def rj_shop_cost(n, price):
    """Honey for n Royal Jelly from the Royal Jelly Shop, whose price rises by a step each purchase up to a cap."""
    price = max(RJ_SHOP_START, min(price, RJ_SHOP_CAP))
    below = min(n, -(-(RJ_SHOP_CAP - price) // RJ_SHOP_STEP))  # purchases made before the cap is reached
    return below * price + RJ_SHOP_STEP * below * (below - 1) // 2 + (n - below) * RJ_SHOP_CAP


def shopping(short, tickets, rj_price, ticket_price=0):
    """Cheapest way to buy the shortfall with tickets and honey.

    short: raw items still missing. tickets: tickets you own. rj_price: what the Royal Jelly Shop charges
    you right now. ticket_price: honey per ticket at the Ticket Shop (0 if unknown).
    Ticket-only items (Stingers, Magic Beans, Gumdrops) get your tickets first, because honey can't buy
    them; leftover tickets go to Royal Jelly, and the rest of the Royal Jelly is bought the cheaper way.
    Returns rows [{item, need, tickets, honey, how}] and a summary dict.
    """
    rows, left = [], tickets
    for item in ("Stinger", "Magic Bean", "Gumdrops"):
        n = short.get(item, 0)
        if n:
            cost = math.ceil(n * TICKET_PRICES[item])
            rows.append({"item": item, "need": n, "tickets": cost, "honey": 0,
                         "how": f"{cost:,} tickets at the {TICKET_SHOPS[item]}"})
            left -= cost
    n = short.get("Royal Jelly", 0)
    if n:
        with_owned = min(n, max(0, left) // 6)
        left -= with_owned * 6
        rest = n - with_owned
        # Of the rest, buy from the shop while its price is at most what 6 bought tickets cost
        via_shop = rest
        if ticket_price:
            threshold = 6 * ticket_price
            price = max(RJ_SHOP_START, min(rj_price, RJ_SHOP_CAP))
            if price > threshold:
                via_shop = 0
            elif RJ_SHOP_CAP > threshold:
                via_shop = min(rest, (threshold - price) // RJ_SHOP_STEP + 1)
        via_tickets = rest - via_shop
        honey = rj_shop_cost(via_shop, rj_price)
        parts = []
        if with_owned:
            parts.append(f"{with_owned:,} with your tickets ({with_owned * 6:,})")
        if via_shop:
            parts.append(f"{via_shop:,} from the Royal Jelly Shop for {short_number(honey)} honey")
        if via_tickets:
            parts.append(f"{via_tickets:,} with {via_tickets * 6:,} bought tickets")
        rows.append({"item": "Royal Jelly", "need": n, "tickets": (with_owned + via_tickets) * 6, "honey": honey,
                     "how": "; ".join(parts)})
        left -= via_tickets * 6
    need_tickets = sum(r["tickets"] for r in rows)
    buy_tickets = max(0, need_tickets - tickets)
    honey = sum(r["honey"] for r in rows) + buy_tickets * ticket_price
    return rows, {"tickets_needed": need_tickets, "tickets_owned": tickets, "tickets_to_buy": buy_tickets,
                  "honey": honey, "ticket_price_known": bool(ticket_price)}


def plan_item(inventory, item, qty):
    """Craft qty more of item, using the stock of its ingredients first."""
    crafts, short = expand(inventory, [(ing, per * qty) for ing, per in RECIPES[item].items()])
    crafts[item] = crafts.get(item, 0) + qty
    return crafts, short


@lru_cache(maxsize=None)
def depth(item):
    return 0 if item not in RECIPES else 1 + max(depth(i) for i in RECIPES[item])


def craft_order(crafts):
    order = list(RECIPES)
    return sorted(crafts.items(), key=lambda kv: (depth(kv[0]), order.index(kv[0])))


def max_craftable(inventory, item):
    return min(inventory.get(i, 0) // per for i, per in RECIPES[item].items())


def goal_parts(inventory, name, counts):
    """Progress of each requirement (0..1), with the quest cell last when the goal has one."""
    parts = [min(inventory.get(i, 0) / a, 1.0) for i, a in TARGETS[name].items()]
    if name in QUESTS:
        parts.append(min(counts.get(QUESTS[name][0], 0) / QUESTS_NEEDED, 1.0))
    return parts


def goal_status(inventory, name, counts):
    """Return (fraction done, requirements met, requirements total)."""
    parts = goal_parts(inventory, name, counts)
    met = sum(1 for p in parts if p >= 1.0)
    return sum(parts) / len(parts), met, len(parts)


HISTORY_KEEP = 200  # scans remembered
RATE_DAYS = 14  # how far back gathering rates look


def gather_rates(history, now=None):
    """Items gained per day, from the scans of the last RATE_DAYS days.

    Only rises between scans count, so crafting or spending doesn't hide what you gather. An item needs
    scans at least 6 hours apart before it gets a rate.
    """
    now = now or time.time()
    recent = sorted((h for h in history if now - h.get("t", 0) <= RATE_DAYS * 86400), key=lambda h: h["t"])
    seen = defaultdict(list)
    for h in recent:
        for item, v in (h.get("inv") or {}).items():
            seen[item].append((h["t"], v))
    rates = {}
    for item, pts in seen.items():
        span = pts[-1][0] - pts[0][0]
        if len(pts) < 2 or span < 6 * 3600:
            continue
        gained = sum(max(0, b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        rates[item] = gained / (span / 86400)
    return rates


def short_days(days):
    if days < 1:
        hours = max(1, round(days * 24))
        return f"{hours} hour{'s' if hours != 1 else ''}"
    if days < 60:
        d = round(days)
        return f"{d} day{'s' if d != 1 else ''}"
    return f"{days / 30:.0f} months"


def time_to_goal(inventory, names, rates, buy=()):
    """(days or None, slowest item, [items with no rate yet], {item: days}) to collect what the goals still need.

    A requirement that has its own rate (however you get it: gathering, quests or the Blender) is timed
    directly; one without is broken down into the raw materials it is crafted from.
    """
    pool = dict(inventory)
    need = defaultdict(int)
    unknown = []
    crafted = []  # requirements with no rate of their own, broken down together so shared stock counts once
    for name in names:
        for item, amount in TARGETS[name].items():
            have = pool.get(item, 0)
            used = min(have, amount)
            pool[item] = have - used
            left = amount - used
            if left <= 0:
                continue
            if rates.get(item, 0) > 0:
                need[item] += left
                continue
            crafted.append((item, left))
    _crafts, short = expand(pool, crafted, buy)
    for raw, amt in short.items():
        if rates.get(raw, 0) > 0:
            need[raw] += amt
        elif raw not in unknown:
            unknown.append(raw)
    per = {item: amt / rates[item] for item, amt in need.items()}
    if not per:
        return None, None, unknown, per
    slowest = max(per, key=per.get)
    return per[slowest], slowest, unknown, per


def craftable_now(inventory, chosen):
    """[(item, how many, useful for a goal)] for every recipe you have all the ingredients for."""
    useful = set()
    for g in chosen:
        for i in TARGETS[g]:
            useful.add(i)
            _tree(i, useful)
    out = []
    for item in RECIPES:
        n = max_craftable(inventory, item)
        if n > 0:
            out.append((item, n, item in useful))
    order = list(RECIPES)
    return sorted(out, key=lambda t: (not t[2], order.index(t[0])))


def scan_changes(before, after):
    """[(item, change)] between two scans, biggest first by size relative to the old count."""
    out = []
    for item, v in after.items():
        if item in before and v != before[item]:
            out.append((item, v - before[item]))
    return sorted(out, key=lambda t: -abs(t[1]) / max(1, before[t[0]]))


def item_note(inventory, item, chosen):
    """One plain sentence about where an item stands, for the goals the player chose."""
    have = inventory.get(item, 0)
    short = [(g, TARGETS[g][item] - have) for g in chosen if TARGETS[g].get(item, 0) > have]
    if short:
        g, n = max(short, key=lambda s: s[1])
        return f"Need {fmt(item, n)} more for {g}", "bad"
    if any(item in TARGETS[g] for g in chosen):
        return "Enough for your goals", "good"
    if USED_IN.get(item):
        uses = USED_IN[item]
        return ("Used in " + " and ".join(uses) if len(uses) <= 2 else f"Used in {len(uses)} recipes"), "muted"
    return "Not used by other recipes", "muted"


# ================================================================ OCR

def _plural_forms(name):
    forms = {name}
    if name.endswith("y") and not name.endswith("ey"):
        forms.add(name[:-1] + "ies")
    elif name.endswith(("x", "sh", "ch")):
        forms.add(name + "es")
    elif not name.endswith("s"):
        forms.add(name + "s")
    return forms


def _key(text):
    return re.sub(r"[^a-z]", "", text.lower())


ALIASES = {_key(form): name for name in ITEMS for form in _plural_forms(name)}
_NUM_RE = re.compile(r"\d{1,3}(?:[,.]\d{3})+|\d+")


def _ocr_number(text):
    t = text.strip().lstrip("xX\u00d7*:").rstrip(".,:;")
    t = re.sub(r"(?<=[\dlI])[rRi'](?=\d{3}(?!\d))", ",", t)  # a comma read as r, i or '
    t = t.translate(str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "i": "1", "|": "1", "S": "5"}))
    if _NUM_RE.fullmatch(t):
        return int(re.sub(r"[,.]", "", t))
    return None


def _ocr_count(text):
    """Read an inventory count: "x740", "x3,120", or "have/max" such as "269/500" (gives 269).

    Returns (value, formatted) where formatted says the text looked like a count (an x or a slash),
    or None when it isn't a count.
    """
    t = text.strip().lstrip("-~\u2014\u2013\u2022.,'`\"")
    if "%" in t or "+" in t:
        return None  # "+100%" in a description
    t = re.sub(r"^[^\dxX\u00d7*]{1,2}(?=[xX\u00d7*]['`,.]?\d)", "", t)  # "cX'10487": junk before the x
    t = t.replace("\u00d6", "0").replace("\u00f6", "0")  # "x1Ö487"
    t = re.sub(r"^(?:\d?[<>]|[kK])(?=\d)", "x", t)  # the x read as "k" or "3<" ("k523", "3<131")
    formatted = t[:1] in "xX\u00d7*" or "/" in t
    if t[:1] in "xX\u00d7*":
        t = t[1:].lstrip("-~\u2014.,:;'`*\u2022 kK")  # "x,521", "x.138", "x-372", "*k131"
    t = re.sub(r"(?<=\d)['`J\u00b4](?=\d{1,2}(?!\d))", "", t)  # "4392'3": a stray mark between digits
    if "/" in t:
        t = t.split("/")[0].strip(" )'`")
        if not t:
            return None
    value = _ocr_number(t)
    return None if value is None else (value, formatted)


def _box(words):
    x0 = min(w["x"] for w in words)
    y0 = min(w["y"] for w in words)
    x1 = max(w["x"] + w["w"] for w in words)
    y1 = max(w["y"] + w["h"] for w in words)
    return {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}


def _center(b):
    return b["x"] + b["w"] / 2, b["y"] + b["h"] / 2


def read_honey(ocr):
    """Read the honey counter at the top centre of the game screen ("Honey 3,330,040,082,627 (+2.2M/sec)").

    Uses the zoomed-in OCR pass of the top strip when there is one, then the whole screen. Returns a
    detection, or None when the counter isn't on this screenshot (no guessing from other numbers).
    """
    width, height = ocr.get("width") or 0, ocr.get("height") or 0
    if not width or not height:
        return None

    def at_top(b):
        cx = b["x"] + b["w"] / 2
        return b["y"] < height * 0.16 and width * 0.2 < cx < width * 0.8

    labelled, plain = [], []
    for source in ("top", "lines"):
        # OCR often puts the label and the number on separate lines, so match words by position instead
        words = [w for line in ocr.get(source) or [] for w in line.get("words", []) if at_top(w)]
        labels = [w for w in words if difflib.SequenceMatcher(None, _key(w["t"]), "honey").ratio() >= 0.75
                  and len(_key(w["t"])) <= 7]
        for lab in labels:
            row = sorted((w for w in words if w is not lab and w["x"] > lab["x"]
                          and abs((w["y"] + w["h"] / 2) - (lab["y"] + lab["h"] / 2)) < max(lab["h"], w["h"]) * 0.7
                          and w["x"] - (lab["x"] + lab["w"]) < lab["h"] * 12), key=lambda w: w["x"])
            # digits right after the label, which OCR may split into several words; stop at the rate "(+...)"
            seen, digits, parts = set(), "", []
            for nxt in row:
                if (nxt["x"], nxt["t"]) in seen:
                    continue  # the same word read by two passes
                seen.add((nxt["x"], nxt["t"]))
                t = nxt["t"]
                if t.startswith(("(", "+")) or "/" in t:
                    break
                if parts and nxt["x"] < parts[-1]["x"] + parts[-1]["w"] - 2:
                    continue  # overlaps the previous word
                if parts and nxt["x"] - (parts[-1]["x"] + parts[-1]["w"]) > max(nxt["h"], 8) * 1.5:
                    break
                if not re.fullmatch(r"[\dOolIi,.:'rR]+", t):
                    if parts:
                        break
                    continue
                digits += t
                parts.append(nxt)
            value = _ocr_number(digits) if digits else None
            if value is not None and value >= 1000:
                labelled.append({"item": "Honey", "value": value, "confidence": "high", "score": 0,
                                 "name_box": _box([lab]), "num_box": _box(parts), "source": source})
        for w in words:
            if w["t"].startswith(("(", "+")) or "/" in w["t"]:
                continue
            value = _ocr_number(w["t"])
            if value is not None and value >= 1_000_000:
                plain.append({"item": "Honey", "value": value, "confidence": "medium", "score": 0,
                              "name_box": None, "num_box": _box([w]), "source": source})
        if labelled:
            break  # the zoomed pass found the counter; trust it over the full-screen pass
    if labelled:
        counts = Counter(d["value"] for d in labelled)
        return max(labelled, key=lambda d: (counts[d["value"]], len(str(d["value"]))))
    if plain:
        return max(plain, key=lambda d: d["value"])
    return None


def _names_and_numbers(ocr):
    """Item titles and count-like numbers found in an OCR result."""
    names, numbers = [], []
    for line in ocr.get("lines", []):
        words = line.get("words", [])
        used = set()
        line_names = []
        for size in (3, 2, 1):
            for i in range(len(words) - size + 1):
                if any(j in used for j in range(i, i + size)):
                    continue
                k = _key(" ".join(w["t"] for w in words[i:i + size]))
                if len(k) < 3:
                    continue
                item = ALIASES.get(k)
                score = 1.0
                if item is None and len(k) >= 5:
                    close = difflib.get_close_matches(k, ALIASES, n=1, cutoff=0.84)
                    if close:
                        item = ALIASES[close[0]]
                        score = difflib.SequenceMatcher(None, k, close[0]).ratio()
                if item == "Honey":  # read from the counter at the top instead (see read_honey)
                    used.update(range(i, i + size))
                elif item:
                    used.update(range(i, i + size))
                    line_names.append({"item": item, "box": _box(words[i:i + size]), "score": score,
                                       "span": (i, i + size)})
        # An item's title stands on its own line. A name inside a description ("Drops a huge Coconut into
        # the field") has other words around it, so it isn't a title.
        for n in line_names:
            others = [w for j, w in enumerate(words) if not (n["span"][0] <= j < n["span"][1])
                      and re.search(r"[A-Za-z]{2,}", w["t"]) and _ocr_count(w["t"]) is None]
            if not others:
                names.append(n)
        i = 0
        while i < len(words):
            if i in used:
                i += 1
                continue
            # A count is sometimes split in two ("x1" "6,335"): join close neighbours that make one number
            best = None
            for size in (3, 2, 1):
                part = words[i:i + size]
                if len(part) < size or any(j in used for j in range(i, i + size)):
                    continue
                close = all(part[k + 1]["x"] - (part[k]["x"] + part[k]["w"]) < max(part[k]["h"], 8) * 0.9
                            for k in range(size - 1))
                got = _ocr_count("".join(w["t"] for w in part)) if close else None
                if got is not None:
                    best = (size, got, part)
                    break
            if best:
                size, (value, formatted), part = best
                numbers.append({"value": value, "box": _box(part), "formatted": formatted,
                                "zoom": any(w.get("z") for w in part),
                                "votes": next((w["votes"] for w in part if w.get("votes")), None),
                                "strength": max((w.get("strength", 0) for w in part), default=0)})
                i += size
            else:
                i += 1

    def dedupe(entries, same):
        out = []
        for e in entries:
            cx, cy = _center(e["box"])
            dup = False
            for o in out:
                ox, oy = _center(o["box"])
                if same(e, o) and abs(cx - ox) < 14 and abs(cy - oy) < 10:
                    if e.get("zoom") or (not o.get("zoom") and len(str(e.get("value", ""))) > len(str(o.get("value", "")))):
                        o.update(e)
                    dup = True
                    break
            if not dup:
                out.append(dict(e))
        return out

    names = dedupe(names, lambda a, b: a["item"] == b["item"])
    numbers = dedupe(numbers, lambda a, b: True)
    return names, numbers


def _row_height(names):
    """Median gap between item titles stacked in one column (about 5 title heights in the game)."""
    gaps = []
    for n in names:
        below = [o["box"]["y"] - n["box"]["y"] for o in names
                 if o is not n and abs(_center(o["box"])[0] - _center(n["box"])[0]) < 160
                 and o["box"]["y"] - n["box"]["y"] > n["box"]["h"] * 2]
        if below:
            gaps.append(min(below))
    gaps.sort()
    return gaps[len(gaps) // 2] if gaps else None


def _row_for(name, rows):
    lh = max(name["box"]["h"], 10)
    return min(max(rows or lh * 5, lh * 3), lh * 8)


def count_spots(ocr):
    """Where each item title's count should be: the bottom-left of its picture. [(x, y, w, h)]"""
    names, _numbers = _names_and_numbers(ocr)
    rows = _row_height(names)
    words = [w for line in ocr.get("lines", []) for w in line.get("words", [])]
    width, height = ocr.get("width") or 10**5, ocr.get("height") or 10**5
    spots = []
    for n in names:
        if n["item"] == "Honey":
            continue
        b, row = n["box"], _row_for(n, rows)
        cx = b["x"] + b["w"] / 2
        y0, y1 = b["y"] + 0.34 * row, min(height, b["y"] + 0.8 * row)  # just the count, not the picture
        # Stop at the white description area, which would read as a stray "1" once cleaned up
        desc = [w["x"] for w in words if re.search(r"[A-Za-z]{2,}", w["t"]) and w["x"] > cx - 1.6 * row
                and y0 - 0.1 * row < w["y"] < y1]
        x0 = max(0, cx - 2.1 * row)
        x1 = max(0, min([cx - 1.15 * row] + [d - 4 for d in desc]))
        x1 = min(x1, width)
        if x1 - x0 > 10 and y1 - y0 > 8:
            spots.append((int(x0), int(y0), int(x1 - x0), int(y1 - y0)))
    return spots


def _count_votes(texts):
    """Every reading of one count -> Counter {value: votes}."""
    got = [c[0] for c in (_ocr_count(t) for t in texts) if c and c[1]]
    # Weak backup: a count-looking read with stray letters between the digits ("x1f1r280" -> 11280)
    weak = []
    for t in texts:
        m = re.match(r"^\W{0,2}[xX\u00d7*]\W*(.*)$", t.strip())
        if m and _ocr_count(t) is None:
            digits = re.sub(r"\D", "", m.group(1).split("/")[0])
            if len(digits) >= 3 and not digits.startswith("0"):
                weak.append(int(digits))
    votes = Counter()
    for v in weak:
        votes[v] += 0.5
    for v in got:
        votes[v] += 1
        digits = str(v)
        # Outlined digits often gain a stray "1"; a read with an extra 1 also backs the number without it
        for shorter in {digits[:i] + digits[i + 1:] for i, ch in enumerate(digits) if ch == "1"}:
            if shorter and not shorter.startswith("0"):
                votes[int(shorter)] += 0.6
    return votes


def _top_vote(votes):
    return max(votes, key=lambda v: (votes[v], -len(str(v))))  # ties go to the shorter number


def add_count_reads(ocr, spots, reads):
    """Put the zoomed count reads back into the OCR result as words where the counts are."""
    first = [w for line in ocr.get("lines", []) for w in line.get("words", []) if not w.get("z")]
    lines = []
    for (x, y, w, h), texts in zip(spots, reads):
        # Every reading of this count: the zoomed reads plus what the whole-screen pass saw there
        texts = list(texts or []) + [f["t"] for f in first
                                     if x - 6 <= f["x"] <= x + w and y - 6 <= f["y"] <= y + h]
        votes = _count_votes(texts)
        if not votes:
            continue
        value = _top_vote(votes)
        word = {"t": f"x{value}", "x": int(x + 0.1 * w), "y": int(y + 0.3 * h), "w": int(0.5 * w),
                "h": max(8, int(0.4 * h)), "z": True, "votes": dict(votes), "strength": votes[value]}
        lines.append({"text": word["t"], "words": [word]})
    ocr["lines"] = list(ocr.get("lines", [])) + lines
    return ocr


def parse_ocr(ocr):
    """Match item names to the counts printed next to them.

    Returns detections [{item, value, confidence, name_box, num_box}] and the text that was read.
    """
    names, numbers = _names_and_numbers(ocr)
    rows = _row_height(names)

    pairs = []
    for ni, n in enumerate(names):
        ib = n["box"]
        icx, icy = _center(ib)
        lh = max(ib["h"], 10)
        row = _row_for(n, rows)
        for mi, m in enumerate(numbers):
            nb = m["box"]
            ncx, ncy = _center(nb)
            dy = ncy - icy
            # The game: count at the bottom-left of the item's picture, left of the title and below it
            if (0.2 * row < dy < 0.85 * row and nb["x"] + nb["w"] <= ib["x"] - 0.12 * row
                    and nb["x"] <= ib["x"] - 0.55 * row and ncx > icx - 2.6 * row):
                score = abs(dy - 0.52 * row) + (0 if m["formatted"] else row)
                rank = -1 if m.get("zoom") else (0 if m["formatted"] else 1)  # zoomed reads are the clearest
                sure = m["formatted"] and (not m.get("zoom") or m.get("strength", 0) >= 1.5)  # one lone read: check it
                pairs.append((rank, score, ni, mi, "high" if sure else "medium"))
            # Other layouts: a count on the same line, to the right of the name ("Glue   x510")
            elif abs(dy) < lh * 0.8 and nb["x"] >= ib["x"] + ib["w"] - 6 and m["formatted"]:
                score = (nb["x"] - ib["x"] - ib["w"]) * 0.6
                if score <= lh * 30:
                    pairs.append((2, score, ni, mi, "high"))
    if any(p[0] < 2 for p in pairs):  # the game's layout: ignore numbers further along the same row
        pairs = [p for p in pairs if p[0] < 2]
    pairs.sort(key=lambda p: (p[0], p[1]))
    taken_n, taken_m, found = set(), set(), {}
    for _rank, score, ni, mi, conf in pairs:
        if ni in taken_n or mi in taken_m:
            continue
        item = names[ni]["item"]
        if item in found:  # pairs are in order of preference
            continue
        taken_n.add(ni)
        taken_m.add(mi)
        if names[ni]["score"] < 0.95 and conf == "high":
            conf = "medium"
        found[item] = {"item": item, "value": numbers[mi]["value"], "confidence": conf, "score": score,
                       "name_box": names[ni]["box"], "num_box": numbers[mi]["box"]}
        if numbers[mi].get("votes"):
            found[item]["votes"] = numbers[mi]["votes"]

    honey = read_honey(ocr)
    if honey:
        found["Honey"] = honey
    order = {name: i for i, name in enumerate(ITEMS)}
    detections = sorted(found.values(), key=lambda d: order.get(d["item"], 999))
    text = "\n".join(line.get("text", "") for line in ocr.get("lines", []))
    return detections, text


OCR_PS1 = r"""param([string]$Image = "", [string]$Capture = "", [string]$List = "", [string]$Crops = "")
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
if ($Capture) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    Add-Type -Namespace W -Name Dpi -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();'
    [void][W.Dpi]::SetProcessDPIAware()
    $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
    $shot = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    $g = [System.Drawing.Graphics]::FromImage($shot)
    $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $shot.Size)
    $shot.Save($Capture, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $shot.Dispose()
    $Image = $Capture
}
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); [void]$task.Wait(); $task.Result }
function Read-Text([string]$path) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $w = $dec.PixelWidth; $h = $dec.PixelHeight
    $scale = [Math]::Min(2.0, [Windows.Media.Ocr.OcrEngine]::MaxImageDimension / [double][Math]::Max($w, $h))
    $t = New-Object Windows.Graphics.Imaging.BitmapTransform
    $t.ScaledWidth = [uint32][Math]::Floor($w * $scale); $t.ScaledHeight = [uint32][Math]::Floor($h * $scale)
    $t.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Fant
    $bmp = Await ($dec.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
        [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied, $t,
        [Windows.Graphics.Imaging.ExifOrientationMode]::IgnoreExifOrientation,
        [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $stream.Dispose()
    @(foreach ($l in $res.Lines) {
        $words = @(foreach ($wd in $l.Words) { $r = $wd.BoundingRect
            [ordered]@{ t = $wd.Text; x = [int]($r.X / $scale); y = [int]($r.Y / $scale);
                        w = [int]($r.Width / $scale); h = [int]($r.Height / $scale) } })
        [ordered]@{ text = $l.Text; words = $words } })
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw "Windows has no OCR language installed." }
# Extra passes: keep only bright pixels (white game text) as black text on white
Add-Type -AssemblyName System.Drawing
function Save-Mask([string]$path, [single]$level, [string]$out, [switch]$Dark) {
    $src = [System.Drawing.Image]::FromFile($path)
    $w = $src.Width; $h = $src.Height
    $mask = New-Object System.Drawing.Bitmap $w, $h
    $g = [System.Drawing.Graphics]::FromImage($mask)
    $attr = New-Object System.Drawing.Imaging.ImageAttributes
    if ($Dark) {  # keep dark pixels (the outline around game text) as black on white
        $inv = New-Object System.Drawing.Imaging.ColorMatrix(,[single[][]]@(
            [single[]]@(0.3,0.3,0.3,0,0), [single[]]@(0.59,0.59,0.59,0,0), [single[]]@(0.11,0.11,0.11,0,0),
            [single[]]@(0,0,0,1,0), [single[]]@(0,0,0,0,1)))
    } else {
    $inv = New-Object System.Drawing.Imaging.ColorMatrix(,[single[][]]@(
        [single[]]@(-0.3,-0.3,-0.3,0,0), [single[]]@(-0.59,-0.59,-0.59,0,0), [single[]]@(-0.11,-0.11,-0.11,0,0),
        [single[]]@(0,0,0,1,0), [single[]]@(1,1,1,0,1)))
    }
    $attr.SetColorMatrix($inv)
    $attr.SetThreshold($level)
    $g.DrawImage($src, (New-Object System.Drawing.Rectangle 0, 0, $w, $h), 0, 0, $w, $h, [System.Drawing.GraphicsUnit]::Pixel, $attr)
    $g.Dispose(); $src.Dispose()
    $mask.Save($out, [System.Drawing.Imaging.ImageFormat]::Png); $mask.Dispose()
    return @($w, $h)
}
$tmp = [System.IO.Path]::GetTempPath()
# Zoomed pass of the top-centre strip, where the honey counter sits. Coordinates are mapped back to the full image.
function Read-Top([string]$path, [int]$w, [int]$h) {
    $cx = [int]($w * 0.2); $cw = [int]($w * 0.6); $ch = [int]($h * 0.16); $zoom = 2
    $src = [System.Drawing.Image]::FromFile($path)
    $crop = New-Object System.Drawing.Bitmap ($cw * $zoom), ($ch * $zoom)
    $g = [System.Drawing.Graphics]::FromImage($crop)
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.DrawImage($src, (New-Object System.Drawing.Rectangle 0, 0, ($cw * $zoom), ($ch * $zoom)), $cx, 0, $cw, $ch, [System.Drawing.GraphicsUnit]::Pixel)
    $g.Dispose(); $src.Dispose()
    $file = Join-Path $tmp "bss_ocr_top.png"
    $crop.Save($file, [System.Drawing.Imaging.ImageFormat]::Png); $crop.Dispose()
    $null = Save-Mask $file 0.22 (Join-Path $tmp "bss_ocr_top_mask.png")
    $found = @(Read-Text $file) + @(Read-Text (Join-Path $tmp "bss_ocr_top_mask.png"))
    @(foreach ($l in $found) {
        $words = @(foreach ($wd in $l.words) {
            [ordered]@{ t = $wd.t; x = [int]($wd.x / $zoom + $cx); y = [int]($wd.y / $zoom);
                        w = [int]($wd.w / $zoom); h = [int]($wd.h / $zoom) } })
        [ordered]@{ text = $l.text; words = $words } })
}
function Read-All([string]$path) {
    $path = (Resolve-Path $path).Path
    $size = Save-Mask $path 0.22 (Join-Path $tmp "bss_ocr_mask1.png")
    $null = Save-Mask $path 0.08 (Join-Path $tmp "bss_ocr_mask2.png")
    $lines = @(Read-Text $path) + @(Read-Text (Join-Path $tmp "bss_ocr_mask1.png")) + @(Read-Text (Join-Path $tmp "bss_ocr_mask2.png"))
    $top = @()
    if ($size[0] -ge 1200) { $top = @(Read-Top $path $size[0] $size[1]) }  # whole-screen shots only
    [ordered]@{ image = $path; width = $size[0]; height = $size[1]; lines = $lines; top = $top } | ConvertTo-Json -Depth 5 -Compress
}
# Item counts sit on the item pictures as white text with a dark outline, which a whole-screen read often
# misses. Zoom into each count spot, stack the spots in one image, and read it plain and with only the
# white text kept. -Crops takes a JSON file: [{"image": path, "rects": [[x, y, w, h], ...]}, ...]
function Read-Crops($job) {
    $zoom = 4; $pad = 24; $gap = 36
    if ($job.zoom) { $zoom = [int]$job.zoom }
    $src = [System.Drawing.Image]::FromFile($job.image)
    $rects = @($job.rects)
    $maxw = 1; foreach ($r in $rects) { $maxw = [Math]::Max($maxw, [int]$r[2]) }
    $slot = 1; foreach ($r in $rects) { $slot = [Math]::Max($slot, [int]$r[3]) }
    $W = $maxw * $zoom + 2 * $pad; $H = $rects.Count * ($slot * $zoom + $gap) + 2 * $pad
    $sheet = New-Object System.Drawing.Bitmap $W, $H
    $g = [System.Drawing.Graphics]::FromImage($sheet)
    $g.Clear([System.Drawing.Color]::FromArgb(128, 128, 128))  # mid grey: blank in every mask
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    for ($i = 0; $i -lt $rects.Count; $i++) {
        $r = $rects[$i]
        $dest = New-Object System.Drawing.Rectangle $pad, ($pad + $i * ($slot * $zoom + $gap)), ([int]$r[2] * $zoom), ([int]$r[3] * $zoom)
        $g.DrawImage($src, $dest, [int]$r[0], [int]$r[1], [int]$r[2], [int]$r[3], [System.Drawing.GraphicsUnit]::Pixel)
    }
    $g.Dispose(); $src.Dispose()
    $file = Join-Path $tmp "bss_ocr_counts.png"
    $sheet.Save($file, [System.Drawing.Imaging.ImageFormat]::Png); $sheet.Dispose()
    $variants = @($file)
    $k = 0
    foreach ($level in @(0.06, 0.10, 0.16, 0.24)) {
        $k++; $f = Join-Path $tmp "bss_ocr_counts_m$k.png"; $null = Save-Mask $file $level $f; $variants += $f }
    foreach ($level in @(0.22, 0.32)) {
        $k++; $f = Join-Path $tmp "bss_ocr_counts_m$k.png"; $null = Save-Mask $file $level $f -Dark; $variants += $f }
    $reads = @(foreach ($i in 0..($rects.Count - 1)) { ,@() })
    foreach ($f in $variants) {
        foreach ($l in @(Read-Text $f)) {
            $ws = @($l.words); if ($ws.Count -eq 0) { continue }
            $cy = ($ws[0].y + $ws[0].h / 2 - $pad) / ($slot * $zoom + $gap)
            $i = [int][Math]::Floor($cy)
            if ($i -ge 0 -and $i -lt $rects.Count) { $reads[$i] += ,(($ws | ForEach-Object { $_.t }) -join "") }
        }
    }
    [ordered]@{ image = $job.image; reads = $reads } | ConvertTo-Json -Depth 4 -Compress
}
if ($Crops) {
    $jobs = Get-Content -LiteralPath $Crops -Raw -Encoding UTF8 | ConvertFrom-Json  # PowerShell 5.1: assign, then loop
    foreach ($job in $jobs) {
        [Console]::Out.WriteLine((Read-Crops $job)); [Console]::Out.Flush()
    }
} elseif ($List) {
    # One JSON line per screenshot, so the tracker can show progress
    foreach ($p in (Get-Content -LiteralPath $List -Encoding UTF8 | Where-Object { $_.Trim() })) {
        [Console]::Out.WriteLine((Read-All $p.Trim())); [Console]::Out.Flush()
    }
} else {
    Read-All $Image
}
"""


def run_ocr(image=None, capture=None, timeout=90, counts=True):
    """Run Windows OCR (through PowerShell) on an image file, or capture the screen first."""
    if not OCR_SCRIPT.exists() or OCR_SCRIPT.read_text(encoding="utf-8") != OCR_PS1:
        OCR_SCRIPT.write_text(OCR_PS1, encoding="utf-8")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT)]
    args += ["-Capture", str(capture)] if capture else ["-Image", str(image)]
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    proc = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)
    out = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode != 0 or not out.startswith("{"):
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(next((e for e in err if e.strip()), "Windows OCR didn't return any text."))
    result = json.loads(out)
    return read_counts([result])[0] if counts else result


def read_counts(ocrs, timeout=300):
    """Second pass: zoom into every count spot found in these OCR results and read them again."""
    jobs = []
    for o in ocrs:
        spots = count_spots(o)
        if spots and o.get("image"):
            jobs.append((o, spots))
    if not jobs:
        return ocrs
    spec = Path(tempfile.gettempdir()) / "bss_ocr_crops.json"
    spec.write_text(json.dumps([{"image": o["image"], "rects": [list(r) for r in spots]} for o, spots in jobs]),
                    encoding="utf-8")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT), "-Crops", str(spec)]
    flags = 0x08000000 if os.name == "nt" else 0
    try:
        proc = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return ocrs  # keep the first pass
    outs = [json.loads(l) for l in proc.stdout.decode("utf-8", "replace").splitlines() if l.startswith("{")]
    for (o, spots), out in zip(jobs, outs):
        reads = out.get("reads") or []
        if isinstance(reads, list) and len(reads) == len(spots):
            add_count_reads(o, spots, [r if isinstance(r, list) else [r] for r in reads])
    return ocrs


def run_ocr_many(paths, progress=None, timeout=600):
    """Read several screenshots in one PowerShell run; progress(done, total) after each."""
    if not OCR_SCRIPT.exists() or OCR_SCRIPT.read_text(encoding="utf-8") != OCR_PS1:
        OCR_SCRIPT.write_text(OCR_PS1, encoding="utf-8")
    listing = Path(tempfile.gettempdir()) / "bss_ocr_list.txt"
    listing.write_text("\n".join(str(p) for p in paths), encoding="utf-8")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT), "-List", str(listing)]
    flags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    results, start = [], time.time()
    for raw in proc.stdout:
        line = raw.decode("utf-8", "replace").strip()
        if line.startswith("{"):
            results.append(json.loads(line))
            if progress:
                progress(len(results), len(paths))
        if time.time() - start > timeout:
            proc.kill()
            break
    err = proc.stderr.read().decode("utf-8", "replace").strip().splitlines()
    proc.wait()
    if len(results) != len(paths):
        raise RuntimeError(next((e for e in err if e.strip()), "Windows OCR stopped before reading every screen."))
    if progress:
        try:
            progress(len(paths), len(paths), "counts")  # tell the caller the count pass has started
        except TypeError:
            pass  # a caller that only takes (done, total)
    return read_counts(results)


def _run_crops(jobs, timeout=300):
    """Run the OCR script's crop reader on [{"image", "rects", "zoom"?}]; one result per job, or []."""
    if not jobs:
        return []
    if not OCR_SCRIPT.exists() or OCR_SCRIPT.read_text(encoding="utf-8") != OCR_PS1:
        OCR_SCRIPT.write_text(OCR_PS1, encoding="utf-8")
    spec = Path(tempfile.gettempdir()) / "bss_ocr_recheck.json"
    spec.write_text(json.dumps(jobs), encoding="utf-8")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT), "-Crops", str(spec)]
    flags = 0x08000000 if os.name == "nt" else 0
    try:
        proc = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return []
    outs = [json.loads(l) for l in proc.stdout.decode("utf-8", "replace").splitlines() if l.startswith("{")]
    return outs if len(outs) == len(jobs) else []


def _spot_for(ocr, name_box):
    """The count spot that belongs to the item title in name_box."""
    best = None
    for x, y, w, h in count_spots(ocr):
        gap = y - name_box["y"]
        if 0 < gap < 4 * max(name_box["h"], 10) and x < name_box["x"] and (best is None or gap < best[0]):
            best = (gap, (x, y, w, h))
    return best[1] if best else None


RECHECK_ZOOMS = (3, 5, 6)


def recheck_counts(merged, ocrs, per_page, budget=120, progress=None):
    """Read every unsure count again, harder: more zoom levels and slightly shifted crops on each screen
    the item was seen on. A clear winner makes the value sure; otherwise it stays flagged for the player."""
    unsure = {d["item"]: d for d in merged if d["item"] != "Honey" and d["confidence"] != "high"}
    many = len(unsure) > 8
    per_item, zooms = (1, (5,)) if many else (2, RECHECK_ZOOMS)  # lots of unsure counts: one quick look each
    seen = Counter()
    jobs, owners = [], []  # one job per screen and zoom level; owners[job][rect] = item
    for page, dets in enumerate(per_page):
        o = ocrs[page] if page < len(ocrs) else {}
        if not o.get("image"):
            continue
        rects, who = [], []
        for pd in dets:
            if pd["item"] not in unsure or not pd.get("name_box") or seen[pd["item"]] >= per_item:
                continue
            spot = _spot_for(o, pd["name_box"])
            if not spot:
                continue
            seen[pd["item"]] += 1
            x, y, w, h = spot
            for r in ([x, y, w, h], [max(0, x - 3), y, w, h], [x + 3, y, w, h], [x, max(0, y - 3), w, h],
                      [x, y + 3, w, h]):
                rects.append(r)
                who.append(pd["item"])
        if rects:
            for z in zooms:
                jobs.append({"image": o["image"], "rects": rects, "zoom": z})
                owners.append(who)
    texts = defaultdict(list)
    start, chunk = time.time(), 4
    for k in range(0, len(jobs), chunk):  # in batches, so a slow PC stops at the time limit with what it has
        left = budget - (time.time() - start)
        if left < 5:
            break
        if progress:
            progress(k, len(jobs))
        for who, out in zip(owners[k:k + chunk], _run_crops(jobs[k:k + chunk], timeout=left)):
            reads = out.get("reads") or []
            if len(reads) == len(who):
                for item, r in zip(who, reads):
                    texts[item] += r if isinstance(r, list) else [r]
    for item, d in unsure.items():
        votes = _count_votes(texts.get(item, []))
        if not votes:
            continue
        top = _top_vote(votes)
        second = max((n for v, n in votes.items() if v != top), default=0)
        need = 2 if many else 4  # fewer reads were taken when many counts were unsure
        if votes[top] >= need and votes[top] >= 2 * second:
            d.update(value=top, confidence="high", sure_after_recheck=True)
            d.pop("conflict", None)
        elif votes[top] >= 1 and votes[top] > votes.get(d["value"], 0):
            d["value"] = top  # a better guess, still flagged
    return merged


RANK = {"high": 3, "medium": 2, "guess": 1}


def merge_pages(page_detections):
    """Combine the items found on each screen of a scrolling scan into one list.

    An item seen on several screens keeps the most confident reading; if confident readings
    disagree, it is flagged so the player checks it. Honey is only guessed from the first screen.
    """
    cands = defaultdict(list)
    for page, dets in enumerate(page_detections):
        for d in dets:
            if d["item"] == "Honey" and page > 0:  # only the first screen shows the whole honey counter
                continue
            cands[d["item"]].append(dict(d, page=page))
    merged = []
    for item, ds in cands.items():
        counts = Counter(d["value"] for d in ds)
        best = dict(max(ds, key=lambda d: (RANK[d["confidence"]], counts[d["value"]], len(str(d["value"])))))
        strong = {d["value"] for d in ds if RANK[d["confidence"]] >= RANK[best["confidence"]]}
        if len(strong) > 1:
            # Screens disagree: add up every individual read of the count from all screens
            total = Counter()
            for d in ds:
                if RANK[d["confidence"]] >= RANK[best["confidence"]]:
                    for v, n in (d.get("votes") or {d["value"]: 1}).items():
                        total[int(v)] += n
            pick = max(total, key=lambda v: (total[v], -len(str(v))))
            same = [d for d in ds if d["value"] == pick]
            best = dict(same[0]) if same else dict(best, value=pick)
        if len(strong) > 1:
            best["confidence"] = "medium"
            best["conflict"] = True
        merged.append(best)
    order = {name: i for i, name in enumerate(ITEMS)}
    return sorted(merged, key=lambda d: order.get(d["item"], 999))


def write_png(path, width, height, bgra):
    """Save 32-bit BGRA pixels as an RGB PNG using only the standard library."""
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    stride = width * 3
    raw = b"".join(b"\x00" + rgb[r * stride:(r + 1) * stride] for r in range(height))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(bytes(raw), 3)) + chunk(b"IEND", b""))


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class ScreenDriver:
    """Screenshots and mouse-wheel scrolling for the whole-inventory scan.

    Create it on the worker thread: it makes that thread DPI-aware, so screenshots are full
    resolution on scaled displays without changing how the tracker window itself is drawn.
    """

    def __init__(self):
        self.u = u = ctypes.windll.user32
        self.g = g = ctypes.windll.gdi32
        try:
            u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor aware v2
        except AttributeError:
            pass
        for name in ("GetDC", "CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject", "MonitorFromPoint"):
            fn = getattr(u, name, None) or getattr(g, name)
            fn.restype = ctypes.c_void_p
        u.GetDC.argtypes = [ctypes.c_void_p]
        u.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        g.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        g.BitBlt.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                                                         wintypes.DWORD]
        g.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                                ctypes.c_void_p, wintypes.UINT]
        g.DeleteObject.argtypes = [ctypes.c_void_p]
        g.DeleteDC.argtypes = [ctypes.c_void_p]
        u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]

    def cursor(self):
        p = wintypes.POINT()
        self.u.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def monitor(self, x, y):
        """(left, top, width, height) of the monitor under a point."""
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        self.u.GetMonitorInfoW(self.u.MonitorFromPoint(wintypes.POINT(x, y), 2), ctypes.byref(info))
        r = info.rcMonitor
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def grab(self, left, top, width, height):
        """Raw BGRA pixels of a screen rectangle."""
        screen = self.u.GetDC(None)
        mem = self.g.CreateCompatibleDC(screen)
        bmp = self.g.CreateCompatibleBitmap(screen, width, height)
        old = self.g.SelectObject(mem, bmp)
        self.g.BitBlt(mem, 0, 0, width, height, screen, left, top, 0x00CC0020 | 0x40000000)  # SRCCOPY | CAPTUREBLT
        info = _BIH(ctypes.sizeof(_BIH), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(width * height * 4)
        self.g.GetDIBits(mem, bmp, 0, height, buf, ctypes.byref(info), 0)
        self.g.SelectObject(mem, old)
        self.g.DeleteObject(bmp)
        self.g.DeleteDC(mem)
        self.u.ReleaseDC(None, screen)
        return buf.raw

    def game_window(self):
        """(hwnd, left, top, width, height) of the Roblox window's inside, or None if it isn't open."""
        u = self.u
        u.FindWindowW.restype = ctypes.c_void_p
        u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        hwnd = u.FindWindowW(None, "Roblox")
        if not hwnd or u.IsIconic(ctypes.c_void_p(hwnd)):
            return None
        rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
        u.GetClientRect(ctypes.c_void_p(hwnd), ctypes.byref(rect))
        u.ClientToScreen(ctypes.c_void_p(hwnd), ctypes.byref(origin))
        if rect.right < 200 or rect.bottom < 200:
            return None
        return hwnd, origin.x, origin.y, rect.right, rect.bottom

    def focus(self, hwnd):
        try:
            self.u.SetForegroundWindow(ctypes.c_void_p(hwnd))
        except OSError:
            pass
        time.sleep(0.25)

    def move(self, x, y):
        self.u.SetCursorPos(int(x), int(y))
        self.u.mouse_event(0x0001, 1, 0, 0, 0)  # nudge so the game notices the pointer
        self.u.mouse_event(0x0001, 0xFFFFFFFF, 0, 0, 0)
        time.sleep(0.08)

    def click(self, x, y):
        self.move(x, y)
        self.u.mouse_event(0x0002, 0, 0, 0, 0)  # left button down
        time.sleep(0.06)
        self.u.mouse_event(0x0004, 0, 0, 0, 0)  # left button up
        time.sleep(0.1)

    def wheel(self, x, y, notches):
        """Scroll at (x, y): positive notches scroll up, negative scroll down."""
        self.u.SetCursorPos(x, y)
        self.u.mouse_event(0x0001, 1, 0, 0, 0)  # nudge so the game notices the pointer is over the list
        self.u.mouse_event(0x0001, 0xFFFFFFFF, 0, 0, 0)
        time.sleep(0.05)
        delta = 120 if notches > 0 else -120
        for _ in range(abs(notches)):
            self.u.mouse_event(0x0800, 0, 0, delta & 0xFFFFFFFF, 0)
            time.sleep(0.04)


def changed_fraction(a, b, width, height, step=4):
    """Share of sampled pixels that clearly changed between two BGRA grabs of the same size."""
    if a is None or b is None or len(a) != len(b):
        return 1.0
    changed = total = 0
    for y in range(0, height, step):
        row = y * width * 4
        for x in range(0, width, step):
            i = row + x * 4
            total += 1
            if abs(a[i] - b[i]) + abs(a[i + 1] - b[i + 1]) + abs(a[i + 2] - b[i + 2]) > 60:
                changed += 1
    return changed / max(1, total)


# Where the game's inventory button (the egg, first of the menu buttons at the top left) sits, in pixels from
# the top-left corner of the Roblox window's inside
INVENTORY_BUTTON = (28, 128)


def inventory_layout(ocr):
    """Find the open inventory's item list in a screenshot.

    Returns {"cx", "left", "right", "top", "bottom"} in image pixels, or None when no item list shows.
    Uses item titles; failing that, the "Sticker Book" and "Beequip Case" buttons above the list.
    """
    width = ocr.get("width") or 10**5
    names, _numbers = _names_and_numbers(ocr)
    titles = [n for n in names if n["item"] != "Honey" and _center(n["box"])[0] < width * 0.5]
    if len(titles) >= 2:
        rows = _row_height(titles) or max(n["box"]["h"] for n in titles) * 5
        xs = sorted(_center(n["box"])[0] for n in titles)
        cx = xs[len(xs) // 2]
        top = min(n["box"]["y"] for n in titles) - 0.3 * rows
        bottom = max(n["box"]["y"] for n in titles) + 0.9 * rows
        return {"cx": cx, "left": cx - 2.3 * rows, "right": cx + 1.1 * rows, "top": top, "bottom": bottom}
    words = [w for line in ocr.get("lines", []) for w in line.get("words", [])]
    marks = [w for w in words if _key(w["t"]) in ("sticker", "beequip") and _center(w)[0] < width * 0.5]
    if marks:
        h = max(w["h"] for w in marks)
        rows = h * 7.5
        cx = sum(_center(w)[0] for w in marks) / len(marks) + 0.3 * rows
        top = max(w["y"] + w["h"] for w in marks) + 0.4 * rows
        return {"cx": cx, "left": cx - 2.3 * rows, "right": cx + 1.1 * rows, "top": top, "bottom": top + 6 * rows}
    return None


def prepare_inventory(sd, report):
    """Make sure the inventory is open and the pointer rests on its item list, opening it if needed.

    Returns the screen point to scroll at, or raises RuntimeError when the inventory can't be found.
    """
    game = sd.game_window()
    if game:
        hwnd, gl, gt, gw, gh = game
    else:
        hwnd = None
        gl, gt, gw, gh = sd.monitor(*sd.cursor())
    check = Path(tempfile.gettempdir()) / "bss_scan_check.png"
    clicks = 0
    while True:
        write_png(check, gw, gh, sd.grab(gl, gt, gw, gh))
        layout = inventory_layout(run_ocr(image=check, counts=False))
        if layout:
            break
        if not hwnd or clicks >= 2:
            raise RuntimeError("Couldn't find your inventory on screen. Open it in Bee Swarm Simulator "
                               "(the egg button at the top left) and scan again.")
        report("Opening your inventory\u2026")
        sd.focus(hwnd)
        sd.click(gl + INVENTORY_BUTTON[0], gt + INVENTORY_BUTTON[1])
        clicks += 1
        time.sleep(1.2)
    x, y = sd.cursor()
    inside = (gl + layout["left"] <= x <= gl + layout["right"] and gt + layout["top"] <= y <= gt + layout["bottom"])
    if inside:
        return x, y
    report("Moving the pointer onto your item list\u2026")
    if hwnd:
        sd.focus(hwnd)
    tx = int(gl + layout["cx"])
    ty = int(gt + (layout["top"] + min(layout["bottom"], gh - 20)) / 2)
    sd.move(tx, ty)
    return tx, ty


def auto_scan(steps, max_screens, stop, report):
    """Open the inventory if needed, then scroll through it, saving a screenshot of every screen.

    Returns (list of image paths, reason it stopped). report(text) shows progress.
    """
    sd = ScreenDriver()
    report("Looking for your inventory\u2026")
    x, y = prepare_inventory(sd, report)
    ml, mt, mw, mh = sd.monitor(x, y)
    # The item list is a column around the pointer; the first screen is kept whole for the honey counter.
    band_l = max(ml, x - mw // 4)
    band_w = min(ml + mw, x + mw // 4) - band_l
    probe = (max(ml, x - 160), mt + mh // 8, min(320, ml + mw - max(ml, x - 160)), mh * 3 // 4)

    def look():
        return sd.grab(*probe)

    # Start from the very top, however far down the list is: keep scrolling up until two checks in a row
    # show the list no longer moving (one still check can just be the game lagging behind)
    report("Scrolling to the top of your inventory\u2026")
    before, still = look(), 0
    for _ in range(25):
        sd.wheel(x, y, 15)
        time.sleep(0.4)
        now = look()
        if changed_fraction(before, now, probe[2], probe[3]) < 0.02:
            still += 1
            if still >= 2:
                break
        else:
            still = 0
        before = now

    SCAN_DIR.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    paths, previous, reason = [], None, "Reached the end of the list."
    for page in range(max_screens):
        if stop.is_set():
            reason = "Stopped when you pressed the scan key."
            break
        cx, cy = sd.cursor()
        if abs(cx - x) > 40 or abs(cy - y) > 40:
            reason = "Stopped because the mouse moved."
            break
        current = look()
        if page and changed_fraction(previous, current, probe[2], probe[3]) < 0.02:
            break
        previous = current
        report(f"Taking screenshot {page + 1}\u2026")
        rect = (ml, mt, mw, mh) if page == 0 else (band_l, mt, band_w, mh)
        path = SCAN_DIR / f"scan_{stamp}_{page + 1:02d}.png"
        write_png(path, rect[2], rect[3], sd.grab(*rect))
        paths.append(path)
        sd.wheel(x, y, -steps)
        time.sleep(0.45)
    else:
        reason = f"Stopped after {max_screens} screens, the most it takes."
    return paths, reason


# ================================================================ hotkey

VK_KEYS = {"F6": 0x75, "F7": 0x76, "F8": 0x77, "F10": 0x79, "Insert": 0x2D, "Home": 0x24, "Pause": 0x13}


class HotKey:
    """A system-wide key (works while the game has focus) via RegisterHotKey."""

    WM_HOTKEY, WM_QUIT, MOD_NOREPEAT = 0x0312, 0x0012, 0x4000

    def __init__(self, on_press):
        self.on_press = on_press
        self.thread = None
        self.thread_id = None

    def start(self, key):
        self.stop()
        if os.name != "nt" or key not in VK_KEYS:
            return False
        ready = threading.Event()
        result = {"ok": False}

        def run():
            user32 = ctypes.windll.user32
            self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
            result["ok"] = bool(user32.RegisterHotKey(None, 1, self.MOD_NOREPEAT, VK_KEYS[key]))
            ready.set()
            if not result["ok"]:
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == self.WM_HOTKEY:
                    self.on_press()
            user32.UnregisterHotKey(None, 1)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(2)
        return result["ok"]

    def stop(self):
        if self.thread and self.thread.is_alive() and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, self.WM_QUIT, 0, 0)
            self.thread.join(1)
        self.thread = None


# ================================================================ look: the hive palette

COMB = "#21160b"        # sidebar, deepest comb
BG = "#2b1d10"          # page
WAX = "#3b2915"         # raised surfaces
WAX_HI = "#4b351b"      # hover
EDGE = "#5e4524"        # dividers (decorative)
LINE = "#9a7845"        # input borders and empty cell walls: 3:1 or more on every surface
FIELD = "#1a1108"       # text boxes
CREAM = "#fff1d6"       # text
MUTED = "#d0b88f"       # secondary text
FAINT = "#9c8560"       # hints
HONEY = "#ffb81c"
HONEY_HI = "#ffcf5c"
HONEY_DIM = "#5b400f"
POLLEN = "#7cc4ff"      # links and keyboard focus
BERRY = "#ff7a85"       # short
LEAF = "#93dc78"        # done
TONE = {"good": LEAF, "bad": BERRY, "muted": MUTED}

HEAD_FAMILY = "Segoe UI"
BODY_FAMILY = "Segoe UI"


def H(size, weight="bold"):
    return (HEAD_FAMILY, size, weight)


def B(size=10, weight="normal"):
    return (BODY_FAMILY, size, weight)


def _rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def shade(color, amount):
    r, g, b = _rgb(color)
    if amount < 0:
        r, g, b = (int(v * (1 + amount)) for v in (r, g, b))
    else:
        r, g, b = (int(v + (255 - v) * amount) for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def item_color(name):
    if name in ITEM_COLORS:
        return ITEM_COLORS[name]
    palette = ["#60a5fa", "#f472b6", "#34d399", "#fbbf24", "#a78bfa", "#f87171"]
    return palette[int(hashlib.md5(name.encode()).hexdigest(), 16) % len(palette)]


def initials(name):
    words = name.split()
    return (words[0][0] + words[1][0]).upper() if len(words) > 1 else name[:2].title()


def hex_points(cx, cy, r):
    pts = []
    for i in range(6):
        a = math.radians(60 * i - 90)  # pointy top, like a honeycomb row
        pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


def clip_below(pts, level):
    """Part of a convex polygon below a horizontal line (screen y >= level)."""
    p = [(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
    out = []
    for i, a in enumerate(p):
        b = p[(i + 1) % len(p)]
        a_in, b_in = a[1] >= level, b[1] >= level
        if a_in:
            out.append(a)
        if a_in != b_in:
            t = (level - a[1]) / (b[1] - a[1])
            out.append((a[0] + t * (b[0] - a[0]), level))
    return [c for xy in out for c in xy]


def draw_badge(canvas, cx, cy, r, name, tags=()):
    """Stand-in picture: a coloured hexagon with the item's initials."""
    color = item_color(name)
    canvas.create_polygon(hex_points(cx, cy, r), fill=color, outline=shade(color, -0.35),
                          width=max(1, int(r // 8)), tags=tags)
    red, green, blue = _rgb(color)
    ink = "#1a1a1a" if (0.299 * red + 0.587 * green + 0.114 * blue) > 150 else "#ffffff"
    canvas.create_text(cx, cy, text=initials(name), fill=ink, font=B(max(7, int(r * 0.62)), "bold"), tags=tags)


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def set_bg(widget, color):
    for w in walk(widget):
        if isinstance(w, (tk.Frame, tk.Label, tk.Canvas)) and not getattr(w, "keep_bg", False):
            w.configure(bg=color)


def _inside(widget, other):
    if other is None:
        return False
    a, b = str(widget), str(other)
    return b == a or b.startswith(a + ".")


def clickable(widget, command, normal, hover):
    """Make a whole row clickable, with a hover colour, and reachable with Tab + Enter."""
    top = widget.winfo_toplevel()
    for w in walk(widget):
        if isinstance(w, (tk.Entry, tk.Spinbox)):
            continue
        w.bind("<Button-1>", lambda e: top.after_idle(command))
        try:
            w.configure(cursor="hand2")
        except tk.TclError:
            pass

    def leave(_e):
        if widget.winfo_exists() and not _inside(widget, widget.winfo_containing(*widget.winfo_pointerxy())):
            set_bg(widget, normal)

    widget.configure(takefocus=1, highlightthickness=2, highlightbackground=normal, highlightcolor=POLLEN)
    widget.bind("<Enter>", lambda e: set_bg(widget, hover))
    widget.bind("<Leave>", leave)
    widget.bind("<Return>", lambda e: top.after_idle(command))
    widget.bind("<space>", lambda e: top.after_idle(command))
    widget.bind("<FocusIn>", lambda e: set_bg(widget, hover))
    widget.bind("<FocusOut>", lambda e: set_bg(widget, normal))


class Btn(tk.Label):
    """Flat button that can be reached with Tab and pressed with Enter or Space."""

    STYLES = {
        "primary": (HONEY, COMB, HONEY_HI),
        "secondary": (WAX, CREAM, WAX_HI),
        "quiet": (None, POLLEN, None),
    }

    def __init__(self, parent, text, command, kind="secondary", bg=BG, font=None, padx=16, pady=8):
        base, fg, hover = self.STYLES[kind]
        base = base or bg
        hover = hover or bg
        if kind == "quiet":
            padx, pady = 2, 2
        super().__init__(parent, text=text, bg=base, fg=fg, font=font or B(10, "bold"), padx=padx, pady=pady,
                         cursor="hand2", takefocus=1, highlightthickness=2, highlightbackground=bg,
                         highlightcolor=POLLEN)
        self.keep_bg = True
        self.base, self.hover, self.command, self.kind = base, hover, command, kind
        self.bind("<Button-1>", lambda e: self.invoke())
        self.bind("<Return>", lambda e: self.invoke())
        self.bind("<space>", lambda e: self.invoke())
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))

    def _hover(self, on):
        self.configure(bg=self.hover if on else self.base)
        if self.kind == "quiet":
            self.configure(font=B(10, "bold underline") if on else B(10, "bold"))

    def invoke(self):
        self.winfo_toplevel().after_idle(self.command)


class Bar(tk.Canvas):
    """Thin rounded progress bar that stretches with its container."""

    def __init__(self, parent, height=6, bg=BG, track=EDGE, width=120):
        super().__init__(parent, height=height, width=width, bg=bg, highlightthickness=0, bd=0)
        self.h, self.track, self.frac, self.color = height, track, 0.0, HONEY
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, frac, color):
        self.frac, self.color = max(0.0, min(1.0, frac)), color
        self.redraw()

    def redraw(self):
        self.delete("all")
        w = max(self.winfo_width(), int(self["width"]))
        r = self.h / 2
        self.create_line(r, r, w - r, r, fill=self.track, width=self.h, capstyle="round")
        if self.frac > 0:
            self.create_line(r, r, r + (w - 2 * r) * self.frac, r, fill=self.color, width=self.h, capstyle="round")


class ScrollFrame(tk.Frame):
    """Vertically scrolling area; put content in .inner.

    The content frame is moved as one piece (place) rather than drawn on a Canvas, so text and pictures
    don't smear while scrolling. Mouse-wheel notches glide; trackpad swipes scroll by the pixel.
    """

    NOTCH = 90  # pixels per mouse-wheel notch

    def __init__(self, parent, bg=BG):
        super().__init__(parent, bg=bg)
        self.view = tk.Frame(self, bg=bg)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self._scrollbar, style="Hive.Vertical.TScrollbar")
        self.inner = tk.Frame(self.view, bg=bg)
        self.inner.place(x=0, y=0, relwidth=1)
        self.view.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")
        self.offset, self.target, self._anim = 0.0, 0.0, None
        self._pending, self._flush_job = 0.0, None
        self.inner.bind("<Configure>", lambda e: self._move(self.offset))
        self.view.bind("<Configure>", lambda e: self._move(self.offset))

    def _limit(self):
        return max(0, self.inner.winfo_height() - self.view.winfo_height())

    def _move(self, offset):
        limit = self._limit()
        new = min(max(0.0, offset), limit)
        self.offset = new
        self.inner.place_configure(y=-round(self.offset))
        total = max(1, self.inner.winfo_height())
        self.vsb.set(self.offset / total, min(1.0, (self.offset + self.view.winfo_height()) / total))
        return limit

    _painting = False

    def _paint_now(self):
        """Finish drawing this frame before the next move.

        update_idletasks alone leaves Windows' repaint requests waiting, so the next move would copy a
        half-drawn picture (rows shown twice, stretched text). update() handles those too; the flag stops a
        scroll event that arrives meanwhile from starting a second, nested update.
        """
        if ScrollFrame._painting:
            return
        ScrollFrame._painting = True
        try:
            self.update()
        except tk.TclError:
            pass  # the window closed meanwhile
        finally:
            ScrollFrame._painting = False

    def _stop(self):
        if self._anim:
            self.after_cancel(self._anim)
            self._anim = None

    def _glide_to(self, target):
        """Ease towards target over a few frames (mouse-wheel notches, scrollbar arrows, Page keys)."""
        self.target = min(max(0.0, target), self._limit())
        if not self._anim:
            self._glide()

    def _glide(self):
        step = (self.target - self.offset) * 0.35
        if abs(self.target - self.offset) < 1.5:
            self._move(self.target)
            self._anim = None
            return
        self._move(self.offset + step)
        self._paint_now()
        self._anim = self.after(12, self._glide)

    def _scrollbar(self, action, amount, unit=None):
        total = max(1, self.inner.winfo_height())
        if action == "moveto":
            self._stop()
            self._move(float(amount) * total)
        elif action == "scroll":
            step = self.NOTCH / 2 if unit == "units" else self.view.winfo_height() * 0.9
            self._glide_to((self.target if self._anim else self.offset) + int(amount) * step)

    def scroll(self, event):
        if self._limit() <= 0:
            return
        delta = event.delta
        if delta and delta % 120 == 0:  # mouse wheel: whole notches
            self._glide_to((self.target if self._anim else self.offset) - delta / 120 * self.NOTCH)
        else:  # trackpad: many small amounts; gather them and move once per frame
            self._stop()
            self._pending -= delta * self.NOTCH / 120
            if not self._flush_job:
                self._flush_job = self.after(8, self._flush)

    def _flush(self):
        self._flush_job = None
        if self._pending:
            self._move(self.offset + self._pending)
            self._pending = 0.0
            self._paint_now()

    def yview_moveto(self, fraction):
        self._stop()
        self.update_idletasks()
        self._move(fraction * max(1, self.inner.winfo_height()))

    def scroll_to(self, widget):
        self.update_idletasks()
        y = widget.winfo_rooty() - self.inner.winfo_rooty()
        self._stop()
        self._move(y - 60)


class Tip:
    """Small hover note."""

    def __init__(self, root):
        self.root, self.win = root, None

    def show(self, text):
        self.hide()
        x, y = self.root.winfo_pointerxy()
        self.win = w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        tk.Label(w, text=text, bg=CREAM, fg=COMB, font=B(9), padx=10, pady=6, justify="left").pack()
        w.geometry(f"+{x + 14}+{y + 18}")

    def hide(self):
        if self.win is not None:
            self.win.destroy()
            self.win = None


class Icons:
    """Item pictures from bss_icons/, loaded once per size."""

    def __init__(self, root):
        self.root, self.cache = root, {}

    @staticmethod
    def path(name, size):
        return ICON_DIR / f"{name.replace(' ', '_')}_{size}.png"

    def get(self, name, size):
        key = (name, size)
        if key not in self.cache:
            img = None
            files = [s for s in ICON_SIZES if self.path(name, s).exists()]
            if files:
                pick = min((s for s in files if s >= size), default=max(files))
                try:
                    img = tk.PhotoImage(master=self.root, file=str(self.path(name, pick)))
                    biggest = max(img.width(), img.height())
                    if biggest > size * 1.25:
                        img = img.subsample(max(1, round(biggest / size)))
                except tk.TclError:
                    img = None
            self.cache[key] = img
        return self.cache[key]

    def available(self):
        return sum(1 for n in ICON_NAMES if any(self.path(n, s).exists() for s in ICON_SIZES))

    def save_picture(self, name, source):
        """Store a PNG/GIF the user picked as this item's picture, in all sizes."""
        src = tk.PhotoImage(master=self.root, file=str(source))
        biggest = max(src.width(), src.height())
        ICON_DIR.mkdir(exist_ok=True)
        for s in ICON_SIZES:
            if biggest > s:
                img = src.subsample(math.ceil(biggest / s))
            elif biggest < s:
                img = src.zoom(max(1, s // biggest))
            else:
                img = src
            img.write(str(self.path(name, s)), format="png")
        self.cache.clear()


# ================================================================ app


class App:
    PAGES = ("Goals", "Inventory", "Recipes", "Craft plan", "Quests", "Scan")

    def __init__(self, root):
        self.root = root
        root.title("Crafting Tracker for Bee Swarm Simulator")
        root.geometry("1320x860")
        root.minsize(1120, 700)
        root.configure(bg=BG)
        self.setup_fonts()
        self.setup_style()

        self.icons = Icons(root)
        self.tip = Tip(root)
        self.inv, self.chosen, quests, goal, settings = self.load()
        self.quest_counts = quests["counts"]  # repeatable quest giver -> quests completed
        self.quest_ticks = quests["done"]  # set of "giver|questline|quest" ticked off
        self.history = settings.pop("_history", [])  # [{"t": epoch seconds, "inv": {item: count}}], oldest first
        self.quest_giver = "Black Bear"
        self.buy_gumdrops_var = tk.BooleanVar(value=settings.get("buy_gumdrops", False))
        self.rj_price = settings.get("rj_price", RJ_SHOP_CAP)  # what the Royal Jelly Shop charges you now
        self.ticket_price = settings.get("ticket_price", 0)  # honey per ticket at the Ticket Shop, 0 = unknown
        self.goal_var = tk.StringVar(value=goal)
        self.hotkey_var = tk.StringVar(value=settings.get("hotkey", "F8"))
        self.minimize_var = tk.BooleanVar(value=settings.get("minimize", True))
        self.mode_var = tk.StringVar(value=settings.get("mode", "whole"))  # what the scan key does
        self.steps_var = tk.StringVar(value=str(settings.get("steps", 3)))  # wheel notches per screen
        self.save_job = None
        self.events = queue.Queue()
        self.scanning = False
        self.stop_scan = threading.Event()
        self.last_scan = None  # {"pages": [(image path, ocr json)], "detections": [...], "text": str, "note": str}
        self.hotkey_ok = False

        self.recipe_item = "Glue"
        self.recipe_qty = 1
        self.recipe_query = ""
        self.back_stack, self.fwd_stack = [], []
        self.state = None
        self.pages = {}
        self.current = None
        self.inv_rows = {}

        self.build_sidebar()
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        self.build_topbar(main)
        self.content = tk.Frame(main, bg=BG)
        self.content.pack(fill="both", expand=True)

        root.bind_all("<MouseWheel>", self.on_wheel)
        for i, page in enumerate(self.PAGES, 1):
            root.bind_all(f"<Control-Key-{i}>", lambda e, p=page: self.navigate(p))
        root.bind_all("<Control-s>", lambda e: self.save())
        root.bind_all("<Control-k>", lambda e: self.open_jump())
        root.bind_all("<Control-f>", lambda e: self.focus_search())
        root.bind_all("<Alt-Left>", lambda e: self.go_back())
        root.bind_all("<Alt-Right>", lambda e: self.go_forward())
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.hotkey = HotKey(lambda: self.events.put(("hotkey", None)))
        self.apply_hotkey(quiet=True)
        self.refresh_sidebar()
        self.root.after(150, self.poll_events)
        self.navigate("Goals", record=False)

    # ------------------------------------------------------------ setup

    def setup_fonts(self):
        global HEAD_FAMILY
        families = set(tkfont.families(self.root))
        if "Bahnschrift" in families:
            HEAD_FAMILY = "Bahnschrift"

    def setup_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Hive.Vertical.TScrollbar", troughcolor=BG, background=WAX, bordercolor=BG,
                        arrowcolor=FAINT, lightcolor=WAX, darkcolor=WAX, gripcount=0, arrowsize=12)
        style.map("Hive.Vertical.TScrollbar", background=[("active", WAX_HI)])
        style.configure("Hive.TCombobox", fieldbackground=FIELD, background=WAX, foreground=CREAM,
                        arrowcolor=CREAM, bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD,
                        selectbackground=FIELD, selectforeground=CREAM, padding=6)
        style.map("Hive.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", CREAM)])
        self.root.option_add("*TCombobox*Listbox.background", WAX)
        self.root.option_add("*TCombobox*Listbox.foreground", CREAM)
        self.root.option_add("*TCombobox*Listbox.selectBackground", HONEY)
        self.root.option_add("*TCombobox*Listbox.selectForeground", COMB)

    # ------------------------------------------------------------ small builders

    def entry(self, parent, width=14, justify="right", font=None):
        return tk.Entry(parent, width=width, bg=FIELD, fg=CREAM, insertbackground=CREAM, relief="flat", bd=7,
                        font=font or B(11), highlightthickness=2, highlightbackground=LINE,
                        highlightcolor=HONEY, justify=justify, selectbackground=HONEY_DIM, selectforeground=CREAM)

    def icon(self, parent, name, size, bg):
        c = tk.Canvas(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        img = self.icons.get(name, size)
        if img is not None:
            c.create_image(size // 2, size // 2, image=img)
            c.image = img
        else:
            draw_badge(c, size / 2, size / 2, size / 2 - 1, name)
        c.bind("<Button-3>", lambda e: self.picture_menu(e, name))
        return c

    def picture_menu(self, event, name):
        menu = tk.Menu(self.root, tearoff=0, bg=WAX, fg=CREAM, activebackground=HONEY, activeforeground=COMB,
                       font=B(10), bd=0)
        menu.add_command(label=f"Choose a picture for {name}\u2026", command=lambda: self.choose_picture(name))
        menu.tk_popup(event.x_root, event.y_root)

    def label(self, parent, text, font=None, fg=CREAM, bg=BG, **kw):
        return tk.Label(parent, text=text, font=font or B(10), fg=fg, bg=bg, **kw)

    def section(self, parent, title, note=None, bg=BG):
        box = tk.Frame(parent, bg=bg)
        box.pack(fill="x", pady=(34, 12))
        self.label(box, title, H(15), bg=bg).pack(side="left")
        if note:
            self.label(box, note, B(10), MUTED, bg).pack(side="left", padx=(14, 0), pady=(4, 0))
        return box

    def page_title(self, page, title, intro, pad_bottom=8):
        head = tk.Frame(page, bg=BG)
        head.pack(fill="x", padx=44, pady=(18, pad_bottom))
        left = tk.Frame(head, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        self.label(left, title, H(26)).pack(anchor="w")
        self.label(left, intro, B(11), MUTED, justify="left", wraplength=720).pack(anchor="w", pady=(4, 0))
        head.left = left  # a search box goes here, under the intro, so it never covers the text
        return head

    def search_box(self, parent, on_change, hint, bg=BG):
        box = tk.Frame(parent, bg=bg)
        e = self.entry(box, width=24, justify="left", font=B(10))
        e.pack(side="left")
        self.placeholder(e, hint)
        e.bind("<KeyRelease>", lambda ev: on_change(self.entry_text(e).lower()))
        e.bind("<Escape>", lambda ev: (e.delete(0, "end"), on_change("")))
        return box, e

    def placeholder(self, e, hint):
        e.hint = hint

        def show_hint(_=None):
            if not e.get():
                e.insert(0, hint)
                e.configure(fg=FAINT)
                e.showing_hint = True

        def clear_hint(_=None):
            if getattr(e, "showing_hint", False):
                e.delete(0, "end")
                e.configure(fg=CREAM)
                e.showing_hint = False

        e.bind("<FocusIn>", clear_hint, add="+")
        e.bind("<FocusOut>", show_hint, add="+")
        show_hint()

    @staticmethod
    def entry_text(e):
        return "" if getattr(e, "showing_hint", False) else e.get().strip()

    # ------------------------------------------------------------ sidebar

    def build_sidebar(self):
        side = tk.Frame(self.root, bg=COMB, width=250)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        brand = tk.Frame(side, bg=COMB)
        brand.pack(fill="x", padx=24, pady=(26, 30))
        logo = tk.Canvas(brand, width=40, height=44, bg=COMB, highlightthickness=0)
        for dx, dy in ((12, 12), (28, 12), (20, 26)):
            logo.create_polygon(hex_points(dx, dy + 4, 9), fill=HONEY, outline=COMB, width=2)
        logo.pack(side="left")
        names = tk.Frame(brand, bg=COMB)
        names.pack(side="left", padx=12)
        self.label(names, "Crafting Tracker", H(14), bg=COMB).pack(anchor="w")
        self.label(names, "Bee Swarm Simulator", B(9), MUTED, COMB).pack(anchor="w")

        self.nav = {}
        for i, page in enumerate(self.PAGES, 1):
            row = tk.Frame(side, bg=COMB, cursor="hand2", takefocus=1, highlightthickness=2,
                           highlightbackground=COMB, highlightcolor=POLLEN)
            row.pack(fill="x", padx=14, pady=2)
            mark = tk.Canvas(row, width=14, height=16, bg=COMB, highlightthickness=0)
            mark.pack(side="left", padx=(12, 8))
            label = self.label(row, page, B(11), CREAM, COMB, anchor="w")
            label.pack(side="left", fill="x", expand=True, pady=10)
            hint = self.label(row, f"Ctrl {i}", B(8), FAINT, COMB)
            hint.pack(side="right", padx=12)
            self.nav[page] = (row, mark, label, hint)
            for w in (row, mark, label, hint):
                w.bind("<Button-1>", lambda e, p=page: self.navigate(p))
            row.bind("<Return>", lambda e, p=page: self.navigate(p))
            row.bind("<Enter>", lambda e, p=page: self.nav_paint(p, hover=True))
            row.bind("<Leave>", lambda e, p=page: self.nav_paint(p))

        self.label(side, "Progress", H(11), MUTED, COMB).pack(anchor="w", padx=28, pady=(30, 6))
        self.side_box = tk.Frame(side, bg=COMB)
        self.side_box.pack(fill="x")
        self.side_goals = {}

        bottom = tk.Frame(side, bg=COMB)
        bottom.pack(side="bottom", fill="x", padx=24, pady=22)
        self.status = self.label(bottom, "", B(9), MUTED, COMB, anchor="w", justify="left", wraplength=200)
        self.status.pack(fill="x", side="bottom", pady=(10, 0))
        Btn(bottom, "Save now", self.save, "secondary", COMB).pack(fill="x", side="bottom")
        self.hotkey_note = self.label(bottom, "", B(9), FAINT, COMB, anchor="w", justify="left", wraplength=200)
        self.hotkey_note.pack(fill="x", side="bottom", pady=(0, 12))
        self.refresh_sidebar()

    def nav_paint(self, page, hover=False):
        row, mark, label, hint = self.nav[page]
        on = page == self.current
        bg = WAX if on else (WAX_HI if hover else COMB)
        for w in (row, mark, label, hint):
            w.configure(bg=bg)
        row.configure(highlightbackground=bg)
        mark.delete("all")
        if on:
            mark.create_polygon(hex_points(7, 8, 6), fill=HONEY, outline="")
        label.configure(font=B(11, "bold") if on else B(11), fg=CREAM if on else MUTED if not hover else CREAM)

    def quests_done(self):
        """Quest counts per giver, used for goals that need 250 quests."""
        return self.quest_counts

    def plan_targets(self):
        """Goals the craft plan covers: one chosen goal, or all of them."""
        goal = self.goal_var.get()
        return [goal] if goal in self.chosen else list(self.chosen)

    def rebuild_side_goals(self):
        for w in self.side_box.winfo_children():
            w.destroy()
        self.side_goals = {}
        if not self.chosen:
            note = self.label(self.side_box, "No goals chosen yet. Pick some on the Goals page.", B(9), FAINT, COMB,
                              justify="left", wraplength=190, cursor="hand2")
            note.pack(anchor="w", padx=28)
            note.bind("<Button-1>", lambda e: self.navigate("Goals"))
        compact = len(self.chosen) > 4  # keep eight goals on screen without scrolling
        for name in self.chosen:
            box = tk.Frame(self.side_box, bg=COMB, cursor="hand2")
            box.pack(fill="x", padx=28, pady=(2, 6 if compact else 12))
            top = tk.Frame(box, bg=COMB)
            top.pack(fill="x")
            self.label(top, name, B(9 if compact else 10), CREAM, COMB).pack(side="left")
            pct = self.label(top, "", H(9 if compact else 10), HONEY, COMB)
            pct.pack(side="right")
            comb = tk.Canvas(box, height=16 if compact else 24, width=190, bg=COMB, highlightthickness=0)
            comb.pack(fill="x", pady=(4, 0))
            self.side_goals[name] = (pct, comb, 8 if compact else 11)
            for w in walk(box):
                w.bind("<Button-1>", lambda e: self.navigate("Goals"))

    def refresh_sidebar(self):
        if getattr(self, "_side_for", None) != self.chosen:
            self._side_for = list(self.chosen)
            self.rebuild_side_goals()
        for name, (pct, comb, r) in self.side_goals.items():
            frac, met, total = goal_status(self.inv, name, self.quests_done())
            pct.configure(text=f"{frac:.0%}", fg=LEAF if met == total else HONEY)
            comb.delete("all")
            fracs = goal_parts(self.inv, name, self.quests_done())
            step = math.sqrt(3) * r
            for k, f in enumerate(fracs):
                cx, cy = r + k * step, r + 1
                pts = hex_points(cx, cy, r - 1)
                comb.create_polygon(pts, fill=WAX, outline=LINE)
                if f > 0:
                    clip = clip_below(pts, cy + (r - 1) - f * 2 * (r - 1))
                    if len(clip) >= 6:
                        comb.create_polygon(clip, fill=HONEY if f < 1 else LEAF, outline="")
        self.hotkey_note.configure(text=f"Press {self.hotkey_var.get()} in the game to scan your inventory."
                                   if self.hotkey_ok else "Scan key is off. Choose one on the Scan page.")

    def set_status(self, text):
        self.status.configure(text=text)

    # ------------------------------------------------------------ top bar: history, breadcrumb, jump

    def build_topbar(self, parent):
        bar = tk.Frame(parent, bg=BG)
        bar.pack(fill="x", padx=36, pady=(16, 0))
        self.back_btn = Btn(bar, "\u2190", self.go_back, "secondary", BG, H(12), padx=12, pady=4)
        self.back_btn.pack(side="left")
        self.fwd_btn = Btn(bar, "\u2192", self.go_forward, "secondary", BG, H(12), padx=12, pady=4)
        self.fwd_btn.pack(side="left", padx=(6, 16))
        self.crumbs = tk.Frame(bar, bg=BG)
        self.crumbs.pack(side="left")
        jump = tk.Frame(bar, bg=BG)
        jump.pack(side="right")
        self.jump = self.entry(jump, width=30, justify="left", font=B(10))
        self.jump.pack(side="left")
        self.placeholder(self.jump, "Jump to an item or page   Ctrl+K")
        self.jump.bind("<KeyRelease>", self.on_jump_key)
        self.jump.bind("<FocusOut>", lambda e: self.root.after(150, self.hide_jump), add="+")
        self.jump_list = tk.Listbox(self.root, bg=WAX, fg=CREAM, selectbackground=HONEY, selectforeground=COMB,
                                    font=B(10), relief="flat", highlightthickness=1, highlightbackground=EDGE,
                                    activestyle="none", height=9, bd=6)
        self.jump_list.bind("<Return>", lambda e: self.choose_jump())
        self.jump_list.bind("<Double-Button-1>", lambda e: self.choose_jump())
        self.jump_list.bind("<ButtonRelease-1>", lambda e: self.choose_jump())
        self.jump_list.bind("<Escape>", lambda e: self.hide_jump())
        self.jump_choices = []

    def update_topbar(self):
        page, item = self.state
        for w in self.crumbs.winfo_children():
            w.destroy()
        parts = [page] + ([item] if item and page in ("Recipes", "Inventory", "Quests") else [])
        for k, part in enumerate(parts):
            last = k == len(parts) - 1
            if k:
                self.label(self.crumbs, "/", B(10), FAINT).pack(side="left", padx=8)
            if last:
                self.label(self.crumbs, part, B(10, "bold"), CREAM).pack(side="left")
            else:
                Btn(self.crumbs, part, lambda p=part: self.navigate(p), "quiet", BG).pack(side="left")
        self.back_btn.configure(fg=CREAM if self.back_stack else FAINT)
        self.fwd_btn.configure(fg=CREAM if self.fwd_stack else FAINT)

    def open_jump(self):
        self.jump.focus_set()
        self.jump.select_range(0, "end")

    def on_jump_key(self, event):
        if event.keysym in ("Down", "Tab") and self.jump_choices:
            self.jump_list.focus_set()
            self.jump_list.selection_clear(0, "end")
            self.jump_list.selection_set(0)
            self.jump_list.activate(0)
            return
        if event.keysym == "Escape":
            self.hide_jump()
            self.root.focus_set()
            return
        if event.keysym == "Return" and self.jump_choices:
            self.jump_list.selection_clear(0, "end")
            self.jump_list.selection_set(0)
            self.choose_jump()
            return
        text = self.entry_text(self.jump).lower()
        if not text:
            self.hide_jump()
            return
        choices = [(p, "page") for p in self.PAGES if text in p.lower()]
        choices += [(g, "goal") for g in TARGETS if text in g.lower()]
        choices += [(g, "quests") for g in list(QUESTLINES) + list(COUNTERS) if text in g.lower()]
        choices += [(i, "recipe" if i in RECIPES else "item") for i in ITEMS if text in i.lower()]
        choices.sort(key=lambda c: (not c[0].lower().startswith(text), c[0]))
        self.jump_choices = choices[:9]
        self.jump_list.delete(0, "end")
        for name, kind in self.jump_choices:
            self.jump_list.insert("end", f"  {name}      {kind}")
        if not self.jump_choices:
            self.hide_jump()
            return
        self.root.update_idletasks()
        x = self.jump.winfo_rootx() - self.root.winfo_rootx()
        y = self.jump.winfo_rooty() - self.root.winfo_rooty() + self.jump.winfo_height() + 4
        self.jump_list.configure(height=len(self.jump_choices))
        self.jump_list.place(x=x, y=y, width=self.jump.winfo_width())
        self.jump_list.lift()

    def hide_jump(self):
        if self.root.focus_get() is self.jump_list:
            return
        self.jump_list.place_forget()

    def choose_jump(self):
        sel = self.jump_list.curselection()
        if not sel:
            return
        name, kind = self.jump_choices[sel[0]]
        self.jump_list.place_forget()
        self.jump.delete(0, "end")
        self.root.focus_set()
        self.jump.event_generate("<FocusOut>")
        if kind == "page":
            self.navigate(name)
        elif kind == "goal":
            self.navigate("Goals")
        elif kind == "quests":
            self.navigate("Quests", name)
        else:
            self.open_item(name)

    # ------------------------------------------------------------ navigation

    def navigate(self, page, item=None, record=True):
        new = (page, item)
        if record and self.state and self.state != new:
            self.back_stack.append(self.state)
            self.fwd_stack.clear()
        self.apply_state(new)

    def go_back(self):
        if self.back_stack:
            self.fwd_stack.append(self.state)
            self.apply_state(self.back_stack.pop())

    def go_forward(self):
        if self.fwd_stack:
            self.back_stack.append(self.state)
            self.apply_state(self.fwd_stack.pop())

    def apply_state(self, state):
        page, item = state
        self.state = state
        if page == "Recipes" and item:
            if item != self.recipe_item:
                self.recipe_qty = 1
            self.recipe_item = item
        if page == "Quests" and (item in QUESTLINES or item in COUNTERS):
            self.quest_giver = item
        if page == "Recipes" and self.current == "Recipes":
            self.render_recipe_list()
            self.render_recipe_detail()
        elif page == "Quests" and self.current == "Quests":
            self.render_quest_list()
            self.render_quest_detail()
        else:
            self.show(page)
        if page == "Inventory" and item:
            self.highlight_row(item)
        self.update_topbar()

    def show(self, page):
        self.tip.hide()
        if self.current and self.current in self.pages:
            self.pages[self.current].pack_forget()
            if self.current != "Inventory":
                self.pages.pop(self.current).destroy()
        self.current = page
        for name in self.nav:
            self.nav_paint(name)
        if page not in self.pages:
            frame = tk.Frame(self.content, bg=BG)
            self.pages[page] = frame
            {"Goals": self.build_goals, "Inventory": self.build_inventory, "Recipes": self.build_recipes,
             "Craft plan": self.build_plan, "Quests": self.build_quests, "Scan": self.build_scan}[page](frame)
        self.pages[page].pack(fill="both", expand=True)

    def refresh_page(self):
        """Rebuild the visible page (Inventory keeps its boxes and updates their notes)."""
        if self.current == "Inventory":
            for item in self.inv_rows:
                self.update_row(item)
            return
        page = self.current
        self.pages.pop(page).destroy()
        self.current = None
        self.show(page)

    def rebuild_all(self):
        for page in list(self.pages):
            if page != self.current:
                self.pages.pop(page).destroy()
        page = self.current
        if page in self.pages:
            self.pages.pop(page).destroy()
        self.current = None
        self.show(page)
        self.update_topbar()

    def on_wheel(self, event):
        w = self.root.winfo_containing(event.x_root, event.y_root)
        while w is not None:
            if isinstance(w, ScrollFrame):
                w.scroll(event)
                return
            if isinstance(w, tk.Listbox):
                return
            w = w.master

    def focus_search(self):
        e = getattr(self, f"search_{self.current.replace(' ', '_')}", None)
        if e is not None and e.winfo_exists():
            e.focus_set()
            e.select_range(0, "end")
        else:
            self.open_jump()

    def open_item(self, item):
        if item in RECIPES:
            self.navigate("Recipes", item)
        else:
            self.navigate("Inventory", item)

    # ------------------------------------------------------------ goals page

    def build_goals(self, page):
        self.page_title(page, "Goals", "Pick the items you're going for. Each cell below is one thing a goal asks for "
                                       "and fills with honey as you collect it. Click a cell to see its recipe or "
                                       "change how many you have.")
        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))
        self.goal_picker(wrap)
        if not self.chosen:
            self.label(wrap, "No goals chosen. Pick one or more items above to see what they need.",
                       B(11), MUTED).pack(anchor="w", pady=(30, 0))
            return
        for name in self.chosen:
            self.goal_block(wrap, name)
        self.next_block(wrap)

    def goal_picker(self, parent):
        n = len(self.chosen)
        self.section(parent, "What are you going for?",
                     f"{n} of {len(TARGETS)} chosen" if n else "Click items to choose them")
        grid = tk.Frame(parent, bg=BG)
        grid.pack(fill="x")
        for c in range(4):
            grid.columnconfigure(c, weight=1, uniform="pick")
        for k, name in enumerate(TARGETS):
            on = name in self.chosen
            ring = tk.Frame(grid, bg=HONEY if on else BG, padx=2, pady=2)
            ring.keep_bg = True
            ring.grid(row=k // 4, column=k % 4, sticky="nsew", padx=(0, 12), pady=(0, 12))
            base = WAX if on else BG
            card = tk.Frame(ring, bg=base, padx=12, pady=10, highlightthickness=1,
                            highlightbackground=base if on else EDGE)
            card.pack(fill="both", expand=True)
            self.icon(card, name, 40, base).pack(side="left")
            txt = tk.Frame(card, bg=base)
            txt.pack(side="left", padx=(12, 0), fill="x", expand=True)
            self.label(txt, name, B(10, "bold"), CREAM, base, anchor="w").pack(anchor="w")
            frac, met, total = goal_status(self.inv, name, self.quests_done())
            sub = f"{short_honey(TARGETS[name]['Honey'])} honey, {frac:.0%} there"
            self.label(txt, sub, B(9), MUTED, base, anchor="w").pack(anchor="w")
            mark = tk.Canvas(card, width=22, height=24, bg=base, highlightthickness=0)
            mark.pack(side="right")
            mark.create_polygon(hex_points(11, 12, 10), fill=HONEY if on else "", outline=HONEY if on else LINE,
                                width=2)
            if on:
                mark.create_text(11, 12, text="\u2713", fill=COMB, font=B(9, "bold"))
            clickable(card, lambda g=name: self.toggle_goal(g), base, WAX_HI)

    def toggle_goal(self, name):
        if name in self.chosen:
            self.chosen.remove(name)
        else:
            self.chosen.append(name)
            self.chosen.sort(key=list(TARGETS).index)
        if self.goal_var.get() not in self.chosen:
            self.goal_var.set(ALL_GOALS)
        self.save()
        self.set_status(f"{'Added' if name in self.chosen else 'Removed'} {name} "
                        f"{'to' if name in self.chosen else 'from'} your goals.")
        self.refresh_sidebar()
        self.root.after(10, self.rebuild_all)

    def goal_block(self, parent, name):
        giver = QUESTS.get(name, ("", ""))[0]
        quests = self.quest_counts.get(giver, 0) if giver else 0
        done = quests >= QUESTS_NEEDED
        frac, met, total = goal_status(self.inv, name, self.quests_done())
        ready = met == total
        block = tk.Frame(parent, bg=BG)
        block.pack(fill="x", pady=(26, 8))
        head = tk.Frame(block, bg=BG)
        head.pack(fill="x")
        self.icon(head, name, 80, BG).pack(side="left")
        titles = tk.Frame(head, bg=BG)
        titles.pack(side="left", padx=18)
        self.label(titles, name, H(22)).pack(anchor="w")
        status = "Ready to craft" if ready else f"{met} of {total} requirements met"
        self.label(titles, status, B(11, "bold" if ready else "normal"), LEAF if ready else MUTED).pack(anchor="w")
        self.label(head, f"{frac:.0%}", H(36), LEAF if ready else HONEY).pack(side="right", padx=(0, 6))

        self.goal_comb(block, name).pack(anchor="w", pady=(18, 4))

        short = [(i, a - self.inv.get(i, 0)) for i, a in TARGETS[name].items() if self.inv.get(i, 0) < a]
        line = tk.Frame(block, bg=BG)
        line.pack(fill="x", pady=(6, 0))
        left = QUESTS_NEEDED - quests
        if short:
            text = "Still needed: " + ", ".join(f"{fmt(i, n)} {i}" for i, n in short)
            if giver and not done:
                text += f", and {left} more {giver} quests"
            self.label(line, text, B(10), BERRY, justify="left", wraplength=820).pack(side="left")
        elif giver and not done:
            self.label(line, f"Only {left} more {giver} quests are left.", B(10), BERRY).pack(side="left")
        eta, color = self.eta_text([name])
        if eta:
            self.label(block, eta, B(10), color, justify="left", wraplength=820).pack(anchor="w", pady=(6, 0))
        if giver:
            qrow = tk.Frame(block, bg=BG)
            qrow.pack(anchor="w", pady=(10, 0))
            self.label(qrow, f"{giver} quests: {quests:,} of {QUESTS_NEEDED}", B(10, "bold"),
                       LEAF if done else CREAM).pack(side="left")
            Btn(qrow, "Update on the Quests page", lambda g=giver: self.navigate("Quests", g), "quiet",
                BG).pack(side="left", padx=(14, 0))
        tk.Frame(parent, bg=EDGE, height=1).pack(fill="x", pady=(26, 0))

    def goal_comb(self, parent, name, r=46):
        """The honeycomb: one hexagon per requirement, filled with honey by progress."""
        reqs = list(TARGETS[name].items())
        if name in QUESTS:
            reqs.append((QUESTS[name][1], QUESTS_NEEDED))
        step = math.sqrt(3) * r
        top = 4
        width = int(step * len(reqs) + 8)
        height = int(2 * r + top + 62)
        c = tk.Canvas(parent, width=width, height=height, bg=BG, highlightthickness=0, takefocus=1)
        c.images = []
        c.focus_index = 0
        cells = []
        for k, (item, amount) in enumerate(reqs):
            cx, cy = 4 + step / 2 + k * step, top + r
            if item in QUEST_CELLS:
                giver = QUESTS[name][0]
                have = self.quest_counts.get(giver, 0)
                count = f"{min(have, amount)} / {amount}"
                tip = f"{giver} quests: {have:,} of {amount}.\nClick to update them on the Quests page."
            else:
                have = self.inv.get(item, 0)
                count = f"{fmt(item, have)} / {fmt(item, amount)}"
                tip = f"{item}: {fmt(item, have)} of {fmt(item, amount)}."
                tip += " Enough." if have >= amount else f" Need {fmt(item, amount - have)} more."
                tip += "\nClick to open its recipe." if item in RECIPES else "\nClick to change how many you have."
            frac = min(have / amount, 1.0)
            tag = f"cell{k}"
            pts = hex_points(cx, cy, r - 3)
            c.create_polygon(pts, fill=WAX, outline="", tags=tag)
            if frac > 0:
                clip = clip_below(pts, cy + (r - 3) - frac * 2 * (r - 3))
                if len(clip) >= 6:
                    c.create_polygon(clip, fill=HONEY_DIM if frac < 1 else "#6a5114", outline="", tags=tag)
                    level = clip[1::2]
                    if frac < 1:
                        y = min(level)
                        xs = [clip[i] for i in range(0, len(clip), 2) if abs(clip[i + 1] - y) < 0.5]
                        if len(xs) >= 2:
                            c.create_line(min(xs), y, max(xs), y, fill=HONEY, width=3, tags=tag)
            c.create_polygon(pts, fill="", outline=HONEY if frac >= 1 else LINE, width=3, tags=tag)
            if item in QUEST_CELLS:
                c.create_text(cx, cy - 6, text="250", fill=CREAM, font=H(15), tags=tag)
                c.create_text(cx, cy + 14, text="quests", fill=MUTED, font=B(8), tags=tag)
            else:
                img = self.icons.get(item, 40)
                if img is not None:
                    c.create_image(cx, cy, image=img, tags=tag)
                    c.images.append(img)
                else:
                    draw_badge(c, cx, cy, 18, item, tags=(tag,))
            if frac >= 1:
                c.create_text(cx + r * 0.52, cy - r * 0.56, text="\u2713", fill=LEAF, font=B(12, "bold"), tags=tag)
            c.create_text(cx, top + 2 * r + 10, text=count, fill=CREAM if frac >= 1 else BERRY,
                          font=H(10), anchor="n", tags=tag)
            c.create_text(cx, top + 2 * r + 28, text=item, fill=MUTED, font=B(9), anchor="n",
                          width=step - 8, justify="center", tags=tag)
            target = ((lambda: self.navigate("Quests", QUESTS[name][0])) if item in QUEST_CELLS
                      else (lambda i=item: self.open_item(i)))
            cells.append((pts, target))
            c.tag_bind(tag, "<Enter>", lambda e, t=tip: (c.configure(cursor="hand2"), self.tip.show(t)))
            c.tag_bind(tag, "<Leave>", lambda e: (c.configure(cursor=""), self.tip.hide()))
            c.tag_bind(tag, "<Button-1>", lambda e, t=target: (self.tip.hide(), self.root.after_idle(t)))

        def draw_focus():
            c.delete("focus")
            if self.root.focus_get() is c:
                c.create_polygon(cells[c.focus_index][0], fill="", outline=POLLEN, width=3, tags="focus")

        def move(d):
            c.focus_index = (c.focus_index + d) % len(cells)
            draw_focus()

        c.bind("<FocusIn>", lambda e: draw_focus())
        c.bind("<FocusOut>", lambda e: c.delete("focus"))
        c.bind("<Left>", lambda e: move(-1))
        c.bind("<Right>", lambda e: move(1))
        c.bind("<Return>", lambda e: self.root.after_idle(cells[c.focus_index][1]))
        return c

    def plan_label(self):
        names = self.plan_targets()
        return names[0] if len(names) == 1 else f"all {len(names)} goals"

    def next_block(self, parent):
        crafts, short = plan(self.inv, self.plan_targets(), self.plan_buys())
        steps = craft_order(crafts)
        self.section(parent, "Next in the Blender", f"For {self.plan_label()}")
        body = tk.Frame(parent, bg=BG)
        body.pack(fill="x")
        if not steps:
            self.label(body, "Nothing to blend. You already own every crafted material.", B(11, "bold"), LEAF).pack(anchor="w")
        for col, (item, n) in enumerate(steps[:5]):
            chip = tk.Frame(body, bg=WAX, padx=14, pady=12)
            chip.grid(row=0, column=col, padx=(0, 12), sticky="w")
            self.icon(chip, item, 40, WAX).pack(side="left")
            txt = tk.Frame(chip, bg=WAX)
            txt.pack(side="left", padx=(12, 4))
            self.label(txt, f"{n:,}", H(14), HONEY, WAX).pack(anchor="w")
            self.label(txt, item, B(9), CREAM, WAX).pack(anchor="w")
            clickable(chip, lambda i=item: self.navigate("Recipes", i), WAX, WAX_HI)
        foot = tk.Frame(parent, bg=BG)
        foot.pack(fill="x", pady=(18, 0))
        if short:
            self.label(foot, f"{len(steps)} items to blend and {len(short)} raw materials still to collect.",
                       B(10), MUTED).pack(side="left")
        Btn(foot, "Open the craft plan", lambda: self.navigate("Craft plan"), "secondary", BG).pack(side="right")

    def on_quest(self):
        """Quest counts or ticks changed: save and redraw what depends on them."""
        self.schedule_save()
        self.refresh_sidebar()
        self.root.after(10, self.refresh_page)

    # ------------------------------------------------------------ inventory page

    def build_inventory(self, page):
        head = self.page_title(page, "Inventory", "Type how many of each item you have. Shorthand like 2.38T works, "
                                                  "and changes save on their own. The Scan page can fill these in from a screenshot.")
        box, self.search_Inventory = self.search_box(head.left, self.inv_filter, "Filter items   Ctrl+F")
        box.pack(anchor="w", pady=(12, 0))
        self.inv_scroll = sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))
        self.inv_sections = []
        self.inv_rows = {}
        goal_items, tree_items, other_items = item_groups(self.chosen)
        groups = [
            ("Goal materials", "What your chosen goals ask for", goal_items),
            ("Ingredients", "Used somewhere in those recipes", tree_items),
            ("Other items", "Not needed for your goals" if self.chosen else "Choose goals to sort these",
             other_items),
        ]
        for title, note, items in groups:
            head = tk.Frame(wrap, bg=BG)
            self.label(head, title, H(15)).pack(side="left")
            self.label(head, note, B(10), MUTED).pack(side="left", padx=(14, 0), pady=(4, 0))
            grid = tk.Frame(wrap, bg=BG)
            grid.columnconfigure(0, weight=1, uniform="inv")
            grid.columnconfigure(1, weight=1, uniform="inv")
            rows = [(item, self.inv_row(grid, item)) for item in items]
            self.inv_sections.append((head, grid, rows))
        self.inv_filter("")

    def inv_row(self, parent, item):
        row = tk.Frame(parent, bg=BG, highlightthickness=0)
        inner = tk.Frame(row, bg=BG, padx=8, pady=12)
        inner.pack(fill="x")
        e = self.entry(inner, width=15)
        e.pack(side="right")
        self.icon(inner, item, 40, BG).pack(side="left")
        txt = tk.Frame(inner, bg=BG)
        txt.pack(side="left", fill="x", expand=True, padx=14)
        name = self.label(txt, item, B(11, "bold"), CREAM, anchor="w")
        name.pack(anchor="w")
        note = self.label(txt, "", B(9), MUTED, anchor="w")
        note.pack(anchor="w", pady=(2, 0))
        if item in RECIPES:
            name.configure(cursor="hand2")
            name.bind("<Button-1>", lambda ev: self.navigate("Recipes", item))
            name.bind("<Enter>", lambda ev: name.configure(fg=POLLEN, font=B(11, "bold underline")))
            name.bind("<Leave>", lambda ev: name.configure(fg=CREAM, font=B(11, "bold")))
        tk.Frame(row, bg=EDGE, height=1).pack(fill="x")
        e.insert(0, f"{self.inv.get(item, 0):,}")
        e.bind("<KeyRelease>", lambda ev: self.on_entry(item, e))
        e.bind("<FocusOut>", lambda ev: self.reformat(item, e))
        e.bind("<Return>", lambda ev: self.reformat(item, e))
        self.inv_rows[item] = (row, inner, e, note)
        self.update_row(item)
        return row

    def update_row(self, item):
        _row, _inner, e, note = self.inv_rows[item]
        text, tone = item_note(self.inv, item, self.chosen)
        note.configure(text=text, fg=TONE[tone])

    def set_row_value(self, item):
        _row, _inner, e, _note = self.inv_rows[item]
        e.delete(0, "end")
        e.insert(0, f"{self.inv.get(item, 0):,}")
        self.update_row(item)

    def inv_filter(self, text):
        for head, grid, rows in self.inv_sections:
            head.pack_forget()
            grid.pack_forget()
            shown = [(i, r) for i, r in rows if text in i.lower()]
            for _i, r in rows:
                r.grid_forget()
            if not shown:
                continue
            head.pack(fill="x", pady=(30, 6))
            grid.pack(fill="x")
            for n, (_i, r) in enumerate(shown):
                r.grid(row=n // 2, column=n % 2, sticky="nsew", padx=(0, 36) if n % 2 == 0 else (0, 0))

    def highlight_row(self, item):
        if item not in self.inv_rows:
            return
        if self.entry_text(self.search_Inventory):
            self.search_Inventory.delete(0, "end")
            self.search_Inventory.event_generate("<FocusOut>")
            self.inv_filter("")
        row, inner, e, _note = self.inv_rows[item]
        self.inv_scroll.scroll_to(row)
        e.focus_set()
        e.select_range(0, "end")
        set_bg(inner, HONEY_DIM)
        self.root.after(1200, lambda: inner.winfo_exists() and set_bg(inner, BG))

    def on_entry(self, item, entry):
        try:
            value = parse_number(entry.get())
        except ValueError:
            entry.configure(highlightbackground=BERRY, highlightcolor=BERRY)
            self.set_status(f"{item}: \u201c{entry.get()}\u201d isn't a number. Use digits, or shorthand like 25M.")
            return
        entry.configure(highlightbackground=LINE, highlightcolor=HONEY)
        if self.inv.get(item) != value:
            self.inv[item] = value
            self.update_row(item)
            self.refresh_sidebar()
            self.schedule_save()

    def reformat(self, item, entry):
        try:
            value = parse_number(entry.get())
        except ValueError:
            return
        entry.delete(0, "end")
        entry.insert(0, f"{value:,}")

    # ------------------------------------------------------------ recipes page

    def build_recipes(self, page):
        head = self.page_title(page, "Recipes", f"All {len(RECIPES)} Blender recipes. Click an ingredient to open its "
                                                "recipe; the arrows at the top take you back.")
        box, self.search_Recipes = self.search_box(head.left, self.recipe_filter, "Filter recipes   Ctrl+F")
        box.pack(anchor="w", pady=(12, 0))
        body = tk.Frame(page, bg=BG)
        body.pack(fill="both", expand=True, padx=(44, 0), pady=(12, 0))
        left = tk.Frame(body, bg=COMB, width=290)
        left.pack(side="left", fill="y", pady=(0, 28))
        left.pack_propagate(False)
        self.recipe_list = ScrollFrame(left, bg=COMB)
        self.recipe_list.pack(fill="both", expand=True, pady=10)
        self.recipe_detail = ScrollFrame(body)
        self.recipe_detail.pack(side="left", fill="both", expand=True, padx=(36, 0))
        self.render_recipe_list()
        self.render_recipe_detail()

    def recipe_filter(self, text):
        self.recipe_query = text
        self.render_recipe_list()

    def render_recipe_list(self):
        inner = self.recipe_list.inner
        for w in inner.winfo_children():
            w.destroy()
        for item in RECIPES:
            if self.recipe_query and self.recipe_query not in item.lower():
                continue
            on = item == self.recipe_item
            bg = WAX if on else COMB
            row = tk.Frame(inner, bg=bg, padx=14, pady=8)
            row.pack(fill="x", padx=10, pady=1)
            self.icon(row, item, 40, bg).pack(side="left")
            txt = tk.Frame(row, bg=bg)
            txt.pack(side="left", padx=12, fill="x", expand=True)
            self.label(txt, item, B(10, "bold"), HONEY if on else CREAM, bg, anchor="w").pack(anchor="w")
            self.label(txt, f"You have {self.inv.get(item, 0):,}", B(9), MUTED, bg, anchor="w").pack(anchor="w")
            if not on:
                clickable(row, lambda i=item: self.navigate("Recipes", i), COMB, WAX_HI)

    def render_recipe_detail(self):
        inner = self.recipe_detail.inner
        for w in inner.winfo_children():
            w.destroy()
        self.recipe_detail.yview_moveto(0)
        item = self.recipe_item
        wrap = tk.Frame(inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=(0, 44), pady=(0, 40))

        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        self.icon(head, item, 80, BG).pack(side="left")
        t = tk.Frame(head, bg=BG)
        t.pack(side="left", padx=20, fill="x", expand=True)
        self.label(t, item, H(26)).pack(anchor="w")
        self.label(t, f"Made in the Blender, {CRAFT_MINUTES} minutes each", B(10), MUTED).pack(anchor="w")
        goals = [g for g in self.chosen if item in TARGETS[g]]
        if goals:
            tags = tk.Frame(t, bg=BG)
            tags.pack(anchor="w", pady=(8, 0))
            for g in goals:
                self.label(tags, f"{g} needs {TARGETS[g][item]:,}", B(9, "bold"), HONEY, padx=10, pady=3,
                           bg=HONEY_DIM).pack(side="left", padx=(0, 8))
        stock = tk.Frame(head, bg=BG)
        stock.pack(side="right")
        self.label(stock, f"{self.inv.get(item, 0):,}", H(30)).pack(anchor="e")
        self.label(stock, "in your inventory", B(9), MUTED).pack(anchor="e")

        qrow = tk.Frame(wrap, bg=BG)
        qrow.pack(fill="x", pady=(30, 0))
        self.label(qrow, "How many to make", B(11, "bold")).pack(side="left")
        self.qty_var = tk.StringVar(value=str(self.recipe_qty))
        spin = tk.Spinbox(qrow, from_=1, to=1_000_000, textvariable=self.qty_var, width=9, font=B(11),
                          bg=FIELD, fg=CREAM, insertbackground=CREAM, relief="flat", bd=6, buttonbackground=WAX,
                          highlightthickness=2, highlightbackground=LINE, highlightcolor=HONEY,
                          command=self.on_qty, justify="right")
        spin.pack(side="left", padx=14)
        spin.bind("<KeyRelease>", lambda e: self.on_qty())
        can = max_craftable(self.inv, item)
        if can > 0:
            Btn(qrow, f"As many as I can ({can:,})", lambda: self.set_qty(can), "secondary", BG, B(9, "bold"),
                padx=12, pady=6).pack(side="left")
        for g in goals:
            short = TARGETS[g][item] - self.inv.get(item, 0)
            if short > 0:
                Btn(qrow, f"What {g} still needs ({short:,})", lambda s=short: self.set_qty(s), "secondary", BG,
                    B(9, "bold"), padx=12, pady=6).pack(side="left", padx=(8, 0))

        self.ing_box = tk.Frame(wrap, bg=BG)
        self.ing_box.pack(fill="x")
        self.break_box = tk.Frame(wrap, bg=BG)
        self.break_box.pack(fill="x")
        self.render_ingredients()

        used = USED_IN.get(item, [])
        self.section(wrap, "Used in")
        chips = tk.Frame(wrap, bg=BG)
        chips.pack(fill="x")
        entries = [(r, f"{RECIPES[r][item]} per craft", lambda r=r: self.navigate("Recipes", r)) for r in used]
        entries += [(g, f"needs {TARGETS[g][item]:,}", lambda: self.navigate("Goals")) for g in goals]
        if not entries:
            self.label(chips, "No other recipe uses it.", B(10), MUTED).pack(anchor="w")
        for n, (name, sub, cmd) in enumerate(entries):
            chip = tk.Frame(chips, bg=WAX, padx=12, pady=8)
            chip.grid(row=n // 4, column=n % 4, padx=(0, 12), pady=(0, 12), sticky="w")
            self.icon(chip, name, 24, WAX).pack(side="left")
            txt = tk.Frame(chip, bg=WAX)
            txt.pack(side="left", padx=10)
            self.label(txt, name, B(9, "bold"), CREAM, WAX).pack(anchor="w")
            self.label(txt, sub, B(8), MUTED, WAX).pack(anchor="w")
            clickable(chip, cmd, WAX, WAX_HI)

    def set_qty(self, n):
        self.qty_var.set(str(n))
        self.on_qty()

    def on_qty(self):
        try:
            q = int(self.qty_var.get().replace(",", ""))
        except ValueError:
            return
        if q < 1 or q == self.recipe_qty:
            return
        self.recipe_qty = q
        self.render_ingredients()

    def render_ingredients(self):
        item, qty = self.recipe_item, self.recipe_qty
        box = self.ing_box
        for w in box.winfo_children():
            w.destroy()
        self.section(box, "Ingredients", f"For {qty:,} {item}")
        table = tk.Frame(box, bg=BG)
        table.pack(fill="x")
        table.columnconfigure(1, weight=1)
        heads = ["", "", "Each", "Needed", "You have", ""]
        for c, text in enumerate(heads):
            self.label(table, text, B(9), FAINT).grid(row=0, column=c, sticky="w" if c < 2 else "e",
                                                       padx=(0 if c == 0 else 18, 0), pady=(0, 6))
        r = 1
        for ing, per in RECIPES[item].items():
            tk.Frame(table, bg=EDGE, height=1).grid(row=r, column=0, columnspan=6, sticky="ew")
            r += 1
            need, have = per * qty, self.inv.get(ing, 0)
            ok = have >= need
            ic = self.icon(table, ing, 40, BG)
            ic.grid(row=r, column=0, pady=10)
            link = ing in RECIPES
            name = self.label(table, ing, B(11, "bold"), POLLEN if link else CREAM, anchor="w")
            name.grid(row=r, column=1, sticky="w", padx=18)
            self.label(table, f"{per:,}", B(10), MUTED).grid(row=r, column=2, sticky="e", padx=(18, 0))
            self.label(table, f"{need:,}", H(12), CREAM).grid(row=r, column=3, sticky="e", padx=(18, 0))
            self.label(table, f"{have:,}", B(10), MUTED).grid(row=r, column=4, sticky="e", padx=(18, 0))
            self.label(table, "Enough" if ok else f"Short {need - have:,}", B(10, "bold"), LEAF if ok else BERRY,
                       width=14, anchor="e").grid(row=r, column=5, sticky="e", padx=(18, 0))
            for w in (ic, name):
                w.configure(cursor="hand2")
                w.bind("<Button-1>", lambda e, i=ing: self.open_item(i))
            name.configure(takefocus=1, highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN)
            name.bind("<Return>", lambda e, i=ing: self.root.after_idle(lambda: self.open_item(i)))
            if link:
                name.bind("<Enter>", lambda e, w=name: w.configure(font=B(11, "bold underline")))
                name.bind("<Leave>", lambda e, w=name: w.configure(font=B(11, "bold")))
            r += 1
        self.render_breakdown()

    def render_breakdown(self):
        item, qty = self.recipe_item, self.recipe_qty
        box = self.break_box
        for w in box.winfo_children():
            w.destroy()
        crafts, short = plan_item(self.inv, item, qty)
        self.section(box, "Making them from what you own", "Your stock is used first")
        cols = tk.Frame(box, bg=BG)
        cols.pack(fill="x")
        cols.columnconfigure(0, weight=1, uniform="b")
        cols.columnconfigure(1, weight=1, uniform="b")
        left = tk.Frame(cols, bg=BG)
        left.grid(row=0, column=0, sticky="nw")
        right = tk.Frame(cols, bg=BG)
        right.grid(row=0, column=1, sticky="nw")
        self.label(left, "Blend in this order", B(10, "bold"), MUTED).pack(anchor="w", pady=(0, 6))
        for n, (c, amount) in enumerate(craft_order(crafts), 1):
            self.mini_row(left, c, f"{n}.  {amount:,} {c}", CREAM, lambda c=c: self.navigate("Recipes", c))
        self.label(right, "Still to collect", B(10, "bold"), MUTED).pack(anchor="w", pady=(0, 6))
        if not short:
            self.label(right, "Nothing. You have everything for this.", B(10, "bold"), LEAF).pack(anchor="w")
        for s, amount in sorted(short.items(), key=lambda kv: -kv[1]):
            self.mini_row(right, s, f"{fmt(s, amount)} {s}", BERRY, lambda s=s: self.navigate("Inventory", s))

    def mini_row(self, parent, item, text, color, command):
        row = tk.Frame(parent, bg=BG, padx=6, pady=4)
        row.pack(fill="x", anchor="w")
        self.icon(row, item, 24, BG).pack(side="left")
        self.label(row, text, B(10), color).pack(side="left", padx=10)
        clickable(row, command, BG, WAX)

    # ------------------------------------------------------------ craft plan page

    def build_plan(self, page):
        head = self.page_title(page, "Craft plan", "Everything left to blend, in an order that works, and the raw "
                                                   "materials the Blender can't make.")
        if not self.chosen:
            box = tk.Frame(page, bg=BG)
            box.pack(fill="x", padx=44, pady=30)
            self.label(box, "No goals chosen yet. Pick the items you're going for, and the plan shows what to "
                            "blend for them.", B(11), MUTED).pack(anchor="w")
            Btn(box, "Choose goals", lambda: self.navigate("Goals"), "primary", BG).pack(anchor="w", pady=(14, 0))
            self.craft_now_block(box)
            return
        # Which goals the plan covers: all chosen ones, or just one of them
        seg = tk.Frame(page, bg=BG)
        seg.pack(fill="x", padx=44, pady=(6, 0))
        options = ([ALL_GOALS] if len(self.chosen) > 1 else []) + self.chosen
        current = self.goal_var.get() if self.goal_var.get() in self.chosen else ALL_GOALS
        for k, option in enumerate(options):
            on = option == current or (len(self.chosen) == 1)
            text = f"All {len(self.chosen)} goals" if option == ALL_GOALS else option
            Btn(seg, text, lambda o=option: self.set_goal(o), "primary" if on else "secondary", BG, B(9, "bold"),
                padx=12, pady=6).grid(row=k // 5, column=k % 5, sticky="w", padx=(0, 8), pady=(0, 8))

        names = self.plan_targets()
        crafts, short = plan(self.inv, names, self.plan_buys())
        steps = craft_order(crafts)
        total = sum(crafts.values())

        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))

        hours = total * CRAFT_MINUTES / 60
        when = f"about {hours:,.0f} hours" if hours >= 2 else f"about {total * CRAFT_MINUTES} minutes"
        summary = tk.Frame(wrap, bg=BG)
        summary.pack(fill="x", pady=(10, 0))
        if steps:
            self.label(summary, f"{total:,} crafts", H(30), HONEY).pack(side="left")
            self.label(summary, f"across {len(steps)} items, {when} in the Blender", B(12), MUTED).pack(
                side="left", padx=(14, 0), pady=(12, 0))
        else:
            self.label(summary, "Nothing to blend", H(30), LEAF).pack(side="left")
        eta, color = self.eta_text(names)
        if eta:
            self.label(wrap, eta, B(11), color, justify="left", wraplength=900).pack(anchor="w", pady=(6, 0))
        per_item = time_to_goal(self.inv, names, gather_rates(self.history), self.plan_buys())[3]

        cols = tk.Frame(wrap, bg=BG)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=3, uniform="c")
        cols.columnconfigure(1, weight=2, uniform="c")
        left = tk.Frame(cols, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 40))
        right = tk.Frame(cols, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")

        self.craft_now_block(left)

        self.section(left, "Blender steps", "Top to bottom")
        if not steps:
            self.label(left, "You already own every crafted material.", B(11, "bold"), LEAF).pack(anchor="w")
        for n, (item, amount) in enumerate(steps, 1):
            row = tk.Frame(left, bg=BG, padx=8, pady=10)
            row.pack(fill="x")
            self.label(row, f"{n}", H(14), FAINT, width=3, anchor="w").pack(side="left")
            self.icon(row, item, 40, BG).pack(side="left")
            txt = tk.Frame(row, bg=BG)
            txt.pack(side="left", padx=14, fill="x", expand=True)
            self.label(txt, f"Make {amount:,} {item}", B(11, "bold"), CREAM, anchor="w").pack(anchor="w")
            uses = ", ".join(f"{per * amount:,} {ing}" for ing, per in RECIPES[item].items())
            self.label(txt, "Uses " + uses, B(9), MUTED, anchor="w", justify="left", wraplength=520).pack(anchor="w")
            clickable(row, lambda i=item: self.navigate("Recipes", i), BG, WAX)
            tk.Frame(left, bg=EDGE, height=1).pack(fill="x")

        self.section(right, "Still to collect")
        if not short:
            self.label(right, "Nothing missing. You can craft it now.", B(11, "bold"), LEAF).pack(anchor="w")
        for item, amount in sorted(short.items(), key=lambda kv: -kv[1]):
            row = tk.Frame(right, bg=BG, padx=8, pady=8)
            row.pack(fill="x")
            self.icon(row, item, 40, BG).pack(side="left")
            self.label(row, item, B(11, "bold")).pack(side="left", padx=14)
            self.label(row, fmt(item, amount), H(14), BERRY).pack(side="right")
            if item in per_item:
                self.label(row, short_days(per_item[item]), B(9), MUTED).pack(side="right", padx=(0, 12))
            clickable(row, lambda i=item: self.navigate("Inventory", i), BG, WAX)

        self.shopping_block(right, names, short)

        self.section(right, "Good to know")
        notes = []
        if len(names) > 1:
            notes.append("Your stock goes to goals in this order: " + ", ".join(names) + ".")
        for g in names:
            if g in QUESTS and self.quest_counts.get(QUESTS[g][0], 0) < QUESTS_NEEDED:
                giver = QUESTS[g][0]
                notes.append(f"The {g} also needs {QUESTS_NEEDED} {giver} quests; you've done "
                             f"{self.quest_counts.get(giver, 0):,}. Update them on the Quests page.")
        notes.append("Blender honey fees aren't counted.")
        notes.append("Click a step to see its recipe, or a missing item to change how many you have.")
        for note in notes:
            self.label(right, note, B(10), MUTED, anchor="w", justify="left", wraplength=360).pack(anchor="w", pady=4)

    def craft_now_block(self, parent):
        """Every recipe you could blend right now with what you own."""
        ready = craftable_now(self.inv, self.chosen)
        self.section(parent, "Craft right now", "You have every ingredient for these")
        if not ready:
            self.label(parent, "Nothing yet: no recipe has all its ingredients in your inventory.", B(10),
                       MUTED).pack(anchor="w")
            return
        grid = tk.Frame(parent, bg=BG)
        grid.pack(fill="x")
        cols = 2
        for c in range(cols):
            grid.columnconfigure(c, weight=1, uniform="now")
        shown = ready[:10]
        for k, (item, n, useful) in enumerate(shown):
            cell = tk.Frame(grid, bg=BG, padx=8, pady=8)
            cell.grid(row=k // cols, column=k % cols, sticky="ew")
            self.icon(cell, item, 40, BG).pack(side="left")
            txt = tk.Frame(cell, bg=BG)
            txt.pack(side="left", padx=12, fill="x", expand=True)
            self.label(txt, item, B(11, "bold"), anchor="w").pack(anchor="w")
            sub = f"Up to {n:,}" + (", for your goals" if useful else "")
            self.label(txt, sub, B(9), LEAF if useful else MUTED, anchor="w").pack(anchor="w")
            clickable(cell, lambda i=item: self.navigate("Recipes", i), BG, WAX)
        if len(ready) > len(shown):
            rest = ", ".join(i for i, _n, _u in ready[len(shown):])
            self.label(parent, f"Also: {rest}", B(9), MUTED, justify="left", wraplength=560).pack(anchor="w", pady=(6, 0))

    def plan_buys(self):
        return {"Gumdrops"} if self.buy_gumdrops_var.get() else set()

    def shopping_block(self, parent, names, short):
        """Cheapest way to buy what's missing with tickets and honey."""
        self.section(parent, "Buy instead of farming", "Cheapest way first")
        tickets = self.inv.get("Ticket", 0)
        rows, total = shopping(short, tickets, self.rj_price, self.ticket_price)
        if not rows:
            self.label(parent, "Nothing on your list can be bought with tickets.", B(10), MUTED).pack(anchor="w")
        for r in rows:
            row = tk.Frame(parent, bg=BG, padx=8, pady=6)
            row.pack(fill="x")
            self.icon(row, r["item"], 24, BG).pack(side="left", anchor="n", pady=2)
            txt = tk.Frame(row, bg=BG)
            txt.pack(side="left", padx=12, fill="x", expand=True)
            self.label(txt, f"{r['need']:,} {r['item']}", B(10, "bold"), anchor="w").pack(anchor="w")
            self.label(txt, r["how"], B(9), MUTED, anchor="w", justify="left", wraplength=300).pack(anchor="w")
        if rows:
            box = tk.Frame(parent, bg=WAX, padx=14, pady=12)
            box.pack(fill="x", pady=(10, 0))
            have_enough = total["tickets_to_buy"] == 0
            self.label(box, f"{total['tickets_needed']:,} tickets in all", H(13), HONEY, WAX).pack(anchor="w")
            line = (f"You have {tickets:,}, enough." if have_enough else
                    f"You have {tickets:,}, so {total['tickets_to_buy']:,} more to earn or buy.")
            self.label(box, line, B(9), LEAF if have_enough else CREAM, WAX, justify="left",
                       wraplength=320).pack(anchor="w", pady=(2, 0))
            if total["honey"]:
                extra = "" if total["ticket_price_known"] or have_enough else " Add a Ticket Shop price to count tickets too."
                self.label(box, f"Honey for this shopping: {short_number(total['honey'])}.{extra}", B(9), CREAM,
                           WAX, justify="left", wraplength=320).pack(anchor="w", pady=(4, 0))

        # Gumdrops: blending them costs fruit; tickets buy them outright
        if "Gumdrops" not in self.plan_buys():
            crafts, _short = plan(self.inv, names)
            g = crafts.get("Gumdrops", 0)
            note = (f"You'd blend {g:,} Gumdrops ({g * 3:,} each of Pineapple, Strawberry and Blueberry). "
                    f"The Gumdrop Shop sells them for {math.ceil(g / 3):,} tickets." if g else "")
        else:
            note = "Gumdrops are bought with tickets instead of blended."
        tk.Checkbutton(parent, text="Buy Gumdrops with tickets instead of blending them",
                       variable=self.buy_gumdrops_var, command=self.on_shop_change, bg=BG, fg=CREAM,
                       selectcolor=FIELD, activebackground=BG, activeforeground=CREAM, font=B(10), bd=0,
                       highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN,
                       takefocus=1).pack(anchor="w", pady=(14, 0))
        if note:
            self.label(parent, note, B(9), MUTED, justify="left", wraplength=340).pack(anchor="w", padx=(24, 0))

        prices = tk.Frame(parent, bg=BG)
        prices.pack(fill="x", pady=(14, 0))
        prices.columnconfigure(0, weight=1)
        for r, (label, attr, hint) in enumerate((
                ("Royal Jelly Shop price now", "rj_price", "250K at first, +10K each, at most 1M"),
                ("Ticket Shop price per ticket", "ticket_price", "Leave at 0 if you don't buy tickets"))):
            self.label(prices, label, B(10), anchor="w").grid(row=r * 2, column=0, sticky="w", pady=(6, 0))
            e = self.entry(prices, width=11, font=B(10))
            e.insert(0, short_number(getattr(self, attr)) if getattr(self, attr) else "0")
            e.grid(row=r * 2, column=1, sticky="e", pady=(6, 0))
            e.bind("<Return>", lambda ev, a=attr, w=e: self.set_price(a, w))
            e.bind("<FocusOut>", lambda ev, a=attr, w=e: self.set_price(a, w))
            self.label(prices, hint, B(8), FAINT, anchor="w").grid(row=r * 2 + 1, column=0, columnspan=2, sticky="w")
        self.label(parent, "Ticket prices: Royal Jelly 6, Stinger 10, Magic Bean 20, 3 Gumdrops for 1. "
                           "Keep your Ticket count up to date on the Inventory page.", B(9), FAINT,
                   justify="left", wraplength=340).pack(anchor="w", pady=(10, 0))

    def set_price(self, attr, entry):
        try:
            value = parse_number(entry.get())
        except ValueError:
            entry.configure(highlightbackground=BERRY)
            self.set_status(f"\u201c{entry.get()}\u201d isn't a number. Use digits, or shorthand like 750K.")
            return
        if attr == "rj_price":
            value = min(RJ_SHOP_CAP, max(RJ_SHOP_START, value))
        if getattr(self, attr) != value:
            setattr(self, attr, value)
            self.schedule_save()
            self.root.after(10, self.refresh_page)

    def on_shop_change(self):
        self.schedule_save()
        self.root.after(10, self.refresh_page)

    def set_goal(self, option):
        self.goal_var.set(option)
        self.schedule_save()
        self.root.after(10, self.refresh_page)

    # ------------------------------------------------------------ quests page

    @staticmethod
    def quest_key(giver, line, quest):
        return f"{giver}|{line}|{quest}"

    def questline_progress(self, giver):
        quests = [(line, q) for line, qs in QUESTLINES[giver].items() for q in qs]
        done = sum(1 for line, q in quests if self.quest_key(giver, line, q) in self.quest_ticks)
        nxt = next(((line, q) for line, q in quests if self.quest_key(giver, line, q) not in self.quest_ticks), None)
        return done, len(quests), nxt

    def build_quests(self, page):
        self.page_title(page, "Quests", "Tick off questlines as you finish them, and keep count of quest givers "
                                        "that never run out. Bucko Bee and Riley Bee counts feed the Tide Popper "
                                        "and Dark Scythe goals.")
        body = tk.Frame(page, bg=BG)
        body.pack(fill="both", expand=True, padx=(44, 0), pady=(12, 0))
        left = tk.Frame(body, bg=COMB, width=290)
        left.pack(side="left", fill="y", pady=(0, 28))
        left.pack_propagate(False)
        self.quest_list = ScrollFrame(left, bg=COMB)
        self.quest_list.pack(fill="both", expand=True, pady=10)
        self.quest_detail = ScrollFrame(body)
        self.quest_detail.pack(side="left", fill="both", expand=True, padx=(36, 0))
        self.render_quest_list()
        self.render_quest_detail()

    def render_quest_list(self):
        inner = self.quest_list.inner
        for w in inner.winfo_children():
            w.destroy()
        for title, givers in (("Questlines", list(QUESTLINES)), ("Repeating quests", list(COUNTERS))):
            self.label(inner, title, B(9, "bold"), FAINT, COMB, anchor="w").pack(fill="x", padx=24, pady=(12, 4))
            for giver in givers:
                on = giver == self.quest_giver
                bg = WAX if on else COMB
                row = tk.Frame(inner, bg=bg, padx=14, pady=8)
                row.pack(fill="x", padx=10, pady=1)
                self.label(row, giver, B(10, "bold"), HONEY if on else CREAM, bg, anchor="w").pack(anchor="w")
                if giver in QUESTLINES:
                    done, total, _nxt = self.questline_progress(giver)
                    sub, tone = f"{done} of {total} done", LEAF if done == total else MUTED
                else:
                    n = self.quest_counts.get(giver, 0)
                    goal = next((g for g, (gv, _l) in QUESTS.items() if gv == giver), None)
                    sub = f"{n:,} quests" + (f" of {QUESTS_NEEDED} for the {goal}" if goal and n < QUESTS_NEEDED else "")
                    tone = LEAF if goal and n >= QUESTS_NEEDED else MUTED
                self.label(row, sub, B(9), tone, bg, anchor="w").pack(anchor="w")
                if not on:
                    clickable(row, lambda g=giver: self.navigate("Quests", g), COMB, WAX_HI)

    def render_quest_detail(self):
        inner = self.quest_detail.inner
        for w in inner.winfo_children():
            w.destroy()
        self.quest_detail.yview_moveto(0)
        wrap = tk.Frame(inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=(0, 44), pady=(0, 40))
        if self.quest_giver in QUESTLINES:
            self.questline_detail(wrap, self.quest_giver)
        else:
            self.counter_detail(wrap, self.quest_giver)

    def questline_detail(self, wrap, giver):
        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        self.label(head, giver, H(26)).pack(anchor="w")
        self.quest_summary = self.label(head, "", B(11), MUTED)
        self.quest_summary.pack(anchor="w", pady=(2, 8))
        self.quest_bar = Bar(head, height=8, width=520)
        self.quest_bar.pack(anchor="w", fill="x")

        nextbox = tk.Frame(wrap, bg=WAX, padx=18, pady=14)
        nextbox.pack(fill="x", pady=(22, 0))
        self.quest_next = self.label(nextbox, "", B(12, "bold"), CREAM, WAX, anchor="w", justify="left")
        self.quest_next.pack(side="left", fill="x", expand=True)
        Btn(nextbox, "Undo last", lambda: self.quest_step(giver, -1), "secondary", WAX, B(9, "bold"),
            padx=12, pady=6).pack(side="right", padx=(8, 0))
        self.quest_next_btn = Btn(nextbox, "Mark done", lambda: self.quest_step(giver, 1), "primary", WAX,
                                  B(10, "bold"), padx=14, pady=6)
        self.quest_next_btn.pack(side="right")

        self.quest_vars = {}
        self.quest_line_notes = {}
        for line, quests in QUESTLINES[giver].items():
            box = self.section(wrap, line)
            note = self.label(box, "", B(10), MUTED)
            note.pack(side="left", padx=(14, 0), pady=(4, 0))
            self.quest_line_notes[line] = note
            Btn(box, "Clear", lambda l=line: self.quest_line_set(giver, l, False), "quiet", BG).pack(side="right")
            Btn(box, "Tick all", lambda l=line: self.quest_line_set(giver, l, True), "quiet", BG).pack(
                side="right", padx=(0, 14))
            grid = tk.Frame(wrap, bg=BG)
            grid.pack(fill="x")
            grid.columnconfigure(0, weight=1, uniform="q")
            grid.columnconfigure(1, weight=1, uniform="q")
            for n, quest in enumerate(quests):
                key = self.quest_key(giver, line, quest)
                var = tk.BooleanVar(value=key in self.quest_ticks)
                self.quest_vars[key] = var
                tk.Checkbutton(grid, text=f"{n + 1}.  {quest}", variable=var, anchor="w",
                               command=lambda k=key: self.quest_toggle(giver, k), bg=BG, fg=CREAM, selectcolor=FIELD,
                               activebackground=BG, activeforeground=CREAM, font=B(10), bd=0, highlightthickness=2,
                               highlightbackground=BG, highlightcolor=POLLEN, takefocus=1, cursor="hand2").grid(
                    row=n // 2, column=n % 2, sticky="w", pady=3, padx=(0, 18))
        self.update_quest_header(giver)

    def update_quest_header(self, giver):
        done, total, nxt = self.questline_progress(giver)
        self.quest_summary.configure(text=f"{done} of {total} quests done", fg=LEAF if done == total else MUTED)
        self.quest_bar.set(done / max(1, total), LEAF if done == total else HONEY)
        if nxt:
            self.quest_next.configure(text=f"Next up: {nxt[1]}\n{nxt[0]}", fg=CREAM)
        else:
            self.quest_next.configure(text=f"Every {giver} questline is done.", fg=LEAF)
        for line, quests in QUESTLINES[giver].items():
            k = sum(1 for q in quests if self.quest_key(giver, line, q) in self.quest_ticks)
            self.quest_line_notes[line].configure(text=f"{k} of {len(quests)}", fg=LEAF if k == len(quests) else MUTED)
        for key, var in self.quest_vars.items():
            var.set(key in self.quest_ticks)

    def quest_toggle(self, giver, key):
        if self.quest_vars[key].get():
            self.quest_ticks.add(key)
        else:
            self.quest_ticks.discard(key)
        self.quest_changed(giver)

    def quest_step(self, giver, direction):
        """Mark the next quest done, or untick the last one done."""
        order = [self.quest_key(giver, line, q) for line, qs in QUESTLINES[giver].items() for q in qs]
        if direction > 0:
            key = next((k for k in order if k not in self.quest_ticks), None)
            if key:
                self.quest_ticks.add(key)
        else:
            key = next((k for k in reversed(order) if k in self.quest_ticks), None)
            if key:
                self.quest_ticks.discard(key)
        self.quest_changed(giver)

    def quest_line_set(self, giver, line, value):
        for q in QUESTLINES[giver][line]:
            key = self.quest_key(giver, line, q)
            (self.quest_ticks.add if value else self.quest_ticks.discard)(key)
        self.quest_changed(giver)

    def quest_changed(self, giver):
        self.update_quest_header(giver)
        self.render_quest_list()
        self.schedule_save()

    def counter_detail(self, wrap, giver):
        where, milestones = COUNTERS[giver]
        n = self.quest_counts.get(giver, 0)
        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        self.label(head, giver, H(26)).pack(anchor="w")
        self.label(head, where, B(11), MUTED).pack(anchor="w", pady=(2, 0))

        self.section(wrap, "Quests completed")
        row = tk.Frame(wrap, bg=BG)
        row.pack(fill="x")
        e = self.entry(row, width=10, font=H(18))
        e.insert(0, f"{n:,}")
        e.pack(side="left")
        e.bind("<Return>", lambda ev: self.set_count(giver, e.get()))
        e.bind("<FocusOut>", lambda ev: self.set_count(giver, e.get()))
        for step in (1, 10):
            Btn(row, f"+{step}", lambda s=step: self.set_count(giver, self.quest_counts.get(giver, 0) + s),
                "secondary", BG, H(12), padx=14, pady=6).pack(side="left", padx=(12, 0))
        self.label(wrap, "Type the number from the game, or add as you hand quests in.", B(9), FAINT).pack(
            anchor="w", pady=(8, 0))

        goal = next((g for g, (gv, _l) in QUESTS.items() if gv == giver), None)
        if goal:
            box = tk.Frame(wrap, bg=WAX, padx=18, pady=14)
            box.pack(fill="x", pady=(22, 0))
            left = QUESTS_NEEDED - n
            text = (f"Done: you can craft the {goal} once its materials are ready." if left <= 0 else
                    f"{left} more quests until you can craft the {goal}.")
            self.label(box, text, B(11, "bold"), LEAF if left <= 0 else CREAM, WAX).pack(anchor="w")
            bar = Bar(box, height=8, bg=WAX, track=BG, width=480)
            bar.pack(fill="x", pady=(10, 0))
            bar.set(n / QUESTS_NEEDED, LEAF if left <= 0 else HONEY)

        if milestones:
            self.section(wrap, "Milestones", "Rewards at these quest counts")
            nxt = next((m for m in sorted(milestones) if m > n), None)
            for m in sorted(milestones):
                reached = n >= m
                line = tk.Frame(wrap, bg=BG, pady=5)
                line.pack(fill="x")
                mark = tk.Canvas(line, width=22, height=24, bg=BG, highlightthickness=0)
                mark.pack(side="left")
                mark.create_polygon(hex_points(11, 12, 9), fill=LEAF if reached else "",
                                    outline=LEAF if reached else (HONEY if m == nxt else LINE), width=2)
                self.label(line, f"{m:,}", H(12), CREAM if reached else MUTED, width=6, anchor="w").pack(
                    side="left", padx=(10, 0))
                self.label(line, milestones[m], B(10, "bold" if m == nxt else "normal"),
                           CREAM if reached or m == nxt else MUTED).pack(side="left")
                if m == nxt:
                    self.label(line, f"{m - n:,} to go", B(9, "bold"), HONEY).pack(side="left", padx=(12, 0))

    def set_count(self, giver, value):
        try:
            value = value if isinstance(value, int) else parse_number(str(value))
        except ValueError:
            self.set_status(f"\u201c{value}\u201d isn't a number of quests.")
            return
        if self.quest_counts.get(giver, 0) == value:
            return
        self.quest_counts[giver] = value
        self.schedule_save()
        self.refresh_sidebar()
        self.root.after(10, lambda: (self.render_quest_list(), self.render_quest_detail())
                        if self.current == "Quests" else None)

    # ------------------------------------------------------------ scan page

    def build_scan(self, page):
        key = self.hotkey_var.get()
        self.page_title(page, "Scan your inventory",
                        "The tracker scrolls through your inventory in the game, takes a screenshot of every screen, "
                        "and reads the item names and counts with Windows' built-in text recognition. You see what "
                        "it found before anything changes.")
        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))

        self.section(wrap, "Scan your whole inventory", "It scrolls the item list for you")
        how = tk.Frame(wrap, bg=BG)
        how.pack(fill="x")
        steps = ["Have Bee Swarm Simulator open.",
                 f"Press {key}. The tracker opens your inventory if it's closed, puts the pointer on the item "
                 "list, scrolls to the top, then goes down one screen at a time, taking a screenshot of each.",
                 "Check what it found and update."]
        for n, text in enumerate(steps, 1):
            row = tk.Frame(how, bg=BG)
            row.pack(fill="x", pady=3)
            self.label(row, str(n), H(13), HONEY, width=2, anchor="w").pack(side="left")
            self.label(row, text, B(11), CREAM, anchor="w", justify="left", wraplength=760).pack(side="left")
        self.label(wrap, f"Keep your hands off the mouse while it works: the tracker moves the pointer and may "
                         f"click the inventory button. Moving the mouse or pressing {key} again stops the scan, "
                         "and the screens taken so far are still read. Pause any macro first, or it will fight "
                         "the tracker for the mouse.",
                   B(10), MUTED, justify="left", wraplength=800).pack(anchor="w", pady=(10, 0))

        tune = tk.Frame(wrap, bg=BG)
        tune.pack(fill="x", pady=(16, 0))
        self.label(tune, "Scroll", B(11)).pack(side="left")
        spin = tk.Spinbox(tune, from_=1, to=10, textvariable=self.steps_var, width=4, font=B(11), bg=FIELD,
                          fg=CREAM, insertbackground=CREAM, relief="flat", bd=6, buttonbackground=WAX,
                          highlightthickness=2, highlightbackground=LINE, highlightcolor=HONEY,
                          command=self.schedule_save, justify="right")
        spin.pack(side="left", padx=10)
        spin.bind("<KeyRelease>", lambda e: self.schedule_save())
        self.label(tune, "mouse-wheel steps per screen", B(11)).pack(side="left")
        self.label(tune, "Lower it if items get skipped between screens.", B(9), FAINT).pack(side="left", padx=(18, 0))

        actions = tk.Frame(wrap, bg=BG)
        actions.pack(fill="x", pady=(18, 0))
        Btn(actions, "Scan whole inventory in 5 seconds", lambda: self.scan_countdown(5, whole=True),
            "primary", BG).pack(side="left")
        Btn(actions, "Scan one screen in 3 seconds", lambda: self.scan_countdown(3), "secondary",
            BG).pack(side="left", padx=12)
        Btn(actions, "Read a screenshot file\u2026", self.scan_file, "secondary", BG).pack(side="left")

        self.section(wrap, "Scan key", "Works while the game is in front")
        keyrow = tk.Frame(wrap, bg=BG)
        keyrow.pack(fill="x")
        self.label(keyrow, "Press", B(11)).pack(side="left")
        combo = ttk.Combobox(keyrow, textvariable=self.hotkey_var, values=list(VK_KEYS), state="readonly",
                             width=8, style="Hive.TCombobox", font=B(11))
        combo.pack(side="left", padx=10)
        combo.bind("<<ComboboxSelected>>", lambda e: self.apply_hotkey())
        self.label(keyrow, "to", B(11)).pack(side="left")
        for value, text in (("whole", "scan my whole inventory"), ("one", "scan one screen")):
            tk.Radiobutton(keyrow, text=text, value=value, variable=self.mode_var, command=self.on_mode, bg=BG,
                           fg=CREAM, selectcolor=FIELD, activebackground=BG, activeforeground=CREAM, font=B(11),
                           bd=0, highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN,
                           takefocus=1).pack(side="left", padx=(10, 0))
        state = "Ready" if self.hotkey_ok else "This key is taken by another app. Choose a different one."
        self.label(wrap, state, B(10, "bold"), LEAF if self.hotkey_ok else BERRY).pack(anchor="w", pady=(10, 0))
        self.label(wrap, "Pick a key the game doesn't use. Roblox uses F9 and F11, so they aren't offered.",
                   B(9), FAINT).pack(anchor="w", pady=(4, 0))
        tk.Checkbutton(wrap, text="Hide the tracker while it takes screenshots", variable=self.minimize_var,
                       command=self.schedule_save, bg=BG, fg=CREAM, selectcolor=FIELD, activebackground=BG,
                       activeforeground=CREAM, font=B(10), bd=0, highlightthickness=2, highlightbackground=BG,
                       highlightcolor=POLLEN, takefocus=1).pack(anchor="w", pady=(14, 0))
        self.scan_state = self.label(wrap, "", B(10, "bold"), HONEY)
        self.scan_state.pack(anchor="w", pady=(10, 0))

        self.section(wrap, "Last scan")
        if self.last_scan is None:
            self.label(wrap, "No scan yet. Screenshots are saved in the bss_scans folder next to this program.",
                       B(10), MUTED).pack(anchor="w")
        else:
            scan = self.last_scan
            detections, text, pages = scan["detections"], scan["text"], scan["pages"]
            row = tk.Frame(wrap, bg=BG)
            row.pack(fill="x")
            self.scan_preview(row, pages[0][0], [d for d in detections if d.get("page", 0) == 0],
                              520).pack(side="left", anchor="n")
            side = tk.Frame(row, bg=BG)
            side.pack(side="left", padx=28, anchor="n", fill="x", expand=True)
            found = f"Found {len(detections)} item{'s' if len(detections) != 1 else ''}"
            if len(pages) > 1:
                found += f" on {len(pages)} screens"
            self.label(side, found, H(16)).pack(anchor="w")
            self.label(side, scan.get("note") or Path(pages[0][0]).name, B(9), FAINT, justify="left",
                       wraplength=360).pack(anchor="w", pady=(2, 12))
            Btn(side, "Review and update", lambda: self.review(self.last_scan), "primary", BG).pack(anchor="w")
            self.label(side, "Text the scan read", B(10, "bold"), MUTED).pack(anchor="w", pady=(18, 4))
            raw = tk.Text(side, height=12, width=40, bg=FIELD, fg=MUTED, font=B(9), relief="flat", bd=8,
                          wrap="word", highlightthickness=0)
            raw.insert("1.0", text or "(no text)")
            raw.configure(state="disabled")
            raw.pack(anchor="w", fill="x")

        self.history_block(wrap)

        self.section(wrap, "Item pictures", f"{self.icons.available()} of {len(ICON_NAMES)} items have one")
        self.label(wrap, "Put PNG files named after items (for example Moon Charm.png) in a folder and import it, "
                         "or right-click any picture to choose one for that item.", B(10), MUTED,
                   justify="left", wraplength=760).pack(anchor="w")
        Btn(wrap, "Import a folder of pictures\u2026", self.import_pictures, "secondary", BG).pack(anchor="w", pady=(12, 0))

    @staticmethod
    def when_text(t):
        day = time.localtime(t)
        today = time.localtime()
        if day.tm_yday == today.tm_yday and day.tm_year == today.tm_year:
            return "Today " + time.strftime("%H:%M", day)
        yday = time.localtime(time.time() - 86400)
        if (day.tm_year, day.tm_yday) == (yday.tm_year, yday.tm_yday):
            return "Yesterday " + time.strftime("%H:%M", day)
        return time.strftime("%d %b %H:%M", day)

    def history_block(self, parent):
        """The last few scans you saved, with what changed since the one before."""
        self.section(parent, "Scan history", "What changed between your saved scans")
        if not self.history:
            self.label(parent, "Each scan you update from is remembered here. After two scans a few hours apart, "
                               "the Goals and Craft plan pages estimate how long your goals will take.",
                       B(10), MUTED, justify="left", wraplength=760).pack(anchor="w")
            return
        recent = list(enumerate(self.history))[-8:][::-1]
        for k, h in recent:
            row = tk.Frame(parent, bg=BG, pady=8)
            row.pack(fill="x")
            self.label(row, self.when_text(h["t"]), B(10, "bold"), CREAM, width=16, anchor="w").pack(
                side="left", anchor="n")
            if k == 0:
                text, color = f"First scan saved: {len(h['inv'])} items", MUTED
            else:
                # compare each item with the last scan that had it
                before = {}
                for older in self.history[:k]:
                    before.update(older["inv"])
                ch = scan_changes(before, h["inv"])
                if not ch:
                    text, color = "No changes", FAINT
                else:
                    parts = [("+" if d > 0 else "\u2212") + f"{fmt(i, abs(d))} {i}" for i, d in ch[:6]]
                    more = f", and {len(ch) - 6} more" if len(ch) > 6 else ""
                    text, color = ", ".join(parts) + more, CREAM
            self.label(row, text, B(10), color, anchor="w", justify="left", wraplength=640).pack(
                side="left", fill="x")
            tk.Frame(parent, bg=EDGE, height=1).pack(fill="x")
        if len(self.history) > 8:
            self.label(parent, f"Showing the last 8 of {len(self.history)} scans.", B(9), FAINT).pack(
                anchor="w", pady=(6, 0))

    def eta_text(self, names):
        """One sentence: how long the goals' missing materials take at your gathering rate."""
        rates = gather_rates(self.history)
        days, slowest, unknown, _per = time_to_goal(self.inv, names, rates, self.plan_buys())
        _c, short = plan(self.inv, names, self.plan_buys())
        if not short:
            return None, LEAF
        if not rates:
            return ("Scan again in a few hours, then again later, to see how long this will take at your "
                    "gathering rate."), FAINT
        if days is None:
            return "No gathering seen yet for what's missing, so there's no time estimate.", FAINT
        text = f"About {short_days(days)} at your current rate, waiting longest on {slowest}."
        if unknown:
            text += " Not counted (no gathering seen yet): " + ", ".join(unknown[:4]) + (
                "\u2026" if len(unknown) > 4 else "") + "."
        return text, CREAM

    def apply_hotkey(self, quiet=False):
        self.hotkey_ok = self.hotkey.start(self.hotkey_var.get())
        if not quiet:
            self.schedule_save()
            self.refresh_sidebar()
            if self.current == "Scan":
                self.refresh_page()
        return self.hotkey_ok

    def on_mode(self):
        self.schedule_save()

    def show_progress(self, text):
        self.set_status(text)
        if self.current == "Scan" and getattr(self, "scan_state", None) is not None and self.scan_state.winfo_exists():
            self.scan_state.configure(text=text)

    def scan_countdown(self, seconds=3, whole=False):
        if self.scanning:
            return
        if self.minimize_var.get():
            self.root.iconify()
        self._countdown(seconds, whole)

    def _countdown(self, n, whole=False):
        if n > 0:
            where = " and rest the pointer on your item list" if whole else ""
            self.show_progress(f"Scanning in {n}\u2026 Switch to the game{where}.")
            self.root.after(1000, lambda: self._countdown(n - 1, whole))
        elif whole:
            self.start_whole_scan()
        else:
            self.start_scan(capture=True)

    def start_whole_scan(self):
        """Scroll through the inventory under the pointer, screenshot each screen, then read them all."""
        if self.scanning:
            return
        if os.name != "nt":
            messagebox.showerror("Scan didn't start", "The whole-inventory scan only works on Windows.",
                                 parent=self.root)
            return
        self.scanning = True
        self.stop_scan.clear()
        delay = 10
        if self.minimize_var.get() and self.root.state() != "iconic":
            self.root.iconify()
            delay = 400

        def report(text):
            self.events.put(("progress", text))

        def work():
            try:
                paths, reason = auto_scan(self.scroll_steps(), MAX_SCREENS, self.stop_scan, report)
                if not paths:
                    raise RuntimeError(reason + " No screenshots were taken.")
                report(f"Reading {len(paths)} screens\u2026")
                ocrs = run_ocr_many(paths, lambda done, total, stage=None: report(
                    "Reading the item counts\u2026" if stage else f"Reading screen {done} of {total}\u2026"))
                per_page = [parse_ocr(o) for o in ocrs]
                text = "\n\n".join(f"Screen {i + 1}\n{t}" for i, (_d, t) in enumerate(per_page))
                pages = [(o.get("image") or str(p), o) for o, p in zip(ocrs, paths)]
                note = f"{len(paths)} screen{'s' if len(paths) != 1 else ''}. {reason}"
                dets = [d for d, _t in per_page]
                merged = merge_pages(dets)
                if any(d["confidence"] != "high" and d["item"] != "Honey" for d in merged):
                    report("Taking a closer look at the counts it wasn't sure about\u2026")
                    recheck_counts(merged, ocrs, dets)
                self.events.put(("scan", {"pages": pages, "detections": merged, "text": text, "note": note}))
            except Exception as err:  # shown to the user
                self.events.put(("scan_error", str(err)))

        self.root.after(delay, lambda: threading.Thread(target=work, daemon=True).start())

    def scan_file(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a screenshot of your inventory",
                                          filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        if path:
            self.start_scan(image=path)

    def start_scan(self, capture=False, image=None):
        if self.scanning:
            return
        self.scanning = True
        if capture and self.minimize_var.get() and self.root.state() != "iconic":
            self.root.iconify()
            self.root.after(400, lambda: self._scan_thread(capture, image))
        else:
            self._scan_thread(capture, image)

    def _scan_thread(self, capture, image):
        self.set_status("Reading the screenshot\u2026")
        target = None
        if capture:
            SCAN_DIR.mkdir(exist_ok=True)
            target = SCAN_DIR / f"scan_{time.strftime('%Y%m%d_%H%M%S')}.png"

        def work():
            try:
                ocr = run_ocr(image=image, capture=target)
                detections, text = parse_ocr(ocr)
                if any(d["confidence"] != "high" and d["item"] != "Honey" for d in detections):
                    self.events.put(("progress", "Taking a closer look at the counts it wasn't sure about\u2026"))
                    recheck_counts(detections, [ocr], [detections])
                path = ocr.get("image") or str(target or image)
                self.events.put(("scan", {"pages": [(path, ocr)], "text": text, "note": Path(path).name,
                                          "detections": [dict(d, page=0) for d in detections]}))
            except Exception as err:  # OCR failures are shown to the user
                self.events.put(("scan_error", str(err)))

        threading.Thread(target=work, daemon=True).start()

    def poll_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "hotkey":
                    if self.scanning:
                        self.stop_scan.set()  # second press stops a whole-inventory scan
                    elif self.mode_var.get() == "whole":
                        self.root.bell()
                        self.start_whole_scan()
                    else:
                        self.root.bell()
                        self.start_scan(capture=True)
                elif kind == "progress":
                    self.show_progress(value)
                elif kind == "scan":
                    self.scanning = False
                    self.last_scan = value
                    self.bring_to_front()
                    self.set_status(f"Scan finished: found {len(value['detections'])} items.")
                    if self.current == "Scan":
                        self.refresh_page()
                    self.review(value)
                elif kind == "scan_error":
                    self.scanning = False
                    self.bring_to_front()
                    self.set_status("The scan didn't work.")
                    messagebox.showerror("Scan didn't work", "Windows couldn't read text from the screenshot. Open your "
                                         "inventory so the item names show, then scan again, or read a saved "
                                         f"screenshot file instead.\n\nDetails: {value}",
                                         parent=self.root)
        except queue.Empty:
            pass
        self.root.after(150, self.poll_events)

    def bring_to_front(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def scan_preview(self, parent, path, detections, width, max_height=560):
        """The screenshot, shrunk, with boxes around each name and count that were matched."""
        holder = tk.Frame(parent, bg=FIELD, padx=6, pady=6)
        try:
            img = tk.PhotoImage(master=self.root, file=str(path))
        except tk.TclError:
            self.label(holder, "The screenshot can't be shown here (only PNG and GIF previews are supported).",
                       B(9), MUTED, FIELD, wraplength=width).pack()
            return holder
        factor = max(1, math.ceil(img.width() / width), math.ceil(img.height() / max_height))
        small = img.subsample(factor)
        c = tk.Canvas(holder, width=small.width(), height=small.height(), bg=FIELD, highlightthickness=0)
        c.pack()
        c.create_image(0, 0, image=small, anchor="nw")
        c.image = small
        for d in detections:
            for box, color in ((d["name_box"], HONEY), (d["num_box"], POLLEN)):
                if box:
                    c.create_rectangle(box["x"] / factor - 2, box["y"] / factor - 2,
                                       (box["x"] + box["w"]) / factor + 2, (box["y"] + box["h"]) / factor + 2,
                                       outline=color, width=2)
            if d["name_box"] and d["num_box"]:
                a, b = _center(d["name_box"]), _center(d["num_box"])
                c.create_line(a[0] / factor, a[1] / factor, b[0] / factor, b[1] / factor, fill=HONEY, dash=(3, 2))
        return holder

    def review(self, scan):
        """Show what the scan found; the user picks which numbers to keep."""
        pages, detections = scan["pages"], scan["detections"]
        win = tk.Toplevel(self.root, bg=BG)
        win.title("Review the scan")
        win.geometry("1180x800")
        win.transient(self.root)
        win.grab_set()
        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=36, pady=(26, 10))
        title = "Review the scan" if len(pages) == 1 else f"Review the scan: {len(detections)} items on {len(pages)} screens"
        self.label(head, title, H(22)).pack(anchor="w")
        self.label(head, "Tick the numbers you want to keep. You can correct any value before updating. "
                         "Gold boxes on the screenshot are item names, blue boxes are the counts matched to them."
                         + (" Click an item to see the screen it was found on." if len(pages) > 1 else ""),
                   B(10), MUTED, justify="left", wraplength=1080).pack(anchor="w", pady=(4, 0))
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=36)
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", anchor="n")
        holder = tk.Frame(left, bg=BG)
        holder.pack()
        nav = tk.Frame(left, bg=BG)
        shown = {"page": 0}
        page_label = self.label(nav, "", B(10, "bold"), CREAM)

        def show_page(p):
            shown["page"] = p % len(pages)
            for w in holder.winfo_children():
                w.destroy()
            self.scan_preview(holder, pages[shown["page"]][0],
                              [d for d in detections if d.get("page", 0) == shown["page"]], 480).pack()
            page_label.configure(text=f"Screen {shown['page'] + 1} of {len(pages)}")

        if len(pages) > 1:
            nav.pack(fill="x", pady=(10, 0))
            Btn(nav, "Previous screen", lambda: show_page(shown["page"] - 1), "secondary", BG, B(9, "bold"),
                padx=12, pady=6).pack(side="left")
            page_label.pack(side="left", padx=14)
            Btn(nav, "Next screen", lambda: show_page(shown["page"] + 1), "secondary", BG, B(9, "bold"),
                padx=12, pady=6).pack(side="left")
        show_page(0)
        right = ScrollFrame(body)
        right.pack(side="left", fill="both", expand=True, padx=(28, 0))
        table = right.inner
        table.columnconfigure(2, weight=1)
        for c, t in enumerate(["", "", "Item", "Now", "From scan", ""]):
            self.label(table, t, B(9), FAINT).grid(row=0, column=c, sticky="w", padx=(0, 14), pady=(0, 6))
        rows = []
        if not detections:
            self.label(table, "No item names were recognised. Make sure the inventory is open and the item names "
                              "are visible, then scan again.", B(10), BERRY, wraplength=480, justify="left").grid(
                row=1, column=0, columnspan=6, sticky="w")
        # Work out each row first, then show them by priority: honey, then values to check, then changes
        entries = []
        goal_tree = set()
        for g in self.chosen:
            for i in TARGETS[g]:
                goal_tree |= {i} | _tree(i, set())
        for d in detections:
            item, value = d["item"], d["value"]
            now = self.inv.get(item, 0)
            tick = d["confidence"] != "guess" and value != now
            note = {"high": "", "medium": "Check this value", "guess": "Check this value"}[d["confidence"]]
            if item == "Honey":
                note = ("Read from the honey counter" if d["confidence"] == "high" else
                        "Big number at the top of the screen. Check it")
            if d.get("conflict"):
                note = "Screens disagree. Check it"
            if d.get("sure_after_recheck") and value != now:
                note = "Confirmed on a closer look"
            check = bool(note) and "Check" in note
            if value == now:
                note, check = "Same as now", False
            elif now and value < now * 0.5:
                tick = False  # a big drop is usually a misread digit
                note, check = "Much lower than now. Check it", True
            group = 0 if item == "Honey" else 1 if check else 2 if value != now else 3
            entries.append((group, item not in goal_tree, d, now, tick, note))
        order = {name: i for i, name in enumerate(ITEMS)}
        entries.sort(key=lambda e: (e[0], e[1], order.get(e[2]["item"], 999)))
        headings = {1: "Check these", 2: "Changed", 3: "Same as now"}
        r, last_group = 1, None
        for group, _other, d, now, tick, note in entries:
            if group != last_group and group in headings:
                count = sum(1 for e in entries if e[0] == group)
                self.label(table, f"{headings[group]} ({count})", B(10, "bold"),
                           HONEY if group == 1 else MUTED).grid(row=r, column=0, columnspan=6, sticky="w",
                                                                pady=(16 if r > 1 else 0, 4))
                r += 1
            last_group = group
            item, value = d["item"], d["value"]
            var = tk.BooleanVar(value=tick)
            box = tk.Checkbutton(table, variable=var, bg=BG, fg=CREAM, activebackground=BG, activeforeground=CREAM,
                                 selectcolor=FIELD, bd=0,
                                 highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN,
                                 takefocus=1)
            box.grid(row=r, column=0, padx=(0, 6), pady=6)
            if not rows:
                box.focus_set()
            self.icon(table, item, 24, BG).grid(row=r, column=1, padx=(0, 12))
            name = self.label(table, item, B(10, "bold"), anchor="w")
            name.grid(row=r, column=2, sticky="w")
            if len(pages) > 1:
                name.configure(cursor="hand2")
                name.bind("<Button-1>", lambda e, p=d.get("page", 0): show_page(p))
            self.label(table, fmt(item, now), B(10), MUTED).grid(row=r, column=3, sticky="e", padx=(0, 14))
            e = self.entry(table, width=16, font=B(10))
            e.insert(0, f"{value:,}")
            e.grid(row=r, column=4, padx=(0, 14))
            color = HONEY if group <= 1 else LEAF if note else FAINT
            self.label(table, "" if group == 3 else note, B(9), color).grid(row=r, column=5, sticky="w")
            rows.append((item, var, e, now))
            r += 1

        foot = tk.Frame(win, bg=BG)
        foot.pack(fill="x", padx=36, pady=22)

        def apply():
            changed, snapshot = [], {}
            for item, var, e, now in rows:
                if not var.get():
                    if e.get().replace(",", "").strip() == str(now):
                        snapshot[item] = now  # unticked but the same as now: still a real count for history
                    continue
                try:
                    v = parse_number(e.get())
                except ValueError:
                    messagebox.showerror("Check the numbers", f"{item}: \u201c{e.get()}\u201d isn't a number.",
                                         parent=win)
                    return
                snapshot[item] = v
                if self.inv.get(item) != v:
                    self.inv[item] = v
                    changed.append(item)
            win.destroy()
            if snapshot:
                self.history.append({"t": time.time(), "inv": snapshot})
                self.history = self.history[-HISTORY_KEEP:]
            for item in changed:
                if item in self.inv_rows:
                    self.set_row_value(item)
            self.refresh_sidebar()
            self.save()
            self.set_status(f"Updated {len(changed)} item{'s' if len(changed) != 1 else ''} from the scan.")
            self.refresh_page()

        Btn(foot, "Update ticked items", apply, "primary", BG).pack(side="right")
        Btn(foot, "Cancel", win.destroy, "secondary", BG).pack(side="right", padx=12)
        win.bind("<Escape>", lambda e: win.destroy())

    # ------------------------------------------------------------ pictures

    def choose_picture(self, name):
        path = filedialog.askopenfilename(parent=self.root, title=f"Choose a picture for {name}",
                                          filetypes=[("PNG or GIF", "*.png *.gif")])
        if not path:
            return
        try:
            self.icons.save_picture(name, path)
        except tk.TclError as err:
            messagebox.showerror("Picture not added", f"That file couldn't be opened as a picture.\n\n{err}",
                                 parent=self.root)
            return
        self.set_status(f"New picture saved for {name}.")
        self.rebuild_all()

    def import_pictures(self):
        folder = filedialog.askdirectory(parent=self.root, title="Choose a folder of item pictures")
        if not folder:
            return
        added, skipped = [], []
        for f in sorted(Path(folder).iterdir()):
            if f.suffix.lower() not in (".png", ".gif"):
                continue
            stem = re.sub(r"[_ ]?\d+$", "", f.stem)  # Moon_Charm_80 -> Moon_Charm
            name = ALIASES.get(_key(stem)) or (stem if stem in TARGETS else None)
            if name is None:
                name = next((g for g in TARGETS if _key(g) == _key(stem)), None)
            if name is None or name in added:
                skipped.append(f.name) if name is None else None
                continue
            try:
                self.icons.save_picture(name, f)
                added.append(name)
            except tk.TclError:
                skipped.append(f.name)
        msg = f"Added pictures for {len(added)} items."
        if skipped:
            msg += f"\n\nThese files didn't match an item name: {', '.join(skipped[:12])}"
        messagebox.showinfo("Pictures imported", msg, parent=self.root)
        self.rebuild_all()

    # ------------------------------------------------------------ save / load

    def load(self):
        inv = dict(DEFAULT_INVENTORY)
        chosen, goal, settings = list(DEFAULT_GOALS), ALL_GOALS, {}
        quests = {"counts": {}, "done": set()}
        if SAVE_FILE.exists():
            try:
                saved = json.loads(SAVE_FILE.read_text(encoding="utf-8"))
                for k, v in saved.get("inventory", {}).items():
                    if k in inv:
                        inv[k] = int(v)
                if isinstance(saved.get("goals"), list):
                    chosen = [g for g in TARGETS if g in saved["goals"]]
                q = saved.get("quests") or {}
                quests["counts"] = {g: max(0, int(v)) for g, v in (q.get("counts") or {}).items() if g in COUNTERS}
                quests["done"] = {t for t in (q.get("done") or []) if isinstance(t, str)}
                # older save files only had a tick for the 250 quests
                old = dict(saved.get("quests_done") or {})
                if saved.get("bucko_done"):
                    old.setdefault("Tide Popper", True)
                for g, ticked in old.items():
                    if ticked and g in QUESTS:
                        quests["counts"].setdefault(QUESTS[g][0], QUESTS_NEEDED)
                if saved.get("goal") in TARGETS:
                    goal = saved["goal"]
                settings = saved.get("settings", {}) or {}
                history = []
                for h in saved.get("history") or []:
                    try:
                        history.append({"t": float(h["t"]),
                                        "inv": {k: int(v) for k, v in h["inv"].items() if k in inv}})
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue  # skip a damaged entry, keep the rest
                settings["_history"] = history[-HISTORY_KEEP:]
                if settings.get("hotkey") not in VK_KEYS:
                    settings.pop("hotkey", None)
                if settings.get("mode") not in ("whole", "one"):
                    settings.pop("mode", None)
                try:
                    settings["steps"] = min(10, max(1, int(settings.get("steps", 3))))
                except (TypeError, ValueError):
                    settings["steps"] = 3
                for key, low, high, default in (("rj_price", RJ_SHOP_START, RJ_SHOP_CAP, RJ_SHOP_CAP),
                                                ("ticket_price", 0, 10**15, 0)):
                    try:
                        settings[key] = min(high, max(low, int(settings.get(key, default))))
                    except (TypeError, ValueError):
                        settings[key] = default
            except (json.JSONDecodeError, OSError, ValueError, TypeError, AttributeError):
                messagebox.showwarning("Saved numbers not loaded",
                                       "bss_progress.json couldn't be read, so the starting numbers are shown.")
        return inv, chosen, quests, goal, settings

    def scroll_steps(self):
        try:
            return min(10, max(1, int(self.steps_var.get())))
        except ValueError:
            return 3

    def schedule_save(self):
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.set_status("Saving\u2026")
        self.save_job = self.root.after(800, self.save)

    def save(self):
        if self.save_job:
            self.root.after_cancel(self.save_job)
            self.save_job = None
        data = {"inventory": self.inv, "goals": self.chosen,
                "quests": {"counts": self.quest_counts, "done": sorted(self.quest_ticks)},
                "goal": self.goal_var.get(), "history": self.history[-HISTORY_KEEP:],
                "settings": {"hotkey": self.hotkey_var.get(), "minimize": self.minimize_var.get(),
                             "mode": self.mode_var.get(), "steps": self.scroll_steps(),
                             "buy_gumdrops": self.buy_gumdrops_var.get(), "rj_price": self.rj_price,
                             "ticket_price": self.ticket_price}}
        try:
            SAVE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as err:
            self.set_status(f"Couldn't save: {err}")
            return
        self.set_status(f"Saved at {time.strftime('%H:%M')}")

    def on_close(self):
        if self.save_job:
            self.save()
        self.hotkey.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
