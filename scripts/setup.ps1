# ORBITAL - one-time setup (Windows PowerShell). Everything stays inside the project folder.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "ORBITAL setup in $root" -ForegroundColor Cyan
$drive = (Get-Item $root).PSDrive
Write-Host ("Free space on {0}: {1:N1} GB" -f $drive.Name, ($drive.Free / 1GB))

if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "Python 3.11+ is required (python.org)." }
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw "Node.js 18+ is required (nodejs.org)." }

. (Join-Path $PSScriptRoot "_python.ps1")
# A venv is tied to the PC that created it. Reuse backend\.venv when it runs here; if it exists but
# belongs to another computer, create backend\.venv-<COMPUTERNAME> instead (never delete the other one).
$venv = "backend\.venv"
if ((Test-Path "$venv\Scripts\python.exe") -and -not (Test-OrbitalPython "$venv\Scripts\python.exe" "sys")) {
    $venv = "backend\.venv-$($env:COMPUTERNAME)"
    Write-Host "backend\.venv was created on another computer; using $venv on this one." -ForegroundColor Yellow
}
if (-not (Test-Path "$venv\Scripts\python.exe")) {
    Write-Host "Creating Python virtual environment $venv ..." -ForegroundColor Cyan
    python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "python -m venv failed" }
}
& "$venv\Scripts\python.exe" -m pip install --upgrade pip
& "$venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "Installing frontend dependencies..." -ForegroundColor Cyan
Push-Location frontend
npm install --no-audit --no-fund
npm run build
Pop-Location

New-Item -ItemType Directory -Force data, logs | Out-Null
Write-Host "Setup complete. Start ORBITAL with scripts\start.ps1 (or double-click scripts\start.bat)." -ForegroundColor Green
