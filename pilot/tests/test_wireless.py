"""Wireless worker contract, using synthetic keys and no serial port."""
from contextlib import closing, nullcontext
import hmac
import json
import secrets
import socket
import time
from concurrent.futures import ThreadPoolExecutor

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import httpx
import pytest

from pilot import wireless as w
from pilot import kube32 as k
from pilot.fleet import badge
from pilot.telemetry import Mirror, latest
from edith_venue.security import mac_hex, unit_key

MASTER = secrets.token_bytes(32)
DEVICE = "ed33-" + "a" * 24
KEY = unit_key(MASTER, DEVICE)
NAME = "edith-" + mac_hex(KEY, b"edith-node-v1")[:20]
SEED = secrets.token_hex(16)
LINK = w.Link(DEVICE, SEED, "10.8.0.9", 15)
TOKEN = "k32w1." + NAME + "." + secrets.token_hex(24)


def respond(packet, wrong_nonce=False, wrong_signer=False):
    assert len(packet) == 52 and packet[:4] == b"E38?"
    assert packet[20:] == hmac.digest(w.derived(KEY, "poll", SEED), packet[:20], "sha256")
    nonce = "0" * 32 if wrong_nonce else packet[4:20].hex()
    record = f"edith-health-v1 {nonce} 0.38.0 77 3924 0 123450 1".encode()
    tag = mac_hex(MASTER if wrong_signer else KEY, record)
    return AESGCM(w.derived(KEY, "reply", SEED)).encrypt(
        packet[4:16], b"A HEALTH " + record + b" " + tag.encode(), packet)


def test_wireless_report():
    packet = w.request(KEY, SEED)
    encrypted = respond(packet)
    assert b"edith-health" not in encrypted
    assert w.unpack(KEY, SEED, packet, encrypted) == k.Health("0.38.0", 77, 3924, 0, 123450, True)
    for altered in (encrypted[:-1], encrypted + b"x", respond(packet, True), respond(packet, False, True)):
        with pytest.raises(ValueError):
            w.unpack(KEY, SEED, packet, altered)
    for key, seed, query in ((MASTER, SEED, packet), (KEY, "0" * 32, packet), (KEY, SEED, w.request(KEY, SEED))):
        with pytest.raises(ValueError):
            w.unpack(key, seed, query, encrypted)


def test_provisioning_bound_to_seed_and_expiry(tmp_path):
    password = secrets.token_hex(31).encode() + b"x"
    command = w.join(KEY, SEED, b"x" * 32, password, 86400, 120)
    assert len(command) < 288
    args, tag = command[7:].rsplit(" ", 1)
    assert tag == mac_hex(KEY, f"edith-wifi-v1\n{SEED}\n{args}".encode())
    assert command != w.join(KEY, "1" * 32, b"x" * 32, password, 86400, 120)
    path = tmp_path / (NAME + ".wifi")
    path.write_text(LINK.encode(KEY))
    assert w.Link.read(path, MASTER) == (NAME, LINK, KEY)
    assert password.hex() not in path.read_text()
    path.write_text(LINK.encode(KEY).replace("10.8.0.9", "10.8.0.8"))
    with pytest.raises(ValueError):
        w.Link.read(path, MASTER)


