# Local Edith pilot

One FastAPI process mounts the venue API at `/venue` and the voice API at
`/voice`. The launcher runs on `127.0.0.1` with venue test delivery.
It uses one venue SQLite file and one voice SQLite file.

From the repo root, with Python 3.11+ and uv:

```powershell
uv --directory pilot sync --locked
uv --directory pilot run --locked pytest -q
$env:EDITH_VENUE_SECRET = uv --project pilot run --locked python -c "import secrets; print(secrets.token_hex(32))"
$env:EDITH_VENUE_ADMIN_TOKEN = uv --project pilot run --locked python -c "import secrets; print(secrets.token_urlsafe(32))"
uv --project pilot run --locked python -m pilot.launcher --data-dir "$env:LOCALAPPDATA\Edith\Pilot" --port 8781
```

Use a private local data directory outside the repo. Keep the same venue
secret when reopening a pilot database so existing assignment credentials
and package signatures remain valid. The venue API docs are at
`http://127.0.0.1:8781/venue/docs`.

## Check-in and Q&A

1. Use the venue admin bearer to create an event through
   `POST /venue/v1/events`. Use the returned event operator bearer to import
   a synthetic roster and assign a badge through
   `POST /venue/v1/events/{event}/assignments`.
2. With the same operator bearer, call
   `POST /venue/v1/events/{event}/assignments/{assignment}/voice`.
   The response contains `token`, `device`, `event_id` and `expires`.
   Repeating the call reissues the same voice credential while the assignment
   remains active. Provision it alongside the signed venue package. The badge
   sends `Authorization: Bearer <token>` and `X-Device: <device>` to voice.
3. Open a question session through `POST /voice/v1/events/{event}/sessions`
   with the event operator bearer. The server supports a control socket.
   The current compact firmware uses [USB session control](../firmware/edith/question/README.md)
   and the [voice permit and upload contract](../voice/README.md#api).
4. Revoke or verify return through the [venue assignment API](../venue/README.md).
   The voice API checks the venue assignment at each authenticated operation,
   including the final upload commit and control heartbeat. Previously committed
   questions remain available for event moderation. Rotating the venue operator
   token also changes voice staff access immediately.

The simulation covers provisioning, event isolation, token rotation, upload
and replay, expiry, revocation during an upload, and refusal of stale
credentials after verified return. It uses temporary state and synthetic WAV
bytes. Local transcription is a separate [voice worker](../voice/README.md#local-transcription).

## Badge protocol rehearsal

On Windows with MSVC and ESP-IDF available, run these commands from the repository root.

```powershell
.\firmware\edith\venue_link\test.ps1 -IdfPath $env:IDF_PATH
$env:EDITH_PROTOCOL_LIBRARY = (Resolve-Path firmware\edith\venue_link\.host-build\venue_protocol.dll).Path
uv --directory pilot run --locked pytest -q
```

The optional fourth test runs the compiled C client against the mounted pilot,
discards the first successful upload response, then checks that the repeated
permit recovers the receipt. Two approvals of the same operation must produce
one visible question. The network adapter runs in process. No radio is needed.

For real local inference, also set `EDITH_SYNTHETIC_WAV` to an absolute path to
a synthetic 16 kHz mono PCM16 test question of at most 20 seconds and
`EDITH_LOCAL_MODEL` to a local Faster-Whisper model directory. Run the same
command with `--with faster-whisper` before `pytest`. Without these two variables
the test uses a generated WAV and a fixed transcript. The temporary SQLite
database contains the supplied audio, so use synthetic material only.
