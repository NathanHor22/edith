# Single-badge battery trials

The [Waveshare ESP32-S3-LCD-1.54 schematic](https://files.waveshare.com/wiki/ESP32-S3-Touch-LCD-1.54/ESP32-S3-LCD-1.54-Schematic.pdf)
shows R27/R32 (200 kΩ / 100 kΩ) feeding GPIO1 and the
[ETA6098](https://datasheet4u.com/pdf/1546051/ETA6098.pdf) STAT output on GPIO3.
The charger controls charging independently. Edith samples the pins and never
changes the current setting. Neither pin measures current or stored capacity.

## Charge indicator

Firmware 0.62.0 samples the charger once a second. On a computer USB
data port, it requires at least 60 seconds of active charging and then
60 seconds of inactive STAT at 4050–4300 mV to display **Fully charged**.
One mixed window at the transition is allowed. The confirmation minute
starts with the first clean inactive window. Unplugging, a reboot or a
sampling gap of 2.5 seconds or longer breaks the observation.

In 0.63.1 an idle, unassigned badge shows the battery and its status on
the desk screen. The name screen uses a bolt for charging and a checkmark
for completion. During activities the corner gauge keeps the original
green underline while charging and a green fill at completion.
An idle badge wakes and plays a single chime. If the badge is busy it skips
the cue. Brief top-ups on the same USB connection do not replay it.
A wall adapter can still show **Charging**, but without a USB host the badge
cannot confirm completion. A boot with an already charged pack may display
a 100% voltage estimate without a checkmark. The checkmark indicates observed
charger behaviour. It cannot verify capacity, a loose pack or a charger fault.

The USB `p` reply appends `indicator N`. Values 0, 1, 2 and 3 mean
no label, Charging, Checking and Fully charged. The earlier fields still report
the raw charger and USB observations for independent monitoring.

## USB charge observation

Use a verified compatible pack and supply. Check polarity and pack charge
limits separately. Attend the test throughout. A status log cannot detect
an overheating pack or make charging safe.

With the board on the laptop's data port, use the identified port and a new
path outside the repository. The observer needs exclusive serial access.

```powershell
uv run --no-project --with pyserial python firmware/edith/power/observe.py --port COMx --csv "$env:LOCALAPPDATA\Edith\test-charge.csv"
```

The command reads `p` every two seconds. Each CSV row includes UTC, a boot
marker, device uptime in milliseconds, estimated terminal mV (median of nine
calibrated ADC readings times three), STAT sample counts, charge indication
and USB host state. A low STAT throughout a one-second interval means 1.
High means 0. Mixed or insufficient samples mean −1. A missing ADC value
is −1. Resistor tolerance, ADC error and the load affect voltage. Confirm
absolute readings against a reference meter if precision matters.

Record the connection time separately. A run that begins partway through a
charge cannot give time from empty. The program flags a **possible** end
after at least a minute of observed charging followed by a minute of inactive
STAT near full voltage with USB host present. Check that the pack remained
attached and the charger did not fault. High STAT alone can mean a missing
battery. Boot changes, long gaps and host changes break continuity. Keep
separate segments when flashing or sharing the port. The logger stops on a
candidate end, a read failure, eight hours by default or a matching .stop
file next to the CSV. Stopping observation does not stop the charger.

To combine multiple CSVs from the same physical run, pass their paths to
`python firmware/edith/power/summary.py first.csv second.csv`. The summary
uses UTC and only credits adjacent active readings with the same boot,
status onset and host connection, at most five seconds apart. It reports gaps,
the elapsed window and an optional inferred end separately. Never splice
different packs or sessions. Run `python firmware/edith/power/test_observe.py`
for the synthetic timestamp, state-change and interruption tests.

## Wireless activity trial

Batch 039 adds an opt-in extension to the [wireless monitor](../../../pilot/README.md#wireless-health).
Issue and provision each badge first. Set the session lifetime long enough
to cover setup and the observation. The default lifetime is four hours.
For a supervised comparison use the same workload twice, once in active
mode and once with `--rest 15`. Keep the monitor, access point, display
wakes and badge placement consistent. Separate the runs by clearing the
session and repeating setup. Run these commands from the checkout root.

```powershell
uv --project pilot run --locked python -m pilot.wireless --state PRIVATE_FOLDER watch --ca CA_PEM --trace --duration 180
uv --project pilot run --locked python -m pilot.endurance PRIVATE_FOLDER/activity-EXAMPLE.csv
```

Replace the example filename with one printed by the monitor. Use a new
file per badge and trial. Only `--trace` selects the encrypted `E39?`
response with eight extra big-endian 32-bit counters. Regular `E38?`
queries keep the earlier format. The monitor writes one row for each
verified response before attempting the Kube32 update. A row establishes
badge reachability. Check controller readiness separately.

The summary uses differences between first and last device samples.

- `station_ms` counts station initialization, association, listening and
  teardown. Divide by `elapsed_ms` for the share of time the station was
  running. Modem sleep can occur within that time. This excludes Bluetooth
  and the separate Q&A Wi-Fi transfer.
- `display_ms` samples the requested lit state. It cannot detect a damaged
  backlight. `scaling` reports whether the CPU frequency policy was configured.
- `restarts` counts new station attempts, including planned wakes.
  `retries` counts fault backoffs. `peak_join_ms` includes initial setup.
  The bridge waits 2.5–2.75 seconds beyond scheduled rest before its first
  poll. Two extra requests can follow a wake timeout before the
  five-second cadence resumes. An unanswered wake gets two short
  four-second receive windows before normal outage backoff resumes.
- `gaps_over_lease` counts observed gaps longer than the requested rest
  plus 15 seconds. No time after the final reply is inferred. A device
  reset invalidates the session. Keep partial files separate.
- `host_absent_intervals_ms` adds only short, consecutive intervals where
  USB host absence covers the gap and both endpoints report inactive
  charging. Sleeping hosts and independent supplies can look identical.
  Never infer battery capacity or charge rate from these counters.

Set `--duration` in seconds, up to 86400. An in-flight request may finish
after the deadline. Stop the monitor and clear both profiles when finished.
Keep traces private. USB-powered tests cannot establish battery runtime.

## Timed battery run

Firmware 0.61.0 adds an optional offline measurement on microSD. Each
arm creates a new eight-digit hexadecimal CSV filename at the card root.
The file contains only run ID, elapsed milliseconds, display-on milliseconds,
terminal mV, charge status and sample type. No Wi-Fi or microphone is needed.

Use the assigned COM port after verifying the device. Arm only on an
unassigned, idle badge with the SD card in place. Keep the run ID printed
by the first command. Run the read command **after** the trial with that ID.
The two commands below show the separate operations.

```powershell
$folder = Join-Path $env:LOCALAPPDATA "EDITH\measurements"
$py = ".\pilot\.venv\Scripts\python.exe"
& $py -B -m pilot.discharge --port COM13 --folder $folder --arm
# After the battery run, reconnect USB and replace RUN_ID with the printed code.
& $py -B -m pilot.discharge --port COM13 --folder $folder --read RUN_ID
```

1. Verify the pack and starting charge independently. For a full-runtime
   test, start from a confirmed full charge. Note the time, workload and
   temperature. Unplug all external power with the badge running.
2. A settling interval of five seconds precedes the first sample. One
   checkpoint follows approximately every minute. For a quick recorder
   check allow at least 70 seconds. That interval cannot establish runtime
   to empty. For a normal use test, record the actual time to the chosen
   endpoint and any resets independently.
3. USB reconnection ends the run. The U row uses the last pre-reconnect
   sample. C means the charger indicated charging. T marks the 36-hour
   limit. A last S row only establishes that the badge ran at least that
   long. Power loss, a reset, an SD failure or an interrupted write can
   leave the file incomplete. The recorder never resumes after reset.
4. Read the run back on an idle badge. The tool checks row order and
   count, flags gaps and writes private JSON. Verify that host absence
   really meant battery-only operation. The badge can lose contact with
   a sleeping host while still receiving USB power. Use the card directly
   to inspect an incomplete trace, keeping only verified complete rows.

For actual discharge current, integrate a synchronised battery-side
measurement with the [current trace tools](../../../fleet/README.md#b17-current-traces).
A voltage drop is load dependent. The recorder cannot supply mA, remaining
mAh, or a percentage of capacity consumed. The SD writes add a small
unmeasured load. The externally timed endpoint is the reference for a
complete run. A partial run is a lower bound only.

### One badge on 2 January 2027

An enrolled ESP32-S3-LCD-1.54 running signed 0.55.0 in slot 1 received
0.61.0 over a temporary 2.4 GHz network. The desk authorised the transfer
over USB. It verified the signed image in slot 0, the Kube32 readiness
interval, and the final valid boot state. The inactive 0.55.0 application
was retained. With the radio session cleared, a supervised USB disconnect
on the same boot produced four SD checkpoints. The in-memory interval
report independently matched the 169.61 s elapsed, 17.47 s display time
(10.30%) and terminal readings. Both reports use the same ADC and clock.

| Elapsed | Estimated battery voltage | Cumulative screen time |
| --- | --- | --- |
| 5.58 s | 4.119 V | 4.01 s |
| 65.73 s | 4.104 V | 17.37 s |
| 125.74 s | 4.098 V | 17.37 s |
| 169.61 s, USB returned | 4.095 V, cached before USB | 17.47 s |

The last row is the USB edge, with the most recent battery sample carried
forward. The charge flag was inactive and no scheduled row was missing.
The pack had been charging before this check. The voltage fell by 15 mV
in the first sampled minute, then 6 mV in the next. A linear extrapolation
would confuse initial settling and changing screen load with discharge.
The test establishes a short interval of operation. It does not measure
mAh, usable capacity or full runtime under conference Wi-Fi and audio load.

## Separate battery-only trials

1. **Normal use.** After confirming full charge, record the disconnect time
   independently. Run the badge from the cell with the normal six-second display
   timeout. Note the number of discovery sessions and questions. In a supervised
   run, note the time of the first normal shutdown. A reboot erases RAM. Use
   an independent timestamped battery-side logger to verify runtime through
   power loss. Do not bypass the pack cutoff to extend the test.
2. **Interim reading.** On the same boot, reconnect to the data host and send
   `i` to see the last host absence of at least ten seconds, screen-on duration
   and estimated starting and ending mV. The first reading allows five seconds
   to settle. USB host absence also occurs with a sleeping PC or power bank.
   Treat this as elapsed runtime only with all external power removed. Reattaching
   USB starts a new charging period, so this ends the uninterrupted trial.
3. **Powered off.** Start a separate full charge, disconnect, then use the
   power key to turn Edith off. Record the time and resting voltage externally.
   Compare at fixed intervals under similar conditions with a high-impedance
   meter or external logger. No serial reading is possible with Edith off.
   Connected standby includes pack protection and board leakage. Voltage drift
   alone does not quantify remaining mAh. For retained capacity compare energy
   delivered under the same workload and endpoint before and after storage.

For battery-side measurements use the [fleet integrator](../../../fleet/README.md)
on timestamped discharge current. Average mA times hours gives mAh. A label
of 1,000 mAh at 3.7 V implies 3.7 Wh nominal. For 12 hours with a 20% reserve,
the planning ceiling is 800 / 12 = 66.67 mA at the battery. Capacity, load and
runtime all need measurement. USB input also supplies the board and includes
conversion losses.

## First iteration · 1,000 mAh

Use `python -m fleet budget --average-ma 80` from the repository root.
Estimated hours to reserve = 800 mAh / whole-badge average mA. For example,
80 mA gives 10 hours to reserve and 12.5 hours to nominal empty. These
are scenarios. No battery-side current trace is available for this board.
Integrate a representative battery trace with `python -m fleet power`
to replace assumptions, including wake-ups, radio bursts and retries.

For the [12-hour workload](../../../docs/BOARD-TRIAL.md), multiply the
battery-side averages for session, networking, screen and Q&A respectively
by 8, 3, 0.5 and 0.5 hours, then sum the mAh. For example, assuming 50,
75, 120 and 150 mA gives 400 + 225 + 60 + 75 = 760 mAh. That leaves
240 mAh, or just 40 mAh beyond the intended reserve. An extra 5 mA over
the eight-hour session alone consumes this margin.

One startup, 12 exchanges and six questions produce at most 1.94 seconds
of sound, plus 0.665 seconds of silent output frames. At an illustrative
100 mA extra during those frames, the contribution is 0.072 mAh before
codec setup and shutdown. Include all of it in a real trace. Avoid adding
it twice when the measured phase averages already cover sound.
