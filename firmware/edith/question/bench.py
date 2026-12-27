"""Operator-controlled, loopback-only Edith audio bridge."""
import argparse
import base64
import binascii
import hashlib
import json
import math
import os
import re
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MAX_BYTES = 640_044
MAX_LINE = 512
PAGE_BYTES = 6144
SESSION = re.compile(r"[A-Za-z0-9_-]{1,90}\Z")
QUESTION = re.compile(r"[0-9a-f]{32}\Z")
HASH = re.compile(r"[0-9a-f]{64}\Z")
STOP = re.compile(rb"question: stop (pause|plus|limit|quiet) frames (\d{1,4}) below (\d{1,4})\b")
KEYS = re.compile(rb"edith: keys plus (\d+) minus (\d+) down ([01]) ([01]) state (\d+)\b")
LEVELS = re.compile(rb"question: mic ([012]) power (\d{1,10})/(\d{1,10}) voiced (\d{1,4}) of (\d{1,4}) clipped ([01])\b")


class BenchError(Exception):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        raise BenchError(f"Venue redirect refused ({code})")


def loopback_transport(base_url):
    parts = urlsplit(base_url)
    if (parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "::1", "localhost")
            or parts.username is not None or parts.password is not None or parts.query or parts.fragment):
        raise BenchError("Use an HTTP loopback venue URL")
    try:
        port = parts.port
    except ValueError:
        raise BenchError("Invalid loopback venue port") from None
    host = "[::1]" if parts.hostname == "::1" else "127.0.0.1"
    netloc = f"{host}:{port}" if port is not None else host
    base = f"http://{netloc}{parts.path.rstrip('/')}"
    opener = build_opener(ProxyHandler({}), _NoRedirect())

    def send(method, path, headers, body):
        try:
            with opener.open(Request(base + path, data=body, headers=headers, method=method),
                             timeout=10) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, {}
        except (URLError, TimeoutError):
            raise BenchError("Local venue request failed") from None

    return send


def _validate_wav(data):
    import struct
    if not 46 <= len(data) <= MAX_BYTES:
        raise BenchError("Invalid WAV length")
    riff, size, wave, fmt, fmt_size, codec, channels, hz, rate, block, bits, chunk, count = (
        struct.unpack_from("<4sI4s4sIHHIIHH4sI", data)
    )
    if ((riff, wave, fmt, chunk) != (b"RIFF", b"WAVE", b"fmt ", b"data")
            or (fmt_size, codec, channels, hz, rate, block, bits) != (16, 1, 1, 16000, 32000, 2, 16)
            or size != len(data) - 8 or count != len(data) - 44 or count % 2):
        raise BenchError("Expected canonical 16 kHz mono PCM WAV")


class USBLines:
    """Read native USB in blocks so large WAV exports do not stall on byte reads."""

    def __init__(self, port):
        self.port = port
        self.buffer = bytearray()

    def write(self, command):
        if self.port.write(command) != len(command):
            raise BenchError("Incomplete USB command")

    def flush(self):
        self.port.flush()

    def read_until(self, separator, size):
        while True:
            offset = self.buffer.find(separator)
            if offset >= 0 or len(self.buffer) >= size:
                count = size if offset < 0 else min(size, offset + len(separator))
                line = bytes(self.buffer[:count])
                del self.buffer[:count]
                return line
            chunk = self.port.read(max(1, min(self.port.in_waiting, 8192)))
            if not chunk:
                return b""
            self.buffer.extend(chunk)


