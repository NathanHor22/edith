# Build the distribution from a verified service stage. Never package a rehearsal exe.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Stage)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$kit = (Resolve-Path -LiteralPath $Stage).Path
$runtime = Join-Path $kit 'runtime'
if (-not (Test-Path -LiteralPath "$runtime/Lib/site-packages/pilot/sidecar.py")) {
    throw 'Prepare the Python helper with desktop/stage.py first.'
}
if (-not (Test-Path -LiteralPath "$runtime/Lib/site-packages/pilot/sample_desk.py")) {
    throw 'Re-stage the service to include the sample event.'
}
$config = Join-Path $kit 'installer.json'
$resources = @{}
$resources[$runtime.Replace('\','/')] = 'runtime/'
$bundle = @{bundle=@{resources=$resources; windows=@{nsis=@{compression='zlib'}}}}
[IO.File]::WriteAllText($config, ($bundle | ConvertTo-Json -Depth 6))
Push-Location -LiteralPath $PSScriptRoot
try {
    # Windows PowerShell maps native stderr progress to non-terminating errors
    # under redirection. Check each tool's process exit code directly.
    $ErrorActionPreference = 'Continue'
    & npm.cmd --prefix "$root/frontend" run build
    if ($LASTEXITCODE) {throw 'Venue frontend build failed'}
    $web = Join-Path $runtime 'Lib/site-packages/edith_voice/web/dist'
    New-Item -Path $web -ItemType Directory -Force -ErrorAction Stop | Out-Null
    foreach ($asset in @('live.js','live.css','fleet.css','battery.css')) {
        Copy-Item -LiteralPath "$root/voice/edith_voice/web/dist/$asset" -Destination $web -ErrorAction Stop
    }
    & npm.cmd --prefix "$root/frontend" run desktop
    if ($LASTEXITCODE) {throw 'Frontend build failed'}
    & cargo build --locked --release
    if ($LASTEXITCODE) {throw 'Rust release build failed'}
    & "$root/frontend/node_modules/.bin/tauri.cmd" bundle --ci --bundles nsis --config $config
    if ($LASTEXITCODE) {throw 'Windows bundle failed'}
} finally {
    Pop-Location
}
