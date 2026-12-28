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

# Use the same mbedTLS sources as the firmware, with software AES on Windows.
if ($env:PLATFORMIO_CORE_DIR) {
    $lib = Join-Path $env:PLATFORMIO_CORE_DIR 'packages/framework-espidf/components/mbedtls/mbedtls'
} else {
    $lib = Join-Path $HOME '.platformio/packages/framework-espidf/components/mbedtls/mbedtls'
}
if (!(Test-Path "$lib/library/gcm.c")) { throw 'Build the PlatformIO firmware first for mbedTLS sources' }
$sources = 'aes','block_cipher','cipher','cipher_wrap','constant_time','gcm','md','platform_util','sha256' |
    ForEach-Object { Join-Path $lib "library/$_.c" }
cl /nologo /std:c11 /experimental:c11atomics /O2 /I. /I../src /Ihost "/I$lib/include" "/I$lib/library" /D_CRT_SECURE_NO_WARNINGS `
    '/DMBEDTLS_CONFIG_FILE=\"recovery_config.h\"' /Fo.host-build\ /Fe:.host-build\test_recovery.exe `
    host/test_recovery.c host/test_wireless.c recovery.c question_policy.c ../src/wake.c @sources
if ($LASTEXITCODE) { throw 'Recovery host build failed' }
$scratch = New-Item -ItemType Directory -Path (Join-Path '.host-build' ([guid]::NewGuid().ToString()))
Push-Location $scratch.FullName
try {
    & ..\test_recovery.exe
    if ($LASTEXITCODE) { throw 'Recovery tests failed' }
    [IO.Directory]::Delete((Join-Path $scratch.FullName 'EDITH044'))
} finally { Pop-Location }
[IO.Directory]::Delete($scratch.FullName)
