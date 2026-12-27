# Natro Macro paths (GPL-3.0)

The `.ahk` files in `paths/` are copied unchanged from
[Natro Macro](https://github.com/NatroTeam/NatroMacro) by NatroTeam, at commit
`094f9c7b97e27f05e23f04beebecb7396bff5fd9`, under the GNU General Public License v3.0
(`LICENSE.md` here is Natro's own copy of it).

What comes from Natro:

- `paths/gtf-*.ahk`, `paths/wf-*.ahk`: the walk to and from each field, unchanged.
- `paths/gtq-*.ahk`: the way to the quest givers Black Bear, Brown Bear, Bucko Bee, Honey Bee, Polar Bear and
  Riley Bee, unchanged.
- `paths/gtc-*.ahk`: the way to the Ant Pass, Glue, Blueberry and Strawberry dispensers and to the
  Wealth Clock, and to the machines of Beesmas (Stockings, Honey Wreath, Beesmas Feast, Gingerbread House, Snow
  Machine, Honeyday Candles, Samovar, Lid Art, Gummy Beacon), and to the
  machines of Memory Match (`gtc-normalmm`, `-megamm`, `-nightmm`, `-extrememm`, `-wintermm`), unchanged.
- `paths/gtb-*.ahk`: the way to the blue, red and Mountain Top field boosters, unchanged.
- `bss/data/routes/natro/`: those paths converted into this project's route files by
  `tools/natro_convert.py` (our camera faces away from the hives, so the directions are rewritten;
  distances and timings are Natro's). `ant_to_challenge`, `ant_stand` and `glue_inside` there are the
  short walks inside `nm_Ant` and `nm_GlueDis` (`submacros/natro_macro.ahk`), written as routes by hand.
  `gtc_*_after` are the walks over what those machines drop, from the
  same file (`AFTER` in the converter has their text).
- `bss/data/routes/natro_ramp.json` and `natro_cannon.json`: Natro's `nm_gotoRamp` and
  `nm_gotoCannon` (from `submacros/natro_macro.ahk` at the same commit) written as routes.

- `bss/data/natro_fields.json`: the camera heading each path ends with, and the sprinkler distances of
  `nm_setSprinkler`.
- `natro_claim`, `free_slots` and their tables in `bss/macro/rejoin.py`: `nm_claimHiveSlot`,
  `nm_detectHiveSlots` and `slotMove`, rewritten in Python.
- In `bss/macro/vicious.py`: the fields of the Vicious Bee, the bees each wants, the lines walked through them
  (`nm_locateVB`, fitted into our field maps), the square walked in the fight (`nm_killVB`) and the ground's two colours
  at night, rewritten in Python.
- In `bss/macro/memory.py`: where the tiles of a Memory Match are, the signs of a tile that is open or turning over and how
  long it is waited for (`nm_MemoryMatch` and `nm_SolveMemoryMatch` by OfficerAC, v1.1.2), rewritten in Python; which tile is
  next is our own. `bss/data/memory_pictures.json`: Natro's small pictures of the items and of the digits, read out of
  its script by `tools/natro_memory.py`.
- The idea of lining up on the Supreme Saturator (`nm_fieldDriftCompensation`); `bss/macro/sprinkler.py` is
  our own code.

Gather patterns you import (`bss_patterns/`) stay on your PC and aren't part of this repository.

Because of this, the project as a whole is distributed under GPL-3.0 (see `LICENSE` at the top).
This is meant to be temporary: a route recorder of our own can replace everything above, after
which this folder and the converted routes can be deleted.

Changes made here: none to the `.ahk` files. The converted routes press E only after the game's
prompt is read on screen ("Fire the Red Cannon", "Enter the Portal"), never blind as the originals do.
