"""Offline analysis of three distinct battery trials. No USB access."""
import argparse
import csv
import json
from pathlib import Path

from .power import FIRST_PACK_MAH, integrate, number


def charge(lines, max_gap, *, known_start=False, stable=60):
    """Bracket a transition to charge complete. A disconnect is not completion."""
    rows = csv.DictReader(lines)
    if rows.fieldnames != ["time_s", "into_pack_ma", "status"]:
        raise ValueError("expected time_s,into_pack_ma,status")
    gap = number(max_gap, "maximum gap")
    previous = candidate = None
    delivered = 0.0
    for row in rows:
        if None in row or not all(row.values()):
            raise ValueError("incomplete sample")
        at = number(row["time_s"], "time")
        current = number(row["into_pack_ma"], "meter current")
        status = row["status"]
        if status not in ("charging", "complete"):
            raise ValueError("charge status ambiguous or power interrupted")
        if previous is None:
            if status != "charging" or known_start and at != 0:
                raise ValueError("start with an active reading and use t=0 for a known start")
            start = at
        else:
            prior, ma = previous
            if not 0 < at - prior <= gap:
                raise ValueError("time reversed or monitoring gap")
            delivered += (current + ma) * (at - prior) / 7200
            if status == "charging":
                candidate = None
            elif candidate is None:
                candidate = (prior - start, at - start, delivered)
            elif at - start - candidate[1] >= stable:
                return dict(complete=True, observed_bounds_s=candidate[:2],
                            charge_time_bounds_s=candidate[:2] if known_start else None,
                            observed_input_mah=candidate[2])
        previous = at, current
    if previous is None:
        raise ValueError("no samples")
    return dict(complete=False, observed_bounds_s=None, charge_time_bounds_s=None,
                observed_input_mah=delivered)


def retention(lines):
    rows = csv.DictReader(lines)
    if rows.fieldnames != ["time_s", "resting_mv"]:
        raise ValueError("expected time_s,resting_mv")
    first = last = None
    for row in rows:
        if None in row or not all(row.values()):
            raise ValueError("incomplete reading")
        at = number(row["time_s"], "time")
        mv = number(row["resting_mv"], "voltage")
        if not mv or last and at <= last[0]:
            raise ValueError("invalid voltage or time order")
        last = at, mv
        first = first or last
    if first == last:
        raise ValueError("need two powered-off readings")
    return dict(seconds=last[0] - first[0], start_mv=first[1], end_mv=last[1],
                change_mv=last[1] - first[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=["charge", "runtime", "retention"])
    parser.add_argument("file", type=Path)
    parser.add_argument("--max-gap-s", type=float, default=5)
    parser.add_argument("--known-start", action="store_true")
    parser.add_argument("--capacity-mah", type=float, default=FIRST_PACK_MAH)
    args = parser.parse_args()
    if args.known_start and args.kind != "charge":
        parser.error("--known-start applies to charging only")
    try:
        with args.file.open(encoding="utf-8-sig", newline="") as data:
            if args.kind == "charge":
                report = charge(data, args.max_gap_s, known_start=args.known_start)
            elif args.kind == "runtime":
                report = integrate(data, capacity_mah=args.capacity_mah, max_gap_s=args.max_gap_s)
            else:
                report = retention(data)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
