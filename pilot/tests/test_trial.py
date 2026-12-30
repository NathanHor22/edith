import subprocess
import time
import io
import wave
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from edith_venue.config import Settings
from edith_voice.rojak import RojakWhisper
from firmware.edith.question.bench import BenchError
from pilot import trial
from pilot.launcher import create_app
from pilot.link import Link, LOCAL
from pilot.trial import arguments, check_in, decode_one, provision, verify_pattern
from test_pilot import rig


def test_prompt_can_only_accompany_synthetic_audio_and_wired_speech_is_opt_in():
    fixture = ["--model", "local", "--synthetic-wav", "question.wav", "--protocol", "local.dll"]
    prompt = ["--prompt-usb", "COM1"]
    wired = ["--model", "local", "--bench-usb", "COM1"]
    consent = ["--consent-test-recording"]
    assert arguments(fixture + prompt).prompt_usb == "COM1"
    assert arguments(wired + consent).bench_usb == "COM1"
    for flags in (wired, fixture + consent, wired + consent + prompt, wired + consent + ["--badge-ip", "192.168.1.2"],
                  wired + consent + ["--protocol", "local.dll"], fixture + prompt + consent):
        with pytest.raises(SystemExit):
            arguments(flags)


def test_prompt_never_touches_an_existing_session_or_pressed_button():
    for state in ((0, 0, 0, 0, 5), (0, 0, 1, 0, 0), (0, 0, 0, 1, 0)):
        bridge = Mock()
        bridge.key_status.return_value = state
        with pytest.raises(BenchError, match="Release both"):
            with trial.badge_prompt(bridge, "mine"):
                pytest.fail("busy badge")
        bridge.arm.assert_not_called()
        bridge.disarm.assert_not_called()


def test_prompt_releases_only_this_session_if_the_panel_fails(monkeypatch):
    wire = object()
    bridge = Mock()
    bridge.key_status.side_effect = [(0, 0, 0, 0, state) for state in (0, 1, 0)]
    construct = Mock(return_value=bridge)
    monkeypatch.setattr(trial, "usb", lambda port: nullcontext(wire))
    monkeypatch.setattr(trial, "BenchBridge", construct)
    with pytest.raises(RuntimeError, match="panel closed"):
        with trial.preview_prompt("COM1", "mine"):
            raise RuntimeError("panel closed")
    assert construct.call_args.args[1] is None
    bridge.arm.assert_called_once_with("mine")
    bridge.disarm.assert_called_once_with("mine")
    bridge.wait_for_clip.assert_not_called()
    bridge.submit.assert_not_called()


def test_wearer_starts_the_trial_before_any_countdown(monkeypatch):
    bridge = Mock()
    constructor = Mock(return_value=bridge)
    monkeypatch.setattr(trial, "BenchBridge", constructor)
    lines = trial.wait_for_wearer(object())
    assert lines is constructor.call_args.args[0]
    bridge.wait_for_minus.assert_called_once_with()
    bridge.arm.assert_not_called()


def test_expired_disarm_does_not_mask_capture_error():
    bridge = Mock()
    bridge.key_status.side_effect = [(0, 0, 0, 0, state) for state in (0, 1, 0)]
    bridge.disarm.side_effect = BenchError("Badge refused bench command")
    with pytest.raises(BenchError, match="closed without a clip"):
        with trial.badge_prompt(bridge, "mine"):
            raise BenchError("Question window closed without a clip")


def test_wired_trial_checks_the_receipt_and_disarms_on_cancel(monkeypatch):
    session = {"id": "mine", "opens": 10, "deadline": 70}
    credential = {"device": "badge", "token": "fixture"}
    lines = object()
    monkeypatch.setattr(trial.time, "sleep", lambda _: None)
    for cancel in (True, False):
        bridge = Mock()
        bridge.key_status.side_effect = [(0, 0, 0, 0, state) for state in (0, 1, 0)]
        bridge.arm.return_value = 15
        received = Mock()
        monkeypatch.setattr(trial, "BenchBridge", Mock(return_value=bridge))
        if cancel:
            bridge.wait_for_clip.side_effect = BenchError("cancelled")
            with pytest.raises(BenchError, match="cancelled"):
                trial.wired_question(lines, session, "http://127.0.0.1:8781", credential, received)
            bridge.submit.assert_not_called()
            received.assert_not_called()
        else:
            trial.wired_question(lines, session, "http://127.0.0.1:8781", credential, received)
            received.assert_called_once_with()
            bridge.submit.assert_called_once_with("mine", armed_at=15, venue_open=10, venue_deadline=70)
        bridge.disarm.assert_called_once_with("mine")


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


def test_check_is_separate_from_live_voice(monkeypatch, rig):
    monkeypatch.setenv("EDITH_WIFI_SSID", "synthetic")
    monkeypatch.setenv("EDITH_WIFI_PASSPHRASE", "synthetic")
    cmd = ["--check-usb", "COM1", "--badge-ip", "192.168.1.2"]
    args = arguments(cmd)
    assert args.check_usb and not args.live_usb and not args.model
    with pytest.raises(SystemExit):
        arguments(cmd + ["--live-usb", "COM1"])
    with pytest.raises(SystemExit):
        arguments(["--check-usb", "COM1", "--badge-ip", LOCAL])
    client, admin, _ = rig
    _, device, session = check_in(client, admin["Authorization"].removeprefix("Bearer "))
    store = client.app.state.voice_store
    pattern = io.BytesIO()
    with wave.open(pattern, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(bytes(range(256)) * 2500)
    with store.transaction(write=True) as db:
        db.execute("""INSERT INTO questions(session,device,id,digest,audio,received,shard)
                      VALUES (?,?,'link-check','test',?,1,0)""", (session["id"], device["device"], pattern.getvalue()))
    verify_pattern(store, session, device)
    with store.transaction(write=True) as db:
        db.execute("UPDATE questions SET audio=?", (bytes(640044),))
    with pytest.raises(RuntimeError, match="pattern"):
        verify_pattern(store, session, device)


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
    provision(link, tmp_path, credential, session, "COM1", check=True)
    (cmd,), _ = calls[1]
    assert "--check" in cmd and "--live" not in cmd