def test_recovery_setup_requires_fresh_proof_and_expiring_profile(tmp_path, monkeypatch):
    calls = []
    password = secrets.token_hex(31).encode() + b"x"
    ssid = b"x" * 32
    (tmp_path / (NAME + ".token")).write_text(TOKEN)
    monkeypatch.setattr(w, "connected_id", lambda _: DEVICE)
    monkeypatch.setattr(w, "usb", lambda _: nullcontext("test"))
    monkeypatch.setattr(w.time, "sleep", lambda _: None)
    monkeypatch.setattr(w.time, "time", lambda: 1000.9)
    version = "0.44.0"
    monkeypatch.setattr(k, "verify_wire", lambda *_: k.Health(version, 5, 0, 0, 1, True))

    def exchange(wire, line, expected):
        calls.append(line.split()[1])
        if line == "A SEED":
            return (SEED.encode(),)
        if line == "A NET":
            return (LINK.address.encode(),)
        assert line.startswith("A AUTO ") and len(line) < 288
        args, tag = line[7:].rsplit(" ", 1)
        assert mac_hex(KEY, f"edith-wifi-auto-v1\n{SEED}\n{args}".encode()) == tag
        assert not w.join(KEY, SEED, ssid, password, 600, 0).endswith(tag)

    monkeypatch.setattr(w, "exchange", exchange)
    args = "port", MASTER, tmp_path, ssid, password, 600
    with pytest.raises(ValueError):
        w.setup(*args, 0, recover=True)
    version = "0.45.0"
    with pytest.raises(ValueError):
        w.setup(*args, 30, recover=True)
    assert not calls
    link = w.Link(DEVICE, SEED, LINK.address, 0, 1600)
    assert w.setup(*args, 0, recover=True) == (NAME, link, KEY)
    assert calls == ["SEED", "AUTO", "NET"]
    path = tmp_path / (NAME + ".wifi")
    assert w.Link.read(path, MASTER) == (NAME, link, KEY)
    profile = path.read_text()
    assert ssid.hex() not in profile and password.hex() not in profile
    for changed in (profile.replace(" 1600 ", " 1700 "),
                    profile.replace("v2 ", "v1 ").replace(" 1600 ", " ")):
        path.write_text(changed)
        with pytest.raises(ValueError):
            w.Link.read(path, MASTER)


@pytest.mark.parametrize("ttl,rest", [(59, 0), (86401, 0), (900, 14), (900, 121)])
def test_reject_bad_timing(ttl, rest):
    with pytest.raises(ValueError):
        w.options(ttl, rest)


@pytest.mark.parametrize("result", ["joined", "timeout", "wrong_badge"])
def test_setup_lifecycle(monkeypatch, tmp_path, result):
    calls = []
    path = tmp_path / (NAME + ".wifi")
    (tmp_path / (NAME + ".token")).write_text(TOKEN)
    monkeypatch.setattr(w, "connected_id", lambda _: DEVICE)
    monkeypatch.setattr(w, "usb", lambda _: nullcontext("test"))
    monkeypatch.setattr(w.time, "sleep", lambda _: None)

    def verify(wire, key):
        assert wire == "test" and key == KEY
        calls.append("verify")
        if result == "wrong_badge":
            raise ValueError("Wrong badge")

    def exchange(wire, line, expected):
        calls.append(line.split()[1])
        if line == "A SEED":
            return (SEED.encode(),)
        if line == "A NET":
            return (b"OFF" if result == "timeout" else LINK.address.encode(),)
        if line.startswith("A JOIN "):
            assert line == w.join(KEY, SEED, b"fixture", password, 600, LINK.rest)
        else:
            assert line == "A OFF"

    monkeypatch.setattr(k, "verify_wire", verify)
    monkeypatch.setattr(w, "exchange", exchange)
    password = secrets.token_hex(10).encode()
    args = ("port", MASTER, tmp_path, b"fixture", password, 600, LINK.rest)
    if result == "joined":
        assert w.setup(*args) == (NAME, LINK, KEY)
        assert w.Link.read(path, MASTER) == (NAME, LINK, KEY)
        assert calls == ["verify", "SEED", "JOIN", "NET"]
    else:
        with pytest.raises(TimeoutError if result == "timeout" else ValueError):
            w.setup(*args)
        assert not path.exists()
        assert calls == (["verify"] if result == "wrong_badge" else ["verify", "SEED", "JOIN", "NET", "OFF"])


@pytest.mark.parametrize("address", ["127.0.0.1", "0.0.0.0", "example.test", "224.0.0.1", "8.8.8.8"])
def test_never_send_to_untrusted_destinations(address):
    with pytest.raises(ValueError):
        w.Link(DEVICE, SEED, address, 0)


