"""One USB question and a temporary venue. Online speech requires separate opt-in."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import secrets
import tempfile
import time

from fastapi.testclient import TestClient

from bench import BenchBridge, BenchError, USBLines
from edith_voice import VoiceStore, create_app
from edith_voice.worker import LocalWhisper, work_one


def run_trial(serial, transcribe, *, compare=None, agora=None, show_transcript=False,
              report=print, pause=time.sleep):
    staff, device = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory(prefix="edith-voice-") as directory, \
            closing(VoiceStore(Path(directory) / "trial.db")) as store, \
            TestClient(create_app(store, staff_token=staff)) as client:
        store.register_device("trial", "badge", device, time.time() + 600)

        def send(method, path, headers, body):
            response = client.request(method, path, headers=headers, content=bytes(body))
            return response.status_code, response.json()

        bridge = BenchBridge(serial, send, "badge", device, pause=pause)
        if bridge.key_status()[4] != 0:
            raise BenchError("Badge is already in a question window")
        report("Badge idle. Tap MINUS within five minutes to open Q&A.")
        bridge.wait_for_minus()
        session, opened, deadline = bridge.open_session("trial", "desk", staff)
        try:
            armed = bridge.arm(session)
            report("Window open. Press PLUS once and speak when RECORDING appears.")
            bridge.wait_for_clip(report=report)
            receipt = bridge.submit(session, armed_at=armed, venue_open=opened, venue_deadline=deadline)
            report(f"Local receipt confirmed by badge. Retried blocks {bridge.page_retries}.")
            pause(1.5)  # let the wearer see QUESTION SAVED before clearing the test
        finally:
            try:
                bridge.disarm(session)
            except (BenchError, OSError):
                report("Disarm unconfirmed. Check the badge for window expiry.")

        started = time.monotonic()
        if not work_one(store, transcribe, receipt["shard"], hosted=agora):
            raise BenchError("No queued question for this receipt")
        review = client.get("/v1/events/trial/moderation",
                            headers={"Authorization": f"Bearer {staff}"})
        review.raise_for_status()
        rows = review.json()
        if (len(rows) != 1 or rows[0]["session"] != session or rows[0]["device"] != "badge"
                or rows[0]["id"] != receipt["id"] or rows[0]["state"] != "review"):
            raise BenchError("No matching transcription in local moderation")
        text = (rows[0]["transcript"] or "").strip()
        provider = agora.last_provider if agora else "Local Whisper"
        if not text:
            raise BenchError("Recording received but transcription returned no words")
        report(f"{provider} returned {len(text.split())} words in {time.monotonic() - started:.2f}s.")
        if show_transcript:
            report(f"{provider} heard " + json.dumps(text, ensure_ascii=False))
        if provider == "Agora" and compare is None:
            compare = transcribe
        if compare:
            # Both recognizers receive the same bytes. The second result is never
            # submitted as a question or used to modify the original transcript.
            clip = client.get(f"/v1/sessions/{session}/questions/badge/{receipt['id']}/audio",
                              headers={"Authorization": f"Bearer {staff}"})
            clip.raise_for_status()
            started = time.monotonic()
            alternate = compare(clip.content).strip()
            report(f"Comparison returned {len(alternate.split())} words in {time.monotonic() - started:.2f}s.")
            if show_transcript:
                report("Comparison heard " + json.dumps(alternate, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--model", type=Path, help="local Faster-Whisper directory")
    parser.add_argument("--compare-model", type=Path, help="optional second local model for the same recording")
    parser.add_argument("--consent-agora", action="store_true",
                        help="send this fresh question to Agora and compare against the local model")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--consent-test-recording", action="store_true")
    mode.add_argument("--probe-usb", action="store_true", help="test a generated 20-second WAV with the mic off")
    parser.add_argument("--show-transcript", action="store_true", help="print the transcript to this terminal")
    args = parser.parse_args()
    if args.consent_test_recording and not args.model:
        parser.error("A voice trial requires a local --model")
    if args.probe_usb and (args.model or args.compare_model or args.show_transcript or args.consent_agora):
        parser.error("The USB probe does not use transcription")
    from serial import Serial
    try:
        recognizer = LocalWhisper(args.model) if args.model else None
        compare = LocalWhisper(args.compare_model) if args.compare_model else None
        agora = None
        if args.consent_agora:
            from edith_voice.agora import AgoraError, AgoraTranscriber
            try:
                agora = AgoraTranscriber(["trial"], recognizer)
            except AgoraError as error:
                parser.error(str(error))
            print("Online check. The next submitted recording will go to Agora.", flush=True)
        usb = Serial(port=None, baudrate=115200, timeout=0.15, write_timeout=2)
        usb.dtr = usb.rts = False
        usb.port = args.port
        usb.open()
        with closing(usb):
            usb.reset_input_buffer()
            if args.probe_usb:
                bridge = BenchBridge(USBLines(usb), None, "probe", "unused")
                started = time.monotonic()
                size = bridge.probe_usb()
                print(f"Verified {size} bytes in {time.monotonic() - started:.2f}s. "
                      f"Retried blocks {bridge.page_retries}.")
                return
            run_trial(USBLines(usb), recognizer, compare=compare, agora=agora, show_transcript=args.show_transcript,
                      report=lambda line: print(line, flush=True))
    except (BenchError, ValueError, OSError, KeyboardInterrupt) as error:
        parser.exit(1, f"{error or 'Voice check interrupted'}\n")


if __name__ == "__main__":
    main()
