"""Crafting maths: what a goal still needs, what to blend and buy, and how long it will take.

Pure functions on plain dicts; no screen, files or UI.
"""

import math
import time
from collections import defaultdict
from functools import lru_cache

from bss.tracker.data import (
    ITEMS,
    QUESTS,
    QUESTS_NEEDED,
    RECIPES,
    RJ_SHOP_CAP,
    RJ_SHOP_START,
    RJ_SHOP_STEP,
    TARGETS,
    TICKET_PRICES,
    TICKET_SHOPS,
)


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


def _with_suffix(n, write, smallest):
    """n in the unit it has once it is rounded: 999.996B is 1.00T, never 1000.00B. write(1.234) -> "1.23". Below the
    smallest unit it is written in full."""
    if abs(n) >= SUFFIXES[smallest]:
        for suffix, size in SUFFIXES.items():
            text = write(n / size)
            if size >= SUFFIXES[smallest] and (abs(float(text)) < 1000 or suffix == "Q"):
                return text + suffix
    return f"{n:,.0f}"


def _no_noughts(text):
    return text.rstrip("0").rstrip(".") if "." in text else text


def short_number(n, smallest="M"):
    """Always two decimals: "2.50M", "3.00B"."""
    return _with_suffix(n, lambda v: f"{v:.2f}", smallest)


def short_honey(n):
    """Honey as the tracker shows it, in up to two decimals: "5.13T", "804M"."""
    return _with_suffix(n, lambda v: _no_noughts(f"{v:.2f}"), "M")


def three_digits(n):
    """At most three digits, for where there is little room: "40B", "2.41B", "5K"."""
    return _with_suffix(n, lambda v: _no_noughts(
        f"{v:.{0 if abs(v) >= 99.95 else 1 if abs(v) >= 9.995 else 2}f}"), "K")


def fmt(item, n):
    """How many of an item, as the pages show it. Honey is short, so a box you type in never starts from this."""
    return short_honey(n) if item == "Honey" else f"{n:,}"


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
            parts.append(f"{via_shop:,} from the Royal Jelly Shop for {short_honey(honey)} honey")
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
    if days < 720:
        return f"{days / 30:.0f} months"
    return f"{days / 365:.0f} years"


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
