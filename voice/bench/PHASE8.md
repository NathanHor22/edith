# Phase 8 · Confidence checks for short questions

30 December 2026. One Windows PC with a Ryzen 5 3600 and RTX 3060
12 GB. **Keep the venue reader unchanged.** Confidence routing met the
time target on repeated short recordings but changed some critical words.
Check both constraints on the same candidate before considering release.

## 500 short questions arriving together

The [Phase 7 workload](PHASE7.md#when-everyone-asks-a-short-question)
repeats 48 synthetic questions ten times plus the first 20 again. Average
source duration is 2.08 seconds, padded to 20 seconds of mono Opus.
The clock starts at 500 simultaneous upload permit requests and stops at
the last completed draft visible to the private speaker browser. This
excludes recording time, startup, venue Wi-Fi, grouping and posting.

| Configuration | First | p95 | Last | By 60 s | Large calls | Edits / 3,495 | Phrases kept |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Phase 7 pair | 2.678 s | 173.280 s | 183.060 s | 175 | 500 | 307 (8.78%) | 450 / 500 |
| Confidence, both paths loaded | 2.302 s | 51.998 s | 55.278 s | 500 | 168 | 364 (10.41%) | 450 / 500 |
| Confidence, short only | 1.435 s | 52.624 s | 54.702 s | 500 | 168 | 366 (10.47%) | 450 / 500 |
| Agreement, short only | 1.770 s | 90.741 s | 94.708 s | 319 | 247 | 324 (9.27%) | 450 / 500 |

Both isolated runs had the same 160 direct Scicom returns, 148 missing
CPU readings and 20 low-confidence reviews. Agreement sent 79 additional
clips to Large. That reduced edits by 42 and raised exact matches from
338 to 369. The original pair had 375 exact matches. A marked phrase
can survive even when the rest of the question changes. Each edit counts
one insertion, deletion or substitution of a word, number or Han character.

In both isolated trials, all 500 clients stayed online. All 500 final
private drafts were nonempty, the projector stayed clear and active server
uploads peaked at 25. Both runs finished receiving uploads in under 11
seconds. The confidence run had no cooling pause. Agreement paused new
job claims six times for 37.75 seconds total. The sampled GPU peaks were
82°C and 83°C. In-flight work can continue during a pause. Do not deduct
the pauses from the reported time or disable thermal protection.

Each row is a single scored burst. Identical scripts were decoded
independently with no transcript caching. The two confidence results
used different worker counts, batching and model residency. They are
not identical repeats and do not establish a reliable deadline.

## Who gets a second reading

The [benchmark-only gate](short_gate.py) reuses the local
[distilled Malaysian Whisper Small](DISTILL.md) and the two readers from
[Phase 7](PHASE7.md). No new training, uploads to hosted ASR or changes
to the venue worker. The cutoff is fixed before a run. An attendee's
place in line has no effect on the choice.

1. At eight seconds or more of detected speech, keep Phase 7 GPU Scicom
   v8. Retry an empty long reading with the original pair. Shorter clips
   go through the CPU Scicom v6 Transducer once.
2. Missing or unusable CPU text goes to Malaysian Whisper Large v3 Turbo.
   When CPU text contains Han characters, keep it immediately. This skips
   a full comparison and can preserve an incorrect character or omit an
   English ending. It is a routing heuristic, not a language guarantee.
3. For remaining clips, the distilled model uses a ten-second input
   window, greedy decoding and a limit of 72 tokens. Send excess audio
   or a result that hits the limit to Large. Do not truncate a question
   to make it fit.
4. Use Large for an empty, repetitive or low-confidence draft, no-speech
   probability above 0.6, or an invalid score. The threshold for average
   token log probability is **−0.15**. The stricter agreement variant also
   requires matching text after [the existing normalization](../edith_voice/rojak.py).
   Differences in digits, signs and units still matter.
5. Preserve the CPU result as a private alternative when the normal
   two-reader selector would do so. No splicing. A direct Han result has
   no second reading. A review uses the CPU result already obtained from
   the same clip.

## Calibration and separate checks

The [comparison script](evaluate_short.py) decodes each example once
per reader for paired scoring. It passes the same predictions through
each rule. Only the live burst measures how much work was actually skipped.
No references, language labels or phrase lists go to a model.

The 24 development questions used the [earlier synthetic voices](DISTILL.md).
A preliminary screen compared student windows of 10, 16 and 30 seconds.
With empty CPU readings always reviewed, all three could match the original
11 edits with eight Large calls. The shortest window cost the least on that
batch. Scicom alone returned nothing on all six Malay development clips and
matched all six Mandarin ones exactly. Those are six examples per language
from synthetic speakers. This motivated the two early routing rules.

Search thresholds from −1 to 0, inclusive, in 0.05 steps. Minimize
development edits, then Large calls, then choose the stricter threshold.
Replaying the grid selected −0.15. The agreement variant uses that same
cutoff. We added agreement after the confidence rule missed a name on a
previously used phrase check. The new [48-question check](phase8-check.tsv)
was written after both policies were fixed. It covers people, numbers,
conditions and short phrases in English, Malay, Mandarin and language
changes, 12 per group. The sentences are distinct from training,
development and the earlier 48 tests. They reuse the same voices and
cannot establish recognition quality for different people or a noisy hall.

### Wording and routing

| Set | Reader | Edits / units | Exact | Marked phrases | Calls to Large |
| --- | --- | ---: | ---: | ---: | ---: |
| Development | Original pair | 11 / 154 | 18 | — | 24 / 24 |
| Development | Confidence | 11 / 154 | 18 | — | 8 / 24 |
| Development | Agreement | 11 / 154 | 18 | — | 10 / 24 |
| Earlier test | Original pair | 30 / 337 | 36 | 43 / 48 | 48 / 48 |
| Earlier test | Confidence | 35 / 337 | 33 | 43 / 48 | 16 / 48 |
| Earlier test | Agreement | 31 / 337 | 36 | 43 / 48 | 23 / 48 |
| New questions | Original pair | 40 / 360 | 32 | 41 / 48 | 48 / 48 |
| New questions | Confidence | 36 / 360 | 30 | 41 / 48 | 17 / 48 |
| New questions | Agreement | 40 / 360 | 32 | 41 / 48 | 25 / 48 |

All three readers had the same phrase count on both 48-question sets.
That obscured a meaningful change on the new set. The confidence rule
missed **Priya** in question 0 and recovered **without** in question 42.
It reduced the edit count on one recording and increased it on two.
Agreement preserved the earlier pair's phrase outcomes and per-clip
edit counts on the new set. On the earlier 48, agreement improved one
clip and worsened one. Phrase hits are contiguous normalized matches
against the supplied variants. They do not prove complete meaning.

### Other regressions

The initial end-to-end checks with up to 24 large-model rows compared
against [Phase 7](PHASE7.md#separate-wording-checks). The 44 short
examples include 32 marked phrases. Both rules missed **Maya** in the
first [held-out question](held-out.tsv) where the pair had kept it.

| Check | Phase 7 | Confidence | Agreement |
| --- | ---: | ---: | ---: |
| 44 short synthetic questions, edits / 391 | 56 | 58 | 60 |
| Marked phrases kept / 32 | 22 | 21 | 21 |
| Clean read speech, edits / 1,723 | 377 | 309 | 379 |
| Joined language changes, edits / 1,047 | 192 | 192 | 192 |
| Competing voices, edits / 1,047 | 496 | 496 | 496 |

The joined and crowd clips all used the unchanged long reader.
The [release checks](MINUTE.md#3-qualify-a-candidate) still fail.
Never select a route on elapsed time or aggregate phrase count alone.

## Resource limits and interpretation

The original pair and first confidence burst used 32 worker slots, two
audio preparation processes and GPU batches of up to 24 for Large.
Both had the long Scicom GPU reader loaded. The first confidence burst
completed with 340 exact drafts, down from 375, and one cooling pause of
6.27 seconds. It avoided 332 Large calls. This is one successful result,
not a guarantee. The deployed worker does not load this experimental gate.

The same [Windows memory guard](PHASE7.md#resource-limits-observed) stopped
the combined agreement attempt. Limiting Large to batches of 12 and then
using two preparation threads with 24 workers also produced incomplete
runs. An intended short-only attempt still had the long model enabled
because of a launcher argument error. These incomplete runs are excluded
from the table. The final benchmark option explicitly rejects a request
to load both the long reader and the isolated short path.

For the direct policy comparison, the two short-only runs use 24 workers,
two preparation processes, up to 24 student rows, up to 12 Large rows,
and no long-question model. The app, SQLite storage, upload limit,
heartbeat and browser checks stay active. The large-batch cap is now
12 whenever `--trial-short-gate` is selected. The earlier full-path result
predates this change. The short-only path cannot measure concurrent long
and short speech. Do not merge these timings into a repeated-run claim.

The practical constraint is accuracy on meaning-changing words, including
names, amounts and negatives. A new trial should examine why two fast
models make the same error and whether an independently measured signal
can trigger review in those cases. Use fresh, consented speech before
changing the venue configuration.

## Repeat locally

Use an empty scratch directory and the [Phase 7 environment](PHASE7.md#repeat-on-windows).
Keep model files, audio, labels and journals outside the repository.
Use the existing [distilled export and voices](DISTILL.md), and stage
the [500 short recordings](PHASE7.md#repeat-on-windows). The new scripts
use the same local speech synthesizers and a fresh output directory.

```powershell
$t = 'C:/tmp/edith-tools'
$v = './voice/.venv/Scripts/python.exe'
$p = 'D:/edith-qa-phase8'
$old = 'D:/edith-qa-phase7'
$corpus = "$t/qa-distill/audio"
$teacher = "$t/whisper-malaysia-028"
$checker = "$t/edith-0283-Transducer"
$student = "$t/qa-distill/pilot/ct2"
New-Item -ItemType Directory -Path "$p/tmp" -Force | Out-Null
$env:TEMP = "$p/tmp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PYTHONPATH = ''
& "$t/qa-distill/synth-env/Scripts/python.exe" -B voice/bench/student_corpus.py --voices "$t/rojak-eval-028" --out "$p/corpus" --challenge
$env:PYTHONPATH = "$old/runtime;$old/graph;$(Resolve-Path './voice/bench');$(Resolve-Path './voice')"
$base = @('--teacher', $teacher, '--checker', $checker, '--student', $student)
& $v -B -u voice/bench/evaluate_short.py @base --corpus $corpus --split dev
& $v -B -u voice/bench/evaluate_short.py @base --corpus $corpus --split test
& $v -B -u voice/bench/evaluate_short.py @base --corpus "$p/corpus" --split challenge
```

For the full reader use the Phase 7 GPU parameters and append
`--trial-short-pair $teacher $checker --trial-short-gate $student`.
Add `--trial-short-agreement` for the stricter comparison. Both paths
keep beam 5 on Large and use three CPU recognizers.

For the short-only workload use the following. The isolated harness
rejects clips with at least eight seconds of detected speech, regardless
of padding. It does not exercise the long GPU reader.

```powershell
$env:PYTHONPATH = "$(Resolve-Path './voice/bench');$(Resolve-Path './voice')"
$a = @('--model', $teacher, '--device', 'cuda', '--workers', '24', '--batch-size', '16',
       '--trial-short-only', '--trial-short-pair', $teacher, $checker,
       '--trial-short-gate', $student, '--trial-prep-processes', '2')
$burst = @('--clips', "$old/short", '--count', '500', '--private', '--simultaneous',
           '--score-references', "$old/short/refs.txt", '--measure-gpu', '0',
           '--gpu-cooling', '0', '82', '70')
& $v -B -u voice/bench/burst.py @a @burst
& $v -B -u voice/bench/burst.py @a @burst --trial-short-agreement
```
