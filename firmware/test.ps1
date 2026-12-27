$ErrorActionPreference = 'Stop'
if (-not (Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    $vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath
    cmd.exe /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul 2>&1 && set" | ForEach-Object {
        if ($_ -match '^([^=]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] }
    }
}
$build = Join-Path $PSScriptRoot 'build'
New-Item -Path $build -ItemType Directory -Force | Out-Null
Push-Location -LiteralPath $build
try {
    cl.exe /nologo /W4 /WX /std:c11 /Fe:badge-test.exe ..\badge.c ..\test_badge.c
    if ($LASTEXITCODE) { throw 'Prototype build failed' }
    .\badge-test.exe
    if ($LASTEXITCODE) { throw 'Prototype test failed' }
} finally { Pop-Location }
