# One-badge Agora trial

The venue computer owns the online connection. The badge only sends a recorded
question to the venue. The operator can run the default local trial without
an Agora account, a microphone on the laptop or a running web server.

## Prepare the venue computer

1. Select the intended project in [Agora Console](https://console.agora.io/).
   Under **RTC Services**, enable **Real-Time Speech-to-Text** and review the
   confirmation prompt. An RTC join can succeed while STT is disabled.
   See the [REST quickstart](https://docs.agora.io/en/realtime-media/speech-to-text/get-started/quickstart).
2. From the repository root, install the pinned Web SDK and worker dependencies.
   Windows uses installed Microsoft Edge in a temporary headless session. On
   other supported systems install Chromium with the command below. Set
   `EDITH_AGORA_BROWSER=chrome` to use installed Chrome instead.
3. Inject `AGORA_APP_ID`, `AGORA_APP_CERTIFICATE`, `AGORA_CUSTOMER_ID` and
   `AGORA_CUSTOMER_SECRET` into the worker process from the venue's secret store.
   The last two are REST credentials. Never put secrets on the badge, in the
   repository, a web page or a command line. Keep browser tracing and HTTP
   debug logs off. The trial does not store credentials.

```powershell
Push-Location voice/rtc
npm ci --ignore-scripts
Pop-Location
uv --directory voice sync --locked --extra agora --extra local
# Only when using Playwright's bundled browser
uv --directory voice run --locked --extra agora --extra local playwright install chromium
```

## Check the publisher without a paid call

```powershell
$env:EDITH_RTC_OFFLINE_TEST = '1'
uv --directory voice run --locked --extra agora --extra local pytest -q tests/test_agora.py
```

This loads the actual Web SDK with networking disabled, checks microphone
permissions and replays 320,000 samples. The agent lifecycle tests use a fake
REST endpoint and simulated captions. Neither test exercises live recognition.

## Run one billable synthetic question

Use a short known speech sample, mono PCM16 WAV at 16 kHz, up to five seconds.
No local fallback is permitted in this command. It prints the online result.
Check the final words and agent shutdown before using any attendee audio.

```powershell
$env:AGORA_LIVE_ENABLED = 'true'
uv --directory voice run --locked --extra agora --extra local python -m edith_voice.agora --live --wav C:/samples/synthetic.wav
```

## Allow fallback for one fresh badge recording

Obtain consent specifically for sending this recording to Agora. Set the port and
local model path for the current unit. Press MINUS to open the local window and
PLUS at Q&A Open. Speak at RECORDING. Finish with PLUS or pause. MINUS
during capture cancels. Only an acknowledged question goes to the worker.

```powershell
uv --directory voice run --locked --extra agora --extra local --with pyserial python ../firmware/edith/question/check_voice.py --port COMx --model C:/models/tiny.en --consent-test-recording --consent-agora --show-transcript
```

The tool runs local Whisper first. Only an exception or blank local result can
send this recording to Agora. A successful local result skips credential lookup,
RTC and billing. The bench reports the engine that returned the transcript.
Omit `--show-transcript` for counts and timing only.
The trial deletes its temporary venue database on exit. Terminal history and
provider-side retention are separate. The [USB-only check](../firmware/edith/question/README.md)
never opts into online processing.

## Run an opted-in venue worker

Set `EDITH_VOICE_DB` to the same protected database as the [venue API](README.md).
One pool can cover all shards. If pinning pools to shards, cover all five
and use the same set of allowed event IDs.
The argument applies to all queued questions for that event, including its
backlog. Only enable it for recordings covered by the event's consent policy.

```powershell
uv --directory voice run --locked --extra agora --extra local python -m edith_voice.worker --model C:/models/small.en --agora-event example-event
```

- The live switch and explicit event list are both required. Other events
  stay local. The optional OpenAI file provider is a separate mode.
- Each worker pool permits two simultaneous browser replays. Waiting more
  than ten seconds for a slot fails the current claim without a paid call.
  This bounds fallback load if many local jobs fail together.
- By default 20 attempts per UTC day are shared across local shards, benchmark
  runs and restarts under one OS account. The count is in
  `~/.edith/agora-budget.sqlite`. Failed connections also consume attempts.
  Configure `AGORA_DAILY_MAX_JOBS` consistently across workers. This guard has
  no effect on other computers or the provider's billing settings.
- Each attempt uses a random channel, short-lived tokens and one allowed
  publisher. The worker waits for RUNNING, replays up to 20 seconds of audio
  at normal speed, waits for settled final captions, then requests agent stop
  and closes the channel. If stop remains unconfirmed, inspect active agents
  in Agora Console. The idle timeout is 10 seconds.
- For quiet clips the worker increases the level of the RTC playback copy
  only. It applies one gain factor across the clip, at most 8×, targeting a
  peak of 12,288 in signed 16-bit PCM. Peaks below 128 or already at or above
  the target are unchanged. This also raises background sound. It cannot
  isolate a speaker. The original WAV and local model input stay unchanged.
- If both engines fail, the venue retries the same question up to three total
  claims, then marks it failed. Each retry starts locally. Failed local decoding
  can therefore use multiple billable attempts if enabled. No second question
  is submitted. Model loading and startup errors need operator intervention.

## Scope

The [Persephone provider](https://github.com/NathanHor22/persephone-codebase/tree/main/worker/persephone_worker/providers)
supplied the AccessToken2 builder, REST flow, PCM replay approach and caption
decoder. Its [native Python SDK](https://pypi.org/project/agora-python-server-sdk/)
targets Linux and macOS. Edith uses a pinned [Agora Web SDK custom track](https://api-ref.agora.io/en/voice-sdk/web/4.x/interfaces/iagorartc.html#createcustomaudiotrack)
for Windows. Only the publisher's short-lived channel token and App ID enter the
page. The [STT agent](https://docs.agora.io/en/api-reference/api-ref/speech-to-text/join)
receives a separate bot token. The App Certificate and REST credentials stay
in the worker.

This is the English one-badge trial. Replay adds at least the duration of
the recording to the online latency. Noise suppression, Speaker Lock,
concurrent RTC capacity and production billing require separate tests.
