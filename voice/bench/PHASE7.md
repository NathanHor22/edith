# Phase 7 · Batched Malaysian transcription on the RTX 3060

30 December 2026. The goal was to recover the slower CPU reader's
mixed-language accuracy while meeting the one-minute deadline on the existing
PC. The [Phase 6 split](PHASE6.md) changed models depending on load.
The first test keeps the model fixed for all 500 attendees. A second
uses the earlier pair for short speech and the faster model for long
speech. Queue depth never decides which reader someone gets.

## Time to completed private drafts

Same 24 [FLEURS language changes](PHASE6.md#data-and-limits) repeated
across 500 simulated badges. The recordings average 18.42 seconds before
padding to 20-second Opus. A fresh warm run starts at simultaneous requests
for upload permits and ends at the last completed draft on the speaker's
private screen. Includes loopback uploads, storage and recognition.
Excludes recording, venue Wi-Fi, model startup, grouping and public posting.

| Reader | First | Median | p95 | Last | Within 60 s | Edits / 21,802 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Phase 6 CPU | 1.998 s | 65.126 s | 115.942 s | 120.426 s | 228 | 3,950 (18.12%) |
| Phase 6 split | 1.775 s | 29.496 s | 53.448 s | 56.545 s | 500 | 8,977 (41.18%) |
| GPU run 1 | 1.440 s | 20.498 s | 35.655 s | 36.826 s | 500 | 3,993 (18.31%) |
| GPU run 2 | 1.357 s | 20.549 s | 35.308 s | 37.052 s | 500 | 3,993 (18.31%) |
| GPU run 3 | 1.358 s | 19.084 s | 33.157 s | 34.311 s | 500 | 3,993 (18.31%) |

All three complete runs had 500 online clients, 500 independently processed
drafts, 21 exact matches, zero empty results, a server peak of 25 active
uploads and an empty projector. The highest sampled GPU temperature was
70°C with no cooling pauses. The worst time left 22.948 seconds of margin.
Relative to the fast split, there were 4,984 fewer edits. The CPU reader
still made 43 fewer edits than the new reader. Repetition magnifies small
differences. The edit rate counts insertions, deletions and substitutions
per reference word, number or Han character. It does not measure how many
questions retained their meaning.

## Mixing long and short questions

[The fixture](mixed_load.py) interleaves four long recordings with one
short recording in badge ID order. Actual arrival order depends on upload
timing. The 400 long items cycle through the same 24 FLEURS pairs. The
100 short ones repeat the [48 labelled synthetic questions](student-check.tsv)
twice, then repeat the first four once more. The 80/20 ratio is a stress
test assumption. There is no measurement of the typical venue mix.

Both paths are warm. Use 32 worker slots, two preparation processes,
up to 16 GPU transducer rows, up to 24 Whisper rows and three CPU readers.
Mean duration is 15.15 seconds before padding. Score the completed private
draft for each badge. Only the short references have marked phrases.
These are different inputs from the all-long table, so the edit rates
cannot be used to rank the readers across tables.

| Run | First | Median | p95 | Last | Within 60 s | Edits / 18,158 | Phrases / 100 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2.260 s | 29.604 s | 53.308 s | 54.405 s | 500 | 3,262 (17.96%) | 90 |
| 2 | 2.245 s | 32.369 s | 53.597 s | 54.390 s | 500 | 3,262 (17.96%) | 90 |
| 3 | 2.164 s | 29.955 s | 55.287 s | 56.362 s | 500 | 3,262 (17.96%) | 90 |

All three completed every draft on its first claim. Each sent 100
recordings to the original pair and 400 to GPU v8. There were no empty
answers or transcription retries, 91 exact matches and 500 connected clients per run.
The server admitted at most 25 uploads at once and the projector stayed
clear. Peak sampled temperatures were 80, 81 and 82°C. Run 3 included a
3.14-second cooling pause. Its margin was only 3.638 seconds, short of
the ten seconds proposed for rehearsal.

### When everyone asks a short question

The same configuration processed a separate burst of the 48 short
questions repeated ten times, followed by the first 20 again. All had
a required phrase. The slower pair therefore handled the entire queue.

The single run reached **175/500 within 60 seconds**. The first draft
appeared at 2.678 seconds, median at 92.300, p95 at 173.280 and last at
183.060. Mean source speech was 2.08 seconds. The last receipt arrived
at 9.456 seconds. All clients stayed online, no answer was empty, and no
draft went to the projector. There were 375 exact matches, 307 edits in
3,495 units (8.78%) and 450/500 marked phrases kept.

There were 12 cooling pauses on new claims, totalling 99.39 seconds.
The sampled peak was 84°C. In-flight work can continue during a pause,
so subtracting that time cannot predict an unthrottled run. Keep the
temperature guard. This rules out promising 500 in a minute for an
unknown question mix. The next experiment should reduce expensive
second readings of short questions. Calibrate the decision on separate
development speech and count every lost name, amount or negative.

## Separate wording checks

The optional `--trial-short-pair` uses the earlier Malaysian Whisper Large
v3 Turbo and Scicom v6 Transducer for **less than eight seconds of detected
speech**. This uses the same speech threshold as Phase 6. Silence and Opus
padding do not count. Both readers see the same prepared clip and the pair
retains its private alternative. Longer questions use GPU Scicom v8.
An empty or punctuation-only long answer goes back to the pair.
Neither queue depth nor reference text determines who gets a second reading.

| Check | Earlier pair | GPU v8 alone | Combined |
| --- | ---: | ---: | ---: |
| 44 short synthetic questions, edits / 391 | 56 | 149 | 56 |
| Required phrases kept / 32 | 22 | 16 | 22 |
| 48 other synthetic questions, edits / 337 | 30 | 118 | 30 |
| Required phrases kept / 48 | 43 | 26 | 43 |
| Clean human speech, edits / 1,723 | 494 | 288 | 377 |
| Joined languages, edits / 1,047 | 182 | 192 | 192 |
| Simulated crowd, edits / 1,047 | 486 | 496 | 496 |
| 12 long synthetic composites, edits / 706 | 417 | 446 | 446 |

Earlier scores come from [the original short checks](MINUTE.md),
[the 48-question test](DISTILL.md) and [Phase 6](PHASE6.md). For the new
checks, each reader was loaded once for the eight sets. Across 224 clips
the combined trial sent 126 to the pair and 98 to GPU v8, with no empty
GPU retries. The combined reader returned no empty results. GPU v8 alone
returned ten empty results on each short suite. The 92 short synthetic
questions all went to the earlier pair. Matching those scores shows that
routing preserved the old behavior on these examples. It gives no evidence
of improvement on new speakers. In the 12-question phrase check the pair
still missed a name, a negative and two mixed phrases.

On the simulated crowd set both new configurations made 47.37 edits per
100 units. Neither improves on the earlier pair for this condition.
Keep the pilot unchanged. Require an independent trial with consented
Malaysian conference questions, actual microphones and venue Wi-Fi before
considering a rollout. Follow the [release checks](MINUTE.md#3-qualify-a-candidate).

## What changed

Use the same [pretrained offline Scicom v8 Transducer](PRETRAINED.md#checkpoints)
for **every** clip in the all-long test. This experiment used no new training
or transcript cache. Pretraining overlap with public clips is unknown. The [trial](scicom_gpu.py) is only available through the
benchmark CLIs. No change to the venue worker, live audio or badge firmware.

- Check the four files against the pinned SHA-256 digests. Expand the 236
  encoder matrices and the single joiner matrix in memory using the published
  scales and zero points. Replace the dynamic integer products with float
  products and validate both graphs. This avoids quantizing activations
  across unrelated speakers. The source weights remain quantized in the
  downloaded files. The conversion cannot recover the original training
  precision. The CPU and GPU can therefore choose different words.
- Decode Opus and find speech in two CPU processes. Leave pauses intact and
  keep 200 ms on each side. Compute 80 Kaldi filterbank values every 10 ms.
  Collect young Python objects after each recording to release native audio
  buffers. The preparation processes return only the features.
- Process the encoder in pairs of up to 2,000 frames per question, with
  independent lengths and padding. Discard the extra row of an odd pair.
  The fixed shape limits allocation churn. Cap each CUDA session's arena
  at 1 GiB. This excludes driver, library, host and browser allocations.
- Group up to 16 questions for greedy decoding. The CPU predictor holds
  two token IDs per attendee. Score six frames at once on the GPU assuming
  no output. Accept blanks and the **first** emitted token only. Recompute
  later frames with the new context. Ignore anything past that row's
  encoded length. No concatenation, language hint or shared text.
- The [tests](../tests/test_scicom_gpu.py) compare the lookahead against
  a frame-by-frame decoder on controlled scores, including empty and
  unequal lengths. This verifies the algorithm separately from numerical
  changes in the real model. A missing CUDA provider is a failed trial.

## Resource limits observed

Earlier attempts stopped before a complete score. A full encoder batch of
24 exhausted memory. Reducing to eight still left little headroom, with
an upload failure and a temperature read failure on separate attempts.
With encoder pairs, a local memory guard stopped an early trial after
251 drafts. Reclaiming young objects after each clip held a separate
120-clip preparation probe near 100 MiB per process. One more run ran
out of disk space on the system volume. The completed runs used a separate
scratch drive for the temporary journal, browser and logs. The isolated
runtime was moved to the scratch drive after the first success, with all
525 copied files checked by hash.

The completed runs used the standard burst harness with a local Windows
watchdog sampling available memory every 250 ms. It would interrupt
below 480 MiB available physical memory or 850 MiB available commit.
No reported timing hit either condition. Keep temperature
monitoring enabled and allow space for the Windows page file.

## Repeat on Windows

Start with the existing [voice environment](MINUTE.md#how-to-repeat-it)
and the [Phase 6 fixtures](PHASE6.md#how-to-repeat). Use a fresh scratch
directory with room for CUDA packages, browser profiles and the test journal.
Keep the machine's system drive clear for paging. Use a new PowerShell
session so these overrides only apply to the benchmark. The trial used
Python 3.12, the existing cuBLAS 12.6.4.1 and the following extra packages.
The separate target keeps the venue's CPU ONNX Runtime installation intact.

```powershell
$t = 'C:/tmp/edith-tools'
$v = './voice/.venv/Scripts/python.exe'
$fixture = "$t/qa-eval6/check"
$trial = 'D:/edith-qa-phase7'
New-Item -ItemType Directory -Path "$trial/tmp" -Force | Out-Null
$env:TEMP = "$trial/tmp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:UV_CACHE_DIR = "$trial/cache"
uv pip install --python $v --target "$trial/graph" --no-deps --only-binary :all: onnx==1.19.1 ml_dtypes==0.5.4 kaldi-native-fbank==1.22.3
uv pip install --python $v --target "$trial/runtime" --no-deps --only-binary :all: onnxruntime-gpu==1.23.2 nvidia-cudnn-cu12==9.5.1.17 nvidia-cuda-runtime-cu12==12.6.77 nvidia-cufft-cu12==11.3.0.4 nvidia-curand-cu12==10.3.7.77 nvidia-cuda-nvrtc-cu12==12.6.77
$env:PYTHONPATH = "$trial/runtime;$trial/graph;$(Resolve-Path './voice/bench');$(Resolve-Path './voice')"
$bins = (Get-ChildItem "$trial/runtime/nvidia" -Directory | ForEach-Object { Join-Path $_.FullName 'bin' }) -join ';'
$env:PATH = "$bins;$t/cuda-028/nvidia/cublas/bin;$(Resolve-Path './voice/.venv/Lib/site-packages/ctranslate2');$env:PATH"
$env:HF_HUB_OFFLINE = '1'
$env:PYTHONUTF8 = '1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$a = @('--model', "$t/scicom-v8-Transducer", '--device', 'cuda', '--workers', '24',
       '--batch-size', '16', '--trial-scicom-gpu', '--trial-prep-processes', '2')
$burst = @('--clips', "$fixture/load", '--count', '500', '--private', '--simultaneous',
           '--score-references', "$fixture/load/refs.txt", '--measure-gpu', '0',
           '--gpu-cooling', '0', '82', '70')
& $v -B -u voice/bench/burst.py @a @burst
foreach ($set in 'clean','switch','crowd') {
    & $v -B voice/bench/score.py @a --clips "$fixture/$set" --references "$fixture/$set/refs.txt"
}
& $v -B voice/bench/score.py @a --clips "$t/batch052-1798471368024" --references voice/bench/held-out.tsv
& $v -B voice/bench/score.py @a --clips "$t/qa-distill/audio/test" --student-labels
```

For the combined trial set `$pair` as below. Repeat the individual checks
with `@pair` in place of `@a`. The other sets use the [short and joined
commands](MINUTE.md#1-score-the-wording). Run the following for the mixed
arrival test using a fresh output folder. The builder refuses to overwrite
an existing directory.

```powershell
$pair = $a + @('--trial-short-pair', "$t/whisper-malaysia-028", "$t/edith-0283-Transducer")
$m = "$trial/mixed"
& $v -B voice/bench/mixed_load.py --switch "$fixture/switch" --short "$t/qa-distill/audio/test" --out $m
$load = @('--clips', $m, '--count', '500', '--private', '--simultaneous',
          '--score-references', "$m/refs.txt", '--measure-gpu', '0', '--gpu-cooling', '0', '82', '70')
$both = @('--model', "$t/scicom-v8-Transducer", '--device', 'cuda', '--workers', '32',
          '--batch-size', '16', '--trial-scicom-gpu', '--trial-prep-processes', '2',
          '--trial-short-pair', "$t/whisper-malaysia-028", "$t/edith-0283-Transducer")
& $v -B -u voice/bench/burst.py @both @load
```

For the all-short check, set a fresh output path and omit `--switch`.

```powershell
$short = "$trial/short"
& $v -B voice/bench/mixed_load.py --short "$t/qa-distill/audio/test" --out $short
& $v -B -u voice/bench/burst.py @both --clips $short --count 500 --private --simultaneous --score-references "$short/refs.txt" --measure-gpu 0 --gpu-cooling 0 82 70
```

## Software checks

All 159 voice tests passed, including the full Opus burst, display and
offline RTC tests. In a fresh shell, use the normal voice environment
with just the graph tools on the import path. This exercises the small
ONNX conversion test on CPU without downloading a model.

```powershell
$env:PYTHONPATH = 'D:/edith-qa-phase7/graph'
$env:EDITH_VOICE_FULL_BURST = '1'
$env:EDITH_DISPLAY_TEST = '1'
$env:EDITH_RTC_OFFLINE_TEST = '1'
& './voice/.venv/Scripts/python.exe' -B -m pytest -q voice/tests --tb=short
```