class BenchBridge:
    def __init__(self, serial, send, device, credential, *, monotonic=time.monotonic,
                 venue_now=time.time, pause=time.sleep):
        if not SESSION.fullmatch(device):
            raise BenchError("Invalid device identifier")
        self.serial = serial
        self.send = send
        self.headers = {"Authorization": f"Bearer {credential}", "X-Device": device}
        self.monotonic = monotonic
        self.venue_now = venue_now
        self.pause = pause
        self._partial = bytearray()
        self.pages = False
        self.page_retries = 0

    def _command(self, command):
        self.serial.write((command + "\n").encode("ascii"))
        self.serial.flush()

    def _lines(self, timeout):
        deadline = self.monotonic() + timeout
        while self.monotonic() < deadline:
            fragment = self.serial.read_until(b"\n", size=MAX_LINE)
            if not fragment:
                continue
            self._partial.extend(fragment)
            if len(self._partial) > MAX_LINE or (len(self._partial) == MAX_LINE and not fragment.endswith(b"\n")):
                self._partial.clear()
                raise BenchError("Oversize USB frame")
            if fragment.endswith(b"\n"):
                line = bytes(self._partial).strip()
                self._partial.clear()
                if line.startswith(b"Q "):
                    try:
                        yield line.decode("ascii").split()
                    except UnicodeDecodeError:
                        raise BenchError("Invalid USB protocol encoding") from None
        raise BenchError("USB protocol timed out")

    def _wait_for(self, response, session, timeout=4):
        for frame in self._lines(timeout):
            if response == "ARMED" and frame == ["Q", "PAGES", session]:
                self.pages = True
            if frame == ["Q", response, session]:
                return
            if frame[:2] == ["Q", "ERROR"]:
                raise BenchError("Badge refused bench command")

    def key_status(self, *, report=None):
        self._command("k")
        line = bytearray()
        until = self.monotonic() + 2
        while self.monotonic() < until:
            part = self.serial.read_until(b"\n", size=MAX_LINE)
            line.extend(part)
            if len(line) > MAX_LINE:
                raise BenchError("Oversize key status")
            if part.endswith(b"\n"):
                match = KEYS.search(line)
                if match:
                    return tuple(map(int, match.groups()))
                stop = STOP.search(line) if report else None
                if stop:
                    reason, frames, below = stop.groups()
                    report(f"Capture ended by {reason.decode('ascii')}. "
                           f"Sampled {int(frames) * 20} ms. Final low-level interval {int(below) * 20} ms.")
                levels = LEVELS.search(line) if report else None
                if levels:
                    channel, left, right, voiced, total, clipped = map(int, levels.groups())
                    if voiced <= total <= 1000 and max(left, right) <= 32768 ** 2:
                        report(f"Selected input {channel or 'none'}. Peak frame RMS "
                               f"{math.isqrt(left)}/{math.isqrt(right)}. "
                               f"Above threshold {voiced * 20} ms. Clipping {'yes' if clipped else 'no'}.")
                line.clear()
        raise BenchError("No badge key status received")

    def wait_for_minus(self, timeout=300):
        """Arm nothing until a fresh MINUS press is released on an idle badge."""
        end = self.monotonic() + timeout
        initial = previous = self.key_status()
        if initial[4] != 0:
            raise BenchError("Badge is already in a question window")
        while self.monotonic() < end:
            self.pause(0.35)
            current = self.key_status()
            if current[4] != 0 or current[0] < previous[0] or current[1] < previous[1]:
                raise BenchError("Badge restarted or left idle during key check")
            if current[1] > initial[1] and current[2:4] == (0, 0) and self.monotonic() < end:
                return
            previous = current
        raise BenchError("No fresh MINUS press, no question window opened")

    def wait_for_clip(self, timeout=60, report=print):
        """Watch the physical state. No USB command can start recording."""
        end = self.monotonic() + timeout
        previous = None
        while self.monotonic() < end:
            state = self.key_status(report=report)[4]
            if state == 5:  # EDITH_QUESTION_WAITING
                return
            if state == 0:
                raise BenchError("Question window closed without a clip")
            if state == 7:
                raise BenchError("Question cancelled on badge")
            if state == 8:
                raise BenchError("Badge reported a capture failure")
            if state not in (1, 2, 3, 4):
                raise BenchError("Unexpected badge state during capture")
            if state != previous and state == 4:
                report("Too quiet. Press PLUS to retry within this window.")
            if state != previous and state == 3:
                report("Recording. Pause after the question or press MINUS to cancel.")
            previous = state
            self.pause(0.2)
        raise BenchError("Timed out waiting for a question")

    def disarm(self, session):
        self._require_session(session)
        self._command(f"Q DISARM {session}")
        self._wait_for("DISARMED", session, timeout=2)

    def open_session(self, event, room, staff_token):
        if not SESSION.fullmatch(event) or not SESSION.fullmatch(room):
            raise BenchError("Invalid event or room identifier")
        status, payload = self.send("POST", f"/v1/events/{event}/sessions",
                                    {"Authorization": f"Bearer {staff_token}",
                                     "Content-Type": "application/json"},
                                    json.dumps({"operation": uuid.uuid4().hex, "room": room}).encode())
        if status != 200:
            raise BenchError(f"Venue session request failed ({status})")
        session = payload.get("id", "")
        opened = payload.get("opens")
        deadline = payload.get("deadline")
        if not SESSION.fullmatch(session) or not isinstance(opened, (int, float)) or not isinstance(deadline, (int, float)):
            raise BenchError("Invalid venue session response")
        return session, opened, deadline

    def arm(self, session):
        self._require_session(session)
        self.pages = False
        armed_at = self.venue_now()
        self._command(f"Q ARM {session}")
        self._wait_for("ARMED", session)
        return armed_at

    @staticmethod
    def _require_session(session):
        if not SESSION.fullmatch(session):
            raise BenchError("Invalid session identifier")

    def _read_page(self, session, offset, probe):
        self._command(f"Q {'PROBE' if probe else 'READ'} {session} {offset}")
        header = None
        page = bytearray()
        kind = "TEST" if probe else "BLOCK"
        for frame in self._lines(2):
            if frame[:2] in (["Q", "ERROR"], ["Q", "ABORT"]):
                raise BenchError("Badge declined the USB block")
            if frame[:2] == ["Q", kind] and len(frame) == 8 and frame[-1] == str(offset):
                _, _, sid, qid, started, size, digest, _ = frame
                if (sid != session or not QUESTION.fullmatch(qid) or not HASH.fullmatch(digest)
                        or not re.fullmatch(r"\d{1,5}", started) or not re.fullmatch(r"\d{1,6}", size)
                        or not 46 <= int(size) <= MAX_BYTES or int(started) >= 60000 or offset >= int(size)):
                    raise BenchError("Invalid block header")
                header = (qid, int(started), digest, int(size))
                page.clear()
            elif header and frame[:2] == ["Q", "DATA"] and len(frame) == 4:
                if frame[2] != str(offset + len(page)):
                    continue  # drain the block before asking for that offset again
                try:
                    raw = base64.b64decode(frame[3], validate=True)
                except binascii.Error:
                    continue
                if len(raw) == min(192, header[3] - offset - len(page)) and len(page) < PAGE_BYTES:
                    page.extend(raw)
            elif frame[:3] == ["Q", "DONE", str(offset)]:
                if (header and len(frame) == 4 and len(page) == min(PAGE_BYTES, header[3] - offset)
                        and frame[3] == f"{binascii.crc32(page):08x}"):
                    return header, page
                raise BenchError("Incomplete or corrupted USB block")

    def _collect_pages(self, session, *, probe=False):
        self._require_session(session)
        meta, data = None, bytearray()
        deadline = self.monotonic() + 30
        self.page_retries = 0
        try:
            while meta is None or len(data) < meta[3]:
                for attempt in range(3):
                    if self.monotonic() >= deadline:
                        raise BenchError("USB block transfer timed out")
                    try:
                        current, page = self._read_page(session, len(data), probe)
                        break
                    except BenchError:
                        if attempt == 2:
                            raise
                        self._partial.clear()
                        self.page_retries += 1
                        self.pause(0.08)
                if meta is not None and meta != current:
                    raise BenchError("USB clip changed during export")
                meta = current
                data.extend(page)
                page[:] = bytes(len(page))
            qid, started, digest, size = meta
            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise BenchError("USB export failed integrity check")
            _validate_wav(data)
            return qid, started, digest, data
        except BaseException:
            data[:] = bytes(len(data))
            raise

    def probe_usb(self):
        """Exercise the same USB path with a generated 20 s WAV while idle."""
        if self.key_status()[4]:
            raise BenchError("USB probe requires an idle badge")
        _, _, _, data = self._collect_pages("probe", probe=True)
        if len(data) != MAX_BYTES or data[44:] != bytes(range(256)) * 2500:
            raise BenchError("Unexpected USB probe content")
        return len(data)

    def _collect(self, session):
        if self.pages:
            return self._collect_pages(session)
        self._command(f"Q EXPORT {session}")
        data = bytearray()
        question = None
        try:
            for frame in self._lines(18):
                match frame:
                    case ["Q", "BEGIN", sid, qid, started, size, digest]:
                        if (question is not None or sid != session or not QUESTION.fullmatch(qid)
                                or not HASH.fullmatch(digest) or not re.fullmatch(r"\d{1,5}", started)
                                or not re.fullmatch(r"\d{1,6}", size)):
                            raise BenchError("Invalid USB export header")
                        total, elapsed = int(size), int(started)
                        if not 46 <= total <= MAX_BYTES or not 0 <= elapsed < 60000:
                            raise BenchError("USB export is outside capture limits")
                        question = qid
                    case ["Q", "DATA", offset, encoded]:
                        if (not question or not re.fullmatch(r"\d{1,6}", offset)
                                or int(offset) != len(data)):
                            raise BenchError("Unexpected USB chunk")
                        try:
                            chunk = base64.b64decode(encoded, validate=True)
                        except binascii.Error:
                            raise BenchError("Corrupt USB audio chunk") from None
                        if not 0 < len(chunk) <= 192 or len(data) + len(chunk) > total:
                            raise BenchError("Invalid USB chunk size")
                        data.extend(chunk)
                    case ["Q", "END", qid]:
                        if (not question or qid != question or len(data) != total
                                or hashlib.sha256(data).hexdigest() != digest):
                            raise BenchError("USB export failed integrity check")
                        _validate_wav(data)
                        return question, elapsed, digest, data
                    case ["Q", "ABORT", _] | ["Q", "ERROR", *_]:
                        raise BenchError("Badge has no exportable clip or the window closed")
        except BaseException:
            data[:] = bytes(len(data))
            raise

    def submit(self, session, *, armed_at=None, venue_open=None, venue_deadline=None):
        self._require_session(session)
        question, elapsed, digest, data = self._collect(session)
        try:
            permit_request = {"question": question}
            if armed_at is not None and venue_open is not None and venue_deadline is not None:
                start = armed_at + elapsed / 1000
                if venue_open <= start < venue_deadline:
                    permit_request["started_at"] = start
            deadline = self.monotonic() + 8
            while True:
                status, permit = self.send("POST", f"/v1/sessions/{session}/permits",
                                           {**self.headers, "Content-Type": "application/json"},
                                           json.dumps(permit_request).encode())
                if status != 429 or self.monotonic() >= deadline:
                    break
                self.pause(1)
            if status != 200:
                raise BenchError(f"Venue permit request failed ({status}); badge has no acknowledgement")
            receipt = permit.get("receipt")
            if receipt is None:
                token = permit.get("token")
                if not isinstance(token, str) or not SESSION.fullmatch(token):
                    raise BenchError("Venue returned no usable permit")
                status, receipt = self.send("PUT", f"/v1/questions/{question}/audio",
                                            {**self.headers, "X-Session": session, "X-Permit": token,
                                             "X-SHA256": digest, "Content-Type": "audio/wav"}, data)
                if status != 200:
                    raise BenchError(f"Venue upload failed ({status}); badge has no acknowledgement")
            if (not isinstance(receipt, dict) or receipt.get("id") != question
                    or receipt.get("session") != session or receipt.get("sha256") != digest):
                raise BenchError("Invalid durable receipt; badge has no acknowledgement")
            self._command(f"Q ACK {session} {question} {digest}")
            try:
                self._wait_for("SAVED", session)
            except BenchError:
                raise BenchError("Venue recorded the question, but badge acknowledgement was unconfirmed") from None
            return receipt
        finally:
            data[:] = bytes(len(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8782")
    parser.add_argument("--port", required=True)
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--device", required=True)
    parser.add_argument("--event")
    parser.add_argument("--room", default="bench")
    parser.add_argument("--resume-session", help="export again from an already armed badge")
    parser.add_argument("--wait-for-minus", action="store_true",
                        help="wait up to five minutes for MINUS before opening a new venue session")
    parser.add_argument("--consent-test-recording", required=True, action="store_true")
    args = parser.parse_args()
    if bool(args.event) == bool(args.resume_session):
        parser.error("Specify --event or --resume-session")
    if args.wait_for_minus and args.resume_session:
        parser.error("--wait-for-minus needs a new session")
    try:
        from serial import Serial, SerialException
    except ImportError:
        parser.exit(2, "Install pyserial in the operator environment.\n")
    try:
        send = loopback_transport(args.url)
        credential = os.environ["EDITH_VOICE_DEVICE_TOKEN"]
        with Serial(port=None, baudrate=args.baud, timeout=0.25, write_timeout=2) as usb:
            usb.dtr = False
            usb.rts = False
            usb.port = args.port
            usb.open()
            bridge = BenchBridge(USBLines(usb), send, args.device, credential)
            if args.resume_session:
                receipt = bridge.submit(args.resume_session)
            else:
                if args.wait_for_minus:
                    usb.reset_input_buffer()
                    print("Mic off. Tap and release MINUS to open Q&A.", flush=True)
                    bridge.wait_for_minus()
                sid, opened, deadline = bridge.open_session(args.event, args.room,
                                                           os.environ["EDITH_VOICE_STAFF_TOKEN"])
                armed = bridge.arm(sid)
                print(f"Armed {sid}. Ask only the consenting wearer to press physical +.")
                input("Press Enter when the badge shows QUESTION READY. ")
                receipt = bridge.submit(sid, armed_at=armed, venue_open=opened, venue_deadline=deadline)
            print(f"Venue receipt {receipt['id']} confirmed on badge.")
    except KeyError as exc:
        parser.exit(2, f"Missing required environment setting {exc.args[0]}\n")
    except (BenchError, SerialException, EOFError, KeyboardInterrupt) as exc:
        parser.exit(1, f"{exc or 'Bench interrupted; badge will expire the clip'}\n")


if __name__ == "__main__":
    main()
