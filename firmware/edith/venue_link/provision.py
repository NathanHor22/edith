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
    deadline = time.monotonic() + (42 if stage == "CHECK" else 2)
    received = bytearray()
    overlong = False
    reason = "check network reachability, HTTPS and server capacity"
    if stage == "CHECK":
        expected = frame.replace("Q CHECK ", "Q CHECKED ", 1).encode("ascii")
    else:
        expected = (frame if stage == "LIVE" else f"V OK {stage}").encode("ascii")
    while time.monotonic() < deadline:
        response = serial.read_until(b"\n", size=MAX_LINE + 1)
        if len(received) + len(response) > MAX_LINE + 1:
            overlong = True
        if not overlong:
            received.extend(response)
        if response.endswith(b"\n"):
            # Don't echo raw Wi-Fi diagnostics. They can contain network identifiers.
            if stage == "CHECK" and not overlong:
                ip = re.search(rb"sta ip: (\d{1,3}(?:\.\d{1,3}){3}),", received)
                if ip:
                    print(f"Badge address {ip[1].decode('ascii')}", flush=True)
                if b"esp-tls" in received and b"select() timeout" in received:
                    reason = "Wi-Fi connected but the laptop did not answer the TCP connection"
                elif b"mbedtls_ssl_handshake" in received:
                    reason = "Wi-Fi connected but the TLS handshake failed"
            if not overlong and stage == "CHECK" and received.startswith(b"Q ERROR check-"):
                errors = {b"1": reason,
                          b"2": "server rejected test", b"3": "invalid server receipt",
                          b"4": "Wi-Fi association or address assignment failed"}
                raise ValueError(errors.get(bytes(received[14:15]), "badge link check failed"))
            if not overlong and stage == "CHECK" and received.startswith(b"Q ERROR"):
                raise ValueError("badge not idle or Wi-Fi check not ready")
            if not overlong and (received in (b"V ERR\n", b"V ERR\r\n")
                                 or (stage in ("LIVE", "CHECK") and received.startswith(b"Q ERROR"))):
                raise ValueError("badge rejected the configuration frame")
            if not overlong and received in (expected + b"\n", expected + b"\r\n"):
                return
            received.clear()
            overlong = False
    raise ValueError(f"badge did not acknowledge {stage}")


def check_link(port, session):
    try:
        exchange(port, "CHECK", f"Q CHECK {session}")
    except (ValueError, OSError) as failure:
        try:
            exchange(port, "CLEAR", "V CLEAR")
        except (ValueError, OSError):
            detail = str(failure) if isinstance(failure, ValueError) else "USB interrupted"
            raise ValueError(f"{detail}. Clearing unconfirmed, wait for credential expiry") from None
        raise
    exchange(port, "CLEAR", "V CLEAR")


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
    mode = provision.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true",
                      help="open five minutes for one button-started question with automatic Wi-Fi submission")
    mode.add_argument("--check", action="store_true", help="upload a fixed test pattern with the microphone off")
    provision.add_argument("--ca-file", type=Path, required=True)
    commands.add_parser("clear")
    args = parser.parse_args()
    if args.command == "provision" and args.live and args.ttl < 360:
        parser.error("use --ttl 360 or longer for live Q&A")
    if args.command == "provision" and args.check and args.ttl < 60:
        parser.error("use --ttl 60 or longer for a link check")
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
            # Drain a partial diagnostic left in the native USB console on reopen.
            port.write(b"\n")
            time.sleep(0.25)
            port.reset_input_buffer()
            if fields is None:
                exchange(port, "CLEAR", "V CLEAR")
            else:
                for stage, frame in frames(fields, args.https_port, int(time.time()), args.ttl, secrets.token_hex(4)):
                    exchange(port, stage, frame)
                if args.check:
                    check_link(port, args.session)
                elif args.live:
                    exchange(port, "LIVE", f"Q LIVE {args.session}")
    except UnicodeError:
        parser.exit(1, "Provisioning input must be ASCII.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except (SerialException, OSError):
        parser.exit(1, "Could not access the requested serial port or CA file.\n")
    if fields is not None and args.check:
        print("Badge verified the test receipt. Provisioning cleared.")
    elif fields is not None and args.live:
        print("Live Q&A open for five minutes. Press + to record. A pause, another + or the 20-second limit sends. Press - to cancel during recording.")
    else:
        print("Badge provisioning cleared." if fields is None else "Badge provisioned for the selected venue session.")


if __name__ == "__main__":
    main()
