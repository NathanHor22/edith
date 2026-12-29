"""Watch one compact badge's four-way display check over USB."""
import argparse
import re
import time

from pilot.enroll import connected_id
from pilot.name_card import BadgeBlocked, exchange, usb


STATUS = re.compile(rb"O ([01]) (-?\d+) (-?\d+) (-?\d+) (\d+) (-?\d+) ([01]) (\d+)")
ANGLES = {0, 90, 180, 270}


def read_status(wire):
    return tuple(int(field) for field in exchange(wire, "o", STATUS))


def visible_angle(status):
    """Exclude flat rests and stale frames that still show the previous angle."""
    ok, x, y, z, selected, drawn, lit, _ = status
    if not ok:
        raise ValueError("Motion sensor unavailable")
    if selected not in ANGLES or drawn not in ANGLES | {-1}:
        raise ValueError("Invalid display angle")
    if not lit or selected != drawn or not 800**2 <= x*x + y*y + z*z <= 1200**2:
        return None
    # Each test pose needs one clearly raised edge. A flat screen can retain
    # the last valid turn, even on a successful redraw.
    up, across = {0: (y, x), 90: (-x, y), 180: (-y, x), 270: (x, y)}[selected]
    if z <= 350 and up >= 300 and 2 * up >= 3 * abs(across):
        return selected
    return None


def monitor(wire, seconds):
    exchange(wire, "I STATUS", b"I EMPTY")
    initial = read_status(wire)
    visible_angle(initial)
    start = refresh = time.monotonic()
    since = start
    previous = None
    seen = set()
    print("Keep USB connected. Hold each edge up for two seconds. Check the text visually.", flush=True)
    while time.monotonic() - start < seconds:
        if time.monotonic() >= refresh:
            wire.write(b"w\n")  # Keep the name card lit only during this check.
            refresh = time.monotonic() + 4
        status = read_status(wire)
        now = time.monotonic()
        angle = visible_angle(status)
        if angle != previous:
            previous, since = angle, now
        if angle is not None and angle not in seen and now - since >= .4:
            seen.add(angle)
            print(f"Confirmed lit frame {angle} degrees ({len(seen)}/4)", flush=True)
            if seen == ANGLES:
                break
        time.sleep(.1)
    if seen != ANGLES:
        print("Still to check in degrees", sorted(ANGLES - seen), flush=True)
    return seen


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--seconds", type=int, default=90)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 300:
        parser.error("Choose 1–300 seconds")
    try:
        connected_id(args.port)
        with usb(args.port) as wire:
            seen = monitor(wire, args.seconds)
    except (BadgeBlocked, ValueError, OSError) as exc:
        parser.exit(1, f"Display test stopped. {exc}\n")
    raise SystemExit(0 if seen == ANGLES else 1)
