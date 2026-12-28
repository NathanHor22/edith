import asyncio
from datetime import datetime
from io import StringIO
from types import SimpleNamespace

import pytest

from pilot import agenda


NOW = int(datetime.fromisoformat("2026-12-29T12:00:00+08:00").timestamp())
HEADER = "start,minutes,title,room\n"
SAMPLE = (HEADER + "2026-12-29T10:00+08:00,30,Break,Level 1\n"
          "2026-12-29T11:55+08:00,45,Lunch,Hall A\n"
          "2026-12-29T13:00+08:00,20,Robotics,Hall B\n")


def test_layout_and_offsets():
    assert agenda.schedule(StringIO(SAMPLE), NOW, "123456abcdef") == [
        "PLAN 123456abcdef 0002086100027001155|Lunch|Hall A",
        "PLAN 123456abcdef 0102090000012001300|Robotics|Hall B"]


@pytest.mark.parametrize("bad", ["13:00", "12:15+08:00", "13:05:33+08:00"])
def test_rejects_missing_time_zone_overlap_or_seconds(bad):
    with pytest.raises(ValueError):
        agenda.schedule(StringIO(SAMPLE.replace("13:00+08:00", bad)), NOW, "123456abcdef")


def test_delivery_is_owner_bound_and_checked_per_row(tmp_path, monkeypatch):
    path = tmp_path / "day.csv"
    path.write_text(SAMPLE)
    sent = []
    monkeypatch.setattr(agenda, "time", SimpleNamespace(time=lambda: NOW))

    async def request(row):
        sent.append(row)
        return b"OK" if len(sent) == 1 else b"ERROR"

    book = SimpleNamespace(assignment="a", active=lambda: True)
    radio = SimpleNamespace(assignment="b", request=request)
    with pytest.raises(ValueError):
        asyncio.run(agenda.provision(book, radio, path))
    assert not sent
    radio.assignment = "a"
    with pytest.raises(ValueError):
        asyncio.run(agenda.provision(book, radio, path))
    assert len(sent) == 2
