# Edith live Q&A · Batch 028.4

The useful clock starts when an attendee finishes their question. Open
collection during the talk so the speaker has questions ready by the time
the discussion begins. Keep recording optional. No microphone runs in the
background.

## Rehearse a six-minute session

1. Open [the local dashboard](../README.md) in moderator mode. Choose six
   minutes for a pilot. The API parameter `window_seconds` accepts 60 to
   3600 seconds. Omitting it preserves the one-minute window. Session
   duration and upload grace are separate.
2. Run [the same large Malaysian Whisper and Scicom pair](ASR.md#local-worker-and-load-test).
   The private moderator queue keeps its oldest 20 editable drafts. Review
   names, numbers and mixed-language passages before publishing.
3. On a trusted staff device at the lectern, select **Speaker · private
   incoming questions** and use the session ID and staff token. It shows
   up to 500 questions, newest submission first, as soon as the text is
   available. A later approval replaces the draft and a dismissal removes it.
   Keep this view off the projector. Although the view has no editing controls,
   the credential is a staff credential. Do not distribute it to attendees.
4. Put **Projector · approved only** on the public screen with the separate
   screen credential. The audience sees approved wording and published
   counts. Incoming receipt counts stay on the private screens.
5. The optional [live badge mode](../../firmware/edith/question/README.md)
   accepts a five-minute interval for starting a recording. Its timer starts
   on the badge separately from the server. For a one-badge pilot allow at
   least 350 seconds of server time remaining at activation. This requires
   prior Wi-Fi provisioning and an HTTPS endpoint forwarding `/voice` to the
   venue. The benchmark simulates client clocks and networking. Fleet-wide
   activation on 500 physical devices still needs testing and integration.

## Measured from individual finish times

Two loopback runs used one RTX 3060, local CPU recognition, 500 connected
simulated badges, two headless browsers and up to 25 uploads at once. Both
used the [long synthetic WAV fixtures](ASR.md#measurements), repeated in
order. Each request was decoded independently. The tests used uncompressed
16 kHz mono PCM, no hosted audio and no Redis. The recognizers, beam settings
and maximum recording length were unchanged.

| Scenario | Mean length | Moderator p50 / p95 / max | Projector p50 / p95 / max |
| --- | ---: | ---: | ---: |
| 500 submissions over 300 s | 18.36 s | 4.08 / 8.38 / 10.58 s | 4.79 / 9.40 / 11.12 s |
| 50 simultaneous submissions | 18.40 s | 12.49 / 21.00 / 21.00 s | 12.75 / 21.10 / 21.10 s |

The rolling run transferred 293,854,220 bytes with eight peak uploads
and zero deferrals. The 50-person burst peaked at 25 with 25 deferrals.
Receipt p95 from finish was 2.61 seconds and 2.88 seconds respectively.
From the synthetic approval click to the projector, p95 was 1.34 and
0.50 seconds respectively. Both runs had 500 connected clients throughout.
The 50-person run overlapped other development tasks on the host.

At five minutes, each attendee in the simulated run waited seconds for
their own question. The full run took 308.62 seconds from the first finish
through the last decode. The spread is a workload assumption, never a delay
imposed on a submission. The app still accepts a burst. A release of 500
recordings at once would need 8.33 completed transcripts per second just
to drain within a minute. The prior [short burst](ASR.md) achieved 3.03.
Do not promise a one-minute cutoff for 500 simultaneous finishes on this host.

The benchmark starts its clock at each scheduled finish, including any
client scheduling delay, retries and upload. It records when that specific
transcript enters the moderator page. A test-only observer immediately
clicks Publish with a unique marker to keep repeated fixture text distinct.
The second browser observes the matching question in the projector DOM.
These timings exclude people deciding what to publish, physical display
scanout, joining venue Wi-Fi, TLS and the acoustics of an event. The speaker
view is separately tested for visibility, privacy and updates. There is no
automatic publication setting in the application.

An early rolling run lost heartbeat connections. The rerun used a read-only
check before competing for the database writer lock, indexed queue polling,
and closed test HTTP connections after upload. All 500 stayed online. These
changes were tested together, so the specific cause of that timeout is
unconfirmed.

## Repeat the tests

Use the environment and `$reader` from [the model instructions](ASR.md#local-worker-and-load-test).
Stage the 12 source files in the short fixture directory. Stage the longer
versions as `0.wav` to `499.wav` in the long directory. The placement of
finish times uses a fixed random seed with the first and last finish pinned
to the requested interval. Zero means all contributing clients finish at
once. The remaining clients keep their five-second heartbeats.

```powershell
uv --directory voice run --locked --all-extras python bench/burst.py @reader --clips C:/fixtures/long --simultaneous --dashboard --wav --online 500 --count 500 --spread 300
uv --directory voice run --locked --all-extras python bench/burst.py @reader --clips C:/fixtures/long --simultaneous --dashboard --wav --online 500 --count 50 --spread 0
uv --directory voice run --locked --all-extras python bench/score.py @reader --clips C:/fixtures/mixed --references bench/rojak-references.txt --wav
```

The short 12-clip [accuracy check](ASR.md#what-went-wrong) gave 20 edits
on 126 reference units for WAV (15.87%) and 23 for padded Opus (18.25%).
Six clips matched exactly in each format. The long concatenated clips
were used only to stress the queue. There is no claim of comparable accuracy
for a crowded room, different microphones or 500 distinct speakers.
