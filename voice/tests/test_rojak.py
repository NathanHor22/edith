"""Speech is synthetic or stubbed. No network or model downloads."""
import sqlite3
from contextlib import closing

import pytest

from edith_voice import VoiceStore, agora
from edith_voice.live import snapshot
from edith_voice.rojak import Drafts, RojakWhisper
from edith_voice.worker import local_model, work_one


def test_keep_mixed_wording_and_hide_variants_from_projector(tmp_path):
    with closing(VoiceStore(tmp_path / "local.db")) as store:
        audio = b"one local recording"
        with store.transaction(write=True) as db:
            db.execute("INSERT INTO sessions (id,event,room,opens,deadline,finish,operation) VALUES ('s','event','main',1,61,81,'open')")
            db.execute("""INSERT INTO questions(session,device,id,digest,audio,received,shard)
                          VALUES ('s','d','q1','digest',?,1,0)""", (audio,))
        calls = []
        first = "Kalau offline, can submit a question or not?"
        second = "Kalau offline, 这个系统 boleh submit tak?"
        pair = RojakWhisper(lambda data: calls.append(data) or first, lambda data: calls.append(data) or second)
        assert work_one(store, pair)
        assert calls == [audio, audio]
        with store.transaction() as db:
            assert snapshot(db, "s", True)["queue"] == [
                {"device": "d", "id": "q1", "text": second, "alternative": first}]
            assert snapshot(db, "s", False) == {"published": 0, "groups": []}


def test_preserve_numbers_without_manual_language_selection():
    text = "Harga RM50 per badge, boleh refund tak?"
    assert RojakWhisper(lambda _: text, lambda _: text.lower().strip("?"))(b"") == Drafts(text, None)
    other = "Harga RM15 per badge, boleh refund tak?"
    assert RojakWhisper(lambda _: text, lambda _: other)(b"") == Drafts(text, other)
    price = RojakWhisper(lambda _: "RM1.50", lambda _: "RM150")
    assert price(b"") == Drafts("RM1.50", "RM150")


def test_one_failed_decoder_does_not_trigger_cloud(monkeypatch):
    def unavailable(_):
        raise RuntimeError("model offline")

    monkeypatch.setattr(agora.AgoraConfig, "from_env", lambda: pytest.fail("no provider expected"))
    for first in [unavailable, lambda _: "  ", lambda _: "Saya, " * 100]:
        pair = RojakWhisper(first, lambda _: "Boleh check harga tak?")
        result = agora.AgoraTranscriber(["event"], pair)("event", b"clip")
        assert result == Drafts("Boleh check harga tak?", None, missing="primary")
        assert RojakWhisper(lambda _: "OK", first)(b"clip") == Drafts("OK", None, missing="alternate")


def test_both_local_failures_obey_agora_opt_in(monkeypatch):
    empty = RojakWhisper(lambda _: "", lambda _: "...")
    with pytest.raises(ValueError):
        empty(b"clip")
    calls = []
    monkeypatch.setattr(agora.AgoraConfig, "from_env", lambda: object())
    monkeypatch.setattr(agora, "recognize", lambda _, audio: calls.append(audio) or "Fallback")
    provider = agora.AgoraTranscriber(["allowed"], empty)
    with pytest.raises(PermissionError):
        provider("private", b"secret")
    assert provider("allowed", b"clip") == "Fallback"
    assert calls == [b"clip"]


def test_model_pair_validation(monkeypatch, tmp_path):
    from edith_voice import worker
    args = dict(device="cpu", batch_size=1, workers=1)
    with pytest.raises(ValueError, match="distinct"):
        local_model(tmp_path, rojak_path=tmp_path, **args)

    class EnglishOnly:
        multilingual = False

    monkeypatch.setattr(worker, "LocalWhisper", lambda *args, **kwargs: EnglishOnly())
    with pytest.raises(ValueError, match="multilingual"):
        local_model(tmp_path, rojak_path=tmp_path / "other", **args)


def test_upgrade_preserves_existing_receipts(tmp_path):
    path = tmp_path / "pilot.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE questions(session TEXT, device TEXT, id TEXT, digest TEXT, audio BLOB,
                      received REAL, shard INTEGER, state TEXT, work_token TEXT, work_until REAL,
                      attempts INTEGER, transcript TEXT, approved_text TEXT, group_id TEXT,
                      PRIMARY KEY(session,device,id))""")
        db.execute("""INSERT INTO questions(session,device,id,digest,transcript)
                      VALUES ('s','badge','q1','saved','already there')""")
    for _ in range(2):
        with closing(VoiceStore(path)) as store, store.transaction() as db:
            assert tuple(db.execute("SELECT digest,transcript,alternative,preview FROM questions").fetchone()) == (
                "saved", "already there", None, None)
