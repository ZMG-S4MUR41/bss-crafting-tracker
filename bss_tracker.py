"""Bee Swarm Simulator crafting tracker.

Goals you can pick from: Gummy Boots, Tide Popper, Gummyballer, Gummy Mask, Demon Mask,
Dark Scythe, Coconut Belt and the Planter of Plenty.

Run:  python bss_tracker.py

Pages (sidebar, Ctrl+1 .. Ctrl+7, or Ctrl+K to search for anything):
  Goals       choose which items you're going for; honeycomb progress for each one
  Inventory   type what you own; changes save automatically
  Recipes     all 20 Blender recipes with pictures; click an ingredient to open its recipe
  Craft plan  what to blend, in order, what's still missing, and the cheapest way to buy it
              with tickets and honey
  Quests      questline checklists and counters for quest givers that never run out
  Scan        read your inventory with Windows OCR: one screenshot, or a whole-inventory scan
              that scrolls the item list for you and reads every screen. Honey is read from
              the counter at the top centre of the screen.
  Macro       what the macro does in the game, and starting it

Alt+Left / Alt+Right go back and forward, like a web browser.
Honey accepts shorthand like 2.38T, 150B, 25M or 2,378,764,222,550.
Your numbers are saved to bss_progress.json next to this file.
Item pictures live in bss_icons/ (Name_24.png, Name_40.png, Name_80.png).
Right-click any item picture to choose your own. Items without a picture show a hexagon with initials.
Recipes come from the Bee Swarm Simulator wiki Blender page (December 2026).
Only the Python standard library and Windows' built-in OCR are needed.

The code lives in the bss/ package (see "Code layout" in README.md); this file only starts it.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # find bss/ however the tracker is started

from bss.ui.app import main

if __name__ == "__main__":
    main()
