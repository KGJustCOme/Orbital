# ORBITAL - one-time setup (Windows PowerShell). Everything stays inside the project folder.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "ORBITAL setup in $root" -ForegroundColor Cyan
$drive = (Get-Item $root).PSDrive
Write-Host ("Free space on {0}: {1:N1} GB" -f $drive.Name, ($drive.Free / 1GB))

if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "Python 3.11+ is required (python.org)." }
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw "Node.js 18+ is required (nodejs.org)." }

if (-not (Test-Path "backend\.venv")) {
    Write-Host "Creating Python virtual environment..." -ForegroundColor Cyan
    python -m venv backend\.venv
}
& backend\.venv\Scripts\python.exe -m pip install --upgrade pip
& backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

Write-Host "Installing frontend dependencies..." -ForegroundColor Cyan
Push-Location frontend
npm install --no-audit --no-fund
npm run build
Pop-Location

New-Item -ItemType Directory -Force data, logs | Out-Null
Write-Host "Setup complete. Start ORBITAL with scripts\start.ps1 (or double-click scripts\start.bat)." -ForegroundColor Green
