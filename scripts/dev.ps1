# ORBITAL - development mode: backend with auto-reload + Vite dev server (http://127.0.0.1:5173).
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\backend'; & '$py' -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --reload"
Set-Location (Join-Path $root "frontend")
npm run dev