def test_udp_and_lease_lifecycle(monkeypatch, tmp_path):
    requests = []

    def api(req):
        assert req.headers["Authorization"] == "Bearer " + TOKEN
        requests.append(req.method)
        if req.method == "PUT":
            assert req.url.path == f"{k.LEASES}/{NAME}"
            assert json.loads(req.content)["spec"]["leaseDurationSeconds"] == 30
            return httpx.Response(200)
        if req.method == "PATCH":
            assert json.loads(req.content)["status"]["conditions"][0]["reason"] == "BadgeResting"
        return httpx.Response(200, json={"metadata": {"name": NAME, "uid": "abc", "labels": k.labels(NAME)},
                                         "spec": {"unschedulable": True}})

    def serve():
        data, remote = station.recvfrom(1024)
        station.sendto(respond(data), remote)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as station, ThreadPoolExecutor(1) as pool:
        station.bind(("127.0.0.1", 0))
        station.settimeout(3)
        # Route this test's datagram to an ephemeral loopback socket.
        connect = socket.socket.connect
        monkeypatch.setattr(socket.socket, "connect", lambda s, dest: connect(s, station.getsockname()))
        with (httpx.Client(base_url="https://127.0.0.1", transport=httpx.MockTransport(api)) as client,
              closing(Mirror(tmp_path, "wifi")) as mirror):
            worker = w.WirelessWorker(client, NAME, TOKEN, mirror=mirror)
            for _ in range(2):
                task = pool.submit(serve)
                assert worker.tick(LINK, KEY).startswith("Edith 0.38.0")
                task.result()
                report = latest(tmp_path, time.time())[NAME]
                assert (report["transport"], report["rest"], report["mv"]) == ("wifi", LINK.rest, 3924)
                assert worker.tick(LINK, KEY) == "scheduled Wi-Fi rest"
                worker.next_poll = time.monotonic() - 1
            def offline(*_):
                raise TimeoutError()

            monkeypatch.setattr(w, "poll", offline)
            assert "unavailable" in worker.tick(LINK, KEY)
            assert latest(tmp_path, time.time())[NAME]["observed"] == report["observed"]
            assert requests == ["GET", "PATCH", "PUT"] * 2


def test_room_startup():
    assert w.startup_spread(2, None) == 0
    assert w.startup_spread(25, None) == 1
    assert w.startup_spread(100, 2) == 1
    assert w.startup_spread(500, None) == 4


def test_access_point_loss_and_controller_restart(monkeypatch, tmp_path):
    from types import SimpleNamespace

    now = 100.0
    assignment = dict(device_id=DEVICE, assignment_id="12345678", issued_at=99,
                      return_operation=None, credential_expires_at=600, expires=None)
    clock = SimpleNamespace(time=lambda: now, monotonic=lambda: now, time_ns=lambda: int(now * 1e9))
    monkeypatch.setattr(w, "time", clock)
    leases, packets = [], set()

    def radio(link, key):
        packet = w.request(key, link.seed)
        assert packet not in packets
        packets.add(packet)
        if 110 <= now < 130:
            raise TimeoutError()
        return w.unpack(key, link.seed, packet, respond(packet, wrong_signer=now == 130))

    def controller(req):
        if now == 135:
            return httpx.Response(503)
        if req.method == "PUT":
            leases.append(now)
        uid = "recovered" if now > 135 else "original"
        return httpx.Response(200, json={"metadata": {"name": NAME, "uid": uid, "labels": k.labels(NAME)},
                                         "spec": {"unschedulable": True}})

    def reading():
        return badge(assignment, latest(tmp_path, now), MASTER, now)

    monkeypatch.setattr(w, "poll", radio)
    with (httpx.Client(base_url="https://127.0.0.1", transport=httpx.MockTransport(controller)) as client,
          closing(Mirror(tmp_path, "wifi")) as mirror):
        worker = w.WirelessWorker(client, NAME, TOKEN, mirror=mirror)
        worker.tick(LINK, KEY)
        now = 110
        assert worker.tick(LINK, KEY) == "scheduled Wi-Fi rest"
        assert reading()["link"] == "resting" and len(packets) == 1
        for retries in (1, 0, 0):
            now = worker.next_check(now)
            assert "unavailable" in worker.tick(LINK, KEY)
            assert worker.quick_retries == retries
        assert worker.next_check(now) == now + k.PERIOD
        now = 130
        assert "unavailable" in worker.tick(LINK, KEY)
        assert reading()["link"] == "overdue" and reading()["mv"] is None
        now = 135
        assert "controller unavailable" in worker.tick(LINK, KEY)
        assert reading()["link"] == "overdue" and leases == [100]
        now = worker.next_check(now)
        assert worker.tick(LINK, KEY).startswith("Edith")
        assert worker.uid == "recovered" and leases == [100, now]
        assert reading()["link"] == "resting" and reading()["mv"] == 3924
