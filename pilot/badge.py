"""Issue, verify and return a single enrolled compact badge over a trusted USB cable."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets

from cryptography.exceptions import InvalidSignature
import httpx

from edith_venue.deps import EVENT_ID_PATTERN
from pilot.enroll import connected_id
from pilot.name_card import BadgeBlocked, checked_name, exchange, render, send_rows, usb

IDENTIFIED = re.compile(rb"A ID ([0-9a-f]{32}) (empty|bound|expired) ([0-9a-f]{64})")
WIPED = re.compile(rb"A WIPED ([0-9a-f]{64})")


class Desk:
    def __init__(self, client, port, operator, event, assignment):
        if not re.fullmatch(EVENT_ID_PATTERN, event) or not re.fullmatch("[a-f0-9]{32}", assignment):
            raise ValueError("Invalid event or assignment")
        self.client, self.port = client, port
        self.operator, self.event, self.assignment = operator, event, assignment
        self.path = f"/venue/v1/events/{event}/assignments/{assignment}"

    def post(self, suffix, body):
        response = self.client.post(self.path + suffix, json=body,
                                    headers={"Authorization": f"Bearer {self.operator}"})
        if response.status_code != 200:
            raise ValueError(f"Venue refused {suffix} ({response.status_code}). Check the badge and assignment.")
        return response.json()

    def proof(self):
        challenge = secrets.token_hex(16)
        reply = exchange(self.port, f"A HELLO {self.assignment} {challenge}", IDENTIFIED)
        nonce, state, proof = (field.decode("ascii") for field in reply)
        return dict(challenge=challenge, nonce=nonce, state=state, proof=proof)

    def authorize(self, action="inspect", pixels=None):
        body = dict(action=action, **self.proof())
        if pixels is not None:
            body["pixels_sha256"] = sha256(pixels).hexdigest()
        return self.post("/badge", body)

    def issue(self, device, public_key, font):
        name, _ = checked_name(self.client, self.event, self.assignment, device, self.operator, public_key)
        pixels = render(name, font)
        grant = self.authorize("show", pixels)
        exchange(self.port, f"I BEGIN {grant['seconds']:08x}", b"I OK BEGIN")
        send_rows(self.port, pixels)
        exchange(self.port, f"A SHOW {grant['grant']}", b"A SHOWN")
        status = self.authorize()
        if status["state"] != "bound" or status["status"] != "active":
            raise ValueError("Issue unconfirmed. Keep this badge at the desk.")

    def release(self):
        # An earlier POST may have succeeded just before the laptop lost its reply.
        before = self.authorize()
        if before["status"] == "returned":
            if before["state"] != "empty":
                raise ValueError("Returned badge still has an assignment")
            return
        grant = self.authorize("wipe")
        operation = grant["operation_id"]
        proof, = exchange(self.port, f"A WIPE {self.event} {operation} {grant['grant']}", WIPED)
        if self.authorize()["state"] != "empty":
            raise ValueError("Badge did not confirm an empty state")
        result = self.post("/return", {"operation_id": operation,
                                       "wipe_proof": proof.decode("ascii")})
        if (result["status"] != "returned" or not result["wipe_verified"] or result["forced"]
                or result["assignment_id"] != self.assignment or result["device_id"] != before["device_id"]):
            raise ValueError("Return not verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--assignment", required=True)
    parser.add_argument("--pilot-port", type=int, default=8781)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("issue").add_argument("--font", type=Path, required=True)
    commands.add_parser("inspect")
    commands.add_parser("return")
    args = parser.parse_args()
    try:
        with (httpx.Client(base_url=f"http://127.0.0.1:{args.pilot_port}", trust_env=False) as client,
              usb(args.port) as port):
            desk = Desk(client, port, os.environ["EDITH_OPERATOR_TOKEN"], args.event, args.assignment)
            if args.action == "issue":
                desk.issue(connected_id(args.port), os.environ["EDITH_VENUE_PUBLIC_KEY"], args.font)
                print("Badge and active assignment verified.")
            elif args.action == "return":
                desk.release()
                print("Badge empty. Venue return confirmed.")
            else:
                state = desk.authorize()
                print(f"Badge {state['state']}. Assignment {state['status']}.")
    except BadgeBlocked as error:
        parser.exit(1, f"{error} Keep this badge at the desk.\n")
    except (InvalidSignature, KeyError, TypeError, OSError, ValueError, httpx.HTTPError, KeyboardInterrupt):
        parser.exit(1, "Handoff unconfirmed. Keep this badge at the desk. Check the port, venue and assignment, "
                       "then inspect or retry the return.\n")


if __name__ == "__main__":
    main()
