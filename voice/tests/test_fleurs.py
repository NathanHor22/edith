"""Audio-only tests. No download or live model required."""
from pathlib import Path

import pytest


@pytest.fixture
def corpus(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    import fleurs

    return fleurs


def test_mixed_pairs_preserve_complete_sentences_in_both_directions(corpus):
    # Simulate duration with ranges rather than reading any private recordings.
    samples = {lang: [(range(seconds * corpus.RATE), f"{lang}-{i}")
                      for i, seconds in enumerate([17, 9, 8, 9, 8])]
               for lang in corpus.LANGUAGES}
    pairs = list(corpus.pairs(samples))
    assert len(pairs) == 24
    directions = set()
    for (a, left), (b, right) in pairs:
        assert len(a) + len(b) + corpus.GAP <= corpus.LIMIT
        assert not left.endswith("-0") and not right.endswith("-0")
        directions.add((left.split("-")[0], right.split("-")[0]))
    assert len(directions) == 6 and all(a != b for a, b in directions)
    samples[corpus.LANGUAGES[0]] = []
    with pytest.raises(ValueError, match="insufficient"):
        list(corpus.pairs(samples))


def test_mixture_preserves_the_requested_power_ratio_without_overflow(corpus):
    np = pytest.importorskip("numpy")
    # Orthogonal target and interference make the two components measurable.
    target = np.array([32000, -32000, 32000, -32000], dtype="<i2")
    voice = np.array([30000, 30000, -30000, -30000], dtype="<i2")
    out = corpus.mix(target, [voice, voice, voice])
    assert out.dtype == np.dtype("<i2")
    assert np.max(np.abs(out.astype(float))) <= 32000
    signal, noise = (float(out[0]) - out[1]) / 2, (float(out[0]) + out[1]) / 2
    assert 20 * np.log10(signal / noise) == pytest.approx(12, abs=0.01)
    for x, y in ((target, np.zeros_like(voice)), (np.zeros_like(target), voice)):
        with pytest.raises(ValueError, match="silent"):
            corpus.mix(x, [y])
