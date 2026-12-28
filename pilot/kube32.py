"""USB health bridge for an isolated, local Kube32 control plane."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
from threading import Event
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import httpx

from edith_venue.security import mac_hex, unit_key
from pilot.enroll import connected_id
from pilot.name_card import exchange, usb
from pilot.telemetry import Mirror

NODES = "/api/v1/nodes"
CREDS = "/apis/kube32.io/v1/workercredentials"
LEASES = "/apis/coordination.k8s.io/v1/namespaces/kube-node-lease/leases"
BOARD = "waveshare-esp32-s3-lcd-1-54"
PERIOD, LEASE = 5, 15
REPLY = re.compile(rb"A HEALTH (edith-health-v1 [0-9a-f]{32} [0-9]+\.[0-9]+\.[0-9]+ "
                   rb"[0-9]{1,10} (?:-1|[0-9]{4}) (?:-1|0|1) [0-9]{1,8} [01]) ([0-9a-f]{64})")
PATCH = {"Content-Type": "application/strategic-merge-patch+json"}


@dataclass(frozen=True)
class Health:
    version: str
    uptime: int
    mv: int
    charging: int
    heap: int
    storage: bool

    @property
    def summary(self):
        volts = "unknown" if self.mv == -1 else f"{self.mv}mV"
        charger = {-1: "unknown", 0: "inactive", 1: "charging"}[self.charging]
        return f"Edith {self.version} up {self.uptime}s battery {volts} charger {charger} heap {self.heap}B"


def sample(port, key):
    nonce = secrets.token_hex(16)
    body, proof = exchange(port, "A HEALTH " + nonce, REPLY)
    return verified_health(key, nonce, body, proof)


def verified_health(key, nonce, body, proof):
    fields = body.decode("ascii").split()
    if fields[1] != nonce or not hmac.compare_digest(proof.decode("ascii"), mac_hex(key, body)):
        raise ValueError("Unverified badge sample")
    uptime, mv, charging, heap, storage = map(int, fields[3:])
    if mv != -1 and not 2500 <= mv <= 4400:
        raise ValueError("Invalid sample")
    return Health(fields[2], uptime, mv, charging, heap, bool(storage))


def identity(port, master):
    key = unit_key(master, connected_id(port))
    return "edith-" + mac_hex(key, b"edith-node-v1")[:20], key


def read_badge(port, key):
    connected_id(port)  # A reused port must still be a native S3 before writing.
    with usb(port) as wire:
        return verify_wire(wire, key)


def verify_wire(wire, key):
    try:
        return sample(wire, key)
    except TimeoutError:
        # Native USB occasionally loses the first frame after reset.
        # Only retry this read. The new sample uses a fresh challenge.
        wire.write(b"\n")
        wire.reset_input_buffer()
        return sample(wire, key)


def registration_certificate():
    # Kube32 requires a unique public certificate for the credential binding.
    # A telemetry-only worker exposes no pod address, port or callback service.
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "kube32-kubelet")])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("kube32-kubelet")]), critical=False)
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def labels(name):
    return {"kubernetes.io/hostname": name, "kube32.io/board": BOARD,
            "kube32.io/chip": "esp32s3", "node-role.kubernetes.io/worker": ""}


def verify_node(node, name):
    meta = node["metadata"]
    tags = meta["labels"]
    if (meta["name"] != name or not meta.get("uid") or
            any(tags.get(k) != v for k, v in labels(name).items()) or
            "node-role.kubernetes.io/control-plane" in tags or "node-role.kubernetes.io/master" in tags or
            meta.get("deletionTimestamp") or node.get("spec", {}).get("unschedulable") is not True):
        raise ValueError("Unexpected or schedulable node")
    return meta["uid"]


def enroll(client, name, path):
    """One-time operator action after proof of hardware identity. Never rotate in place."""
    if path.exists():
        raise ValueError("Already enrolled")
    node = {"apiVersion": "v1", "kind": "Node", "metadata": {"name": name, "labels": labels(name)},
            "spec": {"unschedulable": True},
            "status": {"conditions": [{"type": "Ready", "status": "Unknown", "reason": "AwaitingBadge"}]}}
    created = client.post(NODES, json=node)
    created.raise_for_status()
    verify_node(client.get(f"{NODES}/{name}").raise_for_status().json(), name)
    response = client.post(CREDS, json={"metadata": {"name": name}})
    response.raise_for_status()
    token = response.json()["status"]["token"]
    validate_token(token, name)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
        file.write(token)


def validate_token(token, name):
    if not re.fullmatch(r"k32w1\." + re.escape(name) + r"\.[0-9a-f]{48}", token):
        raise ValueError("Wrong worker credential")


class Worker:
    """One scoped Kube32 identity. Each successful renewal needs a fresh board response."""

    def __init__(self, client, name, token, *, mirror=None):
        validate_token(token, name)
        self.client, self.name = client, name
        self.auth = {"Authorization": "Bearer " + token}
        self.uid = None
        self.certificate = registration_certificate()
        self.mirror = mirror

    def publish(self, health, *, rest=0):
        path = f"{NODES}/{self.name}"
        current = self.client.get(path, headers=self.auth).raise_for_status().json()
        uid = verify_node(current, self.name)
        notes = {"kube32.io/firmware-version": health.version, "kube32.io/firmware-chip": "esp32s3",
                 "kube32.io/heap-free": str(health.heap)}
        meta = {"annotations": notes}
        if uid != self.uid:
            meta.update(name=self.name, labels=labels(self.name))
            notes["kube32.io/kubelet-ca"] = self.certificate
        condition = {"type": "Ready", "status": "True" if health.storage else "False",
                     "reason": "BadgeReporting" if health.storage else "StorageUnavailable",
                     "lastHeartbeatTime": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                     "message": health.summary}
        if rest and health.storage:
            condition.update(reason="BadgeResting", message=f"{health.summary} Wi-Fi rest {rest}s")
        status = {"conditions": [condition], "capacity": {"pods": "0"}, "allocatable": {"pods": "0"}}
        patch = self.client.patch(path, json={"metadata": meta, "status": status}, headers={**self.auth, **PATCH})
        patch.raise_for_status()
        if verify_node(patch.json(), self.name) != uid:
            raise ValueError("Node changed during sample")
        self.uid = uid
        lease = {"apiVersion": "coordination.k8s.io/v1", "kind": "Lease",
                 "metadata": {"namespace": "kube-node-lease", "name": self.name},
                 "spec": {"holderIdentity": self.name, "leaseDurationSeconds": LEASE + rest}}
        response = self.client.put(f"{LEASES}/{self.name}", json=lease, headers=self.auth)
        if response.status_code == 404:
            response = self.client.post(LEASES, json=lease, headers=self.auth)
        response.raise_for_status()

    def publish_sample(self, health, observed, *, rest=0):
        self.publish(health, rest=rest)
        if self.mirror is not None:
            try:
                self.mirror.record(self.name, observed, health, rest)
            except sqlite3.Error:
                # The dashboard is never on the critical path for Lease renewal.
                print("Dashboard report unavailable. Check the data directory.", flush=True)

    def report(self, port, key):
        observed = time.time()
        health = read_badge(port, key)
        self.publish_sample(health, observed)
        return health

    def next_check(self, start):
        return start + PERIOD

    def tick(self, port, key):
        try:
            health = self.report(port, key)
            return health.summary if health.storage else "storage unavailable"
        except (ValueError, KeyError, TypeError, OSError):
            return "unverified or unavailable"
        except httpx.HTTPError:
            self.uid = None
            return "controller unavailable or access refused"


def watch(workers, duration=None, *, spread=0):
    # One missing badge or timed-out controller request must not stall
    # another node's heartbeat. Never queue missed intervals for catch-up.
    stop = Event()

    def monitor(worker, port, key, delay):
        if delay and stop.wait(delay):
            return
        while not stop.is_set():
            start = time.monotonic()
            print(worker.name, worker.tick(port, key), flush=True)
            stop.wait(max(0, worker.next_check(start) - time.monotonic()))

    with ThreadPoolExecutor(max_workers=len(workers)) as pool:
        try:
            end = time.monotonic() + duration if duration else None
            tasks = [pool.submit(monitor, *args, spread * index / len(workers))
                     for index, args in enumerate(workers)]
            while not stop.is_set():
                timeout = min(0.5, end - time.monotonic()) if end else 0.5
                if timeout <= 0:
                    break
                done, _ = wait(tasks, timeout=timeout, return_when=FIRST_COMPLETED)
                for task in done:
                    task.result()
        finally:
            stop.set()
    for task in tasks:
        task.result()


def client_for(port, ca):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=str(ca))
    return httpx.Client(base_url=f"https://127.0.0.1:{port}", verify=context,
                        trust_env=False, follow_redirects=False, timeout=2)


def dashboard_mirror(stack, directory, transport):
    if directory is None:
        return None
    mirror = Mirror(directory, transport)
    stack.callback(mirror.close)
    return mirror


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enroll", "watch"))
    parser.add_argument("--port", action="append", required=True, help="One native USB port per badge")
    parser.add_argument("--api-port", type=int, default=6443)
    parser.add_argument("--once", action="store_true", help="Report once and exit in watch mode")
    parser.add_argument("--ca", type=Path, required=True, help="Trusted local Kube32 PEM certificate")
    parser.add_argument("--state", type=Path, required=True, help="Private credential directory outside the checkout")
    parser.add_argument("--dashboard-dir", type=Path, help="Pilot data directory for verified reports in watch mode")
    args = parser.parse_args()
    try:
        master = bytes.fromhex(os.environ["EDITH_VENUE_SECRET"])
        folder = args.state.resolve()
        if len(master) < 32 or folder.is_relative_to(Path(__file__).resolve().parents[1]):
            raise ValueError("Use a private directory and venue key")
        badges = [(port, *identity(port, master)) for port in args.port]
        if len({item[1] for item in badges}) != len(badges):
            raise ValueError("Duplicate badge")
        with client_for(args.api_port, args.ca) as client, ExitStack() as stack:
            if args.action == "enroll":
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                token = os.environ["KUBE32_API_TOKEN"]
                if len(token) < 16:
                    raise ValueError("Missing operator credential")
                client.headers["Authorization"] = "Bearer " + token
                for port, name, key in badges:
                    read_badge(port, key)
                    enroll(client, name, folder / (name + ".token"))
                    print(name, "enrolled and cordoned", flush=True)
                return
            mirror = dashboard_mirror(stack, args.dashboard_dir, "usb")
            workers = [(Worker(client, name, (folder / (name + ".token")).read_text().strip(), mirror=mirror), port, key)
                       for port, name, key in badges]
            if args.once:
                for worker, port, key in workers:
                    health = worker.report(port, key)
                    print(worker.name, health.summary if health.storage else "storage unavailable")
            else:
                watch(workers)
    except KeyboardInterrupt:
        return
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error, httpx.HTTPError):
        parser.exit(1, "Check badge identity, enrollment state, controller certificate and credentials.\n")


if __name__ == "__main__":
    main()
