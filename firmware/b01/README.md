# Batch 001 — On-device tap counter

For the Waveshare ESP32-S3-LCD-1.54, non-touch (QMI8658 accelerometer, ST7789 display).
The ESP32 reads the sensor, counts isolated impacts and shows the count, capped at 999. No host
processing or keepalive is needed. The image runs from RAM and writes nothing to flash. It returns to the
installed flash firmware on `Q` or after 5 minutes.

| File | Role |
|---|---|
| `tap.h`, `tap.c` | Integer tap detector. No floats, libc or platform calls, so IDF can reuse it. |
| `font.h` | 5x7 glyphs for A-Z and 0-9. Other characters draw as blank. |
| `test_tap.c` | Host tests for the detector, font and replay parsers, plus optional CSV replay. |
| `ram.c`, `screen.h`, `ram.ld` | RAM test entry, using the bench probe's I2C, USB and LCD drivers. |
| `build.ps1` | Builds and runs the host tests, then builds the RAM image. |

## Build

Run the commands below from `firmware/b01` in PowerShell. Host tests need the Visual Studio C tools,
which the script finds with vswhere. The RAM image also needs
`xtensa-esp32s3-elf-gcc` (esp-2021r2-patch5) and esptool 5 (`python -m esptool`) on `PATH`.
Without the Xtensa compiler the script runs the host tests only.

```powershell
.\build.ps1                          # host tests, then build\b01-ram.bin
.\build.ps1 -Csv trace.csv -Taps 0   # also replay a trace; it must give exactly -Taps taps
```

Replay accepts either of the following headers.

- `time_s,sample,x_g,y_g,z_g,rapid_change_g,tap_number` from `tapcheck.py`. Those traces were taken
  with the badge flat on the desk, and their labels mark raw impacts only. Replay checks the impacts
  against that rule and expects no accepted taps.
- `us,sample,x,y,z` with raw counts, as in the `@A` stream.

Replay rejects a wrong header, a malformed or overlong row, out-of-range values and time running
backwards. Keep traces out of git.

## Detector

An impact requires a change of at least 0.22 g over three samples and at least 0.22 / 1.9 g
since the previous sample. Impacts are ignored for 0.45 s after start or reset and
for 0.38 s after each impact.

The badge checks posture and timing before it counts an impact.

1. Hold the screen within about 30 degrees of vertical. The detector checks the rolling average
   of acceleration and stays inactive while the badge rests flat.
2. Hold still for 300 ms. Each axis must stay within 0.1 g of its moving average. Once ready,
   the badge allows about 45 ms for a tap to build up to an impact. Further movement cannot
   extend this window. If the impact never arrives, the badge must settle again.
3. The detector allows 80 ms for vibration after the impact. Another sharp change after that
   and before confirmation cancels the pending tap.
4. The badge must settle within 0.15 g per axis of its earlier posture for confirmation
   300 to 500 ms after the impact.

A sample gap of more than 18 ms restarts the history and the stillness timer, and cancels a pending
check. The thresholds in `tap.h` are starting values for field testing. The `impacts` counter
keeps the raw count for comparison.

## Test one badge

Use the non-touch Waveshare board above. Close other serial tools and confirm the badge is idle.
Replace `COMx` with the badge's USB Serial/JTAG port. Starting this test interrupts the installed app.

```powershell
python -m esptool --chip esp32s3 --port COMx --no-stub --after no-reset load-ram build\b01-ram.bin
```

Each serial line waits at most about 100 us for USB. If it cannot be sent, it is dropped and counted.

Watch the bar under the count. Grey means hold upright, amber means hold still, green means ready
and white means the badge is checking an impact.

1. Check that the counter starts at zero. Leave the badge flat, then type and knock on the desk nearby.
   The count must stay at zero.
2. Lift, carry and tilt the badge without tapping. The count must stay at zero.
3. Hold the badge upright and still until the bar is green. Tap the case edge 20 times, one second
   apart. Check each increment, including the move from 9 to 10.
4. Send `Q` over serial. The badge should restart into the installed app without `esptool` or a
   manual reset. Repeat with the 5-minute timeout.
5. Test battery operation separately. Loss of power clears this RAM image.

A sharp accidental jolt while the badge is upright and still can still count. A tap alone must never
authorise a contact exchange.

## Serial contract (USB-JTAG, hex fields)

| Line | Fields |
|---|---|
| `@P` | SCL/SDA levels and IMU INT, at start |
| `@I` | I2C address, WHO_AM_I, revision, CTRL1, CTRL2, CTRL7, INT, I2C errors |
| `@D` | displayed count and backlight pin, once the count is fully drawn |
| `@S` | detector state (0 hold upright, 1 hold still, 2 ready, 3 checking), on change, at most 10 a second |
| `@R` | rejected impact: reason (1 not upright, 2 not still, 3 not alone, 4 not settled, 5 sample gap), rapid change of that sample, total rejects |
| `@H` | every second: seconds, count, samples, I2C errors, dropped lines, peak rapid change (4096 = 1 g), state, impacts, rejects |
| `@A` | microseconds, sample, raw x, y, z; only while streaming |
| `@X` | I2C errors and reason (1 = `Q`, 2 = 5-minute failsafe), then a return to flash |

Input bytes: `Q` returns to flash, `I` sends a sensor report, `0` resets the count, and `A` turns `@A`
streaming on or off. If the IMU is not found, the image sends `@I` 15 times and returns to flash.

To return to flash, the image clears the forced download boot flag and starts a full RTC watchdog
reset. The command and five-minute timeout both returned a USB-powered Waveshare to the installed
app in bench tests. Battery operation and intentional tap accuracy still need field testing.
