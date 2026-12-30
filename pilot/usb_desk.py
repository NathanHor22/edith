"""Run the real operator fleet and instant Q&A board with designated USB badges."""

import argparse
import os
import secrets
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from pathlib import Path

import httpx
import uvicorn

from edith_venue.config import Settings
from edith_voice.worker import load_model, model_arguments, work_one
from firmware.edith.question.bench import BenchBridge, BenchError, USBLines, loopback_transport
from pilot.enroll import connected_id
from pilot.launcher import create_app
from pilot.link import LOCAL, listener
from pilot.name_card import usb
from pilot.trial import EVENT, assign_badge, create_trial_event


# Status numbers come from firmware/edith/question/question_policy.h.
# Report transitions only. Neither audio nor transcript belongs in this log.
CAPTURE_STATUS = {
    0: "Badge returned to idle without a submission.",
    3: "Wearer started recording.",
    4: "Too quiet. The wearer can retry.",
    5: "Badge has a recording ready to transfer.",
    7: "Recording discarded. The wearer can retry.",
    8: "Capture failed. The wearer can retry.",
}


def heartbeat(store, credential):
    """Called only after a real key-status reply. No connection is inferred from the port name."""
    device = credential["device"]
    with store.transaction(write=True) as db:
        if not store.device(db, EVENT, device, credential["token"]):
            raise PermissionError("USB assignment expired")
        now = store.clock()
        db.execute("UPDATE devices SET seen=? WHERE event=? AND device=?", (now, EVENT, device))
        if store.included(db, EVENT, device):
            return db.execute("""SELECT id,opens,deadline FROM sessions
                WHERE event=? AND room='main' AND instant=1 AND opens<=? AND deadline>?""",
                              (EVENT, now, now)).fetchone()
    return None


def relay(bridge, store, credential, stop, received):
    """Offer once per window. ARM displays a prompt. Only the wearer can start a clip."""
    current = None
    finished = None
    armed = None
    previous = None
    connected = False
    desk = store.usb_desk

    def report(state=None):
        if desk is not None:
            desk.report(credential["device"], current, state)

    try:
        while not stop.is_set():
            _, _, plus, minus, state = bridge.key_status()
            window = heartbeat(store, credential)
            if not connected:
                print("USB badge responded to the desk.", flush=True)
                connected = True
            sid = window["id"] if window else None
            if current and current != sid:
                if state:
                    bridge.disarm(current)
                report()
                print("Badge invitation ended.", flush=True)
                current = None
            elif current:
                if state != previous:
                    report(state)
                if state != previous and state in CAPTURE_STATUS:
                    print(CAPTURE_STATUS[state], flush=True)
                previous = state
                if state == 5:  # EDITH_QUESTION_WAITING, recorded by the wearer
                    bridge.submit(current, armed_at=armed, venue_open=window["opens"],
                                  venue_deadline=window["deadline"])
                    report()
                    print("Badge acknowledged one USB receipt.", flush=True)
                    received.set()
                    finished = current
                    stop.wait(1.5)
                    bridge.disarm(current)
                    current = None
                elif state == 0:
                    finished = current
                    current = None
                # A quiet, cancelled or failed take leaves Retry on the badge.
                # Only another physical + press can begin a new recording.
            elif sid and sid != finished and state == 0 and not (plus or minus):
                current = sid
                armed = bridge.arm(current)
                previous = None
                # A fast + press may have advanced past ARMED already.
                confirmed = bridge.key_status()[4]
                if confirmed not in (1, 2, 3, 4, 5, 7, 8, 10):
                    raise BenchError("Badge did not confirm its invitation")
                report(confirmed)
                print("Badge confirmed Q&A open.", flush=True)
            stop.wait(.22 if current else .65)
    finally:
        report()
        if current:
            try:
                bridge.disarm(current)
            except (BenchError, OSError):
                pass  # The badge's own short window still expires if USB is gone.


