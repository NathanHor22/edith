"""No real credentials, devices or controller required."""
from contextlib import nullcontext
from dataclasses import replace
import hashlib
import hmac
import secrets
from types import SimpleNamespace

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import pytest

from pilot import release, rollout as r, wireless as w

DEVICE = "ed33-" + "a" * 24
KEY = secrets.token_bytes(32)


def fixture(tmp_path):
    password = secrets.token_bytes(32)
    release.initialize(tmp_path, password)
    public = r.public_key(tmp_path / "edith_verifier.h")
    enrollment = '#define EDITH_UNIT_ID "' + DEVICE + '"\nstatic const uint8_t unit_key[32] = {'
    (tmp_path / "edith_unit.h").write_text(enrollment + ",".join(map(str, KEY)) + "};")
    data = bytearray(2048)
    data[0], data[12], data[23] = 0xe9, 9, 1
    data[32:36] = bytes.fromhex("3254cdab")
    data[48:54] = b"0.40.2"
    data[80:85] = b"edith"
    data.extend(DEVICE.encode() + KEY + release.verifier(public))
    data.extend(hashlib.sha256(data).digest())
    path = tmp_path / "app.bin"
    path.write_bytes(data)
    image = release.sign(tmp_path, tmp_path, path, password)
    return public, image, path.with_suffix(".sig").read_bytes()


def test_signed_per_unit_release_and_encrypted_transport(tmp_path):
    public, image, sig = fixture(tmp_path)
    public.verify(sig, image.manifest, ec.ECDSA(hashes.SHA256()))
    with pytest.raises(FileExistsError):
        release.initialize(tmp_path, secrets.token_bytes(32))
    for altered in (replace(image, device="ed33-" + "b" * 24), replace(image, version="0.40.3"),
                    replace(image, digest="0" * 64)):
        with pytest.raises(InvalidSignature):
            public.verify(sig, altered.manifest, ec.ECDSA(hashes.SHA256()))
    for data, key in ((image.data[:-1], KEY), (image.data, secrets.token_bytes(32))):
        with pytest.raises(ValueError):
            release.Image.parse(data, DEVICE, key, public)
    link = w.Link(DEVICE, secrets.token_hex(16), "10.0.0.8", 0)
    command, sealed = r.packet(image, sig, link, KEY)
    assert KEY not in sealed and len(command) < 288
    _, _, length, digest, grant = command.split()
    assert int(length, 16) == len(sealed) and digest == image.digest
    aad = f"edith-install-v1\n{length} {digest}".encode()
    assert grant == r.mac_hex(w.derived(KEY, "poll", link.seed), aad)
    cipher = AESGCM(hmac.digest(w.derived(KEY, "reply", link.seed), b"edith-image-v1", "sha256"))
    assert cipher.decrypt(sealed[:12], sealed[12:], aad) == bytes([len(sig)]) + sig + image.data
    for body in (sealed[12:-1], sealed[12:] + b"x"):
        with pytest.raises(InvalidTag):
            cipher.decrypt(sealed[:12], body, aad)


@pytest.mark.parametrize("value", ["0.01.0", "0.1", "0.1.-1", "1.2.3-beta", "0.0.1000"])
def test_noncanonical_version(value):
    with pytest.raises(ValueError):
        release.version(value)
    assert release.version("0.10.0") > release.version("0.9.0")


def test_pause_duplicate_and_stop_on_first_failure():
    log = []

    def target(n):
        return SimpleNamespace(port=str(n), worker=SimpleNamespace(name=str(n)), uid=str(n),
            link=SimpleNamespace(address=str(n)), image=SimpleNamespace(version="1.2.3", digest="a"*64),
            send=lambda: log.append(("send", n)), confirm=lambda: log.append(("confirm", n)))

    first, second = target(1), target(2)
    r.rollout([first, second])
    with pytest.raises(r.Hold):
        r.rollout([first, first], True)
    assert log == []
    r.rollout([first, second], True)
    assert log == [("send", 1), ("confirm", 1), ("send", 2), ("confirm", 2)]
    log.clear()

    def rollback():
        raise r.Hold("Rolled back")

    first.confirm = rollback
    with pytest.raises(r.Hold):
        r.rollout([first, second], True)
    assert log == [("send", 1)]


@pytest.mark.parametrize("fault", ["none", "rollback", "missed", "wrong-slot", "changed-image",
                                   "lost-reply", "lost-grant", "wrong-proof"])
