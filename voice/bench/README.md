# Batch 028 · 500 simulated badges

The goal is to see whether one venue computer can receive a full Q&A burst,
stay responsive to the badges and produce one reviewable transcript per clip.
This is a Windows loopback test. Keep physical fleet rollout gated on
[venue trials](../../docs/FIELD.md).

## What ran

- Separate processes for 500 simulated clients, Uvicorn with three Opus
  validation processes, and the transcription pool. Each badge has a different
  credential, one HTTP client and the same local question number. The live
  scenario adds one WebSocket per badge and five-second heartbeats.
- 500 numbered questions generated with three desktop speech voices and five
  topics. The source clips averaged 15.38 seconds. Each was padded to 20 seconds
  and encoded as 16 kHz mono Ogg Opus at 20 kbps. Total payload was 25,873,500
  bytes. No attendee audio was used.
- One local SQLite WAL database, five logical shards, 25 simultaneous permits.
  One warmed Faster-Whisper `small.en` model on an RTX 3060 with 12 GB,
  24 worker threads and up to 16 questions per GPU batch. English only.
- All three live scenarios ran without Redis or Agora. The restart test exercised
  Upstash separately. No audio left the computer.

## Results

| Live scenario | Upload time | Deferrals and retries | All reviews ready | Receipt to review p50 / p95 / max | Heartbeat replies / slowest |
| --- | ---: | ---: | ---: | ---: | ---: |
| Burst at open | 23.38 s | 1,507 | 54.81 s | 21.11 / 31.55 / 33.39 s | 5,003 / 1.29 s |
| Burst just after close | 20.31 s | 1,357 | 54.73 s | 21.13 / 34.55 / 35.47 s | 11,020 / 1.20 s |
| Everyone starts 0.1 s before close | 19.08 s | 1,251 | 55.79 s | 22.81 / 35.42 / 36.94 s | 13,028 / 1.55 s |

In each run, all 500 received the session, maintained their control sockets and
were online at the end. Peak client uploads were 25. All 500 digests matched.
Each recording reached review with nonempty text on its first claim. Review
time starts as uploads launch and includes concurrent ingestion. The per-clip
times start at receipt and end when a 100 ms polling loop sees the result.
They exclude microphone time, model loading, Wi-Fi and moderator decisions.

The open test models a pre-recorded burst. The close test waits the full 60
seconds before requesting permits, with each synthetic recording declared
to start 20 seconds before close. The last-second test waits almost 80 seconds
before requesting permits to model people finishing a full recording after
the window closes. Both closing tests set `upload_grace_seconds` to 45 because
the first burst exceeded 20 seconds. The default remains 20. In the last-second
test, the final receipt beat the deadline by about six seconds. Recheck the
margin on the venue network before choosing an event setting.

### Restart and Upstash

The server shut down after all uploads and the test reopened the local journal.
The first run received 500 clips in 24.51 s. The five shards held 91, 114, 113,
83 and 99 jobs. One pipelined publish of the pending references to a temporary
Upstash namespace took 0.03 s after connection setup. Readback matched all 500,
a repeat publish added zero, and deleting one test stream allowed the next
publish to rebuild it. Expiry was set and removal of all ten test keys was
verified. Separate automated tests inject connection errors into the relay
and listener. No live outage or remote audio processing was required.

With three independent GPU workers, decoding the recovered queue took 241.57 s.
In a separate restart run with the batched configuration and local journal
alone, uploads took 9.57 s and draining the queue took 51.52 s. The runs used
different validation and worker configurations. Use the live scenarios for
end-to-end estimates.

Two earlier attempts exposed test harness problems. A shared HTTP pool left
permitted clients waiting behind new permit requests. Running the simulator,
API and inference in one interpreter also produced expired sessions. The
current harness gives each client its own connection pool and separates the
processes. Keep the venue API and GPU worker in separate processes too.

## Reproduce

From the repository root on Windows, use an installed English desktop speech
voice, a local Faster-Whisper model directory, the matching CUDA libraries and
a fresh directory outside the repository. The generated WAV files remain in
that directory for repeat runs. Each test creates its own temporary database.

