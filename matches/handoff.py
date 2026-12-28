"""Encode a compiled introduction shortlist for one enrolled compact badge."""

import re

from .compiler import STARTERS, SYMBOLS, TOPICS


def badge_payload(compiled, event_id, assignment):
    if compiled["schema_version"] != 1 or compiled["event_id"] != event_id:
        raise ValueError("Choose a shortlist compiled for this event")
    packages = {row["attendee_id"]: row["peers"][:5] for row in compiled["packages"]}
    if assignment not in packages:
        raise ValueError("Choose this badge's assignment package")
    rows = []
    for peer in packages[assignment]:
        peer_id = peer["id"]
        pair = peer["pair"]
        evidence = peer["evidence"][0]
        if not re.fullmatch("[0-9a-f]{32}", peer_id) or peer_id == assignment:
            raise ValueError("The roster must use the venue's peer assignment IDs")
        if not re.fullmatch("[0-9]{4}", pair["code"]) or pair["code"] == "0000":
            raise ValueError("Introduction code is out of range")
        if not any(other["id"] == assignment and other["pair"] == pair
                   for other in packages.get(peer_id, ())):
            continue
        rows.append(
            f"{peer_id}{pair['code']}{SYMBOLS.index(pair['symbol'])}"
            f"{tuple(STARTERS).index(evidence['own_field']):x}{tuple(TOPICS).index(evidence['value']):x}"
        )
    return "".join(rows) or "-"


def load_shortlist(desk, payload):
    from pilot.name_card import exchange

    reply = desk.post("/shortlist", dict(payload=payload, **desk.proof()))
    grant = reply["grant"]
    if not re.fullmatch("[0-9a-f]{64}", grant):
        raise ValueError("Invalid shortlist authorization")
    exchange(desk.port, f"A SHORTLIST {payload} {grant}", b"A SHORTLIST OK")


def main():
    import argparse
    import os
    from pathlib import Path

    import httpx

    from pilot.badge import Desk
    from pilot.name_card import usb

    from .__main__ import read_event
    from .compiler import compile_event

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True)
    parser.add_argument("--assignment", required=True)
    parser.add_argument("--port", required=True)
    parser.add_argument("--pilot-port", type=int, default=8781)
    kind = parser.add_mutually_exclusive_group(required=True)
    kind.add_argument("--roster", type=Path)
    kind.add_argument("--clear", action="store_true")
    args = parser.parse_args()
    try:
        payload = "-" if args.clear else badge_payload(
            compile_event(read_event(args.roster), peer_limit=5), args.event, args.assignment)
        with (httpx.Client(base_url=f"http://127.0.0.1:{args.pilot_port}", trust_env=False) as client,
              usb(args.port) as port):
            load_shortlist(Desk(client, port, os.environ["EDITH_OPERATOR_TOKEN"],
                                args.event, args.assignment), payload)
    except (ValueError, TypeError, OSError, KeyError, httpx.HTTPError):
        parser.exit(1, "Shortlist handoff failed. Check the event, roster and assigned badge.\n")
    print("Shortlist cleared." if payload == "-" else "Offline shortlist loaded.")


if __name__ == "__main__":
    main()
