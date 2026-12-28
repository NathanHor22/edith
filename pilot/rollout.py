"""Supervised Edith maintenance. One explicit Kube32 worker at a time."""
import argparse
from dataclasses import dataclass
import hmac
import os
from pathlib import Path
import re
import secrets
import socket
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import httpx

from edith_venue.security import mac_hex, unit_key
from pilot import kube32 as k
from pilot import wireless
from pilot.enroll import connected_id
from pilot.name_card import exchange, usb
from pilot.release import Image, private_path, version

PORT = 39340
BOOT = re.compile(rb"A BOOT (edith-boot-v1 [0-9a-f]{32} [0-9a-f]{32} [01] "
                  rb"(?:valid|trial|baseline) [0-9a-f]{64}) ([0-9a-f]{64})")


class Hold(RuntimeError):
    """Do not advance to another target."""


@dataclass(frozen=True)
class Boot:
    challenge: str
    slot: int
    state: str
    digest: str


def inspect(wire, key):
    nonce = secrets.token_hex(16)
    body, tag = exchange(wire, "A BOOT " + nonce, BOOT)
    _, echo, challenge, slot, state, digest = body.decode("ascii").split()
    if echo != nonce or not hmac.compare_digest(tag.decode(), mac_hex(key, body)):
        raise Hold("Unverified running image")
    return Boot(challenge, int(slot), state, digest)


def badge_state(port, key):
    with usb(port) as wire:
        health = k.verify_wire(wire, key)
        exchange(wire, "I STATUS", b"I EMPTY")
        boot = inspect(wire, key)
    if not health.storage:
        raise Hold("Storage unavailable")
    return health, boot


def packet(image, signature, link, key):
    plain = bytes([len(signature)]) + signature + image.data
    args = f"{len(plain) + 28:08x} {image.digest}"
    aad = b"edith-install-v1\n" + args.encode()
    request = wireless.derived(key, "poll", link.seed)
    response = wireless.derived(key, "reply", link.seed)
    cipher = AESGCM(hmac.digest(response, b"edith-image-v1", "sha256"))
    nonce = secrets.token_bytes(12)
    return "A UPDATE " + args + " " + mac_hex(request, aad), nonce + cipher.encrypt(nonce, plain, aad)


@dataclass(repr=False)
class Target:
    port: str
    worker: k.Worker
    uid: str
    link: wireless.Link
    key: bytes
    before: Boot
    image: Image
    signature: bytes
    profile: Path

    def sample(self):
        if connected_id(self.port) != self.link.device:
            raise Hold("Badge changed")
        return badge_state(self.port, self.key)

    def node(self):
        worker = self.worker
        node = worker.client.get(f"{k.NODES}/{worker.name}", headers=worker.auth).raise_for_status().json()
        if k.verify_node(node, worker.name) != self.uid:
            raise Hold("Node identity changed")
        return node

    def ready(self, health):
        self.node()
        self.worker.publish(health)
        node = self.node()
        conditions = [c for c in node["status"]["conditions"] if c["type"] == "Ready"]
        if (len(conditions) != 1 or conditions[0]["status"] != "True" or
                node["metadata"]["annotations"]["kube32.io/firmware-version"] != health.version):
            raise Hold("Controller did not confirm Ready")

    def send(self):
        status, boot = self.sample()
        if (boot.state not in ("baseline", "valid") or boot.digest != self.before.digest or
                boot.slot != self.before.slot or version(status.version) >= version(self.image.version)):
            raise Hold("Unexpected starting image or version")
        self.ready(status)
        # Only after a fresh authenticated Wi-Fi response. A timed-out TCP
        # connection is never grounds for resending the firmware automatically.
        for attempt in range(5):
            try:
                radio = wireless.poll(self.link, self.key)
                break
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(.5)
        if radio.version != status.version or not radio.storage:
            raise Hold("Wireless preflight failed")
        command, sealed = packet(self.image, self.signature, self.link, self.key)
        with usb(self.port) as wire:
            k.verify_wire(wire, self.key)
            exchange(wire, "I STATUS", b"I EMPTY")
            exchange(wire, command, b"A LISTENING")
        with socket.create_connection((self.link.address, PORT), timeout=20) as sock:
            sock.sendall(sealed)
            # sendall may finish while most of the image is still queued
            # on the laptop. Wait for the receiver to finish its one shot.
            # Only a signed boot proof can establish what actually ran.
            sock.settimeout(45)
            try:
                sock.shutdown(socket.SHUT_WR)
                sock.recv(1)
            except (ConnectionResetError, ConnectionAbortedError, TimeoutError):
                pass

    def confirm(self):
        # After reboot the Wi-Fi session is gone. USB supplies independent
        # evidence while Kube32 checks the same pinned, cordoned worker.
        deadline = time.monotonic() + 110
        since = last = None
        while time.monotonic() < deadline:
            time.sleep(2)
            try:
                health, boot = self.sample()
            except (ValueError, OSError):
                if since is not None:
                    raise Hold("Lost the trial badge") from None
                continue  # native USB re-enumeration
            if boot.state != "trial" or boot.digest != self.image.digest:
                if boot.digest == self.before.digest and boot.slot == self.before.slot:
                    self.ready(health)
                raise Hold("Previous image running or unexpected trial image")
            self.profile.unlink(missing_ok=True)
            if boot.slot == self.before.slot or health.version != self.image.version:
                raise Hold("Unexpected trial slot or version")
            self.ready(health)
            now = time.monotonic()
            if last is not None and now - last > 10:
                raise Hold("Unobserved trial interval")
            last = now
            if since is None:
                since = now
            if now - since < 30:
                continue
            with usb(self.port) as wire:
                k.verify_wire(wire, self.key)
                current = inspect(wire, self.key)
                if (current.state, current.digest, current.slot) != ("trial", boot.digest, boot.slot):
                    raise Hold("Image changed before acceptance")
                grant = mac_hex(self.key, b"edith-confirm-v1\n" + current.challenge.encode())
                try:
                    exchange(wire, "A CONFIRM " + grant, b"A CONFIRMED")
                except TimeoutError:
                    # The write may already be durable. Never repeat a grant.
                    # Require the same fresh signed boot proof as on success.
                    pass
                final = inspect(wire, self.key)
            if (final.state, final.digest, final.slot) != ("valid", boot.digest, boot.slot):
                raise Hold("Boot acceptance unverified")
            self.ready(health)
            return
        raise Hold("Trial timed out")


