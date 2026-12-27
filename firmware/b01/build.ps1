# Host tests (MSVC), then the RAM image if xtensa-esp32s3-elf-gcc and esptool are on PATH.
# .\build.ps1 [-Csv trace.csv [-Taps n]]   Outputs go to build\ (ignored by git).
param([string]$Csv, [int]$Taps = 0)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force build | Out-Null

if (-not (Get-Command cl -ErrorAction SilentlyContinue)) {
    $vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath
    cmd /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul 2>&1 && set" | ForEach-Object {
        if ($_ -match '^([^=]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] }
    }
}
cl /nologo /W4 /WX /D_CRT_SECURE_NO_WARNINGS /Fobuild\ /Fe:build\test_tap.exe tap.c test_tap.c
if ($LASTEXITCODE) { throw 'host compile failed' }
if ($Csv) { .\build\test_tap.exe $Csv $Taps } else { .\build\test_tap.exe }
if ($LASTEXITCODE) { throw 'host tests failed' }

if (-not (Get-Command xtensa-esp32s3-elf-gcc -ErrorAction SilentlyContinue)) { Write-Host 'xtensa-esp32s3-elf-gcc not on PATH: RAM image skipped'; exit 0 }
xtensa-esp32s3-elf-gcc -Os -Wall -Wextra -Werror -ffreestanding -fno-builtin -nostdlib -fno-stack-protector `
    -mtext-section-literals -mlongcalls -T ram.ld -o build\b01-ram.elf ram.c tap.c -lgcc
if ($LASTEXITCODE) { throw 'xtensa compile failed' }
xtensa-esp32s3-elf-objdump -h build\b01-ram.elf
python -m esptool --chip esp32s3 elf2image --output build\b01-ram.bin build\b01-ram.elf
if ($LASTEXITCODE) { throw 'image conversion failed' }
python -m esptool --chip esp32s3 image-info build\b01-ram.bin
if ($LASTEXITCODE) { throw 'image check failed' }
