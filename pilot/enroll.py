"""Generate the private header for one supervised compact badge build."""
import argparse
import os
from pathlib import Path

from edith_venue.security import unit_id, unit_key


def connected_id(port):
    from serial.tools.list_ports import comports

    units = [p for p in comports() if p.device == port and (p.vid, p.pid) == (0x303A, 0x1001)]
    if len(units) != 1 or not units[0].serial_number:
        raise ValueError("Select one native ESP32-S3 USB port")
    return unit_id(bytes.fromhex(units[0].serial_number.replace(":", "")))


def enroll(directory, device, master):
    if len(master) < 32 or directory.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Use a strong venue secret and a private directory outside the checkout")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = ", ".join(str(b) for b in unit_key(master, device))
    header = f'#define EDITH_UNIT_ID "{device}"\nstatic const uint8_t unit_key[32] = {{{key}}};\n'
    with (directory / "edith_unit.h").open("x", encoding="ascii") as out:
        out.write(header)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    args = parser.parse_args()
    try:
        hardware = connected_id(args.port)
        enroll(Path(os.environ["EDITH_UNIT_DIR"]), hardware, bytes.fromhex(os.environ["EDITH_VENUE_SECRET"]))
    except (KeyError, ValueError, OSError):
        parser.exit(1, "Check the selected board, private build directory and venue secret. Never overwrite a key.\n")
    print(f"Use {hardware} for the venue device ID. Keep this header and all build artifacts private.")
