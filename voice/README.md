# Edith venue voice service

The badge sends recordings only after a deliberate question action. This Python service has no microphone access and starts with local-only transcription.

## Try the React dashboard

From the repository root with Docker Compose, run `docker compose -f infrastructure/compose.yaml up --build`.
Or use Node.js 22, npm, Python 3.11+ and uv directly on the venue computer.

```powershell
npm --prefix frontend ci
npm --prefix frontend start
```

Open [the rehearsal](http://127.0.0.1:8783/rehearsal). Each page gets a
disposable room with seven synthetic submissions. Switch between Projector,
Speaker and Moderator. Five published submissions start in two groups.
Two more await review, including a deliberate example of a misheard word.
**Replay** starts a fresh queue. Publish one question, check a duplicate
for a match, then publish it in the suggested group. The projector count
updates once for each approval. No one needs to sign into a real event.

The default rehearsal steps through sample text. For a local CPU transcription
test, set `EDITH_REHEARSAL_CLIPS` to a private directory containing seven
**synthetic** mono PCM16 16 kHz WAV files named `badge-1.wav` through
`badge-7.wav`, each up to 20 seconds. Use the same order as
[`SAMPLES`](edith_voice/rehearsal.py). Set `EDITH_REHEARSAL_MODEL` to an existing
Faster-Whisper model directory and run `uv --directory voice sync --locked --extra local`
before starting the native rehearsal. Replay then transcribes those clips
locally. The starting snapshot still uses the example readings. The rehearsal
skips badge Wi-Fi, permits and upload. Keep it on loopback because its
practice credentials and any fixture audio are available to every visitor.

## Build and deploy

The [React and TypeScript frontend](../frontend/src/) uses Node.js and esbuild
at build time. FastAPI serves the compiled JavaScript and CSS alongside its
streaming endpoints. There is no Node server, CDN, external font or model
in the browser. Build before running the pilot, browser tests or `uv build`.
Wheels include the built assets. During development use
`npm --prefix frontend run watch` and reload the page after edits.

For the standalone **venue** profile, set `EDITH_VOICE_STAFF_TOKEN` and
`EDITH_VOICE_SCREEN_TOKEN` to distinct random secrets of at least 24 characters.
Set `EDITH_MODEL_DIR` to an absolute path to a local CTranslate2 Whisper
directory containing `model.bin`. Keep models and credentials outside the
checkout. Run the following from the repository root.

```powershell
docker compose -f infrastructure/compose.yaml --profile venue up --build venue worker
```

The [Compose configuration](../infrastructure/compose.yaml) runs the standalone API and a
local CPU transcription worker. Both share a persistent SQLite volume on
one host. Only the worker mounts the model, read-only. The dashboard is at
[localhost on port 8782](http://127.0.0.1:8782/live). Stop them with
`docker compose -f infrastructure/compose.yaml --profile venue down` to retain the volume.
This setup excludes check-in, the badge bridge and Kube32. For a connected
badge trial use the [pilot](../pilot/README.md#wireless-qa) with the same UI.
For the existing RTX workflow keep the native CUDA worker and venue on
the same local database. The CPU container has no GPU configuration.

## Run locally

From the repository root:

```powershell
npm --prefix frontend ci
npm --prefix frontend run build
uv --directory voice sync --extra opus
uv --directory voice run --extra opus pytest -qs
```

Set `EDITH_VOICE_DB` to an absolute path on a protected local volume and set `EDITH_VOICE_STAFF_TOKEN` to a locally generated high-entropy secret. The standalone app binds to loopback. Terminate TLS at the venue deployment boundary before allowing badge access.

```powershell
uv --directory voice run --extra opus uvicorn edith_voice.server:app --factory --host 127.0.0.1 --port 8782 --no-access-log
```

Set the same database path for the operator, the server and the workers. The venue provisions voice credentials with `VoiceStore(path).register_device(event, device, token, expires)`, where `expires` is Unix time in seconds. Call `revoke_device(event, device)` to revoke voice access. Keep device tokens unique and load them from the venue's provisioning process. For embedding, install this package and mount `create_app(store, staff_token=event_token_mapping)` under any FastAPI prefix. The mapping scopes staff access by event. A venue with its own staff credentials can instead pass `staff_authorize(event, token)`, which receives the event and raw bearer token and returns a boolean. The callback is the only staff authorization source when supplied. Use one active server and an appropriately protected data volume. Close a store via `store.close()` when the owning service shuts down.

## Live dashboard

The standalone venue server serves the dashboard at `/live`. Open
`http://127.0.0.1:8782/live` on the venue computer or use the venue HTTPS
address on a second screen. The three views share a session and require separate
sign-ins. Do not project the moderator view.

1. Configure `EDITH_VOICE_SCREEN_TOKEN` with a separate high-entropy secret
   of at least 24 characters before starting the server. This credential can
   only read the stage stream. With this setting omitted, the staff token can
   display both views on a trusted machine. Never put the staff token on a
   shared projector. The standalone credentials cover the whole deployment.
   For a multi-event service pass separate event-to-token maps as `staff_token`
   and `screen_token` when creating the app.
2. Select **Moderator · open Q&A**, enter the event ID, room and staff token.
   Choose a window from one minute to one hour, with 45 seconds to finish uploading.
   For a rolling pilot, see [finish-to-screen measurements](bench/LATENCY.md).
   For an existing window, use **Moderator · resume session** with its session ID.
3. Open **Open projector** on the presentation screen or use the same session ID
   in **Projector · approved only**. The link contains the session ID only.
   Sign in with the screen token. A page reload requires the token again.
4. The private receipt count changes as the venue commits each valid recording. The moderator
   sees how many are transcribing and can edit, publish or dismiss a draft.
   The queue shows the first 20 waiting questions and the total still pending.
   Only approved wording and counts reach the projector. The most frequent
   groups come first. **Leave** signs out of that view and leaves the session running.
5. **Speaker · private incoming questions** uses a staff credential on a
   trusted lectern. It shows up to 500 questions by newest submission,
   including pending drafts, even while the review queue is busy.
   Keep it off the audience screen.

### Early private drafts

The optional `--progressive` worker setting lets the speaker see the
first usable reading of a **completed** recording while the second local
model finishes. **Checking** means the words could change. Wait for
**Draft** before relying on them. Only the completed result enters the
moderator queue. Publishing still requires a separate staff decision.
The badge microphone, upload and receipt behaviour are unchanged.

Use matching versions of the venue and worker. Start the venue first
to migrate the local journal. Set the two local model paths and the same
`EDITH_VOICE_DB` as the venue. This example uses one CUDA GPU.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:HF_HUB_OFFLINE = '1'
$reader = @('--model', 'C:/models/malaysian', '--transducer', 'C:/models/scicom-v6',
            '--device', 'cuda', '--workers', '30', '--batch-size', '24',
            '--cpu-slots', '3', '--progressive')
uv --directory voice run --locked --extra local --extra malaysian python -m edith_voice.worker @reader
```

These are [measured trial settings](bench/LATENCY.md#early-private-drafts).
Omit the flag to keep the existing behaviour. The journal holds provisional
wording only for the current job. A worker clears it on completion, failure
or reclaim. A stalled worker's preview disappears at lease expiry and the
next claim or purge clears the stored field. The projector never receives it.

One worker checks the queue when the room is quiet. During a burst it
assigns questions to the available transcription slots, oldest first.
The optional [load meter](bench/LATENCY.md#processor-load-and-energy)
reports system CPU use, GPU use, temperature and estimated card energy
for a simulated Windows venue with an NVIDIA card.

To pause new work when a card heats up, add `--gpu-cooling 0 66 62`
to the local CUDA worker command. These are deliberately low trial
settings. The arguments are the physical `nvidia-smi` index, pause
temperature and lower resume temperature in °C. Check that the physical
index matches the CUDA device if devices have been remapped. This option
is off by default. It changes neither GPU power nor fan settings.

Once per second at most, when work is waiting, the worker checks the
temperature before taking a job. Active jobs finish, so the card can
exceed the trigger. While paused, new questions stay in the journal.
The worker checks again each second. If the card cannot cool to the
resume temperature, the queue will wait. If the sensor fails, the worker
exits and leaves unclaimed questions for a replacement worker. Check
the driver and index before restarting. The [trial](bench/LATENCY.md#cooling-trial)
measured the cost in waiting time and energy.

In progressive mode a recording whose decoded samples are all exactly
zero is marked failed on the first attempt. Its receipt and audio follow
the normal retention policy. Quiet recordings still receive speech detection.

The browser reads a streaming HTTP response using the Authorization header.
Disable proxy response buffering and caching for the live endpoint. The server
checks its local journal about every 80 ms while a view is connected. It sends
changed fields and a four-second keepalive. Network interruptions trigger a
fresh snapshot on reconnect. Silence for 12 seconds triggers a new connection.
Use a small number of staff displays per room. The badges use the separate
control channel. Neither page needs a cloud connection.

The USB check runs its own temporary venue and cannot drive this server.
See [the browser rehearsal](bench/README.md#live-dashboard-rehearsal) for
the local simulation and timing definitions.

## API

Badge requests and the control handshake use `Authorization: Bearer <device token>` and `X-Device`. Staff routes use the staff bearer. Request and response timestamps are Unix seconds. HTTP responses carry `Cache-Control: no-store`.

| Route | Contract |
| --- | --- |
| `POST /v1/events/{event}/sessions` | Staff sends `room` and an idempotent `operation`. The response includes an opaque session ID and a window to start recording. Set `window_seconds` from 60 to 3600 (default 60). Staff can set `upload_grace_seconds` from 20 to 120 (default 20, tested with 45 for a burst at close). This extends upload time only. |
| `WS /v1/events/{event}/control` | Badge gets a versioned current snapshot and cursor after connecting, including after reconnect with `?cursor=...`. Send `{"type":"heartbeat"}` every five seconds to receive updates. Optional `sleep_seconds` declares a planned sleep. |
| `GET /v1/events/{event}/presence` | Staff sees online, offline or sleeping status. A device without a heartbeat for 15 seconds is offline unless it declared planned sleep. |
| `POST /v1/sessions/{id}/permits` | Send `question` and optionally `started_at` estimated from venue session time. During the grace period a new permit requires a claimed start in the original window. A repeat returns a live permit or the prior receipt. At capacity the server returns 429. Retry with jitter and the same ID. |
| `PUT /v1/questions/{id}/audio` | Raw body plus `X-Session`, `X-Permit`, and lowercase `X-SHA256`. A valid receipt means the bytes are durable. Replaying the same bytes with the same device, session and question returns the same receipt after expiry, within retention. Changed content conflicts. |
| `GET /v1/events/{event}/moderation` | Staff sees private queue states, transcripts and receipt metadata. |
| `GET /v1/sessions/{sid}/questions/{device}/{id}/audio` | Staff can review the original until audio retention expires. |
| `POST /v1/sessions/{sid}/questions/{id}/review` | Staff sends `operation`, `device` and `decision` (approve or reject). Optional `text` edits the transcript and optional `group` merges related questions. Automatic grouping uses Unicode NFC, folds case and whitespace and ignores trailing `. ! ? 。 ？ ！`. It preserves internal punctuation, signs and technical terms such as C++ and C#. |
| `GET /v1/sessions/{sid}/questions/{device}/{id}/suggestion` | Staff can inspect a semantic group suggestion for a question awaiting review. Requires an injected local embedding callable. |
| `GET /v1/sessions/{sid}/dashboard` | Staff can poll representative approved questions with exact counts as moderation progresses. An idempotent moderation retry cannot increase a count. |
| `GET /v1/sessions/{sid}/live` | Authenticated newline-delimited JSON. Default `view=stage` returns published count, approved groups and timing. Staff-only `view=moderator` adds the received total, private drafts and queue counts. Staff-only `view=speaker` sends the received total and a private `feed` of draft and approved text, with approval status. Replace fields as they arrive. A snapshot resets all state and a closed frame ends access. |

The scheduler has one 25-permit cap across all sessions and rooms in the database. Permits expire in at most 12 seconds. Bodies are streamed to a temporary file with a size and timeout bound. The server accepts canonical 16 kHz PCM mono WAV (16-bit, at most 20 seconds), and with the `opus` extra it accepts single-stream mono Ogg Opus declared as captured at 16 kHz and decoded to verify duration. Compressed input is additionally checked for page bounds, sequence and checksums.

SQLite WAL with full synchronous commits holds both the original and its durable receipt. One transaction makes the question visible to its queue shard and frees the permit. Restarts recover complete commits or no commit. SQLite is the authoritative queue across five deterministic shards. A worker that loses its claim can be retried after its work lease; the durable claim prevents late work from overwriting a retry. Temporary input files are process-private and deleted when their handle closes. Use `store.purge()` from an operator maintenance schedule to remove audio older than seven days and question records older than 30 days. Configure expiry for exported backup copies separately. There is no background retention process.

## Local transcription

The 500-client test ran [OpenAI Whisper](https://github.com/openai/whisper)
using [SYSTRAN's English small.en conversion](https://huggingface.co/Systran/faster-whisper-small.en)
with [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper) and CTranslate2.
The venue loads the model from local disk. This path consumes no OpenAI API credits.

Install the `local` extra and stage a compatible Faster-Whisper CTranslate2 model directory on disk. The worker opens it without downloads. With no shard argument one worker takes the oldest available job across all five shards. Set `--shard 0` through `--shard 4` only if dedicated pools cover all five. All processes must access the same local journal. The badge needs no provider credentials.

```powershell
uv --directory voice run --locked --extra local python -m edith_voice.worker --model C:/models/small.en
```

For the tested English GPU configuration use `--device cuda --workers 24 --batch-size 16`. This shares one model across concurrent requests. It stacks independent features in a batch, preserving a separate result for each clip. Low-confidence or incomplete batches fall back to individual local decoding. Check the [500-badge rehearsal](bench/README.md) before sizing a venue.

For Bahasa Malaysia, English and Mandarin in the same room, use multilingual
weights. The GPU worker detects language separately for each question. For
mixed speech within a sentence, the optional [Malaysian rojak trial](bench/ROJAK.md)
adds a second local model and editable alternatives. This costs extra GPU time.
The private moderator view can replay the original with **Listen**. Use headphones.
Automatic drafts can omit or translate words even when a model returns fluent text.

The [Batch 028.3 speech benchmarks](bench/ASR.md) cover a parallel CPU
alternative, one pool per local GPU with `--device-index`, and how to measure
errors in mixed Malay, English and Mandarin. The trial is opt-in.

## Redis and Upstash

Install the `redis` extra on both venue processes. Set `EDITH_REDIS_URL` via the venue secret store and set a short unique `EDITH_REDIS_PREFIX` per deployment. The [Upstash Redis client](https://upstash.com/docs/redis/howto/connect-client) uses a TLS `rediss://` URL. Only loopback can use plaintext. Keep the URL out of shell history and logs.

```powershell
uv --directory voice run --locked --extra opus --extra redis uvicorn edith_voice.server:app --factory --host 127.0.0.1 --port 8782 --no-access-log
# In another terminal using the same local database and deployment prefix
uv --directory voice run --locked --extra local --extra redis python -m edith_voice.worker --model C:/models/small.en --redis
```

The standalone API runs a background relay when the URL is set. It batches opaque references into five streams, with a deduplication hash per shard. Each stream holds up to 2,000 recent notifications. Keys expire after one hour without refresh. `--redis` listens for wakeups with nonblocking reads. No credentials, raw IDs, audio or transcripts go into stream payloads. Redis can observe reference counts and timing.

After loss, a relay rescan republishes outstanding work. Latency, stale notifications, duplicate messages and total Redis loss do not decide which recordings are accepted. Workers independently check the journal every half second and take expiring claims. The local journal is still a single-machine dependency. External workers cannot consume audio from Redis. For a fully offline deployment omit the URL and the worker flag.

## Agora Real-Time Speech-to-Text

The [Agora fallback](AGORA.md) is event-specific and applies only after a local exception or empty transcript. Good local text never incurs a provider request. Backlog depth and transcript wording do not trigger upload. Both failures leave the question on the same bounded retry path. A failure to load the local model at startup requires operator attention. The provider flags are mutually exclusive.

## OpenAI file transcription experiment

A worker uses Faster-Whisper by default. An operator who has permission to send specific event recordings to OpenAI can install the `hosted` extra and add one `--hosted-event <event ID>` per opted-in event to the worker command. Configure the SDK credential outside the repository. Restart all workers to change the allowlist. Only recordings belonging to an opted-in event use the hosted adapter. Validated WAV is sent as WAV, and validated Opus is decoded and resampled to mono 16 kHz WAV in memory. The payload contains the audio and uses a generic filename. The worker handles service errors through its existing bounded retry and failure states.

The test suite exercises this path with an injected fake client. Run it with `uv --directory voice run --extra hosted pytest -qs`.

## Semantic review suggestions

Pass a local `embed(text)` callable to `create_app` to enable suggestions. It should return a numeric vector of consistent dimension. The server compares an awaiting transcript with approved representatives from the same session using cosine similarity. The default threshold is 0.88 and is configurable via `minimum_similarity`. A suggestion never changes a question; the moderator can reuse its group ID when approving. Original transcripts and recordings stay available through the existing moderation routes and retention rules.

## Evidence

The [Batch 028 rehearsal](bench/README.md) measures real local GPU inference, HTTP and WebSocket traffic on loopback, with a separate live Upstash restart test. Redis connection failures are simulated. Venue Wi-Fi, speech quality and wrong-speaker rate still need field trials.

The in-process regression test submits 500 distinct one-second WAV clips (16,022,000 bytes) from 500 synthetic badges through the ASGI app. It checks global admission across two rooms, observes 25 simultaneous body streams, tests expiry after a simulated disconnect, restarts the server from the journal, verifies idempotent retries and content conflicts, processes all five shards with a deterministic stub, and checks progressive moderator-approved group counts. A run took 6.22 seconds to ingest and 2.52 seconds to process the stub on this Windows machine.

The optional ceiling test streams 500 recordings, each exactly 20 seconds, using four reusable synthetic tones encoded at a constant 20 kbps with PyAV and libopus. One run ingested 25,873,500 bytes in 16.38 seconds in ASGI, peaked at 25 active streams and processed the queue in 2.80 seconds with the stub. It uses the same 500 badges, replay and moderation checks as the WAV test. The Opus format test also verifies that extending the recording by one source sample is rejected.

```powershell
$env:EDITH_VOICE_FULL_BURST = '1'
uv --directory voice run --extra opus pytest -qs
Remove-Item Env:EDITH_VOICE_FULL_BURST
```
