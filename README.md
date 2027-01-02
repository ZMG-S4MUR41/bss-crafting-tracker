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
  Bucko Bee, Riley Bee, Polar Bear, Honey Bee). Quests the macro hands in are counted or ticked by themselves
  within a few seconds, or the next time you open the tracker, and it says so with an Undo.
- **Scan**: reads your inventory with Windows' built-in text recognition. A whole-inventory scan
  opens your inventory if it's closed, moves the pointer onto the item list, scrolls it for you, takes a screenshot of every screen and shows what it found
  before changing anything. Honey is read from the counter at the top centre of the screen. Counts
  it isn't sure of are read again more closely; the review lists the values to check first, then
  what changed. Press F8 (or another key you choose) in the game to scan without switching windows.
  Scan history shows what changed between the scans you saved. Both looks of the inventory work: the list
  with names, and **Grid View** (since December 2026), where items are told by their pictures and counts by the
  shapes of their digits.
- **Macro**: choose whether the macro gathers in one field or works on your quests first, put quests in
  order, import gather patterns, and start it (see below).
- **Hive builder**: your hive as it looks in the game. Drag bees into the 50 slots, onto each other to swap them and out of
  the hive to take them out, and drag beequips onto the bees that can wear them (or choose one and click). Say what is
  gifted, the mutations and the level, for a blue, red, white or mixed hive of any size. It shows which of the 204 Hive Combos work (the same outlines as in the game), rates the hive from 0 to 100
  and lists what to improve, the most worthwhile first and with its points: missing bees and which to replace, what to gift, which combos
  only need bees moved, which slots to swap for that, and which beequips to get or move to another bee. Below are the
  combos with their shapes and 24 guide hives to open, from 25 bees to finished, some for Robo Bear's Challenge. 100 stands
  for the best hive the guides know for that colour; of beequips only which ones you have and who wears them counts, not
  their stats, and amulets and gear aren't in it. Hive Combos came on December 25, 2026, so the guides, and with them the rating, will still change.

Scrolling works with a mouse wheel or a two-finger trackpad swipe.

