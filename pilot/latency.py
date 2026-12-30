"""One disposable wireless Q&A rehearsal. Never approve a question or log its words."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import secrets
import tempfile
from threading import Event
import time

import httpx
import uvicorn

from edith_venue.config import Settings
from edith_voice.api import validate_wav
from edith_voice.opus import validate_opus
from edith_voice.worker import load_model, model_arguments, work_one
from pilot import kube32, questions, trial, wireless
from pilot.badge import Desk
from pilot.enroll import connected_id
from pilot.launcher import create_app
from pilot.link import LOCAL, listener
from pilot.name_card import exchange, usb
from pilot.replay import sample


# Observe the actual page in a headless browser, independent of the Python
# test thread. Detect even a transient unapproved row on the projector.
OBSERVE = """
selector => {
    window.firstDraft = null;
    const watch = () => {
        const el = document.querySelector(selector);
        if (el && (el.value || el.textContent || "").trim() && el.getClientRects().length) {
            window.firstDraft ??= Date.now() / 1000;
        }
    };
    new MutationObserver(watch).observe(document.getElementById("display"), {childList:true, subtree:true});
    watch();
}
"""


@dataclass
class Timing:
    closed: float = 0
    prepared_ms: int | None = None
    announced: float = 0
    fetched: float = 0
    decoded_from: float = 0
    decoded_to: float = 0
    saved: float = 0
    missing: str | None = None

    def diagnostic(self, line, now):
        # Only a usable capture ends the timer's wait. Ignore quiet retries,
        # key presses and unrelated serial messages. Never store the raw log.
        if re.search(rb"question: capture ESP_OK, \d+ bytes, weak 0, clipping [01]", line):
            self.closed = now
            self.prepared_ms = None
        match = re.search(rb"post-mic ms encode (\d+) digest (\d+) card (\d+) commit (\d+)", line)
        if match and self.closed:
            self.prepared_ms = sum(map(int, match.groups()))

    def report(self, received, speaker, moderator):
        if not (speaker and moderator and 0 < self.closed <= self.announced <= self.fetched <= received <=
                self.decoded_from <= self.decoded_to <= min(speaker, moderator)
                and received <= self.saved):
            raise ValueError("Missing or inconsistent timing evidence")

        def ms(a, b):
            return round((b - a) * 1000)

        return {
            "badge_prepare": self.prepared_ms,
            "to_clip": ms(self.closed, self.announced),
            "fetch": ms(self.announced, self.fetched),
            "to_receipt": ms(self.closed, received),
            "worker_wait": ms(received, self.decoded_from),
            "decode": ms(self.decoded_from, self.decoded_to),
            "speaker_render": ms(self.decoded_to, speaker),
            "to_speaker": ms(self.closed, speaker),
            "to_moderator": ms(self.closed, moderator),
            "to_saved": ms(self.closed, self.saved),
        }


def observe_usb(wire, timing, stop):
    wire.timeout = 0.02
    partial = b""
    while not stop.is_set():
        data = partial + wire.read(wire.in_waiting or 1)
        *lines, partial = data.split(b"\n")
        partial = partial[-512:]
        for line in lines:
            timing.diagnostic(line, time.time())


class TimedRadio:
    def __init__(self, radio, timing):
        self.radio, self.timing = radio, timing

    async def request(self, command, size=None):
        reply = await self.radio.request(command, size)
        now = time.time()
        if size is not None:
            self.timing.fetched = now
        elif reply.startswith(b"CLIP ") and not self.timing.announced:
            self.timing.announced = now
        elif reply == b"SAVED" and isinstance(command, str) and command.startswith("ACK "):
            self.timing.saved = now
        return reply


class Fixture:
    """Only the radio is simulated. Time begins at simulated finish, with audio ready."""

    def __init__(self, data, sid, timing):
        self.data, self.sid, self.timing = data, sid, timing
        self.digest = hashlib.sha256(data).hexdigest()
        self.qid = secrets.token_hex(16)

    async def request(self, command, size=None):
        op = command() if callable(command) else command
        if op == "POLL" and not self.timing.closed:
            return b"IDLE"
        if op.startswith(f"OPEN {self.sid} ") and not self.timing.closed:
            self.timing.closed = time.time()
            self.remaining = int(op.split()[2])
            return f"OPEN {self.sid} 3".encode()
        key = f"{self.sid} {self.qid}"
        if op == "POLL" or op.startswith(f"OPEN {self.sid} "):
            return f"CLIP {key} {self.digest} {len(self.data)} {self.remaining}".encode()
        if op == f"GET {key}" and size == len(self.data):
            return self.data
        if op == f"ACK {key} {self.digest}":
            return b"SAVED"
        raise RuntimeError("Unexpected synthetic command")


async def bridge(url, radio, auth, timing, session):
    last = None

    def report(state):
        nonlocal last
        if state != last:
            print("Badge", state, flush=True)
            last = state
        if state == "saved":
            if not timing.saved:
                raise RuntimeError("No timed acknowledgement for this question")
            raise Complete()

    class Complete(Exception):
        pass

    async with httpx.AsyncClient(base_url=url, trust_env=False) as http:
        try:
            async with asyncio.timeout(session["finish"] - time.time() + 10):
                await questions.watch_badge(http, TimedRadio(radio, timing), auth, trial.EVENT,
                                            session["room"], asyncio.Semaphore(25), report,
                                            polls=questions.PollBudget())
        except Complete:
            return
    raise RuntimeError("Badge did not acknowledge the receipt")


def decode(store, model, timing, stop):
    def timed(audio):
        timing.decoded_from = time.time()
        draft = model(audio)
        timing.decoded_to = time.time()
        # Keep the same usable single-reader draft as a real event worker.
        timing.missing = getattr(draft, "missing", None)
        return draft

    while not stop.is_set():
        if work_one(store, timed, max_attempts=1):
            return
        stop.wait(0.05)


def verify(pages, store, session, device, timing):
    stage, speaker, moderator = pages
    with store.transaction() as db:
        rows = db.execute("""SELECT session,device,state,attempts,received,transcript,
                             length(audio) AS bytes FROM questions""").fetchall()
    if len(rows) != 1 or tuple(rows[0][:4]) != (session["id"], device, "review", 1):
        raise RuntimeError("Expected a single private draft on the first attempt")
    row = rows[0]
    speaker.locator(".question span").wait_for(timeout=6000)
    moderator.locator("#queue textarea").wait_for(timeout=6000)
    if (speaker.locator(".question span").all_text_contents() != [row["transcript"]] or
            moderator.locator("#queue textarea").input_value() != row["transcript"]):
        raise RuntimeError("Private views disagree")
    if (not stage.locator('#status[data-state="live"]').count() or
            stage.evaluate("firstDraft") or stage.locator(".question, #queue textarea").count()):
        raise RuntimeError("Unapproved question on the projector")
    result = timing.report(row["received"], speaker.evaluate("firstDraft"), moderator.evaluate("firstDraft"))
    return result, row["bytes"]


def measure(url, store, pages, session, credential, model, radio, timing, wire=None):
    for page, selector in zip(pages, (".question span, #queue textarea", ".question span", "#queue textarea"),
                              strict=True):
        page.evaluate(OBSERVE, selector)
    auth = {**trial.bearer(credential["token"]), "X-Device": credential["device"]}
    stop = Event()
    with ThreadPoolExecutor(max_workers=3) as pool:
        reader = pool.submit(observe_usb, wire, timing, stop) if wire else None
        worker = pool.submit(decode, store, model, timing, stop)
        try:
            # Never wait for the badge's ACK before beginning speech recognition.
            pool.submit(asyncio.run, bridge(url, radio, auth, timing, session)).result()
            worker.result(timeout=90)
        finally:
            stop.set()
        if reader:
            reader.result()
    if wire and timing.prepared_ms is None:
        raise RuntimeError("No usable USB capture timing")
    return verify(pages, store, session, credential["device"], timing)


def return_badge(port, key, desk, staff, assignment, profile):
    # A saved notice or an interrupted control session can briefly block return.
    for _ in range(85):
        try:
            with usb(port) as wire:
                kube32.verify_wire(wire, key)
                Desk(desk, wire, staff, trial.EVENT, assignment).release()
                exchange(wire, "I STATUS", b"I EMPTY")
                exchange(wire, "A OFF", b"A OFF")
                exchange(wire, "A NET", b"A NET OFF")
            profile.unlink(missing_ok=True)
            print("Verified empty badge and Wi-Fi off.", flush=True)
            return
        except (ValueError, OSError):
            time.sleep(1)
    raise RuntimeError("Keep the badge at the desk. Return was not verified.")


@contextmanager
def enrolled(args, master, desk, staff, credential, device):
    port = args.live_usb
    folder = args.state.resolve()
    name, key = kube32.identity(port, master)
    profile = folder / (name + ".wifi")
    if profile.exists() or connected_id(port) != device:
        raise ValueError("Use the original idle badge with no existing profile")
    pub = desk.get("/venue/v1/trust-anchor").raise_for_status().json()["public_key"]
    with usb(port) as wire:
        health = kube32.verify_wire(wire, key)
        if not health.storage or tuple(map(int, health.version.split("."))) < (0, 46, 0):
            raise ValueError("Use a healthy 0.46+ badge")
        exchange(wire, "I STATUS", b"I EMPTY")
        exchange(wire, "A NET", b"A NET OFF")
    try:
        with usb(port) as wire:
            kube32.verify_wire(wire, key)
            Desk(desk, wire, staff, trial.EVENT, credential["device"]).issue(device, pub, args.font)
        _, link, radio_key = wireless.setup(port, master, folder, os.environ["EDITH_WIFI_SSID"].encode(),
                                             os.environ["EDITH_WIFI_PASSPHRASE"].encode(), 600, 0)
        if link.device != device or radio_key != key:
            raise ValueError("Test badge changed")
        radio = questions.Radio(link, credential["device"], key, credential["expires"])
        for attempt in range(3):
            try:
                # The synchronous browser driver owns the calling thread's loop.
                with ThreadPoolExecutor(max_workers=1) as pool:
                    elapsed = pool.submit(asyncio.run, questions.probe(radio)).result()
                print(f"Microphone-off Wi-Fi check passed in {elapsed:.2f}s.", flush=True)
                break
            except questions.RETRY:
                if attempt == 2:
                    raise
                time.sleep(1)
        with usb(port) as wire:
            kube32.verify_wire(wire, key)
            yield radio, wire
    finally:
        return_badge(port, key, desk, staff, credential["device"], profile)


def run(args, model):
    if args.live_usb:
        master = bytes.fromhex(os.environ["EDITH_VENUE_SECRET"])
        device = connected_id(args.live_usb)
    else:
        master, device = secrets.token_bytes(32), "test-unit"
        if args.synthetic.suffix.lower() == ".wav":
            audio = sample(args.synthetic)
            validate_wav(audio)
        else:
            audio = args.synthetic.read_bytes()
            validate_opus(audio)
    screen = secrets.token_urlsafe(32)
    timing = Timing()
    with tempfile.TemporaryDirectory(prefix="edith-latency-") as directory:
        settings = Settings(database_path=str(Path(directory) / "venue.db"),
                            master_secret=master, admin_token=secrets.token_urlsafe(32))
        app = create_app(settings, Path(":memory:"), screen_token={trial.EVENT: screen})
        config = uvicorn.Config(app, proxy_headers=False, access_log=False, log_level="error",
                                timeout_graceful_shutdown=3)
        with listener(config, LOCAL, 0) as port:
            url = f"http://{LOCAL}:{port}"
            with httpx.Client(base_url=url, trust_env=False) as desk:
                staff, credential, session = trial.check_in(desk, settings.admin_token, device=device, window=300)
                source = (enrolled(args, master, desk, staff, credential, device) if args.live_usb else
                          nullcontext((Fixture(audio, session["id"], timing), None)))
                with (trial.panels(url, session["id"], staff, screen, physical=False, diagnostics=True) as pages,
                      source as (radio, wire)):
                    if session["deadline"] < time.time() + 60:
                        raise TimeoutError("Insufficient session time remaining")
                    result, size = measure(url, app.state.voice_store, pages, session, credential,
                                           model, radio, timing, wire)
                    for page in pages:
                        page.click("#exit")
                    print("Physical badge" if wire else "Simulated finish (audio already encoded)",
                          size, "bytes. One receipt, matching private drafts, projector clear.", flush=True)
                    print("Milliseconds", result, flush=True)
                    if timing.missing:
                        print(f"Partial result. Missing {timing.missing} reader.", flush=True)
                    return result


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    model_arguments(parser)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic", type=Path, help="generated WAV or badge Ogg Opus")
    mode.add_argument("--live-usb", help="issue, arm and return one empty consenting test badge")
    parser.add_argument("--state", type=Path, help="private Kube32 worker directory")
    parser.add_argument("--font", type=Path)
    args = parser.parse_args(argv)
    if args.live_usb is not None:
        if (not args.live_usb or not args.state or not args.state.is_dir() or
                not args.font or not args.font.is_file() or
                args.state.resolve().is_relative_to(Path(__file__).resolve().parents[1]) or
                not all(os.environ.get(k) for k in ("EDITH_VENUE_SECRET", "EDITH_WIFI_SSID",
                                                     "EDITH_WIFI_PASSPHRASE"))):
            parser.error("physical mode needs private state, a font and the venue and Wi-Fi environment")
    elif args.state or args.font:
        parser.error("synthetic mode does not use badge settings")
    return args


if __name__ == "__main__":
    options = arguments()
    reader = load_model(options)
    try:
        run(options, reader)
    finally:
        if hasattr(reader, "close"):
            reader.close()
