"""Exercise the real streaming transport and a separate worker connection."""
import asyncio
import io
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import sys
import time
import wave
from contextlib import closing, contextmanager
from threading import Thread

import httpx
import pytest
import uvicorn
from fastapi import HTTPException

from edith_voice import VoiceStore, create_app, rehearsal
from edith_voice.live import changes_since, snapshot
from edith_voice.rojak import RojakWhisper
from edith_voice.worker import work_one
from edith_voice.writes import BadgeWrites

ADMIN = "synthetic-admin-" + "x" * 24
SCREEN = "synthetic-screen-" + "y" * 24
STAFF = {"Authorization": "Bearer " + ADMIN}
VIEW = {"Authorization": "Bearer " + SCREEN}


def test_compact_board_only_extends_an_unchanged_suffix():
    rows = [{"text": str(i), "count": 1, "names": ["Guest"]} for i in range(500)]
    before = {"published": 498, "groups": rows[2:]}
    after = {"published": 500, "groups": rows}
    assert changes_since({}, after, True) == after
    assert changes_since(before, after, False) == after
    delta = changes_since(before, after, True)
    assert delta == {"previous": 498, "published": 500, "prepend": rows[:2]}
    assert len(json.dumps(delta)) < len(json.dumps(after)) / 100
    assert changes_since(after, after, True) == {}
    repeat = {"published": 501, "groups": [dict(rows[-1], count=2)] + rows[:-1]}
    assert changes_since(after, repeat, True) == repeat
    assert changes_since(before, repeat, True) == repeat
    assert changes_since(after, {"groups": [], "published": 0}, True)["groups"] == []


@contextmanager
def serve(app):
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline
                time.sleep(0.01)
            with httpx.Client(base_url=f"http://127.0.0.1:{sock.getsockname()[1]}", timeout=3, trust_env=False) as client:
                yield client
        finally:
            server.should_exit = True
            thread.join(5)
            assert not thread.is_alive()


@pytest.fixture
def venue(tmp_path):
    path = tmp_path / "venue.db"
    with closing(VoiceStore(path)) as store, closing(VoiceStore(path)) as worker:
        app = create_app(store, staff_token={"demo": ADMIN, "other": "z" * 30}, screen_token={"demo": SCREEN})
        with serve(app) as client:
            yield client, worker


def open_room(client):
    result = client.post("/v1/events/demo/sessions", headers=STAFF,
                         json={"room": "hall", "operation": "one"})
    assert result.status_code == 200
    return result.json()["id"]


def test_rolling_session_timing_and_replay(venue):
    client, _ = venue
    endpoint = "/v1/events/demo/sessions"
    body = {"room": "hall", "operation": "one", "window_seconds": 360, "upload_grace_seconds": 45}
    session = client.post(endpoint, headers=STAFF, json=body).raise_for_status().json()
    assert session["deadline"] - session["opens"] == 360
    assert session["finish"] - session["deadline"] == 45
    assert client.post(endpoint, headers=STAFF, json=body).json() == session
    for value, code in [(60, 409), (59, 422), (3601, 422), ("360", 422)]:
        assert client.post(endpoint, headers=STAFF, json={**body, "window_seconds": value}).status_code == code


def test_speaker_sees_new_drafts_behind_backlog_without_badge_ids(venue):
    client, worker = venue
    sid = open_room(client)
    url = f"/v1/sessions/{sid}/live?view=speaker"
    assert client.get(url, headers=VIEW).status_code == 401
    enqueue(worker, sid, 25)
    with worker.transaction(write=True) as db:
        db.execute("UPDATE questions SET state='review', transcript='question '||received, alternative='secret'")
        db.execute("UPDATE questions SET state='rejected' WHERE received=23")
        db.execute("UPDATE questions SET state='approved', approved_text='edited' WHERE received=22")
    with client.stream("GET", url, headers=STAFF) as response:
        line = next(response.iter_lines())
        frame = json.loads(line)
        assert "private-badge" not in line and "secret" not in line
        assert "question 23" not in line and "question 22" not in line
        assert len(frame["feed"]) == 24 and "queue" not in frame
        assert frame["feed"][:2] == [{"text": "question 24.0", "approved": False},
                                     {"text": "edited", "approved": True}]
    with worker.transaction() as db:
        public = snapshot(db, sid, False)
        assert "feed" not in public and public["groups"] == [{"text": "edited", "count": 1}]


