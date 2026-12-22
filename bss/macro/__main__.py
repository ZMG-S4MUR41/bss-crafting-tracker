"""Command line for the macro. Only run and quests touch the game.

    python -m bss.macro run [--mode field|quests] [--field Sunflower] [--minutes 60] ...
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
from bss.macro.patterns import PATTERNS, SIZES  # noqa: E402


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
    r = sub.add_parser("run", help="run the macro on the real game (click away from Roblox to stop)")
    r.add_argument("--mode", choices=("field", "quests"), help="gather in one field, or work through quests")
    r.add_argument("--field", help="the field to gather in (with --mode quests: in between quests)")
    r.add_argument("--quests", help='work on these first, e.g. "Brown Bear, Riley Bee: Extraction"')
    r.add_argument("--only-listed", action="store_true", help="leave quests not named in --quests alone")
    r.add_argument("--bloom-field", help="where to go for a quest that takes any petals")
    r.add_argument("--move", choices=("cannon", "walk"), help="how to travel where Natro has both ways")
    r.add_argument("--minutes", type=float, help="stop starting new tasks after this long")
    r.add_argument("--slot", type=int, help="your hive slot, 1-6 from the cannon end (left out: the macro finds it)")
    r.add_argument("--speed", type=float, help="your base movespeed")
    r.add_argument("--pattern", help="a built-in or imported pattern, instead of the field's own")
    r.add_argument("--size", choices=list(SIZES))
    r.add_argument("--reps", type=int)
    r.add_argument("--until", type=float, help="go and convert when the bag is this full (%%)")
    r.add_argument("--gather-minutes", type=float)
    r.add_argument("--sprinkler", choices=("1", "off"), help="place the sprinkler from hotbar slot 1 (default), or not")
    r.add_argument("--no-click", action="store_true", help="don't hold the mouse button to swing the tool")
    q = sub.add_parser("quests", help="open the quest menu, read it and show the plan (nothing else is done)")
    q.add_argument("--quests", help="as for run")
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
    if args.command == "run":
        for key, value in (("mode", args.mode), ("field", args.field), ("move", args.move), ("minutes", args.minutes),
                           ("hive_slot", args.slot), ("speed", args.speed), ("bloom_field", args.bloom_field)):
            if value is not None:
                settings[key] = value
        settings["only_listed"] = args.only_listed or settings["only_listed"]
        if args.sprinkler:
            settings["sprinkler_key"] = st.safe_sprinkler_key(args.sprinkler)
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


def show_import(results):
    for name, why in results:
        print(f"  {name:<32} {'ok' if why is None else 'not imported: ' + why}")
    return 1 if any(why for _n, why in results) else 0


def show_quests(settings):
    import time

    from bss.core.capture import ScreenDriver
    from bss.core.ocr_service import OcrService
    from bss.macro import quests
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
    for q in quests.rank(found, settings["quests"], settings["only_listed"]):
        print(q.title + ("  (finished: turn it in)" if q.done else ""))
        for o in q.objectives:
            where = "done" if o.done else "/".join(quests.fields_for(o, settings, quests.load_data())) or "not something it can do"
            print(f"    {o.text}  -> {where}")
    plan = quests.choose(found, settings)
    print("Next:", f"{plan.field} ({plan.why})" if plan else f"no quest to work on; gathering in {settings['field']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
