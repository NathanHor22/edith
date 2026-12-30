# EDITH desktop plan

**Proposal for Windows · 31 December 2026**

Start with the current app. Make the question list fast, then run the same
board inside Tauri 2. Switch launchers only if the new build earns it.
The first release should work on the existing Ryzen 5 3600 and RTX 3060.

## What Tauri would do

[Tauri](https://v2.tauri.app/concept/architecture/) lets us build a desktop
app with a Rust program behind the window and our existing React and TypeScript
interface inside it. The host opens **EDITH Q&A** from a shortcut. Rust starts
the local services, brings an existing window forward on a second launch and
cleans up when the host quits. The host needs no terminal, browser tab, Node
server, Docker or Kubernetes setup.

EDITH already has a [Windows app](../pilot/desktop.py). Both it and
[Tauri on Windows](https://v2.tauri.app/reference/webview-versions/) draw
the interface using WebView2. Changing the launcher leaves the cost of drawing
500 rows and the cost of decoding audio largely in place. The reasons to try
Tauri are a predictable install, one owner for local processes and a cleaner
way to recover when a window or service fails. The cost is maintaining Rust
and packaging the Python and GPU dependencies alongside it.

## The host experience

1. **Open EDITH.** The tabletop appears immediately. While local speech recognition
   warms up, the host can add a badge and enter its display name. A saved badge
   follows its physical identity if its COM number changes. A different badge
   on the old port never inherits the name.
2. **Start Q&A.** Enable the button once the reader has passed its warmup and
   an included badge is ready. A click invites the room once. Keep the board
   in place and show the countdown. An invitation leaves the microphone off.
3. **Ask or ignore.** Tap **+**, speak when the badge shows **Recording**,
   then tap **+** to send or **−** to cancel. Keep the 20-second clip limit.
   A cancelled recording and a private note must never become a question.
4. **Read the room.** Completed questions land automatically with the permitted
   display name above the text. Preserve the scattered cards and repeat counts.
   A fresh arrival cannot move the card under the pointer, replace a question
   being read or jump the host back to the top of a search. Keep fleet controls
   inside **Badges**. Keep the read-only projector free of names.
5. **Finish.** Show how many questions are still processing. Warn before
   discarding an active USB trial. **Start next round** clears the table once. Quitting ends
   the disposable trial. Closing a viewer connected to a venue must leave the
   venue service and its accepted questions running.

The [current host request](../frontend/src/fleet/Fleet.tsx) specifies 60 seconds
to ask and 45 seconds of server upload grace. The [wired trial](../pilot/README.md#testing-in-either-window)
has a hard 60-second limit including transfer. Test a late start and a last-second
send. Show the actual result and never promise a USB extension. Treat any
firmware change to that deadline as separate work.

## How one question travels

| Owner | Responsibility | Boundary |
| --- | --- | --- |
| React in WebView2 | Table, reader, search, countdown and fleet panel | Keep dragging and animation local. Receive display data only. |
| Rust in Tauri | Own the window, launch mode, child readiness, credentials and shutdown | Offer specific actions such as start round and change participation. No generic shell, file or network interface for the UI. |
| Existing USB desk or venue service | Check identity, invite badges, accept completed clips, issue receipts, order and group results | Exactly one owner for each device, session and receipt. Use the same operation ID on a retry. |
| Local speech worker | Load the current model once, process accepted audio and return the final text | Keep audio between the badge service and worker. Never send it through React. |

**Two deployment modes share the board.** For a USB rehearsal, Rust launches
one [Python desk](../pilot/usb_desk.py) as a helper process, called a
[sidecar](https://v2.tauri.app/develop/sidecar/). Initially it still contains
the serial readers, FastAPI and the model worker. Its voice store is in memory.
For an event, EDITH connects to the independently running venue service. The
[wireless bridge](../pilot/wireless.py) and venue handle badge traffic. The
desktop sees one room feed. It does not open 500 serial connections or launch
a second speech worker. Keep Kube32 health monitoring independent of Q&A.

## Delivery order

These desktop stages are separate from the numbered speech experiments.
Each completed stage gets its own reviewed change, test results and GitHub
push. Keep the current launcher usable until the replacement passes rehearsal.

### D0 · Establish a repeatable Windows baseline

Extend the [desktop test](../pilot/tests/test_desktop.py) with a synthetic
fixture that never opens a real port. Replay the same inputs in both launchers.
Record release build, display refresh rate, resolution, scaling, model, GPU
temperature and whether the reader was warm. Measure the first usable window
and the first enabled Start button separately. Record peak memory for the
whole process tree, GPU memory and time to release the port after quitting.

The initial headless Edge test held 500 synthetic questions in memory. Across
20 openings per version, median click-to-layout was 30.0 ms for the full list
and 3.7 ms for an experiment rendering only the first 25. That experiment hid
475 rows. It measured neither the final paint nor a busy transcription GPU.
Use it to prioritise D1. Repeat on the Windows desktop before claiming a win.
Test with the model idle and again while it processes a burst. Save timings,
counts and anonymous fixture IDs only. Keep personal text and audio out of traces.

### D1 · Smooth the board in the current app

- In [QuestionPile](../frontend/src/fleet/QuestionPile.tsx), keep all matches
  searchable. Mount only visible rows plus a small buffer as the host scrolls.
  Measure variable heights for long names, wrapped text and display scaling.
  Preserve the selected row, focus, scroll anchor and keyboard navigation.
- Keep the existing [scatter rules](../frontend/src/fleet/scatter.ts). Cache the
  question lookup when the groups change. If dragging misses frames, move only
  the held card once per animation frame and commit its position on release.
  Retain reduced motion, cancellation and pointer capture.
- Test question 500 by name and text, navigate to the oldest entry by keyboard,
  return from reading it, then receive more cards while partway down the list.
  Verify every entry remains reachable. Ship this improvement independently.

### D2 · Separate the screen from its connection

Give [fleet controls](../frontend/src/fleet/Fleet.tsx), [fleet refresh](../frontend/src/fleet/useFleet.ts)
and the [question stream](../frontend/src/dashboard/session.ts) a shared
TypeScript interface for reading fleet state, changing participation, starting
a round, subscribing and cancelling. Retain the existing HTTP implementation
for browser rehearsals. Test it against the same fixtures as the desktop version.

Keep the [current stream](../voice/edith_voice/live.py) initially. It checks for
changes every 80 ms and can resend the entire groups field. Measure bytes,
parsing and React time. If this causes stalls, add stable room-scoped group IDs
and ordered changes with a revision number. A missing revision triggers a
fresh snapshot. Discard stale rooms and repeat deliveries. Coalesce display
updates only. Never drop a receipt, a badge command or a final result.

### D3 · Build a Tauri candidate beside the existing launcher

1. Prepare the [Windows build tools](https://v2.tauri.app/start/prerequisites/),
   Rust, Cargo and Tauri 2 on the development PC. Add a separate desktop target.
   Use [esbuild](../frontend/build.mjs) to bundle a local host entry that mounts
   Fleet directly. The current [route selection](../frontend/src/App.tsx)
   otherwise defaults to the live view outside the fleet URL.
2. Start with simulated inputs. Scope [capabilities](https://v2.tauri.app/security/capabilities/)
   to the bundled host window. Keep the operator credential in Rust. Validate
   the active room and action there. Use asynchronous commands for clicks and
   an ordered [channel](https://v2.tauri.app/develop/calling-frontend/) for
   feed updates. Cancel old subscriptions on a room change or window reload.
3. Add a headless entry to the USB desk. Start it from Rust on a random
   loopback port. Pass readiness and the temporary credential over a private
   parent-child pipe. Keep secrets out of arguments, URLs, web storage and logs.
   Separate service readiness from model readiness. Share the existing Windows
   single-instance lock across launchers before acquiring USB or loading CUDA.
4. Test a second launch, slow and failed warmup, a lost stream, window reload,
   child failure, forced parent exit and normal quit. A window reload can
   resubscribe to a surviving helper. A lost in-memory helper means the trial
   ended. Say so explicitly. Verify no orphan, locked port or second model.

### D4 · Compare builds and package the winner

Compare the D1-optimised app and Tauri with identical React assets, inputs and
speech settings. Alternate launch order. Test five cold launches per build and
three warm runs under load. Keep the faster board either way. Adopt Tauri only
if it meets the performance checks below and demonstrates a practical advantage
such as a clean offline install with reliable restart and shutdown. Investigate
any increase above 10% in median launch time, peak memory or p95 interaction
time before switching. If the candidate fails, keep D1 and the original shortcut.

Build a Windows x64 installer with the packaged helper, its dependencies and
[offline WebView2 installation](https://v2.tauri.app/distribute/windows-installer/).
Stage and verify a versioned local model pack separately so routine UI updates
leave the weights in place. Test on a clean offline PC with a compatible GPU
driver and no development checkout. Check a missing model, missing CUDA runtime,
upgrade and rollback. Surface a clear error before opening Q&A. Keep a known-good
installer and shortcut. Change versions between rounds.

### D5 · Rehearse the venue and decide how much Rust to keep

Connect the desktop to an existing authorised venue session. Verify identity,
room selection, access expiry, removals and reconnects. Protect the current
session when the operator restarts the desktop. Use the venue's durable store
and recovery tests. Do not turn on permanent recording for the USB trial.

Keep USB handling in Python unless traces show a serial or recovery problem.
If justified, migrate discovery and one serial reader to Rust behind the same
interface. Compare against [USB tests](../pilot/tests/test_usb_desk.py) and
one physical badge before expanding. Choose one implementation at startup.
Never let both readers claim the same port. Leave Wi-Fi, speech models and
the [live PA microphone project](LIVE-QA.md) independently deployable.

## Acceptance tests

These are proposed targets. Report the slowest run as well as the median.
For p95, 95 out of every 100 observations should meet the stated time.

| Test | Pass condition |
| --- | --- |
| Active drag and scroll during arrivals | Target 60 frames/s on a 60 Hz display. At least 95% of presented frame intervals within 17 ms and fewer than 1% above 33 ms. Check actual presentation separately from animation callbacks. |
| Open, search and select with 500 groups | p95 input to visible response under 100 ms. Measure at least 100 actions per type. No lost position, focus or inaccessible rows. |
| Completed transcript to visible card | p95 under 250 ms from service commit on the local PC, including feed refresh and presentation. Measure transcription separately. |
| Live workload | Repeat with actual GPU transcription, long questions, 500 distinct groups and 500 repeats. Verify counts, names and no duplicate cards after reconnect. |
| Recovery | Disconnect mid-send, drop the acknowledgement, reuse a COM port, close a window and interrupt Wi-Fi. Reconcile each attempt. Zero wrong identities, leaked notes, unintended recordings or lost acknowledged venue uploads. |
| Endurance | Run repeated rounds for two hours. No accumulated workers, handles or sustained memory growth. A second launch always focuses the existing window. |

### What 500 people means

Run **one physical badge**, then **one plus 499 simulated**. Separately exercise
500 simultaneous finishes and 500 submissions spread over five minutes with
a closing rush. Start with the existing 25 upload permits. Measure invitation,
upload wait, receipt, inference, grouping and display individually. Repeat
with Kube32 unavailable, one access point lost and a hot GPU. Advance through
25, 100 and 500 physical badges using the [venue release checks](LIVE-QA-500.md#rehearsal-and-release).

The stretch goal is 500 valid, distinct finished questions visible within
60 seconds of simultaneous finishes. That requires at least 8.33 completed
questions per second on average across the entire path. Count each underlying
submission once when testing repeats. Account for failures separately.
[Phase 10](../voice/bench/PHASE10.md) reached 369 private drafts by 60 seconds
and 500 by 85.445 seconds on repeated short synthetic inputs in its stable run.
That timer began at permit requests and excluded venue Wi-Fi and public display.
Keep the current reader while testing other models separately against the
[accuracy and timing criteria](../voice/bench/MINUTE.md#3-qualify-a-candidate).
Report three warm bursts, including the slowest. Reject gains that lose names,
numbers, negatives or meaning. A smooth desktop does not establish this capacity.
