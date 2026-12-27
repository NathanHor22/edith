# Single-badge battery trials

The [Waveshare ESP32-S3-LCD-1.54 schematic](https://files.waveshare.com/wiki/ESP32-S3-Touch-LCD-1.54/ESP32-S3-LCD-1.54-Schematic.pdf)
shows R27/R32 (200 kΩ / 100 kΩ) feeding GPIO1 and the
[ETA6098](https://datasheet4u.com/pdf/1546051/ETA6098.pdf) STAT output on GPIO3.
The charger controls charging independently. Edith samples the pins and never
changes the current setting. Neither pin measures current or stored capacity.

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
of 4,000 mAh at 3.7 V implies 14.8 Wh nominal. For 12 hours with a 20% reserve,
the planning ceiling is 3,200 / 12 = 266.7 mA at the battery. Capacity, load and
runtime all need measurement. USB input also supplies the board and includes
conversion losses.
