"""Exercise the stage audio path without downloading a model or using a device."""
import asyncio
import io
from types import SimpleNamespace

import pytest

from pilot.stage import FRAME, Room, transcribe


def test_pcm_equals_wav_reader_and_owns_samples():
    np = pytest.importorskip("numpy")
    decode = pytest.importorskip("faster_whisper.audio").decode_audio
    from edith_voice.speech import badge_samples
    pcm = bytearray(np.arange(-32768, 32768, dtype="<i2").tobytes())
    original = transcribe(lambda wav: decode(io.BytesIO(wav)), pcm)
    actual = badge_samples(pcm)
    pcm.clear()
    assert actual.dtype == np.float32
    np.testing.assert_array_equal(original, actual)
    for bad in (b"", b"x", bytes(60 * 32000 + 2)):
        with pytest.raises(ValueError):
            badge_samples(bad)


def test_stage_silence_and_long_tail():
    pytest.importorskip("faster_whisper")
    from edith_voice.batching import BatchedWhisper
    reader = BatchedWhisper.__new__(BatchedWhisper)
    reader.local = SimpleNamespace(transcribe_samples=lambda samples: (len(samples), samples[-1]))
    assert transcribe(reader, bytes(32000)) == ""
    full = bytes(60 * 32000 - 2) + b"\x00\x40"
    assert transcribe(reader, full) == (960000, .5)
    with pytest.raises(ValueError):
        transcribe(reader, full + b"\0\0")


def test_short_clips_keep_their_own_audio_on_fallback(monkeypatch):
    vad = pytest.importorskip("faster_whisper.vad")
    from edith_voice.batching import BatchedWhisper
    monkeypatch.setattr(vad, "get_speech_timestamps", lambda samples: [{"start": 0, "end": len(samples)}])
    reader = BatchedWhisper.__new__(BatchedWhisper)
    model = SimpleNamespace(feature_extractor=lambda samples: samples[None, :])
    reader.local = SimpleNamespace(model=model, transcribe_samples=lambda samples: str(samples[0]))
    reader.decoder = SimpleNamespace(submit_whisper=lambda features: None)
    assert transcribe(reader, b"\0\x40" * 16000) == "0.5"
    assert transcribe(reader, b"\0\xc0" * 16000) == "-0.5"


def test_benchmark_checks_assignments_and_clears_room():
    pytest.importorskip("numpy")
    from pilot.bench import small_room
    room = Room(small_room.crowd.SilentOutput(), reader=lambda wav: "Morning class?" if wav[-1] == 1 else "Evening class?")
    fixtures = [(phrase, phrase, "test", bytes([i]) * FRAME * 10)
                for i, phrase in enumerate(["Morning class", "Evening class"], 1)]
    stats = asyncio.run(small_room.trial(room, fixtures, 2, 0))
    assert stats["posted"] == stats["exact"] == stats["both_cues"] == 2
    assert not stats["differences"]
    assert not room.open and not room.jobs and not room.cards and not room.peers


def test_overlap_pair_changes_only_the_five_soft_foreground_voices(monkeypatch):
    np = pytest.importorskip("numpy")
    from pilot.bench import small_room

    def bank(keys):
        t = np.arange(16000, dtype=float)
        return {key: np.sin(t * (.11 if key[2] == small_room.crowd.NEIGHBOUR else .04))
                for key in keys}

    monkeypatch.setattr(small_room.crowd, "synthesise", bank)
    original = small_room.generate(overlap=True)
    closer = small_room.generate(overlap=True, closer=True)
    assert len(closer) == len(original) == 50
    changed = []
    for first, second in zip(original, closer):
        assert first[:3] == second[:3]
        if first[3] != second[3]:
            changed.append(first[2])
    assert changed == ["soft_overlap"] * 5
