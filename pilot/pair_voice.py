"""Two compact badges on trusted USB. Default to a microphone-off transfer."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
import secrets
import time

from fastapi import FastAPI
import httpx
import uvicorn

from edith_voice import VoiceStore, create_app
from edith_voice.worker import load_model, model_arguments, work_one
from firmware.edith.question.bench import BenchBridge, USBLines, loopback_transport
from pilot import trial
from pilot.latency import OBSERVE
from pilot.link import LOCAL, listener
from pilot.name_card import exchange, usb


class Capture(BenchBridge):
    # Lower bound from sampled RECORDING states. Do not count the time
    # waiting for a key press, the USB transfer, or an earlier quiet retry.
    first = last = None

    def key_status(self, **kwargs):
        state = super().key_status(**kwargs)
        if state[4] == 3:
            self.last = time.monotonic()
            if self.first is None:
                self.first = self.last
        elif state[4] != 5:
            self.first = self.last = None
        return state


def overlap(bridges):
    if any(b.first is None or b.last is None for b in bridges):
        return 0
    return max(0, min(b.last for b in bridges) - max(b.first for b in bridges))


def submit(bridge, session, armed, store, model):
    name = bridge.headers["X-Device"]
    bridge.wait_for_clip(report=lambda line: print(name, line, flush=True))
    receipt = bridge.submit(session["id"], armed_at=armed, venue_open=session["opens"],
                            venue_deadline=session["deadline"])
    print(name, "confirmed receipt.", flush=True)
    if not work_one(store, model, receipt["shard"], max_attempts=1):
        raise RuntimeError("No local transcription job for receipt")
    return name, receipt


def collect(bridges, session, store, model):
    sid = session["id"]
    with ExitStack() as cleanup:
        times = []
        for bridge in bridges:
            # A lost arm reply can leave the window open. Disarm only our
            # own session, even on the badge whose response timed out.
            cleanup.callback(bridge.disarm, sid)
            times.append(bridge.arm(sid))
        print("Both open. Tap + on each badge to record.", flush=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(submit, bridge, session, armed, store, model)
                     for bridge, armed in zip(bridges, times, strict=True)]
            return dict(task.result() for task in tasks)


def verify(pages, store, sid, receipts):
    stage, speaker, moderator = pages
    with store.transaction() as db:
        rows = db.execute("""SELECT device,id,digest,transcript,state,attempts FROM questions
                             WHERE session=? ORDER BY received,device,id""", (sid,)).fetchall()
    if len(rows) != 2 or len(receipts) != 2 or set(receipts) != {row["device"] for row in rows}:
        raise RuntimeError("Expected one receipt from each badge")
    for row in rows:
        receipt = receipts[row["device"]]
        if ((receipt["session"], receipt["id"], receipt["sha256"]) != (sid, row["id"], row["digest"])
                or row["state"] != "review" or row["attempts"] != 1 or not row["transcript"]):
            raise RuntimeError("Missing private draft or receipt mismatch")
    feed = speaker.locator(".question span")
    editors = moderator.locator("#queue textarea")
    for view in (feed, editors):
        view.nth(1).wait_for(timeout=10000)
    texts = [r["transcript"] for r in rows]
    if (feed.all_text_contents() != texts[::-1]
            or editors.evaluate_all("items => items.map(item => item.value)") != texts):
        raise RuntimeError("Private displays disagree with the local drafts")
    if not all(page.locator('#status[data-state="live"]').count() for page in pages):
        raise RuntimeError("A dashboard disconnected")
    if stage.evaluate("firstDraft") or stage.locator(".question, #queue textarea").count():
        raise RuntimeError("Projector privacy check failed")


def rehearse(wires, model):
    staff, screen = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with closing(VoiceStore(":memory:")) as store:
        app = FastAPI()
        app.mount("/voice", create_app(store, staff_token=staff, screen_token=screen))
        config = uvicorn.Config(app, proxy_headers=False, access_log=False, log_level="error",
                                timeout_graceful_shutdown=3)
        with listener(config, LOCAL, 0) as port:
            url = f"http://{LOCAL}:{port}"
            send = loopback_transport(url + "/voice")
            bridges = []
            for i, wire in enumerate(wires):
                device, token = f"badge-{i+1}", secrets.token_urlsafe(32)
                store.register_device("pair", device, token, time.time() + 600)
                bridges.append(Capture(USBLines(wire), send, device, token))
            with httpx.Client(base_url=url, trust_env=False) as client:
                response = client.post("/voice/v1/events/pair/sessions", headers=trial.bearer(staff),
                                       json={"operation": "test", "room": "pair", "window_seconds": 420})
                session = response.raise_for_status().json()
            with trial.panels(url, session["id"], staff, screen, physical=False, diagnostics=True) as pages:
                pages[0].evaluate(OBSERVE, ".question span, #queue textarea")
                print("Ready. Tap minus on the first port within five minutes.", flush=True)
                bridges[0].wait_for_minus()
                receipts = collect(bridges, session, store, model)
                verify(pages, store, session["id"], receipts)
                print("Two receipts and private drafts verified. Projector clear.", flush=True)
                print(f"Observed recording overlap {overlap(bridges):.2f}s.", flush=True)


def probe(wire):
    bridge = BenchBridge(USBLines(wire), None, "probe", "unused")
    began = time.monotonic()
    size = bridge.probe_usb()
    return size, bridge.page_retries, began, time.monotonic()


def check_ports(ports):
    if (len(ports) != 2 or not all(p.strip() == p and p for p in ports)
            or ports[0].casefold() == ports[1].casefold()):
        raise ValueError("Use two distinct USB ports")


def run(ports, model=None):
    check_ports(ports)
    with ExitStack() as stack:
        wires = [stack.enter_context(usb(port)) for port in ports]
        for wire in wires:
            exchange(wire, "I STATUS", b"I EMPTY")
            exchange(wire, "A NET", b"A NET OFF")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(probe, wires))
        for port, (size, retries, begin, end) in zip(ports, results, strict=True):
            print(f"{port} verified {size} bytes in {end-begin:.2f}s, {retries} retries.", flush=True)
        shared = min(r[3] for r in results) - max(r[2] for r in results)
        if shared <= 0:
            raise RuntimeError("USB transfer checks did not overlap")
        print(f"USB checks overlapped for {shared:.2f}s. Microphones off.", flush=True)
        if model is not None:
            rehearse(wires, model)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ports", nargs=2, required=True)
    parser.add_argument("--live", action="store_true", help="wait for the first wearer's minus before arming both")
    model_arguments(parser, require_model=False)
    args = parser.parse_args()
    check_ports(args.ports)
    if args.live != bool(args.model):
        parser.error("a live check requires both --live and --model")
    if not args.live:
        return run(args.ports)
    reader = load_model(args)
    try:
        run(args.ports, reader)
    finally:
        if hasattr(reader, "close"):
            reader.close()


if __name__ == "__main__":
    main()
