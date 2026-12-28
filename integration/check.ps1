# Local Windows checks only. Does not open a hardware port or deploy services.
param([string]$IdfPath = $env:IDF_PATH)
$ErrorActionPreference = 'Stop'
if (-not $IdfPath -or -not (Test-Path -LiteralPath (Join-Path $IdfPath 'components/json/cJSON/cJSON.c'))) {
    throw 'Specify -IdfPath for ESP-IDF 5.5.3 with its cJSON sources.'
}
$IdfPath = (Resolve-Path -LiteralPath $IdfPath).Path
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$priorLibrary = $env:EDITH_PROTOCOL_LIBRARY
$priorMetrics = $env:WRANGLER_SEND_METRICS
$priorBurst = $env:EDITH_VOICE_FULL_BURST
function Invoke-EdithCheck([string]$Program, [string[]]$Arguments) {
    Write-Host "Checking $Program $Arguments"
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Failed $Program $Arguments" }
}
Push-Location -LiteralPath $root
try {
    $env:WRANGLER_SEND_METRICS = 'false'
    $env:EDITH_VOICE_FULL_BURST = '1'
    if (-not (Test-Path -LiteralPath 'cloud/node_modules/.bin/oxlint.cmd')) {
        throw 'Install Worker dependencies with npm --prefix cloud ci'
    }
    Invoke-EdithCheck uv @('--directory', 'venue', 'run', '--locked', 'pytest')
    $python = (Resolve-Path 'venue/.venv/Scripts/python.exe').Path
    foreach ($folder in @('fleet', 'matches', 'ticketing')) {
        Invoke-EdithCheck $python @('-B', '-m', 'unittest', 'discover', '-s', $folder)
    }
    Invoke-EdithCheck $python @('-B', '-m', 'ticketing.rehearse')
    Invoke-EdithCheck $python @('-B', '-m', 'integration.rehearse_recovery')
    foreach ($size in @('25', '100', '500')) {
        Invoke-EdithCheck $python @('-B', '-m', 'integration.scale', $size)
    }
    foreach ($target in @('edith', 'touch', 'edith/audio', 'edith/pair', 'edith/meeting', 'edith/question')) {
        Write-Host "Checking firmware/$target"
        & "./firmware/$target/test.ps1"
        Set-Location -LiteralPath $root
    }
    & ./firmware/edith/venue_link/test.ps1 -IdfPath $IdfPath
    $env:EDITH_PROTOCOL_LIBRARY = (Resolve-Path 'firmware/edith/venue_link/.host-build/venue_protocol.dll').Path
    Invoke-EdithCheck uv @('--directory', 'pilot', 'run', '--locked', 'pytest', '-q')
    Invoke-EdithCheck uv @('--directory', 'voice', 'run', '--locked', '--extra', 'opus', 'pytest', '-q', '-s',
        'tests', '../firmware/edith/question/test_bench.py', '../firmware/edith/venue_link/test_provision.py')
    foreach ($task in @('typecheck', 'lint', 'test', 'build')) {
        Invoke-EdithCheck npm.cmd @('--prefix', 'cloud', 'run', $task)
    }
    Invoke-EdithCheck node @('integration/rehearse.mjs', $python)
    Write-Host 'Local Edith checks passed.'
} finally {
    $env:EDITH_PROTOCOL_LIBRARY = $priorLibrary
    $env:WRANGLER_SEND_METRICS = $priorMetrics
    $env:EDITH_VOICE_FULL_BURST = $priorBurst
    Pop-Location
}
