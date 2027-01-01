"""Command line for the macro. Only run and quests touch the game.

    python -m bss.macro run [--mode field|quests|fruit] [--field Sunflower] [--minutes 60] ...
    python -m bss.macro quests                      read your quests and show what it would do
    python -m bss.macro import-pattern FILE|FOLDER  add your own .ahk gather patterns
    python -m bss.macro import-natro FOLDER         patterns and field setups from your Natro folder
    python -m bss.macro patterns                    list patterns and which field uses which
    python -m bss.macro check-routes
    python -m bss.macro dry-run [--field Sunflower] [--minutes 20] [--slot 3] [--speed 28]
                                [--pattern snake] [--size M] [--reps 3]

What you don't give on the command line comes from bss_macro_settings.json.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from bss.macro import dryrun  # noqa: E402
from bss.macro.fruit import FRUITS  # noqa: E402
from bss.macro.patterns import PATTERNS, SIZES  # noqa: E402
from bss.macro.settings import HIVES, QUEST_ORDERS, SPRINKLERS  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m bss.macro", description="BSS macro")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("check-routes", help="validate every route file")
    d = sub.add_parser("dry-run", help="run the macro loop against the simulator")
    d.add_argument("--field", default="Sunflower")
    d.add_argument("--minutes", type=float, default=20)
    d.add_argument("--slot", type=int, default=3, help="hive slot 1-6")
    d.add_argument("--speed", type=float, default=27,
                   help="your base movespeed (27); guards and buffs are added by the speed model")
    d.add_argument("--pattern", default="snake", choices=sorted(PATTERNS))
    d.add_argument("--size", default="M", choices=list(SIZES))
    d.add_argument("--reps", type=int, default=3)
    r = sub.add_parser("run", help="run the macro on the real game (F7 stops it, or minimise Roblox)")
    r.add_argument("--mode", choices=("field", "quests", "fruit"), help="gather in one field, work through "
                                                                        "quests, or farm fruit")
    r.add_argument("--fruits", help="with --mode fruit: blueberry, strawberry, pineapple, sunflower_seed; each in the field "
                                     "that drops most of it")
    r.add_argument("--field", help="the field to gather in (with --mode quests: in between quests)")
    r.add_argument("--fields", help='gather in these in turn, each with its own minutes, e.g. '
                                    '"Pine Tree:45, Rose:10" (saved nowhere)')
    r.add_argument("--auto-quests", help='turn finished quests in and take the next from these givers, e.g. "Bucko Bee"')
    r.add_argument("--dispensers", help="collect these when ready: blueberry, strawberry, glue (uses a Gumdrop), "
                                         "ant_pass, wealth_clock")
    r.add_argument("--beesmas", help="collect from these machines of the event when ready, once their quests are done: "
                                      "stockings, wreath, feast, gingerbread, snow_machine, candles, samovar, lid_art, "
                                      "gummy_beacon; quests: work on its quests too")
    r.add_argument("--memory-match", help="play these when ready: normal (25,000 honey a game), mega (500,000), night "
                                           "(5 million), extreme (25 million), winter (100 snowflakes)")
    r.add_argument("--memory-blacklist", help='what not to match for there, e.g. "treat, sunflower_seed"')
    r.add_argument("--feed-berries", action="store_true",
                   help="feed your bees the blueberries or strawberries that a quest of Bucko Bee or Riley Bee asks for")
    r.add_argument("--ant-quests", action="store_true", help="use an Ant Pass for quests that need ants")
    r.add_argument("--replace-snail-amulet", action="store_true",
                   help="when the Stump Snail is beaten, replace your Shell Amulet with the new one (can't be undone)")
    r.add_argument("--vicious", action="store_true", help="hunt the Vicious Bee at night (the character can die)")
    r.add_argument("--quest-minutes", type=float, help="longest stay in a field for a quest (default: the field's own)")
    r.add_argument("--quests", help='work on these first, e.g. "Brown Bear, Riley Bee: Extraction" (with '
                                     '--only-listed: on no others). Goes by this list unless --quest-order says otherwise')
    r.add_argument("--quest-order", choices=QUEST_ORDERS, help="tasks: what gets quests finished soonest: mobs that are back, "
                                                               "then the quest with the least work left, its pollen first; "
                                                               "list: by --quests or the list on the Macro page")
    r.add_argument("--only-listed", action="store_true", help="leave quests not named in --quests alone, but for those "
                                                                 "of the --auto-quests givers")
    r.add_argument("--bloom-field", help="where to go for a quest that takes any petals")
    r.add_argument("--move", choices=("cannon", "walk"), help="how to travel where Natro has both ways")
    r.add_argument("--minutes", type=float, help="end by itself after this long (default: the time limit on the "
                                                 "tracker's Macro page; without one it runs until you stop it)")
    r.add_argument("--slot", type=int, help="your hive slot, 1-6 from the cannon end (left out: the macro finds it)")
    r.add_argument("--speed", type=float, help="your base movespeed")
    r.add_argument("--pattern", help="a built-in or imported pattern, instead of the field's own")
    r.add_argument("--size", choices=list(SIZES))
    r.add_argument("--reps", type=int)
    r.add_argument("--until", type=float, help="go and convert when the bag is this full (%%)")
    r.add_argument("--gather-minutes", type=float)
    r.add_argument("--sprinkler", choices=("1", "off"), help="place the sprinkler from hotbar slot 1 (default), or not")
    r.add_argument("--sprinkler-type", choices=tuple(SPRINKLERS), help="which sprinkler you have (default: the one chosen "
                                                                       "on the Macro page)")
    r.add_argument("--level-camera", action="store_true", help="don't look down on the field from above; the macro "
                                                                "sees no tokens then")
    r.add_argument("--no-pins", action="store_true", help="don't pin quests, open the quest menu to read them")
    r.add_argument("--no-tokens", action="store_true", help="stay with the pattern, don't walk to tokens")
    r.add_argument("--no-buffs", action="store_true", help="choose tokens by fixed values, whatever buffs are on")
    r.add_argument("--no-coconuts", action="store_true", help="don't walk to falling coconuts")
    r.add_argument("--hive", choices=HIVES, help="your hive's colour: which tokens are worth the most")
    r.add_argument("--no-click", action="store_true", help="don't hold the mouse button to swing the tool")
    q = sub.add_parser("quests", help="open the quest menu, read it and show the plan (nothing else is done)")
    q.add_argument("--quests", help="as for run")
    q.add_argument("--quest-order", choices=QUEST_ORDERS, help="as for run")
    i = sub.add_parser("import-pattern", help="add your own .ahk patterns")
    i.add_argument("paths", nargs="+")
    n = sub.add_parser("import-natro", help="take over patterns and field setups from a Natro Macro folder")
    n.add_argument("folder")
    sub.add_parser("patterns", help="list the patterns and each field's setup")
    args = ap.parse_args(argv)

    from bss.macro import settings as st
    settings = st.load()
    if args.command in ("run", "quests") and args.quests is not None:
        settings["quests"] = [w.strip() for w in args.quests.split(",") if w.strip()]
        settings["quest_order"] = "list"
    if args.command in ("run", "quests") and args.quest_order:
        settings["quest_order"] = args.quest_order
    if args.command == "run":
        for key, value in (("mode", args.mode), ("field", args.field), ("move", args.move), ("minutes", args.minutes),
                           ("hive_slot", args.slot), ("speed", args.speed), ("bloom_field", args.bloom_field)):
            if value is not None:
                settings[key] = value
        if args.fruits:
            settings["fruits"] = names_from(args.fruits, FRUITS)
        settings["only_listed"] = args.only_listed or settings["only_listed"]
        settings["feed_berries"] = args.feed_berries or settings["feed_berries"]
        settings["ant_quests"] = args.ant_quests or settings["ant_quests"]
        settings["replace_snail_amulet"] = args.replace_snail_amulet or settings["replace_snail_amulet"]
        settings["vicious"]["on"] = args.vicious or settings["vicious"]["on"]
        settings["overhead"] = settings["overhead"] and not args.level_camera
        settings["pin_quests"] = settings["pin_quests"] and not args.no_pins
        settings["tokens"]["on"] = settings["tokens"]["on"] and not args.no_tokens
        settings["tokens"]["buffs"] = settings["tokens"]["buffs"] and not args.no_buffs
        settings["tokens"]["coconuts"] = settings["tokens"]["coconuts"] and not args.no_coconuts
        settings["tokens"]["hive"] = args.hive or settings["tokens"]["hive"]
        if args.quest_minutes:
            settings["quest_minutes"] = args.quest_minutes
        for key, text, known in (("auto_quests", args.auto_quests, st.GIVERS),
                                 ("dispensers", args.dispensers, settings["dispensers"]),
                                 ("beesmas", args.beesmas, settings["beesmas"])):
            if text is None:
                continue
            chosen = names_from(text, known)
            settings[key] = chosen if key == "auto_quests" else {d: d in chosen for d in known}
        if args.memory_match is not None:
            chosen = names_from(args.memory_match, st.MEMORY_GAMES)
            settings["memory_match"]["games"] = {g: g in chosen for g in st.MEMORY_GAMES}
        if args.memory_blacklist is not None:
            settings["memory_match"]["blacklist"] = names_from(args.memory_blacklist, st.memory_items())
        if args.fields:
            fields_in_turn(settings, args.fields)
        elif args.field:
            settings["rotation"] = []
        if args.sprinkler:
            settings["sprinkler_key"] = st.safe_sprinkler_key(args.sprinkler)
        settings["sprinkler_type"] = args.sprinkler_type or settings["sprinkler_type"]
        from bss.macro import live
        ctx = live.run(settings, pattern=args.pattern, size=args.size, reps=args.reps, until_pct=args.until,
                       gather_minutes=args.gather_minutes, click=not args.no_click)
        print("ended:", getattr(ctx, "result", "stopped"))
        return 0
    if args.command == "quests":
        return show_quests(settings)
    if args.command == "import-pattern":
        return show_import(st.import_patterns(args.paths))
    if args.command == "import-natro":
        results, done = st.import_natro(args.folder, settings)
        st.save(settings)
        print(f"Field setups taken over: {', '.join(done) or 'none'}")
        return show_import(results)
    if args.command == "patterns":
        print("Patterns:", ", ".join(st.pattern_names()))
        for f, d in sorted(settings["fields"].items()):
            print(f"  {f:<13} {d['pattern']} {d['size']} x{d['reps']}, camera {d['turns']:+d}, "
                  f"sprinkler {d['sprinkler']} {d['distance']}, {d['minutes']:g} min")
        return 0

    if args.command == "check-routes":
        bad = 0
        for name, status, measured in dryrun.check_routes():
            bad += status != "ok"
            print(f"{name:<18} {status}{'' if measured or status != 'ok' else '  (placeholder numbers)'}")
        return 1 if bad else 0
    ctx = dryrun.run(minutes=args.minutes, field=args.field, hive_slot=args.slot, speed=args.speed,
                     pattern=args.pattern, size=args.size, reps=args.reps)
    print(dryrun.report(ctx))
    return 0


def names_from(text, known):
    """The known names in a comma-separated list, however they are spelled; anything else is an error."""
    plain = {k.lower().replace(" ", "").replace("_", ""): k for k in known}
    out = []
    for word in filter(None, (w.strip() for w in text.split(","))):
        name = plain.get(word.lower().replace(" ", "").replace("_", ""))
        if name is None:
            raise SystemExit(f"unknown name {word!r}; choose from {', '.join(known)}")
        out.append(name)
    return out


def fields_in_turn(settings, text):
    """"Pine Tree:45, Rose" -> settings["rotation"], and that field's minutes where given."""
    from dataclasses import asdict

    from bss.macro.engine import load_fields
    from bss.macro.settings import FieldSetup, setup_for
    turns = []
    for part in filter(None, (p.strip() for p in text.split(","))):
        name, _, minutes = part.partition(":")
        field = names_from(name, load_fields())[0]
        turns.append(field)
        if minutes.strip():
            setup = setup_for(settings, field) or FieldSetup()
            setup.minutes = float(minutes)
            settings["fields"][field] = asdict(setup)
    settings["field"], settings["rotation"] = turns[0], turns if len(turns) > 1 else []


