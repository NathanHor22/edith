"""Run the venue monitor through the same API as the desk, with synthetic credentials."""
from contextlib import closing
from dataclasses import replace
import os
import secrets
import sys

import pytest

from edith_venue.security import mac_hex, unit_key, wipe_message
from pilot import kube32 as k
from pilot.telemetry import Mirror, latest
from test_pilot import assignment_path, bearer, checked, new_event, provision, rig, session


EVENT = "/venue/v1/events/field-test"
URL = EVENT + "/fleet"
HEALTH = k.Health("0.40.2", 44, 3891, 1, 281000, True)


def node_for(client, device):
    venue = next(route.app for route in client.app.routes if getattr(route, "path", "") == "/venue")
    key = unit_key(venue.state.ctx.settings.master_secret, device)
    return "edith-" + mac_hex(key, b"edith-node-v1")[:20]


def test_monitor_is_scoped_and_omits_credentials(rig, tmp_path):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "field-test", "first-unit")
    other, second = new_event(client, admin, "other-event", "second-unit")
    for wrong in (other, admin, bearer(badge["credentials"]["device_token"])):
        checked(client.get(URL, headers=wrong), 403)
    checked(client.get(URL), 401)
    frame = checked(client.get(URL, headers=operator))
    assert not frame["monitor"] and frame["badges"][0]["link"] == "unseen"
    assert frame["badges"][0]["voice"] == "unprovisioned"
    node = node_for(client, "first-unit")
    with closing(Mirror(tmp_path, "usb")) as feed:
        feed.record(node, clock[0], HEALTH, 0)
        feed.record(node_for(client, "second-unit"), clock[0], replace(HEALTH, mv=4021), 0)
    response = client.get(URL, headers=operator)
    assert response.headers["cache-control"] == "no-store"
    rows = checked(response)["badges"]
    assert len(rows) == 1 and rows[0]["mv"] == 3891 and rows[0]["storage"]
    for forbidden in (node, "first-unit", "second-unit", "Synthetic Guest", "pilot@example.test",
                      badge["assignment_id"], second["assignment_id"], "token", "device_id"):
        assert forbidden not in response.text
    checked(client.post(EVENT + "/operator-token", headers=admin))
    checked(client.get(URL, headers=operator), 403)


def test_remove_and_rejoin_while_connected(rig):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "field-test", "radio")
    other, _ = new_event(client, admin, "other-test", "radio-two")
    voice = provision(client, operator, badge)
    sid = session(client, "field-test", operator)
    permits = f"/voice/v1/sessions/{sid}/permits"
    with client.websocket_connect("/voice/v1/events/field-test/control", headers=voice) as control:
        assert control.receive_json()["sessions"][0]["id"] == sid
        frame = checked(client.get(URL, headers=operator))
        row = frame["badges"][0]
        assert row["included"] and row["voice"] == "online"
        target = URL + "/" + row["control"]
        for wrong in (other, voice):
            checked(client.put(target, headers=wrong, json={"included": False}), 403)
        checked(client.put(URL + "/" + row["code"], headers=operator, json={"included": False}), 404)
        checked(client.put(target, headers=operator, json={"included": "false"}), 422)
        checked(client.post(permits, headers=voice, json={"question": "q1"}))
        for _ in range(2):
            assert checked(client.put(target, headers=operator, json={"included": False})) == {"included": False}
        # Existing control sockets keep sending truthful presence but see no invitations.
        control.send_json({"type": "heartbeat"})
        assert not control.receive_json()["sessions"]
        row = checked(client.get(URL, headers=operator))["badges"][0]
        assert row["voice"] == "online" and not row["included"]
        checked(client.post(permits, headers=voice, json={"question": "q1"}), 403)
        provision(client, operator, badge)
        checked(client.post(permits, headers=voice, json={"question": "q2"}), 403)
        checked(client.put(target, headers=operator, json={"included": True}))
        control.send_json({"type": "heartbeat"})
        assert control.receive_json()["sessions"][0]["id"] == sid
        checked(client.post(permits, headers=voice, json={"question": "q2"}))


