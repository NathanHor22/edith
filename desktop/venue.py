"""Launch an EDITH viewer on the venue PC with credentials supplied by the operator."""
import argparse
from getpass import getpass
import json
from pathlib import Path
import subprocess


def open_viewer(binary, url, event, token, *, capture=False, personal=False):
    # The venue and its GPU worker have independent lifetimes. Only the viewer
    # receives the operator credential, via stdin rather than a command line.
    process = subprocess.Popen([str(binary.resolve()), "--personal" if personal else "--venue"], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE if capture else None)
    try:
        process.stdin.write(json.dumps({"url": url, "event": event, "token": token}).encode())
    finally:
        process.stdin.close()
        process.stdin = None
    return process


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("event")
    parser.add_argument("--personal", action="store_true", help="Use an assignment credential for private review")
    parser.add_argument("--port", type=int, default=8781)
    args = parser.parse_args()
    if not 0 < args.port < 65536:
        parser.error("Choose a valid venue port")
    open_viewer(args.binary, f"http://127.0.0.1:{args.port}", args.event,
                getpass("Device token > " if args.personal else "Operator token > "), personal=args.personal)
