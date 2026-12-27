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


def provision(central, peripheral):
    if (central.event != peripheral.event or central.assignment == peripheral.assignment
            or central.port is peripheral.port):
        raise ValueError("Select two assignments at one event")
    body = {role: dict(assignment_id=desk.assignment, **desk.proof())
            for role, desk in (("central", central), ("peripheral", peripheral))}
    response = central.client.post(f"/venue/v1/events/{central.event}/link-trials", json=body,
                                   headers={"Authorization": f"Bearer {central.operator}"})
    response.raise_for_status()
    data = response.json()
    if (not re.fullmatch("[0-9a-f]{16}[0-9]{6}[0-9a-f]{96}", data["ticket"]) or
            not all(re.fullmatch("[0-9a-f]{64}", data[r]) for r in ("P", "C"))):
        raise ValueError("Invalid trial")
    for role, desk in (("P", peripheral), ("C", central)):
        exchange(desk.port, f"A LINK {role} {data['ticket']} {data[role]}", b"A ARMED")


def verified(port):
    deadline = time.monotonic() + 55
    success = False
    while time.monotonic() < deadline:
        line = port.read_until(b"\n", 512)
        if b"radio: peer verified" in line:
            success = True
        if b"radio: discovery ended, deinit 0" in line:
            return success
        if any(msg in line for msg in (b"Guru Meditation", b"assert failed", b"Rebooting...", b"EDITH B")):
            return False
    return False


def run_trial(central, peripheral):
    provision(central, peripheral)
    # The two USB commands replace two deliberate long presses for this bench trial.
    for desk in (peripheral, central):
        if desk.port.write(b"b") != 1:
            raise OSError("Short write")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(verified, (central.port, peripheral.port)))
    if not all(results):
        raise ValueError("Both badges must confirm and shut down")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True)
    parser.add_argument("--central", nargs=2, metavar=("PORT", "ASSIGNMENT"), required=True)
    parser.add_argument("--peripheral", nargs=2, metavar=("PORT", "ASSIGNMENT"), required=True)
    parser.add_argument("--pilot-port", type=int, default=8781)
    args = parser.parse_args()
    try:
        cp, ca = args.central
        pp, pa = args.peripheral
        if connected_id(cp) == connected_id(pp):
            raise ValueError("Select two boards")
        token = os.environ["EDITH_OPERATOR_TOKEN"]
        with (httpx.Client(base_url=f"http://127.0.0.1:{args.pilot_port}", trust_env=False) as client,
              usb(cp) as first, usb(pp) as second):
            run_trial(Desk(client, first, token, args.event, ca), Desk(client, second, token, args.event, pa))
    except (ValueError, TypeError, KeyError, OSError, httpx.HTTPError, KeyboardInterrupt):
        parser.exit(1, "Link unconfirmed. Keep both at the desk. Wait for discovery to end before retrying.\n")
    print("Both badges authenticated and ended discovery. No contact saved.")


if __name__ == "__main__":
    main()
