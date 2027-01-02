"""Opt-in EDITH battery run. No audio, changes to charging or network required."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time

from pilot.name_card import usb, exchange

ID = re.compile(r"[A-F0-9]{8}")
ARMED = re.compile(rb"D ([A-F0-9]{8}) ARMED")
ROW = re.compile(rb"([SUCT]) (\d+) (\d+) (-?\d+) (-?\d+)")


def summarize(rows):
    last = None
    gaps = unknown = 0
    volts = []
    reasons = {"U": "host returned", "C": "charge detected", "T": "time limit",
               "S": "last saved checkpoint"}
    for kind, elapsed, lit, mv, state in rows:
        if (kind not in reasons or not 5000 <= elapsed <= 129660000 or not 0 <= lit <= elapsed
                or mv != -1 and not 2500 <= mv <= 4400 or state not in {-1, 0, 1}
                or (state == 1) != (kind == "C")):
            raise ValueError("Invalid battery checkpoint")
        if last:
            prev, at, screen = last
            if prev != "S" or not 0 < elapsed - at or not 0 <= lit - screen <= elapsed - at:
                raise ValueError("Inconsistent run")
            gaps += elapsed - at > 65000
        elif elapsed > 10000:
            gaps += 1
        if state == -1:
            unknown += 1
        # A reconnect repeats the last off-host sample. Never treat the
        # charging or reconnected voltage as a new discharge measurement.
        if kind in ("S", "T") and state == 0 and mv != -1:
            volts.append((elapsed, mv))
        last = (kind, elapsed, lit)
    if not last:
        return {"checkpoints": 0, "end": "no battery samples yet"}
    # On U the cached voltage predates the USB edge by up to a sample
    # period in normal use. Do not assign it a made-up measurement time.
    final_mv = mv if kind in ("U", "S", "T") and state == 0 and mv != -1 else None
    change = final_mv - volts[0][1] if final_mv is not None and volts and len(rows) > 1 else None
    return dict(checkpoints=len(rows), end=reasons[kind], observed_seconds=elapsed/1000,
                screen_seconds=lit/1000, screen_percent=round(100*lit/elapsed, 2),
                gaps=gaps, unknown_status=unknown, last_off_host_mv=final_mv, voltage_change_mv=change,
                first_sample_ms_mv=volts[0] if volts else None,
                last_sample_ms_mv=volts[-1] if volts else None,
                battery_current_ma=None, remaining_mah=None)


def download(wire, code):
    if not ID.fullmatch(code):
        raise ValueError("Invalid run ID")
    prefix = f"D {code} ".encode()
    wire.write(f"I CURVE {code}\n".encode())
    rows, count = [], None
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        line = wire.read_until(b"\n", 256).rstrip(b"\r\n")
        if line in (b"I ERR", b"I BUSY"):
            raise ValueError("Badge unavailable")
        if not line.startswith(prefix):
            continue
        body = line[len(prefix):]
        if match := ROW.fullmatch(body):
            rows.append((match[1].decode(), *map(int, match.groups()[1:])))
        elif match := re.fullmatch(rb"ROWS (\d+)", body):
            count = int(match[1])
        elif body == b"END" and count == len(rows):
            return rows
        else:
            raise ValueError("Incomplete trace. Check the card and retry reading")
    raise TimeoutError("No complete reply. Keep the badge connected and retry reading")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", required=True)
    p.add_argument("--folder", required=True, type=Path)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--arm", action="store_true")
    group.add_argument("--read", metavar="RUN_ID")
    args = p.parse_args()
    folder = args.folder.resolve()
    if folder.is_relative_to(Path(__file__).resolve().parents[1]):
        p.error("Use a private measurement directory outside the checkout")
    folder.mkdir(parents=True, exist_ok=True)
    with usb(args.port) as wire:
        exchange(wire, "I STATUS", b"I EMPTY")
        if args.arm:
            code = exchange(wire, "I DRAIN", ARMED)[0].decode()
            print(f"Armed {code}. Keep the code. Disconnect USB for a supervised battery test.")
            rows = []
        else:
            code = args.read.upper()
            rows = download(wire, code)
            print(json.dumps(summarize(rows), indent=2))
            print("Host absence measures elapsed time only. Confirm all external power was removed.")
    stamp = datetime.now(timezone.utc)
    path = folder / f"run-{code}-{stamp:%Y%m%dT%H%M%S%fZ}.json"
    with path.open("x", encoding="utf-8") as output:
        json.dump(dict(run=code, utc=stamp.isoformat(), armed=args.arm, rows=rows,
                       columns=["kind", "elapsed_ms", "screen_ms", "mv", "charging"]),
                  output, indent=2)


if __name__ == "__main__":
    main()