def watch(port, identity, url, store, credential, stop, received):
    from serial import SerialException

    while not stop.is_set():
        try:
            # A different ESP32 can later occupy the same COM port.
            if connected_id(port) != identity:
                stop.wait(2)
                continue
            with usb(port) as wire:
                bridge = BenchBridge(USBLines(wire), loopback_transport(url + "/voice"),
                                     credential["device"], credential["token"])
                relay(bridge, store, credential, stop, received)
        except PermissionError:
            return
        except (BenchError, SerialException, OSError, ValueError):
            if not stop.is_set():
                print(f"{port} not ready. Rechecking the USB link.", flush=True)
                stop.wait(3)


def worker(store, model, stop, received):
    while not stop.is_set():
        # A commit can succeed even if the cable is unplugged before ACK.
        received.wait(2)
        received.clear()
        while not stop.is_set() and work_one(store, model, max_attempts=1):
            print("Local reader finished a question.", flush=True)


def discover():
    """Enumerate native USB candidates without opening any serial interfaces."""
    from serial.tools.list_ports import comports
    from edith_venue.security import unit_id

    for port in comports():
        if (port.vid, port.pid) == (0x303A, 0x1001) and port.serial_number:
            try:
                identity = unit_id(bytes.fromhex(port.serial_number.replace(":", "")))
            except ValueError:
                continue
            yield port.device, identity


class UsbDesk:
    """Bind a serial port to a disposable assignment only on an explicit add."""
    event = EVENT

    def __init__(self, client, operator, store, pool, stop, received):
        self.client, self.operator, self.store = client, operator, store
        self.pool, self.stop, self.received = pool, stop, received
        self.lock = threading.Lock()
        self.ports = {}
        self.candidates = {}
        self.active = {}
        self.jobs = []
        self.reader_state = "ready"
        # Never take the assignment lock from inside a voice store transaction.
        self.activity_lock = threading.Lock()
        self.captures = {}

    def report(self, device, sid, state):
        with self.activity_lock:
            if sid and state in (1, 2, 3, 4, 5, 7, 8, 10):
                self.captures[device] = (sid, state)
            else:
                self.captures.pop(device, None)

    def activity(self, sid):
        with self.activity_lock:
            states = [state for session, state in self.captures.values() if session == sid]
        return {"invited": len(states), "recording": states.count(3), "sending": states.count(5),
                "retry": sum(state in (4, 7, 8) for state in states)}

    def snapshot(self):
        with self.lock:
            self.candidates = {unit: self.candidates.get(unit) or "usb-" + secrets.token_hex(16)
                               for unit in discover() if unit not in self.active}
            available = [{"port": port, "control": key} for (port, _), key in self.candidates.items()]
            return self.ports.copy(), available

    def add_known(self, identity, label):
        """A saved USB preference follows the physical badge, not a reused port."""
        self.snapshot()
        with self.lock:
            control = next((key for (_, device), key in self.candidates.items() if device == identity), None)
        return bool(control and self.add(control, label))

    def add(self, control, name=None):
        with self.lock:
            if control in self.active.values():
                return True
            unit = next((unit for unit, key in self.candidates.items() if key == control), None)
            if self.stop.is_set() or not unit or unit not in set(discover()):
                return False
            port, identity = unit
            index = len(self.ports)
            label = name or f"Badge {index + 1}"
            credential = assign_badge(self.client, self.operator, f"wired-{index}", index, name=label)
            self.ports[credential["device"]] = (port, label)
            self.active[unit] = control
            self.jobs.append(self.pool.submit(watch, port, identity, str(self.client.base_url).rstrip("/"),
                                              self.store, credential, self.stop, self.received))
            return True