def enqueue(store, sid, count=1):
    with store.transaction(write=True) as db:
        for i in range(count):
            db.execute("""INSERT INTO questions(session,device,id,digest,audio,received,shard)
                          VALUES (?,?,'q1','private-digest',?,?,0)""",
                       (sid, f"private-badge-{i}", b"private-audio", i))


def test_upgrading_a_private_session_does_not_show_existing_or_pending_speech(tmp_path):
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE sessions(id TEXT PRIMARY KEY, event TEXT, room TEXT, opens REAL, deadline REAL,
                                  finish REAL, operation TEXT, UNIQUE(event, operation));
            INSERT INTO sessions VALUES ('old','demo','hall',1,61,81,'open');
        """)
    with closing(VoiceStore(path)) as worker:
        enqueue(worker, "old", 2)
        with worker.transaction(write=True) as db:
            db.execute("UPDATE questions SET state='review', transcript='Private' WHERE received=0")
        assert work_one(worker, lambda _: "Pending before upgrade")
        with worker.transaction() as db:
            assert db.execute("SELECT instant FROM sessions WHERE id='old'").fetchone()[0] == 0
            assert snapshot(db, "old", False)["groups"] == []
            assert snapshot(db, "old", True)["pending"] == 2


def test_instant_session_shows_only_final_text_and_merges_repeats(venue):
    client, worker = venue
    endpoint = "/v1/events/demo/sessions"
    request = {"room": "stage", "operation": "event", "instant": True}
    sid = client.post(endpoint, headers=STAFF, json=request).raise_for_status().json()["id"]
    assert client.post(endpoint, headers=STAFF, json=request).json()["id"] == sid
    assert client.post(endpoint, headers=STAFF, json={**request, "instant": False}).status_code == 409
    enqueue(worker, sid, 5)
    first = "Does it work without Wi-Fi?"
    second = "Does it work with Wi-Fi?"
    for question in (first, second, first.upper(), " ", "How much is it?"):
        assert work_one(worker, lambda _: question, max_attempts=1)
    path = f"/v1/sessions/{sid}/live"
    for view, headers in (("stage", VIEW), ("board", STAFF)):
        with client.stream("GET", path + "?view=" + view, headers=headers) as response:
            frame = json.loads(next(response.iter_lines()))
        assert frame["groups"] == [{"text": "How much is it?", "count": 1},
                                   {"text": first, "count": 2}, {"text": second, "count": 1}]
        assert frame["transcribing"] == 0 and frame["published"] == 4
        assert "private" not in str(frame) and "queue" not in frame
    assert client.get(path + "?view=board", headers=VIEW).status_code == 401
    with worker.transaction() as db:
        assert db.execute("SELECT count(*) FROM reviews").fetchone()[0] == 0


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_rehearsal_keeps_focus_and_groups_questions_on_a_phone(monkeypatch):
    from playwright.sync_api import sync_playwright, expect

    monkeypatch.delenv("EDITH_REHEARSAL_CLIPS", raising=False)
    monkeypatch.delenv("EDITH_REHEARSAL_MODEL", raising=False)
    with serve(rehearsal.app()) as client, sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge" if sys.platform == "win32" else None)
        page = browser.new_page(viewport={"width": 320, "height": 640}, reduced_motion="reduce")
        starts = []
        page.on("request", lambda r: starts.append(r.post_data_json["replay"]) if r.url.endswith("/practice") else None)
        page.goto(str(client.base_url.join("/rehearsal")))
        replay = page.locator(".replay")
        expect(page.locator(".question")).to_have_count(3)
        replay.press("Enter")
        expect(replay).to_be_disabled()
        expect(replay).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.locator(".current .question span")).to_have_text(rehearsal.BATTERY)
        expect(replay).to_be_enabled(timeout=12000)
        expect(page.locator(".current .question span")).to_have_text(rehearsal.BATTERY)
        expect(replay).to_be_focused()
        expect(page.locator(".current .frequency")).to_have_text("Asked 4 times")
        expect(page.locator(".earlier .question span")).to_have_text([rehearsal.SAMPLES[5], rehearsal.WIFI])
        expect(page.locator(".earlier .frequency")).to_have_text(["Asked once", "Asked 2 times"])
        assert starts == [False, True]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_default_live_dashboard_updates_without_review_or_other_windows(venue):
    from playwright.sync_api import sync_playwright, expect

    client, worker = venue
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel="msedge" if sys.platform == "win32" else None,
            args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))})
        page = browser.new_page(viewport={"width": 360, "height": 740})
        requests = []
        page.on("request", lambda req: requests.append(req.url))
        page.goto(str(client.base_url.join("/live")))
        expect(page.locator("#mode")).to_have_count(0)
        page.fill("#event", "demo")
        page.fill("#hall", "Studio")
        page.fill("#key", ADMIN)
        with page.expect_response(lambda r: r.url.endswith("/sessions")) as opened:
            page.click("#enter")
        sid = opened.value.json()["id"]
        expect(page.locator("#display")).to_be_visible()
        expect(page.locator(".waiting")).to_contain_text("Press + on your badge and speak.")
        count = 500 if os.getenv("EDITH_VOICE_FULL_BURST") == "1" else 5
        enqueue(worker, sid, count)
        expect(page.locator("#status")).to_contain_text("Transcribing")
        assert work_one(worker, lambda _: "When does the event start?")
        expect(page.locator(".question span")).to_have_text("When does the event start?")
        for i in range(1, count):
            assert work_one(worker, lambda _: "Where is room " + str(i % 4) + "?")
        expect(page.locator("#status")).to_have_text("Live")
        expect(page.locator(".question")).to_have_count(5)
        expect(page.locator(".question span").first).to_have_text("Where is room " + str((count - 1) % 4) + "?")
        expect(page.locator(".current h2")).to_have_text("Latest question")
        expect(page.locator(".earlier .question")).to_have_count(4)
        if count == 500:
            expect(page.locator(".current .frequency")).to_have_text("Asked 125 times")
        else:
            expect(page.locator(".frequency")).to_have_text(["Asked once"] * count)
        assert page.locator(".question").evaluate_all(
            "rows => rows.reduce((n,r) => n + Number(r.querySelector('.frequency b')?.textContent ?? 1), 0)") == count
        assert not page.locator("button, textarea, #queue, #tools, #mode").count()
        assert not any(url.endswith(("/review", "/audio")) for url in requests)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert len(browser.contexts) == len(page.context.pages) == 1
        browser.close()


def test_group_suggestion_is_private_and_join_preserves_wording_and_receipts(venue):
    client, worker = venue
    sid = open_room(client)
    enqueue(worker, sid, 4)
    texts = ["How much would the event ticket cost?", "What is the cost of the event ticket?",
             "What is the cost of the RM100 event ticket?", "Can we not ask about event ticket cost?"]
    for text in texts:
        assert work_one(worker, lambda _: text)
    path = f"/v1/sessions/{sid}/questions"
    first = dict(device="private-badge-1", decision="approve", operation="first", separate=True)
    assert client.post(f"{path}/q1/review", headers=STAFF, json=first).is_success
    suggestion_path = f"{path}/private-badge-0/q1/suggestion"
    assert client.get(suggestion_path, headers=VIEW).status_code == 401
    result = client.get(suggestion_path, headers=STAFF)
    assert result.headers["Cache-Control"] == "no-store"
    suggestion = result.json()["suggestion"]
    assert suggestion["representative"] == texts[1]
    for index in (2, 3):
        assert client.get(f"{path}/private-badge-{index}/q1/suggestion", headers=STAFF).json() == {
            "suggestion": None,
        }

    join = dict(device="private-badge-0", decision="approve", operation="join",
                group=suggestion["group"], representative=texts[1], text=texts[0])
    stale = {**join, "representative": "Old wording"}
    assert client.post(f"{path}/q1/review", headers=STAFF, json=stale).status_code == 409
    assert client.post(f"{path}/q1/review", headers=STAFF, json={**join, "text": "RM300?"}).status_code == 409
    for _ in range(2):
        assert client.post(f"{path}/q1/review", headers=STAFF, json=join).is_success
    with worker.transaction() as db:
        public = snapshot(db, sid, False)
        assert public == {"published": 2, "groups": [{"text": texts[1], "count": 2}]}
        rows = db.execute("SELECT transcript,approved_text,audio,digest FROM questions ORDER BY received").fetchall()
        assert [(row["transcript"], row["approved_text"]) for row in rows] == [
            (texts[0], texts[0]), (texts[1], texts[1]), (texts[2], None), (texts[3], None),
        ]
        assert all(row["audio"] == b"private-audio" and row["digest"] == "private-digest" for row in rows)
        assert db.execute("SELECT count(*) FROM reviews WHERE operation='join'").fetchone()[0] == 1


def test_private_burst_checks_each_receipt_and_preserves_duplicates(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    from display import check_private

    rows = [dict(device=f"badge-{i}", id="q1", digest=str(i), received=i, shard=i % 5,
                 attempts=1, state="review", transcript=f"Test {i // 2}") for i in range(25)]
    receipts = [dict(session="room", id="q1", sha256=str(i), received=i, shard=i % 5) for i in range(25)]
    feed = [row["transcript"] for row in reversed(rows)]
    editors = [[row["device"], "q1", row["transcript"]] for row in rows[:20]]
    check_private(rows, "room", receipts, feed, editors)
    for wrong in (receipts[::-1], receipts[:-1], receipts[:24] + receipts[:1]):
        with pytest.raises(RuntimeError, match="receipt"):
            check_private(rows, "room", wrong, feed, editors)
    with pytest.raises(RuntimeError, match="Speaker"):
        check_private(rows, "room", receipts, feed[:1] + feed[2:], editors)
    with pytest.raises(RuntimeError, match="Moderator"):
        check_private(rows, "room", receipts, feed, editors[::-1])


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1" or os.getenv("EDITH_VOICE_FULL_BURST") != "1",
                    reason="requires the local browser and full burst flags")
def test_react_review_pages_publish_every_synthetic_row(venue, monkeypatch):
    # Exercise the benchmark against more than one 20-editor window. All
    # transcripts are ready before review. This does not measure inference.
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    from display import report_all, screens
    from edith_voice.store import receipt

    client, worker = venue
    sid = open_room(client)

    async def exercise():
        async with screens(str(client.base_url).rstrip("/"), sid, ADMIN, SCREEN, measure_all=True) as pages:
            then = time.time()
            with worker.transaction(write=True) as db:
                for i in range(500):
                    db.execute("""INSERT INTO questions
                        (session,device,id,digest,received,shard,attempts,state,transcript)
                        VALUES (?,?,'q1',?,?,?,1,'review','A sample panel question')""",
                        (sid, f"badge-{i}", str(i), time.time(), i % 5))
                receipts = [receipt(row) for row in db.execute("SELECT * FROM questions ORDER BY received")]
            await report_all(pages, receipts, [then] * 500)

    asyncio.run(exercise())


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_private_burst_keeps_three_views_consistent(venue, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    from display import report_private, screens
    from edith_voice.store import receipt

    client, worker = venue
    sid = open_room(client)

    async def exercise():
        async with screens(str(client.base_url).rstrip("/"), sid, ADMIN, SCREEN, private=True) as pages:
            now = time.time()
            with worker.transaction(write=True) as db:
                for i in range(23):
                    db.execute("""INSERT INTO questions
                        (session,device,id,digest,received,shard,attempts,state,transcript)
                        VALUES (?,?,'q1',?,?,0,1,'review',?)""",
                               (sid, f"badge-{i}", str(i), now + i / 100000, f"Hidden test {i % 3}"))
                receipts = [receipt(row) for row in db.execute("SELECT * FROM questions ORDER BY received")]
            await report_private(pages, worker.path, sid, receipts, now * 1000)
            await pages[1].evaluate("""() => {
                const row = document.createElement("div");
                row.className = "question";
                document.getElementById("groups").append(row);
                row.remove();
            }""")
            with pytest.raises(RuntimeError, match="projector"):
                await report_private(pages, worker.path, sid, receipts, now * 1000)

    asyncio.run(exercise())
    output = capsys.readouterr().out
    assert "23 private drafts, 20 editors" in output and "Hidden test" not in output


def test_projection_keeps_distinct_amounts_and_technical_terms(venue):
    client, worker = venue
    sid = open_room(client)
    texts = ["Cost -5?", "Cost 5?", "Cost .5?", "Cost  5！", "Use C++?", "Use C#?", "Use C?"]
    enqueue(worker, sid, len(texts))
    for i, text in enumerate(texts):
        assert work_one(worker, lambda _: text)
        body = {"device": f"private-badge-{i}", "operation": f"approve-{i}", "decision": "approve"}
        client.post(f"/v1/sessions/{sid}/questions/q1/review", headers=STAFF, json=body).raise_for_status()
    with worker.transaction() as db:
        groups = snapshot(db, sid, False)["groups"]
    assert {row["text"]: row["count"] for row in groups} == {
        "Cost -5?": 1, "Cost 5?": 2, "Cost .5?": 1, "Use C++?": 1, "Use C#?": 1, "Use C?": 1}


def test_stage_counters_private_queue_and_resync(venue):
    client, worker = venue
    sid = open_room(client)
    url = f"/v1/sessions/{sid}/live"
    with client.stream("GET", url, headers=VIEW) as projection, \
            client.stream("GET", url + "?view=moderator", headers=STAFF) as panel:
        assert projection.headers["cache-control"] == "no-store"
        assert projection.headers["x-accel-buffering"] == "no"
        public = projection.iter_lines()
        private = panel.iter_lines()

        def stage():
            line = next(public)
            assert "private" not in line and "queue" not in line and "received" not in line
            return json.loads(line)

        first = stage()
        assert first["type"] == "snapshot" and first["groups"] == [] and first["published"] == 0
        assert json.loads(next(private))["queue"] == []
        enqueue(worker, sid, 2)
        queued = json.loads(next(private))
        assert queued["received"] == queued["transcribing"] == 2
        assert work_one(worker, lambda _: "private first draft")
        result = json.loads(next(private))
        assert result["queue"] == [{"device": "private-badge-0", "id": "q1", "text": "private first draft"}]
        assert work_one(worker, lambda _: "private second draft")
        assert json.loads(next(private))["pending"] == 2
        for i in range(2):
            body = {"device": f"private-badge-{i}", "operation": f"publish-{i}",
                    "decision": "approve", "text": "Approved question"}
            for _ in range(2):
                assert client.post(f"/v1/sessions/{sid}/questions/q1/review", headers=STAFF, json=body).is_success
            assert stage()["groups"] == [{"text": "Approved question", "count": i + 1}]

    with client.stream("GET", url, headers=VIEW) as projection:
        updates = projection.iter_lines()
        first = json.loads(next(updates))
        assert first["type"] == "snapshot" and "received" not in first and first["published"] == 2
        assert first["groups"] == [{"text": "Approved question", "count": 2}]
        body = {"device": "private-badge-0", "operation": "unpublish", "decision": "reject"}
        assert client.post(f"/v1/sessions/{sid}/questions/q1/review", headers=STAFF, json=body).is_success
        assert json.loads(next(updates))["published"] == 1
        worker.purge(audio_ttl=0, record_ttl=-200)
        assert json.loads(next(updates)) == {"type": "closed"}


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_battery_trial_calculates_locally_and_clears_both_boards(venue):
    from playwright.sync_api import expect, sync_playwright

    client, _ = venue
    assert client.get("/fleet").status_code == 404
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel="msedge" if sys.platform == "win32" else None, headless=True,
            args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))})
        page = browser.new_page(viewport={"width": 360, "height": 760})
        page.goto(str(client.base_url.join("/battery")))
        expect(page.locator("#budget")).to_have_text("800 mAh")
        expect(page.locator("#limit")).to_have_text("66.7 mA")
        requests = []
        page.on("request", lambda req: requests.append(req.url))
        for board, currents in enumerate(((60, 80, 40, 120), (75, 75, 75, 75))):
            for i, current in enumerate(currents):
                page.fill(f"#v{board}{i}", str(current))
        expect(page.locator("#result0")).to_have_text("800 mAh · Pass")
        expect(page.locator("#result1")).to_have_text("900 mAh · Over")
        expect(page.locator("#note")).to_contain_text("100 mAh less")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.fill("#capacity", "0")
        expect(page.locator("#budget")).to_have_text("—")
        page.fill("#capacity", "2000")
        expect(page.locator("#result1")).to_have_text("900 mAh · Pass")
        page.click("#clear")
        expect(page.locator("#result0")).to_have_text("Awaiting data")
        expect(page.locator("#result1")).to_have_text("Awaiting data")
        assert not requests
        browser.close()


def test_live_credential_scope_and_page(venue):
    client, store = venue
    sid = open_room(client)
    url = f"/v1/sessions/{sid}/live"
    page = client.get("/live")
    assert page.status_code == 200 and ADMIN not in page.text and SCREEN not in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert client.get("/live.js").status_code == client.get("/live.css").status_code == 200
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"Authorization": "Bearer " + "z" * 30}).status_code == 401
    assert client.get(url + "?view=moderator", headers=VIEW).status_code == 401
    assert client.get(url + "?view=bad", headers=VIEW).status_code == 422
    assert client.get("/v1/events/demo/moderation", headers=VIEW).status_code == 401
    assert client.post(f"/v1/sessions/{sid}/questions/q1/review", headers=VIEW,
                       json={"operation": "one", "device": "bad", "decision": "approve"}).status_code == 401
    with pytest.raises(ValueError):
        create_app(store, staff_token=ADMIN, screen_token=ADMIN)


def test_bounded_moderator_window_and_independent_session(venue):
    client, store = venue
    sid = open_room(client)
    enqueue(store, sid, 23)
    with store.transaction(write=True) as db:
        db.execute("UPDATE questions SET state='review', transcript='draft' WHERE session=?", (sid,))
        result = snapshot(db, sid, True)
        assert result["pending"] == 23 and len(result["queue"]) == 20
        assert snapshot(db, sid, False) == {"groups": [], "published": 0}
        assert snapshot(db, "other", True)["pending"] == 0


def test_commit_isolation_and_no_early_success(tmp_path):
    with closing(VoiceStore(tmp_path / "test.db")) as store:
        write = BadgeWrites(store)

        def save(name, failure=None):
            def op(db):
                db.execute("INSERT INTO reviews VALUES ('demo',?,'body')", (name,))
                if failure:
                    raise failure
                return name
            return op

        async def exercise():
            results = await asyncio.gather(write(save("yes")), write(save("no", HTTPException(409))),
                                           write(save("also")), return_exceptions=True)
            assert results[0] == "yes" and results[2] == "also"
            assert results[1].status_code == 409
            failed = await asyncio.gather(write(save("bad")), write(save("error", OSError("disk"))),
                                          return_exceptions=True)
            assert all(isinstance(outcome, OSError) for outcome in failed)
            assert await write(save("next")) == "next"

        asyncio.run(exercise())
        with store.transaction() as db:
            assert {r[0] for r in db.execute("SELECT operation FROM reviews")} == {"yes", "also", "next"}


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_only_speaker_can_read_preview_and_cannot_publish_it(venue, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    from display import screens

    client, worker = venue
    sid = open_room(client)
    enqueue(worker, sid)

    async def exercise():
        async with screens(str(client.base_url).rstrip("/"), sid, ADMIN, SCREEN, private=True) as pages:
            moderator, stage, speaker = pages
            with worker.transaction(write=True) as db:
                db.execute("""UPDATE questions SET state='working', preview='First reading',
                              work_token='active', work_until=?""", (time.time() + 60,))
            await speaker.locator(".preview b").wait_for(timeout=5000)
            assert await speaker.locator(".preview b").inner_text() == "Checking"
            assert await speaker.locator(".question span").all_text_contents() == ["First reading"]
            assert not await moderator.locator("textarea").count()
            body = {"device": "private-badge-0", "operation": "early", "decision": "approve", "text": "guess"}
            path = f"/v1/sessions/{sid}/questions/q1/review"
            assert client.post(path, headers=STAFF, json=body).status_code == 409
            assert "First reading" not in client.get("/v1/events/demo/moderation", headers=STAFF).text
            with worker.transaction(write=True) as db:
                db.execute("""UPDATE questions SET state='review', transcript='Final reading',
                              preview=NULL,work_token=NULL,work_until=NULL""")
            await speaker.locator(".preview").wait_for(state="detached", timeout=5000)
            await moderator.locator("textarea").wait_for(timeout=5000)
            assert await speaker.locator(".question span").all_text_contents() == ["Final reading"]
            assert await moderator.locator("textarea").input_value() == "Final reading"
            assert not await stage.evaluate("measure.leaked")
            state = await speaker.evaluate("measure")
            assert len(state["times"]) == len(state["complete"]) == 1
            assert state["times"][0] < state["complete"][0]

    asyncio.run(exercise())


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_browser_publication_and_reconnect(venue, tmp_path):
    from playwright.sync_api import sync_playwright, expect

    client, worker = venue
    errors = []
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel="msedge" if sys.platform == "win32" else None, headless=True,
            args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))})
        staff = browser.new_page(viewport={"width": 1120, "height": 760})
        stage = browser.new_page(viewport={"width": 1280, "height": 720})
        for page in [staff, stage]:
            page.on("pageerror", lambda error: errors.append(error))
            page.set_default_timeout(6000)
        staff.goto(str(client.base_url.join("/live?review")))
        staff.select_option("#mode", "open")
        staff.select_option("#duration", "360")
        staff.fill("#event", "demo")
        staff.fill("#hall", "Auditorium")
        staff.fill("#key", ADMIN)
        staff.click("#enter")
        expect(staff.locator("#display")).to_be_visible()
        sid = staff.inner_text("#session")
        stage.goto(staff.locator("#link").evaluate("el => el.href"))
        expect(stage.locator("#sid")).to_have_value(sid)
        stage.fill("#key", SCREEN)
        stage.click("#enter")
        expect(stage.locator("#display")).to_be_visible()
        enqueue(worker, sid, 2)
        expect(staff.locator("#received")).to_have_text("2")
        expect(stage.locator("#received")).to_be_hidden()
        expect(stage.locator("#approved")).to_have_text("0")
        data = io.BytesIO()
        with wave.open(data, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", ""))
            wav.writeframes(bytes(96000))
        with worker.transaction(write=True) as db:
            db.execute("UPDATE questions SET audio=?", (data.getvalue(),))
        rojak = RojakWhisper(lambda _: "A private reading", lambda _: "这个系统 boleh offline tak?")
        assert work_one(worker, rojak)
        editor = staff.locator("textarea").first
        expect(editor).to_have_value("这个系统 boleh offline tak?")
        staff.get_by_text("Swap drafts", exact=True).click()
        expect(editor).to_have_value("A private reading")
        expect(staff.locator(".alternative p")).to_have_text("这个系统 boleh offline tak?")
        with staff.expect_response(lambda response: response.url.endswith("/audio")) as response:
            staff.get_by_text("Listen", exact=True).click()
        assert response.value.ok
        staff.wait_for_function("document.querySelector('.listen').textContent === 'Stop'")
        staff.get_by_text("Stop", exact=True).click()
        text = "Kalau Wi-Fi down, 这个系统 still boleh sync tak?"
        editor.fill(text)
        assert work_one(worker, lambda _: "Another private draft")
        expect(staff.locator("#pending")).to_have_text("2")
        speaker = browser.new_page(viewport={"width": 360, "height": 740})
        speaker.goto(str(client.base_url.join("/live?review")) + "#" + sid)
        speaker.select_option("#mode", "speaker")
        speaker.fill("#key", ADMIN)
        speaker.click("#enter")
        expect(speaker.locator("#heading")).to_contain_text("Private")
        expect(speaker.locator(".question span").first).to_have_text("Another private draft")
        expect(speaker.locator("#queue textarea")).to_have_count(0)
        expect(speaker.locator("#clock")).to_have_text(re.compile(r"0[56]:\d\d"))
        expect(editor).to_have_value(text)
        staff.screenshot(path=tmp_path / "staff.png")
        assert "private" not in stage.inner_text("body") and "这个系统" not in stage.inner_text("body")
        staff.get_by_text("Publish", exact=True).first.click()
        expect(stage.locator(".question span")).to_have_text(text)
        expect(staff.locator("#pending")).to_have_text("1")
        staff.get_by_text("Dismiss", exact=True).click()
        expect(staff.locator("#pending")).to_have_text("0")
        expect(stage.locator("#approved")).to_have_text("1")
        # Each view consumes its own stream. Wait for the lectern to see
        # the dismissal before resolving a single-element text locator.
        expect(speaker.locator(".question")).to_have_count(1)
        expect(speaker.locator(".question span")).to_have_text(text)
        expect(speaker.locator(".question b")).to_have_text("Published")
        speaker.click("#exit")
        expect(speaker.locator(".question")).to_have_count(0)
        stage.screenshot(path=tmp_path / "stage.png")
        for page in [staff, stage]:
            page.set_viewport_size({"width": 360, "height": 740})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.evaluate("!localStorage.length && !sessionStorage.length")
        stage.reload()
        expect(stage.locator("#key")).to_have_value("")
        stage.fill("#key", SCREEN)
        stage.click("#enter")
        expect(stage.locator(".question span")).to_have_text(text)
        stage.click("#exit")
        expect(stage.locator(".question")).to_have_count(0)
        assert not errors
        browser.close()


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_browser_merges_only_after_review_during_projector_disconnect(venue):
    from playwright.sync_api import sync_playwright, expect

    client, worker = venue
    sid = open_room(client)
    enqueue(worker, sid, 3)
    published = "What is the cost of the event ticket?"
    similar = "How much would the event ticket cost?"
    different = "What is the cost of the RM150 event ticket?"
    for text in (similar, published, different):
        assert work_one(worker, lambda _: text)
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel="msedge" if sys.platform == "win32" else None, headless=True,
            args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))},
        )
        moderator, projector, speaker = (browser.new_page() for _ in range(3))
        projector.add_init_script("""{
          const request = window.fetch.bind(window);
          const line = new AbortController();
          window.cutProjectorStream = () => line.abort();
          window.fetch = (url, options) => request(url, url.includes('/live?') && !line.signal.aborted
            ? {...options, signal: AbortSignal.any([options.signal, line.signal])} : options);
        }""")
        page_url = str(client.base_url.join("/live?review")) + "#" + sid
        for page, view, token in [(moderator, "moderator", ADMIN), (projector, "stage", SCREEN),
                                  (speaker, "speaker", ADMIN)]:
            page.set_default_timeout(6000)
            page.goto(page_url)
            page.select_option("#mode", view)
            page.fill("#key", token)
            page.click("#enter")
            expect(page.locator("#display")).to_be_visible()
        expect(speaker.locator(".question span")).to_have_text([different, published, similar])
        expect(projector.locator(".question span")).to_have_count(0)
        moderator.locator(".draft").nth(1).get_by_text("Publish", exact=True).click()
        expect(projector.locator(".question span")).to_have_text(published)
        moderator.locator(".draft").last.get_by_text("Check for similar questions").click()
        expect(moderator.locator(".draft").last.locator(".match-status")).to_have_text(
            "No similar published question found.",
        )
        candidate = moderator.locator(".draft").first
        candidate.get_by_text("Check for similar questions").click()
        expect(candidate.locator(".match p")).to_have_text(published)
        expect(projector.locator("#approved")).to_have_text("1")
        expect(speaker.locator(".match:visible")).to_have_count(0)
        projector.context.set_offline(True)
        projector.evaluate("window.cutProjectorStream()")
        expect(projector.locator("#status")).to_have_text("Reconnecting")
        candidate.get_by_text("Publish in this group").click()
        expect(moderator.locator("#pending")).to_have_text("1")
        expect(projector.locator(".question b")).to_have_text("×1")
        projector.context.set_offline(False)
        expect(projector.locator("#status")).to_have_text("Live")
        expect(projector.locator("#approved")).to_have_text("2")
        expect(projector.locator(".question span")).to_have_text(published)
        expect(projector.locator(".question b")).to_have_text("×2")
        assert similar not in projector.inner_text("body") and different not in projector.inner_text("body")
        browser.close()
