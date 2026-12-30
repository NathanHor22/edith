"""Private speaker previews using generated clips and two controlled readers."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import io
from pathlib import Path
from threading import Event
import time
import wave

import pytest

from edith_voice import VoiceStore, speech
from edith_voice.live import snapshot
from edith_voice.rojak import Drafts, RojakWhisper
from edith_voice.worker import local_model, work_one


@pytest.fixture
def studio(tmp_path, monkeypatch):
    clock = [10.]
    with closing(VoiceStore(tmp_path / "demo.db", clock=lambda: clock[0])) as store:
        with store.transaction(write=True) as db:
            db.execute("INSERT INTO sessions (id,event,room,opens,deadline,finish,operation) VALUES ('s','test','room',0,60,80,'op')")
            db.execute("""INSERT INTO questions(session,device,id,digest,audio,received,shard)
                          VALUES ('s','badge','q','test',?,5,0)""", (b"clip",))
        monkeypatch.setattr(speech, "prepare", lambda data: data)
        yield store, clock


@pytest.mark.parametrize("cpu_first", [True, False])
def test_first_reader_is_private_and_both_orders_end_identically(studio, cpu_first, monkeypatch):
    store, clock = studio
    ready, release = Event(), Event()
    calls = []
    prepared = object()
    monkeypatch.setattr(speech, "prepare", lambda data: calls.append(data) or prepared)

    def reader(cpu):
        def read(data):
            assert data is prepared
            if cpu != cpu_first:
                ready.set()
                assert release.wait(5)
            return "那个 AI" if cpu else "That AI"
        return read

    with closing(RojakWhisper(reader(False), reader(True), parallel_slots=1, progressive=True)) as model, \
            ThreadPoolExecutor(1) as pool:
        task = pool.submit(work_one, store, model)
        try:
            assert ready.wait(3)
            for _ in range(200):
                with store.transaction() as db:
                    feed = snapshot(db, "s", False, speaker=True, now=clock[0])["feed"]
                if feed:
                    break
                time.sleep(0.01)
            assert feed == [{"text": "那个 AI" if cpu_first else "That AI", "approved": False, "preview": True}]
            with store.transaction() as db:
                assert not snapshot(db, "s", True)["queue"]
                assert not snapshot(db, "s", False)["groups"]
                assert not snapshot(db, "s", False, speaker=True, now=190)["feed"]
                assert tuple(db.execute("SELECT state,transcript,alternative FROM questions").fetchone()) == (
                    "working", None, None)
        finally:
            release.set()
        assert task.result()
    assert calls == [b"clip"]
    with store.transaction() as db:
        assert tuple(db.execute("SELECT state,preview,transcript,alternative FROM questions").fetchone()) == (
            "review", None, "那个 AI", "That AI")
        assert snapshot(db, "s", False, speaker=True)["feed"] == [{"text": "那个 AI", "approved": False}]


@pytest.mark.parametrize("purge", [True, False])
def test_obsolete_reader_cannot_restore_text(studio, purge):
    store, clock = studio
    previews = []

    def before_result(data):
        clock[0] += 200
        if purge:
            store.purge(audio_ttl=1)
        else:
            assert work_one(store, lambda _: "new owner")
        return "old owner"

    def later(data):
        with store.transaction() as db:
            previews.append(db.execute("SELECT preview FROM questions").fetchone()[0])
        return "other"

    with closing(RojakWhisper(before_result, later, progressive=True)) as pair:
        assert work_one(store, pair)
    assert previews == [None]
    with store.transaction() as db:
        assert tuple(db.execute("SELECT state,transcript,preview FROM questions").fetchone()) == (
            ("expired", None, None) if purge else ("review", "new owner", None))


def test_filtered_first_output_and_default_mode(studio):
    store, _ = studio
    with closing(RojakWhisper(lambda _: "um " * 100, lambda _: "Valid", progressive=True)) as model:
        seen = []
        assert model(b"clip", preview=seen.append) == Drafts("Valid", None, missing="primary")
        assert seen == ["Valid"]
    assert work_one(store, RojakWhisper(lambda _: "original", lambda _: "other"))
    with store.transaction() as db:
        assert db.execute("SELECT preview FROM questions").fetchone()[0] is None
    with pytest.raises(ValueError, match="batched Whisper"):
        local_model("unused", device="cpu", workers=1, batch_size=1, progressive=True)


def test_purge_during_preview_removes_pending_words(studio):
    store, clock = studio
    observed = []

    def during_second_read(data):
        with store.transaction() as db:
            observed.append(db.execute("SELECT preview FROM questions").fetchone()[0])
        clock[0] += 10
        store.purge(audio_ttl=5)
        return "late"

    with closing(RojakWhisper(lambda _: "early", during_second_read, progressive=True)) as pair:
        assert work_one(store, pair)
    assert observed == ["early"]
    with store.transaction() as db:
        assert tuple(db.execute("SELECT state,audio,preview,transcript FROM questions").fetchone()) == (
            "expired", None, None, None)
        assert not snapshot(db, "s", False, speaker=True, now=clock[0])["feed"]


def test_preview_write_failure_does_not_repeat_recognition(studio):
    store, _ = studio
    with store.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER deny_preview BEFORE UPDATE OF preview ON questions
                      WHEN NEW.preview IS NOT NULL BEGIN SELECT RAISE(ABORT, 'busy'); END""")
    with closing(RojakWhisper(lambda _: "usable", lambda _: "", progressive=True)) as pair:
        assert work_one(store, pair)
    with store.transaction() as db:
        assert tuple(db.execute("SELECT state,attempts,preview,transcript FROM questions").fetchone()) == (
            "review", 1, None, "usable")


