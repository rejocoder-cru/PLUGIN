# Builds dist\Montaj\Montaj.exe with FFmpeg bundled.
# Usage (PowerShell, from the repo root):  powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
param([switch]$NoCaptions)
$ErrorActionPreference = "Stop"

python -m pip install --upgrade pip
if ($NoCaptions) { python -m pip install -e ".[dev]" } else { python -m pip install -e ".[dev,captions]" }

if (-not (Test-Path "bin\ffmpeg.exe")) {
    New-Item -ItemType Directory -Force -Path bin | Out-Null
    $url = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
    Write-Host "FFmpeg yuklanmoqda: $url"
    Invoke-WebRequest -Uri $url -OutFile "$env:TEMP\ffmpeg.zip"
    Expand-Archive -Force "$env:TEMP\ffmpeg.zip" "$env:TEMP\ffmpeg"
    $binDir = Get-ChildItem -Recurse -Directory "$env:TEMP\ffmpeg" | Where-Object { $_.Name -eq "bin" } | Select-Object -First 1
    Copy-Item "$($binDir.FullName)\ffmpeg.exe", "$($binDir.FullName)\ffprobe.exe" bin\
}

pyinstaller --noconfirm packaging\montaj.spec
Compress-Archive -Force -Path dist\Montaj -DestinationPath dist\Montaj-windows.zip
Write-Host "Tayyor: dist\Montaj\Montaj.exe  (arxiv: dist\Montaj-windows.zip)"
