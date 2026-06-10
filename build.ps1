# build.ps1 — picSort build script (UV + PyInstaller)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ExeName    = "picSort"

Write-Host "=== picSort Build ===" -ForegroundColor Cyan

# Kill any running picSort process
$running = Get-Process -Name $ExeName -ErrorAction SilentlyContinue
if ($running) {
    Write-Host "Stopping running $ExeName process..." -ForegroundColor Yellow
    $running | Stop-Process -Force
    Start-Sleep -Seconds 1
}

# Create venv with UV if not present
$VenvDir = Join-Path $ProjectDir ".venv"
if (-not (Test-Path $VenvDir)) {
    Write-Host "Creating virtual environment with UV..." -ForegroundColor Green
    uv venv $VenvDir
} else {
    Write-Host "Virtual environment already exists, skipping." -ForegroundColor Gray
}

# Install PyInstaller if not present
$PyInstaller = Join-Path $VenvDir "Scripts\pyinstaller.exe"
if (-not (Test-Path $PyInstaller)) {
    Write-Host "Installing PyInstaller..." -ForegroundColor Green
    uv pip install --python $VenvDir pyinstaller
} else {
    Write-Host "PyInstaller already installed, skipping." -ForegroundColor Gray
}

# Build
Write-Host "Building $ExeName.exe..." -ForegroundColor Green
& $PyInstaller `
    --onefile `
    --windowed `
    --name $ExeName `
    --distpath $ProjectDir `
    --workpath (Join-Path $ProjectDir "build") `
    --specpath (Join-Path $ProjectDir "build") `
    (Join-Path $ProjectDir "picSort.py")

if ($LASTEXITCODE -eq 0) {
    Write-Host "Build successful: $ExeName.exe" -ForegroundColor Green
} else {
    Write-Host "Build FAILED." -ForegroundColor Red
    exit 1
}
