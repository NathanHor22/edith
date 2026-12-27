# EDITH — Batch 002 firmware

*Even in denial I'm the hero.*

ESP-IDF firmware for the Waveshare ESP32-S3-LCD-1.54 without touch. The badge shows a demo identity
card (sample name `NATHAN`, labelled DEMO and OFFLINE) on boot, a lift to a reading angle, or a
wake key press. The backlight and panel sleep six seconds after the last wake.

Wi-Fi, Bluetooth, the microphone and the speaker stay off. Nothing is written to flash, NVS or a
filesystem at runtime. No PSRAM is needed.

| File | Role |
|---|---|
| `src/main.c` | Board bring-up, ST7789 over hardware SPI (`esp_lcd`), QMI8658 over I2C, main loop. |
| `src/wake.c`, `src/wake.h` | Portable wake policy and button debounce. |
| `src/card.c`, `src/card.h` | Portable 240x240 card renderer, drawn in 24-row DMA strips. Uses the B01 font. |
| `host_test/test_host.c`, `test.ps1` | Host tests for the portable code. |
| `partitions.csv` | Matches the partition layout already on the badge. |

## Build

Run from this directory. Use a short path without spaces for the ESP-IDF tools and project on
Windows. If needed, point a local directory junction at this folder. The tested build uses
PlatformIO with ESP-IDF 5.5.3 through `espressif32@6.13.0`.

```powershell
pio run -e edith
```

ESP-IDF directly, from this folder:

```powershell
idf.py -DEXTRA_COMPONENT_DIRS=src set-target esp32s3
idf.py -DEXTRA_COMPONENT_DIRS=src build
```

Settings: 16 MB flash, DIO at 40 MHz, console on USB Serial/JTAG. The firmware version comes from
`PROJECT_VER` in `CMakeLists.txt` and is printed at boot.

The tested badge has `ota_0` at 0x20000, `ota_1` at 0x410000, both 0x3f0000 bytes, and a `model`
data partition (subtype 0x82) at 0x800000. The app does not write to these partitions.
For an existing badge, back it up, verify its own layout and active slot, then install and verify
the application in the inactive slot before switching. A generic full upload can overwrite the
bootloader, partition table and OTA selection. Keep device-specific backups out of source control.

## Batch 002 test record

On 27 December 2026, one USB-powered board booted v0.2.0 from the second application slot. We
verified the image by reading it back, switched back to the original application and checked its
health, then installed the final build. The original application, bootloader, partition table,
settings and model data passed integrity checks.

The device reported a QMI8658 at 0x6B, 21 Hz mode, 589 successful reads and zero read errors
in the first 30 seconds. The log showed a six-second timeout after boot. Sending `w` over USB
woke the display, followed by another six-second timeout. The log records software events.
Pixel appearance, physical lift and key behaviour, battery power-off and runtime still need a
wearer check. The host tests exercise the wake logic with simulated motion.

## Host tests

```powershell
.\test.ps1
```

This builds with MSVC `/W4 /WX` and runs the tests. They also pass with clang `-Wall -Wextra -Werror`
and UBSan. The tests cover:

- Display: the boot wake, the 6 s timeout, wakes extending the timeout, and the 32-bit time wrap.
- Lift to view, counting as a wake: from a lanyard, from a desk, and again after a new rest.
- Lift to view, not counting:
  - held at the viewing angle after the display sleeps
  - brief passes through the viewing angle
  - shaking
  - a tilted desk stand
  - flat or face down
  - lingering short of the viewing angle
  - the cooldown after sleep
  - a minute of walking
  - failed sensor reads
- Button: contact bounce, glitches, a 2 s hold, and the power key still held at boot.
- Card: strip rendering matches a full render at any strip height, nothing is drawn out of bounds,
  the labels are present, and only the card palette is used.

## Behaviour

