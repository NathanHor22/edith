"""Exercise the packaged helper with the configured model, without assigning any badge."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.request import Request, build_opener, ProxyHandler


def check(runtime, missing):
    settings = json.loads((Path(os.environ["LOCALAPPDATA"]) / "EDITH/desktop.json").read_text(encoding="utf-8"))
    env = dict(os.environ, HF_HUB_OFFLINE="1")
    if settings.get("cuda_bin"):
        env["PATH"] = settings["cuda_bin"] + os.pathsep + env["PATH"]
    command = [str(runtime / "python.exe"), "-I", "-B", "-m", "pilot.sidecar", "--device", settings["device"],
               "--model", "missing-model" if missing else settings["model"]]
    opener = build_opener(ProxyHandler({}))
    child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
                             creationflags=subprocess.CREATE_NO_WINDOW, cwd=runtime, text=True)
    try:
        child.stdin.write("start\n")
        child.stdin.flush()
        connection = json.loads(child.stdout.readline())
        if not connection["url"].startswith("http://127.0.0.1:"):
            raise RuntimeError("Expected the loopback service")
        request = Request(connection["url"] + "/venue/v1/events/" + connection["event"] + "/fleet",
                          headers={"Authorization": "Bearer " + connection["token"]})
        start = time.monotonic()
        while time.monotonic() - start < 35:
            with opener.open(request, timeout=3) as response:
                frame = json.load(response)
            assert frame["wired"] and not frame["badges"] and not frame["sessions"]
            if frame["reader"] != "loading":
                assert frame["reader"] == ("failed" if missing else "ready")
                print("Reader", frame["reader"], "after", round(time.monotonic() - start, 2), "seconds")
                break
            time.sleep(.2)
        else:
            raise TimeoutError("Speech service never left warmup")
    finally:
        child.stdin.close()
        try:
            status = child.wait(10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise
    if not missing and status:
        raise RuntimeError("Service shutdown failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--missing", action="store_true")
    args = parser.parse_args()
    check(args.runtime.resolve(), args.missing)
