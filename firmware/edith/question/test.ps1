$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Get-Command cl -ErrorAction SilentlyContinue)) {
    $vsTools = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer"
    $vs = & (Join-Path $vsTools 'vswhere.exe') -latest -products * -property installationPath
    $env:Path = "$vsTools;$env:Path"
    if (-not $vs) { throw 'MSVC Build Tools are required for the Windows host test' }
    Import-Module (Join-Path $vs 'Common7/Tools/Microsoft.VisualStudio.DevShell.dll')
    Enter-VsDevShell -VsInstallPath $vs -SkipAutomaticLocation -DevCmdArguments '-arch=x64 -host_arch=x64'
}
New-Item -ItemType Directory -Force .host-build | Out-Null
cl /nologo /std:c11 /W4 /WX /Fo.host-build\ /Fe:.host-build\test_policy.exe test_policy.c question_policy.c
if ($LASTEXITCODE) { throw "Host C compilation failed with exit $LASTEXITCODE" }
& .\.host-build\test_policy.exe
if ($LASTEXITCODE) { throw "Host C test failed with exit $LASTEXITCODE" }
