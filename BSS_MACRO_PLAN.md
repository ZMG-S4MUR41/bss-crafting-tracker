# BSS Tracker → Farming and Quest Macro: Plan

Status: planning only, no code written yet.
Sources: an analysis of `bss_tracker.py` and `bss_ocr.ps1`; NatroTeam/NatroMacro (main branch) and the OCR-fix PRs (NatroMacroDev #105, #121); revolutionmacro.com docs; Fuzzy-Team/Fuzzy-Macro's ARCHITECTURE.md.

---

## 1. Verdict

**It's possible, and it can work reliably, but not by stretching the current tracker as it stands.** The tracker already has about 30% of what a macro needs, mostly the hard "reading" part. What's missing is the "acting" part: keyboard input, movement, a state machine and recovery.

| Question | Answer |
|---|---|
| Can it be built? | Yes. Natro, Revolution and Fuzzy all use the same approach this would: screen pixels in, simulated keys out, no memory reading. |
| Will it work correctly? | Yes, as long as you copy Natro's discipline: reset to the hive before every trip, timed paths that adjust for movespeed, strict Roblox and Windows settings, and retries with longer waits each time. Paths that rely only on timing drift; that's the most common failure in every BSS macro. |
| Will it be efficient? | Only if you split vision into two speeds. Today one OCR call costs seconds: it starts a new PowerShell, makes 3–5 full-screen passes and round-trips PNGs through disk. That's fine for quests and inventory, but far too slow for movement. Real-time checks (backpack %, E prompt, health bar, disconnect, night) must be pixel or colour checks in Python, finishing in a few milliseconds. |
| Is OCR the right choice? | Yes, and here it's an advantage. In April 2026 a Roblox font change broke Natro's saved-picture text matching. The community "OCR fix" swaps those pictures for the same Windows OCR engine you already use. You'd be building on the approach that survived. |
| Rules | Onett has reportedly said gathering macros are OK while cheats are not. That comes second-hand via Dot Esports; I found no primary quote. Roblox's ToS bans exploits; input macros are a tolerated grey area. Stay pixels-in, keys-out: no memory reading, no client mods, no bundled FPS unlocker. |

**What makes yours different from Natro and Revolution:** neither one connects farming to crafting goals. Your tracker already knows which Blender or recipe inputs are missing (`plan`, `shopping`), and keeps scan history (`gather_rates`). The macro can choose fields based on that, and then measure real items per hour per field by OCRing the inventory before and after each session.

---

## 2. Reference designs: what to copy

| Idea | From | Use it? |
|---|---|---|
| Reset to hive before every task (Esc → R → Enter, confirm by empty health bar, walk to hive slot, confirm by picture) | Natro | **Yes, core.** This is what keeps timed paths from drifting over a long run. |
| Paths as data: go-to-field (`gtf-*`), walk-from-field (`wf-*`), go-to-quest-giver (`gtq-*`) as timed key holds in stud units | Natro | **Yes.** Store them as JSON or Python data, not code. |
| Movespeed adjustment: user enters base speed; distance is integrated over time with a high-precision timer; haste stacks are read from the buff bar | Natro `lib/Walk.ahk` | **Yes.** Start with base speed only; add haste stack reading later. |
| Gather patterns written against abstract directions, with size, width, rotation and invert settings | Natro (12 patterns), Revolution | **Yes.** Start with Snake, Squares and Stationary. |
| Separate background watcher process (backpack, death, night, disconnect) plus a heartbeat watchdog | Natro | **Yes**, as threads at first. |
| Reading quests: open the quest log, find the giver, read the title, look up a hardcoded objectives table, sample objective bar colours | Natro (pictures) / OCR fix (OCR) | **Yes, the OCR version.** You already have most of the OCR pipeline. |
| `quest_planning.py` (objective → action) kept separate from `quests.py` (doing it); recheck progress every N minutes; unreadable progress counts as unfinished | Fuzzy Macro | **Yes.** It's a clean split, and it's Python. |
| GUI in a separate process from the macro loop, joined by queues | Fuzzy | Optional. Your thread, queue and `after` pattern is enough at first. |
| Reconnect via deep link `roblox://placeID=1537690962`: private server → backups → public | Natro | **Yes**, in a later phase. |
| Neural token detection, "AI Gather" token chasing (ONNX, GPU) | Revolution | **No, at least not for now.** Big effort (training data, models, heavy GPU and CPU use). Patterns plus sprinkler drift correction cover most of the benefit. |
| Discord webhook with hourly honey graph | Natro, Revolution | Done: `webhook.py`, `chart.py`. |

---

## 3. Current tracker: keep or build

**Reuse:**
- `ScreenDriver`: GDI capture, per-monitor DPI awareness, finding the Roblox window, mouse input (L1306).
- `HotKey`: global start and stop (L1567).
- `changed_fraction`: cheap check for whether the screen changed (L1416).
- `read_honey`: honey gain while converting, and honey per hour (L633).
- `_ocr_number` / `_ocr_count` / `ALIASES` fuzzy item matching.
- Inventory auto-scan: before and after drop counts (L1463–1559).
- `QUESTLINES`: quest names per giver, which become the keys of the objective table (L144).
- The worker-thread, `queue` and `root.after` UI pattern.
- `gather_rates` and the history in `bss_progress.json`.

**Missing (needs building):**
- **Keyboard input.** There is none today. Use `SendInput` with `KEYEVENTF_SCANCODE`, because Roblox ignores many virtual-key events. Key holds need precise timing (`time.perf_counter` plus spin-wait).
- Camera control (`,` `.` `PgUp` `PgDn` / `I` `O`) and hotbar keys (1–7).
- Fast pixel and colour checks on `grab()` buffers. Adding `numpy` is strongly recommended.
- A persistent OCR service: no process start per call, small crops only, one pass by default.
- Field, hive, cannon and quest-giver path data, and pattern definitions.
- A quest objective table: quest name → [(Collect, field, colour, amount) | (Kill, mob, n) | (Token/Item, …)].
- A state machine, a scheduler, and recovery (reset, stuck detection, disconnect, reconnect).
- A settings check (read Roblox `GlobalBasicSettings_*.xml` the way Natro does).

**Watch out for: the `bss_ocr.ps1` overwrite.** This was checked on 2026-12-20 against every version in this folder.
- The overwrite code is still there. Every OCR runner compares `bss_ocr.ps1` with the `OCR_PS1` string inside the `.py` and rewrites the file if they differ: `bss_tracker.py` L1083, L1125, L1158. v3, v4 and v5 do the same thing.
- **In this folder it's currently harmless.** The `.ps1` here matches what's inside v6 exactly, so nothing gets rewritten. The CRLF line endings don't matter.
- **It still bites in two cases:**
  1. Any change you make by hand to `bss_ocr.ps1` is reverted the next time OCR runs.
  2. Running an older version from this folder swaps the script to that version's copy (v5 differs by 1 line, v4 by 80, v3 by 97), and v6 swaps it back next time. `bss_ocr.ps1` is tracked by git, so this also shows up as unexpected changes in git.
- **Fix, planned for Phase 0:** the `.ps1` becomes the only source of truth and the embedded copy goes. Failing that, write the embedded copy to a temp file named after its hash, never to the shared file. Old versions belong in git history or a separate `old/` folder, not run from the same folder.

---

## 4. Target architecture

Phase 0 built the first part of this: `bss/core`, `bss/tracker` and `bss/ui` exist now. `core/input.py`, `core/vision.py`, `core/calibrate.py`, `data/` and `macro/` come in later phases. The tracker's pure code lives in `bss/tracker/` instead of `tracker/`.

```
bss/
  app.py              UI (current App, slimmed down) + Macro page
  core/
    capture.py        ScreenDriver (moved), window normalise, region grab
    input.py          SendInput scancodes, hold/tap, timed walk, camera, hotbar
    ocr.py            persistent OCR worker client (see below)
    vision.py         pixel/colour probes: backpack %, health, E prompt, night, disconnect, dialogs
    calibrate.py      one-time per-PC capture of probe points / reference colours
  data/
    items.py recipes.py questlines.py     (moved from the tracker)
    quests.json       objective table per quest
    fields.json       field list, colour, size, cannon/walk route ids, sprinkler spot
    paths/*.json      gtf / wf / gtq routes as [key, studs] sequences
    patterns/*.json   gather patterns in abstract directions
  macro/
    engine.py         state machine + scheduler loop, stop Event, heartbeat
    nav.py            reset_to_hive, go_to(field|giver), movespeed model
    gather.py         run pattern, sprinkler, exit on backpack % / time
    convert.py        go home, press E, wait until bag empty / honey stops rising
    quests.py         read quest log (OCR), planner: objective -> task, turn in
    drops.py          before/after inventory OCR -> items/hour per field
    recover.py        stuck/death/dialog closing, disconnect -> reconnect
  tracker/            existing parsing/planning functions (pure, testable)
```

**OCR service options, in order of preference:**
1. **Call WinRT `Windows.Media.Ocr` straight from Python** with the `winsdk` / `winrt` packages. This means no PowerShell, no disk round-trip, and an in-memory `SoftwareBitmap` built from `grab()` bytes. Expect roughly 30–150 ms per small crop.
2. **Run a long-lived `bss_ocr.ps1 -Serve`** that reads one JSON request per line from stdin and writes JSON to stdout. You pay the PowerShell and WinRT startup once. This keeps your stdlib-only approach.

Either way: crop first (quest panel, honey strip, dialog area). Make one plain pass by default, and fall back to the threshold masks only when the first read fails or doesn't match a known string.

**Speed budget per loop tick (target ≤ 50 ms):**
- `grab()` client rect: about 10–30 ms. Grab only the regions you need.
- About 10 pixel probes with numpy: under 1 ms.
- OCR runs only on events: opening the quest log, the end of a convert, every N minutes for honey, and before/after drop scans.

---

## 5. Macro loop (state machine)

```
START -> CHECK_SETTINGS -> RESET_TO_HIVE
RESET_TO_HIVE -> (scheduler picks next task)
   task = QUEST_CHECK | GATHER(field) | CONVERT | TURN_IN(giver) | COLLECT(dispenser) | DROP_SCAN
GATHER: go_to(field) -> place sprinkler -> loop pattern
        exit when backpack >= X% or time up or night/vicious (optional)
        -> walk back or reset -> CONVERT
CONVERT: at hive press E -> wait until backpack empty (pixel) or honey stops rising (OCR)
ANY STATE: background watcher sets flags -> death / disconnect / dialog / stuck -> RECOVER -> RESET_TO_HIVE
```

**How the scheduler picks the next task:**
1. A quest turn-in is ready.
2. A quest objective is unfinished: collect pollen in field X, kill mob Y, collect item Z.
3. A user goal from the tracker is short of an item, so farm the best field for that drop. Rank fields by measured items per hour from `drops.py`.
4. Default honey field.

Each task gets a retry limit (Revolution uses 5) and is skipped for the session after that.

---

## 6. Build phases (each one testable on its own)

### Progress (2026-12-20, branch `phase1/macro-core`)

| Phase | Status |
|---|---|
| 1 Input | ✅ Code done: `bss/core/input.py` sends scancodes with SendInput. It only sends after `arm()`, a focus guard stops it within about 10 ms if Roblox isn't in front, it releases all held keys on exit, and it has a 1 ms timer. **Never run against the game yet.** |
| 2 Vision | ✅ Framework done: `bss/core/vision.py` (swappable detectors with fallbacks), `bss/core/png.py`, and `bss/data/ui_profile.json` with **every value a placeholder** (`calibrated: false`). Still to do: the calibration wizard and labelled test screenshots of the current UI. |
| 3 OCR service | Not started |
| 4 Navigation | ✅ Framework done: `bss/macro/movement.py` (speed model, walking by distance, camera), `routes.py` (JSON routes covering walk, strafe-until, cannon, confirm), and 6 example routes, all `measured: false`. Still to do: measuring real routes in the game. |
| 5 One-field loop | ✅ Works in the simulator: `bss/macro/engine.py`, `tasks.py` (gather, convert, reset-to-hive recovery), `patterns.py` (snake, squares, corner_x_snake, stationary), and `python -m bss.macro dry-run`. Still to do: arming it against the real game, which needs calibration and measured routes first. |

**Measured in the game (2026-12-20, 1920x1009 window, hive slot 4, movespeed 27).** Nothing was spent, bought or crafted. Pollen was converted at the hive (allowed).

| What | Result |
|---|---|
| Input | Works in the game. Losing focus stops it (tested by clicking away mid-run). |
| OCR service | `bss_ocr.ps1 -Serve` in `bss/core/ocr_service.py`: startup about 2 s, then 25–100 ms per read. |
| Detectors | Calibrated: `backpack_pct` (reads the pollen text; 48 of 55 real frames, none wrong; a miss means "can't tell" and the macro polls again), `honey`, `hive_banner`, `facing_away_from_hive`, `cannon_prompt` (only "Red Cannon" text, never colour, because other players' hives show a trade-request E prompt in the same place). Still placeholders: `hive_prompt`, `health_empty`, `disconnected`, `in_field`, `scene_changed`. |
| `reset_to_hive` | Esc, R, Enter, wait, zoom out, then the new `orient` step turns the camera until it faces away from the hive (the camera direction after a respawn varies). 9 of 9 runs OK, 8.6–10.6 s. |
| `hive_to_ramp`, `ramp_to_cannon` | The ramp is to the left. Hop onto it, walk back until "Fire the Red Cannon" shows. 3 of 3 runs reached the prompt; E is only pressed after OCR reads it. |
| Cannon | Firing with no steering lands in a red/blue/white field by the 30-bee gate after about 4 s. Steering routes to named fields are still to do. |
| `gtf_sunflower` | Walk route from the ramp foot: lands in the middle of the field. Sunflower is 33 x 20 tiles. |
| Speed | 6.74 tiles/s on the ground at movespeed 27; hive pads are about 9.6 tiles apart. |
| `wf_sunflower`, `ramp_to_hive` | Walk back with a full bag. A reset empties the bag, so the macro only resets when walking back fails. The return lines up against the field's side wall, the ramp's side and your hive's wall (the "Make Honey" zone is 2.5–6.5 tiles out from it), then steps both ways until "Make Honey" shows. 3 of the last 4 returns in the live loop reached the pad; a failed one resets and goes on. |
| Live loop | `python -m bss.macro run --field Sunflower --slot 4 --minutes 10` ran reset → walk to Sunflower → snake pattern → walk back → convert, repeatedly, for up to 9 minutes. |
| Converting | Ends when the hive shows "To Make Honey, Collect Pollen From Flower Fields" (the bag is empty), or when the pollen counter reads empty. The counter often can't be read inside the hive, so the banner is the main signal. A 4.18M bag converted in under 3 s. |
| Disconnects | Roblox's "Disconnected" dialog (e.g. the 20-minute idle kick, error 278) is detected; the macro clicks Reconnect (found by reading the word), or starts the game with a roblox:// link if Roblox closed, waits for the HUD, claims the first free hive ("Claim Hive", E only on that text) and carries on with the new slot. Tested on a real idle kick: reconnected and claimed slot 6. A second kick (2026-12-21) reconnected but the scan missed the free hive: pushing along the ramp's side drifts the character outward, past the white pads where "Claim Hive" shows. The scan now squares up on the hive wall after the ramp and reads 3 tiles out. |
| Hive slot | `--slot` is optional: the macro walks the hive row once and reads "Make Honey" to find your slot. Pad k is about 9.6 x k - 5.6 tiles from the ramp's side. Last live run: 4 of 4 walks back reached the pad. |
| Getting home | A reset is the default way back (respawn at the hive, then convert). It drops what's in the bag, but bees that turn pollen into honey in the field keep the bag near empty (a 50 s test held 43k of 83.5M); the walk-back route is used only when the bag is at least 10% full. |
| Field check | The message feed names the field you gather in ("+18,237 Honey (from Dandelion Field)"); after the first cycle the macro reads it and, in the wrong field, resets and tries again. The feed is irregular, so "can't tell" carries on. |
| Gathering | The left mouse button is held during each pattern cycle (the tool swings; this tool also turns pollen into honey). The sprinkler (hotbar 1) goes in the middle of the pattern. |
| Fields done | Sunflower (walk), Dandelion (walk; walk-back lines up on its end wall), Mountain Top (Red Cannon, glide at 0.5 s; steering only moves the landing within the field). All three checked live with the field read from the feed. |
| Still to do | Walking routes out to the other 14 fields and their sizes. |

**Natro paths and walking home (2026-12-21, hive slot 6, movespeed 27).** No resets on the way home; nothing spent.

| What | Result |
|---|---|
| License | The project is GPL-3.0 for now so it can use Natro Macro's field paths (`third_party/natro/`, credited there). A route recorder of our own is the planned replacement. |
| Converted paths | `tools/natro_convert.py` turns Natro's 34 gtf/wf paths into `bss/data/routes/natro/`, plus 12 cannon versions (`gtf_<field>_cannon`). Own route files of the same name win. E is pressed only on a read prompt ("Fire the Red Cannon", "Enter the Portal"). |
| Walking home | Every field's way back comes up against the hives, goes out 3.2 tiles and along the row until your own pad's prompt shows (`to_pad`, 2026-12-27: before that every way went on to the ramp first and back, 9 seconds more). If it doesn't: `hive_from_ramp` → `row_to_pad`: square up on the ramp's side 3.2 tiles off the hive wall (pushed from 4.5 the character climbs the ramp's foot and ends in the lane behind it, 2026-12-23), along the row, back into the hive wall, out 3.8 tiles, then step until "Make Honey" shows; if not found, `home_approach` once. If that fails, or the macro doesn't know where it is: `unstick` (each diagonal with jumps, for when the character is wedged) and `home_approach` again. A reset only after all of that. |
| Haste | `bss/macro/buffs.py` finds the Haste icon on the buff bar (every match above the cutoff in 2,364 saved frames was Haste) and reads its "xN" from digit templates (60 of 60 test icons right; OCR misread them). Walks look before each move; a cannon flight's timed steering doesn't wait for a look. |
| Checked both ways | All 17 fields. Walking: Sunflower, Dandelion, Mushroom, Blue Flower (home through the portal), Clover, Strawberry, Spider, Bamboo, Pineapple, Pine Tree, Pepper, Coconut (lands among the giant coconuts 2 of 2). Cannon (own routes wrapping Natro's flights): Cactus, Rose, Stump (2 of 2, 19 s; walking was 3 of 4 in 52 s), Pumpkin (the flight lands on the slope above the patch, then 10 tiles down: 3 of 3), Mountain Top. Pumpkin also ran in the live loop: 2 gather cycles, the feed named the field, walked home and converted both times. |
| Not checked yet | Claiming a free hive after a disconnect at the new scan line (3 tiles out): all other hives on the server were taken, so only "Make Honey" could be checked there (found at 50 tiles, as before). The facing check at night: the failures noted earlier were all taken while wedged away from the hive, where it can't work in any light; the colour was measured day and night. |
| Known problems | The message feed rarely names the field within 14 s of gathering, so the field check usually says "can't tell" and carries on. Field sizes for the Natro fields are unmeasured (patterns aren't checked against them). |

**Honey per hour and long gathers (2026-12-21 afternoon, hive slot 3 on a new server, movespeed 27).** Nothing spent or bought.

| What | Result |
|---|---|
| Honey per hour | `bss/macro/session.py` reads the honey counter (middle of 3 reads; a reading lower than the last or over 50% higher is a misread) at the start, after each convert, and when a gather ends or stays out. Each run is saved to `bss_macro_runs/run_<time>.json` and ends with a summary line. Sunflower: 987M per hour with a walk home every 15 minutes, **1.96B per hour** staying out (20-minute run). |
| Staying out | The tool turns pollen into honey as it gathers, so the bag sits at 0-5%. At the 15-minute mark a bag under 25% stays out gathering instead of walking home; at the run's end (`--minutes`) it stops where it is. Before, a gather that started near the end ran 15 minutes past it. |
| Drift (replaced, see below) | Timed key holds add up: after about 15 minutes the pattern had drifted off Sunflower sideways. `realign_<field>` routes run every 3 minutes: `realign_sunflower` walks into the left fence and 11 tiles back to the middle (4.7 s). With it, 20 of 21 minute checks read Sunflower (the other read nothing) and screenshots show the middle of the field. Sunflower has no fence front or back: the far side is a shop stall ("Open Shop", needs E, never pressed), the hive side is open. Other fields have no realign route yet. |
| Shop guard | A blind walk home (camera direction unknown at the start) walked into the Ticket Shop, which opens on contact with a buy button on screen. Nothing was bought. Now: (1) the hive banner also counts as "on the pad" (with a near-empty bag it shows instead of "Make Honey"), (2) until the camera has been turned by the macro (orient or reset) a lost character resets instead of walking blind, (3) `bss/macro/guard.py` reads the E prompt twice a second and on "Leave Shop" lets go of every key and the mouse and ends the run. |
| Hive slot | A new server gave a new hive (slot 6 became 3), so walks home to slot 6 found no pad. Pads are found by "Make Honey" or the banner; if the walk home still can't find the pad, the macro scans the hive row read-only for your own hive (free hives are passed by, E never pressed) and uses that slot from then on, before escape moves or a reset. |
| Haste | One look can miss the icon behind field effects (6, 0, 6 within seconds). The speed changes only when two looks in a row agree: 122 changes in 37 minutes became 72 in 25. |
| Honey reading | The tracker and the macro accept `;` `'` `` ` `` between digit groups (Windows OCR read "4;304'698'956'963"). |

**Natro's navigation, your own patterns, quests (2026-12-21 night to 22, hive slot 3, movespeed 27).** Nothing spent or bought; no quest accepted or turned in.

| What | Result |
|---|---|
| Travel | All 17 fields go by Natro's own paths, by cannon and parachute where Natro has them (`move`: cannon or walk). An independent simulation of the `.ahk` files found all 17 walking paths identical, and every cannon flight 100-250 ms late (one wait counted twice, slow double spaces): Cactus ended on the grass between Cactus and Pumpkin. Fixed to within 5 ms; Cactus then landed inside the field. `natro_ramp` backs up 10 tiles and pushes 4 further into the ramp than Natro: a walk home can end anywhere on the pad, not only at the spawn point. The search for the cannon prompt steps back up to 9 times, as Natro's does. |
| Hive claiming | `natro_claim`: Natro's look at the six slots from the spawn point and its walk to a free one; E only on "Claim Hive"; `claim_hive` (the row scan) if that fails. **Unit-tested only**: it needs a fresh join to see it in game. |
| Your own patterns | `bss/macro/ahk.py` runs Natro `.ahk` patterns itself: loops, sums, helper functions, camera turns. Movement, jump, camera, zoom and key 1 only; anything else is refused at import. All 26 patterns in the user's Natro folder import. `import-natro` also takes each field's setup, and Natro's picked fields win over its per-field defaults. |
| Patterns and the sprinkler | Natro patterns walk into a wall to line up and carry on from there. In Rose one crept past the end of its wall and slid down a ramp; in Mushroom it left the sprinkler and a planter for the far corner, into the giant mushroom's stem. Now rounds go round the sprinkler, and its spot is moved in just far enough that a round fits the field. `Track` counts steps, glances for the Saturator (0, 216, 255) between steps, searches wider the longer it is unseen, and each round ends with a walk back to its start. Patterns that need their wall (Bamboo, Blue Flower, Mountain Top, Strawberry setups) are only put right just after a glimpse. |
| One sprinkler, on the field | Slot 1 is pressed once; a second time, at the same place, only when the sprinkler can't be seen from six places round it (the game refuses a second one there and says so). The game itself says when it can't stand there ("You must be standing in a field to build a Sprinkler."): only then it looks round again for the middle, knowing that it stands beside the field, walks there and presses again. Refused there too (or when it can't look round), the character moves 8 tiles over and presses again, then 11 in a circle, up to 13 spots, then gives up and comes again. "Cannot place sprinklers this close to eachother." means one is still standing from the last visit, which is then the landmark. The feed's field names are read every round. Position from one screenshot: `y = 15.9 - 4159 / (screen y - 242)` tiles at 1920x1009, zoomed out and with the camera level (`camera.py`, `Walker.level()`), about half a tile accurate. A sprinkler that looks too wide for its place tells how much closer something has pushed the camera (beside the middle of the picture it looks up to 1.4 times as wide anyway, which is reckoned with). |
| Quests | `quests.py` reads the game's quest menu (all of it in about 19 s; during gathering it stops at the quest being worked on). No table of quests: field, colour, mob and progress come from the wording. Live: 10 quests read, giver of story quests from the tracker's questlines. Scorpions 0/8 to 6/8 in the first run. |
| Choosing the field | Mobs: the fields they guard, left alone until they respawn. Petals of a colour: the field with that colour most often (wiki chart). No spawn rate of blooms per field is published, so "any petals" is the user's pick (`bloom_field`). |
| Not in a field | No sprinkler in sight, no field in the feed and an empty bag, five looks running: the task fails and tries again. One look isn't enough: the tool empties the bag to 0 in mid-field. Another field in the feed counts only when this one isn't named too: bees bring pollen from the field next door (Cactus and Pumpkin). |
| E and items | A review found E pressed for "Make Honey" when the prompt couldn't be read: now only on the words themselves. The sprinkler key can only be slot 1 or off, whatever the settings file says: slots 2-7 hold items. |
| Every field, short runs (2-4 min) | One sprinkler standing and the character round it in all 17: Rose, Mushroom, Pumpkin, Pine Tree (crowded, sprinkler seen in 1 of 2 rounds), Spider, Bamboo, Clover, Blue Flower, Stump, Sunflower, Mountain Top, Pepper and Cactus at the first try; Strawberry, Pineapple, Dandelion and Coconut after the two fixes below. The feed named the right field in all but Pumpkin and Pepper, where it named none. |
| Camera at the hive | Trips set off the wrong way because a doubtful direction was believed. Zoomed out the camera sits inside the hive: near-black fills 0.55-1.0 of the view the right way (the honeycomb's bright side can take the rest) and 0.06 at most any other way. The way that clearly stands out is taken; from the pad's outer edge, where none does, honey is made and a reset puts it right (until 2026-12-24 it first stepped up to the wall, which was walking with an unknown camera). At a run's start the camera is levelled before that: left tilted up it sees the night sky, as dark as the inside of the hive. Levelling itself failed two times of five on 2026-12-23 and left the camera 15 degrees too steep: the game adds up the presses of a frame, and the last press up swallowed the first one down. Now there is a pause between them. |
| Leaving a field | Natro's ways home count on starting at the setup's sprinkler spot. From 8 tiles beside it the way home from Rose went over the field's edge, and no fallback worked from there (5 minutes, then a reset). Now it walks back to that spot first. |
| Things in the way | Trees stop steps that are counted all the same. In Coconut a palm took 7-9 tiles, and walking "back" by the count went over the open edge twice. Now the last round seen to its end says where a round really ends. 7 of 7 rounds stayed on the field. |
| Making honey | Every trip home was cut short after a second: the empty-bag banner was also recognised by the words "Make Honey", which the E prompt itself shows. Now it waits for the banner's own words or an empty bag, and "Stop Making Honey" is known (never press E on it). After Pine Tree: 15.5 s and about 520M honey instead of 1 s. |
| Round trips | Out, gather, home, next field in one run: Rose, Pumpkin, Stump, Mushroom, Cactus, Coconut, Pine Tree and Pineapple, 8 of 8 home without a reset (one reset at the start: the run before was stopped in mid-field, so the camera's direction was unknown). |
| Black Bear's alcove | Sliding past the ramp's end lands beside Black Bear, where the way back to the hives is blocked by the ramp: `leave_alcove` (out 32 tiles to the end of the lane, right 36, then `home_approach`). Its first version, right 22 tiles, got home twice without a reset, then ended in front of the ramp and climbed it again (2026-12-23); the new way was walked once by hand. |
| Macro page | The tracker has a page for all of this: field or quests, quest order, patterns, start. |
| Middle of the field (2026-12-24) | One flight to Pumpkin ended anywhere from Cactus to the slope behind it, so counted steps put the sprinkler on the edge. Now `bss/data/field_maps.json` holds a map of each of the 17 fields with the lawns and walls round it, made from 380 pictures, and `bss/macro/outline.py` tells where the character stands by laying what two or four pictures show over it (`bss/macro/middle.py` decides and walks there). The flowers, a tile apart, also tell how close a wall has pushed the camera. Tried on 94 looks in 16 fields, each with a map made without its own visit: 84 sure, half of them to within 0.5 tiles and all to within 2.1; the method before it was sure in 56 and up to 7.8 off. Coconut's map comes from nine pictures only. Still to be watched in the game. |
| Middle of the field on a full server (2026-12-24) | In Pine Tree three looks weren't sure and led onto the grass towards Pumpkin; the sprinkler was refused five times and then stood just inside the edge. See-through domes, bees and players hide the ground, which looked like the walls far outside the field, and every look began from nothing. Now a look that isn't sure is read again as one with part of the ground hidden (`outline.crowded`), what is known of each place is kept from look to look, the maps of Pine Tree, Pumpkin and Cactus go on with each other's, and a refusal rules out the places inside the field for one more look (`middle.beside`). On the 94 looks with made-up domes and bees laid over them: 46 sure instead of 28 and 4 instead of 31 more than 5 tiles off; without them the 82 sure ones stay as they were and 2 more are sure. Not yet seen in the game on a full server. |
| Haste | Its icon turns see-through as it runs out and then read as no Haste: in 231 of 505 pictures. Walks went up to 60 % too far (Bamboo's way home failed twice). Now each strip of the icon may match the full or the see-through look (`buffs.py`). After it, five ways home of five worked. |
| Keys, death, hand-in | In the game: F6, F7, F10; a death in Coconut (Coconut Crab) was noticed at once and the run went on from the hive 7 s later; Beetle Brew handed in to Polar Bear and counted by the Quests tab. Leaving Coconut when the crab comes, and staying away for 2 hours, came after that (`crab.py`): tested offline only. |

**Auto-quests, dispensers, Ant Field, gather times (2026-12-22).** Built against Natro's code, by simulation and with a made-up game; then every way was walked in the real game with E off, only reading the prompts. The blueberry and strawberry dispensers were then collected from, once each. Then a whole auto-quest was done with Bucko Bee. Then one Ant Challenge for a Bucko Bee quest. **A Gumdrop and a field booster have not been tried yet.**

| What | State |
|---|---|
| Paths | Natro's ways to the six quest givers, the blueberry, strawberry, glue and ant pass dispensers and the three field boosters (`gtq_*`, `gtc_*`, `gtb_*`), converted like the field paths. Simulated against the `.ahk` files: same directions, distances and jump times. Ways that start straight from the pad line up on the hive wall first (`pad_square_up`). |
| Way home | Natro has none from these places: it resets. So does the macro, with the bag emptied first; only Black Bear has a walk (`leave_alcove`). Walks home from Bucko and the blueberry dispenser may be possible through the blue building's portal: to be measured in game. |
| Talking | `errands.py`: E only on "Talk to <that giver>", then through the dialog as Natro does, read before every click; a dialog asking for tickets, honey or Robux isn't clicked. Twice over: hand in, take the next. Then the quest menu is read again; no new quest there means 10 minutes' wait. |
| Quests | `quests.py` also knows ants, tokens, goo and boosters, and when a quest is finished. Of 114 repeating quests (Natro's lists, Brown Bear's from the wiki) only Bucko's and Riley's Picnic stop, at "Feed 25 Blueberries": left to the player and said so. An objective without progress in two stays is set aside for an hour. |
| When a goal is done (2026-12-23) | `QuestWatch`: the quest menu stays open during a stay for a quest, and a thread of its own reads the quest's boxes every 4 s (a picture and OCR, no input; about 0.4 s). Two looks in a row that say so end the stay between two steps, with the camera turned back and the menu closed. A box with red in it is never done, whatever the text reader made of it. In the game: open for 20 minutes in Pine Tree, the list stayed where it was put while the numbers changed. |
| Handed in (2026-12-23) | A talk about a finished quest is noted in `bss_macro_state.json`. The next good look at the quest menu settles it: none of that giver's quests is finished any more, and either the next one has something left to do or he has none. Then `handed_in` is logged and `bss_quests_done.jsonl` gets a line for the tracker's Quests tab. Still finished: not handed in. Can't tell: at the next look. A talk in an earlier run counts for 15 minutes only, because after that you may have handed the quest in and counted it yourself. |
| Long stays (2026-12-23) | With nothing to do for a quest the macro gathered 45 minutes in the chosen field without another thought. Now it goes by the times it knows, every 3 minutes: a mob is back, a trip is possible again, a field that failed gets another try. A dispenser that is ready ends any stay for a quest after 10 minutes in the field. |
| Camera at the hive, dusk and dawn (2026-12-23) | The inside of the hive wall is one flat colour, but not always near-black: at dusk it goes up to (55, 47, 72), and the right way was then passed over (two starts out of two lost). `flat_fraction` takes whichever dark colour fills the view: 1.0 the right way by day, at night and at dusk, 0.85 at most beside it. When the row shows no hive although the character stood on its own pad, it resets and looks again instead of ending the run. |
| Start beside the pad (2026-12-24) | The dark view tells the way from the middle of the pad only. Now the camera first turns round once, and the edges of the honeycombs tell it (`facing.py`): a third of them run along the wall, and toward which point of the picture they run depends on nothing but the camera's direction and tilt. That works on the pad's edge, between pads and up to about 12 tiles from the wall. So a run started beside the pad walks home instead of resetting, and a reset after which the dark view doesn't tell isn't followed by a second one. While the hive's slot isn't known, that way home walks along the row for it first. Before any reset on the own pad honey is made of the bag. The dark view is believed on the own pad only: 7 of 100 places in the fields have one way as dark. So a reset looks round only once the pad is seen, for which it waits up to 14 s. 33 places in stored pictures, from each of the eight ways: right 240 times, never wrong, nothing 24 times (then the dark view decides, as before). None of 100 places in the fields was taken for the hives. Something held the camera at half its distance in those pictures; at the full one it is checked with drawn hives only and still to be seen in the game. |
| Strawberry's way home (2026-12-24) | It once ended at the white fence behind the Mushroom Field: Natro's 15 tiles back along the platform beside the field end less than a tile past it (films of 5 walks), so one that came out one Haste stack too short pushed against its side instead of stepping right. Now 18 (`wf_strawberry.json`); behind it about 8 tiles are free. Not yet walked. |
| Hive balloon (2026-12-24; seen in the game: used up in 98 s, 14B honey) | The macro left the hive as soon as the bag was empty, often after a second, so the balloon was never used up and there was no Balloon Blessing. Now `ConvertTask(balloon=True)` stays: done at the banner, at the feed's "The hive balloon granted you... / refreshed your Balloon Blessing!" (`blessing_in`), or when the pad has shown no prompt for 8 s. It gives up without failing after 10 minutes (as Natro), when the honey stands still for 45 s, or at the run's end; the rest stays in the balloon. E only on "Make Honey" read twice in a row while "Stop Making Honey" isn't there, three times at most. A stay in one field with a near-empty bag goes home for it when the last time was 45 minutes ago. Setting `balloon`, on by default. Before trips and resets only the bag counts. Tested with a made-up pad only; still to be seen in the game: the banner after the balloon, the feed's message as the text reader gives it, and how long the balloon takes. |
| Quests first (2026-12-24) | In a 13-hour run both quests on the list were handed in at midnight; the givers' next ones have other names, so with "Leave every other quest alone" the macro stood in the chosen field for ten hours. Now a switched-on giver's present quest always counts, in the place of his entry on the list (`quests.rank`). The chosen field is only for waiting, and the log says for what (`quests.waiting`, from the same rules as `choose`). Mobs that are back come before gathering; a colour has other fields when its best one is blocked; an unreadable menu is looked at three times; an objective without progress gets one stay more when there is nothing else to do and nothing to wait for. Quest work and converting rest and try again instead of being left out for good after 12 and 3 failures, and what keeps failing for a quest is tried every hour at least. A simulated night also showed that a quest coming round again was taken for one without progress. Tested with 13 simulated hours; not yet seen in the game. |
| Wealth Clock (2026-12-24) | Collected like the free dispensers, every hour, off until switched on (`dispensers.wealth_clock`). Natro's way there (`gtc_clock`, `gtc_clock_cannon`; the flight is Brown Bear's), simulated against the `.ahk` file. In the game, by cannon: there in 21 s, the prompt says "Use the Wealth Clock" (E not pressed yet). E only on one with "Wealth" or "Clock" in it and no price. It goes first when several are ready. Home by a reset, as from the other dispensers. After a rejoin the game starts its hour again (wiki): one trip in vain, which reads the time left. With two dispensers ready, a stay now ends for the one that is then collected; before, the other one was taken for one nobody collects. Not yet tried in the game: first the way with E off and the prompt's text, then one collection. |
| Machines of Beesmas (2026-12-25) | Nine that ask for nothing (`errands.MACHINES` and the wreath), each off until switched on (`settings["beesmas"]`). Natro's ways there and its walks over what they drop (`gtc_*`, `gtc_*_after`). On 2026-12-25 all nine ways were walked and all nine prompts read in the game: eight said their text from before the quest and were taken as not unlocked, the wreath said "Admire the Honey Wreath". The wreath was collected from that night: E on "Admire the Honey Wreath", 30 minutes until the next time, home by `leave_alcove`. The texts of the other unlocked ones are still guesses: any verb is fine, but the machine's own word must be in it, and a price, a number or another place's word means no E. Its text before the quest is done (wiki), no prompt at all, or one that E doesn't change: "not unlocked yet?", said once, and left alone for 2 hours; in a run on quests one whose quest is still in the menu isn't walked to. All that are ready are collected in one go. They end a stay only after 30 minutes of being ready. Simulated for a day by cannon at movespeed 29: 95 % of the time in the field with the clock and Ant Pass, 92 % with eight machines as well (90 % if each called at once). The wreath (every 30 minutes, 43 s) would have cost the most, so it never calls: `WreathTask` goes just before the honey is made, with half a bag or more, and walks home round the open side of the cannon (`leave_alcove`), as a reset would lose the bag. Natro's own way back ended on the cannon's platform both times it was tried. |
| Counting what the Stockings and Candles gave (2026-12-26, not yet tried in the game) | The things lie on the ground, and nothing said whether the walk over them got all. `drops.FeedWatch` reads the message feed from before E until the end of that walk, `drops.Drops` counts the lines that name the machine as their source (or none, when read twice). `errands.json`, `drops`, has what is expected: 3 items from the Stockings, 3 waxes from the Candles (search excerpts of the wiki). Fewer seen: the same walk once more, never a third, no second E. Events `picked_up` and `picked_short`; Feast, Samovar and Lid Art only log what was seen. Each OCR worker now has a temp folder of its own: their masks had the same file names, and two that read at once could spoil each other's. Still to be seen in the game: how the lines are worded (`(from Stockings)`? the Beequip?), whether the same item twice counts up in one line or makes two, how long the things stay on the ground (the second walk ends about 16 s after E), and whether the walk passes over all three. The log has the new lines as read (`feed`) until the place's `seen` is filled in. |
| Vicious Bee (2026-12-26) | `vicious.py`, off until switched on (`settings["vicious"]`). The lookout tells the night by two greens of the ground (a tenth of the lower half: 456 of 630 stored pictures from fields at night, none of 4,690 by day; the hive's wall doesn't tell), every 8 s and with a picture it takes anyway. Two looks in a row end a stay, not one for another quest unless `during_quests`. With the bag emptied it goes to Natro's six fields as far as the hive has the bees for them, home after each, until 5 minutes after dusk. Natro's search ways left the mapped field in Spider and Cactus, so they go round the field's middle and are narrower there. The feed says where the bee attacks and when it is over (`ViciousWatch`, once a second); then Natro's small square. Killed once, it goes back once. No item, no E. Tested with stored pictures and a made-up character only. Not yet tried in the game. |
| Beesmas quests take turns (2026-12-25) | They came after the givers' quests, which never run out, so they got next to no time. Now each kind gets half of the time in the fields (`tasks.took_its_turn`, `quests.shared`); what comes along in any field, like snowflakes, needs no turn. Finished ones are handed in to Bee Bear (`gtq_bee`) and the six givers with a route, also when the giver isn't switched on, but only those in `quests.FREE`: the others take stickers or berries, and the box that says so may not have been read. In the game: "Beesmas Begins" handed in at the first try, "The Basics of Beesmas" taken and seen in the menu. The quest menu is now read from its real top (its title shows over the first quest): it opens where it was left, one lost scroll made the reading begin in the middle, and the quests above counted as gone. Most Beesmas quests have parts only the player can do. |
| The interface of December 2026 | The inventory's Grid View has no names: `inventory_grid` finds the cells by their plain colour and compares each with the tracker's own pictures (the right one is 3 to 9 off, nothing else below 14), `inventory_counts` reads the digits by their shapes, which Windows OCR couldn't when narrow ("x121", "110/100"). In two scans in the game all 35 items and counts were right. The macro's Gumdrop drag knows the grid too. Pinned quests and the event's clock are taken for what they are, and the hives are found in snow, haze and at night. |
| Run without an end, and uptime (2026-12-24) | No time limit unless one is switched on (`settings["minutes"]` None), nothing grows over days, the run's file is saved every 5 minutes. `session.Uptime`: total, then session, in the log, on the Log tab and in Discord, on the run's own clock. Still open: a real run of a day or more; a popup in front of Roblox still ends the run |
| Honey chart (2026-12-26) | `chart.py`: a bar for each hour of the clock and four numbers over them, on the Macro page's Honey tab and as a picture with the Discord honey reports (`webhook["chart"]`, on by default). `data` makes the numbers from the run's file, `layout` places them, the tracker's canvas and `picture` (Windows' drawing in memory) paint them. The honey between two counts is spread evenly over the time between. A run's file now also has `began`, `marks` (`session.DayTimes`: which run second was what time of day, for the pauses) and `handed_in`, and is saved after every count. Drawn from the file of a real night, where the bars add up to the session's honey; not yet seen: a report with it in Discord |
| Pause and continue (2026-12-24) | `pausing.py`, a second named event in `stopping.py`, the clock in `contracts.py` stands still, `BrokenOff` and `live.after_a_pause`. Untouched, it goes on where it was; after the player moved, from the hive |
| Commands from Discord (2026-12-26) | `bot.py`: a program of its own on Discord's gateway (`core/websocket.py`, no intents, private answers, only the owner), off by default. It reads the run from `bss_macro_runs/now.json` (`now.py`) and acts through named events: stop, pause, "hold" (a /pause that doesn't end by itself) and one that asks an open tracker for a start. Tested without Discord and the game only. To look at with a real bot: commands arrive without an intent, a private answer takes a picture, a run started by the bot with the tracker closed gets Roblox to the front, /pause during a popup's pause lasts, the bot is back within minutes after the computer slept |
| Full bag at the start (2026-12-24) | In the game a run left its pad with 159M in a bag for 73M: only a stay in a field asked for honey. `live.bag_first` now does at the start |
| Finding the own pad (2026-12-24) | Seen in the game: five searches in a row went past the own pad and a scan of the hives missed it, up to 4 minutes and a reset. `row_to_pad` backed up at the wall between two hives, where a post stands out; from beside it 3.8 tiles out is too near for the prompt. Now it backs up in the middle of the own hive and steps out 4 tiles (the prompt shows from 3 to 7.5); the scan walks 3.6 out instead of 3. In the game after that: home at the first look every time |
| Quests read as finished, portal in the Blue HQ (2026-12-24) | Two quests counted as finished that weren't: a box of the same words further down the menu ("Defeat 101 Rhino Beetles") was taken for Bucko Bee's, and a digit too many made more than was needed. A box at the top of a screen now belongs to a quest of the screen before, more than needed is a misreading, and red in a bar is unfinished. The way home from Blue Flower and Bamboo missed the portal's prompt 3 of 12 times (the shop's is right beside it, and the look came too early): it waits, looks tile by tile, then lines up on the counter and the wall (`hq_to_portal`). In the game: found from 0 and 5 tiles off, and from 9 and 20 off by the second way |
| A full bag (2026-12-23) | The text reader took "403M/399M" for a misread, so a bag filled past its size was never seen as full: 12 minutes in Pine Tree with "Pollen container full". It also read 2% for 22% now and then. `meter` measures the bar itself (one flat colour, then grey): right in all of 149 pictures, where the text was wrong in 4; the text is used below 2% only. |
| Items | Used up only behind their own switch: a Gumdrop for the glue dispenser (dragged once, only from a row read as Gumdrops), an Ant Pass for the Ant Challenge (one press, never bought). The amulet choice: only a button read as "Keep"; unreadable, the run ends and says so. |
| Gather times | Each field's own minutes, for quests too; several fields in turn (`rotation`), as Natro's field slots. |

First looks in game, in this order (nothing is spent before step 5):
1. ✅ **Done 2026-12-22**, by cannon where there is one, 50 bees: 45 trips; every way ends at its prompt (the glue one on the pad where the feed says "The Gummy Bee wants Gumdrops"). With the final code, the last trips to every place all found it (blueberry 5 of 5, strawberry 3 of 3, Brown Bear 5 of 5). The texts are in `errands.json` under `seen`. What it changed:
   - Only the prompt's own box is read (384 pixels round the middle): the "Shop" sign beside "Talk to Brown Bear" made it a refused prompt.
   - A Haste token on the way can carry the character 2 to 3 tiles too far (once each at the Ant Pass dispenser and Brown Bear): `find()` then steps round the place, only reading, before going the whole way again.
   - A prompt stays on the screen for a moment after it was walked past: E only after the same prompt was read twice.
   - Prompts are read plain and once more with only the white letters left ("Usethe S raw erry" became "Use the Strawberry"): 55 of 55 visible prompts in the saved pictures instead of 52.
   - The flight to the Blue HQ comes down in a different place now and then (2 of 9 blueberry trips missed). Blueberry, Bucko and the blue booster have own route files (`bss/data/routes/`) that walk on until they stand against two walls: 8 of 8 after that. The dispenser's prompt shows from 15 to 20 tiles from the field's end wall.
   - A Gumdrop only where the Gummy Bee asks for one.
   - "A challenge is in progress" (another player is in the arena): wait there up to 3 minutes, then come back later.
   - At the start, with a camera direction nobody can tell (the player had left it tilted), honey is made before the reset.
   - Still open: 3 of about 44 resets needed a second or third try to tell the camera's direction (it then faced right; the bag was empty each time).
   - With 10 Ant Passes the dispenser says "You Already Have 10 or More Ant Passes"; its text when one is free, and every text on cooldown, are still to be read.
2. ✅ **Blueberry and strawberry done 2026-12-22**: one E each, "+29 Blueberries" and "+5 Strawberries" in the feed (also honey, Haste and a colour boost). After it the box is red, without the E key, and has the time: "Use the Blueberry Dispenser (3:59:56)". Windows' reader mostly passes over that time, so it first looked ready again. Now E also needs the E key showing and no red box, and the time is read apart (`prompt_signs`, `prompt_time` in `rejoin.py`). The free ant pass: still open (there were 10 already).
3. ✅ **Done 2026-12-22 with Bucko Bee**, 10 minutes from start to end: Goo from 138 to 350 million in one 6-minute stay in Pine Tree (no Gumdrops: the bees make it), honey made, talked twice (6 and 10 clicks, the dialog's colours are as in Natro), reward "Blue Extract", new quest "Pollen" (1.41 billion blue). What it changed:
   - The menu is read without its colours: where a box turns from green to red, "138,430,117/350,000,000" was left out or read as 1384309117, which counted as finished. Far more than needed is now a misread, never "finished".
   - A progress line that was passed over ("0/1,410,000,000") is looked at again on its own. The user's whole menu then read right: 11 quests, 58 objectives.
4. The blue field booster.
5. ✅ **Ant Challenge done 2026-12-22** (Bucko Bee: Picnic): one pass, one E, sprinkler placed, 151 ants in 185 s, then defeated; the amulet choice was read and "Keep Old" clicked; home at the pad. It gave 54 of 80 ants and 27 of 75 Army Ants, so such a quest takes about three passes. Still open, only if the user switches it on: one Gumdrop.

   Two more on 2026-12-23: 108 s with 94 ants and 103 s with 93, which gave only 10 and 7 Army Ants (44 of 75 now), so the number of passes such a quest takes varies a lot.
   Three more like that (116, 97 and 85 s: 11, 7 and 4 Army Ants) showed why: the tool's pollen calls the next wave, and swinging all the time the bees fell behind. The fight now reads the health bar and rests the tool after a hit until the health is back: the first fight that way lasted 170 s and brought at least 9 Army Ants. **Picnic complete and turned in 2026-12-23** (seven passes used on it in all, one of them free; 87 million honey, a Blue Extract; next quest "Clean-up": goo from Blue Flower, Bamboo and Pine Tree). The free Ant Pass from the dispenser was collected on the way ("Use the Free Ant Pass Dispenser", then "+1 Ant Pass").

**Discord messages and staying on the field (2026-12-23).**
- `webhook.py`: `live.run` gives every log event to a `Notifier`, which sends the few that matter from a thread of its own. Never sent to the real Discord yet: the user enters the address themself, and "Send a test message" checks it.
- `leash.py`: a pattern's steps are cut at the field's edge; before, one step error could be repeated every unseen round (simulated without walls: up to 2,000 tiles off, now a few). Four patterns lean on a wall (Strawberry, Mountain Top, Bamboo, Blue Flower): there the edge is where steps stop counting, up to 3.75 tiles past the estimated one.
- Watched in the game, a picture every 5 s: Blue Flower 7 minutes (33 rounds), Mushroom, Sunflower and Pine Tree 5 minutes each. On the flowers in every picture looked at, no task failed. In Pine Tree the sprinkler was not seen for the whole stay (the pattern tilts the camera, beside a big tree); the field's name in the game's messages kept it there.
- Known weak spot, in simulation only: another player's sprinkler of the same kind 6 to 10 tiles from yours can still pull the character a few tiles over the edge for a while.
- After a respawn the character once stood still on its pad while the walk to the ramp was "done", and twice it was moved off the pad by a fixed 2 to 4 tiles: 5 minutes lost each time. `claim_hive` now walks to the pad's measured middle from either side, walks to the ramp again if a hive shows right beside it, and steps back if the prompt is gone (the last two are tested offline only).
- Two faults of the start found in the game: the hive found from its pad's very edge (now it goes on 2 tiles to the middle), and the camera an eighth off because two ways beside each other looked dark (now it takes the best of them, and after walking the hive row it simply turns round).



| # | Phase | Done when |
|---|---|---|
| 0 | ✅ **Done (2026-12-20, branch `phase0/module-split`).** The single file is split into `bss/` (`paths`, `core/{ocr,capture,hotkey}`, `tracker/{data,planning,ocr_parse,inventory_scan}`, `ui/{widgets,app}`) with no change in behaviour. `bss_ocr.ps1` is the only OCR script copy. Old versions are in `old/`. Tests use unittest, so nothing needs installing; your saved scans act as local test files. | Done: 122 of 128 definitions moved unchanged (the other 6 were changed on purpose); 27 saved scans read the same; all 6 pages open; 17 tests pass. |
| 1 | **Input layer.** SendInput scancodes, key hold with ±5 ms accuracy, focus guard (pause if Roblox loses focus), panic hotkey. | A test walks forward 10 studs, the same distance each time. |
| 2 | **Vision probes and calibration.** Backpack %, health bar empty, E prompt, disconnect dialog, night tint. A calibration wizard saves probe points for your resolution. | A live overlay or log shows correct readings while you play by hand. |
| 3 | **Persistent OCR service.** Use `winsdk` or `-Serve`, crop-first. | Quest panel crop reads in under 300 ms; the honey strip reads in under 150 ms. |
| 4 | **Reset and navigation.** `reset_to_hive` with confirmation and longer waits on each retry; 2–3 field routes (one cannon route, one walking route); movespeed model. | 20 resets in a row succeed, and the character lands in the field 20/20 times. |
| 5 | **MVP: one-field honey loop.** Pattern, sprinkler, backpack-% exit, convert. | Runs 2 hours unattended with honey per hour logged. |
| 6 | **Drop farming.** Inventory scan before and after a session; items per hour per field saved to history; the scheduler picks the field from tracker goals (e.g. blueberries). | The tracker's "time to goal" uses measured macro rates. |
| 7 | **Quests.** OCR quest log reading, objective table for one giver (start with Black Bear: pollen-only, simple), planner, turn-in. Then Brown, Polar (kills need bug runs), Bucko and Riley. | Completes 5 Black Bear quests unattended. |
| 8 | **Recovery and reconnect.** Stuck detection (unchanged frames during a walk), deep-link rejoin, heartbeat watchdog. | Survives a forced disconnect and an overnight run. |
| 9 | Optional: haste stack reading, sprinkler-based drift correction, bug runs, dispensers, Discord webhook. | n/a |

Phase 5 is the first point where you get something useful. Phases 0–5 are the bulk of the engineering. Phase 7 is mostly data entry: writing the objective table for every quest, which Natro hardcodes.

---

## 7. Risks and how to handle them

| Risk | Handling |
|---|---|
| Drift from timed paths | Reset to the hive before every trip; keep patterns small; get movespeed right; later, re-centre on the sprinkler. |
| Lag or low FPS breaks timing | Confirm each step on screen (arrived at hive? E prompt visible?) instead of trusting sleeps; retry with longer waits each time. |
| Roblox or BSS UI updates | Prefer OCR and relative layout over fixed pixels; keep all probe points in a calibration file, not in code. |
| Display scale / resolution / camera mode | Hard requirements, as in Natro and Revolution: Windows scale 100%, windowed Roblox, Classic camera, keyboard movement, English, lowest graphics. Check them at start-up. |
| Windows OCR language pack missing | Check at start-up and force en-US, as PR #105 does. |
| Focus stolen, so keys go to the wrong window | Check that Roblox is in the foreground before every input burst; pause otherwise. |
| Your own PC use while the macro runs | It needs the Roblox window in front (keyboard input). Use a second account or PC, or run it while you're away. |

---

## 8. Alternatives

- **If the goal is just to farm:** Natro with the OCR fix, or Revolution, already does all of this. Pair one with your tracker for planning.
- **If the goal is a goal-driven farmer and the learning:** build it with the phases above. A sensible scope is Phases 0–6 first: honey plus targeted drop farming tied to crafting goals. Then decide whether quests are worth it.

---

## 9. Movement: pathing, gather patterns, cannon and glider

All travel is **open-loop dead reckoning**: keys are held for a computed distance, and only a few screen checks act as anchors. This matches what Natro does (NatroTeam/NatroMacro `main`: `lib/Walk.ahk`, `paths/`, `patterns/`, `nm_gotoRamp`, `nm_gotoCannon`, `nm_setSprinkler`, `nm_SetHiveCameraDirection`). The design below keeps Natro's proven structure and adds the checks Natro leaves out.

**Licence:** Natro is GPL-3.0. If you copy or line-by-line port its path or pattern files, your macro must also be GPL-3.0. Write your own routes, measure the timings in-game yourself, and use Natro only to sanity-check them.

### 9.1 Units, timing and the movespeed model
- **Unit: 1 tile = 4 studs.** Paths are written in tiles.
- **Walk by distance, not time.** Hold the key until the distance covered (speed × elapsed, sampled with `time.perf_counter()`) reaches the target, the way Natro's `Walk()` does.
- **Speed model:** `v = (base + 10·coconutHaste + 4·bearMorph) × hastyGuard 1.1 × giftedHasty 1.15 × (1 + 0.1·hasteStacks) × hastePlus 2 × oil 1.2 × smoothie 1.25`.
  - Start with **base only**: the user enters their unbuffed speed, the way Natro does.
  - Reading haste stacks from the buff bar comes later. It's UI-dependent; see §10.
- **Windows timing:** `time.sleep` is only accurate to about 15 ms. Call `timeBeginPeriod(1)` and spin-wait on `perf_counter` for the last few ms of each hold.
- **Keys:** send scancodes with `SendInput` and `KEYEVENTF_SCANCODE`: W A S D, Space, E, `,` `.` (camera turn), PgUp/PgDn, I/O (zoom), 1–7 (hotbar). The tracker has no keyboard code yet.

### 9.2 Starting state: everything begins from a known pose
1. Reset with Esc → R → Enter. Confirm the reset by an empty health bar.
2. Walk from spawn onto your hive pad. The moves for this depend on your hive slot (1–6).
3. **Point the camera the right way:** turn in steps until the hive is in the lower part of the screen, then turn 4 more presses (a half-turn) and zoom out 5 presses. "Forward" now means away from the hive.
   - Keep the press counts in config; the angle per press is unverified.
4. Classic camera mode and keyboard movement are required, and shift-lock is off except while gathering.

### 9.3 Path files (data, not code)
Each route is a JSON list of steps, for example:
```json
{"name": "gtf-blueflower", "method": "cannon", "lands": "center", "facing": "north",
 "steps": [ {"route": "hive_to_ramp"}, {"route": "ramp_to_cannon"},
            {"rotate": 0}, {"cannon": {"hold": ["left"], "deploy_after_ms": 650, "glide_ms": 2400, "post_rotate": -2, "land_ms": 1500}},
            {"confirm": "in_field"} ]}
```
- **`hive_to_ramp`** depends on hive slot: forward a few tiles, then sideways by roughly `9.2·slot − 4` tiles. That's the shape Natro uses; measure the constants yourself.
- **`ramp_to_cannon`:** hop onto the ramp, walk up, then **strafe until the cannon prompt is detected**, correcting if you overshoot. This is the one detection step in the outbound route, and it's exactly what broke in the April 2026 font change. See §10.
- **`cannon` step:**
  1. Tap E for about 100 ms.
  2. Immediately hold the direction key or keys.
  3. After `deploy_after_ms`, press Space twice to open the parachute or glider.
  4. Keep holding for `glide_ms`.
  5. Press Space to close it.
  6. Apply `post_rotate` camera presses.
  7. Wait `land_ms`.
  - These are **fixed milliseconds**, not scaled by movespeed. They depend on FPS, lag and possibly your glider, so they need tuning per PC.
  - **Unverified:** whether a particular glider item is needed. Natro has no glider setting; it just assumes Space twice opens one.
- **Which travel method per field**, taken from Natro's 17 go-to-field routes:

  | Method | Fields |
  |---|---|
  | Cannon or walk (user choice) | Bamboo, Blue Flower, Cactus, Clover, Pine Tree, Pineapple, Pumpkin, Rose, Spider, Strawberry, Stump |
  | Cannon, no glide | Mountain Top |
  | Walk only (close to the hive) | Dandelion, Mushroom, Sunflower |
  | Walk and jump from the ramp | Coconut, Pepper |

- **Every route lands at the field centre, facing a known direction.** From there the sprinkler is placed at an offset given as a fraction of the field's length and width, and the pattern starts from the sprinkler. Keep a per-field `fields.json` with `length`, `width`, `default_sprinkler`, `rotate_dir` and `rotate_times`.
- **Coming back:** run the walk-from-field route, then **strafe until the "Make Honey" prompt is detected**, correcting for overshoot. Or reset instead. Use reset whenever the macro is unsure (died, night, inactive honey, disconnect).

### 9.4 Gather patterns
- **Written in abstract directions** (toward or away from the field centre, on the front–back and left–right axes), not W A S D. "Invert front–back" and "invert left–right" just swap which real key each one maps to, so one pattern works in every field.
- **Inputs:** `size` (XS 0.25, S 0.5, M 1, L 1.5, XL 2), `reps` (width), and field rotation.
- **Net displacement must be zero.** For example, Snake: sweep 11×size sideways, step 1 tile toward centre, sweep back, repeat `reps` times, then mirror it away from centre. That's what keeps you inside the field; Natro has no edge detection at all.
- **Start with:** Snake, Squares, CornerXSnake, Stationary.
- **One cycle at a time.** The engine runs one pattern cycle, then checks the exit conditions between cycles: backpack % ≥ target, time limit, night, death, disconnect, no honey or pollen gain for 30 s. Turn the camera back by the same amount on exit.
- **Correcting drift:** with the Supreme Saturator you can find the sprinkler on screen and walk until it's centred again (Natro's `nm_fieldDriftCompensation`). Without it, keep patterns small and rely on resets.

### 9.5 Where this improves on Natro
| Natro gap | Planned fix |
|---|---|
| The cannon landing is never confirmed; a missed landing only shows up 30 s later as "inactive honey" | After `land_ms`, check that the backpack bar starts rising once the pattern begins. If it doesn't within 10 s, reset and retry, or fall back to walking. |
| Sprinkler offsets use old timing that ignores haste | Use the same distance-based `walk()` everywhere. |
| Cannon and prompt checks are picture matches, which broke on the font change | Use OCR text plus colour and shape, with more than one detector (§10). |
| Path timings are hard-coded per release | A **route tuner** that runs one route N times, logs whether each landing was confirmed, and lets you nudge `deploy_after_ms`, `glide_ms` and tile counts in the JSON. |

---

## 10. Surviving the announced BSS UI update

**Key fact: a UI update breaks detection, not movement.** Natro's history shows this:
- The April 2026 font change broke every picture match: the cannon prompt, hive claiming, Yes/No, and quest titles.
- Pure walking routes and gather patterns kept working, because they don't look at the UI.
- Paths break only when the **map** changes. Natro v1.0.0.2 had to fix paths after a map update.

So the plan is to **build movement now and keep everything UI-dependent swappable.**

### 10.1 What's UI-proof and what isn't
| UI-proof (build now) | UI-dependent (keep behind detectors) |
|---|---|
| SendInput, walk-by-distance, movespeed model with base speed | Cannon prompt, "Make Honey" prompt, E prompts |
| Path JSON, route runner, cannon/glide step sequence | Backpack bar %, health bar (reset confirmation), buff bar (haste stacks) |
| Gather patterns, sprinkler offsets, field table | Honey counter, quest log, inventory grid and item counts (the tracker) |
| Scheduler and state machine, retries, stop hotkey | Disconnect dialog, night tint, Yes/No dialogs |
| Tracker planning maths (`plan`, `shopping`, `gather_rates`, recipes) | Camera setup (needs to see the hive) |

### 10.2 The detector layer
Every screen question is a named detector with a **list of strategies**, tried in order or combined:
```
detectors:
  cannon_prompt:  [ocr_text(region="prompt", words=["Fire","Cannon"]),  colour_probe("prompt_button"),  timeout_fallback ]
  backpack_pct:   [bar_fill(region="pollen_bar", colour="bar_fill")]
  at_hive:        [ocr_text(region="prompt", words=["Make","Honey","Collect","Pollen"]), colour_probe("hive_prompt")]
  reset_done:     [bar_fill(region="health_bar") == 0,  scene_changed(threshold)]
```
- **OCR first.** Windows OCR is a general text recogniser, not a matcher of saved letter pictures, so **a font change alone won't break it**. That's the exact failure that hit Natro. Wording or layout changes still can, which is why keywords and regions live in data.
- **Find things by their text, not by fixed coordinates.** The tracker already does this: `inventory_layout` works out positions from OCR word boxes, and the only fixed coordinate is `INVENTORY_BUTTON` (L1433). Extend the same idea: find "Pollen" or the honey number first, then measure other regions from those words.
- **A `ui_profile.json` file holds every region, colour, keyword and threshold**, one per UI version (`ui_profile.pre-2027.json`, then the new one). Code never contains pixel numbers.
- **A calibration wizard,** a new page in the tracker UI. It tries to find each anchor automatically. If one isn't found, it asks you to drag a box around it on a screenshot, then saves the profile.

### 10.3 Know straight away what broke
- **Saved test screenshots.** Save labelled screenshots now: the cannon prompt, hive prompt, full and empty backpack, death, a disconnect screen, the quest log, inventory pages. `bss_scans/` already holds inventory shots. Each one gets the expected detector outputs, and pytest runs every detector against them.
- **The day the update lands:** take the same screenshots again and run the tests. The failing tests list exactly which detectors need a new profile entry. Nothing else needs touching.
- **Check at start-up:** before moving, the macro runs the detectors on the current screen (honey counter found? backpack bar found?). If anything fails, it refuses to start and opens the calibration wizard instead of walking around blind.

### 10.4 Fail safe while running
- **If the macro doesn't know where it is, it stops.** It releases all keys, resets to the hive, and retries with longer waits. After N failures it pauses and notifies you (optionally through a Discord webhook). It never keeps walking without confirmation.
- **Lean on world signals where you can, since they survive UI reskins:** the backpack filling means you're in a field; the honey number rising means converting is working; a large screen change means the reset happened.

### 10.5 What to build before and after the update
| Before the update (now) | After the update lands |
|---|---|
| Phase 0 refactor + fix the `.ps1` overwrite | Re-capture test screenshots, update `ui_profile.json` |
| Input layer, walk-by-distance, route runner, route tuner | Re-tune any detector the tests show as failing |
| Paths for 3–4 fields (one walk-only, two cannon routes) + Snake/Squares | Quest log OCR + objective table (the quest panel is the most likely thing to change) |
| Detector layer + calibration wizard + test screenshots for the current UI | Haste-stack reading from the buff bar |
| One-field honey loop using only `cannon_prompt`, `at_hive`, `backpack_pct`, `reset_done` | Tracker inventory scan: check `count_spots` geometry against the new grid |

The tracker's planning code (recipes, goals, shopping, time to goal) doesn't touch the UI and needs no changes. Only its **scan** path (honey, item names and counts) depends on the UI. Those parsers move behind the same detector or profile layer, so an update means changing data rather than code.
