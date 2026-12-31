# Can Edith transcribe 500 questions in one minute?

One room and one RTX 3060. The clock starts when **all 500 simulated badges
request upload permits together**. It ends when the private speaker browser
has 500 completed drafts. A receipt, preview, first draft, percentile or
grouped topic count cannot stand in for the last draft.

**Phase 12.** [Batch scheduling, GPU handoff and thermal pacing](PHASE12.md)
preserved all normalized drafts in the 500-question test. The direct GPU
handoff took 78.052 seconds, compared with 78.368 for the fresh Stable
control. The combined trial took 88.975 seconds. No rollout is recommended.

**Phase 10.** [Fused encoding and fixed-size rechecks](PHASE10.md)
finished 500 short drafts in 85.445 seconds with the Phase 9 wording
score. An earlier 74.470-second variant lost a time on a separate
bilingual check. Neither meets the deadline.

**Phase 9.** [Names, numbers and language switches](PHASE9.md) improved
the short burst to 227 edits and 470 marked phrases. Both runs exceeded
one minute. A fresh 48-question check matched the original pair.

**Phase 8.** [Selective review of short questions](PHASE8.md) met the
deadline in the confidence trial, with more wording errors than the
original pair. Requiring agreement reduced that loss but exceeded the
deadline. Keep both policies experimental.

**Phase 7.** [Batched Scicom v8 and the original short-question pair](PHASE7.md)
measures both time and wording for 500 long submissions and a separate
mix of 400 long and 100 short submissions. All recordings are repeated
test material. Keep the existing venue worker until independent validation.