```powershell
$clips = Join-Path $env:TEMP "edith-questions-$([guid]::NewGuid())"
& .\voice\bench\make_questions.ps1 -Directory $clips
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$options = @('--clips', $clips, '--model', 'C:/models/small.en', '--device', 'cuda', '--workers', '24', '--batch-size', '16')
uv --directory voice run --locked --all-extras python bench/burst.py @options --simultaneous
uv --directory voice run --locked --all-extras python bench/burst.py @options --simultaneous --at-close
uv --directory voice run --locked --all-extras python bench/burst.py @options --simultaneous --last-second
uv --directory voice run --locked --all-extras python bench/burst.py @options
```

For the optional Redis restart test, inject a TLS `EDITH_REDIS_URL` into the
process from the venue secret store. Use an authorized test database. The
harness writes only random test keys, deliberately deletes one of those streams
to check recovery, and removes the test keys on exit. A failed Redis check
returns an error after local decoding.

```powershell
uv --directory voice run --locked --all-extras python bench/burst.py @options --redis
```

For a CPU smoke test, use `--count 4` with the model and clip paths alone.
See [worker setup](../README.md) for continuous operation. To repeat the first
restart configuration use `--device cuda --workers 3 --batch-size 1`.

## Live dashboard rehearsal

Batch 028.1 adds two real headless browser pages on the same Windows host. Use
the same options and synthetic clips as above. Install Microsoft Edge on
Windows or the Playwright Chromium binary on other platforms.

```powershell
uv --directory voice run --locked --all-extras python bench/burst.py @options --simultaneous --dashboard
uv --directory voice run --locked --all-extras python bench/burst.py @options --simultaneous --dashboard --last-second
$env:EDITH_DISPLAY_TEST = '1'
uv --directory voice run --locked --all-extras pytest -q tests/test_live.py
```

One page edits and publishes questions, the other shows approved text. The
synthetic benchmark clicks Publish on the first draft only, verifies the same
text reached the projector and checks the remaining 499 are still private.
The real moderator decides when to click. A separate browser test edits a
draft, dismisses another, reconnects and checks a narrow viewport.

Timing starts when the 500 clients request permits. The counter latency for
each clip starts at the timestamp written into its durable receipt and ends
when the moderator page's DOM includes it in the total. Historical runs before
Batch 029 measured that counter on the projector, which now shows only
approved totals. The first draft is
measured in the moderator page. Publish latency runs from the synthetic click
to the question appearing in the projector DOM. These measurements exclude
recording, human reading time, physical display refresh and venue network delay.

The initial browser run measured a 1,505 ms p95 counter delay and 1,389 ms
from the first click to publication. Heartbeats, permits and uploads now
share short SQLite transactions off the HTTP event loop. Each request keeps
its own savepoint. Success is returned only after the outer commit. The
validators start before the first upload.

| 500 clients | All receipts | First count | First draft | First click to stage | Receipt to count p95 | All transcripts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Burst at open | 11.49 s | 0.72 s | 2.34 s | 94 ms | 106 ms | 53.30 s |
| Everyone starts 0.1 s before close | 13.18 s | 0.84 s | 2.43 s | 156 ms | 156 ms | 53.85 s |

Client requests can still be awaiting replies after a permit is freed. Measure
active uploads on the server separately from the client's outstanding requests.
The server recorded a peak of 25 in the closing run, while the client had 26
outstanding. All 500 stayed online. In that run, the counter's slowest update
took 1,007 ms. The 95th percentile time from receipt to a transcript was 40.16 s.
Faster intake can leave more recordings waiting for one GPU. This test measured
one publish action per run, with no human decision time.

See [the rojak trial](ROJAK.md) for the separate multilingual test. The figures
above all use English-only weights.

## Release limits

The test checks ownership, count and latency. It does not score word accuracy,
competing speakers or 500 uninterrupted 20-second utterances. The current
single-badge bench sends volatile WAV over USB. Protected storage and replay,
badge-side compression, venue TLS, radio contention and battery life still
need hardware trials. Test 25, then 100, then 500 real units. Redis carries
only wakeups. Losing the venue computer still requires a local recovery plan.
