$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force build | Out-Null
if (-not (Get-Command cl -ErrorAction SilentlyContinue)) {
    $vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath
    cmd /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul 2>&1 && set" | ForEach-Object {
        if ($_ -match '^([^=]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] }
    }
}
cl /nologo /std:c11 /W4 /WX /D_CRT_SECURE_NO_WARNINGS /LD /Fo:build\ /Fe:build\meeting_fixture.dll edith_meeting.c host_bridge.c ..\pair\edith_pair.c ..\src\journal.c /link /IMPLIB:build\meeting_fixture.lib
if ($LASTEXITCODE) { throw 'Meeting fixture compilation failed' }
$python = Join-Path $PSScriptRoot '..\..\..\venue\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Create the venue venv with its test dependencies first' }
& $python test_venue.py
if ($LASTEXITCODE) { throw 'Meeting venue integration failed' }
