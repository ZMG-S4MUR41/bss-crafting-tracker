"""Bee Swarm Simulator crafting tracker: Tide Popper and Gummy Boots.

Run:  python bss_tracker.py
Type your current inventory into the boxes, then press Calculate.
Your numbers are saved to bss_progress.json next to this file.
Honey accepts shorthand like 2.38T, 150B, 25M or 2,378,764,222,550.
Recipes come from the Bee Swarm Simulator wiki (December 2026).
"""
import json
import tkinter as tk
from collections import defaultdict
from pathlib import Path
from tkinter import ttk, messagebox

SAVE_FILE = Path(__file__).with_name("bss_progress.json")

# Blender sub-recipes: item -> ingredients per 1 crafted
RECIPES = {
    "Blue Extract": {"Blueberry": 50, "Royal Jelly": 10},
    "Red Extract": {"Strawberry": 50, "Royal Jelly": 10},
    "Glitter": {"Moon Charm": 25, "Magic Bean": 1},
    "Moon Charm": {"Pineapple": 5, "Gumdrops": 5, "Royal Jelly": 1},
    "Gumdrops": {"Pineapple": 3, "Strawberry": 3, "Blueberry": 3},
    "Swirled Wax": {"Hard Wax": 3, "Soft Wax": 9, "Purple Potion": 6, "Royal Jelly": 3333},
    "Hard Wax": {"Soft Wax": 3, "Enzymes": 3, "Bitterberry": 33, "Royal Jelly": 33},
    "Soft Wax": {"Honeysuckle": 5, "Oil": 1, "Enzymes": 1, "Royal Jelly": 10},
    "Enzymes": {"Pineapple": 50, "Royal Jelly": 10},
    "Oil": {"Sunflower Seed": 50, "Royal Jelly": 10},
    "Purple Potion": {"Red Extract": 3, "Blue Extract": 3, "Glue": 3, "Neonberry": 3},
}

TARGETS = {
    "Gummy Boots": {
        "Honey": 100_000_000_000, "Glue": 500, "Glitter": 250, "Red Extract": 250,
        "Blue Extract": 250, "Satisfying Vial": 1, "Motivating Vial": 1,
    },
    "Tide Popper": {
        "Honey": 2_500_000_000_000, "Blue Extract": 1500, "Stinger": 150,
        "Tropical Drink": 150, "Swirled Wax": 75, "Super Smoothie": 50, "Comforting Vial": 3,
    },
}

# Inventory read from the game on 2026-12-18
DEFAULT_INVENTORY = {
    "Honey": 2_378_764_222_550, "Blue Extract": 363, "Red Extract": 279, "Glitter": 127,
    "Glue": 510, "Stinger": 229, "Tropical Drink": 164, "Swirled Wax": 28,
    "Super Smoothie": 52, "Comforting Vial": 4, "Satisfying Vial": 1, "Motivating Vial": 1,
    "Purple Potion": 114, "Hard Wax": 50, "Soft Wax": 260, "Moon Charm": 1452,
    "Gumdrops": 2953, "Magic Bean": 219, "Oil": 199, "Enzymes": 138, "Royal Jelly": 16059,
    "Blueberry": 36840, "Strawberry": 6665, "Pineapple": 50658, "Sunflower Seed": 33879,
    "Bitterberry": 10468, "Neonberry": 295, "Honeysuckle": 2574,
}

SUFFIXES = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12, "Q": 1e15}


def parse_number(text):
    """Turn '2.38T', '150b', '1,500' or '' into an int. Raises ValueError if invalid."""
    t = text.strip().replace(",", "").upper()
    if not t:
        return 0
    if t[-1] in SUFFIXES:
        return int(round(float(t[:-1]) * SUFFIXES[t[-1]]))
    return int(t)


