# Phase 12 · Local short-question trials

Use the [Phase 10 Stable recipe](PHASE10.md#repeat-on-this-pc) as the
control. These switches only affect the benchmark. Keep the desktop,
the venue worker and the physical badge on their existing configuration.

## Method

Start a fresh Python process each time on the same RTX 3060. Keep 24 worker
slots, two audio preparation threads, at most eight Large rows, the full
encoder window, FP16, beam five, the student thresholds and the paired
rechecks. Keep vocabulary hints identical. The normal single-clip reader
uses its configured hotwords while the batched reader uses its existing
prompt. This comparison leaves the environment override unset for all runs.

Starting with the Phase 10 PowerShell variables, run the control once
and then add each trial switch to a new invocation.

```powershell
Remove-Item Env:EDITH_VOICE_HOTWORDS -ErrorAction SilentlyContinue
$burst = @('--clips', "$old/short", '--count', '500', '--private', '--simultaneous',
           '--score-references', "$old/short/refs.txt", '--measure-gpu', '0',
           '--gpu-cooling', '0', '78', '68')
$control = Join-Path $env:TEMP "phase12-$([guid]::NewGuid()).json"
& $v -B -u voice/bench/burst.py @only @burst --save-wording $control
& $v -B -u voice/bench/burst.py @only @burst --trial-adaptive --compare-wording $control
```

The clock starts at simultaneous upload requests and stops at 500 private
drafts. Warmup and fixture encoding are outside the timer. Each badge has
its own claim, decode and draft. These are 48 synthetic scripts repeated
across 500 badges, averaging 2.08 seconds of source speech with silence
padding to 20 seconds. Loopback results cannot establish sustained venue
throughput or accuracy for long, noisy questions.

The optional control file stores scores and hashes of normalized synthetic
text, with no recordings or raw transcripts. Keep it local and use only
with test data. Use the same WAVs in the same order. A different reference
list fails the comparison. After timing, compare the normalized output,
edit distance and marked phrase for each badge against its control. Reject a
candidate with any new phrase loss, worse individual edit count, empty
draft or failed Large batch. Inspect changed wording even at equal scores.
The earlier Phase 10 target is at least 470 phrases, at most 227 edits in
3,495 units and zero empty drafts. Keep the [release checks](MINUTE.md#3-qualify-a-candidate)
for a future rollout.

## 12A · Adaptive batching

The [scheduler](adaptive.py) starts an idle Large request without an
intentional wait. During a burst it collects up to the batch limit for
at most 90 ms from the oldest enqueue. When it acquires the shared GPU
lock it can consider up to two batches of ready rows. The oldest row goes
first, followed by overdue rows in order and then neighbours nearest its
unpadded speech length. No request is shortened. The 90 ms budget limits
collection only. A busy GPU or an existing backlog can still delay a row.
The original future follows each row through reordering and failure.

## Measured on 31 December 2026

| Trial | First | Median | p95 | Last | By 60 s | Cooling waits | Large batches¹ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Stable control | 1.536 s | 36.672 s | 70.557 s | 78.368 s | 409 | 3 / 15.72 s | 69 |
| 12A | 1.745 s | 37.443 s | 81.248 s | 87.879 s | 370 | 6 / 30.70 s | 75 |
| 12B alone | 1.581 s | 32.572 s | 74.290 s | 78.052 s | 396 | 4 / 22.08 s | 75 |
| 12C alone | 2.858 s | 43.350 s | 94.616 s | 98.509 s | 343 | 7 / 41.95 s | 76 |
| 12A + 12B + 12C | 1.782 s | 38.177 s | 82.503 s | 88.975 s | 380 | 6 / 34.91 s | 78 |

¹ Includes one warmup row. All completed trials routed 243 clips to Large with 10
additional paired retries. All 500 normalized transcripts matched, with
395 exact matches, 470 retained phrases, 227 edits and no empty outputs.
The control's per-badge scores were computed locally from the synthetic
drafts after the run. All 49 focused software checks passed.

12A remained opt-in. It took 9.511 seconds longer in this comparison and
did not reduce the number of batches. The two runs had different thermal
histories and background workloads. Work in flight continues during cooling,
so do not subtract pause totals. Each row is one successful run on a shared
Windows PC. Excluded starts include a control and two adaptive attempts
stopped by resource guards, and one startup failure in the NVIDIA driver.
The cause of the driver fault is unknown. Benchmark files were staged on
another drive and subsequent starts checked available system and GPU memory.

## 12B · Keep Large encoder output on CUDA

Run this independently of 12A to isolate the handoff.

```powershell
& $v -B -u voice/bench/burst.py @only @burst --trial-device-output --compare-wording $control
$env:EDITH_TEST_CUDA_HANDOFF = '1'
& $v -B -m pytest -q voice/tests/test_device_output.py
```

The [device adapter](device_output.py) binds the full FP16 output to CUDA
device 0. It synchronizes the producer before giving the CTranslate2 decoder
a view of the same data. The view holds the ONNX tensor owner. Device,
shape, precision and pointer identity are checked on every batch. Input
features still come from the CPU. The output alone contains 1,500 × 1,280
FP16 values per question. Avoiding both directions of that copy for 243
questions removes about 1.87 GB of explicit transfers from this path.
Driver paging and kernel work can still dominate wall time.

On this PC the optional GPU tests check pointer identity, owner lifetime
under garbage collection, and bitwise equality with host output on a small
ONNX graph across two different batch sizes. Use the installed Phase 10
runtime versions. Repeat these tests before changing either runtime.
An early integration attempt compared the runtime's string device name
against an enum. It triggered single-item fallback and was stopped. The
corrected trial also checks for failed Large batches immediately after
warmup, before opening the timed session.

12B finished 0.316 s earlier than the control with a 4.100 s lower median
but a worse p95 and 13 fewer drafts at the deadline. The timing difference
in one pair of runs is inconclusive. There were no changed normalized
drafts, lost phrases, extra edits or empty drafts. The measured peak was
81 °C. All 24 focused tests passed, including both CUDA checks.

## 12C · Pace new jobs before a cooling stop

```powershell
& $v -B -u voice/bench/burst.py @only @burst --trial-thermal-pacing --compare-wording $control
```

The [pacing trial](pacing.py) estimates temperature one second ahead using
the last two readings, with at most 2 °C of projected rise. Ignore intervals
outside 0.5–3 seconds. When projected headroom falls to 3, 2 or 1 °C, space
new claims by 40, 80 or 120 ms respectively. An idle room starts immediately.
The queue reader waits before taking a lease. Existing work can finish.
These provisional intervals change admission timing only.

Keep the original temperature checks. A measured 78 °C still stops new
claims until a reading at or below 68 °C. These are scheduling thresholds,
not a cap on the physical GPU temperature. The test fails on a missing
sensor reading. Cancellation interrupts either kind of wait. Software tests
include a pacing delay that crosses the next mandatory sensor check.

The completed 12C run had 101 pacing waits totalling 7.03 seconds and seven
full stops. The sampled peak was 81 °C. All 500 normalized drafts matched
the control. It finished 20.141 seconds later. The first attempt triggered
the RAM guard and is excluded. The current spacing policy stays disabled
by default. Longer admission gaps can leave less work ready to batch.

## Combined checks

```powershell
& $v -B -u voice/bench/burst.py @only @burst --trial-adaptive --trial-device-output --trial-thermal-pacing --compare-wording $control
```

The separate [Phase 10 wording sets](PHASE10.md#wording-checks) cover 260
synthetic clips, including the scripts used for the repeated burst. This
is a regression test. It includes development examples and provides no
independent estimate of real conference accuracy.

In a fresh process per configuration, use the short-only reader on the
development, short test, held-out, phrase, mixed, challenge, contrast and
final sets in that order. Submit groups of up to 24 Opus clips within
each set, waiting for the group before starting the next. Use the same
78/68 °C guard between groups. Compare the original Stable model with
12A and 12B together. The offline scorer bypasses claim admission, so the
12C scheduler is only exercised in the timed burst.

On the completed runs all 260 normalized drafts matched across the two
configurations. Both had 173 exact matches, zero empty drafts, 184 edits
in 1,947 units and 189 of 224 marked phrases. These results reproduce the
earlier totals. Two incomplete comparison runs hit the RAM guard and were
discarded. The scheduler tests also verified that 500 simulated jobs
returned to the correct caller across multiple cooling cycles using a
fake sensor and decoder. That check provides no inference timing.

With all three switches enabled, the timed run completed 500 uploads
by 11.683 seconds, with 25 simultaneous uploads at peak. It retained all
500 connected clients, had 130 pacing waits totalling 10.58 seconds and
reached a sampled 81 °C. All normalized drafts matched the control. The
combined run took 10.607 seconds longer. A prior combined run was stopped
during contention for GPU memory and another hit the RAM guard. Both
were excluded. No temperature or paging settings were changed.

All 216 voice software tests passed with the [full burst, display and
offline replay flags](MINUTE.md#4-run-the-software-checks) and
`EDITH_TEST_CUDA_HANDOFF=1`. All nine temporarily staged benchmark and
training files were returned to their original paths and checked against
their original SHA-256 hashes.

**Decision.** Keep all three options experimental. No completed configuration
met the one-minute goal. Repeat with an idle GPU and comparable starting
temperatures before attributing timing changes to the code. Prioritize
the original Stable control for the next comparison.
