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
| `bss_tracker.py` | Starts the tracker |
| `bss/` | The tracker's code (see Code layout below) |
| `bss_ocr.ps1` | Windows OCR script. It's the only copy: edit it here, nothing rewrites it |
| `bss_icons/` | Item pictures, 24, 40 and 80 px |
| `tools/get_icons.py` | Downloads missing item pictures from the wiki |
| `tests/` | Tests (`python -m unittest`) |
| `old/` | Earlier versions, kept for reference. Run them from there, not from the main folder |
| `BSS_MACRO_PLAN.md` | Plan for the farming and quest macro |

Your own numbers are saved to `bss_progress.json` and scans to `bss_scans/`; both are ignored by git.

## Macro (in progress, simulator only)

The farming macro is being built in `bss/macro/` (plan: `BSS_MACRO_PLAN.md`). So far it only runs
against a simulator, never the game:

```powershell
python -m bss.macro check-routes
```

```powershell
python -m bss.macro dry-run --field Sunflower --minutes 20
```

`python -m bss.macro run --field Sunflower --minutes 10` runs it on the real game (Roblox in front;
click away from Roblox to stop it). It finds your hive slot itself (or pass `--slot`), and if Roblox
disconnects it reconnects, claims a free hive and carries on. While gathering it holds the mouse button
(`--no-click` to stop that) and puts the sprinkler (`--sprinkler 1`, or `off`) in the middle of the pattern.
Every field has a route there and back (most converted from Natro Macro's paths, see below); the ones checked in the game are listed in `BSS_MACRO_PLAN.md`. Walks follow your Haste stacks, read off the buff bar. `check-routes` validates every route file in `bss/data/routes/`. `dry-run` runs the whole loop
(travel, gather, walk back, convert, repeat) in simulated time and prints a timeline.

Routes and detectors say whether they were measured in the game (`measured` / `calibrated`).
Measured so far, on a 1920x1009 window at movespeed 27: `reset_to_hive`, `hive_to_ramp`,
`ramp_to_cannon`, `gtf_sunflower`, `wf_sunflower`, `ramp_to_hive`, the Sunflower field size, and the pollen, honey, hive-banner,
facing, cannon-prompt and hive-prompt detectors. The rest are still placeholders.

## Code layout

| Module | What's in it |
| --- | --- |
| `bss/paths.py` | Where files live (project folder, save file, pictures, scans, OCR script) |
| `bss/tracker/data.py` | Recipes, goals, quests, quest lines, shops, default inventory |
| `bss/tracker/planning.py` | Crafting maths: plan, shopping, craft order, gather rates, time to goal |
| `bss/tracker/ocr_parse.py` | Turning OCR text into items and counts; merging the screens of a scan |
| `bss/tracker/inventory_scan.py` | Opening, scrolling and screenshotting the in-game inventory |
| `bss/core/ocr.py` | Running `bss_ocr.ps1` through PowerShell |
| `bss/core/capture.py` | Screen capture, the Roblox window, mouse input |
| `bss/core/hotkey.py` | The global scan hotkey |
| `bss/ui/widgets.py` | Colours, fonts and small widgets |
| `bss/ui/app.py` | The window and its six pages |
| `bss/core/contracts.py` | Macro basics: key names, clocks, the key controller with stop, frames |
| `bss/core/input.py` | Real keyboard input (SendInput scancodes); only sends once armed, stops if Roblox loses focus |
| `bss/core/vision.py`, `bss/core/png.py` | Screen checks driven by `bss/data/ui_profile.json`; PNG reader |
| `bss/macro/` | Engine, tasks, movement, patterns, routes, simulator, dry run |
| `bss/data/` | Fields, routes, UI profile |

## Tests

```powershell
python -m unittest
```

The tests cover number parsing, planning, honey and count reading, and the OCR script. If
`tests/fixtures/local/` holds OCR results from your own scans, they also check those scans still read
the same way. Record them again with `python -m tests.scan_snapshot` after you change reading on
purpose. Those fixtures stay out of git because screenshots can show other players' names.

## History

The commit history keeps each version: v1 (the original two-goal tracker), v3 (redesign, pictures,
OCR scan), v4 (choose your goals, six new items, whole-inventory scan), v5 (ticket shopping,
quest checklists, honey counter reading) and v6 (scan history, time-to-goal estimates, craft now,
closer re-reading of unsure counts).

## License and credits

This project is under the GNU General Public License v3.0 (`LICENSE`), because it includes field paths
from [Natro Macro](https://github.com/NatroTeam/NatroMacro) by NatroTeam (GPL-3.0). They are kept apart in
`third_party/natro/` and `bss/data/routes/natro/`; `third_party/natro/README.md` says exactly what was taken.
The plan is to replace them with routes from a recorder of our own.

Recipes and item pictures come from the [Bee Swarm Simulator Wiki](https://bee-swarm-simulator.fandom.com/).
Bee Swarm Simulator is a Roblox game by Onett; this project isn't affiliated with it.
