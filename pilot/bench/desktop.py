"""Isolated Windows WebView2 baseline. Never enumerate or open physical badges."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent


def fixture(desk):
    desk.discover = lambda: iter([("TEST1", "fake")])
    if not os.getenv("EDITH_BENCH_MODEL"):
        desk.load_model = lambda _: object()

    def watch(port, identity, url, store, credential, stop, received):
        while not stop.wait(.05):
            session = desk.heartbeat(store, credential)
            if session:
                break
        else:
            return
        with store.transaction(write=True) as db:
            db.executemany("""INSERT INTO questions
                (session, device, id, digest, received, shard, state, approved_text, group_id)
                VALUES (?, ?, 'one', ?, ?, 0, 'approved', ?, ?)""",
                [(session["id"], f"test-{i}", str(i), time.time() + i / 1000, f"Question {i}?", str(i))
                 for i in range(1, 501)])
        while not stop.wait(.5):
            desk.heartbeat(store, credential)

    desk.watch = watch
    clip = os.getenv("EDITH_BENCH_WAV")
    if clip:
        if not os.getenv("EDITH_BENCH_MODEL"):
            raise ValueError("Set EDITH_BENCH_MODEL to use a synthetic workload")
        audio = Path(clip).read_bytes()

        def busy(store, model, stop, received):
            # Bound GPU work even if a hidden WebView stops responding.
            end = time.monotonic() + 15
            while not stop.is_set() and time.monotonic() < end:
                model(audio)
        desk.worker = busy
    return desk.arguments(argparse.ArgumentParser())


def launch():
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--disable-background-timer-throttling"
    import webview
    from pilot import desktop, usb_desk
    sys.argv = ["benchmark", "--model", os.getenv("EDITH_BENCH_MODEL", "mock"),
                "--device", os.getenv("EDITH_BENCH_DEVICE", "cpu"), "--known-badge", "fake", "Test"]
    create = webview.create_window
    result = {}

    def window(*args, **kwargs):
        app = create(*args, **kwargs, hidden=True)

        def drive():
            try:
                if not app.events.loaded.wait(15):
                    raise TimeoutError("window")
                app.run_js("window.finishBenchmark = v => window.result = JSON.stringify(v);\n" +
                           (HERE / "board.js").read_text(encoding="utf-8"))
                for i in range(2400):
                    value = app.run_js("window.result || ''")
                    if i % 300 == 100:
                        print("Benchmark stage", app.run_js("window.stage || 'initializing'"), file=sys.stderr)
                    if value:
                        result.update(json.loads(value))
                        break
                    time.sleep(.05)
            finally:
                app.destroy()
        threading.Thread(target=drive, daemon=True).start()
        return app

    webview.create_window = window
    usb_desk.run(fixture(usb_desk), desktop.open_desktop)
    print("REPORT " + json.dumps(result), flush=True)


def measure(command):
    import psutil
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = str(Path(os.environ["LOCALAPPDATA"]) / "EDITH/desk-check")
    start = time.time_ns() // 1000000
    peak = 0
    cpu = {}
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as child:
        root = psutil.Process(child.pid)
        while child.poll() is None:
            if time.time() - start / 1000 > 150:
                child.kill()
                raise TimeoutError("desktop did not exit")
            rss = 0
            try:
                for proc in [root, *root.children(recursive=True)]:
                    with proc.oneshot():
                        rss += proc.memory_info().rss
                        cpu[proc.pid] = sum(proc.cpu_times()[:2])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            peak = max(peak, rss)
            time.sleep(.1)
        lines = child.stdout.read().splitlines()
        if child.returncode:
            raise RuntimeError(f"desktop exited with {child.returncode}")
    data = json.loads(next(line[7:] for line in lines if line.startswith("REPORT ")))
    if "first" not in data:
        raise RuntimeError(data.get("failed", "no result"))
    for key in ("board", "ready", "first"):
        data[key] -= start
    data.update(peak_mib=round(peak/2**20), cpu_s=round(sum(cpu.values()), 2),
                model=bool(os.getenv("EDITH_BENCH_MODEL")), load=bool(os.getenv("EDITH_BENCH_WAV")))
    print(json.dumps(data), flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"]:
        launch()
    else:
        measure(sys.argv[1:] or [sys.executable, "-B", "-m", "pilot.bench.desktop", "--child"])