def test_health_and_voice_are_independent_and_expire(rig, tmp_path):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "field-test", "radio")
    node = node_for(client, "radio")

    def read():
        return checked(client.get(URL, headers=operator))["badges"][0]

    with closing(Mirror(tmp_path, "wifi")) as feed:
        feed.record(node, clock[0], HEALTH, 30)
        feed.record(node, clock[0] - 1, replace(HEALTH, mv=3111), 0)
        assert read()["link"] == "resting" and read()["mv"] == 3891
        voice = provision(client, operator, badge)
        assert read()["voice"] == "waiting"
        session(client, "field-test", operator)
        assert checked(client.get(URL, headers=operator))["open_rooms"] == 1
        with client.websocket_connect("/voice/v1/events/field-test/control", headers=voice) as control:
            control.receive_json()
            assert read()["voice"] == "online"
            clock[0] += 15
            assert read()["voice"] == "offline" and read()["link"] == "resting"
            control.send_json({"type": "heartbeat", "sleep_seconds": 30})
            control.receive_json()
            clock[0] += 15
            assert read()["voice"] == "sleeping" and read()["link"] == "online"
            clock[0] += 15
            expired = read()
            assert expired["link"] == "overdue" and expired["voice"] == "offline"
            assert expired["mv"] is expired["storage"] is expired["charging"] is None
            assert expired["firmware"] == HEALTH.version and expired["age"] == 45
        feed.record(node, clock[0], replace(HEALTH, storage=False, mv=-1, charging=-1), 0)
        assert read()["storage"] is False and read()["charging"] is read()["mv"] is None
        clock[0] = badge["expires_at"]
        assert read()["voice"] == "expired"
        assert checked(client.get(URL, headers=operator))["open_rooms"] == 0
        clock[0] -= 100
        assert read()["link"] == "unseen"


def test_voice_heartbeat_while_reading_hardware_monitor(rig, monkeypatch):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "field-test", "radio")
    voice = provision(client, operator, badge)
    with client.websocket_connect("/voice/v1/events/field-test/control", headers=voice) as control:
        control.receive_json()

        def concurrent_report(directory, now):
            clock[0] = now + 0.02
            control.send_json({"type": "heartbeat"})
            control.receive_json()
            return None

        monkeypatch.setattr("pilot.fleet.telemetry.latest", concurrent_report)
        status = checked(client.get(URL, headers=operator))
        assert status["badges"][0]["voice"] == "online"


def test_return_and_reassignment_do_not_leak_observations(rig, tmp_path):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "field-test", "radio")
    with closing(Mirror(tmp_path, "usb")) as feed:
        feed.record(node_for(client, "radio"), clock[0], HEALTH, 0)
    key = bytes.fromhex(badge["credentials"]["receipt_key"])
    proof = mac_hex(key, wipe_message("field-test", badge["assignment_id"], "radio", "return-badge"))
    checked(client.post(assignment_path(badge) + "/return", headers=operator,
                        json={"operation_id": "return-badge", "wipe_proof": proof}))
    assert not checked(client.get(URL, headers=operator))["badges"]
    clock[0] += 1
    other, second = new_event(client, admin, "other-event", "radio")
    url = "/venue/v1/events/other-event/fleet"
    item = checked(client.get(url, headers=other))["badges"][0]
    assert item["link"] == "unseen" and item["firmware"] is None
    checked(client.post(assignment_path(second) + "/revoke", headers=other,
                        json={"operation_id": "revoke-unit", "reason": "Synthetic withdrawal"}))
    assert not checked(client.get(url, headers=other))["badges"]


def test_no_mirror_refresh_on_controller_or_badge_failure(tmp_path, monkeypatch):
    import httpx

    name = "edith-" + "a" * 20
    node = {"metadata": {"name": name, "labels": k.labels(name), "uid": "demo"},
            "spec": {"unschedulable": True}}
    down = False

    def api(req):
        if down and req.method == "PUT":
            return httpx.Response(503)
        return httpx.Response(200, json=node)

    with httpx.Client(base_url="https://localhost", transport=httpx.MockTransport(api)) as client, \
            closing(Mirror(tmp_path, "usb")) as feed:
        worker = k.Worker(client, name, "k32w1." + name + "." + secrets.token_hex(24), mirror=feed)
        monkeypatch.setattr(k, "read_badge", lambda *_: HEALTH)
        assert worker.tick("demo", b"") == HEALTH.summary
        # The reader may receive a relative path or a Windows short-name alias.
        monkeypatch.chdir(tmp_path.parent)
        before = latest(tmp_path.relative_to(tmp_path.parent), k.time.time())[name]["observed"]
        down = True
        assert "controller unavailable" in worker.tick("demo", b"")

        def missing(*_):
            raise TimeoutError()

        monkeypatch.setattr(k, "read_badge", missing)
        assert "unavailable" in worker.tick("demo", b"")
        assert latest(tmp_path, k.time.time())[name]["observed"] == before


