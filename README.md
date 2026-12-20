# Bee Swarm Simulator Crafting Tracker

A desktop tracker for crafting Bee Swarm Simulator gear. Pick the items you're going for, keep your
inventory up to date, see every Blender recipe with pictures, and get a step-by-step craft plan.

Goals you can choose from: Gummy Boots, Tide Popper, Dark Scythe, Gummyballer, Gummy Mask,
Demon Mask, Coconut Belt and the Planter of Plenty.

## Run it

Needs Windows and Python 3 (Tkinter is included). No other packages are needed.

```powershell
pythonw bss_tracker.py
```

`pythonw` starts it without a terminal window (`python` works too, but keeps a terminal open). For a
double-click shortcut, point a Windows shortcut at `pythonw.exe` with `bss_tracker.py` as its argument;
`bss_icons/bss_tracker.ico` makes a good icon.

## Pages

- **Goals**: choose your goals; honeycomb progress for each one, including the 250-quest
  requirements for the Tide Popper (Bucko Bee) and Dark Scythe (Riley Bee), and an estimate of how
  long each goal will take at the rate your scans show you gathering.
- **Inventory**: type what you own; shorthand like `2.38T` works and changes save on their own.
- **Recipes**: all 20 Blender recipes with pictures, how many you can make, and what a goal still needs.
- **Craft plan**: what you can craft right now with what you own, what to blend, in order, the raw materials still to collect, and the cheapest
  way to buy what can be bought: tickets go first to things only tickets buy (Stingers, Magic Beans,
  Gumdrops), leftover tickets to Royal Jelly, and the rest of the Royal Jelly is priced on the Royal
  Jelly Shop's rising honey price. You can also buy Gumdrops with tickets instead of blending them.
- **Quests**: checklists for the Black, Mother, Panda, Science and Spirit Bear questlines and Onett's
  Star Journey, plus counters with milestones for quest givers that never run out (Brown Bear,
  Bucko Bee, Riley Bee, Polar Bear, Honey Bee).
- **Scan**: reads your inventory with Windows' built-in text recognition. A whole-inventory scan
  opens your inventory if it's closed, moves the pointer onto the item list, scrolls it for you, takes a screenshot of every screen and shows what it found
  before changing anything. Honey is read from the counter at the top centre of the screen. Counts
  it isn't sure of are read again more closely; the review lists the values to check first, then
  what changed. Press F8 (or another key you choose) in the game to scan without switching windows.
  Scan history shows what changed between the scans you saved.

Scrolling works with a mouse wheel or a two-finger trackpad swipe.

Keyboard: Ctrl+1 to Ctrl+6 switch pages, Ctrl+K jumps to any item, Alt+Left/Right go back and forward.

## Files

| Path | What it is |
| --- | --- |
| `bss_tracker.py` | The tracker |
| `bss_ocr.ps1` | Windows OCR script (the tracker rewrites it next to itself when needed) |
| `bss_icons/` | Item pictures, 24, 40 and 80 px |
| `tools/get_icons.py` | Downloads missing item pictures from the wiki |

Your own numbers are saved to `bss_progress.json` and scans to `bss_scans/`; both are ignored by git.

## History

The commit history keeps each version: v1 (the original two-goal tracker), v3 (redesign, pictures,
OCR scan), v4 (choose your goals, six new items, whole-inventory scan), v5 (ticket shopping,
quest checklists, honey counter reading) and v6 (scan history, time-to-goal estimates, craft now,
closer re-reading of unsure counts).

Recipes and item pictures come from the [Bee Swarm Simulator Wiki](https://bee-swarm-simulator.fandom.com/).
Bee Swarm Simulator is a Roblox game by Onett; this project isn't affiliated with it.
