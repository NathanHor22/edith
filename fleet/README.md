# Edith venue fleet tooling

## Compact and touchscreen comparison

`python -m fleet.board_trial pairs.json` checks three or more paired
12-hour observations with both wearing orders represented. See
[`example()`](test_board_trial.py) for the input structure. Use
`source: synthetic` for simulation. For actual observations use
`source: measured` and report reserve from measured usable capacity,
rounded down. Each pair must use comparable batteries, content, workload
and readability. Record read and unaided submit as [successes, attempts].
Count a read only if the wearer recognises the match code at one metre
within three seconds. The result screens candidates for further comfort
and voice trials. It cannot decide physical fit.

## Three battery measurements

Run `python -m fleet.battery_trial KIND FILE.csv` on separate saved traces.
Use `--max-gap-s` for the permitted sampling interval (default five seconds).

* `charge` expects `time_s,into_pack_ma,status` from an external meter and
  verified charger states `charging` and `complete`. A minute of continuous
  completion confirms a transition. Use `--known-start` only when t=0 really
  was the start. Input mAh measures the observed interval only. A USB current
  reading includes board consumption and cannot stand in for pack current.
* `runtime` reads the battery-side discharge trace described below, using
  the first iteration's 1,000 mAh planning capacity and a 20% reserve.
  Use `--capacity-mah` for a different pack or a measured usable capacity.
* `retention` uses `time_s,resting_mv` readings under the same powered-off
  conditions. It reports elapsed time and voltage change only. Measuring
  remaining mAh requires a separate capacity measurement.

Existing voltage and charger-pin logs do not contain the necessary current
readings. The tests use invented traces and make no physical runtime claim.

For live health on enrolled compact badges see the
[Kube32 bridge](../pilot/README.md#kube32-health-monitor) and its
[wireless mode](../pilot/README.md#wireless-health). The [maintenance desk](../pilot/UPDATES.md)
uses Kube32 Node and Lease reports to gate signed per-device updates. It does
not submit a Kube32 `FirmwareRollout`. The commands below analyse saved data.

Use Python 3.9+ from the repository root. The CLI reads saved artifacts and sends no network or
device commands. Results are JSON. The Python standard library is the only dependency.

```powershell
py -B -m fleet diag serial.txt
py -B -m fleet workers worker-signals.jsonl --event pilot --as-of 75
py -B -m fleet canary canary-evidence.json
py -B -m fleet budget --average-ma 80
py -B -m fleet power current.csv --capacity-mah 1000 --reserve 0.2 --max-gap-s 2
py -B -m fleet rehearse 25
py -B -m fleet rehearse 100
py -B -m fleet rehearse 500
py -B -m unittest discover -s fleet -v
```

## B15 diagnostics and worker signals

Give `diag` a saved serial stream from one badge. It reads the `diag up` lines emitted by
`firmware/edith/src/main.c`, including ESP-IDF ANSI colour output. The report counts malformed lines
and possible resets inferred from uptime or counter regressions. Display state describes the panel.
Worker liveness and radio sleep come from the venue signal stream.

`workers` accepts venue-collected JSONL in capture order, with integer seconds on a single venue
clock. These are local tooling inputs that a trusted venue collector must produce. Scope the file to
one event and use opaque worker IDs. An event mismatch or a clock regression rejects the replay.
The first connect carries cursor 0. A session change uses a strictly increasing cursor. Set
`session` to null to close the session.

```jsonl
{"event":"pilot","at":0,"kind":"session","cursor":1,"session":"qa-a"}
{"event":"pilot","at":0,"kind":"connect","worker":"badge-01","cursor":0}
{"event":"pilot","at":5,"kind":"heartbeat","worker":"badge-01"}
{"event":"pilot","at":6,"kind":"sleep","worker":"badge-01","wake_at":60}
{"event":"pilot","at":40,"kind":"session","cursor":2,"session":null}
{"event":"pilot","at":60,"kind":"connect","worker":"badge-01","cursor":1}
```

An active worker is due at 5 seconds and offline at 15 seconds after its last connect or
heartbeat. An announced sleeper stays sleeping until `wake_at` and then has 15 seconds to
reconnect. A reconnect reports the current session and cursor, including a closed session. The
observer has no reboot action. The CLI exits 1 when the diagnostic input contains malformed
diagnostic lines or yields zero samples. Invalid input exits 2.

## B16 offline canary evidence

Supply one JSON object with the following fields. The outer fields are operator evidence. The
`node` and `rollout` sections use the documented Kube32 metadata, annotations and rollout status.
A complete synthetic input is available as `evidence()` in [test_fleet.py](test_fleet.py).

| Fields | Expected evidence |
| --- | --- |
| `maintenance_window`, `live_session`, `management_available` | Boolean observations from the same maintenance window. |
| `safety` | Explicit false for `recipient_disclosure`, `acknowledged_record_lost` and `unsafe_reassignment`. |
| `board`, `chip`, `ring`, `worker`, `uid` | Board label, chip label, operator-assigned canary ring, selected node name and its pinned UID. |
| `candidate_sha256`, `previous_sha256`, `image_bytes` | Full lowercase hashes for the candidate and known-good image, and the candidate byte count. |
| `signed_board_image_verified`, `paused_selection_verified`, `expected_fault` | Attest that the signed image matches the board and that the controller advertised selector and pause support and showed the pinned selection while paused. Mark intentional fault images explicitly. |
| `node`, `rollout` | Saved, contemporaneous canary Node and FirmwareRollout objects. The required selector combines chip, board, ring and the empty worker role label. |

`canary_pass` exits 0 and means the sole pinned canary reported Ready, ran the confirmed candidate
digest and completed its rollout. `hold` exits 3 while management is unavailable or the rollout
is in progress, paused or blocked. `stop` exits 1. A failed rollout can verify rollback only with
the failed candidate hash, the RolledBack condition and a Ready canary on the confirmed baseline
digest. Capture those observations promptly because the failure annotation may be cleared. A
verified rollback still stops promotion. The checker trusts operator attestations and local
snapshots. Its tests use synthetic observations. The Edith worker, signing and A/B layouts,
and live Kube32 interoperability need field verification. [Kube32 rollout contract](https://github.com/NathanHor22/kube32-test-re-version-5/blob/main/docs/firmware-updates.md)

## B17 current traces

Export battery-side draw with USB charging disconnected and keep the trace within one trial.
Choose the maximum gap based on the sampler cadence and the shortest event you need to measure.
Use meaningful states such as idle, view, discovery, recording and upload.

```csv
time_s,current_ma,state
0,30,idle
1,200,view
2,180,view
```

The integrator uses trapezoids between samples and assigns each interval to its starting state.
Sample each state transition to improve attribution. Compare both board variants and worker-on
and worker-off traces under the same workload. Runtime projections assume the sampled workload
repeats. The measured checks require 12 or 16 hours of samples with integrated draw within the
usable battery capacity at that checkpoint. The default capacity and reserve are planning values.
An all-zero trace reports unknown projected runtime.

## Field rehearsal

The deterministic rehearsal models venue loss, an intentionally sleeping subset, session recovery,
an in-memory SQLite snapshot and restore, lost acknowledgements, deduplication, bounded retry
batches and receipt accounting on return. The queue age uses an assumed 25 receipts per five
seconds. Record actual association and discovery times, wrong-peer rate, battery reserve,
transcript latency and verified wipes at field trials. The rehearsal uses synthetic identities
and records and measures no radio, device, transcription or live service capacity.
