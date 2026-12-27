import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from edith_venue.config import Settings
from edith_voice.rojak import RojakWhisper
from pilot.launcher import create_app
from pilot.link import Link, LOCAL
from pilot.trial import arguments, check_in, decode_one, provision
from test_pilot import rig


@pytest.mark.parametrize("synthetic", [True, False])
def test_missing_reader_keeps_a_private_draft_but_cannot_pass_a_paired_rehearsal(tmp_path, synthetic):
    settings = Settings(database_path=str(tmp_path / "venue.db"), master_secret=b"a" * 32,
                        admin_token="b" * 32)
    app = create_app(settings, Path(":memory:"))
    with TestClient(app) as desk:
        _, credential, session = check_in(desk, settings.admin_token)
        store = app.state.voice_store
        with store.transaction(write=True) as db:
            assert db.execute("PRAGMA database_list").fetchone()["file"] == ""
            db.execute("""INSERT INTO questions(session,device,id,digest,audio,received,shard)
                          VALUES (?,?,'q','test',?,1,0)""", (session["id"], credential["device"], b"sample"))
        model = RojakWhisper(lambda _: "Private draft", lambda _: 1 / 0)
        if synthetic:
            with pytest.raises(RuntimeError, match="alternate reader"):
                decode_one(store, model, synthetic=True)
        else:
            decode_one(store, model, synthetic=False)
        with store.transaction() as db:
            assert tuple(db.execute("SELECT state,transcript FROM questions").fetchone()) == ("review", "Private draft")


def test_trial_uses_valid_event_assignment_and_private_test_session(rig):
    client, admin, clock = rig
    staff, device, session = check_in(client, admin["Authorization"].removeprefix("Bearer "))
    assert staff and device["token"] != staff
    assert session["deadline"] == clock[0] + 600
    assert session["event"] == device["event_id"]


def test_rehearsal_never_needs_a_password_or_access_to_the_lan(monkeypatch):
    monkeypatch.delenv("EDITH_WIFI_SSID", raising=False)
    monkeypatch.delenv("EDITH_WIFI_PASSPHRASE", raising=False)
    cmd = ["--model", "local", "--synthetic-wav", "synthetic.wav", "--protocol", "local.dll"]
    args = arguments(cmd)
    assert args.live_usb is None and args.badge_ip is None
    for extra in (["--badge-ip", "192.168.1.10"], ["--live-usb", "COM1"]):
        with pytest.raises(SystemExit):
            arguments(cmd + extra)
    live = ["--model", "local", "--live-usb", "COM1"]
    for ip in ["0.0.0.0", LOCAL, "192.168.1.10"]:
        with pytest.raises(SystemExit):
            arguments(live + ["--badge-ip", ip])


def test_provision_forwards_only_the_public_certificate_and_verifies_time(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: calls.append((a, kw)))
    link = Link("http://127.0.0.1:8000", "192.168.1.2", 4433, b"test CA")
    credential = {"token": "fake-device-key", "device": "fixture"}
    session = {"id": "session", "deadline": time.time() + 300}
    with pytest.raises(ValueError):
        provision(link, tmp_path, credential, session, "COM1")
    assert not calls
    session["deadline"] = time.time() + 600
    provision(link, tmp_path, credential, session, "COM1")
    (cmd,), kwargs = calls[0]
    assert credential["token"] not in str(cmd)
    assert "--opt-in" in cmd and "--live" in cmd
    assert kwargs["env"]["EDITH_VOICE_TOKEN"] == credential["token"]
    assert (tmp_path / "badge-ca.pem").read_bytes() == b"test CA"
