import pytest

from pilot import sounds


class Wire:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.writes = []

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def read_until(self, *args):
        return next(self.replies) + b"\r\n"


def test_only_cue_commands_and_status(monkeypatch):
    pauses = []
    monkeypatch.setattr(sounds.time, "sleep", pauses.append)
    wire = Wire(b"I EMPTY", b"I (50) codec", b"I SOUND 1 OK", b"I SOUND 2 OK",
                b"I SOUND 3 OK", b"I EMPTY")
    sounds.play(wire)
    assert wire.writes == [b"I STATUS\n", b"I SOUND 1\n", b"I SOUND 2\n",
                           b"I SOUND 3\n", b"I STATUS\n"]
    assert len(pauses) == 2


@pytest.mark.parametrize("reply", [b"I ACTIVE", b"I LOADING", b"I CHECK", b"I BUSY"])
def test_unavailable_badge_stays_quiet(reply):
    wire = Wire(reply)
    with pytest.raises((ValueError, sounds.BadgeBlocked)):
        sounds.play(wire)
    assert wire.writes == [b"I STATUS\n"]


@pytest.mark.parametrize("reply", [b"I SOUND 1 ERR", b"I SOUND 2 OK", b"I BUSY", b"I ERR"])
def test_stop_on_failure_or_wrong_cue(reply):
    wire = Wire(b"I EMPTY", reply)
    with pytest.raises((ValueError, sounds.BadgeBlocked)):
        sounds.play(wire)
    assert wire.writes == [b"I STATUS\n", b"I SOUND 1\n"]
