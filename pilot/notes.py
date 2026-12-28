"""Supervised private notes for one enrolled compact badge, using only local Whisper."""
import argparse
import asyncio
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

from cryptography.exceptions import InvalidTag

from edith_venue import db
from edith_venue.deps import EVENT_ID_PATTERN
from edith_venue.errors import ApiError
from edith_voice.api import validate_wav
from edith_voice.opus import validate_opus
from edith_voice.worker import LocalWhisper
from pilot import agenda, handbook, questions, wireless
from pilot.note_store import Notebook


def select_badge(book, folder, master):
    owner = book.active()
    for path in folder.glob("edith-*.wifi"):
        _, link, key = wireless.Link.read(path, master)
        if link.device == owner["device_id"] and not link.rest:
            return questions.Radio(link, book.assignment, key, int(owner["credential_expires_at"]))
    raise ValueError("No active Wi-Fi profile for this badge")


async def read_clip(radio, reader, command, size, digest):
    audio = await radio.request(command, size)
    if len(audio) != size or hashlib.sha256(audio).hexdigest() != digest:
        raise ValueError("Bad transfer")
    if audio.startswith(b"OggS"):
        validate_opus(audio)
    else:
        validate_wav(audio)
    return reader(audio)


async def sync(book, radio, reader, watch=False, report=print):
    """Drain saved notes over the enrolled link. Never offer a recording window."""
    if book.assignment != radio.assignment:
        raise ValueError("Wrong badge")
    retries = 0
    while True:
        book.active()
        try:
            reply = await radio.request("NOTE NEXT")
            if reply == b"EMPTY":
                if not watch:
                    return
                await asyncio.sleep(4)
            elif reply == b"READING":
                await asyncio.sleep(.25)
            elif reply == b"MISSING":
                raise ValueError("Check original card")
            else:
                match = re.fullmatch(rb"NOTE ([a-f0-9]{32}) ([a-f0-9]{64}) ([0-9]{2,6})", reply)
                if not match or not 46 <= int(match[3]) <= questions.MAX_WAV:
                    raise ValueError("Invalid note metadata")
                clip, digest = match[1].decode(), match[2].decode()
                if not book.received(clip, digest):
                    text = await read_clip(radio, reader, "NOTE FETCH " + clip, int(match[3]), digest)
                    book.save(clip, digest, text)
                book.active()
                if await radio.request(f"NOTE COMMIT {clip} {digest}") != b"SAVED":
                    raise ValueError("Unconfirmed handoff")
                report("Private note synced.")
            retries = 0
        except (OSError, asyncio.IncompleteReadError):
            retries += 1
            if not watch and retries >= 4:
                raise
            await asyncio.sleep(min(retries, 5))


async def collect(book, radio, reader, sid, match):
    session, clip, digest, size, _ = match.groups()
    if (radio.assignment != book.assignment or session != sid
            or not 46 <= int(size) <= questions.MAX_WAV):
        raise ValueError("Wrong clip")
    book.active()
    if not book.received(clip, digest):
        text = await read_clip(radio, reader, f"NOTE GET {sid} {clip}", int(size), digest)
        if not text.strip():
            if await radio.request(f"NOTE EMPTY {sid} {clip} {digest}") != b"UNHEARD":
                raise ValueError("Unconfirmed empty reading")
            return False
        book.save(clip, digest, text)
    # A lost ACK repeats only this step. Never show Saved before local commit.
    book.active()
    if await radio.request(f"NOTE ACK {sid} {clip} {digest}") != b"SAVED":
        raise ValueError("Unconfirmed receipt")
    return True


