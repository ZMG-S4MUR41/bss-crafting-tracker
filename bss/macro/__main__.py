"""Command line for the macro. check-routes and dry-run never touch the game; run does.

    python -m bss.macro check-routes
    python -m bss.macro dry-run [--field Sunflower] [--minutes 20] [--slot 3] [--speed 28]
                                [--pattern snake] [--size M] [--reps 3]
    python -m bss.macro run --field Sunflower [--slot 6] --speed 27 --minutes 10 [--sprinkler 1|off] [--no-click]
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
    r.add_argument("--field", default="Sunflower")
    r.add_argument("--minutes", type=float, default=10, help="stop starting new tasks after this long")
    r.add_argument("--slot", type=int, default=None,
                   help="your hive slot, 1-6 from the cannon end (left out: the macro finds it)")
    r.add_argument("--speed", type=float, default=27, help="your base movespeed")
    r.add_argument("--pattern", default="snake", choices=sorted(PATTERNS))
    r.add_argument("--size", default="M", choices=list(SIZES))
    r.add_argument("--reps", type=int, default=3)
    r.add_argument("--until", type=float, default=95, help="go and convert when the bag is this full (%%)")
    r.add_argument("--gather-minutes", type=float, default=15)
    r.add_argument("--sprinkler", default="1",
                   help="hotbar key of your sprinkler, placed in the middle of the pattern (default 1; off: none)")
    r.add_argument("--no-click", action="store_true", help="don't hold the mouse button to swing the tool")
    args = ap.parse_args(argv)

    if args.command == "run":
        from bss.macro import live
        ctx = live.run(field=args.field, hive_slot=args.slot, speed=args.speed, minutes=args.minutes,
                       pattern=args.pattern, size=args.size, reps=args.reps, until_pct=args.until,
                       gather_minutes=args.gather_minutes, sprinkler_key=None if args.sprinkler.lower() == "off" else args.sprinkler,
                       click=not args.no_click)
        print("ended:", getattr(ctx, "result", "stopped"))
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


if __name__ == "__main__":
    sys.exit(main())
