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
from edith_venue.security import SHARE_FIELDS
from pilot.enroll import connected_id
from pilot.name_card import BadgeBlocked, checked_name, exchange, render, send_rows, usb

IDENTIFIED = re.compile(rb"A ID ([0-9a-f]{32}) (empty|bound|expired) ([0-9a-f]{64})")
WIPED = re.compile(rb"A WIPED ([0-9a-f]{64})")
ROW = re.compile(rb"A (?:END|ROW ([0-9a-f]{32}) ([0-9a-f]{32}) ([0-9a-f]{32}) "
                 rb"([1-9][0-9]{0,9}) ([0-7]) ([0-9a-f]{64}))")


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
        # Native USB can miss its first command after a board reset. Only
        # retry identification. Never silently repeat a show, save or wipe.
        for attempt in range(2):
            challenge = secrets.token_hex(16)
            try:
                reply = exchange(self.port, f"A HELLO {self.assignment} {challenge}", IDENTIFIED)
                break
            except TimeoutError:
                if attempt:
                    raise
                self.port.write(b"\n")
                self.port.reset_input_buffer()
        nonce, state, proof = (field.decode("ascii") for field in reply)
        return dict(challenge=challenge, nonce=nonce, state=state, proof=proof)

    def authorize(self, action="inspect", pixels=None, **fields):
        body = dict(action=action, **fields, **self.proof())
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

    def sync(self):
        """Replay the full signed inventory. A missing reply never consumes a row."""
        receipts = []
        for index in range(22):
            grant = self.authorize("read", index=index)["grant"]
            row = exchange(self.port, f"A READ {self.event} {index:02d} {grant}", ROW)
            if row[0] is None:
                break
            rid, encounter, peer, version, mask, signature = (part.decode("ascii") for part in row)
            if rid != sha256(f"{encounter}\n{self.assignment}".encode()).hexdigest()[:32]:
                raise ValueError("Unexpected receipt ID")
            receipts.append(dict(receipt_id=rid, event_id=self.event, encounter_id=encounter,
                                 assignment_id=self.assignment, peer_assignment_id=peer,
                                 kind="approve", consent_version=int(version), mac=signature,
                                 share=sorted(f for i, f in enumerate(SHARE_FIELDS) if int(mask) & (1 << i))))
        else:
            raise ValueError("Incomplete receipt inventory")
        if not receipts:
            return []
        response = self.client.post(f"/venue/v1/events/{self.event}/receipts", json={"receipts": receipts},
                                    headers={"Authorization": f"Bearer {self.operator}"})
        response.raise_for_status()
        results = response.json()["results"]
        if (len(results) != len(receipts) or
                any(result["status"] not in ("accepted", "held", "duplicate") or
                    result["receipt_id"] != row["receipt_id"] for result, row in zip(results, receipts))):
            raise ValueError("Venue did not account for all signed receipts")
        return results

    def release(self):
        # An earlier POST may have succeeded just before the laptop lost its reply.
        before = self.authorize()
        if before["status"] == "returned":
            if before["state"] != "empty":
                raise ValueError("Returned badge still has an assignment")
            return
        ids = [] if before["state"] == "empty" else [r["receipt_id"] for r in self.sync()]
        grant = self.authorize("wipe", inventory=ids)
        operation = grant["operation_id"]
        proof, = exchange(self.port, f"A WIPE {self.event} {operation} {grant['grant']}", WIPED)
        if self.authorize()["state"] != "empty":
            raise ValueError("Badge did not confirm an empty state")
        result = self.post("/return", {"operation_id": operation,
                                       "journal_receipt_ids": ids,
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
    commands.add_parser("sync")
    commands.add_parser("return")
    args = parser.parse_args()
    try:
        with (httpx.Client(base_url=f"http://127.0.0.1:{args.pilot_port}", trust_env=False) as client,
              usb(args.port) as port):
            desk = Desk(client, port, os.environ["EDITH_OPERATOR_TOKEN"], args.event, args.assignment)
            if args.action == "issue":
                desk.issue(connected_id(args.port), os.environ["EDITH_VENUE_PUBLIC_KEY"], args.font)
                print("Badge and active assignment verified.")
            elif args.action == "sync":
                results = desk.sync()
                print(f"Venue accounted for {len(results)} receipts. Badge retained its copy.")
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
