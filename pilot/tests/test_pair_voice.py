"""Synthetic badges only. No USB devices, Wi-Fi, files with speech or hosted models."""
from hashlib import sha256
import os
from threading import Barrier
import time
from types import SimpleNamespace

import pytest

from pilot import pair_voice as pair
from test_pilot import clip


def test_pair_needs_distinct_ports_and_a_real_overlap():
    for ports in [[], ["COM1"], ["COM1", "com1"], ["", "COM2"]]:
        with pytest.raises(ValueError):
            pair.check_ports(ports)
    pair.check_ports(["COM1", "COM2"])
    a = SimpleNamespace(first=10, last=16)
    b = SimpleNamespace(first=11, last=17)
    assert pair.overlap([a, b]) == 5
    b.first = 16.5
    assert pair.overlap([a, b]) == 0
    b.first = b.last = None
    assert pair.overlap([a, b]) == 0


def test_arm_failure_closes_both_matching_windows():
    calls = []

    def missing(sid):
        raise TimeoutError("lost reply")

    a = SimpleNamespace(arm=lambda sid: 0, disarm=lambda sid: calls.append(("a", sid)))
    b = SimpleNamespace(arm=missing, disarm=lambda sid: calls.append(("b", sid)))
    with pytest.raises(TimeoutError):
        pair.collect([a, b], {"id": "test"}, None, None)
    assert calls == [("b", "test"), ("a", "test")]


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_pair_real_receipts_and_displays(monkeypatch, capsys):
    # Same question ID and same spoken words. Both must survive separately.
    gate = Barrier(2, timeout=5)
    accepted, closed = [], []

    class Fake(pair.Capture):
        def wait_for_minus(self):
            assert self.headers["X-Device"] == "badge-1"

        def arm(self, sid):
            self.sid = sid
            return time.time()

        def wait_for_clip(self, *, report):
            self.first = time.monotonic()
            gate.wait()
            self.last = time.monotonic()

        def _collect(self, sid):
            assert sid == self.sid
            data = bytearray(clip())
            data[-1] = int(self.headers["X-Device"][-1])
            self.digest = sha256(data).hexdigest()
            return "ab" * 16, 0, self.digest, data

        def _command(self, text):
            assert text == f"Q ACK {self.sid} {'ab' * 16} {self.digest}"
            accepted.append(self.digest)

        def _wait_for(self, response, session, timeout=4):
            assert (response, session) == ("SAVED", self.sid)

        def disarm(self, sid):
            closed.append(self.headers["X-Device"])

    monkeypatch.setattr(pair, "Capture", Fake)
    pair.rehearse([None, None], lambda audio: "Private synthetic words")
    assert len(set(accepted)) == 2
    assert sorted(closed) == ["badge-1", "badge-2"]
    output = capsys.readouterr().out
    assert "Projector clear" in output and "Private synthetic words" not in output