def short_number(n):
    for suffix, size in (("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if n >= size:
            return f"{n / size:.2f}{suffix}"
    return f"{n:,}"


def plan(inventory, target_names):
    """Use what you own first, craft the rest, and return (crafts, raw shortfall)."""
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
        if item in RECIPES:
            crafts[item] += amount
            for ingredient, per in RECIPES[item].items():
                need(ingredient, per * amount)
        else:
            short[item] += amount

    for name in target_names:
        for item, amount in TARGETS[name].items():
            need(item, amount)
    return dict(crafts), dict(short)


class TrackerApp:
    def __init__(self, root):
        self.root = root
        root.title("BSS Crafting Tracker")
        root.geometry("980x640")

        self.entries = {}
        self.target_var = tk.StringVar(value="Both")
        self.bucko_var = tk.BooleanVar(value=False)

        left = ttk.Frame(root, padding=8)
        left.pack(side="left", fill="y")
        right = ttk.Frame(root, padding=8)
        right.pack(side="right", fill="both", expand=True)

        ttk.Label(left, text="Your inventory", font=("Segoe UI", 12, "bold")).pack(anchor="w")

        # Scrollable list of entry boxes
        canvas = tk.Canvas(left, width=300, highlightthickness=0)
        scrollbar = ttk.Scrollbar(left, orient="vertical", command=canvas.yview)
        form = ttk.Frame(canvas)
        form.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=form, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="y", expand=True)
        scrollbar.pack(side="left", fill="y")
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))

        inventory = self.load()
        for row, item in enumerate(DEFAULT_INVENTORY):
            ttk.Label(form, text=item).grid(row=row, column=0, sticky="w", pady=2, padx=(0, 8))
            entry = ttk.Entry(form, width=18)
            entry.insert(0, f"{inventory.get(item, 0):,}")
            entry.grid(row=row, column=1, pady=2)
            self.entries[item] = entry

        controls = ttk.Frame(right)
        controls.pack(fill="x")
        ttk.Label(controls, text="Goal:").pack(side="left")
        for option in ("Gummy Boots", "Tide Popper", "Both"):
            ttk.Radiobutton(controls, text=option, value=option, variable=self.target_var,
                            command=self.calculate).pack(side="left", padx=4)
        ttk.Checkbutton(controls, text="250 Gifted Bucko quests done", variable=self.bucko_var,
                        command=self.calculate).pack(side="left", padx=12)
        ttk.Button(controls, text="Calculate", command=self.calculate).pack(side="right")
        ttk.Button(controls, text="Save", command=self.save).pack(side="right", padx=4)

        self.output = tk.Text(right, wrap="word", font=("Consolas", 10))
        self.output.pack(fill="both", expand=True, pady=(8, 0))
        self.output.tag_configure("h", font=("Consolas", 11, "bold"))
        self.output.tag_configure("ok", foreground="#1a7f37")
        self.output.tag_configure("bad", foreground="#c62828")

        self.calculate()

    def load(self):
        data = dict(DEFAULT_INVENTORY)
        if SAVE_FILE.exists():
            try:
                saved = json.loads(SAVE_FILE.read_text())
                data.update(saved.get("inventory", {}))
                self.bucko_var.set(saved.get("bucko_done", False))
            except (json.JSONDecodeError, OSError):
                messagebox.showwarning("Load failed", "Couldn't read bss_progress.json; using defaults.")
        return data

    def read_inventory(self):
        inventory = {}
        for item, entry in self.entries.items():
            try:
                inventory[item] = parse_number(entry.get())
            except ValueError:
                messagebox.showerror("Bad number", f"'{entry.get()}' for {item} isn't a number.")
                return None
        return inventory

    def save(self):
        inventory = self.read_inventory()
        if inventory is None:
            return
        SAVE_FILE.write_text(json.dumps({"inventory": inventory, "bucko_done": self.bucko_var.get()}, indent=2))
        self.calculate()
        messagebox.showinfo("Saved", f"Progress saved to {SAVE_FILE.name}")

    def write(self, text, tag=None):
        self.output.insert("end", text, tag)

    def calculate(self):
        inventory = self.read_inventory()
        if inventory is None:
            return
        goal = self.target_var.get()
        names = ["Gummy Boots", "Tide Popper"] if goal == "Both" else [goal]

        self.output.delete("1.0", "end")
        for name in names:
            self.write(f"{name}\n", "h")
            total_have = total_need = 0
            for item, amount in TARGETS[name].items():
                have = inventory.get(item, 0)
                fmt = short_number if item == "Honey" else (lambda n: f"{n:,}")
                done = have >= amount
                total_have += min(have, amount) / amount
                total_need += 1
                line = f"  {item:<16}{fmt(have):>12} / {fmt(amount):<10}"
                line += "  OK\n" if done else f"  need {fmt(amount - have)}\n"
                self.write(line, "ok" if done else "bad")
            if name == "Tide Popper":
                bucko = self.bucko_var.get()
                self.write(f"  {'250 Bucko quests':<16}{'done' if bucko else 'not done':>12}\n",
                           "ok" if bucko else "bad")
            self.write(f"  Overall: {total_have / total_need:.0%} of the materials\n\n")

        crafts, short = plan(inventory, names)
        self.write("Things to craft in the Blender\n", "h")
        if crafts:
            for item, amount in crafts.items():
                self.write(f"  {item:<16}{amount:>12,}\n")
        else:
            self.write("  Nothing - you have every crafted material.\n", "ok")

        self.write("\nRaw materials still to farm\n", "h")
        if short:
            for item, amount in sorted(short.items(), key=lambda kv: -kv[1]):
                shown = short_number(amount) if item == "Honey" else f"{amount:,}"
                self.write(f"  {item:<16}{shown:>12}\n", "bad")
            if "Glue" in short:
                self.write("  (Glue can't be crafted: farm the Glue Dispenser, Coco Crab or Stump Snail.)\n")
        else:
            self.write("  Nothing - you can craft it now!\n", "ok")
        if goal == "Both":
            self.write("\nAssumes you craft the Gummy Boots first.\n")
        self.write("Blender honey fees are not included.\n")


if __name__ == "__main__":
    root = tk.Tk()
    TrackerApp(root)
    root.mainloop()
