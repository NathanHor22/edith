# Host tests for the portable logic (MSVC). Run from anywhere: .\test.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force host_test\build | Out-Null

if (-not (Get-Command cl -ErrorAction SilentlyContinue)) {
    $vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath
    cmd /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul 2>&1 && set" | ForEach-Object {
        if ($_ -match '^([^=]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] }
    }
}
cl /nologo /std:c11 /W4 /WX /D_CRT_SECURE_NO_WARNINGS /Isrc /Fohost_test\build\ /Fe:host_test\build\test_drain.exe host_test\test_drain.c src\drain.c
if ($LASTEXITCODE) { throw 'battery compile failed' }
$trialDir = Join-Path 'host_test\build' ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $trialDir | Out-Null
.\host_test\build\test_drain.exe $trialDir
if ($LASTEXITCODE) { throw 'battery tests failed' }

cl /nologo /std:c11 /W4 /WX /D_CRT_SECURE_NO_WARNINGS /Isrc /Fohost_test\build\ /Fe:host_test\build\test_stage.exe host_test\test_stage.c src\stage_policy.c src\podium.c src\conversation.c
if ($LASTEXITCODE) { throw 'stage compile failed' }
.\host_test\build\test_stage.exe
if ($LASTEXITCODE) { throw 'stage tests failed' }

cl /nologo /W4 /WX /Isrc /Iradio /Iaudio /Fohost_test\build\ /Fe:host_test\build\test_host.exe host_test\test_host.c src\wake.c src\rotation.c src\agenda.c src\card.c src\charge.c src\name_card.c src\shortlist.c radio\scout.c radio\peer_link.c radio\meet_flow.c audio\cues.c
if ($LASTEXITCODE) { throw 'host compile failed' }
.\host_test\build\test_host.exe
if ($LASTEXITCODE) { throw 'host tests failed' }

cl /nologo /W4 /WX /Isrc /Fohost_test\build\ /D_CRT_SECURE_NO_WARNINGS /Fe:host_test\build\test_journal.exe host_test\test_journal.c src\journal.c
if ($LASTEXITCODE) { throw 'journal compile failed' }
$store = 'host_test\build\store' # scratch folder for the stdio backend, emptied each run
Remove-Item -Recurse -Force $store -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $store | Out-Null
.\host_test\build\test_journal.exe $store
if ($LASTEXITCODE) { throw 'journal tests failed' }
