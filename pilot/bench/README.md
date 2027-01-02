# Windows desktop checks

Build from the repository root with `npm --prefix frontend run build`. Use the
[Windows pilot environment](../README.md#windows-desktop-app) plus psutil 7
in a test environment, then run `python -B -m pilot.bench.desktop` from the
root. The default run creates a temporary USB desk, replaces device discovery,
serial access and inference with fixtures and opens a hidden WebView2 window.
It bypasses the launcher mutex for this simulated desk only.

To exercise the GPU, set EDITH_BENCH_MODEL to a local Faster-Whisper directory,
EDITH_BENCH_DEVICE to cuda, and EDITH_BENCH_WAV to one synthetic speech WAV.
Expose CUDA libraries on the child process PATH. This decodes that clip in a
loop while 500 **synthetic completed rows** arrive together. No timing here
measures real badge audio to display or transcribing 500 different recordings.

The JSON includes elapsed ms from process creation to board, enabled Start
and first 500-row frame. Each interaction reports 100 warm samples in ms
through layout, excluding paint. Hidden windows can suppress animation callbacks.
An empty raf series cannot establish FPS. Peak MiB sums sampled working sets
across the process tree, including shared pages. CPU seconds are sampled.
A bench timeout or a wrong search result fails the run.

## D0 baseline on 31 December 2026

Windows, 1304 × 821 content at 100%, Ryzen 5 3600, RTX 3060, WebView2 159.
The build was 90edb50. The existing USB trial stayed open. An idle mock run
during Rust compilation is unsuitable for comparisons. The separate real Turbo
load run reached the board at 3,005 ms, enabled Start at 12,046 ms and displayed
the fixture at 12,162 ms. Peak working sets totalled 2,074 MiB. List opening
was 36.5 ms median and 53.3 ms p95. Search and select p95 were 10.4 and 2.4 ms.
Repeat on the same machine before drawing conclusions. See the
[desktop rollout plan](../../docs/EDITH-DESKTOP.md).

## D1 · Windowed results

With the same fixture and Turbo loop, list opening took 4.3 ms median and
7.2 ms p95. Search and select p95 were 3.0 and 2.1 ms. Working sets peaked
at 2,046 MiB. The loop now has a 15-second cap if a benchmark stalls. The
desktop and USB tests exercised End, ArrowUp, ArrowDown, focus restoration,
search, dragging and 500 arrivals. The hidden window delivered no animation
callbacks, so these numbers say nothing about frame presentation.

## Synthetic crowd

Use an isolated Windows rehearsal PC with David, Hazel and Zira desktop voices,
the pilot trial extras, the local Faster-Whisper pack, CUDA and nvidia-smi.
Run from the checkout root. Both commands use a silent sink, no badge ports
and no microphone. They use the actual GPU with cooling pauses enabled. Keep
the model and CUDA paths in the local desktop profile. Each report needs a
fresh path. Reports contain the generated words and transcripts, never audio.

```powershell
$profileData = Get-Content -Raw "$env:LOCALAPPDATA\EDITH\desktop.json" | ConvertFrom-Json
$env:PATH = "$($profileData.cuda_bin);$env:PATH"
$run = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
$python = ".\pilot\.venv\Scripts\python.exe"
& $python -B -m pilot.bench.crowd --model $profileData.model --seed 7301 --report "$run\crowd.json"
& $python -B -m pilot.bench.crowd_pairs --model $profileData.model --seed 7301 --report "$run\pairs.json"
```

The first command paces 500 virtual users, includes duplicate button presses,
one broken stream and a missed turn, and checks receipts and live routing.
The second command holds competing speech and noise constant while varying
the intended signal, compares the former 20-second cutoff with a one-minute
turn and measures false posts
from neighbouring voices. Use the same seed for both. Inspect the reported
accuracy, timing and false posts even when both commands exit successfully.

[Initial results and release blockers](../../docs/REHEARSAL-2027-01-02.md)
