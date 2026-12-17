# ORBITAL - shared helper (dot-source it):  . (Join-Path $PSScriptRoot "_python.ps1")
#
# A Python virtual environment only works on the machine (and Python install) that created it:
# backend\.venv\pyvenv.cfg stores the absolute path of the base interpreter. When the project folder
# moves to another PC (USB drive, copied folder, different user name) that path no longer exists and
# "python.exe" inside the venv fails even though the file is there.
#
# Get-OrbitalPython returns the first environment that ACTUALLY RUNS and can import the backend
# dependencies, in this order:
#   1. $env:ORBITAL_PYTHON                      (explicit override)
#   2. backend\.venv                            (the standard one)
#   3. backend\.venv-<COMPUTERNAME>             (per-machine one created by setup.ps1)
#   4. any other backend\.venv*\Scripts\python.exe
# Nothing is deleted or modified. Returns $null when none works.

function Test-OrbitalPython([string]$Py, [string]$Modules = "fastapi, uvicorn, pydantic") {
    if (-not $Py -or -not (Test-Path $Py)) { return $false }
    try {
        $null = & $Py -c "import $Modules" 2>$null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

function Get-OrbitalPython([string]$Root, [string]$Modules = "fastapi, uvicorn, pydantic") {
    $backend = Join-Path $Root "backend"
    $candidates = @()
    if ($env:ORBITAL_PYTHON) { $candidates += $env:ORBITAL_PYTHON }
    $candidates += (Join-Path $backend ".venv\Scripts\python.exe")
    $candidates += (Join-Path $backend ".venv-$($env:COMPUTERNAME)\Scripts\python.exe")
    Get-ChildItem -Path $backend -Directory -Filter ".venv*" -Force -ErrorAction SilentlyContinue |
        Sort-Object Name | ForEach-Object { $candidates += (Join-Path $_.FullName "Scripts\python.exe") }
    foreach ($c in ($candidates | Select-Object -Unique)) {
        if (Test-OrbitalPython $c $Modules) { return $c }
    }
    return $null
}

function Get-OrbitalPythonOrExplain([string]$Root) {
    $py = Get-OrbitalPython $Root
    if ($py) { return $py }
    $std = Join-Path $Root "backend\.venv\pyvenv.cfg"
    $hint = ""
    if (Test-Path $std) {
        $homeLine = (Get-Content $std | Where-Object { $_ -like "home*" } | Select-Object -First 1)
        $hint = "`nbackend\.venv exists but was created for another Python/PC ($homeLine)."
    }
    throw ("No working Python environment for ORBITAL on this computer.$hint`n" +
           "Run scripts\setup.ps1 once on this PC: it creates backend\.venv-$($env:COMPUTERNAME) " +
           "and never deletes an existing environment.")
}
