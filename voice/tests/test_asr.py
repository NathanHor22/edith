"""Offline tests for independent local readers and transcription scoring."""
import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace

import pytest

from edith_voice import VoiceStore, worker
from edith_voice.malaysian import MalaysianTransducer
from edith_voice.rojak import Drafts, RojakWhisper


@pytest.fixture
def bench_scripts(monkeypatch):
    # The badge test suite also imports a standalone module named bench.
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))


def test_mixed_script_scoring_counts_words_and_han_characters(bench_scripts):
    from score import distance, evaluate, units

    assert units("这个Badge boleh? 50.00!") == ["这", "个", "badge", "boleh", "50.00"]
    assert distance(units("-1.5"), units("1.5")) == 1
    assert distance(units("boleh offline 吗"), units("boleh offline")) == 1
    assert distance([], ["extra"]) == 1
    assert evaluate(["你好 Edith!", "Tak boleh", "RM50"],
                    [Drafts("你 好 edit", "你好 Edith"), "", "RM15"]) == {
        "clips": 3, "exact": 0, "empty": 1, "edits": 4, "units": 6, "mixed_error_percent": 66.67}
    with pytest.raises(ValueError):
        evaluate(["Hi", "OK"], ["Hi"])
    with pytest.raises(ValueError):
        evaluate(["..."], ["nothing"])


def test_required_phrase_uses_whole_tokens_and_only_the_displayed_draft(bench_scripts):
    from score import evaluate

    refs = ["Use AI?\tAI", "Fifteen?\tfifteen\t15", "Fifteen?\tfifteen\t15",
            "可不可以?\t不可以", "Free or kena bayar?\tor kena bayar", "Plain"]
    scores = evaluate(refs, ["Paid", "1.5", "15", "可不可以", Drafts("Free?", refs[4]), "plain"])
    assert scores["phrases_checked"] == 5 and scores["missed_clips"] == [0, 1, 4]
    assert scores["units"] == 13
    for bad in ["Use AI?\tprice", "Use AI?\tAI\t", "Use AI?\t!"]:
        with pytest.raises(ValueError, match="clip 0"):
            evaluate([bad], ["AI"])


def test_invalid_phrase_rejected_before_model_load(bench_scripts, monkeypatch, tmp_path, capsys):
    import score

    references = tmp_path / "wrong.tsv"
    references.write_text("Use AI?\tprice", encoding="utf-8")
    (tmp_path / "0.wav").touch()
    monkeypatch.setattr(sys, "argv", ["score", "--references", str(references),
                                      "--clips", str(tmp_path), "--model", "unused"])
    monkeypatch.setattr(score, "load_model", lambda args: pytest.fail("model should stay unloaded"))
    with pytest.raises(SystemExit):
        score.main()
    assert "invalid required phrase at clip 0" in capsys.readouterr().err


def test_score_keeps_first_reading_separate_from_completed_draft(bench_scripts, tmp_path, monkeypatch, capsys):
    import score

    refs = tmp_path / "references.tsv"
    refs.write_text("Private words\twords", encoding="utf-8")
    (tmp_path / "0.wav").touch()
    monkeypatch.setattr(sys, "argv", ["score", "--references", str(refs), "--clips", str(tmp_path),
                                     "--model", "stub", "--progressive"])
    monkeypatch.setitem(sys.modules, "burst", SimpleNamespace(encode=lambda *a, **kw: (b"audio", 1)))

    def model(data, *, preview):
        preview("Private")
        return Drafts("Private words", None)

    monkeypatch.setattr(score, "load_model", lambda args: model)
    score.main()
    first, final = capsys.readouterr().out.splitlines()
    assert "Private" not in first + final
    assert first.startswith("First reading") and "'missed_clips': [0]" in first
    assert final.startswith("Completed draft") and "'missed_clips': []" in final
    assert "'changed_since_preview': 1" in final


def test_glossary_returns_sourced_hints_only_for_one_session(bench_scripts):
    from glossary import Term, retrieve

    edith = Term("expo", "talk", "Edith", "Programme p.1", ("E dith",))
    name = Term("expo", "talk", "林美玲", "Programme p.2", ("林美灵",))
    terms = [edith, name, Term("expo", "talk", "Example", "", ("lost",)),
             Term("other", "talk", "Other", "Private", ("E dith",)),
             Term("expo", "workshop", "Another", "Workshop", ("林美灵",))]
    draft = "这个E dith boleh connect 吗？请问林美灵老师 E dith?"
    assert retrieve(terms, "expo", "talk", draft) == [edith, name]
    assert retrieve(terms, "expo", "missing", draft) == []
    assert retrieve(terms, "expo", "talk", "Edith lost RM50, e dither") == []
    terms.append(Term("expo", "talk", "Different", "Schedule", ("E dith",)))
    assert retrieve(terms, "expo", "talk", draft) == [name]


