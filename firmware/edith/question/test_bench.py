import base64
import hashlib
import io
import wave
from collections import deque

import pytest
from fastapi.testclient import TestClient

from bench import BenchBridge, BenchError, loopback_transport
from check_voice import USBLines, run_trial
from edith_voice import VoiceStore, create_app


def wav():
    output = io.BytesIO()
    with wave.open(output, "wb") as clip:
        clip.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        clip.writeframes(b"\x01\x00" * 1600)
    return output.getvalue()


class FakeSerial:
    question_id = "ab" * 16

    def __init__(self, data, *, corrupt=False):
        self.frames = deque()
        self.commands = []
        self.data = data
        self.corrupt = corrupt
        self.recorded = False
        self.saved = False
        self.digest = hashlib.sha256(data).hexdigest()

    def simulate_consented_question(self):
        assert any(command.startswith("Q ARM ") for command in self.commands)
        assert not self.saved
        self.recorded = True

    def _line(self, text):
        data = (text + "\n").encode("ascii")
        self.frames.extend((data[:3], data[3:]))

    def write(self, data):
        command = data.decode("ascii").strip()
        self.commands.append(command)
        _, verb, session, *args = command.split()
        if verb == "ARM":
            self._line(f"Q ARMED {session}")
        elif verb == "EXPORT" and self.recorded and not self.saved:
            self._line(f"Q BEGIN {session} {self.question_id} 5000 {len(self.data)} {self.digest}")
            for offset in range(0, len(self.data), 192):
                chunk = self.data[offset:offset + 192]
                if self.corrupt and offset == 0:
                    chunk = bytes(len(chunk))
                self._line(f"Q DATA {offset} {base64.b64encode(chunk).decode('ascii')}")
            self._line(f"Q END {self.question_id}")
        elif verb == "ACK":
            assert args == [self.question_id, self.digest]
            self.saved = True
            self._line(f"Q SAVED {session}")
        else:
            self._line(f"Q ERROR state {session}")

    def flush(self):
        pass

    def read_until(self, expected, size):
        assert expected == b"\n" and size == 512
        return self.frames.popleft() if self.frames else b""


@pytest.fixture
def venue(tmp_path):
    staff = "synthetic-staff-credential-long"
    device = "synthetic-device-credential-long"
    store = VoiceStore(tmp_path / "bench.db", clock=lambda: 1000)
    store.register_device("synthetic", "badge", device, 2000)
    with TestClient(create_app(store, staff_token=staff)) as client:
        def send(method, path, headers, body):
            result = client.request(method, path, headers=headers, content=bytes(body))
            return result.status_code, result.json()

        yield staff, device, send, client
    store.close()


def test_badge_clip_and_receipt_flow(venue):
    staff, device, send, client = venue
    serial = FakeSerial(wav())
    bridge = BenchBridge(serial, send, "badge", device, venue_now=lambda: 1000)
    session, opened, deadline = bridge.open_session("synthetic", "bench", staff)
    armed = bridge.arm(session)
    assert not serial.recorded
    with pytest.raises(BenchError, match="no exportable clip"):
        bridge.submit(session)
    assert not serial.saved

    serial.simulate_consented_question()
    receipt = bridge.submit(session, armed_at=armed, venue_open=opened, venue_deadline=deadline)
    assert serial.saved
    assert receipt["id"] == serial.question_id
    assert receipt["sha256"] == serial.digest
    moderation = client.get("/v1/events/synthetic/moderation", headers={"Authorization": f"Bearer {staff}"})
    assert len(moderation.json()) == 1


def test_corrupt_export_cannot_be_acked(venue):
    staff, device, send, _ = venue
    serial = FakeSerial(wav(), corrupt=True)
    bridge = BenchBridge(serial, send, "badge", device)
    session, _, _ = bridge.open_session("synthetic", "bench", staff)
    bridge.arm(session)
    serial.simulate_consented_question()
    with pytest.raises(BenchError, match="integrity check"):
        bridge.submit(session)
    assert not any(command.startswith("Q ACK") for command in serial.commands)


def test_wrong_durable_receipt_cannot_clear_badge(venue):
    staff, device, send, _ = venue
    serial = FakeSerial(wav())

    def corrupt_receipt(method, path, headers, body):
        status, result = send(method, path, headers, body)
        if method == "PUT":
            result["sha256"] = "00" * 32
        return status, result

    bridge = BenchBridge(serial, corrupt_receipt, "badge", device)
    session, _, _ = bridge.open_session("synthetic", "bench", staff)
    bridge.arm(session)
    serial.simulate_consented_question()
    with pytest.raises(BenchError, match="Invalid durable receipt"):
        bridge.submit(session)
    assert not serial.saved
    assert BenchBridge(serial, send, "badge", device).submit(session)["sha256"] == serial.digest
    assert serial.saved


