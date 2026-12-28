"""Relay one room's Q&A between authenticated Wi-Fi badges and the local voice service."""
import argparse
import asyncio
from collections import deque
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from pilot import wireless

PORT = 39342
FRAME = 192
MAX_WAV = 640044
SESSION = re.compile(r"[A-Za-z0-9_-]{24}")
DETAILS = r" ([A-Za-z0-9_-]{24}) ([0-9a-f]{32}) ([0-9a-f]{64}) ([0-9]{2,6}) ([0-9]{1,7})"
CLIP = re.compile("CLIP" + DETAILS)
PENDING = re.compile("PENDING" + DETAILS)
RETRY = (OSError, asyncio.IncompleteReadError, ValueError, InvalidTag, httpx.HTTPError, WebSocketException)


class LinkExpired(ValueError):
    pass


@dataclass(frozen=True, repr=False)
class Radio:
    link: wireless.Link
    assignment: str
    key: bytes
    assignment_expires: int = 0

    def check_time(self):
        now = time.time()
        if ((self.link.expires and now >= self.link.expires) or
                (self.assignment_expires and now >= self.assignment_expires)):
            raise LinkExpired("Badge link expired")

    async def request(self, operation, size=None):
        # The badge challenges every connection. Neither a captured request
        # nor an old reply can answer a fresh challenge on another connection.
        self.check_time()
        async with asyncio.timeout(11 if size else 3):
            reader, writer = await asyncio.open_connection(self.link.address, PORT)
            try:
                challenge = await reader.readexactly(16)
                self.check_time()
                command = operation() if callable(operation) else operation
                message = (self.assignment + " " + command).encode("ascii")
                if len(message) >= FRAME:
                    raise ValueError("Command too long")
                nonce = secrets.token_bytes(12)
                tx = AESGCM(wireless.derived(self.key, "voice-in", self.link.seed))
                packet = nonce + tx.encrypt(nonce, message.ljust(FRAME, b"\0"), challenge)
                writer.write(packet)
                await writer.drain()
                length = int.from_bytes(await reader.readexactly(4), "big")
                if (size is None and not 16 < length <= 16 + FRAME) or (
                        size is not None and (length != size + 16 or not 46 <= size <= MAX_WAV)):
                    raise ValueError("Invalid response size")
                rx = AESGCM(wireless.derived(self.key, "voice-out", self.link.seed))
                return rx.decrypt(challenge[:12], await reader.readexactly(length), packet)
            finally:
                writer.close()


def offer(window):
    now = time.time()
    if window is None or not window["opens"] <= now < window["deadline"]:
        return "POLL"
    sid = window["id"]
    remaining = int((window["deadline"] - now) * 1000)
    grace = round((window["finish"] - window["deadline"]) * 1000)
    if not SESSION.fullmatch(sid) or not 20000 <= grace <= 120000:
        raise ValueError("Invalid room schedule")
    return f"OPEN {sid} {remaining} {grace}" if remaining > 0 else "POLL"


async def acknowledge(radio, sid, qid, digest, receipt):
    if (receipt.get("session"), receipt.get("id"), receipt.get("sha256")) != (sid, qid, digest):
        raise ValueError("Receipt mismatch")
    if await radio.request(f"ACK {sid} {qid} {digest}") != b"SAVED":
        raise ValueError("Unconfirmed receipt")
    return "saved"


async def recover(http, radio, voice, room, window, match):
    sid, qid, digest, length, remaining = match.groups()
    if not 46 <= int(length) <= MAX_WAV or not 0 < int(remaining) <= 3600000:
        raise ValueError("Invalid recovery metadata")
    result = await http.get(f"/voice/v1/sessions/{sid}/recovery/{qid}", headers=voice)
    record = result.raise_for_status().json()
    if record["receipt"] is not None:
        return await acknowledge(radio, sid, qid, digest, record["receipt"])
    if record["expired"] is True:
        if await radio.request(f"EXPIRE {sid} {qid}") != b"IDLE":
            raise ValueError("Unconfirmed expiry")
        return "expired"
    if record["room"] != room or window is None or window["id"] != sid:
        return "waiting for original room"
    started = window["deadline"] - int(remaining) / 1000
    if not window["opens"] <= started < window["deadline"]:
        raise ValueError("Invalid capture time")

    def resume():
        # Calculate after the new radio challenge. Never start a new window.
        left = int((window["finish"] - time.time()) * 1000)
        return f"RESUME {sid} {qid} {left}" if 0 < left <= 3720000 else "POLL"

    return state(await radio.request(resume))


