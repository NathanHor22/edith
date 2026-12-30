"""Private parent/child protocol for the Windows app. Standard output is the handshake only."""
import argparse
from contextlib import redirect_stdout
import json
import os
import sys


def serve():
    from pilot import usb_desk
    if sys.stdin.readline().strip() != "start":
        return
    pipe = sys.stdout
    os.environ.setdefault("EDITH_VOICE_HOTWORDS", "Edith, badge, Wi-Fi")

    def ready(url, operator):
        print(json.dumps({"url": url, "event": usb_desk.EVENT, "token": operator}), file=pipe, flush=True)
        # Stop on graceful shutdown or EOF if the supervisor exits.
        sys.stdin.readline()

    with redirect_stdout(sys.stderr):
        args = usb_desk.arguments(argparse.ArgumentParser())
        usb_desk.run(args, ready)


if __name__ == "__main__":
    serve()