**Earlier result.** [Tiny language guidance](GUIDED.md#score-the-actual-500-drafts)
finished three synthetic bursts in 56.032 to 58.570 seconds. The two
bursts with wording checks both had about 50% mixed-unit error. Keep
this experimental until accuracy improves.

The [distillation and cascade follow-up](DISTILL.md) isolates training
from second-pass routing. It includes a new 48-question test set and
separate 500-question runs on this same PC.
The [pretrained model screen](PRETRAINED.md) tests five other local
checkpoints on the same scripts before further training.

## What the test measures

- 500 authenticated loopback clients with heartbeats, up to 25 active uploads,
  a durable journal, five shards, actual local inference, and three browser
  views. Every result must belong to its own receipt, be nonempty and finish
  on its first claim. The projector must stay empty.
- Use the [long synthetic set](ASR.md#measurements) for the main burst.
  Each recording contains several sentences in English, Malay and Mandarin.
  The source averages 18.36 seconds before padding to 20 seconds of Opus.
  The 500 jobs repeat 12 combinations. Every job decodes separately. Never
  cache identical recordings or transcripts in this test.
- This is a warm-model test. It excludes model startup, fixture encoding,
  microphone time, Wi-Fi, automatic moderation and public posting. A deadline
  starting at the first button press would leave only 40 seconds after
  a full recording, requiring 12.5 completed transcriptions/s.

## Results on 30 December 2026

**The timing passed twice. The wording failed.** Keep the paired reader in
the pilot. These trials change only the benchmark. All four use Malaysian
Whisper Small alone, greedy decoding (beam 1), 32 worker slots and the
unchanged 30 s input padding. The preparation stage decodes Opus and finds
speech before releasing its slot. The GPU batches the resulting recordings.
Separate processes let the CPU prepare several clips without sharing the
same Python interpreter. No transcript is reused. The five journal shards
still feed one GPU.

| Preparation | Batch limit | First draft | p95 | Last draft | Under 60 s | Last receipt | GPU peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 threads | 24 | 1.854 s | 60.306 s | 62.919 s | 460 | 11.760 s | 77°C |
| 1 thread | 16 | 1.598 s | 63.488 s | 66.307 s | 449 | 11.243 s | 80°C |
| 3 processes | 24 | 1.584 s | 57.660 s | 59.371 s | 500 | 10.064 s | 79°C |
| 3 processes, repeat | 24 | 1.516 s | 57.492 s | 59.429 s | 500 | 10.738 s | 79°C |

Every run verified all 500 private drafts and all 500 connected clients,
peaked at 25 server uploads, had zero cooling pauses and left the projector
clear. The repeat left **0.571 seconds** of margin. The last receipt and
recognition overlap. They should never be added together.

| Local recognition | Edits on 44 short examples | Required phrases retained | Edits on 12 long composites |
| --- | ---: | ---: | ---: |
| Malaysian Large Turbo + Scicom, beam 5 | 56/391 (14.3%) | 22/32 | 417/706 (59.1%) |
| Malaysian Small alone, beam 1, three preparation threads | 191/391 (48.8%) | 12/32 | 488/706 (69.1%) |
| Malaysian Small alone, beam 1, three preparation processes | 192/391 (49.1%) | 12/32 | 479/706 (67.8%) |

Each edit is an insertion, deletion or substitution. The [scorer](score.py)
counts words, numbers and individual Han characters. These percentages
cannot be interpreted as the fraction of attendees misunderstood. Neither
reader gave an exact match for any of the 12 long, artificially joined clips.
The [historical 187.024 s run](LATENCY.md#processor-load-and-energy) used
the larger paired system. Switching models, removing the second reader and
changing beam size also affect the result. Only the two 24-slot Small
configurations isolate the choice of preparation method.

### Other approaches

1. **Improve selective second passes.** The [first trial](DISTILL.md)
   sent 417 of 500 long clips back to the large pair. Measure whether
   language uncertainty, low token confidence, repeated words or missing
   speech at the end identify wrong answers. Compare using Scicom in parallel
   on the CPU against sending those clips through the larger GPU model.
   Count confident errors the detector misses. Include every retry in the
   final time. At 59.429 s almost no serial GPU time remains for corrections.
2. **Test length-aware batches.** Sort only a bounded set of ready clips
   by estimated speech length. Always take the oldest clip first and cap
   waiting. Measure padding and decoder work separately. Shortening the
   3,000-frame Whisper input directly produced repetitive text in an isolated
   Large-model test. Keep the standard input shape for now. A local probe
   of [FlashAttention 2](https://opennmt.net/CTranslate2/python/ctranslate2.models.Whisper.html)
   failed at model warmup because this runtime reported it unsupported.
3. **Reduce work per question.** Follow the [synthetic pilot](DISTILL.md)
   by benchmarking a smaller multilingual student
   against the paired system with independently labelled Malaysian speech.
   Preserve short endings, amounts and language switches. Measure inference
   and memory under sustained use. A compression setting alone does not
   establish a speed improvement.
4. **Overlap work with recording only as a separate trial.** Early chunks
   need an upload budget, per-question ordering and deletion on cancellation.
   A question may finish with a word that reverses its meaning. Wait for the
   final audio before posting and report time from both first press and finish.

## How to repeat it

Use the existing Windows voice environment and the local synthetic fixture
directory. The paths below use the layout of the test PC. Run from the
repository root. Close unrelated GPU work and keep other venue jobs idle.

```powershell
$tools = 'C:/tmp/edith-tools'
$speech = "$tools/rojak-eval-028"
$python = './voice/.venv/Scripts/python.exe'
$env:PATH = "$tools/cuda-028/nvidia/cublas/bin;" + $env:PATH
$env:HF_HUB_OFFLINE = '1'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$fast = @('--model', "$tools/edith-0283-small", '--device', 'cuda',
          '--workers', '32', '--batch-size', '24', '--trial-beam-size', '1',
          '--trial-prep-processes', '3')
$paired = @('--model', "$tools/whisper-malaysia-028", '--device', 'cuda',
            '--workers', '32', '--batch-size', '24', '--progressive',
            '--transducer', "$tools/edith-0283-Transducer", '--cpu-slots', '3')
$load = @('--clips', "$speech/long283", '--count', '500', '--simultaneous',
          '--private', '--measure-gpu', '0', '--gpu-cooling', '0', '82', '70')
```

### 1. Score the wording

```powershell
$reader = $fast
& $python voice/bench/score.py @reader --clips "$speech/fresh030" --references voice/bench/phrase-checks.tsv
& $python voice/bench/score.py @reader --clips "$tools/batch052-1798471368024" --references voice/bench/held-out.tsv
& $python voice/bench/score.py @reader --clips "$speech/mixed" --references voice/bench/rojak-references.txt
& $python voice/bench/score.py @reader --clips "$speech/long283" --joined-from "$speech/mixed" --references voice/bench/rojak-references.txt
```

Repeat with `$reader = $paired`. Compare completed drafts only. The first three
sets cover 44 short recordings and 32 marked phrases. Sum edits and divide by
391 reference units. Never average the three percentages. The last command
checks that the first 12 long WAVs match the original PCM sentences in cyclic
order, then assembles reference text for each. This catches missing endings
and repetitive text that a nonempty-result check would miss. The long set
reuses the same sentences and is a diagnostic, not independent validation.

### 2. Measure the deadline

```powershell
& $python voice/bench/burst.py @fast @load
```

Record the **Speaker from burst** line. Require all 500 under 60 s and the
receipt, online count and privacy checks to pass. The harness reports the
time even on a slow run. A clean exit alone does not imply a timing pass.
Record the mean duration, first draft, p50, p95, last draft, GPU peak
temperature and cooling pauses. Allow the starting temperature to recover.

Change only one variable per subsequent comparison. Replace
`--trial-prep-processes 3` with `--trial-prep-slots 3` to use three threads.
Keep worker count separate from maximum GPU batch size. Only use
`--trial-beam-size` on the local benchmark. Beam 1 follows one path in
batched recognition. The existing single-clip fallback is unchanged.
The paired reader already has its own shared preparation stage.

### 3. Qualify a candidate

- First require at least the paired reader's phrase retention and no increase
  in aggregate edits. Inspect newly lost names, numbers, currency, conditions
  and negatives individually. Reject a faster configuration if it changes
  the question. This baseline itself still needs improvement.
- Use 500 different consented, labelled questions for a final trial, including
  long speech, code switches and neighbouring talkers. Keep real audio private.
  Run three consecutive warm bursts and report the worst result. Aim for
  50 seconds in the lab to leave margin. A single 59-second run is fragile.
- Also test 500 short questions, 500 spread over five minutes, a closing rush,
  loss of Wi-Fi and a simultaneous live mic. Never use the spread-out result
  to claim the simultaneous deadline. Repeat on physical badges at the
  [venue rehearsal](../../docs/LIVE-QA-500.md#rehearsal-and-release).

### 4. Run the software checks

With the browser and offline Agora SDK already staged, the following run
passed 139 tests, including the cascade checks, Opus burst, display and offline replay
tests. These checks exercise correctness independently of the GPU timings.

```powershell
$env:EDITH_VOICE_FULL_BURST = '1'
$env:EDITH_DISPLAY_TEST = '1'
$env:EDITH_RTC_OFFLINE_TEST = '1'
& $python -B -m pytest -q voice/tests --tb=short
```
