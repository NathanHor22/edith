"""Trusted USB name display for one checked-in badge. Never forwards the package."""
from __future__ import annotations

import argparse
from binascii import crc32
from contextlib import contextmanager
import os
from pathlib import Path
import re
import time
import unicodedata

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import httpx

from edith_venue.deps import EVENT_ID_PATTERN
from edith_venue.security import canonical_json

WIDTH, HEIGHT = 168, 50


class BadgeBlocked(ValueError):
    """A fixed operator message, safe to display even when a transfer contains private data."""


def checked_name(client, event, assignment, device, operator, public_key, *, now=time.time):
    if not re.fullmatch(EVENT_ID_PATTERN, event) or not re.fullmatch("[a-f0-9]{32}", assignment):
        raise ValueError("Invalid event or assignment")
    resp = client.get(f"/venue/v1/events/{event}/assignments/{assignment}/package",
                      headers={"Authorization": f"Bearer {operator}"})
    if resp.status_code != 200:
        raise ValueError("Active assignment unavailable")
    signed = resp.json()
    package = signed["package"]
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key))
    key.verify(bytes.fromhex(signed["signature"]), canonical_json(package))
    if (package["package_version"] != 1 or package["event_id"] != event
            or package["assignment_id"] != assignment or package["device_id"] != device
            or not package["issued_at"] <= now() < package["expires_at"]):
        raise ValueError("Assignment mismatch or expiry")
    name = package["card"]["name"]
    if not isinstance(name, str):
        raise ValueError("Invalid display name")
    return name, package["expires_at"]


def render(name, font_path):
    from fontTools.ttLib import TTFont
    from PIL import Image, ImageDraw, ImageFont, features

    name = unicodedata.normalize("NFC", name.strip())
    if not name or len(name) > 200 or not name.isprintable():
        raise ValueError("Invalid display name")
    if not features.check("raqm") and any(
        ch.isalpha() and not unicodedata.name(ch, "").startswith(("LATIN ", "CJK "))
        or unicodedata.category(ch).startswith("M") for ch in name
    ):
        raise ValueError("Use a Pillow build with complex text layout support")
    with TTFont(font_path, fontNumber=0, lazy=True) as face:
        glyphs = face.getBestCmap() or {}
        if any(ord(ch) not in glyphs for ch in name):
            raise ValueError("Choose a font covering every character")
        variable = "fvar" in face
    image = Image.new("L", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    for size in range(47, 15, -1):
        font = ImageFont.truetype(str(font_path), size)
        if variable:
            axes = font.get_variation_axes()
            font.set_variation_by_axes([
                max(a["minimum"], min(a["maximum"], {b"Weight": 565, b"Optical size": size}
                                      .get(a["name"], a["default"]))) for a in axes
            ])
        left, top, right, bottom = draw.textbbox((0, 0), name, font=font)
        if right - left <= WIDTH and bottom - top <= HEIGHT:
            draw.text(((WIDTH - right - left) // 2, (HEIGHT - bottom - top) // 2),
                      name, font=font, fill=255)
            if image.getbbox():
                pixels = image.tobytes()
                return bytes((a & 0xf0) | (b >> 4) for a, b in zip(pixels[::2], pixels[1::2]))
    raise ValueError("Name does not fit. Use a shorter approved display name.")


@contextmanager
def usb(device):
    from serial import Serial

    with Serial(None, 115200, timeout=0.25, write_timeout=2) as port:
        port.dtr = port.rts = False
        port.port = device
        port.open()
        port.write(b"\n")
        time.sleep(0.25)
        port.reset_input_buffer()
        yield port


def exchange(port, line, expected):
    try:
        return _exchange(port, line, expected)
    except TimeoutError:
        # A partial diagnostic buffered while disconnected can share the
        # first reply's line. Require a clean reply to a new status query.
        if line != "I STATUS":
            raise
        return _exchange(port, line, expected)


def _exchange(port, line, expected):
    command = line.encode("ascii") + b"\n"
    if port.write(command) != len(command):
        raise OSError("Short write")
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        reply = port.read_until(b"\n", 512).rstrip(b"\r\n")
        if isinstance(expected, re.Pattern):
            if match := expected.fullmatch(reply):
                return match.groups()
        elif reply == expected:
            return
        # ESP-IDF also prints informational logs prefixed with "I (milliseconds)".
        if reply in (b"I BUSY", b"A BUSY"):
            raise BadgeBlocked("Badge busy. Finish or cancel pending questions and wait for discovery to end.")
        if reply == b"A PANEL":
            raise BadgeBlocked("Panel failed to clear. Quarantine this badge and retry after repair.")
        if reply == b"A LOCKED":
            raise BadgeBlocked("Check the enrolled image and physical board. Hardware identity unavailable.")
        if reply.startswith((b"I ", b"A ")) and not reply.startswith(b"I ("):
            raise ValueError("Unexpected badge state or transfer rejected")
    raise TimeoutError("No confirmation from badge")


def send_rows(port, pixels):
    stride = WIDTH // 2
    for row in range(HEIGHT):
        data = pixels[row * stride:(row + 1) * stride]
        exchange(port, f"I ROW {row:02x} {data.hex()}", b"I OK ROW")


def show(port, pixels, expires, *, now=time.time):
    if len(pixels) != HEIGHT * WIDTH // 2 or not any(pixels):
        raise ValueError("Invalid name bitmap")
    exchange(port, "I STATUS", b"I EMPTY")
    seconds = min(86400, int(expires - now()) - 1)
    if seconds < 12:
        raise ValueError("Assignment expires too soon")
    exchange(port, f"I BEGIN {seconds:08x}", b"I OK BEGIN")
    try:
        send_rows(port, pixels)
        checksum = crc32(seconds.to_bytes(4, "big") + pixels)
        exchange(port, f"I SHOW {checksum:08x}", b"I OK SHOW")
        exchange(port, "I STATUS", b"I ACTIVE")
    except (ValueError, OSError, KeyboardInterrupt):
        try:
            port.write(b"\n")  # terminate a short write before the clear command
            clear(port)
        except (ValueError, OSError):
            raise ValueError("Clear unconfirmed. The name may still be visible. Keep this badge at the desk.") from None
        raise ValueError("Transfer interrupted. Display cleared.") from None


def clear(port):
    exchange(port, "I CLEAR", b"I OK CLEAR")
    exchange(port, "I STATUS", b"I EMPTY")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    assign = commands.add_parser("show")
    assign.add_argument("--event", required=True)
    assign.add_argument("--assignment", required=True)
    assign.add_argument("--device", required=True)
    assign.add_argument("--font", type=Path, required=True)
    assign.add_argument("--pilot-port", type=int, default=8781)
    commands.add_parser("clear")
    args = parser.parse_args()
    try:
        if args.command == "show":
            with httpx.Client(base_url=f"http://127.0.0.1:{args.pilot_port}", trust_env=False) as client:
                name, expires = checked_name(client, args.event, args.assignment, args.device,
                                             os.environ["EDITH_OPERATOR_TOKEN"], os.environ["EDITH_VENUE_PUBLIC_KEY"])
            pixels = render(name, args.font)
        with usb(args.port) as port:
            if args.command == "show":
                show(port, pixels, expires)
                print("Name display confirmed.")
            else:
                clear(port)
                print("Name display cleared. Venue return is separate.")
    except (InvalidSignature, KeyError, TypeError, OSError, httpx.HTTPError):
        parser.exit(1, "Check the signed assignment, operator configuration, font and USB connection.\n")
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
