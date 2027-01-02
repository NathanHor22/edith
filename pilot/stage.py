"""One local Q&A room. All mutations run on one asyncio loop. No audio journal."""
import asyncio
from collections import OrderedDict, deque
from io import BytesIO
import re
import secrets
import time
import unicodedata
import wave

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from pilot import questions, wireless

FRAME = 640  # 320 signed samples at 16 kHz
TURN_SECONDS = 60
TURN_FRAMES = TURN_SECONDS * 50
REVIEW_SECONDS = 10  # Mic off. A timed-out board clip still needs explicit Send.


class Playback:
    """PortAudio runs independently of the desktop and transcription worker."""
    def __init__(self, device=None):
        self.device = device
        self.stream = None
        self.frames = deque(maxlen=3)

    def start(self):
        import sounddevice as sd
        self.stream = sd.RawOutputStream(
            samplerate=16000, channels=1, dtype="int16", blocksize=320, latency="low",
            device=self.device, callback=self._play)
        self.stream.start()

    def _play(self, out, count, timing, flags):
        try:
            ts, frame = self.frames.popleft()
        except IndexError:
            frame = b""
        if frame and time.monotonic() - ts <= .09 and len(out) == FRAME:
            out[:] = frame
        else:
            out[:] = bytes(len(out))

    def play(self, frame):
        self.frames.append((time.monotonic(), frame))

    def flush(self):
        self.frames.clear()

    def close(self):
        self.flush()
        if self.stream is not None:
            self.stream.abort()
            self.stream.close()
            self.stream = None


class StageLink:
    """Upgrade the enrolled radio exchange to an ordered, duplex stream."""
    def __init__(self, radio):
        self.radio = radio
        self.writer = None
        self.sent = self.received = 0

    async def connect(self):
        self.radio.check_time()
        self.reader, self.writer = await asyncio.open_connection(self.radio.link.address, questions.PORT)
        challenge = await self.reader.readexactly(16)
        # Fresh independent traffic keys on every physical connection.
        up, down = secrets.token_bytes(32), secrets.token_bytes(32)
        op = f"{self.radio.assignment} STAGE {up.hex()} {down.hex()}".encode()
        def key(label):
            return AESGCM(wireless.derived(self.radio.key, label, self.radio.link.seed))
        nonce = secrets.token_bytes(12)
        packet = nonce + key("voice-in").encrypt(nonce, op.ljust(questions.FRAME, b"\0"), challenge)
        self.writer.write(packet)
        await self.writer.drain()
        if int.from_bytes(await self.reader.readexactly(4), "big") != 21:
            raise ValueError("No stage handshake")
        reply = key("voice-out").decrypt(challenge[:12], await self.reader.readexactly(21), packet)
        if reply != b"READY":
            raise ValueError("Badge not ready")
        self.up, self.down = AESGCM(up), AESGCM(down)
        self.received = self.sent = 0

    def send(self, command):
        body = command.encode("ascii")
        if not 1 <= len(body) <= 192 or self.sent >= 2**32:
            raise ValueError("Invalid command")
        if self.writer.transport.get_write_buffer_size() > 8192:
            self.writer.close()
            return
        head = len(body).to_bytes(2, "big")
        self.writer.write(head + self.down.encrypt(self.sent.to_bytes(12, "big"), body, head))
        self.sent += 1

    async def read(self):
        head = await self.reader.readexactly(2)
        n = int.from_bytes(head, "big")
        if not 0 < n <= FRAME + 5 or self.received >= 2**32:
            raise ValueError("Invalid packet")
        enc = await self.reader.readexactly(n + 16)
        self.radio.check_time()
        msg = self.up.decrypt(self.received.to_bytes(12, "big"), enc, head)
        self.received += 1
        return msg

    def close(self):
        if self.writer:
            self.writer.close()


