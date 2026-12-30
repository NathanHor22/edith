# Phase 10 · Speeding up the second reading

30 December 2026. One Ryzen 5 3600, 16 GB of RAM and one RTX 3060
12 GB on Windows. **Keep the venue reader unchanged.** These are
opt-in experiments in the local benchmark. No new training, hosted
audio, firmware changes or transcript reuse.

## 500 simultaneous uploads

This repeats the [Phase 9 short workload](PHASE9.md#500-simultaneous-short-questions).
There are 48 synthetic questions repeated ten times and another copy
of the first 20. Source speech averages 2.08 seconds. Padding to 20
seconds of Opus does not simulate 20 seconds of continuous speech.
The timer starts with 500 simultaneous upload permit requests. It
stops at the last completed draft in the private speaker browser.
Startup, recording, venue Wi-Fi, grouping and public posting are excluded.

| Rule | First | Median | p95 | Last | By 60 s | Edits | Phrases kept |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Phase 9 preserve, 24 workers | 1.728 s | 45.946 s | 88.093 s | 96.279 s | 337 | 227 | 470 |
| Phase 10 checked | 1.547 s | 33.616 s | 71.200 s | 74.470 s | 421 | 227 | 470 |
| Phase 10 stable | 1.701 s | 40.975 s | 79.275 s | 85.445 s | 369 | 227 | 470 |

**Stable is the accuracy candidate.** It finished 10.834 seconds earlier
than the 24-worker Phase 9 run and missed the deadline by 25.445 seconds.
The faster checked run regressed on a separate wording check. Both
Phase 10 runs returned 395 exact drafts, 227 edits in 3,495 units and
470 of 500 marked phrases. All 500 clients stayed online. The projector
remained empty. Server uploads peaked at 25 and the final receipts
arrived in 9.648 and 9.147 seconds, respectively.

With 24 workers, two audio preparation threads, a Large cap of eight
and the long reader unloaded, both trials skipped 22 student calls,
sent 243 questions to Large and rechecked 10 of them with the original
reader. The batch cap is a ceiling. The stable run used 87 Large
batches including warmup, with one to seven rows per batch. Both
timings include cooling and all rechecks.

| Run | GPU before launch | Sampled peak | Cooling pauses | Time paused |
| --- | ---: | ---: | ---: | ---: |
| Checked | 66°C | 82°C | 8 | 34.51 s |
| Stable | 67°C | 83°C | 10 | 49.25 s |

Each row is one warm trial. Phase 9 used two preparation processes,
a Large cap of 12 and a cooling threshold of 82°C with resumption at
70°C. Phase 10 paused new claims at 78°C until 68°C. Jobs already in
flight can continue during a pause. Subtracting the wait would give
a misleading completion time. The timings cannot isolate the cost of
the fixed pairs or establish repeatability.

## Where the time goes

The 48-question set sends 23 recordings to Malaysian Whisper Large v3
Turbo. In an isolated test we kept those 23 inputs fixed, precomputed
their features and timed batched generation. Batch caps of 8, 12 and
16 gave the following totals in seconds. The last batch can be smaller.

| Pass | 8 | 12 | 16 |
| --- | ---: | ---: | ---: |
| Large, FP16 | 5.860 | 5.828 | 5.844 |
| Large, INT8 with FP16 | 5.297 | 5.220 | 5.250 |

For the 48 student inputs with the normal 10-second window, FP16 took
0.812 seconds at a cap of 24, compared with 0.985 seconds at 12.
INT8 took 0.860 and 1.157 seconds respectively. Shortening the FP16
window to six or eight seconds lost a marked phrase. Keep the student's
original window, precision and batch cap of 24.

An alternative [encoder](large_engine.py) took 1.516 and 1.499 seconds
for two passes over the first 12 clips, including the original beam-5
decoder. The corresponding CTranslate2 passes each took 3.234 seconds.
These are short probes on precomputed features. They exclude queueing,
audio preparation, inter-batch cooling, upload and display time and
cannot predict a full burst.

## Benchmark options

All five options require the [Phase 9 preserve rule](short_gate.py).
The benchmark shares one lock across GPU batch calls. Each decoder
can fill its queue and the CPU can work while a different batch runs.
Only the batched path uses the replacement encoder. A failed batch on
the experimental Large decoder invalidates the run even if a local
single-clip retry recovers a draft.

| `--trial-large-engine` | Behavior |
| --- | --- |
| `fp16` | CTranslate2 FP16 control |
| `int8` | CTranslate2 `int8_float16` for Large, with a precision check |
| `fused` | ONNX Runtime CUDA FP16 encoder with the existing CTranslate2 decoder |
| `checked` | Fused path with selective rereading by the original FP16 model |
| `stable` | Checked path with fixed pairs for retries and borderline bilingual scores |

Two decisions can bypass the student entirely. A CPU reading containing
an existing sensitive cue (for example a digit or “without”) cannot
take the Phase 9 mixed or accepted path, regardless of the student
output. If it contains Han characters, keep the CPU reading. Otherwise
send it directly to Large. Tests compare the two choices against the
unmodified preserve rule, including empty and invalid student results.

For the fused path we verify the digest of the exact Phase 9 checkpoint
before reading its tensor layout. We export the 32 encoder blocks,
including all 1,500 positions, to temporary external weights. Each block
uses a fused attention operator with 20 heads. The ONNX session requires
CUDA device 0 and prohibits a CPU fallback. The source weights stay
read-only. The original reader supplies prompts, language detection,
beam search and tokenization. Floating-point execution and batch shapes
can change wording.

The checked path asks for a second FP16 reading if a student clause of at
least three Latin word runs has no whole words in common with the Large
draft. This heuristic cannot detect every changed name, number or Chinese
clause. The reread uses the same audio and original model. It replaces the complete primary
reading if usable. If it fails, the first usable draft remains. No text
is spliced and no reference or language label affects a decision.

## Wording checks

We prepared 260 synthetic clips with Opus, using the [Phase 9 scripts](PHASE9.md).
For an initial comparison we used the same CPU and student decisions
across engines. Of the 260 clips, 139 needed a Large pass. Using batches
of up to 12, the FP16 control made 186 mixed-unit edits. INT8 made 184
and the fused encoder made 193. Aggregate improvements hid changes to
individual clips. INT8 worsened three recordings and improved four.
The fused encoder improved two and worsened two, including a Malay
answer that devolved into a string of syllables. This motivated the
clause check. Those examples are now development data.

The following **stable** checks include the long GPU reader. The benchmark
loaded both paths and used 24 workers, two preparation threads and a Large
batch cap of eight. These measurements include actual routing and
retries. Transcripts can vary with batch shape. Edits compare normalized
words, digits and Han characters, with one insertion, deletion or
substitution per edit.

| Set | Phase 9 edits | Phase 10 edits | Phase 9 phrases | Phase 10 phrases |
| --- | ---: | ---: | ---: | ---: |
| Development | 11 / 154 | 11 / 154 | — | — |
| 44 legacy clips | 56 / 391 | 56 / 391 | 22 / 32 | 22 / 32 |
| 48 short test clips | 22 / 337 | 22 / 337 | 45 / 48 | 45 / 48 |
| Phase 8 challenge | 40 / 360 | 39 / 360 | 41 / 48 | 42 / 48 |
| Phase 9 diagnostic | 29 / 348 | 28 / 348 | 39 / 48 | 40 / 48 |
| Phase 9 final | 28 / 357 | 28 / 357 | 40 / 48 | 40 / 48 |
| Clean read speech | 377 / 1,723 | 375 / 1,723 | — | — |
| Joined language changes | 192 / 1,047 | 192 / 1,047 | — | — |
| Simulated crowd | 496 / 1,047 | 496 / 1,047 | — | — |

Across the 260 synthetic clips the stable path kept 189 of 224 marked
phrases, up from 187, with 184 edits in 1,947 units compared with 186.
It recovered Amin and Farid. No earlier marked phrase was lost and no
clip cost more edits. Four other transcripts changed after normalization
without changing their edit counts. The stable reader retained 10 of 16 names, 14 of 16 numbers and
all 16 negatives in the [Phase 9 final set](phase9-final.tsv). Those
48 examples are a regression check here. No independent real-world
conference accuracy estimate follows from these scores.

The full run processed 294 short and 86 long clips with no empty long
results. Both 24-clip language-switch and crowd checks followed the
unchanged long reader. See [Phase 6](PHASE6.md) for the public speech,
licenses and simulated overlap conditions.

### Why check borderline scores again

The first checked run still had three extra edits on the legacy set and
lost 七点半 (half past seven) in the Phase 9 diagnostic. To isolate the
cause, the same Opus input was decoded in different batch shapes, adding
zero features for unused slots.

- The student wrote the same mixed sentence at every tested size. Its
  average log probability was −0.10036 for one row, −0.09928 for two,
  −0.10129 for four and −0.09930 for 24. Crossing −0.10 changed the
  selected reader and lost the time.
- A single-row FP16 reread translated a Malay ending to “Call out on a
  telephone”. The same clip with two, four, eight or 12 rows kept the
  word “telefon” and produced the earlier pair's wording. The earlier
  pair also missed part of that ending.

The stable variant rechecks bilingual student scores within 0.005 of
either threshold with two rows, unless already batched in pairs. It
also batches the original FP16 rereads in pairs. An odd final row gets
one blank partner. No audio is duplicated and the blank answer is
discarded. This is a narrow, empirically chosen rule. It does not
make every floating-point output deterministic.

## Operating limits

Three early runs stopped at the memory or disk watchdog. With only
a few GB free on C, the Windows page file expanded during GPU inference.
Staging benchmark checkpoints temporarily on D freed about 5 GB.
After testing, all six directories were restored and their contents
verified against the temporary copies before cleanup.
A later run ended after 255 reported drafts with an NVIDIA driver error
in the Windows event log. The cause is unconfirmed. We serialized GPU
batches and set earlier cooling thresholds for the subsequent trials.
No failed run contributes to the timing results. Do not disable cooling
or modify the system paging configuration to reproduce a score.

## Repeat on this PC

Use the [Phase 7 Windows setup](PHASE7.md#repeat-on-windows) including
the GPU ONNX Runtime, cuBLAS, CUDA path, 500 short fixtures and single
threaded CPU math libraries. The [Phase 9 setup](PHASE9.md#repeat-locally)
covers the other synthetic fixtures. The measured installation had
CTranslate2 4.9.5 and ONNX Runtime GPU 1.23.2. Keep CUDA and browser
processes isolated from unrelated load. Leave space on the system
drive for paging even when the scratch directory is on another drive.
The temporary encoder export needs about 1.28 GB on the scratch drive.

```powershell
$t = 'C:/tmp/edith-tools'
$v = './voice/.venv/Scripts/python.exe'
$p = 'D:/edith-qa-phase10'
$old = 'D:/edith-qa-phase7'
New-Item -ItemType Directory -Path "$p/tmp" -Force | Out-Null
$env:TEMP = "$p/tmp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PYTHONPATH = "$old/runtime;$old/graph;$(Resolve-Path './voice/bench');$(Resolve-Path './voice')"
$large = "$t/whisper-malaysia-028"
$short = @('--trial-short-pair', $large, "$t/edith-0283-Transducer",
           '--trial-short-gate', "$t/qa-distill/pilot/ct2", '--trial-short-preserve',
           '--trial-large-engine', 'stable', '--trial-large-batch', '8')
$common = @('--device', 'cuda', '--workers', '24', '--batch-size', '16',
            '--trial-prep-slots', '2') + $short
$only = @('--model', $large, '--trial-short-only') + $common
$both = @('--model', "$t/scicom-v8-Transducer", '--trial-scicom-gpu') + $common
& $v -B -u voice/bench/score.py @both --clips "$t/qa-distill/audio/test" --student-labels
& $v -B -u voice/bench/score.py @both --clips 'D:/edith-qa-phase9/blind/final' --student-labels
& $v -B -u voice/bench/burst.py @only --clips "$old/short" --count 500 --private --simultaneous --score-references "$old/short/refs.txt" --measure-gpu 0 --gpu-cooling 0 78 68
```

Use a fresh process for each timing. Change only the engine or batch cap
when comparing experiments. The allowed Large caps are 8, 12 and 16.
The burst reports the final speaker time, route counts, batch histogram
including warmup and GPU pauses. A retry is extra work on an existing
claim. Do not add it to the number of submitted questions. These are
diagnostic tests. Keep the [release checks](MINUTE.md#3-qualify-a-candidate)
for human speech, concurrent live audio and physical badges.

All 186 [voice software tests](MINUTE.md#4-run-the-software-checks)
passed with the burst, display and offline RTC flags enabled. The
[engine tests](../tests/test_large_engine.py) cover checkpoint validation,
batch serialization, row isolation, failure handling and routing.
