"""Terminate only a freshly spawned, hidden rehearsal and verify its helper exits too."""
import argparse
import os
from pathlib import Path
import subprocess
import time

import psutil


def check(binary):
    env = dict(os.environ, WEBVIEW2_USER_DATA_FOLDER=str(Path(os.environ["LOCALAPPDATA"]) / "EDITH/job-check"))
    child = subprocess.Popen([str(binary.resolve())], env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    parent = psutil.Process(child.pid)
    for _ in range(80):
        if child.poll() is not None:
            raise RuntimeError("Use the hidden rehearsal build")
        helpers = []
        for process in parent.children(recursive=True):
            try:
                if process.name().lower() == "python.exe" and "pilot.bench.sidecar" in process.cmdline():
                    helpers.append(process)
            except psutil.NoSuchProcess:
                continue
        if helpers:
            break
        time.sleep(.05)
    else:
        raise RuntimeError("No simulated helper found")
    # Exercise abrupt parent exit while the synthetic service owns its store.
    time.sleep(2)
    if child.poll() is not None:
        raise RuntimeError("The rehearsal closed before the fault injection")
    child.kill()
    child.wait(5)
    _, alive = psutil.wait_procs(helpers, timeout=5)
    if alive:
        raise RuntimeError("Bench helper outlived parent")
    print("Forced rehearsal exit released the simulated helper.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Build with --features rehearsal")
    check(parser.parse_args().binary)
