"""Opt-in test of the Windows app and an isolated stage on the default port."""
import asyncio
from collections import Counter
import os
from pathlib import Path
import subprocess
import sys

import pytest
import uvicorn

from pilot.link import listener
from test_pilot import bearer, checked, rig
from test_stage import packet
from test_stage_service import configured


@pytest.mark.skipif(sys.platform != "win32" or not os.getenv("EDITH_ROOM_EXE"),
                    reason="requires a packaged Windows build and unused loopback port 8781")
@pytest.mark.parametrize("size", [30, 50])
def test_paste_token_and_start_question_board(configured, rig, size):
    client, admin, _ = rig
    base = "/venue/v1/events"
    token = checked(client.post(base, headers=admin, json={"event_id": "field", "name": "Rehearsal"}),
                    201)["operator_token"]
    op = bearer(token)
    roster = "external_id,name,delivery_email\n" + "".join(
        f"guest-{n},Guest {n},guest{n}@example.test\n" for n in range(size))
    checked(client.post(base + "/field/roster/import", headers=op,
                        json={"operation_id": "synthetic", "csv": roster}))
    service = configured[0]
    room = service.room
    room.detach("test")
    room.reader = lambda _: "Where is lunch?"
    posted = Counter()

    def question(user):
        room.receive(user, b"BOARD 1")
        for _ in range(10):
            room.receive(user, packet(b"B"))
        for _ in range(3):
            room.receive(user, b"POST 1")

    def notify(user, message):
        if message == "BOARDONLY":
            asyncio.get_running_loop().call_soon(question, user)
        elif message == "POSTED 1":
            posted[user] += 1

    for n in range(size):
        result = checked(client.post(base + "/field/assignments", headers=op, json={
            "operation_id": f"issue-badge-{n}", "registrant_id": f"guest-{n}", "device_id": f"badge-{n}",
        }), 201)
        user = result["package"]["assignment_id"]
        room.attach(user, lambda msg, user=user: notify(user, msg))

    service.eligible = True
    script = Path(__file__).resolve().parents[2] / "desktop" / "check_sample.ps1"
    config = uvicorn.Config(client.app, lifespan="off", access_log=False, proxy_headers=False, log_level="error")
    # Bind before starting the window. An occupied port must fail without
    # sending the disposable event's credential to an existing service.
    with listener(config, "127.0.0.1", 8781):
        subprocess.run(["powershell.exe", "-NonInteractive", "-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-File", str(script), "-Binary", os.environ["EDITH_ROOM_EXE"], "-SyntheticSize", str(size)],
                       input=token + "\n", text=True, check=True, timeout=150)
    assert len(posted) == size and set(posted.values()) == {1}
    assert not room.open and not room.cards and not room.output.frames