@pytest.mark.parametrize("url", ["https://localhost", "http://8.8.8.8", "http://localhost@8.8.8.8",
                                 "http://localhost.evil.test", "http://127.0.0.1?next=remote"])
def test_remote_destinations_rejected(url):
    with pytest.raises(BenchError, match="loopback"):
        loopback_transport(url)


class KeySerial(FakeSerial):
    def __init__(self, states):
        super().__init__(b"")
        self.states = iter(states)

    def write(self, data):
        assert data == b"k\n"
        self.commands.append("k")
        plus, minus, down, state = next(self.states)
        self._line("other firmware diagnostic")
        self._line(f"I (40) edith: keys plus {plus} minus {minus} down 0 {down} state {state}")


def test_wait_requires_new_press_and_release():
    keys = KeySerial([(1, 7, 1, 0), (1, 7, 0, 0), (2, 7, 0, 0), (2, 8, 1, 0), (2, 8, 0, 0)])
    BenchBridge(keys, None, "badge", "example", pause=lambda _: None).wait_for_minus()
    assert keys.commands == ["k"] * 5


@pytest.mark.parametrize("next_state", [(0, 0, 0, 0), (1, 4, 0, 1)])
def test_key_wait_refuses_reset_or_competing_session(next_state):
    keys = KeySerial([(1, 3, 0, 0), next_state])
    with pytest.raises(BenchError, match="restarted or left idle"):
        BenchBridge(keys, None, "badge", "example", pause=lambda _: None).wait_for_minus()


def test_key_wait_expires_without_arming():
    keys = KeySerial([(1, 3, 0, 0)])
    with pytest.raises(BenchError, match="No fresh MINUS"):
        BenchBridge(keys, None, "badge", "example").wait_for_minus(timeout=0)
    assert keys.commands == ["k"]


class TrialSerial(FakeSerial):
    def __init__(self, states):
        super().__init__(wav())
        self.states = iter(states)

    def write(self, data):
        if data == b"k\n":
            minus, state = next(self.states)
            if state == 5:
                self.simulate_consented_question()
            self._line(f"I (41) edith: keys plus 0 minus {minus} down 0 0 state {state}")
        elif data.startswith(b"Q DISARM "):
            self.commands.append(data.decode().strip())
            self._line("Q DISARMED " + self.commands[-1].split()[-1])
        else:
            super().write(data)


@pytest.mark.parametrize("show", [True, False])
def test_local_trial_requires_opt_in_for_visible_text(show):
    output = []
    keys = TrialSerial([(0, 0), (0, 0), (1, 0), (1, 1), (1, 4), (1, 3), (1, 5)])
    phrase = "How long is the next session?"
    clips = []
    def primary(audio):
        clips.append(audio)
        return phrase

    def comparison(audio):
        clips.append(audio)
        return "A different result"

    run_trial(keys, primary, compare=comparison, show_transcript=show, report=output.append, pause=lambda _: None)
    assert clips == [keys.data, keys.data]
    assert sum("A different result" in line for line in output) == int(show)
    assert sum("Q EXPORT" in cmd for cmd in keys.commands) == 1
    assert keys.saved
    assert keys.commands[-1].startswith("Q DISARM ")
    assert any("Too quiet" in line for line in output)
    assert sum(phrase in line for line in output) == int(show)


@pytest.mark.parametrize("state", [0, 7, 8, 9])
def test_local_trial_will_not_export_on_abort(state):
    keys = TrialSerial([(2, 0), (2, 0), (3, 0), (3, 3), (3, state)])
    with pytest.raises(BenchError):
        run_trial(keys, lambda _: pytest.fail("unexpected transcription"), pause=lambda _: None)
    assert [command.split()[1] for command in keys.commands] == ["ARM", "DISARM"]


def test_local_trial_does_not_invent_an_empty_transcript():
    keys = TrialSerial([(0, 0), (0, 0), (1, 0), (1, 5)])
    with pytest.raises(BenchError, match="no words"):
        run_trial(keys, lambda _: " ", show_transcript=True, pause=lambda _: None)


def test_native_usb_combined_frames_and_partial_timeout():
    class Port:
        in_waiting = 1024
        chunks = iter([b"first\nsec", b"", b"ond\nthird\n"])

        def read(self, size):
            return next(self.chunks)

    usb = USBLines(Port())
    assert usb.read_until(b"\n", 20) == b"first\n"
    assert usb.read_until(b"\n", 20) == b""
    assert usb.read_until(b"\n", 20) == b"second\n"
    assert usb.read_until(b"\n", 20) == b"third\n"
