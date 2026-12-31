"""Loopback venue benchmark with real speech, optional isolated Redis proof, no hosted audio."""
import argparse
import asyncio
import hashlib
import io
import json
import math
import multiprocessing
import ssl
from pathlib import Path
import random
import secrets
import socket
import tempfile
from threading import Event, Thread
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack, closing, contextmanager, nullcontext

import av
import httpx
import uvicorn

from edith_voice import VoiceStore, create_app
from edith_voice.api import opus_pool
from edith_voice.cooling import add_cooling_argument, cooling_from_args
from edith_voice.dispatch import keys, mirror_pending, pending, redis_client
from edith_voice.store import SHARDS
from edith_voice.worker import load_model, model_arguments, run_pool
from asr_trial import trial_arguments, trial_model


def encode(path, *, raw=False):
    with wave.open(str(path), "rb") as wav:
        if wav.getparams()[:3] != (1, 2, 16000) or not 0 < wav.getnframes() <= 320000:
            raise ValueError("expected up to 20 seconds of 16 kHz mono PCM16")
        pcm = wav.readframes(wav.getnframes())
    if raw:
        return path.read_bytes(), len(pcm) / 32000
    buf = io.BytesIO()
    with av.open(buf, "w", format="ogg") as out:
        stream = out.add_stream("libopus", rate=16000)
        stream.codec_context.layout = "mono"
        stream.codec_context.bit_rate = 20000
        stream.codec_context.options = {"vbr": "off"}
        frame = av.AudioFrame(format="s16", layout="mono", samples=320000)
        frame.sample_rate = 16000
        frame.planes[0].update(pcm.ljust(640000, b"\0"))
        for packet in stream.encode(frame):
            out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    return buf.getvalue(), len(pcm) / 32000


def serve(path, staff, pipe, screen):
    with closing(VoiceStore(path)) as store, opus_pool() as codecs, closing(socket.socket()) as sock:
        app = create_app(store, staff_token=staff, codecs=codecs, screen_token=screen)
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            while not server.started:
                if not thread.is_alive():
                    raise RuntimeError("local HTTP server failed")
                time.sleep(0.02)
            pipe.send(f"http://127.0.0.1:{sock.getsockname()[1]}")
            pipe.recv()
            print(f"Server peak active uploads {app.state.peak_active_uploads}", flush=True)
            assert app.state.peak_active_uploads <= store.lease_limit
        finally:
            server.should_exit = True
            thread.join(10)


@contextmanager
def endpoint(store, staff, screen=None):
    # Match deployment: web server, GPU pool and simulated fleet must not
    # compete for one interpreter lock.
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=serve, args=(store.path, staff, child, screen))
    process.start()
    child.close()
    try:
        yield parent.recv()
    finally:
        if process.is_alive():
            parent.send("stop")
        process.join(30)
        parent.close()
        if process.exitcode != 0:
            raise RuntimeError("HTTP server did not exit cleanly")


def finish_schedule(first, count, spread, rush=0):
    """Finish throughout the talk, then optionally pause before a closing rush."""
    if count < 1 or not 0 <= rush < count or spread < 0 or (rush and not spread):
        raise ValueError("invalid finish schedule")
    rng = random.Random(284)
    end = spread * (2 / 3 if rush else 1)
    times = [first + rng.uniform(0, end) for _ in range(count - rush)]
    times[0] = first
    if len(times) > 1:
        times[-1] = first + end
    return times + [first + spread] * rush


