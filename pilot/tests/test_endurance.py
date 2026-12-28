"""Synthetic traces exercise the real encrypted report and private CSV format."""
import io
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import pytest

from edith_venue.security import mac_hex
from pilot import endurance as e
from pilot import kube32 as k
from pilot import wireless as w

HEALTH = k.Health("0.39.0", 77, 3900, 0, 123456, True)


def test_private_extension_and_legacy_reply():
    key = secrets.token_bytes(32)
    seed = secrets.token_hex(16)
    counters = (12000, 10000, 0, 0, 2, 1, 900, 1)
    for trace in (False, True):
        packet = w.request(key, seed, trace)
        assert packet[:4] == (b"E39?" if trace else b"E38?")
        record = f"edith-health-v1 {packet[4:20].hex()} 0.39.0 77 3900 0 123456 1".encode()
        body = b"A HEALTH " + record + b" " + mac_hex(key, record).encode()
        cipher = AESGCM(w.derived(key, "reply", seed))
        if trace:
            with pytest.raises(ValueError):
                w.unpack(key, seed, packet, cipher.encrypt(packet[4:16], body, packet))
            body += e.COUNTERS.pack(*counters)
        encrypted = cipher.encrypt(packet[4:16], body, packet)
        got = w.unpack(key, seed, packet, encrypted)
        assert got == ((HEALTH, e.Usage(*counters)) if trace else HEALTH)
        with pytest.raises(ValueError):
            w.unpack(key, seed, packet, encrypted[:-2])


def test_monitor_rest_and_failures(monkeypatch):
    worker = w.WirelessWorker(None, "demo", "k32w1.demo." + secrets.token_hex(24))
    worker.trace = io.StringIO()
    usage = e.Usage(10000, 10000, 0, 0, 1, 0, 2000, 1)
    link = w.Link("ed33-" + "a"*24, secrets.token_hex(16), "10.1.0.9", 15)
    sent = []
    now = 50
    monkeypatch.setattr(w.time, "monotonic", lambda: now)
    monkeypatch.setattr(w, "poll", lambda *_, trace: (HEALTH, usage) if trace else None)
    monkeypatch.setattr(worker, "publish", lambda health, rest: sent.append(rest))
    assert worker.tick(link, None) == HEALTH.summary
    assert 67.5 <= worker.next_check(50) < 67.75
    assert worker.tick(link, None) == "scheduled Wi-Fi rest"
    assert sent == [15] and len(worker.trace.getvalue().splitlines()) == 1

    def missing(*args, **kwargs):
        raise TimeoutError()

    monkeypatch.setattr(w, "poll", missing)
    for i in range(3):
        now = 68 + i
        assert "unavailable" in worker.tick(link, None)
        if i < 2:
            assert now + .3 <= worker.next_check(now) < now + .55
        else:
            assert worker.next_check(now) == now + 5
    assert sent == [15] and len(worker.trace.getvalue().splitlines()) == 1


def test_sixteen_hour_trace(tmp_path):
    path = tmp_path / "trial.csv"
    with e.open_trace(path) as file:
        for i in range(3201):
            t = i * 18000
            u = e.Usage(t+2000, i*3000+2000, (i//10)*6000, t+1000, i+1, 0, 1850, 1)
            h = k.Health("0.39.0", t//1000+2, 3900, 0, 123000, True)
            e.record(file, h, 15, u)
    with pytest.raises(FileExistsError):
        e.open_trace(path)
    with path.open() as file:
        result = e.summarize(file)
    assert result["elapsed_ms"] == 57600000 == result["host_absent_intervals_ms"]
    assert result["display_ms"] == 1920000
    assert result["station_ms"] == 9600000 and result["restarts"] == 3200
    assert result["gaps_over_lease"] == 0


def test_gaps_usb_charging_and_reset(tmp_path):
    path = tmp_path / "trial.csv"
    with e.open_trace(path) as file:
        for i, (at, absent, charge) in enumerate([(2, 0, 0), (20, 6, 0), (38, 24, 0),
                                                  (80, 66, 0), (98, 84, 1), (116, 0, 0)]):
            h = k.Health("0.39.0", at, 3900, charge, 123000, True)
            e.record(file, h, 15, e.Usage(at*1000, 1500+i*3000, 0, absent*1000, i+1, 0, 500, 1))
    with path.open() as file:
        result = e.summarize(file)
    assert result["gaps_over_lease"] == 1
    assert result["host_absent_intervals_ms"] == 18000
    with path.open("a") as file:
        e.record(file, HEALTH, 15, e.Usage(1500, 1400, 0, 0, 1, 0, 500, 1))
    with path.open() as file, pytest.raises(ValueError):
        e.summarize(file)


def test_invalid_counters():
    with pytest.raises(ValueError):
        e.Usage(1000, 1001, 0, 0, 1, 0, 0, 1)
    with pytest.raises(ValueError):
        e.Usage(1000, 1000, 0, 0, 2, 2, 10, 0)