Keyboard: Ctrl+1 to Ctrl+8 switch pages (in the sidebar's order), Ctrl+K searches pages, goals, quest givers and
items, Ctrl+F filters the page, Alt+Left/Right go back and forward, Page Up/Down, Home and End scroll.

## Files

| Path | What it is |
| --- | --- |
| `bss_tracker.py` | Starts the tracker |
| `bss/` | The tracker's code (see Code layout below) |
| `bss_ocr.ps1` | Windows OCR script. It's the only copy: edit it here, nothing rewrites it |
| `bss_icons/` | Pictures of items, fields (their stamps), bears (their stickers), bees and beequips |
| `tools/get_icons.py` | Downloads missing pictures |
| `tests/` | Tests (`python -m unittest`) |
| `old/` | Earlier versions, kept for reference. Run them from there, not from the main folder |
| `BSS_MACRO_PLAN.md` | Plan for the farming and quest macro |

Your own numbers are saved to `bss_progress.json` and scans to `bss_scans/`; both are ignored by git.

## Macro

The macro (`bss/macro/`, plan and test results: `BSS_MACRO_PLAN.md`) walks to a field, gathers, comes back
to make honey, and repeats. Start it on the tracker's **Macro** page, or:

```powershell
python -m bss.macro run --mode quests
```

It runs until you stop it. To have it stop by itself, switch on "Stop by itself after a time" on the
**Settings** tab, or add `--minutes 60`. It still ends by itself when a shop is open, when only you can answer a
question (an amulet to choose), and when you minimise Roblox, or close it and go on using the computer. While it runs,
Windows doesn't go to sleep or turn the screen off by itself.

The log says the total uptime of all your runs and then that of this session, at the start, every 10 minutes and at the
end. The **Log** tab shows both above the log, and so do the Discord honey report and end message. Pauses don't count,
neither here nor for the time limit. Each run has one file in `bss_macro_runs/`, saved after every honey count, every 5
minutes and at the end. The **Overview** tab draws it as a line graph: honey per hour all through the session (the
last 24 hours of it), with a mark under the line for each quest turned in and each Vicious Bee defeated. A gap is a time
in which nothing was counted, such as a pause.

Keys that work while the game is in front, with the tracker open (change them on the Macro page's **Settings** tab):

| Key | What it does |
| --- | --- |
| F6 | Starts the macro, as the Start button does |
| F7 | Stops the macro: it lets go of every key at once. It stops the autoclicker too |
| Pause | Pauses the macro, and lets it go on |
| F10 | Switches the autoclicker on and off |

F7 and Pause work for a run you started in a terminal too, whether the tracker is open or not. A run that doesn't end
within 20 seconds of a stop is closed. Closing the tracker stops the run it started.

**Pausing** (the key, or Pause and Continue beside the stop button) lets go of every key, and you can do what you like:
use other windows, chat or walk. If you touched nothing in the game, the macro goes on where it was. If you walked,
jumped or turned the camera, or it was in the middle of a flight, it goes on from the hive. If a shop, the chat or a
talk is still open when you continue, it stays paused and says why in the log. The stop key still ends it at once.

**Another window in front of Roblox** (one you click, or a popup) pauses the macro as well. It goes on by itself 5
seconds after Roblox is in front again, or when nobody has touched the mouse or the keyboard for 2 minutes: then it
brings Roblox to the front. To keep it paused for longer, a film say, press the pause key twice: the first press lets it
go on, the second one pauses it until you continue. If Roblox crashes, it is started again the same way.

**The autoclicker** clicks the left button wherever your pointer is, shop buttons included, ten times a second unless
you choose another pace. It never moves the pointer. It switches itself off when Roblox is no longer in front or the
pointer isn't over the game, and it stays off while the macro runs, but for pauses.

The macro only presses keys while Roblox is in front. Close or pause Natro first. It never spends tickets, and honey only
for a Memory Match you switch on. It uses up items only if you switch that on (a Gumdrop for the Glue Dispenser, an Ant Pass for ant quests, 100 Snowflakes for the Winter Memory Match, a Paper, Ticket
or Festive Planter you let it place), and turns in and accepts quests only for the givers you switch on. It never
presses an item's hotbar slot (only slot 1, the sprinkler), and presses E only on a prompt it has just read.

- **Travel** is Natro Macro's: its walking paths, and its cannon and parachute flights where it has them
  (`--move walk` to walk). After a disconnect it rejoins and claims a hive Natro's way; when the game moves you to another server without a word (an update, say) it reads that in Roblox's log and claims a hive there at once;
  when that fails it tries again every few minutes for as long as the run goes on.
- **Opening the game**: when Roblox is closed or shows its own pages at the start, the macro opens Bee Swarm Simulator and claims
  a free hive. It also claims one when you stand where you spawn without a hive: the game's red arrows to the free hives tell.
  With the link of a private server under **Settings**, "Joining the game", it joins that one, here and after a disconnect, and
  a public one only when that doesn't open. Both kinds of links that Roblox gives work. The link is saved only on this computer
  and never printed. (Opening the game at the start and the private server are not yet tried in the game.)
- **Where to start it**: at your hive or beside it. The camera turns round once, and the honeycombs tell the macro which
  way it looks (`bss/macro/facing.py`). Started farther away, in a field for instance, it resets first, which empties
  your bag. If the bag is at least 10% full at the start, or can't be read, it makes honey before anything else.
- **Your own patterns**: Natro gather patterns (`.ahk`) work as they are. They are read by a small
  interpreter (`bss/macro/ahk.py`) that allows only moving, jumping, camera, zoom and the sprinkler key; a file
  that wants anything else isn't imported.

```powershell
python -m bss.macro import-pattern "C:\path\to\MyPattern.ahk"
```

```powershell
python -m bss.macro import-natro "C:\path\to\NatroMacro"
```

  The second takes every pattern plus each field's setup (pattern, size, camera turns, sprinkler spot).
- **Quests or a field**: `--mode field --field Rose` stays in one field. `--mode quests` reads the game's quest
  menu and goes where the next unfinished objective can be done; `--quests "Brown Bear, Riley Bee: Extraction"`
  puts those first and `--only-listed` leaves the rest alone. Without `--quests` it works on all of
  them side by side, see the next point. Quests from the
  givers you switch on (`--auto-quests`) always count, whatever they are called: the next one takes the place of the one
  on your list. It gathers in `--field` only while there is nothing to do for any quest, for example until a mob is back,
  and the log says what it waits for.
- **Fruit farm**: "Farm fruit" on the Overview (`--mode fruit --fruits "blueberry, pineapple"`) gathers where the chosen
  fruits drop most often and goes for their tokens before all others: blueberries in Pine Tree, strawberries in
  Strawberry, pineapples in Pineapple and sunflower seeds in Sunflower. With several it takes turns, each for its field's
  own minutes. Which field is best comes from the drop chances on the game's wiki (`bss/macro/fruit.py`). The camera looks
  down and tokens come first there whatever the switches say, as it is about nothing else.
- **Fastest first** (`--quest-order tasks`, the default; seen in the game on 2026-12-29): the macro
  works on all your quests side by side, part by part, so that they get finished as soon as possible. Mobs that are back
  come first, with ants and field boosters: such a visit takes 45 seconds, and while it gathers their next cooldown runs.
  In between it does the easiest quest, the one with the fewest minutes of work left, and in it pollen before petals,
  ability tokens and goo. Of two quests that take about as long, the one that asks for pollen comes first. A field that
  serves several quests is done once for all of them. Quests with parts that only you can do come after the others. A stay
  goes on for at least 8 minutes before it breaks off for mobs. A quest that is complete is turned in at once, before any
  dispenser or planter, if its giver is switched on; finished quests from other givers wait for you.
  How long a part takes it knows from earlier stays, which it keeps in `bss_macro_state.json`; until it has seen a field it
  uses set values, some of them guesses. Replayed with 26 real quests from Bucko Bee and Polar Bear, this order turned in
  2.45 quests an hour. The two it replaces, "Pollen first" and "Easiest first", came to 2.40 and 2.0. Most of the time
  goes into the gathering itself, so no order can win much more.
  `--quest-order list` goes by your list instead. Both are on the Macro page under **Quests**.
- **What to do first**: for exceptions to that order, on the same page. Put giver and task in it, such as `Bucko Bee:
  petals` and then `Polar Bear: mobs`: it does the first one that can be done now, before everything else. It can stay
  empty. Turning quests in and taking new ones stays the first of all.
- **Petals**: for a quest that asks for petals the macro leaves the tokens alone. It walks to a bloom of the right
  colour, stays beside it until it bursts, and runs for the petals, which are gone after about two seconds. A petal
  counts only when its colour is one the quest asks for. With no bloom in sight it walks its pattern. This needs the
  camera from above. (In the game on 2026-12-28: five blue petals in Pineapple and Clover in 98 seconds.)
- **Gather times**: every field has its own minutes. `--fields "Pine Tree:45, Rose:10"` gathers in several fields in
  turn; quests use the field's own time unless `--quest-minutes` says otherwise.
- **Pinned quests**: the macro pins the quests it works on, and those of the givers you switched on, to the left of the
  screen and reads them there. It opens the quest menu only for a new quest, after one is handed in and every half hour.
  A quest that is pinned already is left as it is, and nothing is ever unpinned. With no room left on the screen a quest
  isn't pinned and is read in the menu. `--no-pins`, or the switch on the Macro page, turns it off.
- **Leaving when it's done**: while it gathers for a quest that isn't pinned the game's quest menu stays open, scrolled
  to that quest. Either way it is looked at every few seconds, without any click, and the macro leaves the field as soon as the goal says
  "Complete!", in the middle of a round if need be. The menu is closed before it walks home. Should the menu not stay
  put, it is opened and read every 3 minutes instead.
- **Auto-quests** (done once in the game, with Bucko Bee: gathered, turned in, next quest taken): `--auto-quests "Bucko Bee, Riley Bee"` walks to those givers when
  their quest is done, turns it in and takes the next one. Black, Brown and Polar Bear and Honey Bee work the same.
  Quests that need crafting or planters stay for you, and it says so.
- **Feeding** (done in the game on 2026-12-29: the 45 a quest asked for): `--feed-berries`, or the card under **Quests** on the Macro page,
  feeds one of your bees the blueberries that a quest of Bucko Bee asks for, or the strawberries of Riley Bee (the same way,
  but not seen in the game yet): exactly as many as are still missing. The number is
  read back from the game's box before it clicks Feed; if it isn't right, it cancels. Off until you switch it on, as it uses them up.
- **Dispensers** (blueberry, strawberry and ant pass checked in the game; glue only the way there; the way to
  the Wealth Clock and its prompt too, but not yet collected): `--dispensers "blueberry, strawberry, ant pass, wealth clock"` collects them when they are ready. The
  Wealth Clock gives tickets every hour, for free. `glue` uses up a Gumdrop each time. With 10 Ant Passes the macro doesn't go for another one
  until it has used one itself; once a day it looks all the same, as you may have used one by hand. `--ant-quests` uses an Ant Pass for quests that need ants, and always
  keeps your amulet.
- **Beesmas** (every machine's way walked and its prompt read in the game on 2026-12-25; collected from so far: the Honey Wreath, the Stockings and the Feast): `--beesmas "stockings, feast"` collects from
  the machines of the event when they are ready: stockings, wreath, feast, gingerbread, snow_machine, candles, samovar, lid_art
  and gummy_beacon (only by cannon). `quests` in that list works on the Beesmas quests too: in one order with the others,
  or, when you go by your list, for half of the time in the fields. Finished ones are handed in to Bee Bear and
  to the six givers above, unless that costs you something; the others you hand in yourself. All are off until you switch them on,
  here or on the Macro page under **Collect**. A machine works only once the quest it is named after is done; until
  then the macro leaves it alone for 2 hours at a time. It never presses E on one that asks for anything. The machines wait for
  the next time home, and end a stay in a field only when they have been ready for 30 minutes. The Honey Wreath is visited
  just before the honey is made, with a bag that is at least half full. The Snow Machine and the Gummy Beacon tell the
  whole server who used them. After the Stockings (3 items) and the Honeyday Candles (3 waxes) the macro reads the game's
  messages while it picks up, and walks round once more when it saw fewer than 3. The log says `3 of 3` with the names, or
  `2 of 3` as a warning, which also goes to Discord. The Feast drops six
  things (Treats, Bitterberries and Pineapples), and there it walks over the place twice, and a third time when the second walk
  still brought something; in the game the first walk had them all. For the Samovar and the Lid Art it only logs what it saw. The
  counting has worked in the game for the Stockings; the Candles are not yet tried.
- **Memory Match** (off until you switch it on, on the Macro page, Collect; the normal one was played in the game on
  2026-12-28, the others are **not yet tried**; the way to the extreme one was walked on 2026-12-30, 3 of 3 times as far as its prompt, whose price it read in 1 of the 3: without that it doesn't play): `--memory-match "normal, mega"` plays these when they are ready. Every game costs something, each time:
  normal 25,000 Honey (every 2 hours), mega 500,000 (4 hours, wants 15 badges), night 5 million (8 hours), extreme 25 million
  (8 hours), winter 100 Snowflakes (4 hours, in Beesmas). It presses E only when the prompt names that very game and that
  very price. `--memory-blacklist "treat, sunflower_seed"` is what not to match for: never on purpose, though two
  tiles it hasn't seen yet can turn out to be such a pair. It remembers every tile, tells them apart by how they look, and names what it
  has a picture of. When something isn't as expected it stops clicking and says so in the log. The night one is the
  riskiest: only by cannon, only in the first 80 seconds of a night, over 11 jumps to the Moon.
- **Mobs and blooms**: a mob quest goes to a field that mob guards, then to its other fields or another quest
  until it respawns. Such a visit lasts 45 seconds at most (in the game on 2026-12-28: 44, 45 and 14): no sprinkler, no tool, no
  pattern, only small steps in the field's middle while the bees fight. It leaves sooner when all the mobs there are
  beaten. When none was, it looks once more after ten minutes. If another part of your quests needs that same field
  (pollen, petals, tokens, goo), it gathers there for that one and the mobs are beaten on the way. Petals of one colour go to the field where blooms have that colour most often (wiki). There
  are no published spawn rates per field, so "any petals" goes to `--bloom-field`. When the best field for a colour can't be reached, or the Coconut Crab is there, it takes
  another field of that colour.
- **From field to field**: after a mob or a part of a quest the macro walks straight on to the next field where there is a
  short way (`bss/macro/onward.py`): between Pine Tree, Pumpkin and Cactus, Strawberry and Spider, Spider and Bamboo. It
  goes home only to make honey or to turn a quest in; to any other field it takes the row of hives and the cannon, without
  stopping at the hive. When a mob died is kept in
  `bss_macro_state.json`, also from one run to the next, and it skips a field where nothing can be back yet. While all of
  them are away it stays up to 8 minutes in a field, so the bag fills. Tried in the game on 2026-12-29: 12 to 19 seconds from
  field to field on foot, about 45 past the hives.
- **Full backpack**: honey is made at the hive only when the backpack is full. Until then the macro stays out: at the end
  of a field's time it goes on there as long as the quest moves on, for up to half an hour. Two readings in a row have to say that
  it is full. When it is at the hive for something else, it goes on with what is in the bag. With 20 % or more in it, though, it makes
  honey first when the way home will be a reset, as after most quest givers and machines (`tasks.RESET_BAG`). Less than that is lost
  there, and so is what is in the bag when the character dies. With the switch
  "Make honey only with a full backpack" off, it makes honey after every stay (`tasks.FULL_BAG`).
- **Somewhere wrong on the way to a field**: the macro resets and goes again from the hive, instead of looking for a way out on
  foot. It tells by the red walls of the Ticket Shop's tent, by the game refusing the sprinkler there and close by (as in a
  tunnel), by the message feed naming another field, and by a cannon it can't find twice in a row. Where it only fights mobs and sees
  no field, neither the feed nor the bag saying anything for 20 seconds counts as well. With 20 % or more in the bag it tries one way
  on foot first. (`tasks.off_course`; not yet tried in the game.)
- **Hive balloon**: when the bag is empty after making honey the macro stays at the hive until the balloon over it is used up too, because
  only then does the game give the Balloon Blessing. That takes up to 10 minutes longer; what is left after that stays in
  the balloon for the next visit. A quest that is ready to be handed in ends that stay, unless the last blessing was over
  2½ hours ago: then the balloon is finished first. When honey isn't only made of a full backpack, it
  also comes home from a single field with an almost empty bag when the last time was over 45 minutes ago. Near the end of a run a dispenser that is ready comes before the balloon. Switch it off on the
  Macro page under **Settings**. Not yet tried in the game.

- **Staying on the field**: every step of a pattern is counted from the sprinkler and stops at the field's edge
  (`bss/macro/leash.py`). If the sprinkler isn't seen for a while it looks for it, and it leaves when nothing says it
  is still in that field.
- **Sprinkler in the middle**: the sprinkler goes in the middle of the field and every pattern goes round it, also one
  made for a corner or a wall. Switch it off on the Gathering tab to use each field's own spot instead.
  Where the middle is it sees in the picture: it knows a map of every field and of what is round it, and the character
  stands where map and picture agree best (`bss/macro/outline.py`, `bss/macro/middle.py`). It walks to the middle and
  looks again before the one press. Not sure, it goes to the likeliest place and warns in the log; if the game then says
  that this isn't in a field, it looks round once more, knowing that, before it tries other places near by.
- **Your sprinkler**: choose it on the Gathering tab (in a terminal `--sprinkler-type golden`): none, Basic,
  Silver Soakers, Golden Gushers, Diamond Drenchers or Supreme Saturator, which is what it takes it for if you choose
  nothing. Basic and Supreme are one press. The others are placed as Natro places them (`bss/macro/sprinkler_types.py`): one
  after the other in jumps, 4.5 tiles apart, with their middle at the spot. One that the game refuses three times is left
  out. Only the Supreme Saturator can be found in the picture. With any other the macro goes by its steps, and every 3
  minutes, and before the way home, it looks round for where in the field it stands, which takes a few seconds.
  Only the Supreme Saturator has been tried in the game.
- **Camera and tokens** ("Tokens first" on the Overview, in every way of working, and with every pattern, also those that
  stand still): while it gathers the camera looks down on the field from above, like a map. The macro walks to the
  tokens it sees there first, the most useful one for the quest it works on or else for a hive of your colour in that
  field, and then goes on with the pattern. On the Gathering tab you choose the colour (blue, red, white or mixed) and can switch
  off either; in a terminal it is `--hive red`, `--no-tokens` and `--level-camera`. With the camera level it sees no
  tokens. Which token is best depends on the flowers of the field: Blue Bomb and Blue Boost only work on blue ones, the red
  ones only on red. So with a blue hive a Blue Bomb is worth 7 in Pine Tree but 2.6 in Rose, where a Red Bomb rises from 1
  to 4; in Spider, all white, honey and Focus come before both. (In the game so far only in Pine Tree.)
  It also depends on the buffs that are on, which it reads off the buff bar (`bss/macro/
  buffbar.py`): Blue Boost or Focus that is about to end comes before one that is full and fresh, a Token Link counts by
  what else lies about, and with the bag nearly full honey counts for more. What a quest needs still comes first. The
  numbers are in one table in `bss/macro/course.py`; how much each is worth is an opinion. The switch is "Choose by the
  buffs that are on", in a terminal `--no-buffs`. It tells honey,
  blueberries, Inflate Balloons (first of all, unless a quest needs something), Token Link, Focus, Summon Frog, Blue
  Bomb, Red Bomb, Blue Boost, Red Boost and, since 2026-12-30, the bees' other abilities by their icons: White Boost,
  Buzz Bomb, Inspire, Haste, Melody, Baby Love, Rage, the Pulses and Bomb Syncs, Glob, Gumdrop Barrage, Scratch, Tabby
  Love, Festive Gift and Blessing, Beesmas Cheer, Surprise Party, Inferno, Flame Fuel, Target Practice, Beamstorm, Impale,
  Fetch, Glitch and Map Corruption, and less often Fuzz Bombs, Pollen Haze and Puppy Love. Many of these were tried only with
  their icons put into pictures of the game, as not every hive makes them. Others (bear morphs, Tornado, Rain
  Cloud, Triangulate, Mind Hack) it leaves alone.
- **Bubbles**: with a blue hive, while the macro gathers pollen and your Pop Star is on, it also walks to the bubbles
  nearby, golden ones first. The Pop Star is read off the buff bar, and the rest of the time bubbles are not looked for. In
  stays for mobs, petals, tokens, fruits or what a planter dropped it leaves them alone. Balloons are told apart by their
  colour and the bar that hangs in front of them (`bss/macro/bubbles.py`). Tried on recorded pictures only so far.
- **Falling coconuts**: seen from above, the green circle where one will land shows some 3 seconds before. The macro walks
  there when it can be in time and stays until the circle is gone, so until it has landed: that turns pollen from your bag into honey and gives Haste.
  Only a token that a quest needs comes first. The switch is "Catch falling coconuts" beside the tokens, in a terminal
  `--no-coconuts` (`bss/macro/coconuts.py`). In 1,271 recorded pictures it found 33 circles and, looking down, nothing that
  was none; in 8 minutes in Pineapple it stood under
  5 of 11, each until after the hit, and Coconut Haste came on with 4 of them.
- **Stump Snail**: in the Stump field the macro looks for the snail's health bar, for a quest as well as when it only
  gathers. While the snail is there it stays within 4.5 tiles of the field's middle, as the snail goes round along the edge
  and its head hurts, and goes for Impale and Rage before all other tokens (`bss/macro/snail.py`), up to 6.2 tiles from
  the middle. It finds these two by their black and orange rims as well, as from above little else shows of them
  (`bss/macro/rims.py`); now and then that is another token with such a rim. Once the snail is beaten, or
  when it isn't there, the field's own pattern is walked as usual. Petals of a quest still come before any token.
  When it is beaten the game offers a new Shell Amulet: the macro keeps your old one, or takes the new one if you switch on
  "Replace the old snail amulet" (Collect, Stump Snail; in a terminal `--replace-snail-amulet`). Neither can be undone, and
  this has not been seen in the game yet. If the macro can't read the window it leaves it open for you and stops.
- **Coconut Crab**: when it comes, the macro stays and collects tokens out of its reach, Impale and Rage first. It keeps
  moving, stays away from the claws and walks out of the red circles before the coconuts land (`bss/macro/dodge.py`,
  `claws.py`). With less than two thirds of the health left, or when it can't see enough (camera from above or tokens
  switched off, petal quests, no pictures), it runs out of the field by the way home and gathers in other fields for the
  next 2 hours: your next one in turn, another quest's, or else Pumpkin (`bss/macro/crab.py`).
- **Planters** (off until you switch it on, on the Macro page, Collect): up to three, each with its field. The macro
  places them near the sprinkler, collects them when they are grown if you like, and then gathers there for 1.5 minutes
  for the drops. One of your own that stands somewhere already: set it to **Leave this one alone**.
- **Vicious Bee** (off until you switch it on, on the Macro page, Collect): when it gets dark, the macro
  empties the bag, looks through up to six fields one after the other until the bee comes out, and fights it. Once an
  hour, or every night while a quest asks for it. The character can die in the fight; that costs only time and
  the pollen in the bag (`bss/macro/vicious.py`). Not yet tried in the game.
- **Discord**: messages about a run in a channel of yours: start and end, honey so far, quests, fields, what was
  collected, problems (with a ping, if you like). With **Add the chart to honey reports**, on unless you switch it off,
  the honey chart comes with them as a picture. Set it up on the Macro page's Discord tab. The webhook's address is a secret; it is kept in
  `bss_macro_settings.json` on this computer only.
- **Discord bot**: commands for the macro from anywhere: `/status`, `/screenshot`, `/honey`, `/quests`, `/pause`,
  `/resume`, `/hop`, `/stop` and `/start`. You make the bot yourself; the steps are on the Discord tab. Only you can use it and
  only you see its answers. It never brings Roblox to the front while somebody is using the computer, unless you say so.
  It runs as a small program of its own and goes on when you close the tracker; switch it off on that tab. It can't
  answer while the computer is off or asleep. After a restart of Windows, open the tracker once. Its token is a secret
  like the webhook's address.
- **Another server** (done in the game on 2026-12-29, but not yet through the bot): `/hop`, or `python -m bss.macro.hop`, takes the
  macro to another public server. First it goes home and makes honey of all that is in the bag and the hive balloon, which gives
  the Balloon Blessing; only when the balloon is used up does it leave. Roblox's public list says which servers have room, and
  Roblox's own log on this computer whether it really was another one. Then it claims a hive there and goes on. Without a
  run, the second one does just this and ends.

See what it reads and would do next, without moving:

```powershell
python -m bss.macro quests
```

Settings are kept in `bss_macro_settings.json` (with a second copy, `bss_macro_settings.backup.json`, that counts when
the first one is damaged or gone; updates touch neither), patterns in `bss_patterns/`, runs in `bss_macro_runs/`, and the quests
it handed in, for the tracker to count, in `bss_quests_done.jsonl`; none of them go into git. `check-routes` validates the route files and `dry-run` runs the loop in simulated time.
Screen positions were measured on a 1920x1009 window.

## Code layout

| Module | What's in it |
| --- | --- |
| `bss/paths.py` | Where files live (project folder, save file, pictures, scans, OCR script) |
| `bss/tracker/data.py` | Recipes, goals, quests, quest lines, shops, default inventory |
| `bss/tracker/planning.py` | Crafting maths: plan, shopping, craft order, gather rates, time to goal |
| `bss/tracker/hive.py`, `bss/data/hive.json` | The Hive builder: bees, combos and guide hives, beequips; which combos work, the rating, the advice |
| `bss/tracker/ocr_parse.py` | Turning OCR text into items and counts; merging the screens of a scan |
| `bss/tracker/inventory_grid.py`, `inventory_counts.py` | The inventory in Grid View: which item a cell shows, and its count |
| `bss/tracker/inventory_scan.py` | Opening, scrolling and screenshotting the in-game inventory |
| `bss/core/ocr.py` | Running `bss_ocr.ps1` through PowerShell |
| `bss/core/capture.py` | Screen capture, the Roblox window, mouse input |
| `bss/tracker/handed_in.py` | The list of quests the macro handed in, for the Quests page to count |
| `bss/core/hotkey.py` | Global hotkeys and the short sounds that go with them |
| `bss/core/clicker.py` | The autoclicker |
| `bss/ui/theme.py` | The look: colours, fonts, smooth shapes |
| `bss/ui/widgets.py` | Buttons, cards, boxes, switches, scrolling |
| `bss/ui/shell.py` | The window round the pages: sidebar, search, back and forward, wheel and keys, keeping pages |
| `bss/ui/pages/` | One module for each page |
| `bss/ui/app.py` | Your numbers, scanning, saving |
| `bss/macro/easiest.py` | How long each quest still takes, how fast things came in so far, and from that what to do first |
| `bss/ui/macro_page.py` | The Macro page |
| `bss/core/contracts.py` | Macro basics: key names, clocks, the key controller with stop, frames |
| `bss/core/input.py` | Real keyboard input (SendInput scancodes); only sends once armed, stops if Roblox loses focus |
| `bss/core/vision.py`, `bss/core/png.py` | Screen checks driven by `bss/data/ui_profile.json`; PNG reader |
| `bss/macro/stopping.py` | The stop signal every run listens to, and the key-ups for a run that hangs |
| `bss/macro/bot.py`, `bss/macro/now.py`, `bss/core/websocket.py` | The Discord bot, what it knows of the run, and its connection |
| `bss/macro/memory.py` | Memory Match: which tile next, what the board shows, the errand |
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
The ways home end differently from Natro's: along the hive row only until your own hive's prompt shows, and not to the
ramp first and back. A few long pushes against a wall end once the picture shows that the character stands.

Recipes, item pictures and the field stamps come from the [Bee Swarm Simulator Wiki](https://bee-swarm-simulator.fandom.com/).
The faces of the bees are from [hiveutils](https://github.com/hiveutils/hiveutils.github.io) (MIT, see `third_party/hiveutils/`), the
pictures of beequips and the bears' stickers from [bssmeta.org](https://bssmeta.org/) and [bssmvalues.com](https://bssmvalues.com/).
What the Hive Combos need and do, the guide hives and who wears which beequip are from bssmeta.org and the players' guides it
links to, [cixgaming.com](https://cixgaming.com/) and the same wiki; the rating and the advice are worked out here.
Bee Swarm Simulator is a Roblox game by Onett; this project isn't affiliated with it.
