# ORBITAL - run every automated test (backend pytest + frontend type-check and vitest).
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$failed = $false
. (Join-Path $PSScriptRoot "_python.ps1")
$py = Get-OrbitalPython $root "fastapi, uvicorn, pydantic, pytest"
if (-not $py) { Write-Host "No working Python environment with pytest. Run scripts\setup.ps1 first." -ForegroundColor Red; exit 1 }
Write-Host "Python: $py" -ForegroundColor DarkGray
Push-Location (Join-Path $root "backend")
& $py -m pytest
if ($LASTEXITCODE -ne 0) { $failed = $true }
Pop-Location
Push-Location (Join-Path $root "desktop")
& $py -m pytest -q -p no:cacheprovider tests
if ($LASTEXITCODE -ne 0) { $failed = $true }
Pop-Location
Push-Location (Join-Path $root "frontend")
npx tsc -b
if ($LASTEXITCODE -ne 0) { $failed = $true }
npx vitest run
if ($LASTEXITCODE -ne 0) { $failed = $true }
Pop-Location
if ($failed) { Write-Host "Some tests FAILED" -ForegroundColor Red; exit 1 } else { Write-Host "All tests passed" -ForegroundColor Green }
