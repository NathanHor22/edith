import os
from binascii import crc32
from unittest.mock import Mock

from cryptography.exceptions import InvalidSignature
import pytest

from pilot.name_card import HEIGHT, WIDTH, checked_name, clear, exchange, render, show
from test_pilot import new_event, rig


def test_current_signed_assignment_only(rig):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "card-test", "badge-a")
    key = client.get("/venue/v1/trust-anchor").json()["public_key"]
    token = operator["Authorization"].removeprefix("Bearer ")
    args = ("card-test", badge["assignment_id"], "badge-a", token, key)
    assert checked_name(client, *args, now=lambda: clock[0]) == ("Synthetic Guest", badge["expires_at"])
    with pytest.raises(ValueError):
        checked_name(client, *args, now=lambda: badge["expires_at"])
    with pytest.raises(ValueError):
        checked_name(client, *args[:2], "badge-b", token, key, now=lambda: clock[0])
    with pytest.raises(InvalidSignature):
        checked_name(client, *args[:-1], "00" * 32, now=lambda: clock[0])
    path = f"/venue/v1/events/card-test/assignments/{badge['assignment_id']}"
    changed = client.get(path + "/package", headers=operator).json()
    changed["package"]["card"]["name"] = "Different"
    fake = Mock()
    fake.get.return_value.status_code = 200
    fake.get.return_value.json.return_value = changed
    with pytest.raises(InvalidSignature):
        checked_name(fake, *args, now=lambda: clock[0])
    client.post(path + "/revoke", headers=operator,
                json={"operation_id": "revoke-card", "reason": "lost"}).raise_for_status()
    with pytest.raises(ValueError, match="unavailable"):
        checked_name(client, *args, now=lambda: clock[0])


class Cable:
    def __init__(self):
        self.sent = []
        self.active = False

    def write(self, data):
        self.sent.append(data)
        verb = data.split()[1]
        if verb == b"STATUS":
            self.reply = b"I ACTIVE" if self.active else b"I EMPTY"
        else:
            self.reply = b"I OK " + verb
        if verb in (b"SHOW", b"CLEAR"):
            self.active = verb == b"SHOW"
        return len(data)

    def read_until(self, *args):
        return self.reply + b"\r\n"


def test_frame_order_time_bound_and_reuse():
    port = Cable()
    pixels = bytes(range(WIDTH // 2)) * HEIGHT
    show(port, pixels, 999999, now=lambda: 0)
    assert port.sent[1] == b"I BEGIN 00015180\n"
    for row, frame in enumerate(port.sent[2:2 + HEIGHT]):
        assert len(frame) < 224
        assert frame == f"I ROW {row:02x} {pixels[:WIDTH // 2].hex()}\n".encode()
    checksum = crc32((86400).to_bytes(4, "big") + pixels)
    assert port.sent[-2] == f"I SHOW {checksum:08x}\n".encode()
    with pytest.raises(ValueError):
        show(port, pixels, 9000, now=lambda: 0)
    clear(port)
    with pytest.raises(ValueError):
        show(port, pixels, 10, now=lambda: 0)
    show(port, pixels, 90, now=lambda: 0)
    assert port.sent[-HEIGHT - 3] == b"I BEGIN 00000059\n"


def test_recheck_after_partial_diagnostic():
    port = Mock()
    port.write.side_effect = len
    port.read_until.side_effect = [b"diag up 90s I EMPTY\n", TimeoutError(), b"I EMPTY\n"]
    exchange(port, "I STATUS", b"I EMPTY")
    assert port.write.call_count == 2
    port.read_until.side_effect = [TimeoutError()]
    with pytest.raises(TimeoutError):
        exchange(port, "A WIPE", b"A WIPED")
    assert port.write.call_count == 3


def test_never_echo_usb_diagnostics():
    port = Mock()
    port.write.side_effect = len
    port.read_until.side_effect = [b"unrelated private diagnostics\n", b"I ERR private diagnostics\n"]
    with pytest.raises(ValueError) as failure:
        exchange(port, "I CLEAR", b"I OK CLEAR")
    assert "private" not in str(failure.value)
    port.read_until.side_effect = [b"I (302) edith: display on (serial)\r\n", b"I OK CLEAR\n"]
    exchange(port, "I CLEAR", b"I OK CLEAR")
    port.read_until.side_effect = [b"I BUSY\n"]
    with pytest.raises(ValueError, match="busy"):
        exchange(port, "I CLEAR", b"I OK CLEAR")
    for status, message in [(b"A PANEL", "Quarantine"), (b"A BUSY", "pending"), (b"A LOCKED", "physical")]:
        port.read_until.side_effect = [status + b"\n"]
        with pytest.raises(ValueError, match=message):
            exchange(port, "A WIPE", b"A WIPED")


@pytest.mark.parametrize("unplug", [False, True])
def test_lost_display_confirmation(unplug):
    class Lossy(Cable):
        def write(self, data):
            if data == b"\n":
                if unplug:
                    raise OSError("Disconnected")
                return 1
            return super().write(data)

        def read_until(self, *args):
            if self.reply == b"I OK SHOW":
                raise TimeoutError("No reply")
            return super().read_until(*args)

    port = Lossy()
    with pytest.raises(ValueError, match="unconfirmed" if unplug else "Display cleared"):
        show(port, b"\xff" * (WIDTH * HEIGHT // 2), 99, now=lambda: 0)
    assert port.active == unplug


@pytest.mark.skipif(not os.getenv("EDITH_TEST_FONT"), reason="provide a local Latin TrueType font")
def test_label_pixels_no_silent_truncation():
    font = os.environ["EDITH_TEST_FONT"]
    a = render("Ana", font)
    assert len(a) == WIDTH * HEIGHT // 2 and any(a) and a != render("Mei", font)
    assert render("Ame\u0301lie", font) == render("Amélie", font)
    for invalid in ["", "x\ny", "W" * 100, "x\u0378y"]:
        with pytest.raises(ValueError):
            render(invalid, font)
