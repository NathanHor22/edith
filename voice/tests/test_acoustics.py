import json
import sys
from pathlib import Path

import pytest


@pytest.fixture
def acoustics(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    import acoustics

    return acoustics


def test_mix_separates_relative_acoustics_from_gain_and_clipping(acoustics):
    target = (24000, -24000)
    neighbour = (17000,)
    output, baseline = acoustics.mix(target, [neighbour])
    quiet, gain = acoustics.mix(target, [neighbour], gain_db=-6)
    _, closer = acoustics.mix(target, [neighbour], target_db=6)
    _, placement = acoustics.mix(target, [neighbour], neighbour_db=-6)
    assert output == [32767, -24000] and len(quiet) == len(target)
    assert baseline["clipped_samples"] == 1 and gain["clipped_samples"] == 0
    assert gain["sir_db"] == baseline["sir_db"]
    assert closer["sir_db"] == placement["sir_db"] == pytest.approx(baseline["sir_db"] + 6)


def test_fixture_to_scored_cases_uses_only_synthetic_audio_and_stub(acoustics, tmp_path):
    lines = [
        ("Saya tak boleh bayar RM50?", ["tak boleh", "RM50"]),
        ("Someone mentioned lavender farms", ["lavender farms"]),
        ("I heard about the kiwi tart", ["kiwi tart"]),
        ("Where is the blue lantern?", ["blue lantern"]),
    ]
    entries = []
    for i, (reference, phrases) in enumerate(lines):
        filename = f"source-{i}.wav"
        acoustics.write_wav(tmp_path / filename, [500 + i, -600 - i, 700 + i, -800 - i])
        entries.append({"wav": filename, "reference": reference, "phrases": phrases})
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(entries), encoding="utf-8")
    voices = acoustics.load_voices(manifest)
    output = tmp_path / "mixed"
    cases = acoustics.prepare(output, voices)
    assert [case["speakers"] for case in cases] == [1, *[2] * 4, *[4] * 4]
    assert cases[0]["sir_db"] is None
    assert all(len(acoustics.read_wav(output / case["wav"])) == 4 for case in cases)
    assert acoustics.read_wav(output / cases[0]["wav"]) == voices[0].samples

    def read(filename):
        return {
            "1-baseline.wav": lines[0][0],
            "2-baseline.wav": "Saya boleh bayar RM50 lavender farms",
            "4-baseline.wav": "lavender farms and kiwi tart",
        }.get(filename, "")

    time = iter(i * 0.05 for i in range(2 * len(cases)))
    rows = list(acoustics.evaluate(cases, voices, read, clock=lambda: next(time)))
    assert all(row["recognition_ms"] == 50 for row in rows)
    assert rows[0]["target_edits"] == rows[0]["nearby_voices_detected"] == 0
    assert rows[0]["target_phrases_preserved"] == rows[0]["target_phrases_total"] == 2
    assert rows[1]["nearby_voices_detected"] == rows[1]["target_phrases_preserved"] == 1
    assert rows[2]["empty"]
    assert rows[5]["nearby_voices_detected"] == 2 and rows[5]["target_phrases_preserved"] == 0

    entries[1]["phrases"] = ["RM50"]
    entries[1]["reference"] = "RM50"
    manifest.write_text(json.dumps(entries), encoding="utf-8")
    with pytest.raises(ValueError, match="nearby voice markers"):
        acoustics.load_voices(manifest)