async def upload(url, staff, badges, clips, limit, *, at_close=False, last_second=False, launched=None,
                 screen=None, completed=None, spread=None, private_db=None, rush=0):
    # An admitted badge must not wait behind the other 475 permit requests
    # for a connection from a shared load-generator pool.
    async with AsyncExitStack() as stack:
        context = ssl.create_default_context()
        clients = [await stack.enter_async_context(httpx.AsyncClient(
            base_url=url, trust_env=False, timeout=30, verify=context)) for _ in clips]
        result = await clients[0].post("/v1/events/pilot/sessions", headers={"Authorization": f"Bearer {staff}"},
                                      json={"operation": "test", "room": "hall", "window_seconds": 60 + (spread or 0),
                                            "upload_grace_seconds": 45 if at_close else 20})
        session = result.raise_for_status().json()
        path = f"/v1/sessions/{session['id']}/permits"
        if screen:
            from display import screens, report, report_all
            pages = await stack.enter_async_context(screens(url, session["id"], staff, screen,
                                                           measure_all=spread is not None,
                                                           private=private_db is not None))
        recorded_at = session["opens"]
        if at_close:
            recorded_at = session["deadline"] - (0.1 if last_second else 20)
            wait = max(0, recorded_at + 20 - time.time() + 0.05)
            print(f"Waiting {wait:.1f}s for recording to finish before requesting permits.", flush=True)
            await asyncio.sleep(wait)
        finishes = []
        if spread is not None:
            # Give the fleet time to hear the announcement and record up to 20s.
            # Start latency at scheduled finish, including client contention and retries.
            first = time.time() + 26
            finishes = finish_schedule(first, len(clips), spread, rush)
            await asyncio.sleep(max(0, first - time.time()))
        launch_ms = time.time() * 1000
        if launched:
            launched.set()
        start = time.perf_counter()
        retries = 0
        peak = active = 0

        async def submit(i):
            nonlocal retries, peak, active
            if finishes:
                await asyncio.sleep(max(0, finishes[i] - time.time()))
            client = clients[i]
            body = clips[i]
            duration = (len(body)-44) / 32000 if body.startswith(b"RIFF") else 20
            began = finishes[i] - duration if finishes else recorded_at
            headers = {"Authorization": f"Bearer {badges[i]}", "X-Device": f"badge-{i}"}
            # Every badge deliberately uses the same local question number.
            while True:
                res = await client.post(path, headers=headers,
                                        json={"question": "q1", "started_at": began})
                if res.status_code == 429:
                    retries += 1
                    await asyncio.sleep(float(res.headers["Retry-After"]) + random.uniform(0, 2))
                    continue
                lease = res.raise_for_status().json()
                if "receipt" in lease:
                    return lease["receipt"]
                active += 1
                peak = max(peak, active)
                try:
                    res = await client.put("/v1/questions/q1/audio", content=body, headers={
                        **headers, "X-Permit": lease["token"], "X-Session": session["id"],
                        "X-SHA256": hashlib.sha256(body).hexdigest()})
                finally:
                    active -= 1
                if res.status_code in (408, 409, 410, 429):
                    retries += 1
                    await asyncio.sleep(1 + random.random())
                    continue
                result = res.raise_for_status().json()
                if finishes:
                    await client.aclose()
                return result

        async with asyncio.TaskGroup() as group:
            requests = [group.create_task(submit(i)) for i in range(len(clips))]
        receipts = [task.result() for task in requests]
        elapsed = time.perf_counter() - start
        assert all(r["sha256"] == hashlib.sha256(body).hexdigest() for r, body in zip(receipts, clips))
        print(f"HTTP {len(receipts)} receipts in {elapsed:.2f}s, {retries} deferrals/retries, "
              f"peak client PUTs in flight {peak}, admission cap {limit}", flush=True)
        if screen:
            # Keep the two screens and badge WebSockets open during inference,
            # but release the short-lived HTTP clients before a long GPU drain.
            await asyncio.gather(*(client.aclose() for client in clients))
            while not completed.is_set():
                await asyncio.sleep(0.1)
            if private_db is not None:
                from display import report_private
                await report_private(pages, private_db, session["id"], receipts, launch_ms, finishes, rush)
            elif finishes:
                await report_all(pages, receipts, finishes)
            else:
                await report(pages, receipts, launch_ms)


def check_redis(store):
    prefix = "edith-test-" + secrets.token_hex(12)
    names = [name for i in range(SHARDS) for name in keys(prefix, i)]
    with redis_client() as client:
        if client.exists(*names):
            raise RuntimeError("unexpected namespace collision")
        try:
            expected = pending(store)
            start = time.perf_counter()
            counts = mirror_pending(store, client, prefix)
            duration = time.perf_counter() - start
            assert counts == {i: len(refs) for i, refs in expected.items()}
            assert mirror_pending(store, client, prefix) == {}
            streams = {keys(prefix, i)[0]: refs for i, refs in expected.items()}
            received = client.xread({k: "0-0" for k in streams})
            assert {k: [v["ref"] for _, v in items] for k, items in received} == streams
            assert all(client.ttl(k) > 0 for i in expected for k in keys(prefix, i))
            shard = next(iter(expected))
            client.delete(keys(prefix, shard)[0])
            assert mirror_pending(store, client, prefix) == {shard: counts[shard]}
            print(f"Redis published {sum(counts.values())} hints in {duration:.2f}s. "
                  "Readback, duplicate replay and stream rebuild passed.", flush=True)
        finally:
            client.delete(*names)
            if client.exists(*names):
                raise RuntimeError("test key cleanup failed")
            print("Temporary Redis keys removed.", flush=True)