def test_shared_pcm_matches_existing_decoder():
    pytest.importorskip("av")
    audio = pytest.importorskip("faster_whisper.audio")
    import numpy as np
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes(bytes(range(256)) * 2500)
    clip = buf.getvalue()
    assert np.array_equal(speech.pcm(clip), audio.decode_audio(io.BytesIO(clip)))


def test_digital_silence_is_not_retried_or_published(tmp_path, monkeypatch):
    pytest.importorskip("av")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    from burst import encode

    path = tmp_path / "silent.wav"
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes(bytes(32000))
    opus, _ = encode(path)

    def unexpected(_):
        pytest.fail("silent recording reached the recognizer")

    with closing(VoiceStore(tmp_path / "silent.db")) as store, \
            closing(RojakWhisper(unexpected, unexpected, progressive=True)) as pair:
        with store.transaction(write=True) as db:
            db.execute("INSERT INTO sessions (id,event,room,opens,deadline,finish,operation) VALUES ('s','test','room',0,60,80,'op')")
            for device, clip in enumerate([path.read_bytes(), opus]):
                db.execute("""INSERT INTO questions(session,device,id,digest,audio,received,shard)
                              VALUES ('s',?,'q','test',?,5,0)""", (device, clip))
        assert work_one(store, pair) and work_one(store, pair)
        assert not work_one(store, pair)
        with store.transaction() as db:
            rows = db.execute("SELECT state,attempts,transcript,preview,audio IS NOT NULL FROM questions")
            assert [tuple(row) for row in rows] == [("failed", 1, None, None, 1)] * 2


def test_single_nonzero_sample_still_reaches_speech_detection(monkeypatch):
    np = pytest.importorskip("numpy")
    vad = pytest.importorskip("faster_whisper.vad")
    samples = np.array([0, -1 / 32768, 0], dtype=np.float32)
    monkeypatch.setattr(speech, "pcm", lambda _: samples)
    monkeypatch.setattr(vad, "get_speech_timestamps", lambda _: [{"start": 1, "end": 2}])
    assert speech.prepare(b"clip").regions == [{"start": 1, "end": 2}]


def test_badge_opus_at_full_length_matches_original_reader(tmp_path, monkeypatch):
    pytest.importorskip("av")
    audio = pytest.importorskip("faster_whisper.audio")
    import numpy as np
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    from burst import encode

    path = tmp_path / "input.wav"
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes(bytes(range(256)) * 2500)
    clip, duration = encode(path)
    assert duration == 20
    samples = speech.pcm(clip)
    assert len(samples) == 320000
    assert np.array_equal(samples, audio.decode_audio(io.BytesIO(clip)))
