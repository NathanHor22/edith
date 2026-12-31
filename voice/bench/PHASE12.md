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

### Measured on 31 December 2026

| Trial | First | Median | p95 | Last | By 60 s | Cooling waits | Large batches¹ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Stable control | 1.536 s | 36.672 s | 70.557 s | 78.368 s | 409 | 3 / 15.72 s | 69 |
| 12A | 1.745 s | 37.443 s | 81.248 s | 87.879 s | 370 | 6 / 30.70 s | 75 |
| 12B alone | 1.581 s | 32.572 s | 74.290 s | 78.052 s | 396 | 4 / 22.08 s | 75 |

¹ Includes one warmup row. The control and 12A routed 243 clips to Large with 10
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
