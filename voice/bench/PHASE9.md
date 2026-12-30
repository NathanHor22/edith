# Phase 9 · Preserving names, numbers and language switches

30 December 2026. **Keep the venue reader unchanged.** The strongest
new candidate recovered two bilingual phrases on a familiar 48-question
set. It matched the original pair on a fresh 48-question check. It
still missed six names and two numbers on that check and exceeded the
one-minute deadline. These flags exist only in the local benchmark.

## 500 simultaneous short questions

One RTX 3060 12 GB and Ryzen 5 3600. This is the same [short burst](PHASE7.md#when-everyone-asks-a-short-question)
as before. It cycles through 48 synthetic questions ten times, then
uses the first 20 again. Mean source duration is 2.08 seconds, padded
to 20 seconds of mono Opus. Each upload is decoded separately. Timing
starts with 500 simultaneous permit requests and ends at the last
completed private draft in the speaker browser. It excludes startup,
recording, venue Wi-Fi, grouping and public display.

| Run | By 60 s | Last draft | Calls to Large | Edits / 3,495 | Exact | Phrases / 500 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Phase 7 original pair](PHASE7.md) | 175 | 183.060 s | 500 | 307 | 375 | 450 |
| [Phase 8 confidence](PHASE8.md), short only | 500 | 54.702 s | 168 | 366 | 338 | 450 |
| Phase 8 agreement, short only | 319 | 94.708 s | 247 | 324 | 369 | 450 |
| Phase 9 strict, 24 workers | 370 | 80.366 s | 209 | 351 | 353 | 450 |
| Phase 9 preserve, 24 workers | 337 | 96.279 s | 243 | 227 | 395 | 470 |
| Phase 9 preserve, 32 workers | 295 | 101.028 s | 243 | 227 | 395 | 470 |

Compared with Phase 7, the 24-worker preserve run cut the mixed-unit
error rate from 8.78% to 6.49%. The 20 additional phrase hits came
from ten repetitions each of only **two** scripts. The original reader
translated “三个小孩” into English in one question and lost the English
opening of “Are there any 中文资料？” in another. The two-script gain
cannot establish the same improvement on 500 different questions.
The scorer counts edits on words, numbers and Han characters. Variants
such as digits and spelled-out numbers can match a marked phrase while
still costing edits.

### Timing and hardware limits

| Phase 9 run | First | Median | p95 | Last receipt | GPU peak | Cooling pauses | Time paused |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Strict, 24 | 1.276 s | 34.088 s | 75.116 s | 9.128 s | 84°C | 5 | 26.19 s |
| Preserve, 24 | 1.728 s | 45.946 s | 88.093 s | 9.193 s | 82°C | 5 | 25.09 s |
| Preserve, 32 | 1.677 s | 47.569 s | 97.807 s | 9.605 s | 84°C | 7 | 43.89 s |

