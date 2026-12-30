"""Instrument fresh browser pages only against the synthetic loopback venue."""
import math
import os
import sqlite3
import sys
from contextlib import asynccontextmanager, closing
from pathlib import Path

# The tabs and SQLite writer share the same machine clock. Observe text in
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
    }).observe(el('display'), {childList:true, subtree:true, characterData:true});
}
"""

# Only in a disposable loopback venue. Prefix a unique synthetic marker to
# distinguish questions whose transcripts would otherwise group together.
OBSERVE_ALL = r"""
moderate => {
    const state = window.measure = {};
    new MutationObserver(() => {
        if (moderate) {
            for (const row of document.querySelectorAll("#queue .draft")) {
                const device = row.dataset.device;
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
    }).observe(document.getElementById(moderate ? "queue" : "groups"),
               {childList:true, subtree:true, characterData:true});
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


# With simultaneous finishes, each new row shares the same start time.
# Count arrivals without adding identifiers to the speaker's feed. No clicks.
OBSERVE_PRIVATE = r"""
role => {
    const state = window.measure = {times: [], complete: [], seen: {}, leaked: false};
    const el = id => document.getElementById(id);
    const check = records => {
        if (role === "stage") {
            state.leaked ||= Number(el("approved").textContent) > 0 ||
                Boolean(document.querySelector(".question, #queue textarea")) ||
                records.some(r => [...r.addedNodes].some(n => n.nodeType === 1 &&
                    (n.matches(".question, textarea") || n.querySelector(".question, textarea"))));
            return;
        }
        const count = role === "speaker" ? el("groups").childElementCount : Number(el("pending").textContent);
        const now = Date.now();
        while (state.times.length < count) state.times.push(now);
        if (role === "speaker") {
            const complete = count - el("groups").querySelectorAll(".preview").length;
            while (state.complete.length < complete) state.complete.push(now);
            for (const span of el("groups").querySelectorAll(".question:not(.preview) span")) {
                const match = span.textContent.match(/^\[badge-([0-9]+)\] /);
                if (match) state.seen[match[1]] ??= now;
            }
        }
    };
    new MutationObserver(check).observe(el("display"), {childList:true, subtree:true, characterData:true});
    check([]);
}
"""


def check_private(rows, sid, receipts, feed, editors):
    # Preserve repeated wording. Equality of sets would miss a duplicate
    # transcript or a dropped badge with the same question as its neighbour.
    if len(rows) != len(receipts) or not rows:
        raise RuntimeError("Missing or duplicate receipt")
    by_device = {row["device"]: row for row in rows}
    for i, receipt in enumerate(receipts):
        row = by_device.get(f"badge-{i}")
        if (row is None or row["state"] != "review" or row["attempts"] != 1 or not (row["transcript"] or "").strip()
                or receipt["session"] != sid or row["id"] != receipt["id"] or row["digest"] != receipt["sha256"]
                or row["received"] != receipt["received"] or row["shard"] != receipt["shard"]):
            raise RuntimeError("Question does not match its first private receipt")
    if feed != [r["transcript"] for r in reversed(rows)]:
        raise RuntimeError("Speaker feed differs from the journal")
    if editors != [[r["device"], r["id"], r["transcript"]] for r in rows[:20]]:
        raise RuntimeError("Moderator queue differs from the journal")


def private_waits(finishes, seen):
    if set(seen) != {str(i) for i in range(len(finishes))}:
        raise RuntimeError("missing or unexpected private draft")
    waits = [seen[str(i)] / 1000 - finish for i, finish in enumerate(finishes)]
    if not waits or min(waits) < -0.002:
        raise RuntimeError("inconsistent private timing")
    return waits


async def report_private(pages, path, sid, receipts, start, finishes=(), rush=0):
    moderator, stage, speaker = pages
    count = len(receipts)
    await moderator.wait_for_function("n => measure.times.length >= n", arg=count, timeout=15000)
    await speaker.wait_for_function("n => measure.complete.length >= n", arg=count, timeout=15000)
    for page in pages:
        if not await page.locator('#status[data-state="live"]').count():
            raise RuntimeError("A dashboard disconnected")
    if await speaker.locator(".question.preview").count():
        raise RuntimeError("Unfinished preview on the speaker screen")
    if await stage.evaluate("measure.leaked"):
        raise RuntimeError("An unapproved question appeared on the projector")
    feed = await speaker.locator("#groups .question span").all_text_contents()
    editors = await moderator.evaluate("""() => {
        return [...document.getElementById("queue").children].map(row =>
            [row.dataset.device, row.dataset.question, row.querySelector("textarea").value]);
    }""")
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""SELECT device,id,received,digest,shard,state,attempts,transcript
                             FROM questions WHERE session=? ORDER BY received,device,id""", (sid,)).fetchall()
    check_private(rows, sid, receipts, feed, editors)
    print(f"Verified {count} private drafts, {len(editors)} editors, projector clear.", flush=True)
    if finishes:
        waits = private_waits(finishes, await speaker.evaluate("measure.seen"))
        for name, values in [("All", waits), ("Earlier", waits[:-rush]), ("Closing", waits[-rush:] if rush else [])]:
            if values:
                ordered = sorted(values)
                print(f"{name} {len(values)} from finish to speaker, median {ordered[math.ceil(len(values)*.5)-1]:.3f}s, "
                      f"p95 {ordered[math.ceil(len(values)*.95)-1]:.3f}s, longest {ordered[-1]:.3f}s, "
                      f"under 60s {sum(d < 60 for d in values)}/{len(values)}", flush=True)
        return
    for name, stamps in [("Receipt", [r["received"] * 1000 for r in receipts]),
                         ("First visible", await speaker.evaluate("measure.times")),
                         ("Speaker", await speaker.evaluate("measure.complete")),
                         ("Moderator pending count", await moderator.evaluate("measure.times"))]:
        delays = sorted((t - start) / 1000 for t in stamps)
        if len(delays) != count or delays[0] < -0.002:
            raise RuntimeError("Inconsistent burst timing")
        print(f"{name} from burst: first {delays[0]:.3f}s, p50 {delays[math.ceil(count*.5)-1]:.3f}s, "
              f"p95 {delays[math.ceil(count*.95)-1]:.3f}s, max {delays[-1]:.3f}s, "
              f"under 60s {sum(d < 60 for d in delays)}/{count}", flush=True)


@asynccontextmanager
async def screens(url, sid, staff, screen, *, measure_all=False, private=False):
    from playwright.async_api import async_playwright

    if not url.startswith("http://127.0.0.1:"):
        raise ValueError("only the loopback benchmark can approve synthetic questions")
    async with async_playwright() as driver:
        browser = await driver.chromium.launch(
            channel="msedge" if sys.platform == "win32" else None,
            headless=True, args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("AGORA_", "EDITH_", "OPENAI_"))})
        try:
            pages = []
            roles = ["moderator", "stage", "speaker"] if private else ["moderator", "stage"]
            for role in roles:
                page = await browser.new_page(service_workers="block", permissions=[])
                await page.goto(url + "/live?review#" + sid)
                await page.select_option("#mode", role)
                await page.fill("#key", screen if role == "stage" else staff)
                await page.click("#enter")
                await page.wait_for_selector('#status[data-state="live"]', timeout=8000)
                if private:
                    await page.evaluate(OBSERVE_PRIVATE, role)
                else:
                    await page.evaluate(OBSERVE_ALL if measure_all else OBSERVE, role == "moderator")
                pages.append(page)
            yield pages
        finally:
            await browser.close()


async def report(pages, receipts, start):
    moderator, stage = pages
    count = len(receipts)
    await stage.wait_for_function("() => measure.published", timeout=15000)
    await moderator.wait_for_function("n => Number(document.getElementById('pending').textContent) === n-1",
                                      arg=count, timeout=10000)
    stage_data = await stage.evaluate("measure")
    private = await moderator.evaluate("measure")
    assert private["text"] and private["text"] == stage_data["text"]
    assert await stage.locator(".question").count() == 1
    assert await stage.locator("#queue textarea").count() == 0
    times = sorted(r["received"] * 1000 for r in receipts)
    lag = []
    assert not stage_data["counts"]
    for total, seen in private["counts"]:
        assert len(lag) < total <= count
        lag.extend(seen - received for received in times[len(lag):total])
    assert len(lag) == count
    lag.sort()
    first = private["counts"][0][1]
    clicked = private["draft"]
    published = stage_data["published"]
    print(f"Moderator received {count} receipts in {len(private['counts'])} updates. "
          f"Receipt to counter p50 {lag[math.ceil(count*.5)-1]:.0f} ms, "
          f"p95 {lag[math.ceil(count*.95)-1]:.0f} ms, max {lag[-1]:.0f} ms.", flush=True)
    print(f"From simultaneous requests: first count {(first-start)/1000:.2f}s, "
          f"first draft {(clicked-start)/1000:.2f}s, first published {(published-start)/1000:.2f}s. "
          f"Synthetic click to stage {published-clicked} ms.", flush=True)
