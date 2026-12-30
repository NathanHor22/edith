"""Open the local USB desk as a Windows application."""

import argparse
import ctypes
import json
import os
import sys
from pathlib import Path

from pilot import usb_desk


TITLE = "EDITH Q&A"
ICON = Path(__file__).with_name("edith.ico")


def open_desktop(url, operator):
    import webview

    target = url + "/fleet"
    window = webview.create_window(TITLE, target, width=1320, height=860, min_size=(720, 540),
                                   background_color="#102830")

    # Use the regular operator form. No token in navigation history, command
    # line or storage, and no Python methods exposed to the renderer.
    def sign_in():
        if window.get_current_url() != target:
            return
        window.run_js(f"""
            if (location.href === {json.dumps(target)} && document.getElementById("login")) {{
                document.getElementById("event").value = {json.dumps(usb_desk.EVENT)};
                document.getElementById("token").value = {json.dumps(operator)};
                document.getElementById("enter").click();
            }}
        """)

    window.events.loaded += sign_in
    webview.start(gui="edgechromium", private_mode=True, icon=str(ICON))


def main():
    if sys.platform != "win32":
        raise SystemExit("The desktop app requires Windows. Use pilot.usb_desk for a browser window.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cuda-bin", type=Path, help="Folder with the local CUDA runtime libraries")
    args = usb_desk.arguments(parser)
    os.environ.setdefault("EDITH_VOICE_HOTWORDS", "Edith, badge, Wi-Fi")
    if args.cuda_bin:
        os.environ["PATH"] = str(args.cuda_bin.resolve(strict=True)) + os.pathsep + os.environ["PATH"]

    # A second launch must not compete for the USB port or load the model twice.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, r"Local\EDITH.UsbDesk")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel.CloseHandle(ctypes.c_void_p(handle))
        user = ctypes.windll.user32
        user.FindWindowW.restype = ctypes.c_void_p
        hwnd = user.FindWindowW(None, TITLE)
        if hwnd:
            user.ShowWindow(ctypes.c_void_p(hwnd), 9)
            user.SetForegroundWindow(ctypes.c_void_p(hwnd))
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Edith.UsbDesk")
    try:
        usb_desk.run(args, open_desktop)
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


if __name__ == "__main__":
    try:
        main()
    except (Exception, SystemExit) as error:
        if sys.stderr is not None or (isinstance(error, SystemExit) and not error.code):
            raise
        ctypes.windll.user32.MessageBoxW(None, "Could not open EDITH. Check the local model, the USB port "
                                         "and the Windows desktop installation.", TITLE, 0x10)
