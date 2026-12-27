"""Run with uv run --with bleak --with pyserial probe.py COMx. No pairing or contacts."""
import argparse
import asyncio
import re
import time

import serial
from bleak import BleakClient, BleakScanner

SERVICE = "ed059db0-6431-41cc-b30a-a4dbf1fa3910"
ALIAS = "ed059db0-6431-41cc-b30a-a4dbf1fa3911"


def wait_for(port, pattern, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = port.readline()
        if any(x in line for x in (b"Guru Meditation", b"abort()", b"assert failed", b"Rebooting...")):
            raise RuntimeError("badge restarted")
        match = re.search(pattern, line)
        if match:
            return match
    raise TimeoutError("No " + pattern.decode("ascii") + " on this Edith console")


async def probe(port):
    port.reset_input_buffer()
    port.write(b"b")
    raw = await asyncio.to_thread(wait_for, port, rb"radio: window ([0-9a-f]{16})", 6)
    target = bytes.fromhex(raw[1].decode("ascii"))
    await asyncio.to_thread(wait_for, port, rb"radio: discovery active", 5)
    print("Discovery window opened", flush=True)
    device = await BleakScanner.find_device_by_filter(
        lambda _, ad: ad.service_data.get(SERVICE) == target, timeout=16
    )
    if device is None:
        raise TimeoutError("Laptop did not observe the USB-selected Edith alias")
    print("USB and advertising aliases match", flush=True)
    async with BleakClient(device, timeout=10) as client:
        if bytes(await client.read_gatt_char(ALIAS, use_cached=False)) != target:
            raise RuntimeError("GATT and advertising aliases differ")
    print("GATT read matched. Waiting for automatic shutdown", flush=True)
    await asyncio.to_thread(wait_for, port, rb"radio: discovery ended, deinit 0", 50)
    return target


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("port", help="USB serial port of the test badge")
    parser.add_argument("--twice", action="store_true", help="verify a new alias on restart")
    args = parser.parse_args()
    usb = serial.Serial(None, 115200, timeout=.2, write_timeout=1)
    usb.port = args.port
    usb.dtr = usb.rts = False
    with usb:
        first = await probe(usb)
        if args.twice and await probe(usb) == first:
            raise RuntimeError("Alias did not rotate")
    print("Discovery check passed")


if __name__ == "__main__":
    asyncio.run(main())
