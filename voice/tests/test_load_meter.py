"""Synthetic power and CPU counter readings. Requires no NVIDIA hardware."""
import io
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def meter(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    import load_meter

    return load_meter


def test_irregular_intervals_weight_load_and_energy(meter):
    # Time, total CPU ticks including idle, idle ticks, GPU utilization, card watts.
    samples = [(0, 100, 10, 0, 40), (1, 200, 90, 30, 80), (3, 400, 90, 90, 160)]
    seconds, averages, peaks, wh = meter.summarize(samples)
    assert seconds == 3
    assert averages == pytest.approx((100 * 220 / 300, 70, 100))
    assert peaks == [100, 90, 160]
    assert wh == pytest.approx(300 / 3600)


@pytest.mark.parametrize("end", [None, (0, 200, 50), (5, 200, 50), (1, 100, 50), (1, 200, 120)])
def test_bad_or_missing_samples_are_not_zero_load(meter, end):
    samples = [(0, 100, 10, 0, 0)]
    if end:
        samples.append((*end, 0, 0))
    with pytest.raises(ValueError):
        meter.summarize(samples)


def test_broken_meter_stops_only_its_own_process(meter, monkeypatch):
    class Process:
        stdout = io.StringIO("30, [N/A], 71\n")
        stopped = False

        def poll(self):
            return None

        def terminate(self):
            self.stopped = True

        def wait(self):
            assert self.stopped

    proc = Process()
    monkeypatch.setattr(meter, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(meter, "subprocess", SimpleNamespace(
        Popen=lambda *a, **kw: nullcontext(proc), PIPE=-1))
    with pytest.raises(RuntimeError, match="incomplete"):
        with meter.measure(0):
            pass
    assert proc.stopped
