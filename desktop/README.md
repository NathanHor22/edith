# EDITH Q&A · Windows candidate

This is the Tauri 2 host. Keep the [current Windows shortcut](../pilot/README.md#windows-desktop-app)
until the [rollout checks](../docs/EDITH-DESKTOP.md) pass. This crate requires
Windows x64, the MSVC C++ build tools, stable Rust, WebView2, npm and Node 22.
The Python 3.12 pilot environment supplies the existing local speech and badge
service. There is no second transcription model for the window.

From the checkout root, build the native frontend before compiling the crate.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run desktop
cargo test --locked --release --manifest-path desktop/Cargo.toml
cargo build --locked --release --manifest-path desktop/Cargo.toml
```

The normal release expects a packaged Python runtime beside the executable
and model settings in the current user's LocalAppData under EDITH/desktop.json.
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
