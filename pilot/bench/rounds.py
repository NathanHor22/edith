"""Replay two hours of round changes against one synthetic room using a controlled venue clock."""
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

import httpx
from playwright.sync_api import expect, sync_playwright
import uvicorn

from edith_venue.config import Settings
from pilot.launcher import create_app
from pilot.link import listener, LOCAL
from pilot.trial import EVENT, assign_badge, bearer, create_trial_event
from pilot.usb_desk import heartbeat


def run(root):
    now = time.time()
    settings = Settings(database_path=str(root / "venue.db"), master_secret=secrets.token_bytes(32),
                        admin_token=secrets.token_urlsafe(32))
    app = create_app(settings, root / "voice.db", clock=lambda: now)
    config = uvicorn.Config(app, access_log=False, proxy_headers=False, log_level="error")
    with listener(config, LOCAL, 0) as port, sync_playwright() as driver:
        url = f"http://{LOCAL}:{port}"
        store = app.state.voice_store
        browser = driver.chromium.launch(channel="msedge" if sys.platform == "win32" else None, headless=True,
            env={k: v for k, v in os.environ.items() if not k.startswith(("EDITH_", "AGORA_", "OPENAI_"))})
        page = browser.new_page(permissions=[], service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(error))
        with httpx.Client(base_url=url, trust_env=False) as client:
            staff = create_trial_event(client, settings.admin_token)
            badge = assign_badge(client, staff, "simulator")
            heartbeat(store, badge)
            page.goto(url + "/fleet")
            page.fill("#event", EVENT)
            page.fill("#token", staff)
            page.click("#enter")
            expect(page.locator(".host")).to_be_visible()
            for i in range(61):
                heartbeat(store, badge)
                body = {"room": "main", "instant": True, "window_seconds": 60,
                        "upload_grace_seconds": 45, "operation": f"round-{i}"}

                def open_session():
                    return client.post(f"/voice/v1/events/{EVENT}/sessions", headers=bearer(staff),
                                       json=body).raise_for_status().json()["id"]

                sid = open_session()
                assert open_session() == sid
                with store.transaction(write=True) as db:
                    db.executemany("""INSERT INTO questions
                        (session, device, id, digest, received, shard, state, approved_text, group_id)
                        VALUES (?, ?, 'one', ?, ?, 0, 'approved', ?, ?)""",
                        [(sid, f"test-{j}", str(j), now + j / 1000, f"Round {i} question {j}?", str(j))
                         for j in range(1, 501)])
                now += 1
                # Exercise the existing recovery path when a background board comes back.
                page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                expect(page.locator(".current .question span")).to_have_text(f"Round {i} question 500?")
                expect(page.locator(".open-index")).to_have_text("All 500 questions")
                assert page.locator("#groups li").count() <= 14
                assert not page.locator("dialog[open]").count()
                if i % 10 == 0:
                    page.locator(".current .question").click()
                now += 119
                if i % 10 == 0:
                    print(f"Minute {i*2}, one 500-question room, {page.locator('*').count()} elements")
            assert not errors, errors
            with store.transaction() as db:
                assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 61
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder))