async def listen(book, radio, reader, seconds, report=print, *, repeat=True):
    """Offer note capture only. A visible prompt and physical button start the mic."""
    start = time.time()
    limit = min(radio.assignment_expires, radio.link.expires or radio.assignment_expires)
    deadline = min(start + seconds, limit - 92)
    if deadline - start < 5:
        raise ValueError("Badge lease too short")
    window = dict(id=secrets.token_urlsafe(18), opens=start, deadline=deadline, finish=deadline + 90)
    previous = last_clip = None
    saved = 0
    while time.time() < window["finish"]:
        book.active()
        try:
            reply = await radio.request(lambda: "NOTE " + questions.offer(window))
            match = questions.CLIP.fullmatch(reply.decode("ascii"))
            if match:
                last_clip = match.group(2, 3)
                confirmed = await collect(book, radio, reader, window["id"], match)
                status = "saved" if confirmed else "too quiet"
            else:
                status = questions.state(reply)
            if status == "saved":
                # A previous window can still show its three-second receipt.
                if not last_clip or not book.received(*last_clip):
                    raise ValueError("Unexpected note receipt")
                report("Private note saved.")
                saved += 1
                if not repeat or time.time() + 4 >= deadline:
                    return saved
                await asyncio.sleep(3.25)
                # Reoffer only the prompt. Keep the original closing time.
                window["id"] = secrets.token_urlsafe(18)
                previous = last_clip = None
                continue
            if status == "idle" and time.time() >= deadline:
                return saved
            if status not in ("open", "recording", "starting", "too quiet", "cancelled",
                              "capture error", "waiting") or reply.split()[1].decode() != window["id"]:
                raise ValueError("Unexpected badge response")
        except (OSError, asyncio.IncompleteReadError):
            status = "waiting for badge"
        if status != previous:
            report("Private note · " + status)
            previous = status
        await asyncio.sleep(1)
    return saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--assignment", required=True)
    actions = parser.add_subparsers(dest="command", required=True)
    capture = actions.add_parser("capture", help="Offer private notes on the selected badge")
    drain = actions.add_parser("sync", help="Collect encrypted offline notes without arming the mic")
    plan = actions.add_parser("agenda", help="Load a personal schedule on the selected badge")
    plan.add_argument("--state", type=Path, required=True)
    plan.add_argument("--file", type=Path, required=True)
    for command in (capture, drain):
        command.add_argument("--state", type=Path, required=True)
        command.add_argument("--model", type=Path, required=True)
        command.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    drain.add_argument("--watch", action="store_true", help="Stay ready for the next note")
    capture.add_argument("--seconds", type=int, choices=range(10, 3601), metavar="SECONDS", default=300)
    capture.add_argument("--once", action="store_true", help="Exit after the first saved note")
    actions.add_parser("show", help="Display this active assignment's notes on a private terminal")
    actions.add_parser("brief", help="Group the wearer's private next steps by guest")
    for name, help_text in (("handbook", "Prepare encrypted local test mail"),
                            ("inbox", "Read one current test message on a private terminal")):
        actions.add_parser(name, help=help_text).add_argument("--day", help="YYYY-MM-DD, default today MYT")
    actions.add_parser("clear", help="Delete only this assignment's local notes")
    args = parser.parse_args()
    try:
        root = args.data_dir.resolve(strict=True)
        repo = Path(__file__).resolve().parents[1]
        venue, notes = root / "venue.sqlite3", root / "notes.sqlite3"
        if (root.is_relative_to(repo) or not venue.is_file()
                or any(p.resolve() != p for p in (venue, notes))
                or not re.fullmatch(EVENT_ID_PATTERN, args.event)
                or not re.fullmatch("[0-9a-f]{32}", args.assignment)):
            raise ValueError("Check private pilot directory and assignment")
        master = bytes.fromhex(os.environ["EDITH_VENUE_SECRET"])
        with closing(db.connect(str(venue))) as conn:
            book = Notebook(conn, notes, master, os.environ["EDITH_OPERATOR_TOKEN"],
                            args.event, args.assignment)
            if args.command in ("show", "brief"):
                report = book.preview() if args.command == "show" else book.brief()
                print(json.dumps(report, ensure_ascii=False, indent=2))
            elif args.command in ("handbook", "inbox"):
                reading = args.command == "inbox"
                result = handbook.mailbox(book, args.day, read=reading)
                if reading:
                    print(result["Subject"], result.get_content(), sep="\n\n")
                else:
                    print(f"Local test handbook {result}. No email sent.")
            elif args.command == "clear":
                book.clear()
                print("Assignment notes cleared.")
            else:
                folder = args.state.resolve(strict=True)
                if folder.is_relative_to(repo):
                    raise ValueError("Check private profile folder and duration")
                radio = select_badge(book, folder, master)
                if args.command == "agenda":
                    print(asyncio.run(agenda.provision(book, radio, args.file)), "sessions loaded.")
                    return
                reader = LocalWhisper(args.model, device=args.device)
                if args.command == "sync":
                    asyncio.run(sync(book, radio, reader, args.watch))
                    return
                if not asyncio.run(listen(book, radio, reader, args.seconds,
                                          lambda status: print(status, flush=True), repeat=not args.once)):
                    parser.exit(1, "No new receipt confirmed. Check the private preview before retrying.\n")
    except (KeyError, OSError, ValueError, ApiError, InvalidTag, RuntimeError, sqlite3.Error, KeyboardInterrupt):
        parser.exit(1, "Note operation unconfirmed. Check the local pilot, assignment and badge. "
                       "Keep private notes off the room display.\n")


if __name__ == "__main__":
    main()
