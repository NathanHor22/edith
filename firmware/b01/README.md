# Batch 001 — On-device tap counter

For the Waveshare ESP32-S3-LCD-1.54, non-touch (QMI8658 accelerometer, ST7789 display).
The ESP32 reads the sensor, counts single taps and shows the count, capped at 999. No host processing
or keepalive is needed. The image runs from RAM and writes nothing to flash. It returns to the installed
flash firmware on `Q` or after 5 minutes.

| File | Role |
|---|---|
| `tap.h`, `tap.c` | Integer tap detector. No floats, libc or platform calls, so IDF can reuse it. |
| `font.h` | 5x7 glyphs for A-Z and 0-9. Other characters draw as blank. |
| `test_tap.c` | Host tests for the detector, font and replay parser, plus optional CSV replay. |
| `ram.c`, `screen.h`, `ram.ld` | RAM test entry, using the bench probe's I2C, USB and LCD drivers. |
| `build.ps1` | Builds and runs the host tests, then builds the RAM image. |

## Build

Run the commands below from `firmware/b01` in PowerShell. Host tests need the Visual Studio C tools,
which the script finds with vswhere. The RAM image also needs
`xtensa-esp32s3-elf-gcc` (esp-2021r2-patch5) and esptool 5 (`python -m esptool`) on `PATH`.
Without the Xtensa compiler the script runs the host tests only.

```powershell
.\build.ps1                        # host tests, then build\b01-ram.bin
.\build.ps1 -Csv Motion-XXXX.csv   # also replay a tapcheck.py trace
```

Replay rejects a file with a wrong header, a malformed or overlong row, out-of-range values or time
running backwards.

## Detector

The detector compares the smaller of two changes against 0.22 g. One spans three samples and the other
is 1.9 times the change since the previous sample.
Taps are ignored for 0.45 s after start or reset and for 0.38 s after each tap. A gap of more than 18 ms
between samples restarts the history, so display stalls and orientation jumps do not count.
To tune the threshold, set `thr2` after `tap_init`.

## Test one badge

Use the non-touch Waveshare board above. Close other serial tools and confirm the badge is idle.
Replace `COMx` with the badge's USB Serial/JTAG port. Starting this test interrupts the installed app.

```powershell
python -m esptool --chip esp32s3 --port COMx --no-stub --after no-reset load-ram build\b01-ram.bin
```

Each serial line waits at most about 100 us for USB. If it cannot be sent, it is dropped and counted.

1. Check that the counter starts at zero. Lift and tilt the badge gently without tapping.
2. Tap the case edge 20 times, one second apart. Check each increment, including the move from 9 to 10.
3. Send `Q` over serial to return to the installed app, or leave the badge powered for five minutes.
4. Test battery operation separately. Loss of power clears this RAM image.

The detector measures impacts. A sharp accidental jolt can still count. A tap alone must never
authorise a contact exchange.

## Serial contract (USB-JTAG, hex fields)

| Line | Fields |
|---|---|
| `@P` | SCL/SDA levels and IMU INT, at start |
| `@I` | I2C address, WHO_AM_I, revision, CTRL1, CTRL2, CTRL7, INT, I2C errors |
| `@D` | displayed count and backlight pin, once the count is fully drawn |
| `@H` | every second: seconds, count, samples, I2C errors, dropped lines, peak rapid change (4096 = 1 g) |
| `@A` | microseconds, sample, raw x, y, z; only while streaming |
| `@X` | I2C errors and reason (1 = `Q`, 2 = 5-minute failsafe), then a return to flash |

Input bytes: `Q` returns to flash, `I` sends a sensor report, `0` resets the count, and `A` turns `@A`
streaming on or off. If the IMU is not found, the image sends `@I` 15 times and returns to flash.
