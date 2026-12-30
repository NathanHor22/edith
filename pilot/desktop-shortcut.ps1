# Create a per-user shortcut for this checkout and local model.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Model,
    [ValidateSet('cpu', 'cuda')][string]$Device = 'cpu',
    [string]$CudaBin,
    [ValidatePattern('^COM[0-9]+$')][string]$Port,
    [ValidatePattern('^[^"\\\r\n]{1,48}$')][string]$BadgeName = 'Badge 1'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = (Resolve-Path -LiteralPath "$PSScriptRoot\.venv\Scripts\python.exe").Path
$pythonw = (Resolve-Path -LiteralPath "$PSScriptRoot\.venv\Scripts\pythonw.exe").Path
$icon = (Resolve-Path -LiteralPath "$PSScriptRoot\edith.ico").Path
$modelPath = (Resolve-Path -LiteralPath $Model).Path.TrimEnd('\')
if (-not (Test-Path -LiteralPath "$root\voice\edith_voice\web\dist\live.js")) {
    throw 'Build the frontend before creating a shortcut.'
}
$arguments = "-B -m pilot.desktop --model ""$modelPath"" --device $Device"
if ($CudaBin) {
    $binPath = (Resolve-Path -LiteralPath $CudaBin).Path.TrimEnd('\')
    $arguments += " --cuda-bin ""$binPath"""
}
Push-Location -LiteralPath $root
try {
    & $python -B -c "import webview, pilot.desktop"
    if ($LASTEXITCODE -ne 0) { throw 'Install the pilot desktop and trial extras first.' }
    if ($Port) {
        $unit = & $python -B -c "import sys; from pilot.usb_desk import discover; print(dict(discover()).get(sys.argv[1], ''))" $Port.ToUpperInvariant()
        if ($LASTEXITCODE -ne 0 -or $unit -notmatch '^ed33-[0-9a-f]{24}$') {
            throw 'Connect the specified EDITH badge before saving it in the shortcut.'
        }
        $arguments += " --known-badge $unit ""$BadgeName"""
    }
} finally {
    Pop-Location
}

$path = Join-Path ([Environment]::GetFolderPath('Desktop')) 'EDITH Q&A.lnk'
if (Test-Path -LiteralPath $path) { throw "A shortcut already exists at $path." }
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($path)
$shortcut.TargetPath = $pythonw
$shortcut.WorkingDirectory = $root
$shortcut.Arguments = $arguments
$shortcut.IconLocation = "$icon,0"
$shortcut.Description = 'EDITH local Q&A and USB badges'
$shortcut.Save()
Write-Output $path
