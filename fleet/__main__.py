"""Command-line interface for the offline venue tooling."""

import argparse
import json
from pathlib import Path

from .maintenance import review
from .observe import Venue, diagnostics
from .power import FIRST_PACK_MAH, budget, integrate
from .rehearsal import rehearse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    diag = commands.add_parser("diag", help="summarize one badge's saved serial log")
    diag.add_argument("file", type=Path)
    workers = commands.add_parser("workers", help="replay event-scoped worker JSONL")
    workers.add_argument("file", type=Path)
    workers.add_argument("--event", required=True)
    workers.add_argument("--as-of", type=int, required=True)
    maintenance = commands.add_parser("canary", help="review saved maintenance evidence")
    maintenance.add_argument("file", type=Path)
    power = commands.add_parser("power", help="integrate battery-side current CSV")
    power.add_argument("file", type=Path)
    estimate = commands.add_parser("budget", help="estimate runtime at an assumed battery-side average")
    estimate.add_argument("--average-ma", type=float, required=True)
    for command in (power, estimate):
        command.add_argument("--capacity-mah", type=float, default=FIRST_PACK_MAH)
        command.add_argument("--reserve", type=float, default=0.2)
    power.add_argument("--max-gap-s", type=float, required=True)
    rehearsal = commands.add_parser("rehearse", help="simulate venue outage and reconciliation")
    rehearsal.add_argument("size", type=int, choices=(25, 100, 500))
    args = parser.parse_args()
    exit_code = 0
    try:
        if args.command == "rehearse":
            report = rehearse(args.size)
            exit_code = 0 if report["passed"] else 1
        elif args.command == "diag":
            with args.file.open(encoding="utf-8-sig", errors="replace") as lines:
                report = diagnostics(lines)
            exit_code = 0 if report["samples"] and not report["malformed"] else 1
        elif args.command == "workers":
            venue = Venue(args.event)
            connections = []
            with args.file.open(encoding="utf-8-sig") as lines:
                for number, line in enumerate(lines, 1):
                    if line.strip():
                        try:
                            connection = venue.apply(json.loads(line))
                        except (ValueError, TypeError, KeyError) as error:
                            raise ValueError(f"{args.file}:{number}: {error}") from error
                        if connection:
                            connections.append(connection)
            report = {**venue.snapshot(args.as_of), "connections": connections}
        elif args.command == "canary":
            report = review(json.loads(args.file.read_text(encoding="utf-8-sig")))
            exit_code = {"canary_pass": 0, "stop": 1, "hold": 3}[report["decision"]]
        elif args.command == "budget":
            report = budget(args.average_ma, args.capacity_mah, args.reserve)
        elif args.command == "power":
            with args.file.open(encoding="utf-8-sig", newline="") as lines:
                report = integrate(lines, args.capacity_mah, args.reserve, max_gap_s=args.max_gap_s)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        parser.exit(2, f"fleet: {error}\n")
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
