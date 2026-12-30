# D5 · Desktop and room rehearsal

**31 December 2026, Windows x64.** The USB desktop is a local candidate.
One physical device and the simulated tests below do not qualify a 500-person event.

## Two ways to open the same board

**USB.** Open EDITH Desktop. The named badge must answer the desk before
Start becomes available. The app launches the packaged service and the
configured local model. Close the app to end the disposable trial. Opening
the old Python shortcut while this app is running brings this app forward.

**Venue.** Start the existing [venue service](../pilot/README.md#venue-monitor),
the Wi-Fi bridge and the selected speech worker on the venue PC. The service
owns the room, fleet and receipts. The operator window attaches on loopback
to that independently running service. The launcher can be invoked by the
venue operator or integrated using [open_viewer](venue.py). For example,
from the repo root with a current Python environment, use

```powershell
python desktop/venue.py 'C:/path/to/edith-desktop.exe' MY_EVENT --port 8781
```

The launcher prompts for the operator token without echo. It passes the
session in a private pipe. Do not put the token in a shortcut, URL, log or
argument. Rust accepts only a loopback endpoint. The reader window does
not start a second local model, claim USB or terminate the independent
service. The venue and USB windows have different instance locks.

## Run from the repo root

Use the [benchmark setup](README.md#isolated-check) and its rehearsal
executable. No rehearsal command below uses the USB device. These checks
require Python assertions to be enabled.

```powershell
$python = '.\pilot\.venv\Scripts\python.exe'
$bench = '.\desktop\target\release\edith-desktop.exe'
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = '--disable-background-timer-throttling'
& $python -B -m pilot.bench.venue $bench
& $python -B -m pilot.bench.venue $bench --spread
& $python -B -m pilot.bench.rounds
& $python -B -m pilot.bench.lifecycle $bench
& $python -B -m integration.scale 500
$env:EDITH_DISPLAY_TEST = '1'
$env:EDITH_DESKTOP_TEST = '1'
& $python -B -m pytest -q pilot/tests/test_usb_desk.py pilot/tests/test_fleet.py pilot/tests/test_wireless.py pilot/tests/test_interrupted_upload.py pilot/tests/test_questions.py pilot/tests/test_kube32.py pilot/tests/test_desktop.py desktop/test_pack.py
```

Use a dedicated test shell. The benchmark profiles isolate WebView2 from the
active USB desktop. During development a shared WebView profile with different
background settings prevented a second window from starting. For background,
see [Microsoft's WebView2 environment requirements](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/webview2-idl).

## Observations

- The Windows candidate connected to one saved badge on COM13. The host
  opened one round. It timed out without a submission and returned to Start
  next round. No wearer was available to confirm the prompt or speak. A second
  launch reused the existing window and helper. Terminating a separate hidden
  test process also stopped its fixture helper.
- The extracted installer executable and helper matched the live candidate
  byte for byte. The packaged interpreter imported the service and the model
  libraries in isolation. The separate model check reached GPU readiness.
- 69 focused Python tests passed, including badge removal, rejoin, expiry,
  upload recovery, monitor isolation, 500 assignments, keyboard access and
  anchoring the oldest focused question through a live prepend.
- The venue viewer started a synthetic session and received 490 ready rows
  followed by 10 more. The last commit to DOM observation took 54 ms in one
  run. Closing and reopening the viewer kept one room with all 500 rows.
- The five-minute run sent 450 completed questions individually, then 50
  together. Of the 441 single arrivals measured from count 10 through 450,
  median service commit to DOM observation was 65 ms, p95 was 102 ms and
  maximum was 124 ms. The final 50 reached the board together in 95 ms.
  Both viewers retained the session. These samples exclude audio processing
  and physical display presentation.
- An accelerated two-hour test used 61 consecutive sessions two simulated
  minutes apart. All 30,500 completed fixture rows were inserted into the
  service. Each duplicate open returned the same session. The board showed
  500 groups per round and closed the prior reader. Seven checks of the open
  reader each saw 211 DOM elements. This check advances a test clock and
  cannot establish real-time memory or GPU stability over two hours.
- The full-length intake test accepted 500 synthetic 20-second Opus clips
  totalling 25,873,500 bytes in 14.04 seconds in process. Peak active uploads
  were 25 and 475 were initially deferred. The substitute reader only tests
  queue mechanics. The independent room simulation recovered all 500 uploads
  across five queues after a restart and recovered a simulated area outage.

## Separate transcription test

Use the [Windows voice benchmark](../voice/bench/PHASE7.md#repeat-on-windows)
with the existing local Turbo model, 500 short fixtures and their references.
Keep the original GPU and the cooling guard. Use a fresh process for each run.

```powershell
$env:EDITH_VOICE_HOTWORDS = 'Edith, badge, Wi-Fi'
$test = @('--model', $model, '--device', 'cuda', '--clips', $short, '--count', '500',
          '--private', '--simultaneous', '--score-references', "$short/refs.txt",
          '--measure-gpu', '0', '--gpu-cooling', '0', '78', '68')
& $v -B -u voice/bench/burst.py @test --workers 1 --batch-size 1
& $v -B -u voice/bench/burst.py @test --workers 24 --batch-size 16
```

Source speech averaged 2.08 seconds before padding to 20 seconds. The recordings
repeat synthetic prompts. The single worker recorded all 500 upload receipts
in 11.54 seconds. Its last progress checkpoint was 450 drafts after 562.6
seconds of decoding. A control socket closed as the 600-second synthetic
credentials expired. The test ended without a full score.

With 24 workers and a batch cap of 16, all 500 receipts arrived within
9.223 seconds. Peak server concurrency was 25. The first completed private
draft appeared in 2.278 seconds, 148 arrived within one minute and all 500
arrived by 234.889 seconds. The median was 108.546 seconds and p95 was
222.849 seconds. There were 17 cooling pauses totalling 158.16 seconds
while in-flight jobs could continue. Sampled GPU temperature peaked at
83°C. The display, compiler and other test workloads shared this machine.

The scoring pass verified 500 distinct fixture IDs and zero empty drafts.
It found 201 exact matches and 337 of 500 marked phrases, with a 25.41%
mixed-language edit rate. The [Phase 10 stable experiment](../voice/bench/PHASE10.md)
retained 470 marked phrases on this workload using a different reader and
configuration. Keep the batch experiment out of the live service. Neither
this timing nor private-draft scoring establishes a public, accurate
500-question board in a minute.

## Release boundary

Keep the working Python shortcut available. The trial has no cloud dependency.
Verify clean offline installation and rollback on another PC, then real frame
presentation, sustained operation, wearer recording and the physical
[25, 100 and 500 badge stages](../docs/LIVE-QA-500.md#rehearsal-and-release).
Real microphones, acoustics, access points and a live PA are separate from
these pre-completed card fixtures. Do not publish a supported room size
based on loopback data alone.