async def collect(http, radio, voice, window, match, slots):
    sid, qid, digest, length, remaining = match.groups()
    # The local API, including its credential recheck at commit, remains the
    # authority for admission, duplicate receipts and session grace.
    if window is None or sid != window["id"] or not 46 <= int(length) <= MAX_WAV:
        raise ValueError("Clip outside selected room")
    started = window["deadline"] - int(remaining) / 1000
    if not window["opens"] <= started < window["deadline"]:
        raise ValueError("Invalid capture time")
    if slots.locked():
        return "queued"
    async with slots:
        grant = await http.post(f"/voice/v1/sessions/{sid}/permits", headers=voice,
                                json={"question": qid, "started_at": started})
        if grant.status_code == 429:
            return "queued"
        permit = grant.raise_for_status().json()
        receipt = permit.get("receipt")
        if receipt is None:
            if permit["expires"] <= time.time():
                return "queued"
            audio = await radio.request(f"GET {sid} {qid}", int(length))
            if len(audio) != int(length) or hashlib.sha256(audio).hexdigest() != digest:
                raise ValueError("Clip digest mismatch")
            # A slow card read or a stalled radio may outlive the admission
            # slot. Keep the badge's copy and obtain fresh authority on retry.
            if permit["expires"] <= time.time():
                return "queued"
            if audio.startswith(b"OggS"):
                media = "audio/ogg"
            elif audio.startswith(b"RIFF") and audio[8:12] == b"WAVE":
                media = "audio/wav"
            else:
                raise ValueError("Unknown clip format")
            headers = {**voice, "X-Session": sid, "X-Permit": permit["token"],
                       "X-SHA256": digest, "Content-Type": media}
            uploaded = await http.put(f"/voice/v1/questions/{qid}/audio", headers=headers, content=audio)
            receipt = uploaded.raise_for_status().json()
        return await acknowledge(radio, sid, qid, digest, receipt)


def state(reply):
    text = reply.decode("ascii")
    if text in ("IDLE", "SAVED"):
        return text.lower()
    match = re.fullmatch(r"OPEN [A-Za-z0-9_-]{24} ([1-9])", text)
    if match:
        return {"1": "open", "2": "starting", "3": "recording", "4": "too quiet",
                "7": "cancelled", "8": "capture error"}.get(match[1], "waiting")
    if CLIP.fullmatch(text):
        return "queued"
    if PENDING.fullmatch(text) or re.fullmatch("READING" + DETAILS, text):
        return "recovering"
    if re.fullmatch("MISSING" + DETAILS, text):
        return "check original card"
    raise ValueError("Invalid badge status")


class PollBudget:
    """One bridge shares a rolling limit on early checks across the whole room."""

    def __init__(self):
        self.early = deque()

    def delay(self, status):
        if status not in ("recording", "waiting"):
            return 1
        now = time.monotonic()
        while self.early and self.early[0] <= now - 1:
            self.early.popleft()
        if len(self.early) >= 25:
            return 1
        self.early.append(now)
        return 0.5


async def watch_badge(http, radio, voice, event, room, slots, report, *, polls=None):
    address = f"ws://127.0.0.1:{http.base_url.port}/voice/v1/events/{event}/control"
    failures = 0
    while True:
        try:
            # A socket must never claim voice presence for a silent badge.
            reply = await radio.request("POLL")
            state(reply)
            async with connect(address, additional_headers=voice, proxy=None, open_timeout=3,
                               close_timeout=1, compression=None, max_size=65536) as socket:
                while True:
                    snapshot = json.loads(await asyncio.wait_for(socket.recv(), 4))
                    schedule = [s for s in snapshot["sessions"] if s["room"] == room]
                    if len(schedule) > 1:
                        raise ValueError("Ambiguous session")
                    window = schedule[0] if schedule else None
                    # Handle an interrupted question before offering a window.
                    # A cold badge already told us which session to reconcile.
                    if reply is None or (window and window["deadline"] > time.time()
                                         and not reply.startswith((b"PENDING ", b"READING ", b"CLIP "))):
                        reply = await radio.request(lambda: offer(window))
                    status = state(reply)
                    clip = CLIP.fullmatch(reply.decode("ascii"))
                    pending = PENDING.fullmatch(reply.decode("ascii"))
                    if pending:
                        status = await recover(http, radio, voice, room, window, pending)
                    elif clip:
                        status = await collect(http, radio, voice, window, clip, slots)
                    failures = 0
                    report(status)
                    if pending and status == "recovering":
                        # One early check after RESUME. A slow or missing card
                        # returns to the usual cadence. Keep upload permits intact.
                        await asyncio.sleep(0.2)
                        reply = await radio.request("POLL")
                        state(reply)
                        await socket.send('{"type":"heartbeat"}')
                        continue
                    if window and window["deadline"] > time.time():
                        # Publish only after a successful round trip. Delay the
                        # next command, never use a timer as a badge heartbeat.
                        await socket.send('{"type":"heartbeat"}')
                        reply = None
                        await asyncio.sleep(polls.delay(status) if polls else 1)
                        continue
                    await asyncio.sleep(1 if window else 3.5)
                    reply = await radio.request("POLL")
                    state(reply)
                    await socket.send('{"type":"heartbeat"}')
        except LinkExpired:
            report("badge link expired")
            return
        except RETRY as exc:
            report("unavailable")
            # Two 3 s poll timeouts plus two staggered retries still leave
            # a chance to reach a newly joined badge during its 8 s wake.
            # Don't accelerate repeated immediate refusals or API errors.
            failures += 1
            fast = ((failures == 1 and isinstance(exc, (OSError, asyncio.IncompleteReadError)))
                    or (failures == 2 and isinstance(exc, TimeoutError)))
            await asyncio.sleep((250 + secrets.randbelow(501)) / 1000 if fast else 2)


