# Host tests for the portable logic (MSVC). Run from anywhere: .\test.ps1
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
New-Item -ItemType Directory -Force host_test\build | Out-Null

if (-not (Get-Command cl -ErrorAction SilentlyContinue)) {
    $vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath
    cmd /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul 2>&1 && set" | ForEach-Object {
        if ($_ -match '^([^=]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] }
    }
}
cl /nologo /W4 /WX /Isrc /Fohost_test\build\ /Fe:host_test\build\test_host.exe host_test\test_host.c src\touch.c
if ($LASTEXITCODE) { throw 'host compile failed' }
.\host_test\build\test_host.exe
if ($LASTEXITCODE) { throw 'host tests failed' }
} finally { Pop-Location }
