# ORBITAL - start the backend (API + ORBITAL CORE) and open the interface.
param([int]$Port = 8765, [switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "_python.ps1")
$py = Get-OrbitalPythonOrExplain $root   # first venv that really runs on THIS computer
$busy = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    $owner = (Get-Process -Id $busy[0].OwningProcess -ErrorAction SilentlyContinue).ProcessName
    throw "Port $Port is already in use (process: $owner). Is ORBITAL already running? Use -Port <n> to pick another port."
}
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
