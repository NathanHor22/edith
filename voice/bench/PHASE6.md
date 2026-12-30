# Phase 6 · Speech, language changes and competing voices

30 December 2026. All inference ran on the existing Windows PC. The
[earlier synthetic test](GUIDED.md) repeated generated speech. This
diagnostic adds human recordings. It uses public data, with no attendee
audio or new model training. The venue worker has not been changed.

## Data and limits

[Google FLEURS](https://huggingface.co/datasets/google/fleurs/tree/70bb2e84b976b7e960aa89f1c648e09c59f894dd),
by Conneau and colleagues, is available under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [builder](fleurs.py)
streams the start of the published test and development archives. It
uses the first distinct sentence IDs per locale that fit within 20 seconds
and converts them to mono 16 kHz PCM. No media or labels are committed.

- **Clean** uses 24 test utterances each in Malaysian Malay, simplified
  Mandarin and US English. Read speech differs from questions in a hall.
  Speakers can repeat. The English set does not measure a Malaysian accent.
- **Switch** uses four complete pairs in each of six language directions.
  The sentences have a 200 ms gap. The 24 joined examples are 16–20 seconds
  long, with the reference text concatenated in the same order. Speakers
  change too. This cannot establish accuracy on one speaker switching
  languages mid-sentence.
- **Crowd** adds three simultaneous voice tracks, one per locale, from the
  12 development utterances per language. The target is 12 dB above
  their combined RMS. The mixer scales the entire result to prevent
  clipping. It omits room reflections and badge microphone response.
- **Important phrases** uses the separate [12 synthetic questions](held-out.tsv)
  with three checks each for names, amounts, negatives and mixed phrases.
  A phrase can survive a change of meaning elsewhere. The test requires a
  contiguous match to a listed variant after normalization.

FLEURS is public. We cannot exclude pretraining overlap. In particular,
[Scicom reports overlap](https://huggingface.co/Scicom-intl/Tiny-Malaysian-STT-Transducer)
on other benchmark sets. Use these as diagnostics. Reserve new, consented
venue recordings for the release decision.

## Recognition results

All inputs went through the badge Opus simulation. Count insertions,
deletions and substitutions with the [mixed-unit scorer](score.py).
Lower edit counts are better. The GPU pair uses its preferred draft.
Each row represents one run, with no gold text or locale passed to a model.

| Reader | Clean / 1,723 | Switch / 1,047 | Crowd / 1,047 | Phrases kept / 12 |
| --- | ---: | ---: | ---: | ---: |
| [Guided Small](GUIDED.md) | 434 | 589 | 718 | 6 |
| [Scicom v8 Transducer](PRETRAINED.md) | 290 | 190 | 508 | 5 |
| Scicom v8 CTC | 347 | 202 | 478 | 6 |
| Existing Large Turbo and v6 Transducer | 494 | 182 | 486 | 8 |

The v8 transducer had the fewest edits on clean speech. The existing pair
had the fewest on joined clips and retained all three amounts, two names,
two negatives and one mixed phrase. The v8 transducer retained only one
amount, one name, two negatives and one mixed phrase. With competing
speech even the lowest edit count was 45.65%. Do not promote a reader
on clean speech alone.

## Sharing one burst between CPU and GPU

[SplitReader](asr_trial.py) uses the existing bounded preparation pool.
The first free Scicom slot takes a clip with at least eight seconds of
detected speech. If all CPU slots are occupied or speech is shorter,
the clip goes straight to the guided GPU batch. An empty or punctuation-only
CPU reading retries the same prepared clip on the GPU. Warm-up exercises
both paths outside the timer. Each attendee retains one claim and one
completed result. The threshold is an experiment, not a learned decision.
Which reader handles a long question depends on load.

### All 500 completed drafts

Each warm run requested permits for all 500 simulated badges at once.
The load test repeats the 24 clean language-change pairs in the same
order with independent decoding. Mean source duration was 18.42 seconds
before padding to 20 seconds. These differ from the earlier generated
recordings. The clock stops when the final private draft appears on the
speaker screen. It excludes recording, real Wi-Fi, grouping and posting.

| Configuration | First | Median | p95 | Last | Within 60 s | Edits / 21,802 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CPU Transducer v8 | 1.998 s | 65.126 s | 115.942 s | 120.426 s | 228 | 3,950 (18.12%) |
| Split, three CPU slots | 1.775 s | 29.496 s | 53.448 s | 56.545 s | 500 | 8,977 (41.18%) |
| Guided GPU | 1.740 s | 40.674 s | 69.842 s | 71.848 s | 403 | 12,363 (56.71%) |

The split sent 135 clips to the CPU, none of which needed a retry.
It saved 15.303 seconds and 3,386 edits compared with the guided GPU
run. All 500 clients stayed online in each test. The server peaked at
25 active uploads and the projector stayed clear. GPU peak temperatures
were 76°C for split and 78°C for guided. Neither paused for cooling.
There was one timed run of each configuration. The split achieved the
deadline on this machine but still averaged 41 edits per 100 reference
units. Test with independent, consented questions before any rollout.

An exploratory invocation pointed the audio and label options at different
datasets. It was discarded. The scorer now checks for mismatched
directories when the reference file is packaged alongside numbered WAVs.
The explicit joined-source option still checks PCM content separately.

## How to repeat

Use the same [pinned model directories](PRETRAINED.md), [local CUDA
environment](MINUTE.md#how-to-repeat-it) and [guided reader arguments](GUIDED.md#repeat-locally).
Only the FLEURS preparation step with `--download` needs a network
connection. Use fresh local folders. Keep raw clips and transcripts out of Git.

```powershell
$root = "$t/qa-eval6"
$fixture = "$root/check"
& $v -B voice/bench/fleurs.py --download --root $root --out $fixture --burst
$cpu = @('--model', "$t/scicom-v8-Transducer", '--trial-scicom','transducer',
         '--cpu-slots','6','--workers','10','--trial-prep-processes','2')
$split = $a + @('--trial-offload', "$t/scicom-v8-Transducer", '--cpu-slots','3')
$burst = @('--clips', "$fixture/load", '--count','500','--private','--simultaneous',
           '--score-references', "$fixture/load/refs.txt", '--measure-gpu','0')
& $v -B -u voice/bench/burst.py @cpu @burst
& $v -B -u voice/bench/burst.py @split @burst --gpu-cooling 0 82 70
& $v -B -u voice/bench/burst.py @a @burst --gpu-cooling 0 82 70
```

Use the following for the smaller checks. For the CTC model choose
`--model "$t/scicom-v8-CTC" --trial-scicom ctc --cpu-slots 4 --workers 4`.
Use `$a` and `$paired` for the GPU readers. The initial screen used four
preparation threads and up to 24 clips at once. The scorer CLI may group
clips differently. Greedy batch results and sampled retries can vary.

```powershell
$reader = @('--model', "$t/scicom-v8-Transducer", '--trial-scicom','transducer',
            '--cpu-slots','4','--workers','4')
foreach ($set in 'clean','switch','crowd') {
    & $v -B voice/bench/score.py @reader --clips "$fixture/$set" --references "$fixture/$set/refs.txt"
}
& $v -B voice/bench/score.py @reader --clips "$t/batch052-1798471368024" --references voice/bench/held-out.tsv
```
