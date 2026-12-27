# Host tests for the pairing engine. Run from anywhere: .\test.ps1   (MSVC; clang if -Clang)
param([switch]$Clang)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
$out = 'test\build'
New-Item -ItemType Directory -Force $out | Out-Null
$src = 'edith_pair.c', 'test\test_pair.c'

if ($Clang) {
    if (-not (Get-Command clang -ErrorAction SilentlyContinue)) {
        $vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath
        $env:PATH = "$vs\VC\Tools\Llvm\x64\bin;$env:PATH"
    }
    $rt = Get-ChildItem (Split-Path (Get-Command clang).Source) -Recurse -Filter 'clang_rt.asan_dynamic-x86_64.dll' -ErrorAction SilentlyContinue
    if (-not $rt) { $rt = Get-ChildItem (Join-Path (Split-Path (Split-Path (Get-Command clang).Source)) 'lib') -Recurse -Filter 'clang_rt.asan_dynamic-x86_64.dll' -ErrorAction SilentlyContinue }
    if ($rt) { $env:PATH = "$($rt[0].DirectoryName);$env:PATH" }
    clang -std=c99 -Wall -Wextra -Werror -pedantic -O1 '-fsanitize=address' -o "$out\test_pair_clang.exe" @src
    if ($LASTEXITCODE) { throw 'clang compile failed' }
    & ".\$out\test_pair_clang.exe"
} else {
    if (-not (Get-Command cl -ErrorAction SilentlyContinue)) {
        $vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath
        cmd /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul 2>&1 && set" | ForEach-Object {
            if ($_ -match '^([^=]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] }
        }
    }
    cl /nologo /W4 /WX /std:c11 /Fo"$out\\" /Fe:"$out\test_pair.exe" @src
    if ($LASTEXITCODE) { throw 'host compile failed' }
    & ".\$out\test_pair.exe"
}
if ($LASTEXITCODE) { throw 'pairing tests failed' }
} finally { Pop-Location }