async def targets(http, operator, event, folder, master):
    headers = {"Authorization": "Bearer " + operator}
    root = f"/venue/v1/events/{event}/assignments"
    response = await http.get(root, headers=headers)
    issued = {a["device_id"]: a["assignment_id"] for a in response.raise_for_status().json()["assignments"]
              if a["status"] == "active"}
    result = []
    for path in sorted(folder.glob("edith-*.wifi")):
        _, link, key = wireless.Link.read(path, master)
        assignment = issued.get(link.device)
        if assignment is None:
            continue
        if link.rest or not re.fullmatch("[0-9a-f]{32}", assignment):
            raise ValueError("Use active Wi-Fi and a current assignment")
        provision = await http.post(f"{root}/{assignment}/voice", headers=headers)
        credential = provision.raise_for_status().json()
        if credential["device"] != assignment or credential["event_id"] != event:
            raise ValueError("Mismatched voice credential")
        voice = {"X-Device": assignment, "Authorization": "Bearer " + credential["token"]}
        result.append((Radio(link, assignment, key, credential["expires"]), voice))
    if not result or len({radio.link.address for radio, _ in result}) != len(result):
        raise ValueError("Select distinct active badges")
    return result


async def probe(radio):
    """Check a full-length generated WAV, without arming a session or uploading."""
    if await radio.request("POLL") != b"IDLE":
        raise ValueError("Badge busy")
    started = time.monotonic()
    pattern = await radio.request("PROBE", MAX_WAV)
    elapsed = time.monotonic() - started
    expected = "5ac1fe3b20ad4da34f8c303b8d120300be488abbfe30f51eede65d3a859e963f"
    if hashlib.sha256(pattern).hexdigest() != expected or await radio.request("POLL") != b"IDLE":
        raise ValueError("Unexpected probe or badge state")
    return elapsed


async def run(args):
    master = bytes.fromhex(os.environ["EDITH_VENUE_SECRET"])
    folder = args.state.resolve()
    if (len(master) < 32 or folder.is_relative_to(Path(__file__).resolve().parents[1])
            or not re.fullmatch("[a-z0-9][a-z0-9-]{2,63}", args.event)
            or not re.fullmatch("[A-Za-z0-9_-]{1,90}", args.room)
            or not 1 <= args.pilot_port <= 65535):
        raise ValueError("Invalid room or pilot settings")
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{args.pilot_port}",
                                trust_env=False, follow_redirects=False, timeout=5) as http:
        selected = await targets(http, os.environ["EDITH_OPERATOR_TOKEN"], args.event, folder, master)
        if args.probe:
            for index, (radio, _) in enumerate(selected, 1):
                print(f"Badge {index} generated WAV verified in {await probe(radio):.2f}s", flush=True)
            return
        slots = asyncio.Semaphore(25)
        polls = PollBudget()

        async def watch(index, radio, voice):
            previous = None

            def report(value):
                nonlocal previous
                if previous != value:
                    print("Badge", index, value, flush=True)
                    previous = value
            await watch_badge(http, radio, voice, args.event, args.room, slots, report, polls=polls)

        await asyncio.gather(*(watch(i, *item) for i, item in enumerate(selected, 1)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--room", required=True)
    parser.add_argument("--pilot-port", type=int, default=8781)
    parser.add_argument("--probe", action="store_true", help="Check idle badges with generated data and exit")
    try:
        asyncio.run(run(parser.parse_args()))
    except KeyboardInterrupt:
        pass
    except (*RETRY, KeyError, TypeError):
        parser.exit(1, "Check the local pilot, event credentials, room and active badge profiles.\n")
