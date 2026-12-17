# ORBITAL Desktop (Windows)

ORBITAL ships as a standalone Windows application: `ORBITAL.exe` opens its own window,
needs no browser, no Python and no Node.js on the target machine.

## Architecture

```
ORBITAL.exe (one process)
 ├─ main thread:  native window (pywebview → Microsoft Edge WebView2, part of Windows)
 │                 splash → loads http://127.0.0.1:<random port>/__orbital/session?t=<token>
 └─ thread:       uvicorn → FastAPI (backend/app) → ORBITAL CORE, SQLite
```

**Why pywebview + PyInstaller** (evaluated against Tauri, Electron and PySide6/QtWebEngine):

| | pywebview + PyInstaller | Tauri + Python sidecar | Electron + Python | PySide6 + QtWebEngine |
|---|---|---|---|---|
| Size | **41 MB** (24 MB zip) | ~45 MB | ~200 MB | ~300 MB |
| Processes | **1** | 2 (orphan risk) | 3+ | 1 |
| Languages to maintain | **Python** | Rust + Python | JS + Python | Python |
| Browser engine | system WebView2 | system WebView2 | bundled Chromium | bundled Chromium |

The backend is Python, so a single Python process that also owns the window gives the
simplest lifecycle: closing the window stops the engine, persists state and exits.

## Lifecycle

1. Single-instance check (named mutex `Local\ORBITAL.Desktop.SingleInstance`). A second
   launch brings the existing window to the front: two engines must never drive the same
   simulated account.
2. Resolve the data folder, seed the artwork folder on first run.
3. Pick a free loopback port, generate a 256-bit session token (memory only).
4. Start uvicorn in a thread; show the splash; when the server is up, open the session URL.
5. On window close: save window geometry → `server.should_exit` → lifespan shutdown
   (`OrbitalCore.stop()`: cancels tasks, closes market connections, saves the account and a
   final snapshot) → database closed → exit. Shutdown takes ~10 s in the background.

## Security

* The server binds to `127.0.0.1` only, on a random port.
* `backend/app/session_guard.py` (active only when a token is given, i.e. in the desktop
  build): every HTTP request and WebSocket needs the `HttpOnly; SameSite=Strict` session
  cookie, which only the ORBITAL window receives. A web page in a browser cannot reach the
  API (cross-site requests never carry the cookie), and a foreign `Host` header is refused
  (DNS rebinding). Tests: `backend/tests/test_session_guard.py`.
* No secrets in the executable; the token is created per launch. No exchange credentials,
  no order endpoints: paper trading only, the risk engine is unchanged.
* WebView2 runs without devtools or default context menu (`ORBITAL_DEBUG=1` enables them),
  downloads are disabled, external links open in the system browser.

## Data location

| Mode | Where | How |
|---|---|---|
| Per-user (default) | `%LOCALAPPDATA%\ORBITAL\` | — |
| Portable | `ORBITAL-data\` next to `ORBITAL.exe` | create an empty `portable.txt` next to the exe |
| Override | any folder | environment variable `ORBITAL_HOME` |

Contents: `data\orbital.db` (SQLite, WAL), `logs\orbital.log` + `logs\desktop.log`,
`art\` (background artwork, seeded from the bundle), `webview\` (WebView2 profile:
localStorage such as the collapsed menu), `window.json` (size/position).

`ORBITAL.exe --where` shows the active folder. `ORBITAL.exe --import-db FILE` copies an
existing database: the `.db`, `-wal` and `-shm` files are first copied byte for byte to a
temporary folder and SQLite works only on that copy (even a read-only SQLite connection
writes to a WAL database's `-shm` index), then SQLite's backup API writes the new database,
which is integrity-checked. It never overwrites an existing database. Tests:
`desktop/tests/test_import_db.py` (source files stay byte-identical, SHA-256 checked).

The backend reads its paths from `ORBITAL_DATA_DIR`, `ORBITAL_LOG_DIR`, `ORBITAL_ART_DIR`,
`ORBITAL_CONFIG_DIR` and `ORBITAL_FRONTEND_DIST`; without them it behaves as before
(project-relative folders), so `scripts\start.ps1` and `scripts\dev.ps1` are unchanged.

## Build

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_desktop.ps1 [-Version 1.0.0] [-SkipFrontend]
```

Build machine only: Python 3.11+, Node.js 18+. The script creates `desktop\.venv-build`
(backend requirements + pywebview + PyInstaller) on first use, builds the UI, writes the
Windows version resource and runs `desktop\orbital.spec`. Output:

* `desktop\dist\ORBITAL\` — the application folder (`ORBITAL.exe`, `_internal\`, `LEEME.txt`)
* `desktop\release\ORBITAL-<version>-portable-win64.zip`

`-DistDir <folder> -NoZip` builds elsewhere without touching `desktop\dist` or the ZIP (verification
builds). The build **fails** if a database, `.env`, log or `portable.txt` ends up in the bundle.

A virtual environment only runs on the PC that created it. If `desktop\.venv-build` belongs to another
computer, the script uses (or creates) `desktop\.venv-build-<COMPUTERNAME>` and never deletes the other.

Icon: `desktop\assets\orbital-icon.svg` → `python desktop\make_icon.py` (rasterised with
headless Edge, no extra packages) → `desktop\assets\orbital.ico`.

Run from source without packaging: `desktop\.venv-build\Scripts\python.exe desktop\orbital_desktop.py`.

## Requirements on the target machine

Windows 10 (1809+) or 11, x64, with Microsoft Edge WebView2 Runtime (preinstalled on
Windows 11 and on updated Windows 10). If it is missing, ORBITAL shows the download link.

## Verified (build 1.0.0)

* Launch from a copied folder on another drive with `PATH` reduced to `C:\Windows\System32`
  (no Python, no Node): engine running, 7 assets, 5 strategies, live Binance stream.
* Portable mode: data created next to the exe; restart restores the simulated account.
* Second launch: exits and focuses the running window (one process).
* Window close: "ORBITAL CORE stopped safely (state persisted)", exit code 0.
* Loopback-only listener; unauthenticated requests rejected (automated tests).
* All ten sections render with live data (charts, scanner, risk, analytics).
* Backend 78 tests, desktop launcher 3 tests, frontend 8 tests, TypeScript clean.
* Import of a real database (12 tables, 11 positions, 22 trades, 78 signals): row counts and
  account identical, history shown in the app, original files SHA-256 identical.

## Known limitations

* Not code-signed: Windows SmartScreen may warn on first launch ("More info → Run anyway").
  Signing needs a code-signing certificate.
* No installer yet (Inno Setup is not installed); the portable folder is the distribution.
* Part of the interface text inside the pages is still in English (navigation is Spanish).
* A real second Windows PC was not available; "another machine" was simulated (copied
  folder, minimal PATH, clean data folder).