The Phase 9 bursts isolate the short reader, with up to 24 student
and 12 Large rows, three CPU readers and two preparation processes.
The long GPU model is absent and any clip with eight seconds or more
of detected speech fails this harness. Each row is a single warm run.
Phase 7 used different batch limits and also loaded the long reader.
The GPU guard pauses new claims at 82°C until 70°C. Some work continues
during pauses, so the wait time cannot be subtracted from elapsed time.
The [memory guard](PHASE7.md#resource-limits-observed) also stayed on.

Changing from 24 to 32 workers produced the same route counts and
scores. Pre-launch GPU temperatures were 59°C and 69°C respectively.
More cooling pauses in the second run make it hard to isolate the worker
count effect. All three Phase 9 bursts kept 500 clients online, delivered
500 nonempty private drafts and kept the projector clear. Active uploads
peaked at 25. All receipts arrived within ten seconds.

## What changed

The [short reader](short_gate.py) uses the same local Malaysian Whisper
Large v3 Turbo, Scicom v6 and [distilled Small](DISTILL.md). No additional
training, transcript cache, hosted reader or badge change. The Phase 8
confidence and agreement options retain their behavior.

- **Strict** keeps the [Phase 8 routing](PHASE8.md#who-gets-a-second-reading)
  but raises the student mean log probability cutoff from −0.15 to −0.05.
  The original 0.05-step grid on development and earlier regression clips
  showed that confidence could catch cases where both fast readers were
  wrong. Both had heard “me” instead of “Maya” at about −0.08. Strict
  restored Maya and Priya on the earlier sets. It still accepted “software”
  for “this offer” on another question.
- **Preserve** runs both fast readers on every short clip, including those
  with a blank CPU draft or Han characters. A usable student draft with
  at least two Latin word runs and two Han characters can retain a switch
  at a score of −0.10 or better. This midpoint between the two cutoffs
  is a heuristic. When the CPU already has Han and at least two Latin
  words, require more Latin words and a score of at least −0.05. A CPU
  digit, selected currency or percent symbol, or listed qualifier blocks
  this override. Keep a nonempty CPU draft as a private alternative.
- Otherwise keep a CPU reading containing Han. For remaining clips,
  require a usable student score of at least −0.05 and a nonempty CPU
  word sequence contained intact within the student text. Send conflicts,
  digits, selected symbols and listed English or Malay qualifiers such as
  “only”, “cannot”, “tak” and “tanpa” to Large. This limited check does
  not recognize every written amount, name or negation. It cannot verify
  a translation. The two script counts do not identify a language.
- Use whole readings. The original pair reuses the CPU result when Large
  runs. Never supply the reference, language group or key phrase to a reader.
  Both new rules leave the [long path](PHASE7.md) alone.

A separate probe tried input windows of 10, 16 and 22 seconds on Large, with
no speech truncated. English questions sometimes came back in Malay,
repeated or empty. We discarded those variants and kept Large at its
standard 30-second input and beam 5. The student still uses ten seconds.

## Independent check and regressions

We used the first [48 new questions](phase9-check.tsv) to diagnose strict
and design preserve. The [final 48](phase9-final.tsv) were written **after**
the preserve rule was fixed. Each set has 12 English, 12 Malay, 12 Mandarin
and 12 mixed questions. Each group has four name checks, four quantities
or times, then four negatives. Scripts are distinct across the student
corpus, but the same synthetic voices are reused. The category scorer
depends on the file order. Keep that order when regenerating audio.

The [paired evaluator](evaluate_short.py) applies every rule to the same
three readings per clip. It reports newly lost and recovered phrase
indexes separately. A marked phrase must occur as a contiguous sequence
of normalized tokens, allowing listed variants. A hit cannot prove that
the entire question retained its meaning.

| Set and rule | Edits | Names / 16 | Numbers / 16 | Negatives / 16 | Exact / 48 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Diagnostic, original pair | 40 / 348 | 9 | 14 | 14 | 28 |
| Diagnostic, strict | 38 / 348 | 9 | 14 | 14 | 28 |
| Diagnostic, preserve | 29 / 348 | 10 | 15 | 14 | 30 |
| Final, original pair | 28 / 357 | 10 | 14 | 16 | 30 |
| Final, Phase 8 confidence | 29 / 357 | 10 | 13 | 16 | 30 |
| Final, Phase 8 agreement | 28 / 357 | 10 | 14 | 16 | 30 |
| Final, strict | 29 / 357 | 10 | 13 | 16 | 30 |
| Final, preserve | 28 / 357 | 10 | 14 | 16 | 30 |

On the diagnostic set, preserve improved three clips with no increases in
edits. It recovered the name 刘老师 and time 七点半. On the final set,
it matched the pair's edit count and phrase outcome on **every** clip.
The fast confidence rules both lost “twelve or twenty” in question 5
(zero-based). Preserve retained it. None of the final questions selected
the mixed override, so the two observed recoveries need further testing.

### Other checks

| Set | Phase 7 edits | Preserve edits | Phase 7 phrases | Preserve phrases |
| --- | ---: | ---: | ---: | ---: |
| 24 development questions | 11 / 154 | 11 / 154 | — | — |
| 44 legacy short clips | 56 / 391 | 56 / 391 | 22 / 32 | 22 / 32 |
| 48 earlier test questions | 30 / 337 | 22 / 337 | 43 / 48 | 45 / 48 |
| 48 Phase 8 checks | 40 / 360 | 40 / 360 | 41 / 48 | 41 / 48 |
| Clean read speech | 377 / 1,723 | 377 / 1,723 | — | — |
| Joined language changes | 192 / 1,047 | 192 / 1,047 | — | — |
| Simulated competing voices | 496 / 1,047 | 496 / 1,047 | — | — |

The Phase 8 set and Phase 9 diagnostics use paired replay. The other
preserve rows were also scored with the long model loaded, two preparation
threads and 24 workers. Across 236 clips, 150 used the short branch and 86
used GPU Scicom v8. No empty long output needed a retry. All joined and
crowd clips used the unchanged long path. See [Phase 6](PHASE6.md) for
the public read-speech data and overlap simulation. The 47.37% error
rate with competing voices remains a limitation.

## Repeat locally

Follow the [Phase 7 Windows setup](PHASE7.md#repeat-on-windows) for CUDA,
paths and the 500 short fixtures, and the [Phase 8 setup](PHASE8.md#repeat-locally)
for the local voices and checkpoints. Use fresh output folders. The
benchmark reads the normal CPU ONNX Runtime when the long model is absent.
Keep recordings, caches and journals outside the checkout.

```powershell
$p = 'D:/edith-qa-phase9'
$old = 'D:/edith-qa-phase7'
New-Item -ItemType Directory -Path "$p/tmp" -Force | Out-Null
$env:TEMP = "$p/tmp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PYTHONPATH = ''
$synth = "$t/qa-distill/synth-env/Scripts/python.exe"
& $synth -B voice/bench/student_corpus.py --voices "$t/rojak-eval-028" --out "$p/corpus" --contrast
& $synth -B voice/bench/student_corpus.py --voices "$t/rojak-eval-028" --out "$p/blind" --final
$env:PYTHONPATH = "$(Resolve-Path './voice/bench');$(Resolve-Path './voice')"
$teacher = "$t/whisper-malaysia-028"
$checker = "$t/edith-0283-Transducer"
$student = "$t/qa-distill/pilot/ct2"
$base = @('--teacher', $teacher, '--checker', $checker, '--student', $student)
& $v -B -u voice/bench/evaluate_short.py @base --corpus "$p/corpus" --split contrast
& $v -B -u voice/bench/evaluate_short.py @base --corpus "$p/blind" --split final
$short = @('--trial-short-pair', $teacher, $checker, '--trial-short-gate', $student)
$a = @('--model', $teacher, '--device', 'cuda', '--workers', '24', '--batch-size', '16',
       '--trial-short-only', '--trial-prep-processes', '2') + $short
$burst = @('--clips', "$old/short", '--count', '500', '--private', '--simultaneous',
           '--score-references', "$old/short/refs.txt", '--measure-gpu', '0',
           '--gpu-cooling', '0', '82', '70')
& $v -B -u voice/bench/burst.py @a @burst --trial-short-strict
& $v -B -u voice/bench/burst.py @a @burst --trial-short-preserve
```

For the worker comparison change only `--workers` to 32 and repeat
the preserve run. For the combined checks, restore the Phase 7 CUDA
Python path, use the Phase 7 GPU Scicom scorer with `--trial-prep-slots 2`
instead of the process flag, and append `@short --trial-short-preserve`.

All 176 [voice software checks](MINUTE.md#4-run-the-software-checks)
passed with the burst, display and offline RTC options enabled. The
[routing tests](../tests/test_short_gate.py) also verify that offline
scoring and the benchmark reader make the same choices on controlled
inputs and that the new policies require explicit selection.

Before changing the venue worker, test fresh consented questions with
names, amounts, negatives and genuine language switches. Include questions
where the CPU transcript contains a correct amount beside an incomplete
name. Track losses per question alongside aggregate edits. Repeat the
[release checks](MINUTE.md#3-qualify-a-candidate) on venue equipment.