def drain(store, model, count, workers, cancel=None, cooling=None):
    stop = Event()
    pool = Thread(target=run_pool, args=(store, model),
                  kwargs={"workers": workers, "stop": stop, "cooling": cooling})
    started = time.time()
    pool.start()
    done, last = {}, -1
    try:
        while len(done) < count:
            if cancel and cancel():
                raise RuntimeError("simulated fleet exited early")
            if not pool.is_alive() or time.time() - started > 3600:
                raise RuntimeError("worker pool stalled")
            with store.transaction() as db:
                rows = db.execute("SELECT device,received,state,attempts,length(transcript) FROM questions "
                                  "WHERE state IN ('review','approved','failed')").fetchall()
            now = time.time()
            for device, received, state, attempts, size in rows:
                if state not in ("review", "approved") or not size or attempts != 1:
                    raise RuntimeError("missing result or repeated claim")
                done.setdefault(device, now - received)
            if len(done) // 50 != last:
                last = len(done) // 50
                print(f"Review {len(done)}/{count} after {now-started:.1f}s of decoding", flush=True)
            time.sleep(0.1)
    finally:
        stop.set()
        pool.join()
    assert len(done) == count
    if cooling is not None:
        print(f"Cooling pauses {cooling.pauses}, waited {cooling.wait_seconds:.2f}s", flush=True)
        from pacing import PacedCooling

        if isinstance(cooling, PacedCooling):
            print(f"Admission pacing {cooling.delays} waits, {cooling.delayed_seconds:.2f}s", flush=True)
    latencies = sorted(done.values())
    print(f"Recognition {count} in {now-started:.2f}s. Receipt to review "
          f"p50 {latencies[math.ceil(count*.50)-1]:.2f}s, p95 {latencies[math.ceil(count*.95)-1]:.2f}s, "
          f"max {latencies[-1]:.2f}s.", flush=True)


async def simultaneous(url, staff, badges, clips, limit, start, completed, at_close, last_second, screen, spread,
                       private_db=None, rush=0):
    """Keep the control connections up through both upload and inference."""
    from websockets.asyncio.client import connect

    uri = url.replace("http://", "ws://") + "/v1/events/pilot/control"
    ready = set()
    notified = set()
    delays = []
    stop = asyncio.Event()

    async def badge(i):
        headers = {"Authorization": f"Bearer {badges[i]}", "X-Device": f"badge-{i}"}
        async with connect(uri, additional_headers=headers, open_timeout=30, proxy=None) as ws:
            state = json.loads(await ws.recv())
            assert state["type"] == "snapshot"
            ready.add(i)
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), state["heartbeat_seconds"])
                    break
                except TimeoutError:
                    pass
                start = time.perf_counter()
                await ws.send('{"type":"heartbeat"}')
                state = json.loads(await asyncio.wait_for(ws.recv(), 15))
                delays.append(time.perf_counter() - start)
                if i == 0 and delays[-1] > 2:
                    print(f"Slow control reply {delays[-1]:.2f}s", flush=True)
                if state["sessions"]:
                    notified.add(i)

    async with asyncio.TaskGroup() as group:
        for i in range(len(badges)):
            group.create_task(badge(i))
        try:
            async with asyncio.timeout(45):
                while len(ready) < len(badges):
                    await asyncio.sleep(0.1)
            print(f"Control sockets ready {len(ready)}", flush=True)
            await upload(url, staff, badges, clips, limit, at_close=at_close,
                         last_second=last_second, launched=start, screen=screen, completed=completed, spread=spread,
                         private_db=private_db, rush=rush)
            while not completed.is_set():
                await asyncio.sleep(0.1)
            async with asyncio.timeout(15):
                while len(notified) < len(badges):
                    await asyncio.sleep(0.1)
            async with httpx.AsyncClient(base_url=url, trust_env=False) as client:
                result = await client.get("/v1/events/pilot/presence", headers={"Authorization": f"Bearer {staff}"})
                presence = result.raise_for_status().json()
                online = sum(state == "online" for state in presence.values())
                if presence != {f"badge-{i}": "online" for i in range(len(badges))}:
                    raise RuntimeError(f"Expected {len(badges)} badges, found {len(presence)}, {online} online")
        finally:
            stop.set()
    print(f"Online {len(ready)}, received session {len(notified)}, heartbeat replies {len(delays)}, "
          f"slowest reply {max(delays):.2f}s", flush=True)


