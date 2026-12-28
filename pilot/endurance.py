"""Private activity traces from verified Edith wireless replies."""
import argparse
import csv
from dataclasses import astuple, dataclass
import os
from pathlib import Path
import struct
import time

COUNTERS = struct.Struct("!8I")


@dataclass(frozen=True)
class Usage:
    elapsed_ms: int
    station_ms: int
    display_ms: int
    host_absent_ms: int
    starts: int
    retries: int
    join_ms: int
    scaling: int

    def __post_init__(self):
        if (not 0 < self.elapsed_ms <= 86401000 or
                not 0 <= self.station_ms <= self.elapsed_ms or
                not 0 <= self.display_ms <= self.elapsed_ms + 2 or
                not 0 <= self.host_absent_ms <= 0xffffffff or
                not 0 <= self.retries < self.starts or
                not 0 <= self.join_ms <= self.station_ms or self.scaling not in (0, 1)):
            raise ValueError("Invalid station counters")


FIELDS = ("time_ns", "uptime_s", "mv", "charging", "heap_bytes", "rest_s", *Usage.__annotations__)


def open_trace(path):
    # A fresh file for one badge session. No names, credentials or addresses.
    file = os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", newline="")
    try:
        csv.writer(file).writerow(FIELDS)
        file.flush()
        return file
    except BaseException:
        file.close()
        raise


def record(file, health, rest, usage):
    try:
        csv.writer(file).writerow((time.time_ns(), health.uptime, health.mv, health.charging,
                                   health.heap, rest, *astuple(usage)))
        file.flush()
    except OSError as exc:
        raise RuntimeError("Could not save the private trial trace") from exc


def summarize(file):
    rows = csv.DictReader(file)
    if tuple(rows.fieldnames or ()) != FIELDS:
        raise ValueError("Unexpected trace header")
    first = last = None
    reports = late = longest = host_free = 0
    peak_join = 0
    for row in rows:
        if None in row or None in row.values():
            raise ValueError("Incomplete sample")
        usage = Usage(*(int(row[field]) for field in Usage.__annotations__))
        uptime, rest = int(row["uptime_s"]), int(row["rest_s"])
        if rest and not 15 <= rest <= 120:
            raise ValueError("Invalid rest")
        if last is None:
            first, initial_rest = usage, rest
        else:
            gap = usage.elapsed_ms - last.elapsed_ms
            if (gap <= 0 or uptime < previous_uptime or rest != initial_rest or
                    not 0 <= usage.station_ms - last.station_ms <= gap + 1 or
                    not 0 <= usage.display_ms - last.display_ms <= gap + 2 or
                    usage.starts < last.starts or usage.retries < last.retries):
                raise ValueError("Discontinuous session")
            longest = max(longest, gap)
            late += gap > (rest + 15) * 1000
            # A missing USB host alone cannot establish the source of power.
            # Credit only consecutive observations within a lease interval.
            if (gap <= (rest + 15) * 1000 and last.host_absent_ms and
                    usage.host_absent_ms >= gap and int(row["charging"]) == previous_charge == 0):
                host_free += gap
        previous_charge = int(row["charging"])
        previous_uptime = uptime
        peak_join = max(peak_join, usage.join_ms)
        last = usage
        reports += 1
    if reports < 2:
        raise ValueError("At least two verified reports required")
    span = last.elapsed_ms - first.elapsed_ms
    return {"reports": reports, "elapsed_ms": span, "station_ms": last.station_ms - first.station_ms,
            "display_ms": last.display_ms - first.display_ms, "restarts": last.starts - first.starts,
            "retries": last.retries - first.retries, "peak_join_ms": peak_join,
            "longest_gap_ms": longest, "gaps_over_lease": late, "host_absent_intervals_ms": host_free}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    try:
        with parser.parse_args().file.open(newline="") as file:
            for name, value in summarize(file).items():
                print(name, value)
        print("Host absence is a proxy. These counters cannot measure current or remaining capacity.")
    except (OSError, ValueError, csv.Error):
        parser.exit(1, "Check the file and use one uninterrupted session per trace.\n")
