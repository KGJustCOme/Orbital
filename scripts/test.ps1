# ORBITAL - run every automated test (backend pytest + frontend type-check and vitest).
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$failed = $false
Push-Location (Join-Path $root "backend")
& .venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { $failed = $true }
Pop-Location
Push-Location (Join-Path $root "frontend")
npx tsc -b
if ($LASTEXITCODE -ne 0) { $failed = $true }
npx vitest run
if ($LASTEXITCODE -ne 0) { $failed = $true }
Pop-Location
if ($failed) { Write-Host "Some tests FAILED" -ForegroundColor Red; exit 1 } else { Write-Host "All tests passed" -ForegroundColor Green }
