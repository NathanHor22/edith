"""No network, USB or persistent credentials required."""
from contextlib import nullcontext
import json
import secrets

import httpx
import pytest

from pilot import kube32 as k
from edith_venue.security import mac_hex

NAME = "edith-" + "c" * 20
TOKEN = "k32w1." + NAME + "." + secrets.token_hex(24)
KEY = secrets.token_bytes(32)
GOOD = k.Health("0.37.0", 61, 3924, 0, 215123, True)


class Wire:
    def __init__(self, *, invalid="", lost=False):
        self.invalid = invalid
        self.lost = lost
        self.nonces = []

    def reset_input_buffer(self):
        pass

    def write(self, data):
        if data == b"\n":
            return 1
        assert data.startswith(b"A HEALTH ")
        nonce = data.split()[2]
        self.nonces.append(nonce)
        if self.lost and len(self.nonces) == 1:
            raise TimeoutError()
        if self.invalid == "replay":
            nonce = b"0" * 32
        mv = b"9000" if self.invalid == "voltage" else b"3924"
        body = b"edith-health-v1 " + nonce + b" 0.37.0 61 " + mv + b" 0 215123 1"
        key = secrets.token_bytes(32) if self.invalid == "signature" else KEY
        self.reply = b"A HEALTH " + body + b" " + mac_hex(key, body).encode() + b"\r\n"
        return len(data)

    def read_until(self, *args):
        return self.reply


def test_first_read_timeout_retries_fresh_challenge(monkeypatch):
    wire = Wire(lost=True)
    monkeypatch.setattr(k, "connected_id", lambda port: "fixture")
    monkeypatch.setattr(k, "usb", lambda port: nullcontext(wire))
    assert k.read_badge("P", KEY) == GOOD
    assert len(set(wire.nonces)) == 2


@pytest.mark.parametrize("error", ["replay", "signature", "voltage"])
def test_reject_bad_samples(error):
    with pytest.raises(ValueError):
        k.sample(Wire(invalid=error), KEY)


def mock_node():
    return {"metadata": {"name": NAME, "uid": "synthetic", "labels": k.labels(NAME)},
            "spec": {"unschedulable": True}}


@pytest.mark.parametrize("change", ["worker", "control", "board", "cordon", "token"])
def test_refuse_mismatched_or_schedulable_node(change):
    node = mock_node()
    tags = node["metadata"]["labels"]
    if change == "worker":
        del tags["node-role.kubernetes.io/worker"]
    elif change == "control":
        tags["node-role.kubernetes.io/control-plane"] = ""
    elif change == "board":
        tags["kube32.io/board"] = "different"
    elif change == "cordon":
        node["spec"]["unschedulable"] = False
    with pytest.raises(ValueError):
        if change == "token":
            k.Worker(None, "another", TOKEN)
        k.verify_node(node, NAME)


def test_worker_registration_lease_and_recovery(monkeypatch):
    requests = []
    patches = []
    renewals = 0
    offline = False

    def api(req):
        nonlocal renewals
        requests.append((req.method, req.url.path))
        assert req.headers["authorization"] == "Bearer " + TOKEN
        if offline:
            raise httpx.ConnectError("down")
        if req.url.path == k.NODES + "/" + NAME:
            if req.method == "PATCH":
                assert req.headers["content-type"] == k.PATCH["Content-Type"]
                patches.append(json.loads(req.content))
            return httpx.Response(200, json=mock_node())
        assert req.url.path in (k.LEASES, k.LEASES + "/" + NAME)
        assert json.loads(req.content)["spec"] == {"leaseDurationSeconds": 15, "holderIdentity": NAME}
        renewals += 1
        return httpx.Response(404 if renewals == 1 else 200)

    with httpx.Client(base_url="https://127.0.0.1", transport=httpx.MockTransport(api)) as client:
        worker = k.Worker(client, NAME, TOKEN)
        monkeypatch.setattr(k, "read_badge", lambda *_: GOOD)
        assert worker.tick("P", KEY) == GOOD.summary
        assert requests[-1] == ("POST", k.LEASES)
        assert patches[0]["metadata"]["annotations"]["kube32.io/kubelet-ca"].startswith("-----BEGIN")
        assert patches[0]["status"]["conditions"][0]["status"] == "True"
        worker.publish(k.Health("0.37.0", 22, -1, -1, 220000, False))
        assert "kube32.io/kubelet-ca" not in patches[-1]["metadata"]["annotations"]
        assert patches[-1]["status"]["conditions"][0]["status"] == "False"
        assert "unknown" in patches[-1]["status"]["conditions"][0]["message"]
        assert requests[-1] == ("PUT", k.LEASES + "/" + NAME)
        offline = True
        assert "unavailable" in worker.tick("P", KEY)
        assert renewals == 3
        offline = False
        assert worker.tick("P", KEY) == GOOD.summary
        assert "kube32.io/kubelet-ca" in patches[-1]["metadata"]["annotations"]
        before = len(requests)

        def missing(*args):
            raise OSError()

        monkeypatch.setattr(k, "read_badge", missing)
        assert "unavailable" in worker.tick("P", KEY)
        assert len(requests) == before


def test_enroll_does_not_replace_credential(tmp_path):
    file = tmp_path / "unit.token"

    def api(req):
        if req.url.path == k.CREDS:
            return httpx.Response(201, json={"status": {"token": TOKEN}})
        if req.method == "POST":
            assert json.loads(req.content)["spec"]["unschedulable"] is True
            return httpx.Response(201)
        return httpx.Response(200, json=mock_node())

    with httpx.Client(base_url="https://127.0.0.1", transport=httpx.MockTransport(api)) as admin:
        k.enroll(admin, NAME, file)
        assert file.read_text() == TOKEN
        with pytest.raises(ValueError):
            k.enroll(admin, NAME, file)
