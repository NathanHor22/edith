"""Exercise the complete Windows UI without opening any physical ports."""

import argparse
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.mark.skipif(sys.platform != "win32" or os.getenv("EDITH_DESKTOP_TEST") != "1",
                    reason="requires Windows, desktop extras and WebView2")
def test_windows_shortcut_runtime():
    # Run without stdout/stderr, exactly as the shortcut does. A separate
    # process also keeps the Windows message loop off the pytest process.
    root = Path(__file__).resolve().parents[2]
    subprocess.run([str(Path(sys.executable).with_name("pythonw.exe")), "-B", str(Path(__file__).resolve())],
                   cwd=root, env={**os.environ, "PYTHONPATH": str(root)}, timeout=45, check=True)


def exercise():
    import webview
    from pilot import desktop, usb_desk

    def watch(port, identity, url, store, credential, stop, received):
        while not stop.wait(.1):
            session = usb_desk.heartbeat(store, credential)
            if session:
                with store.transaction(write=True) as db:
                    db.execute("""INSERT INTO questions
                        (session, device, id, digest, received, shard, state, approved_text, group_id)
                        VALUES (?, ?, 'one', 'example', ?, 0, 'approved', 'Can we join?', 'one')""",
                               (session["id"], credential["device"], time.time()))
                return

    passed = threading.Event()
    create = webview.create_window

    def window(*args, **kwargs):
        app = create(*args, **kwargs, hidden=True)

        def wait_for(expression):
            for _ in range(100):
                if app.run_js(expression):
                    return
                time.sleep(.1)
            raise AssertionError(expression)

        def check():
            try:
                assert app.events.loaded.wait(10)
                wait_for("!!document.querySelector('#start:enabled')")
                assert not app.run_js("!!document.querySelector('#leave')")
                app.run_js("document.querySelector('#start').click()")
                wait_for("document.querySelector('.current .byline')?.innerText === 'Mei'")
                app.run_js("document.querySelector('.current .question').click()")
                wait_for("document.querySelector('dialog[open] article span')?.innerText === 'Can we join?'")
                passed.set()
            finally:
                app.destroy()

        threading.Thread(target=check, daemon=True).start()
        return app

    webview.create_window = window
    usb_desk.load_model = lambda _: Mock()
    usb_desk.discover = lambda: iter([("TEST1", "known")])
    usb_desk.watch = watch
    sys.argv = ["desktop", "--model", "mock", "--known-badge", "known", "Mei"]
    usb_desk.run(usb_desk.arguments(argparse.ArgumentParser()), desktop.open_desktop)
    assert passed.is_set()


if __name__ == "__main__":
    exercise()
