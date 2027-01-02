import pytest

from pilot.discharge import download, summarize


class Wire:
    def __init__(self, rows):
        self.lines = iter(rows)

    def write(self, line):
        assert line == b"I CURVE 12AB34CD\n"

    def read_until(self, newline, size):
        return next(self.lines)


def test_reconnect_ends_clock_without_extrapolating_capacity():
    wire = Wire([b"diagnostic\n", b"D 12AB34CD S 5700 200 4110 0\n",
                 b"D 12AB34CD S 65980 5400 4070 0\n", b"D 12AB34CD U 80100 5400 4060 0\n",
                 b"D 12AB34CD ROWS 3\n", b"D 12AB34CD END\n"])
    result = summarize(download(wire, "12AB34CD"))
    assert result["last_sample_ms_mv"] == (65980, 4070)
    assert result["observed_seconds"] == 80.1 and result["screen_seconds"] == 5.4
    assert result["last_off_host_mv"] == 4060 and result["voltage_change_mv"] == -50
    assert result["screen_percent"] == 6.74
    assert result["end"] == "host returned" and not result["gaps"]
    assert result["remaining_mah"] is result["battery_current_ma"] is None


def test_gap_or_power_loss_is_not_a_full_discharge():
    result = summarize([("S", 5400, 0, 4100, 0), ("S", 125500, 0, -1, -1)])
    assert result["end"] == "last saved checkpoint"
    assert result["gaps"] == result["unknown_status"] == 1
    assert result["voltage_change_mv"] is None
    assert summarize([("C", 6050, 300, 4160, 1)])["last_off_host_mv"] is None
    assert result["first_sample_ms_mv"] == result["last_sample_ms_mv"]
    assert summarize([])["checkpoints"] == 0


def test_bad_rows_and_lost_frames_fail_closed():
    for bad in [("S", 6500, 0, 3900, 1), ("T", 999, 100, 4100, 0), ("U", 7000, 7500, 4100, 0)]:
        with pytest.raises(ValueError):
            summarize([bad])
    with pytest.raises(ValueError):
        summarize([("U", 7000, 0, 4100, 0), ("S", 8000, 0, 4100, 0)])
    with pytest.raises(ValueError):
        download(Wire([b"D 12AB34CD ROWS 3\n", b"D 12AB34CD END\n"]), "12AB34CD")
    with pytest.raises(ValueError):
        download(Wire([]), "../etc")
