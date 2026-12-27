"""Combine timestamped partial charge observations without bridging missing data."""
import argparse
import csv
from datetime import datetime, timedelta
from pathlib import Path

from observe import Charge, FIELDS


def samples(paths):
    for path in paths:
        with Path(path).open(encoding="ascii", newline="") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames != list(FIELDS):
                raise ValueError(f"Unexpected columns in {path}")
            for row in reader:
                for key in FIELDS[2:]:
                    row[key] = int(row[key])
                row["utc"] = datetime.fromisoformat(row["utc"])
                yield row


def summarize(rows):
    rows = sorted(rows, key=lambda r: r["utc"])
    if not rows:
        raise ValueError("No observations")
    trial = Charge()
    prev = None
    active = covered = 0
    end = None
    for row in rows:
        possible_end = trial.update(row)
        if prev and prev["boot"] == row["boot"] and prev["host_since_ms"] == row["host_since_ms"]:
            delta = row["ms"] - prev["ms"]
            wall = (row["utc"] - prev["utc"]).total_seconds()
            if (0 < delta <= 5000 and abs(delta / 1000 - wall) <= 1.5 and
                    all(r["host"] and r["reads"] >= 10 and 2700 <= r["mv"] <= 4300
                        for r in (row, prev))):
                covered += wall
                if (row["charging"] == prev["charging"] == 1 and
                        row["since_ms"] == prev["since_ms"]):
                    active += wall
        if possible_end is not None:
            end = row["utc"] - timedelta(milliseconds=row["ms"] - row["since_ms"])
            break
        prev = row
    span = (row["utc"] - rows[0]["utc"]).total_seconds()
    return dict(start=rows[0]["utc"], last=row["utc"], start_mv=rows[0]["mv"],
                last_mv=row["mv"], elapsed_s=round(span, 1), charging_s=round(active, 1),
                gap_s=round(max(0, span - covered), 1), possible_end=end)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, nargs="+")
    for key, value in summarize(samples(parser.parse_args().csv)).items():
        print(key, value)