def fleet(*args):
    asyncio.run(simultaneous(*args))


def live_test(url, staff, badges, clips, store, model, workers, at_close, last_second, screen=None, spread=None,
              private=False, measure_gpu=None, cooling=None, rush=0):
    ctx = multiprocessing.get_context("spawn")
    start, completed = ctx.Event(), ctx.Event()
    process = ctx.Process(target=fleet, args=(url, staff, badges, clips, store.lease_limit, start, completed,
                                             at_close, last_second, screen, spread, store.path if private else None, rush))
    process.start()
    try:
        if not start.wait(140 if at_close or spread is not None else 60):
            raise TimeoutError("fleet did not connect")
        from load_meter import measure
        with measure(measure_gpu, completed=len(clips)) if measure_gpu is not None else nullcontext():
            drain(store, model, len(clips), workers, cancel=lambda: not process.is_alive(), cooling=cooling)
    finally:
        completed.set()
        process.join(45)
    if process.exitcode != 0:
        raise RuntimeError("simulated fleet failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clips", type=Path, required=True)
    model_arguments(parser)
    trial_arguments(parser)
    add_cooling_argument(parser)
    parser.add_argument("--trial-thermal-pacing", action="store_true",
                        help="forecast temperature and pace new claims before the normal GPU cooling limit")
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--score-references", type=Path,
                        help="after a private burst, score the completed drafts against ordered references")
    parser.add_argument("--score-joined-from", type=Path,
                        help="verify each long synthetic clip against its cyclic source WAVs")
    wording = parser.add_mutually_exclusive_group()
    wording.add_argument("--save-wording", type=Path, help="write per-fixture synthetic scores to a new file")
    wording.add_argument("--compare-wording", type=Path, help="check scores against a synthetic control file")
    parser.add_argument("--online", type=int, help="total connected badges, including silent listeners")
    parser.add_argument("--closing-rush", type=int, default=0, help="finish the last N private questions together")
    parser.add_argument("--measure-gpu", type=int, metavar="INDEX",
                        help="measure system CPU and physical NVIDIA card load during a Windows burst")
    parser.add_argument("--wav", action="store_true", help="send the original PCM WAV as the badge does")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--redis", action="store_true", help="test temporary keys via EDITH_REDIS_URL")
    mode.add_argument("--simultaneous", action="store_true", help="offline pooled inference and live heartbeats")
    views = parser.add_mutually_exclusive_group()
    views.add_argument("--dashboard", action="store_true", help="time two local browsers and one synthetic approval")
    views.add_argument("--private", action="store_true", help="measure a burst on three screens without publishing")
    timing = parser.add_mutually_exclusive_group()
    timing.add_argument("--spread", type=int, help="time every finish to both screens over 0 to 480 seconds")
    timing.add_argument("--at-close", action="store_true", help="submit all at window close, 45s grace")
    timing.add_argument("--last-second", action="store_true", help="start 20s clips 0.1s before close, 45s grace")
    args = parser.parse_args()
    cooling = cooling_from_args(parser, args)
    if args.trial_thermal_pacing:
        from pacing import paced_guard

        cooling = paced_guard(parser, args, cooling)
    if cooling is not None and args.measure_gpu is not None and args.measure_gpu != cooling.index:
        parser.error("measure and cool the same physical GPU")
    if args.measure_gpu is not None and (not args.simultaneous or args.measure_gpu < 0):
        parser.error("--measure-gpu needs --simultaneous and a nonnegative nvidia-smi index")
    if args.spread is not None and (not (args.dashboard or args.private) or not 0 <= args.spread <= 480):
        parser.error("--spread needs a dashboard and a duration between 0 and 480 seconds")
    if args.closing_rush and not (args.private and args.spread and 0 < args.closing_rush < args.count):
        parser.error("--closing-rush requires --private, positive --spread and at least one earlier question")
    if args.online is not None and (not args.simultaneous or not args.count <= args.online <= 500):
        parser.error("--online needs --simultaneous and at least as many badges as questions, up to 500")
    if (args.at_close or args.last_second) and not args.simultaneous:
        parser.error("closing tests need --simultaneous")
    if (args.dashboard or args.private) and not args.simultaneous:
        parser.error("screen tests need --simultaneous")
    if not 1 <= args.count <= 500 or not __debug__:
        parser.error("use 1 to 500 clips with assertions enabled")
    if args.score_joined_from and not args.score_references:
        parser.error("--score-joined-from needs --score-references")
    if (args.save_wording or args.compare_wording) and not args.score_references:
        parser.error("wording checks require --score-references")
    if args.save_wording and args.save_wording.exists():
        parser.error("choose a new control file")
    if args.compare_wording and not args.compare_wording.is_file():
        parser.error("missing control file")
    if args.score_references:
        if not args.private or args.spread is not None:
            parser.error("scoring requires a simultaneous private burst without spread labels")
        from score import burst_references, score_burst
        try:
            refs = burst_references(args.clips, args.score_references, args.count, args.score_joined_from)
        except (ValueError, OSError, wave.Error, EOFError) as error:
            parser.error(str(error))
    staff = secrets.token_urlsafe(32)
    screen = secrets.token_urlsafe(32) if args.dashboard or args.private else None
    badges = [secrets.token_urlsafe(32) for _ in range(args.online or args.count)]
    paths = [args.clips / f"{i}.wav" for i in range(args.count)]
    with ThreadPoolExecutor(max_workers=6) as encoders:
        clips, durations = zip(*encoders.map(lambda path: encode(path, raw=args.wav), paths))
    print(f"{len(clips)} x {'PCM WAV' if args.wav else '20s Opus'}, {sum(map(len, clips))} bytes, "
          f"mean source duration before padding {sum(durations)/len(durations):.2f}s", flush=True)
    model = trial_model(parser, args, load_model)
    with closing(model) if hasattr(model, "close") else nullcontext(), \
            tempfile.TemporaryDirectory(prefix="edith-burst-") as directory:
        warm = getattr(model, "warm", model)
        if not warm(clips[0]):
            raise RuntimeError("check synthetic speech and local model")
        if args.trial_large_engine and model.pair.primary.failures:
            raise RuntimeError("Large warmup fell back, aborting before the timed run")
        path = Path(directory) / "burst.db"
        with closing(VoiceStore(path)) as store:
            if args.private and args.spread is not None:
                # Only in this disposable synthetic journal. Without labels identical
                # drafts can be rendered out of order and assigned the wrong wait.
                with store.transaction(write=True) as db:
                    db.execute("""CREATE TRIGGER tag_synthetic AFTER UPDATE OF state ON questions
                                  WHEN NEW.state='review' AND length(trim(NEW.transcript))>0
                                  BEGIN UPDATE questions SET transcript='['||NEW.device||'] '||NEW.transcript
                                  WHERE rowid=NEW.rowid; END""")
            for i, token in enumerate(badges):
                store.register_device("pilot", f"badge-{i}", token, time.time() + 600 + (args.spread or 0))
            with endpoint(store, staff, screen) as url:
                if args.simultaneous:
                    with closing(VoiceStore(path)) as worker:
                        live_test(url, staff, badges, clips, worker, model, args.workers,
                                  args.at_close or args.last_second, args.last_second, screen, args.spread,
                                  private=args.private, measure_gpu=args.measure_gpu, cooling=cooling,
                                  rush=args.closing_rush)
                    if args.score_references:
                        # After the independent browser/receipt checks, outside the timed path.
                        with store.transaction() as db:
                            rows = db.execute("SELECT device,transcript FROM questions").fetchall()
                        print("Completed draft scores", score_burst(refs, rows), flush=True)
                        if args.save_wording or args.compare_wording:
                            from score import compare_wording

                            changes = compare_wording(refs, rows, save=args.save_wording, compare=args.compare_wording)
                            if changes is not None:
                                print("Changed fixture indices", changes, flush=True)
                                if changes["worse_edits"] or changes["lost_phrases"]:
                                    raise RuntimeError("wording regression on a synthetic fixture")
                    return
                asyncio.run(upload(url, staff, badges, clips, store.lease_limit))
        # Deliberately restart the service before draining the persisted backlog.
        with closing(VoiceStore(path)) as store:
            distribution = {i: len(refs) for i, refs in pending(store).items()}
            assert sum(distribution.values()) == args.count
            print("After restart", distribution, flush=True)
            redis_failure = False
            if args.redis:
                try:
                    check_redis(store)
                except Exception as error:
                    # Keep credentials out of diagnostic output.
                    print("Redis check failed:", type(error).__name__, flush=True)
                    redis_failure = True
            drain(store, model, args.count, args.workers, cooling=cooling)
            if redis_failure:
                raise SystemExit("Redis check incomplete")


if __name__ == "__main__":
    main()