def open_desk(url, operator):
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel="msedge" if sys.platform == "win32" else None, headless=False,
            args=["--disable-background-networking"],
            env={k: v for k, v in os.environ.items() if not k.startswith(("EDITH_", "AGORA_", "OPENAI_"))})
        page = browser.new_page(service_workers="block", permissions=[])
        try:
            page.goto(url + "/fleet")
            page.fill("#event", EVENT)
            page.fill("#token", operator)
            page.click("#enter")
            page.wait_for_selector(".host")
            print("Operator dashboard open. Close the window to end this trial.", flush=True)
            ready = False
            shown = False
            while not page.is_closed():
                if not ready and page.locator("#start:enabled").count():
                    print("Start Q&A is available.", flush=True)
                    ready = True
                visible = bool(page.locator("#display .current .question").count())
                if visible and not shown:
                    print("Question visible on the live board.", flush=True)
                shown = visible
                page.wait_for_timeout(500)
        except Error:
            if not page.is_closed() and browser.is_connected():
                raise RuntimeError("The local desk did not open.") from None
        finally:
            browser.close()


def start_reader(args, desk):
    # The host can manage badges during model warmup. Enable Start only after
    # the local reader has successfully decoded its initialization clip.
    try:
        model = load_model(args)
    except Exception:
        desk.reader_state = "failed"
        raise
    with closing(model) if hasattr(model, "close") else nullcontext():
        desk.reader_state = "ready"
        worker(desk.store, model, desk.stop, desk.received)


def run(args, open_window=open_desk):
    with tempfile.TemporaryDirectory(prefix="edith-desk-") as temp:
        settings = Settings(database_path=str(Path(temp) / "venue.db"), master_secret=secrets.token_bytes(32),
                            admin_token=secrets.token_urlsafe(32))
        app = create_app(settings, Path(":memory:"))
        # pythonw launches without a terminal. Disable Uvicorn's isatty probe.
        config = uvicorn.Config(app, access_log=False, proxy_headers=False, log_level="error", use_colors=False)
        with listener(config, LOCAL, 0) as port:
            url = f"http://{LOCAL}:{port}"
            store = app.state.voice_store
            stop = threading.Event()
            received = threading.Event()
            with httpx.Client(base_url=url, trust_env=False) as client, ThreadPoolExecutor() as pool:
                staff = create_trial_event(client, settings.admin_token, "USB test")
                usb_desk = UsbDesk(client, staff, store, pool, stop, received)
                store.usb_desk = usb_desk
                usb_desk.reader_state = "loading"
                reader = pool.submit(start_reader, args, usb_desk)
                try:
                    if args.known_badge:
                        usb_desk.add_known(*args.known_badge)
                    _, available = usb_desk.snapshot()
                    for index, name in enumerate(args.ports):
                        candidate = next((item for item in available if item["port"] == name), None)
                        label = args.names[index].strip() if args.names else None
                        if not candidate or not usb_desk.add(candidate["control"], label):
                            raise SystemExit(f"{name} is not an available native ESP32 USB port.")
                    open_window(url, staff)
                finally:
                    stop.set()
                    received.set()
            reader.result()
            for job in usb_desk.jobs:
                job.result()


def arguments(parser):
    model_arguments(parser)
    auto = parser.add_mutually_exclusive_group()
    auto.add_argument("--ports", nargs="+", default=[], help="Preselect these connected EDITH USB badges")
    auto.add_argument("--known-badge", nargs=2, metavar=("UNIT", "NAME"),
                      help="Add a specific USB badge if present, otherwise open with the desk empty")
    parser.add_argument("--names", nargs="+", help="Public test badge names in the same order as --ports")
    args = parser.parse_args()
    names = [args.known_badge[1]] if args.known_badge else args.names or []
    if (args.names and len(args.names) != len(args.ports)) or any(
            not name.strip() or not name.isprintable() or len(name) > 48 for name in names):
        parser.error("Supply one short display name per preselected USB port")
    if len(set(port.casefold() for port in args.ports)) != len(args.ports):
        parser.error("Supply each port once")
    return args


if __name__ == "__main__":
    run(arguments(argparse.ArgumentParser(description=__doc__)))