def signed_release(master, public, port, binary):
    binary = private_path(binary)
    device = connected_id(port)
    key = unit_key(master, device)
    image = Image.parse(binary.read_bytes(), device, key, public)
    signature = binary.with_suffix(".sig").read_bytes()
    public.verify(signature, image.manifest, ec.ECDSA(hashes.SHA256()))
    return key, image, signature


def verify_installed(master, public, port, binary):
    # Works after a restart, with neither a controller nor a Wi-Fi session.
    key, image, _ = signed_release(master, public, port, binary)
    health, boot = badge_state(port, key)
    print(port, health.version, "slot", boot.slot, boot.state, boot.digest, flush=True)
    if boot.state != "valid" or boot.digest != image.digest or health.version != image.version:
        raise Hold("Installed application does not match the requested valid release")


def prepare(client, master, folder, public, port, binary):
    key, image, signature = signed_release(master, public, port, binary)
    name = "edith-" + mac_hex(key, b"edith-node-v1")[:20]
    profile = folder / (name + ".wifi")
    linked, link, _ = wireless.Link.read(profile, master)
    if linked != name or link.device != image.device or link.rest:
        raise Hold("Provision the exact target in active mode")
    worker = k.Worker(client, name, (folder / (name + ".token")).read_text().strip())
    node = client.get(f"{k.NODES}/{name}", headers=worker.auth).raise_for_status().json()
    uid = k.verify_node(node, name)
    health, before = badge_state(port, key)
    if before.state not in ("valid", "baseline") or version(health.version) >= version(image.version):
        raise Hold("Baseline or release ineligible")
    return Target(port, worker, uid, link, key, before, image, signature, profile)


def rollout(targets, execute=False):
    if (not targets or len({t.uid for t in targets}) != len(targets) or
            len({t.worker.name for t in targets}) != len(targets) or
            len({t.link.address for t in targets}) != len(targets) or
            len({t.image.version for t in targets}) != 1):
        raise Hold("Select distinct targets for a single version")
    for index, target in enumerate(targets):
        print("canary" if index == 0 else "next", target.port, target.worker.name,
              target.image.version, target.image.digest, flush=True)
    if execute:
        for target in targets:
            target.send()
            target.confirm()
            print(target.port, "accepted", target.image.version, flush=True)


def public_key(header):
    raw = bytes(map(int, header.read_text("ascii").split("{")[1].split("}")[0].split(",")))
    return serialization.load_der_public_key(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--verifier", required=True, type=Path)
    parser.add_argument("--ca", type=Path)
    parser.add_argument("--api-port", type=int, default=6443)
    parser.add_argument("--target", required=True, action="append", nargs=2, metavar=("PORT", "IMAGE"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true", help="Install in order after checking all targets")
    mode.add_argument("--verify-installed", action="store_true", help="Read back the signed boot state over USB only")
    args = parser.parse_args()
    if not args.verify_installed and (not args.state or not args.ca):
        parser.error("Supply --state and --ca for preflight or installation")
    try:
        master = bytes.fromhex(os.environ["EDITH_VENUE_SECRET"])
        if len(master) < 32:
            raise ValueError("Missing venue key")
        key = public_key(args.verifier)
        if args.verify_installed:
            for port, binary in args.target:
                verify_installed(master, key, port, Path(binary))
            return
        with k.client_for(args.api_port, args.ca) as client:
            targets = [prepare(client, master, private_path(args.state), key, port, Path(binary))
                       for port, binary in args.target]
            rollout(targets, args.execute)
    except Hold as exc:
        parser.exit(1, f"Promotion stopped. {exc}.\n")
    except (ValueError, KeyError, IndexError, TypeError, OSError, InvalidSignature, httpx.HTTPError):
        parser.exit(1, "Promotion stopped. Check the signed release, badge state and controller.\n")


if __name__ == "__main__":
    main()
