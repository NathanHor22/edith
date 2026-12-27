"""Instrument two fresh browser pages only against the synthetic loopback venue."""
import math
import os
import sys
from contextlib import asynccontextmanager

from playwright.async_api import async_playwright


# The two tabs and SQLite writer share the same machine clock. Observe text in
# the actual DOM. These timestamps do not include physical display scanout.
OBSERVE = """
moderate => {
    const el = id => document.getElementById(id);
    const state = window.measure = {counts: [], draft: null, published: null};
    new MutationObserver(() => {
        const total = Number(el('received').textContent);
        if (total && total !== state.counts.at(-1)?.[0]) state.counts.push([total, Date.now()]);
        if (moderate && !state.draft && el('queue').firstElementChild) {
            const entry = el('queue').firstElementChild;
            state.text = entry.querySelector('textarea').value;
            state.draft = Date.now();
            // Only this disposable synthetic venue has an automatic decision.
            entry.querySelector('[data-decision=approve]').click();
        }
        if (!moderate && !state.published && el('groups').firstElementChild) {
            state.published = Date.now();
            state.text = el('groups').querySelector('span').textContent;
        }
    }).observe(el('display'), {childList:true, subtree:true});
}
"""

# Only in a disposable loopback venue. Prefix a unique synthetic marker to
# distinguish questions whose transcripts would otherwise group together.
OBSERVE_ALL = r"""
moderate => {
    const state = window.measure = {};
    new MutationObserver(() => {
        if (moderate) {
            for (const [key, row] of drafts) {
                const [device] = JSON.parse(key);
                const id = device.match(/^badge-(\d+)$/)[1];
                if (state[id]) continue;
                const editor = row.querySelector("textarea");
                if (!editor.value.trim()) throw Error("blank synthetic question");
                state[id] = Date.now();
                editor.value = "[" + id + "] " + editor.value;
                row.querySelector("[data-decision=approve]").click();
            }
        } else {
            for (const text of document.querySelectorAll("#groups .question span")) {
                const id = text.textContent.match(/^\[(\d+)\] /)[1];
                state[id] ??= Date.now();
            }
        }
    }).observe(document.getElementById(moderate ? "queue" : "groups"), {childList:true});
}
"""


async def report_all(pages, receipts, finishes):
    expected = {str(i) for i in range(len(finishes))}
    results = []
    for page in pages:
        await page.wait_for_function("n => Object.keys(measure).length === n",
                                     arg=len(finishes), timeout=30000)
        seen = await page.evaluate("measure")
        assert set(seen) == expected
        results.append([seen[str(i)] / 1000 for i in range(len(finishes))])
    moderator, stage = results
    assert await pages[1].locator("#queue textarea").count() == 0
    assert await pages[1].locator(".question").count() == len(finishes)
    for name, ends, starts in [
        ("Finish to receipt", [r["received"] for r in receipts], finishes),
        ("Finish to moderator", moderator, finishes),
        ("Finish to stage (instant synthetic approval)", stage, finishes),
        ("Synthetic click to stage", stage, moderator),
    ]:
        delays = sorted(e - s for e, s in zip(ends, starts, strict=True))
        assert delays[0] >= -0.002
        print(f"{name}: p50 {delays[math.ceil(len(delays)*.5)-1]:.3f}s, "
              f"p95 {delays[math.ceil(len(delays)*.95)-1]:.3f}s, max {delays[-1]:.3f}s, "
              f"under 60s {sum(d < 60 for d in delays)}/{len(delays)}", flush=True)


@asynccontextmanager
async def screens(url, sid, staff, screen, *, measure_all=False):
    if not url.startswith("http://127.0.0.1:"):
        raise ValueError("only the loopback benchmark can approve synthetic questions")
    async with async_playwright() as driver:
        browser = await driver.chromium.launch(
            channel="msedge" if sys.platform == "win32" else None,
            headless=True, args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))})
        try:
            pages = []
            for moderate, token in [(True, staff), (False, screen)]:
                page = await browser.new_page(service_workers="block", permissions=[])
                await page.goto(url + "/live#" + sid)
                if moderate:
                    await page.select_option("#mode", "moderator")
                await page.fill("#key", token)
                await page.click("#enter")
                await page.wait_for_selector('#status[data-state="live"]', timeout=8000)
                await page.evaluate(OBSERVE_ALL if measure_all else OBSERVE, moderate)
                pages.append(page)
            yield pages
        finally:
            await browser.close()


async def report(pages, receipts, start):
    moderator, stage = pages
    count = len(receipts)
    await stage.wait_for_function("n => measure.counts.at(-1)?.[0] === n && measure.published",
                                  arg=count, timeout=15000)
    await moderator.wait_for_function("n => Number(document.getElementById('pending').textContent) === n-1",
                                      arg=count, timeout=10000)
    stage_data = await stage.evaluate("measure")
    private = await moderator.evaluate("measure")
    assert private["text"] and private["text"] == stage_data["text"]
    assert await stage.locator(".question").count() == 1
    assert await stage.locator("#queue textarea").count() == 0
    times = sorted(r["received"] * 1000 for r in receipts)
    lag = []
    for total, seen in stage_data["counts"]:
        assert len(lag) < total <= count
        lag.extend(seen - received for received in times[len(lag):total])
    assert len(lag) == count
    lag.sort()
    first = stage_data["counts"][0][1]
    clicked = private["draft"]
    published = stage_data["published"]
    print(f"Browser {count} receipts in {len(stage_data['counts'])} updates. "
          f"Receipt to counter p50 {lag[math.ceil(count*.5)-1]:.0f} ms, "
          f"p95 {lag[math.ceil(count*.95)-1]:.0f} ms, max {lag[-1]:.0f} ms.", flush=True)
    print(f"From simultaneous requests: first count {(first-start)/1000:.2f}s, "
          f"first draft {(clicked-start)/1000:.2f}s, first published {(published-start)/1000:.2f}s. "
          f"Synthetic click to stage {published-clicked} ms.", flush=True)
