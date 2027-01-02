# EDITH Desktop for Windows

**[Download 0.2.0 Preview 1 for Windows x64](https://github.com/NathanHor22/edith/releases/download/desktop-v0.2.0-preview.1/EDITH-Desktop-0.2.0-Windows-x64-Setup.exe)** · [Release notes and SHA-256](https://github.com/NathanHor22/edith/releases/tag/desktop-v0.2.0-preview.1)

The unsigned installer bundles the app, Python service and offline WebView2 installer.
No checkout, Python installation or model is needed to try the sample.

* **Try sample event** creates a temporary event on this PC. Open **Badges** to
  remove or restore a simulated badge. Open **Agenda** to preview a schedule.
  Press **Start Q&A** to see scripted questions appear and repeat. **End Q&A**
  clears the cards. **Exit sample** discards the event, including agenda edits.
* **Connect to venue** opens an existing [event](../docs/STAGE.md) on this PC.
  On current source builds, paste the operator token. **Advanced** lets you
  specify an event ID for older services or change the port (default 8781).
  Preview 1 still needs all three fields.
  Use an event operator token, never an administrator credential. Enrollment,
  Wi-Fi setup and starting the venue service are separate operator tasks.
* **USB badge** runs the temporary completed-question trial. Enter the absolute
  path to a local Faster-Whisper directory containing `model.bin`, `config.json`
  and `tokenizer.json` for CPU mode. Leave the field blank to reuse an existing
  `%LOCALAPPDATA%\EDITH\desktop.json` profile. Models and GPU libraries are
  separate. **Badges → Disconnect** returns to the home screen.

## Build from source

This is the Tauri 2 host. Keep the [current Windows shortcut](../pilot/README.md#windows-desktop-app)
until the [rollout checks](../docs/EDITH-DESKTOP.md) pass. This crate requires
Windows x64, the MSVC C++ build tools, stable Rust, WebView2, npm and Node 22.
The Python 3.12 pilot environment supplies the existing local speech and badge
service. There is no second transcription model for the window.

For the independently running venue, the USB test results and the capacity
limits, see the [D5 rehearsal](REHEARSAL.md).

From the checkout root, build the native frontend before compiling the crate.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run desktop
cargo test --locked --release --manifest-path desktop/Cargo.toml
cargo build --locked --release --manifest-path desktop/Cargo.toml
```

The normal release expects a packaged Python runtime beside the executable.
It shares the Python launcher's USB mutex. A second launch foregrounds the
existing desk. The Rust process reserves the helper in a Windows job before
giving it permission to start. On exit the pipe closes to let the desk disarm
badges and close its disposable store. The job bounds shutdown if it stalls.

Only the bundled React host can issue the desk commands. Rust keeps the session
token, uses a loopback-only service with redirects disabled, and forwards an
ordered, cancellable question stream. A service failure ends the temporary
trial. Closing a live USB round prompts before clearing its in-memory data.

## Isolated check

Use the [benchmark prerequisites](../pilot/bench/README.md), then run the
following from the root with the default Cargo target directory. Substitute
your target directory if CARGO_TARGET_DIR is set.

```powershell
cargo build --release --locked --manifest-path desktop/Cargo.toml --features rehearsal
.\pilot\.venv\Scripts\python.exe -B -m pilot.bench.desktop .\desktop\target\release\edith-desktop.exe
```

This feature builds a **hidden, simulated** window. It replaces the normal
launcher and physical-device service, runs a 500-question verification and
exits. Rebuild without the feature before packaging. The rehearsal binary
must never be used as an installer payload.

## Offline Windows installer

Use a new staging directory outside the checkout. The first build needs
network access for the locked Python packages, NSIS and the WebView2 installer.
The staged interpreter comes from the Python 3.12 pilot's standalone Windows
runtime. The installed app needs neither a checkout nor a system Python.

```powershell
$kit = 'D:/edith-build/kit-01'
$python = '.\pilot\.venv\Scripts\python.exe'
& $python -B desktop/stage.py $kit
& .\desktop\package.ps1 -Stage $kit
```

The NSIS output is under the Cargo target directory in release/bundle/nsis.
Extract the installer into a fresh directory with 7-Zip. Close any existing desktop
window, then run `desktop/check_sample.ps1 -Binary <extracted>/edith-desktop.exe`
on an interactive Windows desktop. This checks the native launcher, controls,
sample cards and shutdown through Windows UI Automation. It never opens USB.
The installed runtime also includes `model_pack.py` and `venue.py`.
Use a trusted local model folder. Keep its versioned copy separate from
application upgrades. On the venue PC use the bundled runtime's python.exe
or the pilot interpreter with the setup script.

```powershell
& $python -B desktop/model_pack.py D:/EDITH/models/turbo-1 --copy-from D:/models/faster-whisper-turbo --device cuda --cuda-bin D:/cuda/bin
& $python -B desktop/check_service.py "$kit/runtime"
& $python -B desktop/check_service.py "$kit/runtime" --missing
```

For an existing pack omit `--copy-from`. The script checks SHA-256 file
digests against the local manifest, then saves the model location in the
Windows profile. It does not authenticate a third-party model. Use
`--known-badge UNIT NAME` to follow an enrolled USB identity across ports.
Omit it to add a badge in the app. CUDA needs a compatible driver and
libraries. CPU mode is explicit. The missing-model check deliberately
causes a worker error and verifies that Start stays unavailable.

## D4 comparison on 31 December 2026

Five fresh processes per launcher with fixtures, then three per launcher with
real Turbo inference looping over one synthetic clip. Each pair alternated
order. Both used the same React components, 500 completed groups and 100
warm actions per operation. Values are medians across processes.

| Workload | Launcher | Board ready | Start enabled | List layout p95 | Peak working sets |
| --- | --- | ---: | ---: | ---: | ---: |
| Fixture | Python | 2.947 s | 2.948 s | 7.4 ms | 491 MiB |
| Fixture | Tauri | 2.077 s | 2.491 s | 6.2 ms | 506 MiB |
| GPU | Python | 3.006 s | 6.302 s | 9.3 ms | 2,027 MiB |
| GPU | Tauri | 2.070 s | 5.765 s | 5.6 ms | 2,035 MiB |

The windows were hidden, 1304 × 821 and 1320 × 860 respectively, at 100%.
The GPU test measures the dashboard while Whisper is busy. It excludes
transcribing 500 clips. Compilation overlapped some runs. These are warm
OS cache results. The slowest Tauri GPU list p95 was 7.5 ms. Hidden WebView
callbacks cannot establish presentation speed on a physical display.

The first GPU sidecar trial stalled during NumPy import. Polling for pipe
closure fixed it. The rebuilt installer extracted successfully and its embedded
service reached CUDA readiness without system Python. Keep the older shortcut
until a separate offline machine, upgrade, rollback and physical badge trials
have passed. The installer is unsigned and intended for local evaluation.
