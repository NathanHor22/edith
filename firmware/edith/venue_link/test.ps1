param([Parameter(Mandatory)][string]$IdfPath)
$ErrorActionPreference = 'Stop'
$publicJson = Join-Path (Resolve-Path $IdfPath) 'components/json/cJSON'
if (-not (Get-Command cl -ErrorAction SilentlyContinue)) {
    $tools = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer"
    $vs = & (Join-Path $tools 'vswhere.exe') -latest -products * -property installationPath
    if (-not $vs) { throw 'MSVC Build Tools are required for the Windows host test' }
    $env:Path = "$tools;$env:Path"
    Import-Module (Join-Path $vs 'Common7/Tools/Microsoft.VisualStudio.DevShell.dll')
    Enter-VsDevShell -VsInstallPath $vs -SkipAutomaticLocation -DevCmdArguments '-arch=x64 -host_arch=x64'
}
Push-Location $PSScriptRoot
try {
    New-Item -ItemType Directory -Force .host-build | Out-Null
    cl /nologo /W2 /Fo.host-build\cJSON.obj /c (Join-Path $publicJson 'cJSON.c')
    if ($LASTEXITCODE) { throw 'cJSON compile failed' }
    cl /nologo /std:c11 /W4 /WX "/I$publicJson" /Fo.host-build\ /Fe:.host-build\test_protocol.exe test_protocol.c venue_protocol.c .host-build\cJSON.obj
    if ($LASTEXITCODE) { throw 'Host protocol compile failed' }
    & .\.host-build\test_protocol.exe
    if ($LASTEXITCODE) { throw "Host protocol test failed with exit $LASTEXITCODE" }
    cl /nologo /std:c11 /W4 /WX "/I$publicJson" /Fo.host-build\ /Fe:.host-build\test_usb.exe test_usb.c venue_usb_config.c venue_protocol.c .host-build\cJSON.obj
    if ($LASTEXITCODE) { throw 'Host USB compile failed' }
    & .\.host-build\test_usb.exe
    if ($LASTEXITCODE) { throw "Host USB test failed with exit $LASTEXITCODE" }
    # Reuse this exact protocol object in the local FastAPI interoperability test.
    link.exe /NOLOGO /DLL /OUT:.host-build\venue_protocol.dll /EXPORT:venue_exchange .host-build\venue_protocol.obj .host-build\cJSON.obj
    if ($LASTEXITCODE) { throw 'Host protocol library link failed' }
} finally {
    Pop-Location
}
