# Edith speech recognition · Batch 028.3

## Batch 053 · Independent language checks

The scorer now reports `alternative_only` alongside missed phrase indexes.
These are cases where a reviewer can recover the required words from the
other complete reading. Never credit them to the primary draft or splice
two readings. Use the existing score command with `--references
bench/held-out.tsv` and a separate directory of 12 numbered WAVs.
The file covers names, amounts, negatives and short endings. The trial used
local Piper Mandarin and English and eSpeak NG Malay, concatenating
parts in spoken order and resampling to 16 kHz. These synthetic voices
are a stress test. Do not infer accuracy for attendees.

With eight jobs, GPU batches of eight and three CPU readers, the deployed
model pair retained 14 of 20 earlier phrases and 8 of 12 new ones.
The alternative recovered none of the missed phrases. The six existing
misses (indexes 7, 9, 11, 13, 15, 16) include omitted openings and
question particles, a telephone phrase and a payment alternative.
Expanding speech edges by 625 ms did not recover any of the six and
increased edits on the new set from 8 to 9 over 86 units. Replacing
Large with Small lost another original phrase. Forcing Malay on the full
clips recovered one new negative but increased total errors and sometimes
translated Mandarin. Keep automatic language selection and both original
readings. These trials established no general recognition improvement.

Use **automatic speech recognition (ASR)** to turn the question into text.
[Speech-to-text](https://huggingface.co/tasks/automatic-speech-recognition)
is another name for it. An English or Malay word and a Mandarin character
are useful units for scoring a mixed transcript. Recognition still operates
on the audio.

**For the next rehearsal** keep Malaysian Whisper Large v3 Turbo as the
primary reader. Try the small Scicom model on the CPU at the same time.
Keep the recording available for private review and require human approval
before publication. Leave this combination opt-in while we collect evidence.

## Measurements

One Windows host with an RTX 3060 (12 GB) and a Ryzen 5 3600 ran the venue,
the worker and two local browser views. 500 simulated badge clients sent
heartbeats and uploaded at most 25 recordings at once. Each submitted a
20-second Opus file at 20 kbps. Twelve distinct synthetic clips averaging
3.30 seconds before padding were cycled over the 500 identities.

| Model pair | First private draft | All 500 ready | Receipt to counter p95 | Errors on 126 units | Exact clips |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Previous two GPU readers](ROJAK.md) | 6.82 s | 294.61 s | 101 ms | 35 (27.78%) | 4/12 |
| Malaysian Large on GPU + Scicom on CPU | 2.36 s | 164.81 s | 107 ms | 23 (18.25%) | 6/12 |
| Malaysian Small on GPU + Scicom on CPU | 2.15 s | 59.88 s | 160 ms | 38 (30.16%) | 4/12 |

The previous timing used 24 workers and batches of 16. Both new runs used
16 workers, GPU batches of 12 and three CPU readers. All three quality checks
ran separately with 16 workers and a batch limit of 12. Each timing is a
single warmed run. The model, scheduler and batch settings changed together.
No part of the improvement can be assigned to sharding alone.

Timing starts when clients request uploads. The counter delay starts at the
server receipt. First draft measures when a moderator can read something.
All ready means the worker finished a nonempty draft for every recording on
the first attempt. No person reviewed 500 questions during these tests.
The Large + CPU run accepted all uploads in 10.17 seconds and its receipt to
draft p95 was 149.55 seconds. An immediate synthetic approval took 93 ms
to reach the projector. Redis and hosted audio were off throughout.

**Longer speech stress test.** We joined successive clips in cyclic order,
starting at each of the 12 positions, stopping before the next clip would
exceed 20 seconds. Mean source duration rose to 18.36 seconds. With Small
+ CPU, 500 receipts took 11.05 seconds. The first draft appeared after
3.24 seconds and all 500 were ready after **186.70 seconds**. Receipt to
counter p95 was 186 ms. All 500 clients stayed connected. These artificial
sequences measure load only. Their wording was not scored. The short run
at 59.88 seconds gives no margin for an event with longer questions.

## What went wrong

- For “如果我用手机, can I still join the meeting?” the Large model translated
  the question into Malay. Scicom preserved the Mandarin and English.
- Large preserved “lima puluh ringgit” in a refund question. Small dropped
  the amount and Scicom supplied no useful alternative.
- Both combinations lost words in “Saya nak tanya 这个系统 support bahasa
  melayu tak?” and dropped “betul tak?” at the end of a battery question.
- The existing paired mode prefers a draft containing Han characters when
  only one has them. That can also promote incorrect Chinese words. Always
  check the original audio when a name, amount or negative is in doubt.

[The scoring tool](score.py) uses the first draft only. It divides the
total number of insertions, deletions and substitutions by the number of
reference units. It normalizes case and Unicode, counts Han characters
individually, and otherwise uses words and numbers. Punctuation is generally
ignored. “12” and “twelve” differ. An empty result counts as deletions.
A long hallucination can push the error rate above 100%. A fluent translation
also incurs errors since the aim is to preserve the spoken language.

These are 12 examples, with synthetic voices switching inside sentences.
The figures cannot predict real speakers' accuracy or the acoustics of a hall.
Collect consented single-speaker rojak recordings with verbatim references
and bilingual reviews of meaning, amounts, negation and missing endings before
changing defaults. Measure first drafts separately from moderator corrections.

## Local worker and load test

