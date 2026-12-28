"""Provision over a trusted cable, then monitor enrolled Edith badges over Wi-Fi."""
import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import hmac
import ipaddress
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import httpx

from edith_venue.security import mac_hex, unit_key
from pilot import kube32 as k
from pilot import endurance
from pilot.enroll import connected_id
from pilot.name_card import exchange, usb

PORT = 39338
SEED = re.compile(rb"A SEED ([a-f0-9]{32})")
NETWORK = re.compile(rb"A NET (OFF|JOINING|SLEEP|[0-9.]{7,15})")
LOCAL = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def options(ttl, rest):
    if not 60 <= ttl <= 86400 or (rest and not 15 <= rest <= 120):
        raise ValueError("Invalid lifetime or rest interval")


def join(key, seed, ssid, password, ttl, rest, *, recover=False):
    options(ttl, rest)
    if recover and rest:
        raise ValueError("Recovery requires active Wi-Fi")
    if not 1 <= len(ssid) <= 32 or not 8 <= len(password) <= 63 or b"\0" in ssid + password:
        raise ValueError("Check network settings")
    args = f"{ttl:05} {rest:03} {ssid.hex()} {password.hex()}"
    label = "edith-wifi-auto-v1" if recover else "edith-wifi-v1"
    tag = mac_hex(key, f"{label}\n{seed}\n{args}".encode())
    return f"A {'AUTO' if recover else 'JOIN'} {args} {tag}"


@dataclass(frozen=True)
class Link:
    device: str
    seed: str
    address: str
    rest: int
    expires: int = 0

    def __post_init__(self):
        options(60, self.rest)
        address = ipaddress.IPv4Address(self.address)
        if (type(self.expires) is not int or not 0 <= self.expires < 10**11 or (self.expires and self.rest)
                or not re.fullmatch(r"ed33-[0-9a-f]{24}", self.device)
                or not re.fullmatch("[0-9a-f]{32}", self.seed)
                or not any(address in subnet for subnet in LOCAL)):
            raise ValueError("Invalid local link")

    def encode(self, key):
        body = f"edith-station-v1 {self.device} {self.seed} {self.address} {self.rest}"
        if self.expires:
            body = f"edith-station-v2 {self.device} {self.seed} {self.address} {self.rest} {self.expires}"
        return body + " " + mac_hex(key, body.encode())

    @classmethod
    def read(cls, path, master):
        record = path.read_text("ascii")
        fields = record.split()
        if len(fields) == 7 and fields[0] == "edith-station-v2":
            _, device, seed, address, rest, expires, _ = fields
        else:
            _, device, seed, address, rest, _ = fields
            expires = "0"
        link = cls(device, seed, address, int(rest), int(expires))
        key = unit_key(master, device)
        name = "edith-" + mac_hex(key, b"edith-node-v1")[:20]
        if path.name != name + ".wifi" or not hmac.compare_digest(record, link.encode(key)):
            raise ValueError("Unverified link")
        return name, link, key


