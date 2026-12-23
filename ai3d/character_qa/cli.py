"""Command line access to the same implementation Studio uses.

    python3 -m ai3d.character_qa.cli inspect  outputs/<name>/07_rigged.glb
    python3 -m ai3d.character_qa.cli repair   outputs/<name>/07_rigged.glb
    python3 -m ai3d.character_qa.cli revisions outputs/<name>

``inspect`` never writes to the asset. ``repair`` never writes over it either:
it publishes a new numbered sibling revision and leaves the original alone.

Neither command needs Blender, a GPU or a local model.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ai3d.character_qa import VERSION
from ai3d.character_qa.api import inspect_character, repair_character
from ai3d.character_qa.glb import GlbError
from ai3d.character_qa.report import FAIL, NEEDS_REVIEW
from ai3d.character_qa.revisions import RevisionError, list_revisions


def _overrides(pairs):
    out = {}
    for item in pairs or []:
        if "=" not in item:
            raise ValueError(f"Expected key=value, got {item!r}")
        key, _, value = item.partition("=")
        try:
            out[key.strip()] = json.loads(value)
        except ValueError:
            out[key.strip()] = value
    return out


def _print_report(report, args):
    if args.json:
        json.dump(report.as_dict(), sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        print(report.text_summary(verbose=args.verbose))
    if args.report:
        path = report.write(Path(args.report))
        if not args.json:
            print("report written to", path)


def cmd_inspect(args):
    if not Path(args.path).is_file():
        raise OSError(f"{args.path} is not a file")
    report = inspect_character(args.path, _overrides(args.set))
    _print_report(report, args)
    # 0 clean, 1 something blocks release, 2 a human must look.
    if report.blocking():
        return 1
    return 2 if report.verdict() == NEEDS_REVIEW else 0


def _repair_exit(result):
    """0 repaired and clean, 1 repaired but still blocked, 2 nothing published.

    A revision that still fails a gate must never report success, or a hard
    failure quietly becomes a game-ready result.
    """
    if not result["applied"]:
        return 2
    after = result.get("after")
    return 1 if (after is not None and after.blocking()) else 0


def cmd_repair(args):
    if not Path(args.path).is_file():
        raise OSError(f"{args.path} is not a file")
    result = repair_character(
        args.path, _overrides(args.set), destination=args.output,
        dry_run=args.dry_run, carry_from=args.carry_from,
        max_attempts=args.max_attempts)
    if args.json:
        payload = dict(result)
        payload["before"] = result["before"].as_dict()
        payload["after"] = result["after"].as_dict() if result["after"] else None
        json.dump(payload, sys.stdout, indent=2, default=str)
        sys.stdout.write("\n")
        return _repair_exit(result)

    before, after = result["before"], result["after"]
    print(f"AI3D character repair {VERSION}")
    print(f"source : {result['source']}")
    bc = before.counts()
    print(f"before : {before.verdict()} · pass={bc['pass']} fail={bc['fail']} "
          f"warning={bc['warning']} needs_review={bc['needs_review']}")
    for check in before.blocking():
        print(f"         blocked by {check.id}: {check.finding}")
    for attempt in result["attempts"]:
        print(f"attempt {attempt['attempt']}: {attempt['status']} · "
              f"{attempt.get('verdict', '-')} · "
              f"blocking={attempt.get('blocking', [])}")
    if after is not None:
        ac = after.counts()
        print(f"after  : {after.verdict()} · pass={ac['pass']} fail={ac['fail']} "
              f"warning={ac['warning']} needs_review={ac['needs_review']}")
        for check in after.blocking():
            print(f"         still blocked by {check.id}: {check.finding}")
    for note in result["limitations"]:
        print("note   :", note)
    if result["published"]:
        print("published:", result["published"])
        print("open in Studio:",
              Path(result["published"]) / Path(result["source"]).name)
        if result.get("after") is not None and result["after"].blocking():
            print("WARNING: this revision still fails "
                  + ", ".join(c.id for c in result["after"].blocking())
                  + ". It is an improvement, not a release-ready character.")
    else:
        print("published: nothing; the original is unchanged")
    return _repair_exit(result)


def cmd_revisions(args):
    rows = list_revisions(args.home)
    if args.json:
        json.dump(rows, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    if not rows:
        print("no repair revisions beside", args.home)
        return 0
    for row in rows:
        provenance = row.get("provenance") or {}
        after = provenance.get("after", {})
        print(f"{row['name']}  verdict={after.get('verdict', '?')} "
              f"blocking={after.get('blocking', [])}")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python3 -m ai3d.character_qa.cli", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=VERSION)
    subs = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine-readable output")
    common.add_argument("--set", action="append", metavar="KEY=VALUE",
                        help="override one threshold, repeatable")

    inspect = subs.add_parser("inspect", parents=[common],
                              help="read-only inspection; writes nothing")
    inspect.add_argument("path", type=Path)
    inspect.add_argument("--report", type=Path, help="also write the JSON report here")
    inspect.add_argument("--verbose", action="store_true",
                         help="list passing checks too")
    inspect.set_defaults(func=cmd_inspect)

    repair = subs.add_parser("repair", parents=[common],
                             help="publish a repaired revision beside the original")
    repair.add_argument("path", type=Path)
    repair.add_argument("--output", type=Path,
                        help="explicit revision directory (must not exist)")
    repair.add_argument("--carry-from", type=Path,
                        help="directory to copy companion assets from")
    repair.add_argument("--max-attempts", type=int)
    repair.add_argument("--dry-run", action="store_true",
                        help="evaluate the repair without writing a revision")
    repair.set_defaults(func=cmd_repair)

    revisions = subs.add_parser("revisions", parents=[common],
                                help="list published repair revisions")
    revisions.add_argument("home", type=Path)
    revisions.set_defaults(func=cmd_revisions)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (GlbError, RevisionError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
