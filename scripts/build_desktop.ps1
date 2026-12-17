# ORBITAL - build the Windows desktop application (ORBITAL.exe + portable ZIP).
# Needs Python and Node.js on the BUILD machine only; the result runs without them.
#   powershell -ExecutionPolicy Bypass -File scripts\build_desktop.ps1 [-Version 1.0.0] [-SkipFrontend]
#       [-DistDir <folder>] [-NoZip]     (verification builds: leave desktop\dist and the ZIP untouched)
param([string]$Version = "1.0.0", [switch]$SkipFrontend, [string]$DistDir = "", [switch]$NoZip)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$desk = Join-Path $root "desktop"
. (Join-Path $PSScriptRoot "_python.ps1")
if (-not $DistDir) { $DistDir = Join-Path $desk "dist" }

# A venv only runs on the PC that created it. Reuse desktop\.venv-build when it works here, otherwise use
# (or create) desktop\.venv-build-<COMPUTERNAME>. An environment from another PC is never deleted.
$needs = "fastapi, uvicorn, webview, PyInstaller"
$venv = Join-Path $desk ".venv-build"
if (-not (Test-OrbitalPython (Join-Path $venv "Scripts\python.exe") $needs)) {
    $venv = Join-Path $desk ".venv-build-$($env:COMPUTERNAME)"
}
$py = Join-Path $venv "Scripts\python.exe"
if (-not (Test-OrbitalPython $py $needs)) {
    if (-not (Test-Path $py)) {
        Write-Host "Creating build environment $venv ..." -ForegroundColor Cyan
        python -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw "python -m venv failed" }
    }
    & $py -m pip install -r (Join-Path $root "backend\requirements.txt") pywebview pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
}
Write-Host "Build Python: $py" -ForegroundColor DarkGray

if (-not $SkipFrontend) {
    Write-Host "Building the interface (Vite)..." -ForegroundColor Cyan
    Push-Location (Join-Path $root "frontend")
    npm run build
    if ($LASTEXITCODE -ne 0) { Pop-Location; throw "frontend build failed" }
    Pop-Location
}
if (-not (Test-Path (Join-Path $root "frontend\dist\index.html"))) { throw "frontend\dist is missing" }

# Windows version resource (shown in Explorer > Properties > Details)
$parts = ($Version.Split(".") + @("0", "0", "0", "0"))[0..3] -join ", "
$build = Join-Path $desk "build"
New-Item -ItemType Directory -Force $build | Out-Null
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($parts), prodvers=($parts), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040A04B0', [
      StringStruct('CompanyName', 'ORBITAL'),
      StringStruct('FileDescription', 'ORBITAL - analisis de mercado y paper trading'),
      StringStruct('FileVersion', '$Version'),
      StringStruct('InternalName', 'ORBITAL'),
      StringStruct('OriginalFilename', 'ORBITAL.exe'),
      StringStruct('ProductName', 'ORBITAL'),
      StringStruct('ProductVersion', '$Version')])]),
    VarFileInfo([VarStruct('Translation', [0x040A, 1200])])
  ]
)
"@ | Set-Content -Encoding utf8 (Join-Path $build "version_info.txt")

Write-Host "Packaging ORBITAL.exe (PyInstaller)..." -ForegroundColor Cyan
$env:ORBITAL_VERSION = $Version
& $py -m PyInstaller --noconfirm --clean --log-level WARN `
    --distpath $DistDir --workpath (Join-Path $build "work") (Join-Path $desk "orbital.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$app = Join-Path $DistDir "ORBITAL"
Copy-Item (Join-Path $desk "LEEME.txt") $app -Force

# Never ship personal data: fail the build if any database, env file, key or log ended up in the bundle.
$leaks = Get-ChildItem $app -Recurse -File | Where-Object {
    $_.Name -match '\.(db|db-wal|db-shm|sqlite3?|env|log)$' -or $_.Name -eq '.env' -or $_.Name -eq 'portable.txt' }
if ($leaks) { throw ("Private files found in the bundle: " + (($leaks | ForEach-Object { $_.FullName }) -join ", ")) }
if ($NoZip) {
    Write-Host ("Done (no ZIP). App folder: {0}" -f $app) -ForegroundColor Green
    exit 0
}

$release = Join-Path $desk "release"
New-Item -ItemType Directory -Force $release | Out-Null
$zip = Join-Path $release "ORBITAL-$Version-portable-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }   # our own previous build artifact
Compress-Archive -Path $app -DestinationPath $zip -CompressionLevel Optimal

$size = (Get-ChildItem $app -Recurse | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("Done. App folder: {0} ({1:N0} MB)" -f $app, $size) -ForegroundColor Green
Write-Host ("Portable ZIP:     {0} ({1:N0} MB)" -f $zip, ((Get-Item $zip).Length / 1MB)) -ForegroundColor Green
