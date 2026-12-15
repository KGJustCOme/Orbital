# ORBITAL - start the backend (API + ORBITAL CORE) and open the interface.
param([int]$Port = 8765, [switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Virtual environment missing. Run scripts\setup.ps1 first." }
if (-not (Test-Path (Join-Path $root "frontend\dist\index.html"))) {
    Write-Host "Frontend not built - building now..." -ForegroundColor Yellow
    Push-Location (Join-Path $root "frontend"); npm run build; Pop-Location
}
$url = "http://127.0.0.1:$Port"
Write-Host "ORBITAL starting on $url (paper trading only - no real orders)" -ForegroundColor Cyan
if (-not $NoBrowser) {
    Start-Job -ScriptBlock { param($u) Start-Sleep 4; Start-Process $u } -ArgumentList $url | Out-Null
}
Set-Location (Join-Path $root "backend")
& $py -m uvicorn app.main:app --host 127.0.0.1 --port $Port --log-level warning
