"""Small, deterministic checks of the rehearsal instruments. No device or model."""
import pytest

np = pytest.importorskip("numpy")
from pilot.bench import crowd


def test_seeded_mixed_load_has_bursts_and_late_arrivals():
    taps = crowd.arrivals(7301)
    assert taps == crowd.arrivals(7301)
    assert len(taps) == 500
    assert max(taps) > 120
    assert sum(3 <= tap < 5 for tap in taps) > 40
    assert min(taps) == 0


def test_signal_limit_and_matched_levels():
    v, other = crowd.VOICES[:2]
    samples = np.sin(np.arange(16000)*.05)
    profile = crowd.Profile("overlap", db=-40, interference=-3)
    bank = {(v, 0, "test"): samples, (other, 0, crowd.NEIGHBOUR): np.cos(np.arange(16000)*.05)}

    def render(db):
        audio, _, _ = crowd.render(v, "test", profile, bank, np.random.default_rng(1), db)
        return np.frombuffer(audio, "<i2").astype(float)/32767

    delta = render(15) - render(0)
    # Same neighbour and background even during the lead-in. Only the wearer changes.
    assert not delta[:2400].any()
    expected = crowd.level(samples, -25) - crowd.level(samples, -40)
    assert np.max(np.abs(delta[2400:18400]-expected)) < 2/32767
    bank[v, 0, "test"] = np.tile(samples, 21)
    audio, seconds, _ = crowd.render(v, "test", profile, bank, np.random.default_rng(4))
    assert seconds > 20 and len(audio) == 1000 * crowd.FRAME


def test_failed_or_wrong_person_does_not_score_as_success():
    ref = dict(reference="Are tickets free?", cues="tickets free", truncated=False, post=0, done=40)
    result = crowd.score([
        dict(ref, result="POSTED", transcript="Are tickets free!"),
        dict(ref, result="FAILED", transcript="Are tickets free?"),
        dict(ref, result="POSTED", transcript="My purple umbrella.", done=61),
    ])
    assert result["count"] == 3 and result["posted"] == 2
    assert result["exact"] == result["both_cues"] == result["neighbour_terms"] == 1
    assert result["within_60s"] == 1 and result["p95_s"] == 61
    assert result["wer"] == round(6/9, 4)
