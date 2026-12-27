"""Provision a consenting Edith pilot from its local USB serial console."""

import argparse
import os
import re
import secrets
import ssl
import time
from pathlib import Path

MAX_LINE = 220
CHUNK = 88
CERT_MAX = 4096


def frames(fields, https_port, epoch, ttl, tx):
    payload = b"\0".join(value.encode("ascii") for value in fields) + b"\0"
    yield "BEGIN", f"V BEGIN {tx} {len(payload)} {https_port} {epoch} {ttl}"
    for offset in range(0, len(payload), CHUNK):
        yield "DATA", f"V DATA {tx} {offset} {payload[offset:offset + CHUNK].hex()}"
    yield "COMMIT", f"V COMMIT {tx}"


def exchange(serial, stage, frame):
    command = frame.encode("ascii") + b"\n"
    if len(command) > MAX_LINE + 1 or serial.write(command) != len(command):
        raise ValueError("USB command could not be written")
    deadline = time.monotonic() + 2
    received = bytearray()
    overlong = False
    expected = (frame if stage == "LIVE" else f"V OK {stage}").encode("ascii")
    while time.monotonic() < deadline:
        response = serial.read_until(b"\n", size=MAX_LINE + 1)
        if len(received) + len(response) > MAX_LINE + 1:
            overlong = True
        if not overlong:
            received.extend(response)
        if response.endswith(b"\n"):
            if not overlong and (received in (b"V ERR\n", b"V ERR\r\n")
                                 or (stage == "LIVE" and received.startswith(b"Q ERROR"))):
                raise ValueError("badge rejected the configuration frame")
            if not overlong and received in (expected + b"\n", expected + b"\r\n"):
                return
            received.clear()
            overlong = False
    raise ValueError("badge did not acknowledge the configuration frame")


def read_fields(args):
    def secret(name, pattern):
        value = os.environ.get(name, "")
        if not re.fullmatch(pattern, value):
            raise ValueError(f"{name} is missing or invalid")
        return value

    for value in (args.session, args.device):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,90}", value):
            raise ValueError("session and device IDs must match the badge identifier format")
    labels = args.host.split(".")
    if len(args.host) > 253 or not all(
        re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in labels
    ):
        raise ValueError("invalid TLS hostname")
    if not 1 <= args.https_port <= 65535 or not 1 <= args.ttl <= 600:
        raise ValueError("use a valid HTTPS port and a TTL from 1 to 600 seconds")
    ssid = secret("EDITH_WIFI_SSID", r"[ -~]{1,32}")
    password = secret("EDITH_WIFI_PASSPHRASE", r"[ -~]{8,63}")
    token = secret("EDITH_VOICE_TOKEN", r"[A-Za-z0-9_-]{24,160}")
    with args.ca_file.open("rb") as source:
        ca_bytes = source.read(CERT_MAX + 1)
    if len(ca_bytes) > CERT_MAX:
        raise ValueError("the supplied CA certificate exceeds the badge limit")
    ca = ca_bytes.decode("ascii").replace("\r\n", "\n").strip() + "\n"
    if not re.fullmatch(r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+\n-----END CERTIFICATE-----\n", ca):
        raise ValueError("provide exactly one trusted PEM certificate")
    ssl.PEM_cert_to_DER_cert(ca)
    return args.session, args.device, args.host, ssid, password, token, ca


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="USB serial device")
    parser.add_argument("--baud", type=int, default=115200)
    commands = parser.add_subparsers(dest="command", required=True)
    provision = commands.add_parser("provision")
    provision.add_argument("--opt-in", action="store_true", required=True)
    provision.add_argument("--session", required=True)
    provision.add_argument("--device", required=True)
    provision.add_argument("--host", required=True)
    provision.add_argument("--https-port", type=int, default=443)
    provision.add_argument("--ttl", type=int, default=120)
    provision.add_argument("--live", action="store_true",
                           help="open five minutes for one button-started question with automatic Wi-Fi submission")
    provision.add_argument("--ca-file", type=Path, required=True)
    commands.add_parser("clear")
    args = parser.parse_args()
    if args.command == "provision" and args.live and args.ttl < 360:
        parser.error("use --ttl 360 or longer for live Q&A")
    try:
        from serial import Serial, SerialException
    except ImportError:
        parser.exit(2, "Install pyserial in the operator environment.\n")

    try:
        fields = read_fields(args) if args.command == "provision" else None
        port = Serial(port=None, baudrate=args.baud, timeout=0.15, write_timeout=2)
        port.dtr = False
        port.rts = False
        port.port = args.port
        port.open()
        with port:
            if fields is None:
                exchange(port, "CLEAR", "V CLEAR")
            else:
                for stage, frame in frames(fields, args.https_port, int(time.time()), args.ttl, secrets.token_hex(4)):
                    exchange(port, stage, frame)
                if args.live:
                    exchange(port, "LIVE", f"Q LIVE {args.session}")
    except UnicodeError:
        parser.exit(1, "Provisioning input must be ASCII.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except (SerialException, OSError):
        parser.exit(1, "Could not access the requested serial port or CA file.\n")
    if fields is not None and args.live:
        print("Live Q&A open for five minutes. Press + to record. A pause, another + or the 20-second limit sends. Press - to cancel during recording.")
    else:
        print("Badge provisioning cleared." if fields is None else "Badge provisioned for the selected venue session.")


if __name__ == "__main__":
    main()