Stage local files outside the checkout. Use the [Large and general Turbo
revisions](ROJAK.md), the [Small conversion](https://huggingface.co/SeamlessX/malaysian-faster-whisper-small-v3-ct2/tree/22f7afe8ded173487df3cbddccf44cb787cd833f)
and the root v6 files of [Scicom Tiny Malaysian STT Transducer](https://huggingface.co/Scicom-intl/Tiny-Malaysian-STT-Transducer/tree/2468e86fe1110cf9ce546ec97a5923b30db9183e).
The latter directory needs `encoder.int8.onnx`, `decoder.int8.onnx`,
`joiner.int8.onnx` and `tokens.txt`. Use the `local` and `malaysian`
extras for the worker. The browser benchmark also needs the local
[dashboard prerequisites](README.md#live-dashboard-rehearsal).

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:HF_HUB_OFFLINE = '1'
$reader = @('--model', 'C:/models/malaysian', '--transducer', 'C:/models/scicom-v6',
            '--device', 'cuda', '--device-index', '0', '--workers', '16',
            '--batch-size', '12', '--cpu-slots', '3')

# With EDITH_VOICE_DB configured as in the venue instructions
uv --directory voice run --locked --extra local --extra malaysian python -m edith_voice.worker @reader

# Run benchmarks separately with the venue worker stopped to free the GPU
uv --directory voice run --locked --all-extras python bench/score.py @reader --clips C:/fixtures/mixed --references bench/rojak-references.txt
uv --directory voice run --locked --all-extras python bench/burst.py @reader --clips C:/fixtures/mixed --simultaneous --dashboard --count 500
```

Provide 16 kHz mono PCM16 WAVs numbered from `0.wav`. For scoring, match
each line of [the reference list](rojak-references.txt) to its numbered
recording. The test used eSpeak NG Malay and Piper English and Mandarin
voices, joined before resampling. For the burst, repeat the numbered set
in order through `499.wav`. No recordings or model weights are distributed.
Scoring never prints speech. The script has no hosted fallback.

## Phrase retention

Use the same scoring command with `--wav --references bench/phrase-checks.tsv`
and the matching 20 new recordings. Each [line](phrase-checks.tsv) contains
the full reference, one phrase to check and any accepted variants, separated
by tabs. Only the first column contributes to the original error score.
The first phrase must occur in the reference. The check looks for consecutive
whole units in the first displayed draft. It reports zero-based clip numbers
so an operator can listen without dumping transcripts into logs. A match
cannot establish that the rest of the question is correct.

On synthetic 16 kHz WAVs, Malaysian Large with Scicom (four GPU batch slots,
one CPU reader) retained 14 of 20 marked phrases. Ten first drafts matched
all reference units, with 26 edits over 179 units. Clips 7, 9, 11, 13, 15
and 16 missed their phrase. These include a lost condition about internet
access and the missing payment alternative “or kena bayar”. All four “AI”
endings survived added pauses of 0, 350, 630 and 800 ms and respective
amplitude multipliers of 1, 0.32, 0.16 and 0.13. This exercises recognition
of saved speech. The physical microphone and recording cutoff are untested
by this benchmark. Keep human approval enabled.

## Sharding the work

Run one process per GPU on the **same host**, each using its own
`--device-index` and the same local journal. Every process can claim the
oldest unclaimed question from any of the five shards. A worker with a
slow recording does not hold up the rest of its shard. Only pin a pool
with `--shard` when all five shards have coverage. The GPU starts with
up to two requests after an idle period of 500 ms and then fills normal
batches. The CPU reader gets an independent stream for each clip.

A test with separate database connections checked that every question
was claimed once and kept the right transcript. Only one physical GPU was
available. Upstash can wake workers. It has no recordings, model state or
work leases. Keep the SQLite file local. Multiple hosts would need a
separate authenticated job transport with expiring claims.

A burst of 500 in 60 seconds requires 8.33 completed drafts per second.
Large + CPU averaged 3.03 on short clips. Even perfect scaling requires at
least three equivalent pools at that rate. CPU, disk and queue contention
can increase that requirement. Benchmark longer speech on the venue hardware
before sizing a deployment.

## Where retrieval helps

[Retrieval-augmented generation](https://arxiv.org/abs/2005.11401) supplies
external evidence to a generator. For transcription the narrower problem
is spelling unfamiliar names. [CB-Whisper](https://aclanthology.org/2024.lrec-main.262/)
uses acoustic keyword evidence before decoding. Our earlier experiments
with example prompts inserted unspoken text. No prompt or generative
rewrite is enabled in the worker.

1. Start with approved programme terms for just this event and session.
   Store a canonical spelling, explicit aliases and a source such as a
   programme page. Exclude attendee contact records and other rooms.
2. [The offline retrieval experiment](glossary.py) looks up exact aliases
   in a draft, filters ambiguous matches, and returns up to three sourced
   hints. Tests cover Mandarin, English, substring errors and session
   isolation. The experiment runs outside the live path.
3. For a future pilot, compare these hints with acoustic keyword checks.
   If the list grows, evaluate retrieval with a local multilingual encoder
   on the same approved terms. Keep all suggestions private, preserve the
   original words and require a moderator to accept changes.
4. Use a held-out test with names absent from the audio and similar-sounding
   names in parallel sessions. Track false suggestions, name recall, changed
   prices or negations, and additional review time. Reject any method that
   introduces words from another talk. Generation remains a separate
   experiment until it shows a measurable advantage over simple lookup.
