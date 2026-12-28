"""Run one authenticated, contact-free Bluetooth trial on two checked-in badges."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
import re
import time

import httpx

from pilot.badge import Desk
from pilot.enroll import connected_id
from pilot.name_card import exchange, usb


def provision(central, peripheral, *, meeting=False):
    if (central.event != peripheral.event or central.assignment == peripheral.assignment
            or central.port is peripheral.port):
        raise ValueError("Select two assignments at one event")
    body = {role: dict(assignment_id=desk.assignment, **desk.proof())
            for role, desk in (("central", central), ("peripheral", peripheral))}
    if meeting:
        body["meeting"] = True
    response = central.client.post(f"/venue/v1/events/{central.event}/link-trials", json=body,
                                   headers={"Authorization": f"Bearer {central.operator}"})
    response.raise_for_status()
    data = response.json()
    if (not re.fullmatch("[0-9a-f]{16}[0-9]{6}[0-9a-f]{96}", data["ticket"]) or
            not all(re.fullmatch("[0-9a-f]{64}", data[r]) for r in ("P", "C"))):
        raise ValueError("Invalid trial")
    for role, desk in (("P", peripheral), ("C", central)):
        verb = "MEET" if meeting else "LINK"
        exchange(desk.port, f"A {verb} {role} {data['ticket']} {data[role]}", b"A ARMED")


def verified(port, meeting=False):
    deadline = time.monotonic() + (120 if meeting else 55)
    success = False
    result = None
    linked = False
    while time.monotonic() < deadline:
        line = port.read_until(b"\n", 512)
        if b"radio: peer verified" in line:
            success = True
        if meeting and (match := re.search(rb"meeting prompt drawn (\d+)", line)):
            # Values from meet_flow.h. A provisional match can still be undone.
            state = int(match[1])
            if state == 3:
                linked = True
            if state >= 5:
                result = {5: "skipped", 6: "undone", 7: "confirmed"}.get(state)
        if b"radio: discovery ended, deinit 0" in line:
            if meeting:
                if not success or (result in ("confirmed", "undone") and not linked):
                    return False
                return result
            return success
        if any(msg in line for msg in (b"Guru Meditation", b"assert failed", b"Rebooting...", b"EDITH B")):
            return False
    return False


def run_trial(central, peripheral, *, meeting=False):
    provision(central, peripheral, meeting=meeting)
    # The two USB commands replace two deliberate long presses for this bench trial.
    for desk in (peripheral, central):
        if desk.port.write(b"b") != 1:
            raise OSError("Short write")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(verified, (central.port, peripheral.port), (meeting, meeting)))
    if not all(results) or results[0] != results[1]:
        raise ValueError("Both badges must confirm and shut down")
    return results[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True)
    parser.add_argument("--central", nargs=2, metavar=("PORT", "ASSIGNMENT"), required=True)
    parser.add_argument("--peripheral", nargs=2, metavar=("PORT", "ASSIGNMENT"), required=True)
    parser.add_argument("--pilot-port", type=int, default=8781)
    parser.add_argument("--meet", action="store_true", help="Ask both wearers to compare codes, then confirm or skip")
    args = parser.parse_args()
    try:
        cp, ca = args.central
        pp, pa = args.peripheral
        if connected_id(cp) == connected_id(pp):
            raise ValueError("Select two boards")
        token = os.environ["EDITH_OPERATOR_TOKEN"]
        with (httpx.Client(base_url=f"http://127.0.0.1:{args.pilot_port}", trust_env=False) as client,
              usb(cp) as first, usb(pp) as second):
            outcome = run_trial(Desk(client, first, token, args.event, ca),
                                Desk(client, second, token, args.event, pa), meeting=args.meet)
    except (ValueError, TypeError, KeyError, OSError, httpx.HTTPError, KeyboardInterrupt):
        parser.exit(1, "Link unconfirmed. Keep both at the desk. Wait for discovery to end before retrying.\n")
    if args.meet:
        print(f"Meeting trial {outcome} on both badges. No contact saved.")
    else:
        print("Both badges authenticated and ended discovery. No contact saved.")


if __name__ == "__main__":
    main()
