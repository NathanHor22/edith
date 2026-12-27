# Edith B04 touchscreen comparison

This offline ESP-IDF 5.5.3 target runs on the LCDWiki **ES3C28P**. It shows the same
sample identity card as the compact badge, centred on the 240 × 320 portrait display.
It shows the card at boot. A new debounced touch anywhere on the screen shows the
card or restarts the six-second view timer. A held touch can outlast the timer, and
a stable release is required before another touch will wake the display.

The ILI9341V panel enters sleep and its GPIO45 backlight turns off at the end of
the view. The ESP32-S3 still polls the FT6336G on I²C every 10 ms. GPIO17 (touch
interrupt) is available for a later MCU sleep comparison. The amplifier enable
stays high to disable the active-low amplifier. The firmware leaves the audio codec at reset defaults and starts no
microphone capture, Wi-Fi, Bluetooth or SD driver.

Board pinout and LCD controller register values follow the [LCDWiki board documentation](https://www.lcdwiki.com/2.8inch_ESP32-S3_Display).

## Build and host test

Run these commands from this folder. Keep the firmware tree together, since this
target builds the shared identity renderer from the adjacent Edith project.

```powershell
pio run -j 4
.\test.ps1
```

The build produces `.pio/build/edith-touch/firmware.bin`. On Windows, if
PlatformIO rejects a path with spaces, create a short junction to the parent
`firmware` directory and run the build from its `touch` subdirectory.
The host test uses Visual Studio C tools.

## Untethered checks required

- With USB disconnected, time battery-only boot to first readable card. Check
  portrait orientation, colours, and touch response at all four corners and the centre.
- Measure touch-to-readable latency from panel sleep and the time from each
  accepted press to backlight off. Hold a touch through timeout, then release
  and retap. Record missed short taps, unintended wakes and any held-touch repeats.
- Measure battery-terminal idle and viewing current at comparable readability on both
  badges. Record boot/wake current and duration, then integrate the current using
  actual view and idle time. Compare the measured average to 200 mA for 16 h and
  about 267 mA for 12 h, assuming a 4,000 mAh pack and 20% reserve.
