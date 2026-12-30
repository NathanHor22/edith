"""Play the three speaker cues once on one idle, returned badge over USB."""
import argparse
import time

from pilot.enroll import connected_id
from pilot.name_card import BadgeBlocked, exchange, usb


CUES = ("Power on", "Exchange complete", "Question recorded")


def play(wire):
    exchange(wire, "I STATUS", b"I EMPTY")
    for number, label in enumerate(CUES, 1):
        if number > 1:
            time.sleep(1.25)
        print(f"{number}. {label}", flush=True)
        command = f"I SOUND {number}"
        exchange(wire, command, (command + " OK").encode("ascii"))
    exchange(wire, "I STATUS", b"I EMPTY")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    args = parser.parse_args()
    try:
        connected_id(args.port)
        with usb(args.port) as wire:
            play(wire)
    except (BadgeBlocked, ValueError, OSError) as exc:
        parser.exit(1, f"Sound check stopped. {exc}\n")
    print("All three outputs completed. Check the speaker by ear.")
