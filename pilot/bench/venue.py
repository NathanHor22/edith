"""Launch two successive hidden viewers against one independent synthetic venue."""
import argparse
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading
import time

import httpx
import uvicorn
from desktop.venue import open_viewer
from edith_venue.config import Settings
from pilot.launcher import create_app
from pilot.link import LOCAL, listener
from pilot.trial import create_trial_event, assign_badge, EVENT
from pilot.usb_desk import heartbeat


def run(binary, spread=False):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        # Background timer options differ from the live desk. WebView2 needs
        # a separate profile when both run on the same Windows account.
        os.environ["WEBVIEW2_USER_DATA_FOLDER"] = str(Path(os.environ["LOCALAPPDATA"]) / "EDITH/venue-check")
        settings = Settings(database_path=str(root / "venue.db"), master_secret=secrets.token_bytes(32),
                            admin_token=secrets.token_urlsafe(32))
        app = create_app(settings, root / "voice.db")
        config = uvicorn.Config(app, access_log=False, proxy_headers=False, log_level="error")
        with listener(config, LOCAL, 0) as port:
            store = app.state.voice_store
            url = f"http://{LOCAL}:{port}"
            with httpx.Client(base_url=url, trust_env=False) as client:
                staff = create_trial_event(client, settings.admin_token)
                badge = assign_badge(client, staff, "test-unit", name="Synthetic")
                heartbeat(store, badge)
                if spread:
                    client.post(f"/voice/v1/events/{EVENT}/sessions",
                                headers={"Authorization": "Bearer " + staff},
                                json={"room": "main", "instant": True, "window_seconds": 360,
                                      "operation": "rolling"}).raise_for_status()
                done = threading.Event()
                commits = []

                def publish():
                    while not done.wait(.08):
                        session = heartbeat(store, badge)
                        if not session or commits:
                            continue
                        started = time.monotonic()
                        # 450 independent arrivals over five minutes and a final rush.
                        batches = ([(i, i) for i in range(1, 451)] + [(451, 500)]
                                   if spread else [(1, 490), (491, 500)])
                        for first, last in batches:
                            if spread:
                                due = started + (first - 1) * 300 / 450
                                if done.wait(max(0, due - time.monotonic())):
                                    return
                                heartbeat(store, badge)
                            with store.transaction(write=True) as db:
                                db.executemany("""INSERT INTO questions
                                    (session, device, id, digest, received, shard, state, approved_text, group_id)
                                    VALUES (?, ?, 'one', ?, ?, 0, 'approved', ?, ?)""",
                                    [(session["id"], f"test-{i}", str(i), time.time() + i / 1000,
                                      f"Question {i}?", str(i)) for i in range(first, last + 1)])
                            commits.append(time.time_ns() // 1000000)
                            if not spread:
                                done.wait(.25)

                thread = threading.Thread(target=publish)
                thread.start()
                try:
                    for turn in range(2):
                        child = open_viewer(binary, url, EVENT, staff, capture=True)
                        try:
                            output, _ = child.communicate(timeout=360 if spread else 60)
                        except Exception:
                            child.kill()
                            child.wait()
                            raise
                        assert child.returncode == 0
                        report = next(json.loads(s[7:]) for s in output.splitlines() if s.startswith(b"REPORT "))
                        assert "failed" not in report, report
                        assert report["list"]["n"] == 100
                        if not turn:
                            print("Last service commit to observed 500 rows (ms)", report["first"] - commits[-1])
                            if spread:
                                delays = sorted(at - commits[int(count)-1] for count, at in report["arrivals"].items()
                                                if 10 <= int(count) <= 450)
                                assert len(delays) > 400
                                print("Commit to DOM observation, samples, median, p95, max (ms)",
                                      len(delays), delays[len(delays)//2], delays[int(.95*len(delays))], delays[-1])
                        with store.transaction() as db:
                            assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
                            assert db.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 500
                        print("Viewer", turn + 1, "closed. Original venue session retained 500 rows.")
                finally:
                    done.set()
                    thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Build with the rehearsal feature")
    parser.add_argument("--spread", action="store_true")
    args = parser.parse_args()
    run(args.binary, args.spread)
