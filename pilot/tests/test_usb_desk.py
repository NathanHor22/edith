"""The operator opens a window. Only the wearer can initiate an upload."""

import hashlib
import os
import sys
import threading
from unittest.mock import Mock

import pytest

from edith_voice.worker import work_one
from firmware.edith.question.bench import BenchBridge
from pilot import usb_desk
from pilot.trial import EVENT, assign_badge, bearer, create_trial_event
from pilot.usb_desk import UsbDesk, heartbeat, relay
from test_pilot import clip, rig


def desk_event(client, admin):
    return create_trial_event(client, admin["Authorization"].removeprefix("Bearer "))


def test_idle_remove_readd_and_expiry_never_submit(rig):
    client, admin, clock = rig
    staff = desk_event(client, admin)
    credential = assign_badge(client, staff, "usb-1")
    store = client.app.state.voice_store
    headers = bearer(staff)
    base = f"/venue/v1/events/{EVENT}/fleet"
    row = client.get(base, headers=headers).json()["badges"][0]
    target = base + "/" + row["control"]
    assert heartbeat(store, credential) is None
    sid = client.post(f"/voice/v1/events/{EVENT}/sessions", headers=headers,
                      json={"operation": "start", "room": "main", "instant": True}).json()["id"]
    bridge = Mock()
    stop = threading.Event()
    states = enumerate([0, 1, 1, 0, 1, 1], start=1)

    def keys():
        step, state = next(states)
        if step == 3:
            client.put(target, headers=headers, json={"included": False}).raise_for_status()
        if step == 4:
            client.put(target, headers=headers, json={"included": True}).raise_for_status()
        if step == 6:
            clock[0] += 61
            stop.set()
        return 0, 0, 0, 0, state

    bridge.key_status.side_effect = keys
    relay(bridge, store, credential, stop, threading.Event())
    assert [call.args for call in bridge.arm.call_args_list] == [(sid,), (sid,)]
    assert [call.args for call in bridge.disarm.call_args_list] == [(sid,), (sid,)]
    bridge.submit.assert_not_called()


@pytest.mark.parametrize("states", [
    (0, 1, 3, 5, 0),                # Regular press, recording, then transfer.
    (0, 2, 3, 4, 4, 3, 5, 0),       # Fast press, too quiet, then retry.
    (0, 3, 7, 7, 3, 5, 0),          # Cancel, then retry.
    (0, 1, 3, 8, 8, 3, 5, 0),       # Capture failure, then retry.
])
def test_wearer_clip_uses_real_permit_and_automatic_board(rig, states):
    client, admin, clock = rig
    staff = desk_event(client, admin)
    credential = assign_badge(client, staff, "usb-1")
    store = client.app.state.voice_store
    headers = bearer(staff)
    sid = client.post(f"/voice/v1/events/{EVENT}/sessions", headers=headers,
                      json={"operation": "start", "room": "main", "instant": True}).json()["id"]

    def send(method, path, auth, data):
        response = client.request(method, "/voice" + path, headers=auth, content=bytes(data))
        return response.status_code, response.json()

    sent = threading.Event()
    stop = Mock()
    stop.is_set.side_effect = [False] * (len(states) - 1) + [True]
    bridge = BenchBridge(Mock(), send, credential["device"], credential["token"])
    bridge.arm = Mock(return_value=clock[0])
    bridge.disarm = Mock()
    # The last idle poll must not prompt a second time.
    bridge.key_status = Mock(side_effect=[(0, 0, 0, 0, state) for state in states])
    data = bytearray(clip())
    bridge._collect = Mock(return_value=("badge-clip", 0, hashlib.sha256(data).hexdigest(), data))
    bridge._wait_for = Mock()
    relay(bridge, store, credential, stop, sent)
    bridge.arm.assert_called_once_with(sid)
    bridge.disarm.assert_called_once_with(sid)
    bridge._collect.assert_called_once_with(sid)
    assert sent.is_set() and not any(data)
    assert work_one(store, lambda _: "What time does it start?")
    result = client.get(f"/voice/v1/sessions/{sid}/dashboard", headers=headers).json()
    assert result["groups"] == [{"text": "What time does it start?", "count": 1}]


