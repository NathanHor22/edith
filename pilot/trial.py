"""Bring up one disposable Edith session, with separate badge and desk sockets."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import os
import secrets
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, closing, contextmanager, nullcontext
from pathlib import Path

import httpx

from edith_venue.config import Settings
from edith_voice.rojak import Drafts
from edith_voice.worker import load_model, model_arguments, work_one
from firmware.edith.question.bench import BenchBridge, BenchError, USBLines, loopback_transport
from pilot.launcher import create_app
from pilot.link import LOCAL, check_address, serve
from pilot.name_card import usb
from pilot.replay import replay, sample

EVENT = "one-badge"
PROVISION = Path(__file__).resolve().parents[1] / "firmware/edith/venue_link/provision.py"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def create_trial_event(desk, admin, name="Edith rehearsal"):
    result = desk.post("/venue/v1/events", headers=bearer(admin), json={"event_id": EVENT, "name": name})
    return result.raise_for_status().json()["operator_token"]


def assign_badge(desk, staff, device, index=0, *, name=None):
    """Use the real assignment and voice APIs with a disposable test identity."""
    def post(path, body=None):
        response = desk.post(f"/venue/v1/events/{EVENT}" + path, headers=bearer(staff), json=body)
        return response.raise_for_status().json()

    roster = io.StringIO()
    csv.writer(roster).writerows([
        ("external_id", "name", "delivery_email"),
        (f"pilot{index}", name or f"Badge {index + 1}", f"guest{index}@example.test"),
    ])
    post("/roster/import", {"operation_id": f"import-roster-{index}", "csv": roster.getvalue()})
    assignment = post("/assignments", {
        "operation_id": f"issue-badge-{index}", "registrant_id": f"pilot{index}", "device_id": device,
    })["package"]["assignment_id"]
    return post(f"/assignments/{assignment}/voice")


def check_in(desk, admin, *, device="test-unit", window=600, instant=False):
    staff = create_trial_event(desk, admin)
    credential = assign_badge(desk, staff, device)
    session = desk.post(f"/voice/v1/events/{EVENT}/sessions", headers=bearer(staff), json={
        "room": "Studio", "operation": "opening", "window_seconds": window, "instant": instant,
    }).raise_for_status().json()
    return staff, credential, session


def provision(link, directory, credential, session, port, *, check=False):
    """Only the physical mode may use USB or the Wi-Fi credentials."""
    if link.host == LOCAL or not port or session["deadline"] - time.time() < 360:
        raise ValueError("live mode needs a reachable address, a serial port and a fresh session")
    certificate = directory / "badge-ca.pem"
    certificate.write_bytes(link.ca)
    env = {**os.environ, "EDITH_VOICE_TOKEN": credential["token"]}
    subprocess.run([
        sys.executable, "-B", str(PROVISION), "--port", port, "provision", "--opt-in",
        "--session", session["id"], "--device", credential["device"], "--host", link.host,
        "--https-port", str(link.port), "--ca-file", str(certificate), "--ttl", "120" if check else "360",
        "--check" if check else "--live",
    ], env=env, check=True, timeout=60)


def verify_pattern(store, session, credential):
    with store.transaction() as db:
        rows = db.execute("SELECT session,device,id,audio,attempts FROM questions").fetchall()
    expected = "5ac1fe3b20ad4da34f8c303b8d120300be488abbfe30f51eede65d3a859e963f"
    if (len(rows) != 1 or rows[0]["session"] != session["id"] or rows[0]["device"] != credential["device"]
            or rows[0]["id"] != "link-check" or rows[0]["attempts"] != 0
            or hashlib.sha256(rows[0]["audio"]).hexdigest() != expected):
        raise RuntimeError("Expected exactly one complete badge test pattern")


@contextmanager
def panels(url, sid, staff, screen, *, physical, diagnostics=False):
    from playwright.sync_api import Error, sync_playwright

    if not url.startswith("http://127.0.0.1:"):
        raise ValueError("staff sign-in requires the local desk")
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel="msedge" if sys.platform == "win32" else None, headless=not physical,
            args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("EDITH_", "AGORA_", "OPENAI_"))},
        )
        try:
            pages = []
            roles = ("stage", "speaker", "moderator") if diagnostics else ("stage",)
            path = "live?review" if diagnostics else "live"
            for role in roles:
                page = browser.new_page(service_workers="block", permissions=[])
                page.goto(f"{url}/voice/{path}#{sid}")
                if diagnostics:
                    page.select_option("#mode", role)
                page.fill("#key", screen if role == "stage" else staff)
                page.click("#enter")
                page.wait_for_selector('#status[data-state="live"]', timeout=10000)
                pages.append(page)
            yield pages
        except Error:
            # Browser call logs can contain the contents of matched elements.
            raise RuntimeError("Dashboard closed or unavailable during the test.") from None
        finally:
            browser.close()


def decode_one(store, model, *, synthetic):
    # A single trial shares the app's in-memory voice database. No second
    # connection or background worker can hide a failed decode.
    missing = None

    def read(audio):
        nonlocal missing
        result = model(audio)
        if isinstance(result, Drafts):
            missing = result.missing
            status = f"{missing} missing" if missing else "differ" if result.alternative else "agree"
            print(f"Local readers {status}.", flush=True)
        return result

    until = time.monotonic() + (5 if synthetic else 420)
    while not work_one(store, read, max_attempts=1):
        if time.monotonic() >= until:
            raise TimeoutError("No badge upload received before the trial ended")
        time.sleep(0.05)
    with store.transaction() as db:
        row = db.execute("SELECT state FROM questions").fetchone()
    if row["state"] == "failed":
        raise RuntimeError("Local transcription failed")
    if synthetic and missing:
        raise RuntimeError(f"Paired rehearsal incomplete: {missing} reader returned no usable text")


def rehearse(link, session, credential, library, audio):
    identity = {**bearer(credential["token"]), "X-Device": credential["device"]}
    with httpx.Client(base_url=link.badge, verify=link.client_context(), trust_env=False, timeout=4) as client:
        methods = replay(library, client, identity, session["id"], audio)
        if methods != ["POST", "PUT", "POST"]:
            raise RuntimeError("lost receipt did not recover on the second permit request")


def check_board(page, store, *, synthetic, began):
    displayed = page.locator(".question span")
    displayed.first.wait_for(timeout=10000)
    ready = time.time()
    with store.transaction() as db:
        questions = db.execute("SELECT received,attempts,state,approved_text FROM questions").fetchall()
        decisions = db.execute("SELECT count(*) FROM reviews").fetchone()[0]
    if len(questions) != 1 or questions[0]["attempts"] != 1 or questions[0]["state"] != "approved":
        raise RuntimeError("Expected one receipt and one completed local decode.")
    if decisions or page.locator("#queue, [data-decision]").count():
        raise RuntimeError("Unexpected manual review in an automatic session.")
    if not questions[0]["approved_text"] or displayed.all_text_contents() != [questions[0]["approved_text"]]:
        raise RuntimeError("Expected the completed transcript exactly once on the board.")
    print(f"One receipt. One question displayed automatically in {ready-questions[0]['received']:.2f}s "
          "after receipt.", flush=True)
    if synthetic:
        print(f"Synthetic HTTPS submission to display {ready-began:.2f}s.", flush=True)
    else:
        print("The question is on screen. The local test closes in 60 seconds.", flush=True)
        # A wearer can close the window as soon as they are finished reading.
        from playwright.sync_api import Error
        try:
            page.wait_for_timeout(60000)
        except Error:
            if not page.is_closed():
                raise


@contextmanager
def badge_prompt(bridge, sid):
    if bridge.key_status()[2:] != (0, 0, 0):
        raise BenchError("Release both keys and finish the existing badge session first")
    try:
        # An acknowledgement can get lost even after the badge opens.
        armed = bridge.arm(sid)
        if bridge.key_status()[4] != 1:
            raise BenchError("Badge did not enter the Q&A open state")
        print("Badge confirmed Q&A open.", flush=True)
        yield armed
    finally:
        try:
            bridge.disarm(sid)
        except BenchError:
            # Expiry clears the session ID on the badge. A late DISARM
            # then fails even though the requested idle state was reached.
            if bridge.key_status()[4] != 0:
                raise
            print("Badge window already closed. Confirmed idle.", flush=True)
        else:
            if bridge.key_status()[4] != 0:
                raise BenchError("Badge did not return to idle")
            print("Badge confirmed idle.", flush=True)


@contextmanager
def preview_prompt(port, sid):
    # The synthetic prompt has no upload transport or device credential.
    with usb(port) as wire:
        bridge = BenchBridge(USBLines(wire), None, "preview", "unused")
        with badge_prompt(bridge, sid):
            yield


def wait_for_wearer(wire):
    # Start neither the venue nor the firmware countdown while the wearer
    # is getting ready. Keep the same serial connection through the receipt.
    lines = USBLines(wire)
    print("Ready. Tap minus once within five minutes to start the trial.", flush=True)
    BenchBridge(lines, None, "ready", "unused").wait_for_minus()
    return lines


def wired_question(lines, session, desk, credential, on_receipt):
    bridge = BenchBridge(lines, loopback_transport(desk + "/voice"),
                         credential["device"], credential["token"])
    with badge_prompt(bridge, session["id"]) as armed:
        print("Press + and speak after Recording appears. Press - to cancel.", flush=True)
        bridge.wait_for_clip()
        bridge.submit(session["id"], armed_at=armed, venue_open=session["opens"],
                      venue_deadline=session["deadline"])
        print("Badge confirmed the USB receipt.", flush=True)
        # Keep the badge confirmation visible while transcription starts.
        show_until = time.monotonic() + 1.5
        on_receipt()
        time.sleep(max(0, show_until - time.monotonic()))


def run(args):
    physical = bool(args.live_usb or args.bench_usb)
    audio = sample(args.synthetic_wav) if args.synthetic_wav else None
    model = None if args.check_usb else load_model(args)
    with (closing(model) if hasattr(model, "close") else nullcontext(),
          tempfile.TemporaryDirectory(prefix="edith-trial-") as temp):
        directory = Path(temp)
        settings = Settings(database_path=str(directory / "venue.db"), master_secret=secrets.token_bytes(32),
                            admin_token=secrets.token_urlsafe(32), credential_ttl_seconds=900)
        screen = secrets.token_urlsafe(32)
        app = create_app(settings, Path(":memory:"), screen_token={EVENT: screen})
        with (serve(app, args.badge_ip or LOCAL, badge_port=args.badge_port) as link,
              httpx.Client(base_url=link.desk, trust_env=False) as desk,
              ExitStack() as cable):
            if args.bench_usb:
                lines = wait_for_wearer(cable.enter_context(usb(args.bench_usb)))
            staff, credential, session = check_in(desk, settings.admin_token,
                                                  window=60 if args.prompt_usb or args.bench_usb else 600, instant=True)
            store = app.state.voice_store
            if args.check_usb:
                began = time.monotonic()
                provision(link, directory, credential, session, args.check_usb, check=True)
                verify_pattern(store, session, credential)
                print(f"Verified 640044 bytes over HTTPS in {time.monotonic()-began:.2f}s including USB setup.")
                return
            with panels(link.desk, session["id"], staff, screen,
                        physical=physical or bool(args.prompt_usb)) as pages:
                if args.bench_usb:
                    wired_question(lines, session, link.desk, credential,
                                   lambda: decode_one(store, model, synthetic=False))
                    cable.close()
                elif args.live_usb:
                    provision(link, directory, credential, session, args.live_usb)
                prompt = preview_prompt(args.prompt_usb, session["id"]) if args.prompt_usb else nullcontext()
                with prompt:
                    began = time.time()
                    if not physical:
                        rehearse(link, session, credential, args.protocol, audio)
                    if not args.bench_usb:
                        decode_one(store, model, synthetic=not physical)
                    check_board(pages[0], store, synthetic=not physical, began=began)
                    if args.prompt_usb:
                        pages[0].wait_for_timeout(10000)


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    model_arguments(parser, require_model=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-usb", help="test the real Wi-Fi path with a generated WAV and the microphone off")
    mode.add_argument("--synthetic-wav", type=Path, help="run on loopback with a local synthetic fixture")
    mode.add_argument("--live-usb", help="provision and arm a consenting live badge on this serial port")
    mode.add_argument("--bench-usb", help="take one physical question over private USB, without Wi-Fi")
    parser.add_argument("--consent-test-recording", action="store_true", help="allow one wired question")
    parser.add_argument("--prompt-usb", help="also show Q&A on an idle badge during a synthetic rehearsal")
    parser.add_argument("--protocol", type=Path, help="trusted host build of venue_protocol for synthetic mode")
    parser.add_argument("--badge-ip", help="laptop private IPv4 address, only for live mode")
    parser.add_argument("--badge-port", type=int, default=0, help="0 selects a temporary HTTPS port")
    args = parser.parse_args(argv)
    if args.prompt_usb is not None and (not args.synthetic_wav or not args.prompt_usb.strip()):
        parser.error("--prompt-usb requires a port and --synthetic-wav")
    if args.consent_test_recording != (args.bench_usb is not None):
        parser.error("use --bench-usb and --consent-test-recording together")
    if args.check_usb is None and not args.model:
        parser.error("a local model is required for speech")
    if not 0 <= args.badge_port <= 65535:
        parser.error("invalid HTTPS port")
    if args.bench_usb is not None:
        if not args.bench_usb.strip() or args.protocol or args.badge_ip or args.badge_port:
            parser.error("the USB bench needs only a port and local reader")
    elif args.live_usb is not None or args.check_usb is not None:
        if not (args.live_usb or args.check_usb) or not args.badge_ip or args.badge_ip == LOCAL or args.protocol:
            parser.error("physical trial needs a USB port and --badge-ip, without --protocol")
        try:
            check_address(args.badge_ip)
        except ValueError as error:
            parser.error(str(error))
        if not all(os.environ.get(name) for name in ("EDITH_WIFI_SSID", "EDITH_WIFI_PASSPHRASE")):
            parser.error("supply the SSID and passphrase in the operator environment")
    elif args.badge_ip is not None or not args.protocol:
        parser.error("synthetic rehearsal needs --protocol and uses loopback only")
    return args


if __name__ == "__main__":
    try:
        run(arguments())
    except BenchError as error:
        raise SystemExit(str(error)) from None
    except subprocess.CalledProcessError as error:
        # The child already printed a redacted explanation. Its command includes device IDs.
        raise SystemExit(error.returncode) from None
    except subprocess.TimeoutExpired:
        raise SystemExit("USB setup timed out. Check the badge and wait for provisioning to expire.") from None
