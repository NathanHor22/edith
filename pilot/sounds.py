"""Check the speaker on one idle, returned badge over USB."""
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


def beep(wire):
    exchange(wire, "I STATUS", b"I EMPTY")
    print("Two-second 1 kHz speaker test. Keep the badge away from your ear.", flush=True)
    exchange(wire, "I BEEP", b"I BEEP OK")
    exchange(wire, "I STATUS", b"I EMPTY")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--beep", action="store_true", help="Play one louder test tone instead of the three cues")
    args = parser.parse_args()
    try:
        connected_id(args.port)
        with usb(args.port) as wire:
            if args.beep:
                beep(wire)
            else:
                play(wire)
    except (BadgeBlocked, ValueError, OSError) as exc:
        parser.exit(1, f"Sound check stopped. {exc}\n")
    print("Playback completed. Check the speaker by ear.")