def test_shortcut_follows_known_badge_across_port_changes(rig, monkeypatch):
    client, admin, _ = rig
    store = client.app.state.voice_store
    pool = Mock()
    desk = UsbDesk(client, desk_event(client, admin), store, pool, threading.Event(), threading.Event())
    ports = [("COM1", "different-board")]
    monkeypatch.setattr(usb_desk, "discover", lambda: iter(ports))
    assert not desk.add_known("saved-board", "Nathan")
    assert not pool.submit.called
    ports.append(("COM9", "saved-board"))
    assert desk.add_known("saved-board", "Nathan")
    assert pool.submit.call_args.args[1:3] == ("COM9", "saved-board")
    assert list(desk.snapshot()[0].values()) == [("COM9", "Nathan")]


def test_usb_candidate_is_bound_to_event_and_hardware(rig, monkeypatch):
    client, admin, _ = rig
    store = client.app.state.voice_store
    staff = desk_event(client, admin)
    base = f"/venue/v1/events/{EVENT}/fleet"
    headers = bearer(staff)
    ports = [("COM1", "unit1")]
    monkeypatch.setattr(usb_desk, "discover", lambda: iter(ports))
    pool = Mock()
    store.usb_desk = UsbDesk(client, staff, store, pool, threading.Event(), threading.Event())
    frame = client.get(base, headers=headers).json()
    item = frame["available"][0]
    assert item["port"] == "COM1" and not frame["badges"]
    assert not pool.submit.called
    target = base + "/" + item["control"]
    assert client.put(target, json={"included": True}).status_code == 401
    ports[0] = ("COM1", "unit2")
    assert client.put(target, headers=headers, json={"included": True}).status_code == 404
    assert not pool.submit.called


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_dashboard_add_remove_start_and_return(rig, monkeypatch):
    import httpx
    import uvicorn
    from playwright.sync_api import sync_playwright, expect
    from pilot.link import listener

    client, admin, clock = rig
    staff = desk_event(client, admin)
    store = client.app.state.voice_store
    monkeypatch.setattr(usb_desk, "discover", lambda: iter([("COM1", "unit1"), ("COM2", "unit2")]))
    pool = Mock()
    config = uvicorn.Config(client.app, lifespan="off", proxy_headers=False, access_log=False, log_level="error")
    with listener(config, "127.0.0.1", 0) as port, httpx.Client(
            base_url=f"http://127.0.0.1:{port}", trust_env=False) as desk, sync_playwright() as driver:
        store.usb_desk = UsbDesk(desk, staff, store, pool, threading.Event(), threading.Event())
        browser = driver.chromium.launch(channel="msedge" if sys.platform == "win32" else None)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(str(desk.base_url.join("/fleet")))
        page.fill("#event", EVENT)
        page.fill("#token", staff)
        page.click("#enter")
        launch = page.locator("#start")
        expect(page.locator("#setup")).to_have_text("Add badges")
        expect(launch).to_have_count(0)
        expect(page.locator("#display .waiting")).not_to_contain_text("Press +")
        manage = page.locator("#manage")
        page.locator("#setup").click()
        for i, name in enumerate(("Nathan", "Mei"), start=1):
            page.get_by_label(f"Badge name for COM{i}").fill(name)
            page.get_by_role("button", name=f"Add COM{i}", exact=True).click()
            expect(page.get_by_role("button", name=f"Remove COM{i}")).to_be_visible()
        expect(launch).to_have_count(0)  # A serial port alone is not a heartbeat.
        first, second = [call.args[5] for call in pool.submit.call_args_list]
        assert heartbeat(store, first) is None and heartbeat(store, second) is None
        page.get_by_role("button", name="Remove COM2").click()
        expect(page.get_by_role("button", name="Add back COM2")).to_be_visible()
        page.get_by_role("button", name="Done").click()
        expect(launch).to_be_enabled()
        display = page.locator("#display").element_handle()
        mark = page.locator(".voice-mark").element_handle()
        position = launch.bounding_box()
        with page.expect_response(lambda r: r.url.endswith("/sessions")) as started:
            launch.click()
        window = started.value.json()
        assert window["instant"] and window["room"] == "main"
        assert heartbeat(store, first)["id"] == window["id"] and heartbeat(store, second) is None
        expect(page.locator("#display .waiting")).to_contain_text("Press +")
        expect(page.locator("#display .waiting")).to_contain_text("Press + again to send.")
        expect(page.get_by_role("timer")).to_be_visible()
        expect(launch).to_be_disabled()
        assert display.evaluate("e => e.isConnected") and mark.evaluate("e => e.isConnected")
        assert launch.bounding_box() == position
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.get_by_role("button", name="Badges").click()
        page.get_by_role("button", name="Add back COM2").click()
        expect(page.get_by_role("button", name="Remove COM2")).to_be_visible()
        assert heartbeat(store, second)["id"] == window["id"]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.keyboard.press("Escape")
        expect(manage).to_be_focused()
        expect(page.locator("#display .waiting")).to_be_visible()
        with store.transaction() as db:
            assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
            assert db.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 0

        sid = window["id"]
        desk_status = store.usb_desk
        desk_status.report(first["device"], sid, 3)
        expect(page.locator(".waiting")).to_contain_text("Recording your question")
        desk_status.report(first["device"], sid, 4)
        expect(page.locator(".waiting")).to_contain_text("Try again")
        desk_status.report(first["device"], sid, 5)
        expect(page.locator(".waiting")).to_contain_text("Receiving audio")
        desk_status.report(first["device"], sid, None)
        desk_status.report(second["device"], "different-window", 3)
        expect(page.locator(".waiting")).to_contain_text("Press + again to send.")

        def ask(badge, qid, text):
            clock[0] += 1
            voice = {**bearer(badge["token"]), "X-Device": badge["device"]}
            permit = desk.post(f"/voice/v1/sessions/{sid}/permits", headers=voice,
                               json={"question": qid}).raise_for_status().json()
            data = clip()
            upload = {**voice, "X-Session": sid, "X-Permit": permit["token"],
                      "X-SHA256": hashlib.sha256(data).hexdigest()}
            desk.put(f"/voice/v1/questions/{qid}/audio", headers=upload, content=data).raise_for_status()
            assert work_one(store, lambda _: text)

        ask(first, "first", "How do we join?")
        expect(page.locator(".current .byline")).to_have_text("Nathan")
        expect(page.locator(".current .question span")).to_have_text("How do we join?")
        first_position = page.locator(".current").bounding_box()
        assert 0 <= first_position["x"] < 65 and first_position["x"] + first_position["width"] <= 390
        ask(second, "second", "Can we use it offline?")
        expect(page.locator(".current .byline")).to_have_text("Mei")
        expect(page.locator("#groups .previous .byline")).to_have_text("Nathan")
        first_position = page.locator(".previous").bounding_box()
        ask(second, "third", "How do we join?")
        expect(page.locator(".current .byline")).to_have_text("Mei, Nathan")
        assert page.locator(".current").bounding_box() == first_position
        expect(page.locator(".current .frequency")).to_have_text("Asked 2 times")
        expect(page.locator("#groups .previous .question span")).to_have_text("Can we use it offline?")
        assert display.evaluate("e => e.isConnected")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert "COM" not in page.locator("#display").inner_text()
        # Names belong only to the operator board, never the projector feed.
        with desk.stream("GET", f"/voice/v1/sessions/{sid}/live?view=stage", headers=bearer(staff)) as feed:
            line = next(feed.iter_lines())
            assert "How do we join?" in line and "Nathan" not in line and "Mei" not in line
            assert "capture" not in line
        page.locator(".current .question").click()
        expect(page.locator("dialog article .byline")).to_have_text("Mei, Nathan")
        expect(page.locator(".reader-clock")).to_contain_text("Q&A open")
        page.keyboard.press("ArrowRight")
        expect(page.locator("dialog article span")).to_have_text("Can we use it offline?")
        page.keyboard.press("ArrowLeft")
        expect(page.locator("dialog article span")).to_have_text("How do we join?")
        clock[0] += 91
        expect(page.locator(".reader-clock")).to_have_text("Q&A closed")
        expect(page.locator(".current .byline")).to_have_text("Guest, Guest")
        expect(page.locator("dialog article .byline")).to_have_text("Guest, Guest")
        page.keyboard.press("Escape")
        expect(page.locator(".current .question")).to_be_focused()
        browser.close()


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_table_keeps_selection_and_all_500_questions_during_a_burst(rig):
    import uvicorn
    from playwright.sync_api import sync_playwright, expect
    from pilot.link import listener

    client, admin, clock = rig
    staff = desk_event(client, admin)
    store = client.app.state.voice_store
    sid = client.post(f"/voice/v1/events/{EVENT}/sessions", headers=bearer(staff),
                      json={"operation": "start", "room": "main", "instant": True}).raise_for_status().json()["id"]

    def publish(begin, end):
        with store.transaction(write=True) as db:
            db.executemany("""INSERT INTO questions
                (session, device, id, digest, received, shard, state, approved_text, group_id)
                VALUES (?, ?, 'one', ?, ?, 0, 'approved', ?, ?)""",
                [(sid, f"test-{i}", str(i), clock[0] + i / 1000, f"Question {i}?", str(i))
                 for i in range(begin, end)])
        clock[0] += 1

    config = uvicorn.Config(client.app, lifespan="off", proxy_headers=False, access_log=False, log_level="error")
    with listener(config, "127.0.0.1", 0) as port, sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge" if sys.platform == "win32" else None)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page.goto(f"http://127.0.0.1:{port}/fleet")
        page.fill("#event", EVENT)
        page.fill("#token", staff)
        page.click("#enter")
        publish(1, 8)
        cards = page.locator("#groups .question")
        expect(cards).to_have_count(7)
        assert page.evaluate("document.getAnimations().length") == 0
        positions = [card.bounding_box() for card in cards.all()]
        assert min(box["x"] for box in positions) < 180 and max(box["x"] for box in positions) > 950
        held = cards.filter(has_text="Question 1?")
        before = held.bounding_box()
        page.mouse.move(before["x"] + before["width"] / 2, before["y"] + before["height"] / 2)
        page.mouse.down()
        page.mouse.move(610, 440, steps=6)
        after = held.bounding_box()
        assert abs(before["x"] - after["x"]) > 50
        publish(8, 11)
        expect(page.locator(".current .question span")).to_have_text("Question 10?")
        assert held.bounding_box() == after
        page.mouse.up()
        dialog = page.locator(".question-index")
        expect(dialog).not_to_be_visible()
        held.click()
        expect(dialog.locator("article span")).to_have_text("Question 1?")
        publish(11, 494)
        expect(page.locator(".open-index")).to_have_text("All 493 questions")
        expect(dialog.locator("article span")).to_have_text("Question 1?")
        dialog.get_by_text("Back to table").click()
        page.keyboard.press("Tab")
        cards.first.focus()
        focused = cards.filter(has_text="Question 493?")
        position = focused.bounding_box()
        for i in range(494, 501):
            publish(i, i + 1)
            newest = page.locator(".current .question")
            expect(newest.locator("span")).to_have_text(f"Question {i}?")
            expect(focused).to_be_focused()
            assert focused.bounding_box() == position
            assert newest.evaluate("""el => {
                const r = el.getBoundingClientRect();
                return el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
            }""")
        expect(page.locator(".open-index")).to_have_text("All 500 questions")
        expect(page.locator(".current .question span")).to_have_text("Question 500?")
        assert cards.count() <= 14
        page.locator(".open-index").press("Enter")
        first = dialog.locator("li").first
        expect(first).to_have_attribute("aria-setsize", "500")
        assert dialog.locator("li").count() < 40
        first.get_by_role("button").press("End")
        oldest = dialog.locator("li[aria-posinset='500'] button")
        expect(oldest).to_be_focused()
        expect(oldest).to_be_in_viewport()
        page.keyboard.press("ArrowUp")
        expect(dialog.locator("li[aria-posinset='499'] button")).to_be_focused()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        expect(dialog.locator("article span")).to_have_text("Question 1?")
        dialog.get_by_role("button", name="All questions").click()
        expect(dialog.locator("li").last.get_by_role("button")).to_be_focused()
        expect(oldest).to_be_in_viewport()
        publish(501, 505)
        expect(page.locator(".open-index")).to_have_text("All 504 questions")
        pinned = dialog.locator("li[aria-posinset='504'] button")
        expect(pinned).to_be_focused()
        expect(pinned).to_be_in_viewport()
        expect(pinned.locator("span")).to_have_text("Question 1?")
        dialog.get_by_role("searchbox").fill("Question 473?")
        expect(dialog.locator("li")).to_have_count(1)
        dialog.locator("li button").click()
        expect(dialog.locator("article span")).to_have_text("Question 473?")
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 390, "height": 844})
        expect(cards).to_have_count(6)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        expect(page.locator(".open-index")).to_be_in_viewport()
        browser.close()
