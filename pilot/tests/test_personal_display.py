
"""Check the private React surface against a simulated Rust command bridge."""
import os
from pathlib import Path
import sys

import pytest


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires desktop bundle and browser")
def test_private_review():
    from playwright.sync_api import sync_playwright, expect

    index = Path(__file__).resolve().parents[2] / "frontend" / "dist" / "desktop" / "index.html"
    with sync_playwright() as runner:
        browser = runner.chromium.launch(channel="msedge" if sys.platform == "win32" else None,
            args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))})
        page = browser.new_page(viewport={"width": 720, "height": 540}, permissions=[])
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("""
            window.__TAURI_INTERNALS__ = {invoke: async (cmd, args) => {
                if (cmd === "connect") return true;
                if (cmd !== "memory") throw Error("Unexpected command");
                let b = args.body;
                const item = {contact:"Synthetic peer",words:"I will send the prototype tomorrow.",
                              meeting:7,position:0};
                if (b.action === "export") return {status:200,body:'{"folder":"EDITH-demo"}'};
                const mine = b.action === "confirm" && b.owner === "me" && b.meeting === 7;
                return {status:200,body:JSON.stringify({
                    enabled:["enable","confirm"].includes(b.action),
                    suggestions: b.action==="enable" ? [item] : [],
                    handbook:{people:mine?[{name:item.contact,actions:[
                        {id:"ab",owner:"me",action:item.words}]}]:[]}
                })};
            }};
        """)
        page.goto(index.as_uri())
        def button(label):
            return page.get_by_role("button", name=label, exact=True)
        button("Remember my conversations").click()
        button("I said this").click()
        expect(page.get_by_text("My follow-ups")).to_be_visible()
        button("Save CSV and JSON").click()
        expect(page.get_by_role("status")).to_contain_text("EDITH-demo")
        button("Turn off…").click()
        button("Turn off and delete").click()
        expect(button("Remember my conversations")).to_be_visible()
        expect(page.get_by_text("Start Q&A")).to_have_count(0)
        assert not errors
        browser.close()
