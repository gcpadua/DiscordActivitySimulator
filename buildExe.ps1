<#
.SYNOPSIS
    Builds Discord Activity Simulator into a standalone Windows (.exe) executable.
.EXAMPLE
    .\buildExe.ps1
    .\buildExe.ps1 -Clean
#>

param(
    [switch]$Clean
)

$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

$BuildTools = Join-Path $RootDir ".build-tools"
$VenvDir = Join-Path $RootDir ".build-venv-win"
$DistDir = Join-Path $RootDir "dist"
$IconPath = Join-Path $BuildTools "icon.ico"
$OutputExe = Join-Path $DistDir "DiscordActivitySimulator-Windows-x64.exe"

Write-Host "==> Checking Python 3 and tkinter..."
$PythonCmd = $null
if (Get-Command python -ErrorAction SilentlyContinue) {
    try {
        & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) {
            $PythonCmd = @("python")
        }
    } catch {}
}
if (-not $PythonCmd -and (Get-Command py -ErrorAction SilentlyContinue)) {
    $PythonCmd = @("py", "-3")
}
if (-not $PythonCmd) {
    Write-Error "Python 3 not found. Install Python 3 from https://www.python.org/downloads/ with 'Add Python to PATH' and 'tcl/tk and IDLE' enabled."
    exit 1
}

function Invoke-Py {
    param([string[]]$ArgsList)
    if ($PythonCmd.Count -gt 1) {
        & $PythonCmd[0] $PythonCmd[1] @ArgsList
    } else {
        & $PythonCmd[0] @ArgsList
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed with exit code $LASTEXITCODE"
    }
}

Invoke-Py @("-c", "import tkinter")

New-Item -ItemType Directory -Force -Path $BuildTools, $DistDir | Out-Null

Write-Host "==> Generating application icon (.ico)..."
$IconScript = @'
import struct, zlib
from pathlib import Path

W = H = 256
rows = []
for y in range(H):
    row = bytearray([0])
    for x in range(W):
        dx = max(0.0, abs(x - 127.5) - 71.5)
        dy = max(0.0, abs(y - 127.5) - 71.5)
        if dx * dx + dy * dy > 56 * 56:
            row.extend((0, 0, 0, 0))
            continue
        r, g, b, a = 0x58, 0x65, 0xF2, 0xFF
        px = max(0.0, abs(x - 128.0) - 40.0)
        py = max(0.0, abs(y - 136.0) - 4.0)
        if px * px + py * py <= 44 * 44:
            r, g, b = 0xFF, 0xFF, 0xFF
            if (abs(x - 96) <= 5 and abs(y - 136) <= 18) or (abs(x - 96) <= 18 and abs(y - 136) <= 5):
                r, g, b = 0x58, 0x65, 0xF2
            elif (x - 152) ** 2 + (y - 126) ** 2 <= 100:
                r, g, b = 0x23, 0xA5, 0x59
            elif (x - 174) ** 2 + (y - 144) ** 2 <= 100:
                r, g, b = 0x58, 0x65, 0xF2
        d2 = (x - 196) ** 2 + (y - 64) ** 2
        if d2 <= 400:
            r, g, b = 0x23, 0xA5, 0x59
        elif d2 <= 729:
            r, g, b = 0x1E, 0x1F, 0x22
        row.extend((r, g, b, a))
    rows.append(bytes(row))

def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

png = b"\x89PNG\r\n\x1a\n"
png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0))
png += chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
png += chunk(b"IEND", b"")

ico_header = struct.pack("<HHH", 0, 1, 1)
ico_entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 6 + 16)
Path(".build-tools/icon.ico").write_bytes(ico_header + ico_entry + png)
'@
Invoke-Py @("-c", $IconScript)

Write-Host "==> Setting up virtual environment and PyInstaller..."
if (-not (Test-Path $VenvDir)) {
    Invoke-Py @("-m", "venv", $VenvDir)
}

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
& $VenvPython -m pip install --upgrade pip | Out-Null
& $VenvPython -m pip install pyinstaller | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Failed to install PyInstaller."
}

Write-Host "==> Building Windows executable (.exe)..."
& $VenvPython -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --icon $IconPath `
    --name DiscordActivitySimulator-Windows-x64 `
    --distpath $DistDir `
    --workpath (Join-Path $BuildTools "win-work") `
    --specpath $BuildTools `
    (Join-Path $RootDir "app.py")

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

if ($Clean) {
    Write-Host "==> Cleaning temporary build files..."
    Remove-Item -Recurse -Force $BuildTools, $VenvDir -ErrorAction SilentlyContinue
}

Write-Host ""
Write-Host "Build completed successfully:"
Get-Item $OutputExe | Format-Table Name, Length, LastWriteTime