def populate(client, admin, directory, now, count):
    operator = bearer(checked(client.post("/venue/v1/events", headers=admin,
        json={"event_id": "field-test", "name": "Design Assembly"}), 201)["operator_token"])
    csv = "external_id,name,delivery_email\n" + "".join(
        f"guest{i},Guest {i},guest{i}@example.test\n" for i in range(count))
    checked(client.post(EVENT + "/roster/import", headers=operator,
                        json={"operation_id": "import-guests", "csv": csv}))
    with closing(Mirror(directory, "wifi")) as feed:
        for i in range(count):
            device = f"board-{i}"
            checked(client.post(EVENT + "/assignments", headers=operator, json={
                "operation_id": f"issue-badge-{i}", "registrant_id": f"guest{i}", "device_id": device,
            }), 201)
            if i % 20 == 19:
                continue
            age = 20 if i % 10 == 8 else i % 6
            health = replace(HEALTH, mv=3650 + i, charging=i % 5 == 0, storage=i % 59 != 0,
                             version="0.39.1" if i % 8 == 1 else "0.40.2")
            feed.record(node_for(client, device), now + 25 - age, health, 30 if i % 7 == 1 else 0)
    return operator


def test_500_assignments(rig, tmp_path):
    client, admin, clock = rig
    operator = populate(client, admin, tmp_path, clock[0], 500)
    clock[0] += 25
    rows = checked(client.get(URL, headers=operator))["badges"]
    assert len(rows) == 500
    assert sum(row["link"] == "unseen" for row in rows) == 25
    assert {row["link"] for row in rows} == {"unseen", "online", "resting", "overdue"}
    assert {row["firmware"] for row in rows} == {None, "0.39.1", "0.40.2"}


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_monitor_browser(rig, tmp_path):
    import uvicorn
    from playwright.sync_api import expect, sync_playwright
    from pilot.link import listener

    client, admin, clock = rig
    operator = populate(client, admin, tmp_path, clock[0], 500)
    clock[0] += 25
    config = uvicorn.Config(client.app, lifespan="off", access_log=False, proxy_headers=False, log_level="error")
    with listener(config, "127.0.0.1", 0) as port, sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge" if sys.platform == "win32" else None,
            args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))})
        page = browser.new_page(viewport={"width": 1280, "height": 820}, permissions=[])
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(f"http://127.0.0.1:{port}/fleet")

        def login(key):
            page.fill("#event", "field-test")
            page.fill("#token", key)
            page.click("#enter")

        login("wrong")
        expect(page.locator("#error")).to_be_visible()
        login(operator["Authorization"].split()[1])
        page.get_by_role("button", name="Badges").click()
        expect(page.locator("#assigned")).to_have_text("500")
        expect(page.locator("#ready")).to_have_text("0")
        expect(page.locator("#matrix i")).to_have_count(500)
        page.locator("#matrix button").first.click()
        expect(page.locator("#badges tr")).to_have_count(1)
        page.click("#reset")
        page.get_by_role("button", name="low battery").click()
        expect(page.locator("#empty")).to_be_visible()
        page.click("#reset")
        expect(page.locator("#badges tr")).to_have_count(25)
        page.click("#next")
        expect(page.locator("#page")).to_have_text("Page 2 of 20")
        page.select_option("#connection", "unseen")
        expect(page.locator("#count")).to_have_text("25 of 500 badges")
        page.click("#reset")
        page.select_option("#order", "battery")
        expect(page.locator("#badges tr").first).to_contain_text("3.650 V")
        code = page.locator("#badges td").first.inner_text()
        page.fill("#search", code.lower())
        expect(page.locator("#badges tr")).to_have_count(1)
        page.click("#reset")
        page.click('[data-filter="ready"]')
        expect(page.locator("#empty")).to_be_visible()
        page.click("#reset")
        page.set_viewport_size({"width": 360, "height": 780})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.evaluate("!localStorage.length && !sessionStorage.length")
        page.route("**/field-test/fleet", lambda route: route.abort())
        expect(page.locator("#signal")).to_have_text("Offline", timeout=8000)
        expect(page.locator("#badges tr")).to_have_count(0)
        page.unroute("**/field-test/fleet")
        clock[0] += 60
        expect(page.locator("#reporting")).to_have_text("0", timeout=8000)
        checked(client.post(EVENT + "/operator-token", headers=admin))
        expect(page.locator("#login")).to_be_visible(timeout=8000)
        expect(page.locator("#token")).to_have_value("")
        expect(page.locator("#badges tr")).to_have_count(0)
        assert not errors
        browser.close()