def setup(port, master, folder, ssid, password, ttl, rest, *, recover=False):
    device = connected_id(port)
    key = unit_key(master, device)
    name = "edith-" + mac_hex(key, b"edith-node-v1")[:20]
    k.validate_token((folder / (name + ".token")).read_text().strip(), name)
    path = folder / (name + ".wifi")
    with usb(port) as wire:
        # Verify on this open handle before sending network credentials.
        health = k.verify_wire(wire, key)
        if recover and (rest or tuple(map(int, health.version.split("."))) < (0, 45, 0)):
            raise ValueError("Automatic recovery needs active Wi-Fi and firmware 0.45.0 or later")
        seed = exchange(wire, "A SEED", SEED)[0].decode()
        command = join(key, seed, ssid, password, ttl, rest, recover=recover)
        expires = int(time.time()) + ttl if recover else 0
        try:
            exchange(wire, command, b"A JOINING")
            deadline = time.monotonic() + 32
            while time.monotonic() < deadline:
                time.sleep(.4)
                address = exchange(wire, "A NET", NETWORK)[0].decode()
                if address == "OFF":
                    break
                if address not in ("JOINING", "SLEEP"):
                    link = Link(device, seed, address, rest, expires)
                    temp = path.with_suffix("." + secrets.token_hex(8))
                    with os.fdopen(os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
                        out.write(link.encode(key))
                    temp.replace(path)
                    return name, link, key
            raise TimeoutError("No address")
        except BaseException:
            exchange(wire, "A OFF", b"A OFF")
            path.unlink(missing_ok=True)
            raise


def derived(key, label, seed):
    return hmac.digest(key, f"edith-{label}-v1\n{seed}".encode(), "sha256")


def request(key, seed, trace=False):
    # Increasing across normal monitor restarts. The badge retains its high
    # water mark through disconnects and discards the session on reboot.
    nonce = time.time_ns().to_bytes(8, "big") + secrets.token_bytes(8)
    prefix = (b"E39?" if trace else b"E38?") + nonce
    return prefix + hmac.digest(derived(key, "poll", seed), prefix, "sha256")


def unpack(key, seed, packet, response):
    try:
        body = AESGCM(derived(key, "reply", seed)).decrypt(packet[4:16], response, packet)
    except InvalidTag:
        raise ValueError("Unverified Wi-Fi reply") from None
    usage = None
    if packet[:4] == b"E39?":
        size = endurance.COUNTERS.size
        if len(body) <= size:
            raise ValueError("Missing usage report")
        usage = endurance.Usage(*endurance.COUNTERS.unpack(body[-size:]))
        body = body[:-size]
    match = k.REPLY.fullmatch(body)
    if not match:
        raise ValueError("Invalid report")
    health = k.verified_health(key, packet[4:20].hex(), *match.groups())
    return (health, usage) if usage else health


def poll(link, key, trace=False):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((link.address, PORT))
        sock.settimeout(1.4)
        packet = request(key, link.seed, trace)
        sock.send(packet)
        return unpack(key, link.seed, packet, sock.recv(273))


class WirelessWorker(k.Worker):
    next_poll = 0.0
    quick_retries = 0
    trace = None

    def next_check(self, start):
        # Avoid probing the sleeping station on each five-second tick.
        if self.next_poll > start:
            return self.next_poll
        return super().next_check(start)

    def report(self, link, key):
        observed = time.time()
        if self.trace is not None:
            health, usage = poll(link, key, trace=True)
            endurance.record(self.trace, health, link.rest, usage)
        else:
            health = poll(link, key)
        # Transmission grace, rejoin time and a small stagger for wakeups.
        self.next_poll = 0
        self.quick_retries = 0
        if link.rest:
            self.next_poll = time.monotonic() + link.rest + 2.5 + secrets.randbelow(250) / 1000
            self.quick_retries = 2
        self.publish_sample(health, observed, rest=link.rest)
        return health

    def tick(self, link, key):
        if time.monotonic() < self.next_poll:
            return "scheduled Wi-Fi rest"
        try:
            health = self.report(link, key)
            return health.summary if health.storage else "storage unavailable"
        except OSError:
            # Exactly two extra fresh requests after a scheduled wake.
            # Never republish a cached report or retry a bad signature.
            if self.quick_retries:
                self.quick_retries -= 1
                self.next_poll = time.monotonic() + .3 + secrets.randbelow(250) / 1000
            return "unverified or unavailable"
        except (ValueError, KeyError, TypeError):
            self.quick_retries = 0
            return "unverified or unavailable"
        except httpx.HTTPError:
            self.uid = None
            return "controller unavailable or access refused"


def startup_spread(count, duration):
    # Keep the bench immediate. Spread a room across part of one poll period,
    # leaving time for an initial observation on short timed runs.
    if count < 25:
        return 0
    return min(count / 25, k.PERIOD - 1, duration / 2 if duration else k.PERIOD)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path, help="Private Kube32 credential folder")
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("setup", "off"):
        p = actions.add_parser(action)
        p.add_argument("--port", action="append", required=True)
        if action == "setup":
            p.add_argument("--recover", action="store_true",
                           help="Allow one encrypted restart attempt for a pending question on 0.45+")
            p.add_argument("--ttl", type=int, default=14400, help="Session lifetime in seconds")
            p.add_argument("--rest", type=int, default=0, help="Radio off after each reply, 15 to 120 seconds")
    p = actions.add_parser("watch")
    p.add_argument("--api-port", type=int, default=6443)
    p.add_argument("--ca", type=Path, required=True)
    p.add_argument("--once", action="store_true")
    p.add_argument("--trace", action="store_true", help="Save a fresh private activity CSV per 0.39 badge")
    p.add_argument("--duration", type=int, help="Stop monitoring after this many seconds")
    p.add_argument("--dashboard-dir", type=Path, help="Pilot data directory for verified reports")
    args = parser.parse_args()
    try:
        master = bytes.fromhex(os.environ["EDITH_VENUE_SECRET"])
        folder = args.state.resolve()
        if len(master) < 32 or folder.is_relative_to(Path(__file__).resolve().parents[1]):
            raise ValueError("Use a private directory and venue key")
        if args.action == "setup":
            if args.recover and args.rest:
                parser.error("--recover requires active Wi-Fi without --rest")
            ssid = os.environ["EDITH_WIFI_SSID"].encode()
            password = os.environ["EDITH_WIFI_PASSPHRASE"].encode()
            for port in args.port:
                name, _, _ = setup(port, master, folder, ssid, password, args.ttl, args.rest,
                                   recover=args.recover)
                print(name, "joined, ready for a wireless check", flush=True)
            return
        if args.action == "off":
            for port in args.port:
                name, key = k.identity(port, master)
                with usb(port) as wire:
                    k.verify_wire(wire, key)
                    exchange(wire, "A OFF", b"A OFF")
                (folder / (name + ".wifi")).unlink(missing_ok=True)
                print(name, "Wi-Fi cleared", flush=True)
            return
        links = [Link.read(path, master) for path in sorted(folder.glob("edith-*.wifi"))]
        if not links:
            raise ValueError("No wireless links")
        if args.duration is not None and (args.once or not 1 <= args.duration <= 86400):
            parser.error("Use 1 to 86400 seconds without --once")
        with k.client_for(args.api_port, args.ca) as client, ExitStack() as stack:
            mirror = k.dashboard_mirror(stack, args.dashboard_dir, "wifi")
            workers = [(WirelessWorker(client, name, (folder / (name + ".token")).read_text().strip(),
                                       mirror=mirror), link, key)
                       for name, link, key in links]
            if args.trace:
                for worker, _, _ in workers:
                    path = folder / ("activity-" + secrets.token_hex(8) + ".csv")
                    worker.trace = stack.enter_context(endurance.open_trace(path))
                    print(worker.name, path.name, flush=True)
            if args.once:
                for worker, link, key in workers:
                    health = worker.report(link, key)
                    print(worker.name, health.summary if health.storage else "storage unavailable")
            else:
                k.watch(workers, args.duration, spread=startup_spread(len(workers), args.duration))
    except KeyboardInterrupt:
        return
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error, httpx.HTTPError):
        parser.exit(1, "Check badge setup, Wi-Fi, enrollment and local controller.\n")


if __name__ == "__main__":
    main()
