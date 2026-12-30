"""Private parent/child protocol for the Windows app. Standard output is the handshake only."""
import argparse
from contextlib import redirect_stdout
import json
import os
import sys


def wait_for_exit():
    # Blocking on the Windows pipe stalled NumPy imports until the parent
    # exited. Observe it without holding a read during GPU initialization.
    import ctypes
    import msvcrt
    import time
    from ctypes import wintypes
    peek = ctypes.WinDLL("kernel32").PeekNamedPipe
    peek.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                     ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p)
    peek.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(sys.stdin.fileno())
    available = wintypes.DWORD()
    while peek(handle, None, 0, None, ctypes.byref(available), None) and not available.value:
        time.sleep(.1)


def serve():
    from pilot import usb_desk
    if sys.stdin.readline().strip() != "start":
        return
    pipe = sys.stdout
    os.environ.setdefault("EDITH_VOICE_HOTWORDS", "Edith, badge, Wi-Fi")

    def ready(url, operator):
        print(json.dumps({"url": url, "event": usb_desk.EVENT, "token": operator}), file=pipe, flush=True)
        # Stop on graceful shutdown or EOF if the supervisor exits.
        wait_for_exit()

    with redirect_stdout(sys.stderr):
        args = usb_desk.arguments(argparse.ArgumentParser())
        usb_desk.run(args, ready)


if __name__ == "__main__":
    serve()
