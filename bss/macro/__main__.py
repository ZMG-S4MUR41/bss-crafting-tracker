"""Command line for the macro. Only simulated runs for now; nothing here touches the game.

    python -m bss.macro check-routes
    python -m bss.macro dry-run [--field Sunflower] [--minutes 20] [--slot 3] [--speed 28]
                                [--pattern snake] [--size M] [--reps 3]
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from bss.macro import dryrun  # noqa: E402
from bss.macro.patterns import PATTERNS, SIZES  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m bss.macro", description="BSS macro (simulator only for now)")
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
    args = ap.parse_args(argv)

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