def test_parallel_decoders_are_independent_and_keep_clip_ownership():
    ready = Event()
    done = Event()

    def primary(audio):
        ready.set()
        return "RM50" if done.wait(3) else "serial"

    def alternate(audio):
        if ready.wait(3):
            done.set()
        return "RM15"

    with closing(RojakWhisper(primary, alternate, parallel_slots=2)) as pair:
        assert pair(b"audio") == Drafts("RM50", "RM15")

    def broken(audio):
        raise ValueError("CPU decoder failed")

    with closing(RojakWhisper(str, broken, parallel_slots=1)) as pair:
        assert pair("original") == Drafts("original", None, missing="alternate")

    with closing(RojakWhisper(str, lambda n: f"second {n}", parallel_slots=2)) as pair:
        with ThreadPoolExecutor(8) as pool:
            assert list(pool.map(pair, range(123))) == [Drafts(str(i), f"second {i}") for i in range(123)]


def test_pool_assignment_and_model_choice(monkeypatch, tmp_path):
    parser = argparse.ArgumentParser()
    worker.model_arguments(parser)
    args = ["--model", str(tmp_path), "--device", "cuda", "--device-index", "2"]
    calls = []
    monkeypatch.setattr(worker, "LocalWhisper",
                        lambda *a, **kw: calls.append(kw) or SimpleNamespace(multilingual=True))
    with closing(worker.load_model(parser.parse_args(args + ["--rojak-model", "second"]))) as pair:
        assert pair.primary is not pair.alternate
    assert [kw["device_index"] for kw in calls] == [2, 2]
    with pytest.raises(SystemExit):
        parser.parse_args(args + ["--rojak-model", "second", "--transducer", "third"])
    with pytest.raises(ValueError, match="CUDA"):
        worker.load_model(parser.parse_args(args + ["--device", "cpu"]))
    with pytest.raises(ValueError, match="CUDA"):
        worker.load_model(parser.parse_args(args + ["--device-index", "-1"]))


def test_transducer_bounds_and_slot_reuse(tmp_path, monkeypatch):
    class Reader:
        failures = 1

        def create_stream(self):
            return SimpleNamespace(accept_waveform=lambda hz, data: seen.append((hz, len(data))),
                                   result=SimpleNamespace(text="这个"))

        def decode_stream(self, stream):
            if self.failures:
                self.failures -= 1
                raise ValueError("bad stream")

    reader = Reader()
    seen = []
    fake = SimpleNamespace(from_transducer=lambda **kw: reader)
    monkeypatch.setitem(sys.modules, "sherpa_onnx", SimpleNamespace(OfflineRecognizer=fake))
    monkeypatch.setitem(sys.modules, "faster_whisper.audio",
                        SimpleNamespace(decode_audio=lambda buf, **kw: buf.read()))
    monkeypatch.setitem(sys.modules, "faster_whisper.vad", SimpleNamespace(
        get_speech_timestamps=lambda samples: [{"start": 5000, "end": 10000}] if samples else []))
    with pytest.raises(ValueError, match="bundle"):
        MalaysianTransducer(tmp_path, 1)
    for name in ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"):
        (tmp_path / name).touch()
    with pytest.raises(ValueError, match="slots|readers"):
        MalaysianTransducer(tmp_path, 9)
    local = MalaysianTransducer(tmp_path, 1)
    assert local(b"") == ""
    with pytest.raises(ValueError, match="20 seconds"):
        local(bytes(320001))
    with pytest.raises(ValueError, match="bad stream"):
        local(bytes(16000))
    assert local.available.qsize() == 1
    assert local(bytes(16000)) == "这个"
    assert seen == [(16000, 11400)] * 2


def test_separate_worker_connections_can_share_all_shards(tmp_path):
    path = tmp_path / "jobs.db"
    start = Barrier(2, timeout=5)
    with closing(VoiceStore(path)) as first, closing(VoiceStore(path)) as second:
        with first.transaction(write=True) as db:
            db.execute("INSERT INTO sessions (id,event,room,opens,deadline,finish,operation) VALUES ('s','event','main',1,61,81,'open')")
            db.executemany("""INSERT INTO questions(session,device,id,digest,audio,received,shard)
                              VALUES ('s',?,'same','digest',?,?,?)""",
                           [(str(i), str(i).encode(), i, i % 5) for i in range(100)])

        def drain(store):
            jobs = []

            def decode(audio):
                if not jobs:
                    start.wait()
                jobs.append(audio)
                return audio.decode()

            while worker.work_one(store, decode):
                pass
            return jobs

        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(drain, (first, second))
        assert a and b and len(set(a + b)) == len(a + b) == 100
        with first.transaction() as db:
            assert db.execute("""SELECT COUNT(*) FROM questions
                                 WHERE state='review' AND attempts=1 AND device=transcript""").fetchone()[0] == 100
