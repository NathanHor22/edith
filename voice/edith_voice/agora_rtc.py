"""Windows-compatible media bridge for Persephone's RTC replay protocol."""

import asyncio
import base64
import os
import sys
from contextlib import asynccontextmanager, suppress
from pathlib import Path

HERE = Path(__file__).resolve().parent
SDK = HERE.parent / "rtc/node_modules/agora-rtc-sdk-ng/AgoraRTC_N-production.js"


@asynccontextmanager
async def media_bridge(collector, *, offline=False):
    from playwright.async_api import async_playwright

    sdk = Path(os.environ.get("EDITH_AGORA_SDK", SDK))
    if not sdk.is_file():
        raise RuntimeError("Install the pinned RTC SDK in voice/rtc")
    channel = os.environ.get("EDITH_AGORA_BROWSER") or ("msedge" if sys.platform == "win32" else None)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch(
            channel=channel, headless=True, timeout=10000,
            args=["--autoplay-policy=no-user-gesture-required", "--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))},
        )
        page = None
        try:
            page = await browser.new_page(offline=offline, permissions=[], service_workers="block")
            # A secure virtual origin, fulfilled in-process. No web server or external page.
            async def document(route):
                await route.fulfill(content_type="text/html", body="<!doctype html><title>Edith</title>",
                                    headers={"Permissions-Policy": "microphone=(), camera=()"})
            await page.route("https://edith.invalid/", document)
            await page.goto("https://edith.invalid/", timeout=5000)
            await page.expose_function("receiveCaption", lambda data: collector.feed(base64.b64decode(data)))
            await page.add_script_tag(path=sdk)
            await page.add_script_tag(path=HERE / "agora_player.js")
            if not await page.evaluate("Boolean(window.edith)"):
                raise RuntimeError("RTC publisher initialization failed")
            yield page
        finally:
            if page:
                with suppress(Exception):
                    await asyncio.wait_for(page.evaluate("edith.close()"), 3)
            await browser.close()
