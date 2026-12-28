from pathlib import Path

import pytest


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    pytest.importorskip("av")
    import burst
    import display
    return burst, display


def test_closing_questions_have_a_quiet_gap(bench):
    burst, _ = bench
    finishes = burst.finish_schedule(100, 24, 30, 8)
    assert finishes == burst.finish_schedule(100, 24, 30, 8)
    assert min(finishes) == 100 and max(finishes[:16]) == 120
    assert finishes[16:] == [130] * 8
    assert burst.finish_schedule(100, 3, 0) == [100] * 3
    for args in [(0, 1, 1, 1), (0, 5, 0, 2), (0, 3, -1, 0)]:
        with pytest.raises(ValueError):
            burst.finish_schedule(*args)


def test_correlate_completion_by_badge_even_when_out_of_order(bench):
    _, display = bench
    assert display.private_waits([1, 2, 3], {"2": 4000, "1": 5000, "0": 6000}) == [5, 3, 1]
    for bad in [{"0": 1000}, {"0": 1000, "2": 3000}, {"0": 1000, "1": 1200}]:
        with pytest.raises(RuntimeError):
            display.private_waits([1, 2], bad)
