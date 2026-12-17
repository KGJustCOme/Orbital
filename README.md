# ORBITAL — Automated Trading System

ORBITAL is a local cryptocurrency market-intelligence and **paper-trading** workstation.
It streams **real** market data from public exchange APIs, computes technical indicators,
runs a set of algorithmic strategies, and executes the resulting signals in a
**simulated** portfolio with fees, slippage and an independent risk engine. All of it
is shown in a dark, browser-based trading interface.

> **Research and paper trading only.** ORBITAL has no exchange credentials, no account
> endpoints and no order-placement code. Every balance, position and fill is virtual.
> Simulated results are not real profits and do not predict future returns.

---

## Desktop application (recommended)

ORBITAL runs as a standalone Windows program: double-click **`ORBITAL.exe`**. It opens its
own window (no browser) and needs no Python or Node.js on the target machine; only the
Microsoft Edge WebView2 runtime that ships with Windows 10/11.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_desktop.ps1   # build: desktop\dist\ORBITAL\ + portable ZIP
```

Copy `desktop\dist\ORBITAL\` (or unzip `desktop\release\ORBITAL-<version>-portable-win64.zip`)
anywhere and run `ORBITAL.exe`. Data lives in `%LOCALAPPDATA%\ORBITAL\` (or next to the exe
when a `portable.txt` file is present). Details: [documentation/DESKTOP.md](documentation/DESKTOP.md).

## Quick start from source (Windows)

Requirements: Python 3.11+ and Node.js 18+. Everything installs inside the project folder (any drive or path).

```powershell
cd <project folder>          # e.g. F:\ORBITAL
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1   # one time: venv + npm install + UI build
powershell -ExecutionPolicy Bypass -File scripts\start.ps1   # start ORBITAL, opens http://127.0.0.1:8765
```

You can also double-click **`scripts\start.bat`**. Close the window (or press Ctrl+C) to stop:
ORBITAL CORE shuts down safely and persists its state.

| Script | Purpose |
|---|---|
| `scripts\setup.ps1` | Create `backend\.venv`, install dependencies, build the UI |
| `scripts\start.ps1` | Run the backend (API + ORBITAL CORE) and open the interface. `-Port 9000`, `-NoBrowser` |
| `scripts\start.bat` | Double-click launcher for `start.ps1` |
| `scripts\dev.ps1` | Development: backend with auto-reload + Vite dev server on :5173 |
| `scripts\test.ps1` | Run all automated tests (backend, desktop, frontend type-check + vitest) |
| `scripts\build_desktop.ps1` | Build ORBITAL.exe (`-DistDir` / `-NoZip` for a verification build) |

**Moving the folder to another PC.** A Python virtual environment only works on the computer that created
it. All scripts pick the first environment that actually runs on the current PC (`backend\.venv`,
`backend\.venv-<COMPUTERNAME>`, other `backend\.venv*`, or `$env:ORBITAL_PYTHON`). If none works,
`scripts\setup.ps1` creates `backend\.venv-<COMPUTERNAME>`; it never deletes another PC's environment.
`start.ps1` reports clearly when the port is already in use.

The server binds to `127.0.0.1` only. Interactive API docs: http://127.0.0.1:8765/docs

## What it does

1. **Market data engine**: Binance spot public data (WebSocket stream plus REST), with OKX as automatic failover. Each value carries its source and exchange timestamp. Data is validated, gaps are repaired, rate limits are respected, and the connection reconnects with backoff, polling over REST while the stream is down.
2. **ORBITAL CORE**: an asynchronous engine with start, stop, pause, resume and restart controls. On every closed candle it runs indicators, then risk checks, then strategies, then signals, then simulated execution.
3. **Indicators**: RSI, MACD, SMA, EMA, Bollinger Bands, ATR, ADX/DI, momentum (ROC), volatility, relative volume, trend classification and support/resistance estimation.
4. **Strategies** (pluggable): MA Crossover, RSI Momentum, MACD Trend, Bollinger Bands, Multi-indicator Confirmation.
5. **Paper-trading engine**: a 10,000 USDT virtual balance, manual simulated orders (idempotent, risk-checked, live price only; full or partial sells by quantity or percentage), ATR-based position sizing, stop-loss and take-profit, fees, slippage, realized and unrealized P&L, and performance statistics.
6. **Risk engine**: monitors exposure, concentration, drawdown, loss streaks, strategy degradation, volatility, abnormal moves and stale data. It pauses simulated trading when a limit is hit and records why. Manual and automatic pauses are separate layers, persisted in the database and restored on restart (never auto-resumed).
7. **Backtesting**: a walk-forward simulation on real history with no look-ahead, separate in-sample and out-of-sample periods, and a buy-and-hold benchmark.
8. **Interface** (in Spanish, with Spanish number and date formats): nine sections. Overview, Market Scanner, Strategies, Signals, Paper Trading, Risk Engine, Analytics, Activity Log and Settings. Backend messages, logs and the API stay in English (audit trail and contract); the interface translates the known ones and shows the original as a tooltip.

## Project layout

```
ORBITAL/
  backend/app/        config, core (engine, events), market_data, indicators, strategies,
                      paper_trading, risk, backtest, database, api, main.py
  backend/tests/      pytest suite
  frontend/src/       React + TypeScript: pages/, components/, charts/, lib/, styles/
  config/             default_settings.json
  data/               orbital.db (SQLite, created at first run)
  logs/               orbital.log (rotating)
  documentation/      architecture, simulation model, strategies, API
  scripts/            setup / start / dev / test
```

## Documentation

- [Architecture](documentation/ARCHITECTURE.md): components, data flow, storage and recovery
- [Desktop application](documentation/DESKTOP.md): ORBITAL.exe, lifecycle, security, data folders, build
- [Simulation model & limitations](documentation/SIMULATION.md): how fills, fees, slippage and risk are modelled, and what they do not capture
- [Strategies & indicators](documentation/STRATEGIES.md): the rules of each strategy, the evidence score, and how to add your own
- [API reference](documentation/API.md): REST endpoints and WebSocket messages
- [Arquitectura (ES)](docs/ARQUITECTURA.md), [informe de la sesión autónoma](docs/INFORME_AUTONOMO_ORBITAL.md) y [próximos pasos](docs/PROXIMOS_PASOS.md)

## Testing

```powershell
powershell -ExecutionPolicy Bypass -File scripts\test.ps1
```

Covers market-data validation and provider parsing, indicator reference values and causality
(no look-ahead), strategy outputs, signal de-duplication, simulated execution, fee and slippage
math, portfolio accounting identities, risk limits and pauses, database migrations, the
backtester's no-future-information guarantee, the API and WebSocket, the full engine pipeline
with restart recovery, and frontend formatting and table components.
