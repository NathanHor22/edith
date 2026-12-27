$ErrorActionPreference = 'Stop'

if (-not (Get-Command cl -ErrorAction SilentlyContinue)) {
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $vs) { throw 'MSVC Build Tools are required.' }
    cmd /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul 2>&1 && set" | ForEach-Object {
        if ($_ -match '^([^=]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] }
    }
}

$build = Join-Path $PSScriptRoot ('.test-build-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $build | Out-Null
Push-Location $build
try {
    & cl /nologo /std:c11 /W4 /WX /Fe:test_policy.exe "$PSScriptRoot\test_policy.c" "$PSScriptRoot\audio_policy.c"
    if ($LASTEXITCODE -ne 0) { throw 'Audio policy compilation failed.' }
    .\test_policy.exe
    if ($LASTEXITCODE -ne 0) { throw 'Audio policy tests failed.' }
} finally {
    Pop-Location
    Get-ChildItem -LiteralPath $build -File | Remove-Item
    Remove-Item -LiteralPath $build
}
