"""No actual GPU needed. Advance time only by explicit waits."""
from pathlib import Path

import pytest

from edith_voice.cooling import Cooling


class Stop:
    def __init__(self):
        self.now = 0.
        self.stopped = False
        self.cancel = False

    def wait(self, delay):
        self.now += delay
        self.stopped = self.cancel
        return self.stopped

    def is_set(self):
        return self.stopped


@pytest.fixture(autouse=True)
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))


def paced(stop, *readings):
    from pacing import PacedCooling

    readings = iter(readings)
    return PacedCooling(Cooling(0, 78, 68, clock=lambda: stop.now, read=lambda _: next(readings)))


def test_forecast_slows_rising_gpu_but_never_blocks_first_or_stale_idle():
    stop = Stop()
    gate = paced(stop, 70, 74, 74)
    assert gate.ready(stop) and gate.ready(stop) and stop.now == 0
    stop.now = 1
    assert gate.ready(stop) and stop.now == 1
    assert gate.ready(stop) and stop.now == pytest.approx(1.08)
    assert gate.delays == 1 and gate.delayed_seconds == pytest.approx(.08)
    stop.now = 7
    assert gate.ready(stop) and gate.ready(stop) and stop.now == 7


def test_pacing_cannot_skip_temperature_check_or_resume_early():
    stop = Stop()
    gate = paced(stop, 77, 78, 70, 68)
    assert gate.ready(stop)
    stop.now = .99
    assert gate.ready(stop)
    assert gate.ready(stop)
    assert stop.now == pytest.approx(3.11)
    assert gate.pauses == 1 and gate.wait_seconds == pytest.approx(2)
    assert gate.ready(stop) and stop.now == pytest.approx(3.11)


def test_stop_during_soft_or_hard_wait():
    for reading in (77, 79):
        stop = Stop()
        gate = paced(stop, reading)
        if reading == 77:
            assert gate.ready(stop)
        stop.cancel = True
        assert not gate.ready(stop)
        assert not gate.ready(stop)


def test_no_claim_after_sensor_error():
    stop = Stop()
    gate = paced(stop, 72)
    assert gate.ready(stop)
    stop.now = 1
    with pytest.raises(StopIteration):
        gate.ready(stop)


def test_trial_cannot_bypass_guard_or_monitor_another_gpu():
    import argparse
    from types import SimpleNamespace
    from pacing import PacedCooling, paced_guard

    args = SimpleNamespace(device_index=0, trial_large_engine="stable", simultaneous=True)
    parser = argparse.ArgumentParser()
    for guard in (None, Cooling(1, 78, 68)):
        with pytest.raises(SystemExit):
            paced_guard(parser, args, guard)
    guard = Cooling(0, 78, 68)
    assert isinstance(paced_guard(parser, args, guard), PacedCooling)
    args.simultaneous = False
    with pytest.raises(SystemExit):
        paced_guard(parser, args, guard)


def test_500_paced_claims_with_adaptive_batches_and_repeated_cooling():
    """Simulated sensor and decoder. Real scheduler threads, no time score."""
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from itertools import cycle
    from time import monotonic

    from adaptive import AdaptiveDecoder
    from pacing import PacedCooling

    stop = Stop()
    readings = cycle([71, 74, 75, 77, 78, 72, 68])
    guard = Cooling(0, 78, 68, clock=lambda: stop.now, read=lambda _: next(readings))
    gate = PacedCooling(guard)
    results, pending = [], deque()
    with closing(AdaptiveDecoder(lambda rows: rows, 8, wait=.002)) as decoder, ThreadPoolExecutor(24) as pool:
        for i in range(500):
            if len(pending) >= 24:
                results.append(pending.popleft().result(timeout=3))
            stop.now += .02
            assert gate.ready(stop)
            pending.append(pool.submit(decoder, (monotonic(), 10 + i * 47 % 780, i)))
        results.extend(job.result(timeout=3) for job in pending)
    assert results == list(range(500))
    assert gate.pauses >= 2 and gate.delays > 0
