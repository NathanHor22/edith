# Optional badge venue link

This ESP-IDF 5.5.3 component submits a saved question through provisioned
Wi-Fi and HTTPS. To include it in another ESP-IDF app, add this directory
to `EXTRA_COMPONENT_DIRS` before `project()` and require `venue_link`
from the caller.

## Provision over trusted USB

Use the physical badge console and a trusted operator computer with an
accurate UTC clock. Install pyserial in the operator environment. Supply
`EDITH_WIFI_SSID`, `EDITH_WIFI_PASSPHRASE` and `EDITH_VOICE_TOKEN` in
that environment from the operator's local secret source. Use the voice
credential issued by the venue for the exact assignment being provisioned.

```powershell
python .\provision.py --port COM_NUMBER provision --opt-in --session SESSION_ID --device ASSIGNMENT_ID --host venue.example.test --ca-file C:\private\pilot-ca.pem
python .\provision.py --port COM_NUMBER clear
```

The host sends bounded ASCII frames and waits for status-only
acknowledgements. The wire encoding is readable to anyone with access to
the USB stream. Reserve this path for trusted local operators and avoid
terminal capture or logging of USB input.

The badge stages a single transaction. It verifies the transaction ID,
offsets, total length, fields and certificate framing before replacing
the active configuration. It sets the wall clock from the operator clock
only on a successful commit. Staging expires after 30 seconds. The active
configuration expires after the chosen TTL, which defaults to 120 seconds
and may be set from 1 to 600 seconds. Clear and expiry erase the RAM
configuration and request cancellation of an active send. The send checks
cancellation between network operations.

## Badge API

The compact badge supports an optional [five-minute live pilot](../question/README.md#opt-in-live-pilot).
Pass `--ttl 360 --live` only when the wearer intends to submit a question
on completion. Standard provisioning leaves automatic submission off.

The [one-badge link check](../../../pilot/README.md#physical-trial) uses
`--check` instead of `--live` on an idle badge. It sends `Q CHECK <session>`
after provisioning and waits for the badge to validate the receipt. The
transfer uses a fixed 640,044-byte WAV generated in PSRAM, with the
microphone off. Run it only against the disposable trial. It uses a real
permit and creates a real record under the question ID `link-check`.
The USB tool sends `V CLEAR` after the check. A failed clear requires
waiting for the credential lifetime to expire before reusing the badge.

Call `venue_live_init()` before accepting commands. Call
`venue_live_usb_line(line, length, out)` only with a complete physical USB
line. Strip CR/LF, drop an overlong frame through the next newline, and
scrub the entire input buffer after dispatch. Maximum frame length is
220 ASCII bytes. An operator commit authorizes the configured session
without initiating a recording or transfer.

For an explicit request to send a saved clip, call
`venue_live_send(session, id, started_unix_ms, wav, len, completed, context)`.
The session must match the active USB provisioning. Use the same question
ID on retries and lend the immutable canonical 16 kHz mono PCM WAV through
completion. A nonzero `started_unix_ms` must come from trusted venue time
and is needed to open a new permit during the grace period. The worker
copies the CA and metadata. Keep the badge's other use of Wi-Fi serialized
with this one-shot transfer.

Enable `CONFIG_ESP_HTTP_CLIENT_ENABLE_HTTPS=y` and
`CONFIG_MBEDTLS_HAVE_TIME_DATE=y`. Keep `CONFIG_ESP_TLS_INSECURE` and
`CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE` disabled. Keep the
compile-time maximum ESP-IDF log level at INFO or lower so the HTTP client
cannot log credentials in debug headers. The worker uses RAM station
storage, initializes Wi-Fi with NVS disabled, and stops and deinitializes
the station at completion or connection failure. It clears its own copies.
The client refuses redirects and verifies the configured CA and hostname.

The [local pilot](../../../pilot/README.md) listens on loopback. With a
physical badge, use a provisioned TLS endpoint forwarding `/voice` to it.

## Delivery and verification

There is one transfer at a time, with eight seconds for Wi-Fi association
and IP and up to three permit/upload attempts within a 25-second retry
budget. The budget is checked between bounded ESP-IDF network calls.
A retry uses the same session, question ID and SHA-256. After an ambiguous
upload, a permit response can return the stored receipt without resending
the clip.

Only `VENUE_DELIVERED` authorizes retiring the clip. The receipt must match
the session, question ID and SHA-256. Keep the local clip on other results.
No clip or provisioning state is written by this component.

```powershell
.\test.ps1 -IdfPath C:\path\to\esp-idf
python -B -m unittest test_provision
```

Host tests cover staged USB commits, framing errors, expiry, data erasure,
serial acknowledgements, retry, and receipt matching. The sources compile
for ESP32-S3 with ESP-IDF 5.5.3. The compact badge accepted a synthetic
20-frame transaction, refused an idle transfer and confirmed a clear over
physical USB. The [pilot test](../../../pilot/README.md) connects the C protocol
to FastAPI. Association, TLS and live transfer still require a venue test.
