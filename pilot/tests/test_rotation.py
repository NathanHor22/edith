import pytest

from pilot import rotation


@pytest.mark.parametrize(("angle", "x", "y"), [(0, 0, 700), (90, -700, 0), (180, 0, -700), (270, 700, 0)])
def test_only_visible_matching_frames_count(angle, x, y):
    assert rotation.visible_angle((1, x, y, -700, angle, angle, 1, 0)) == angle
    for x, y, z, drawn, lit in [
        (x, y, -700, angle, 0), (x, y, -700, -1, 1),
        (x, y, -700, (angle+90) % 360, 1), (0, 0, -1000, angle, 1),
        (700, 700, 0, angle, 1), (-x, -y, -700, angle, 1), (x, y, 700, angle, 1),
    ]:
        assert rotation.visible_angle((1, x, y, z, angle, drawn, lit, 0)) is None


def test_monitor_requires_holds_without_recording(monkeypatch):
    now = [0.0]
    writes = []

    class Wire:
        def write(self, data):
            writes.append(data)

    def status(wire):
        i = min(int(now[0] / 1.2), 3)
        x, y = [(0, 950), (-950, 0), (0, -950), (950, 0)][i]
        return 1, x, y, 0, i * 90, i * 90, 1, 0

    monkeypatch.setattr(rotation.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(rotation.time, "sleep", lambda dt: now.__setitem__(0, now[0]+dt))
    monkeypatch.setattr(rotation, "exchange", lambda *a: None)
    monkeypatch.setattr(rotation, "read_status", status)
    assert rotation.monitor(Wire(), 5) == rotation.ANGLES
    assert writes and set(writes) == {b"w\n"}
    with pytest.raises(ValueError, match="sensor"):
        rotation.visible_angle((0, 0, -950, 0, 0, 0, 1, 0))