def show_import(results):
    for name, why in results:
        print(f"  {name:<32} {'ok' if why is None else 'not imported: ' + why}")
    return 1 if any(why for _n, why in results) else 0


def show_quests(settings):
    import time

    from bss.core.capture import ScreenDriver
    from bss.core.ocr_service import OcrService
    from bss.macro import easiest, quests
    from bss.macro.errands import ErrandState
    from bss.macro.live import focus_game
    drv = ScreenDriver()
    if not focus_game(drv):
        print("Roblox isn't open")
        return 1
    with OcrService() as ocr:
        found = quests.QuestMenu(drv, ocr, time.sleep).read()
    if found is None:
        print("Couldn't open the quest menu")
        return 1
    when = {"errands": ErrandState(), "wall": time.time()}
    in_turn, takes = quests.rank(found, settings["quests"], settings["only_listed"], settings["auto_quests"],
                                 settings["beesmas"]["quests"]), {}
    if quests.by_task(settings):
        when["paces"] = easiest.Paces(settings, when["errands"])
        lefts = easiest.order(found, settings, **when)
        in_turn = [q for q in in_turn if q.done] + [x.quest for x in lefts]
        takes = {x.quest.title: f"  ({easiest.about(x.minutes)}{'' if x.whole else ', and the rest needs you'})"
                 for x in lefts if x.doable}
    for q in in_turn:
        print(q.title + ("  (finished: turn it in)" if q.done else takes.get(q.title, "")))
        for o in q.objectives:
            trip = {"feed": "feed the bees" if quests.feeds(q, o, settings) else None,
                    "ant": "Ant Challenge", "booster": f"{o.colour} field booster",
                    "vicious": "a Vicious Bee, at night"}.get(o.kind)
            where = "done" if o.done else trip or "/".join(quests.fields_for(o, settings, quests.load_data())) \
                or "not something it can do"
            print(f"    {o.text}  -> {where}")
    if settings["quest_order"] == "tasks":
        parts = [x for x in quests.upcoming(found, settings, **when) if x.objective]
        print("In this order:" if parts else "")
        for i, x in enumerate(parts, 1):
            print(f"    {i}. {x.why}  -> {x.field or x.action}")
    plan = quests.choose(found, settings, **when)
    what = plan and (plan.field or f"{plan.action.replace('_', ' ')} {plan.giver or plan.colour or ''}".strip())
    print("Next:", f"{what} ({plan.why})" if plan else f"no quest to work on; gathering in {settings['field']} "
                                                     f"({quests.in_words(quests.waiting(found, settings, **when))})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
