"""Run with EDITH_DISPLAY_TEST=1 after building the shared React client."""
import os
import sys

import pytest

from test_pilot import new_event, rig
from test_stage_service import configured


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_stage_agenda_controls(configured, rig, monkeypatch):
    import uvicorn
    from playwright.sync_api import expect, sync_playwright
    from pilot.link import listener

    client, admin, clock = rig
    operator, badge = new_event(client, admin, "field", "unit")
    service = configured[0]
    service.eligible = True
    user = badge["assignment_id"]
    service.room.detach("test")
    service.room.attach(user, lambda _: None)
    config = uvicorn.Config(client.app, lifespan="off", access_log=False, proxy_headers=False, log_level="error")
    with listener(config, "127.0.0.1", 0) as port, sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge" if sys.platform == "win32" else None,
            args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))})
        page = browser.new_page(viewport={"width": 1280, "height": 820}, permissions=[])
        page.set_default_timeout(6000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(f"http://127.0.0.1:{port}/fleet")
        page.fill("#event", "field")
        page.fill("#token", operator["Authorization"].split()[1])
        page.click("#enter")

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()
        from pilot import programme_import
        monkeypatch.setattr(programme_import, "_fetch_luma", lambda _: ("No sessions yet", {
            "name": "Rehearsal", "startDate": "2020-01-10T15:30:00+08:00",
            "endDate": "2020-01-10T16:30:00+08:00"}))
        click("Agenda")
        page.get_by_label("Event agenda").fill("https://luma.com/fixture")
        click("Preview")
        expect(page.locator(".plan-row")).to_have_count(1)
        expect(page.locator('input[type="date"]')).to_have_value("")
        expect(page.get_by_role("button", name="Save and sync")).to_be_disabled()
        expect(page.get_by_text("This event is in the past.", exact=False)).to_be_visible()
        click("Use today")
        expect(page.get_by_role("button", name="Save and sync")).to_be_enabled()
        click("Back")
        page.get_by_label("Event agenda").fill("9am Synthetic Guest - Demo\n10am Closing")
        click("Preview")
        expect(page.locator(".plan-row")).to_have_count(2)
        page.locator('input[type="date"]').fill("1970-01-01")
        click("Save and sync")
        expect(page.locator(".running")).to_contain_text("Demo")
        click("Agenda")
        click("Start session")
        expect(page.get_by_text("End session", exact=True)).to_be_visible()
        click("Done")
        click("Start Q&A")
        click("Mute")
        click("Next")
        click("End Q&A")
        expect(page.get_by_text("Start Q&A", exact=True)).to_be_visible()
        click("Question board")
        click("Start Q&A")
        expect(page.get_by_text("Question board open", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Mute")).to_have_count(0)
        assert service.room.post_card(user, "Where is lunch?", "where is lunch")
        expect(page.locator(".byline").first).to_contain_text("Synthetic Guest")
        expect(page.get_by_text("Where is lunch?", exact=True).first).to_be_visible()
        click("End Q&A")
        assert not errors
        browser.close()
