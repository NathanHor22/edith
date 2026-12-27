# Malaysian code-switching trial · Batch 028.2

## What the venue runs

The English timing in [Batch 028.1](README.md#live-dashboard-rehearsal) used
`small.en`. It cannot test a question that changes languages. A multilingual
model now uses Faster-Whisper's per-recording language detection inside a GPU
batch. It requests transcription in the spoken language. One language token
per clip does not guarantee that a switch within the sentence is preserved.

For this rehearsal we ran two local CTranslate2 directories.

- [Malaysian Whisper Large v3 Turbo v3](https://huggingface.co/mesolitica/Malaysian-whisper-large-v3-turbo-v3)
  with the [SeamlessX conversion](https://huggingface.co/SeamlessX/malaysian-faster-whisper-large-v3-turbo-v3-ct2/tree/19d90430161b59981ca3913fbfefbb91a14d6f0d).
- [General Whisper Large v3 Turbo](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo/tree/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf).

Stage the model files outside the repo. Keep the config, tokenizer, preprocessor,
vocabulary and weights together. No model files are downloaded by the worker.
Set the database and venue credentials as in [the server instructions](../README.md).

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
uv --directory voice run --locked --all-extras python -m edith_voice.worker --model C:/models/malaysian --rojak-model C:/models/turbo --device cuda --workers 24 --batch-size 16
```

Omitting `--rojak-model` runs one model. The optional second pass runs on all
questions processed by that worker, so use consistent settings across the
venue. The operator can enable the existing event-scoped Agora fallback only
if sending recordings is permitted. It runs only when both local readings fail.
The current Agora adapter requests English. Keep it off in the multilingual
trial until the language configuration has been validated. The tests used no
hosted recognition.

## What moderators should verify

- Attendees ask one question, with no language selector. A receipt counts once.
  A private draft can contain Roman and Chinese scripts together.
- Paired mode keeps distinct readings. If only the second reading contains
  Han characters, it appears first to make possible translation visible.
  That heuristic does not establish correctness. An unusable or highly
  repetitive result can be discarded. Both failures follow bounded retries.
- Listen privately on headphones when unsure. Swap drafts without losing edits,
  check names, amounts, negation and the actual request, then publish one
  corrected version. A swap alone never publishes or changes the stored audio.
  The projector receives only the approved text. Variants expire with the
  question record. Audio replay requires the original to still be retained.

## Synthetic evidence

We generated 12 short utterances. Three were single-language controls and
the others tested conversational Malay or language switches. The clips used
local eSpeak NG Malay and Piper Mandarin and English voices. We joined speech
fragments, resampled to 16 kHz mono and ran the same files through the Opus
benchmark. This is deliberately difficult audio. Different synthetic voices
within a clip are a poor proxy for one Malaysian speaker.

Examples from a 12-clip paired decode, with capitalization and punctuation
ignored for meaning checks.

| Intended wording | Observation |
| --- | --- |
| Kalau Wi-Fi down, boleh submit soalan lagi tak? | Both language spans and the question were retained in the Malaysian draft. |
| Kalau saya bayar lima puluh ringgit, can I get a refund tak? | The amount and refund request survived in one reading. The other dropped the amount. |
| 这个系统 boleh guna offline 吗？ | The automatic result retained the Chinese opening but misheard the Malay phrase and final particle. |
| 如果我用手机, can I still join the meeting? | One reading translated the sentence into Malay. The other missed the first clause. |

Generic multilingual Whisper Small misidentified several Malay examples.
Prompting with example questions sometimes inserted unspoken text. The worker
does not inject example questions or splice fragments from different models.

For the load trial we cycled the same 12 recordings over 500 test identities.
Mean speech duration before padding was 3.30 s. The burst generator pads each
input to 20 s for transmission. The 500 results measure queue throughput only.
They are not 500 independent judgments of language accuracy.

```powershell
uv --directory voice run --locked --all-extras python bench/burst.py --clips C:/fixtures/mixed --model C:/models/malaysian --rojak-model C:/models/turbo --device cuda --workers 24 --batch-size 16 --simultaneous --dashboard --count 500
```

### Timing on one RTX 3060

| Local mode | Synthetic clients | First private draft | All transcripts | Receipt to counter p95 | First click to projector |
| --- | ---: | ---: | ---: | ---: | ---: |
| Malaysian model alone | 12 | 2.52 s | 5.29 s | 83 ms | 91 ms |
| Paired | 12 | 4.85 s | 8.89 s | 74 ms | 79 ms |
| Paired | 500 | 6.82 s | 294.61 s | 101 ms | 193 ms |

These are single runs with a warmed model and an immediate synthetic first
approval. The 12-client checks used the same 12 sources as the larger run.
There is no 500-client measurement for the Malaysian model alone.

The paired burst had 500 receipts in 8.96 s, 25 active server uploads at peak,
and 500 nonempty results. The 95th percentile receipt-to-review delay was
277.78 s. All clients stayed online through review. Windows logged connection
resets during teardown after the long run. The harness now closes idle HTTP
clients after upload while keeping the live streams open. Both 12-client checks
ran cleanly with the change. The full run has not been repeated since that fix.

Keep paired decoding experimental. Even on short questions, two local passes
on this machine miss the target of processing a 500-person burst within a
minute. The projector can keep updating while the transcription queue drains.

## Before field use

Compare consented single-speaker recordings to verbatim references and ask
bilingual reviewers whether the intended question was preserved. Include
Malay-English, Mandarin-English and three-way switches, names, prices,
negation, final particles, quiet speech and neighbouring voices. Review the
first draft separately from the corrected version. Measure time to first
draft, time until 95% are ready, and moderation time on the actual venue GPU.
Do not infer equivalent meaning across languages from exact-text grouping.
