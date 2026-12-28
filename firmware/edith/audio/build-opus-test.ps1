# Compile the same fixed-point codec sources as the badge, without Xtensa intrinsics.
param([string]$Component = (Join-Path $PSScriptRoot '../managed_components/78__esp-opus'))
$ErrorActionPreference = 'Stop'
$componentRoot = (Resolve-Path -LiteralPath $Component).Path
if ((Get-Content -LiteralPath "$componentRoot/.component_hash" -Raw).Trim() -ne
    '8182b733f071d7bfe1e837f4c9f8649a63e4c937177f089e65772880c02f2e17') {
    throw 'Build the firmware with 78/esp-opus 1.0.5 first.'
}
if (-not (Get-Command cl -ErrorAction SilentlyContinue)) {
    $tools = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio/Installer'
    $vs = & "$tools/vswhere.exe" -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $vs) { throw 'MSVC Build Tools are required.' }
    $env:Path = "$tools;$env:Path"
    Import-Module "$vs/Common7/Tools/Microsoft.VisualStudio.DevShell.dll"
    Enter-VsDevShell -VsInstallPath $vs -SkipAutomaticLocation -DevCmdArguments '-arch=x64 -host_arch=x64'
}
$build = Join-Path $PSScriptRoot '.host-build'
New-Item -ItemType Directory -Force -Path $build | Out-Null
Push-Location $build
try {
    $sources = Get-Content -LiteralPath "$componentRoot/CMakeLists.txt" | ForEach-Object {
        # Only the single-stream codec is linked into the badge.
        if ($_ -match '^\s*src/opus_(multistream|projection)') { return }
        if ($_ -match '^\s*((?:celt|src|silk|silk/fixed)/[a-zA-Z_0-9]+\.c)\s*$') {
            '"' + (Join-Path $componentRoot $Matches[1]) + '"'
        }
    }
    $sources | Set-Content -Encoding ascii -LiteralPath sources.rsp
    cl /nologo /std:c11 /O2 /LD /MP4 /FI"malloc.h" /DFIXED_POINT=1 /DDISABLE_FLOAT_API /DUSE_ALLOCA /DOPUS_BUILD `
        /I"$componentRoot" /I"$componentRoot/include" /I"$componentRoot/celt" /I"$componentRoot/silk" `
        /I"$componentRoot/silk/fixed" /I"$componentRoot/src" '@sources.rsp' "$PSScriptRoot/voice_opus.c" `
        /link /OUT:voice_opus.dll /EXPORT:edith_voice_opus /EXPORT:edith_voice_opus_stream
    if ($LASTEXITCODE) { throw 'Host codec build failed.' }
    $env:EDITH_OPUS_LIBRARY = (Resolve-Path -LiteralPath 'voice_opus.dll').Path
} finally {
    Pop-Location
}