| Trigger | Result |
|---|---|
| Boot | The card shows for 6 s. |
| Wake button GPIO4 (active low) | Wakes the display, or keeps it on for another 6 s. |
| Lift to view | Wakes the display once per lift. |
| Serial `w` | Wakes the display (bench use). |
| Power key GPIO5 (active low), held 2 s | Releases the battery latch, which powers the badge down on battery. On USB it logs that it is still powered and keeps running. |
| 6 s after the latest wake | Backlight off, then the ST7789 sleeps. It stays dark until the next wake. |

The badge never powers down on its own.

**Lift to view.** The badge must first rest for 0.5 s, either hanging on a lanyard (screen near
vertical) or flat on a desk. Within 2 s of that rest it must reach a viewing angle, with the screen 25
to 65 degrees from facing up. It must then be held there steadily (under 0.15 g change per sample)
for 0.4 s.

Each lift wakes the display once. Holding the badge at the viewing angle, walking or leaving it on a
tilted stand cannot keep the display awake, because another lift needs a new rest first. There is a
2 s cooldown after the display sleeps.

The sign of the screen-up axis comes from the B01 bench traces (`WAKE_UP_Z` in `wake.h`). All
thresholds are in `wake.h`.

The card is redrawn on each wake only. The backlight comes on only after a complete draw. If a
display transfer times out, the display is disabled rather than touching a buffer the DMA may still
be reading.

The accelerometer runs at ±8 g in low-power 21 Hz mode (`CTRL2 = 0x2D`, checked by reading it back),
with the gyroscope off. It is polled every 50 ms. If the sensor is missing or fails 10 reads in a
row, the firmware probes it again every 5 s, and the button and serial wake keep working.

## Pins

These follow the Waveshare schematic. The LCD pins are the ones confirmed on the board by B01.

| Function | GPIO |
|---|---|
| Battery latch `BAT_EN`, held high from the start of `app_main` | 2 |
| Wake button, active low, internal pull-up | 4 |
| Power key, active low, internal pull-up | 5 |
| Speaker amplifier `PA_CTRL`, held low | 7 |
| LCD CS, SCLK, MOSI, RST | 21, 38, 39, 40 |
| LCD DC, backlight (active high) | 45, 46 |
| QMI8658 SCL, SDA, address 0x6B or 0x6A | 41, 42 |

GPIO45 and GPIO46 are strapping pins. The board wires them to the LCD, and the firmware drives them
only after boot. The USB pins are untouched.

## Serial

USB Serial/JTAG at any baud rate. Logs carry the `edith` tag and contain no personal data.
On the Windows test machine, closing a serial port opened with both DTR and RTS asserted reset
the board (`ESP_RST_USB`, reason 11). The PlatformIO monitor configuration keeps both lines
deasserted. When using a separate serial client, set both lines low before opening the port.
On the bench, closing and reopening with both lines low preserved uptime and wake counts.

```text
I edith: EDITH B02 0.2.0 (<date> <time>, IDF v5.5.3), reset reason 1
I edith: demo card, offline: Wi-Fi, Bluetooth, microphone and speaker off
I edith: imu QMI8658 at 0x6b, revision 0x7c, accelerometer 21 Hz
I edith: display on (boot)
I edith: display off (timeout)
I edith: display on (lift)
I edith: diag up 30s display off wakes button 0 lift 1 serial 0 imu ok reads 598 errors 0 accel 12 -987 40 mg heap 300000
```

Every 30 s a `diag` line reports uptime, display state, wake counts, sensor health, the latest
acceleration and free heap. A missing sensor logs `imu not found: button and serial wake only`.
Type `w` to wake the display.

## Bench checks

1. Boot shows the card, which goes dark after 6 s and stays dark.
2. Press GPIO4: the card shows for 6 s.
3. Hang the badge, then lift it to look at it and hold it still: the card shows. Keep holding it: it
   goes dark after 6 s and stays dark until the badge rests again.
4. Walk around with the badge on a lanyard for a minute: no `display on (lift)` lines.
5. Send `w`: `display on (serial)`.
6. If the IMU is missing (`imu not found` in the log), the button still wakes the display.
7. On battery, hold GPIO5 for 2 s: the badge powers down. On USB it logs `still powered`.
