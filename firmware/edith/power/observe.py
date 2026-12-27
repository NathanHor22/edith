"""Read only Edith's voltage and charger status. Keep the CSV outside the repository."""
import argparse
import csv
import re
import time
from datetime import datetime, timezone
from pathlib import Path

LINE = re.compile(rb"power: run ([0-9a-f]{8}) ms (\d+) mv (-?\d+) low (\d+)/(\d+) "
                  rb"state (-?1|0) since (\d+) host ([01]) since (\d+)\b")
FIELDS = ("utc", "boot", "ms", "mv", "low", "reads", "charging", "since_ms", "host", "host_since_ms")


def read(port):
    port.write(b"p\n")
    end = time.monotonic() + 2
    while time.monotonic() < end:
        match = LINE.search(port.read_until(b"\n", 512))
        if match:
            stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            return dict(zip(FIELDS, [stamp, match[1].decode(), *map(int, match.groups()[1:])], strict=True))
    return None


class Charge:
    """Conservative end indication for a supervised, continuously connected run."""
    def __init__(self):
        self.previous = self.start = self.end = None

    def update(self, row):
        old = self.previous
        self.previous = row
        if (not old or old["boot"] != row["boot"] or not 0 < row["ms"] - old["ms"] <= 12000
                or row["host_since_ms"] != old["host_since_ms"]):
            self.start = self.end = None
        if not row["host"] or not 2700 <= row["mv"] <= 4300 or row["reads"] < 10:
            self.start = self.end = None
        elif row["charging"] == 1:
            if (self.start is None or self.end is not None or
                    (old and old["since_ms"] != row["since_ms"])):
                self.start = row["ms"]
            self.end = None
        elif row["charging"] == 0 and self.start is not None:
            if row["mv"] < 4050 or row["since_ms"] - self.start < 60_000:
                self.start = self.end = None
            else:
                self.end = row["since_ms"]
                if row["ms"] - self.end >= 60_000:
                    return (self.end - self.start) / 1000
        else:
            self.end = None
            if row["ms"] - row["since_ms"] > 3000 or (old and old["charging"] == 0):
                self.start = None
        return None


def main():
    from serial import Serial
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--hours", type=float, default=8)
    args = parser.parse_args()
    if not 0 < args.hours <= 48:
        parser.error("Choose a duration up to 48 hours")
    stop = args.csv.with_suffix(".stop")
    deadline = time.monotonic() + args.hours * 3600
    trial = Charge()
    port = Serial(None, 115200, timeout=0.2, write_timeout=1)
    port.dtr = port.rts = False
    port.port = args.port
    port.open()
    with port, args.csv.open("x", encoding="ascii", newline="") as file:
        port.reset_input_buffer()
        out = csv.DictWriter(file, fieldnames=FIELDS)
        out.writeheader()
        first = True
        while time.monotonic() < deadline and not stop.exists():
            row = read(port)
            if row is None:
                raise SystemExit("Telemetry interrupted. No endpoint inferred.")
            out.writerow(row)
            file.flush()
            if first:
                print("Logging charger status and voltage.", flush=True)
                first = False
            seconds = trial.update(row)
            if seconds is not None:
                print(f"Possible end of charge after {seconds:.1f} observed seconds. "
                      "Confirm the pack stayed connected. Prior time unknown.", flush=True)
                return
            time.sleep(2)
    print("Observation stopped. No endpoint inferred.")


if __name__ == "__main__":
    main()
