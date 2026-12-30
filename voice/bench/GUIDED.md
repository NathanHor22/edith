# One transcript with a language hint

30 December 2026, Windows, RTX 3060 12 GB. This [benchmark](guided.py)
uses the [existing Small export](DISTILL.md) and the
[pretrained multilingual Whisper Tiny from Systran](https://huggingface.co/Systran/faster-whisper-tiny/tree/d90ca5fe260221311c53c58e660288d3deb8d356).
No new fine-tuning. No audio leaves the PC. The deployed reader is unchanged.

The [Phase 6 evaluation](PHASE6.md) adds public human speech, simulated
overlap and a split between the CPU transducer and this guided decoder.

## Why use Tiny

On the six Mandarin-only development clips the tuned Small reader chose
English or Malay six times. Tiny correctly chose Chinese on all six.
Tiny also confused the synthetic Malay speaker with several other
languages. We therefore accept only Tiny's top Chinese prediction at
probability 0.90 or above. For every other case Small keeps its own
language. The threshold is a heuristic. It cannot identify every language
switch or distinguish all varieties of Chinese.

## How the trial works

1. Prepare the full clip once. Limit input to 20 seconds as before. Both
   encoders receive the same 80-bin features with room for 22 seconds
   instead of the default 30. The final 200 frames after the maximum
   recording are padding. Never trim speech to meet a deadline.
2. Each model ranks languages. Set the prompt language separately for
   each attendee. Only Small runs the full transcription decoder. Tiny
   never generates a transcript.
3. Greedy decoding blocks repeated sequences of five tokens to interrupt
   loops. This can also suppress legitimate repetition. Keep the existing
   low-confidence single-clip retry. A batch inference exception fails the
   benchmark even if fallback succeeds.

The initial trials changed more than one setting. Lower edit counts cannot
be attributed to Tiny alone. We used the same synthetic voices and inspected
the long examples during selection. These results are diagnostics.

## Repeat locally

Use the [model paths and audio](PRETRAINED.md#reproduction), [GPU environment](MINUTE.md#how-to-repeat-it)
and the existing local `$r/pilot/ct2` export. Place the pinned Tiny CT2
bundle, including its tokenizer, at `$m/faster-whisper-tiny`.

```powershell
$a = @('--model', "$r/pilot/ct2", '--device','cuda','--workers','32','--batch-size','24',
       '--trial-guided', "$m/faster-whisper-tiny", '--trial-prep-processes','3')
$load = @('--clips', "$s/long283", '--count','500','--simultaneous','--private',
          '--measure-gpu','0','--gpu-cooling','0','82','70')
& $v -B voice/bench/score.py @a @short
& $v -B voice/bench/score.py @a @long
& $v -B -u voice/bench/burst.py @a @load
```

## First measured run

| Reader | Short edits / 337 | Phrases / 48 | Long edits / 706 | Last of 500 private drafts |
| --- | ---: | ---: | ---: | ---: |
| [Tuned Small alone](DISTILL.md) | 154 | 30 | 477 | 84.599 s |
| [Tuned Small plus selective second pass](DISTILL.md) | 36 | 44 | 393 | 245.206 s |
| Small with Tiny guidance | 67 | 38 | 354 | 58.570 s |

In this warm loopback run, 500 simulated badges requested upload permits
together. All 500 private drafts appeared by 60 s. First 1.852 s, median
30.925 s, p95 55.832 s. Last receipt 12.731 s. The server limited uploads
to 25, all badges stayed online, the projector stayed clear and there were
no cooling pauses. Peak sampled GPU temperature was 77°C. This leaves
only **1.430 s** of margin. Two repeats are recorded below.

The 500 full Opus files repeat the 12 joined recordings, with independent
decodes. The 48 short and 12 long accuracy scores came from separate
runs. The clock excludes recording time, real Wi-Fi, public posting and
moderation. See the [benchmark definition](MINUTE.md).

**Keep this opt-in.** The guided reader still missed ten key phrases,
including the negative “bukan”. Short edits rose from the paired reader's
30 to 67. The long edit rate was 50.14%. The target includes preserving
the question. None of these configurations has earned automatic publication.

## Score the actual 500 drafts

The optional burst scorer checks wording under load, including changes
that come from different GPU batch membership. It validates the reference
count and all source PCM before starting. Each badge has its own ID,
receipt and database row, even when two people say the same thing.
After the browser and receipt checks finish, it matches the final text
of `badge-i` with the reference for `i.wav` and prints aggregate counts.
It never sends labels into the recognition model. It excludes the
scoring work from the latency measurement.

```powershell
& $v -B -u voice/bench/burst.py @a @load --score-references voice/bench/rojak-references.txt --score-joined-from "$s/mixed"
```

For independent recordings, omit `--score-joined-from` and supply a
UTF-8 text file containing one reference per badge in numeric order.
Optionally append a required phrase and accepted variants as tab-separated
fields. The scorer rejects missing or extra labels. Use the private
simultaneous test. Spread tests add timing labels to drafts.

The long fixture count is 500 with 29,403 reference units in total.
There are only 12 distinct scripts. This is a timing and regression
test with repeated voices. An edit is a word, numeric token or Han
character inserted, substituted or deleted. A 50% edit rate does
not mean that half the questions have the wrong meaning.

| Run | First | Median | p95 | Last | Completed by 60 s | Edits on the 500 drafts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First, before burst scoring | 1.852 s | 30.925 s | 55.832 s | 58.570 s | 500 | Unmeasured |
| Repeat | 1.821 s | 31.058 s | 54.644 s | 56.032 s | 500 | 14,739 (50.13%) |
| Second repeat | 1.706 s | 29.800 s | 54.218 s | 57.109 s | 500 | 14,733 (50.11%) |

All three runs used the same inference settings. Each kept all clients
online, peaked at 25 active uploads on the server and showed zero public
drafts. Neither repeat paused for cooling. Peak sampled temperature was
78°C for both. No long recording matched its entire reference on either
repeat, and none returned empty. Both scored runs confirm the wording
problem even when all drafts arrive on time.

The next accuracy check should isolate missing negatives, amounts and
language switches. Use different, consented speakers for validation.
Keep the [release checks](MINUTE.md#3-qualify-a-candidate) in place.
