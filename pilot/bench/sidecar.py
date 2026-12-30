"""Test-only local service for the hidden Rust harness. Never touches USB."""
import json
import os
import sys

from pilot import usb_desk
from pilot.bench.desktop import fixture
from pilot.sidecar import wait_for_exit


if __name__ == "__main__" and sys.stdin.readline().strip() == "start":
    sys.argv = ["benchmark", "--model", os.getenv("EDITH_BENCH_MODEL", "mock"),
                "--device", os.getenv("EDITH_BENCH_DEVICE", "cpu"), "--known-badge", "fake", "Test"]

    def ready(url, operator):
        print(json.dumps({"url": url, "event": usb_desk.EVENT, "token": operator}), flush=True)
        wait_for_exit()

    usb_desk.run(fixture(usb_desk), ready)