def transcribe(reader, pcm):
    """No temporary audio files. Reader must be the local model."""
    if len(pcm) > TURN_FRAMES * FRAME:
        raise ValueError("Stage audio exceeds one minute")
    if hasattr(type(reader), "transcribe_pcm"):
        return reader.transcribe_pcm(pcm)
    # The fast batch path accepts short clips only. Use the same local model's
    # full-length decoder for a longer turn, keeping context across windows.
    if len(pcm) > 20 * 50 * FRAME:
        reader = getattr(reader, "transcribe_long", reader)
    with BytesIO() as data:
        with wave.open(data, "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", ""))
            w.writeframes(pcm)
        return reader(data.getvalue())


class Room:
    def __init__(self, output, reader=None, clock=time.monotonic):
        self.output, self.reader, self.clock = output, reader, clock
        self.peers = {}
        self.mode = "closed"
        self.names, self.authors = {}, {}
        self.demo = False
        self.preference = "live"
        self.waiting = OrderedDict()
        self.live = self.called = None
        self.live_frames = 0
        self.open = self.answering = self.held = False
        self.deadline = self.watchdog = 0
        self.revision = 0
        self.wrapping = False
        self.card_version = 0
        self.clips, self.jobs, self.cards = {}, {}, {}
        self.buffered, self.last_request, self.hide_at = {}, {}, {}
        self.post_sequence = {}
        self.retry_wait = set()
        self.worker = asyncio.Lock()
        self.speaker_action = self.conversations = self.discovery = None
        self.positions_dirty = False
        self.next_progress = 0
        self.cooling = None
        self.temperature_check = asyncio.Lock()

    def prompt(self):
        if self.mode == "board":
            return "BOARDONLY"
        return "OPEN" if self.mode == "mixed" else "LIVEONLY"

    def attach(self, user, send):
        if user in self.peers:
            raise ValueError("Already connected")
        self.peers[user] = send
        if self.open and not self.held:
            send(self.prompt())
        elif self.conversations:
            self.conversations.attach(user)

    def detach(self, user):
        self.peers.pop(user, None)
        if self.discovery:
            self.discovery.disconnect(user)
        self.last_request.pop(user, None)
        self.retry_wait.discard(user)
        self.hide_at.pop(user, None)
        if self.conversations:
            self.conversations.disconnect(user)
        self.leave(user)
        self.discard(user)

    def tell(self, user, message):
        if user in self.peers:
            self.peers[user](message)

    def intake(self, hold):
        """Leave the projection visible while the last speaker finishes."""
        hold = hold or self.wrapping
        if self.held == hold or not self.open:
            return
        self.held = hold
        self.hide_at.clear()
        self.revision += 1
        self.called = None
        self.waiting.clear()
        self.retry_wait.clear()
        for user in self.peers:
            if user in self.clips or user in self.jobs or (self.live and self.live[0] == user):
                continue
            self.tell(user, "CLOSE" if hold else self.prompt())

    @property
    def pending_board(self):
        return self.mode == "board" and bool(self.clips or self.jobs)

    def control(self, action, revision):
        # Always accept an emergency stop. Never replay an old Next or Open.
        if action not in ("mute", "close") and self.revision != revision:
            return False
        if action in ("end_board", "wrap_board"):
            if not self.open or self.mode != "board":
                return False
            # Stop new questions first. Keep all admitted clips, including those
            # waiting for Send after the one-minute limit, and their cards.
            if self.pending_board or action == "wrap_board":
                if not self.wrapping:
                    self.wrapping = True
                    if self.held:
                        self.revision += 1
                    else:
                        self.intake(True)
                return True
            action = "close"
        if action in ("choose_board", "choose_live") and not self.open:
            if action == "choose_board" and not (self.reader or self.demo):
                return False
            self.preference = action.removeprefix("choose_")
        elif action in ("open", "open_live", "open_board") and not self.open:
            if action == "open_board" and not (self.reader or self.demo):
                return False
            self.mode = ("board" if action == "open_board" else
                         "mixed" if action == "open" and self.reader else "live")
            if self.mode in ("board", "live"):
                self.preference = self.mode
            if self.conversations:
                self.conversations.interrupt()
            if self.discovery:
                self.discovery.sync(set())
            if self.mode != "board":
                self.output.start()
            self.open = True
            for send in self.peers.values():
                send(self.prompt())
        elif action == "close":
            self.open = self.answering = self.held = self.wrapping = False
            self.live = self.called = None
            self.waiting.clear()
            self.retry_wait.clear()
            self.output.close()
            self.hide_at.clear()
            for user in list(self.peers):
                self.discard(user)
                self.tell(user, "CLOSE")
                if self.conversations:
                    self.conversations.attach(user)
            self.cards.clear()
            self.authors.clear()
            self.mode = "closed"
        elif action == "mute" and self.open and self.mode != "board":
            self.stop()
            self.answering = True
        elif action == "next" and self.open and self.answering and not self.held:
            self.answering = False
            self.advance()
        else:
            return False
        self.revision += 1
        return True

    def stop(self):
        self.output.flush()
        target = self.live or self.called
        if target:
            self.tell(target[0], "CLOSE" if self.held else "STOP")
        self.live = self.called = None
        self.revision += 1

    def grant(self, user, seq):
        self.called = None
        self.live = (user, seq)
        self.live_frames = 0
        now = self.clock()
        self.deadline, self.watchdog = now + TURN_SECONDS, now + 1.2
        self.tell(user, f"GRANT {seq}")
        self.revision += 1

    def advance(self):
        if self.open and self.waiting and not (self.live or self.called or self.answering):
            self.called = self.waiting.popitem(last=False)
            self.deadline = self.clock() + 10
            self.tell(self.called[0], f"CALL {self.called[1]}")
            self.positions_dirty = True
            self.revision += 1

    def leave(self, user):
        if user in self.waiting:
            del self.waiting[user]
            self.positions_dirty = True
        if self.live and user == self.live[0]:
            self.output.flush()
            self.live = None
            if self.held:
                self.tell(user, "CLOSE")
            self.answering = bool(self.live_frames)
            self.revision += 1
            self.advance()
        if self.called and user == self.called[0]:
            self.called = None
            self.advance()

    def tick(self):
        if self.conversations:
            self.conversations.tick()
        now = self.clock()
        for user, at in list(self.hide_at.items()):
            if now >= at:
                self.hide_at.pop(user)
                self.tell(user, "CLOSE")
        if self.live and now >= min(self.deadline, self.watchdog):
            self.stop()
            # A grant that never reached a badge is not an answered question.
            self.answering = bool(self.live_frames)
            self.advance()
        if self.called and now >= self.deadline:
            self.stop()
            self.advance()
        if self.positions_dirty or self.retry_wait:
            for i, (user, seq) in enumerate(self.waiting.items(), 1):
                if self.positions_dirty or user in self.retry_wait:
                    self.tell(user, f"WAIT {seq} {i}")
            self.positions_dirty = False
            self.retry_wait.clear()
        for user, (_, started, _) in list(self.clips.items()):
            if now - started >= TURN_SECONDS + REVIEW_SECONDS + 2:
                self.discard(user)
                self.tell(user, "CLOSE" if self.held else "STOP")
        if self.jobs and now >= self.next_progress:
            self.next_progress = now + 5
            for position, user in enumerate(self.jobs, 1):
                self.tell(user, f"QUEUED {self.post_sequence[user]} {position}")
        for user, (task, limit) in list(self.jobs.items()):
            if now >= limit:
                seq = self.post_sequence[user]
                self.discard(user)
                self.result(user, "FAILED", seq)

    def result(self, user, message, seq):
        self.tell(user, f"{message} {seq}" if self.mode == "board" else message)
        if self.held:
            self.hide_at[user] = self.clock() + 2

    def discard(self, user):
        self.buffered.pop(user, None)
        self.clips.pop(user, None)
        self.post_sequence.pop(user, None)
        self.jobs.pop(user, None)  # Late model results cannot publish.

    async def can_decode(self):
        if self.cooling is None:
            return True
        async with self.temperature_check:
            check, stop = self.cooling
            if time.monotonic() < check.next_check:
                return not stop.is_set()
            try:
                return await asyncio.to_thread(check.ready, stop)
            except RuntimeError:
                return False

    async def publish(self, user):
        task = asyncio.current_task()
        def active():
            job = self.jobs.get(user)
            return self.open and job and job[0] is task and self.clock() < job[1]
        async with self.worker:
            if not active():
                return
            allowed = await self.can_decode()
            if not active():
                return
            if not allowed:
                seq = self.post_sequence[user]
                self.discard(user)
                self.result(user, "FAILED", seq)
                return
            samples = self.buffered.pop(user)
            try:
                text = await asyncio.to_thread(transcribe, self.reader, samples)
                text = " ".join(text.split()).strip()
            except Exception:
                text = ""
            finally:
                samples.clear()
            if not active():
                return
            self.jobs.pop(user)
            seq = self.post_sequence.pop(user)
            if not text:
                self.result(user, "FAILED", seq)
                return
            # Deliberately conservative: do not merge different amounts or negatives.
            key = unicodedata.normalize("NFC", text).casefold().rstrip("?! .")
            if not key:
                self.result(user, "FAILED", seq)
                return
            if not self.post_card(user, text, key):
                self.result(user, "FAILED", seq)
                return
            self.result(user, "POSTED", seq)

    def post_card(self, user, text, key):
        if self.mode != "board":
            card = self.cards.setdefault(key, {"text": text, "count": 0})
            card["count"] += 1
            self.card_version += 1
            return True
        if not self.names.get(user):
            return False
        # Strip a small set of courtesy prefixes only. Preserve negations,
        # amounts, units, punctuation within the question and the original text.
        key = re.sub(r"^(?:(?:could|can) you (?:please )?(?:tell us |explain )|please explain )"
                     r"(?=(?:what|why|how|where|when|which|who)\b)", "", key)
        card = self.cards.setdefault(key, {"text": text, "count": 0, "names": []})
        authors = self.authors.setdefault(key, set())
        if user not in authors:
            authors.add(user)
            card["count"] += 1
            card["names"].append(self.names[user])
            self.card_version += 1
        return True

    def receive(self, user, msg):
        if user not in self.peers or msg == b"PING":
            return
        if self.discovery and len(msg) == 20 and msg.startswith(b"NEAR"):
            self.discovery.receive(user, msg)
            return
        if self.conversations and self.conversations.receive(user, msg):
            return
        if self.speaker_action and (m := re.fullmatch(rb"(BEGIN|FINISH|QA|NEXT) ([0-9]{1,10})", msg)):
            self.speaker_action(user, m[1].decode().lower(), int(m[2]))
            return
        if not self.open:
            return
        now = self.clock()
        if len(msg) == FRAME + 5:
            seq = int.from_bytes(msg[1:5], "big")
            if (msg[:1] == b"L" and self.live == (user, seq)
                    and now < min(self.deadline, self.watchdog) and self.live_frames < TURN_FRAMES):
                self.output.play(msg[5:])
                self.live_frames += 1
                self.watchdog = now + .35
            elif msg[:1] == (b"B" if self.mode == "board" else b"A") and user in self.clips:
                expected, started, buf = self.clips[user]
                if seq == expected and now - started < TURN_SECONDS and len(buf) < TURN_FRAMES * FRAME:
                    buf.extend(msg[5:])
            return
        match = re.fullmatch(rb"(JOIN|TALK|LEAVE|ANON|BOARD|POST|CANCEL) ([0-9]{1,10})", msg)
        if not match:
            raise ValueError("Invalid stage event")
        kind, seq = match[1], int(match[2])
        if self.mode == "board" and kind in (b"JOIN", b"TALK", b"LEAVE", b"ANON"):
            return
        if (self.mode != "board" and kind == b"BOARD") or (self.mode == "live" and kind == b"ANON"):
            return
        if kind == b"BOARD" and not self.names.get(user):
            self.tell(user, "STOP")
            return
        pair = user, seq
        busy = user in self.waiting or any(p and p[0] == user for p in (self.live, self.called))
        if kind in (b"JOIN", b"ANON", b"BOARD"):
            # Single event-loop owner, no await between checking and reserving.
            # The authenticated assignment owns one slot. The request number
            # identifies a retry, never a new place. Coalesce retries per tick.
            if kind == b"JOIN" and self.waiting.get(user) == seq:
                self.retry_wait.add(user)
                return
            if seq <= self.last_request.get(user, 0) or seq >= 2**32:
                return
            self.last_request[user] = seq
            if busy or user in self.clips or user in self.jobs:
                return
        if self.held and kind in (b"JOIN", b"TALK", b"ANON", b"BOARD"):
            self.tell(user, "CLOSE")
            return
        if kind == b"JOIN":
            if not (self.live or self.called or self.answering or self.waiting):
                self.grant(user, seq)
            else:
                self.waiting[user] = seq
                self.tell(user, f"WAIT {seq} {len(self.waiting)}")
        elif kind == b"TALK" and self.called == pair and now < self.deadline:
            self.grant(user, seq)
        elif kind == b"LEAVE" and (pair in (self.live, self.called) or self.waiting.get(user) == seq):
            self.leave(user)
        elif kind in (b"ANON", b"BOARD"):
            if self.reader and len(self.clips) + len(self.jobs) < 500:
                self.clips[user] = (seq, now, bytearray())
            else:
                self.tell(user, "STOP")
        elif kind == b"CANCEL":
            clip = self.clips.get(user)
            if (clip[0] if clip else self.post_sequence.get(user)) != seq:
                return
            self.discard(user)
            if self.held:
                self.tell(user, "CLOSE")
        elif kind == b"POST" and user in self.clips and self.clips[user][0] == seq:
            _, started, buf = self.clips.pop(user)
            if len(buf) < 10 * FRAME or now-started >= TURN_SECONDS + REVIEW_SECONDS + 2:
                self.result(user, "FAILED", seq)
            else:
                self.buffered[user] = buf
                self.post_sequence[user] = seq
                self.jobs[user] = (asyncio.create_task(self.publish(user)), now + 295)
                self.tell(user, f"QUEUED {seq} {len(self.jobs)}")

    def cursor(self):
        # Keep display updates separate from the revision used to guard controls.
        if not self.open:
            return ""
        return f"{self.revision}:{self.card_version}:{len(self.peers)}:{len(self.waiting)}:{len(self.clips)}:{len(self.jobs)}:{int(bool(self.called))}"

    async def wait_for_change(self, after):
        # Bound even a quiet poll so the agenda clock and operator watchdog run.
        # Only the dashboard checks these counts, never individual badges.
        deadline = time.monotonic() + .75
        while after and after == self.cursor() and time.monotonic() < deadline:
            await asyncio.sleep(.025)

    def snapshot(self):
        return dict(open=self.open, held=self.held, wrapping=self.wrapping, cursor=self.cursor(),
                    recording=len(self.clips), processing=len(self.jobs), connected=len(self.peers), waiting=len(self.waiting),
                    state="Live" if self.live else "Your turn" if self.called else
                    "Answering" if self.answering else "Ready" if self.open else "Closed",
                    revision=self.revision, mode=self.mode, preference=self.preference, board_available=bool(self.reader or self.demo),
                    cards=list(self.cards.values()), anonymous=bool(self.reader) and self.mode == "mixed")


async def serve_badge(room, radio):
    """No reconnect can inherit a place, grant or in-flight anonymous clip."""
    link = StageLink(radio)
    user = radio.assignment
    attached = False
    try:
        async with asyncio.timeout(3):
            await link.connect()
        room.attach(user, link.send)
        attached = True

        async def pulse():
            while True:
                link.send("PING")
                await asyncio.sleep(.5)

        beat = asyncio.create_task(pulse())
        try:
            while True:
                async with asyncio.timeout(2.5):
                    room.receive(user, await link.read())
        finally:
            beat.cancel()
            await asyncio.gather(beat, return_exceptions=True)
    finally:
        if attached:
            room.detach(user)
        link.close()