def test_trial_requires_continuous_confirmed_readiness(tmp_path, monkeypatch, fault):
    clock = [1]
    monkeypatch.setattr(r.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(r.time, "sleep", lambda t: clock.__setitem__(0, clock[0] + t))
    health = r.k.Health("0.40.2", 11, -1, -1, 80000, True)
    initial = r.Boot("c"*32, 1, "valid", "1"*64)
    boot = r.Boot("d"*32, int(fault == "wrong-slot"), "trial", "2"*64)
    target = r.Target("demo", None, "abc", None, KEY, initial,
                      SimpleNamespace(digest=boot.digest, version=health.version), b"", tmp_path/"demo.wifi")
    monkeypatch.setattr(target, "sample", lambda: (health, initial if fault == "rollback" else boot))
    checks = []

    def ready(_):
        checks.append(clock[0])
        if fault == "missed" and len(checks) == 4:
            clock[0] += 12

    monkeypatch.setattr(target, "ready", ready)
    monkeypatch.setattr(r, "usb", lambda _: nullcontext(None))
    monkeypatch.setattr(r.k, "verify_wire", lambda *_: health)
    grants = []

    def inspect(*args):
        if grants and fault == "lost-grant":
            return boot
        if grants and fault == "wrong-proof":
            return replace(boot, state="valid", digest="3"*64)
        return replace(boot, digest="3"*64) if fault == "changed-image" else (
            replace(boot, state="valid") if grants else boot)

    def exchange(wire, command, expected):
        grants.append(command)
        if fault in ("lost-reply", "lost-grant", "wrong-proof"):
            raise TimeoutError()

    monkeypatch.setattr(r, "inspect", inspect)
    monkeypatch.setattr(r, "exchange", exchange)
    if fault in ("none", "lost-reply"):
        target.confirm()
        assert checks[-1] - checks[0] >= 30
        assert grants == ["A CONFIRM " + r.mac_hex(KEY, b"edith-confirm-v1\n" + boot.challenge.encode())]
    else:
        with pytest.raises(r.Hold):
            target.confirm()
        assert len(grants) == int(fault in ("lost-grant", "wrong-proof"))


def test_boot_proof_requires_fresh_nonce_and_unit_key(monkeypatch):
    def stale(*_):
        body = b"edith-boot-v1 " + b"e"*32 + b" " + b"d"*32 + b" 0 trial " + b"1"*64
        return body, r.mac_hex(KEY, body).encode()

    monkeypatch.setattr(r, "exchange", stale)
    monkeypatch.setattr(r.secrets, "token_hex", lambda _: "a"*32)
    with pytest.raises(r.Hold):
        r.inspect(None, KEY)


def test_offline_inspection_requires_exact_accepted_image(tmp_path, monkeypatch):
    public, image, signature = fixture(tmp_path)
    monkeypatch.setattr(r, "connected_id", lambda _: DEVICE)
    monkeypatch.setattr(r, "unit_key", lambda *_: KEY)
    health = r.k.Health(image.version, 45, -1, -1, 80000, True)
    valid = r.Boot("d"*32, 0, "valid", image.digest)
    args = (None, public, "demo", tmp_path / "app.bin")
    for boot in (replace(valid, state="trial"), replace(valid, digest="0"*64)):
        monkeypatch.setattr(r, "badge_state", lambda *_: (health, boot))
        with pytest.raises(r.Hold):
            r.verify_installed(*args)
    monkeypatch.setattr(r, "badge_state", lambda *_: (health, valid))
    r.verify_installed(*args)
    (tmp_path / "app.sig").write_bytes(signature[:-1])
    with pytest.raises(InvalidSignature):
        r.verify_installed(*args)


def test_receiver_close_before_boot_check(tmp_path, monkeypatch):
    _, image, sig = fixture(tmp_path)
    link = w.Link(DEVICE, secrets.token_hex(16), "10.0.0.8", 0)
    health = r.k.Health("0.40.0", 40, -1, -1, 80000, True)
    before = r.Boot("f"*32, 1, "valid", "a"*64)
    target = r.Target("demo", None, "uid", link, KEY, before, image, sig, tmp_path / "unit.wifi")
    monkeypatch.setattr(target, "sample", lambda: (health, before))
    monkeypatch.setattr(target, "ready", lambda _: None)
    monkeypatch.setattr(r.wireless, "poll", lambda *_: health)
    monkeypatch.setattr(r, "usb", lambda _: nullcontext(None))
    monkeypatch.setattr(r.k, "verify_wire", lambda *_: health)
    calls = []
    monkeypatch.setattr(r, "exchange", lambda _, cmd, expected: calls.append(cmd.split()[1]))
    sock = SimpleNamespace(sendall=lambda _: calls.append("queued"), settimeout=lambda _: None,
                           shutdown=lambda _: calls.append("done"), recv=lambda _: calls.append("closed"))
    monkeypatch.setattr(r.socket, "create_connection", lambda *a, **kw: nullcontext(sock))
    target.send()
    assert calls == ["STATUS", "UPDATE", "queued", "done", "closed"]
    calls.clear()
    monkeypatch.setattr(r.wireless, "poll", lambda *_: replace(health, storage=False))
    with pytest.raises(r.Hold):
        target.send()
    assert not calls
